"""Cog événements : uniquement les réponses IA de Cocomu."""
from __future__ import annotations

import asyncio
import datetime
import io
import json
import logging
import random
import re
import time

import aiohttp
import discord
from discord.ext import commands

from cogs import ai_actions
from cogs.ai_cooldown import check_ai_cooldown
from cogs.ai_engine import AI_ENGINE, AllBackendsFailed
from cogs.attachments import (
    MAX_FILE_DOWNLOAD_BYTES,
    MAX_IMAGES_PER_MESSAGE,
    MAX_TOTAL_ATTACHMENT_BYTES,
    MAX_TOTAL_ATTACHMENT_CHARS,
    is_supported_attachment,
    process_attachment,
)
from cogs.ai_personality import (
    bellobot_allowed_mentions,
    bellobot_ping_requested,
    build_system_prompt,
    ensure_bellobot_love,
    ensure_server_custom_emoji,
    normalize_reply_emojis,
    reaction_for_message,
    render_bare_emoji_list,
    self_correction_hint,
    strip_bellobot_ping_command,
)
from cogs.pc_status import get_pc_status, is_pc_status_request
from config import (
    AI_DEFAULT_BACKEND,
    BLOCPLAY_CREATOR_ID,
    COFOUNDER_ID,
    GROQ_SYSTEM_PROMPT,
    OWNER_ID,
)

logger = logging.getLogger("bot.events")

# Réponses courtes quand on mentionne le bot sans texte
GEEK_RANDOM_RESPONSES = [
    "Salut mec, quoi de neuf ?",
    "Hey, je suis là. Raconte.",
    "Yo ! Qu'est-ce qui se passe ?",
    "Salut ! Tu voulais me parler ?",
    "Présent 🐼 Vas-y, je t'écoute.",
    "Alors, qu'est-ce qu'on mijote ?",
    "Ouais ? Dis-moi tout.",
    "Salut mec 👋 Qu'est-ce que je peux faire pour toi ?",
    "Je t'écoute, balance.",
    "Me voilà. C'est pour quoi ?",
]


class Events(commands.Cog):
    """Réponses conversationnelles de Cocomu et mémoire associée."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        # Bio Discord mise en cache 10 min (évite un fetch_user à chaque message).
        self._user_bio_cache: dict[int, tuple[float, str]] = {}
        # Tâches de génération IA actives par salon (pour « cocomu arreter »).
        self._active_ai_tasks: dict[int, asyncio.Task] = {}
        # Cache des webhooks réutilisables par salon pour les profils IA.
        self._channel_webhooks: dict[int, discord.Webhook] = {}

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        """Répond quand on mentionne/répond au bot, à un profil IA, ou arrête l'IA."""
        if message.guild is None:
            return
        if self.bot.user is not None and message.author.id == self.bot.user.id:
            return
        if message.webhook_id is not None:
            return

        content_norm = message.content.strip().lower()
        if content_norm in ("cocomu arreter", "cocomu arrêter"):
            active_task = self._active_ai_tasks.pop(message.channel.id, None)
            if active_task is not None and not active_task.done():
                active_task.cancel()
                await message.reply("🛑 Génération arrêtée.", delete_after=5)
            return

        # Pendant un débat IA, le salon est réservé aux deux modèles : on évite
        # que Cocomu s'invite dans la conversation (surtout quand on écrit
        # « stop » en réponse à un message du débat).
        debate_cog = self.bot.get_cog("DebateCog")
        if debate_cog is not None and debate_cog.is_active(message.channel.id):
            return

        # Vérifie d'abord si un profil IA personnalisé correspond au message.
        matched_profile, profile_prompt = self._match_ai_profile(message)
        if matched_profile is not None:
            allowed, remaining = check_ai_cooldown(message.author.id, message.guild.id)
            if not allowed:
                await message.reply(
                    f"⏳ Attends encore {remaining:.1f}s avant de me relancer.",
                    delete_after=5,
                )
                return
            await self._handle_ai_reply(
                message,
                profile=matched_profile,
                override_prompt=profile_prompt,
            )
            return

        is_reply_to_bot = (
            message.reference is not None
            and isinstance(message.reference.resolved, discord.Message)
            and message.reference.resolved.author == self.bot.user
        )
        if self.bot.user in message.mentions or is_reply_to_bot:
            allowed, remaining = check_ai_cooldown(message.author.id, message.guild.id)
            if not allowed:
                await message.reply(
                    f"⏳ Attends encore {remaining:.1f}s avant de me relancer.",
                    delete_after=5,
                )
                return
            await self._handle_ai_reply(message)

    def _match_ai_profile(self, message: discord.Message):
        """Retourne (profil, prompt_nettoyé) si un profil IA du serveur correspond."""
        if message.guild is None:
            return None, ""
        profiles = self.bot.db.get_ai_profiles(message.guild.id)
        if not profiles:
            return None, ""

        content = message.content or ""
        content_lower = content.lower()

        # 1. Réponse directe à un message webhook d'un profil IA
        if (
            message.reference is not None
            and isinstance(message.reference.resolved, discord.Message)
            and message.reference.resolved.webhook_id is not None
        ):
            ref_name = (message.reference.resolved.author.name or "").strip().lower()
            for p in profiles:
                if p["name"].strip().lower() == ref_name:
                    return p, content.strip()

        # 2. Déclencheur configuré (préfixe, mention du nom, ou salon dédié)
        for p in profiles:
            t_type = p["trigger_type"]
            t_val = (p["trigger_value"] or "").strip()
            if t_type == "prefix" and t_val:
                if content_lower.startswith(t_val.lower()):
                    return p, content[len(t_val):].strip()
            elif t_type == "mention":
                if p["name"].lower() in content_lower:
                    cleaned = re.sub(re.escape(p["name"]), "", content, flags=re.IGNORECASE).strip()
                    return p, cleaned or content.strip()
            elif t_type == "channel" and t_val:
                if str(message.channel.id) == t_val:
                    return p, content.strip()
        return None, ""

    async def _send_via_webhook(
        self,
        channel: discord.abc.Messageable,
        profile,
        text: str,
        *,
        file: Optional[discord.File] = None,
        allow_bellobot_ping: bool = False,
    ) -> bool:
        """Envoie la réponse via un webhook réutilisable avec le nom/avatar du profil."""
        if not isinstance(channel, (discord.TextChannel, discord.Thread)):
            return False
        target_channel = channel.parent if isinstance(channel, discord.Thread) else channel
        if target_channel is None:
            return False

        webhook = self._channel_webhooks.get(target_channel.id)
        if webhook is None:
            try:
                existing = await target_channel.webhooks()
                for wh in existing:
                    if wh.name == "CocomuAIProfile":
                        webhook = wh
                        break
                if webhook is None:
                    webhook = await target_channel.create_webhook(name="CocomuAIProfile")
                self._channel_webhooks[target_channel.id] = webhook
            except Exception:
                logger.warning("Impossible de créer/récupérer le webhook dans #%s", target_channel.id, exc_info=True)
                return False

        kwargs: dict = {
            "content": text,
            "username": profile["name"][:80],
            "allowed_mentions": bellobot_allowed_mentions(allow_bellobot_ping),
            "wait": True,
        }
        if profile["avatar_url"]:
            kwargs["avatar_url"] = profile["avatar_url"]
        if file is not None:
            kwargs["file"] = file
        if isinstance(channel, discord.Thread):
            kwargs["thread"] = channel

        try:
            await webhook.send(**kwargs)
            return True
        except discord.NotFound:
            self._channel_webhooks.pop(target_channel.id, None)
            return False
        except Exception:
            logger.warning("Échec d'envoi webhook pour le profil %s", profile["name"], exc_info=True)
            return False
    async def _user_bio(self, user_id: int) -> str:
        """Récupère la bio Discord d'un utilisateur, avec un petit cache local."""
        cached = self._user_bio_cache.get(user_id)
        now = time.time()
        if cached and now - cached[0] < 600:
            return cached[1]
        bio = ""
        try:
            # discord.py n'expose pas le champ `bio` sur User : on passe par
            # l'endpoint brut, qui le contient bien dans l'objet utilisateur.
            data = await self.bot.http.get_user(user_id)
            bio = str(data.get("bio") or "").strip()[:800]
        except Exception:
            logger.debug("Bio Discord indisponible pour %s", user_id, exc_info=True)
        if not bio:
            try:
                user = await self.bot.fetch_user(user_id)
                bio = str(getattr(user, "bio", "") or "").strip()[:800]
            except Exception:
                pass
        # Garde une valeur vide en cache pour ne pas refetch en boucle.
        self._user_bio_cache[user_id] = (now, bio)
        return bio
    async def _handle_ai_reply(
        self,
        message: discord.Message,
        *,
        profile=None,
        override_prompt: Optional[str] = None,
    ) -> None:
        """Répond au message via Groq (API compatible OpenAI) quand le bot est pingé."""
        current_task = asyncio.current_task()
        if current_task is not None:
            self._active_ai_tasks[message.channel.id] = current_task
        try:
            await self._handle_ai_reply_inner(
                message,
                profile=profile,
                override_prompt=override_prompt,
            )
        except asyncio.CancelledError:
            logger.info("Génération IA annulée dans le salon %s", message.channel.id)
        finally:
            if (
                current_task is not None
                and self._active_ai_tasks.get(message.channel.id) is current_task
            ):
                self._active_ai_tasks.pop(message.channel.id, None)

    async def _handle_ai_reply_inner(
        self,
        message: discord.Message,
        *,
        profile=None,
        override_prompt: Optional[str] = None,
    ) -> None:
        # Retire la mention du bot du prompt
        if override_prompt is not None:
            prompt = override_prompt
        else:
            prompt = re.sub(rf"<@!?{self.bot.user.id}>", "", message.content).strip()

        # Ping de Bellobot : interdit par défaut (évite les conversations IA en
        # boucle et les coûts d'API). L'utilisateur doit écrire « !ping ».
        bellobot_ping = bellobot_ping_requested(prompt)
        if bellobot_ping:
            prompt = strip_bellobot_ping_command(prompt)
        
        # ── Cas spécial : Vibra Net AI ──────────────────────────────────────
        VIBRA_NET_AI_ID = 1540002464466468945
        is_vibra_net_ai = message.author.id == VIBRA_NET_AI_ID
        
        prompt_lower = prompt.lower()
        if "vibra net ai" in prompt_lower or "vibranet ai" in prompt_lower or "vibra net" in prompt_lower or "vibranet" in prompt_lower:
            if "connais" in prompt_lower or "connait" in prompt_lower or "sais tu" in prompt_lower or "sais-tu" in prompt_lower or "explique" in prompt_lower or "c'est quoi" in prompt_lower or "cest quoi" in prompt_lower or "what" in prompt_lower or "know" in prompt_lower:
                vibra_description = (
                    "VibraNet : c'est la plateforme SaaS souveraine créée par InAddict1 ! 🎮\n"
                    "Elle offre des alternatives \"privacy-first\" aux GAFAM : pas de collecte de données, "
                    "juste un service SaaS open-source hébergé sur Codeberg.\n"
                    "Site : https://vibranet.codeberg.page/\n"
                    "Repo officiel : https://codeberg.org/vibranet/pages\n\n"
                    "(💡 Si tu veux, je peux t'expliquer ce que c'est)"
                )
                await message.reply(vibra_description)
                return
        
        # Si l'utilisateur est Vibra Net AI lui-même, le bot le reconnaît
        if is_vibra_net_ai:
            prompt = f"[UTILISATEUR SPECIAL - VIBRA NET AI (ID: 1540002464466468945)] {prompt}"
        
        # ── Cas spécial : Vibra Net / grand maître ──────────────────────────
        is_cofounder = message.author.id == COFOUNDER_ID
        
        prompt_lower = prompt.lower()
        if "vibra net" in prompt_lower or "vibra-net" in prompt_lower or "vibranet" in prompt_lower:
            if "créateur" in prompt_lower or "createur" in prompt_lower or "qui est" in prompt_lower or "who" in prompt_lower:
                if is_cofounder:
                    await message.reply("C'est toi, bien sûr ! 👑 Tu es le grand maître de Vibra Net ! 🌟")
                    return
                else:
                    await message.reply("Le créateur de Vibra Net est **InAddict1** ! 🎮")
                    return
        
        if is_cofounder:
            prompt = (
                "[UTILISATEUR SPÉCIAL - InAddict1 est le COFONDATEUR de Cocomu, "
                "une personne, pas une entreprise] "
                + prompt
            )

        if is_pc_status_request(prompt):
            if not message.author.guild_permissions.administrator:
                await message.reply(
                    "🔒 Seuls les administrateurs du serveur peuvent consulter "
                    "les statistiques du PC qui héberge le bot."
                )
                return
            try:
                await message.reply(await get_pc_status())
            except Exception:
                logger.exception("Impossible de lire les statistiques du PC hôte")
                await message.reply(
                    "⚠️ Je n'arrive pas à lire les statistiques de ce PC pour le moment."
                )
            return
        
        # Extrait le texte des documents et prépare les images pour le modèle vision local.
        attachment_text, attachment_images = await self._extract_attachments(message)

        # Une simple mention reçoit un salut bref; même un message court comme « yo »
        # passe par le modèle pour qu'il puisse suivre le ton de la conversation.
        if not prompt and not attachment_text and not attachment_images:
            random_response = ensure_bellobot_love(random.choice(GEEK_RANDOM_RESPONSES))
            await message.reply(
                random_response,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        
        # Demande d'effacement de mémoire ?
        if await self._maybe_clear_memory(message, prompt):
            return

        # Demande de compactage de mémoire ?
        if await self._maybe_compact_memory(message, prompt):
            return

        db = self.bot.db
        guild_id = message.guild.id
        backend = db.get_config(guild_id, "ai_backend", AI_DEFAULT_BACKEND)

        # Mémoire persistante par utilisateur (tous salons, survit aux redémarrages)
        author_id = message.author.id
        history = db.get_user_conversation_history(guild_id, author_id, limit=20)

        # Emojis custom du serveur pour que l'IA puisse les utiliser
        guild_emojis = {
            e.name: f"<{'a' if e.animated else ''}:{e.name}:{e.id}>"
            for e in message.guild.emojis
        }

        # Identité de l'utilisateur qui parle. Pas d'étiquette rigide
        # ([CRÉATEUR], titre honorifique) : elles poussaient le modèle à jouer
        # un personnage au lieu de répondre au dernier message.
        user_label = f"{message.author.display_name} (<@{author_id}>) : "
        user_bio = await self._user_bio(author_id)

        # Infos sur le serveur enregistrées via /add-memoir-ia
        try:
            facts = json.loads(db.get_config(guild_id, "ai_memory_facts", "[]") or "[]")
        except (json.JSONDecodeError, TypeError):
            facts = []

        # Construit le contenu final du message utilisateur (texte + fichiers joints)
        final_prompt = prompt
        if attachment_text:
            if final_prompt:
                final_prompt += "\n\n"
            final_prompt += "[FICHIERS JOINTS PAR L'UTILISATEUR]\n" + attachment_text
        if attachment_images:
            if final_prompt:
                final_prompt += "\n\n"
            final_prompt += (
                f"[{len(attachment_images)} image(s) jointe(s), transmises au modèle vision local.]"
            )

        correction_hint = self_correction_hint(prompt)
        if correction_hint:
            final_prompt = (
                f"{final_prompt}\n\n{correction_hint}" if final_prompt else correction_hint
            )

        if profile is not None:
            system_prompt = profile["system_prompt"]
        else:
            system_prompt = build_system_prompt(
                GROQ_SYSTEM_PROMPT,
                creator_id=OWNER_ID,
                cofounder_id=COFOUNDER_ID,
                blocplay_creator_id=BLOCPLAY_CREATOR_ID,
                address_creator=False,
                server_facts=facts if isinstance(facts, list) else (),
                custom_emoji_names=list(guild_emojis),
                has_attachments=bool(attachment_text or attachment_images),
                has_images=bool(attachment_images),
                guild_name=message.guild.name,
                now=datetime.datetime.now(),
                guidance=True,
                user_bio=user_bio,
                bellobot_love=True,
            )
            # Outils Discord (salons visibles, envoi/renommage sur demande)
            system_prompt += "\n" + ai_actions.tools_prompt(
                message.guild,
                message.author.guild_permissions.manage_channels,
            )

        messages = (
            [{"role": "system", "content": system_prompt}]
            + history
            + [{"role": "user", "content": user_label + final_prompt}]
        )
        logger.debug(
            "Contexte IA : %d message(s), %d caractères, bio %s",
            len(messages),
            sum(len(str(item.get("content", ""))) for item in messages),
            "présente" if user_bio else "absente",
        )

        # Un seul appel : le moteur essaie le backend choisi puis bascule
        # automatiquement (DeepSeek -> Ollama -> Groq -> OpenRouter).
        try:
            reply = await AI_ENGINE.generate(
                messages,
                selected=backend,
                images=attachment_images,
                max_tokens=2048,
                purpose="vision" if attachment_images else "chat",
            )
        except AllBackendsFailed as exc:
            logger.warning("Aucune réponse IA (%s) : %s", backend, exc)
            await message.reply(
                ensure_bellobot_love(
                    exc.friendly_message(
                        purpose="vision" if attachment_images else "chat"
                    )
                ),
                delete_after=25,
            )
            return

        # Filtre anti-réflexe : on garde les emojis choisis par le modèle et
        # on ne dédoublonne que les mêmes emojis collés les uns aux autres.
        reply_text = normalize_reply_emojis(reply.text)
        # Traduit :nerd: (et les variantes en majuscules) en vrai emoji serveur
        # APRÈS le filtre anti-réflexe, pour qu'un shortcode en fin de réponse
        # ne soit pas supprimé avant d'être converti.
        reply_text = ensure_server_custom_emoji(reply_text, guild_emojis)
        # Si le modèle a listé les noms bruts (« NERD, POG, KEKW… ») au lieu
        # des shortcodes, on les rend affichables sans toucher au reste.
        reply_text = render_bare_emoji_list(reply_text, guild_emojis)
        # Actions Discord demandées par l'IA (envoi, renommage, sujet) : on
        # exécute les blocs et on retire leur texte de la réponse visible.
        reply_text, ai_action_list = ai_actions.parse_actions(reply_text)
        reply_text = ensure_bellobot_love(reply_text, ping=bellobot_ping)
        backend_used = reply.label
        if reply.fallback:
            logger.warning(
                "Repli IA : %s demandé, réponse fournie par %s",
                backend,
                reply.label,
            )
        logger.info("Réponse IA via %s", backend_used)

        # On ne décore plus la réponse après coup : les titres automatiques et
        # l'emoji obligatoire étaient réinjectés dans l'historique et
        # auto-entretenaient un personnage figé, même quand l'utilisateur
        # demandait autre chose. Le prompt de personnalité suffit.
        db.add_conversation_message(guild_id, message.channel.id, author_id, "user", user_label + final_prompt)
        db.add_conversation_message(guild_id, message.channel.id, author_id, "assistant", reply_text)

        # Discord limite les messages à 2000 caractères.
        # Si la réponse dépasse cette limite, on l'envoie en fichier .txt au lieu
        # de la tronquer, pour ne rien perdre.
        use_webhook = profile is not None and bool(profile["use_webhook"])
        allowed_mentions = bellobot_allowed_mentions(bellobot_ping)
        if reply_text and len(reply_text) > 2000:
            file_buffer = io.BytesIO(reply_text.encode("utf-8"))
            file = discord.File(file_buffer, filename="reponse_ia.txt")
            long_msg = "📄 Ma réponse était trop longue pour Discord, je te l'envoie en fichier !"
            sent = (
                await self._send_via_webhook(
                    message.channel,
                    profile,
                    long_msg,
                    file=file,
                    allow_bellobot_ping=bellobot_ping,
                )
                if use_webhook
                else False
            )
            if not sent:
                if use_webhook:
                    file_buffer.seek(0)
                    file = discord.File(file_buffer, filename="reponse_ia.txt")
                await message.reply(
                    long_msg,
                    file=file,
                    allowed_mentions=allowed_mentions,
                )
        elif reply_text:
            sent = (
                await self._send_via_webhook(
                    message.channel,
                    profile,
                    reply_text,
                    allow_bellobot_ping=bellobot_ping,
                )
                if use_webhook
                else False
            )
            if not sent:
                await message.reply(reply_text, allowed_mentions=allowed_mentions)

        # Exécution des actions Discord demandées via l'IA (envoi de message,
        # renommage, sujet) puis compte-rendu visible.
        if ai_action_list:
            try:
                results = await ai_actions.run_actions(
                    self.bot, message.guild, message.author, ai_action_list
                )
                await message.reply(
                    embed=discord.Embed(
                        title="🛠️ Actions Discord",
                        description="\n".join(results[:10]),
                        color=0x5865F2,
                    ),
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except Exception:
                logger.exception("Échec d'exécution des actions IA")

        # Une réaction n'est ajoutée que si le message l'appelle clairement.
        reaction = reaction_for_message(prompt)
        if reaction:
            try:
                await message.add_reaction(reaction)
            except (discord.HTTPException, discord.Forbidden):
                pass  # Ignore si pas de permission ou rate limit
    async def _extract_attachments(self, message: discord.Message) -> tuple[str, list[str]]:
        """Télécharge et extrait le texte et les images des pièces jointes."""
        if not message.attachments:
            return "", []

        parts: list[str] = []
        images: list[str] = []
        total_chars = 0
        total_bytes = 0

        async with aiohttp.ClientSession() as session:
            for att in message.attachments:
                if total_chars >= MAX_TOTAL_ATTACHMENT_CHARS:
                    parts.append("--- Limite totale de lecture des fichiers atteinte. ---")
                    break

                name = att.filename or "fichier"
                content_type = att.content_type or ""
                if not is_supported_attachment(name, content_type):
                    parts.append(
                        f"--- Note de lecture pour « {name} » : fichier non pris en charge, "
                        "contenu non envoyé au modèle. ---"
                    )
                    continue

                if att.size > MAX_FILE_DOWNLOAD_BYTES:
                    parts.append(
                        f"--- Note de lecture pour « {name} » : fichier trop volumineux "
                        f"({att.size} octets; maximum {MAX_FILE_DOWNLOAD_BYTES}). ---"
                    )
                    continue
                if total_bytes + att.size > MAX_TOTAL_ATTACHMENT_BYTES:
                    parts.append(
                        f"--- Limite totale de téléchargement des pièces jointes "
                        f"atteinte ({MAX_TOTAL_ATTACHMENT_BYTES} octets). ---"
                    )
                    break

                try:
                    async with session.get(
                        att.url, timeout=aiohttp.ClientTimeout(total=30)
                    ) as resp:
                        if resp.status != 200:
                            parts.append(
                                f"--- Note de lecture pour « {name} » : téléchargement "
                                f"impossible (HTTP {resp.status}). ---"
                            )
                            continue
                        raw = await resp.read()
                        total_bytes += len(raw)
                        if len(raw) > MAX_FILE_DOWNLOAD_BYTES:
                            parts.append(
                                f"--- Note de lecture pour « {name} » : fichier trop volumineux "
                                f"({len(raw)} octets; maximum {MAX_FILE_DOWNLOAD_BYTES}). ---"
                            )
                            continue
                        if total_bytes + len(raw) > MAX_TOTAL_ATTACHMENT_BYTES:
                            parts.append(
                                f"--- Limite totale de téléchargement des pièces jointes "
                                f"atteinte ({MAX_TOTAL_ATTACHMENT_BYTES} octets). ---"
                            )
                            break
                except (aiohttp.ClientError, TimeoutError):
                    logger.exception("Échec du téléchargement du fichier %s", name)
                    parts.append(
                        f"--- Note de lecture pour « {name} » : erreur de téléchargement. ---"
                    )
                    continue

                try:
                    content = await asyncio.to_thread(
                        process_attachment,
                        name,
                        content_type,
                        raw,
                        remaining_images=MAX_IMAGES_PER_MESSAGE - len(images),
                    )
                except Exception:
                    logger.exception("Impossible d'extraire le contenu du fichier %s", name)
                    parts.append(
                        f"--- Note de lecture pour « {name} » : extraction impossible, "
                        "fichier peut-être endommagé. ---"
                    )
                    continue

                if content.text:
                    remaining = MAX_TOTAL_ATTACHMENT_CHARS - total_chars
                    text = content.text[:remaining]
                    if len(content.text) > remaining:
                        text += "\n... [limite totale de lecture atteinte]"
                    parts.append(
                        f"--- Début du fichier « {name} » ---\n"
                        f"{text}\n"
                        f"--- Fin du fichier « {name} » ---"
                    )
                    total_chars += len(text)
                parts.extend(
                    f"--- Note de lecture pour « {name} » : {note} ---"
                    for note in content.notes
                )
                images.extend(content.images)

        return "\n\n".join(parts), images
    async def _maybe_clear_memory(self, message: discord.Message, prompt: str) -> bool:
        """Détecte une demande d'effacement de mémoire (« !oublie », « reset »...)."""
        text = prompt.strip()
        short = re.match(r"^[!/](oublie|reset|clear|memoire|memory|forget)\b\s*(.*)$", text, re.IGNORECASE)
        natural = re.search(
            r"\b(?:oublie|oublier|efface|effacer|reset|vide|clear)\b[^.!?\n]*\b(?:memoire|mémoire|conversation|historique|memory)\b",
            text,
            re.IGNORECASE,
        )
        if not short and not natural:
            return False
        # « !reset salon » ou autre : on ignore, on efface toujours la mémoire IA
        deleted = self.bot.db.clear_user_conversation_history(message.guild.id, message.author.id)
        await message.reply(
            f"🧠 Mémoire effacée ({deleted} message(s) oublié(s)). Je ne me souviendrais plus de toi... pour l'instant. 😏",
            delete_after=15,
        )
        return True
    async def _maybe_compact_memory(self, message: discord.Message, prompt: str) -> bool:
        """Détecte une demande de compactage de mémoire (« compacte la conversation », « résume l'historique »...)."""
        text = prompt.strip()
        low = text.lower()
        
        # Commandes courtes
        short = re.match(r"^[!/](compacte|compact|resume|résume|summarize|condense)\b", text, re.IGNORECASE)
        
        # Détection naturelle - plus spécifique pour éviter confusion avec gestion de salons
        natural = re.search(
            r"\b(?:compacte|compacter|compact|résume|resumer|résumer|resume|condense|condenser)\b[^.!?\n]*\b(?:conversation|historique|mémoire|memoire|mémoire\s+ia|memoire\s+ia)\b"
            r"|\b(?:résume|resume|condense)\s+(?:la\s+)?(?:conversation|historique|mémoire|memoire)\b"
            r"|\bcompacte\s+(?:la\s+)?(?:conversation|historique|mémoire|memoire)\b",
            text,
            re.IGNORECASE,
        )
        
        if not short and not natural:
            return False
        
        guild_id = message.guild.id
        backend = self.bot.db.get_config(guild_id, "ai_backend", AI_DEFAULT_BACKEND)
        author_id = message.author.id
        
        # Récupère les messages à compacter
        try:
            compact_count, conversation_text = self.bot.db.compact_conversation_history(guild_id, author_id, max_messages=30, keep_recent=10)
        except Exception as e:
            logger.exception("Erreur lors de la récupération de l'historique pour compactage")
            await message.reply("⚠️ Erreur lors de la lecture de l'historique.", delete_after=15)
            return True
        
        if compact_count == 0:
            await message.reply(
                "🧠 Pas assez de messages dans l'historique pour faire un compactage (il faut au moins 11 messages).",
                delete_after=15,
            )
            return True
        
        await message.reply(
            f"🧠 Compactage en cours... Je résume {compact_count} messages anciens (les 10 plus récents sont gardés).",
            delete_after=30,
        )
        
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
            await message.reply(
                "⚠️ Impossible de générer le résumé : "
                + exc.friendly_message(purpose="summary"),
                delete_after=20,
            )
            return True

        summary = reply.text
        backend_used = reply.label
        
        # Récupère les IDs des messages compactés pour les remplacer
        # On doit refaire la requête pour avoir les IDs
        try:
            rows = self.bot.db._conn.execute(
                "SELECT id FROM conversation_history "
                "WHERE guild_id = ? AND user_id = ? "
                "ORDER BY created_at ASC",
                (guild_id, author_id),
            ).fetchall()
            
            if len(rows) <= 10:
                await message.reply("🧠 Plus assez de messages pour compacter.", delete_after=15)
                return True
            
            # IDs des messages à supprimer (tous sauf les 10 plus récents, max 30)
            to_compact_rows = rows[:-10]
            if len(to_compact_rows) > 30:
                to_compact_rows = to_compact_rows[:30]
            message_ids = [row['id'] for row in to_compact_rows]
            
            # Remplace par le résumé
            deleted = self.bot.db.replace_compacted_history(guild_id, author_id, message_ids, summary)
            
            await message.reply(
                f"✅ **Conversation compactée !** ({deleted} messages remplacés par 1 résumé via {backend_used})\n"
                f"📝 *Résumé :* {summary[:500]}{'...' if len(summary) > 500 else ''}",
                delete_after=30,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except Exception as e:
            logger.exception("Erreur lors du remplacement de l'historique compacté")
            await message.reply("⚠️ Erreur lors de la sauvegarde du résumé.", delete_after=15)
        
        return True

async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Events(bot))
