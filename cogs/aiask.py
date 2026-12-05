"""Commande /ask : parler à Cocomu en privé, sans mention publique."""
from __future__ import annotations

import datetime
import io
import json
import logging

import discord
from discord import app_commands
from discord.ext import commands

from cogs import ai_actions
from cogs.ai_cooldown import check_ai_cooldown
from cogs.ai_engine import AI_ENGINE, AllBackendsFailed
from cogs.ai_personality import (
    build_system_prompt,
    ensure_bellobot_love,
    ensure_server_custom_emoji,
    normalize_reply_emojis,
    render_bare_emoji_list,
    self_correction_hint,
)
from config import (
    AI_DEFAULT_BACKEND,
    BLOCPLAY_CREATOR_ID,
    COFOUNDER_ID,
    GROQ_SYSTEM_PROMPT,
    OWNER_ID,
)

logger = logging.getLogger("bot.aiask")


class AiAsk(commands.Cog):
    """Interface privée pour discuter avec Cocomu."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def _user_bio(self, user_id: int) -> str:
        try:
            data = await self.bot.http.get_user(user_id)
            return str(data.get("bio") or "").strip()[:800]
        except Exception:
            return ""

    @app_commands.command(name="ask", description="Poser une question à Cocomu en privé")
    @app_commands.describe(question="Ce que tu veux demander à Cocomu")
    async def ask(self, interaction: discord.Interaction, question: str) -> None:
        question = question.strip()
        if not question:
            await interaction.response.send_message("❌ Il me faut une question.", ephemeral=True)
            return
        if len(question) > 2000:
            await interaction.response.send_message(
                "❌ Question trop longue (2000 caractères max).", ephemeral=True
            )
            return

        guild_id = interaction.guild_id or 0
        allowed, remaining = check_ai_cooldown(interaction.user.id, guild_id)
        if not allowed:
            await interaction.response.send_message(
                f"⏳ Attends encore {remaining:.1f}s avant de me relancer.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        db = self.bot.db
        backend = db.get_config(guild_id, "ai_backend", AI_DEFAULT_BACKEND)
        history = db.get_user_conversation_history(guild_id, interaction.user.id, limit=20)

        facts: list[str] = []
        try:
            raw_facts = json.loads(db.get_config(guild_id, "ai_memory_facts", "[]") or "[]")
            if isinstance(raw_facts, list):
                facts = [fact for fact in raw_facts if isinstance(fact, str) and fact.strip()]
        except (json.JSONDecodeError, TypeError):
            pass

        guild_emojis: dict[str, str] = {}
        if interaction.guild is not None:
            guild_emojis = {
                emoji.name: f"<{'a' if emoji.animated else ''}:{emoji.name}:{emoji.id}>"
                for emoji in interaction.guild.emojis
            }
        emoji_names = list(guild_emojis)

        display_name = getattr(interaction.user, "display_name", None) or interaction.user.name
        user_label = f"{display_name} (<@{interaction.user.id}>) : "
        user_bio = await self._user_bio(interaction.user.id)

        system_prompt = build_system_prompt(
            GROQ_SYSTEM_PROMPT,
            creator_id=OWNER_ID,
            cofounder_id=COFOUNDER_ID,
            blocplay_creator_id=BLOCPLAY_CREATOR_ID,
            address_creator=False,
            server_facts=facts,
            custom_emoji_names=emoji_names,
            guild_name=interaction.guild.name if interaction.guild else None,
            now=datetime.datetime.now(),
            guidance=True,
            user_bio=user_bio,
            bellobot_love=True,
        )
        # Outils Discord (salons visibles, envoi/renommage sur demande)
        if interaction.guild is not None:
            can_manage = (
                isinstance(interaction.user, discord.Member)
                and interaction.user.guild_permissions.manage_channels
            )
            system_prompt += "\n" + ai_actions.tools_prompt(interaction.guild, can_manage)
        correction_hint = self_correction_hint(question)
        if correction_hint:
            question = f"{question}\n\n{correction_hint}"
        messages = (
            [{"role": "system", "content": system_prompt}]
            + history
            + [{"role": "user", "content": user_label + question}]
        )

        try:
            reply = await AI_ENGINE.generate(
                messages,
                selected=backend,
                max_tokens=2048,
                purpose="chat",
            )
        except AllBackendsFailed as exc:
            await interaction.followup.send(
                ensure_bellobot_love(exc.friendly_message(purpose="chat")),
                ephemeral=True,
            )
            return

        reply_text = ensure_server_custom_emoji(
            normalize_reply_emojis(reply.text), guild_emojis
        )
        reply_text = render_bare_emoji_list(reply_text, guild_emojis)
        reply_text = ensure_bellobot_love(reply_text)
        # Actions Discord demandées via l'IA (seulement en serveur, pas en DM)
        action_results: list[str] = []
        if interaction.guild is not None:
            reply_text, parsed_actions = ai_actions.parse_actions(reply_text)
            if parsed_actions:
                try:
                    action_results = await ai_actions.run_actions(
                        self.bot, interaction.guild, interaction.user, parsed_actions
                    )
                except Exception:
                    logger.exception("Échec d'exécution des actions IA (/ask)")
        channel_id = interaction.channel_id or 0
        db.add_conversation_message(guild_id, channel_id, interaction.user.id, "user", user_label + question)
        db.add_conversation_message(guild_id, channel_id, interaction.user.id, "assistant", reply_text)
        logger.info("Réponse /ask via %s", reply.label)

        if action_results:
            await interaction.followup.send(
                "🛠️ Actions Discord :\n" + "\n".join(action_results[:10]),
                ephemeral=True,
            )
        elif not reply_text:
            await interaction.followup.send(
                "🛠️ J'ai traité ta demande, mais je n'ai rien à afficher ici.",
                ephemeral=True,
            )
        elif len(reply_text) > 2000:
            file = discord.File(io.BytesIO(reply_text.encode("utf-8")), filename="reponse_ia.txt")
            await interaction.followup.send(
                "📄 Ma réponse était trop longue pour Discord, je te l'envoie en fichier.",
                file=file,
                ephemeral=True,
            )
        else:
            await interaction.followup.send(
                reply_text,
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AiAsk(bot))
