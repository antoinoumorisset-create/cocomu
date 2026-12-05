"""Cog inter-serveur : XP global, classement mondial, messagerie et annonces
entre serveurs."""
from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from config import EMBED_COLOR, EMBED_COLOR_SUCCESS, EMBED_COLOR_WARNING


class GlobalMessaging(commands.Cog):
    """Système inter-serveur."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    # ── /glevel : niveau global ─────────────────────────────────────────
    @app_commands.command(name="glevel", description="Niveau global (tous serveurs)")
    @app_commands.describe(member="Membre (par défaut : vous)")
    async def glevel(self, interaction: discord.Interaction, member: discord.Member = None) -> None:
        target = member or interaction.user
        if target.bot:
            await interaction.response.send_message("ℹ️ Les bots ne gagnent pas d'XP.", ephemeral=True)
            return
        db = self.bot.db
        total_xp = db.get_global_xp(target.id)
        level = int((total_xp / 100) ** 0.5)
        xp_for_next = 100 * (level + 1)
        progress = min(100, int((total_xp % xp_for_next) / xp_for_next * 100)) if level > 0 else min(100, int(total_xp / xp_for_next * 100))
        embed = discord.Embed(title=f"🌍 Niveau global de {target.display_name}", color=EMBED_COLOR)
        embed.set_thumbnail(url=target.display_avatar.url)
        embed.add_field(name="Niveau", value=str(level), inline=True)
        embed.add_field(name="XP global", value=str(total_xp), inline=True)
        embed.add_field(
            name="Progression",
            value=f"`{'█' * (progress // 10)}{'░' * (10 - progress // 10)}` {progress}%",
            inline=False,
        )
        await interaction.response.send_message(embed=embed)

    # ── /gleaderboard : classement mondial ───────────────────────────────
    @app_commands.command(name="gleaderboard", description="Classement mondial (tous serveurs)")
    async def gleaderboard(self, interaction: discord.Interaction) -> None:
        db = self.bot.db
        rows = db.get_global_leaderboard(10)
        if not rows:
            await interaction.response.send_message("ℹ️ Aucun membre enregistré.", ephemeral=True)
            return
        embed = discord.Embed(title="🌍 Classement mondial", color=EMBED_COLOR)
        medals = ["🥇", "🥈", "🥉"]
        for i, row in enumerate(rows):
            member = self.bot.get_user(row["user_id"])
            name = member.display_name if member else f"Utilisateur {row['user_id']}"
            prefix = medals[i] if i < 3 else f"**{i + 1}.**"
            embed.add_field(
                name=f"{prefix} {name}",
                value=f"Niveau {row['level']} — {row['xp']} XP",
                inline=False,
            )
        await interaction.response.send_message(embed=embed)

    # ── /gmsg : message inter-serveur ───────────────────────────────────
    @app_commands.command(name="gmsg", description="Envoyer un message à un autre serveur")
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(serveur_id="ID du serveur cible", message="Message à envoyer")
    async def gmsg(self, interaction: discord.Interaction, serveur_id: str, message: str) -> None:
        if not serveur_id.isdigit():
            await interaction.response.send_message("❌ ID de serveur invalide.", ephemeral=True)
            return
        target_guild = self.bot.get_guild(int(serveur_id))
        if target_guild is None:
            await interaction.response.send_message(
                "❌ Serveur introuvable. Le bot doit y être présent.", ephemeral=True
            )
            return
        # Vérifie que les deux serveurs sont dans le même réseau
        my_network = self.bot.db.get_config(interaction.guild_id, "network_code")
        target_network = self.bot.db.get_config(target_guild.id, "network_code")
        if not my_network or my_network != target_network:
            await interaction.response.send_message(
                "❌ Les deux serveurs doivent être dans le même réseau.\n"
                "Utilisez `/network_create` ou `/network_join`.",
                ephemeral=True,
            )
            return
        if len(message) > 1500:
            await interaction.response.send_message("❌ Message trop long (1500 caractères max).", ephemeral=True)
            return
        # Cherche le salon configuré ou le premier salon textuel
        channel_id = self.bot.db.get_config(target_guild.id, "global_channel")
        channel = target_guild.get_channel(int(channel_id)) if channel_id else None
        if not isinstance(channel, discord.TextChannel):
            channel = next((c for c in target_guild.text_channels if c.permissions_for(target_guild.me).send_messages), None)
        if channel is None:
            await interaction.response.send_message("❌ Aucun salon disponible sur le serveur cible.", ephemeral=True)
            return
        embed = discord.Embed(
            title=f"📨 Message de {interaction.guild.name}",
            description=message,
            color=EMBED_COLOR,
            timestamp=discord.utils.utcnow(),
        )
        embed.set_footer(text=f"Envoyé par {interaction.user}")
        try:
            await channel.send(embed=embed)
            await interaction.response.send_message(
                f"✅ Message envoyé sur **{target_guild.name}** dans {channel.mention}.", ephemeral=True
            )
        except discord.Forbidden:
            await interaction.response.send_message("❌ Permission refusée sur le serveur cible.", ephemeral=True)

    # ── /gannounce : annonce sur le réseau ──────────────────────────────
    @app_commands.command(name="gannounce", description="Annonce sur tous les serveurs du réseau (admin bot)")
    @app_commands.describe(message="Annonce à diffuser")
    async def gannounce(self, interaction: discord.Interaction, message: str) -> None:
        # Réservé au propriétaire du bot
        app_info = await self.bot.application_info()
        if interaction.user.id != app_info.owner.id:
            await interaction.response.send_message("⛔ Réservé au propriétaire du bot.", ephemeral=True)
            return
        my_network = self.bot.db.get_config(interaction.guild_id, "network_code")
        if not my_network:
            await interaction.response.send_message(
                "❌ Votre serveur n'est dans aucun réseau.\n"
                "Utilisez `/network_create` ou `/network_join`.", ephemeral=True
            )
            return
        if len(message) > 1500:
            await interaction.response.send_message("❌ Message trop long (1500 caractères max).", ephemeral=True)
            return
        sent, failed = 0, 0
        for guild in self.bot.guilds:
            # Uniquement les serveurs du même réseau
            guild_network = self.bot.db.get_config(guild.id, "network_code")
            if guild_network != my_network:
                continue
            channel_id = self.bot.db.get_config(guild.id, "global_channel")
            channel = guild.get_channel(int(channel_id)) if channel_id else None
            if not isinstance(channel, discord.TextChannel):
                channel = next((c for c in guild.text_channels if c.permissions_for(guild.me).send_messages), None)
            if channel is None:
                failed += 1
                continue
            embed = discord.Embed(
                title="📢 Annonce réseau",
                description=message,
                color=EMBED_COLOR_WARNING,
                timestamp=discord.utils.utcnow(),
            )
            embed.set_footer(text=f"Par {interaction.user} — Réseau {my_network}")
            try:
                await channel.send(embed=embed)
                sent += 1
            except discord.Forbidden:
                failed += 1
        await interaction.response.send_message(
            f"✅ Annonce envoyée sur **{sent}** serveur(s) du réseau, {failed} échec(s).", ephemeral=True
        )

    # ── /gconfig : configurer le salon inter-serveur ────────────────────
    @app_commands.command(name="gconfig", description="Salon des messages inter-serveur")
    @app_commands.describe(salon="Salon de réception")
    @app_commands.checks.has_permissions(administrator=True)
    async def gconfig(self, interaction: discord.Interaction, salon: discord.TextChannel) -> None:
        self.bot.db.set_config(interaction.guild_id, "global_channel", str(salon.id))
        await interaction.response.send_message(
            f"✅ Salon inter-serveur défini sur {salon.mention}.", ephemeral=True
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(GlobalMessaging(bot))
