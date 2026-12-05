"""Cog signalements (/report) : création, gestion, notes internes, statuts."""
from __future__ import annotations

import logging
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from config import EMBED_COLOR, EMBED_COLOR_ERROR, EMBED_COLOR_SUCCESS, EMBED_COLOR_WARNING

logger = logging.getLogger("bot.reports")


class ReportModal(discord.ui.Modal, title="Signaler un problème"):
    def __init__(self, cog: "Reports", reported_user: discord.Member = None, reported_message: discord.Message = None) -> None:
        super().__init__()
        self.cog = cog
        self.reported_user = reported_user
        self.reported_message = reported_message

        target_info = ""
        if reported_user:
            target_info = f"Membre: {reported_user.display_name}"
        elif reported_message:
            target_info = f"Message dans #{reported_message.channel.name}"

        self.reason = discord.ui.TextInput(
            label=f"Motif du signalement ({target_info})",
            style=discord.TextStyle.paragraph,
            placeholder="Décrivez le problème...",
            max_length=2000,
            required=True
        )
        self.add_item(self.reason)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        reason = self.reason.value.strip()
        if len(reason) < 10:
            await interaction.response.send_message("❌ Le motif doit contenir au moins 10 caractères.", ephemeral=True)
            return

        reported_id = self.reported_user.id if self.reported_user else None
        message_id = self.reported_message.id if self.reported_message else None
        channel_id = self.reported_message.channel.id if self.reported_message else interaction.channel_id

        report_id = self.cog.db.create_report(
            interaction.guild_id, interaction.user.id, reported_id, message_id, channel_id, reason
        )

        # Notifier les modérateurs
        await self.cog._notify_mods(interaction.guild, report_id, self.reported_user, self.reported_message, reason)

        embed = discord.Embed(
            title="📋 Signalement envoyé",
            description=f"Votre signalement a été enregistré (ID: `{report_id}`).\nL'équipe de modération va l'examiner.",
            color=EMBED_COLOR_SUCCESS
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)


class ReportView(discord.ui.View):
    """Vue pour gérer un signalement (staff uniquement)."""

    def __init__(self, cog: "Reports", report_id: int) -> None:
        super().__init__(timeout=None)
        self.cog = cog
        self.report_id = report_id

    @discord.ui.button(label="Prendre en charge", style=discord.ButtonStyle.primary, emoji="👮", custom_id="report_claim")
    async def claim(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if not self._is_staff(interaction):
            await interaction.response.send_message("⛔ Réservé au staff.", ephemeral=True)
            return
        self.cog.db.update_report(self.report_id, status="investigating", assigned_to=interaction.user.id)
        await interaction.response.send_message(f"✅ Vous avez pris en charge ce signalement.", ephemeral=True)
        await self._refresh_embed(interaction)

    @discord.ui.button(label="Résoudre", style=discord.ButtonStyle.success, emoji="✅", custom_id="report_resolve")
    async def resolve(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if not self._is_staff(interaction):
            await interaction.response.send_message("⛔ Réservé au staff.", ephemeral=True)
            return
        self.cog.db.update_report(self.report_id, status="resolved")
        await interaction.response.send_message(f"✅ Signalement marqué comme résolu.", ephemeral=True)
        await self._refresh_embed(interaction)

    @discord.ui.button(label="Rejeter", style=discord.ButtonStyle.danger, emoji="❌", custom_id="report_reject")
    async def reject(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if not self._is_staff(interaction):
            await interaction.response.send_message("⛔ Réservé au staff.", ephemeral=True)
            return
        self.cog.db.update_report(self.report_id, status="rejected")
        await interaction.response.send_message(f"✅ Signalement rejeté.", ephemeral=True)
        await self._refresh_embed(interaction)

    @discord.ui.button(label="Note interne", style=discord.ButtonStyle.secondary, emoji="📝", custom_id="report_note")
    async def add_note(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if not self._is_staff(interaction):
            await interaction.response.send_message("⛔ Réservé au staff.", ephemeral=True)
            return
        await interaction.response.send_modal(ReportNoteModal(self.cog, self.report_id))

    def _is_staff(self, interaction: discord.Interaction) -> bool:
        return interaction.user.guild_permissions.manage_messages or interaction.user.guild_permissions.administrator

    async def _refresh_embed(self, interaction: discord.Interaction) -> None:
        report = self.cog.db.get_report(self.report_id)
        if report:
            embed = self.cog._build_report_embed(interaction.guild, report)
            await interaction.message.edit(embed=embed, view=self)


class ReportNoteModal(discord.ui.Modal, title="Ajouter une note interne"):
    def __init__(self, cog: "Reports", report_id: int) -> None:
        super().__init__()
        self.cog = cog
        self.report_id = report_id

        self.note = discord.ui.TextInput(
            label="Note interne (staff uniquement)",
            style=discord.TextStyle.paragraph,
            placeholder="Informations pour l'équipe...",
            max_length=2000,
            required=True
        )
        self.add_item(self.note)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        # Récupérer les notes existantes
        report = self.cog.db.get_report(self.report_id)
        existing_notes = report["notes"] if report else ""
        new_notes = existing_notes + f"\n[{discord.utils.utcnow().strftime('%d/%m %H:%M')}] {interaction.user.display_name}: {self.note.value}"
        self.cog.db.update_report(self.report_id, notes=new_notes)
        await interaction.response.send_message("✅ Note ajoutée.", ephemeral=True)


class Reports(commands.Cog):
    """Système de signalements (/report)."""

    # Groupe unique pour rester sous la limite de 100 commandes slash.
    report_group = app_commands.Group(
        name="report",
        description="Signalements : créer, lister, consulter, annoter",
    )

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.db = bot.db

    # ──────────────────────────────────────────────────────────────────────────
    # Commandes slash
    # ──────────────────────────────────────────────────────────────────────────

    @report_group.command(name="creer", description="Signaler un membre ou un message")
    @app_commands.describe(
        membre="Membre à signaler (optionnel)",
        message_id="ID du message à signaler (optionnel)",
        raison="Motif du signalement"
    )
    async def report(
        self,
        interaction: discord.Interaction,
        membre: discord.Member = None,
        message_id: str = None,
        raison: str = None
    ) -> None:
        """Signaler un membre ou un message. Si ni membre ni message_id, ouvre un modal."""
        if membre is None and message_id is None:
            # Ouvrir modal générique
            await interaction.response.send_modal(ReportModal(self))
            return

        # Validation
        reported_user = membre
        reported_message = None

        if message_id:
            try:
                msg_id = int(message_id)
                reported_message = await interaction.channel.fetch_message(msg_id)
                if reported_message.guild.id != interaction.guild_id:
                    await interaction.response.send_message("❌ Message introuvable sur ce serveur.", ephemeral=True)
                    return
                if reported_user is None:
                    reported_user = reported_message.author
            except (ValueError, discord.NotFound):
                await interaction.response.send_message("❌ ID de message invalide.", ephemeral=True)
                return

        if reported_user is None:
            await interaction.response.send_message("❌ Impossible d'identifier la cible.", ephemeral=True)
            return

        # Vérifier qu'on ne signale pas un modérateur/admin (sauf si l'auteur est admin)
        if reported_user.guild_permissions.manage_messages and not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("⛔ Vous ne pouvez pas signaler un modérateur.", ephemeral=True)
            return

        if raison is None:
            await interaction.response.send_modal(ReportModal(self, reported_user, reported_message))
            return

        if len(raison) < 10:
            await interaction.response.send_message("❌ Le motif doit contenir au moins 10 caractères.", ephemeral=True)
            return

        channel_id = reported_message.channel.id if reported_message else interaction.channel_id
        message_id_int = reported_message.id if reported_message else None

        report_id = self.db.create_report(
            interaction.guild_id, interaction.user.id, reported_user.id, message_id_int, channel_id, raison
        )

        await self._notify_mods(interaction.guild, report_id, reported_user, reported_message, raison)

        embed = discord.Embed(
            title="📋 Signalement envoyé",
            description=f"Signalement enregistré (ID: `{report_id}`). L'équipe de modération va l'examiner.",
            color=EMBED_COLOR_SUCCESS
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @report_group.command(name="liste", description="Lister les signalements")
    @app_commands.describe(statut="Filtrer par statut: open, investigating, resolved, rejected")
    @app_commands.checks.has_permissions(manage_messages=True)
    async def reports_list(self, interaction: discord.Interaction, statut: str = None) -> None:
        valid_statuses = ("open", "investigating", "resolved", "rejected")
        if statut and statut not in valid_statuses:
            await interaction.response.send_message(f"❌ Statut invalide. Choix : {', '.join(valid_statuses)}", ephemeral=True)
            return

        reports = self.db.get_reports(interaction.guild_id, status=statut, limit=20)
        if not reports:
            await interaction.response.send_message("ℹ️ Aucun signalement trouvé.", ephemeral=True)
            return

        embed = discord.Embed(title=f"📋 Signalements ({statut or 'tous'})", color=EMBED_COLOR)
        for r in reports:
            reporter = interaction.guild.get_member(r["reporter_id"])
            reported = interaction.guild.get_member(r["reported_id"]) if r["reported_id"] else None
            assigned = interaction.guild.get_member(r["assigned_to"]) if r["assigned_to"] else None

            status_emoji = {"open": "🔴", "investigating": "🟡", "resolved": "🟢", "rejected": "⚫"}.get(r["status"], "⚪")
            reporter_str = reporter.mention if reporter else f"ID:{r['reporter_id']}"
            reported_str = reported.mention if reported else ('Message' if r['message_id'] else 'Inconnue')
            assigned_str = assigned.mention if assigned else '—'
            embed.add_field(
                name=f"{status_emoji} ID {r['id']} • {r['status']}",
                value=(
                    f"Par: {reporter_str}\n"
                    f"Cible: {reported_str}\n"
                    f"Assigné: {assigned_str}\n"
                    f"Raison: {r['reason'][:100]}..."
                ),
                inline=False
            )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @report_group.command(name="info", description="Voir les détails d'un signalement")
    @app_commands.describe(report_id="ID du signalement")
    @app_commands.checks.has_permissions(manage_messages=True)
    async def report_info(self, interaction: discord.Interaction, report_id: int) -> None:
        report = self.db.get_report(report_id)
        if not report or report["guild_id"] != interaction.guild_id:
            await interaction.response.send_message("❌ Signalement introuvable.", ephemeral=True)
            return

        embed = self._build_report_embed(interaction.guild, report)
        view = ReportView(self, report_id)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    @report_group.command(name="note", description="Ajouter une note interne à un signalement")
    @app_commands.describe(report_id="ID du signalement", note="Note à ajouter")
    @app_commands.checks.has_permissions(manage_messages=True)
    async def report_note(self, interaction: discord.Interaction, report_id: int, note: str) -> None:
        report = self.db.get_report(report_id)
        if not report or report["guild_id"] != interaction.guild_id:
            await interaction.response.send_message("❌ Signalement introuvable.", ephemeral=True)
            return

        existing = report["notes"] or ""
        new_notes = existing + f"\n[{discord.utils.utcnow().strftime('%d/%m %H:%M')}] {interaction.user.display_name}: {note}"
        self.db.update_report(report_id, notes=new_notes)
        await interaction.response.send_message("✅ Note ajoutée.", ephemeral=True)

    # ──────────────────────────────────────────────────────────────────────────
    # Helpers
    # ──────────────────────────────────────────────────────────────────────────

    def _build_report_embed(self, guild: discord.Guild, report: dict) -> discord.Embed:
        reporter = guild.get_member(report["reporter_id"])
        reported = guild.get_member(report["reported_id"]) if report["reported_id"] else None
        assigned = guild.get_member(report["assigned_to"]) if report["assigned_to"] else None

        status_colors = {
            "open": EMBED_COLOR_ERROR,
            "investigating": EMBED_COLOR_WARNING,
            "resolved": EMBED_COLOR_SUCCESS,
            "rejected": 0x808080
        }

        embed = discord.Embed(
            title=f"📋 Signalement #{report['id']}",
            description=report["reason"],
            color=status_colors.get(report["status"], EMBED_COLOR)
        )
        embed.add_field(name="Statut", value=report["status"].capitalize(), inline=True)
        embed.add_field(name="Signaleur", value=reporter.mention if reporter else f"ID:{report['reporter_id']}", inline=True)
        if reported:
            embed.add_field(name="Signalé", value=reported.mention, inline=True)
        if report["message_id"]:
            embed.add_field(name="Message", value=f"[Lien](https://discord.com/channels/{guild.id}/{report['channel_id']}/{report['message_id']})", inline=True)
        if assigned:
            embed.add_field(name="Assigné à", value=assigned.mention, inline=True)
        embed.add_field(name="Créé le", value=f"<t:{int(report['created_at'])}:F>", inline=True)

        if report["notes"]:
            embed.add_field(name="📝 Notes internes (staff)", value=report["notes"][-1000:], inline=False)

        embed.set_footer(text=f"ID: {report['id']} • Mis à jour <t:{int(report['updated_at'])}:R>")
        return embed

    async def _notify_mods(
        self, guild: discord.Guild, report_id: int,
        reported_user: Optional[discord.Member],
        reported_message: Optional[discord.Message],
        reason: str
    ) -> None:
        """Notifie les modérateurs via le salon de logs 'report'."""
        log_cog = self.bot.get_cog("LoggingSystem")
        if log_cog:
            await log_cog.send_log(
                guild, "report",
                "📋 Nouveau signalement",
                f"Un nouveau signalement a été créé (ID: `{report_id}`).",
                fields=[
                    ("Signaleur", f"<@{self.bot.user.id}>", True),  # Will be replaced
                    ("Cible", reported_user.mention if reported_user else "Message", True),
                    ("Raison", reason[:500], False),
                ],
                color=EMBED_COLOR_WARNING
            )

        # Aussi envoyer dans le salon de logs report s'il existe
        channel_id = self.db.get_log_channel(guild.id, "report")
        if channel_id:
            channel = guild.get_channel(channel_id)
            if isinstance(channel, discord.TextChannel):
                embed = self._build_report_embed(guild, self.db.get_report(report_id))
                view = ReportView(self, report_id)
                try:
                    # Mentionner le rôle modérateur si configuré
                    mod_role_id = self.db.get_config(guild.id, "mod_role")
                    content = f"<@&{mod_role_id}>" if mod_role_id else None
                    await channel.send(content=content, embed=embed, view=view)
                except discord.HTTPException:
                    pass


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Reports(bot))