"""Cog Bump : système de bump serveur minimaliste, avec rappels automatiques.

Le bot crée et publie le bump, tient le classement, et rappelle aux membres
quand le bump redevient disponible (le bump automatique est désactivé).
"""
from __future__ import annotations

import asyncio
import hmac
import io
import math
import os
import time
from contextlib import asynccontextmanager

import discord
from discord import app_commands
from discord.ext import commands
from PIL import Image, ImageDraw, ImageFont

from config import EMBED_COLOR, EMBED_COLOR_SUCCESS
from emergency import proactive_allowed


BUMP_COOLDOWN = 3600  # 1 heure en secondes
BUMP_ADMIN_PASSWORD = os.getenv("BUMP_ADMIN_PASSWORD", "")
# Le bot ne publie aucun message automatique par défaut : les membres utilisent
# /bump ou le bouton. Activable avec BUMP_REMINDERS_ENABLED=true si besoin.
BUMP_REMINDERS_ENABLED = os.getenv("BUMP_REMINDERS_ENABLED", "false").strip().lower() in {
    "1", "true", "oui", "on"
}
BUMP_REMINDER_CHECK_INTERVAL = 30
BUMP_FINAL_REMINDER = 60  # conservé pour les helpers de compatibilité (plus utilisé en production)
GLOBAL_CONFIG_ID = 0  # "serveur" virtuel pour les réglages communs à tous

# Le bot ne bump plus tout seul : il rappelle uniquement que le bump est disponible.
AUTO_BUMP_ENABLED = False

DEFAULT_BUMP_MESSAGE = (
    "🚀 **{serveur}** vient d'être bumpé !\n"
    "Total : **{bumps}** bump(s) • Prochain bump {prochain}"
)


# Helpers de compatibilité : conservés pour les outils/tests existants, mais la
# boucle de rappels n'envoie plus que le message « bump disponible ».
def bump_notice_is_due(
    now: float,
    last_bump: float,
    last_notice: float,
    cooldown: int,
    notice_delay: int,
) -> bool:
    """Vrai si la pré-notification doit être envoyée pour le cycle en cours."""
    if notice_delay <= 0 or notice_delay >= cooldown:
        return False
    bump_at = (last_bump or 0) + cooldown
    notice_at = bump_at - notice_delay
    return notice_at <= now < bump_at and (last_notice or 0) < notice_at


def bump_call_is_due(
    now: float,
    last_bump: float,
    last_call: float,
    cooldown: int,
    delay: int = BUMP_FINAL_REMINDER,
) -> bool:
    """Vrai si le rappel « bump disponible dans 1 minute » doit être envoyé."""
    if delay <= 0 or delay >= cooldown:
        return False
    bump_at = (last_bump or 0) + cooldown
    call_at = bump_at - delay
    return call_at <= now < bump_at and (last_call or 0) < call_at


def render_bump_message(template: str, guild_name: str, bumps: int, next_ts: int, mention: str) -> str:
    """Applique les variables du message personnalisé de bump."""
    text = template or DEFAULT_BUMP_MESSAGE
    text = text.replace("{serveur}", guild_name)
    text = text.replace("{bumps}", str(bumps))
    text = text.replace("{prochain}", f"<t:{next_ts}:R>")
    text = text.replace("{mention}", mention)
    # Si aucun placeholder de mention n'est utilisé, on l'ajoute au début
    if mention and mention not in text:
        text = f"{mention} {text}"
    return text.strip()



def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    """Charge une police système avec une police de secours."""
    candidates = [
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf" if bold else "/System/Library/Fonts/Supplemental/Arial.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # anciennes versions de Pillow
        return ImageFont.load_default()


def _heart_points(cx: float, cy: float, size: float) -> list[tuple[float, float]]:
    """Points d'un cœur (courbe paramétrique) centré sur (cx, cy)."""
    points: list[tuple[float, float]] = []
    scale = size / 34.0
    for i in range(361):
        t = math.radians(i)
        x = 16 * math.sin(t) ** 3
        y = -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))
        points.append((cx + x * scale, cy + y * scale))
    return points


def _circular_avatar(avatar_bytes: bytes, diameter: int) -> Image.Image:
    """Découpe l'avatar en cercle."""
    avatar = Image.open(io.BytesIO(avatar_bytes)).convert("RGBA")
    avatar = avatar.resize((diameter, diameter), Image.LANCZOS)

    mask = Image.new("L", (diameter * 4, diameter * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, diameter * 4 - 1, diameter * 4 - 1), fill=255)
    mask = mask.resize((diameter, diameter), Image.LANCZOS)

    result = Image.new("RGBA", (diameter, diameter), (0, 0, 0, 0))
    result.paste(avatar, (0, 0), mask)
    return result


def _vertical_gradient(width: int, height: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    """Fond en dégradé vertical."""
    base = Image.new("RGB", (1, height))
    for y in range(height):
        ratio = y / max(height - 1, 1)
        base.putpixel(
            (0, y),
            (
                int(top[0] + (bottom[0] - top[0]) * ratio),
                int(top[1] + (bottom[1] - top[1]) * ratio),
                int(top[2] + (bottom[2] - top[2]) * ratio),
            ),
        )
    return base.resize((width, height))


def build_thanks_card(avatar_bytes: bytes, display_name: str) -> io.BytesIO:
    """Crée une petite carte de remerciement avec l'avatar, un cœur et « Merci »."""
    width, height = 720, 320
    card = _vertical_gradient(width, height, (44, 47, 63), (88, 42, 74)).convert("RGBA")

    draw = ImageDraw.Draw(card)

    # Halo doux derrière l'avatar
    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    gdraw.ellipse((80, 40, 320, 280), fill=(255, 111, 165, 60))
    card = Image.alpha_composite(card, glow)
    draw = ImageDraw.Draw(card)

    # Avatar rond avec anneau
    diameter = 190
    avatar = _circular_avatar(avatar_bytes, diameter)
    ax, ay = 105, (height - diameter) // 2
    draw.ellipse((ax - 8, ay - 8, ax + diameter + 7, ay + diameter + 7), outline=(255, 255, 255, 235), width=6)
    card.alpha_composite(avatar, (ax, ay))

    # Cœur
    heart_cx, heart_cy = 640, 105
    heart_points = _heart_points(heart_cx, heart_cy, 62)
    draw.polygon(heart_points, fill=(255, 92, 141, 255))
    draw.line(heart_points, fill=(255, 190, 214, 255), width=3, joint="curve")

    # Textes
    font_big = _load_font(64, bold=True)
    font_small = _load_font(26)
    font_name = _load_font(34, bold=True)

    text_x = ax + diameter + 55
    draw.text((text_x, 92), "Merci !", font=font_big, fill=(255, 255, 255, 255))
    draw.text((text_x, 176), "Merci d'avoir bumpé le serveur", font=font_small, fill=(228, 225, 235, 255))

    name = display_name if len(display_name) <= 18 else display_name[:17] + "…"
    draw.text((text_x, 214), name, font=font_name, fill=(255, 145, 180, 255))

    # Petite ligne décorative
    draw.rounded_rectangle((text_x, 262, text_x + 260, 268), radius=3, fill=(255, 145, 180, 180))

    buffer = io.BytesIO()
    card.convert("RGB").save(buffer, format="PNG")
    buffer.seek(0)
    return buffer


def _placeholder_avatar(name: str, diameter: int) -> Image.Image:
    """Avatar de secours : cercle coloré avec l'initiale du pseudo."""
    palette = [
        (255, 111, 165), (120, 170, 255), (104, 211, 166),
        (255, 196, 87), (178, 132, 255), (255, 138, 128),
    ]
    color = palette[sum(ord(c) for c in name or "?") % len(palette)]
    image = Image.new("RGBA", (diameter, diameter), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((0, 0, diameter - 1, diameter - 1), fill=color)
    initial = (name.strip()[:1] or "?").upper()
    font = _load_font(int(diameter * 0.48), bold=True)
    bbox = font.getbbox(initial)
    x = (diameter - (bbox[2] - bbox[0])) / 2 - bbox[0]
    y = (diameter - (bbox[3] - bbox[1])) / 2 - bbox[1]
    draw.text((x, y), initial, font=font, fill=(255, 255, 255, 255))
    return image


def _draw_centered_text(
    draw: ImageDraw.ImageDraw,
    center_x: float,
    top_y: float,
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int, int],
) -> None:
    bbox = font.getbbox(text)
    width = bbox[2] - bbox[0]
    draw.text((center_x - width / 2 - bbox[0], top_y), text, font=font, fill=fill)


def _fit_name(name: str, font: ImageFont.FreeTypeFont, max_width: int) -> str:
    """Tronque le pseudo pour qu'il tienne dans max_width."""
    if font.getbbox(name)[2] - font.getbbox(name)[0] <= max_width:
        return name
    truncated = name
    while truncated and (font.getbbox(truncated + "…")[2] - font.getbbox(truncated + "…")[0]) > max_width:
        truncated = truncated[:-1]
    return (truncated + "…") if truncated else "…"


def build_bumpers_card(entries: list[dict]) -> io.BytesIO:
    """Crée le podium image du top 3 des bumpers (avatar + pseudo + bumps)."""
    width, height = 780, 340
    card = _vertical_gradient(width, height, (44, 47, 63), (74, 38, 66)).convert("RGBA")
    draw = ImageDraw.Draw(card)

    draw.text((26, 16), "TOP BUMPERS", font=_load_font(24, bold=True), fill=(255, 145, 180, 255))

    medals = [(255, 205, 60), (200, 205, 215), (205, 130, 70)]
    diameter = 150
    centers = [150, 390, 630]
    avatar_top = 60

    font_name = _load_font(30, bold=True)
    font_count = _load_font(23)
    font_rank = _load_font(24, bold=True)

    for index, entry in enumerate(entries[:3]):
        cx = centers[index]
        avatar_bytes = entry.get("avatar")
        name = entry.get("name") or "Membre"
        count = int(entry.get("count") or 0)

        if avatar_bytes:
            try:
                avatar = _circular_avatar(avatar_bytes, diameter)
            except Exception:
                avatar = _placeholder_avatar(name, diameter)
        else:
            avatar = _placeholder_avatar(name, diameter)

        # Halo coloré derrière l'avatar
        glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(glow)
        gdraw.ellipse(
            (cx - diameter / 2 - 12, avatar_top - 12, cx + diameter / 2 + 12, avatar_top + diameter + 12),
            fill=(*medals[index][:3], 45),
        )
        card = Image.alpha_composite(card, glow)
        draw = ImageDraw.Draw(card)

        # Annneau + avatar
        ring = 5
        draw.ellipse(
            (cx - diameter / 2 - ring, avatar_top - ring,
             cx + diameter / 2 + ring, avatar_top + diameter + ring),
            outline=(*medals[index][:3], 255),
            width=ring,
        )
        card.alpha_composite(avatar, (int(cx - diameter / 2), avatar_top))

        # Badge de rang en haut à droite de l'avatar
        badge_r = 24
        bx = cx + diameter / 2 - 6
        by = avatar_top + 6
        draw.ellipse((bx - badge_r, by - badge_r, bx + badge_r, by + badge_r), fill=(*medals[index][:3], 255))
        rank_txt = str(index + 1)
        bbox = font_rank.getbbox(rank_txt)
        draw.text(
            (bx - (bbox[2] - bbox[0]) / 2 - bbox[0], by - (bbox[3] - bbox[1]) / 2 - bbox[1]),
            rank_txt, font=font_rank, fill=(35, 30, 40, 255),
        )

        # Pseudo + nombre de bumps
        fitted = _fit_name(name, font_name, 210)
        _draw_centered_text(draw, cx, avatar_top + diameter + 18, fitted, font_name, (255, 255, 255, 255))
        _draw_centered_text(
            draw, cx, avatar_top + diameter + 54,
            f"{count} bump{'s' if count != 1 else ''}", font_count, (255, 168, 198, 255),
        )

    buffer = io.BytesIO()
    card.convert("RGB").save(buffer, format="PNG")
    buffer.seek(0)
    return buffer


def bump_reminder_is_due(now: float, last_bump: float, last_reminder: float, cooldown: int) -> bool:
    """A reminder is due one configured cooldown after the latest bump/reminder."""
    return now - max(last_bump or 0, last_reminder or 0) >= cooldown



def format_count(count: int) -> str:
    """Formate un nombre en 1.2K / 3.4M."""
    if count >= 1_000_000:
        return f"{count / 1_000_000:.1f}M"
    if count >= 1_000:
        return f"{count / 1_000:.1f}K"
    return str(count)


async def create_server_invite(guild: discord.Guild, channel: discord.abc.GuildChannel) -> str | None:
    """Crée (ou récupère) une invitation permanente du serveur, gérée par le bot."""
    # Réutiliser une invitation existante créée par le bot si possible
    try:
        if guild.me.guild_permissions.manage_guild:
            invites = await guild.invites()
            for invite in invites:
                if invite.inviter and invite.inviter.id == guild.me.id and not invite.max_age:
                    return invite.url
    except (discord.Forbidden, discord.HTTPException):
        pass

    # Sinon en créer une nouvelle
    try:
        invite = await channel.create_invite(
            max_age=0,
            max_uses=0,
            unique=False,
            reason="Invitation automatique du système de bump",
        )
        return invite.url
    except (discord.Forbidden, discord.HTTPException):
        return None


class BumpView(discord.ui.View):
    """Vue avec bouton pour bump rapidement."""

    def __init__(self, cog: "Bump") -> None:
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(label="🚀 Bump", style=discord.ButtonStyle.success, custom_id="bump_now")
    async def bump_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog.bump_callback(interaction)


class BumpCooldownModal(discord.ui.Modal, title="Configuration globale du bump"):
    mot_de_passe = discord.ui.TextInput(
        label="Mot de passe",
        placeholder="Saisissez le mot de passe",
        min_length=1,
        max_length=32,
        required=True,
    )

    def __init__(self, cog: "Bump", guild_id: int, temps_minutes: int) -> None:
        super().__init__()
        self.cog = cog
        self.guild_id = guild_id
        self.temps_minutes = temps_minutes

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not BUMP_ADMIN_PASSWORD or not hmac.compare_digest(self.mot_de_passe.value, BUMP_ADMIN_PASSWORD):
            await interaction.response.send_message("❌ Mot de passe incorrect.", ephemeral=True)
            return

        cooldown = self.temps_minutes * 60

        # Réglage global : appliqué à tous les serveurs
        self.cog.db.set_config_immediate(GLOBAL_CONFIG_ID, "bump_cooldown_seconds", cooldown)

        await interaction.response.send_message(
            f"✅ **Tous les serveurs** : délai de **{self.temps_minutes} min** entre deux bumps.\n"
            "✅ Seul le rappel « le bump est disponible » est envoyé.",
            ephemeral=True,
        )






class Bump(commands.Cog):
    """Système de bump serveur minimaliste."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.db = bot.db
        self._reminder_task: asyncio.Task | None = None

    async def cog_load(self) -> None:
        self.bot.add_view(BumpView(self))
        if BUMP_REMINDERS_ENABLED:
            self._reminder_task = asyncio.create_task(self.bump_reminder_loop())

    async def cog_unload(self) -> None:
        if self._reminder_task:
            self._reminder_task.cancel()
            try:
                await self._reminder_task
            except asyncio.CancelledError:
                pass

    def get_bump_cooldown(self, guild_id: int) -> int:
        """Délai entre deux bumps : réglage global prioritaire (tous les serveurs)."""
        global_value = self.db.get_config(GLOBAL_CONFIG_ID, "bump_cooldown_seconds")
        if global_value is not None:
            return int(global_value)
        return int(self.db.get_config(guild_id, "bump_cooldown_seconds", BUMP_COOLDOWN))

    def get_bump_message(self, guild_id: int) -> str:
        """Message personnalisé de notification de bump (par serveur)."""
        return self.db.get_config(guild_id, "bump_message", DEFAULT_BUMP_MESSAGE) or DEFAULT_BUMP_MESSAGE

    def get_bump_mention(self, guild_id: int) -> str:
        """Mention du rôle configuré pour les notifications de bump."""
        role_id = self.db.get_config(guild_id, "bump_mention_role_id")
        return f"<@&{role_id}>" if role_id else ""

    def get_bump_mention_role_id(self, guild_id: int) -> int | None:
        """ID du rôle mentionné, ou None si aucun rôle n'est configuré."""
        raw = self.db.get_config(guild_id, "bump_mention_role_id")
        try:
            return int(raw) if raw else None
        except (TypeError, ValueError):
            return None

    @asynccontextmanager
    async def _pingable_role(self, guild, role_id: int | None):
        """Rend le rôle mentionnable le temps d'un envoi, puis le restaure.

        Discord ne notifie pas un rôle non mentionnable, même si le message
        contient ``<@&id>``. Quand le bot a les droits, on bascule le rôle
        juste pendant l'envoi. Sinon on prévient dans la console.
        """
        role = guild.get_role(role_id) if role_id and hasattr(guild, "get_role") else None
        if role is None or getattr(role, "mentionable", True):
            yield False
            return

        me = getattr(guild, "me", None)
        perms = getattr(me, "guild_permissions", None)
        can_edit = bool(getattr(perms, "manage_roles", False))
        try:
            can_edit = can_edit and me.top_role > role
        except Exception:
            can_edit = False

        if not can_edit:
            print(
                f"[Bump] Rôle {role.name} non mentionnable et droits insuffisants "
                f"sur {getattr(guild, 'name', guild.id)} : le message s'affiche "
                "sans notification. Autorisez « Mentionner les rôles » pour le bot "
                "ou rendez le rôle mentionnable."
            )
            yield False
            return

        try:
            await role.edit(mentionable=True, reason="Rappel de bump")
        except discord.HTTPException as e:
            print(f"[Bump] Impossible de rendre le rôle mentionnable : {e}")
            yield False
            return

        try:
            yield True
        finally:
            try:
                await role.edit(mentionable=False, reason="Fin du rappel de bump")
            except discord.HTTPException:
                pass

    async def _ensure_invite(self, guild: discord.Guild, channel: discord.abc.GuildChannel, current: str | None) -> str:
        """Garantit qu'une invitation existe, créée par le bot si besoin."""
        if current:
            return current
        return await create_server_invite(guild, channel) or ""

    async def _thanks_png(self, user: discord.abc.User) -> bytes | None:
        """Génère la carte de remerciement (avatar + cœur + « Merci »)."""
        try:
            avatar_bytes = await user.display_avatar.replace(size=256, format="png").read()
            buffer = await asyncio.to_thread(build_thanks_card, avatar_bytes, user.display_name)
            return buffer.getvalue()
        except Exception as e:
            print(f"[Bump] Erreur génération carte de remerciement: {e}")
            return None

    @staticmethod
    def _thanks_file(png: bytes) -> discord.File:
        return discord.File(io.BytesIO(png), filename="merci.png")

    # ── /bump ──────────────────────────────────────────────────────────────
    @app_commands.command(name="bump", description="Bump le serveur")
    @app_commands.describe(description="Description courte du serveur (optionnel)")
    async def bump(self, interaction: discord.Interaction, description: str = None) -> None:
        await interaction.response.defer(ephemeral=False)
        guild = interaction.guild
        if not guild:
            await interaction.followup.send("❌ Commande réservée aux serveurs.", ephemeral=True)
            return

        bump_data = await asyncio.to_thread(self.db.get_bump_data, guild.id)
        if not bump_data:
            await interaction.followup.send(
                "❌ Bump non configuré. Utilise `/bump_config` pour l'activer.", ephemeral=True
            )
            return

        last_bump = bump_data["last_bump"] or 0
        now = time.time()
        cooldown = self.get_bump_cooldown(guild.id)
        remaining = cooldown - (now - last_bump)

        if remaining > 0:
            hours = int(remaining // 3600)
            minutes = int((remaining % 3600) // 60)
            await interaction.followup.send(
                f"⏳ Cooldown : prochain bump dans **{hours}h {minutes}m**.", ephemeral=True
            )
            return

        # Le bot gère lui-même le lien d'invitation
        channel = guild.get_channel(bump_data["channel_id"]) or interaction.channel
        invite_url = await self._ensure_invite(guild, channel, bump_data["invite_url"])

        new_count, bump_time = await asyncio.to_thread(self.db.record_bump, guild.id, interaction.user.id)

        await asyncio.to_thread(
            self.db.set_bump_channel,
            guild.id,
            bump_data["channel_id"],
            invite_url,
            description or bump_data["description"] or "",
        )

        embed = discord.Embed(
            title="Merci pour ton bump ! 💖",
            description=(
                f"Un grand merci {interaction.user.mention} !\n"
                f"**{guild.name}** — **{new_count}** bump(s)"
            ),
            color=EMBED_COLOR_SUCCESS,
            timestamp=discord.utils.utcnow(),
        )
        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)
        embed.add_field(name="Prochain bump", value=f"<t:{int(bump_time + cooldown)}:R>", inline=True)
        embed.add_field(name="Par", value=interaction.user.mention, inline=True)
        if invite_url:
            embed.add_field(name="Invitation", value=invite_url, inline=False)
        if description or bump_data["description"]:
            embed.add_field(name="Description", value=(description or bump_data["description"])[:300], inline=False)

        # Petite image de remerciement avec l'avatar du membre
        thanks_png = await self._thanks_png(interaction.user)
        view = BumpView(self)
        if thanks_png:
            embed.set_image(url="attachment://merci.png")
            await interaction.followup.send(
                embed=embed, view=view, file=self._thanks_file(thanks_png)
            )
        else:
            await interaction.followup.send(embed=embed, view=view)

        bump_channel = guild.get_channel(bump_data["channel_id"])
        if bump_channel and bump_channel != interaction.channel:
            try:
                if thanks_png:
                    await bump_channel.send(
                        embed=embed, view=view, file=self._thanks_file(thanks_png)
                    )
                else:
                    await bump_channel.send(embed=embed, view=view)
            except discord.HTTPException:
                pass

    async def bump_callback(self, interaction: discord.Interaction) -> None:
        """Callback pour le bouton de bump."""
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild
        if not guild:
            await interaction.followup.send("❌ Serveur introuvable.", ephemeral=True)
            return

        bump_data = await asyncio.to_thread(self.db.get_bump_data, guild.id)
        if not bump_data:
            await interaction.followup.send("❌ Bump non configuré.", ephemeral=True)
            return

        last_bump = bump_data["last_bump"] or 0
        now = time.time()
        cooldown = self.get_bump_cooldown(guild.id)
        remaining = cooldown - (now - last_bump)

        if remaining > 0:
            hours = int(remaining // 3600)
            minutes = int((remaining % 3600) // 60)
            await interaction.followup.send(
                f"⏳ Cooldown : prochain bump dans **{hours}h {minutes}m**.", ephemeral=True
            )
            return

        channel = guild.get_channel(bump_data["channel_id"]) or interaction.channel
        invite_url = await self._ensure_invite(guild, channel, bump_data["invite_url"])

        new_count, bump_time = await asyncio.to_thread(self.db.record_bump, guild.id, interaction.user.id)

        if invite_url and invite_url != (bump_data["invite_url"] or ""):
            await asyncio.to_thread(
                self.db.set_bump_channel,
                guild.id,
                bump_data["channel_id"],
                invite_url,
                bump_data["description"] or "",
            )

        embed = discord.Embed(
            title="🚀 Serveur bumpé",
            description=f"**{guild.name}** — **{new_count}** bump(s)",
            color=EMBED_COLOR_SUCCESS,
            timestamp=discord.utils.utcnow(),
        )
        embed.add_field(name="Prochain bump", value=f"<t:{int(bump_time + cooldown)}:R>", inline=True)
        embed.add_field(name="Par", value=interaction.user.mention, inline=True)
        if invite_url:
            embed.add_field(name="Invitation", value=invite_url, inline=False)

        try:
            await interaction.followup.edit_message(interaction.message.id, embed=embed, view=BumpView(self))
        except discord.HTTPException:
            pass

        # Remerciement personnel avec l'image
        thanks_png = await self._thanks_png(interaction.user)
        thanks_embed = discord.Embed(
            title="Merci pour ton bump ! 💖",
            description=f"Merci {interaction.user.mention} d'avoir bumpé **{guild.name}** !",
            color=EMBED_COLOR_SUCCESS,
        )
        if thanks_png:
            thanks_embed.set_image(url="attachment://merci.png")
            await interaction.followup.send(
                embed=thanks_embed, file=self._thanks_file(thanks_png), ephemeral=True
            )
        else:
            await interaction.followup.send(embed=thanks_embed, ephemeral=True)

    @app_commands.command(name="config-bump", description="Régler le délai entre deux bumps (tous les serveurs)")
    @app_commands.describe(temps_minutes="Délai entre deux bumps, en minutes (1 à 10080)")
    @app_commands.checks.has_permissions(administrator=True)
    async def config_bump(
        self,
        interaction: discord.Interaction,
        temps_minutes: app_commands.Range[int, 1, 10080],
    ) -> None:
        if interaction.guild_id is None:
            await interaction.response.send_message("❌ Commande réservée aux serveurs.", ephemeral=True)
            return
        await interaction.response.send_modal(
            BumpCooldownModal(self, interaction.guild_id, temps_minutes)
        )

    @app_commands.command(name="message-bump", description="Choisir le message de notification de bump et le rôle mentionné")
    @app_commands.describe(message="Message personnalisé", role="Rôle à mentionner lors des notifications")
    @app_commands.checks.has_permissions(administrator=True)
    async def message_bump(
        self,
        interaction: discord.Interaction,
        message: str = None,
        role: discord.Role = None,
    ) -> None:
        if interaction.guild_id is None:
            await interaction.response.send_message("❌ Commande réservée aux serveurs.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)

        if message is not None:
            if not message.strip():
                await interaction.followup.send("❌ Le message ne peut pas être vide.", ephemeral=True)
                return
            await asyncio.to_thread(
                self.db.set_config_immediate, interaction.guild_id, "bump_message", message.strip()
            )

        if role is not None:
            await asyncio.to_thread(
                self.db.set_config_immediate, interaction.guild_id, "bump_mention_role_id", role.id
            )

        current_message = await asyncio.to_thread(self.db.get_config, interaction.guild_id, "bump_message")
        current_role_id = await asyncio.to_thread(
            self.db.get_config, interaction.guild_id, "bump_mention_role_id"
        )

        embed = discord.Embed(title="✅ Message de bump configuré", color=EMBED_COLOR_SUCCESS)
        embed.add_field(
            name="Message",
            value=f"```\n{(current_message or DEFAULT_BUMP_MESSAGE)[:1000]}\n```",
            inline=False,
        )
        embed.add_field(
            name="Rôle mentionné",
            value=f"<@&{current_role_id}>" if current_role_id else "*Aucun rôle*",
            inline=False,
        )
        embed.add_field(
            name="Variables disponibles",
            value="`{serveur}` • `{bumps}` • `{prochain}` • `{mention}`",
            inline=False,
        )
        await interaction.followup.send(embed=embed, ephemeral=True)

    # ── /bumpers ───────────────────────────────────────────────────────────
    @app_commands.command(name="bumpers", description="Top 10 des membres qui bumpent le plus ce serveur")
    @app_commands.guild_only()
    async def bumpers(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        rows = await asyncio.to_thread(self.db.get_bumpers_leaderboard, interaction.guild_id, 10)
        if not rows:
            await interaction.followup.send("📭 Aucun bump individuel enregistré.")
            return

        # Récupérer les 3 meilleurs avec leur avatar
        entries: list[dict] = []
        names: dict[int, str] = {}
        for position, row in enumerate(rows[:3]):
            member = interaction.guild.get_member(row["user_id"])
            display_name = member.display_name if member else "Membre parti"
            names[row["user_id"]] = display_name
            avatar_bytes = None
            if member:
                try:
                    avatar_bytes = await member.display_avatar.replace(size=256, format="png").read()
                except (discord.HTTPException, discord.NotFound):
                    avatar_bytes = None
            entries.append(
                {"avatar": avatar_bytes, "name": display_name, "count": row["bump_count"]}
            )

        png = await asyncio.to_thread(build_bumpers_card, entries)

        # Classement texte pour les rangs 4 à 10
        rest = []
        for position, row in enumerate(rows[3:], start=4):
            member = interaction.guild.get_member(row["user_id"])
            display_name = member.display_name if member else "Membre parti"
            rest.append(f"`#{position}` {display_name} — **{row['bump_count']}** bump(s)")

        embed = discord.Embed(
            title=f"Top bumpers — {interaction.guild.name}",
            description="\n".join(rest) if rest else "",
            color=EMBED_COLOR,
        )
        embed.set_image(url="attachment://bumpers.png")
        await interaction.followup.send(
            embed=embed, file=discord.File(io.BytesIO(png.getvalue()), filename="bumpers.png")
        )

    @app_commands.command(name="bump_config", description="Configurer le salon et les rappels de bump (admin)")
    @app_commands.describe(
        channel="Salon où publier les rappels de bump",
        description="Description courte du serveur (optionnel)",
        reminders="Activer les rappels selon le délai configuré",
    )
    @app_commands.checks.has_permissions(administrator=True)
    async def bump_config(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel,
        description: str = None,
        reminders: bool = True,
    ) -> None:
        await interaction.response.defer(ephemeral=True)

        # Le bot crée lui-même le lien d'invitation
        invite_url = await create_server_invite(interaction.guild, channel) or ""

        await asyncio.to_thread(
            self.db.set_bump_channel,
            interaction.guild_id,
            channel.id,
            invite_url,
            description or "",
        )
        await asyncio.to_thread(self.db.set_bump_reminder, interaction.guild_id, channel.id, reminders)

        embed = discord.Embed(title="✅ Bump configuré", color=EMBED_COLOR_SUCCESS)
        embed.add_field(name="Salon", value=channel.mention, inline=True)
        embed.add_field(name="Rappels", value="Activés" if reminders else "Désactivés", inline=True)
        if invite_url:
            embed.add_field(name="Invitation", value=invite_url, inline=False)
        if description:
            embed.add_field(name="Description", value=description, inline=False)
        await interaction.followup.send(embed=embed)

    # ── /bump_disable ──────────────────────────────────────────────────────
    @app_commands.command(name="bump_disable", description="Désactiver le système de bump (admin)")
    @app_commands.checks.has_permissions(administrator=True)
    async def bump_disable(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        await asyncio.to_thread(self.db.remove_bump_channel, interaction.guild_id)
        await asyncio.to_thread(self._disable_reminders, interaction.guild_id)
        await interaction.followup.send("🗑️ Bump désactivé.")

    def _disable_reminders(self, guild_id: int) -> None:
        with self.db._lock:
            self.db._conn.execute(
                "UPDATE bump_reminders SET enabled = 0 WHERE guild_id = ?",
                (guild_id,)
            )
            self.db._conn.commit()

    # ── Background Task: rappels de bump ───────────────────────────────────
    async def bump_reminder_loop(self) -> None:
        """Bump chaque serveur configuré, sans action humaine."""
        await self.bot.wait_until_ready()
        while not self.bot.is_closed():
            try:
                await self.send_automatic_bumps()
            except Exception as e:
                print(f"[Bump] Erreur boucle: {e}")
            await asyncio.sleep(BUMP_REMINDER_CHECK_INTERVAL)

    async def send_automatic_bumps(self) -> None:
        """Envoie uniquement le rappel « le bump est disponible » (plus de rappel imminent)."""
        if not BUMP_REMINDERS_ENABLED or not proactive_allowed():
            return
        reminders = await asyncio.to_thread(self.db.get_bump_reminders)
        now = time.time()

        for reminder in reminders:
            guild_id = reminder["guild_id"]
            channel_id = reminder["channel_id"]
            bump_data = await asyncio.to_thread(self.db.get_bump_data, guild_id)
            if not bump_data:
                continue

            guild = self.bot.get_guild(guild_id)
            if not guild:
                continue

            channel = guild.get_channel(channel_id)
            if not channel:
                continue

            permissions = channel.permissions_for(guild.me)
            if not permissions.send_messages:
                continue

            cooldown = self.get_bump_cooldown(guild_id)
            last_bump = bump_data["last_bump"] or 0
            role_mention = self.get_bump_mention(guild_id)
            custom_message = self.get_bump_message(guild_id)

            # Bump automatique (désactivé) : on prévient juste que c'est disponible
            if not AUTO_BUMP_ENABLED:
                if bump_reminder_is_due(
                    now, last_bump, reminder["last_reminder"] or 0, cooldown
                ):
                    available_text = (
                        f"{role_mention + ' ' if role_mention else ''}"
                        f"✅ **Le bump est disponible pour {guild.name} !**\n"
                        f"C'est le moment de bumper 🚀"
                    )
                    allowed = discord.AllowedMentions(
                        roles=True, users=False, everyone=False
                    )
                    try:
                        async with self._pingable_role(
                            guild, self.get_bump_mention_role_id(guild_id)
                        ):
                            await channel.send(available_text, allowed_mentions=allowed)
                        await asyncio.to_thread(
                            self.db.update_bump_reminder_time, guild_id
                        )
                    except discord.HTTPException as e:
                        print(f"[Bump] Erreur rappel disponible (serveur {guild_id}): {e}")
                continue

            # Le bump automatique lui-même
            if not bump_reminder_is_due(
                now, last_bump, reminder["last_reminder"] or 0, cooldown
            ):
                continue

            # Le bot gère lui-même l'invitation
            invite_url = await self._ensure_invite(guild, channel, bump_data["invite_url"])

            new_count, bump_time = await asyncio.to_thread(self.db.record_bump, guild_id)
            await asyncio.to_thread(self.db.update_bump_reminder_time, guild_id)

            if invite_url and invite_url != (bump_data["invite_url"] or ""):
                await asyncio.to_thread(
                    self.db.set_bump_channel,
                    guild_id,
                    channel_id,
                    invite_url,
                    bump_data["description"] or "",
                )

            embed = discord.Embed(
                title="🚀 Bump automatique",
                description=f"**{guild.name}** — **{new_count}** bump(s)",
                color=EMBED_COLOR,
                timestamp=discord.utils.utcnow(),
            )
            if guild.icon:
                embed.set_thumbnail(url=guild.icon.url)
            if invite_url:
                embed.add_field(name="Invitation", value=invite_url, inline=False)
            if bump_data["description"]:
                embed.add_field(name="Description", value=bump_data["description"][:200], inline=False)
            embed.add_field(name="Prochain bump", value=f"<t:{int(bump_time + cooldown)}:R>", inline=True)

            # Message personnalisé + mention du rôle configuré
            content = render_bump_message(
                custom_message,
                guild.name,
                new_count,
                int(bump_time + cooldown),
                role_mention,
            )

            try:
                await channel.send(
                    content=content,
                    embed=embed,
                    view=BumpView(self),
                    allowed_mentions=discord.AllowedMentions(
                        roles=True, users=False, everyone=False
                    ),
                )
            except discord.Forbidden:
                print(f"[Bump] Permission refusée (serveur {guild_id}).")
            except discord.HTTPException as e:
                print(f"[Bump] Erreur envoi (serveur {guild_id}): {e}")


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Bump(bot))
