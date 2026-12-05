"""Mini-jeu de réflexes avec classement persistant par serveur."""
from __future__ import annotations

import asyncio
import json
import random
import time

import discord
from discord import app_commands
from discord.ext import commands


class ReflexGameView(discord.ui.View):
    def __init__(self, cog: "ReflexCog", guild_id: int, starter_id: int, mode: str) -> None:
        super().__init__(timeout=90)
        self.cog = cog
        self.guild_id = guild_id
        self.starter_id = starter_id
        self.mode = mode
        self.started_at: float | None = None
        self.finished = False
        self.early_clickers: set[int] = set()

    @discord.ui.button(label="Attends le signal…", style=discord.ButtonStyle.secondary, emoji="⏳")
    async def reaction_button(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if self.finished:
            await interaction.response.send_message("Cette partie est terminée.", ephemeral=True)
            return
        if self.mode == "solo" and interaction.user.id != self.starter_id:
            await interaction.response.send_message("Cette partie est réservée à son créateur.", ephemeral=True)
            return
        if self.started_at is None:
            self.early_clickers.add(interaction.user.id)
            await interaction.response.send_message(
                "🚫 Faux départ ! Tu ne peux plus marquer de point dans cette partie.", ephemeral=True
            )
            return
        if interaction.user.id in self.early_clickers:
            await interaction.response.send_message("🚫 Tu es éliminé pour faux départ dans cette partie.", ephemeral=True)
            return

        self.finished = True
        elapsed_ms = max(0, round((time.perf_counter() - self.started_at) * 1000))
        button.disabled = True
        button.label = f"{elapsed_ms} ms"
        button.emoji = "🏁"
        button.style = discord.ButtonStyle.success
        self.stop()
        self.cog.record_score(self.guild_id, interaction.user.id, elapsed_ms)
        await interaction.response.edit_message(
            content=f"🏆 {interaction.user.mention} gagne avec **{elapsed_ms} ms** !",
            view=self,
        )

    async def on_timeout(self) -> None:
        if not self.finished:
            self.finished = True
            for item in self.children:
                if isinstance(item, discord.ui.Button):
                    item.disabled = True


class ReflexCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    def record_score(self, guild_id: int, user_id: int, milliseconds: int) -> None:
        db = self.bot.db
        key = "reflex_leaderboard"
        try:
            scores = json.loads(db.get_config(guild_id, key, "{}"))
        except (TypeError, json.JSONDecodeError):
            scores = {}
        old = scores.get(str(user_id))
        if old is None or milliseconds < int(old):
            scores[str(user_id)] = milliseconds
            db.set_config_immediate(guild_id, key, json.dumps(scores))

    reflexe = app_commands.Group(name="reflexe", description="Mini-jeu de réflexes")

    @reflexe.command(name="jouer", description="Lance une partie de réflexes")
    @app_commands.describe(mode="Choisis une partie solo ou une course multijoueur")
    @app_commands.choices(mode=[
        app_commands.Choice(name="Multijoueur", value="multi"),
        app_commands.Choice(name="Solo", value="solo"),
    ])
    async def jouer(self, interaction: discord.Interaction, mode: app_commands.Choice[str] | None = None) -> None:
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message("Joue sur un serveur, pas en message privé.", ephemeral=True)
            return
        db = self.bot.db
        selected_mode = mode.value if mode else db.get_config(guild.id, "reflex_default_mode", "multi")
        minimum = max(1, min(15, int(db.get_config(guild.id, "reflex_delay_min", "2"))))
        maximum = max(minimum, min(30, int(db.get_config(guild.id, "reflex_delay_max", "6"))))
        channel_setting = db.get_config(guild.id, "reflex_channel", "")
        if channel_setting:
            channel = guild.get_channel(int(channel_setting))
            if channel is None or channel.id != interaction.channel_id:
                await interaction.response.send_message(
                    f"Le jeu est configuré dans <#{channel_setting}>.", ephemeral=True
                )
                return

        view = ReflexGameView(self, guild.id, interaction.user.id, selected_mode)
        game_mode = "solo" if selected_mode == "solo" else "multijoueur"
        await interaction.response.send_message(
            f"⚡ **Test de réflexes ({game_mode})**\n"
            "Clique dès que le bouton passe au vert. Un clic prématuré compte comme faux départ !",
            view=view,
        )
        message = await interaction.original_response()
        await asyncio.sleep(random.uniform(minimum, maximum))
        if view.finished:
            return
        view.started_at = time.perf_counter()
        button = view.reaction_button
        button.label = "CLIQUE MAINTENANT !"
        button.emoji = "🟢"
        button.style = discord.ButtonStyle.success
        try:
            await message.edit(content="🟢 **MAINTENANT !**", view=view)
        except discord.HTTPException:
            view.stop()

    @reflexe.command(name="classement", description="Affiche les meilleurs temps du serveur")
    async def classement(self, interaction: discord.Interaction) -> None:
        if interaction.guild_id is None:
            await interaction.response.send_message("Cette commande doit être utilisée sur un serveur.", ephemeral=True)
            return
        try:
            scores = json.loads(self.bot.db.get_config(interaction.guild_id, "reflex_leaderboard", "{}"))
        except (TypeError, json.JSONDecodeError):
            scores = {}
        best = sorted(scores.items(), key=lambda entry: int(entry[1]))[:10]
        if not best:
            await interaction.response.send_message("Aucun score enregistré. Lance `/reflexe jouer` !")
            return
        lines = [f"**{rank}.** <@{user_id}> — **{int(score)} ms**" for rank, (user_id, score) in enumerate(best, 1)]
        embed = discord.Embed(title="🏆 Classement des réflexes", description="\n".join(lines), color=0xF1C40F)
        await interaction.response.send_message(embed=embed)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ReflexCog(bot))
