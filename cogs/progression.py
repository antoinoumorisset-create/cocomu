"""Helpers shared by message XP and quest rewards."""
from __future__ import annotations

import io
import logging

import discord
from discord.ext import commands
from PIL import Image, ImageDraw, ImageFont

from config import XP_PER_LEVEL_BASE

logger = logging.getLogger("bot.progression")

BADGES: dict[int, tuple[str, str, str]] = {
    1: ("debutant", "🌱", "Débutant"),
    5: ("aventurier", "🧭", "Aventurier"),
    10: ("experimente", "⚔️", "Expérimenté"),
    20: ("expert", "💎", "Expert"),
    30: ("legende", "👑", "Légende"),
    50: ("mythique", "🌟", "Mythique"),
    100: ("immortel", "🏆", "Immortel"),
}


def _font(size: int, *, bold: bool = False) -> ImageFont.ImageFont:
    """Charge une police courante, avec une solution de secours portable."""
    candidates = (
        ("arialbd.ttf", "DejaVuSans-Bold.ttf") if bold
        else ("arial.ttf", "DejaVuSans.ttf")
    )
    for name in candidates:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def create_level_up_card(avatar_bytes: bytes, display_name: str, level: int) -> io.BytesIO:
    """Crée une carte PNG d'annonce de niveau à partir de l'avatar du membre."""
    width, height = 900, 300
    card = Image.new("RGBA", (width, height), (26, 20, 45, 255))
    draw = ImageDraw.Draw(card)

    # Décor violet/rose, lisible aussi pour les très longs pseudos.
    draw.rounded_rectangle((18, 18, width - 18, height - 18), radius=28, fill=(43, 32, 71, 255))
    draw.ellipse((610, -155, 1030, 265), fill=(112, 72, 190, 90))
    draw.ellipse((690, 135, 960, 405), fill=(235, 91, 158, 75))

    avatar = Image.open(io.BytesIO(avatar_bytes)).convert("RGBA").resize((190, 190))
    mask = Image.new("L", (190, 190), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, 189, 189), fill=255)
    card.paste(avatar, (55, 55), mask)
    draw.ellipse((49, 49, 251, 251), outline=(255, 211, 91, 255), width=6)

    name = display_name.strip() or "Membre"
    if len(name) > 28:
        name = f"{name[:27]}…"
    draw.text((290, 68), "NOUVEAU NIVEAU !", font=_font(28, bold=True), fill=(255, 211, 91, 255))
    draw.text((290, 112), name, font=_font(42, bold=True), fill=(255, 255, 255, 255))
    draw.rounded_rectangle((290, 182, 585, 242), radius=30, fill=(112, 72, 190, 255))
    draw.text((322, 194), f"NIVEAU {level}", font=_font(27, bold=True), fill=(255, 255, 255, 255))

    output = io.BytesIO()
    card.convert("RGB").save(output, format="PNG", optimize=True)
    output.seek(0)
    return output


async def level_up_file(member: discord.Member, level: int) -> discord.File | None:
    """Télécharge l'avatar et retourne la carte; une erreur n'empêche pas l'annonce."""
    try:
        avatar_bytes = await member.display_avatar.replace(size=256, format="png").read()
        image = create_level_up_card(avatar_bytes, member.display_name, level)
        return discord.File(image, filename="niveau.png")
    except (discord.HTTPException, OSError, ValueError):
        logger.exception("Impossible de créer la carte de niveau pour %s", member.id)
        return None


def level_for_xp(total_xp: int) -> int:
    """Retourne le niveau selon les seuils 100, 400, 900, etc."""
    return int((max(0, total_xp) / XP_PER_LEVEL_BASE) ** 0.5)


def xp_for_level(level: int) -> int:
    """XP total nécessaire pour atteindre le niveau demandé."""
    return XP_PER_LEVEL_BASE * level * level


def sync_badges(db, guild_id: int, user_id: int, level: int) -> list[str]:
    """Enregistre les badges des paliers déjà atteints et retourne les nouveaux."""
    earned = []
    for badge_level, (badge_id, _emoji, _name) in BADGES.items():
        if level >= badge_level and db.award_badge(guild_id, user_id, badge_id):
            earned.append(badge_id)
    return earned


async def grant_xp(
    bot: commands.Bot,
    guild: discord.Guild,
    member: discord.Member,
    amount: int,
) -> tuple[int, list[str], list[str]]:
    """Attribue l'XP, enregistre les badges et tente d'appliquer les rôles de niveau."""
    db = bot.db
    old_level = db.get_level(guild.id, member.id)
    db.add_xp(guild.id, member.id, amount)
    new_level = level_for_xp(db.get_total_xp(guild.id, member.id))
    if new_level > old_level:
        db.set_level(guild.id, member.id, new_level)

    new_badges = sync_badges(db, guild.id, member.id, new_level)
    role_errors: list[str] = []
    if new_level > old_level:
        bot_member = guild.me
        for level in range(max(1, old_level + 1), new_level + 1):
            role_id = db.get_config(guild.id, f"level_role_{level}")
            if not role_id or not str(role_id).isdigit():
                continue
            role = guild.get_role(int(role_id))
            if role is None:
                error = f"le rôle configuré pour le niveau {level} est introuvable"
                logger.warning("Récompense de niveau impossible sur %s : %s", guild.id, error)
                role_errors.append(error)
                continue
            if bot_member is None or not bot_member.guild_permissions.manage_roles or role >= bot_member.top_role:
                error = f"le bot ne peut pas attribuer le rôle {role.name}"
                logger.warning("Récompense de niveau impossible sur %s : %s", guild.id, error)
                role_errors.append(error)
                continue
            if role not in member.roles:
                try:
                    await member.add_roles(role, reason=f"Récompense du niveau {level}")
                except discord.Forbidden:
                    error = f"Discord a refusé l'attribution du rôle {role.name}"
                    logger.warning("Récompense de niveau impossible sur %s : %s", guild.id, error)
                    role_errors.append(error)
                except discord.HTTPException:
                    logger.exception("Échec de l'attribution du rôle de niveau %s", level)
                    role_errors.append(f"erreur Discord lors de l'attribution du rôle {role.name}")

    return new_level, new_badges, role_errors
