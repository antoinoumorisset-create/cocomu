"""Cog /ai-profil : créer et gérer des profils IA personnalisés (prompt système + webhook)."""

from __future__ import annotations

import logging
import sqlite3
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

logger = logging.getLogger(__name__)

TRIGGER_CHOICES = [
    app_commands.Choice(name="Préfixe (ex: nova: salut)", value="prefix"),
    app_commands.Choice(name="Nom dans le message", value="mention"),
    app_commands.Choice(name="Salon dédié (tous les messages)", value="channel"),
]


class SystemPromptModal(discord.ui.Modal):
    """Modal pour saisir ou modifier le prompt système d'un profil IA."""

    prompt_input = discord.ui.TextInput(
        label="Prompt système",
        style=discord.TextStyle.paragraph,
        placeholder="Ex: Tu es Nova, une IA sarcastique mais serviable qui répond en rimes...",
        required=True,
        max_length=2000,
    )

    def __init__(
        self,
        *,
        title: str,
        default_prompt: str = "",
        on_submit_callback,
    ) -> None:
        super().__init__(title=title)
        if default_prompt:
            self.prompt_input.default = default_prompt[:2000]
        self._callback = on_submit_callback

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self._callback(interaction, self.prompt_input.value)


class AIProfileCog(commands.Cog):
    """Commandes slash /ai-profil pour gérer les profils IA du serveur."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    ai_profil = app_commands.Group(
        name="ai-profil",
        description="Créer et gérer des profils IA personnalisés (webhook + prompt système)",
        guild_only=True,
    )

    async def _profile_name_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        if interaction.guild is None:
            return []
        profiles = self.bot.db.get_ai_profiles(interaction.guild.id)
        needle = current.lower()
        return [
            app_commands.Choice(name=p["name"], value=p["name"])
            for p in profiles
            if needle in p["name"].lower()
        ][:25]

    @ai_profil.command(name="creer", description="Créer un nouveau profil IA")
    @app_commands.describe(
        nom="Nom du profil (affiché sur le webhook)",
        declencheur="Comment parler à ce profil IA",
        valeur_declencheur="Préfixe (ex: nova:) ou ID/mention du salon si salon dédié",
        reponse_webhook="Répondre via un webhook avec le nom du profil (oui par défaut)",
        avatar_url="URL d'avatar optionnelle pour le webhook",
    )
    @app_commands.choices(declencheur=TRIGGER_CHOICES)
    async def creer(
        self,
        interaction: discord.Interaction,
        nom: str,
        declencheur: app_commands.Choice[str],
        valeur_declencheur: Optional[str] = None,
        reponse_webhook: bool = True,
        avatar_url: Optional[str] = None,
    ) -> None:
        if interaction.guild is None:
            return

        clean_name = nom.strip()
        if not clean_name or len(clean_name) > 80:
            await interaction.response.send_message(
                "❌ Le nom du profil doit faire entre 1 et 80 caractères.",
                ephemeral=True,
            )
            return

        if self.bot.db.get_ai_profile(interaction.guild.id, clean_name) is not None:
            await interaction.response.send_message(
                f"❌ Un profil nommé **{clean_name}** existe déjà sur ce serveur.",
                ephemeral=True,
            )
            return

        trigger_type = declencheur.value
        trigger_value = (valeur_declencheur or "").strip()
        if trigger_type == "prefix" and not trigger_value:
            trigger_value = f"{clean_name.lower()}:"
        elif trigger_type == "channel":
            # Accepte <#123456> ou un ID brut, sinon utilise le salon actuel
            digits = "".join(ch for ch in trigger_value if ch.isdigit())
            trigger_value = digits or str(interaction.channel_id)

        guild_id = interaction.guild.id
        user_id = interaction.user.id
        avatar = (avatar_url or "").strip()
        database = self.bot.db

        async def _save_profile(modal_inter: discord.Interaction, system_prompt: str) -> None:
            try:
                database.create_ai_profile(
                    guild_id=guild_id,
                    name=clean_name,
                    system_prompt=system_prompt,
                    trigger_type=trigger_type,
                    trigger_value=trigger_value,
                    use_webhook=reponse_webhook,
                    avatar_url=avatar,
                    created_by=user_id,
                )
            except sqlite3.IntegrityError:
                await modal_inter.response.send_message(
                    f"❌ Un profil nommé **{clean_name}** existe déjà.",
                    ephemeral=True,
                )
                return

            mode_desc = {
                "prefix": f"Préfixe `{trigger_value}`",
                "mention": f"Mention du nom `{clean_name}` dans le message",
                "channel": f"Salon dédié <#{trigger_value}>",
            }.get(trigger_type, trigger_type)

            embed = discord.Embed(
                title=f"✅ Profil IA créé : {clean_name}",
                color=0x57F287,
            )
            embed.add_field(name="Comment lui parler", value=mode_desc, inline=True)
            embed.add_field(
                name="Réponse",
                value="Webhook" if reponse_webhook else "Réponse classique du bot",
                inline=True,
            )
            embed.add_field(
                name="Prompt système",
                value=system_prompt[:1000] + ("…" if len(system_prompt) > 1000 else ""),
                inline=False,
            )
            await modal_inter.response.send_message(embed=embed)

        await interaction.response.send_modal(
            SystemPromptModal(
                title=f"Prompt système : {clean_name}"[:45],
                on_submit_callback=_save_profile,
            )
        )

    @ai_profil.command(name="liste", description="Afficher les profils IA du serveur")
    async def liste(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            return
        profiles = self.bot.db.get_ai_profiles(interaction.guild.id)
        if not profiles:
            await interaction.response.send_message(
                "Aucun profil IA configuré. Utilise `/ai-profil creer` pour en créer un !",
                ephemeral=True,
            )
            return

        embed = discord.Embed(
            title=f"🤖 Profils IA de {interaction.guild.name}",
            color=0x5865F2,
        )
        for p in profiles[:25]:
            t_type = p["trigger_type"]
            t_val = p["trigger_value"]
            if t_type == "prefix":
                trigger_str = f"Préfixe `{t_val}`"
            elif t_type == "channel":
                trigger_str = f"Salon <#{t_val}>"
            else:
                trigger_str = f"Nom `{p['name']}`"
            reply_str = "Webhook" if p["use_webhook"] else "Bot"
            prompt_preview = p["system_prompt"][:120].replace("\n", " ")
            if len(p["system_prompt"]) > 120:
                prompt_preview += "…"
            embed.add_field(
                name=f"{p['name']} ({reply_str})",
                value=f"**Déclencheur :** {trigger_str}\n**Prompt :** {prompt_preview}",
                inline=False,
            )
        await interaction.response.send_message(embed=embed)

    @ai_profil.command(name="modifier", description="Modifier un profil IA existant")
    @app_commands.describe(
        nom="Nom du profil à modifier",
        declencheur="Nouveau mode de déclenchement",
        valeur_declencheur="Nouveau préfixe ou ID/mention du salon",
        reponse_webhook="Activer/désactiver la réponse par webhook",
        avatar_url="Nouvelle URL d'avatar",
    )
    @app_commands.choices(declencheur=TRIGGER_CHOICES)
    @app_commands.autocomplete(nom=_profile_name_autocomplete)
    async def modifier(
        self,
        interaction: discord.Interaction,
        nom: str,
        declencheur: Optional[app_commands.Choice[str]] = None,
        valeur_declencheur: Optional[str] = None,
        reponse_webhook: Optional[bool] = None,
        avatar_url: Optional[str] = None,
    ) -> None:
        if interaction.guild is None:
            return
        existing = self.bot.db.get_ai_profile(interaction.guild.id, nom)
        if existing is None:
            await interaction.response.send_message(
                f"❌ Profil **{nom}** introuvable.",
                ephemeral=True,
            )
            return

        new_trigger_type = declencheur.value if declencheur else None
        new_trigger_value = valeur_declencheur
        if new_trigger_type == "channel" and new_trigger_value is not None:
            digits = "".join(ch for ch in new_trigger_value if ch.isdigit())
            new_trigger_value = digits or str(interaction.channel_id)

        guild_id = interaction.guild.id
        database = self.bot.db

        async def _apply_update(modal_inter: discord.Interaction, system_prompt: str) -> None:
            database.update_ai_profile(
                guild_id,
                existing["name"],
                system_prompt=system_prompt,
                trigger_type=new_trigger_type,
                trigger_value=new_trigger_value,
                use_webhook=reponse_webhook,
                avatar_url=avatar_url,
            )
            await modal_inter.response.send_message(
                f"✅ Profil **{existing['name']}** mis à jour !",
                ephemeral=True,
            )

        await interaction.response.send_modal(
            SystemPromptModal(
                title=f"Modifier : {existing['name']}"[:45],
                default_prompt=existing["system_prompt"],
                on_submit_callback=_apply_update,
            )
        )

    @ai_profil.command(name="supprimer", description="Supprimer un profil IA")
    @app_commands.describe(nom="Nom du profil à supprimer")
    @app_commands.autocomplete(nom=_profile_name_autocomplete)
    async def supprimer(self, interaction: discord.Interaction, nom: str) -> None:
        if interaction.guild is None:
            return
        deleted = self.bot.db.delete_ai_profile(interaction.guild.id, nom)
        if deleted:
            await interaction.response.send_message(
                f"🗑️ Profil **{nom}** supprimé.",
                ephemeral=True,
            )
        else:
            await interaction.response.send_message(
                f"❌ Profil **{nom}** introuvable.",
                ephemeral=True,
            )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AIProfileCog(bot))
