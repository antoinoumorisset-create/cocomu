"""Cog /say : envoyer des messages anonymement via webhook.

Le message semble venir du membre (nom + avatar choisis), pas du bot.
Action sensible : réservée aux modérateurs (manage_messages).
"""
from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from config import EMBED_COLOR, EMBED_COLOR_SUCCESS, EMBED_COLOR_WARNING


class SayModal(discord.ui.Modal, title="Envoyer un message anonyme"):
    """Formulaire : nom affiché, avatar (URL), message."""

    display_name = discord.ui.TextInput(
        label="Nom affiché", placeholder="Ex : Modérateur", max_length=80
    )
    avatar_url = discord.ui.TextInput(
        label="Avatar (URL, optionnel)", placeholder="https://…", max_length=500, required=False
    )
    message = discord.ui.TextInput(
        label="Message", style=discord.TextStyle.paragraph,
        placeholder="Contenu du message…", max_length=2000,
    )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not self.display_name.value.strip():
            await interaction.response.send_message(
                "❌ Le nom affiché est obligatoire.", ephemeral=True
            )
            return

        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message(
                "❌ Commande utilisable dans un salon textuel.", ephemeral=True
            )
            return

        # Crée un webhook temporaire dans le salon
        webhook = await channel.create_webhook(name="SayCommand")
        try:
            await webhook.send(
                content=self.message.value,
                username=self.display_name.value,
                avatar_url=self.avatar_url.value or None,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException as exc:
            await interaction.response.send_message(
                f"❌ Échec d'envoi : {exc}", ephemeral=True
            )
            return
        finally:
            await webhook.delete()

        embed = discord.Embed(
            title="✅ Message envoyé",
            description=f"Message envoyé anonymement dans {channel.mention}.",
            color=EMBED_COLOR_SUCCESS,
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)


class SayCog(commands.Cog):
    """Commande /say : envoyer un message sans révéler l'identité."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    # ── /say complet (modal) ─────────────────────────────────────────────
    @app_commands.command(name="say", description="Envoyer un message anonyme (modérateurs)")
    @app_commands.checks.has_permissions(manage_messages=True)
    async def say(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(SayModal())

    # ── /say rapide : message seul, nom = pseudo de l'utilisateur ────────
    @app_commands.command(name="dit", description="Répéter un message sous votre pseudo")
    @app_commands.describe(message="Message à envoyer", cacher="Masquer la confirmation")
    async def dit(
        self,
        interaction: discord.Interaction,
        message: str,
        cacher: bool = False,
    ) -> None:
        if len(message) > 2000:
            await interaction.response.send_message(
                "❌ Message trop long (2000 caractères max).", ephemeral=True
            )
            return
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message(
                "❌ Commande utilisable dans un salon textuel.", ephemeral=True
            )
            return
        webhook = await channel.create_webhook(name="SayCommand")
        try:
            await webhook.send(
                content=message,
                username=interaction.user.display_name,
                avatar_url=interaction.user.display_avatar.url,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        finally:
            await webhook.delete()

        # Message de confirmation : supprimé si cacher=True
        if cacher:
            await interaction.response.send_message(
                "✅ Message envoyé.", ephemeral=True
            )
        else:
            await interaction.response.send_message(
                f"✅ Message envoyé dans {channel.mention}.", ephemeral=True
            )

async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(SayCog(bot))

