"""Helper partagé : générer une réponse de Cocomu depuis une tâche de fond.

Encapsule la construction du prompt système (personnalité de Cocomu + faits
du serveur) et l'appel au moteur IA, pour les cogs qui génèrent du contenu
sans interaction Discord (météo, quêtes IA, verdicts de procès...).
"""
from __future__ import annotations

import datetime
import json
import logging

import discord
from discord.ext import commands

from cogs.ai_engine import AI_ENGINE, AllBackendsFailed
from cogs.ai_personality import (
    build_system_prompt,
    ensure_bellobot_love,
    ensure_server_custom_emoji,
    normalize_reply_emojis,
    render_bare_emoji_list,
)
from config import (
    AI_DEFAULT_BACKEND,
    COFOUNDER_ID,
    GROQ_SYSTEM_PROMPT,
    OWNER_ID,
)

logger = logging.getLogger("bot.ai_helpers")


def _server_facts(db, guild_id: int) -> list[str]:
    try:
        raw = json.loads(db.get_config(guild_id, "ai_memory_facts", "[]") or "[]")
        if isinstance(raw, list):
            return [f for f in raw if isinstance(f, str) and f.strip()]
    except (json.JSONDecodeError, TypeError):
        pass
    return []


async def cocomu_generate(
    bot: commands.Bot,
    guild: discord.Guild | None,
    user_prompt: str,
    *,
    max_tokens: int = 800,
) -> str:
    """Génère une réponse dans la voix de Cocomu. Lève AllBackendsFailed si indisponible."""
    db = bot.db
    guild_id = guild.id if guild else 0
    backend = db.get_config(guild_id, "ai_backend", AI_DEFAULT_BACKEND)
    guild_emojis: dict[str, str] = {}
    if guild is not None:
        guild_emojis = {
            emoji.name: f"<{'a' if emoji.animated else ''}:{emoji.name}:{emoji.id}>"
            for emoji in guild.emojis
        }
    system_prompt = build_system_prompt(
        GROQ_SYSTEM_PROMPT,
        creator_id=OWNER_ID,
        cofounder_id=COFOUNDER_ID,
        address_creator=False,
        server_facts=_server_facts(db, guild_id),
        custom_emoji_names=list(guild_emojis),
        guild_name=guild.name if guild else None,
        now=datetime.datetime.now(),
        bellobot_love=True,
    )
    reply = await AI_ENGINE.generate(
        [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        selected=backend,
        max_tokens=max_tokens,
        purpose="chat",
    )
    text = normalize_reply_emojis(reply.text.strip())
    text = ensure_server_custom_emoji(text, guild_emojis)
    text = render_bare_emoji_list(text, guild_emojis)
    return ensure_bellobot_love(text)


__all__ = ["AllBackendsFailed", "cocomu_generate"]
