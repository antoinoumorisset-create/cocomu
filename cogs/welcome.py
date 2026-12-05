"""Cog bienvenue : accueil, questionnaire d'arrivée, vérification et rôles par boutons/réactions."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from config import EMBED_COLOR, EMBED_COLOR_ERROR, EMBED_COLOR_SUCCESS, EMBED_COLOR_WARNING

logger = logging.getLogger("bot.welcome")

WELCOME_STYLE_MAP = {
    "primary": discord.ButtonStyle.primary,
    "secondary": discord.ButtonStyle.secondary,
    "success": discord.ButtonStyle.success,
    "danger": discord.ButtonStyle.danger,
}


def _cfg_bool(db: Any, guild_id: int, key: str, default: bool = False) -> bool:
    val = db.get_config(guild_id, key)
    if val is None:
        return default
    return str(val).lower() in {"1", "true", "yes", "on"}


def _cfg_int(db: Any, guild_id: int, key: str, default: int = 0) -> int:
    val = db.get_config(guild_id, key)
    try:
        return int(val)
    except Exception:
        return default


def _cfg_json(db: Any, guild_id: int, key: str, default: Any) -> Any:
    raw = db.get_config(guild_id, key)
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


def _format_welcome(template: str, member: discord.Member) -> str:
    guild = member.guild
    return (
        template.replace("{member}", member.mention)
        .replace("{user}", member.display_name)
        .replace("{server}", guild.name)
        .replace("{count}", str(guild.member_count or len(guild.members)))
    )


def _parse_questions(raw: str) -> list[str]:
    items = []
    for line in raw.replace("\r", "\n").split("\n"):
        line = line.strip()
        if not line:
            continue
        line = line.lstrip("-*0123456789. )")
        line = line.strip()
        if line:
            items.append(line[:200])
    # unique-ish preserve order
    seen = set()
    out = []
    for q in items:
        k = q.lower()
        if k in seen:
            continue
        seen.add(k)
        out.append(q)
    return out[:10]


class WelcomeQuestionsModal(discord.ui.Modal, title="Questions de bienvenue"):
    questions = discord.ui.TextInput(
        label="Questions (une par ligne)",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=1500,
        placeholder="Comment as-tu trouvé le serveur ?\nQuelles sont tes centres d'intérêt ?",
    )
    verification_channel_id = discord.ui.TextInput(
        label="ID salon de vérification (optionnel)",
        required=False,
        max_length=30,
        placeholder="123456789012345678",
    )

    def __init__(self, current: list[str], verification_channel_id: str = "") -> None:
        super().__init__()
        if current:
            self.questions.default = "\n".join(current)
        self.verification_channel_id.default = verification_channel_id

    async def on_submit(self, interaction: discord.Interaction) -> None:
        questions = _parse_questions(str(self.questions.value or ""))
        db = interaction.client.db
        gid = interaction.guild_id
        db.set_config(gid, "welcome_questions", json.dumps(questions, ensure_ascii=False))
        raw_ch = str(self.verification_channel_id.value or "").strip()
        if raw_ch:
            if not raw_ch.isdigit() or interaction.guild is None or not isinstance(interaction.guild.get_channel(int(raw_ch)), discord.TextChannel):
                await interaction.response.send_message("❌ ID de salon de vérification invalide.", ephemeral=True)
                return
            db.set_config(gid, "welcome_verification_channel", raw_ch)
        else:
            db.delete_config(gid, "welcome_verification_channel")
        if questions:
            await interaction.response.send_message(
                f"✅ {len(questions)} question(s) enregistrée(s)." + (f" Salon de vérification: <#{raw_ch}>." if raw_ch else ""),
                ephemeral=True,
            )
        else:
            await interaction.response.send_message(
                "🗑️ Questionnaire désactivé (aucune question).", ephemeral=True
            )


class WelcomeMessageModal(discord.ui.Modal, title="Message de bienvenue"):
    channel_id = discord.ui.TextInput(
        label="ID du salon de bienvenue",
        required=False,
        max_length=30,
        placeholder="123456789012345678 (vide = désactiver l'envoi)",
    )
    message = discord.ui.TextInput(
        label="Message ({member},{user},{server},{count})",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=1500,
        placeholder="Bienvenue {member} sur {server} !",
    )

    def __init__(self, channel: str, message: str) -> None:
        super().__init__()
        self.channel_id.default = channel
        self.message.default = message

    async def on_submit(self, interaction: discord.Interaction) -> None:
        db = interaction.client.db
        gid = interaction.guild_id
        channel_raw = str(self.channel_id.value or "").strip()
        msg = str(self.message.value or "").strip()
        if channel_raw:
            if not channel_raw.isdigit():
                await interaction.response.send_message("❌ ID de salon invalide.", ephemeral=True)
                return
            channel = interaction.guild.get_channel(int(channel_raw)) if interaction.guild else None
            if not isinstance(channel, discord.TextChannel):
                await interaction.response.send_message("❌ Salon introuvable ou non textuel.", ephemeral=True)
                return
            db.set_config(gid, "welcome_channel", str(channel.id))
        else:
            db.delete_config(gid, "welcome_channel")
        if msg:
            db.set_config(gid, "welcome_message", msg)
        else:
            db.delete_config(gid, "welcome_message")
        await interaction.response.send_message("✅ Message de bienvenue enregistré.", ephemeral=True)


class WelcomeVerificationModal(discord.ui.Modal, title="Vérification bienvenue"):
    enabled = discord.ui.TextInput(label="Activer (true/false)", required=True, max_length=5, default="true")
    verified_role_id = discord.ui.TextInput(label="ID rôle vérifié (donné à la fin)", required=False, max_length=30)
    pending_role_id = discord.ui.TextInput(label="ID rôle en attente (retiré à la fin)", required=False, max_length=30)
    log_channel_id = discord.ui.TextInput(label="ID salon logs bienvenue", required=False, max_length=30)

    def __init__(self, db: Any, gid: int) -> None:
        super().__init__()
        self.enabled.default = "true" if _cfg_bool(db, gid, "welcome_verification_enabled", False) else "false"
        vr = _cfg_int(db, gid, "welcome_verified_role_id", 0)
        pr = _cfg_int(db, gid, "welcome_pending_role_id", 0)
        lc = _cfg_int(db, gid, "welcome_log_channel", 0)
        self.verified_role_id.default = str(vr) if vr else ""
        self.pending_role_id.default = str(pr) if pr else ""
        self.log_channel_id.default = str(lc) if lc else ""

    async def on_submit(self, interaction: discord.Interaction) -> None:
        db = interaction.client.db
        gid = interaction.guild_id
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message("❌ Serveur introuvable.", ephemeral=True)
            return
        enabled = str(self.enabled.value).strip().lower() in {"1", "true", "yes", "on"}
        db.set_config(gid, "welcome_verification_enabled", "true" if enabled else "false")

        def parse_role(raw: str, label: str) -> discord.Role | None:
            raw = str(raw or "").strip()
            if not raw:
                return None
            if not raw.isdigit():
                raise ValueError(f"ID invalide pour {label}.")
            role = guild.get_role(int(raw))
            if role is None:
                raise ValueError(f"Rôle introuvable pour {label}.")
            return role

        try:
            verified_role = parse_role(self.verified_role_id.value, "rôle vérifié")
            pending_role = parse_role(self.pending_role_id.value, "rôle en attente")
            log_raw = str(self.log_channel_id.value or "").strip()
            log_channel = None
            if log_raw:
                if not log_raw.isdigit():
                    raise ValueError("ID invalide pour salon logs.")
                log_channel = guild.get_channel(int(log_raw))
                if not isinstance(log_channel, discord.TextChannel):
                    raise ValueError("Salon logs introuvable ou non textuel.")
        except ValueError as e:
            await interaction.response.send_message(f"❌ {e}", ephemeral=True)
            return

        if verified_role:
            db.set_config(gid, "welcome_verified_role_id", str(verified_role.id))
        else:
            db.delete_config(gid, "welcome_verified_role_id")
        if pending_role:
            db.set_config(gid, "welcome_pending_role_id", str(pending_role.id))
        else:
            db.delete_config(gid, "welcome_pending_role_id")
        if log_channel:
            db.set_config(gid, "welcome_log_channel", str(log_channel.id))
        else:
            db.delete_config(gid, "welcome_log_channel")

        changed = 0
        if pending_role:
            # Parcourir tous les salons peut dépasser les 3 s de Discord.
            await interaction.response.defer(ephemeral=True, thinking=True)
            cog = interaction.client.get_cog("Welcome")
            if cog is not None:
                changed = await cog._apply_restrictions(guild)
                db.set_config(gid, "welcome_restrictions_applied", str(pending_role.id))

        suffix = f" Restrictions appliquées sur {changed} salon(s)." if pending_role else ""
        message = (
            "✅ Vérification configurée. Le rôle en attente sera attribué à l'arrivée et retiré après validation; le rôle vérifié sera attribué après validation."
            + suffix
        )
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)
class WelcomeAnswerModal(discord.ui.Modal):
    def __init__(self, question: str, index: int) -> None:
        super().__init__(title="Question de bienvenue")
        self.index = index
        self.answer = discord.ui.TextInput(
            label=question[:45] or "Réponse",
            style=discord.TextStyle.paragraph,
            required=True,
            max_length=300,
        )
        self.add_item(self.answer)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        db = interaction.client.db
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message("❌ Serveur introuvable.", ephemeral=True)
            return
        pending = db.get_welcome_pending(guild.id, interaction.user.id)
        if not pending or str(pending["status"]) != "pending":
            await interaction.response.send_message("❌ Aucune vérification en attente.", ephemeral=True)
            return
        try:
            answers = json.loads(pending["answers"] or "[]")
        except Exception:
            answers = []
        # ensure list length
        while len(answers) < self.index:
            answers.append(None)
        if len(answers) == self.index:
            answers.append(str(self.answer.value or "").strip())
        else:
            answers[self.index] = str(self.answer.value or "").strip()
        db.upsert_welcome_pending(guild.id, interaction.user.id, answers=answers, step=self.index + 1, status="pending")
        # check next
        questions = _cfg_json(db, guild.id, "welcome_questions", [])
        if not isinstance(questions, list):
            questions = []
        if self.index + 1 >= len(questions):
            await self._finalize(interaction, guild, db, answers, questions)
        else:
            q = str(questions[self.index + 1])
            await interaction.response.send_modal(WelcomeAnswerModal(q, self.index + 1))

    async def _finalize(self, interaction: discord.Interaction, guild: discord.Guild, db: Any, answers: list[str], questions: list[str]) -> None:
        db.set_welcome_pending_status(guild.id, interaction.user.id, "done")
        member = guild.get_member(interaction.user.id)
        if member is None:
            try:
                member = await guild.fetch_member(interaction.user.id)
            except Exception:
                member = None
        # remove pending role
        pending_role_id = _cfg_int(db, guild.id, "welcome_pending_role_id", 0)
        if member and pending_role_id:
            role = guild.get_role(pending_role_id)
            if role and role in member.roles:
                try:
                    await member.remove_roles(role, reason="Bienvenue: vérification terminée")
                except Exception:
                    pass
        # give verified role
        verified_role_id = _cfg_int(db, guild.id, "welcome_verified_role_id", 0)
        if member and verified_role_id:
            role = guild.get_role(verified_role_id)
            if role:
                try:
                    await member.add_roles(role, reason="Bienvenue: vérification terminée")
                except Exception:
                    pass
        # log
        log_channel_id = _cfg_int(db, guild.id, "welcome_log_channel", 0)
        if log_channel_id:
            ch = guild.get_channel(log_channel_id)
            if isinstance(ch, discord.TextChannel):
                try:
                    lines = []
                    for i, q in enumerate(questions):
                        a = answers[i] if i < len(answers) else ""
                        lines.append(f"**Q{i+1}.** {q}\n> {a}")
                    embed = discord.Embed(
                        title="✅ Vérification bienvenue terminée",
                        description=f"Membre: {interaction.user.mention} (`{interaction.user.id}`)\n" + "\n\n".join(lines),
                        color=EMBED_COLOR_SUCCESS,
                        timestamp=discord.utils.utcnow(),
                    )
                    await ch.send(embed=embed)
                except Exception:
                    pass
        try:
            await interaction.response.send_message("✅ Vérification terminée. Bienvenue !", ephemeral=True)
        except Exception:
            try:
                await interaction.followup.send("✅ Vérification terminée. Bienvenue !", ephemeral=True)
            except Exception:
                pass


class WelcomeVerifyView(discord.ui.View):
    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(label="Commencer la vérification", style=discord.ButtonStyle.primary, emoji="✅", custom_id="welcome_verify_start")
    async def start(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message("❌ Serveur introuvable.", ephemeral=True)
            return
        db = interaction.client.db
        pending = db.get_welcome_pending(guild.id, interaction.user.id)
        if not pending or str(pending["status"]) != "pending":
            await interaction.response.send_message("ℹ️ Tu n'as rien à vérifier.", ephemeral=True)
            return
        questions = _cfg_json(db, guild.id, "welcome_questions", [])
        if not isinstance(questions, list) or not questions:
            # no questions -> finalize
            await WelcomeAnswerModal("Confirme (écris OK)", 0)._finalize(
                interaction, guild, db, ["OK"], ["Confirme (écris OK)"]
            )
            return
        q = str(questions[0])
        await interaction.response.send_modal(WelcomeAnswerModal(q, 0))
class WelcomeRoleButton(discord.ui.Button):
    def __init__(self, role_id: int, label: str, style: str, emoji: str | None, custom_id: str) -> None:
        super().__init__(
            label=label,
            style=WELCOME_STYLE_MAP.get(str(style).lower(), discord.ButtonStyle.secondary),
            emoji=emoji or None,
            custom_id=custom_id,
        )
        self.role_id = role_id

    async def callback(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("❌ Action indisponible.", ephemeral=True)
            return
        role = guild.get_role(self.role_id)
        if role is None:
            await interaction.response.send_message("❌ Rôle introuvable.", ephemeral=True)
            return
        me = guild.me
        if me is None or role >= me.top_role or not me.guild_permissions.manage_roles:
            await interaction.response.send_message("⛔ Je ne peux pas gérer ce rôle (permissions/hiérarchie).", ephemeral=True)
            return
        try:
            if role in interaction.user.roles:
                await interaction.user.remove_roles(role, reason="Panneau bienvenue/rôles")
                await interaction.response.send_message(f"➖ Rôle retiré : {role.mention}", ephemeral=True)
            else:
                await interaction.user.add_roles(role, reason="Panneau bienvenue/rôles")
                await interaction.response.send_message(f"➕ Rôle ajouté : {role.mention}", ephemeral=True)
        except discord.Forbidden:
            await interaction.response.send_message("⛔ Permission refusée pour modifier ce rôle.", ephemeral=True)
        except discord.HTTPException:
            await interaction.response.send_message("❌ Erreur Discord lors de la modification du rôle.", ephemeral=True)


class WelcomeRolePanelView(discord.ui.View):
    def __init__(self, items: list[dict[str, Any]]) -> None:
        super().__init__(timeout=None)
        for item in items[:25]:
            self.add_item(
                WelcomeRoleButton(
                    role_id=int(item["role_id"]),
                    label=str(item.get("label") or "Rôle")[:80],
                    style=str(item.get("style") or "secondary"),
                    emoji=str(item.get("emoji") or "") or None,
                    custom_id=f"welcome_role:{int(item['panel_id'])}:{int(item['role_id'])}",
                )
            )


class WelcomeRolePanelModal(discord.ui.Modal, title="Panneau rôles/boutons"):
    channel_id = discord.ui.TextInput(label="ID du salon", required=True, max_length=30)
    title = discord.ui.TextInput(label="Titre", required=False, max_length=100, default="Choisis tes rôles")
    description = discord.ui.TextInput(
        label="Description", style=discord.TextStyle.paragraph, required=False, max_length=1000,
        default="Clique sur un bouton pour ajouter/retirer un rôle."
    )
    roles = discord.ui.TextInput(
        label="Rôles (role_id|label|emoji|style) par ligne",
        style=discord.TextStyle.paragraph, required=True, max_length=1500,
        placeholder="123456789012345678|Annonces|📢|primary\n234567890123456789|Événements|🎉|success",
    )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message("❌ Serveur introuvable.", ephemeral=True)
            return
        ch_raw = str(self.channel_id.value or "").strip()
        if not ch_raw.isdigit():
            await interaction.response.send_message("❌ ID de salon invalide.", ephemeral=True)
            return
        channel = guild.get_channel(int(ch_raw))
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message("❌ Salon introuvable ou non textuel.", ephemeral=True)
            return
        entries = []
        for i, line in enumerate(str(self.roles.value or "").splitlines()):
            line = line.strip()
            if not line:
                continue
            parts = [p.strip() for p in line.split("|")]
            if not parts or not parts[0].isdigit():
                await interaction.response.send_message(f"❌ Ligne {i+1}: role_id invalide.", ephemeral=True)
                return
            role_id = int(parts[0])
            role = guild.get_role(role_id)
            if role is None:
                await interaction.response.send_message(f"❌ Ligne {i+1}: rôle introuvable ({role_id}).", ephemeral=True)
                return
            label = parts[1] if len(parts) > 1 and parts[1] else role.name
            emoji = parts[2] if len(parts) > 2 else ""
            style = (parts[3].lower() if len(parts) > 3 else "secondary")
            if style not in WELCOME_STYLE_MAP:
                style = "secondary"
            entries.append({"role_id": role_id, "label": label[:80], "emoji": emoji[:50], "style": style, "position": i})
        if not entries:
            await interaction.response.send_message("❌ Aucun rôle valide fourni.", ephemeral=True)
            return
        if len(entries) > 25:
            await interaction.response.send_message("❌ Maximum 25 boutons.", ephemeral=True)
            return

        db = interaction.client.db
        panel_id = 0
        # Create message first
        embed = discord.Embed(
            title=str(self.title.value or "Choisis tes rôles")[:256],
            description=str(self.description.value or "").strip() or "Clique sur un bouton pour ajouter/retirer un rôle.",
            color=EMBED_COLOR,
        )
        view = WelcomeRolePanelView([{**e, "panel_id": 0} for e in entries])
        # temporary custom_ids won't match DB; we'll recreate after DB insert
        msg = await channel.send(embed=embed)
        panel_id = db.create_welcome_role_panel(
            guild.id, channel.id, msg.id,
            str(self.title.value or "")[:100], str(self.description.value or "")[:1000],
            "button", interaction.user.id,
        )
        for e in entries:
            e["panel_id"] = panel_id
            db.add_welcome_role_panel_item(panel_id, e["role_id"], e["label"], e["emoji"], e["style"], e["position"])
        await msg.edit(view=WelcomeRolePanelView(entries))
        await interaction.response.send_message(f"✅ Panneau de rôles créé dans {channel.mention}.", ephemeral=True)
class Welcome(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        self.bot.add_view(WelcomeVerifyView())
        # register role panels
        try:
            db = self.bot.db
            for gid in [g.id for g in self.bot.guilds]:
                panels = db.get_welcome_role_panels(gid)
                for panel in panels:
                    items = db.get_welcome_role_panel_items(panel["id"])
                    entries = [dict(r) | {"panel_id": panel["id"]} for r in items]
                    if entries:
                        self.bot.add_view(WelcomeRolePanelView(entries))
        except Exception:
            logger.exception("Failed to register welcome role panels")

    # ── commande unique ──
    @app_commands.command(name="bienvenue", description="Configurer tout le système de bienvenue (commande unique)")
    @app_commands.describe(
        action="Action à effectuer",
        salon="Salon (message/vérification)",
        message="Message de bienvenue ({member},{user},{server},{count})",
        questions="Questions séparées par | (vide = désactiver)",
        verification_active="Activer la vérification (true/false)",
        role_verifie="Rôle donné après vérification",
        role_attente="Rôle donné à l'arrivée, retiré après vérification",
        salon_logs="Salon des logs de vérification",
        message_id="ID du message pour rôle-réaction",
        emoji="Emoji pour rôle-réaction",
        role="Rôle pour rôle-réaction",
    )
    @app_commands.choices(action=[
        app_commands.Choice(name="Voir la config", value="voir"),
        app_commands.Choice(name="Configurer message/salon", value="config"),
        app_commands.Choice(name="Configurer questions", value="questions"),
        app_commands.Choice(name="Configurer vérification", value="verification"),
        app_commands.Choice(name="Créer panneau rôles boutons", value="rolepanel"),
        app_commands.Choice(name="Ajouter rôle-réaction", value="reactionrole"),
        app_commands.Choice(name="Appliquer restrictions (bloquer salons)", value="appliquer-restrictions"),
        app_commands.Choice(name="Tester", value="test"),
    ])
    @app_commands.checks.has_permissions(administrator=True)
    async def bienvenue(
        self,
        interaction: discord.Interaction,
        action: app_commands.Choice[str],
        salon: discord.TextChannel | None = None,
        message: str | None = None,
        questions: str | None = None,
        verification_active: bool | None = None,
        role_verifie: discord.Role | None = None,
        role_attente: discord.Role | None = None,
        salon_logs: discord.TextChannel | None = None,
        message_id: str | None = None,
        emoji: str | None = None,
        role: discord.Role | None = None,
    ) -> None:
        act = action.value
        db = self.bot.db
        guild = interaction.guild
        gid = interaction.guild_id

        if act == "voir":
            wc = db.get_config(gid, "welcome_channel")
            wm = db.get_config(gid, "welcome_message") or "—"
            qs = _cfg_json(db, gid, "welcome_questions", [])
            ver = _cfg_bool(db, gid, "welcome_verification_enabled", False)
            vr = _cfg_int(db, gid, "welcome_verified_role_id", 0)
            pr = _cfg_int(db, gid, "welcome_pending_role_id", 0)
            lc = _cfg_int(db, gid, "welcome_log_channel", 0)
            vc = _cfg_int(db, gid, "welcome_verification_channel", 0)
            embed = discord.Embed(title="👋 Configuration Bienvenue", color=EMBED_COLOR)
            embed.add_field(name="Salon bienvenue", value=f"<#{wc}>" if wc else "—", inline=True)
            embed.add_field(name="Vérification", value="✅" if ver else "❌", inline=True)
            embed.add_field(name="Salon vérification", value=f"<#{vc}>" if vc else "—", inline=True)
            embed.add_field(name="Rôle vérifié", value=f"<@&{vr}>" if vr else "—", inline=True)
            embed.add_field(name="Rôle attente", value=f"<@&{pr}>" if pr else "—", inline=True)
            embed.add_field(name="Logs", value=f"<#{lc}>" if lc else "—", inline=True)
            embed.add_field(name="Questions", value="\n".join(f"- {q}" for q in qs[:10]) if qs else "—", inline=False)
            embed.add_field(name="Message", value=str(wm)[:1000], inline=False)
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return

        if act == "config":
            if salon is None and message is None:
                await interaction.response.send_modal(
                    WelcomeMessageModal(
                        channel=str(db.get_config(gid, "welcome_channel") or ""),
                        message=str(db.get_config(gid, "welcome_message") or ""),
                    )
                )
                return
            if salon:
                db.set_config(gid, "welcome_channel", str(salon.id))
            if message is not None:
                msg = message.strip()
                if msg:
                    db.set_config(gid, "welcome_message", msg[:1500])
                else:
                    db.delete_config(gid, "welcome_message")
            await interaction.response.send_message("✅ Configuration bienvenue enregistrée.", ephemeral=True)
            return

        if act == "questions":
            if questions is None and salon is None:
                qs = _cfg_json(db, gid, "welcome_questions", [])
                if not isinstance(qs, list):
                    qs = []
                await interaction.response.send_modal(
                    WelcomeQuestionsModal([str(q) for q in qs], str(db.get_config(gid, "welcome_verification_channel") or ""))
                )
                return
            if questions is not None:
                parsed = _parse_questions(questions.replace("|", "\n"))
                db.set_config(gid, "welcome_questions", json.dumps(parsed, ensure_ascii=False))
            if salon is not None:
                db.set_config(gid, "welcome_verification_channel", str(salon.id))
            await interaction.response.send_message("✅ Questions/salon de vérification enregistrés.", ephemeral=True)
            return

        if act == "verification":
            # if args provided, apply directly; else modal
            if verification_active is None and role_verifie is None and role_attente is None and salon_logs is None:
                await interaction.response.send_modal(WelcomeVerificationModal(db, gid))
                return
            if verification_active is not None:
                db.set_config(gid, "welcome_verification_enabled", "true" if verification_active else "false")
            if role_verifie is not None:
                db.set_config(gid, "welcome_verified_role_id", str(role_verifie.id))
            if role_attente is not None:
                db.set_config(gid, "welcome_pending_role_id", str(role_attente.id))
            if salon_logs is not None:
                db.set_config(gid, "welcome_log_channel", str(salon_logs.id))
            changed = 0
            if guild is not None and role_attente is not None:
                await interaction.response.defer(ephemeral=True, thinking=True)
                changed = await self._apply_restrictions(guild)
                db.set_config(gid, "welcome_restrictions_applied", str(role_attente.id))
            suffix = f" Restrictions appliquées sur {changed} salon(s)." if role_attente is not None else ""
            if interaction.response.is_done():
                await interaction.followup.send("✅ Vérification configurée." + suffix, ephemeral=True)
            else:
                await interaction.response.send_message("✅ Vérification configurée." + suffix, ephemeral=True)
            return

        if act == "rolepanel":
            await interaction.response.send_modal(WelcomeRolePanelModal())
            return

        if act == "reactionrole":
            if not message_id or not emoji or role is None:
                await interaction.response.send_message("❌ Fournis `message_id`, `emoji` et `role`.", ephemeral=True)
                return
            if not str(message_id).isdigit():
                await interaction.response.send_message("❌ ID de message invalide.", ephemeral=True)
                return
            mapping = _cfg_json(db, gid, "welcome_reaction_roles", {})
            if not isinstance(mapping, dict):
                mapping = {}
            msg_map = mapping.get(str(message_id), {})
            if not isinstance(msg_map, dict):
                msg_map = {}
            emoji_key = emoji.strip()
            if emoji_key.startswith("<") and emoji_key.endswith(">") and ":" in emoji_key:
                parts = emoji_key.rstrip(">").split(":")
                if parts[-1].isdigit():
                    emoji_key = parts[-1]
            msg_map[emoji_key] = role.id
            mapping[str(message_id)] = msg_map
            db.set_config(gid, "welcome_reaction_roles", json.dumps(mapping, ensure_ascii=False))
            await interaction.response.send_message(
                f"✅ Rôle-réaction enregistré sur `{message_id}`: {emoji} -> {role.mention}.", ephemeral=True
            )
            return

        if act == "appliquer-restrictions":
            if guild is None:
                await interaction.response.send_message("❌ Serveur introuvable.", ephemeral=True)
                return
            pending_role_id = _cfg_int(db, guild.id, "welcome_pending_role_id", 0)
            if not pending_role_id:
                await interaction.response.send_message("❌ Configure d'abord le rôle en attente (`action:verification`).", ephemeral=True)
                return
            pending_role = guild.get_role(pending_role_id)
            if pending_role is None:
                await interaction.response.send_message("❌ Rôle en attente introuvable.", ephemeral=True)
                return
            await interaction.response.defer(ephemeral=True, thinking=True)
            changed = await self._apply_restrictions(guild)
            db.set_config(gid, "welcome_restrictions_applied", str(pending_role.id))
            await interaction.followup.send(f"✅ Restrictions appliquées sur {changed} salon(s) pour {pending_role.mention}.", ephemeral=True)
            return

        if act == "test":
            if not isinstance(interaction.user, discord.Member):
                await interaction.response.send_message("❌ Serveur uniquement.", ephemeral=True)
                return
            await interaction.response.defer(ephemeral=True)
            await self._send_welcome_message(interaction.user, test=True)
            await interaction.followup.send("✅ Test envoyé (si configuré).", ephemeral=True)
            return

        await interaction.response.send_message("❌ Action inconnue.", ephemeral=True)
    # ── helpers ──
    async def _apply_restrictions(self, guild: discord.Guild) -> int:
        """Bloque tous les salons au rôle en attente, sauf le salon de vérification."""
        db = self.bot.db
        pending_role_id = _cfg_int(db, guild.id, "welcome_pending_role_id", 0)
        if not pending_role_id:
            return 0
        pending_role = guild.get_role(pending_role_id)
        if pending_role is None:
            return 0
        verify_channel_id = _cfg_int(db, guild.id, "welcome_verification_channel", 0)
        allowed_ids = {verify_channel_id} if verify_channel_id else set()
        changed = 0
        for channel in guild.channels:
            try:
                ow = channel.overwrites_for(pending_role)
                if channel.id in allowed_ids:
                    if ow.view_channel is not True:
                        ow.view_channel = True
                        await channel.set_permissions(
                            pending_role, overwrite=ow, reason="Bienvenue: canal vérification"
                        )
                        changed += 1
                elif ow.view_channel is not False:
                    ow.view_channel = False
                    await channel.set_permissions(
                        pending_role, overwrite=ow, reason="Bienvenue: restriction en attente"
                    )
                    changed += 1
            except Exception:
                logger.debug("Impossible de restreindre %s", getattr(channel, "name", channel))
                continue
        return changed

    async def _send_welcome_message(self, member: discord.Member, *, test: bool = False) -> None:
        db = self.bot.db
        gid = member.guild.id
        channel_id = _cfg_int(db, gid, "welcome_channel", 0)
        if not channel_id:
            return
        channel = member.guild.get_channel(channel_id)
        if not isinstance(channel, discord.TextChannel):
            return
        template = str(db.get_config(gid, "welcome_message") or "Bienvenue {member} sur **{server}** !")
        content = _format_welcome(template, member)
        try:
            await channel.send(content, allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False))
        except Exception:
            logger.exception("Failed to send welcome message")

    async def _send_verification_prompt(self, member: discord.Member) -> None:
        db = self.bot.db
        gid = member.guild.id
        if not _cfg_bool(db, gid, "welcome_verification_enabled", False):
            return
        questions = _cfg_json(db, gid, "welcome_questions", [])
        if not isinstance(questions, list):
            questions = []
        db.upsert_welcome_pending(gid, member.id, status="pending", answers=[], step=0)
        # assign pending role
        pending_role_id = _cfg_int(db, gid, "welcome_pending_role_id", 0)
        if pending_role_id:
            role = member.guild.get_role(pending_role_id)
            if role:
                try:
                    await member.add_roles(role, reason="Bienvenue: en attente de vérification")
                except Exception:
                    logger.exception("Failed to assign pending role")
        # Bloque l'accès aux salons tant que la vérification n'est pas terminée.
        await self._apply_restrictions(member.guild)

        q_count = len(questions)
        desc = (
            f"{member.mention}, bienvenue !\n\n"
            f"Avant d'accéder au serveur, réponds à {q_count} question(s).\n"
            "Clique sur le bouton ci-dessous pour commencer."
            if q_count else
            f"{member.mention}, clique sur le bouton ci-dessous pour valider ton arrivée."
        )
        embed = discord.Embed(title="Vérification d'arrivée", description=desc, color=EMBED_COLOR_WARNING)

        # DM garanti : même avec tous les salons bloqués, le membre peut vérifier.
        try:
            await member.send(embed=embed, view=WelcomeVerifyView())
        except Exception:
            logger.debug("DM de vérification impossible pour %s", member.id)

        # Et un bouton dans le salon de vérification s'il est configuré.
        verify_channel_id = _cfg_int(db, gid, "welcome_verification_channel", 0)
        if verify_channel_id:
            channel = member.guild.get_channel(verify_channel_id)
            if isinstance(channel, discord.TextChannel):
                try:
                    await channel.send(embed=embed, view=WelcomeVerifyView())
                except Exception:
                    logger.exception("Failed to send verification prompt")

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        if member.bot:
            return
        logger.info(
            "Bienvenue : arrivée de %s (%s) sur le serveur %s (%s)",
            member.display_name,
            member.id,
            member.guild.name,
            member.guild.id,
        )
        try:
            await self._send_welcome_message(member)
            await self._send_verification_prompt(member)
        except Exception:
            logger.exception("Welcome on_member_join failed")

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent) -> None:
        # Reaction roles: config key welcome_reaction_roles = {"message_id": {"emoji": role_id}}
        if payload.guild_id is None or payload.user_id == getattr(self.bot.user, "id", None):
            return
        db = self.bot.db
        mapping = _cfg_json(db, payload.guild_id, "welcome_reaction_roles", {})
        if not isinstance(mapping, dict):
            return
        msg_map = mapping.get(str(payload.message_id))
        if not isinstance(msg_map, dict):
            return
        emoji_key = str(payload.emoji.id) if payload.emoji.id else str(payload.emoji.name)
        role_id = msg_map.get(emoji_key) or msg_map.get(str(payload.emoji))
        if not role_id:
            return
        guild = self.bot.get_guild(payload.guild_id)
        if guild is None:
            return
        role = guild.get_role(int(role_id))
        if role is None:
            return
        member = guild.get_member(payload.user_id)
        if member is None:
            try:
                member = await guild.fetch_member(payload.user_id)
            except Exception:
                return
        try:
            if role not in member.roles:
                await member.add_roles(role, reason="Bienvenue: reaction role")
        except Exception:
            pass

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent) -> None:
        if payload.guild_id is None or payload.user_id == getattr(self.bot.user, "id", None):
            return
        db = self.bot.db
        mapping = _cfg_json(db, payload.guild_id, "welcome_reaction_roles", {})
        if not isinstance(mapping, dict):
            return
        msg_map = mapping.get(str(payload.message_id))
        if not isinstance(msg_map, dict):
            return
        emoji_key = str(payload.emoji.id) if payload.emoji.id else str(payload.emoji.name)
        role_id = msg_map.get(emoji_key) or msg_map.get(str(payload.emoji))
        if not role_id:
            return
        guild = self.bot.get_guild(payload.guild_id)
        if guild is None:
            return
        role = guild.get_role(int(role_id))
        if role is None:
            return
        member = guild.get_member(payload.user_id)
        if member is None:
            try:
                member = await guild.fetch_member(payload.user_id)
            except Exception:
                return
        try:
            if role in member.roles:
                await member.remove_roles(role, reason="Bienvenue: reaction role")
        except Exception:
            pass

async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Welcome(bot))
