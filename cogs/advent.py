"""Cog Avent : faux calendrier de l'Avent de Noël avec récompenses d'XP et niveaux."""
from __future__ import annotations

import random
from datetime import datetime

import discord
from discord import app_commands
from discord.ext import commands

from cogs.progression import grant_xp
from config import EMBED_COLOR_SUCCESS

CHRISTMAS_COLOR = 0xE74C3C

ADVENT_REWARDS: list[tuple[str, int, int]] = [
    ("🍪 Cookies chauds du Père Noël", 80, 140),
    ("🧦 Chaussette de Noël remplie d'XP", 100, 180),
    ("⛄ Bonhomme de neige magique", 90, 160),
    ("🦌 Carotte dorée pour Rodolphe", 110, 190),
    ("🎄 Guirlande lumineuse enchantée", 120, 200),
    ("🔔 Clochette du traîneau", 130, 220),
    ("☕ Chocolat chaud aux guimauves", 75, 150),
    ("🎁 Paquet mystère scintillant", 150, 250),
    ("❄️ Flocon de neige éternel", 100, 175),
    ("🧸 Peluche de lutin farceur", 110, 210),
]

SPECIAL_DAYS: dict[int, tuple[str, int]] = {
    6: ("🎅 Botte de Saint-Nicolas", 350),
    12: ("🌟 Étoile de mi-parcours", 450),
    18: ("🛷 Turbo du traîneau", 600),
    24: ("🎄✨ GRAND CADEAU DU RÉVEILLON", 1000),
}


def pick_advent_reward(day: int) -> tuple[str, int]:
    """Retourne (libellé, xp) pour un jour donné (1..24)."""
    if day in SPECIAL_DAYS:
        return SPECIAL_DAYS[day]
    label, min_xp, max_xp = random.choice(ADVENT_REWARDS)
    return label, random.randint(min_xp, max_xp)


def format_calendar_grid(opened_days: list[int]) -> str:
    """Construit une grille lisible des 24 cases."""
    opened = set(opened_days)
    lines: list[str] = []
    for row in range(4):
        cells = []
        for col in range(1, 7):
            d = row * 6 + col
            mark = "✅" if d in opened else "🎁"
            cells.append(f"`{d:02d}`{mark}")
        lines.append("  ".join(cells))
    return "\n".join(lines)


class AdventView(discord.ui.View):
    """Boutons interactifs pour naviguer dans le calendrier de l'Avent."""

    def __init__(self, cog: AdventCog, user_id: int) -> None:
        super().__init__(timeout=120)
        self.cog = cog
        self.user_id = user_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                "Ce calendrier appartient à quelqu'un d'autre ! Utilise `/avent` pour ouvrir le tien 🎄",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="🎁 Ouvrir la prochaine case", style=discord.ButtonStyle.success)
    async def open_next(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog._handle_open(interaction, day=None)


class AdventCog(commands.Cog):
    """Faux calendrier de l'Avent de Noël."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(
        name="avent",
        description="Ouvre une case du calendrier de l'Avent de Noël et gagne de l'XP / des niveaux !",
    )
    @app_commands.describe(jour="Numéro de la case à ouvrir (1 à 24). Laisse vide pour la prochaine case.")
    @app_commands.guild_only()
    async def avent(
        self,
        interaction: discord.Interaction,
        jour: app_commands.Range[int, 1, 24] | None = None,
    ) -> None:
        await self._handle_open(interaction, day=jour)

    async def _handle_open(self, interaction: discord.Interaction, day: int | None) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "Cette commande doit être utilisée sur un serveur.", ephemeral=True
            )
            return

        now = datetime.now()
        year = now.year
        opened_days = self.bot.db.get_advent_days(interaction.guild.id, interaction.user.id, year)

        if day is None:
            if now.month == 12 and 1 <= now.day <= 24 and now.day not in opened_days:
                day = now.day
            else:
                remaining = [d for d in range(1, 25) if d not in opened_days]
                if not remaining:
                    embed = discord.Embed(
                        title="🎄 Calendrier de l'Avent terminé !",
                        description=(
                            "Tu as déjà ouvert toutes les **24 cases** cette année ! Joyeux Noël ! 🎅✨\n\n"
                            + format_calendar_grid(opened_days)
                        ),
                        color=EMBED_COLOR_SUCCESS,
                    )
                    await interaction.response.send_message(embed=embed)
                    return
                day = remaining[0]

        reward_label, xp_amount = pick_advent_reward(day)
        newly_opened = self.bot.db.open_advent_day(
            interaction.guild.id,
            interaction.user.id,
            year,
            day,
            f"{reward_label} (+{xp_amount} XP)",
        )

        if not newly_opened:
            embed = discord.Embed(
                title=f"🎄 Case #{day} déjà ouverte !",
                description=(
                    f"Tu as déjà ouvert la case **#{day}**.\n"
                    f"Progression : **{len(opened_days)}/24** cases ouvertes.\n\n"
                    + format_calendar_grid(opened_days)
                ),
                color=CHRISTMAS_COLOR,
            )
            await interaction.response.send_message(embed=embed, view=AdventView(self, interaction.user.id))
            return

        old_level = self.bot.db.get_level(interaction.guild.id, interaction.user.id)
        new_level, new_badges, role_errors = await grant_xp(
            self.bot, interaction.guild, interaction.user, xp_amount
        )
        opened_days = self.bot.db.get_advent_days(interaction.guild.id, interaction.user.id, year)

        lines = [
            f"**Récompense :** {reward_label}",
            f"**Gain :** `+{xp_amount} XP`",
            f"**Niveau actuel :** `{new_level}`",
        ]
        if new_level > old_level:
            lines.append(f"🎉 **NIVEAU SUPÉRIEUR !** Tu passes niveau **{new_level}** !")
        if new_badges:
            lines.append(f"🏅 **Nouveau(x) badge(s) :** {', '.join(new_badges)}")
        if role_errors:
            lines.append(f"⚠️ Rôle(s) non attribué(s) : {', '.join(role_errors)}")

        lines.append("")
        lines.append(f"📅 **Calendrier ({len(opened_days)}/24)**")
        lines.append(format_calendar_grid(opened_days))

        embed = discord.Embed(
            title=f"🎄 Calendrier de l'Avent — Case #{day}",
            description="\n".join(lines),
            color=CHRISTMAS_COLOR,
        )
        embed.set_footer(text=f"Joyeux Noël {interaction.user.display_name} ! 🎅")
        await interaction.response.send_message(embed=embed, view=AdventView(self, interaction.user.id))


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AdventCog(bot))
