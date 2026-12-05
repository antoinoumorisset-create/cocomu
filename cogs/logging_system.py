"""Cog système de logs professionnel : configuration par événement, audit, tests."""
from __future__ import annotations

import logging
import json
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from config import EMBED_COLOR, EMBED_COLOR_ERROR, EMBED_COLOR_SUCCESS, EMBED_COLOR_WARNING

logger = logging.getLogger("bot.logging")

# Types d'événements loggables
LOG_EVENT_TYPES = {
    "mod": "Modération (warn, timeout, ban, kick, etc.)",
    "message": "Messages supprimés/modifiés",
    "member": "Arrivées/départs, changements pseudo/rôles",
    "voice": "Activité vocale (join/leave/move)",
    "server": "Modifications serveur (salons, rôles, permissions)",
    "automod": "Déclenchements automodération",
    "antiraid": "Alertes et actions anti-raid",
    "report": "Signalements (/report)",
    "ticket": "Tickets (création/fermeture)",
    "giveaway": "Giveaways",
    "role": "Création/suppression/modification rôles",
    "channel": "Création/suppression/modification salons",
}


class LogChannelSelect(discord.ui.Select):
    def __init__(self, cog: "LoggingSystem", event_type: str) -> None:
        self.cog = cog
        self.event_type = event_type
        options = [
            discord.SelectOption(label="Aucun (désactiver)", value="0", description="Désactiver les logs pour cet événement")
        ]
        # Les options de salons seront remplies dynamiquement
        super().__init__(
            placeholder=f"Choisir un salon pour {LOG_EVENT_TYPES.get(event_type, event_type)}",
            options=options,
            min_values=1,
            max_values=1
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        channel_id = int(self.values[0])
        if channel_id == 0:
            self.cog.db.remove_log_channel(interaction.guild_id, self.event_type)
            await interaction.response.send_message(f"✅ Logs `{self.event_type}` désactivés.", ephemeral=True)
        else:
            channel = interaction.guild.get_channel(channel_id)
            if not isinstance(channel, discord.TextChannel):
                await interaction.response.send_message("❌ Salon invalide.", ephemeral=True)
                return
            self.cog.db.set_log_channel(interaction.guild_id, self.event_type, channel_id)
            await interaction.response.send_message(f"✅ Logs `{self.event_type}` → {channel.mention}", ephemeral=True)


class LoggingConfigView(discord.ui.View):
    def __init__(self, cog: "LoggingSystem", guild: discord.Guild) -> None:
        super().__init__(timeout=300)
        self.cog = cog
        self.guild = guild
        self._populate_selects()

    def _populate_selects(self) -> None:
        # Récupérer les salons textuels
        text_channels = [c for c in self.guild.text_channels if c.permissions_for(self.guild.me).send_messages]
        channel_options = [
            discord.SelectOption(label=f"#{c.name}", value=str(c.id), description=f"ID: {c.id}")
            for c in text_channels[:25]  # Discord limite à 25 options
        ]

        for event_type, description in LOG_EVENT_TYPES.items():
            select = LogChannelSelect(self.cog, event_type)
            # Ajouter les options de salons
            select.options = [
                discord.SelectOption(label="Aucun (désactiver)", value="0", description="Désactiver les logs pour cet événement")
            ] + channel_options
            self.add_item(select)


class LoggingSystem(commands.Cog):
    """Système de logs configurable par type d'événement."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.db = bot.db

    # ──────────────────────────────────────────────────────────────────────────
    # Commandes slash
    # ──────────────────────────────────────────────────────────────────────────

    @app_commands.command(name="setlogs", description="Configurer les salons de logs par type d'événement")
    @app_commands.checks.has_permissions(administrator=True)
    async def setlogs(self, interaction: discord.Interaction) -> None:
        """Panneau de configuration des logs avec menus déroulants par type d'événement."""
        embed = discord.Embed(
            title="📜 Configuration des Journaux",
            description=(
                "Sélectionnez un salon pour chaque type d'événement.\n"
                "Chaque type peut avoir son propre salon ou être désactivé."
            ),
            color=EMBED_COLOR
        )

        # Afficher la config actuelle
        current = self.db.get_log_channels(interaction.guild_id)
        if current:
            lines = []
            for row in current:
                ch = interaction.guild.get_channel(row["channel_id"])
                status = ch.mention if ch else f"ID:{row['channel_id']} (introuvable)"
                lines.append(f"• **{row['event_type']}** → {status} {'✅' if row['enabled'] else '❌'}")
            embed.add_field(name="Configuration actuelle", value="\n".join(lines), inline=False)
        else:
            embed.add_field(name="Configuration actuelle", value="Aucun salon configuré", inline=False)

        await interaction.response.send_message(embed=embed, view=LoggingConfigView(self, interaction.guild), ephemeral=True)

    @app_commands.command(name="logconfig", description="Configurer un type de log spécifique")
    @app_commands.describe(type="Type d'événement à logger", salon="Salon de destination (optionnel)")
    @app_commands.checks.has_permissions(administrator=True)
    async def logconfig(
        self,
        interaction: discord.Interaction,
        type: str,
        salon: discord.TextChannel = None
    ) -> None:
        valid_types = list(LOG_EVENT_TYPES.keys())
        if type not in valid_types:
            await interaction.response.send_message(
                f"❌ Type invalide. Choix : {', '.join(valid_types)}", ephemeral=True
            )
            return

        if salon is None:
            self.db.remove_log_channel(interaction.guild_id, type)
            await interaction.response.send_message(f"✅ Logs `{type}` désactivés.", ephemeral=True)
        else:
            self.db.set_log_channel(interaction.guild_id, type, salon.id)
            await interaction.response.send_message(f"✅ Logs `{type}` → {salon.mention}", ephemeral=True)

    @app_commands.command(name="audit", description="Consulter l'historique d'audit du serveur")
    @app_commands.describe(
        type="Filtrer par type d'événement (optionnel)",
        cible="Filtrer par utilisateur/cible (optionnel)",
        limite="Nombre d'entrées (max 100)",
    )
    @app_commands.checks.has_permissions(view_audit_log=True)
    async def audit(
        self,
        interaction: discord.Interaction,
        type: str = None,
        cible: discord.User = None,
        limite: app_commands.Range[int, 1, 100] = 20
    ) -> None:
        logs = self.db.get_audit_logs(
            interaction.guild_id,
            event_type=type,
            target_id=cible.id if cible else None,
            limit=limite
        )

        if not logs:
            await interaction.response.send_message("ℹ️ Aucune entrée d'audit trouvée.", ephemeral=True)
            return

        embed = discord.Embed(title=f"📋 Audit Log — {interaction.guild.name}", color=EMBED_COLOR)
        for log in logs:
            import datetime
            ts = datetime.datetime.fromtimestamp(log["created_at"]).strftime("%d/%m %H:%M:%S")
            actor = interaction.guild.get_member(log["actor_id"]) if log["actor_id"] else None
            target = interaction.guild.get_member(log["target_id"]) if log["target_id"] else None
            actor_str = actor.mention if actor else (f"ID:{log['actor_id']}" if log["actor_id"] else "Système")
            target_str = target.mention if target else (f"ID:{log['target_id']}" if log["target_id"] else "—")
            details = log["details"]
            try:
                details_dict = json.loads(details)
                details_str = ", ".join(f"{k}={v}" for k, v in details_dict.items()) if details_dict else "—"
            except:
                details_str = details

            embed.add_field(
                name=f"{ts} • {log['event_type']}",
                value=f"Acteur: {actor_str}\nCible: {target_str}\nDétails: {details_str[:500]}",
                inline=False
            )

        await interaction.response.send_message(embed=embed, ephemeral=True)

    # ──────────────────────────────────────────────────────────────────────────
    # Méthodes d'envoi de logs (appelées par les autres cogs)
    # ──────────────────────────────────────────────────────────────────────────

    async def send_log(
        self,
        guild: discord.Guild,
        event_type: str,
        title: str,
        description: str = "",
        fields: list[tuple[str, str, bool]] = None,
        color: int = EMBED_COLOR,
        footer: str = None
    ) -> None:
        """Envoie un log dans le salon configuré pour ce type d'événement."""
        channel_id = self.db.get_log_channel(guild.id, event_type)
        if not channel_id:
            return
        channel = guild.get_channel(channel_id)
        if not isinstance(channel, discord.TextChannel):
            return

        embed = discord.Embed(title=title, description=description, color=color, timestamp=discord.utils.utcnow())
        if fields:
            for name, value, inline in fields:
                embed.add_field(name=name, value=value, inline=inline)
        if footer:
            embed.set_footer(text=footer)

        try:
            await channel.send(embed=embed)
        except discord.HTTPException:
            pass

    async def _send_test_log(self, guild: discord.Guild, event_type: str, author: discord.User) -> None:
        test_messages = {
            "mod": ("⚠️ Test Modération", "Ceci est un test de log de modération"),
            "message": ("🗑️ Test Message", "Message supprimé/modifié (test)"),
            "member": ("👋 Test Membre", "Arrivée/départ membre (test)"),
            "voice": ("🔊 Test Vocal", "Activité vocale (test)"),
            "server": ("⚙️ Test Serveur", "Modification serveur (test)"),
            "automod": ("🛡️ Test Automod", "Déclenchement automod (test)"),
            "antiraid": ("🚨 Test Anti-Raid", "Alerte anti-raid (test)"),
            "report": ("📋 Test Signalement", "Nouveau signalement (test)"),
            "ticket": ("🎫 Test Ticket", "Ticket créé/fermé (test)"),
            "giveaway": ("🎉 Test Giveaway", "Giveaway (test)"),
            "role": ("🎭 Test Rôle", "Rôle modifié (test)"),
            "channel": ("📝 Test Salon", "Salon modifié (test)"),
        }
        title, desc = test_messages.get(event_type, ("Test", f"Test {event_type}"))
        await self.send_log(guild, event_type, title, desc, footer=f"Test par {author}")

    # ──────────────────────────────────────────────────────────────────────────
    # Listeners pour audit log automatique
    # ──────────────────────────────────────────────────────────────────────────

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        self.db.add_audit_log(member.guild.id, "member_leave", target_id=member.id, actor_id=member.id, details={
            "joined_at": member.joined_at.timestamp() if member.joined_at else 0,
            "roles": [r.id for r in member.roles[1:]]  # exclure @everyone
        })
        await self.send_log(
            member.guild, "member",
            "👋 Membre parti",
            f"{member.mention} a quitté le serveur.",
            fields=[("Compte créé", f"<t:{int(member.created_at.timestamp())}:R>", True)],
            color=EMBED_COLOR_WARNING
        )

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None:
            return
        self.db.add_audit_log(message.guild.id, "message_delete", target_id=message.author.id, actor_id=message.author.id, details={
            "channel_id": message.channel.id,
            "content_preview": message.content[:200] if message.content else "(embed/pièce jointe)",
            "attachments": len(message.attachments)
        })
        await self.send_log(
            message.guild, "message",
            "🗑️ Message supprimé",
            f"Message de {message.author.mention} dans {message.channel.mention}",
            fields=[("Contenu", message.content[:1000] or "*(embed/pièce jointe)*", False)],
            color=EMBED_COLOR_ERROR
        )

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message) -> None:
        if before.author.bot or before.guild is None or before.content == after.content:
            return
        self.db.add_audit_log(before.guild.id, "message_edit", target_id=before.author.id, actor_id=before.author.id, details={
            "channel_id": before.channel.id,
            "before": before.content[:200],
            "after": after.content[:200]
        })
        await self.send_log(
            before.guild, "message",
            "✏️ Message modifié",
            f"Message de {before.author.mention} dans {before.channel.mention}",
            fields=[
                ("Avant", before.content[:1000] or "*vide*", False),
                ("Après", after.content[:1000] or "*vide*", False),
            ],
            color=EMBED_COLOR_WARNING
        )

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member) -> None:
        # Pseudo
        if before.nick != after.nick:
            self.db.add_audit_log(before.guild.id, "member_update", target_id=before.id, actor_id=before.id, details={
                "type": "nickname",
                "before": before.nick or before.name,
                "after": after.nick or after.name
            })
            await self.send_log(
                before.guild, "member",
                "📝 Pseudo changé",
                f"{before.mention} a changé de pseudo.",
                fields=[("Avant", before.nick or before.name, True), ("Après", after.nick or after.name, True)],
                color=EMBED_COLOR
            )

        # Rôles
        added = set(after.roles) - set(before.roles)
        removed = set(before.roles) - set(after.roles)
        if added or removed:
            self.db.add_audit_log(before.guild.id, "member_update", target_id=before.id, details={
                "type": "roles",
                "added": [r.id for r in added],
                "removed": [r.id for r in removed]
            })
            fields = []
            if added:
                fields.append(("Rôles ajoutés", " ".join(r.mention for r in added), False))
            if removed:
                fields.append(("Rôles retirés", " ".join(r.mention for r in removed), False))
            await self.send_log(
                before.guild, "member",
                "🎭 Rôles modifiés",
                f"Rôles de {before.mention} mis à jour.",
                fields=fields,
                color=EMBED_COLOR
            )

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel) -> None:
        self.db.add_audit_log(channel.guild.id, "channel_create", target_id=channel.id, details={"type": channel.type.name})
        await self.send_log(
            channel.guild, "channel",
            f"➕ Salon créé: {channel.type.name}",
            f"{channel.mention} ({channel.name}) a été créé.",
            color=EMBED_COLOR_SUCCESS
        )

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        self.db.add_audit_log(channel.guild.id, "channel_delete", target_id=channel.id, details={"type": channel.type.name, "name": channel.name})
        await self.send_log(
            channel.guild, "channel",
            f"🗑️ Salon supprimé: {channel.type.name}",
            f"**#{channel.name}** a été supprimé.",
            color=EMBED_COLOR_ERROR
        )

    @commands.Cog.listener()
    async def on_guild_channel_update(self, before: discord.abc.GuildChannel, after: discord.abc.GuildChannel) -> None:
        if before.name != after.name or (hasattr(before, 'topic') and before.topic != after.topic):
            self.db.add_audit_log(before.guild.id, "channel_update", target_id=before.id, details={
                "before_name": before.name, "after_name": after.name,
                "before_topic": getattr(before, 'topic', None), "after_topic": getattr(after, 'topic', None)
            })
            await self.send_log(
                before.guild, "channel",
                "✏️ Salon modifié",
                f"{before.mention} a été modifié.",
                fields=[("Nom", f"{before.name} → {after.name}", True)],
                color=EMBED_COLOR
            )

    @commands.Cog.listener()
    async def on_guild_role_create(self, role: discord.Role) -> None:
        self.db.add_audit_log(role.guild.id, "role_create", target_id=role.id, details={"name": role.name, "permissions": str(role.permissions.value)})
        await self.send_log(
            role.guild, "role",
            "➕ Rôle créé",
            f"Le rôle {role.mention} a été créé.",
            color=EMBED_COLOR_SUCCESS
        )

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role) -> None:
        self.db.add_audit_log(role.guild.id, "role_delete", target_id=role.id, details={"name": role.name})
        await self.send_log(
            role.guild, "role",
            "🗑️ Rôle supprimé",
            f"Le rôle **{role.name}** a été supprimé.",
            color=EMBED_COLOR_ERROR
        )

    @commands.Cog.listener()
    async def on_guild_role_update(self, before: discord.Role, after: discord.Role) -> None:
        if before.name != after.name or before.permissions != after.permissions or before.color != after.color:
            self.db.add_audit_log(before.guild.id, "role_update", target_id=before.id, details={
                "before_name": before.name, "after_name": after.name,
                "permissions_changed": before.permissions.value != after.permissions.value
            })
            await self.send_log(
                before.guild, "role",
                "✏️ Rôle modifié",
                f"Le rôle {after.mention} a été modifié.",
                color=EMBED_COLOR
            )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(LoggingSystem(bot))