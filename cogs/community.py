"""Cog communautaire : bienvenue, suggestions, sondages, giveaways, rôles, tickets."""
from __future__ import annotations

import asyncio
import datetime
import logging
import random
import re
import time
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands, tasks

from cogs.tickets import TicketPanelView

from config import EMBED_COLOR, EMBED_COLOR_SUCCESS, EMBED_COLOR_WARNING
from emergency import proactive_allowed

logger = logging.getLogger("bot.community")


_DURATION_PART = re.compile(r"(\d+)\s*([smhd])", re.IGNORECASE)
_DURATION_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_giveaway_duration(duration: str) -> datetime.timedelta | None:
    """Parse '30m', '2h', '1d', '1h30m' ou un nombre de secondes."""
    text = str(duration or "").strip().lower()
    if not text:
        return None
    if text.isdigit():
        return datetime.timedelta(seconds=int(text))
    parts = _DURATION_PART.findall(text)
    if not parts:
        return None
    reste = _DURATION_PART.sub("", text).strip()
    if any(ch.isdigit() for ch in reste):
        return None
    total = sum(int(amount) * _DURATION_UNITS[unit.lower()] for amount, unit in parts)
    return datetime.timedelta(seconds=total) if total > 0 else None


def _row_value(row: Any, key: str, default: Any = None) -> Any:
    """Lit une clé depuis un sqlite3.Row, un dict ou un objet simple."""
    try:
        if key in row.keys():
            return row[key]
    except Exception:
        pass
    if isinstance(row, dict):
        return row.get(key, default)
    return getattr(row, key, default)


def participant_ids(row: Any) -> list[int]:
    raw = str(_row_value(row, "participants", "") or "")
    result: list[int] = []
    for item in raw.split(","):
        item = item.strip()
        if item.isdigit():
            result.append(int(item))
    return result


def _member_mention(member: Any, fallback_id: int = 0) -> str:
    mention = getattr(member, "mention", None)
    if mention:
        return str(mention)
    member_id = getattr(member, "id", 0) or fallback_id
    return f"<@{member_id}>"


def winner_ids(row: Any) -> list[int]:
    raw = str(_row_value(row, "winner_ids", "") or "")
    result: list[int] = []
    for item in raw.split(","):
        item = item.strip()
        if item.isdigit():
            result.append(int(item))
    return result


def build_giveaway_embed(row: Any, *, winners: list[int] | None = None) -> discord.Embed:
    """Construit l'embed du giveaway selon son statut."""
    status = str(_row_value(row, "status", "active") or "active").lower()
    prize = str(_row_value(row, "prize", "???") or "???")
    count = max(1, int(_row_value(row, "winners", 1) or 1))
    participants = participant_ids(row)
    end_at = int(float(_row_value(row, "end_at", 0) or 0))
    giveaway_id = _row_value(row, "id", "")
    host_id = _row_value(row, "host_id", "")

    if status == "cancelled":
        embed = discord.Embed(
            title="🚫 Giveaway annulé",
            description=f"**Lot :** {prize}\nCe giveaway a été annulé par l'équipe.",
            color=discord.Color.red(),
        )
    elif status == "ended":
        chosen = winners if winners is not None else winner_ids(row)
        mentions = " ".join(f"<@{uid}>" for uid in chosen) if chosen else "aucun participant"
        embed = discord.Embed(
            title="🎉 Giveaway terminé",
            description=(
                f"**Lot :** {prize}\n**Gagnant(s) :** {mentions}\n"
                f"**Participants :** {len(participants)}"
            ),
            color=discord.Color.gold(),
        )
    else:
        embed = discord.Embed(
            title="🎉 Giveaway",
            description=(
                f"**Lot :** {prize}\n**Gagnants :** {count}\n"
                f"**Participants :** {len(participants)}\n"
                f"**Fin :** <t:{end_at}:R>\n"
                + (f"**Organisé par :** <@{host_id}>\n" if host_id else "")
                + "Cliquez sur le bouton pour participer."
            ),
            color=EMBED_COLOR,
        )
    embed.set_footer(text=f"Giveaway #{giveaway_id}" if giveaway_id else "Giveaway")
    return embed


class SuggestionModal(discord.ui.Modal, title="Nouvelle suggestion"):
    content = discord.ui.TextInput(
        label="Votre suggestion", style=discord.TextStyle.paragraph,
        placeholder="Décrivez votre idée…", max_length=2000,
    )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        db = interaction.client.db
        channel_id = db.get_config(guild.id, "suggestion_channel")
        if not channel_id:
            await interaction.response.send_message(
                "❌ Le salon de suggestions n'est pas configuré. Utilisez `/suggestion configurer`.",
                ephemeral=True,
            )
            return
        channel = guild.get_channel(int(channel_id))
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message("❌ Salon de suggestions introuvable.", ephemeral=True)
            return
        embed = discord.Embed(title="💡 Nouvelle suggestion", description=self.content.value, color=EMBED_COLOR)
        embed.set_author(name=interaction.user.display_name, icon_url=interaction.user.display_avatar.url)
        embed.timestamp = discord.utils.utcnow()
        view = SuggestionVoteView()
        message = await channel.send(embed=embed, view=view)
        db.create_suggestion(message.id, guild.id, interaction.user.id, self.content.value)
        await interaction.response.send_message(f"✅ Suggestion publiée dans {channel.mention}.", ephemeral=True)


class SuggestionVoteView(discord.ui.View):
    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(label="0", style=discord.ButtonStyle.success, emoji="👍", custom_id="suggestion_up")
    async def upvote(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        result = interaction.client.db.vote_suggestion(interaction.message.id, True)
        if result is None:
            await interaction.response.send_message("❌ Suggestion introuvable.", ephemeral=True)
            return
        await self._refresh(interaction)
        await interaction.response.defer()

    @discord.ui.button(label="0", style=discord.ButtonStyle.danger, emoji="👎", custom_id="suggestion_down")
    async def downvote(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        result = interaction.client.db.vote_suggestion(interaction.message.id, False)
        if result is None:
            await interaction.response.send_message("❌ Suggestion introuvable.", ephemeral=True)
            return
        await self._refresh(interaction)
        await interaction.response.defer()

    async def _refresh(self, interaction: discord.Interaction) -> None:
        row = interaction.client.db.get_suggestion(interaction.message.id)
        if row is None:
            return
        up = interaction.message.components[0].children[0]
        down = interaction.message.components[0].children[1]
        up.label = str(row["upvotes"])
        down.label = str(row["downvotes"])
        await interaction.message.edit(components=interaction.message.components)


class GiveawayModal(discord.ui.Modal, title="Créer un giveaway"):
    prize = discord.ui.TextInput(label="Récompense", placeholder="Ex : Nitro 1 mois", max_length=200)
    duration = discord.ui.TextInput(label="Durée (ex : 1h, 30m, 2d)", placeholder="1h", max_length=10)
    winners = discord.ui.TextInput(label="Nombre de gagnants", placeholder="1", max_length=2, default="1")

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            n_winners = int(self.winners.value)
        except ValueError:
            await interaction.response.send_message("❌ Nombre de gagnants invalide.", ephemeral=True)
            return
        if n_winners < 1 or n_winners > 20:
            await interaction.response.send_message("❌ Nombre de gagnants entre 1 et 20.", ephemeral=True)
            return
        duration = parse_giveaway_duration(self.duration.value)
        if duration is None or duration < datetime.timedelta(minutes=1):
            await interaction.response.send_message(
                "❌ Durée invalide (min 1 minute). Format : `30m`, `2h`, `1d`.", ephemeral=True
            )
            return
        end_at = time.time() + duration.total_seconds()
        preview = {
            "prize": self.prize.value,
            "winners": n_winners,
            "end_at": end_at,
            "host_id": interaction.user.id,
            "status": "active",
            "participants": "",
        }
        view = GiveawayJoinView()
        await interaction.response.send_message(embed=build_giveaway_embed(preview), view=view)
        message = await interaction.original_response()
        interaction.client.db.create_giveaway(
            interaction.guild_id, interaction.channel_id, message.id,
            self.prize.value, n_winners, end_at, interaction.user.id,
        )


class GiveawayJoinView(discord.ui.View):
    def __init__(self, count: int = 0) -> None:
        super().__init__(timeout=None)
        self.join.label = f"{count} participant(s)"

    @discord.ui.button(label="0 participant(s)", style=discord.ButtonStyle.primary, emoji="🎉",
                       custom_id="giveaway_join")
    async def join(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        row = interaction.client.db.get_giveaway_by_message(interaction.message.id)
        if row is None or _row_value(row, "status") != "active":
            await interaction.response.send_message("❌ Ce giveaway est terminé.", ephemeral=True)
            return
        current = len(participant_ids(row))
        if not interaction.client.db.add_giveaway_participant(interaction.message.id, interaction.user.id):
            await interaction.response.send_message("⚠️ Vous participez déjà.", ephemeral=True)
            return
        updated = interaction.client.db.get_giveaway_by_message(interaction.message.id) or row
        try:
            await interaction.message.edit(
                embed=build_giveaway_embed(updated),
                view=GiveawayJoinView(current + 1),
            )
        except Exception:
            logger.debug("Impossible de rafraîchir le message de giveaway", exc_info=True)
        await interaction.response.send_message("✅ Participation enregistrée !", ephemeral=True)


class Community(commands.Cog):
    """Commandes communautaires."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        add_view = getattr(bot, "add_view", None)
        if callable(add_view):
            # Vues persistantes : les boutons restent actifs après un redémarrage.
            add_view(GiveawayJoinView())
            add_view(SuggestionVoteView())
        self.giveaway_checker.start()
        self.reminder_checker.start()

    def cog_unload(self) -> None:
        self.giveaway_checker.cancel()
        self.reminder_checker.cancel()

    @tasks.loop(seconds=30)
    async def giveaway_checker(self) -> None:
        """Termine les giveaways dont le délai est écoulé."""
        if not proactive_allowed():
            return
        try:
            rows = self.bot.db.get_active_giveaways()
        except Exception:
            logger.exception("Erreur giveaway_checker")
            return
        for row in rows:
            try:
                await self._finish_giveaway(row)
            except Exception:
                logger.exception("Erreur de fin du giveaway %s", row["id"])

    def _db_call(self, name: str, *args: Any, default: Any = None) -> Any:
        method = getattr(self.bot.db, name, None)
        if not callable(method):
            return default
        try:
            return method(*args)
        except Exception:
            logger.debug("Échec db.%s", name, exc_info=True)
            return default

    @staticmethod
    def _updated_row(row: Any, **changes: Any) -> dict[str, Any]:
        try:
            data = {key: _row_value(row, key) for key in row.keys()}
        except Exception:
            data = dict(row) if isinstance(row, dict) else {}
        data.update(changes)
        return data

    async def _resolve_giveaway_message(self, row: Any) -> tuple[Any, Any]:
        guild = self.bot.get_guild(int(_row_value(row, "guild_id", 0) or 0))
        if guild is None:
            return None, None
        channel = guild.get_channel(int(_row_value(row, "channel_id", 0) or 0))
        if not isinstance(channel, discord.TextChannel):
            return guild, None
        try:
            message = await channel.fetch_message(int(_row_value(row, "message_id", 0) or 0))
        except Exception:
            return guild, None
        return guild, message

    async def _edit_giveaway_message(self, message: Any, row: Any, *, winners: list[int] | None = None) -> None:
        if message is None:
            return
        try:
            await message.edit(embed=build_giveaway_embed(row, winners=winners), view=discord.ui.View())
        except Exception:
            logger.debug("Impossible de mettre à jour le message du giveaway", exc_info=True)

    async def refresh_giveaway_message(self, row: Any) -> bool:
        """Rafraîchit embed + bouton d'un giveaway actif."""
        if str(_row_value(row, "status", "active")).lower() != "active":
            return False
        _guild, message = await self._resolve_giveaway_message(row)
        if message is None:
            return False
        try:
            await message.edit(
                embed=build_giveaway_embed(row),
                view=GiveawayJoinView(len(participant_ids(row))),
            )
            return True
        except Exception:
            logger.debug("Impossible de rafraîchir le giveaway actif", exc_info=True)
            return False

    async def refresh_active_giveaways(self) -> None:
        rows = self._db_call("get_running_giveaways", default=[]) or []
        for row in rows:
            try:
                await self.refresh_giveaway_message(row)
            except Exception:
                logger.debug("Échec du rafraîchissement d'un giveaway", exc_info=True)

    async def _finish_giveaway(self, row) -> list[int]:
        giveaway_id = int(_row_value(row, "id", 0) or 0)
        guild, message = await self._resolve_giveaway_message(row)
        participants = participant_ids(row)
        members: list[Any] = []
        uid_by_member: dict[int, int] = {}
        if guild is not None:
            for uid in participants:
                member = guild.get_member(uid)
                if member is not None:
                    members.append(member)
                    uid_by_member[id(member)] = uid
        count = max(1, int(_row_value(row, "winners", 1) or 1))
        if members:
            chosen = random.sample(members, min(count, len(members)))
            winner_ids_list = [
                int(uid_by_member.get(id(member), getattr(member, "id", 0) or 0))
                for member in chosen
            ]
            mentions = " ".join(
                _member_mention(member, uid_by_member.get(id(member), 0))
                for member in chosen
            )
        else:
            winner_ids_list = random.sample(participants, min(count, len(participants)))
            mentions = " ".join(f"<@{uid}>" for uid in winner_ids_list)

        self.bot.db.end_giveaway(giveaway_id)
        self._db_call("set_giveaway_winners", giveaway_id, winner_ids_list)
        updated = self._updated_row(
            row, status="ended", winner_ids=",".join(str(uid) for uid in winner_ids_list)
        )
        await self._edit_giveaway_message(message, updated, winners=winner_ids_list)
        if message is not None:
            prize = _row_value(row, "prize", "???")
            if winner_ids_list:
                text = f"🎉 Félicitations {mentions}, vous avez gagné : **{prize}** !"
            else:
                text = "🎉 Giveaway terminé — aucun participant."
            try:
                await message.reply(text)
            except Exception:
                logger.debug("Impossible d'annoncer les gagnants", exc_info=True)
        return winner_ids_list

    async def _cancel_giveaway(self, row) -> bool:
        giveaway_id = int(_row_value(row, "id", 0) or 0)
        if not self._db_call("cancel_giveaway", giveaway_id):
            self._db_call("update_giveaway", giveaway_id, status="cancelled")
        _guild, message = await self._resolve_giveaway_message(row)
        updated = self._updated_row(row, status="cancelled")
        await self._edit_giveaway_message(message, updated)
        if message is not None:
            try:
                await message.reply("🚫 Ce giveaway a été annulé.")
            except Exception:
                logger.debug("Impossible d'annoncer l'annulation", exc_info=True)
        return True

    async def _reroll_giveaway(self, row) -> list[int]:
        if str(_row_value(row, "status", "")).lower() != "ended":
            return []
        giveaway_id = int(_row_value(row, "id", 0) or 0)
        guild, message = await self._resolve_giveaway_message(row)
        previous = set(winner_ids(row))
        candidates = [uid for uid in participant_ids(row) if uid not in previous]
        if not candidates:
            candidates = participant_ids(row)
        members: list[Any] = []
        uid_by_member: dict[int, int] = {}
        if guild is not None:
            for uid in candidates:
                member = guild.get_member(uid)
                if member is not None:
                    members.append(member)
                    uid_by_member[id(member)] = uid
        count = max(1, int(_row_value(row, "winners", 1) or 1))
        if members:
            chosen = random.sample(members, min(count, len(members)))
            winner_ids_list = [
                int(uid_by_member.get(id(member), getattr(member, "id", 0) or 0))
                for member in chosen
            ]
            mentions = " ".join(
                _member_mention(member, uid_by_member.get(id(member), 0))
                for member in chosen
            )
        else:
            winner_ids_list = random.sample(candidates, min(count, len(candidates)))
            mentions = " ".join(f"<@{uid}>" for uid in winner_ids_list)
        if not winner_ids_list:
            return []
        self._db_call("set_giveaway_winners", giveaway_id, winner_ids_list)
        updated = self._updated_row(
            row, winner_ids=",".join(str(uid) for uid in winner_ids_list)
        )
        await self._edit_giveaway_message(message, updated, winners=winner_ids_list)
        if message is not None:
            try:
                await message.reply(f"🎲 Nouveau tirage : félicitations {mentions} !")
            except Exception:
                logger.debug("Impossible d'annoncer le nouveau tirage", exc_info=True)
        return winner_ids_list

    @giveaway_checker.before_loop
    async def before_giveaway_checker(self) -> None:
        await self.bot.wait_until_ready()
        await self.refresh_active_giveaways()

    @tasks.loop(seconds=30)
    async def reminder_checker(self) -> None:
        """Envoie les rappels échus (persistés en base)."""
        if not proactive_allowed():
            return
        try:
            rows = self.bot.db.get_pending_reminders()
        except Exception:
            logger.exception("Erreur reminder_checker")
            return
        for row in rows:
            try:
                guild = self.bot.get_guild(row["guild_id"])
                if guild is None:
                    continue
                channel = guild.get_channel(row["channel_id"])
                if isinstance(channel, discord.TextChannel):
                    await channel.send(f"⏰ <@{row['user_id']}> rappel : {row['message']}")
                self.bot.db.complete_reminder(row["id"])
            except Exception:
                logger.exception("Erreur envoi rappel %s", row["id"])

    @reminder_checker.before_loop
    async def before_reminder_checker(self) -> None:
        await self.bot.wait_until_ready()

    # /bienvenue est géré par cogs.welcome (système complet).
    # ── /suggestion ──────────────────────────────────────────────────────
    @app_commands.command(name="suggestion", description="Publier une suggestion")
    async def suggestion(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(SuggestionModal())

    @app_commands.command(name="suggestion_configurer", description="Choisir le salon de suggestions")
    @app_commands.describe(salon="Salon des suggestions")
    @app_commands.checks.has_permissions(administrator=True)
    async def suggestion_configurer(self, interaction: discord.Interaction, salon: discord.TextChannel) -> None:
        self.bot.db.set_config(interaction.guild_id, "suggestion_channel", str(salon.id))
        await interaction.response.send_message(f"✅ Salon des suggestions défini sur {salon.mention}.", ephemeral=True)

    # ── /sondage ─────────────────────────────────────────────────────────
    @app_commands.command(name="sondage", description="Créer un sondage interactif")
    @app_commands.describe(question="Question", choices="Choix séparés par | (2-8)")
    async def sondage(self, interaction: discord.Interaction, question: str, choices: str) -> None:
        options = [c.strip() for c in choices.split("|") if c.strip()]
        if len(options) < 2 or len(options) > 8:
            await interaction.response.send_message("❌ Entre 2 et 8 choix, séparés par `|`.", ephemeral=True)
            return
        if len(question) > 300:
            await interaction.response.send_message("❌ Question trop longue (300 caractères max).", ephemeral=True)
            return
        embed = discord.Embed(title=f"📊 {question}", color=EMBED_COLOR)
        for i, opt in enumerate(options, 1):
            embed.add_field(name=f"Choix {i}", value=opt, inline=False)
        view = PollView(options)
        await interaction.response.send_message(embed=embed, view=view)
        message = await interaction.original_response()
        self.bot.db.create_poll(message.id, interaction.guild_id, question, "||".join(options))

    # ── /giveaway ────────────────────────────────────────────────────────
    @app_commands.command(name="giveaway_creer", description="Créer un giveaway")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def giveaway_creer(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(GiveawayModal())

    @app_commands.command(name="giveaway_terminer", description="Terminer un giveaway manuellement")
    @app_commands.describe(message_id="ID du message du giveaway")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def giveaway_terminer(self, interaction: discord.Interaction, message_id: int) -> None:
        row = self.bot.db.get_giveaway_by_message(message_id)
        if row is None or row["guild_id"] != interaction.guild_id:
            await interaction.response.send_message("❌ Giveaway introuvable sur ce serveur.", ephemeral=True)
            return
        if row["status"] != "active":
            await interaction.response.send_message("ℹ️ Ce giveaway est déjà terminé.", ephemeral=True)
            return
        await self._finish_giveaway(row)
        await interaction.response.send_message("✅ Giveaway terminé.", ephemeral=True)

    @app_commands.command(name="giveaway_annuler", description="Annuler un giveaway en cours")
    @app_commands.describe(message_id="ID du message du giveaway")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def giveaway_annuler(self, interaction: discord.Interaction, message_id: int) -> None:
        row = self.bot.db.get_giveaway_by_message(message_id)
        if row is None or row["guild_id"] != interaction.guild_id:
            await interaction.response.send_message("❌ Giveaway introuvable sur ce serveur.", ephemeral=True)
            return
        if row["status"] != "active":
            await interaction.response.send_message("ℹ️ Ce giveaway n'est plus actif.", ephemeral=True)
            return
        await self._cancel_giveaway(row)
        await interaction.response.send_message("✅ Giveaway annulé.", ephemeral=True)

    @app_commands.command(name="giveaway_retirer", description="Nouveau tirage d'un giveaway terminé")
    @app_commands.describe(message_id="ID du message du giveaway")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def giveaway_retirer(self, interaction: discord.Interaction, message_id: int) -> None:
        row = self.bot.db.get_giveaway_by_message(message_id)
        if row is None or row["guild_id"] != interaction.guild_id:
            await interaction.response.send_message("❌ Giveaway introuvable sur ce serveur.", ephemeral=True)
            return
        if row["status"] != "ended":
            await interaction.response.send_message("ℹ️ Seul un giveaway terminé peut être retiré.", ephemeral=True)
            return
        winners = await self._reroll_giveaway(row)
        if not winners:
            await interaction.response.send_message("❌ Aucun participant disponible.", ephemeral=True)
            return
        await interaction.response.send_message(
            "🎲 Nouveau tirage : " + " ".join(f"<@{uid}>" for uid in winners), ephemeral=True
        )

    # ── /role ─────────────────────────────────────────────────────────────
    @app_commands.command(name="role_ajouter", description="Attribuer un rôle à un membre")
    @app_commands.describe(member="Membre", role="Rôle à attribuer")
    @app_commands.checks.has_permissions(manage_roles=True)
    async def role_ajouter(self, interaction: discord.Interaction, member: discord.Member, role: discord.Role) -> None:
        if role >= interaction.guild.me.top_role:
            await interaction.response.send_message("⛔ Ce rôle est supérieur ou égal au rôle du bot.", ephemeral=True)
            return
        if role >= interaction.user.top_role and not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("⛔ Ce rôle est supérieur ou égal à votre rôle.", ephemeral=True)
            return
        if role in member.roles:
            await interaction.response.send_message("ℹ️ Ce membre possède déjà ce rôle.", ephemeral=True)
            return
        await member.add_roles(role, reason=f"Ajouté par {interaction.user}")
        await interaction.response.send_message(f"✅ {role.mention} ajouté à {member.mention}.", ephemeral=True)

    @app_commands.command(name="role_retirer", description="Retirer un rôle à un membre")
    @app_commands.describe(member="Membre", role="Rôle à retirer")
    @app_commands.checks.has_permissions(manage_roles=True)
    async def role_retirer(self, interaction: discord.Interaction, member: discord.Member, role: discord.Role) -> None:
        if role >= interaction.guild.me.top_role:
            await interaction.response.send_message("⛔ Ce rôle est supérieur ou égal au rôle du bot.", ephemeral=True)
            return
        if role >= interaction.user.top_role and not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("⛔ Ce rôle est supérieur ou égal à votre rôle.", ephemeral=True)
            return
        if role not in member.roles:
            await interaction.response.send_message("ℹ️ Ce membre ne possède pas ce rôle.", ephemeral=True)
            return
        await member.remove_roles(role, reason=f"Retiré par {interaction.user}")
        await interaction.response.send_message(f"✅ {role.mention} retiré de {member.mention}.", ephemeral=True)

    # ── /ticket ──────────────────────────────────────────────────────────
    @app_commands.command(name="ticket_configurer", description="Configurer le système de tickets")
    @app_commands.describe(salon="Salon du panneau de tickets", categorie="Catégorie des tickets")
    @app_commands.checks.has_permissions(administrator=True)
    async def ticket_configurer(
        self, interaction: discord.Interaction, salon: discord.TextChannel, categorie: discord.CategoryChannel
    ) -> None:
        db = self.bot.db
        db.set_config(interaction.guild_id, "ticket_panel_channel", str(salon.id))
        db.set_config(interaction.guild_id, "ticket_category", str(categorie.id))
        embed = discord.Embed(
            title="🎫 Système de tickets configuré",
            description=(
                f"Panneau : {salon.mention}\nCatégorie : {categorie.mention}\n\n"
                "Utilisez le bouton ci-dessous pour ouvrir un ticket."
            ),
            color=EMBED_COLOR_SUCCESS,
        )
        await salon.send(embed=embed, view=TicketPanelView())
        await interaction.response.send_message(f"✅ Panneau de tickets publié dans {salon.mention}.", ephemeral=True)

    @app_commands.command(name="ticket_fermer", description="Fermer le ticket actuel")
    async def ticket_fermer(self, interaction: discord.Interaction) -> None:
        row = self.bot.db.get_ticket_by_channel(interaction.channel_id)
        if row is None:
            await interaction.response.send_message("❌ Ce salon n'est pas un ticket.", ephemeral=True)
            return
        if row["status"] != "open":
            await interaction.response.send_message("ℹ️ Ce ticket est déjà fermé.", ephemeral=True)
            return
        if interaction.user.id != row["user_id"] and not interaction.user.guild_permissions.manage_channels:
            await interaction.response.send_message(
                "⛔ Seul le créateur du ticket ou un modérateur peut le fermer.", ephemeral=True
            )
            return
        self.bot.db.close_ticket(interaction.channel_id)
        await interaction.response.send_message(
            embed=discord.Embed(
                title="🎫 Ticket fermé", description="Ce ticket va être supprimé dans 10 secondes.",
                color=EMBED_COLOR_WARNING,
            )
        )
        await asyncio.sleep(10)
        try:
            await interaction.channel.delete(reason="Ticket fermé")
        except discord.HTTPException:
            pass

    @app_commands.command(name="ticket_ajouter", description="Ajouter un membre au ticket actuel")
    @app_commands.describe(member="Membre à ajouter au ticket")
    async def ticket_ajouter(self, interaction: discord.Interaction, member: discord.Member) -> None:
        row = self.bot.db.get_ticket_by_channel(interaction.channel_id)
        if row is None:
            await interaction.response.send_message("❌ Ce salon n'est pas un ticket.", ephemeral=True)
            return
        if interaction.user.id != row["user_id"] and not interaction.user.guild_permissions.manage_channels:
            await interaction.response.send_message(
                "⛔ Action réservée au créateur du ticket ou aux modérateurs.", ephemeral=True
            )
            return
        await interaction.channel.set_permissions(
            member, read_messages=True, send_messages=True, reason=f"Ajouté par {interaction.user}"
        )
        await interaction.response.send_message(f"✅ {member.mention} a été ajouté au ticket.", ephemeral=True)


class PollView(discord.ui.View):
    def __init__(self, options: list[str]) -> None:
        super().__init__(timeout=None)
        self.options = options
        for i, opt in enumerate(options):
            self.add_item(PollButton(label=f"{i + 1}. {opt}", choice_idx=i))


class PollButton(discord.ui.Button):
    def __init__(self, label: str, choice_idx: int) -> None:
        super().__init__(label=label, style=discord.ButtonStyle.secondary)
        self.choice_idx = choice_idx

    async def callback(self, interaction: discord.Interaction) -> None:
        result = interaction.client.db.vote_poll(interaction.message.id, interaction.user.id, self.choice_idx)
        if result is None:
            await interaction.response.send_message("❌ Sondage introuvable.", ephemeral=True)
            return
        await interaction.response.send_message(f"✅ Vote enregistré. {result}", ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Community(bot))
