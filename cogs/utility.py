"""Cog utilitaire : infos, avatar, sondage, embed, rappels et rôles."""
from __future__ import annotations

import asyncio
import datetime
import logging
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from config import EMBED_COLOR, EMBED_COLOR_SUCCESS
from emergency import proactive_allowed

logger = logging.getLogger(__name__)


class RemindModal(discord.ui.Modal, title="Programmer un rappel"):
    message = discord.ui.TextInput(
        label="Message du rappel", placeholder="Ex : Réunion dans 10 minutes", max_length=500
    )
    duration = discord.ui.TextInput(label="Durée (ex : 10m, 2h, 1d)", placeholder="30m", max_length=10)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        td = parse_duration(self.duration.value)
        if td is None or td < datetime.timedelta(seconds=30):
            await interaction.response.send_message(
                "❌ Durée invalide (min 30 secondes). Format : `10m`, `2h`, `1d`.", ephemeral=True
            )
            return
        end_at = time.time() + td.total_seconds()
        interaction.client.db.create_reminder(
            interaction.guild_id, interaction.user.id, interaction.channel_id, self.message.value, end_at
        )
        await interaction.response.send_message(
            f"⏰ Rappel programmé pour <t:{int(end_at)}:R> : {self.message.value}", ephemeral=True
        )


class EmbedModal(discord.ui.Modal, title="Créer un embed personnalisé"):
    title_input = discord.ui.TextInput(label="Titre", max_length=256)
    description = discord.ui.TextInput(label="Description", style=discord.TextStyle.paragraph, max_length=4000)
    color_hex = discord.ui.TextInput(
        label="Couleur (hex, ex : 5865F2)", placeholder="5865F2", max_length=6, default="5865F2"
    )
    footer = discord.ui.TextInput(label="Pied de page", max_length=2048, required=False)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            color = int(self.color_hex.value.lstrip("#") or "5865F2", 16)
        except ValueError:
            await interaction.response.send_message("❌ Couleur hexadécimale invalide.", ephemeral=True)
            return
        embed = discord.Embed(
            title=self.title_input.value, description=self.description.value,
            color=color, timestamp=discord.utils.utcnow(),
        )
        if self.footer.value:
            embed.set_footer(text=self.footer.value)
        await interaction.response.send_message(embed=embed)


class Utility(commands.Cog):
    """Commandes utilitaires."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.recurring_reminder_checker.start()

    def cog_unload(self) -> None:
        self.recurring_reminder_checker.cancel()

    @tasks.loop(seconds=30)
    async def recurring_reminder_checker(self) -> None:
        if not proactive_allowed():
            return
        reminders = await asyncio.to_thread(self.bot.db.get_due_recurring_reminders)
        for reminder in reminders:
            guild = self.bot.get_guild(reminder["guild_id"])
            if guild is None:
                continue

            channel = guild.get_channel(reminder["channel_id"])
            bot_member = guild.me
            if not isinstance(channel, discord.TextChannel) or bot_member is None:
                continue

            permissions = channel.permissions_for(bot_member)
            next_at = time.time() + reminder["interval_minutes"] * 60
            if not permissions.send_messages or not permissions.mention_everyone:
                logger.warning(
                    "Rappel récurrent ignoré dans le serveur %s : permissions manquantes.", guild.id
                )
                await asyncio.to_thread(
                    self.bot.db.reschedule_recurring_reminder, guild.id, next_at
                )
                continue

            try:
                await channel.send(
                    content=f"@everyone\n{reminder['message']}",
                    allowed_mentions=discord.AllowedMentions(
                        everyone=True, users=False, roles=False
                    ),
                )
            except discord.HTTPException:
                logger.exception("Échec de l'envoi du rappel récurrent dans le serveur %s.", guild.id)
            finally:
                await asyncio.to_thread(
                    self.bot.db.reschedule_recurring_reminder, guild.id, next_at
                )

    @recurring_reminder_checker.before_loop
    async def before_recurring_reminder_checker(self) -> None:
        await self.bot.wait_until_ready()

    # ── /serverinfo ──────────────────────────────────────────────────────
    @app_commands.command(name="serverinfo", description="Informations du serveur")
    async def serverinfo(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        embed = discord.Embed(title=f"📋 {guild.name}", color=EMBED_COLOR)
        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)
        embed.add_field(name="Propriétaire", value=guild.owner.mention if guild.owner else "?", inline=True)
        embed.add_field(name="Membres", value=str(guild.member_count), inline=True)
        embed.add_field(
            name="Salons", value=f"💬 {len(guild.text_channels)} | 🔊 {len(guild.voice_channels)}", inline=True
        )
        embed.add_field(name="Rôles", value=str(len(guild.roles)), inline=True)
        embed.add_field(name="Créé le", value=f"<t:{int(guild.created_at.timestamp())}:D>", inline=True)
        embed.add_field(name="Niveau de boost", value=str(guild.premium_tier), inline=True)
        embed.set_footer(text=f"ID : {guild.id}")
        await interaction.response.send_message(embed=embed)

    # ── /userinfo ────────────────────────────────────────────────────────
    @app_commands.command(name="userinfo", description="Informations sur un membre")
    @app_commands.describe(member="Membre concerné")
    async def userinfo(self, interaction: discord.Interaction, member: discord.Member = None) -> None:
        target = member or interaction.user
        embed = discord.Embed(title=f"👤 {target.display_name}", color=target.color)
        embed.set_thumbnail(url=target.display_avatar.url)
        embed.add_field(name="Nom", value=str(target), inline=True)
        embed.add_field(name="ID", value=f"`{target.id}`", inline=True)
        embed.add_field(name="Compte créé le", value=f"<t:{int(target.created_at.timestamp())}:D>", inline=True)
        embed.add_field(
            name="Arrivée le",
            value=f"<t:{int(target.joined_at.timestamp())}:D>" if target.joined_at else "?", inline=True,
        )
        roles = [r.mention for r in target.roles if r.name != "@everyone"][:15]
        embed.add_field(
            name=f"Rôles ({len(target.roles) - 1})",
            value=" ".join(roles) if roles else "Aucun", inline=False,
        )
        await interaction.response.send_message(embed=embed)

    # ── /avatar ──────────────────────────────────────────────────────────
    @app_commands.command(name="avatar", description="Afficher l'avatar d'un membre")
    @app_commands.describe(member="Membre concerné")
    async def avatar(self, interaction: discord.Interaction, member: discord.Member = None) -> None:
        target = member or interaction.user
        embed = discord.Embed(title=f"Avatar de {target.display_name}", color=EMBED_COLOR)
        embed.set_image(url=target.display_avatar.url)
        await interaction.response.send_message(embed=embed)

    # ── /poll ────────────────────────────────────────────────────────────
    @app_commands.command(name="poll", description="Créer un vote simple (oui/non)")
    @app_commands.describe(question="Question du vote")
    async def poll(self, interaction: discord.Interaction, question: str) -> None:
        if len(question) > 300:
            await interaction.response.send_message("❌ Question trop longue (300 caractères max).", ephemeral=True)
            return
        embed = discord.Embed(title=f"🗳️ {question}", color=EMBED_COLOR)
        await interaction.response.send_message(embed=embed)
        message = await interaction.original_response()
        await message.add_reaction("✅")
        await message.add_reaction("❌")

    # ── /embed ───────────────────────────────────────────────────────────
    @app_commands.command(name="embed", description="Créer un embed personnalisé")
    @app_commands.checks.has_permissions(manage_messages=True)
    async def embed(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(EmbedModal())

    # ── /remind ──────────────────────────────────────────────────────────
    @app_commands.command(name="remind", description="Programmer un rappel")
    async def remind(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(RemindModal())

    @app_commands.command(name="rapelle", description="Configurer un rappel périodique pour tout le serveur")
    @app_commands.describe(
        message="Texte envoyé à chaque rappel",
        intervalle_minutes="Fréquence du rappel (minimum 5 minutes)",
        salon="Salon de destination (par défaut, le salon actuel)",
    )
    @app_commands.checks.has_permissions(administrator=True)
    async def rapelle(
        self,
        interaction: discord.Interaction,
        message: str,
        intervalle_minutes: app_commands.Range[int, 5, 10080],
        salon: discord.TextChannel | None = None,
    ) -> None:
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message(
                "❌ Cette commande doit être utilisée sur un serveur.", ephemeral=True
            )
            return

        message = message.strip()
        if not message or len(message) > 1800:
            await interaction.response.send_message(
                "❌ Le message doit contenir entre 1 et 1800 caractères.", ephemeral=True
            )
            return

        channel = salon or interaction.channel
        bot_member = guild.me
        if not isinstance(channel, discord.TextChannel) or bot_member is None:
            await interaction.response.send_message(
                "❌ Choisis un salon textuel accessible.", ephemeral=True
            )
            return

        permissions = channel.permissions_for(bot_member)
        if not permissions.send_messages or not permissions.mention_everyone:
            await interaction.response.send_message(
                f"❌ Le bot doit pouvoir envoyer des messages et mentionner `@everyone` dans {channel.mention}.",
                ephemeral=True,
            )
            return

        await asyncio.to_thread(
            self.bot.db.set_recurring_reminder,
            guild.id,
            channel.id,
            message,
            intervalle_minutes,
            interaction.user.id,
        )
        next_at = time.time() + intervalle_minutes * 60
        await interaction.response.send_message(
            f"✅ Rappel configuré dans {channel.mention}, toutes les **{intervalle_minutes} minutes**.\n"
            f"Prochain envoi : <t:{int(next_at)}:R>.\n"
            "Utilise `/rapelle_stop` pour l’arrêter.",
            ephemeral=True,
        )

    @app_commands.command(name="rapelle_stop", description="Arrêter le rappel périodique du serveur")
    @app_commands.checks.has_permissions(administrator=True)
    async def rapelle_stop(self, interaction: discord.Interaction) -> None:
        if interaction.guild_id is None:
            await interaction.response.send_message(
                "❌ Cette commande doit être utilisée sur un serveur.", ephemeral=True
            )
            return

        stopped = await asyncio.to_thread(
            self.bot.db.remove_recurring_reminder, interaction.guild_id
        )
        message = (
            "✅ Le rappel périodique est arrêté."
            if stopped
            else "ℹ️ Aucun rappel périodique n’était configuré."
        )
        await interaction.response.send_message(message, ephemeral=True)

    # ── /rôle ──────────────────────────────────────────────────────────────
    @app_commands.command(name="rôle", description="Lister les rôles et leurs permissions")
    @app_commands.describe(role="Rôle spécifique à inspecter (optionnel)")
    async def role_info(self, interaction: discord.Interaction, role: discord.Role = None) -> None:
        guild = interaction.guild
        if role:
            await self._show_role_details(interaction, role)
        else:
            await self._show_all_roles(interaction, guild)

    async def _show_all_roles(self, interaction: discord.Interaction, guild: discord.Guild) -> None:
        roles = sorted(guild.roles, key=lambda r: r.position, reverse=True)
        embed = discord.Embed(title=f"📋 Rôles de {guild.name} ({len(roles) - 1})", color=EMBED_COLOR)
        for role in roles:
            if role.name == "@everyone":
                continue
            perms = []
            if role.permissions.administrator:
                perms.append("Administrateur")
            else:
                if role.permissions.manage_guild:
                    perms.append("Gérer le serveur")
                if role.permissions.manage_channels:
                    perms.append("Gérer les salons")
                if role.permissions.manage_roles:
                    perms.append("Gérer les rôles")
                if role.permissions.manage_messages:
                    perms.append("Gérer les messages")
                if role.permissions.kick_members:
                    perms.append("Expulser")
                if role.permissions.ban_members:
                    perms.append("Bannir")
                if role.permissions.moderate_members:
                    perms.append("Modérer")
            perm_str = ", ".join(perms) if perms else "Aucune permission notable"
            embed.add_field(
                name=f"{role.mention} ({len(role.members)} membres)",
                value=f"Position: {role.position} | Couleur: {str(role.color)} | {perm_str}",
                inline=False,
            )
        await interaction.response.send_message(embed=embed)

    async def _show_role_details(self, interaction: discord.Interaction, role: discord.Role) -> None:
        embed = discord.Embed(title=f"🔍 Détails du rôle: {role.name}", color=role.color)
        embed.add_field(name="ID", value=f"`{role.id}`", inline=True)
        embed.add_field(name="Position", value=str(role.position), inline=True)
        embed.add_field(name="Membres", value=str(len(role.members)), inline=True)
        embed.add_field(name="Couleur", value=str(role.color), inline=True)
        embed.add_field(name="Mentionnable", value="Oui" if role.mentionable else "Non", inline=True)
        embed.add_field(name="Affiché séparément", value="Oui" if role.hoist else "Non", inline=True)
        embed.add_field(name="Géré par intégration", value="Oui" if role.managed else "Non", inline=True)
        embed.add_field(name="Créé le", value=f"<t:{int(role.created_at.timestamp())}:D>", inline=True)

        # Permissions importantes
        important_perms = [
            ("Administrateur", "administrator"),
            ("Gérer le serveur", "manage_guild"),
            ("Gérer les salons", "manage_channels"),
            ("Gérer les rôles", "manage_roles"),
            ("Gérer les messages", "manage_messages"),
            ("Voir les salons", "view_channel"),
            ("Envoyer des messages", "send_messages"),
            ("Gérer les emojis", "manage_emojis_and_stickers"),
            ("Expulser des membres", "kick_members"),
            ("Bannir des membres", "ban_members"),
            ("Modérer des membres", "moderate_members"),
            ("Changer de pseudo", "manage_nicknames"),
            ("Voir les logs", "view_audit_log"),
            ("Priorité speaker", "priority_speaker"),
            ("Muet membres", "mute_members"),
            ("Rendre sourd", "deafen_members"),
            ("Déplacer membres", "move_members"),
            ("Utiliser VAD", "use_voice_activation"),
        ]

        perms_text = []
        for name, attr in important_perms:
            value = getattr(role.permissions, attr)
            emoji = "✅" if value else "❌"
            perms_text.append(f"{emoji} {name}")

        embed.add_field(name="Permissions clés", value="\n".join(perms_text), inline=False)

        if role.members:
            member_list = ", ".join(m.mention for m in role.members[:20])
            if len(role.members) > 20:
                member_list += f" … et {len(role.members) - 20} autres"
            embed.add_field(name="Membres", value=member_list, inline=False)

        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="auto-react-add", description="Ajoute une réaction automatique (admin)")
    @app_commands.describe(
        type="Type de déclencheur (message, role, user)",
        valeur="Valeur du déclencheur",
        emoji="Emoji à ajouter",
    )
    @app_commands.checks.has_permissions(administrator=True)
    async def auto_react_add(
        self,
        interaction: discord.Interaction,
        type: str,
        valeur: str,
        emoji: str
    ) -> None:
        db = self.bot.db
        guild_id = interaction.guild_id
        
        # Validation basique de l'emoji
        if not emoji or len(emoji) > 100:
            await interaction.response.send_message("❌ Emoji invalide.", ephemeral=True)
            return
        
        # Validation selon le type
        if type in ("user", "channel"):
            if not valeur.isdigit():
                await interaction.response.send_message("❌ Pour user/channel, la valeur doit être un ID numérique.", ephemeral=True)
                return
        
        reaction_id = db.add_auto_reaction(guild_id, type, valeur, emoji)
        
        type_names = {
            "keyword": "Mot-clé exact",
            "contains": "Contient le texte",
            "regex": "Regex",
            "user": "Utilisateur",
            "channel": "Salon"
        }
        
        embed = discord.Embed(title="✅ Auto-réaction ajoutée", color=EMBED_COLOR_SUCCESS)
        embed.add_field(name="ID", value=str(reaction_id), inline=True)
        embed.add_field(name="Type", value=type_names.get(type, type), inline=True)
        embed.add_field(name="Valeur", value=f"`{valeur}`", inline=True)
        embed.add_field(name="Réaction", value=emoji, inline=True)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="auto-react-list", description="Liste les réactions automatiques du serveur")
    @app_commands.checks.has_permissions(manage_messages=True)
    async def auto_react_list(self, interaction: discord.Interaction) -> None:
        db = self.bot.db
        guild_id = interaction.guild_id
        
        reactions = db.get_auto_reactions(guild_id)
        if not reactions:
            await interaction.response.send_message("📭 Aucune auto-réaction configurée.", ephemeral=True)
            return
        
        type_names = {
            "keyword": "🔤 Mot-clé exact",
            "contains": "📝 Contient",
            "regex": "🔍 Regex",
            "user": "👤 Utilisateur",
            "channel": "📍 Salon"
        }
        
        lines = []
        for r in reactions:
            status = "✅" if r["enabled"] else "❌"
            lines.append(
                f"{status} **#{r['id']}** — {type_names.get(r['trigger_type'], r['trigger_type'])}: "
                f"`{r['trigger_value']}` → {r['reaction']}"
            )
        
        embed = discord.Embed(
            title="🤖 Auto-réactions configurées",
            description="\n".join(lines)[:4000],
            color=EMBED_COLOR
        )
        embed.set_footer(text=f"{len(reactions)} règle(s)")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="auto-react-remove", description="Supprime une auto-réaction par son ID")
    @app_commands.describe(reaction_id="ID de la règle à supprimer")
    @app_commands.checks.has_permissions(administrator=True)
    async def auto_react_remove(self, interaction: discord.Interaction, reaction_id: int) -> None:
        db = self.bot.db
        success = db.remove_auto_reaction(reaction_id)
        if success:
            await interaction.response.send_message(f"✅ Auto-réaction #{reaction_id} supprimée.", ephemeral=True)
        else:
            await interaction.response.send_message(f"❌ Auto-réaction #{reaction_id} introuvable.", ephemeral=True)

    @app_commands.command(name="auto-react-toggle", description="Active/désactive une auto-réaction")
    @app_commands.describe(reaction_id="ID de la règle", enabled="Activer ou désactiver")
    @app_commands.checks.has_permissions(administrator=True)
    async def auto_react_toggle(self, interaction: discord.Interaction, reaction_id: int, enabled: bool) -> None:
        db = self.bot.db
        success = db.toggle_auto_reaction(reaction_id, enabled)
        if success:
            await interaction.response.send_message(
                f"✅ Auto-réaction #{reaction_id} {'activée' if enabled else 'désactivée'}.", ephemeral=True
            )
        else:
            await interaction.response.send_message(f"❌ Auto-réaction #{reaction_id} introuvable.", ephemeral=True)


def parse_duration(duration: str) -> datetime.timedelta | None:
    """Parse une durée type '10m', '2h', '1d'."""
    duration = duration.strip().lower()
    if not duration or len(duration) < 2:
        return None
    unit, value = duration[-1], duration[:-1]
    try:
        n = int(value)
    except ValueError:
        return None
    if unit == "s":
        return datetime.timedelta(seconds=n)
    if unit == "m":
        return datetime.timedelta(minutes=n)
    if unit == "h":
        return datetime.timedelta(hours=n)
    if unit == "d":
        return datetime.timedelta(days=n)
    return None


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Utility(bot))
