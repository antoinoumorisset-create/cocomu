"""Outils Discord pour l'IA : voir les salons, y écrire, les modifier.

Le moteur IA ne supporte pas les appels d'outils natifs : on utilise un
protocole en texte. Le prompt système annonce les salons disponibles et le
format des blocs d'action ; quand l'utilisateur demande explicitement une
action (« va dire bonjour dans #general », « renomme ce salon »), l'IA insère
des blocs dans sa réponse, qui sont ensuite exécutés par le bot :

    [[ENVOI:<salon_id>]]message à poster[[/ENVOI]]
    [[RENOMMER:<salon_id>]]nouveau nom[[/RENOMMER]]
    [[SUJET:<salon_id>]]nouveau sujet[[/SUJET]]
    [[SUPPRIMER:<salon_id>]][[/SUPPRIMER]]
    [[CREER]]nom-du-nouveau-salon[[/CREER]]

Les blocs sont retirés de la réponse visible. Sécurité :
- l'envoi de message est toujours possible (l'IA ne fait que là où on le lui
  demande, et le bot reste soumis à ses propres permissions Discord) ;
- renommer un salon, changer son sujet, en créer ou en supprimer exige que la
  personne à l'origine de la demande ait la permission « Gérer les salons »
  (ou soit le créateur). La suppression est définitive : l'IA doit confirmer
  que la personne le veut vraiment avant de l'utiliser.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass

import discord

from cogs.ai_personality import (
    ensure_bellobot_love,
    ensure_server_custom_emoji,
    render_bare_emoji_list,
)

logger = logging.getLogger("bot.ai_actions")

MAX_ACTIONS_PER_REPLY = 5
MAX_CHANNELS_IN_PROMPT = 80
MAX_ACTION_TEXT = 1500

_ACTION_RE = re.compile(
    r"\[\[(ENVOI|RENOMMER|SUJET):(\d+)\]\](.*?)\[\[/\1\]\]"
    r"|\[\[(SUPPRIMER):(\d+)\]\]\[\[/SUPPRIMER\]\]"
    r"|\[\[(CREER)\]\](.*?)\[\[/CREER\]\]",
    re.DOTALL,
)


@dataclass
class AiAction:
    kind: str  # ENVOI, RENOMMER, SUJET, SUPPRIMER, CREER
    channel_id: int
    payload: str


def _resolve_channel(guild: discord.Guild, channel_id: int):
    channel = guild.get_channel_or_thread(channel_id)
    if isinstance(channel, (discord.TextChannel, discord.Thread)):
        return channel
    return None


def tools_prompt(guild: discord.Guild | None, can_manage: bool) -> str:
    """Section du prompt système décrivant les salons et le protocole d'actions."""
    if guild is None:
        return ""
    lines = []
    for channel in guild.text_channels[:MAX_CHANNELS_IN_PROMPT]:
        category = f" [{channel.category.name}]" if channel.category else ""
        lines.append(f"- #{channel.name} — ID {channel.id}{category}")
    channel_list = "\n".join(lines) or "- (aucun salon texte)"
    manage_note = ""
    if not can_manage:
        manage_note = (
            " Attention : la personne qui te parle n'a pas la permission "
            "« Gérer les salons », donc tu ne peux PAS utiliser RENOMMER, SUJET, "
            "SUPPRIMER ni CREER pour elle — propose-lui de demander à un admin."
        )
    return (
        "\n## Outils Discord (SEULEMENT si on te le demande explicitement)\n"
        "Tu peux agir sur les salons du serveur en insérant dans ta réponse des "
        "blocs d'action. N'utilise ces outils QUE si l'utilisateur te le demande "
        "clairement (envoyer un message dans un salon, renommer un salon, changer "
        "son sujet). N'invente jamais d'ID : utilise uniquement ceux de la liste "
        "ci-dessous. Les blocs sont invisibles pour l'utilisateur une fois exécutés.\n"
        "Formats exacts :\n"
        "- [[ENVOI:ID_SALON]]message à poster dans ce salon[[/ENVOI]]\n"
        "- [[RENOMMER:ID_SALON]]nouveau nom du salon[[/RENOMMER]]\n"
        "- [[SUJET:ID_SALON]]nouveau sujet du salon[[/SUJET]]\n"
        "- [[SUPPRIMER:ID_SALON]][[/SUPPRIMER]] (DÉFINITIF : uniquement si la "
        "personne l'a clairement demandé et confirmé)\n"
        "- [[CREER]]nom-du-nouveau-salon[[/CREER]]\n"
        f"Salons disponibles :\n{channel_list}\n"
        "RENOMMER, SUJET, SUPPRIMER et CREER ne fonctionnent que si la personne "
        "qui te parle a la permission « Gérer les salons »." + manage_note
    )


def parse_actions(text: str) -> tuple[str, list[AiAction]]:
    """Extrait les blocs d'action d'une réponse IA (max 5)."""
    actions: list[AiAction] = []

    def _capture(match: re.Match[str]) -> str:
        if len(actions) >= MAX_ACTIONS_PER_REPLY:
            return ""  # bloc excédentaire supprimé
        kind = match.group(1) or match.group(4) or match.group(6)
        if kind == "SUPPRIMER":
            actions.append(AiAction(kind, int(match.group(5)), ""))
            return ""
        if kind == "CREER":
            actions.append(AiAction(kind, 0, (match.group(7) or "").strip()[:100]))
            return ""
        actions.append(
            AiAction(
                kind=kind,
                channel_id=int(match.group(2)),
                payload=match.group(3).strip()[:MAX_ACTION_TEXT],
            )
        )
        return ""

    cleaned = _ACTION_RE.sub(_capture, text)
    return cleaned.strip(), actions


def _can_manage(actor: discord.Member | discord.User | None) -> bool:
    from config import OWNER_ID

    if actor is None:
        return False
    if actor.id == OWNER_ID:
        return True
    if isinstance(actor, discord.Member):
        return actor.guild_permissions.manage_channels
    return False


async def run_actions(
    bot,
    guild: discord.Guild,
    actor: discord.Member | discord.User | None,
    actions: list[AiAction],
) -> list[str]:
    """Exécute les actions demandées. Renvoie une ligne de résultat par action."""
    results: list[str] = []
    can_manage = _can_manage(actor)
    guild_emojis = {
        emoji.name: f"<{'a' if emoji.animated else ''}:{emoji.name}:{emoji.id}>"
        for emoji in guild.emojis
    }
    for action in actions:
        channel = _resolve_channel(guild, action.channel_id)
        if channel is None:
            results.append(f"❌ Salon {action.channel_id} introuvable.")
            continue
        label = channel.mention
        try:
            if action.kind == "ENVOI":
                payload = ensure_server_custom_emoji(action.payload, guild_emojis)
                payload = render_bare_emoji_list(payload, guild_emojis)
                payload = ensure_bellobot_love(payload)
                if not payload:
                    results.append(f"❌ Message vide pour {label}.")
                    continue
                await channel.send(
                    payload,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                results.append(f"📨 Message envoyé dans {label}.")
            elif action.kind == "RENOMMER":
                if not can_manage:
                    results.append(
                        f"⛔ Renommage de {label} refusé : permission « Gérer les salons » requise."
                    )
                    continue
                name = discord.utils.escape_markdown(action.payload[:100])
                await channel.edit(name=name, reason=f"Demande IA de {actor}")
                results.append(f"✏️ Salon {label} renommé « {name} ».")
            elif action.kind == "SUJET":
                if not can_manage:
                    results.append(
                        f"⛔ Sujet de {label} refusé : permission « Gérer les salons » requise."
                    )
                    continue
                await channel.edit(topic=action.payload[:1024], reason=f"Demande IA de {actor}")
                results.append(f"📋 Sujet de {label} mis à jour.")
            elif action.kind == "SUPPRIMER":
                if not can_manage:
                    results.append(
                        f"⛔ Suppression de {label} refusée : permission « Gérer les salons » requise."
                    )
                    continue
                name = channel.name
                await channel.delete(reason=f"Demande IA de {actor}")
                results.append(f"🗑️ Salon « {name} » supprimé (définitif).")
            elif action.kind == "CREER":
                if not can_manage:
                    results.append(
                        "⛔ Création de salon refusée : permission « Gérer les salons » requise."
                    )
                    continue
                name = action.payload.strip().lower().replace(" ", "-")[:100]
                name = re.sub(r"[^a-z0-9\-_]", "", name).strip("-")
                if not name:
                    results.append("❌ Nom de salon invalide pour la création.")
                    continue
                new_channel = await guild.create_text_channel(
                    name, reason=f"Demande IA de {actor}"
                )
                results.append(f"✨ Salon <#{new_channel.id}> créé.")
            else:
                results.append(f"❌ Action inconnue : {action.kind}.")
        except discord.Forbidden:
            results.append(f"⛔ Discord a refusé l'action sur {label} (permissions du bot).")
        except discord.HTTPException as exc:
            results.append(f"❌ Erreur Discord sur {label} : {exc}")
    logger.info("Actions IA exécutées : %d/%d ok sur %s", len(results), len(actions), guild.id)
    return results
