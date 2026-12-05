"""Commande /status : état rapide de Cocomu."""
from __future__ import annotations

import time

import discord
from discord import app_commands
from discord.ext import commands

from cogs.ai_backends import backend_label
from cogs.ai_cooldown import AI_COOLDOWN_SECONDS
from config import AI_DEFAULT_BACKEND, EMBED_COLOR


def _format_duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


class Status(commands.Cog):
    """Diagnostic en une commande."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.started_at = time.monotonic()

    @app_commands.command(name="status", description="Voir l'état du bot et de l'IA")
    async def status(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)

        latency_ms = round((self.bot.latency or 0) * 1000)
        uptime = _format_duration(time.monotonic() - self.started_at)
        guild_id = interaction.guild_id or 0
        backend = self.bot.db.get_config(guild_id, "ai_backend", AI_DEFAULT_BACKEND)

        embed = discord.Embed(title="📊 Cocomu — statut", color=EMBED_COLOR)
        embed.add_field(name="Latence", value=f"{latency_ms} ms", inline=True)
        embed.add_field(name="Uptime", value=uptime, inline=True)
        embed.add_field(name="Serveurs", value=str(len(self.bot.guilds)), inline=True)
        embed.add_field(
            name="IA",
            value=f"{backend_label(str(backend))} • cooldown {AI_COOLDOWN_SECONDS}s",
            inline=False,
        )
        embed.set_footer(text="Bot minimal : IA uniquement")

        await interaction.followup.send(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Status(bot))
