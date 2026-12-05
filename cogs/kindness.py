"""Cog Bienveillance : détecte les messages gentils et encourage l'auteur.

Quand un membre écrit un mot gentil (« merci », « de rien », « bravo »…),
le bot répond « C'est bien, continue comme ça ! » avec une image générée
autour de sa photo de profil, remplie de cœurs et de petits chats.
"""
from __future__ import annotations

import asyncio
import io
import math
import os
import random
import re
import time
import unicodedata

import discord
from discord.ext import commands
from PIL import Image, ImageDraw, ImageFont

from config import EMBED_COLOR_SUCCESS


# Délai minimal entre deux réactions du bot pour un même membre (secondes)
KINDNESS_COOLDOWN = 60

# Mots / expressions gentilles (comparées sans accents, en minuscules)
KIND_WORDS = [
    r"merc+i+",
    r"merci beaucoup",
    r"mille mercis",
    r"merci infiniment",
    r"remercie",
    r"de rien",
    r"derien",
    r"c'est gentil",
    r"c'est tres gentil",
    r"tres gentil",
    r"bonne journee",
    r"bonne soiree",
    r"bon courage",
    r"bravo",
    r"felicitations",
    r"bien joue",
    r"gg",
    r"je t'aime",
    r"prends soin de toi",
    r"t'es genial",
    r"tu es genial",
    r"tu es une bonne personne",
    r"bonne continuation",
    r"bonne chance",
    r"peace",
]

_KIND_REGEX = re.compile(
    r"|".join(rf"(?<!\w){pattern}(?!\w)" for pattern in KIND_WORDS),
    re.IGNORECASE,
)


def _normalize(text: str) -> str:
    """Minuscule + suppression des accents pour comparer les mots."""
    decomposed = unicodedata.normalize("NFKD", text)
    without_accents = "".join(c for c in decomposed if not unicodedata.combining(c))
    return without_accents.lower().replace("’", "'")


def is_kind_message(content: str) -> bool:
    """Vrai si le message contient un mot gentil reconnu."""
    if not content or len(content) > 400:
        return False
    return _KIND_REGEX.search(_normalize(content)) is not None


# ── Génération de l'image ────────────────────────────────────────────────────

def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    """Charge une police système avec plusieurs solutions de repli."""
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
    except TypeError:
        return ImageFont.load_default()


def _vertical_gradient(width: int, height: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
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


def _circular_avatar(avatar_bytes: bytes, diameter: int) -> Image.Image:
    avatar = Image.open(io.BytesIO(avatar_bytes)).convert("RGBA")
    avatar = avatar.resize((diameter, diameter), Image.LANCZOS)

    mask = Image.new("L", (diameter * 4, diameter * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, diameter * 4 - 1, diameter * 4 - 1), fill=255)
    mask = mask.resize((diameter, diameter), Image.LANCZOS)

    result = Image.new("RGBA", (diameter, diameter), (0, 0, 0, 0))
    result.paste(avatar, (0, 0), mask)
    return result


def _heart_points(cx: float, cy: float, size: float) -> list[tuple[float, float]]:
    points: list[tuple[float, float]] = []
    scale = size / 34.0
    for i in range(361):
        t = math.radians(i)
        x = 16 * math.sin(t) ** 3
        y = -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))
        points.append((cx + x * scale, cy + y * scale))
    return points


def _draw_heart(draw: ImageDraw.ImageDraw, cx: float, cy: float, size: float, fill: tuple[int, int, int, int]) -> None:
    points = _heart_points(cx, cy, size)
    draw.polygon(points, fill=fill)
    highlight = (min(255, fill[0] + 40), min(255, fill[1] + 40), min(255, fill[2] + 40), 255)
    draw.line(points, fill=highlight, width=2, joint="curve")


def _draw_cat(draw: ImageDraw.ImageDraw, cx: float, cy: float, size: float, fill: tuple[int, int, int, int]) -> None:
    """Dessine une petite tête de chat mignonne."""
    r = size / 2
    dark = (60, 48, 70, 255)
    inner = (255, 196, 214, 255)

    # Oreilles
    draw.polygon(
        [(cx - r * 0.85, cy - r * 0.35), (cx - r * 0.25, cy - r * 1.15), (cx - r * 0.05, cy - r * 0.25)],
        fill=fill,
    )
    draw.polygon(
        [(cx + r * 0.85, cy - r * 0.35), (cx + r * 0.25, cy - r * 1.15), (cx + r * 0.05, cy - r * 0.25)],
        fill=fill,
    )
    # Tête
    draw.ellipse((cx - r, cy - r * 0.7, cx + r, cy + r), fill=fill)

    # Yeux
    eye = max(2.0, r * 0.14)
    for sign in (-1, 1):
        ex = cx + sign * r * 0.38
        draw.ellipse((ex - eye, cy - r * 0.15 - eye, ex + eye, cy - r * 0.15 + eye), fill=dark)
    # Joues
    draw.ellipse((cx - r * 0.62, cy + r * 0.18, cx - r * 0.34, cy + r * 0.42), fill=inner)
    draw.ellipse((cx + r * 0.34, cy + r * 0.18, cx + r * 0.62, cy + r * 0.42), fill=inner)
    # Nez
    draw.polygon([(cx, cy + r * 0.12), (cx - r * 0.12, cy + r * 0.3), (cx + r * 0.12, cy + r * 0.3)], fill=dark)
    # Moustaches
    for dy in (-0.05, 0.12, 0.29):
        y = cy + r * dy
        draw.line((cx + r * 0.3, y, cx + r * 1.15, y - r * 0.12), fill=dark, width=2)
        draw.line((cx - r * 0.3, y, cx - r * 1.15, y - r * 0.12), fill=dark, width=2)


def build_kindness_card(avatar_bytes: bytes | None, display_name: str, seed: int = 0) -> io.BytesIO:
    """Image : avatar entouré/rempli de cœurs et de chats + message d'encouragement."""
    width, height = 640, 460
    card = _vertical_gradient(width, height, (43, 34, 58), (92, 42, 86)).convert("RGBA")

    center_x, center_y = width / 2, 168
    diameter = 176

    # Décorations : cœurs et chats autour de l'avatar
    rng = random.Random(seed)
    decorations: list[tuple[str, float, float, float]] = []
    for index in range(16):
        angle = (index / 16) * math.tau + rng.uniform(-0.12, 0.12)
        radius = rng.uniform(112, 158)
        dx = center_x + math.cos(angle) * radius
        dy = center_y + math.sin(angle) * radius
        if 250 < dy < 440:  # éviter la zone de texte
            continue
        size = rng.uniform(20, 34)
        decorations.append(("heart" if index % 2 == 0 else "cat", dx, dy, size))

    # Quelques décorations dans les coins
    for dx, dy in ((52, 52), (588, 58), (48, 240), (592, 232)):
        decorations.append(
            ("heart" if rng.random() < 0.5 else "cat", dx, dy, rng.uniform(24, 32))
        )

    # Halo
    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    gdraw.ellipse(
        (center_x - diameter / 2 - 18, center_y - diameter / 2 - 18,
         center_x + diameter / 2 + 18, center_y + diameter / 2 + 18),
        fill=(255, 111, 165, 70),
    )
    card = Image.alpha_composite(card, glow)

    # Avatar
    if avatar_bytes:
        try:
            avatar = _circular_avatar(avatar_bytes, diameter)
        except Exception:
            avatar = None
    else:
        avatar = None

    draw = ImageDraw.Draw(card)

    if avatar is None:
        avatar = Image.new("RGBA", (diameter, diameter), (0, 0, 0, 0))
        adraw = ImageDraw.Draw(avatar)
        adraw.ellipse((0, 0, diameter - 1, diameter - 1), fill=(255, 145, 180, 255))
    else:
        # Anneau blanc autour de l'avatar
        draw.ellipse(
            (center_x - diameter / 2 - 8, center_y - diameter / 2 - 8,
             center_x + diameter / 2 + 8, center_y + diameter / 2 + 8),
            outline=(255, 255, 255, 240), width=7,
        )

    card.alpha_composite(avatar, (int(center_x - diameter / 2), int(center_y - diameter / 2)))
    draw = ImageDraw.Draw(card)

    # Décorations (dessinées après l'avatar pour le « remplir »)
    heart_colors = [
        (255, 92, 141, 255), (255, 130, 170, 255), (255, 70, 110, 255), (255, 168, 198, 255)
    ]
    cat_colors = [
        (255, 236, 214, 255), (240, 226, 255, 255), (255, 214, 224, 255), (219, 236, 255, 255)
    ]
    for kind, dx, dy, size in decorations:
        if kind == "heart":
            _draw_heart(draw, dx, dy, size, rng.choice(heart_colors))
        else:
            _draw_cat(draw, dx, dy, size, rng.choice(cat_colors))

    # Textes
    font_big = _load_font(42, bold=True)
    font_name = _load_font(26, bold=True)

    def centered(text: str, top: float, font: ImageFont.FreeTypeFont, fill: tuple[int, int, int, int]) -> None:
        bbox = font.getbbox(text)
        draw.text((center_x - (bbox[2] - bbox[0]) / 2 - bbox[0], top), text, font=font, fill=fill)

    centered("C'est bien,", 292, font_big, (255, 255, 255, 255))
    centered("continue comme ça !", 342, font_big, (255, 255, 255, 255))

    name = display_name if len(display_name) <= 24 else display_name[:23] + "…"
    centered(name, 400, font_name, (255, 168, 198, 255))

    buffer = io.BytesIO()
    card.convert("RGB").save(buffer, format="PNG")
    buffer.seek(0)
    return buffer


class Kindness(commands.Cog):
    """Récompense les petits mots gentils."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._last_reaction: dict[int, float] = {}

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or not message.content:
            return

        content = message.content.strip()
        # Ignorer les commandes classiques
        if content.startswith(("!", "/", ".")):
            return

        # Éviter de doubler la réponse de l'IA dans son salon dédié
        if message.guild is not None:
            ai_channel = self.bot.db.get_config(message.guild.id, "ai_channel")
            if ai_channel and str(message.channel.id) == str(ai_channel):
                return
            admin_channel = self.bot.db.get_config(message.guild.id, "admin_ai_channel")
            if admin_channel and str(message.channel.id) == str(admin_channel):
                return

        if not is_kind_message(content):
            return

        # Anti-spam : une réaction toutes les KINDNESS_COOLDOWN secondes par membre
        now = time.time()
        last = self._last_reaction.get(message.author.id, 0)
        if now - last < KINDNESS_COOLDOWN:
            return
        self._last_reaction[message.author.id] = now

        # Nettoyage occasionnel du cache
        if len(self._last_reaction) > 5000:
            cutoff = now - KINDNESS_COOLDOWN * 4
            self._last_reaction = {
                uid: ts for uid, ts in self._last_reaction.items() if ts >= cutoff
            }

        avatar_bytes = None
        try:
            avatar_bytes = await message.author.display_avatar.replace(size=256, format="png").read()
        except (discord.HTTPException, discord.NotFound):
            avatar_bytes = None

        try:
            png = await asyncio.to_thread(
                build_kindness_card, avatar_bytes, message.author.display_name, message.author.id
            )
        except Exception:
            png = None

        embed = discord.Embed(
            title="💖 C'est bien, continue comme ça !",
            description=f"Merci {message.author.mention} pour ta gentillesse 🌸",
            color=EMBED_COLOR_SUCCESS,
        )

        try:
            if png is not None:
                embed.set_image(url="attachment://bienveillance.png")
                await message.reply(
                    embed=embed,
                    file=discord.File(io.BytesIO(png.getvalue()), filename="bienveillance.png"),
                    mention_author=False,
                )
            else:
                await message.reply(embed=embed, mention_author=False)
        except discord.HTTPException:
            pass


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Kindness(bot))
