"""La météo du serveur : chaque matin, Cocomu annonce la météo de la communauté.

La « météo » est calculée à partir de l'activité réelle des dernières 24 h
(messages, participants, heure de pointe, jeux) et du ton des dernières
conversations avec Cocomu. L'IA transforme ces chiffres en bulletin météo
(ensoleillé 🌞, nuageux ☁️, orage ⛈️...) avec l'humeur du jour de Cocomu.

Commandes :
    /meteo config:  salon, activation, heure du bulletin (staff)
    /meteo:         afficher la météo du jour immédiatement
"""
from __future__ import annotations

import datetime
import logging

import discord
from discord import app_commands
from discord.ext import commands, tasks

from cogs.ai_helpers import AllBackendsFailed, cocomu_generate
from config import EMBED_COLOR, EMBED_COLOR_ERROR

logger = logging.getLogger("bot.meteo")

CHANNEL_KEY = "meteo_channel"
ENABLED_KEY = "meteo_enabled"
HOUR_KEY = "meteo_hour"
LAST_DATE_KEY = "meteo_last_date"

TONE_SAMPLE_LIMIT = 12
WEATHER_EMOJIS = ["🌞", "⛅", "☁️", "🌧️", "⛈️", "🌪️", "❄️"]


class MeteoCog(commands.Cog):
    """Bulletin météo quotidien du serveur."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.db = bot.db

    # ── Cycle de vie ─────────────────────────────────────────────────────
    async def cog_load(self) -> None:
        self._bulletin.start()

    async def cog_unload(self) -> None:
        self._bulletin.cancel()

    @tasks.loop(minutes=15)
    async def _bulletin(self) -> None:
        """Publie le bulletin sur chaque serveur configuré arrivé à l'heure dite."""
        now = datetime.datetime.now()
        today = now.strftime("%Y-%m-%d")
        for guild in list(self.bot.guilds):
            try:
                if str(self.db.get_config(guild.id, ENABLED_KEY, "false")).lower() != "true":
                    continue
                if str(self.db.get_config(guild.id, LAST_DATE_KEY, "")) == today:
                    continue
                raw = str(self.db.get_config(guild.id, CHANNEL_KEY, "") or "")
                if not raw.isdigit():
                    continue
                scheduled_hour = self._hour(guild.id)
                if now.hour < scheduled_hour:
                    continue
                channel = guild.get_channel_or_thread(int(raw))
                if not isinstance(channel, (discord.TextChannel, discord.Thread)):
                    continue
                self.db.set_config_immediate(guild.id, LAST_DATE_KEY, today)
                await self._publish(guild, channel)
            except Exception:
                logger.exception("Échec du bulletin météo sur %s", guild.id)

    @_bulletin.before_loop
    async def _before_bulletin(self) -> None:
        await self.bot.wait_until_ready()

    # ── Récolte et rédaction ─────────────────────────────────────────────
    def _hour(self, guild_id: int) -> int:
        raw = str(self.db.get_config(guild_id, HOUR_KEY, "") or "")
        try:
            return max(0, min(23, int(raw)))
        except ValueError:
            return 9

    def _collect_stats(self, guild: discord.Guild) -> dict:
        """Activité des dernières 24 h + ton des dernières conversations IA."""
        now = datetime.datetime.now().timestamp()
        since = now - 86400
        summary = self.db.get_activity_summary(guild.id, since, now)
        busy_hour_text = ""
        if summary["busiest_messages"] > 0:
            busy_dt = datetime.datetime.fromtimestamp(summary["busiest_bucket"])
            busy_hour_text = f"{busy_dt.strftime('%Hh')} ({summary['busiest_messages']} messages)"
        tone_lines: list[str] = []
        conv_rows = self.db.get_recent_conversation(guild.id, TONE_SAMPLE_LIMIT)
        for row in reversed(conv_rows):
            prefix = "Membre" if row["role"] == "user" else "Cocomu"
            tone_lines.append(f"{prefix} : {str(row['content'])[:200]}")
        return {
            "total_messages": summary["total_messages"],
            "speakers": summary["speakers"],
            "busiest_hour": busy_hour_text or "aucune",
            "tone_sample": "\n".join(tone_lines) or "(pas de conversation récente)",
        }

    def _fallback(self, stats: dict) -> str:
        if stats["total_messages"] >= 300:
            weather = "🌞 **Ensoleillé**"
            text = (
                f"Canicule de messages ({stats['total_messages']} en 24 h, "
                f"{stats['speakers']} participants) ! Le serveur bouillonne 🔥"
            )
        elif stats["total_messages"] >= 80:
            weather = "⛅ **Plutôt dégagé**"
            text = (
                f"Bonne brise d'activité ({stats['total_messages']} messages, "
                f"{stats['speakers']} participants). Rien à signaler ✨"
            )
        elif stats["total_messages"] >= 15:
            weather = "☁️ **Voilé**"
            text = (
                f"Ciel timide : {stats['total_messages']} messages seulement. "
                "Un petit message ne coûte rien 😏"
            )
        else:
            weather = "⛈️ **Tempête de silence**"
            text = (
                f"À peine {stats['total_messages']} messages en 24 h... "
                "Même les grillons font plus de bruit 🦗 Réveillez-vous !"
            )
        return f"{weather}\n\n{text}"

    async def _build_forecast(self, guild: discord.Guild, stats: dict) -> str:
        prompt = (
            "Rédige le bulletin météo du jour pour ce serveur Discord, comme si "
            "l'activité de la communauté était une météo. Choisis UNE condition "
            "parmi : Ensoleillé 🌞, Plutôt dégagé ⛅, Voilé ☁️, Averses 🌧️, Orage ⛈️, "
            "Tornade 🌪️, Polaire ❄️. Format attendu, en 3 à 5 lignes maximum :\n"
            "<emoji> **<Condition>**\n\n<2-3 phrases drôles et sarcastiques qui "
            "s'appuient UNIQUEMENT sur les statistiques ci-dessous, puis une "
            "dernière phrase « Humeur Cocomu : ... » qui décrit ton état d'esprit "
            "du jour.\n\nStatistiques des dernières 24 h :\n"
            f"- Total de messages : {stats['total_messages']}\n"
            f"- Participants actifs : {stats['speakers']}\n"
            f"- Heure de pointe : {stats['busiest_hour']}\n"
            f"Extrait des dernières conversations (pour le ton général) :\n"
            f"{stats['tone_sample']}"
        )
        try:
            text = await cocomu_generate(self.bot, guild, prompt, max_tokens=400)
            if text:
                return text[:1200]
        except AllBackendsFailed:
            logger.warning("Météo : IA indisponible, bulletin statistique.")
        except Exception:
            logger.exception("Météo : échec de génération IA, bulletin statistique.")
        return self._fallback(stats)

    async def _publish(self, guild: discord.Guild, channel) -> str:
        stats = self._collect_stats(guild)
        forecast = await self._build_forecast(guild, stats)
        embed = discord.Embed(
            title=f"🌤️ Météo de {guild.name} — {datetime.date.today().strftime('%d/%m')}",
            description=forecast,
            color=EMBED_COLOR,
        )
        embed.set_footer(text="Bulletin météo quotidien de Cocomu ☀️")
        await channel.send(embed=embed)
        return forecast

    # ── Commandes ────────────────────────────────────────────────────────
    meteo = app_commands.Group(name="meteo", description="La météo quotidienne du serveur")

    @meteo.command(name="config", description="Configurer la météo quotidienne")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.describe(
        salon="Salon où publier le bulletin (facultatif)",
        activer="Activer ou désactiver le bulletin automatique",
        heure="Heure du bulletin (0 à 23, 9 par défaut)",
    )
    async def config(
        self,
        interaction: discord.Interaction,
        salon: discord.TextChannel | None = None,
        activer: bool | None = None,
        heure: app_commands.Range[int, 0, 23] | None = None,
    ) -> None:
        guild_id = interaction.guild_id
        if salon is not None:
            self.db.set_config_immediate(guild_id, CHANNEL_KEY, str(salon.id))
        if activer is not None:
            self.db.set_config_immediate(guild_id, ENABLED_KEY, str(activer).lower())
        if heure is not None:
            self.db.set_config_immediate(guild_id, HOUR_KEY, str(heure))
        raw = str(self.db.get_config(guild_id, CHANNEL_KEY, "") or "")
        channel_text = f"<#{raw}>" if raw.isdigit() else "*non configuré*"
        enabled = str(self.db.get_config(guild_id, ENABLED_KEY, "false")).lower() == "true"
        await interaction.response.send_message(
            "🌤️ Météo configurée :\n"
            f"• Salon : {channel_text}\n"
            f"• Bulletin automatique : {'activé ✅' if enabled else 'désactivé'}\n"
            f"• Heure : **{self._hour(guild_id)}h**",
            ephemeral=True,
        )

    @meteo.command(name="bulletin", description="Afficher la météo du jour tout de suite")
    @app_commands.guild_only()
    async def bulletin(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        try:
            await self._publish(interaction.guild, interaction.channel)
        except Exception:
            logger.exception("Échec de publication météo")
            await interaction.followup.send(
                embed=discord.Embed(
                    description="⛈️ Impossible de rédiger la météo pour le moment.",
                    color=EMBED_COLOR_ERROR,
                )
            )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(MeteoCog(bot))
