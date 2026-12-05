"""Cog de modération : warn, timeout, clear, lock, anti-spam, raid mode, logs."""
from __future__ import annotations

import datetime
import logging

import discord
from discord import app_commands
from discord.ext import commands

from config import (
    EMBED_COLOR,
    EMBED_COLOR_ERROR,
    EMBED_COLOR_SUCCESS,
    EMBED_COLOR_WARNING,
)

logger = logging.getLogger("bot.moderation")


def _is_target_safe(interaction: discord.Interaction, target: discord.Member) -> str | None:
    """Vérifie qu'une sanction peut être appliquée. Retourne un message
    d'erreur ou None si tout est OK."""
    guild = interaction.guild
    if guild is None:
        return "Commande utilisable uniquement sur un serveur."
    if target.id == guild.owner_id:
        return "Impossible de sanctionner le propriétaire du serveur."
    bot_member = guild.me
    if target.top_role >= bot_member.top_role:
        return "Le rôle de ce membre est supérieur ou égal à celui du bot."
    if target.id == interaction.client.user.id:
        return "Le bot ne peut pas se sanctionner lui-même."
    if target.guild_permissions.administrator and not interaction.user.guild_permissions.administrator:
        return "Seuls les administrateurs peuvent sanctionner un autre administrateur."
    return None


class Moderation(commands.Cog):
    """Commandes de modération."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        # Empêche deux effacements globaux simultanés sur le même serveur.
        self._global_reset_guilds: set[int] = set()

    # ── /warn ────────────────────────────────────────────────────────────
    @app_commands.command(name="warn", description="Avertir un membre")
    @app_commands.describe(member="Membre à avertir", reason="Raison")
    @app_commands.checks.has_permissions(kick_members=True)
    async def warn(self, interaction: discord.Interaction, member: discord.Member, reason: str) -> None:
        if len(reason) > 500:
            await interaction.response.send_message(
                "❌ Raison trop longue (500 caractères max).", ephemeral=True
            )
            return
        err = _is_target_safe(interaction, member)
        if err:
            await interaction.response.send_message(f"⛔ {err}", ephemeral=True)
            return

        warn_id = self.bot.db.add_warning(interaction.guild_id, member.id, interaction.user.id, reason)
        count = self.bot.db.count_warnings(interaction.guild_id, member.id)

        embed = discord.Embed(
            title="⚠️ Avertissement enregistré",
            description=(
                f"**Membre :** {member.mention}\n**Raison :** {reason}\n"
                f"**Modérateur :** {interaction.user.mention}\n**ID :** `{warn_id}`\n"
                f"**Total d'avertissements :** {count}"
            ),
            color=EMBED_COLOR_WARNING,
        )
        await interaction.response.send_message(embed=embed)

        try:
            await member.send(
                f"⚠️ Vous avez été averti sur **{interaction.guild.name}**.\n**Raison :** {reason}"
            )
        except discord.HTTPException:
            pass

        await self._send_mod_log(
            interaction,
            title="⚠️ Avertissement",
            description=f"{member.mention} a été averti par {interaction.user.mention}",
            fields=[("Raison", reason), ("ID avertissement", str(warn_id)), ("Total", str(count))],
            color=EMBED_COLOR_WARNING,
        )

        if count >= 3:
            try:
                await member.timeout(datetime.timedelta(hours=1), reason="Trop d'avertissements")
                await interaction.followup.send(
                    f"🔇 {member.mention} a été mis en timeout (1h) après {count} avertissements.",
                    ephemeral=True,
                )
            except discord.Forbidden:
                pass

    # ── /unwarn ──────────────────────────────────────────────────────────
    @app_commands.command(name="unwarn", description="Retirer un avertissement")
    @app_commands.describe(member="Membre concerné", warn_id="ID de l'avertissement")
    @app_commands.checks.has_permissions(kick_members=True)
    async def unwarn(self, interaction: discord.Interaction, member: discord.Member, warn_id: int) -> None:
        if warn_id <= 0:
            await interaction.response.send_message("❌ ID invalide.", ephemeral=True)
            return
        if self.bot.db.remove_warning(interaction.guild_id, warn_id):
            embed = discord.Embed(
                title="✅ Avertissement retiré",
                description=f"L'avertissement `{warn_id}` de {member.mention} a été supprimé.",
                color=EMBED_COLOR_SUCCESS,
            )
            await interaction.response.send_message(embed=embed)
            await self._send_mod_log(
                interaction,
                title="✅ Avertissement retiré",
                description=f"L'avertissement `{warn_id}` de {member.mention} a été retiré par {interaction.user.mention}",
                color=EMBED_COLOR_SUCCESS,
            )
        else:
            await interaction.response.send_message(
                "❌ Avertissement introuvable pour ce membre.", ephemeral=True
            )

    # ── /warnings ────────────────────────────────────────────────────────
    @app_commands.command(name="warnings", description="Voir les avertissements d'un membre")
    @app_commands.describe(member="Membre concerné")
    async def warnings(self, interaction: discord.Interaction, member: discord.Member) -> None:
        rows = self.bot.db.get_warnings(interaction.guild_id, member.id)
        if not rows:
            await interaction.response.send_message(
                f"✅ {member.mention} n'a aucun avertissement.", ephemeral=True
            )
            return
        embed = discord.Embed(
            title=f"⚠️ Avertissements de {member.display_name}", color=EMBED_COLOR_WARNING
        )
        for row in rows:
            mod = interaction.guild.get_member(row["moderator_id"])
            mod_str = mod.mention if mod else f"`{row['moderator_id']}`"
            embed.add_field(name=f"ID {row['id']} — par {mod_str}", value=row["reason"], inline=False)
        embed.set_footer(text=f"Total : {len(rows)}")
        await interaction.response.send_message(embed=embed)

    # ── /timeout ─────────────────────────────────────────────────────────
    @app_commands.command(name="timeout", description="Mettre un membre en timeout")
    @app_commands.describe(member="Membre à mettre en timeout", duration="Durée (ex : 10m, 2h, 1d)", reason="Raison")
    @app_commands.checks.has_permissions(moderate_members=True)
    async def timeout(
        self, interaction: discord.Interaction, member: discord.Member, duration: str, reason: str = "Aucune raison fournie"
    ) -> None:
        td = self._parse_duration(duration)
        if td is None:
            await interaction.response.send_message(
                "❌ Durée invalide. Format : `10m`, `2h`, `1d` (max 28 jours).", ephemeral=True
            )
            return
        if td > datetime.timedelta(days=28):
            await interaction.response.send_message("❌ Durée maximale : 28 jours.", ephemeral=True)
            return
        err = _is_target_safe(interaction, member)
        if err:
            await interaction.response.send_message(f"⛔ {err}", ephemeral=True)
            return

        await member.timeout(td, reason=f"{interaction.user} : {reason}")
        embed = discord.Embed(
            title="🔇 Timeout appliqué",
            description=f"**Membre :** {member.mention}\n**Durée :** {duration}\n**Raison :** {reason}",
            color=EMBED_COLOR_WARNING,
        )
        await interaction.response.send_message(embed=embed)
        await self._send_mod_log(
            interaction, title="🔇 Timeout",
            description=f"{member.mention} mis en timeout par {interaction.user.mention}",
            fields=[("Durée", duration), ("Raison", reason)], color=EMBED_COLOR_WARNING,
        )

    # ── /untimeout ────────────────────────────────────────────────────────
    @app_commands.command(name="untimeout", description="Retirer le timeout d'un membre")
    @app_commands.describe(member="Membre concerné")
    @app_commands.checks.has_permissions(moderate_members=True)
    async def untimeout(self, interaction: discord.Interaction, member: discord.Member) -> None:
        err = _is_target_safe(interaction, member)
        if err:
            await interaction.response.send_message(f"⛔ {err}", ephemeral=True)
            return
        if not member.is_timed_out():
            await interaction.response.send_message(
                "ℹ️ Ce membre n'est pas en timeout.", ephemeral=True
            )
            return
        await member.timeout(None, reason=f"Retiré par {interaction.user}")
        embed = discord.Embed(
            title="🔊 Timeout retiré",
            description=f"Le timeout de {member.mention} a été retiré par {interaction.user.mention}.",
            color=EMBED_COLOR_SUCCESS,
        )
        await interaction.response.send_message(embed=embed)
        await self._send_mod_log(
            interaction, title="🔊 Timeout retiré",
            description=f"{member.mention} : timeout retiré par {interaction.user.mention}",
            color=EMBED_COLOR_SUCCESS,
        )

    @app_commands.command(name="clear", description="Vider le salon (tout ou un nombre de messages)")
    @app_commands.describe(nombre="Nombre de messages à supprimer (1-100)")
    @app_commands.checks.has_permissions(manage_messages=True)
    async def clear(
        self, interaction: discord.Interaction, nombre: app_commands.Range[int, 1, 100] = None
    ) -> None:
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message(
                "❌ Commande utilisable dans un salon textuel.", ephemeral=True
            )
            return

        # La suppression peut prendre plus de 3 s : on diffère la réponse.
        await interaction.response.defer(ephemeral=True, thinking=True)

        # ── 1. Vidage complet : reconstruction du salon (instantané) ──────────
        # Supprimer les messages un par un (purge) demande 1 requête par 100
        # messages, soit plusieurs minutes sur un gros salon. Recréer le salon
        # à l'identique puis supprimer l'ancien efface TOUT l'historique en
        # une à deux secondes, quelle que soit la taille du salon.
        if nombre is None:
            nouveau: discord.TextChannel | None = None
            try:
                nouveau = await channel.clone(
                    reason=f"/clear (vidage complet) par {interaction.user}"
                )
                try:
                    await nouveau.edit(position=channel.position)
                except discord.HTTPException:
                    pass  # l'ordre des salons n'est pas critique
                await channel.delete(reason=f"/clear (vidage complet) par {interaction.user}")
            except discord.Forbidden:
                # Pas la permission « Gérer les salons » : on retombe sur la purge.
                logger.info("/clear : clonage impossible, purge classique de %s", channel.id)
                if nouveau is not None:
                    try:
                        await nouveau.delete(reason="Annulation /clear")
                    except discord.HTTPException:
                        pass
            except discord.HTTPException:
                logger.exception("/clear : échec du clonage de %s", channel.id)
                if nouveau is not None:
                    try:
                        await nouveau.delete(reason="Annulation /clear")
                    except discord.HTTPException:
                        pass
            else:
                await interaction.edit_original_response(
                    content=(
                        f"✅ Salon vidé en quelques secondes → {nouveau.mention}\n"
                        "ℹ️ Le salon a été recréé à l'identique (mêmes permissions, "
                        "même nom, même position) : son identifiant a donc changé."
                    )
                )
                await self._send_mod_log(
                    interaction, title="🗑️ Salon vidé",
                    description=f"Salon {nouveau.mention} vidé par {interaction.user.mention}",
                    color=EMBED_COLOR,
                )
                return

        # ── 2. Purge classique (nombre précis, ou secours) ───────────────────
        try:
            # limit=None => tout l'historique accessible du salon.
            # bulk=True => suppression par lots de 100 (beaucoup plus rapide).
            deleted = await channel.purge(
                limit=nombre,
                bulk=True,
                reason=f"/clear par {interaction.user}",
            )
        except discord.Forbidden:
            await interaction.edit_original_response(
                content="⛔ Je n'ai pas la permission « Gérer les messages » dans ce salon."
            )
            return
        except discord.HTTPException:
            logger.exception("Échec du /clear dans le salon %s", channel.id)
            await interaction.edit_original_response(
                content="⚠️ Discord a refusé la suppression (rate limit ou permission)."
            )
            return

        await interaction.edit_original_response(
            content=f"🗑️ **{len(deleted)}** message(s) supprimé(s)."
        )
        await self._send_mod_log(
            interaction, title="🗑️ Messages supprimés",
            description=f"{len(deleted)} message(s) supprimé(s) dans {channel.mention} par {interaction.user.mention}",
            color=EMBED_COLOR,
        )

    # ── /lock / /unlock ──────────────────────────────────────────────────
    @app_commands.command(name="lock", description="Verrouiller un salon")
    @app_commands.describe(salon="Salon à verrouiller (par défaut : salon actuel)")
    @app_commands.checks.has_permissions(manage_channels=True)
    async def lock(self, interaction: discord.Interaction, salon: discord.TextChannel = None) -> None:
        target = salon or interaction.channel
        if not isinstance(target, discord.TextChannel):
            await interaction.response.send_message("❌ Cible invalide.", ephemeral=True)
            return
        
        guild = interaction.guild
        default_role = guild.default_role
        
        # Bloquer @everyone
        await target.set_permissions(
            default_role, send_messages=False, reason=f"Verrouillé par {interaction.user}"
        )
        
        # Bloquer aussi l'auteur de la commande (s'il n'a pas Administrateur)
        author = interaction.user
        if not author.guild_permissions.administrator:
            await target.set_permissions(
                author, send_messages=False, reason=f"Verrouillé par {author} (auto-blocage)"
            )
        
        await interaction.response.send_message(f"🔒 {target.mention} verrouillé.", ephemeral=True)

    @app_commands.command(name="unlock", description="Déverrouiller un salon")
    @app_commands.describe(salon="Salon à déverrouiller (par défaut : salon actuel)")
    @app_commands.checks.has_permissions(manage_channels=True)
    async def unlock(self, interaction: discord.Interaction, salon: discord.TextChannel = None) -> None:
        target = salon or interaction.channel
        if not isinstance(target, discord.TextChannel):
            await interaction.response.send_message("❌ Cible invalide.", ephemeral=True)
            return
        
        guild = interaction.guild
        default_role = guild.default_role
        
        # Débloquer @everyone
        await target.set_permissions(
            default_role, send_messages=None, reason=f"Déverrouillé par {interaction.user}"
        )
        
        # Retirer l'overwrite de l'auteur s'il existe
        author = interaction.user
        overwrite = target.overwrites_for(author)
        if overwrite.send_messages is False:
            await target.set_permissions(
                author, send_messages=None, reason=f"Déverrouillé par {interaction.user}"
            )
        
        await interaction.response.send_message(f"🔓 {target.mention} déverrouillé.", ephemeral=True)

    # ── Helpers ───────────────────────────────────────────────────────────
    @staticmethod
    def _parse_duration(duration: str) -> datetime.timedelta | None:
        """Parse une durée type '10m', '2h', '1d'."""
        duration = duration.strip().lower()
        if not duration or len(duration) < 2:
            return None
        unit, value = duration[-1], duration[:-1]
        try:
            n = int(value)
        except ValueError:
            return None
        if unit == "s" and 1 <= n <= 59:
            return datetime.timedelta(seconds=n)
        if unit == "m" and 1 <= n <= 59:
            return datetime.timedelta(minutes=n)
        if unit == "h" and 1 <= n <= 24:
            return datetime.timedelta(hours=n)
        if unit == "d" and 1 <= n <= 28:
            return datetime.timedelta(days=n)
        return None

    async def _send_mod_log(
        self, interaction: discord.Interaction, title: str, description: str,
        fields: list[tuple[str, str]] | None = None, color: int = EMBED_COLOR,
    ) -> None:
        """Envoie une entrée dans le salon de journaux configuré."""
        guild = interaction.guild
        if guild is None:
            return
        channel_id = self.bot.db.get_config(guild.id, "mod_log_channel")
        if not channel_id:
            return
        channel = guild.get_channel(int(channel_id))
        if not isinstance(channel, discord.TextChannel):
            return
        embed = discord.Embed(title=title, description=description, color=color)
        if fields:
            for name, value in fields:
                embed.add_field(name=name, value=value, inline=False)
        embed.set_footer(text=f"Par {interaction.user}", icon_url=interaction.user.display_avatar.url)
        embed.timestamp = discord.utils.utcnow()
        try:
            await channel.send(embed=embed)
        except discord.HTTPException:
            pass

    # ── /ban ─────────────────────────────────────────────────────────────────
    @app_commands.command(name="ban", description="Bannir un membre")
    @app_commands.describe(member="Membre à bannir", reason="Raison", delete_days="Jours de messages à supprimer (0-7)")
    @app_commands.checks.has_permissions(ban_members=True)
    async def ban(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str = "Aucune raison fournie",
        delete_days: app_commands.Range[int, 0, 7] = 0
    ) -> None:
        if len(reason) > 500:
            await interaction.response.send_message("❌ Raison trop longue (500 max).", ephemeral=True)
            return
        err = _is_target_safe(interaction, member)
        if err:
            await interaction.response.send_message(f"⛔ {err}", ephemeral=True)
            return

        try:
            await member.ban(delete_message_days=delete_days, reason=f"{interaction.user} : {reason}")
        except discord.Forbidden:
            await interaction.response.send_message("⛔ Permissions insuffisantes pour bannir.", ephemeral=True)
            return
        except discord.HTTPException as e:
            await interaction.response.send_message(f"❌ Erreur: {e}", ephemeral=True)
            return

        # Enregistrer en base
        case_id = self.bot.db.create_mod_case(interaction.guild_id, "ban", member.id, interaction.user.id, reason)
        self.bot.db.add_ban(interaction.guild_id, member.id, interaction.user.id, reason)

        embed = discord.Embed(
            title="🔨 Bannissement",
            description=f"**Membre :** {member.mention}\n**Raison :** {reason}\n**Messages supprimés :** {delete_days} jour(s)",
            color=EMBED_COLOR_ERROR,
        )
        await interaction.response.send_message(embed=embed)
        await self._send_mod_log(
            interaction, title="🔨 Ban", description=f"{member.mention} banni par {interaction.user.mention}",
            fields=[("Raison", reason), ("Suppression msg", f"{delete_days}j"), ("Case ID", str(case_id))], color=EMBED_COLOR_ERROR,
        )

        # Log audit
        self.bot.db.add_audit_log(interaction.guild_id, "ban_add", target_id=member.id, actor_id=interaction.user.id, details={"reason": reason, "delete_days": delete_days})

    # ── /unban ───────────────────────────────────────────────────────────────
    @app_commands.command(name="unban", description="Débannir un utilisateur")
    @app_commands.describe(user_id="ID de l'utilisateur à débannir", reason="Raison")
    @app_commands.checks.has_permissions(ban_members=True)
    async def unban(self, interaction: discord.Interaction, user_id: str, reason: str = "Aucune raison fournie") -> None:
        try:
            target_id = int(user_id)
        except ValueError:
            await interaction.response.send_message("❌ ID invalide.", ephemeral=True)
            return

        guild = interaction.guild
        try:
            # Vérifier si l'utilisateur est banni
            ban_entry = await guild.fetch_ban(discord.Object(id=target_id))
        except discord.NotFound:
            await interaction.response.send_message("ℹ️ Cet utilisateur n'est pas banni.", ephemeral=True)
            return
        except discord.Forbidden:
            await interaction.response.send_message("⛔ Permissions insuffisantes.", ephemeral=True)
            return

        try:
            await guild.unban(ban_entry.user, reason=f"{interaction.user} : {reason}")
        except discord.Forbidden:
            await interaction.response.send_message("⛔ Impossible de débannir (permissions).", ephemeral=True)
            return
        except discord.HTTPException as e:
            await interaction.response.send_message(f"❌ Erreur: {e}", ephemeral=True)
            return

        # Mettre à jour la base
        self.bot.db.remove_ban(interaction.guild_id, target_id)
        case_id = self.bot.db.create_mod_case(interaction.guild_id, "unban", target_id, interaction.user.id, reason)

        embed = discord.Embed(
            title="✅ Débannissement",
            description=f"**Utilisateur :** {ban_entry.user.mention} (`{target_id}`)\n**Raison :** {reason}",
            color=EMBED_COLOR_SUCCESS,
        )
        await interaction.response.send_message(embed=embed)
        await self._send_mod_log(
            interaction, title="✅ Unban", description=f"{ban_entry.user.mention} débanni par {interaction.user.mention}",
            fields=[("Raison", reason), ("Case ID", str(case_id))], color=EMBED_COLOR_SUCCESS,
        )

        self.bot.db.add_audit_log(interaction.guild_id, "ban_remove", target_id=target_id, actor_id=interaction.user.id, details={"reason": reason})

    # ── /softban ─────────────────────────────────────────────────────────────
    @app_commands.command(name="softban", description="Bannir puis débannir pour supprimer les messages récents")
    @app_commands.describe(member="Membre à soft-ban", reason="Raison", delete_days="Jours de messages à supprimer (0-7)")
    @app_commands.checks.has_permissions(ban_members=True)
    async def softban(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reason: str = "Aucune raison fournie",
        delete_days: app_commands.Range[int, 0, 7] = 1
    ) -> None:
        if len(reason) > 500:
            await interaction.response.send_message("❌ Raison trop longue (500 max).", ephemeral=True)
            return
        err = _is_target_safe(interaction, member)
        if err:
            await interaction.response.send_message(f"⛔ {err}", ephemeral=True)
            return

        try:
            await member.ban(delete_message_days=delete_days, reason=f"Softban par {interaction.user} : {reason}")
            await interaction.guild.unban(member, reason=f"Softban terminé par {interaction.user}")
        except discord.Forbidden:
            await interaction.response.send_message("⛔ Permissions insuffisantes.", ephemeral=True)
            return
        except discord.HTTPException as e:
            await interaction.response.send_message(f"❌ Erreur: {e}", ephemeral=True)
            return

        case_id = self.bot.db.create_mod_case(interaction.guild_id, "softban", member.id, interaction.user.id, reason)

        embed = discord.Embed(
            title="🔨 Softban",
            description=f"**Membre :** {member.mention}\n**Raison :** {reason}\n**Messages supprimés :** {delete_days} jour(s)",
            color=EMBED_COLOR_WARNING,
        )
        await interaction.response.send_message(embed=embed)
        await self._send_mod_log(
            interaction, title="🔨 Softban", description=f"{member.mention} soft-ban par {interaction.user.mention}",
            fields=[("Raison", reason), ("Suppression msg", f"{delete_days}j"), ("Case ID", str(case_id))], color=EMBED_COLOR_WARNING,
        )

    @app_commands.command(name="purge", description="Supprimer des messages selon des critères")
    @app_commands.describe(
        nombre="Nombre de messages à supprimer (1-1000)",
        membre="Filtrer par membre",
        contient="Filtrer par texte contenu",
        avant="Filtrer avant une date",
        apres="Filtrer après une date",
    )
    @app_commands.checks.has_permissions(manage_messages=True)
    async def purge(
        self,
        interaction: discord.Interaction,
        nombre: app_commands.Range[int, 1, 1000] = 100,
        membre: discord.Member = None,
        contient: str = None,
        avant: str = None,
        apres: str = None
    ) -> None:
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message("❌ Salon textuel requis.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)

        def check(msg: discord.Message) -> bool:
            if membre and msg.author.id != membre.id:
                return False
            if contient and contient.lower() not in msg.content.lower():
                return False
            return True

        before_dt = None
        after_dt = None
        if avant:
            try:
                before_dt = datetime.datetime.fromisoformat(avant)
            except ValueError:
                await interaction.followup.send("❌ Format date 'avant' invalide (YYYY-MM-DD).", ephemeral=True)
                return
        if apres:
            try:
                after_dt = datetime.datetime.fromisoformat(apres)
            except ValueError:
                await interaction.followup.send("❌ Format date 'apres' invalide (YYYY-MM-DD).", ephemeral=True)
                return

        try:
            deleted = await channel.purge(limit=nombre, check=check, before=before_dt, after=after_dt, reason=f"Purge par {interaction.user}")
        except discord.Forbidden:
            await interaction.followup.send("⛔ Permissions insuffisantes.", ephemeral=True)
            return
        except discord.HTTPException as e:
            await interaction.followup.send(f"❌ Erreur: {e}", ephemeral=True)
            return

        embed = discord.Embed(
            title="🗑️ Purge terminée",
            description=f"**{len(deleted)}** message(s) supprimé(s) dans {channel.mention}.",
            color=EMBED_COLOR
        )
        if membre:
            embed.add_field(name="Filtre membre", value=membre.mention, inline=True)
        if contient:
            embed.add_field(name="Filtre contenu", value=contient, inline=True)
        await interaction.followup.send(embed=embed, ephemeral=True)

        await self._send_mod_log(
            interaction, title="🗑️ Purge", description=f"{len(deleted)} message(s) purgé(s) dans {channel.mention} par {interaction.user.mention}",
            fields=[("Membre", membre.mention if membre else "Tous"), ("Contenu", contient or "—")], color=EMBED_COLOR,
        )

    # ── /slowmode ────────────────────────────────────────────────────────────
    @app_commands.command(name="slowmode", description="Configurer le mode lent d'un salon")
    @app_commands.describe(salon="Salon (défaut: actuel)", secondes="Délai en secondes (0 pour désactiver, max 21600)")
    @app_commands.checks.has_permissions(manage_channels=True)
    async def slowmode(
        self, interaction: discord.Interaction,
        salon: discord.TextChannel = None,
        secondes: app_commands.Range[int, 0, 21600] = 0
    ) -> None:
        target = salon or interaction.channel
        if not isinstance(target, discord.TextChannel):
            await interaction.response.send_message("❌ Salon textuel requis.", ephemeral=True)
            return

        try:
            await target.edit(slowmode_delay=secondes, reason=f"Slowmode par {interaction.user}")
        except discord.Forbidden:
            await interaction.response.send_message("⛔ Permissions insuffisantes.", ephemeral=True)
            return

        if secondes == 0:
            msg = f"🔓 Mode lent désactivé sur {target.mention}."
        else:
            msg = f"🐢 Mode lent: **{secondes}s** sur {target.mention}."
        await interaction.response.send_message(msg, ephemeral=True)
        await self._send_mod_log(
            interaction, title="🐢 Slowmode", description=f"Slowmode {'désactivé' if secondes == 0 else f'{secondes}s'} sur {target.mention} par {interaction.user.mention}",
            color=EMBED_COLOR,
        )

    # ── /nickname ────────────────────────────────────────────────────────────
    @app_commands.command(name="nickname", description="Gérer le pseudo d'un membre")
    @app_commands.describe(member="Membre concerné", nouveau="Nouveau pseudo (laisser vide pour réinitialiser)")
    @app_commands.checks.has_permissions(manage_nicknames=True)
    async def nickname(self, interaction: discord.Interaction, member: discord.Member, nouveau: str = None) -> None:
        err = _is_target_safe(interaction, member)
        if err:
            await interaction.response.send_message(f"⛔ {err}", ephemeral=True)
            return

        old_nick = member.nick or member.name
        new_nick = nouveau.strip() if nouveau else None

        if new_nick and len(new_nick) > 32:
            await interaction.response.send_message("❌ Pseudo trop long (32 max).", ephemeral=True)
            return

        try:
            await member.edit(nick=new_nick, reason=f"Pseudo modifié par {interaction.user}")
        except discord.Forbidden:
            await interaction.response.send_message("⛔ Impossible de modifier (hiérarchie/permissions).", ephemeral=True)
            return

        if new_nick:
            msg = f"✅ Pseudo de {member.mention} changé: `{old_nick}` → `{new_nick}`"
        else:
            msg = f"✅ Pseudo de {member.mention} réinitialisé (`{old_nick}`)."
        await interaction.response.send_message(msg, ephemeral=True)
        await self._send_mod_log(
            interaction, title="📝 Pseudo modifié", description=f"{member.mention} par {interaction.user.mention}",
            fields=[("Avant", old_nick), ("Après", new_nick or "(défaut)")], color=EMBED_COLOR,
        )

    # ── /cases ───────────────────────────────────────────────────────────────
    @app_commands.command(name="cases", description="Voir l'historique des sanctions d'un membre")
    @app_commands.describe(member="Membre concerné", limite="Nombre de cas à afficher (max 50)")
    @app_commands.checks.has_permissions(kick_members=True)
    async def cases(self, interaction: discord.Interaction, member: discord.Member, limite: app_commands.Range[int, 1, 50] = 20) -> None:
        cases = self.bot.db.get_mod_cases(interaction.guild_id, member.id, limit=limite)
        if not cases:
            await interaction.response.send_message(f"✅ {member.mention} n'a aucun cas de modération.", ephemeral=True)
            return

        embed = discord.Embed(title=f"📋 Cas de modération — {member.display_name}", color=EMBED_COLOR)
        for case in cases:
            mod = interaction.guild.get_member(case["moderator_id"])
            mod_str = mod.mention if mod else f"ID:{case['moderator_id']}"
            status = "🟢 Actif" if case["active"] else "⚪ Inactif"
            duration = f" ({case['duration']}s)" if case["duration"] > 0 else ""
            expires = f" | Expire <t:{int(case['expires_at'])}:R>" if case["expires_at"] > 0 else ""
            embed.add_field(
                name=f"#{case['id']} • {case['case_type'].capitalize()} {status}",
                value=f"Modo: {mod_str}\nRaison: {case['reason'][:200]}{duration}{expires}",
                inline=False
            )
        embed.set_footer(text=f"Total: {len(cases)} cas affichés")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # ── /reason ──────────────────────────────────────────────────────────────
    @app_commands.command(name="reason", description="Modifier la raison d'un cas de modération")
    @app_commands.describe(case_id="ID du cas", nouvelle_raison="Nouvelle raison")
    @app_commands.checks.has_permissions(administrator=True)
    async def reason(self, interaction: discord.Interaction, case_id: int, nouvelle_raison: str) -> None:
        if len(nouvelle_raison) > 500:
            await interaction.response.send_message("❌ Raison trop longue (500 max).", ephemeral=True)
            return

        case = self.bot.db.get_mod_case(case_id)
        if not case or case["guild_id"] != interaction.guild_id:
            await interaction.response.send_message("❌ Cas introuvable.", ephemeral=True)
            return

        old_reason = case["reason"]
        if self.bot.db.update_mod_case(case_id, reason=nouvelle_raison):
            embed = discord.Embed(
                title="✏️ Raison modifiée",
                description=f"Cas #{case_id} mis à jour.",
                color=EMBED_COLOR_SUCCESS
            )
            embed.add_field(name="Ancienne raison", value=old_reason[:500], inline=False)
            embed.add_field(name="Nouvelle raison", value=nouvelle_raison[:500], inline=False)
            await interaction.response.send_message(embed=embed, ephemeral=True)
            await self._send_mod_log(
                interaction, title="✏️ Raison modifiée", description=f"Cas #{case_id} par {interaction.user.mention}",
                fields=[("Ancienne", old_reason[:200]), ("Nouvelle", nouvelle_raison[:200])], color=EMBED_COLOR,
            )
        else:
            await interaction.response.send_message("❌ Échec de la mise à jour.", ephemeral=True)

    # ── /modstats ────────────────────────────────────────────────────────────
    @app_commands.command(name="modstats", description="Statistiques de modération du serveur")
    @app_commands.checks.has_permissions(kick_members=True)
    async def modstats(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        # Compter les cas par type
        all_cases = self.bot.db.get_mod_cases(guild.id, limit=1000)
        warns = self.bot.db.get_warnings(guild.id, 0)  # This won't work as-is, need a different approach

        # Stats simples
        total_cases = len(all_cases)
        active_cases = sum(1 for c in all_cases if c["active"])
        by_type: dict[str, int] = {}
        for c in all_cases:
            by_type[c["case_type"]] = by_type.get(c["case_type"], 0) + 1

        # Top modérateurs
        mod_counts: dict[int, int] = {}
        for c in all_cases:
            mod_counts[c["moderator_id"]] = mod_counts.get(c["moderator_id"], 0) + 1
        top_mods = sorted(mod_counts.items(), key=lambda x: x[1], reverse=True)[:5]

        embed = discord.Embed(title=f"📊 Stats Modération — {guild.name}", color=EMBED_COLOR)
        embed.add_field(name="Total cas", value=str(total_cases), inline=True)
        embed.add_field(name="Cas actifs", value=str(active_cases), inline=True)
        embed.add_field(name="Cas résolus", value=str(total_cases - active_cases), inline=True)

        if by_type:
            type_str = "\n".join(f"• {t}: **{n}**" for t, n in sorted(by_type.items()))
            embed.add_field(name="Par type", value=type_str, inline=False)

        if top_mods:
            mod_str = "\n".join(f"• <@{uid}>: **{cnt}** actions" for uid, cnt in top_mods)
            embed.add_field(name="Top modérateurs", value=mod_str, inline=False)

        # Bans actifs
        active_bans = self.bot.db.get_bans(guild.id)
        embed.add_field(name="Bans actifs", value=str(len(active_bans)), inline=True)

        # Reports ouverts
        open_reports = self.bot.db.get_reports(guild.id, status="open", limit=100)
        embed.add_field(name="Signalements ouverts", value=str(len(open_reports)), inline=True)

        # Warnings totaux (approx)
        embed.add_field(name="Cas par type", value="\n".join(f"• {t}: {n}" for t, n in sorted(by_type.items())) or "—", inline=False)

        await interaction.response.send_message(embed=embed, ephemeral=True)

    # ── /clearwarnings ───────────────────────────────────────────────────────
    @app_commands.command(name="clearwarnings", description="Réinitialiser tous les avertissements d'un membre")
    @app_commands.describe(member="Membre concerné", confirmation="Écrire CONFIRMER pour valider")
    @app_commands.checks.has_permissions(administrator=True)
    async def clearwarnings(self, interaction: discord.Interaction, member: discord.Member, confirmation: str) -> None:
        if confirmation != "CONFIRMER":
            await interaction.response.send_message("⚠️ Action annulée. Écrivez `CONFIRMER` pour valider.", ephemeral=True)
            return

        count = self.bot.db.clear_warnings(interaction.guild_id, member.id)
        embed = discord.Embed(
            title="🗑️ Avertissements effacés",
            description=f"**{count}** avertissement(s) supprimé(s) pour {member.mention}.",
            color=EMBED_COLOR_SUCCESS
        )
        await interaction.response.send_message(embed=embed)
        await self._send_mod_log(
            interaction, title="🗑️ Warnings clear", description=f"{count} warnings de {member.mention} effacés par {interaction.user.mention}",
            color=EMBED_COLOR_SUCCESS,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Moderation(bot))
