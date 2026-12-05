"""Envoi horaire des classements d'activité, de jeux et de messages."""
from __future__ import annotations

import datetime
import logging
import time
from typing import Any

import discord
from discord.ext import commands, tasks

from emergency import proactive_allowed

logger = logging.getLogger("bot.hourly_ranking")


class HourlyRanking(commands.Cog):
    """Publie chaque heure le top activité, jeux vidéo et messages du serveur."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.hourly_ranking_loop.start()

    def cog_unload(self) -> None:
        self.hourly_ranking_loop.cancel()

    @tasks.loop(hours=1)
    async def hourly_ranking_loop(self) -> None:
        if not proactive_allowed():
            return
        await self.publish_rankings()

    @hourly_ranking_loop.before_loop
    async def before_hourly_ranking_loop(self) -> None:
        await self.bot.wait_until_ready()

    @staticmethod
    def _member_name(guild: discord.Guild, user_id: int) -> str:
        member = guild.get_member(user_id) if hasattr(guild, "get_member") else None
        if member is not None:
            return str(getattr(member, "display_name", None) or getattr(member, "name", user_id))
        return f"Membre {user_id}"

    @staticmethod
    def _lines(
        guild: discord.Guild,
        rows: list[dict[str, Any]],
        value: Any,
        detail: Any,
    ) -> str:
        if not rows:
            return "Aucune activité enregistrée durant l’heure passée."
        return "\n".join(
            f"**{index}.** {HourlyRanking._member_name(guild, int(row['user_id']))} — "
            f"{value(row)}  \n{detail(row)}"
            for index, row in enumerate(rows, start=1)
        )

    def build_embed(
        self,
        guild: discord.Guild,
        ranking: dict[str, Any],
        bucket: int,
    ) -> discord.Embed:
        start = datetime.datetime.fromtimestamp(bucket, datetime.timezone.utc)
        end = start + datetime.timedelta(hours=1)
        period = f"{start:%d/%m à %H:%M} → {end:%H:%M} UTC"

        embed = discord.Embed(
            title="🏆 Classement horaire du serveur",
            description=f"Activité du {period}",
            color=0x9B59B6,
        )
        embed.add_field(
            name="⚡ Les plus actifs",
            value=self._lines(
                guild,
                ranking.get("active", []),
                lambda row: f"**{row.get('score', 0)} pts**",
                lambda row: f"{row.get('messages', 0)} messages · {row.get('game_minutes', 0)} min de jeu",
            ),
            inline=False,
        )
        embed.add_field(
            name="🎮 Ceux qui jouent le plus",
            value=self._lines(
                guild,
                ranking.get("games", []),
                lambda row: f"**{row.get('game_minutes', 0)} min**",
                lambda row: ", ".join(row.get("games") or []) or "Jeu Discord",
            ),
            inline=False,
        )
        embed.add_field(
            name="💬 Ceux qui parlent le plus",
            value=self._lines(
                guild,
                ranking.get("messages", []),
                lambda row: f"**{row.get('messages', 0)} messages**",
                lambda row: f"{row.get('game_minutes', 0)} min de jeu",
            ),
            inline=False,
        )
        embed.set_footer(
            text="Score d’activité = messages + minutes passées sur un statut « En train de jouer »."
        )
        embed.timestamp = datetime.datetime.now(datetime.timezone.utc)
        return embed

    async def publish_rankings(self, now: float | None = None) -> int:
        """Envoie les classements de l'heure passée dans chaque serveur configuré."""
        bucket = self.bot.db.hour_bucket(now) - 3600
        sent = 0

        for guild in list(getattr(self.bot, "guilds", []) or []):
            enabled = str(
                self.bot.db.get_config(guild.id, "hourly_ranking_enabled", "false")
            ).strip().lower() in {"true", "1", "yes", "on"}
            if not enabled:
                continue

            channel_id = str(
                self.bot.db.get_config(guild.id, "hourly_ranking_channel_id", "") or ""
            ).strip()
            if not channel_id.isdigit():
                continue

            channel = guild.get_channel(int(channel_id))
            if channel is None:
                try:
                    channel = await guild.fetch_channel(int(channel_id))
                except (discord.HTTPException, discord.Forbidden):
                    logger.warning("Salon de classement %s introuvable sur %s", channel_id, guild.id)
                    continue

            ranking = self.bot.db.get_hourly_ranking(guild.id, bucket, 5)
            embed = self.build_embed(guild, ranking, bucket)
            try:
                await channel.send(
                    embed=embed,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                sent += 1
            except (discord.HTTPException, discord.Forbidden):
                logger.exception("Envoi du classement horaire impossible sur %s", guild.id)

        try:
            self.bot.db.prune_hourly_activity()
        except Exception:
            logger.exception("Nettoyage de l'historique de classement impossible")
        return sent


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(HourlyRanking(bot))
