"""Cog /setup : panneau de configuration interactif (boutons + modales)."""
from __future__ import annotations

import asyncio

import discord
from discord import app_commands
from discord.ext import commands

from config import EMBED_COLOR, EMBED_COLOR_SUCCESS


class SetupModal(discord.ui.Modal, title="Configuration"):
    """Modal générique pour les réglages textuels."""

    def __init__(self, key: str, label: str, placeholder: str = "") -> None:
        super().__init__(title=f"Configuration : {label}")
        self.key = key
        self.value_input = discord.ui.TextInput(
            label=label, placeholder=placeholder, max_length=1000, required=False
        )
        self.add_item(self.value_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        value = self.value_input.value.strip()
        if self.key == "bump_channel":
            guild = interaction.guild
            if guild is None:
                await interaction.response.send_message(
                    "❌ Cette configuration doit être utilisée sur un serveur.", ephemeral=True
                )
                return

            if not value:
                await asyncio.to_thread(interaction.client.db.set_bump_reminder, guild.id, 0, False)
                await asyncio.to_thread(interaction.client.db.remove_bump_channel, guild.id)
                interaction.client.db.delete_config(guild.id, self.key)
                await interaction.response.send_message("🗑️ Salon de bump et rappels désactivés.", ephemeral=True)
                return

            try:
                channel_id = int(value)
            except ValueError:
                await interaction.response.send_message("❌ Entre un ID de salon valide.", ephemeral=True)
                return

            channel = guild.get_channel(channel_id)
            if not isinstance(channel, discord.TextChannel):
                await interaction.response.send_message(
                    "❌ Le salon indiqué est introuvable ou n'est pas un salon textuel.", ephemeral=True
                )
                return

            old_data = await asyncio.to_thread(interaction.client.db.get_bump_data, guild.id)
            invite_url = old_data["invite_url"] or "" if old_data else ""
            description = old_data["description"] or "" if old_data else ""
            await asyncio.to_thread(
                interaction.client.db.set_bump_channel,
                guild.id, channel.id, invite_url, description,
            )
            await asyncio.to_thread(interaction.client.db.set_bump_reminder, guild.id, channel.id, True)
            interaction.client.db.set_config(guild.id, self.key, str(channel.id))
            await interaction.response.send_message(
                f"✅ Salon de bump configuré : {channel.mention}. Les rappels automatiques sont activés.",
                ephemeral=True,
            )
            return

        if self.key == "reflex_channel":
            guild = interaction.guild
            channel = guild.get_channel(int(value)) if guild and value.isdigit() else None
            if value and not isinstance(channel, discord.TextChannel):
                await interaction.response.send_message("❌ Indique un ID valide de salon textuel.", ephemeral=True)
                return
            if value:
                interaction.client.db.set_config(guild.id, self.key, value)
                await interaction.response.send_message(f"✅ Salon du jeu configuré : {channel.mention}.", ephemeral=True)
            else:
                interaction.client.db.delete_config(guild.id, self.key)
                await interaction.response.send_message("🗑️ Salon dédié désactivé.", ephemeral=True)
            return

        if self.key in {"reflex_delay_min", "reflex_delay_max"}:
            try:
                seconds = int(value)
                if not 1 <= seconds <= 30:
                    raise ValueError
            except ValueError:
                await interaction.response.send_message("❌ Le délai doit être un nombre entre 1 et 30 secondes.", ephemeral=True)
                return
            interaction.client.db.set_config(interaction.guild_id, self.key, str(seconds))
            await interaction.response.send_message(f"✅ {self.key} réglé sur **{seconds} s**.", ephemeral=True)
            return

        if self.key == "reflex_default_mode":
            mode = value.lower()
            if mode not in {"solo", "multi"}:
                await interaction.response.send_message("❌ Choisis `solo` ou `multi`.", ephemeral=True)
                return
            interaction.client.db.set_config(interaction.guild_id, self.key, mode)
            await interaction.response.send_message(f"✅ Mode par défaut : **{mode}**.", ephemeral=True)
            return

        if value:
            interaction.client.db.set_config(interaction.guild_id, self.key, value)
            await interaction.response.send_message(f"✅ **{self.key}** enregistré : {value}", ephemeral=True)
        else:
            interaction.client.db.delete_config(interaction.guild_id, self.key)
            await interaction.response.send_message(f"🗑️ **{self.key}** réinitialisé.", ephemeral=True)


class SetupView(discord.ui.View):
    """Vue principale du panneau /setup."""

    def __init__(self) -> None:
        super().__init__(timeout=300)

    @discord.ui.button(label="Bienvenue", style=discord.ButtonStyle.primary, emoji="👋", row=0)
    async def btn_welcome(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_message(
            "Utilise la commande unique `/bienvenue` avec `action` (voir/config/questions/verification/rolepanel/reactionrole/appliquer-restrictions/test).",
            ephemeral=True,
        )

    @discord.ui.button(label="Journaux", style=discord.ButtonStyle.primary, emoji="📜", row=0)
    async def btn_logs(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(
            SetupModal("mod_log_channel", "ID du salon des journaux", "Ex : 123456789")
        )

    @discord.ui.button(label="Anti-spam", style=discord.ButtonStyle.primary, emoji="🛡️", row=0)
    async def btn_antispam(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(
            SetupModal("antispam_max_messages", "Messages max (fenêtre 5s)", "Ex : 5")
        )

    @discord.ui.button(label="Anti-raid", style=discord.ButtonStyle.primary, emoji="🚨", row=0)
    async def btn_raid(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(
            SetupModal("raid_mode", "Mode anti-raid (true/false)", "true ou false")
        )

    @discord.ui.button(label="Tickets", style=discord.ButtonStyle.primary, emoji="🎫", row=1)
    async def btn_tickets(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(
            SetupModal("ticket_panel_channel", "ID du salon du panneau tickets", "Ex : 123456789")
        )

    @discord.ui.button(label="Suggestions", style=discord.ButtonStyle.primary, emoji="💡", row=1)
    async def btn_suggestions(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(
            SetupModal("suggestion_channel", "ID du salon des suggestions", "Ex : 123456789")
        )

    @discord.ui.button(label="XP", style=discord.ButtonStyle.primary, emoji="📊", row=1)
    async def btn_xp(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(
            SetupModal("xp_enabled", "Système d'XP (true/false)", "true ou false")
        )

    @discord.ui.button(label="Rôles autorisés", style=discord.ButtonStyle.primary, emoji="🔑", row=2)
    async def btn_roles(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(
            SetupModal("allowed_role_ids", "IDs des rôles autorisés (séparés par ,)", "Ex : 111,222,333")
        )

    @discord.ui.button(label="IA Salon", style=discord.ButtonStyle.success, emoji="🤖", row=2)
    async def btn_ai_channel(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(
            SetupModal("ai_channel", "ID du salon IA (auto-réponse)", "Ex : 123456789 (vide pour désactiver)")
        )

    @discord.ui.button(label="Bump Salon", style=discord.ButtonStyle.success, emoji="📈", row=2)
    async def btn_bump_channel(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(
            SetupModal("bump_channel", "ID du salon Bump (rappels auto)", "Ex : 123456789 (vide pour désactiver)")
        )

    @discord.ui.button(label="Réflexes", style=discord.ButtonStyle.success, emoji="⚡", row=3)
    async def btn_reflex(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_message(
            "⚡ **Configuration du jeu de réflexes**\nChoisis un réglage ci-dessous :",
            view=ReflexSetupView(), ephemeral=True,
        )

    @discord.ui.button(label="Général", style=discord.ButtonStyle.primary, emoji="⚙️", row=2)
    async def btn_general(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(
            SetupModal("general_config", "Configuration générale (texte libre)", "")
        )


class ReflexSetupView(discord.ui.View):
    """Réglages du mini-jeu depuis le panneau /setup."""

    def __init__(self) -> None:
        super().__init__(timeout=180)

    @discord.ui.button(label="Salon dédié", style=discord.ButtonStyle.primary, row=0)
    async def channel(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(SetupModal("reflex_channel", "ID salon (vide = tous)", "ID du salon textuel"))

    @discord.ui.button(label="Délai minimum", style=discord.ButtonStyle.secondary, row=0)
    async def delay_min(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(SetupModal("reflex_delay_min", "Minimum en secondes", "1 à 30"))

    @discord.ui.button(label="Délai maximum", style=discord.ButtonStyle.secondary, row=0)
    async def delay_max(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(SetupModal("reflex_delay_max", "Maximum en secondes", "1 à 30"))

    @discord.ui.button(label="Mode par défaut", style=discord.ButtonStyle.success, row=1)
    async def default_mode(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(SetupModal("reflex_default_mode", "Mode solo ou multi", "solo ou multi"))


class Setup(commands.Cog):
    """Commande /setup : panneau de configuration interactif."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(name="setup", description="Panneau de configuration du serveur")
    @app_commands.checks.has_permissions(administrator=True)
    async def setup(self, interaction: discord.Interaction) -> None:
        db = self.bot.db
        gid = interaction.guild_id
        embed = discord.Embed(
            title="⚙️ Configuration du serveur",
            description=(
                "Utilisez les boutons ci-dessous pour configurer le bot.\n"
                "Chaque réglage est enregistré et persiste après redémarrage."
            ),
            color=EMBED_COLOR,
        )
        welcome = db.get_config(gid, "welcome_message", "❌ non configuré")
        logs = db.get_config(gid, "mod_log_channel", "❌ non configuré")
        antispam = db.get_config(gid, "antispam_enabled", "false")
        raid = db.get_config(gid, "raid_mode", "false")
        tickets = db.get_config(gid, "ticket_panel_channel", "❌ non configuré")
        suggestions = db.get_config(gid, "suggestion_channel", "❌ non configuré")
        xp = db.get_config(gid, "xp_enabled", "true")
        roles = db.get_config(gid, "allowed_role_ids", "❌ non configuré")
        ai_channel = db.get_config(gid, "ai_channel", "❌ non configuré")
        if ai_channel != "❌ non configuré":
            channel = interaction.guild.get_channel(int(ai_channel))
            ai_channel = channel.mention if channel else f"ID:{ai_channel} (introuvable)"

        bump_channel = db.get_config(gid, "bump_channel", "❌ non configuré")
        if bump_channel != "❌ non configuré":
            channel = interaction.guild.get_channel(int(bump_channel))
            bump_channel = channel.mention if channel else f"ID:{bump_channel} (introuvable)"

        embed.add_field(name="👋 Bienvenue", value=welcome[:100], inline=False)
        embed.add_field(name="📜 Journaux", value=logs, inline=True)
        embed.add_field(name="🛡️ Anti-spam", value=antispam, inline=True)
        embed.add_field(name="🚨 Anti-raid", value=raid, inline=True)
        embed.add_field(name="🎫 Tickets", value=tickets, inline=True)
        embed.add_field(name="💡 Suggestions", value=suggestions, inline=True)
        embed.add_field(name="📊 XP", value=xp, inline=True)
        embed.add_field(name="🤖 IA Salon", value=ai_channel, inline=True)
        embed.add_field(name="📈 Bump Salon", value=bump_channel, inline=True)
        embed.add_field(name="🔑 Rôles autorisés", value=roles, inline=False)
        embed.set_footer(text="Configuration isolée par serveur")
        await interaction.response.send_message(embed=embed, view=SetupView(), ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Setup(bot))
