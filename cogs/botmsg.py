"""Cog /botmsg : envoyer des messages sous le profil du bot.

Le message apparaît comme envoyé par le bot lui-même (nom + avatar du bot).
"""
from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from config import EMBED_COLOR, EMBED_COLOR_SUCCESS


class BotMessageModal(discord.ui.Modal, title="Envoyer un message en tant que bot"):
    """Formulaire : salon cible, titre, message."""

    title_input = discord.ui.TextInput(label="Titre (optionnel)", max_length=256, required=False)
    description = discord.ui.TextInput(
        label="Message", style=discord.TextStyle.paragraph,
        placeholder="Contenu du message…", max_length=2000,
    )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message(
                "❌ Commande utilisable dans un salon textuel.", ephemeral=True
            )
            return

        embed = discord.Embed(
            title=self.title_input.value or None,
            description=self.description.value,
            color=EMBED_COLOR,
            timestamp=discord.utils.utcnow(),
        )
        embed.set_footer(text=f"Envoyé par {interaction.user}", icon_url=interaction.user.display_avatar.url)

        try:
            await channel.send(embed=embed)
            await interaction.response.send_message(
                "✅ Message envoyé sous le profil du bot.", ephemeral=True
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ Permission refusée.", ephemeral=True
            )


class BotMessage(commands.Cog):
    """Commandes pour envoyer des messages sous le profil du bot."""

    # Groupe unique pour rester sous la limite de 100 commandes slash.
    botmsg_group = app_commands.Group(
        name="botmsg",
        description="Envoyer un message, un embed ou une annonce sous le profil du bot",
    )

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @botmsg_group.command(name="envoyer", description="Envoyer un message sous le profil du bot (modérateurs)")
    @app_commands.checks.has_permissions(manage_messages=True)
    async def botmsg(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(BotMessageModal())

    @botmsg_group.command(name="embed", description="Envoyer un embed sous le profil du bot (modérateurs)")
    @app_commands.describe(salon="Salon cible", titre="Titre de l'embed", message="Contenu")
    @app_commands.checks.has_permissions(manage_messages=True)
    async def botmsg_embed(
        self,
        interaction: discord.Interaction,
        salon: discord.TextChannel,
        titre: str,
        message: str,
    ) -> None:
        if len(message) > 2000:
            await interaction.response.send_message("❌ Message trop long (2000 caractères max).", ephemeral=True)
            return
        embed = discord.Embed(
            title=titre, description=message, color=EMBED_COLOR, timestamp=discord.utils.utcnow()
        )
        embed.set_footer(text=f"Envoyé par {interaction.user}", icon_url=interaction.user.display_avatar.url)
        try:
            await salon.send(embed=embed)
            await interaction.response.send_message(
                f"✅ Embed envoyé dans {salon.mention} sous le profil du bot.", ephemeral=True
            )
        except discord.Forbidden:
            await interaction.response.send_message("❌ Permission refusée.", ephemeral=True)

    @botmsg_group.command(name="annonce", description="Annonce importante sous le profil du bot (admin)")
    @app_commands.describe(message="Contenu de l'annonce")
    @app_commands.checks.has_permissions(administrator=True)
    async def botmsg_annonce(self, interaction: discord.Interaction, message: str) -> None:
        if len(message) > 2000:
            await interaction.response.send_message("❌ Message trop long (2000 caractères max).", ephemeral=True)
            return
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message("❌ Salon textuel requis.", ephemeral=True)
            return
        embed = discord.Embed(
            title="📢 Annonce officielle",
            description=message,
            color=0xFEE75C,
            timestamp=discord.utils.utcnow(),
        )
        embed.set_footer(text=f"Par {interaction.user}", icon_url=interaction.user.display_avatar.url)
        try:
            await channel.send(embed=embed)
            await interaction.response.send_message("✅ Annonce envoyée.", ephemeral=True)
        except discord.Forbidden:
            await interaction.response.send_message("❌ Permission refusée.", ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(BotMessage(bot))
