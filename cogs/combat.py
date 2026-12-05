"""Combats RP et récompenses de rôles par niveau."""
from __future__ import annotations

import logging
import random

import discord
from discord import app_commands
from discord.ext import commands

from cogs.progression import BADGES, grant_xp
from config import EMBED_COLOR

logger = logging.getLogger("bot.combat")

COMBAT_WIN_XP = 50
RARITIES: dict[str, tuple[str, int]] = {
    "Commun": ("⚪", 0x95A5A6),
    "Rare": ("🔵", 0x3498DB),
    "Épique": ("🟣", 0x9B59B6),
    "Légendaire": ("🟡", 0xF1C40F),
}


class CombatView(discord.ui.View):
    """Invitation à un duel RP résolu par un jet de dés à son acceptation."""

    def __init__(
        self,
        bot: commands.Bot,
        challenger: discord.Member,
        challenged: discord.Member,
    ) -> None:
        super().__init__(timeout=300)
        self.bot = bot
        self.challenger = challenger
        self.challenged = challenged
        self.message: discord.Message | None = None
        self.resolved = False

    @discord.ui.button(label="Accepter le combat", style=discord.ButtonStyle.danger, emoji="⚔️")
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if interaction.user.id != self.challenged.id:
            await interaction.response.send_message(
                "⛔ Seul le membre défié peut accepter ce combat.", ephemeral=True
            )
            return
        if self.resolved:
            await interaction.response.send_message("ℹ️ Ce combat est déjà terminé.", ephemeral=True)
            return

        self.resolved = True
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True
        await interaction.response.defer()

        challenger_score = random.randint(1, 100)
        challenged_score = random.randint(1, 100)
        if challenger_score == challenged_score:
            embed = discord.Embed(
                title="🤝 Combat à égalité",
                description=f"Les deux combattants obtiennent **{challenger_score}**. Aucun XP de victoire n'est attribué.",
                color=EMBED_COLOR,
            )
        else:
            winner = self.challenger if challenger_score > challenged_score else self.challenged
            winner_score = max(challenger_score, challenged_score)
            loser_score = min(challenger_score, challenged_score)
            description = (
                f"🏆 {winner.mention} remporte le combat (**{winner_score}** contre **{loser_score}**) !"
            )
            if self.bot.db.get_config(interaction.guild_id, "xp_enabled", "true") == "true":
                new_level, new_badges, role_errors = await grant_xp(
                    self.bot, interaction.guild, winner, COMBAT_WIN_XP
                )
                description += f"\n✨ **+{COMBAT_WIN_XP} XP** — niveau **{new_level}**."
                if new_badges:
                    earned = [
                        name for badge_id, _emoji, name in BADGES.values()
                        if badge_id in new_badges
                    ]
                    description += f"\n🏅 Nouveau(x) badge(s) : {', '.join(earned)}."
                if role_errors:
                    description += f"\n⚠️ {'; '.join(role_errors)}."
            else:
                description += "\nℹ️ L'XP est désactivée sur ce serveur."
            embed = discord.Embed(title="⚔️ Résultat du combat", description=description, color=EMBED_COLOR)

        try:
            await interaction.edit_original_response(embed=embed, view=self)
        except discord.HTTPException:
            logger.exception("Impossible de publier le résultat du combat sur le serveur %s", interaction.guild_id)

    async def on_timeout(self) -> None:
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True
        if self.message is not None and not self.resolved:
            try:
                await self.message.edit(
                    content="⌛ Le défi de combat a expiré sans réponse.",
                    view=self,
                )
            except discord.HTTPException:
                logger.exception("Impossible de fermer le défi de combat expiré")


class CombatCommands(commands.Cog):
    """Combats, salons RP et rôles de récompense par palier."""

    combat = app_commands.Group(name="combat", description="Défier un membre et configurer les combats RP")

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.db = bot.db

    @combat.command(name="defier", description="Défier un membre dans un combat RP")
    @app_commands.guild_only()
    @app_commands.describe(membre="Membre à défier")
    async def defier(self, interaction: discord.Interaction, membre: discord.Member) -> None:
        if membre.id == interaction.user.id:
            await interaction.response.send_message("❌ Vous ne pouvez pas vous défier vous-même.", ephemeral=True)
            return
        if membre.bot:
            await interaction.response.send_message("❌ Impossible de défier un bot.", ephemeral=True)
            return

        configured_id = self.db.get_config(interaction.guild_id, "combat_channel")
        channel = interaction.guild.get_channel(int(configured_id)) if str(configured_id).isdigit() else interaction.channel
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message(
                "❌ Le salon de combat configuré est introuvable. Un administrateur doit relancer `/combat configurer`.",
                ephemeral=True,
            )
            return
        bot_member = interaction.guild.me
        if bot_member is None:
            await interaction.response.send_message(
                "❌ Le bot ne peut pas vérifier ses permissions sur ce serveur.", ephemeral=True
            )
            return
        permissions = channel.permissions_for(bot_member)
        if not permissions.send_messages or not permissions.embed_links:
            await interaction.response.send_message(
                f"❌ Le bot doit pouvoir envoyer des messages et des embeds dans {channel.mention}.",
                ephemeral=True,
            )
            return

        view = CombatView(self.bot, interaction.user, membre)
        embed = discord.Embed(
            title="⚔️ Défi de combat RP",
            description=(
                f"{interaction.user.mention} défie {membre.mention} !\n"
                "Le combat sera tranché par un jet de dés de 1 à 100. "
                f"Le gagnant reçoit **{COMBAT_WIN_XP} XP**."
            ),
            color=EMBED_COLOR,
        )
        try:
            message = await channel.send(
                embed=embed,
                view=view,
                allowed_mentions=discord.AllowedMentions(
                    users=[interaction.user, membre], roles=False, everyone=False
                ),
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                f"❌ Discord refuse l'envoi dans {channel.mention}; vérifiez les permissions du bot.",
                ephemeral=True,
            )
            return
        except discord.HTTPException:
            logger.exception("Échec de l'envoi d'un défi de combat")
            await interaction.response.send_message("❌ Impossible de publier le défi de combat.", ephemeral=True)
            return
        view.message = message
        await interaction.response.send_message(
            f"✅ Défi publié dans {channel.mention}.", ephemeral=True
        )

        reminder_id = self.db.get_config(interaction.guild_id, "combat_reminder_channel")
        reminder_channel = (
            interaction.guild.get_channel(int(reminder_id))
            if str(reminder_id).isdigit()
            else None
        )
        reminder_error = ""
        if isinstance(reminder_channel, discord.TextChannel) and reminder_channel.id != channel.id:
            try:
                await reminder_channel.send(
                    f"⏰ {membre.mention}, un défi de combat vous attend dans {channel.mention} : {message.jump_url}",
                    allowed_mentions=discord.AllowedMentions(
                        users=[membre], roles=False, everyone=False
                    ),
                )
            except discord.Forbidden:
                reminder_error = " Le bot ne peut pas envoyer le rappel dans le salon configuré."
            except discord.HTTPException:
                logger.exception("Échec de l'envoi du rappel de combat")
                reminder_error = " Le rappel n'a pas pu être envoyé."
        if reminder_error:
            await interaction.followup.send(reminder_error.strip(), ephemeral=True)

    @combat.command(name="configurer", description="Configurer les salons de combat et de rappel")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.describe(
        salon_combat="Salon où les défis et résultats seront publiés",
        salon_rappels="Salon où notifier le membre défié (vide pour désactiver)",
    )
    async def configurer(
        self,
        interaction: discord.Interaction,
        salon_combat: discord.TextChannel,
        salon_rappels: discord.TextChannel | None = None,
    ) -> None:
        bot_member = interaction.guild.me
        if bot_member is None:
            await interaction.response.send_message(
                "❌ Le bot ne peut pas vérifier ses permissions sur ce serveur.", ephemeral=True
            )
            return
        for channel in (salon_combat, salon_rappels):
            if channel is None:
                continue
            permissions = channel.permissions_for(bot_member)
            required_permissions = permissions.view_channel and permissions.send_messages
            if channel == salon_combat:
                required_permissions = required_permissions and permissions.embed_links
            if not required_permissions:
                await interaction.response.send_message(
                    f"❌ Le bot doit pouvoir voir et écrire dans {channel.mention}"
                    + (" et y intégrer des liens." if channel == salon_combat else "."),
                    ephemeral=True,
                )
                return
        self.db.set_config_immediate(interaction.guild_id, "combat_channel", str(salon_combat.id))
        self.db.set_config_immediate(
            interaction.guild_id,
            "combat_reminder_channel",
            str(salon_rappels.id) if salon_rappels else "",
        )
        reminder_text = salon_rappels.mention if salon_rappels else "désactivé"
        await interaction.response.send_message(
            f"✅ Salon de combat : {salon_combat.mention}\n"
            f"🔔 Salon de rappels : {reminder_text}.",
            ephemeral=True,
        )

    @app_commands.command(name="recompense-role", description="Créer un rôle de rareté à gagner à un niveau")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_roles=True)
    @app_commands.choices(
        rarete=[
            app_commands.Choice(name="Commun", value="Commun"),
            app_commands.Choice(name="Rare", value="Rare"),
            app_commands.Choice(name="Épique", value="Épique"),
            app_commands.Choice(name="Légendaire", value="Légendaire"),
        ]
    )
    @app_commands.describe(
        niveau="Niveau auquel le rôle sera attribué",
        rarete="Rareté et couleur du rôle",
        nom="Nom du rôle (facultatif)",
    )
    async def recompense_role(
        self,
        interaction: discord.Interaction,
        niveau: app_commands.Range[int, 1, 100],
        rarete: str,
        nom: str | None = None,
    ) -> None:
        guild = interaction.guild
        bot_member = guild.me
        if rarete not in RARITIES:
            await interaction.response.send_message("❌ Cette rareté n'est pas reconnue.", ephemeral=True)
            return
        if (
            bot_member is None
            or not interaction.user.guild_permissions.manage_roles
            or not bot_member.guild_permissions.manage_roles
        ):
            await interaction.response.send_message(
                "❌ Vous et le bot devez avoir la permission « Gérer les rôles ».", ephemeral=True
            )
            return

        emoji, color = RARITIES[rarete]
        role_name = (nom.strip() if nom else f"{emoji} {rarete} — Niveau {niveau}")
        if len(role_name) > 100:
            await interaction.response.send_message(
                "❌ Le nom du rôle ne peut pas dépasser 100 caractères.", ephemeral=True
            )
            return
        if not role_name:
            await interaction.response.send_message("❌ Le nom du rôle ne peut pas être vide.", ephemeral=True)
            return
        try:
            role = await guild.create_role(
                name=role_name,
                colour=discord.Colour(color),
                mentionable=False,
                reason=f"Récompense de progression niveau {niveau} ({rarete})",
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ Discord refuse la création du rôle. Vérifiez la hiérarchie des rôles et les permissions du bot.",
                ephemeral=True,
            )
            return
        except discord.HTTPException:
            logger.exception("Échec de la création d'un rôle de progression")
            await interaction.response.send_message("❌ Impossible de créer le rôle sur Discord.", ephemeral=True)
            return

        self.db.set_config_immediate(guild.id, f"level_role_{niveau}", str(role.id))
        self.db.set_config_immediate(guild.id, f"level_role_rarity_{niveau}", rarete)
        await interaction.response.send_message(
            f"✅ Le rôle {role.mention} ({rarete}) sera attribué automatiquement au niveau **{niveau}**.",
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(CombatCommands(bot))
