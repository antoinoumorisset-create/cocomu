"""Quêtes auto-générées par l'IA : des quêtes basées sur la vraie vie du serveur.

Régulièrement (ou à la demande du staff), Cocomu observe l'activité récente
(top causeurs, bumps, nouveaux membres) et invente une quête contextuelle du
type « félicite 3 personnes qui ont aidé aujourd'hui ». La quête est créée
dans le système de quêtes classique : le membre la voit avec /quete liste, la
soumet avec /quete faire et le staff valide avec /quete-ok.

Commandes :
    /queteia generer:  générer une quête tout de suite (staff)
    /queteia config:   activation, fréquence, salon d'annonce, XP (staff)
"""
from __future__ import annotations

import logging
import random
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from cogs.ai_helpers import AllBackendsFailed, cocomu_generate
from config import EMBED_COLOR, EMBED_COLOR_ERROR, EMBED_COLOR_SUCCESS

logger = logging.getLogger("bot.queteia")

ENABLED_KEY = "queteia_enabled"
INTERVAL_KEY = "queteia_interval_days"
CHANNEL_KEY = "queteia_channel"
XP_KEY = "queteia_xp"
LAST_KEY = "queteia_last_at"

DEFAULT_INTERVAL_DAYS = 3
MIN_INTERVAL_HOURS = 12
MAX_QUESTS_ACTIVE_PER_MEMBER = 3
TOP_POOL = 8


class QueteIACog(commands.Cog):
    """Génération de quêtes contextuelles par l'IA de Cocomu."""

    queteia = app_commands.Group(
        name="queteia", description="Quêtes auto-générées par Cocomu"
    )

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.db = bot.db

    async def cog_load(self) -> None:
        self._auto.start()

    async def cog_unload(self) -> None:
        self._auto.cancel()

    # ── Cycle automatique ────────────────────────────────────────────────
    @tasks.loop(hours=1)
    async def _auto(self) -> None:
        now = time.time()
        for guild in list(self.bot.guilds):
            try:
                if str(self.db.get_config(guild.id, ENABLED_KEY, "false")).lower() != "true":
                    continue
                interval = self._interval_days(guild.id) * 86400
                last = float(str(self.db.get_config(guild.id, LAST_KEY, "0") or "0") or 0)
                if last and now - last < interval:
                    continue
                channel = self._announce_channel(guild)
                if channel is None:
                    continue
                self.db.set_config_immediate(guild.id, LAST_KEY, str(now))
                await self.generate_quest(guild, channel)
            except Exception:
                logger.exception("Échec du cycle de quêtes IA sur %s", guild.id)

    @_auto.before_loop
    async def _before_auto(self) -> None:
        await self.bot.wait_until_ready()

    # ── Aides ────────────────────────────────────────────────────────────
    def _interval_days(self, guild_id: int) -> int:
        raw = str(self.db.get_config(guild_id, INTERVAL_KEY, "") or "")
        try:
            days = int(raw)
        except ValueError:
            return DEFAULT_INTERVAL_DAYS
        return max(1, days)

    def _announce_channel(self, guild: discord.Guild) -> discord.TextChannel | None:
        raw = str(self.db.get_config(guild.id, CHANNEL_KEY, "") or "")
        if raw.isdigit():
            channel = guild.get_channel(int(raw))
            if isinstance(channel, discord.TextChannel):
                return channel
        return guild.system_channel

    def _pick_member(self, guild: discord.Guild) -> discord.Member | None:
        """Un membre humain actif récent, avec peu de quêtes en cours."""
        since = time.time() - 7 * 86400
        totals = self.db.get_activity_totals(guild.id, since, time.time())
        candidates: list[discord.Member] = []
        for user_id, messages in totals.items():
            member = guild.get_member(user_id)
            if member is None or member.bot:
                continue
            active = self.db.get_active_quests(guild.id, user_id)
            pending = self.db.get_pending_quests(guild.id, user_id)
            if len(active) + len(pending) >= MAX_QUESTS_ACTIVE_PER_MEMBER:
                continue
            candidates.extend([member] * min(messages, TOP_POOL))
        return random.choice(candidates) if candidates else None

    def _activity_digest(self, guild: discord.Guild) -> str:
        since = time.time() - 7 * 86400
        totals = self.db.get_activity_totals(guild.id, since, time.time())
        top = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)[:5]
        lines = [f"- {guild.get_member(uid).display_name if guild.get_member(uid) else uid} : {count} messages"
                 for uid, count in top]
        return "\n".join(lines) if lines else "(serveur calme cette semaine)"

    async def generate_quest(
        self, guild: discord.Guild, channel: discord.TextChannel
    ) -> None:
        member = self._pick_member(guild)
        if member is None:
            logger.info("Quêtes IA : aucun membre éligible sur %s", guild.id)
            return
        xp = self._xp(guild.id)
        prompt = (
            "Invente UNE quête Discord amusante et bienveillante, adaptée à la "
            "vraie vie de ce serveur, à confier à un membre actif. La quête doit "
            "être réalisable sur Discord en quelques jours, sans quitter Discord, "
            "et faire du bien à la communauté (encourager, inclure, remercier, "
            "jouer...). Appuie-toi sur les statistiques ci-dessous sans les "
            "recopier telles quelles.\n"
            "Réponds EXACTEMENT en deux lignes :\n"
            "TITRE: <titre court, max 80 caractères, sans emoji>\n"
            "DESCRIPTION: <description de la quête, max 300 caractères>\n\n"
            f"Membre destinataire : {member.display_name}\n"
            f"Récompense : {xp} XP\n"
            "Activité récente du serveur :\n"
            + self._activity_digest(guild)
        )
        try:
            text = await cocomu_generate(self.bot, guild, prompt, max_tokens=300)
        except (AllBackendsFailed, Exception):
            logger.exception("Quêtes IA : génération impossible sur %s", guild.id)
            await channel.send(
                embed=discord.Embed(
                    description="🧭 Impossible de générer une quête pour le moment.",
                    color=EMBED_COLOR_ERROR,
                )
            )
            return

        title, description = self._parse(text)
        if not title or not description:
            logger.warning("Quêtes IA : format de réponse inattendu : %r", text[:200])
            return
        quest_id = self.db.create_quest(
            guild.id, member.id, title, description, xp, None, self.bot.user.id
        )
        embed = discord.Embed(
            title=f"🧭 Quête générée par Cocomu : {title}",
            description=description,
            color=EMBED_COLOR,
        )
        embed.add_field(name="Récompense", value=f"✨ {xp} XP")
        embed.set_footer(text=f"Quête #{quest_id} • /quete faire pour la soumettre")
        await channel.send(
            f"{member.mention}, Cocomu a une mission pour toi !",
            embed=embed,
            allowed_mentions=discord.AllowedMentions(
                users=[member], roles=False, everyone=False
            ),
        )
        logger.info("Quête IA #%s générée pour %s sur %s", quest_id, member.id, guild.id)

    @staticmethod
    def _parse(text: str) -> tuple[str, str]:
        title = description = ""
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.upper().startswith("TITRE:"):
                title = stripped.split(":", 1)[1].strip()[:100]
            elif stripped.upper().startswith("DESCRIPTION:"):
                description = stripped.split(":", 1)[1].strip()[:1000]
        return title, description

    def _xp(self, guild_id: int) -> int:
        raw = str(self.db.get_config(guild_id, XP_KEY, "") or "")
        try:
            return max(0, min(100000, int(raw)))
        except ValueError:
            return 100

    # ── Commandes ────────────────────────────────────────────────────────
    @queteia.command(name="generer", description="Générer une quête IA tout de suite")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    async def generer(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        channel = self._announce_channel(interaction.guild) or interaction.channel
        if not isinstance(channel, discord.TextChannel):
            channel = interaction.channel
        await self.generate_quest(interaction.guild, channel)
        await interaction.followup.send(
            "🧭 Quête générée (voir l'annonce ci-dessus).", ephemeral=True
        )

    @queteia.command(name="config", description="Configurer les quêtes auto-générées")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.describe(
        activer="Activer ou désactiver la génération automatique",
        salon="Salon où annoncer les quêtes générées (facultatif)",
        intervalle_jours="Fréquence de génération en jours (1 minimum, 3 par défaut)",
        xp="XP de récompense des quêtes générées (0 à 100 000)",
    )
    async def config(
        self,
        interaction: discord.Interaction,
        activer: bool | None = None,
        salon: discord.TextChannel | None = None,
        intervalle_jours: app_commands.Range[int, 1, 30] | None = None,
        xp: app_commands.Range[int, 0, 100000] | None = None,
    ) -> None:
        guild_id = interaction.guild_id
        if activer is not None:
            self.db.set_config_immediate(guild_id, ENABLED_KEY, str(activer).lower())
            if activer:
                self.db.set_config_immediate(guild_id, LAST_KEY, "0")
        if salon is not None:
            self.db.set_config_immediate(guild_id, CHANNEL_KEY, str(salon.id))
        if intervalle_jours is not None:
            self.db.set_config_immediate(guild_id, INTERVAL_KEY, str(intervalle_jours))
        if xp is not None:
            self.db.set_config_immediate(guild_id, XP_KEY, str(xp))
        raw = str(self.db.get_config(guild_id, CHANNEL_KEY, "") or "")
        channel_text = f"<#{raw}>" if raw.isdigit() else "salon système"
        enabled = str(self.db.get_config(guild_id, ENABLED_KEY, "false")).lower() == "true"
        await interaction.response.send_message(
            "🧭 Quêtes IA configurées :\n"
            f"• Génération auto : {'activée ✅' if enabled else 'désactivée'}\n"
            f"• Salon d'annonce : {channel_text}\n"
            f"• Fréquence : tous les {self._interval_days(guild_id)} jour(s)\n"
            f"• XP : {self._xp(guild_id)}",
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(QueteIACog(bot))
