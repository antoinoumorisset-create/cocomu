"""Le radar de décrochage : détecte les membres qui se font plus discrets.

Chaque jour, le bot compare l'activité des 7 derniers jours à celle des 7
jours d'avant. Les membres nettement moins actifs sont signalés au salon des
modérateurs avec des suggestions de « coup de pouce » (ping perso, rôle,
event). Chaque membre n'est signalé qu'une fois par semaine maximum.

Commandes :
    /radar verifier:  lancer une détection immédiatement (staff)
    /radar config:    salon de signalement et activation (staff)
"""
from __future__ import annotations

import json
import logging
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from config import EMBED_COLOR, EMBED_COLOR_SUCCESS, EMBED_COLOR_WARNING

logger = logging.getLogger("bot.radar")

CHANNEL_KEY = "radar_channel"
ENABLED_KEY = "radar_enabled"
PINGED_KEY = "radar_pinged"

MIN_PREVIOUS_MESSAGES = 20
DROP_RATIO = 0.3  # moins de 30 % de l'activité précédente
MAX_REPORTS = 10
PING_COOLDOWN_DAYS = 7
SUGGESTIONS = (
    "Un petit ping perso pour prendre des nouvelles 💬",
    "Un rôle ou une responsabilité qui lui ferait plaisir 🎖️",
    "Un event ou un mini-jeu où l'inviter explicitement 🎮",
    "Une quête sur mesure avec /quete attribuer 🧭",
)


class RadarCog(commands.Cog):
    """Détection des baisses d'activité individuelles."""

    radar = app_commands.Group(name="radar", description="Radar de décrochage des membres")

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.db = bot.db

    async def cog_load(self) -> None:
        self._daily.start()

    async def cog_unload(self) -> None:
        self._daily.cancel()

    @tasks.loop(hours=6)
    async def _daily(self) -> None:
        for guild in list(self.bot.guilds):
            try:
                if str(self.db.get_config(guild.id, ENABLED_KEY, "false")).lower() != "true":
                    continue
                raw = str(self.db.get_config(guild.id, CHANNEL_KEY, "") or "")
                if not raw.isdigit():
                    continue
                channel = guild.get_channel(int(raw))
                if not isinstance(channel, discord.TextChannel):
                    continue
                await self.check_guild(guild, channel)
            except Exception:
                logger.exception("Échec du radar de décrochage sur %s", guild.id)

    @_daily.before_loop
    async def _before_daily(self) -> None:
        await self.bot.wait_until_ready()

    # ── Détection ────────────────────────────────────────────────────────
    def _recently_pinged(self, guild_id: int) -> dict[str, float]:
        try:
            data = json.loads(str(self.db.get_config(guild_id, PINGED_KEY, "{}") or "{}"))
            if isinstance(data, dict):
                return {str(k): float(v) for k, v in data.items() if isinstance(v, (int, float))}
        except (json.JSONDecodeError, TypeError, ValueError):
            pass
        return {}

    def _remember_ping(self, guild_id: int, user_ids: list[int]) -> None:
        pings = self._recently_pinged(guild_id)
        now = time.time()
        cutoff = now - PING_COOLDOWN_DAYS * 86400
        pings = {uid: ts for uid, ts in pings.items() if ts >= cutoff}
        for uid in user_ids:
            pings[str(uid)] = now
        self.db.set_config_immediate(guild_id, PINGED_KEY, json.dumps(pings))

    async def check_guild(
        self, guild: discord.Guild, channel: discord.TextChannel
    ) -> int:
        """Détecte les décrochages et publie un signalement. Renvoie le nombre signalé."""
        now = time.time()
        current = self.db.get_activity_totals(guild.id, now - 7 * 86400, now)
        previous = self.db.get_activity_totals(guild.id, now - 14 * 86400, now - 7 * 86400)
        pings = self._recently_pinged(guild.id)
        cooldown = PING_COOLDOWN_DAYS * 86400

        fading: list[tuple[discord.Member, int, int]] = []
        for user_id, before in previous.items():
            if before < MIN_PREVIOUS_MESSAGES:
                continue
            member = guild.get_member(user_id)
            if member is None or member.bot:
                continue
            after = current.get(user_id, 0)
            if after >= before * DROP_RATIO:
                continue
            if now - pings.get(str(user_id), 0) < cooldown:
                continue
            fading.append((member, before, after))
        if not fading:
            return 0
        fading.sort(key=lambda item: item[1] - item[2], reverse=True)
        fading = fading[:MAX_REPORTS]

        lines = []
        for member, before, after in fading:
            lines.append(
                f"• **{member.display_name}** : {before} messages → {after} cette semaine"
            )
        embed = discord.Embed(
            title="📉 Radar de décrochage",
            description=(
                "Ces membres sont devenus bien plus discrets cette semaine. "
                "Un petit geste peut faire toute la différence :\n"
                + "\n".join(lines)
            ),
            color=EMBED_COLOR_WARNING,
        )
        embed.add_field(
            name="💡 Coups de pouce possibles",
            value="\n".join(f"- {s}" for s in SUGGESTIONS),
            inline=False,
        )
        embed.set_footer(text="Signalé une fois par semaine et par membre.")
        await channel.send(embed=embed)
        self._remember_ping(guild.id, [member.id for member, _, _ in fading])
        logger.info(
            "Radar : %d décrochage(s) signalé(s) sur %s", len(fading), guild.id
        )
        return len(fading)

    # ── Commandes ────────────────────────────────────────────────────────
    @radar.command(name="verifier", description="Lancer une détection tout de suite")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    async def verifier(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        count = await self.check_guild(interaction.guild, interaction.channel)
        if count:
            await interaction.followup.send(
                f"📉 {count} membre(s) en décrochage signalé(s) ci-dessus.",
                ephemeral=True,
            )
        else:
            await interaction.followup.send(
                embed=discord.Embed(
                    description="✅ Aucun décrochage détecté : tout le monde tient bon !",
                    color=EMBED_COLOR_SUCCESS,
                ),
                ephemeral=True,
            )

    @radar.command(name="config", description="Configurer le radar de décrochage")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.describe(
        salon="Salon où signaler les décrochages (facultatif)",
        activer="Activer ou désactiver la détection automatique",
    )
    async def config(
        self,
        interaction: discord.Interaction,
        salon: discord.TextChannel | None = None,
        activer: bool | None = None,
    ) -> None:
        guild_id = interaction.guild_id
        if salon is not None:
            self.db.set_config_immediate(guild_id, CHANNEL_KEY, str(salon.id))
        if activer is not None:
            self.db.set_config_immediate(guild_id, ENABLED_KEY, str(activer).lower())
            if activer:
                self.db.set_config_immediate(guild_id, PINGED_KEY, "{}")
        raw = str(self.db.get_config(guild_id, CHANNEL_KEY, "") or "")
        channel_text = f"<#{raw}>" if raw.isdigit() else "*non configuré*"
        enabled = str(self.db.get_config(guild_id, ENABLED_KEY, "false")).lower() == "true"
        await interaction.response.send_message(
            "📉 Radar de décrochage :\n"
            f"• Salon de signalement : {channel_text}\n"
            f"• Détection automatique : {'activée ✅' if enabled else 'désactivée'}",
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(RadarCog(bot))
