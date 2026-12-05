"""Bot Discord multifonctionnel — point d'entrée.

Charge les cogs, synchronise les commandes slash et gère les erreurs
globales d'interaction.
"""
from __future__ import annotations

import asyncio
import logging
import os
import socket
import sys
import time
import traceback

import discord
from discord import app_commands
from discord.ext import commands

from config import TOKEN
from database import Database
from emergency import emergency_message, is_emergency
from webserver import WebServer
from voice_diagnostics import ensure_voice_support

_log_stream = logging.StreamHandler(sys.stdout)
# Console Windows (cp1252) : ne jamais planter sur un emoji dans un log.
_log_stream.setFormatter(
    logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
)
if hasattr(_log_stream.stream, "reconfigure"):
    try:
        _log_stream.stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[_log_stream],
)
logger = logging.getLogger("bot")


# Délai avant lequel une commande slash doit avoir répondu, sinon le watchdog
# la défère automatiquement (limite Discord : 3 s).
_WATCHDOG_DELAY = 2.5


class SingleInstanceLock:
    """Verrou anti-doublon : empêche deux instances du bot de tourner en même temps.

    Deux processus avec le même token se disputent la session Discord, ce qui
    provoque des déconnexions en boucle et des « n'a pas répondu à temps ».
    """

    def __init__(self, port: int) -> None:
        self._port = port
        self._sock: socket.socket | None = None

    def acquire(self) -> bool:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", self._port))
            sock.listen(1)
        except OSError:
            sock.close()
            return False
        self._sock = sock
        return True

    def release(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None


class MultifunctionBot(commands.Bot):
    """Bot principal : charge les cogs et expose la base de données."""

    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.members = True          # bienvenue, info membres
        intents.message_content = True  # anti-spam, XP
        intents.guilds = True
        intents.messages = True
        intents.reactions = True        # rôles-réactions bienvenue
        intents.voice_states = True
        intents.presences = True  # classement horaire des jeux Discord

        super().__init__(
            command_prefix="!",
            intents=intents,
            help_command=None,  # /help géré par un cog
        )
        self.db = Database()
        self.webserver: WebServer | None = None
        self._guild_commands_synced = False
        self.started_at = time.monotonic()
        self.tree.interaction_check = self._emergency_interaction_check
        self.add_check(self._emergency_command_check)

    async def on_interaction(self, interaction: discord.Interaction) -> None:
        """Lance le watchdog pour chaque commande slash reçue."""
        if interaction.type is discord.InteractionType.application_command:
            asyncio.create_task(self._interaction_watchdog(interaction))

    async def _interaction_watchdog(self, interaction: discord.Interaction) -> None:
        """Défère automatiquement une commande slash qui n'a pas répondu en 2,5 s.

        Sans cela, Discord affiche « COCOMU n'a pas répondu à temps » et la
        réponse de la commande est perdue (erreur 10062 Unknown interaction).
        """
        await asyncio.sleep(_WATCHDOG_DELAY)
        try:
            if interaction.response.is_done() or interaction.is_expired():
                return
            await interaction.response.defer()
            name = (interaction.data or {}).get("name", "?")
            logger.warning(
                "Commande /%s lente (> %.1fs) : déférée automatiquement pour éviter le timeout.",
                name,
                _WATCHDOG_DELAY,
            )
        except discord.HTTPException:
            pass
        except Exception:
            logger.exception("Erreur du watchdog d'interaction.")

    async def _emergency_command_check(self, ctx: commands.Context) -> bool:
        """En mode urgence, aucune commande classique n'est exécutée."""
        if not is_emergency():
            return True
        try:
            await ctx.send(emergency_message())
        except discord.HTTPException:
            pass
        return False

    async def _emergency_interaction_check(self, interaction: discord.Interaction) -> bool:
        """En mode urgence, aucune commande slash n'est exécutée."""
        if not is_emergency():
            return True
        message = emergency_message()
        try:
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
        except discord.HTTPException:
            pass
        return False

    async def setup_hook(self) -> None:
        """Chargement des cogs et synchronisation des commandes slash."""
        voice_state = ensure_voice_support()
        missing = [
            name
            for name in ("pynacl", "davey", "ffmpeg")
            if not voice_state.get(name)
        ]
        if missing:
            logger.warning(
                "Dépendances vocales manquantes (%s). "
                "Réinstallez les dépendances avec "
                "`python -m pip install -r requirements.txt --force-reinstall`, "
                "puis redémarrez le bot.",
                ", ".join(missing),
            )

        try:
            host = os.getenv("DASHBOARD_HOST", "127.0.0.1")
            port = int(os.getenv("DASHBOARD_PORT", "8080"))
            self.webserver = WebServer(self, host=host, port=port)
            await self.webserver.start()
        except Exception:
            logger.exception("Échec du démarrage du serveur web.")

        # Bot minimal : IA (Cocomu), diagnostic, bump et bienvenue.
        cogs = [
            "cogs.events",
            "cogs.aimemory",
            "cogs.aiask",
            "cogs.aiprofile",
            "cogs.debat",
            "cogs.lore",
            "cogs.meteo",
            "cogs.queteia",
            "cogs.radar",
            "cogs.capsules",
            "cogs.proces",
            "cogs.status",
            "cogs.bump",
            "cogs.welcome",
            "cogs.imagegen",
            "cogs.advent",
        ]
        for cog in cogs:
            try:
                await self.load_extension(cog)
                logger.info("Cog chargé : %s", cog)
            except Exception:
                logger.exception("Échec du chargement du cog %s", cog)

        # Synchronisation globale des commandes
        try:
            await self.tree.sync()
            logger.info("Commandes slash synchronisées globalement.")
        except Exception:
            logger.exception("Échec de la synchronisation globale.")


    async def on_ready(self) -> None:
        logger.info("Connecté en tant que %s (ID: %s)", self.user, self.user.id)
        logger.info("Sur %d serveur(s).", len(self.guilds))
        await self.change_presence(
            activity=discord.Activity(
                type=discord.ActivityType.watching, name="/help — /setup"
            )
        )

        # Une synchronisation globale peut mettre jusqu'à 1 heure à se propager
        # côté client Discord. On synchronise aussi par serveur pour que les
        # commandes (et leurs options) soient mises à jour immédiatement.
        if not self._guild_commands_synced:
            self._guild_commands_synced = True
            for guild in self.guilds:
                try:
                    await self.tree.sync(guild=guild)
                    logger.info("Commandes slash synchronisées sur %s.", guild.name)
                except Exception:
                    logger.exception(
                        "Échec de la synchronisation des commandes sur %s.", guild.name
                    )

    async def on_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        """Gestionnaire d'erreurs global pour les interactions slash."""
        if isinstance(error, app_commands.CommandOnCooldown):
            msg = f"⏳ Commande en cooldown. Réessayez dans {error.retry_after:.0f}s."
        elif isinstance(error, app_commands.MissingPermissions):
            msg = "⛔ Vous n'avez pas les permissions requises."
        elif isinstance(error, app_commands.BotMissingPermissions):
            msg = "⛔ Le bot n'a pas les permissions requises pour cette action."
        elif isinstance(error, app_commands.CheckFailure):
            msg = "⛔ Vous n'êtes pas autorisé à utiliser cette commande."
        elif isinstance(error, app_commands.CommandInvokeError):
            original = error.original
            if isinstance(original, discord.NotFound) and getattr(original, "code", None) == 10062:
                # Interaction déjà expirée côté Discord : rien à envoyer, on évite
                # seulement de polluer les logs avec une traceback inutile.
                logger.warning(
                    "Interaction expirée (>3 s) avant réponse pour %s.", interaction.command
                )
                return
            msg = "❌ Une erreur est survenue lors de l'exécution de la commande."
            logger.exception("Erreur dans %s", interaction.command)
            if not interaction.response.is_done():
                logger.error(traceback.format_exc())
        else:
            msg = "❌ Une erreur inattendue est survenue."
            logger.exception("Erreur inattendue")

        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except discord.HTTPException:
            pass

def _token_diagnostic() -> str:
    """Résumé sans secret du token chargé, pour les messages d'erreur."""
    try:
        import base64

        bot_id = base64.urlsafe_b64decode(TOKEN.split(".", 1)[0] + "==").decode("ascii")
    except Exception:
        bot_id = "inconnu"
    return f"longueur={len(TOKEN)}, ID bot={bot_id}"


async def main() -> int:
    lock_port = int(os.getenv("SINGLE_INSTANCE_PORT", "8123"))
    instance_lock = SingleInstanceLock(lock_port)
    if not instance_lock.acquire():
        logger.error(
            "Une autre instance du bot tourne déjà (verrou port %d). "
            "Deux instances avec le même token provoquent des déconnexions et des "
            "« n'a pas répondu à temps » : fermez l'ancienne avant de relancer.",
            lock_port,
        )
        return 1

    bot = MultifunctionBot()
    async with bot:
        try:
            await bot.start(TOKEN)
        except discord.LoginFailure:
            logger.error("Token Discord invalide ou révoqué (%s).", _token_diagnostic())
            logger.error(
                "Régénérez le token : Discord Developer Portal > votre application > "
                "Bot > Reset Token, puis remplacez DISCORD_TOKEN dans le fichier .env "
                "et redémarrez le bot."
            )
            return 1
        except discord.ConnectionClosed as exc:
            if exc.code == 4004:
                logger.error(
                    "Session Discord rejetée (code 4004) : token invalide/révoqué ou bot bloqué."
                )
                logger.error(
                    "Régénérez le token dans le fichier .env puis redémarrez le bot."
                )
                return 1
            raise
        finally:
            if bot.webserver:
                await bot.webserver.stop()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except KeyboardInterrupt:
        logger.info("Arrêt du bot demandé.")
