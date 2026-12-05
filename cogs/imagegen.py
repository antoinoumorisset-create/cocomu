"""Commande /image : génère une image, une fois par personne et par jour (UTC)."""
from __future__ import annotations

import datetime
import io
import logging

import discord
from discord import app_commands
from discord.ext import commands

from cogs.image_backend import ImageGenerationError, generate_image
from config import GEMINI_API_KEY, IMAGE_BACKEND, IMAGE_DAILY_LIMIT, IMAGE_GEMINI_MODEL

logger = logging.getLogger("bot.imagegen")


def _today() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")


class ImageGen(commands.Cog):
    """Génération d'images avec quota journalier par utilisateur."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(name="image", description="Génère une image (1 par personne et par jour)")
    @app_commands.describe(prompt="Description de l'image à générer")
    async def image(self, interaction: discord.Interaction, prompt: str | None = None) -> None:
        db = self.bot.db
        user_id = interaction.user.id
        day = _today()

        if prompt is None:
            used = db.get_image_usage(user_id, day)
            await interaction.response.send_message(
                f"🎨 Tu as utilisé **{used}/{IMAGE_DAILY_LIMIT}** image(s) aujourd'hui (UTC). "
                "Réinitialisation à minuit UTC.",
                ephemeral=True,
            )
            return

        prompt = prompt.strip()
        if not prompt:
            await interaction.response.send_message("❌ Décris l'image à générer.", ephemeral=True)
            return
        if len(prompt) > 1500:
            await interaction.response.send_message(
                "❌ Prompt trop long (1500 caractères max).", ephemeral=True
            )
            return

        used = db.get_image_usage(user_id, day)
        if used >= IMAGE_DAILY_LIMIT:
            await interaction.response.send_message(
                f"⏳ Tu as déjà généré ton image du jour ({used}/{IMAGE_DAILY_LIMIT}). "
                "Reviens après minuit UTC.",
                ephemeral=True,
            )
            return

        # Réservation atomique : évite deux générations simultanées pour le même user.
        if not db.reserve_image_quota(user_id, day, IMAGE_DAILY_LIMIT):
            await interaction.response.send_message(
                "⏳ Tu as déjà généré ton image du jour. Reviens après minuit UTC.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(thinking=True)
        logger.info("Génération d'image demandée par %s : %s", user_id, prompt[:80])
        try:
            generated = await generate_image(
                prompt,
                gemini_api_key=GEMINI_API_KEY,
                gemini_model=IMAGE_GEMINI_MODEL,
                prefer_gemini=IMAGE_BACKEND in {"auto", "gemini"},
            )
            if len(generated.data) > 8 * 1024 * 1024:
                raise ImageGenerationError("image trop volumineuse pour Discord (8 Mo max)")

            embed = discord.Embed(
                title="🎨 Image générée",
                description=f"**Prompt :** {prompt[:1000]}",
                color=0x5865F2,
            )
            author = getattr(interaction.user, "display_name", None) or interaction.user.name
            embed.set_footer(
                text=f"{author} · {generated.backend} · 1/{IMAGE_DAILY_LIMIT} aujourd'hui"
            )
            embed.set_image(url=f"attachment://{generated.filename}")
            file = discord.File(io.BytesIO(generated.data), filename=generated.filename)
            await interaction.followup.send(embed=embed, file=file)
            logger.info("Image envoyée à %s via %s", user_id, generated.backend)
        except Exception as exc:
            # Generation OU envoi : dans tous les cas la place est rendue.
            db.refund_image_quota(user_id, day)
            logger.warning("Échec /image pour %s : %s", user_id, exc)
            await interaction.followup.send(
                f"❌ Impossible de générer l'image : {exc}", ephemeral=True
            )


    @app_commands.command(
        name="image-reset",
        description="Réinitialiser le quota image d'un membre (administrateur)",
    )
    @app_commands.describe(membre="Membre concerné (toi-même par défaut)")
    @app_commands.checks.has_permissions(administrator=True)
    async def image_reset(
        self, interaction: discord.Interaction, membre: discord.User | None = None
    ) -> None:
        target = membre or interaction.user
        removed = self.bot.db.reset_image_usage(target.id)
        await interaction.response.send_message(
            f"✅ Quota image réinitialisé pour {target.mention} ({removed} entrée(s) effacée(s)).",
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ImageGen(bot))
