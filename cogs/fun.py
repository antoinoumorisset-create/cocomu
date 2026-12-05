"""Cog divertissement : 8ball, RPS, quiz, niveaux, badges et classement."""
from __future__ import annotations

import io
import logging
import random

import discord
from PIL import Image, ImageDraw, ImageFont
from discord import app_commands
from discord.ext import commands

from config import (
    EIGHTBALL_RESPONSES,
    EMBED_COLOR,
    QUIZ_QUESTIONS,
    RPS_CHOICES,
)
from database import Database
from cogs.progression import BADGES, sync_badges, xp_for_level

logger = logging.getLogger("bot.fun")


def _rounded_avatar(img: Image.Image, size: int) -> Image.Image:
    """Recadre l'avatar en carré et le masque en rond."""
    img = img.convert("RGBA")
    w, h = img.size
    side = min(w, h)
    img = img.crop(((w - side) // 2, (h - side) // 2, (w - side) // 2 + side, (h - side) // 2 + side))
    img = img.resize((size, size), Image.LANCZOS)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size, size), fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out


def create_level_card(
    avatar_bytes: bytes, display_name: str, level: int,
    progress: int, total_xp: int, xp_current: int, xp_next: int,
) -> io.BytesIO:
    """Carte de niveau PNG : avatar, nom, niveau, barre de progression et pourcentage."""
    W, H = 900, 400
    card = Image.new("RGBA", (W, H))
    draw = ImageDraw.Draw(card)
    bg = Image.new("RGBA", (W, H), (30, 27, 45, 255))
    for i in range(H):
        t = i / H
        r = int(30 + (88 - 30) * t)
        g = int(27 + (40 - 27) * t)
        b = int(45 + (120 - 45) * t)
        draw.line([(0, i), (W, i)], fill=(r, g, b, 255))
    draw.rounded_rectangle((20, 20, W - 20, H - 20), radius=24, outline=(199, 146, 234, 255), width=3)
    card = Image.alpha_composite(card, bg)
    draw = ImageDraw.Draw(card)

    def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
        for name in ("arialbd.ttf", "arial.ttf", "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/arial.ttf"):
            try:
                return ImageFont.truetype(name, size)
            except OSError:
                continue
        return ImageFont.load_default()

    name_font = font(40, bold=True)
    big_font = font(64, bold=True)
    small_font = font(26)
    pct_font = font(88, bold=True)

    avatar = _rounded_avatar(Image.open(io.BytesIO(avatar_bytes)), 240)
    avatar_x, avatar_y = 70, 80
    draw.ellipse(
        (avatar_x - 10, avatar_y - 10, avatar_x + 250, avatar_y + 250),
        outline=(255, 215, 0, 255), width=6,
    )
    card.paste(avatar, (avatar_x, avatar_y), avatar)
    draw = ImageDraw.Draw(card)

    name = display_name[:18] + ("…" if len(display_name) > 18 else "")
    text_x = 380
    draw.text((text_x, 70), name, font=name_font, fill=(255, 255, 255, 255))
    draw.text((text_x, 130), f"Niveau {level}", font=big_font, fill=(199, 146, 234, 255))

    # Barre de progression
    bar_x, bar_y, bar_w, bar_h = 70, 320, W - 140, 40
    draw.rounded_rectangle((bar_x, bar_y, bar_x + bar_w, bar_y + bar_h), radius=20, fill=(255, 255, 255, 40))
    fill_w = max(bar_h, int(bar_w * progress / 100))
    if progress >= 100:
        fill_w = bar_w
    draw.rounded_rectangle((bar_x, bar_y, bar_x + fill_w, bar_y + bar_h), radius=20, fill=(120, 80, 200, 255))

    draw.text((bar_x, 260), f"XP : {total_xp - xp_current} / {xp_next - xp_current} vers le niveau {level + 1}", font=small_font, fill=(220, 220, 230, 255))
    pct_text = f"{progress} %"
    tw = draw.textlength(pct_text, font=pct_font)
    draw.text((W - 140 - tw, 180), pct_text, font=pct_font, fill=(255, 215, 0, 255))

    buf = io.BytesIO()
    card.convert("RGB").save(buf, format="PNG")
    buf.seek(0)
    return buf


class RPSView(discord.ui.View):
    """Boutons pierre-feuille-ciseaux."""

    def __init__(self, bot_choice: str) -> None:
        super().__init__(timeout=60)
        self.bot_choice = bot_choice

    @discord.ui.button(label="Pierre", emoji="🪨", style=discord.ButtonStyle.secondary)
    async def pierre(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(content=self._result("pierre"), view=None)

    @discord.ui.button(label="Feuille", emoji="📄", style=discord.ButtonStyle.secondary)
    async def feuille(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(content=self._result("feuille"), view=None)

    @discord.ui.button(label="Ciseaux", emoji="✂️", style=discord.ButtonStyle.secondary)
    async def ciseaux(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(content=self._result("ciseaux"), view=None)

    def _result(self, player: str) -> str:
        p, b = RPS_CHOICES[player], RPS_CHOICES[self.bot_choice]
        if player == self.bot_choice:
            return f"🤝 Égalité ! Vous avez choisi {p}, le bot a choisi {b}."
        wins = {"pierre": "ciseaux", "feuille": "pierre", "ciseaux": "feuille"}
        if wins[player] == self.bot_choice:
            return f"🎉 Vous gagnez ! {p} bat {b}."
        return f"😢 Vous perdez ! {b} bat {p}."


class QuizView(discord.ui.View):
    """Boutons de réponse pour le quiz."""

    def __init__(self, question: dict) -> None:
        super().__init__(timeout=120)
        self.correct_idx = question["choices"].index(question["answer"])
        self.correct_answer = question["answer"]
        for i, choice in enumerate(question["choices"]):
            self.add_item(QuizButton(label=choice, idx=i))


class QuizButton(discord.ui.Button):
    def __init__(self, label: str, idx: int) -> None:
        super().__init__(label=label, style=discord.ButtonStyle.secondary)
        self.idx = idx

    async def callback(self, interaction: discord.Interaction) -> None:
        view: QuizView = self.view
        correct = self.idx == view.correct_idx
        for child in view.children:
            child.disabled = True
            if child.idx == view.correct_idx:
                child.style = discord.ButtonStyle.success
            elif child is self:
                child.style = discord.ButtonStyle.danger
        await interaction.response.edit_message(
            content=(
                f"{'✅ Bonne réponse !' if correct else '❌ Mauvaise réponse !'} "
                f"La bonne réponse était : **{view.correct_answer}**."
            ),
            view=view,


        )
class Fun(commands.Cog):
    """Commandes de divertissement."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.db: Database = bot.db

    # ── /8ball ────────────────────────────────────────────────────────────
    @app_commands.command(name="8ball", description="Pose une question à la boule magique")
    @app_commands.describe(question="Votre question")
    async def eightball(self, interaction: discord.Interaction, question: str) -> None:
        if len(question) > 500:
            await interaction.response.send_message("❌ Question trop longue (500 caractères max).", ephemeral=True)
            return
        embed = discord.Embed(title="🎱 Boule magique", color=EMBED_COLOR)
        embed.add_field(name="Question", value=question, inline=False)
        embed.add_field(name="Réponse", value=random.choice(EIGHTBALL_RESPONSES), inline=False)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="rps", description="Jouer à pierre-feuille-ciseaux")
    @app_commands.describe(choix="Votre choix")
    @app_commands.choices(choix=[
        app_commands.Choice(name="Pierre", value="pierre"),
        app_commands.Choice(name="Feuille", value="feuille"),
        app_commands.Choice(name="Ciseaux", value="ciseaux"),
    ])
    async def rps(self, interaction: discord.Interaction, choix: str) -> None:
        bot_choice = random.choice(list(RPS_CHOICES.keys()))
        embed = discord.Embed(
            title="✊ Pierre-Feuille-Ciseaux", description="Le bot a choisi… à vous de jouer !", color=EMBED_COLOR
        )
        await interaction.response.send_message(embed=embed, view=RPSView(bot_choice))

    # ── /quiz ─────────────────────────────────────────────────────────────
    @app_commands.command(name="quiz", description="Lancer une question de quiz")
    async def quiz(self, interaction: discord.Interaction) -> None:
        q = random.choice(QUIZ_QUESTIONS)
        view = QuizView(q)
        embed = discord.Embed(title="❓ Quiz", description=f"**{q['question']}**", color=EMBED_COLOR)
        await interaction.response.send_message(embed=embed, view=view)

    # ── /niveaux ──────────────────────────────────────────────────────────
    @app_commands.command(name="niveaux", description="Voir votre niveau et votre progression XP")
    @app_commands.guild_only()
    @app_commands.describe(member="Membre (par défaut : vous)")
    async def niveaux(self, interaction: discord.Interaction, member: discord.Member = None) -> None:
        await self._show_level(interaction, member)

    async def _show_level(
        self, interaction: discord.Interaction, member: discord.Member | None
    ) -> None:
        target = member or interaction.user
        if target.bot:
            await interaction.response.send_message("ℹ️ Les bots ne gagnent pas d'XP.", ephemeral=True)
            return
        if self.db.get_config(interaction.guild_id, "xp_enabled", "true") != "true":
            await interaction.response.send_message("ℹ️ Le système d'XP est désactivé sur ce serveur.", ephemeral=True)
            return
        total_xp = self.db.get_total_xp(interaction.guild_id, target.id)
        lvl = self.db.get_level(interaction.guild_id, target.id)
        xp_for_current = xp_for_level(lvl)
        xp_for_next = xp_for_level(lvl + 1)
        progress = min(100, int((total_xp - xp_for_current) / (xp_for_next - xp_for_current) * 100))

        # Carte image avec l'avatar et le pourcentage ; repli sur embed si impossible.
        card = None
        try:
            avatar_bytes = await target.display_avatar.replace(size=256, format="png").read()
            card = create_level_card(avatar_bytes, target.display_name, lvl, progress, total_xp, xp_for_current, xp_for_next)
        except (discord.HTTPException, OSError, ValueError):
            logger.exception("Impossible de créer la carte de niveau pour %s", target.id)

        if card is not None:
            await interaction.response.send_message(
                content=f"📊 **{target.display_name}** — niveau {lvl}",
                file=discord.File(card, filename="niveau.png"),
            )
            return

        embed = discord.Embed(title=f"📊 Niveau de {target.display_name}", color=EMBED_COLOR)
        embed.set_thumbnail(url=target.display_avatar.url)
        embed.add_field(name="Niveau", value=str(lvl), inline=True)
        embed.add_field(name="XP total", value=str(total_xp), inline=True)
        embed.add_field(
            name="Progression",
            value=f"`{'█' * (progress // 10)}{'░' * (10 - progress // 10)}` "
            f"{progress}% ({total_xp}/{xp_for_next} XP)",
            inline=False,
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="badge", description="Voir vos badges de niveau")
    @app_commands.guild_only()
    @app_commands.describe(member="Membre (par défaut : vous)")
    async def badge(self, interaction: discord.Interaction, member: discord.Member = None) -> None:
        target = member or interaction.user
        if target.bot:
            await interaction.response.send_message("ℹ️ Les bots ne gagnent pas de badges.", ephemeral=True)
            return

        level = self.db.get_level(interaction.guild_id, target.id)
        sync_badges(self.db, interaction.guild_id, target.id, level)
        owned = set(self.db.get_badges(interaction.guild_id, target.id))
        lines = [
            f"{emoji} **{name}** — niveau {badge_level}"
            for badge_level, (badge_id, emoji, name) in BADGES.items()
            if badge_id in owned
        ]
        embed = discord.Embed(
            title=f"🏅 Badges de {target.display_name}",
            description="\n".join(lines) if lines else "Aucun badge pour le moment.",
            color=EMBED_COLOR,
        )
        next_badges = [
            f"{emoji} {name} (niveau {badge_level})"
            for badge_level, (_badge_id, emoji, name) in BADGES.items()
            if badge_level > level
        ]
        if next_badges:
            embed.add_field(name="Prochains badges", value="\n".join(next_badges[:4]), inline=False)
        embed.set_thumbnail(url=target.display_avatar.url)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="niveau_role", description="Associer un rôle à un niveau")
    @app_commands.guild_only()
    @app_commands.describe(niveau="Niveau à récompenser", role="Rôle à attribuer (vide pour retirer)")
    @app_commands.checks.has_permissions(manage_roles=True)
    async def niveau_role(
        self,
        interaction: discord.Interaction,
        niveau: app_commands.Range[int, 1, 100],
        role: discord.Role | None = None,
    ) -> None:
        guild = interaction.guild
        bot_member = guild.me
        if role is None:
            self.db.set_config(guild.id, f"level_role_{niveau}", "")
            self.db.delete_config(guild.id, f"level_role_rarity_{niveau}")
            await interaction.response.send_message(
                f"✅ Récompense de rôle supprimée pour le niveau {niveau}.", ephemeral=True
            )
            return
        if role.is_default() or role.managed:
            await interaction.response.send_message(
                "❌ Ce rôle ne peut pas être attribué comme récompense.", ephemeral=True
            )
            return
        if role >= interaction.user.top_role and guild.owner_id != interaction.user.id:
            await interaction.response.send_message(
                "❌ Vous ne pouvez configurer qu'un rôle inférieur à votre rôle le plus élevé.",
                ephemeral=True,
            )
            return
        if (
            bot_member is None
            or not bot_member.guild_permissions.manage_roles
            or role >= bot_member.top_role
        ):
            await interaction.response.send_message(
                "❌ Le bot doit avoir « Gérer les rôles » et un rôle supérieur au rôle choisi.",
                ephemeral=True,
            )
            return
        self.db.set_config(guild.id, f"level_role_{niveau}", str(role.id))
        self.db.delete_config(guild.id, f"level_role_rarity_{niveau}")
        await interaction.response.send_message(
            f"✅ {role.mention} sera attribué au niveau {niveau}.", ephemeral=True

        )
    # ── /leaderboard ──────────────────────────────────────────────────────
    async def _send_leaderboard(self, interaction: discord.Interaction) -> None:
        if self.db.get_config(interaction.guild_id, "xp_enabled", "true") != "true":
            await interaction.response.send_message("ℹ️ Le système d'XP est désactivé sur ce serveur.", ephemeral=True)
            return
        rows = self.db.leaderboard(interaction.guild_id, 10)
        if not rows:
            await interaction.response.send_message("ℹ️ Aucun membre enregistré pour le moment.", ephemeral=True)
            return
        embed = discord.Embed(title="🏆 Classement du serveur", color=EMBED_COLOR)
        medals = ["🥇", "🥈", "🥉"]
        for i, row in enumerate(rows):
            member = interaction.guild.get_member(row["user_id"])
            name = member.display_name if member else f"Utilisateur {row['user_id']}"
            prefix = medals[i] if i < 3 else f"**{i + 1}.**"
            embed.add_field(
                name=f"{prefix} {name}", value=f"Niveau {row['level']} — {row['xp']} XP", inline=False
            )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="leaderboard", description="Classement des membres par XP")
    async def leaderboard(self, interaction: discord.Interaction) -> None:
        await self._send_leaderboard(interaction)






async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Fun(bot))
