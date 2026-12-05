"""Cog tickets : vues persistantes (panneau, fermeture, réouverture).

Les vues avec custom_id et timeout=None sont enregistrées auprès de Discord
et ré-enregistrées au démarrage pour rester fonctionnelles après redémarrage.
"""
from __future__ import annotations

import discord
from discord.ext import commands

from config import EMBED_COLOR, EMBED_COLOR_SUCCESS, EMBED_COLOR_WARNING


class TicketPanelView(discord.ui.View):
    """Panneau de création de tickets."""

    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Créer un ticket", style=discord.ButtonStyle.primary, emoji="🎫",
        custom_id="ticket_create",
    )
    async def create_ticket(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        guild = interaction.guild
        if guild is None:
            return
        db = interaction.client.db
        category_id = db.get_config(guild.id, "ticket_category")
        if not category_id:
            await interaction.response.send_message(
                "❌ Système de tickets non configuré. Utilisez `/ticket_configurer`.", ephemeral=True
            )
            return
        category = guild.get_channel(int(category_id))
        if not isinstance(category, discord.CategoryChannel):
            await interaction.response.send_message(
                "❌ Catégorie des tickets introuvable.", ephemeral=True
            )
            return
        # Protection anti-spam : max 2 tickets ouverts par utilisateur
        open_count = db.get_ticket_count(guild.id, interaction.user.id)
        if open_count >= 2:
            await interaction.response.send_message(
                "⛔ Vous avez déjà 2 tickets ouverts. Fermez-en un avant d'en créer un nouveau.",
                ephemeral=True,
            )
            return
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(read_messages=False),
            interaction.user: discord.PermissionOverwrite(read_messages=True, send_messages=True),
            guild.me: discord.PermissionOverwrite(read_messages=True, send_messages=True),
        }
        channel = await guild.create_text_channel(
            f"ticket-{interaction.user.name}"[:100],
            category=category,
            overwrites=overwrites,
            reason=f"Ticket créé par {interaction.user}",
        )
        db.create_ticket(guild.id, channel.id, interaction.user.id)
        await interaction.response.send_message(f"✅ Ticket créé : {channel.mention}", ephemeral=True)
        await channel.send(
            embed=discord.Embed(
                title="🎫 Ticket ouvert",
                description=f"{interaction.user.mention} a ouvert un ticket. Décrivez votre problème, un modérateur répondra.",
                color=EMBED_COLOR,
            ),
            view=TicketCloseView(),
        )


class TicketCloseView(discord.ui.View):
    """Boutons fermer/rouvrir dans un ticket."""

    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(label="Fermer", style=discord.ButtonStyle.danger, emoji="🔒",
                       custom_id="ticket_close_btn")
    async def close(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        row = interaction.client.db.get_ticket_by_channel(interaction.channel_id)
        if row is None:
            await interaction.response.send_message("❌ Ticket introuvable.", ephemeral=True)
            return
        if interaction.user.id != row["user_id"] and not interaction.user.guild_permissions.manage_channels:
            await interaction.response.send_message("⛔ Action non autorisée.", ephemeral=True)
            return
        interaction.client.db.close_ticket(interaction.channel_id)
        try:
            await interaction.channel.set_permissions(interaction.guild.default_role, read_messages=False)
        except discord.Forbidden:
            pass
        await interaction.response.send_message(
            embed=discord.Embed(title="🔒 Ticket fermé", color=EMBED_COLOR_WARNING)
        )

    @discord.ui.button(label="Rouvrir", style=discord.ButtonStyle.success, emoji="🔓",
                       custom_id="ticket_reopen_btn")
    async def reopen(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        row = interaction.client.db.get_ticket_by_channel(interaction.channel_id)
        if row is None:
            await interaction.response.send_message("❌ Ticket introuvable.", ephemeral=True)
            return
        if not interaction.user.guild_permissions.manage_channels:
            await interaction.response.send_message("⛔ Action non autorisée.", ephemeral=True)
            return
        interaction.client.db.reopen_ticket(interaction.channel_id)
        creator = interaction.guild.get_member(row["user_id"])
        if creator is not None:
            try:
                await interaction.channel.set_permissions(creator, read_messages=True, send_messages=True)
            except discord.Forbidden:
                pass
        await interaction.response.send_message(
            embed=discord.Embed(title="🔓 Ticket rouvert", color=EMBED_COLOR_SUCCESS)
        )


class Tickets(commands.Cog):
    """Cog des tickets : enregistre les vues persistantes au démarrage."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        """Ré-enregistre les vues persistantes (custom_id) pour survivre aux redémarrages."""
        self.bot.add_view(TicketPanelView())
        self.bot.add_view(TicketCloseView())


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Tickets(bot))
