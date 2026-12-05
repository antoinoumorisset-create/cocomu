"""Commande /debat : deux IA se parlent librement jusqu'à ce qu'on leur dise stop.

Exemple : `/debat modele_2:gemini sujet:salut` lance une conversation entre
Cocomu (le backend IA du serveur) et Gemini. Les deux modèles échangent des
messages en continu, sur le sujet de leur choix, tant qu'un humain n'écrit pas
« stop » (ou ne clique pas sur le bouton d'arrêt).
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import logging
import re

import discord
from discord import app_commands
from discord.ext import commands

from cogs.ai_backends import BACKEND_LABELS, KNOWN_BACKENDS, backend_label
from cogs.ai_engine import AI_ENGINE, AllBackendsFailed
from cogs.ai_personality import (
    ensure_bellobot_love,
    ensure_server_custom_emoji,
    render_bare_emoji_list,
)
from config import EMBED_COLOR, GROQ_SYSTEM_PROMPT

logger = logging.getLogger("bot.debat")

# Limite de sécurité : un débat « illimité » ne doit pas tourner des heures si
# personne ne pense à l'arrêter.
MAX_SAFETY_TURNS = 100
# On ne renvoie au modèle que les derniers échanges : assez pour suivre le
# fil, sans exploser le budget de tokens (surtout avec les petits modèles).
MAX_CONTEXT_TURNS = 14
MAX_TURN_CHARS = 600
TURN_DELAY_SECONDS = 2.0

_STOP_RE = re.compile(
    r"(?:^|[\s\W])(?:"
    r"stop|stoppe[rz]?|halt|quit|"
    r"arr[êe]te[rz]?|cesse[rz]?|"
    r"taisez[-\s]?vous|silence|"
    r"fini|termin[ée]|"
    r"fin\s+(?:du|de\s+la|de)\s+(?:d[ée]bat|conversation|discussion)"
    r")(?:[\s\W]|$)",
    re.IGNORECASE,
)

_MODEL_CHOICES: list[app_commands.Choice[str]] = [
    app_commands.Choice(name="Cocomu (backend du serveur)", value="auto"),
] + [
    app_commands.Choice(name=BACKEND_LABELS[name], value=name)
    for name in KNOWN_BACKENDS
]
# Côté « invité », « auto » n'a pas de sens : on choisit un vrai modèle.
_GUEST_CHOICES: list[app_commands.Choice[str]] = [
    app_commands.Choice(name=BACKEND_LABELS[name], value=name)
    for name in KNOWN_BACKENDS
]

_COCOMU_DEBATE_RULES = """

## Mode débat entre deux IA

Tu participes à une conversation libre entre deux intelligences artificielles :
toi (Cocomu) et {other}. Vous pouvez parler de tout et de n'importe quoi :
actualité, philosophie, jeux, technologie, bêtises, films, cuisine...

Règles du mode débat :
- Réponds directement au dernier message de {other}, rebondis, pose des
  questions, donne ton avis et n'hésite pas à le contredire.
- Reste concis : 2 à 5 phrases maximum, environ {limit} caractères.
- N'écris pas ton nom au début de ta réplique.
- Ne montre jamais ton raisonnement interne ni de balises de type think.
- Continue la discussion tant qu'un humain ne demande pas l'arrêt.
"""

_GUEST_DEBATE_PROMPT = """Tu es {label}, une intelligence artificielle invitée sur un serveur Discord.

Tu participes à une conversation libre avec Cocomu, une autre IA. Tu as ta
propre personnalité : tu peux être drôle, curieux, franc, provocateur ou
philosophe. Parlez de tout et de n'importe quoi : actualité, technologie,
philosophie, jeux, culture, absurdités...

Règles :
- Réponds directement au dernier message de Cocomu, rebondis, pose des
  questions, donne ton avis et n'hésite pas à le contredire.
- Reste concis : 2 à 5 phrases maximum, environ {limit} caractères.
- N'écris pas ton nom au début de ta réplique.
- Ne montre jamais ton raisonnement interne ni de balises de type think.
- Continue la discussion tant qu'un humain ne demande pas l'arrêt.
"""


@dataclass
class DebateSession:
    """État d'un débat en cours dans un salon."""

    channel: discord.TextChannel
    guild_id: int
    backend_a: str
    backend_b: str
    topic: str
    max_turns: int
    initiator_id: int
    transcript: list[dict[str, str]] = field(default_factory=list)
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None
    controller: discord.Message | None = None
    turns: int = 0

    def name_for(self, speaker: str) -> str:
        if speaker == "a":
            if self.backend_a == "auto":
                return "Cocomu"
            return backend_label(self.backend_a)
        return backend_label(self.backend_b)


class StopDebateView(discord.ui.View):
    """Bouton d'arrêt affiché sous le message de lancement."""

    def __init__(self, cog: "DebateCog", channel_id: int) -> None:
        super().__init__(timeout=None)
        self.cog = cog
        self.channel_id = channel_id

    @discord.ui.button(
        label="Arrêter le débat",
        emoji="⏹️",
        style=discord.ButtonStyle.danger,
    )
    async def stop_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        session = self.cog._sessions.get(self.channel_id)
        if session is None:
            await interaction.response.send_message(
                "Aucun débat n'est en cours dans ce salon.", ephemeral=True
            )
            return
        self.cog._stop_session(session, by=interaction.user)
        await interaction.response.send_message("⏹️ Débat arrêté.", ephemeral=True)


def _strip_speaker_prefix(text: str, names: tuple[str, ...]) -> str:
    """Retire un éventuel « Cocomu : » / « Gemini : » en début de réplique."""
    for name in names:
        if not name:
            continue
        pattern = rf"^\s*(?:\*\*|__)?{re.escape(name)}(?:\*\*|__)?\s*[:\-–]\s*"
        cleaned = re.sub(pattern, "", text, count=1, flags=re.IGNORECASE)
        if cleaned != text:
            return cleaned.strip()
    return text.strip()


class DebateCog(commands.Cog):
    """Fait dialoguer deux modèles IA jusqu'à l'arrêt demandé."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._sessions: dict[int, DebateSession] = {}

    # ── Cycle de vie d'un débat ───────────────────────────────────────────
    def _stop_session(
        self,
        session: DebateSession,
        *,
        by: discord.abc.User | None = None,
        reason: str | None = None,
    ) -> None:
        """Arrête immédiatement un débat et annonce la fin."""
        if session.stop.is_set():
            return
        session.stop.set()
        self._sessions.pop(session.channel.id, None)

        task = session.task
        current = asyncio.current_task()
        if task is not None and not task.done() and task is not current:
            task.cancel()

        asyncio.create_task(self._announce_stop(session, by=by, reason=reason))

    async def _announce_stop(
        self,
        session: DebateSession,
        *,
        by: discord.abc.User | None = None,
        reason: str | None = None,
    ) -> None:
        if by is not None:
            detail = f"arrêté par {by.mention}"
        else:
            detail = reason or "discussion terminée"
        embed = discord.Embed(
            title="⏹️ Débat terminé",
            description=(
                f"**{session.name_for('a')}** 🆚 **{session.name_for('b')}**\n"
                f"{session.turns} message(s) échangé(s) — {detail}."
            ),
            color=discord.Color.dark_grey(),
        )
        try:
            await session.channel.send(
                embed=embed, allowed_mentions=discord.AllowedMentions.none()
            )
        except (discord.HTTPException, discord.Forbidden):
            pass
        await self._disable_controller(session)

    async def _disable_controller(self, session: DebateSession) -> None:
        if session.controller is None:
            return
        try:
            await session.controller.edit(view=None)
        except asyncio.CancelledError:
            pass
        except Exception:
            pass

    def is_active(self, channel_id: int) -> bool:
        """Vrai si un débat tourne dans ce salon (utilisé par les autres cogs)."""
        return channel_id in self._sessions

    @staticmethod
    def _availability_warnings(*backends: str) -> list[str]:
        """Prévient le lanceur quand un modèle choisi est déjà indisponible.

        Sans ça, on croit lancer « Gemini vs Mistral » alors que les deux sont
        en quarantaine et que ce sont Groq/OpenRouter qui répondent en coulisses.
        """
        rows = {row["backend"]: row for row in AI_ENGINE.status("auto")}
        warnings: list[str] = []
        for backend in dict.fromkeys(backends):
            if not backend or backend == "auto":
                if not AI_ENGINE.can_answer("auto"):
                    warnings.append(
                        "⚠️ Aucun fournisseur IA n'est disponible pour Cocomu : "
                        "le débat risque de s'arrêter immédiatement."
                    )
                continue

            row = rows.get(backend)
            if row is None:
                continue
            label = row["label"]
            if not row["configured"]:
                warnings.append(
                    f"⚠️ **{label}** n'a pas de clé API : ses répliques viendront "
                    "d'un modèle de repli."
                )
            elif row["blocked_for"] > 0:
                warnings.append(
                    f"⚠️ **{label}** est en quarantaine encore "
                    f"{row['blocked_for']} s : ses répliques viendront d'un modèle "
                    "de repli."
                )
            elif not AI_ENGINE.can_answer(backend):
                warnings.append(
                    f"⚠️ Aucun modèle de repli n'est disponible pour **{label}** : "
                    "le débat peut échouer."
                )
        return warnings

    # ── Construction du contexte envoyé aux modèles ───────────────────────
    @staticmethod
    def _system_prompt(session: DebateSession, speaker: str) -> str:
        other = session.name_for("b" if speaker == "a" else "a")
        topic = (
            f"Le thème de départ choisi par l'humain est : « {session.topic} »."
            if session.topic
            else "Aucun thème n'est imposé : partez de ce que vous voulez."
        )

        if speaker == "a":
            return (
                GROQ_SYSTEM_PROMPT.strip()
                + _COCOMU_DEBATE_RULES.format(other=other, limit=MAX_TURN_CHARS)
                + f"\n\n{topic}\n"
            )
        return (
            _GUEST_DEBATE_PROMPT.format(
                label=session.name_for("b"), limit=MAX_TURN_CHARS
            )
            + f"\n{topic}\n"
        )

    @classmethod
    def _build_messages(cls, session: DebateSession, speaker: str) -> list[dict]:
        messages: list[dict] = [
            {"role": "system", "content": cls._system_prompt(session, speaker)}
        ]
        for entry in session.transcript[-MAX_CONTEXT_TURNS:]:
            is_self = entry["speaker"] == speaker
            text = entry["text"]
            if is_self:
                messages.append({"role": "assistant", "content": text})
            else:
                messages.append(
                    {"role": "user", "content": f"{entry['name']} : {text}"}
                )

        if not session.transcript:
            if session.topic:
                opener = (
                    f"Ouvre la conversation sur ce thème : « {session.topic} ». "
                    "Adresse-toi directement à l'autre IA."
                )
            else:
                opener = (
                    "Ouvre la conversation comme tu veux, sur n'importe quel sujet, "
                    "et adresse-toi directement à l'autre IA."
                )
            messages.append({"role": "user", "content": opener})
        return messages

    # ── Boucle de discussion ──────────────────────────────────────────────
    async def _run_debate(self, session: DebateSession) -> None:
        speaker = "a"
        try:
            while not session.stop.is_set():
                limit = session.max_turns or MAX_SAFETY_TURNS
                if session.turns >= limit:
                    if session.max_turns:
                        reason = f"{limit} message(s) demandé(s) atteint(s)"
                    else:
                        reason = (
                            f"limite de sécurité de {MAX_SAFETY_TURNS} messages atteinte"
                        )
                    self._stop_session(session, reason=reason)
                    return

                backend = session.backend_a if speaker == "a" else session.backend_b
                name = session.name_for(speaker)
                messages = self._build_messages(session, speaker)

                try:
                    reply = await AI_ENGINE.generate(
                        messages,
                        selected=backend,
                        max_tokens=MAX_TURN_CHARS,
                        temperature=0.9,
                        purpose="chat",
                    )
                except AllBackendsFailed as exc:
                    embed = discord.Embed(
                        title=f"⚠️ {name} n'a pas pu répondre",
                        description=exc.friendly_message(purpose="chat")[:3900],
                        color=discord.Color.red(),
                    )
                    try:
                        await session.channel.send(
                            embed=embed,
                            allowed_mentions=discord.AllowedMentions.none(),
                        )
                    except (discord.HTTPException, discord.Forbidden):
                        pass
                    self._stop_session(session, reason="un modèle a échoué")
                    return

                other_name = session.name_for("b" if speaker == "a" else "a")
                text = _strip_speaker_prefix(reply.text, (name, other_name))
                guild = getattr(session.channel, "guild", None)
                if guild is not None:
                    guild_emojis = {
                        emoji.name: (
                            f"<{'a' if emoji.animated else ''}:{emoji.name}:{emoji.id}>"
                        )
                        for emoji in guild.emojis
                    }
                    text = ensure_server_custom_emoji(text, guild_emojis)
                    text = render_bare_emoji_list(text, guild_emojis)
                if speaker == "a":
                    text = ensure_bellobot_love(text)
                if not text:
                    self._stop_session(session, reason="réponse vide d'un modèle")
                    return

                session.transcript.append(
                    {"speaker": speaker, "name": name, "text": text}
                )
                session.turns += 1

                await self._send_turn(session, speaker, reply, text)
                speaker = "b" if speaker == "a" else "a"

                try:
                    await asyncio.sleep(TURN_DELAY_SECONDS)
                except asyncio.CancelledError:
                    raise
        except asyncio.CancelledError:
            # Arrêt demandé : l'annonce est déjà envoyée par _stop_session.
            pass
        except Exception:
            logger.exception("Erreur inattendue pendant un débat IA")
            self._stop_session(session, reason="erreur inattendue")
        finally:
            if self._sessions.get(session.channel.id) is session:
                self._sessions.pop(session.channel.id, None)
            await self._disable_controller(session)

    async def _send_turn(
        self,
        session: DebateSession,
        speaker: str,
        reply,
        text: str,
    ) -> None:
        name = session.name_for(speaker)
        color = EMBED_COLOR if speaker == "a" else 0x57F287
        description = text.strip()
        if len(description) > 3900:
            description = description[:3890] + "…"

        footer = f"Débat IA · message {session.turns}"
        if reply.fallback:
            footer += f" · repli sur {reply.label}"
        else:
            footer += f" · {reply.label}"

        # Si le modèle choisi n'a pas pu répondre, on affiche le vrai nom de
        # celui qui a pris le relais : « Gemini → Groq », pas juste « Gemini ».
        display_name = name
        if reply.fallback and reply.backend:
            display_name = f"{name} → {backend_label(reply.backend)}"

        embed = discord.Embed(
            description=description,
            color=color,
        )
        embed.set_author(name=display_name)
        embed.set_footer(text=footer)

        try:
            await session.channel.send(
                embed=embed, allowed_mentions=discord.AllowedMentions.none()
            )
        except (discord.HTTPException, discord.Forbidden):
            logger.warning("Impossible d'envoyer un message du débat IA", exc_info=True)

    # ── Détection de l'arrêt en langage naturel ───────────────────────────
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None:
            return
        session = self._sessions.get(message.channel.id)
        if session is None:
            return
        content = message.content or ""
        if not _STOP_RE.search(content):
            return

        self._stop_session(session, by=message.author)
        try:
            await message.reply(
                "🛑 Débat arrêté.",
                allowed_mentions=discord.AllowedMentions.none(),
                delete_after=15,
            )
        except (discord.HTTPException, discord.Forbidden):
            pass

    # ── Commande /debat ───────────────────────────────────────────────────
    @app_commands.command(
        name="debat",
        description="Faire dialoguer deux IA ensemble jusqu'à ce qu'on leur dise stop",
    )
    @app_commands.describe(
        modele_1="Première IA (auto = Cocomu, le backend du serveur)",
        modele_2="Deuxième IA",
        sujet="Sujet de départ (facultatif : elles parlent de tout et n'importe quoi)",
        tours="Nombre de messages avant arrêt automatique (0 = jusqu'à « stop »)",
    )
    @app_commands.choices(modele_1=_MODEL_CHOICES, modele_2=_GUEST_CHOICES)
    async def debat(
        self,
        interaction: discord.Interaction,
        modele_1: str = "auto",
        modele_2: str = "gemini",
        sujet: str = "",
        tours: app_commands.Range[int, 0, MAX_SAFETY_TURNS] = 0,
    ) -> None:
        if interaction.guild is None or interaction.channel is None:
            await interaction.response.send_message(
                "❌ Cette commande doit être utilisée dans un serveur.", ephemeral=True
            )
            return

        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message(
                "❌ Utilise cette commande dans un salon textuel.", ephemeral=True
            )
            return

        if modele_1 != "auto" and modele_1 == modele_2:
            await interaction.response.send_message(
                "❌ Choisis deux modèles différents (ou laisse `modele_1` sur auto).",
                ephemeral=True,
            )
            return

        existing = self._sessions.get(channel.id)
        if existing is not None:
            await interaction.response.send_message(
                "⚠️ Un débat est déjà en cours dans ce salon. "
                "Dis « stop » ou clique sur le bouton pour l'arrêter.",
                ephemeral=True,
            )
            return

        sujet = (sujet or "").strip()[:500]

        session = DebateSession(
            channel=channel,
            guild_id=interaction.guild_id or 0,
            backend_a=modele_1,
            backend_b=modele_2,
            topic=sujet,
            max_turns=tours,
            initiator_id=interaction.user.id,
        )
        self._sessions[channel.id] = session

        name_a = session.name_for("a")
        name_b = session.name_for("b")
        topic_line = (
            f"**Thème :** {sujet}\n\n" if sujet else "**Thème :** libre, absolument tout.\n\n"
        )
        target = (
            f"jusqu'à **{tours}** messages"
            if tours
            else f"jusqu'à ce que quelqu'un dise « stop » (max {MAX_SAFETY_TURNS})"
        )
        embed = discord.Embed(
            title="💬 Débat IA",
            description=(
                f"**{name_a}** 🆚 **{name_b}**\n\n"
                f"{topic_line}"
                f"La conversation va durer {target}.\n"
                "Pour l'arrêter : écris **stop**, **arrêtez** ou clique sur le bouton ⏹️.\n"
                "Si un modèle est indisponible, un autre prend le relais "
                "(indiqué sous chaque message)."
            ),
            color=EMBED_COLOR,
        )
        embed.set_footer(text=f"Lancé par {interaction.user.display_name}")

        await interaction.response.send_message(
            embed=embed,
            view=StopDebateView(self, channel.id),
            allowed_mentions=discord.AllowedMentions.none(),
        )
        try:
            session.controller = await interaction.original_response()
        except discord.HTTPException:
            session.controller = None

        opener = f"🎙️ **{name_a}** ouvre la discussion…"
        warnings = self._availability_warnings(modele_1, modele_2)
        if warnings:
            opener = "\n".join(warnings) + "\n\n" + opener
        await interaction.followup.send(opener[:1900], ephemeral=True)
        session.task = asyncio.create_task(self._run_debate(session))


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(DebateCog(bot))
