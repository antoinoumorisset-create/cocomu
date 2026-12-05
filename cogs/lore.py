"""Lore collectif : la mémoire du serveur co-construite et votée par les membres.

Les membres proposent des faits sur le serveur (« le vrai nom de X, c'est Y »,
« la blague récurrente, c'est Z »). Chaque proposition est publiée avec des
réactions 👍 / 👎. Quand le score net atteint le seuil configuré (ou après la
durée de vote), le fait devient canon et est injecté dans la mémoire IA
(`ai_memory_facts`) : Cocomu s'en souvient vraiment.

Commandes :
    /lore proposer fait:      proposer un fait
    /lore livre:              lire le lore validé
    /lore en-attente:         lister les propositions (staff)
    /lore valider id:         forcer la validation (staff)
    /lore rejeter id:         forcer le rejet (staff)
    /lore supprimer id:       retirer un fait du lore et de la mémoire IA (staff)
    /lore config:             salon de publication et seuil de votes (staff)
"""
from __future__ import annotations

import json
import logging
import time
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands, tasks

from config import EMBED_COLOR, EMBED_COLOR_ERROR, EMBED_COLOR_SUCCESS

logger = logging.getLogger("bot.lore")

FACTS_KEY = "ai_memory_facts"
MAX_FACTS = 100
DEFAULT_THRESHOLD = 5
MAX_THRESHOLD = 50
VOTE_DURATION_HOURS = 48
MAX_PENDING_PER_MEMBER = 3
BOOK_PAGE_SIZE = 8

UPVOTE = "👍"
DOWNVOTE = "👎"


class LoreBookView(discord.ui.View):
    """Livre paginé du lore validé (navigation partagée)."""

    def __init__(self, cog: "LoreCog", guild: Optional[discord.Guild], entries: list) -> None:
        super().__init__(timeout=180)
        self.cog = cog
        self.guild = guild
        self.entries = list(entries)
        self.page = 0
        self.pages = max(1, (len(self.entries) + BOOK_PAGE_SIZE - 1) // BOOK_PAGE_SIZE)
        self._render()

    def _render(self) -> None:
        self.clear_items()
        if self.pages > 1:
            previous = discord.ui.Button(
                label="◀ Précédent",
                style=discord.ButtonStyle.secondary,
                disabled=self.page <= 0,
            )
            following = discord.ui.Button(
                label="Suivant ▶",
                style=discord.ButtonStyle.secondary,
                disabled=self.page >= self.pages - 1,
            )
            previous.callback = self._previous
            following.callback = self._next
            self.add_item(previous)
            self.add_item(following)
        self.embed = self.cog._book_embed(self.guild, self.entries, self.page)

    async def _previous(self, interaction: discord.Interaction) -> None:
        if self.page > 0:
            self.page -= 1
            self._render()
        await interaction.response.edit_message(embed=self.embed, view=self)

    async def _next(self, interaction: discord.Interaction) -> None:
        if self.page < self.pages - 1:
            self.page += 1
            self._render()
        await interaction.response.edit_message(embed=self.embed, view=self)


class LoreCog(commands.Cog):
    """Mémoire collective votée : propositions, votes et injection dans l'IA."""

    lore = app_commands.Group(name="lore", description="Mémoire collective du serveur, votée par les membres")

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.db = bot.db

    # ── Cycle de vie ─────────────────────────────────────────────────────
    async def cog_load(self) -> None:
        self._expire_pending.start()

    async def cog_unload(self) -> None:
        self._expire_pending.cancel()

    @tasks.loop(minutes=10)
    async def _expire_pending(self) -> None:
        """Tranche les propositions dont la fenêtre de vote est écoulée."""
        cutoff = time.time() - VOTE_DURATION_HOURS * 3600
        try:
            entries = self.db.get_expired_lore(cutoff)
        except Exception:
            logger.exception("Lecture des propositions de lore expirées impossible")
            return
        for entry in entries:
            try:
                up, down = self.db.count_lore_votes(int(entry["id"]))
                if up > down:
                    ok, _ = self._promote(entry)
                    if not ok:
                        # Mémoire pleine : on garde la proposition ouverte pour
                        # qu'un admin puisse faire de la place puis la valider.
                        continue
                else:
                    self.db.decide_lore_entry(int(entry["id"]), "rejected")
                await self._refresh_message(int(entry["id"]))
            except Exception:
                logger.exception("Échec de l'expiration de la proposition #%s", entry["id"])

    @_expire_pending.before_loop
    async def _before_expire_pending(self) -> None:
        await self.bot.wait_until_ready()

    # ── Mémoire IA (ai_memory_facts) ─────────────────────────────────────
    def _get_facts(self, guild_id: int) -> list[str]:
        raw = self.db.get_config(guild_id, FACTS_KEY, "[]")
        try:
            facts = json.loads(raw) if isinstance(raw, str) else raw
        except (json.JSONDecodeError, TypeError):
            facts = []
        return [fact for fact in facts if isinstance(fact, str)] if isinstance(facts, list) else []

    def _save_facts(self, guild_id: int, facts: list[str]) -> None:
        # Écriture immédiate : le site lit la base directement et l'IA doit voir
        # le fait dès la validation, même en cas de redémarrage juste après.
        self.db.set_config_immediate(guild_id, FACTS_KEY, json.dumps(facts, ensure_ascii=False))

    def _promote(self, entry) -> tuple[bool, str]:
        """Ajoute le fait à la mémoire IA puis le marque canon."""
        guild_id = int(entry["guild_id"])
        content = str(entry["content"]).strip()
        facts = self._get_facts(guild_id)
        if content not in facts:
            if len(facts) >= MAX_FACTS:
                return False, (
                    f"La mémoire IA est pleine ({MAX_FACTS} faits). "
                    "Supprime un lore existant avec `/lore supprimer` avant de valider."
                )
            facts.append(content)
            self._save_facts(guild_id, facts)
        self.db.decide_lore_entry(int(entry["id"]), "canon")
        return True, content

    def _remove_fact(self, guild_id: int, content: str) -> bool:
        facts = self._get_facts(guild_id)
        remaining = [fact for fact in facts if fact != content]
        if len(remaining) == len(facts):
            return False
        self._save_facts(guild_id, remaining)
        return True

    # ── Configuration ────────────────────────────────────────────────────
    def _threshold(self, guild_id: int) -> int:
        raw = self.db.get_config(guild_id, "lore_threshold", DEFAULT_THRESHOLD)
        try:
            return max(1, min(MAX_THRESHOLD, int(raw)))
        except (TypeError, ValueError):
            return DEFAULT_THRESHOLD

    def _target_channel(self, interaction: discord.Interaction) -> Optional[discord.TextChannel]:
        raw = self.db.get_config(interaction.guild_id, "lore_channel", "")
        if str(raw).isdigit() and interaction.guild is not None:
            channel = interaction.guild.get_channel(int(raw))
            if isinstance(channel, discord.TextChannel):
                return channel
        channel = interaction.channel
        return channel if isinstance(channel, discord.TextChannel) else None

    # ── Embeds ───────────────────────────────────────────────────────────
    def _proposal_embed(
        self, entry, up: int, down: int, threshold: int
    ) -> discord.Embed:
        status = str(entry["status"])
        content = str(entry["content"])
        if status == "canon":
            title = "✅ Lore validé"
            body = "Cocomu a mémorisé ce fait pour de bon."
            color = EMBED_COLOR_SUCCESS
        elif status == "rejected":
            title = "❌ Proposition rejetée"
            body = "La communauté n'a pas retenu cette proposition."
            color = EMBED_COLOR_ERROR
        else:
            title = "🗳️ Proposition de lore"
            body = (
                f"**{up}** 👍 · **{down}** 👎 — il faut **{threshold}** voix nettes "
                f"(ou une majorité à la fin des {VOTE_DURATION_HOURS} h de vote)."
            )
            color = EMBED_COLOR
        embed = discord.Embed(title=title, description=f"> {content}", color=color)
        embed.add_field(name="Auteur", value=f"<@{entry['author_id']}>", inline=True)
        embed.add_field(name="Statut", value=body, inline=True)
        embed.set_footer(text=f"Proposition #{entry['id']}")
        return embed

    def _book_embed(
        self, guild: Optional[discord.Guild], entries: list, page: int
    ) -> discord.Embed:
        pages = max(1, (len(entries) + BOOK_PAGE_SIZE - 1) // BOOK_PAGE_SIZE)
        start = page * BOOK_PAGE_SIZE
        chunk = entries[start : start + BOOK_PAGE_SIZE]
        if chunk:
            description = "\n".join(
                f"**{start + index + 1}.** {entry['content']}"
                for index, entry in enumerate(chunk)
            )
        else:
            description = (
                "Aucun lore validé pour l'instant.\n"
                "Lance la mémoire collective avec `/lore proposer` !"
            )
        embed = discord.Embed(
            title=f"📖 Lore de {guild.name if guild else 'ce serveur'}",
            description=description[:4000],
            color=EMBED_COLOR,
        )
        embed.set_footer(text=f"Page {page + 1}/{pages} • {len(entries)} fait(s) canon")
        return embed

    # ── Messages de vote ─────────────────────────────────────────────────
    async def _fetch_vote_message(self, entry) -> Optional[discord.Message]:
        channel_id = entry["channel_id"]
        message_id = entry["message_id"]
        if not channel_id or not message_id:
            return None
        channel = self.bot.get_channel(int(channel_id))
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(int(channel_id))
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                return None
        try:
            return await channel.fetch_message(int(message_id))
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return None

    async def _refresh_message(self, entry_id: int) -> None:
        entry = self.db.get_lore_entry(entry_id)
        if entry is None:
            return
        message = await self._fetch_vote_message(entry)
        if message is None:
            return
        up, down = self.db.count_lore_votes(entry_id)
        try:
            await message.edit(
                embed=self._proposal_embed(entry, up, down, self._threshold(int(entry["guild_id"])))
            )
        except discord.HTTPException:
            pass

    async def _mark_removed(self, entry) -> None:
        message = await self._fetch_vote_message(entry)
        if message is None:
            return
        embed = discord.Embed(
            title="🗑️ Lore retiré",
            description=f"> {entry['content']}",
            color=EMBED_COLOR_ERROR,
        )
        try:
            await message.edit(embed=embed)
        except discord.HTTPException:
            pass

    # ── Décision ─────────────────────────────────────────────────────────
    async def _evaluate(self, entry_id: int) -> None:
        entry = self.db.get_lore_entry(entry_id)
        if entry is None or entry["status"] != "proposed":
            return
        up, down = self.db.count_lore_votes(entry_id)
        threshold = self._threshold(int(entry["guild_id"]))
        if up - down >= threshold:
            ok, _ = self._promote(entry)
            if ok:
                await self._refresh_message(entry_id)
            else:
                # Mémoire pleine : on rafraîchit quand même pour afficher les votes.
                await self._refresh_message(entry_id)
        elif down - up >= threshold:
            self.db.decide_lore_entry(entry_id, "rejected")
            await self._refresh_message(entry_id)
        else:
            await self._refresh_message(entry_id)

    # ── Écoute des votes ─────────────────────────────────────────────────
    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent) -> None:
        await self._handle_reaction(payload, added=True)

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent) -> None:
        await self._handle_reaction(payload, added=False)

    async def _handle_reaction(
        self, payload: discord.RawReactionActionEvent, added: bool
    ) -> None:
        if self.bot.user is not None and payload.user_id == self.bot.user.id:
            return
        emoji = str(payload.emoji)
        if emoji not in (UPVOTE, DOWNVOTE):
            return
        entry = self.db.get_lore_entry_by_message(payload.message_id)
        if entry is None or entry["status"] != "proposed":
            return
        if added and payload.member is not None and payload.member.bot:
            return
        entry_id = int(entry["id"])
        value = 1 if emoji == UPVOTE else -1
        try:
            if added:
                self.db.set_lore_vote(entry_id, payload.user_id, value)
            else:
                self.db.remove_lore_vote(entry_id, payload.user_id, value)
            await self._evaluate(entry_id)
        except Exception:
            logger.exception("Échec du traitement d'un vote de lore")

    # ── Commandes ────────────────────────────────────────────────────────
    @lore.command(name="proposer", description="Proposer un fait à la mémoire collective du serveur")
    @app_commands.guild_only()
    @app_commands.describe(fait="Le fait à faire valider par la communauté (5 à 300 caractères)")
    async def proposer(self, interaction: discord.Interaction, fait: str) -> None:
        content = " ".join(fait.split()).strip()
        if len(content) < 5 or len(content) > 300:
            await interaction.response.send_message(
                "❌ Le fait doit contenir entre 5 et 300 caractères.", ephemeral=True
            )
            return
        guild_id = interaction.guild_id
        existing = self.db.find_lore_content(guild_id, content)
        if existing is not None:
            state = "validé" if existing["status"] == "canon" else "déjà proposé"
            await interaction.response.send_message(
                f"ℹ️ Ce fait est **{state}** (proposition #{existing['id']}).", ephemeral=True
            )
            return
        if self.db.count_pending_lore_by_author(guild_id, interaction.user.id) >= MAX_PENDING_PER_MEMBER:
            await interaction.response.send_message(
                f"⏳ Tu as déjà {MAX_PENDING_PER_MEMBER} propositions en attente. "
                "Attends qu'elles soient tranchées avant d'en ajouter.",
                ephemeral=True,
            )
            return

        channel = self._target_channel(interaction)
        entry_id = self.db.create_lore_entry(
            guild_id,
            interaction.user.id,
            content,
            channel.id if channel is not None else None,
        )
        entry = self.db.get_lore_entry(entry_id)
        embed = self._proposal_embed(entry, 0, 0, self._threshold(guild_id))
        send_in_place = channel is None or channel.id == interaction.channel_id

        try:
            if send_in_place:
                await interaction.response.send_message(embed=embed)
                message = await interaction.original_response()
            else:
                await interaction.response.defer(ephemeral=True)
                message = await channel.send(embed=embed)
        except (discord.Forbidden, discord.HTTPException):
            self.db.delete_lore_entry(entry_id)
            text = "❌ Je n'ai pas la permission d'envoyer la proposition ici."
            if interaction.response.is_done():
                await interaction.followup.send(text, ephemeral=True)
            else:
                await interaction.response.send_message(text, ephemeral=True)
            return

        self.db.set_lore_message(entry_id, message.id, message.channel.id)
        for emoji in (UPVOTE, DOWNVOTE):
            try:
                await message.add_reaction(emoji)
            except discord.HTTPException:
                pass
        if not send_in_place:
            await interaction.followup.send(
                f"🗳️ Proposition #{entry_id} publiée dans {channel.mention}.", ephemeral=True
            )

    @lore.command(name="livre", description="Afficher le lore validé du serveur")
    @app_commands.guild_only()
    async def livre(self, interaction: discord.Interaction) -> None:
        entries = self.db.get_canon_lore(interaction.guild_id)
        view = LoreBookView(self, interaction.guild, entries)
        await interaction.response.send_message(embed=view.embed, view=view)

    @lore.command(name="en-attente", description="Lister les propositions de lore en attente de votes")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_messages=True)
    async def en_attente(self, interaction: discord.Interaction) -> None:
        rows = self.db.get_pending_lore(interaction.guild_id)
        if not rows:
            await interaction.response.send_message(
                "✅ Aucune proposition en attente.", ephemeral=True
            )
            return
        lines: list[str] = []
        for row in rows[:20]:
            up, down = self.db.count_lore_votes(int(row["id"]))
            lines.append(
                f"**#{row['id']}** — {row['content'][:120]}\n"
                f"<@{row['author_id']}> · 👍 {up} / 👎 {down}"
            )
        embed = discord.Embed(
            title="🗳️ Propositions en attente",
            description="\n\n".join(lines)[:4000],
            color=EMBED_COLOR,
        )
        embed.set_footer(text="Valider : /lore valider • Rejeter : /lore rejeter")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @lore.command(name="valider", description="Valider une proposition et l'ajouter à la mémoire de Cocomu")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.describe(id="Identifiant de la proposition à valider")
    async def valider(self, interaction: discord.Interaction, id: app_commands.Range[int, 1]) -> None:
        await self._moderate(interaction, int(id), approve=True)

    @lore.command(name="rejeter", description="Rejeter une proposition de lore")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.describe(id="Identifiant de la proposition à rejeter")
    async def rejeter(self, interaction: discord.Interaction, id: app_commands.Range[int, 1]) -> None:
        await self._moderate(interaction, int(id), approve=False)

    async def _moderate(
        self, interaction: discord.Interaction, entry_id: int, approve: bool
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        entry = self.db.get_lore_entry(entry_id, interaction.guild_id)
        if entry is None:
            await interaction.followup.send(
                "❌ Proposition introuvable sur ce serveur.", ephemeral=True
            )
            return
        if entry["status"] != "proposed":
            await interaction.followup.send(
                f"ℹ️ Cette proposition est déjà **{entry['status']}**.", ephemeral=True
            )
            return
        if approve:
            ok, reason = self._promote(entry)
            if not ok:
                await interaction.followup.send(f"⚠️ {reason}", ephemeral=True)
                return
            text = f"✅ Proposition #{entry_id} validée et ajoutée à la mémoire de Cocomu."
        else:
            self.db.decide_lore_entry(entry_id, "rejected")
            text = f"❌ Proposition #{entry_id} rejetée."
        await self._refresh_message(entry_id)
        await interaction.followup.send(text, ephemeral=True)

    @lore.command(name="supprimer", description="Supprimer un lore et le retirer de la mémoire de Cocomu")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.describe(id="Identifiant du lore à supprimer")
    async def supprimer(self, interaction: discord.Interaction, id: app_commands.Range[int, 1]) -> None:
        await interaction.response.defer(ephemeral=True)
        entry = self.db.get_lore_entry(int(id), interaction.guild_id)
        if entry is None:
            await interaction.followup.send("❌ Lore introuvable sur ce serveur.", ephemeral=True)
            return
        was_canon = entry["status"] == "canon"
        removed_from_memory = False
        if was_canon:
            removed_from_memory = self._remove_fact(interaction.guild_id, str(entry["content"]))
        await self._mark_removed(entry)
        self.db.delete_lore_entry(int(id))
        suffix = (
            " et retiré de la mémoire de Cocomu"
            if was_canon and removed_from_memory
            else ""
        )
        await interaction.followup.send(f"🗑️ Lore #{id} supprimé{suffix}.", ephemeral=True)

    @lore.command(name="config", description="Configurer le salon et le seuil de votes du lore")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.describe(
        seuil="Voix nettes nécessaires pour trancher une proposition (1 à 50)",
        salon="Salon où publier les propositions (facultatif)",
        reinitialiser_salon="Revenir au salon courant pour les prochaines propositions",
    )
    async def config(
        self,
        interaction: discord.Interaction,
        seuil: int | None = None,
        salon: discord.TextChannel | None = None,
        reinitialiser_salon: bool = False,
    ) -> None:
        if seuil is not None:
            if seuil < 1 or seuil > MAX_THRESHOLD:
                await interaction.response.send_message(
                    f"❌ Le seuil doit être compris entre 1 et {MAX_THRESHOLD}.", ephemeral=True
                )
                return
            self.db.set_config_immediate(interaction.guild_id, "lore_threshold", str(seuil))
        if reinitialiser_salon:
            self.db.set_config_immediate(interaction.guild_id, "lore_channel", "")
        elif salon is not None:
            self.db.set_config_immediate(interaction.guild_id, "lore_channel", str(salon.id))

        if seuil is None:
            threshold_text = f"**{self._threshold(interaction.guild_id)}** (inchangé)"
        else:
            threshold_text = f"**{self._threshold(interaction.guild_id)}**"
        raw = self.db.get_config(interaction.guild_id, "lore_channel", "")
        channel_text = f"<#{raw}>" if str(raw).isdigit() else "salon courant"
        await interaction.response.send_message(
            f"✅ Lore configuré :\n"
            f"• Seuil de validation : {threshold_text} voix nettes\n"
            f"• Salon de publication : {channel_text}",
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(LoreCog(bot))
