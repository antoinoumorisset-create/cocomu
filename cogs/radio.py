"""Cog Radio : diffusion de webradios françaises en salon vocal.

`/radio` fait rejoindre le salon vocal choisi et diffuse une radio
sélectionnée (Fun Radio, NRJ, Voltage, Europe 2, RTL, Skyrock par défaut).
"""
from __future__ import annotations

import asyncio
import logging
import unicodedata

import discord
from discord import app_commands
from discord.ext import commands

from config import EMBED_COLOR
from voice_diagnostics import (
    ensure_voice_support,
    explain_voice_error,
    ffmpeg_executable,
)

logger = logging.getLogger("bot.radio")

RADIOS: dict[str, str] = {
    "Fun Radio": "http://icecast.funradio.fr/fun-1-44-128",
    "NRJ": "http://cdn.nrjaudio.fm/audio1/fr/30001/mp3_128.mp3",
    "Voltage": "http://start-voltage.ice.infomaniak.ch/start-voltage-high.mp3",
    "Europe 2": "http://europe2.lmn.fm/europe2.mp3",
    "RTL": "http://streaming.radio.rtl.fr/rtl-1-44-128",
    "Skyrock": "http://icecast.skyrock.net/s/natio_mp3_128k",
}

def _normalize(text: str) -> str:
    """Minuscule sans accents ni espaces superflus, pour comparer les noms."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    without_accents = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(without_accents.lower().split())


def _resolve_radio(name: str | None) -> str:
    """Retrouve le nom officiel d'une radio, ou Fun Radio par défaut."""
    if not name:
        return "Fun Radio"
    wanted = _normalize(name)
    compact = wanted.replace(" ", "")
    for radio_name in RADIOS:
        normalized = _normalize(radio_name)
        if normalized == wanted or normalized.replace(" ", "") == compact:
            return radio_name
    # Correspondance partielle : « skyrock » -> « Skyrock », « europe2 » -> « Europe 2 »
    for radio_name in RADIOS:
        normalized = _normalize(radio_name)
        if wanted and (wanted in normalized or compact in normalized.replace(" ", "")):
            return radio_name
    return "Fun Radio"


class Radio(commands.Cog):
    """Lecteur de webradios en vocal."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(
        name="radio",
        description="Fait rejoindre un salon vocal et diffuser une radio",
    )
    @app_commands.describe(
        salon="Salon vocal à rejoindre",
        radio="Radio à diffuser (Fun Radio par défaut)",
    )
    @app_commands.choices(
        radio=[
            app_commands.Choice(name="Fun Radio", value="Fun Radio"),
            app_commands.Choice(name="NRJ", value="NRJ"),
            app_commands.Choice(name="Voltage", value="Voltage"),
            app_commands.Choice(name="Europe 2", value="Europe 2"),
            app_commands.Choice(name="RTL", value="RTL"),
            app_commands.Choice(name="Skyrock", value="Skyrock"),
        ]
    )
    async def radio(
        self,
        interaction: discord.Interaction,
        salon: discord.VoiceChannel,
        radio: str = "Fun Radio",
    ) -> None:
        if interaction.guild is None:
            await interaction.response.send_message(
                "❌ Commande réservée aux serveurs.", ephemeral=True
            )
            return

        radio_name = _resolve_radio(radio)
        stream_url = RADIOS[radio_name]

        await interaction.response.defer()

        voice_client = interaction.guild.voice_client
        if voice_client and voice_client.is_playing():
            voice_client.stop()

        ensure_voice_support()
        ffmpeg = ffmpeg_executable()
        if not ffmpeg:
            await interaction.followup.send(
                "❌ ffmpeg est introuvable : le bot peut rejoindre le salon mais ne peut pas "
                "diffuser le son. Déposez `ffmpeg.exe` dans le dossier du bot (à côté de "
                "`main.py`) ou définissez la variable `FFMPEG_PATH`, puis redémarrez le bot.",
                ephemeral=True,
            )
            return

        try:
            if voice_client and voice_client.channel.id != salon.id:
                await voice_client.move_to(salon)
            elif not voice_client:
                voice_client = await salon.connect()
        except discord.Forbidden:
            await interaction.followup.send(
                "❌ Je n'ai pas la permission de rejoindre ce salon vocal.",
                ephemeral=True,
            )
            return
        except Exception as exc:
            logger.exception("Erreur connexion vocale radio")
            await interaction.followup.send(
                f"❌ Impossible de rejoindre ce salon vocal : {explain_voice_error(exc)}",
                ephemeral=True,
            )
            return

        def _after_play(error: BaseException | None) -> None:
            if error is None:
                return
            logger.error("Erreur de lecture radio %s : %s", radio_name, error)
            try:
                self.bot.loop.create_task(
                    interaction.followup.send(
                        f"❌ Lecture interrompue : {explain_voice_error(error)}",
                        ephemeral=True,
                    )
                )
            except Exception:
                pass

        try:
            source = discord.FFmpegPCMAudio(
                stream_url,
                executable=ffmpeg,
                before_options="-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
                options="-vn",
            )
            voice_client.play(source, after=_after_play)
        except Exception as exc:
            logger.exception("Erreur lecture radio %s", radio_name)
            await interaction.followup.send(
                f"❌ Erreur lors de la lecture de la radio : {explain_voice_error(exc)}",
                ephemeral=True,
            )
            return

        embed = discord.Embed(
            title="📻 Radio en cours",
            description=f"**{radio_name}** diffusé dans {salon.mention}",
            color=EMBED_COLOR,
        )
        embed.set_footer(
            text="Radios : " + " · ".join(RADIOS) + " — /radio pour changer"
        )
        await interaction.followup.send(embed=embed)

        # Vérification active : ffmpeg peut échouer dans le thread du lecteur
        # sans que l'exception remonte jusqu'ici.
        await asyncio.sleep(3)
        player = getattr(voice_client, "_player", None)
        player_error = getattr(player, "_current_error", None) if player else None
        me = getattr(interaction.guild, "me", None)
        voice_state = getattr(me, "voice", None)
        muted = bool(getattr(voice_state, "mute", False) or getattr(voice_state, "self_mute", False))
        state = getattr(voice_state, "self_deaf", False)
        logger.info(
            "Diagnostic radio %s : lecture=%s, pause=%s, mute=%s, sourd=%s, ffmpeg=%s, erreur=%s",
            radio_name,
            voice_client.is_playing(),
            voice_client.is_paused(),
            muted,
            state,
            ffmpeg,
            player_error,
        )
        if player_error is not None:
            await interaction.followup.send(
                f"❌ Le lecteur a échoué : {explain_voice_error(player_error)}",
                ephemeral=True,
            )
        elif muted or getattr(voice_state, "self_deaf", False):
            await interaction.followup.send(
                "❌ Le bot est **mute** ou **sourd** dans le salon vocal. "
                "Réactivez son micro manuellement, puis relancez /radio.",
                ephemeral=True,
            )
        elif not voice_client.is_playing():
            await interaction.followup.send(
                "❌ Le lecteur n'est pas en cours de lecture. Vérifiez le droit « Parler » "
                f"du bot sur ce salon. Détail technique : ffmpeg={ffmpeg}",
                ephemeral=True,
            )

    @app_commands.command(name="radio_stop", description="Arrête la radio et quitte le salon vocal")
    async def radio_stop(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message(
                "❌ Commande réservée aux serveurs.", ephemeral=True
            )
            return

        voice_client = guild.voice_client
        if voice_client is None or not voice_client.is_connected():
            await interaction.response.send_message(
                "ℹ️ Aucune radio n'est en cours sur ce serveur.", ephemeral=True
            )
            return

        if voice_client.is_playing() or voice_client.is_paused():
            voice_client.stop()
        await voice_client.disconnect(force=True)
        await interaction.response.send_message("⏹️ Radio arrêtée, le bot a quitté le salon vocal.")


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Radio(bot))
