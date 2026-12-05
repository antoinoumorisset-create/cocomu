"""Commandes de quêtes attribuées par l'équipe du serveur."""
from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

from cogs.progression import BADGES, grant_xp
from config import EMBED_COLOR


class QuestSelectionView(discord.ui.View):
    """Private, paginated selector for a member's assigned quests."""

    PAGE_SIZE = 25

    def __init__(self, cog: "QuestCommands", owner_id: int, quests, action: str = "submit") -> None:
        super().__init__(timeout=180)
        self.cog = cog
        self.owner_id = owner_id
        self.quests = list(quests)
        self.action = action
        self.page = 0
        self._render()

    def _render(self) -> None:
        self.clear_items()
        start = self.page * self.PAGE_SIZE
        page_quests = self.quests[start : start + self.PAGE_SIZE]
        options = []
        for row in page_quests:
            detail = f"{row['description']} • {row['xp_reward']} XP"
            if self.action == "approve":
                detail = f"Membre {row['user_id']} • {detail}"
            options.append(
                discord.SelectOption(
                    label=row["title"][:100],
                    description=detail[:100],
                    value=str(row["id"]),
                )
            )
        self.add_item(QuestSelect(self.cog, self.owner_id, options, self.action))
        if len(self.quests) > self.PAGE_SIZE:
            self.add_item(QuestPageButton("Précédent", self.page - 1, self.page == 0))
            self.add_item(
                QuestPageButton(
                    "Suivant",
                    self.page + 1,
                    (self.page + 1) * self.PAGE_SIZE >= len(self.quests),
                )
            )


class QuestSelect(discord.ui.Select):
    def __init__(
        self,
        cog: "QuestCommands",
        owner_id: int,
        options: list[discord.SelectOption],
        action: str,
    ) -> None:
        super().__init__(
            placeholder="Choisis la quête à approuver" if action == "approve" else "Choisis la quête à soumettre",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="quest_select",
        )
        self.cog = cog
        self.owner_id = owner_id
        self.action = action

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("⛔ Ce menu ne t'est pas destiné.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        quest_id = int(self.values[0])
        if self.action == "approve":
            await self.cog._approve_quest(interaction, quest_id)
        else:
            await self.cog._request_quest_approval(interaction, quest_id)


class QuestPageButton(discord.ui.Button):
    def __init__(self, label: str, page: int, disabled: bool) -> None:
        custom_id = "quest_previous" if label == "Précédent" else "quest_next"
        super().__init__(label=label, style=discord.ButtonStyle.secondary, disabled=disabled, custom_id=custom_id)
        self.page = page

    async def callback(self, interaction: discord.Interaction) -> None:
        view: QuestSelectionView = self.view
        if interaction.user.id != view.owner_id:
            await interaction.response.send_message("⛔ Ce menu ne t'est pas destiné.", ephemeral=True)
            return
        view.page = self.page
        view._render()
        await interaction.response.edit_message(view=view)


class QuestCommands(commands.Cog):
    """Attribution et validation des quêtes des membres."""

    quest = app_commands.Group(name="quete", description="Gérer et consulter les quêtes")

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.db = bot.db

    @quest.command(name="attribuer", description="Attribuer une quête à un membre")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.describe(
        membre="Membre qui recevra la quête",
        titre="Titre court de la quête",
        description="Objectif à réaliser",
        xp="XP gagnée à la validation (0 à 100 000)",
        role="Rôle optionnel attribué après validation",
    )
    async def assign(
        self,
        interaction: discord.Interaction,
        membre: discord.Member,
        titre: str,
        description: str,
        xp: app_commands.Range[int, 0, 100000] = 100,
        role: discord.Role | None = None,
    ) -> None:
        guild = interaction.guild
        if membre.bot:
            await interaction.response.send_message("❌ Une quête ne peut pas être attribuée à un bot.", ephemeral=True)
            return
        titre = titre.strip()
        description = description.strip()
        if not titre or len(titre) > 100:
            await interaction.response.send_message("❌ Le titre doit contenir de 1 à 100 caractères.", ephemeral=True)
            return
        if not description or len(description) > 1000:
            await interaction.response.send_message(
                "❌ La description doit contenir de 1 à 1 000 caractères.", ephemeral=True
            )
            return
        if role is not None:
            bot_member = guild.me
            if role.is_default() or role.managed:
                await interaction.response.send_message("❌ Ce rôle ne peut pas être attribué.", ephemeral=True)
                return
            if role >= interaction.user.top_role and guild.owner_id != interaction.user.id:
                await interaction.response.send_message(
                    "❌ Vous ne pouvez choisir qu'un rôle inférieur à votre rôle le plus élevé.",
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

        quest_id = self.db.create_quest(
            guild.id, membre.id, titre, description, xp,
            role.id if role else None, interaction.user.id,
        )
        embed = discord.Embed(title=f"📜 Nouvelle quête : {titre}", description=description, color=EMBED_COLOR)
        embed.add_field(name="Récompense", value=f"{xp} XP" + (f" et {role.mention}" if role else ""))
        embed.set_footer(text=f"Quête #{quest_id} • Après réalisation : /quete faire, puis validation admin avec /quete-ok")
        await interaction.response.send_message(
            f"{membre.mention}, une nouvelle quête vous attend !",
            embed=embed,
            allowed_mentions=discord.AllowedMentions(
                users=[membre], roles=False, everyone=False, replied_user=False
            ),
        )

    @quest.command(name="liste", description="Afficher vos quêtes en cours")
    @app_commands.guild_only()
    async def list_quests(self, interaction: discord.Interaction) -> None:
        rows = self.db.get_active_quests(interaction.guild_id, interaction.user.id)
        pending_rows = self.db.get_pending_quests(interaction.guild_id, interaction.user.id)
        if not rows and not pending_rows:
            await interaction.response.send_message("✅ Vous n'avez aucune quête en cours.", ephemeral=True)
            return
        embed = discord.Embed(
            title=f"📜 Quêtes de {interaction.user.display_name}",
            description="Soumettez une quête terminée avec `/quete faire`. Un administrateur l'approuvera avec `/quete-ok`.",
            color=EMBED_COLOR,
        )
        for row in rows[:5]:
            reward = f"{row['xp_reward']} XP"
            if row["role_id"]:
                reward += f" + rôle <@&{row['role_id']}>"
            embed.add_field(
                name=f"#{row['id']} — {row['title']} ({reward})",
                value=row["description"],
                inline=False,
            )
        for row in pending_rows[:5]:
            embed.add_field(
                name=f"⏳ {row['title']} — en attente d'approbation",
                value=row["description"],
                inline=False,
            )
        if len(rows) > 5 or len(pending_rows) > 5:
            embed.set_footer(text=f"Quêtes actives : {len(rows)} • En attente : {len(pending_rows)}")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @quest.command(name="faire", description="Valider une quête qui vous a été attribuée")
    @app_commands.guild_only()
    async def complete(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        rows = self.db.get_active_quests(guild.id, interaction.user.id)
        if not rows:
            pending = self.db.get_pending_quests(guild.id, interaction.user.id)
            message = (
                "⏳ Vos quêtes sont déjà en attente d'approbation admin."
                if pending
                else "✅ Vous n'avez aucune quête à soumettre."
            )
            await interaction.response.send_message(message, ephemeral=True)
            return
        view = QuestSelectionView(self, interaction.user.id, rows)
        description = "Choisissez la quête terminée à soumettre aux administrateurs pour approbation."
        if len(rows) > view.PAGE_SIZE:
            description += f" Page 1 sur {(len(rows) + view.PAGE_SIZE - 1) // view.PAGE_SIZE}."
        await interaction.response.send_message(description, view=view, ephemeral=True)

    async def _request_quest_approval(self, interaction: discord.Interaction, quest_id: int) -> None:
        guild = interaction.guild
        row = self.db.get_quest(guild.id, quest_id)
        if row is None or row["user_id"] != interaction.user.id:
            await interaction.followup.send(
                "❌ Cette quête n'existe pas ou ne vous a pas été attribuée.", ephemeral=True
            )
            return
        if row["status"] != "assigned":
            await interaction.followup.send("ℹ️ Cette quête a déjà été soumise ou validée.", ephemeral=True)
            return
        if not self.db.request_quest_approval(guild.id, interaction.user.id, quest_id):
            await interaction.followup.send(
                "ℹ️ Cette quête a déjà été soumise ou validée.", ephemeral=True
            )
            return
        await interaction.followup.send(
            f"📨 La quête **{row['title']}** a été soumise. Un administrateur doit l'approuver avant l'attribution des récompenses.",
            ephemeral=True,
        )

    @app_commands.command(name="quete-ok", description="Approuver une quête terminée par un membre")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    async def approve_pending_quest(self, interaction: discord.Interaction) -> None:
        rows = self.db.get_pending_quests(interaction.guild_id)
        if not rows:
            await interaction.response.send_message("✅ Aucune quête n'attend d'approbation.", ephemeral=True)
            return
        view = QuestSelectionView(self, interaction.user.id, rows, action="approve")
        description = "Choisissez la quête terminée à approuver."
        if len(rows) > view.PAGE_SIZE:
            description += f" Page 1 sur {(len(rows) + view.PAGE_SIZE - 1) // view.PAGE_SIZE}."
        await interaction.response.send_message(description, view=view, ephemeral=True)

    async def _approve_quest(self, interaction: discord.Interaction, quest_id: int) -> None:
        if not interaction.user.guild_permissions.manage_guild:
            await interaction.followup.send("⛔ La permission Gérer le serveur est requise.", ephemeral=True)
            return

        guild = interaction.guild
        row = self.db.get_quest(guild.id, quest_id)
        if row is None or row["status"] != "pending_approval":
            await interaction.followup.send("ℹ️ Cette demande n'est plus en attente d'approbation.", ephemeral=True)
            return

        member = guild.get_member(row["user_id"])
        if member is None:
            try:
                member = await guild.fetch_member(row["user_id"])
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                await interaction.followup.send(
                    "❌ Le membre n'est plus accessible sur ce serveur; la quête reste en attente.",
                    ephemeral=True,
                )
                return
        if not self.db.complete_quest(guild.id, member.id, quest_id):
            await interaction.followup.send("ℹ️ Cette demande a déjà été traitée.", ephemeral=True)
            return

        new_level, new_badges, role_errors = await grant_xp(
            self.bot, guild, member, int(row["xp_reward"])
        )
        reward_text = f"**+{row['xp_reward']} XP**"
        role_id = row["role_id"]
        if role_id:
            role = guild.get_role(role_id)
            if role is None:
                role_errors.append("le rôle de récompense de cette quête est introuvable")
            elif role not in member.roles:
                bot_member = guild.me
                if bot_member is None or not bot_member.guild_permissions.manage_roles or role >= bot_member.top_role:
                    role_errors.append(f"le bot ne peut pas attribuer le rôle {role.name}")
                else:
                    try:
                        await member.add_roles(role, reason=f"Quête #{quest_id} approuvée")
                        reward_text += f" et le rôle {role.mention}"
                    except discord.Forbidden:
                        role_errors.append(f"Discord a refusé l'attribution du rôle {role.name}")
                    except discord.HTTPException:
                        role_errors.append(f"erreur Discord lors de l'attribution du rôle {role.name}")
            else:
                reward_text += f" et le rôle {role.mention}"

        if new_badges:
            names = [name for badge_id, _emoji, name in BADGES.values() if badge_id in new_badges]
            reward_text += f"\n🏅 Nouveau(x) badge(s) : {', '.join(names)}"
        reward_text += f"\n📈 Niveau actuel : **{new_level}**."
        if role_errors:
            reward_text += f"\n⚠️ {'; '.join(role_errors)}."
        await interaction.followup.send(
            f"✅ Quête **{row['title']}** approuvée pour {member.mention} ! {reward_text}", ephemeral=True
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(QuestCommands(bot))
