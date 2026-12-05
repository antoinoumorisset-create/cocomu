"""Cog anti-raid : détection d'anomalies, verrouillage d'urgence, alertes."""
from __future__ import annotations

import logging
import time
from collections import defaultdict, deque
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands, tasks

from config import EMBED_COLOR, EMBED_COLOR_ERROR, EMBED_COLOR_SUCCESS, EMBED_COLOR_WARNING

logger = logging.getLogger("bot.antiraid")


class AntiRaidConfigModal(discord.ui.Modal, title="Configuration Anti-Raid"):
    def __init__(self, cog: "AntiRaid") -> None:
        super().__init__()
        self.cog = cog

        self.enabled = discord.ui.TextInput(
            label="Activé (true/false)", placeholder="true ou false", max_length=5, default="false", required=False
        )
        self.add_item(self.enabled)

        self.join_threshold = discord.ui.TextInput(
            label="Seuil d'arrivées (par fenêtre)", placeholder="Ex: 10", max_length=3, default="10", required=False
        )
        self.add_item(self.join_threshold)

        self.join_window = discord.ui.TextInput(
            label="Fenêtre de temps (secondes)", placeholder="Ex: 60", max_length=4, default="60", required=False
        )
        self.add_item(self.join_window)

        self.action = discord.ui.TextInput(
            label="Action (lockdown, verify, kick_new)", placeholder="lockdown", max_length=20, default="lockdown", required=False
        )
        self.add_item(self.action)

        self.account_age = discord.ui.TextInput(
            label="Âge minimum du compte (jours)", placeholder="Ex: 7", max_length=2, default="7", required=False
        )
        self.add_item(self.account_age)

        self.alert_channel = discord.ui.TextInput(
            label="Salon d'alertes (ID, optionnel)", placeholder="Ex: 123456789", max_length=20, required=False
        )
        self.add_item(self.alert_channel)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            enabled = self.enabled.value.strip().lower() in ("true", "1", "oui", "yes", "y")
            join_threshold = int(self.join_threshold.value.strip() or "10")
            join_window = int(self.join_window.value.strip() or "60")
            action = self.action.value.strip().lower() or "lockdown"
            if action not in ("lockdown", "verify", "kick_new"):
                await interaction.response.send_message("❌ Action invalide : lockdown, verify, kick_new", ephemeral=True)
                return
            account_age = int(self.account_age.value.strip() or "7")
            alert_channel = None
            if self.alert_channel.value.strip():
                try:
                    alert_channel = int(self.alert_channel.value.strip())
                except ValueError:
                    await interaction.response.send_message("❌ ID de salon invalide.", ephemeral=True)
                    return

            self.cog.db.set_antiraid_config(
                interaction.guild_id, enabled, join_threshold, join_window, action, account_age, alert_channel
            )

            status = "✅ activé" if enabled else "❌ désactivé"
            await interaction.response.send_message(
                f"🛡️ Anti-raid {status}\n"
                f"• Seuil: {join_threshold} arrivées / {join_window}s\n"
                f"• Action: {action}\n"
                f"• Âge min compte: {account_age} jours\n"
                f"• Salon alertes: {f'<#{alert_channel}>' if alert_channel else 'Aucun'}",
                ephemeral=True
            )
        except Exception as e:
            logger.exception("Erreur configuration anti-raid")
            await interaction.response.send_message(f"❌ Erreur : {e}", ephemeral=True)


class AntiRaidView(discord.ui.View):
    def __init__(self, cog: "AntiRaid") -> None:
        super().__init__(timeout=300)
        self.cog = cog

    @discord.ui.button(label="Configurer", style=discord.ButtonStyle.primary, emoji="⚙️", row=0)
    async def config(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(AntiRaidConfigModal(self.cog))

    @discord.ui.button(label="Verrouillage urgence", style=discord.ButtonStyle.danger, emoji="🔒", row=0)
    async def emergency_lock(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog._emergency_lockdown(interaction)

    @discord.ui.button(label="Déverrouiller", style=discord.ButtonStyle.success, emoji="🔓", row=0)
    async def emergency_unlock(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog._emergency_unlock(interaction)

    @discord.ui.button(label="Statut", style=discord.ButtonStyle.secondary, emoji="📊", row=1)
    async def status(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog._show_status(interaction)


class AntiRaid(commands.Cog):
    """Protection anti-raid avancée."""

    # Groupe unique pour rester sous la limite de 100 commandes slash.
    antiraid_group = app_commands.Group(
        name="antiraid", description="Protection anti-raid : configurer, verrouiller, statut"
    )

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.db = bot.db
        # Tracking des arrivées par serveur
        self._join_tracker: dict[int, deque] = defaultdict(deque)
        self._lockdown_active: set[int] = set()
        self._lockdown_previous_perms: dict[int, dict] = {}
        self.check_raid.start()

    def cog_unload(self) -> None:
        self.check_raid.cancel()

    @tasks.loop(seconds=10)
    async def check_raid(self) -> None:
        """Vérifie périodiquement les seuils de raid."""
        for guild in self.bot.guilds:
            config = self.db.get_antiraid_config(guild.id)
            if not config or not config["enabled"]:
                continue

            now = time.time()
            window = config["join_window"]
            threshold = config["join_threshold"]

            # Nettoyer les vieilles entrées
            joins = self._join_tracker[guild.id]
            while joins and now - joins[0] > window:
                joins.popleft()

            # Vérifier le seuil
            if len(joins) >= threshold and guild.id not in self._lockdown_active:
                logger.warning(f"Raid détecté sur {guild.id}: {len(joins)} arrivées en {window}s")
                await self._trigger_raid_response(guild, config, len(joins))

    @check_raid.before_loop
    async def before_check_raid(self) -> None:
        await self.bot.wait_until_ready()

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        """Enregistre l'arrivée pour la détection de raid."""
        self._join_tracker[member.guild.id].append(time.time())

    # ──────────────────────────────────────────────────────────────────────────
    # Commandes slash
    # ──────────────────────────────────────────────────────────────────────────

    @antiraid_group.command(name="configurer", description="Configurer la protection anti-raid")
    @app_commands.checks.has_permissions(administrator=True)
    async def antiraid(self, interaction: discord.Interaction) -> None:
        config = self.db.get_antiraid_config(interaction.guild_id)
        embed = discord.Embed(title="🛡️ Protection Anti-Raid", color=EMBED_COLOR)
        if config:
            embed.add_field(name="Statut", value="✅ Activé" if config["enabled"] else "❌ Désactivé", inline=True)
            embed.add_field(name="Seuil arrivées", value=f"{config['join_threshold']} / {config['join_window']}s", inline=True)
            embed.add_field(name="Action", value=config["action"], inline=True)
            embed.add_field(name="Âge min compte", value=f"{config['account_age']} jours", inline=True)
            embed.add_field(name="Salon alertes", value=f"<#{config['alert_channel']}>" if config["alert_channel"] else "Aucun", inline=True)
            embed.add_field(name="Verrouillage actif", value="🔴 OUI" if interaction.guild_id in self._lockdown_active else "🟢 NON", inline=True)
        else:
            embed.description = "Non configuré. Utilisez le bouton pour configurer."
        await interaction.response.send_message(embed=embed, view=AntiRaidView(self), ephemeral=True)

    @antiraid_group.command(name="lockdown", description="Activer le verrouillage d'urgence du serveur")
    @app_commands.describe(reason="Raison du verrouillage")
    @app_commands.checks.has_permissions(administrator=True)
    async def lockdown(self, interaction: discord.Interaction, reason: str = "Verrouillage d'urgence manuel") -> None:
        await self._emergency_lockdown(interaction, reason)

    @antiraid_group.command(name="unlockdown", description="Désactiver le verrouillage d'urgence")
    @app_commands.checks.has_permissions(administrator=True)
    async def unlockdown(self, interaction: discord.Interaction) -> None:
        await self._emergency_unlock(interaction)

    @antiraid_group.command(name="status", description="Voir le statut anti-raid et les arrivées récentes")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def antiraid_status(self, interaction: discord.Interaction) -> None:
        await self._show_status(interaction)

    # ──────────────────────────────────────────────────────────────────────────
    # Logique de verrouillage
    # ──────────────────────────────────────────────────────────────────────────

    async def _emergency_lockdown(self, interaction: discord.Interaction, reason: str = "Verrouillage d'urgence") -> None:
        guild = interaction.guild
        if guild.id in self._lockdown_active:
            await interaction.response.send_message("⚠️ Le serveur est déjà en verrouillage.", ephemeral=True)
            return

        # Sauvegarder les permissions actuelles
        perms_backup = {}
        for channel in guild.text_channels:
            overwrites = channel.overwrites_for(guild.default_role)
            if overwrites.send_messages is not None:
                perms_backup[channel.id] = overwrites.send_messages
            try:
                await channel.set_permissions(
                    guild.default_role, send_messages=False, reason=reason
                )
            except discord.Forbidden:
                pass
            except discord.HTTPException as e:
                logger.warning(f"Impossible de verrouiller {channel.id}: {e}")

        self._lockdown_active.add(guild.id)
        self._lockdown_previous_perms[guild.id] = perms_backup

        # Alerte
        await self._send_alert(guild, f"🔒 **VERROUILLAGE D'URGENCE ACTIVÉ**\nRaison: {reason}\nPar: {interaction.user.mention}")

        embed = discord.Embed(
            title="🔒 Verrouillage d'urgence activé",
            description=f"Tous les salons textuels ont été verrouillés.\nRaison: {reason}",
            color=EMBED_COLOR_ERROR
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

        # Log audit
        self.db.add_audit_log(guild.id, "lockdown", actor_id=interaction.user.id, details={"reason": reason, "action": "enable"})

    async def _emergency_unlock(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild.id not in self._lockdown_active:
            await interaction.response.send_message("ℹ️ Aucun verrouillage actif.", ephemeral=True)
            return

        perms_backup = self._lockdown_previous_perms.pop(guild.id, {})
        for channel in guild.text_channels:
            prev = perms_backup.get(channel.id)
            try:
                if prev is None:
                    await channel.set_permissions(guild.default_role, send_messages=None, reason="Fin verrouillage")
                else:
                    await channel.set_permissions(guild.default_role, send_messages=prev, reason="Fin verrouillage")
            except discord.Forbidden:
                pass
            except discord.HTTPException as e:
                logger.warning(f"Impossible de déverrouiller {channel.id}: {e}")

        self._lockdown_active.discard(guild.id)

        await self._send_alert(guild, f"🔓 **VERROUILLAGE LEVÉ**\nPar: {interaction.user.mention}")

        embed = discord.Embed(
            title="🔓 Verrouillage levé",
            description="Tous les salons ont été restaurés.",
            color=EMBED_COLOR_SUCCESS
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

        # Log audit
        self.db.add_audit_log(guild.id, "lockdown", actor_id=interaction.user.id, details={"action": "disable"})

    async def _trigger_raid_response(self, guild: discord.Guild, config: dict, join_count: int) -> None:
        """Déclenche la réponse configurée face à un raid."""
        action = config["action"]
        reason = f"Raid détecté: {join_count} arrivées en {config['join_window']}s"

        if action == "lockdown":
            await self._auto_lockdown(guild, reason)
        elif action == "kick_new":
            # Kicker les nouveaux arrivants (ceux dans la fenêtre)
            # Note: on ne peut pas facilement identifier lesquels sans stocker les user_ids
            # Pour l'instant, on active le lockdown
            await self._auto_lockdown(guild, reason + " (kick_new -> lockdown)")
        elif action == "verify":
            # Assigner un rôle "non vérifié" aux nouveaux
            await self._apply_unverified_role(guild, reason)

        await self._send_alert(guild, f"🚨 **RAID DÉTECTÉ**\n{reason}\nAction: {action}")

    async def _auto_lockdown(self, guild: discord.Guild, reason: str) -> None:
        if guild.id in self._lockdown_active:
            return

        perms_backup = {}
        for channel in guild.text_channels:
            overwrites = channel.overwrites_for(guild.default_role)
            if overwrites.send_messages is not None:
                perms_backup[channel.id] = overwrites.send_messages
            try:
                await channel.set_permissions(
                    guild.default_role, send_messages=False, reason=reason
                )
            except discord.Forbidden:
                pass
            except discord.HTTPException:
                pass

        self._lockdown_active.add(guild.id)
        self._lockdown_previous_perms[guild.id] = perms_backup

        self.db.add_audit_log(guild.id, "lockdown", details={"reason": reason, "action": "auto_enable"})

    async def _apply_unverified_role(self, guild: discord.Guild, reason: str) -> None:
        """Assigne un rôle 'non vérifié' aux membres récents (placeholder)."""
        # À implémenter selon les besoins : créer/récupérer un rôle "Unverified"
        # et l'assigner aux membres qui ont rejoint pendant la fenêtre de raid
        pass

    async def _send_alert(self, guild: discord.Guild, description: str) -> None:
        config = self.db.get_antiraid_config(guild.id)
        if config and config["alert_channel"]:
            channel = guild.get_channel(config["alert_channel"])
            if isinstance(channel, discord.TextChannel):
                embed = discord.Embed(title="🚨 Alerte Anti-Raid", description=description, color=EMBED_COLOR_WARNING)
                embed.timestamp = discord.utils.utcnow()
                try:
                    await channel.send(embed=embed)
                except discord.HTTPException:
                    pass

    async def _show_status(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        config = self.db.get_antiraid_config(guild.id)
        joins = self._join_tracker.get(guild.id, deque())

        embed = discord.Embed(title="📊 Statut Anti-Raid", color=EMBED_COLOR)
        if config:
            embed.add_field(name="Configuration", value=(
                f"**Activé:** {'✅' if config['enabled'] else '❌'}\n"
                f"**Seuil:** {config['join_threshold']} / {config['join_window']}s\n"
                f"**Action:** {config['action']}\n"
                f"**Âge min:** {config['account_age']}j"
            ), inline=True)
        else:
            embed.add_field(name="Configuration", value="Non configuré", inline=True)

        embed.add_field(name="Arrivées récentes", value=f"{len(joins)} dans la fenêtre actuelle", inline=True)
        embed.add_field(name="Verrouillage", value="🔴 ACTIF" if guild.id in self._lockdown_active else "🟢 Inactif", inline=True)

        if joins:
            recent = "\n".join(f"<t:{int(t)}:R>" for t in list(joins)[-10:])
            embed.add_field(name="Détail arrivées", value=recent, inline=False)

        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AntiRaid(bot))