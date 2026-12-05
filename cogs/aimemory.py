"""Mémoire IA du serveur : enregistre des informations sur le serveur pour
que Cocomu puisse les utiliser quand on lui pose des questions."""
from __future__ import annotations

import json
import logging

import discord
from discord import app_commands
from discord.ext import commands

from cogs.ai_backends import KNOWN_BACKENDS, backend_label
from cogs.ai_engine import AI_ENGINE, AllBackendsFailed
from config import AI_DEFAULT_BACKEND

logger = logging.getLogger("bot.aimemory")

FACTS_KEY = "ai_memory_facts"
BACKEND_KEY = "ai_backend"
MAX_FACTS = 100


class AiMemory(commands.Cog):
    """Commandes pour gérer la mémoire IA du serveur."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    def _get_facts(self, guild_id: int) -> list[str]:
        raw = self.bot.db.get_config(guild_id, FACTS_KEY, "[]")
        try:
            facts = json.loads(raw) if isinstance(raw, str) else raw
        except (json.JSONDecodeError, TypeError):
            facts = []
        return facts if isinstance(facts, list) else []

    def _save_facts(self, guild_id: int, facts: list[str]) -> None:
        self.bot.db.set_config(guild_id, FACTS_KEY, json.dumps(facts, ensure_ascii=False))

    def _get_backend(self, guild_id: int) -> str:
        return self.bot.db.get_config(guild_id, BACKEND_KEY, AI_DEFAULT_BACKEND)

    def _set_backend(self, guild_id: int, backend: str) -> None:
        self.bot.db.set_config(guild_id, BACKEND_KEY, backend)

    @app_commands.command(name="ai-backend", description="Changer le backend IA")
    @app_commands.describe(backend="Backend à utiliser (auto, chatgpt/openai, cerebras, mistral, gemini, groq, openrouter, deepseek, ollama)")
    @app_commands.checks.has_permissions(administrator=True)
    async def ai_backend(self, interaction: discord.Interaction, backend: str) -> None:
        available = ["auto"] + list(KNOWN_BACKENDS)
        if backend not in available:
            await interaction.response.send_message(
                f"❌ Backend invalide. Disponibles : {', '.join(available)}", ephemeral=True
            )
            return
        self._set_backend(interaction.guild_id, backend)
        AI_ENGINE.reset_health()
        if backend == "auto":
            desc = "Mode automatique : DeepSeek → Gemini → Ollama → Groq → OpenRouter → ChatGPT → Mistral"
        else:
            desc = f"{backend_label(backend)} (repli automatique vers Ollama)"
        await interaction.response.send_message(
            f"✅ Backend IA changé : **{desc}**", ephemeral=True
        )

    @app_commands.command(name="ai-backends", description="Lister les backends IA disponibles")
    async def ai_backends(self, interaction: discord.Interaction) -> None:
        current = self._get_backend(interaction.guild_id)
        lines: list[str] = []
        for row in AI_ENGINE.status(current):
            if not row["configured"]:
                icon = "⛔"
            elif row["blocked_for"]:
                icon = "⏳"
            elif row["active"]:
                icon = "✅"
            else:
                icon = "▫️"
            suffix = ""
            if not row["configured"]:
                suffix = " — non configuré"
            elif row["blocked_for"]:
                suffix = f" — en panne, nouvel essai dans {row['blocked_for']} s"
            lines.append(f"{icon} **{row['label']}** ({row['model']}){suffix}")
        lines.append("")
        lines.append(f"Mode actuel : **{current}**")
        lines.append("Repli automatique : Ollama → DeepSeek → Gemini → ChatGPT → Mistral → Groq → OpenRouter")
        embed = discord.Embed(
            title="🤖 Backends IA",
            description="\n".join(lines),
            color=0x5865F2,
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="add-memoir-ia", description="Ajoute une info sur le serveur à la mémoire de l'IA")
    @app_commands.describe(info="Information à mémoriser pour l'IA")
    @app_commands.checks.has_permissions(manage_messages=True)
    async def add_memoir_ia(self, interaction: discord.Interaction, info: str) -> None:
        facts = self._get_facts(interaction.guild_id)
        info = info.strip()
        if not info:
            await interaction.response.send_message("❌ Info vide.", ephemeral=True)
            return
        if info in facts:
            await interaction.response.send_message("ℹ️ Cette info est déjà en mémoire.", ephemeral=True)
            return
        if len(facts) >= MAX_FACTS:
            await interaction.response.send_message(
                f"⚠️ Mémoire pleine ({MAX_FACTS} infos max).", ephemeral=True
            )
            return
        facts.append(info)
        self._save_facts(interaction.guild_id, facts)
        await interaction.response.send_message(
            f"🧠 Info ajoutée à la mémoire IA ({len(facts)}/{MAX_FACTS}) :\n> {info}",
            ephemeral=True,
        )

    @app_commands.command(name="memoir-ia", description="Liste les infos en mémoire de l'IA sur ce serveur")
    @app_commands.checks.has_permissions(manage_messages=True)
    async def list_memoir_ia(self, interaction: discord.Interaction) -> None:
        facts = self._get_facts(interaction.guild_id)
        if not facts:
            await interaction.response.send_message("🧠 La mémoire IA est vide.", ephemeral=True)
            return
        lines = "\n".join(f"{i + 1}. {f}" for i, f in enumerate(facts))
        embed = discord.Embed(
            title=f"🧠 Mémoire IA — {interaction.guild.name}",
            description=lines[:4000],
            color=0x5865F2,
        )
        embed.set_footer(text=f"{len(facts)} info(s)")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="clear-memoir-ia", description="Efface toute la mémoire IA du serveur")
    @app_commands.checks.has_permissions(administrator=True)
    async def clear_memoir_ia(self, interaction: discord.Interaction) -> None:
        facts = self._get_facts(interaction.guild_id)
        self._save_facts(interaction.guild_id, [])
        await interaction.response.send_message(
            f"🧠 Mémoire IA effacée ({len(facts)} info(s) supprimée(s)).", ephemeral=True
        )

    @app_commands.command(name="compact-memoir-ia", description="Compacte l'historique de conversation en le résumant pour économiser les tokens")
    @app_commands.describe(
        max_messages="Nombre max de messages anciens à compacter (défaut: 30)",
        keep_recent="Nombre de messages récents à garder intacts (défaut: 10)"
    )
    @app_commands.checks.has_permissions(manage_messages=True)
    async def compact_memoir_ia(self, interaction: discord.Interaction, max_messages: int = 30, keep_recent: int = 10) -> None:
        backend = self._get_backend(interaction.guild_id)
        await interaction.response.defer(ephemeral=True)
        
        guild_id = interaction.guild_id
        author_id = interaction.user.id
        
        try:
            compact_count, conversation_text = self.bot.db.compact_conversation_history(guild_id, author_id, max_messages=max_messages, keep_recent=keep_recent)
        except Exception as e:
            logger.exception("Erreur lors de la récupération de l'historique pour compactage")
            await interaction.followup.send("⚠️ Erreur lors de la lecture de l'historique.")
            return
        
        if compact_count == 0:
            await interaction.followup.send(
                f"🧠 Pas assez de messages dans l'historique pour faire un compactage (il faut au moins {keep_recent + 1} messages)."
            )
            return
        
        # Génère le résumé via l'IA
        summary_prompt = (
            "Résume la conversation suivante en français, de manière concise mais en gardant "
            "les points clés, les sujets abordés, et les informations importantes. "
            "Le résumé doit permettre de comprendre le contexte sans relire tout l'historique.\n\n"
            f"Conversation à résumer ({compact_count} messages) :\n{conversation_text}"
        )
        
        summary_messages = [
            {"role": "system", "content": "Tu es un assistant qui résume des conversations Discord de manière claire et concise."},
            {"role": "user", "content": summary_prompt}
        ]
        
        try:
            reply = await AI_ENGINE.generate(
                summary_messages,
                selected=backend,
                temperature=0.3,
                max_tokens=1024,
                purpose="summary",
            )
        except AllBackendsFailed as exc:
            logger.warning("Résumé impossible : %s", exc)
            await interaction.followup.send(
                "⚠️ Impossible de générer le résumé : "
                + exc.friendly_message(purpose="summary")
            )
            return

        summary = reply.text
        backend_used = reply.label
        
        # Récupère les IDs des messages compactés pour les remplacer
        try:
            rows = self.bot.db._conn.execute(
                "SELECT id FROM conversation_history "
                "WHERE guild_id = ? AND user_id = ? "
                "ORDER BY created_at ASC",
                (guild_id, author_id),
            ).fetchall()
            
            if len(rows) <= keep_recent:
                await interaction.followup.send("🧠 Plus assez de messages pour compacter.")
                return
            
            # IDs des messages à supprimer (tous sauf les plus récents, max max_messages)
            to_compact_rows = rows[:-keep_recent]
            if len(to_compact_rows) > max_messages:
                to_compact_rows = to_compact_rows[:max_messages]
            message_ids = [row['id'] for row in to_compact_rows]
            
            # Remplace par le résumé
            deleted = self.bot.db.replace_compacted_history(guild_id, author_id, message_ids, summary)
            
            await interaction.followup.send(
                f"✅ **Conversation compactée !** ({deleted} messages remplacés par 1 résumé via {backend_used})\n"
                f"📝 *Résumé :* {summary[:1000]}{'...' if len(summary) > 1000 else ''}"
            )
        except Exception as e:
            logger.exception("Erreur lors du remplacement de l'historique compacté")
            await interaction.followup.send("⚠️ Erreur lors de la sauvegarde du résumé.")


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AiMemory(bot))
