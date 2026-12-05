"""Le procès communautaire : un mini-litige drôle jugé par le serveur.

Cocomu invente un litige absurde (ou s'appuie sur un accusé désigné), le
publie avec deux réactions : ⚖️ (coupable) et 😇 (innocent). Après 24 h de
délibération, Cocomu rend un verdict sarcastique qui tient compte des votes,
et l'affaire rejoint la « jurisprudence » du serveur, consultable à tout moment.

Commandes :
    /proces lancer:        ouvrir un procès (accusé et thème facultatifs)
    /proces jurisprudence: relire les verdicts passés
"""
from __future__ import annotations

import datetime
import io
import logging
import os
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from cogs.ai_helpers import AllBackendsFailed, cocomu_generate
from config import EMBED_COLOR, EMBED_COLOR_ERROR, EMBED_COLOR_SUCCESS

logger = logging.getLogger("bot.proces")

TRIAL_DURATION_HOURS = 24
GUILTY_EMOJI = "⚖️"
INNOCENT_EMOJI = "😇"
# Les réactions peuvent revenir avec ou sans sélecteur de variation (⚖ vs ⚖️)
GUILTY_VOTE_KEY = "⚖"
INNOCENT_VOTE_KEY = "😇"
MAX_JURISPRUDENCE = 15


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


def _circular_avatar(avatar_bytes: bytes | None, name: str, diameter: int) -> Image.Image:
    """Avatar découpé en cercle, avec silhouette de secours si absent."""
    if avatar_bytes:
        try:
            avatar = Image.open(io.BytesIO(avatar_bytes)).convert("RGBA")
            avatar = avatar.resize((diameter, diameter), Image.LANCZOS)
        except OSError:
            avatar = None
    else:
        avatar = None
    if avatar is None:
        palette = [(120, 170, 255), (104, 211, 166), (255, 196, 87), (178, 132, 255)]
        color = palette[sum(ord(c) for c in name or "?") % len(palette)]
        avatar = Image.new("RGBA", (diameter, diameter), color + (255,))
        draw = ImageDraw.Draw(avatar)
        initial = (name.strip()[:1] or "?").upper()
        font = _load_font(int(diameter * 0.48), bold=True)
        bbox = font.getbbox(initial)
        draw.text(
            ((diameter - (bbox[2] - bbox[0])) / 2 - bbox[0], (diameter - (bbox[3] - bbox[1])) / 2 - bbox[1]),
            initial,
            font=font,
            fill=(255, 255, 255, 255),
        )

    mask = Image.new("L", (diameter * 4, diameter * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, diameter * 4 - 1, diameter * 4 - 1), fill=255)
    mask = mask.resize((diameter, diameter), Image.LANCZOS)

    result = Image.new("RGBA", (diameter, diameter), (0, 0, 0, 0))
    result.paste(avatar, (0, 0), mask)
    return result


def _draw_scales(draw: ImageDraw.ImageDraw, cx: int, top_y: int, scale: float = 1.0) -> None:
    """Balance de justice stylisée, dessinée à la main (aucune IA)."""
    gold = (218, 178, 92, 255)
    gold_dark = (160, 124, 56, 255)
    beam_half = int(120 * scale)
    post_top = top_y + int(10 * scale)
    post_bottom = top_y + int(96 * scale)
    # Poste, base et fléau
    draw.line((cx, post_top, cx, post_bottom), fill=gold, width=max(3, int(7 * scale)))
    draw.polygon(
        ((cx - int(38 * scale), post_bottom + int(14 * scale)), (cx + int(38 * scale), post_bottom + int(14 * scale)), (cx, post_bottom - int(4 * scale))),
        fill=gold_dark,
    )
    draw.line((cx - beam_half, post_top + int(8 * scale), cx + beam_half, post_top + int(8 * scale)), fill=gold, width=max(3, int(6 * scale)))
    draw.ellipse((cx - int(7 * scale), post_top, cx + int(7 * scale), post_top + int(14 * scale)), fill=gold)
    # Plateaux suspendus
    pan_half = int(38 * scale)
    pan_drop = int(52 * scale)
    for side in (-1, 1):
        px = cx + side * beam_half
        py = post_top + int(8 * scale)
        for offset in (-pan_half, 0, pan_half):
            draw.line((px, py, px + offset, py + pan_drop), fill=gold_dark, width=max(2, int(2 * scale)))
        draw.chord(
            (px - pan_half, py + pan_drop - int(10 * scale), px + pan_half, py + pan_drop + int(14 * scale)),
            start=0, end=180, fill=gold,
        )


def build_courtroom_card(avatar_bytes: bytes | None, accused_name: str) -> io.BytesIO:
    """Composé l'avatar de l'accusé dans un décor de tribunal, 100 % Pillow."""
    width, height = 900, 520
    card = _vertical_gradient(width, height, (64, 44, 26), (24, 16, 10)).convert("RGBA")
    draw = ImageDraw.Draw(card)

    # Murs : lambris verticaux en bois
    for x in range(0, width, 60):
        draw.line((x, 0, x, height), fill=(0, 0, 0, 28), width=2)
    # Sol du tribunal, plus sombre
    draw.rectangle((0, 400, width, height), fill=(18, 12, 8, 255))
    draw.line((0, 400, width, 400), fill=(70, 48, 28, 255), width=3)

    # Éclat de projecteur derrière l'accusé
    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    gdraw.ellipse((190, 60, 710, 520), fill=(255, 214, 140, 70))
    glow = glow.filter(ImageFilter.GaussianBlur(70))
    card = Image.alpha_composite(card, glow)
    draw = ImageDraw.Draw(card)

    # Banc du juge en fond
    wood, wood_dark, wood_light = (94, 62, 36, 255), (58, 38, 22, 255), (120, 82, 48, 255)
    draw.rounded_rectangle((40, 150, 860, 320), radius=18, fill=wood)
    draw.rectangle((25, 128, 875, 162), fill=wood_light)
    draw.rectangle((25, 152, 875, 158), fill=wood_dark)
    for x in range(80, 860, 110):
        draw.line((x, 175, x, 305), fill=wood_dark, width=3)

    # Balance de justice sur le mur, au-dessus du banc
    _draw_scales(draw, 450, 30, scale=1.0)

    # Marteau du juge sur le banc (à droite)
    draw.rectangle((690, 240, 760, 258), fill=wood_dark)  # bloc à frapper
    draw.rounded_rectangle((706, 196, 746, 226), radius=8, fill=(126, 86, 48, 255))
    draw.line((726, 214, 764, 246), fill=(150, 108, 62, 255), width=10)

    # Livre de loi ouvert sur le banc (à gauche)
    draw.polygon(((150, 236), (258, 224), (258, 258), (150, 268)), fill=(226, 218, 200, 255))
    draw.polygon(((258, 224), (366, 236), (366, 268), (258, 258)), fill=(240, 233, 216, 255))
    draw.line((258, 224, 258, 258), fill=(150, 130, 100, 255), width=3)
    for i in range(3):
        y1, y2 = 234 + i * 8, 230 + i * 8
        draw.line((166, y1 + 4, 246, y2), fill=(180, 170, 150, 255), width=2)
        draw.line((272, 234 + i * 8, 352, y1 + 4), fill=(180, 170, 150, 255), width=2)

    # Banc de l'accusé (dock) au premier plan
    draw.rounded_rectangle((330, 356, 570, 480), radius=12, fill=wood)
    draw.rectangle((318, 344, 582, 368), fill=wood_light)
    for x in range(352, 570, 44):
        draw.line((x, 380, x, 470), fill=wood_dark, width=3)

    # Avatar de l'accusé, cerclé d'or
    diameter = 200
    avatar = _circular_avatar(avatar_bytes, accused_name, diameter)
    ax, ay = (width - diameter) // 2, 150
    draw.ellipse((ax - 9, ay - 9, ax + diameter + 8, ay + diameter + 8), outline=(218, 178, 92, 255), width=7)
    card.alpha_composite(avatar, (ax, ay))
    draw = ImageDraw.Draw(card)

    # Plaque d'identité en laiton
    plate = (310, 486, 590, 518)
    draw.rounded_rectangle(plate, radius=8, fill=(190, 152, 74, 255))
    draw.rounded_rectangle(plate, radius=8, outline=(120, 92, 40, 255), width=3)
    font = _load_font(24, bold=True)
    name = accused_name if len(accused_name) <= 20 else accused_name[:19] + "…"
    label = f"ACCUSÉ : {name}" if name else "ACCUSÉ"
    bbox = font.getbbox(label)
    draw.text(((width - (bbox[2] - bbox[0])) / 2 - bbox[0], 492), label, font=font, fill=(48, 32, 12, 255))

    buffer = io.BytesIO()
    card.convert("RGB").save(buffer, format="PNG")
    buffer.seek(0)
    return buffer


class JurisprudenceView(discord.ui.View):
    """Liste paginée des verdicts passés (navigation partagée)."""

    PAGE_SIZE = 3

    def __init__(self, rows: list) -> None:
        super().__init__(timeout=180)
        self.rows = list(rows)
        self.page = 0
        self.pages = max(1, (len(self.rows) + self.PAGE_SIZE - 1) // self.PAGE_SIZE)
        self._render()

    def _render(self) -> None:
        self.clear_items()
        if self.pages > 1:
            previous = discord.ui.Button(emoji="◀️", style=discord.ButtonStyle.secondary)
            previous.callback = self._previous
            next_button = discord.ui.Button(emoji="▶️", style=discord.ButtonStyle.secondary)
            next_button.callback = self._next
            self.add_item(previous)
            self.add_item(next_button)

    def _embed(self) -> discord.Embed:
        start = self.page * self.PAGE_SIZE
        chunk = self.rows[start : start + self.PAGE_SIZE]
        embed = discord.Embed(
            title="⚖️ Jurisprudence du serveur",
            description="Les procès tranchés, pour l'éternité (ou presque).",
            color=EMBED_COLOR,
        )
        for row in chunk:
            guilty = bool(row["guilty"])
            decided = datetime.datetime.fromtimestamp(float(row["decided_at"]))
            embed.add_field(
                name=(
                    f"Affaire #{row['id']} — "
                    f"{'Coupable 🔨' if guilty else 'Innocent 🕊️'} "
                    f"({decided.strftime('%d/%m/%Y')})"
                ),
                value=(
                    f"**Les faits :** {str(row['case_text'])[:300]}\n"
                    f"**Verdict :** {str(row['verdict'])[:400]}"
                ),
                inline=False,
            )
        if self.pages > 1:
            embed.set_footer(text=f"Page {self.page + 1} / {self.pages}")
        return embed

    async def _previous(self, interaction: discord.Interaction) -> None:
        self.page = (self.page - 1) % self.pages
        self._render()
        await interaction.response.edit_message(embed=self._embed(), view=self)

    async def _next(self, interaction: discord.Interaction) -> None:
        self.page = (self.page + 1) % self.pages
        self._render()
        await interaction.response.edit_message(embed=self._embed(), view=self)


class ProcesCog(commands.Cog):
    """Procès absurdes jugés par réactions, verdicts archivés."""

    proces = app_commands.Group(name="proces", description="Le procès communautaire")

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.db = bot.db

    async def cog_load(self) -> None:
        self._court.start()

    async def cog_unload(self) -> None:
        self._court.cancel()

    # ── Délibération automatique ─────────────────────────────────────────
    @tasks.loop(minutes=10)
    async def _court(self) -> None:
        for guild in list(self.bot.guilds):
            try:
                for trial in self.db.get_open_trials(guild.id):
                    if time.time() - float(trial["created_at"]) < TRIAL_DURATION_HOURS * 3600:
                        continue
                    await self._judge(guild, trial)
            except Exception:
                logger.exception("Échec du cycle du tribunal sur %s", guild.id)

    @_court.before_loop
    async def _before_court(self) -> None:
        await self.bot.wait_until_ready()

    async def _count_votes(self, message: discord.Message) -> tuple[int, int]:
        guilty = innocent = 0
        for reaction in message.reactions:
            emoji = str(reaction.emoji).rstrip("\ufe0f")
            if emoji == GUILTY_VOTE_KEY:
                guilty = max(0, reaction.count - 1)  # sans le bot lui-même
            elif emoji == INNOCENT_VOTE_KEY:
                innocent = max(0, reaction.count - 1)
        return guilty, innocent

    async def _annul(self, trial_id: int, reason: str) -> None:
        """Clôture un procès sans verdict pour ne pas bloquer les prochains."""
        self.db.judge_trial(trial_id, f"Audience annulée : {reason}", False)
        logger.info("Procès #%s annulé (%s)", trial_id, reason)

    async def _judge(self, guild: discord.Guild, trial) -> None:
        channel = guild.get_channel_or_thread(int(trial["channel_id"]))
        if not isinstance(channel, (discord.TextChannel, discord.Thread)):
            await self._annul(int(trial["id"]), "le tribunal a disparu.")
            return
        guilty = innocent = 0
        message = None
        if trial["message_id"]:
            try:
                message = await channel.fetch_message(int(trial["message_id"]))
                guilty, innocent = await self._count_votes(message)
            except discord.NotFound:
                await self._annul(int(trial["id"]), "le dossier (message de vote) a été supprimé.")
                return
            except discord.HTTPException:
                pass  # message injoignable : on juge avec les votes comptés à 0
        if guilty == innocent:
            outcome = "non coupable (faute de preuves, ou de jury réveillé)"
            is_guilty = False
        else:
            outcome = "coupable" if guilty > innocent else "non coupable"
            is_guilty = guilty > innocent
        prompt = (
            "Tu es le juge d'un procès absurde et drôle sur ce serveur Discord. "
            "Rends ton verdict en 2 à 4 phrases sarcastiques mais bienveillantes. "
            "Le vote du jury est terminé. Réponds uniquement avec le texte du "
            "verdict (sans titre ni mise en forme spéciale).\n\n"
            f"Les faits : {trial['case_text']}\n"
            f"Accusé : {trial['accused'] or 'un membre anonyme'}\n"
            f"Votes du jury : {guilty} pour un verdict coupable ⚖️, "
            f"{innocent} pour un verdict d'innocence 😇\n"
            f"Verdict à rendre : {outcome}.\n"
            "Termine par une petite « peine » ou « récompense » drôle et "
            "totalement symbolique (ex. : « condamné à dire bonjour à 3 nouveaux "
            "membres », « droit de se vanter pendant 24 h »)."
        )
        try:
            verdict = await cocomu_generate(self.bot, guild, prompt, max_tokens=350)
        except (AllBackendsFailed, Exception):
            logger.exception("Procès : verdict IA impossible sur %s", guild.id)
            verdict = (
                f"Le tribunal s'est prononcé : {outcome}. "
                f"({guilty} voix ⚖️ contre {innocent} voix 😇.)"
            )
        if not self.db.judge_trial(int(trial["id"]), verdict, is_guilty):
            return  # déjà jugé
        emoji = "🔨" if is_guilty else "🕊️"
        embed = discord.Embed(
            title=f"{emoji} Verdict rendu — affaire #{trial['id']}",
            description=verdict[:2000],
            color=EMBED_COLOR_SUCCESS if not is_guilty else EMBED_COLOR,
        )
        embed.add_field(
            name="Délibération du jury",
            value=f"⚖️ Coupable : **{guilty}** • 😇 Innocent : **{innocent}**",
            inline=False,
        )
        embed.set_footer(text="Archivé dans la jurisprudence • /proces jurisprudence")
        try:
            if message is not None:
                await message.reply(embed=embed, mention_author=False)
            else:
                await channel.send(embed=embed)
        except discord.HTTPException:
            logger.warning("Procès #%s : publication du verdict impossible", trial["id"])
        logger.info("Procès #%s jugé sur %s (%s)", trial["id"], guild.id, outcome)

    # ── Commandes ────────────────────────────────────────────────────────
    @proces.command(name="lancer", description="Ouvrir un procès communautaire")
    @app_commands.guild_only()
    @app_commands.describe(
        accuse_membre="Le membre à juger (facultatif)",
        accuse_texte="Ou un accusé libre : membre, objet... (facultatif)",
        theme="Thème du litige, si tu veux orienter l'accusation (facultatif)",
    )
    async def lancer(
        self,
        interaction: discord.Interaction,
        accuse_membre: discord.Member | None = None,
        accuse_texte: str | None = None,
        theme: str | None = None,
    ) -> None:
        await interaction.response.defer()
        if accuse_membre is not None:
            accused = accuse_membre.display_name
        else:
            accused = (accuse_texte or "").strip()[:100]
        theme_text = (theme or "").strip()[:200]

        # Photo de l'accusé pour l'affiche du tribunal (aucun appel IA)
        avatar_bytes: bytes | None = None
        if accuse_membre is not None:
            try:
                avatar_bytes = await accuse_membre.display_avatar.with_size(256).replace(format="png").read()
            except discord.HTTPException:
                logger.warning("Procès : avatar de %s injoignable", accuse_membre.id)

        prompt = (
            "Invente un mini-litige absurde et drôle à juger par la communauté de "
            "ce serveur Discord. C'est une accusation totalement symbolique et "
            "bienveillante : rien de méchant, rien de réel. Style : « X est "
            "accusé d'avoir... ». Maximum 300 caractères. "
            "Réponds uniquement avec le texte de l'accusation, sans titre.\n"
            + (f"Accusé imposé : {accused}\n" if accused else "")
            + (f"Thème imposé : {theme_text}\n" if theme_text else "")
        )
        try:
            case_text = await cocomu_generate(self.bot, interaction.guild, prompt, max_tokens=200)
        except (AllBackendsFailed, Exception):
            logger.exception("Procès : génération de l'affaire impossible")
            case_text = ""
        if not case_text:
            await interaction.followup.send(
                embed=discord.Embed(
                    description="⚖️ Le tribunal est en grève, réessaie plus tard.",
                    color=EMBED_COLOR_ERROR,
                )
            )
            return
        case_text = case_text[:1000]
        trial_id = self.db.create_trial(
            interaction.guild_id,
            interaction.channel_id or 0,
            case_text,
            accused,
            interaction.user.id,
        )
        embed = discord.Embed(
            title=f"⚖️ Le procès communautaire #{trial_id} est ouvert !",
            description=case_text,
            color=EMBED_COLOR,
        )
        if accused:
            embed.add_field(name="Accusé", value=accused, inline=False)
        embed.add_field(
            name="Jouez les jurés",
            value=(
                f"{GUILTY_EMOJI} → coupable\n"
                f"{INNOCENT_EMOJI} → innocent\n"
                f"Délibération : **{TRIAL_DURATION_HOURS} h**, puis Cocomu rend son verdict."
            ),
            inline=False,
        )
        embed.set_footer(text="Verdict archivé dans la jurisprudence du serveur 📚")
        # Affiche du tribunal : avatar de l'accusé composé dans le décor (Pillow)
        trial_file: discord.File | None = None
        try:
            trial_file = discord.File(
                build_courtroom_card(avatar_bytes, accused),
                filename="tribunal.png",
            )
            embed.set_image(url="attachment://tribunal.png")
        except Exception:
            logger.exception("Procès #%s : affiche du tribunal impossible", trial_id)
        try:
            if trial_file is not None:
                message = await interaction.channel.send(embed=embed, file=trial_file)
            else:
                message = await interaction.channel.send(embed=embed)
        except discord.HTTPException:
            await self._annul(trial_id, "l'annonce n'a pas pu être publiée.")
            await interaction.followup.send(
                embed=discord.Embed(
                    description="⚖️ Le greffier n'a pas pu publier l'audience dans "
                    "ce salon. Vérifie mes permissions et réessaie.",
                    color=EMBED_COLOR_ERROR,
                )
            )
            return
        self.db.set_trial_message(trial_id, message.id)
        try:
            await message.add_reaction(GUILTY_EMOJI)
            await message.add_reaction(INNOCENT_EMOJI)
        except discord.HTTPException:
            pass
        await interaction.followup.send(
            "🔨 Audience ouverte ! Votez avec les réactions ci-dessus."
        )

    @proces.command(name="jurisprudence", description="Relire les verdicts passés")
    @app_commands.guild_only()
    async def jurisprudence(self, interaction: discord.Interaction) -> None:
        rows = self.db.get_past_trials(interaction.guild_id, limit=MAX_JURISPRUDENCE)
        if not rows:
            await interaction.response.send_message(
                "📚 Aucune jurisprudence : pas encore de procès jugé ici. "
                "Lance le premier avec `/proces lancer` !",
                ephemeral=True,
            )
            return
        view = JurisprudenceView(rows)
        await interaction.response.send_message(
            embed=view._embed(), view=view if view.pages > 1 else None
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ProcesCog(bot))
