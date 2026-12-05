"""Les capsules temporelles : sceller un message que le bot ouvrira plus tard.

Un membre scelle un message pour 1 jour à 1 an. À l'échéance, Cocomu publie
la capsule dans le salon d'origine avec la date d'envoi et le temps écoulé.

Commandes :
    /capsule sceller:  sceller un message pour une durée choisie
    /capsule liste:    voir vos capsules en attente
"""
from __future__ import annotations

import datetime
import logging
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from config import EMBED_COLOR, EMBED_COLOR_SUCCESS

logger = logging.getLogger("bot.capsules")

MAX_PENDING = 3
MAX_CONTENT = 1500


class CapsuleCog(commands.Cog):
    """Messages scellés jusqu'à une date future."""

    capsule = app_commands.Group(name="capsule", description="Capsules temporelles")

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.db = bot.db

    async def cog_load(self) -> None:
        self._opener.start()

    async def cog_unload(self) -> None:
        self._opener.cancel()

    @tasks.loop(minutes=5)
    async def _opener(self) -> None:
        """Ouvre les capsules arrivées à échéance."""
        try:
            due = self.db.get_due_capsules()
        except Exception:
            logger.exception("Lecture des capsules dues impossible")
            return
        for row in due:
            capsule_id = int(row["id"])
            try:
                guild = self.bot.get_guild(int(row["guild_id"]))
                if guild is None:
                    continue
                channel = guild.get_channel_or_thread(int(row["channel_id"]))
                if not isinstance(channel, (discord.TextChannel, discord.Thread)):
                    self.db.mark_capsule_opened(capsule_id)
                    continue
                if not self.db.mark_capsule_opened(capsule_id):
                    continue  # déjà ouverte par un autre cycle
                await self._open(guild, channel, row)
            except Exception:
                logger.exception("Échec d'ouverture de la capsule #%s", capsule_id)

    @_opener.before_loop
    async def _before_opener(self) -> None:
        await self.bot.wait_until_ready()

    async def _open(self, guild: discord.Guild, channel, row) -> None:
        sent_at = datetime.datetime.fromtimestamp(float(row["created_at"]))
        elapsed = float(row["open_at"]) - float(row["created_at"])
        days = max(1, round(elapsed / 86400))
        try:
            author = await self.bot.fetch_user(int(row["user_id"]))
            author_name = author.display_name
        except discord.HTTPException:
            author_name = "un voyageur temporel"
        embed = discord.Embed(
            title="📬 Capsule temporelle ouverte !",
            description=str(row["content"])[:2000],
            color=EMBED_COLOR_SUCCESS,
        )
        embed.add_field(
            name="Expédiée par",
            value=f"{author_name} le {sent_at.strftime('%d/%m/%Y à %H:%M')} "
                  f"(il y a {days} jour(s))",
            inline=False,
        )
        embed.set_footer(text="Scellée avec /capsule sceller ⏳")
        await channel.send(
            content="⏰ Une capsule temporelle vient de s'ouvrir !",
            embed=embed,
            allowed_mentions=discord.AllowedMentions.none(),
        )
        logger.info("Capsule #%s ouverte sur %s", row["id"], guild.id)

    # ── Commandes ────────────────────────────────────────────────────────
    @capsule.command(name="sceller", description="Sceller un message jusqu'à une date future")
    @app_commands.guild_only()
    @app_commands.describe(
        message="Ce que tu veux dire à ton toi du futur (ou au serveur)",
        duree="Quand ouvrir la capsule",
    )
    @app_commands.choices(duree=[
        app_commands.Choice(name="1 jour", value=1),
        app_commands.Choice(name="3 jours", value=3),
        app_commands.Choice(name="1 semaine", value=7),
        app_commands.Choice(name="1 mois", value=30),
        app_commands.Choice(name="3 mois", value=90),
        app_commands.Choice(name="1 an", value=365),
    ])
    async def sceller(
        self,
        interaction: discord.Interaction,
        message: str,
        duree: app_commands.Choice[int],
    ) -> None:
        message = message.strip()
        if not message:
            await interaction.response.send_message(
                "❌ Il faut écrire quelque chose à sceller !", ephemeral=True
            )
            return
        if len(message) > MAX_CONTENT:
            await interaction.response.send_message(
                f"❌ Trop long : {len(message)} caractères (max {MAX_CONTENT}).",
                ephemeral=True,
            )
            return
        pending = self.db.count_pending_capsules(interaction.guild_id, interaction.user.id)
        if pending >= MAX_PENDING:
            await interaction.response.send_message(
                f"📦 Tu as déjà {MAX_PENDING} capsules en attente. Attends une ouverture !",
                ephemeral=True,
            )
            return
        open_at = time.time() + duree.value * 86400
        capsule_id = self.db.add_time_capsule(
            interaction.guild_id,
            interaction.channel_id or 0,
            interaction.user.id,
            message,
            open_at,
        )
        open_date = datetime.datetime.fromtimestamp(open_at)
        await interaction.response.send_message(
            embed=discord.Embed(
                title="⏳ Capsule scellée !",
                description=(
                    f"Ta capsule **#{capsule_id}** s'ouvrira ici le "
                    f"**{open_date.strftime('%d/%m/%Y à %H:%M')}** "
                    f"(dans {duree.name.lower()}). À dans le futur ! 📬"
                ),
                color=EMBED_COLOR,
            ),
            ephemeral=True,
        )

    @capsule.command(name="liste", description="Voir vos capsules en attente")
    @app_commands.guild_only()
    async def liste(self, interaction: discord.Interaction) -> None:
        rows = self.db.get_pending_capsules(interaction.guild_id, interaction.user.id)
        if not rows:
            await interaction.response.send_message(
                "📦 Aucune capsule en attente. Scelle-en une avec `/capsule sceller` !",
                ephemeral=True,
            )
            return
        lines = []
        now = datetime.datetime.now()
        for row in rows:
            open_dt = datetime.datetime.fromtimestamp(float(row["open_at"]))
            delta = open_dt - now
            days = max(0, delta.days)
            hours = max(0, delta.seconds // 3600)
            lines.append(
                f"• **#{row['id']}** — ouverture dans {days} j {hours} h "
                f"({open_dt.strftime('%d/%m/%Y %H:%M')})"
            )
        await interaction.response.send_message(
            embed=discord.Embed(
                title=f"📦 Vos capsules en attente ({len(rows)})",
                description="\n".join(lines),
                color=EMBED_COLOR,
            ),
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(CapsuleCog(bot))
