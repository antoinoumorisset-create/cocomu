"""Serveur web — dashboard complet du bot Discord.

Le dashboard permet de piloter toutes les fonctionnalités du bot :
modération, automod, anti-raid, logs, signalements, tickets, communauté,
XP/quêtes, bump, réseau, IA, messages, rappels, radio, giveaways, etc.

Sécurité :
- connexion Discord OAuth2 (scope ``identify guilds``) ;
- accès local automatique possible depuis la machine du bot ;
- CSRF obligatoire sur toutes les requêtes d'écriture ;
- aucun secret (token, clés API) n'est envoyé au navigateur ;
- seules les clés de configuration explicitement autorisées sont exposées.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import os
import random
import re
import secrets
import sys
import time
from html import escape
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlencode

import aiohttp
import discord
from aiohttp import web

import config as cfg
import emergency
from config import OWNER_ID
from voice_diagnostics import (
    ensure_voice_support,
    explain_voice_error,
    ffmpeg_executable,
)

try:
    from cogs.community import build_giveaway_embed as _community_giveaway_embed
    from cogs.community import parse_giveaway_duration as _community_giveaway_duration
except Exception:  # pragma: no cover - dépend des cogs chargés
    _community_giveaway_embed = None
    _community_giveaway_duration = None

logger = logging.getLogger("bot.webserver")

# Noms résolus une fois pour l'onglet Bump (serveurs quittés / membres absents).
_MINI_BUMP_GUILD_NAMES: dict[str, str] = {}
_MINI_BUMP_USER_NAMES: dict[str, str] = {}

DASHBOARD_DIR = Path(__file__).resolve().parent / "dashboard"
SITE_DIR = Path(__file__).resolve().parent / "site"
SESSION_COOKIE = "dashboard_session"
CSRF_COOKIE = "dashboard_csrf"
SESSION_LIFETIME = 8 * 60 * 60

# Clés de configuration exposées au dashboard. Toute autre clé est refusée.
CONFIG_FIELDS: dict[str, dict[str, str]] = {
    "ai_channel": {"label": "Salon IA", "type": "channel"},
    "admin_ai_channel": {"label": "Salon IA administrateur", "type": "channel"},
    "ai_backend": {"label": "Backend IA", "type": "text"},
    "welcome_channel": {"label": "Salon de bienvenue", "type": "channel"},
    "welcome_message": {"label": "Message de bienvenue", "type": "textarea"},
    "suggestion_channel": {"label": "Salon des suggestions", "type": "channel"},
    "ticket_panel_channel": {"label": "Salon du panneau tickets", "type": "channel"},
    "ticket_category": {"label": "Catégorie des tickets", "type": "channel"},
    "mod_log_channel": {"label": "Salon des logs de modération", "type": "channel"},
    "level_up_channel": {"label": "Salon des passages de niveau", "type": "channel"},
    "hourly_ranking_enabled": {"label": "Classement horaire activé", "type": "bool"},
    "hourly_ranking_channel_id": {"label": "Salon du classement horaire", "type": "channel"},
    "global_channel": {"label": "Salon inter-serveur", "type": "channel"},
    "auto_repost_channel": {"label": "Salon auto-repost", "type": "channel"},
    "auto_repost_ignore_cmds": {"label": "Auto-repost : ignorer les commandes", "type": "bool"},
    "antispam_enabled": {"label": "Anti-spam activé", "type": "bool"},
    "antispam_action": {"label": "Action anti-spam", "type": "text"},
    "antispam_max_messages": {"label": "Anti-spam : messages maximum", "type": "number"},
    "antispam_repeat": {"label": "Anti-spam : répétitions maximum", "type": "number"},
    "raid_mode": {"label": "Mode anti-raid", "type": "bool"},
    "xp_enabled": {"label": "XP activé", "type": "bool"},
    "network_code": {"label": "Code du réseau", "type": "text"},
    "bump_channel": {"label": "Salon de bump", "type": "channel"},
    "bump_message": {"label": "Message de bump", "type": "textarea"},
    "bump_mention_role_id": {"label": "Rôle mentionné pour le bump", "type": "role"},
    "bump_cooldown_seconds": {"label": "Cooldown de bump (secondes)", "type": "number"},
    "combat_channel": {"label": "Salon des combats", "type": "channel"},
    "combat_reminder_channel": {"label": "Salon des rappels de combat", "type": "channel"},
    "reflex_channel": {"label": "Salon des réflexes", "type": "channel"},
    "reflex_default_mode": {"label": "Mode réflexe par défaut", "type": "text"},
    "reflex_delay_min": {"label": "Réflexe : délai minimum", "type": "number"},
    "reflex_delay_max": {"label": "Réflexe : délai maximum", "type": "number"},
    "mod_role": {"label": "Rôle modérateur", "type": "role"},
    "allowed_role_ids": {"label": "Rôles autorisés", "type": "text"},
}

LOG_EVENT_TYPES = {
    "mod": "Modération",
    "message": "Messages",
    "member": "Membres",
    "voice": "Vocal",
    "server": "Serveur",
    "automod": "Automodération",
    "antiraid": "Anti-raid",
    "report": "Signalements",
    "ticket": "Tickets",
    "giveaway": "Giveaways",
    "role": "Rôles",
    "channel": "Salons",
}

AUTOMOD_RULE_TYPES = ["invites", "links", "words", "spam", "mentions", "caps", "repeats", "bypass"]
AUTOMOD_ACTIONS = ["delete", "warn", "timeout", "kick", "log"]

RADIOS = {
    "Fun Radio": "http://icecast.funradio.fr/fun-1-44-128",
    "NRJ": "http://cdn.nrjaudio.fm/audio1/fr/30001/mp3_128.mp3",
    "Voltage": "http://start-voltage.ice.infomaniak.ch/start-voltage-high.mp3",
    "Europe 2": "http://europe2.lmn.fm/europe2.mp3",
    "RTL": "http://streaming.radio.rtl.fr/rtl-1-44-128",
    "Skyrock": "http://icecast.skyrock.net/s/natio_mp3_128k",
}


def _json_error(message: str, status: int = 400) -> web.Response:
    return web.json_response({"error": message}, status=status)


def _mini_room_name(value: Any, index: int) -> str:
    """Pseudo lisible et borné pour le chat collectif."""
    name = " ".join(str(value or "").split())[:24]
    return name or f"Invité {index}"


def _mini_room_text(value: Any) -> str:
    """Texte d'un message du salon, sans HTML injectable."""
    lines = [line.strip() for line in str(value or "").splitlines()]
    return "\n".join(line for line in lines if line)[:2000]


def _invite_code(value: Any) -> str:
    match = re.search(r"(?:discord\.gg/|discord\.com/invite/)([A-Za-z0-9_-]+)", str(value or ""))
    return match.group(1) if match else ""


def _mini_bump_active(bot: Any) -> bool:
    """Vrai quand le cog Bump est chargé dans le bot en cours."""
    try:
        return (
            bot.get_cog("Bump") is not None
            or "cogs.bump" in getattr(bot, "extensions", {})
        )
    except Exception:
        return False


def _as_dict(row: Any) -> dict[str, Any]:
    """Convertit une sqlite3.Row, un dict ou un objet en dictionnaire JSON."""
    if row is None:
        return {}
    if isinstance(row, dict):
        return {str(key): _safe_value(value) for key, value in row.items()}
    if hasattr(row, "keys"):
        try:
            return {str(key): _safe_value(row[key]) for key in row.keys()}
        except Exception:
            pass
    return {}


def _safe_value(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, (list, tuple, set)):
        return [_safe_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _safe_value(item) for key, item in value.items()}
    if hasattr(value, "keys"):
        return _as_dict(value)
    return str(value)


def _rows(rows: Any) -> list[dict[str, Any]]:
    try:
        return [_as_dict(row) for row in (rows or [])]
    except Exception:
        return []


async def _db_fetchall(conn: Any, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    """Exécute une requête SQLite dans un thread : jamais sur la boucle du bot.

    Une requête synchrone dans un handler aiohttp bloque toute la boucle
    d'événements — donc aussi les réponses Discord — pendant son exécution.
    """
    if conn is None:
        return []

    def _run() -> list[Any]:
        return conn.execute(sql, params).fetchall()

    try:
        return list(await asyncio.to_thread(_run))
    except Exception:
        return []


async def _db_fetchone(conn: Any, sql: str, params: tuple = ()) -> Any:
    if conn is None:
        return None

    def _run() -> Any:
        return conn.execute(sql, params).fetchone()

    try:
        return await asyncio.to_thread(_run)
    except Exception:
        return None


def _field(data: Any, key: str, default: Any = None) -> Any:
    if data is None:
        return default
    try:
        return data[key]
    except (KeyError, IndexError, TypeError):
        pass
    if isinstance(data, dict):
        return data.get(key, default)
    return getattr(data, key, default)


class WebServer:
    """Serveur web intégré au bot."""

    def __init__(self, bot, host: str = "127.0.0.1", port: int = 8080) -> None:
        self.bot = bot
        self.host = host
        self.port = port
        self.oauth_client_id = os.getenv("DASHBOARD_DISCORD_CLIENT_ID", "")
        self.oauth_client_secret = os.getenv("DASHBOARD_DISCORD_CLIENT_SECRET", "")
        self.oauth_redirect_uri = os.getenv("DASHBOARD_DISCORD_REDIRECT_URI", "")
        self.dashboard_owner_id = os.getenv("DASHBOARD_OWNER_DISCORD_ID", "")
        self.local_access = os.getenv("DASHBOARD_LOCAL_ACCESS", "true").lower() != "false"
        self._oauth_states: dict[str, float] = {}
        self._sessions: dict[str, dict[str, Any]] = {}
        self._local_csrf = secrets.token_urlsafe(32)
        # Chat public du mini-site : fenêtre glissante par adresse IP.
        self._chat_windows: dict[str, tuple[float, int, float]] = {}
        # Chat collectif : UN seul salon global pour tous les visiteurs du site.
        self._room_clients: dict[str, web.WebSocketResponse] = {}
        self._room_names: dict[str, str] = {}
        self._room_history: list[dict[str, Any]] = []
        self._room_seq = 0
        self.app = web.Application(middlewares=[self._auth_middleware])
        self.runner: Optional[web.AppRunner] = None
        self._setup_routes()

    # ─────────────────────────────────────────────────────────────────────
    # Routes et middlewares
    # ─────────────────────────────────────────────────────────────────────
    def _setup_routes(self) -> None:
        self.app.router.add_get("/", self._handle_index)
        self.app.router.add_get("/auth/login", self._handle_auth_login)
        self.app.router.add_get("/auth/callback", self._handle_auth_callback)
        self.app.router.add_post("/auth/logout", self._handle_auth_logout)
        self.app.router.add_get("/api/status", self._handle_status)
        self.app.router.add_get("/api/guilds", self._handle_guilds)
        self.app.router.add_get("/api/dashboard", self._handle_dashboard_data)
        self.app.router.add_get("/api/warnings", self._handle_warnings)
        self.app.router.add_get("/api/audit", self._handle_audit)
        self.app.router.add_get("/api/reports", self._handle_reports)
        self.app.router.add_get("/api/cases", self._handle_cases)
        self.app.router.add_get("/api/tickets", self._handle_tickets)
        self.app.router.add_get("/api/giveaways", self._handle_giveaways)
        self.app.router.add_get("/api/reminders", self._handle_reminders)
        self.app.router.add_get("/api/leaderboard", self._handle_leaderboard)
        self.app.router.add_post("/api/send", self._handle_send)
        self.app.router.add_post("/api/action", self._handle_action)
        self.app.router.add_post("/api/broadcast", self._handle_broadcast)
        self.app.router.add_get("/static/{name}", self._handle_static)
        # Mini-site public : questionnaire puis état du bot.
        self.app.router.add_get("/mini", self._handle_mini_redirect)
        self.app.router.add_get("/mini/", self._handle_mini_page)
        self.app.router.add_get("/mini/{name}", self._handle_mini_static)
        self.app.router.add_get("/api/mini-state", self._handle_mini_state)
        self.app.router.add_get("/api/mini-bump", self._handle_mini_bump)
        self.app.router.add_get("/api/mini-giveaways", self._handle_mini_giveaways)
        self.app.router.add_get("/api/mini-ranking", self._handle_mini_ranking)
        self.app.router.add_post("/api/mini-chat", self._handle_mini_chat)
        self.app.router.add_options("/api/mini-chat", self._handle_mini_chat_options)
        self.app.router.add_get("/api/mini-admin", self._handle_mini_admin)
        self.app.router.add_post("/api/mini-admin", self._handle_mini_admin)
        self.app.router.add_options("/api/mini-admin", self._handle_mini_admin_options)
        self.app.router.add_get("/ws/mini-room", self._handle_mini_room_ws)

    @web.middleware
    async def _auth_middleware(self, request, handler):
        path = getattr(request, "path", "")
        method = str(getattr(request, "method", "GET")).upper()

        if not path.startswith("/api/"):
            return await handler(request)
        # État public du mini-site : aucune donnée secrète n'est exposée.
        if path in {
            "/api/mini-state", "/api/mini-bump", "/api/mini-giveaways",
            "/api/mini-ranking", "/api/mini-chat", "/api/mini-admin",
        }:
            return await handler(request)

        session = self._session_for_request(request)
        if session is None and self.local_access and self._is_loopback(request):
            session = self._local_session()
        if session is None:
            return _json_error("Authentification Discord requise", 401)

        try:
            request["panel_session"] = session
        except Exception:
            pass

        if method in {"POST", "PUT", "PATCH", "DELETE"}:
            headers = getattr(request, "headers", {}) or {}
            token = str(headers.get("X-Panel-CSRF") or headers.get("x-panel-csrf") or "")
            expected = str(session.get("csrf", ""))
            cookies = getattr(request, "cookies", None) or {}
            cookie_token = str(cookies.get(CSRF_COOKIE, ""))
            # Le cookie CSRF permet de survivre à un redémarrage du bot : un onglet
            # déjà ouvert garde son ancien jeton jusqu'au prochain rechargement.
            valid = bool(token) and (
                secrets.compare_digest(token, expected)
                or (bool(cookie_token) and secrets.compare_digest(token, cookie_token))
            )
            if not valid:
                return _json_error("Jeton CSRF invalide ou manquant", 403)

        return await handler(request)

    def _session_for_request(self, request) -> Optional[dict[str, Any]]:
        if request is None:
            return None
        cookies = getattr(request, "cookies", None) or {}
        try:
            session_id = cookies.get(SESSION_COOKIE, "")
        except Exception:
            session_id = ""
        if not session_id:
            return None
        session = self._sessions.get(session_id)
        if session is None:
            return None
        if float(session.get("expires_at", 0)) <= time.time():
            self._sessions.pop(session_id, None)
            return None
        return session

    def _local_session(self) -> dict[str, Any]:
        bot_user = getattr(self.bot, "user", None)
        user_id = str(getattr(bot_user, "id", "0") or "0")
        return {
            "user_id": user_id,
            "username": "Accès local",
            "guild_permissions": {},
            "csrf": self._local_csrf,
            "expires_at": time.time() + SESSION_LIFETIME,
            "local": True,
            "superuser": True,
        }

    def _set_csrf_cookie(self, response, session: dict[str, Any]) -> None:
        """Expose le jeton CSRF au navigateur pour les onglets déjà ouverts."""
        response.set_cookie(
            CSRF_COOKIE,
            str(session.get("csrf", "")),
            max_age=SESSION_LIFETIME,
            httponly=False,
            # Non « Secure » : le panneau est aussi utilisé en http://127.0.0.1
            # derrière un tunnel HTTPS, où un cookie Secure peut ne pas revenir.
            secure=False,
            samesite="Lax",
            path="/",
        )

    @staticmethod
    def _is_loopback(request) -> bool:
        remote = getattr(request, "remote", None)
        if remote not in {"127.0.0.1", "::1", "::ffff:127.0.0.1"}:
            return False
        headers = getattr(request, "headers", {}) or {}
        try:
            names = {str(name).lower() for name in headers.keys()}
        except Exception:
            names = set()
        proxy_headers = {
            "forwarded",
            "via",
            "x-forwarded-for",
            "x-forwarded-host",
            "x-forwarded-proto",
            "cf-connecting-ip",
            "cf-ray",
        }
        return not (names & proxy_headers)

    def _get_session(self, request) -> Optional[dict[str, Any]]:
        if request is None:
            return None
        session = getattr(request, "panel_session", None)
        if session is None:
            getter = getattr(request, "get", None)
            if callable(getter):
                try:
                    session = getter("panel_session")
                except Exception:
                    session = None
        if session is None:
            session = self._session_for_request(request)
        return session

    def _permissions_for(self, session: Optional[dict[str, Any]], guild_id: Any) -> discord.Permissions:
        if not session:
            return discord.Permissions.none()
        if session.get("local") or session.get("superuser") or self._is_owner(session):
            return discord.Permissions.all()
        perms = session.get("guild_permissions", {}) or {}
        value = perms.get(str(guild_id), perms.get(guild_id, 0))
        if isinstance(value, str):
            try:
                value = int(value)
            except (TypeError, ValueError):
                value = 0
        try:
            return discord.Permissions(int(value))
        except (TypeError, ValueError):
            return discord.Permissions.none()

    @staticmethod
    def _is_moderator(perms: discord.Permissions) -> bool:
        return bool(
            perms.administrator
            or perms.manage_messages
            or perms.kick_members
            or perms.ban_members
            or perms.moderate_members
            or perms.manage_guild
            or perms.manage_channels
            or perms.manage_roles
        )

    @staticmethod
    def _is_admin(perms: discord.Permissions) -> bool:
        return bool(perms.administrator)

    def _is_owner(self, session: Optional[dict[str, Any]]) -> bool:
        if not session:
            return False
        if session.get("local") or session.get("superuser"):
            return True
        user_id = str(session.get("user_id", ""))
        if not user_id:
            return False
        allowed = {str(OWNER_ID)} if OWNER_ID else set()
        if self.dashboard_owner_id:
            allowed.add(str(self.dashboard_owner_id))
        bot_owner = getattr(self.bot, "owner_id", None)
        if bot_owner:
            allowed.add(str(bot_owner))
        bot_user = getattr(self.bot, "user", None)
        if bot_user is not None and getattr(bot_user, "id", None):
            allowed.add(str(bot_user.id))
        return user_id in allowed

    # ─────────────────────────────────────────────────────────────────────
    # Authentification Discord OAuth2
    # ─────────────────────────────────────────────────────────────────────
    async def _handle_auth_login(self, request):
        if not all((self.oauth_client_id, self.oauth_client_secret, self.oauth_redirect_uri)):
            return web.Response(
                text="Discord OAuth2 n'est pas configuré. Renseignez les variables DASHBOARD_DISCORD_*.",
                status=503,
                content_type="text/plain; charset=utf-8",
            )
        state = secrets.token_urlsafe(32)
        self._oauth_states[state] = time.time() + 600
        query = urlencode(
            {
                "client_id": self.oauth_client_id,
                "redirect_uri": self.oauth_redirect_uri,
                "response_type": "code",
                "scope": "identify guilds",
                "state": state,
                "prompt": "consent",
            }
        )
        raise web.HTTPFound(f"https://discord.com/oauth2/authorize?{query}")

    async def _handle_auth_callback(self, request):
        state = request.query.get("state", "")
        expires_at = self._oauth_states.pop(state, 0)
        code = request.query.get("code", "")
        if not state or float(expires_at) <= time.time() or not code or request.query.get("error"):
            return web.Response(text="Connexion Discord annulée ou expirée.", status=400)

        try:
            async with aiohttp.ClientSession() as client:
                async with client.post(
                    "https://discord.com/api/v10/oauth2/token",
                    data={
                        "client_id": self.oauth_client_id,
                        "client_secret": self.oauth_client_secret,
                        "grant_type": "authorization_code",
                        "code": code,
                        "redirect_uri": self.oauth_redirect_uri,
                    },
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as response:
                    token_data = await response.json()
                    if response.status != 200:
                        logger.warning("Échec OAuth Discord : %s", token_data)
                        return web.Response(text="Impossible de terminer la connexion Discord.", status=502)
                token = token_data.get("access_token")
                if not token:
                    return web.Response(text="Discord n'a pas fourni de jeton de connexion.", status=502)
                headers = {"Authorization": f"Bearer {token}"}
                async with client.get("https://discord.com/api/v10/users/@me", headers=headers) as response:
                    user = await response.json()
                    if response.status != 200:
                        return web.Response(text="Impossible de lire le profil Discord.", status=502)
                async with client.get("https://discord.com/api/v10/users/@me/guilds", headers=headers) as response:
                    user_guilds = await response.json()
                    if response.status != 200:
                        return web.Response(text="Impossible de lire les serveurs Discord.", status=502)
        except (aiohttp.ClientError, asyncio.TimeoutError):
            logger.exception("Erreur réseau pendant la connexion OAuth Discord")
            return web.Response(text="Le service Discord est temporairement indisponible.", status=502)

        session_id = secrets.token_urlsafe(32)
        self._sessions[session_id] = {
            "user_id": str(user["id"]),
            "username": user.get("global_name") or user.get("username", "Membre Discord"),
            "avatar": user.get("avatar"),
            "guild_permissions": {
                str(item["id"]): int(item.get("permissions", "0") or 0)
                for item in user_guilds
                if isinstance(item, dict)
            },
            "csrf": secrets.token_urlsafe(32),
            "expires_at": time.time() + SESSION_LIFETIME,
        }
        response = web.HTTPFound("/")
        response.set_cookie(
            SESSION_COOKIE,
            session_id,
            max_age=SESSION_LIFETIME,
            httponly=True,
            secure=self.oauth_redirect_uri.startswith("https://"),
            samesite="Lax",
            path="/",
        )
        self._set_csrf_cookie(response, {"csrf": self._sessions[session_id]["csrf"]})
        raise response

    async def _handle_auth_logout(self, request):
        cookies = getattr(request, "cookies", None) or {}
        try:
            session_id = cookies.get(SESSION_COOKIE, "")
        except Exception:
            session_id = ""
        self._sessions.pop(session_id, None)
        response = web.json_response({"success": True})
        response.del_cookie(SESSION_COOKIE, path="/")
        response.del_cookie(CSRF_COOKIE, path="/")
        return response

    # ─────────────────────────────────────────────────────────────────────
    # Statut, serveurs et salons
    # ─────────────────────────────────────────────────────────────────────
    async def _handle_status(self, request):
        try:
            ready = bool(self.bot.is_ready())
        except Exception:
            ready = False
        guilds = getattr(self.bot, "guilds", []) or []
        latency = getattr(self.bot, "latency", 0) or 0
        try:
            latency_ms = round(float(latency) * 1000, 1)
        except (TypeError, ValueError):
            latency_ms = 0
        user = getattr(self.bot, "user", None)
        return web.json_response(
            {
                "ready": ready,
                "guilds": len(guilds),
                "latency": latency_ms,
                "bot_name": getattr(user, "name", "Bot"),
                "bot_id": str(getattr(user, "id", "")) if user else "",
            }
        )

    # ── Mini-site : état complet, sans aucun secret ────────────────────────
    async def _handle_mini_redirect(self, request):
        raise web.HTTPFound("/mini/")

    @staticmethod
    def _read_site_file(name: str) -> str:
        path = SITE_DIR / name
        return path.read_text(encoding="utf-8")

    async def _handle_mini_page(self, request):
        try:
            html = self._read_site_file("index.html")
        except OSError:
            raise web.HTTPNotFound()
        return web.Response(text=html, content_type="text/html")

    async def _handle_mini_static(self, request):
        name = request.match_info.get("name", "")
        if name not in {"style.css", "app.js", "Inter.var-subset.woff2"}:
            raise web.HTTPNotFound()
        try:
            if name.endswith(".woff2"):
                content = (SITE_DIR / name).read_bytes()
            else:
                content = self._read_site_file(name)
        except OSError:
            raise web.HTTPNotFound()
        content_type = (
            "font/woff2" if name.endswith(".woff2")
            else "text/css" if name.endswith(".css")
            else "text/javascript"
        )
        return web.Response(text=content, content_type=content_type)

    async def _ollama_state(self) -> tuple[bool, int]:
        if not cfg.OLLAMA_ENABLED:
            return False, 0
        try:
            timeout = aiohttp.ClientTimeout(total=1.5)
            url = f"{cfg.OLLAMA_HOST.rstrip('/')}/api/tags"
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(url) as response:
                    if response.status != 200:
                        return False, 0
                    data = await response.json()
                    return True, len(data.get("models") or [])
        except Exception:
            return False, 0

    async def _handle_mini_state(self, request):
        bot = self.bot
        user = getattr(bot, "user", None)
        guilds = getattr(bot, "guilds", []) or []
        latency = getattr(bot, "latency", 0) or 0
        try:
            latency_ms = round(float(latency) * 1000, 1)
        except (TypeError, ValueError):
            latency_ms = 0

        try:
            ready = bool(bot.is_ready())
        except Exception:
            ready = False

        started = getattr(bot, "started_at", None)
        uptime = round(time.monotonic() - started, 1) if started else None

        db = getattr(bot, "db", None)
        conn = getattr(db, "_conn", None)
        counts: dict[str, int | None] = {}
        for table in ("conversation_history", "guild_config", "bump_data"):
            row = await _db_fetchone(conn, f"SELECT COUNT(*) FROM {table}")
            try:
                counts[table] = int(row[0]) if row is not None else None
            except (TypeError, ValueError, IndexError):
                counts[table] = None

        facts_count = 0
        rows = await _db_fetchall(
            conn, "SELECT value FROM guild_config WHERE key = 'ai_memory_facts'"
        )
        for row in rows:
            try:
                value = json.loads((row[0] if isinstance(row, tuple) else row.get("value")) or "[]")
            except (TypeError, json.JSONDecodeError):
                continue
            if isinstance(value, list):
                facts_count += len(value)

        ollama_ok, ollama_models = await self._ollama_state()
        try:
            from cogs.ai_cooldown import AI_COOLDOWN_SECONDS
        except Exception:
            AI_COOLDOWN_SECONDS = None

        commands = []
        try:
            commands = sorted(command.name for command in bot.tree.get_commands())
        except Exception:
            pass

        guild_list = []
        for guild in guilds:
            guild_list.append(
                {
                    "name": str(getattr(guild, "name", "")),
                    "id": str(getattr(guild, "id", "")),
                    "members": len(getattr(guild, "members", []) or []),
                }
            )

        db_path = str(getattr(db, "path", "")) if db is not None else ""
        db_size = None
        try:
            if db_path:
                db_size = Path(db_path).stat().st_size
        except OSError:
            pass

        data = {
            "generated_at": int(time.time()),
            "bot": {
                "name": str(getattr(user, "name", "Bot")) if user else "Bot",
                "id": str(getattr(user, "id", "")) if user else "",
                "ready": ready,
                "latency_ms": latency_ms,
                "uptime_seconds": uptime,
                "guilds": len(guilds),
                "members": sum(item["members"] for item in guild_list),
                "guild_list": guild_list,
                "commands": commands,
                "cogs": sorted(getattr(bot, "cogs", {}).keys()),
            },
            "ia": {
                "backend": str(cfg.AI_DEFAULT_BACKEND),
                "cooldown_seconds": AI_COOLDOWN_SECONDS,
                "providers": {
                    "groq": {"configured": bool(cfg.GROQ_API_KEY), "model": cfg.GROQ_MODEL},
                    "gemini": {
                        "configured": bool(cfg.GEMINI_API_KEY),
                        "model": cfg.GEMINI_MODEL,
                    },
                    "deepseek": {
                        "configured": bool(cfg.DEEPSEEK_API_KEY),
                        "model": cfg.DEEPSEEK_MODEL,
                    },
                    "openrouter": {
                        "configured": bool(cfg.OPENROUTER_API_KEY),
                        "model": cfg.OPENROUTER_MODEL,
                    },
                    "openai": {
                        "configured": bool(cfg.OPENAI_API_KEY),
                        "model": cfg.OPENAI_MODEL,
                    },
                    "cerebras": {
                        "configured": bool(cfg.CEREBRAS_API_KEY),
                        "model": cfg.CEREBRAS_MODEL,
                    },
                    "mistral": {
                        "configured": bool(cfg.MISTRAL_API_KEY),
                        "model": cfg.MISTRAL_MODEL,
                    },
                    "ollama": {
                        "enabled": bool(cfg.OLLAMA_ENABLED),
                        "host": cfg.OLLAMA_HOST,
                        "model": cfg.OLLAMA_MODEL,
                        "vision_model": cfg.OLLAMA_VISION_MODEL,
                        "reachable": ollama_ok,
                        "models_installed": ollama_models,
                    },
                },
            },
            "memory": {
                "conversation_rows": counts.get("conversation_history"),
                "server_facts": facts_count,
                "config_rows": counts.get("guild_config"),
            },
            "bump": {
                "active": _mini_bump_active(bot),
                "note": (
                    "Système actif : /bump et rappels de disponibilité."
                    if _mini_bump_active(bot)
                    else "Système non chargé ; données historiques conservées."
                ),
                "historical_rows": counts.get("bump_data"),
            },
            "webserver": {
                "host": self.host,
                "port": self.port,
                "mini_url": f"http://{self.host}:{self.port}/mini/",
                "running": True,
            },
            "database": {
                "path": db_path,
                "size_bytes": db_size,
            },
            "emergency": emergency.status(),
            "runtime": {
                "python": sys.version.split()[0],
                "discord_py": discord.__version__,
            },
        }

        return web.json_response(
            data,
            headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "no-store"},
        )

    async def _handle_mini_bump(self, request):
        """ Historique public du bump : serveurs, compteurs et meilleurs bumpers. """
        bot = self.bot
        db = getattr(bot, "db", None)
        conn = getattr(db, "_conn", None)
        guilds = {
            str(getattr(guild, "id", "")): guild
            for guild in (getattr(bot, "guilds", []) or [])
        }

        rows: list[dict[str, Any]] = []
        if conn is not None:
            bump_rows = await _db_fetchall(
                conn,
                "SELECT guild_id, channel_id, bump_count, last_bump, invite_url, "
                "description, created_at FROM bump_data "
                "ORDER BY bump_count DESC, guild_id",
            )
            rows = _rows(bump_rows)

        guild_names = dict(_MINI_BUMP_GUILD_NAMES)
        user_names = dict(_MINI_BUMP_USER_NAMES)
        if cfg.TOKEN and rows:
            invite_targets: list[tuple[str, str]] = []
            user_targets: list[str] = []
            for row in rows:
                guild_id = str(_field(row, "guild_id", "") or "")
                if guild_id and guild_id not in guilds and guild_id not in guild_names:
                    code = _invite_code(_field(row, "invite_url", ""))
                    if code:
                        invite_targets.append((guild_id, code))
                if not guild_id.isdigit():
                    continue
                try:
                    bumper_rows = await _db_fetchall(
                        conn,
                        "SELECT user_id FROM bumper_stats WHERE guild_id = ? "
                        "ORDER BY bump_count DESC LIMIT 3",
                        (int(guild_id),),
                    )
                except Exception:
                    bumper_rows = []
                for bumper in _rows(bumper_rows):
                    user_id = str(_field(bumper, "user_id", "") or "")
                    if user_id and user_id not in user_names:
                        user_targets.append(user_id)

            if invite_targets or user_targets:
                timeout = aiohttp.ClientTimeout(total=4)
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async def fetch_json(url: str):
                        try:
                            async with session.get(
                                url, headers={"Authorization": f"Bot {cfg.TOKEN}"}
                            ) as response:
                                if response.status == 200:
                                    return await response.json()
                        except Exception:
                            pass
                        return None

                    async def resolve_guild(guild_id: str, code: str):
                        data = await fetch_json(f"https://discord.com/api/v10/invites/{code}")
                        name = str(((data or {}).get("guild") or {}).get("name") or "")
                        return "guild", guild_id, name

                    async def resolve_user(user_id: str):
                        data = await fetch_json(f"https://discord.com/api/v10/users/{user_id}")
                        name = str((data or {}).get("global_name") or (data or {}).get("username") or "")
                        return "user", user_id, name

                    tasks = [resolve_guild(*target) for target in invite_targets]
                    tasks += [resolve_user(uid) for uid in dict.fromkeys(user_targets)]
                    for kind, key, name in await asyncio.gather(*tasks):
                        if not name:
                            continue
                        if kind == "guild":
                            guild_names[key] = name
                            _MINI_BUMP_GUILD_NAMES[key] = name
                        else:
                            user_names[key] = name
                            _MINI_BUMP_USER_NAMES[key] = name

        servers: list[dict[str, Any]] = []
        for row in rows:
            guild_id = str(_field(row, "guild_id", "") or "")
            guild = guilds.get(guild_id)
            name = str(getattr(guild, "name", "")) if guild is not None else ""
            if not name:
                name = guild_names.get(guild_id, "")
            if not name:
                name = f"Serveur {guild_id}" if guild_id else "Serveur inconnu"

            try:
                count = int(_field(row, "bump_count", 0) or 0)
            except (TypeError, ValueError):
                count = 0
            try:
                last_bump = float(_field(row, "last_bump", 0) or 0) or None
            except (TypeError, ValueError):
                last_bump = None

            top: list[dict[str, Any]] = []
            if conn is not None and guild_id.isdigit():
                bumper_rows = await _db_fetchall(
                    conn,
                    "SELECT user_id, bump_count, last_bump FROM bumper_stats "
                    "WHERE guild_id = ? ORDER BY bump_count DESC, last_bump ASC LIMIT 3",
                    (int(guild_id),),
                )
                for bumper in _rows(bumper_rows):
                    user_id = str(_field(bumper, "user_id", "") or "")
                    member = self._call_member(guild, user_id) if guild is not None else None
                    if member is not None:
                        bumper_name = str(
                            getattr(member, "display_name", getattr(member, "name", user_id))
                        )
                    elif user_id in user_names:
                        bumper_name = user_names[user_id]
                    else:
                        bumper_name = f"Membre {user_id}" if user_id else "Membre inconnu"
                    try:
                        bumper_count = int(_field(bumper, "bump_count", 0) or 0)
                    except (TypeError, ValueError):
                        bumper_count = 0
                    try:
                        bumper_last = float(_field(bumper, "last_bump", 0) or 0) or None
                    except (TypeError, ValueError):
                        bumper_last = None
                    top.append(
                        {
                            "name": bumper_name,
                            "count": bumper_count,
                            "last_bump": bumper_last,
                        }
                    )

            servers.append(
                {
                    "guild_id": guild_id,
                    "name": name,
                    "bump_count": count,
                    "last_bump": last_bump,
                    "channel_configured": bool(_field(row, "channel_id", 0)),
                    "invite_configured": bool(_field(row, "invite_url", "")),
                    "description": str(_field(row, "description", "") or ""),
                    "top_bumpers": top,
                }
            )

        data = {
            "generated_at": int(time.time()),
            "active": _mini_bump_active(bot),
            "server_count": len(servers),
            "total_bumps": sum(item["bump_count"] for item in servers),
            "historical_rows": len(rows),
            "servers": servers,
        }
        return web.json_response(
            data,
            headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "no-store"},
        )

    def _mini_public_name(self, guilds: dict[str, Any], guild_id: str, user_id: str) -> str:
        """Nom affichable sans jamais exposer l'identifiant Discord."""
        guild = guilds.get(str(guild_id))
        member = self._call_member(guild, user_id) if guild is not None else None
        if member is not None:
            return str(getattr(member, "display_name", getattr(member, "name", "Membre")))
        get_user = getattr(self.bot, "get_user", None)
        if callable(get_user) and str(user_id).isdigit():
            try:
                user = get_user(int(user_id))
            except (TypeError, ValueError):
                user = None
            if user is not None:
                name = str(getattr(user, "global_name", None) or getattr(user, "name", "") or "")
                if name:
                    return name
        return "Membre"

    async def _handle_mini_giveaways(self, request):
        """Giveaways publics : lots, dates, participants et gagnants. Aucun ID exposé."""
        bot = self.bot
        db = getattr(bot, "db", None)
        conn = getattr(db, "_conn", None)
        now = time.time()

        active_rows: list[dict[str, Any]] = []
        ended_rows: list[dict[str, Any]] = []
        if conn is not None:
            columns = (
                "id, guild_id, prize, winners, end_at, status, participants, "
                "winner_ids, created_at, host_id"
            )
            active_rows = _rows(await _db_fetchall(
                conn,
                f"SELECT {columns} FROM giveaways "
                "WHERE status = 'active' AND end_at > ? ORDER BY end_at ASC LIMIT 12",
                (now,),
            ))
            ended_rows = _rows(await _db_fetchall(
                conn,
                f"SELECT {columns} FROM giveaways "
                "WHERE NOT (status = 'active' AND end_at > ?) "
                "ORDER BY end_at DESC LIMIT 12",
                (now,),
            ))

        guilds = {
            str(getattr(guild, "id", "")): guild
            for guild in (getattr(bot, "guilds", []) or [])
        }

        def guild_name(guild_id: str) -> str:
            guild = guilds.get(str(guild_id))
            name = str(getattr(guild, "name", "") or "") if guild is not None else ""
            return name or "Serveur partenaire"

        def id_list(raw: Any) -> list[str]:
            return [item.strip() for item in str(raw or "").split(",") if item.strip().isdigit()]

        giveaways: list[dict[str, Any]] = []
        for row, active in [(item, True) for item in active_rows] + [(item, False) for item in ended_rows]:
            guild_id = str(_field(row, "guild_id", "") or "")
            try:
                end_at = float(_field(row, "end_at", 0) or 0) or None
            except (TypeError, ValueError):
                end_at = None
            try:
                winners_expected = int(_field(row, "winners", 1) or 1)
            except (TypeError, ValueError):
                winners_expected = 1
            participants = id_list(_field(row, "participants", ""))
            winner_ids = id_list(_field(row, "winner_ids", ""))
            giveaways.append(
                {
                    "prize": str(_field(row, "prize", "") or "Lot mystère"),
                    "guild": guild_name(guild_id),
                    "status": "active" if active else "ended",
                    "end_at": end_at,
                    "ends_in": max(0, int(end_at - now)) if active and end_at else 0,
                    "winners_expected": max(1, winners_expected),
                    "participant_count": len(participants),
                    "host": self._mini_public_name(guilds, guild_id, str(_field(row, "host_id", "") or "")),
                    "winners": [
                        self._mini_public_name(guilds, guild_id, user_id)
                        for user_id in winner_ids
                    ],
                }
            )

        data = {
            "generated_at": int(now),
            "active_count": len(active_rows),
            "total": len(giveaways),
            "giveaways": giveaways,
        }
        return web.json_response(
            data,
            headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "no-store"},
        )

    async def _handle_mini_ranking(self, request):
        """Classement XP public, agrégé sur tous les serveurs, sans identifiants."""
        bot = self.bot
        db = getattr(bot, "db", None)
        conn = getattr(db, "_conn", None)
        flush = getattr(db, "flush", None)
        if callable(flush):
            try:
                flush()
            except Exception:
                logger.debug("Flush XP impossible avant le classement public", exc_info=True)

        rows: list[dict[str, Any]] = []
        total = 0
        if conn is not None:
            rows = _rows(await _db_fetchall(
                conn,
                "SELECT user_id, SUM(xp) AS xp FROM xp "
                "GROUP BY user_id ORDER BY xp DESC LIMIT 10",
            ))
            count_row = await _db_fetchone(
                conn, "SELECT COUNT(DISTINCT user_id) AS total FROM xp"
            )
            try:
                total = int(_field(count_row, "total", 0) or 0)
            except (TypeError, ValueError):
                total = 0

        guilds = {
            str(getattr(guild, "id", "")): guild
            for guild in (getattr(bot, "guilds", []) or [])
        }
        base = max(1, int(getattr(cfg, "XP_PER_LEVEL_BASE", 100) or 100))

        def display_name(user_id: str) -> str:
            for guild in guilds.values():
                member = self._call_member(guild, user_id)
                if member is not None:
                    return str(getattr(member, "display_name", getattr(member, "name", "Membre")))
            get_user = getattr(bot, "get_user", None)
            if callable(get_user) and str(user_id).isdigit():
                try:
                    user = get_user(int(user_id))
                except (TypeError, ValueError):
                    user = None
                if user is not None:
                    name = str(getattr(user, "global_name", None) or getattr(user, "name", "") or "")
                    if name:
                        return name
            return "Membre"

        top: list[dict[str, Any]] = []
        for row in rows:
            user_id = str(_field(row, "user_id", "") or "")
            try:
                xp = int(_field(row, "xp", 0) or 0)
            except (TypeError, ValueError):
                xp = 0
            level = int((max(0, xp) / base) ** 0.5)
            floor_xp = base * level * level
            next_xp = base * (level + 1) * (level + 1)
            span = max(1, next_xp - floor_xp)
            progress = max(0, min(100, round((xp - floor_xp) / span * 100)))
            top.append(
                {
                    "name": display_name(user_id),
                    "xp": xp,
                    "level": level,
                    "progress": progress,
                }
            )

        data = {
            "generated_at": int(time.time()),
            "member_count": total,
            "leaderboard": top,
        }
        return web.json_response(
            data,
            headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "no-store"},
        )

    async def _handle_mini_chat_options(self, request):
        """Prévol CORS pour le chat appelé depuis un autre domaine."""
        return web.Response(
            status=204,
            headers={
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "POST, OPTIONS",
                "Access-Control-Allow-Headers": "Content-Type",
                "Access-Control-Max-Age": "600",
            },
        )

    async def _handle_mini_admin_options(self, request):
        """Prévol CORS pour l'onglet Admin appelé depuis un autre domaine."""
        return web.Response(
            status=204,
            headers={
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                "Access-Control-Allow-Headers": "Content-Type",
                "Access-Control-Max-Age": "600",
            },
        )

    async def _handle_mini_admin(self, request):
        """Arrêt d'urgence du mini-site : lecture publique, écriture par mot de passe."""
        cors = {
            "Access-Control-Allow-Origin": "*",
            "Cache-Control": "no-store",
        }
        method = str(getattr(request, "method", "GET") or "GET").upper()
        if method == "GET":
            return web.json_response(emergency.status(), headers=cors)

        try:
            data = await request.json()
        except Exception:
            return web.json_response({"error": "Corps JSON invalide"}, status=400, headers=cors)
        if not isinstance(data, dict):
            data = {}

        password = str(data.get("password") or "")
        if not secrets.compare_digest(password, emergency.EMERGENCY_PASSWORD):
            return web.json_response(
                {"error": "Mot de passe incorrect."}, status=403, headers=cors
            )
        if "active" not in data:
            return web.json_response(
                {"error": "État « active » manquant."}, status=400, headers=cors
            )

        active = data.get("active") is True or str(data.get("active")).strip().lower() in {
            "1", "true", "oui", "on"
        }
        state = emergency.set_emergency(active)
        logger.warning("Arrêt d'urgence %s depuis le mini-site.", "activé" if state else "désactivé")
        return web.json_response({**emergency.status(), "saved": True}, headers=cors)

    async def _handle_mini_chat(self, request):
        """Chat public : vraies réponses IA, aucunes données ni clés exposées."""
        cors = {
            "Access-Control-Allow-Origin": "*",
            "Cache-Control": "no-store",
        }
        try:
            data = await request.json()
        except Exception:
            return web.json_response({"error": "Corps JSON invalide"}, status=400, headers=cors)

        message = str(data.get("message") or "").strip()
        if not message:
            return web.json_response({"error": "Il me faut un message."}, status=400, headers=cors)
        if len(message) > 2000:
            return web.json_response(
                {"error": "Message trop long (2000 caractères max)."}, status=400, headers=cors
            )

        history: list[dict[str, str]] = []
        raw_history = data.get("history") or []
        if isinstance(raw_history, list):
            for item in raw_history[-12:]:
                if not isinstance(item, dict):
                    continue
                role = str(item.get("role") or "")
                content = str(item.get("content") or "").strip()
                if role in {"user", "assistant"} and content:
                    history.append({"role": role, "content": content[:2000]})

        ip = str(getattr(request, "remote", "") or "inconnu")
        now = time.monotonic()
        window, count, last = self._chat_windows.get(ip, (now, 0, 0.0))
        if now - window >= 60:
            window, count = now, 0
        if count >= 8 or now - last < 1.5:
            wait = 60 - (now - window) if count >= 8 else 1.5 - (now - last)
            return web.json_response(
                {"error": "Tu vas trop vite. Respire un peu, puis réessaie.", "retry_after": round(max(0, wait), 1)},
                status=429,
                headers={**cors, "Retry-After": str(max(1, round(wait)))},
            )
        self._chat_windows[ip] = (window, count + 1, now)
        if len(self._chat_windows) > 500:
            for key, (started, _, _) in list(self._chat_windows.items()):
                if now - started >= 60:
                    self._chat_windows.pop(key, None)

        try:
            from cogs.ai_engine import AI_ENGINE, AllBackendsFailed
            from cogs.ai_personality import (
                build_system_prompt,
                ensure_bellobot_love,
                normalize_reply_emojis,
                self_correction_hint,
            )

            system_prompt = build_system_prompt(
                cfg.GROQ_SYSTEM_PROMPT,
                creator_id=OWNER_ID,
                cofounder_id=cfg.COFOUNDER_ID,
                address_creator=False,
                now=dt.datetime.now(),
                guidance=True,
                bellobot_love=True,
            )
            hint = self_correction_hint(message)
            if hint:
                message = f"{message}\n\n{hint}"
            messages = (
                [{"role": "system", "content": system_prompt}]
                + history
                + [{"role": "user", "content": f"Visiteur du mini-site : {message}"}]
            )
            reply = await AI_ENGINE.generate(
                messages,
                selected="auto",
                max_tokens=1024,
                purpose="chat",
            )
        except AllBackendsFailed as exc:
            return web.json_response(
                {"error": exc.friendly_message(purpose="chat")},
                status=503,
                headers=cors,
            )
        except Exception:
            logger.exception("Chat mini-site : génération impossible")
            return web.json_response(
                {"error": "Cocomu n'arrive pas à répondre pour le moment."},
                status=500,
                headers=cors,
            )

        text = ensure_bellobot_love(normalize_reply_emojis(reply.text).strip())[:4000]
        return web.json_response(
            {
                "reply": text,
                "backend": str(getattr(reply, "label", "") or ""),
                "generated_at": int(time.time()),
            },
            headers=cors,
        )

    async def _room_send(self, ws: web.WebSocketResponse, payload: dict[str, Any]) -> bool:
        try:
            await ws.send_json(payload)
            return True
        except Exception:
            return False

    async def _room_broadcast(self, payload: dict[str, Any]) -> None:
        clients = list(self._room_clients.items())
        if not clients:
            return
        results = await asyncio.gather(
            *(self._room_send(ws, payload) for _, ws in clients)
        )
        for (client_id, ws), ok in zip(clients, results):
            if not ok:
                self._room_clients.pop(client_id, None)
                self._room_names.pop(client_id, None)

    async def _room_presence(self) -> None:
        names = list(dict.fromkeys(self._room_names.values()))
        await self._room_broadcast(
            {
                "type": "presence",
                "room": "global",
                "people": len(self._room_clients),
                "names": names,
            }
        )

    async def _handle_mini_room_ws(self, request):
        """Salon collectif temps réel : tous les visiteurs, une seule conversation."""
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)

        client_id = secrets.token_hex(4)
        name = _mini_room_name("", len(self._room_clients) + 1)
        self._room_clients[client_id] = ws
        self._room_names[client_id] = name

        try:
            await ws.send_json(
                {
                    "type": "history",
                    "room": "global",
                    "you": client_id,
                    "messages": list(self._room_history),
                }
            )
            await self._room_presence()
            last_sent = 0.0

            async for msg in ws:
                if msg.type != web.WSMsgType.TEXT:
                    continue
                try:
                    data = json.loads(msg.data)
                except (TypeError, ValueError):
                    continue
                if not isinstance(data, dict):
                    continue

                kind = str(data.get("type") or "")
                if kind == "hello":
                    wanted = _mini_room_name(data.get("name"), len(self._room_clients))
                    if wanted != name:
                        name = wanted
                        self._room_names[client_id] = name
                        await self._room_presence()
                    continue

                if kind == "message":
                    now = time.monotonic()
                    if now - last_sent < 1:
                        await ws.send_json(
                            {"type": "notice", "text": "Un peu trop vite, attends une seconde."}
                        )
                        continue
                    text = _mini_room_text(data.get("text"))
                    if not text:
                        continue
                    last_sent = now
                    self._room_seq += 1
                    item = {
                        "type": "message",
                        "room": "global",
                        "id": self._room_seq,
                        "from": client_id,
                        "name": name,
                        "text": text,
                        "at": int(time.time()),
                    }
                    self._room_history.append(item)
                    if len(self._room_history) > 50:
                        self._room_history.pop(0)
                    await self._room_broadcast(item)
        finally:
            self._room_clients.pop(client_id, None)
            self._room_names.pop(client_id, None)
            await self._room_presence()

        return ws

    async def _handle_guilds(self, request):
        session = self._get_session(request)
        guilds = []
        for guild in getattr(self.bot, "guilds", []) or []:
            guild_id = str(getattr(guild, "id", ""))
            if session is not None and not (session.get("local") or session.get("superuser") or self._is_owner(session)):
                allowed = session.get("guild_permissions", {}) or {}
                if str(guild_id) not in {str(key) for key in allowed.keys()}:
                    continue

            member = None
            if session is not None and not (session.get("local") or session.get("superuser")):
                get_member = getattr(guild, "get_member", None)
                if callable(get_member):
                    try:
                        member = get_member(int(str(session.get("user_id", "0"))))
                    except (TypeError, ValueError):
                        member = None

            channels = []
            bot_member = getattr(guild, "me", None)
            for channel in getattr(guild, "text_channels", []) or []:
                permissions_for = getattr(channel, "permissions_for", None)
                perms = None
                if callable(permissions_for):
                    target = member if member is not None else bot_member
                    if target is not None:
                        try:
                            perms = permissions_for(target)
                        except Exception:
                            perms = None
                if perms is not None and not getattr(perms, "view_channel", True):
                    continue
                if perms is not None and not getattr(perms, "send_messages", True):
                    continue
                channels.append({"id": str(getattr(channel, "id", "")), "name": str(getattr(channel, "name", ""))})

            members = []
            for guild_member in list(getattr(guild, "members", []) or [])[:1000]:
                members.append(
                    {
                        "id": str(getattr(guild_member, "id", "")),
                        "name": str(getattr(guild_member, "display_name", getattr(guild_member, "name", ""))),
                        "bot": bool(getattr(guild_member, "bot", False)),
                    }
                )

            guilds.append(
                {
                    "id": guild_id,
                    "name": str(getattr(guild, "name", "Serveur")),
                    "icon": str(getattr(guild, "icon", "") or ""),
                    "member_count": int(getattr(guild, "member_count", 0) or 0),
                    "channels": channels,
                    "members": members,
                }
            )
        return web.json_response({"guilds": guilds})

    # ─────────────────────────────────────────────────────────────────────
    # Envoi de messages
    # ─────────────────────────────────────────────────────────────────────
    async def _resolve_channel(self, guild, channel_id: Any):
        try:
            channel_id = int(channel_id)
        except (TypeError, ValueError):
            return None
        get_channel = getattr(guild, "get_channel", None)
        channel = get_channel(channel_id) if callable(get_channel) else None
        if channel is not None:
            return channel
        fetch_channel = getattr(guild, "fetch_channel", None)
        if callable(fetch_channel):
            try:
                return await fetch_channel(channel_id)
            except Exception:
                return None
        return None

    async def _resolve_member(self, guild, member_id: Any):
        try:
            member_id = int(member_id)
        except (TypeError, ValueError):
            return None
        get_member = getattr(guild, "get_member", None)
        member = get_member(member_id) if callable(get_member) else None
        if member is not None:
            return member
        fetch_member = getattr(guild, "fetch_member", None)
        if callable(fetch_member):
            try:
                return await fetch_member(member_id)
            except Exception:
                return None
        return None

    def _build_embed(self, data: dict[str, Any]) -> Optional[discord.Embed]:
        title = str(data.get("embed_title") or "").strip()
        description = str(data.get("embed_description") or "").strip()
        fields = data.get("embed_fields") or []
        if not (title or description or fields):
            return None
        color = data.get("embed_color")
        try:
            color_value = int(str(color).replace("#", ""), 16) if color else 0x5865F2
        except (TypeError, ValueError):
            color_value = 0x5865F2
        embed = discord.Embed(
            title=title[:256] or None,
            description=description[:4000] or None,
            color=color_value,
        )
        if data.get("embed_footer"):
            embed.set_footer(text=str(data["embed_footer"])[:2048])
        if data.get("embed_image"):
            embed.set_image(url=str(data["embed_image"]))
        if data.get("embed_thumbnail"):
            embed.set_thumbnail(url=str(data["embed_thumbnail"]))
        for field in list(fields)[:25]:
            if not isinstance(field, dict):
                continue
            name = str(field.get("name") or "").strip()
            value = str(field.get("value") or "").strip()
            if name and value:
                embed.add_field(name=name[:256], value=value[:1024], inline=bool(field.get("inline")))
        return embed

    async def _handle_send(self, request):
        try:
            data = await request.json()
        except Exception:
            data = {}
        guild_id = data.get("guild_id")
        channel_id = data.get("channel_id")
        content = str(data.get("content") or "")
        get_guild = getattr(self.bot, "get_guild", None)
        try:
            guild = get_guild(int(guild_id)) if callable(get_guild) else None
        except (TypeError, ValueError):
            guild = None
        if guild is None:
            return _json_error("Guild not found", 404)
        channel = await self._resolve_channel(guild, channel_id)
        if channel is None:
            return _json_error("Channel not found", 404)

        embed = self._build_embed(data)
        allowed_mentions = discord.AllowedMentions.none()
        try:
            if embed is not None:
                message = await channel.send(content or None, embed=embed, allowed_mentions=allowed_mentions)
            else:
                if not content.strip():
                    return _json_error("Le message est vide", 400)
                message = await channel.send(content, allowed_mentions=allowed_mentions)
        except discord.Forbidden:
            return _json_error("Le bot n'a pas la permission d'envoyer un message dans ce salon", 403)
        except discord.HTTPException as exc:
            logger.exception("Erreur d'envoi du message")
            return _json_error(f"Discord a refusé le message : {exc}", 502)

        return web.json_response(
            {
                "success": True,
                "message_id": str(getattr(message, "id", "")) if message is not None else "",
            }
        )

    # ─────────────────────────────────────────────────────────────────────
    # Page principale (SPA)
    # ─────────────────────────────────────────────────────────────────────
    async def _handle_index(self, request):
        # Discord renvoie le code OAuth2 sur l'URI configurée. Le panneau
        # accepte donc la racine (URI historique) et /auth/callback.
        query = getattr(request, "query", {}) or {}
        if query.get("code") or query.get("state"):
            return await self._handle_auth_callback(request)

        session = self._get_session(request)
        if session is None and self.local_access and self._is_loopback(request):
            session = self._local_session()
        if session is None:
            return web.Response(text=self._login_page(), content_type="text/html")
        response = web.Response(text=self._dashboard_page(session), content_type="text/html")
        self._set_csrf_cookie(response, session)
        return response

    def _login_page(self) -> str:
        return """<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="color-scheme" content="dark light">
<title>Connexion — Cocomu Console</title>
<style>
:root {
  color-scheme: dark;
  --bg: #0e1014; --surface: #161a21; --surface-2: #1b2029;
  --border: #262d38; --text: #e8ebf1; --text-2: #a9b3c2; --text-3: #768193;
  --accent: #5b7cfa; --accent-hover: #708cff; --danger: #f0645c;
  --radius: 12px;
  --font: "Inter", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
}
@media (prefers-color-scheme: light) {
  :root {
    color-scheme: light;
    --bg: #f4f6f9; --surface: #ffffff; --surface-2: #f1f3f7;
    --border: #e0e4ea; --text: #11151c; --text-2: #4c5767; --text-3: #6d7889;
    --accent: #3d5bf5; --accent-hover: #2f4ce4; --danger: #d1242f;
  }
}
*, *::before, *::after { box-sizing: border-box; }
html, body { height: 100%; }
body {
  margin: 0; min-height: 100vh; display: grid; place-items: center; padding: 24px;
  background: var(--bg); color: var(--text);
  font-family: var(--font); font-size: 14px; line-height: 1.55;
  -webkit-font-smoothing: antialiased; text-rendering: optimizeLegibility;
}
.login { width: 100%; max-width: 400px; }
.brand { display: flex; align-items: center; gap: 10px; margin-bottom: 22px; }
.brand-mark {
  width: 30px; height: 30px; border-radius: 8px; display: grid; place-items: center;
  background: var(--accent); color: #fff; flex: none;
}
.brand-mark svg { width: 17px; height: 17px; }
.brand-name { font-size: 14px; font-weight: 600; letter-spacing: -.01em; }
.brand-tag {
  font-size: 10.5px; font-weight: 600; letter-spacing: .09em; text-transform: uppercase;
  color: var(--text-3); border: 1px solid var(--border); border-radius: 5px; padding: 2px 6px;
}
.card {
  background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
  padding: 28px;
}
h1 { margin: 0 0 8px; font-size: 20px; font-weight: 620; letter-spacing: -.02em; }
p { margin: 0 0 22px; color: var(--text-2); font-size: 13.5px; }
a.login-btn {
  display: flex; width: 100%; align-items: center; justify-content: center; gap: 9px;
  padding: 11px 16px; border-radius: 8px; background: var(--accent); color: #fff;
  font-size: 13.5px; font-weight: 600; text-decoration: none;
  transition: background-color .15s ease;
}
a.login-btn:hover { background: var(--accent-hover); }
a.login-btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
a.login-btn svg { width: 17px; height: 17px; flex: none; }
.note { margin: 18px 0 0; font-size: 12px; color: var(--text-3); }
</style>
</head>
<body>
  <main class="login">
    <div class="brand">
      <span class="brand-mark" aria-hidden="true">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>
      </span>
      <span class="brand-name">Cocomu</span>
      <span class="brand-tag">Console</span>
    </div>
    <section class="card">
      <h1>Connexion requise</h1>
      <p>Identifiez-vous avec Discord pour gérer la modération, la communauté et la configuration de vos serveurs.</p>
      <a class="login-btn" href="/auth/login">
        <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M20.32 4.37a19.8 19.8 0 0 0-4.89-1.52.07.07 0 0 0-.08.04c-.21.38-.44.87-.6 1.25a18.3 18.3 0 0 0-5.5 0c-.16-.39-.4-.87-.61-1.25a.08.08 0 0 0-.08-.04c-1.71.3-3.36.81-4.89 1.52a.07.07 0 0 0-.03.03C.53 9.05-.32 13.58.1 18.06a.08.08 0 0 0 .03.05 19.9 19.9 0 0 0 5.99 3.03.08.08 0 0 0 .09-.03c.46-.63.87-1.29 1.22-1.99a.08.08 0 0 0-.04-.11 13.1 13.1 0 0 1-1.87-.89.08.08 0 0 1-.01-.13c.13-.09.25-.19.37-.29a.07.07 0 0 1 .08-.01c3.93 1.79 8.18 1.79 12.06 0a.07.07 0 0 1 .08.01c.12.1.24.2.37.29a.08.08 0 0 1-.01.13c-.6.35-1.22.64-1.87.89a.08.08 0 0 0-.04.11c.36.7.77 1.36 1.22 1.99a.08.08 0 0 0 .09.03 19.8 19.8 0 0 0 6-3.03.08.08 0 0 0 .03-.05c.5-5.18-.84-9.67-3.55-13.66a.06.06 0 0 0-.03-.03ZM8.02 15.33c-1.18 0-2.16-1.08-2.16-2.42 0-1.33.96-2.42 2.16-2.42 1.21 0 2.18 1.1 2.16 2.42 0 1.34-.96 2.42-2.16 2.42Zm7.98 0c-1.18 0-2.16-1.08-2.16-2.42 0-1.33.96-2.42 2.16-2.42 1.21 0 2.18 1.1 2.16 2.42 0 1.34-.95 2.42-2.16 2.42Z"/></svg>
        Continuer avec Discord
      </a>
      <p class="note">Seuls les serveurs où vous disposez des permissions nécessaires apparaissent.</p>
    </section>
  </main>
</body>
</html>"""

    def _dashboard_page(self, session: dict[str, Any]) -> str:
        try:
            app_js = (DASHBOARD_DIR / "app.js").read_text(encoding="utf-8")
        except OSError:
            app_js = (
                "(function(){var app=document.getElementById('app');"
                "if(app){app.innerHTML='<div class=\"fatal\"><div class=\"card\"><div class=\"card-body\">"
                "<h2>Interface indisponible</h2><p class=\"muted text-sm\">Le fichier app.js est introuvable.</p>"
                "<button class=\"btn primary\" onclick=\"location.reload()\">Recharger</button>"
                "</div></div></div>';}})();\n"
            )
        try:
            css = (DASHBOARD_DIR / "style.css").read_text(encoding="utf-8")
        except OSError:
            css = "body{font-family:system-ui;background:#0b0e18;color:#eef1ff;margin:0}"
        boot = {
            "csrf": str(session.get("csrf", "")),
            "user": {
                "id": str(session.get("user_id", "")),
                "username": str(session.get("username", "Utilisateur")),
                "local": bool(session.get("local")),
                "owner": self._is_owner(session),
            },
            "local": bool(session.get("local")),
            "configFields": CONFIG_FIELDS,
            "logEvents": LOG_EVENT_TYPES,
            "automodRuleTypes": AUTOMOD_RULE_TYPES,
            "automodActions": AUTOMOD_ACTIONS,
            "radios": list(RADIOS.keys()),
        }
        boot_json = json.dumps(boot, ensure_ascii=False).replace("<", "\\u003c")
        return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="color-scheme" content="dark light">
<meta name="theme-color" content="#0e1014">
<title>Cocomu Console — {escape(str(session.get("username", "Bot")))}</title>
<style>{css}</style>
</head>
<body>
<div id="app">
<div class="boot-screen">
  <div class="boot-card">
    <span class="boot-logo" aria-hidden="true">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>
    </span>
    <div class="spinner" role="status" aria-label="Chargement"></div>
    <span class="label">Chargement de la console…</span>
    <span class="sub">Récupération de vos serveurs et de la configuration.</span>
  </div>
</div>
</div>
<noscript><div class="fatal"><div class="card"><div class="card-body"><h2>JavaScript requis</h2><p class="muted text-sm">Activez JavaScript pour utiliser la console.</p></div></div></div></noscript>
<script>window.DASHBOARD_BOOT = {boot_json};</script>
<script>
{app_js}
</script>
</body>
</html>"""

    async def _handle_static(self, request):
        name = request.match_info.get("name", "")
        if name not in {"app.js", "style.css", "index.html"}:
            raise web.HTTPNotFound()
        path = DASHBOARD_DIR / name
        if not path.exists():
            raise web.HTTPNotFound()
        content_type = "text/javascript" if name.endswith(".js") else "text/css"
        if name.endswith(".html"):
            content_type = "text/html"
        return web.Response(text=path.read_text(encoding="utf-8"), content_type=content_type)

    async def start(self):
        self.runner = web.AppRunner(self.app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, self.host, self.port)
        await site.start()
        logger.info("Dashboard disponible sur http://%s:%s", self.host, self.port)

    async def stop(self):
        if self.runner is not None:
            await self.runner.cleanup()
            self.runner = None

    # ─────────────────────────────────────────────────────────────────────
    # Accès base de données (tolérant aux mocks / aux cogs non chargés)
    # ─────────────────────────────────────────────────────────────────────
    def _db(self):
        return getattr(self.bot, "db", None)

    def _call_db(self, name: str, *args, default: Any = None, **kwargs) -> Any:
        db = self._db()
        method = getattr(db, name, None) if db is not None else None
        if not callable(method):
            return default
        try:
            result = method(*args, **kwargs)
        except Exception:
            logger.debug("Échec db.%s", name, exc_info=True)
            return default
        return default if result is None else result

    def _db_rows(self, name: str, *args) -> list[dict[str, Any]]:
        return _rows(self._call_db(name, *args, default=[]))

    def _get_config_value(self, guild_id: Any, key: str) -> Any:
        value = self._call_db("get_config", guild_id, key, None, default=None)
        if value is not None:
            return value
        db = self._db()
        cache = getattr(db, "_config_cache", None) if db is not None else None
        if cache is None:
            return None
        for candidate in (guild_id, int(guild_id) if str(guild_id).isdigit() else guild_id, str(guild_id)):
            if (candidate, key) in cache:
                return cache[(candidate, key)]
        return None

    def _set_config_value(self, guild_id: Any, key: str, value: Any) -> None:
        self._call_db("set_config_immediate", guild_id, key, value)
        # Certaines versions de la base n'ont que set_config.
        method = getattr(self._db(), "set_config_immediate", None)
        if not callable(method):
            self._call_db("set_config", guild_id, key, value)

    def _get_cog(self, name: str):
        get_cog = getattr(self.bot, "get_cog", None)
        if not callable(get_cog):
            return None
        try:
            return get_cog(name)
        except Exception:
            return None

    def _name_for(self, guild, user_id: Any) -> str:
        member = self._call_member(guild, user_id)
        if member is not None:
            return str(getattr(member, "display_name", getattr(member, "name", user_id)))
        return str(user_id)

    def _call_member(self, guild, user_id: Any):
        if guild is None or user_id in (None, "", 0, "0"):
            return None
        get_member = getattr(guild, "get_member", None)
        if not callable(get_member):
            return None
        try:
            return get_member(int(user_id))
        except (TypeError, ValueError):
            return None

    # ─────────────────────────────────────────────────────────────────────
    # Données du dashboard
    # ─────────────────────────────────────────────────────────────────────
    async def _handle_dashboard_data(self, request):
        session = self._get_session(request)
        if session is None:
            return _json_error("Authentification Discord requise", 401)
        query = getattr(request, "query", None) or {}
        raw_guild_id = query.get("guild_id") if hasattr(query, "get") else None
        if not raw_guild_id:
            return _json_error("guild_id manquant", 400)
        try:
            guild_id = int(raw_guild_id)
        except (TypeError, ValueError):
            return _json_error("guild_id invalide", 400)

        perms = self._permissions_for(session, guild_id)
        admin = self._is_admin(perms)
        moderator = self._is_moderator(perms)
        get_guild = getattr(self.bot, "get_guild", None)
        guild = get_guild(guild_id) if callable(get_guild) else None
        if guild is None:
            return _json_error("Guild not found", 404)

        self._call_db("flush")
        user_id = str(session.get("user_id", "0"))
        member = self._call_member(guild, user_id)

        payload: dict[str, Any] = {
            "guild": {
                "id": str(guild_id),
                "name": str(getattr(guild, "name", "Serveur")),
                "member_count": int(getattr(guild, "member_count", 0) or 0),
                "icon": str(getattr(guild, "icon", "") or ""),
                "owner_id": str(getattr(guild, "owner_id", "") or ""),
            },
            "permissions": {
                "moderator": moderator,
                "admin": admin,
                "owner": self._is_owner(session),
            },
            "me": {
                "id": user_id,
                "name": str(getattr(member, "display_name", session.get("username", "Membre"))),
                "xp": self._call_db("get_total_xp", guild_id, int(user_id or 0), default=0),
                "level": self._call_db("get_level", guild_id, int(user_id or 0), default=0),
                "badges": _safe_value(self._call_db("get_badges", guild_id, int(user_id or 0), default=[])),
                "warnings": _safe_value(self._call_db("count_warnings", guild_id, int(user_id or 0), default=0)),
            },
            "stats": {
                "channels": len(getattr(guild, "text_channels", []) or []),
                "roles": len(getattr(guild, "roles", []) or []),
                "members": int(getattr(guild, "member_count", 0) or 0),
            },
            "channels": [
                {"id": str(getattr(channel, "id", "")), "name": str(getattr(channel, "name", ""))}
                for channel in (getattr(guild, "text_channels", []) or [])
            ],
            "voice_channels": [
                {"id": str(getattr(channel, "id", "")), "name": str(getattr(channel, "name", ""))}
                for channel in (getattr(guild, "voice_channels", []) or [])
            ],
            "categories": [
                {"id": str(getattr(channel, "id", "")), "name": str(getattr(channel, "name", ""))}
                for channel in (getattr(guild, "categories", []) or [])
            ],
            "members": [
                {
                    "id": str(getattr(item, "id", "")),
                    "name": str(getattr(item, "display_name", getattr(item, "name", ""))),
                    "bot": bool(getattr(item, "bot", False)),
                }
                for item in list(getattr(guild, "members", []) or [])[:1000]
            ],
            "leaderboard": _safe_value(self._call_db("leaderboard", guild_id, 10, default=[])),
            "bump_leaderboard": _safe_value(self._call_db("get_bumpers_leaderboard", guild_id, 10, default=[])),
            "hourly_ranking": _safe_value(self._call_db("get_hourly_ranking", guild_id, default={})),
            "my_quests": _safe_value(self._call_db("get_active_quests", guild_id, int(user_id or 0), default=[])),
            "meme_templates": _safe_value(self._call_db("get_meme_templates", guild_id, default=[])),
        }

        if moderator:
            roles = [
                {
                    "id": str(getattr(role, "id", "")),
                    "name": str(getattr(role, "name", "")),
                    "color": str(getattr(role, "color", "")),
                    "position": int(getattr(role, "position", 0) or 0),
                }
                for role in (getattr(guild, "roles", []) or [])
            ]
            payload.update(
                {
                    "roles": roles,
                    "mod_cases": _safe_value(self._call_db("get_mod_cases", guild_id, None, False, 50, default=[])),
                    "bans": _safe_value(self._call_db("get_bans", guild_id, default=[])),
                    "reports": _safe_value(self._call_db("get_reports", guild_id, None, 50, default=[])),
                    "tickets": _safe_value(self._call_db("get_tickets", guild_id, None, None, 50, default=[])),
                    "ticket_categories": _safe_value(self._call_db("get_ticket_categories", guild_id, False, default=[])),
                    "ticket_blacklist": _safe_value(self._call_db("get_ticket_blacklist", guild_id, default=[])),
                    "audit_logs": _safe_value(self._call_db("get_audit_logs", guild_id, None, None, 50, default=[])),
                    "automod_rules": _safe_value(self._call_db("get_automod_rules", guild_id, default=[])),
                    "automod_exemptions": _safe_value(self._call_db("get_automod_exemptions", guild_id, default=[])),
                    "antiraid": _safe_value(self._call_db("get_antiraid_config", guild_id, default={})),
                    "warning_thresholds": _safe_value(self._call_db("get_warning_thresholds", guild_id, default=[])),
                    "log_channels": _safe_value(self._call_db("get_log_channels", guild_id, default=[])),
                    "auto_reactions": _safe_value(self._call_db("get_auto_reactions", guild_id, default=[])),
                    "giveaways": _safe_value(self._call_db("get_guild_giveaways", guild_id, None, 100, default=[])),
                    "reminders": _safe_value(self._call_db("get_guild_reminders", guild_id, True, default=[])),
                    "recurring_reminder": _safe_value(self._call_db("get_recurring_reminder", guild_id, default={})),
                    "bump_data": _safe_value(self._call_db("get_bump_data", guild_id, default={})),
                    "network_code": self._get_config_value(guild_id, "network_code"),
                    "ai_backend": self._get_config_value(guild_id, "ai_backend"),
                    "ai_memory": self._parse_facts(self._get_config_value(guild_id, "ai_memory_facts")),
                    "radio": {
                        "stations": list(RADIOS.keys()),
                        "playing": self._radio_status(guild),
                    },
                }
            )

        if admin:
            payload["pending_quests"] = _safe_value(self._call_db("get_pending_quests", guild_id, default=[]))
            payload["configuration"] = {
                key: _safe_value(self._get_config_value(guild_id, key))
                for key in CONFIG_FIELDS
                if self._get_config_value(guild_id, key) is not None
            }
            payload["ai_backends"] = self._ai_backend_status()

        return web.json_response(_safe_value(payload))

    @staticmethod
    def _parse_facts(raw: Any) -> list[str]:
        if isinstance(raw, list):
            return [str(item) for item in raw]
        if not raw:
            return []
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return []
        return [str(item) for item in data] if isinstance(data, list) else []

    def _radio_status(self, guild) -> dict[str, Any]:
        voice_client = getattr(guild, "voice_client", None)
        if voice_client is None:
            return {"connected": False, "channel": ""}
        return {
            "connected": bool(getattr(voice_client, "is_connected", lambda: False)()),
            "playing": bool(getattr(voice_client, "is_playing", lambda: False)()),
            "channel": str(getattr(getattr(voice_client, "channel", None), "name", "")),
        }

    def _ai_backend_status(self) -> list[dict[str, Any]]:
        cog = self._get_cog("AiMemory")
        engine = getattr(cog, "AI_ENGINE", None) or None
        try:
            from cogs.ai_engine import AI_ENGINE

            engine = AI_ENGINE
        except Exception:
            pass
        current = self._get_config_value(0, "ai_backend") or ""
        status = getattr(engine, "status", None)
        if not callable(status):
            return []
        try:
            return [_as_dict(row) for row in status(current)]
        except Exception:
            return []

    # ─────────────────────────────────────────────────────────────────────
    # Lectures spécialisées
    # ─────────────────────────────────────────────────────────────────────
    def _guild_from_query(self, request) -> tuple[Any, Any]:
        query = getattr(request, "query", None) or {}
        raw = query.get("guild_id") if hasattr(query, "get") else None
        if not raw:
            return None, _json_error("guild_id manquant", 400)
        try:
            guild_id = int(raw)
        except (TypeError, ValueError):
            return None, _json_error("guild_id invalide", 400)
        get_guild = getattr(self.bot, "get_guild", None)
        guild = get_guild(guild_id) if callable(get_guild) else None
        if guild is None:
            return None, _json_error("Guild not found", 404)
        return (guild_id, guild), None

    async def _handle_warnings(self, request):
        session = self._get_session(request)
        if session is None:
            return _json_error("Authentification Discord requise", 401)
        parsed, error = self._guild_from_query(request)
        if error is not None:
            return error
        guild_id, guild = parsed
        query = request.query
        raw_member = query.get("member_id") or session.get("user_id", "0")
        try:
            member_id = int(raw_member)
        except (TypeError, ValueError):
            return _json_error("member_id invalide", 400)
        perms = self._permissions_for(session, guild_id)
        if member_id != int(session.get("user_id", "0") or 0) and not self._is_moderator(perms):
            return _json_error("Vous n'avez pas la permission de consulter les avertissements d'un autre membre", 403)
        warnings = _safe_value(self._call_db("get_warnings", guild_id, member_id, default=[]))
        return web.json_response(
            {
                "guild_id": str(guild_id),
                "member_id": str(member_id),
                "name": self._name_for(guild, member_id),
                "warnings": warnings,
                "count": len(warnings),
            }
        )

    async def _handle_audit(self, request):
        session = self._get_session(request)
        if session is None:
            return _json_error("Authentification Discord requise", 401)
        parsed, error = self._guild_from_query(request)
        if error is not None:
            return error
        guild_id, _guild = parsed
        perms = self._permissions_for(session, guild_id)
        if not self._is_moderator(perms):
            return _json_error("Permission refusée", 403)
        query = request.query
        event_type = query.get("event_type") or None
        try:
            limit = min(200, max(1, int(query.get("limit", 50))))
        except (TypeError, ValueError):
            limit = 50
        return web.json_response(
            {"logs": _safe_value(self._call_db("get_audit_logs", guild_id, event_type, None, limit, default=[]))}
        )

    async def _handle_reports(self, request):
        session = self._get_session(request)
        if session is None:
            return _json_error("Authentification Discord requise", 401)
        parsed, error = self._guild_from_query(request)
        if error is not None:
            return error
        guild_id, _guild = parsed
        if not self._is_moderator(self._permissions_for(session, guild_id)):
            return _json_error("Permission refusée", 403)
        query = request.query
        status = query.get("status") or None
        return web.json_response(
            {"reports": _safe_value(self._call_db("get_reports", guild_id, status, 100, default=[]))}
        )

    async def _handle_cases(self, request):
        session = self._get_session(request)
        if session is None:
            return _json_error("Authentification Discord requise", 401)
        parsed, error = self._guild_from_query(request)
        if error is not None:
            return error
        guild_id, _guild = parsed
        if not self._is_moderator(self._permissions_for(session, guild_id)):
            return _json_error("Permission refusée", 403)
        query = request.query
        raw_member = query.get("member_id") or None
        try:
            member_id = int(raw_member) if raw_member else None
        except (TypeError, ValueError):
            return _json_error("member_id invalide", 400)
        return web.json_response(
            {"cases": _safe_value(self._call_db("get_mod_cases", guild_id, member_id, False, 100, default=[]))}
        )

    async def _handle_tickets(self, request):
        session = self._get_session(request)
        if session is None:
            return _json_error("Authentification Discord requise", 401)
        parsed, error = self._guild_from_query(request)
        if error is not None:
            return error
        guild_id, _guild = parsed
        query = request.query
        raw_member = query.get("member_id") or None
        member_id = None
        if raw_member:
            try:
                member_id = int(raw_member)
            except (TypeError, ValueError):
                return _json_error("member_id invalide", 400)
        is_mod = self._is_moderator(self._permissions_for(session, guild_id))
        if not is_mod:
            member_id = int(session.get("user_id", "0") or 0)
        tickets = _safe_value(self._call_db("get_tickets", guild_id, member_id, None, 100, default=[]))
        return web.json_response({"tickets": tickets, "moderator": is_mod})

    async def _handle_giveaways(self, request):
        session = self._get_session(request)
        if session is None:
            return _json_error("Authentification Discord requise", 401)
        parsed, error = self._guild_from_query(request)
        if error is not None:
            return error
        guild_id, _guild = parsed
        return web.json_response(
            {"giveaways": _safe_value(self._call_db("get_guild_giveaways", guild_id, None, 100, default=[]))}
        )

    async def _handle_reminders(self, request):
        session = self._get_session(request)
        if session is None:
            return _json_error("Authentification Discord requise", 401)
        parsed, error = self._guild_from_query(request)
        if error is not None:
            return error
        guild_id, _guild = parsed
        is_mod = self._is_moderator(self._permissions_for(session, guild_id))
        raw_member = request.query.get("member_id") or None
        member_id = None
        if raw_member:
            try:
                member_id = int(raw_member)
            except (TypeError, ValueError):
                return _json_error("member_id invalide", 400)
        if not is_mod:
            member_id = int(session.get("user_id", "0") or 0)
        reminders = _safe_value(self._call_db("get_guild_reminders", guild_id, True, default=[]))
        if member_id:
            reminders = [row for row in reminders if str(_field(row, "user_id")) == str(member_id)]
        return web.json_response(
            {
                "reminders": reminders,
                "recurring": _safe_value(self._call_db("get_recurring_reminder", guild_id, default={})),
            }
        )

    async def _handle_leaderboard(self, request):
        session = self._get_session(request)
        if session is None:
            return _json_error("Authentification Discord requise", 401)
        parsed, error = self._guild_from_query(request)
        if error is not None:
            return error
        guild_id, _guild = parsed
        try:
            limit = min(100, max(1, int(request.query.get("limit", 20))))
        except (TypeError, ValueError):
            limit = 20
        # Synchronise le cache XP avant de lire le classement (voir Database.leaderboard).
        self._call_db("flush")
        return web.json_response(
            {
                "leaderboard": _safe_value(self._call_db("leaderboard", guild_id, limit, default=[])),
                "bumpers": _safe_value(self._call_db("get_bumpers_leaderboard", guild_id, limit, default=[])),
            }
        )

    # ─────────────────────────────────────────────────────────────────────
    # Annonce globale (propriétaire du bot uniquement)
    # ─────────────────────────────────────────────────────────────────────
    async def _handle_broadcast(self, request):
        session = self._get_session(request)
        if not self._is_owner(session):
            return _json_error("Only the configured bot owner can broadcast", 403)
        try:
            data = await request.json()
        except Exception:
            data = {}
        content = str(data.get("content") or "").strip()
        if not content:
            return _json_error("Le contenu de l'annonce est vide", 400)
        sent = 0
        failed = 0
        for guild in getattr(self.bot, "guilds", []) or []:
            channel = None
            channel_id = self._get_config_value(getattr(guild, "id", 0), "global_channel")
            if channel_id:
                channel = await self._resolve_channel(guild, channel_id)
            if channel is None:
                for candidate in (getattr(guild, "text_channels", []) or []):
                    bot_member = getattr(guild, "me", None)
                    permissions_for = getattr(candidate, "permissions_for", None)
                    if bot_member is not None and callable(permissions_for):
                        try:
                            if permissions_for(bot_member).send_messages:
                                channel = candidate
                                break
                        except Exception:
                            continue
            if channel is None:
                failed += 1
                continue
            try:
                embed = self._build_embed(data)
                if embed is not None:
                    await channel.send(content, embed=embed, allowed_mentions=discord.AllowedMentions.none())
                else:
                    await channel.send(content, allowed_mentions=discord.AllowedMentions.none())
                sent += 1
            except Exception:
                logger.exception("Échec de l'annonce globale sur %s", getattr(guild, "id", "?"))
                failed += 1
        return web.json_response({"success": True, "sent": sent, "failed": failed})

    # ─────────────────────────────────────────────────────────────────────
    # Répartiteur d'actions
    # ─────────────────────────────────────────────────────────────────────
    ADMIN_ACTIONS = {
        "set_config", "welcome_set", "suggestion_config", "ticket_config",
        "bump_config", "bump_set_count", "bump_reset", "bump_disable",
        "antiraid_set", "antiraid_lockdown", "antiraid_unlockdown",
        "automod_rule_add", "automod_rule_update", "automod_rule_delete",
        "automod_exemption_add", "automod_exemption_remove",
        "log_set", "log_remove", "xp_set_level_role",
        "quest_create", "quest_approve", "remind_recurring_set", "remind_recurring_stop",
        "hourly_ranking_config",
        "auto_react_add", "auto_react_remove", "auto_react_toggle",
        "ai_backend", "ai_memory_add", "ai_memory_remove", "ai_memory_clear",
        "network_create", "network_join", "network_leave",
    }
    MOD_ACTIONS = {
        "clear", "purge", "warn", "unwarn", "clearwarnings", "timeout", "untimeout",
        "ban", "unban", "softban", "lock", "unlock", "slowmode", "nickname",
        "set_nickname", "set_case_reason", "lockdown", "unlockdown",
        "report_create", "report_update", "ticket_close", "ticket_reopen", "ticket_add",
        "automod_test", "log_test", "role_add", "role_remove", "giveaway_create",
        "giveaway_end", "giveaway_edit", "giveaway_cancel", "giveaway_reroll",
        "giveaway_remove_participant", "radio_play", "radio_stop", "send_message",
        "embed", "announcement",
    }

    @staticmethod
    def _parse_int(value: Any, default: int = 0) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _parse_bool(value: Any, default: bool = False) -> bool:
        if value is None:
            return default
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in {"1", "true", "yes", "oui", "on"}

    @staticmethod
    def _parse_duration(value: Any) -> int:
        """Convertit « 10m », « 2h », « 1d » ou un nombre de secondes."""
        if isinstance(value, (int, float)):
            return max(0, int(value))
        text = str(value or "").strip().lower()
        if not text:
            return 0
        if text.isdigit():
            return int(text)
        total = 0
        found = False
        for amount, unit in re.findall(r"(\d+)\s*([smhdw])", text):
            found = True
            total += int(amount) * {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}[unit]
        return total if found else 0

    def _invalidate_automod(self, guild_id: Any) -> None:
        cog = self._get_cog("Automod")
        invalidate = getattr(cog, "invalidate_cache", None) if cog else None
        if callable(invalidate):
            try:
                invalidate(int(guild_id))
            except Exception:
                pass

    async def _set_server_lockdown(self, guild, locked: bool) -> int:
        count = 0
        default_role = getattr(guild, "default_role", None)
        for channel in getattr(guild, "text_channels", []) or []:
            set_permissions = getattr(channel, "set_permissions", None)
            if default_role is None or not callable(set_permissions):
                continue
            try:
                await set_permissions(
                    default_role,
                    send_messages=False if locked else None,
                    reason="Verrouillage depuis le dashboard" if locked else "Déverrouillage depuis le dashboard",
                )
                count += 1
            except Exception:
                logger.debug("Impossible de verrouiller %s", getattr(channel, "id", "?"), exc_info=True)
        cog = self._get_cog("AntiRaid")
        active = getattr(cog, "_lockdown_active", None) if cog else None
        if isinstance(active, set):
            try:
                if locked:
                    active.add(int(getattr(guild, "id", 0)))
                else:
                    active.discard(int(getattr(guild, "id", 0)))
            except (TypeError, ValueError):
                pass
        return count

    async def _handle_action(self, request):
        try:
            data = await request.json()
        except Exception:
            data = {}
        if not isinstance(data, dict):
            data = {}
        session = self._get_session(request)
        if session is None:
            return _json_error("Authentification Discord requise", 401)

        action = str(data.get("action") or "").strip().lower().replace("-", "_").replace(" ", "_")
        if not action:
            return _json_error("Action manquante", 400)
        raw_guild_id = data.get("guild_id")
        if raw_guild_id in (None, ""):
            return _json_error("guild_id manquant", 400)
        guild_id = self._parse_int(raw_guild_id, 0)
        if not guild_id:
            return _json_error("guild_id invalide", 400)

        perms = self._permissions_for(session, guild_id)
        admin = self._is_admin(perms)
        moderator = self._is_moderator(perms)
        actor_id = self._parse_int(session.get("user_id", 0), 0)

        if action == "clear":
            if not moderator:
                return _json_error("Vous n'avez pas la permission d'utiliser cette action", 403)
            if not self._parse_bool(data.get("confirmed")):
                return _json_error("Confirmation requise pour supprimer des messages", 400)
        elif action in self.ADMIN_ACTIONS and not admin:
            return _json_error("Cette action nécessite les permissions administrator", 403)
        elif action in self.MOD_ACTIONS and not moderator:
            return _json_error("Vous n'avez pas la permission d'utiliser cette action", 403)

        get_guild = getattr(self.bot, "get_guild", None)
        guild = get_guild(guild_id) if callable(get_guild) else None
        if guild is None:
            return _json_error("Guild not found", 404)

        # Bump : accessible à tout membre connecté, avec cooldown.
        if action == "bump":
            bump_result = await self._action_bump(guild, guild_id, actor_id, data)
            if isinstance(bump_result, web.Response):
                return bump_result
            return web.json_response({"success": True, **(bump_result if isinstance(bump_result, dict) else {})})

        handler = getattr(self, f"_action_{action}", None)
        if not callable(handler):
            return _json_error(f"Action inconnue : {action}", 400)
        try:
            result = await handler(guild, guild_id, actor_id, data, perms)
        except discord.Forbidden:
            return _json_error("Permission Discord insuffisante", 403)
        except discord.HTTPException as exc:
            logger.exception("Erreur Discord pendant l'action %s", action)
            return _json_error(f"Discord a refusé l'action : {exc}", 502)
        except Exception as exc:
            logger.exception("Erreur pendant l'action %s", action)
            return _json_error(f"L'action a échoué : {exc}", 500)
        if isinstance(result, web.Response):
            return result
        return web.json_response({"success": True, **(result if isinstance(result, dict) else {})})

    # ─────────────────────────────────────────────────────────────────────
    # Configuration
    # ─────────────────────────────────────────────────────────────────────
    async def _action_set_config(self, guild, guild_id, actor_id, data, perms):
        key = str(data.get("key") or "").strip()
        if key not in CONFIG_FIELDS:
            return _json_error("Clé de configuration refusée", 400)
        value = data.get("value")
        if isinstance(value, bool):
            value = "true" if value else "false"
        elif value is None:
            value = ""
        else:
            value = str(value)
        self._set_config_value(guild_id, key, value)
        self._call_db("add_audit_log", guild_id, "config", actor_id, actor_id, {"key": key})
        return {"key": key, "value": value}

    async def _action_xp_set_level_role(self, guild, guild_id, actor_id, data, perms):
        level = self._parse_int(data.get("level"), 0)
        if not 1 <= level <= 100:
            return _json_error("Niveau invalide", 400)
        role_id = data.get("role_id") or ""
        self._set_config_value(guild_id, f"level_role_{level}", str(role_id))
        if data.get("rarity"):
            self._set_config_value(guild_id, f"level_role_rarity_{level}", str(data["rarity"]))
        return {"level": level, "role_id": str(role_id)}

    # ─────────────────────────────────────────────────────────────────────
    # Modération
    # ─────────────────────────────────────────────────────────────────────
    async def _action_clear(self, guild, guild_id, actor_id, data, perms, *, purge=False):
        channel = await self._resolve_channel(guild, data.get("channel_id"))
        if channel is None:
            return _json_error("Salon introuvable", 404)
        amount = data.get("amount")
        limit = None if amount in (None, "", 0, "0") else min(100, max(1, self._parse_int(amount, 10)))
        check = None
        if purge:
            needle = str(data.get("contains") or "").lower().strip()
            only_user = self._parse_int(data.get("member_id") or data.get("user_id"), 0) or None

            def check(message):
                if only_user and getattr(getattr(message, "author", None), "id", 0) != only_user:
                    return False
                if needle and needle not in str(getattr(message, "content", "")).lower():
                    return False
                return True

        try:
            kwargs = {"reason": f"Suppression depuis le dashboard par {actor_id}"}
            if check is not None:
                kwargs["check"] = check
            deleted = await channel.purge(limit=limit, bulk=True, **kwargs)
        except discord.Forbidden:
            return _json_error("Le bot n'a pas la permission de supprimer des messages ici", 403)
        except Exception as exc:
            logger.exception("Échec de la suppression de messages")
            return _json_error(f"Suppression impossible : {exc}", 502)
        count = len(deleted) if hasattr(deleted, "__len__") else 0
        self._call_db("add_audit_log", guild_id, "clear", None, actor_id, {"channel_id": channel.id, "count": count})
        return {"deleted": count}

    async def _action_purge(self, guild, guild_id, actor_id, data, perms):
        return await self._action_clear(guild, guild_id, actor_id, data, perms, purge=True)

    async def _action_warn(self, guild, guild_id, actor_id, data, perms):
        member_id = self._parse_int(data.get("member_id") or data.get("user_id"), 0)
        if not member_id:
            return _json_error("Membre manquant", 400)
        reason = str(data.get("reason") or "").strip()[:500]
        warn_id = self._call_db("add_warning", guild_id, member_id, actor_id, reason)
        count = self._call_db("count_warnings", guild_id, member_id, default=0)
        self._call_db("create_mod_case", guild_id, "warn", member_id, actor_id, reason)
        member = await self._resolve_member(guild, member_id)
        if member is not None and hasattr(member, "send"):
            try:
                await member.send(f"⚠️ Vous avez été averti sur **{getattr(guild, 'name', 'ce serveur')}**.\nRaison : {reason}")
            except Exception:
                pass
        self._call_db("add_audit_log", guild_id, "warn", member_id, actor_id, {"reason": reason})
        return {"warning_id": warn_id, "count": count}

    async def _action_unwarn(self, guild, guild_id, actor_id, data, perms):
        warn_id = self._parse_int(data.get("warning_id") or data.get("warn_id"), 0)
        if warn_id <= 0:
            return _json_error("ID d'avertissement invalide", 400)
        removed = self._call_db("remove_warning", guild_id, warn_id, default=False)
        self._call_db("add_audit_log", guild_id, "unwarn", None, actor_id, {"warning_id": warn_id})
        return {"removed": bool(removed)}

    async def _action_clearwarnings(self, guild, guild_id, actor_id, data, perms):
        member_id = self._parse_int(data.get("member_id") or data.get("user_id"), 0)
        if not member_id:
            return _json_error("Membre manquant", 400)
        removed = self._call_db("clear_warnings", guild_id, member_id, default=0)
        self._call_db("add_audit_log", guild_id, "clearwarnings", member_id, actor_id, {})
        return {"removed": removed}

    async def _action_timeout(self, guild, guild_id, actor_id, data, perms):
        member = await self._resolve_member(guild, data.get("member_id") or data.get("user_id"))
        if member is None:
            return _json_error("Membre introuvable", 404)
        seconds = self._parse_duration(data.get("duration") or data.get("seconds"))
        if not 1 <= seconds <= 28 * 86400:
            return _json_error("Durée invalide (1s à 28 jours)", 400)
        reason = str(data.get("reason") or "Timeout via le dashboard")[:500]
        await member.timeout(dt.timedelta(seconds=seconds), reason=f"{actor_id} : {reason}")
        self._call_db("create_mod_case", guild_id, "timeout", member.id, actor_id, reason, seconds)
        self._call_db("add_audit_log", guild_id, "timeout", member.id, actor_id, {"seconds": seconds, "reason": reason})
        return {"member_id": str(member.id), "seconds": seconds}

    async def _action_untimeout(self, guild, guild_id, actor_id, data, perms):
        member = await self._resolve_member(guild, data.get("member_id") or data.get("user_id"))
        if member is None:
            return _json_error("Membre introuvable", 404)
        await member.timeout(None, reason=f"Timeout levé via le dashboard par {actor_id}")
        self._call_db("add_audit_log", guild_id, "untimeout", member.id, actor_id, {})
        return {"member_id": str(member.id)}

    async def _action_ban(self, guild, guild_id, actor_id, data, perms):
        member_id = self._parse_int(data.get("member_id") or data.get("user_id"), 0)
        if not member_id:
            return _json_error("Membre manquant", 400)
        reason = str(data.get("reason") or "Ban via le dashboard")[:500]
        delete_days = min(7, max(0, self._parse_int(data.get("delete_message_days"), 0)))
        member = await self._resolve_member(guild, member_id)
        if member is not None and hasattr(member, "ban"):
            await member.ban(reason=reason, delete_message_days=delete_days)
        else:
            await guild.ban(discord.Object(id=member_id), reason=reason, delete_message_days=delete_days)
        self._call_db("add_ban", guild_id, member_id, actor_id, reason, 0)
        self._call_db("create_mod_case", guild_id, "ban", member_id, actor_id, reason)
        self._call_db("add_audit_log", guild_id, "ban", member_id, actor_id, {"reason": reason})
        return {"member_id": str(member_id)}

    async def _action_unban(self, guild, guild_id, actor_id, data, perms):
        member_id = self._parse_int(data.get("member_id") or data.get("user_id"), 0)
        if not member_id:
            return _json_error("Membre manquant", 400)
        reason = str(data.get("reason") or f"Débanni via le dashboard par {actor_id}")[:500]
        await guild.unban(discord.Object(id=member_id), reason=reason)
        self._call_db("remove_ban", guild_id, member_id)
        self._call_db("add_audit_log", guild_id, "unban", member_id, actor_id, {})
        return {"member_id": str(member_id)}

    async def _action_softban(self, guild, guild_id, actor_id, data, perms):
        member = await self._resolve_member(guild, data.get("member_id") or data.get("user_id"))
        if member is None:
            return _json_error("Membre introuvable", 404)
        reason = str(data.get("reason") or "Softban via le dashboard")[:500]
        await member.ban(reason=reason, delete_message_days=1)
        await guild.unban(member.id, reason=reason)
        self._call_db("add_audit_log", guild_id, "softban", member.id, actor_id, {"reason": reason})
        return {"member_id": str(member.id)}

    async def _action_lock(self, guild, guild_id, actor_id, data, perms):
        channel = await self._resolve_channel(guild, data.get("channel_id"))
        if channel is None:
            return _json_error("Salon introuvable", 404)
        await channel.set_permissions(guild.default_role, send_messages=False, reason=f"Verrouillé par {actor_id}")
        return {"channel_id": str(channel.id)}

    async def _action_unlock(self, guild, guild_id, actor_id, data, perms):
        channel = await self._resolve_channel(guild, data.get("channel_id"))
        if channel is None:
            return _json_error("Salon introuvable", 404)
        await channel.set_permissions(guild.default_role, send_messages=None, reason=f"Déverrouillé par {actor_id}")
        return {"channel_id": str(channel.id)}

    async def _action_slowmode(self, guild, guild_id, actor_id, data, perms):
        channel = await self._resolve_channel(guild, data.get("channel_id"))
        if channel is None:
            return _json_error("Salon introuvable", 404)
        seconds = min(21600, max(0, self._parse_int(data.get("seconds"), 0)))
        await channel.edit(slowmode_delay=seconds, reason=f"Mode lent défini par {actor_id}")
        return {"channel_id": str(channel.id), "seconds": seconds}

    async def _action_nickname(self, guild, guild_id, actor_id, data, perms):
        member = await self._resolve_member(guild, data.get("member_id") or data.get("user_id"))
        if member is None:
            return _json_error("Membre introuvable", 404)
        nickname = str(data.get("nickname") or "").strip()[:32] or None
        await member.edit(nick=nickname, reason=f"Pseudo défini par {actor_id}")
        return {"member_id": str(member.id), "nickname": nickname or ""}

    async def _action_set_nickname(self, guild, guild_id, actor_id, data, perms):
        return await self._action_nickname(guild, guild_id, actor_id, data, perms)

    async def _action_set_case_reason(self, guild, guild_id, actor_id, data, perms):
        case_id = self._parse_int(data.get("case_id"), 0)
        reason = str(data.get("reason") or "").strip()[:500]
        if not case_id or not reason:
            return _json_error("case_id et reason requis", 400)
        changed = self._call_db("update_mod_case", case_id, None, reason, default=False)
        return {"changed": bool(changed)}

    async def _action_lockdown(self, guild, guild_id, actor_id, data, perms):
        self._set_config_value(guild_id, "raid_mode", "true")
        count = await self._set_server_lockdown(guild, True)
        return {"channels": count, "locked": True}

    async def _action_unlockdown(self, guild, guild_id, actor_id, data, perms):
        self._set_config_value(guild_id, "raid_mode", "false")
        count = await self._set_server_lockdown(guild, False)
        return {"channels": count, "locked": False}

    # ─────────────────────────────────────────────────────────────────────
    # Bump
    # ─────────────────────────────────────────────────────────────────────
    async def _action_bump(self, guild, guild_id, actor_id, data):
        bump_data = self._call_db("get_bump_data", guild_id, default={})
        if not bump_data:
            return _json_error("Le système de bump n'est pas configuré sur ce serveur", 400)
        channel_id = _field(bump_data, "channel_id")
        if not channel_id:
            return _json_error("Aucun salon de bump configuré", 400)
        channel = await self._resolve_channel(guild, channel_id)
        if channel is None:
            return _json_error("Salon de bump introuvable", 404)

        cooldown = self._parse_int(self._get_config_value(guild_id, "bump_cooldown_seconds"), 3600) or 3600
        last_bump = self._parse_int(_field(bump_data, "last_bump", 0), 0)
        now = time.time()
        if last_bump and now - last_bump < cooldown:
            remaining = int(cooldown - (now - last_bump))
            return _json_error(f"Bump en cooldown, réessayez dans {remaining}s", 429)

        result = self._call_db("record_bump", guild_id, actor_id, default=None)
        if isinstance(result, (tuple, list)):
            count = self._parse_int(result[0], 1)
            bump_time = self._parse_int(result[1], int(now)) or now
        else:
            count = self._parse_int(result, 1)
            bump_time = now

        actor = self._call_member(guild, actor_id)
        actor_name = str(getattr(actor, "display_name", getattr(actor, "name", actor_id)))
        invite_url = str(_field(bump_data, "invite_url", "") or "")
        description = str(_field(bump_data, "description", "") or "")
        next_ts = int(bump_time + cooldown)
        description_lines = [
            f"**Par :** {actor_name}",
            f"**Total du serveur :** {count} bump{'s' if count > 1 else ''}",
            f"**Prochain bump :** <t:{next_ts}:R>",
        ]
        if invite_url:
            description_lines.append(f"**Invitation :** {invite_url}")
        if description:
            description_lines.append(f"**Description :** {description[:300]}")
        embed = discord.Embed(
            title="🚀 Bump enregistré !",
            description="\n".join(description_lines),
            color=0x57F287,
        )
        await channel.send(embed=embed)
        self._call_db("add_audit_log", guild_id, "bump", actor_id, actor_id, {"count": count})
        return {"count": count, "next_bump": next_ts, "channel_id": str(channel.id)}

    async def _action_bump_config(self, guild, guild_id, actor_id, data, perms):
        channel_id = self._parse_int(data.get("channel_id") or data.get("bump_channel"), 0)
        if not channel_id:
            return _json_error("Salon de bump manquant", 400)
        invite_url = str(data.get("invite_url") or "")
        description = str(data.get("description") or "")
        self._call_db("set_bump_channel", guild_id, channel_id, invite_url, description)
        self._call_db("set_bump_reminder", guild_id, channel_id, self._parse_bool(data.get("reminders"), True))
        if data.get("bump_message"):
            self._set_config_value(guild_id, "bump_message", str(data["bump_message"]))
        if data.get("bump_mention_role_id") is not None:
            self._set_config_value(guild_id, "bump_mention_role_id", str(data["bump_mention_role_id"]))
        return {"channel_id": str(channel_id)}

    async def _action_bump_set_count(self, guild, guild_id, actor_id, data, perms):
        count = min(1_000_000, max(0, self._parse_int(data.get("count"), 0)))
        self._call_db("set_bump_count", guild_id, count)
        return {"count": count}

    async def _action_bump_reset(self, guild, guild_id, actor_id, data, perms):
        self._call_db("reset_bump_system")
        self._call_db("add_audit_log", guild_id, "bump_reset", None, actor_id, {})
        return {"reset": True}

    async def _action_bump_disable(self, guild, guild_id, actor_id, data, perms):
        removed = self._call_db("remove_bump_channel", guild_id, default=False)
        return {"removed": bool(removed)}

    async def _action_hourly_ranking_config(self, guild, guild_id, actor_id, data, perms):
        enabled = self._parse_bool(data.get("enabled"), False)
        channel_id = self._parse_int(data.get("channel_id"), 0)
        if enabled and not channel_id:
            return _json_error("Choisis le salon du classement horaire", 400)
        if channel_id:
            get_channel = getattr(guild, "get_channel", None)
            if callable(get_channel) and get_channel(channel_id) is None:
                return _json_error("Salon du classement introuvable", 400)

        self._set_config_value(
            guild_id, "hourly_ranking_enabled", "true" if enabled else "false"
        )
        self._set_config_value(guild_id, "hourly_ranking_channel_id", str(channel_id or ""))
        self._call_db(
            "add_audit_log",
            guild_id,
            "hourly_ranking_config",
            None,
            actor_id,
            {"enabled": enabled, "channel_id": str(channel_id or "")},
        )
        return {
            "enabled": enabled,
            "channel_id": str(channel_id or ""),
        }

    # ─────────────────────────────────────────────────────────────────────
    # Automodération
    # ─────────────────────────────────────────────────────────────────────
    async def _action_automod_rule_add(self, guild, guild_id, actor_id, data, perms):
        rule_type = str(data.get("rule_type") or "").strip().lower()
        if rule_type not in AUTOMOD_RULE_TYPES:
            return _json_error("Type de règle invalide", 400)
        action = str(data.get("action") or "delete").strip().lower()
        if action not in AUTOMOD_ACTIONS:
            return _json_error("Action invalide", 400)
        threshold = min(1000, max(1, self._parse_int(data.get("threshold"), 3)))
        config = data.get("config") or {}
        if isinstance(config, str):
            try:
                config = json.loads(config)
            except (TypeError, ValueError):
                return _json_error("Configuration JSON invalide", 400)
        if not isinstance(config, dict):
            return _json_error("Configuration invalide", 400)
        rule_id = self._call_db(
            "add_automod_rule", guild_id, rule_type,
            self._parse_bool(data.get("enabled", True), True), action, threshold, config,
        )
        self._invalidate_automod(guild_id)
        return {"rule_id": rule_id}

    async def _action_automod_rule_update(self, guild, guild_id, actor_id, data, perms):
        rule_id = self._parse_int(data.get("rule_id"), 0)
        if not rule_id:
            return _json_error("rule_id manquant", 400)
        kwargs: dict[str, Any] = {}
        if "enabled" in data:
            kwargs["enabled"] = self._parse_bool(data["enabled"])
        if data.get("action"):
            kwargs["action"] = str(data["action"]).strip().lower()
        if data.get("threshold") is not None:
            kwargs["threshold"] = min(1000, max(1, self._parse_int(data["threshold"], 3)))
        if data.get("config") is not None:
            config = data["config"]
            if isinstance(config, str):
                try:
                    config = json.loads(config)
                except (TypeError, ValueError):
                    return _json_error("Configuration JSON invalide", 400)
            kwargs["config"] = config
        changed = self._call_db("update_automod_rule", rule_id, default=False, **kwargs)
        self._invalidate_automod(guild_id)
        return {"changed": bool(changed)}

    async def _action_automod_rule_delete(self, guild, guild_id, actor_id, data, perms):
        rule_id = self._parse_int(data.get("rule_id"), 0)
        changed = self._call_db("delete_automod_rule", rule_id, default=False) if rule_id else False
        self._invalidate_automod(guild_id)
        return {"deleted": bool(changed)}

    async def _action_automod_exemption_add(self, guild, guild_id, actor_id, data, perms):
        target_type = str(data.get("target_type") or "user").strip().lower()
        target_id = self._parse_int(data.get("target_id"), 0)
        if not target_id:
            return _json_error("Cible manquante", 400)
        rule_types = str(data.get("rule_types") or "all")
        exemption_id = self._call_db("add_automod_exemption", guild_id, target_type, target_id, rule_types)
        self._invalidate_automod(guild_id)
        return {"exemption_id": exemption_id}

    async def _action_automod_exemption_remove(self, guild, guild_id, actor_id, data, perms):
        exemption_id = self._parse_int(data.get("exemption_id"), 0)
        removed = self._call_db("remove_automod_exemption", exemption_id, default=False) if exemption_id else False
        self._invalidate_automod(guild_id)
        return {"removed": bool(removed)}

    async def _action_automod_test(self, guild, guild_id, actor_id, data, perms):
        cog = self._get_cog("Automod")
        check = getattr(cog, "_check_message_content", None) if cog else None
        if not callable(check):
            return _json_error("Le cog automodération n'est pas chargé", 503)
        member = await self._resolve_member(guild, actor_id)
        channel = await self._resolve_channel(guild, data.get("channel_id"))
        if member is None or channel is None:
            return _json_error("Membre ou salon introuvable", 404)
        results = await check(guild_id, member, channel, str(data.get("content") or ""))
        return {"results": [_safe_value(item) for item in (results or [])]}

    # ─────────────────────────────────────────────────────────────────────
    # Anti-raid et logs
    # ─────────────────────────────────────────────────────────────────────
    async def _action_antiraid_set(self, guild, guild_id, actor_id, data, perms):
        action = str(data.get("action") or "lockdown").strip().lower()
        if action not in {"lockdown", "verify", "kick_new"}:
            return _json_error("Action anti-raid invalide", 400)
        alert_channel = data.get("alert_channel")
        alert_channel_id = self._parse_int(alert_channel, 0) or None
        self._call_db(
            "set_antiraid_config", guild_id,
            self._parse_bool(data.get("enabled", True), True),
            min(1000, max(1, self._parse_int(data.get("join_threshold"), 10))),
            min(3600, max(5, self._parse_int(data.get("join_window"), 60))),
            action,
            min(365, max(0, self._parse_int(data.get("account_age"), 7))),
            alert_channel_id,
        )
        self._call_db("add_audit_log", guild_id, "antiraid_config", None, actor_id, {"action": action})
        return {"action": action}

    async def _action_antiraid_lockdown(self, guild, guild_id, actor_id, data, perms):
        count = await self._set_server_lockdown(guild, True)
        return {"channels": count, "locked": True}

    async def _action_antiraid_unlockdown(self, guild, guild_id, actor_id, data, perms):
        count = await self._set_server_lockdown(guild, False)
        return {"channels": count, "locked": False}

    async def _action_log_set(self, guild, guild_id, actor_id, data, perms):
        event_type = str(data.get("event_type") or "").strip().lower()
        if event_type not in LOG_EVENT_TYPES:
            return _json_error("Type de log invalide", 400)
        channel_id = self._parse_int(data.get("channel_id"), 0)
        if not channel_id:
            return _json_error("Salon de log manquant", 400)
        self._call_db("set_log_channel", guild_id, event_type, channel_id, self._parse_bool(data.get("enabled", True), True))
        return {"event_type": event_type, "channel_id": str(channel_id)}

    async def _action_log_remove(self, guild, guild_id, actor_id, data, perms):
        event_type = str(data.get("event_type") or "").strip().lower()
        if event_type not in LOG_EVENT_TYPES:
            return _json_error("Type de log invalide", 400)
        removed = self._call_db("remove_log_channel", guild_id, event_type, default=False)
        return {"removed": bool(removed)}

    async def _action_log_test(self, guild, guild_id, actor_id, data, perms):
        cog = self._get_cog("LoggingSystem")
        sender = getattr(cog, "_send_test_log", None) if cog else None
        if not callable(sender):
            return _json_error("Le système de logs n'est pas chargé", 503)
        event_type = str(data.get("event_type") or "mod").strip().lower()
        if event_type not in LOG_EVENT_TYPES:
            return _json_error("Type de log invalide", 400)
        author = await self._resolve_member(guild, actor_id) or getattr(self.bot, "user", None)
        await sender(guild, event_type, author)
        return {"event_type": event_type}

    # ─────────────────────────────────────────────────────────────────────
    # Signalements
    # ─────────────────────────────────────────────────────────────────────
    async def _action_report_create(self, guild, guild_id, actor_id, data, perms):
        reason = str(data.get("reason") or "").strip()
        if not reason:
            return _json_error("Motif du signalement requis", 400)
        report_id = self._call_db(
            "create_report", guild_id, actor_id,
            self._parse_int(data.get("reported_id"), 0) or None,
            self._parse_int(data.get("message_id"), 0) or None,
            self._parse_int(data.get("channel_id"), 0) or None,
            reason[:1000],
        )
        self._call_db("add_audit_log", guild_id, "report", None, actor_id, {"report_id": report_id})
        return {"report_id": report_id}

    async def _action_report_update(self, guild, guild_id, actor_id, data, perms):
        report_id = self._parse_int(data.get("report_id"), 0)
        if not report_id:
            return _json_error("report_id manquant", 400)
        kwargs: dict[str, Any] = {}
        if data.get("status"):
            status = str(data["status"]).strip().lower()
            if status not in {"open", "in_progress", "resolved", "closed"}:
                return _json_error("Statut invalide", 400)
            kwargs["status"] = status
        if data.get("assigned_to") is not None:
            kwargs["assigned_to"] = self._parse_int(data["assigned_to"], 0) or None
        if data.get("notes") is not None:
            kwargs["notes"] = str(data["notes"])[:2000]
        changed = self._call_db("update_report", report_id, default=False, **kwargs)
        self._call_db("add_audit_log", guild_id, "report_update", report_id, actor_id, kwargs)
        return {"changed": bool(changed)}

    # ─────────────────────────────────────────────────────────────────────
    # Tickets
    # ─────────────────────────────────────────────────────────────────────
    async def _action_ticket_config(self, guild, guild_id, actor_id, data, perms):
        panel_channel = await self._resolve_channel(guild, data.get("channel_id") or data.get("panel_channel"))
        category_id = self._parse_int(data.get("category_id"), 0)
        if panel_channel is None or not category_id:
            return _json_error("Salon du panneau et catégorie requis", 400)
        self._set_config_value(guild_id, "ticket_panel_channel", str(panel_channel.id))
        self._set_config_value(guild_id, "ticket_category", str(category_id))
        try:
            from cogs.tickets import TicketPanelView

            view = TicketPanelView()
        except Exception:
            view = None
        embed = discord.Embed(
            title="🎫 Système de tickets",
            description="Cliquez sur le bouton pour ouvrir un ticket. Un modérateur vous répondra.",
            color=0x57F287,
        )
        await panel_channel.send(embed=embed, view=view)
        return {"channel_id": str(panel_channel.id), "category_id": str(category_id)}

    async def _action_ticket_close(self, guild, guild_id, actor_id, data, perms):
        channel = await self._resolve_channel(guild, data.get("channel_id"))
        if channel is None:
            return _json_error("Salon de ticket introuvable", 404)
        row = self._call_db("get_ticket_by_channel", channel.id, default=None)
        if row is None:
            return _json_error("Ce salon n'est pas un ticket", 404)
        closed = self._call_db("close_ticket", channel.id, default=False)
        self._call_db("add_ticket_log", guild_id, _field(row, "id"), "close", actor_id, {})
        return {"closed": bool(closed)}

    async def _action_ticket_reopen(self, guild, guild_id, actor_id, data, perms):
        channel = await self._resolve_channel(guild, data.get("channel_id"))
        if channel is None:
            return _json_error("Salon de ticket introuvable", 404)
        reopened = self._call_db("reopen_ticket", channel.id, default=False)
        return {"reopened": bool(reopened)}

    async def _action_ticket_add(self, guild, guild_id, actor_id, data, perms):
        channel = await self._resolve_channel(guild, data.get("channel_id"))
        member = await self._resolve_member(guild, data.get("member_id") or data.get("user_id"))
        if channel is None or member is None:
            return _json_error("Salon ou membre introuvable", 404)
        await channel.set_permissions(member, read_messages=True, send_messages=True, reason=f"Ajouté par {actor_id}")
        return {"member_id": str(member.id), "channel_id": str(channel.id)}

    # ─────────────────────────────────────────────────────────────────────
    # Communauté : bienvenue, suggestions, sondages, giveaways, rôles
    # ─────────────────────────────────────────────────────────────────────
    async def _action_welcome_set(self, guild, guild_id, actor_id, data, perms):
        channel_id = self._parse_int(data.get("channel_id"), 0)
        message = str(data.get("message") or "")
        if not channel_id or not message:
            return _json_error("Salon et message requis", 400)
        self._set_config_value(guild_id, "welcome_channel", str(channel_id))
        self._set_config_value(guild_id, "welcome_message", message[:1500])
        return {"channel_id": str(channel_id)}

    async def _action_suggestion_config(self, guild, guild_id, actor_id, data, perms):
        channel_id = self._parse_int(data.get("channel_id"), 0)
        if not channel_id:
            return _json_error("Salon requis", 400)
        self._set_config_value(guild_id, "suggestion_channel", str(channel_id))
        return {"channel_id": str(channel_id)}

    def _community_views(self, *names: str) -> dict[str, Any]:
        views: dict[str, Any] = {}
        for name in names:
            try:
                module = __import__("cogs.community", fromlist=[name])
                views[name] = getattr(module, name, None)
            except Exception:
                views[name] = None
        return views

    async def _action_suggestion_create(self, guild, guild_id, actor_id, data, perms):
        content = str(data.get("content") or "").strip()
        if not content:
            return _json_error("Suggestion vide", 400)
        channel_id = self._parse_int(data.get("channel_id"), 0) or self._parse_int(
            self._get_config_value(guild_id, "suggestion_channel"), 0
        )
        channel = await self._resolve_channel(guild, channel_id)
        if channel is None:
            return _json_error("Salon de suggestions introuvable", 404)
        view_class = self._community_views("SuggestionVoteView").get("SuggestionVoteView")
        embed = discord.Embed(title="💡 Suggestion", description=content[:4000], color=0x5865F2)
        embed.set_footer(text=f"Proposée par {actor_id}")
        message = await channel.send(embed=embed, view=view_class() if view_class else None)
        self._call_db("create_suggestion", message.id, guild_id, actor_id, content[:4000])
        return {"message_id": str(message.id)}

    async def _action_suggestion_vote(self, guild, guild_id, actor_id, data, perms):
        message_id = self._parse_int(data.get("message_id"), 0)
        if not message_id:
            return _json_error("message_id manquant", 400)
        result = self._call_db("vote_suggestion", message_id, self._parse_bool(data.get("upvote"), True))
        if result is None and not self._call_db("get_suggestion", message_id, default=None):
            return _json_error("Suggestion introuvable", 404)
        return {"result": str(result) if result is not None else "vote enregistré"}

    async def _action_poll_create(self, guild, guild_id, actor_id, data, perms):
        question = str(data.get("question") or "").strip()
        choices = data.get("choices")
        if isinstance(choices, str):
            options = [item.strip() for item in choices.split("|") if item.strip()]
        elif isinstance(choices, list):
            options = [str(item).strip() for item in choices if str(item).strip()]
        else:
            options = []
        if not question or not 2 <= len(options) <= 8:
            return _json_error("Question et 2 à 8 choix requis", 400)
        channel = await self._resolve_channel(guild, data.get("channel_id"))
        if channel is None:
            return _json_error("Salon introuvable", 404)
        view_class = self._community_views("PollView").get("PollView")
        embed = discord.Embed(title=f"📊 {question[:250]}", color=0x5865F2)
        for index, option in enumerate(options, 1):
            embed.add_field(name=f"Choix {index}", value=option[:1000], inline=False)
        message = await channel.send(embed=embed, view=view_class(options) if view_class else None)
        self._call_db("create_poll", message.id, guild_id, question[:300], "||".join(options))
        return {"message_id": str(message.id)}

    async def _action_poll_vote(self, guild, guild_id, actor_id, data, perms):
        message_id = self._parse_int(data.get("message_id"), 0)
        choice_idx = self._parse_int(data.get("choice_idx"), -1)
        if not message_id or choice_idx < 0:
            return _json_error("Vote invalide", 400)
        result = self._call_db("vote_poll", message_id, actor_id, choice_idx)
        if result is None and not self._call_db("get_poll", message_id, default=None):
            return _json_error("Sondage introuvable", 404)
        return {"result": str(result) if result is not None else "vote enregistré"}

    def _giveaway_cog(self):
        return self._get_cog("Community")

    def _giveaway_row(self, guild_id: int, data: dict[str, Any]):
        giveaway_id = self._parse_int(data.get("giveaway_id") or data.get("id"), 0)
        message_id = self._parse_int(data.get("message_id"), 0)
        row = None
        if giveaway_id:
            row = self._call_db("get_giveaway", giveaway_id, default=None)
            if row is None:
                row = self._call_db("get_giveaway_by_id", giveaway_id, default=None)
        elif message_id:
            row = self._call_db("get_giveaway_by_message", message_id, default=None)
        if row is None:
            return None
        if self._parse_int(_field(row, "guild_id"), 0) != guild_id:
            return None
        return row

    async def _refresh_giveaway_message(self, row) -> None:
        cog = self._giveaway_cog()
        refresher = getattr(cog, "refresh_giveaway_message", None) if cog else None
        if not callable(refresher):
            return
        try:
            await refresher(row)
        except Exception:
            logger.debug("Impossible de rafraîchir le giveaway", exc_info=True)

    def _giveaway_embed(self, row, actor_id: int = 0):
        if callable(_community_giveaway_embed):
            try:
                return _community_giveaway_embed(row)
            except Exception:
                logger.debug("Embed communautaire indisponible", exc_info=True)
        return discord.Embed(
            title="🎉 Giveaway",
            description=(
                f"**Lot :** {_field(row, 'prize', '???')}\n"
                f"**Gagnants :** {_field(row, 'winners', 1)}\n"
                f"**Fin :** <t:{self._parse_int(_field(row, 'end_at'), 0)}:R>"
            ),
            color=0xFEE75C,
        ).set_footer(text=f"Organisé par {actor_id}") if actor_id else discord.Embed(
            title="🎉 Giveaway",
            description=f"**Lot :** {_field(row, 'prize', '???')}",
            color=0xFEE75C,
        )

    def _giveaway_seconds(self, value: Any) -> int:
        if callable(_community_giveaway_duration):
            try:
                delta = _community_giveaway_duration(str(value))
                if delta is not None:
                    return int(delta.total_seconds())
            except Exception:
                pass
        return self._parse_duration(value)

    async def _action_giveaway_create(self, guild, guild_id, actor_id, data, perms):
        prize = str(data.get("prize") or "").strip()
        if not prize:
            return _json_error("Lot manquant", 400)
        channel = await self._resolve_channel(guild, data.get("channel_id"))
        if channel is None:
            return _json_error("Salon introuvable", 404)
        winners = min(50, max(1, self._parse_int(data.get("winners"), 1)))
        seconds = self._giveaway_seconds(data.get("duration") or "1h")
        if seconds < 30:
            return _json_error("Durée invalide (30s minimum)", 400)
        end_at = time.time() + seconds
        preview = {
            "prize": prize[:200],
            "winners": winners,
            "end_at": end_at,
            "host_id": actor_id,
            "status": "active",
            "participants": "",
        }
        view_class = self._community_views("GiveawayJoinView").get("GiveawayJoinView")
        message = await channel.send(
            embed=self._giveaway_embed(preview, actor_id),
            view=view_class() if view_class else None,
        )
        giveaway_id = self._call_db(
            "create_giveaway", guild_id, channel.id, message.id,
            prize[:200], winners, end_at, actor_id, default=0,
        )
        self._call_db(
            "add_audit_log", guild_id, "giveaway_create", None, actor_id,
            {"giveaway_id": giveaway_id, "prize": prize[:100]},
        )
        if hasattr(message, "add_reaction"):
            try:
                await message.add_reaction("🎉")
            except Exception:
                pass
        return {
            "giveaway_id": str(giveaway_id) if giveaway_id else None,
            "message_id": str(message.id),
            "end_at": int(end_at),
        }

    async def _action_giveaway_edit(self, guild, guild_id, actor_id, data, perms):
        row = self._giveaway_row(guild_id, data)
        if row is None:
            return _json_error("Giveaway introuvable sur ce serveur", 404)
        giveaway_id = self._parse_int(_field(row, "id"), 0)
        changes: dict[str, Any] = {}
        if data.get("prize") is not None:
            prize = str(data["prize"]).strip()
            if not prize:
                return _json_error("Lot manquant", 400)
            changes["prize"] = prize[:200]
        if data.get("winners") not in (None, ""):
            changes["winners"] = min(50, max(1, self._parse_int(data["winners"], 1)))
        if data.get("duration") not in (None, ""):
            seconds = self._giveaway_seconds(data["duration"])
            if seconds < 30:
                return _json_error("Durée invalide (30s minimum)", 400)
            changes["end_at"] = time.time() + seconds
        elif data.get("end_at") not in (None, ""):
            try:
                end_at = float(data["end_at"])
            except (TypeError, ValueError):
                return _json_error("Date de fin invalide", 400)
            if end_at <= time.time() + 30:
                return _json_error("La fin doit être dans au moins 30 secondes", 400)
            changes["end_at"] = end_at
        if data.get("status") in {"active", "ended", "cancelled"}:
            changes["status"] = data["status"]
        if data.get("channel_id") not in (None, ""):
            channel = await self._resolve_channel(guild, data["channel_id"])
            if channel is None:
                return _json_error("Salon introuvable", 404)
            changes["channel_id"] = channel.id
        if not changes:
            return _json_error("Aucune modification fournie", 400)
        changed = self._call_db(
            "update_giveaway", giveaway_id, default=False, **changes
        )
        updated = self._call_db("get_giveaway", giveaway_id, default=None) or row
        await self._refresh_giveaway_message(updated)
        self._call_db(
            "add_audit_log", guild_id, "giveaway_edit", None, actor_id,
            {"giveaway_id": giveaway_id, "changes": sorted(changes)},
        )
        return {"updated": bool(changed), "giveaway": _safe_value(updated)}

    async def _action_giveaway_end(self, guild, guild_id, actor_id, data, perms):
        row = self._giveaway_row(guild_id, data)
        if row is None:
            return _json_error("Giveaway introuvable sur ce serveur", 404)
        cog = self._giveaway_cog()
        finisher = getattr(cog, "_finish_giveaway", None) if cog else None
        winners: list[int] = []
        if callable(finisher):
            result = await finisher(row)
            if isinstance(result, (list, tuple)):
                winners = [self._parse_int(item, 0) for item in result if self._parse_int(item, 0)]
        else:
            self._call_db("end_giveaway", _field(row, "id"))
        self._call_db(
            "add_audit_log", guild_id, "giveaway_end", None, actor_id,
            {"giveaway_id": _field(row, "id"), "winners": winners},
        )
        return {"ended": True, "winners": [str(item) for item in winners]}

    async def _action_giveaway_cancel(self, guild, guild_id, actor_id, data, perms):
        row = self._giveaway_row(guild_id, data)
        if row is None:
            return _json_error("Giveaway introuvable sur ce serveur", 404)
        giveaway_id = self._parse_int(_field(row, "id"), 0)
        cog = self._giveaway_cog()
        canceller = getattr(cog, "_cancel_giveaway", None) if cog else None
        if callable(canceller):
            await canceller(row)
        else:
            self._call_db("cancel_giveaway", giveaway_id)
            self._call_db("update_giveaway", giveaway_id, status="cancelled")
        self._call_db(
            "add_audit_log", guild_id, "giveaway_cancel", None, actor_id,
            {"giveaway_id": giveaway_id},
        )
        return {"cancelled": True}

    async def _action_giveaway_reroll(self, guild, guild_id, actor_id, data, perms):
        row = self._giveaway_row(guild_id, data)
        if row is None:
            return _json_error("Giveaway introuvable sur ce serveur", 404)
        if str(_field(row, "status", "")).lower() != "ended":
            return _json_error("Seul un giveaway terminé peut être retiré", 400)
        cog = self._giveaway_cog()
        reroller = getattr(cog, "_reroll_giveaway", None) if cog else None
        winners: list[int] = []
        if callable(reroller):
            result = await reroller(row)
            if isinstance(result, (list, tuple)):
                winners = [self._parse_int(item, 0) for item in result if self._parse_int(item, 0)]
        else:
            message_id = self._parse_int(_field(row, "message_id"), 0)
            participants = self._call_db("get_giveaway_participants", message_id, default=[]) or []
            previous = {
                self._parse_int(item, 0)
                for item in str(_field(row, "winner_ids", "") or "").split(",")
                if item.strip()
            }
            candidates = [item for item in participants if item not in previous] or participants
            count = min(max(1, self._parse_int(_field(row, "winners"), 1)), len(candidates))
            winners = random.sample(candidates, count) if candidates else []
            self._call_db("set_giveaway_winners", self._parse_int(_field(row, "id"), 0), winners)
        if not winners:
            return _json_error("Aucun participant disponible pour un nouveau tirage", 400)
        self._call_db(
            "add_audit_log", guild_id, "giveaway_reroll", None, actor_id,
            {"giveaway_id": _field(row, "id"), "winners": winners},
        )
        return {"winners": [str(item) for item in winners]}

    async def _action_giveaway_remove_participant(self, guild, guild_id, actor_id, data, perms):
        row = self._giveaway_row(guild_id, data)
        if row is None:
            return _json_error("Giveaway introuvable sur ce serveur", 404)
        user_id = self._parse_int(data.get("user_id") or data.get("member_id"), 0)
        if not user_id:
            return _json_error("Membre manquant", 400)
        message_id = self._parse_int(_field(row, "message_id"), 0)
        removed = self._call_db(
            "remove_giveaway_participant", message_id, user_id, default=False
        )
        if removed:
            updated = self._call_db("get_giveaway_by_message", message_id, default=None)
            if updated is not None:
                await self._refresh_giveaway_message(updated)
        self._call_db(
            "add_audit_log", guild_id, "giveaway_participant_remove", user_id, actor_id,
            {"giveaway_id": _field(row, "id")},
        )
        return {"removed": bool(removed)}

    async def _action_giveaway_join(self, guild, guild_id, actor_id, data, perms):
        message_id = self._parse_int(data.get("message_id"), 0)
        row = self._call_db("get_giveaway_by_message", message_id, default=None) if message_id else None
        if row is None or self._parse_int(_field(row, "guild_id"), 0) != guild_id:
            return _json_error("Giveaway introuvable sur ce serveur", 404)
        joined = self._call_db("add_giveaway_participant", message_id, actor_id, default=False)
        if joined:
            updated = self._call_db("get_giveaway_by_message", message_id, default=None)
            if updated is not None:
                await self._refresh_giveaway_message(updated)
        return {"joined": bool(joined)}

    async def _action_role_add(self, guild, guild_id, actor_id, data, perms):
        return await self._change_role(guild, guild_id, actor_id, data, perms, add=True)

    async def _action_role_remove(self, guild, guild_id, actor_id, data, perms):
        return await self._change_role(guild, guild_id, actor_id, data, perms, add=False)

    async def _change_role(self, guild, guild_id, actor_id, data, perms, *, add: bool):
        member = await self._resolve_member(guild, data.get("member_id") or data.get("user_id"))
        role_id = self._parse_int(data.get("role_id"), 0)
        get_role = getattr(guild, "get_role", None)
        role = get_role(role_id) if callable(get_role) else None
        if member is None or role is None:
            return _json_error("Membre ou rôle introuvable", 404)
        bot_member = getattr(guild, "me", None)
        bot_top = getattr(bot_member, "top_role", None)
        if bot_top is not None and role >= bot_top:
            return _json_error("Ce rôle est supérieur ou égal au rôle du bot", 403)
        if not perms.administrator:
            actor_member = self._call_member(guild, actor_id)
            actor_top = getattr(actor_member, "top_role", None)
            if actor_top is not None and role >= actor_top:
                return _json_error("Ce rôle est supérieur ou égal à votre rôle", 403)
        reason = f"Rôle {'ajouté' if add else 'retiré'} depuis le dashboard par {actor_id}"
        if add:
            await member.add_roles(role, reason=reason)
        else:
            await member.remove_roles(role, reason=reason)
        return {"member_id": str(member.id), "role_id": str(role.id), "added": add}

    # ─────────────────────────────────────────────────────────────────────
    # Messages, embeds et annonces
    # ─────────────────────────────────────────────────────────────────────
    async def _send_from_data(self, guild, guild_id, actor_id, data):
        channel = await self._resolve_channel(guild, data.get("channel_id"))
        if channel is None:
            return _json_error("Salon introuvable", 404)
        content = str(data.get("content") or "")
        mention_ids = data.get("mention_ids") or []
        if mention_ids:
            tags = " ".join(f"<@{item}>" for item in mention_ids)
            content = f"{tags} {content}".strip()
        embed = self._build_embed(data)
        if not content and embed is None:
            return _json_error("Message vide", 400)
        allowed_mentions = discord.AllowedMentions.none()
        if embed is not None:
            message = await channel.send(content or None, embed=embed, allowed_mentions=allowed_mentions)
        else:
            message = await channel.send(content, allowed_mentions=allowed_mentions)
        self._call_db("add_audit_log", guild_id, "send", None, actor_id, {"channel_id": channel.id})
        return {"message_id": str(getattr(message, "id", ""))}

    async def _action_send_message(self, guild, guild_id, actor_id, data, perms):
        return await self._send_from_data(guild, guild_id, actor_id, data)

    async def _action_embed(self, guild, guild_id, actor_id, data, perms):
        return await self._send_from_data(guild, guild_id, actor_id, data)

    async def _action_announcement(self, guild, guild_id, actor_id, data, perms):
        return await self._send_from_data(guild, guild_id, actor_id, data)

    # ─────────────────────────────────────────────────────────────────────
    # Rappels et réactions automatiques
    # ─────────────────────────────────────────────────────────────────────
    async def _action_remind_create(self, guild, guild_id, actor_id, data, perms):
        message = str(data.get("message") or "").strip()
        if not message:
            return _json_error("Message de rappel vide", 400)
        channel = await self._resolve_channel(guild, data.get("channel_id"))
        if channel is None:
            return _json_error("Salon introuvable", 404)
        seconds = self._parse_int(data.get("seconds"), 0)
        if not seconds:
            seconds = self._parse_int(data.get("minutes"), 5) * 60
        seconds = min(365 * 86400, max(30, seconds))
        reminder_id = self._call_db(
            "create_reminder", guild_id, actor_id, channel.id, message[:1800], time.time() + seconds
        )
        return {"reminder_id": reminder_id, "at": int(time.time() + seconds)}

    async def _action_remind_recurring_set(self, guild, guild_id, actor_id, data, perms):
        message = str(data.get("message") or "").strip()
        if not message:
            return _json_error("Message de rappel vide", 400)
        channel = await self._resolve_channel(guild, data.get("channel_id"))
        if channel is None:
            return _json_error("Salon introuvable", 404)
        interval = min(10080, max(5, self._parse_int(data.get("interval_minutes"), 60)))
        self._call_db("set_recurring_reminder", guild_id, channel.id, message[:1800], interval, actor_id)
        self._set_config_value(guild_id, "recurring_reminder_interval", str(interval))
        return {"interval_minutes": interval}

    async def _action_remind_recurring_stop(self, guild, guild_id, actor_id, data, perms):
        stopped = self._call_db("remove_recurring_reminder", guild_id, default=False)
        return {"stopped": bool(stopped)}

    async def _action_auto_react_add(self, guild, guild_id, actor_id, data, perms):
        trigger_type = str(data.get("trigger_type") or "keyword").strip().lower()
        trigger_value = str(data.get("trigger_value") or "").strip()
        reaction = str(data.get("reaction") or "").strip()
        if not trigger_value or not reaction:
            return _json_error("Déclencheur et réaction requis", 400)
        reaction_id = self._call_db("add_auto_reaction", guild_id, trigger_type, trigger_value, reaction)
        return {"reaction_id": reaction_id}

    async def _action_auto_react_remove(self, guild, guild_id, actor_id, data, perms):
        reaction_id = self._parse_int(data.get("reaction_id"), 0)
        removed = self._call_db("remove_auto_reaction", reaction_id, default=False) if reaction_id else False
        return {"removed": bool(removed)}

    async def _action_auto_react_toggle(self, guild, guild_id, actor_id, data, perms):
        reaction_id = self._parse_int(data.get("reaction_id"), 0)
        enabled = self._parse_bool(data.get("enabled"), True)
        changed = self._call_db("toggle_auto_reaction", reaction_id, enabled, default=False) if reaction_id else False
        return {"changed": bool(changed)}

    # ─────────────────────────────────────────────────────────────────────
    # Quêtes
    # ─────────────────────────────────────────────────────────────────────
    async def _action_quest_create(self, guild, guild_id, actor_id, data, perms):
        member_id = self._parse_int(data.get("member_id") or data.get("user_id"), 0)
        title = str(data.get("title") or "").strip()
        description = str(data.get("description") or "").strip()
        if not member_id or not title:
            return _json_error("Membre et titre requis", 400)
        xp_reward = min(10000, max(1, self._parse_int(data.get("xp_reward"), 100)))
        role_id = self._parse_int(data.get("role_id"), 0) or None
        quest_id = self._call_db(
            "create_quest", guild_id, member_id, title[:200], description[:1000],
            xp_reward, role_id, actor_id,
        )
        return {"quest_id": quest_id}

    async def _action_quest_request(self, guild, guild_id, actor_id, data, perms):
        quest_id = self._parse_int(data.get("quest_id"), 0)
        if not quest_id:
            return _json_error("quest_id manquant", 400)
        ok = self._call_db("request_quest_approval", guild_id, actor_id, quest_id, default=False)
        return {"requested": bool(ok)}

    async def _action_quest_approve(self, guild, guild_id, actor_id, data, perms):
        quest_id = self._parse_int(data.get("quest_id"), 0)
        quest = self._call_db("get_quest", guild_id, quest_id, default=None) if quest_id else None
        if quest is None:
            return _json_error("Quête introuvable", 404)
        user_id = self._parse_int(_field(quest, "user_id"), 0)
        completed = self._call_db("complete_quest", guild_id, user_id, quest_id, default=False)
        if not completed:
            return _json_error("Cette quête n'attend pas d'approbation", 400)
        xp_reward = self._parse_int(_field(quest, "xp_reward"), 0)
        if xp_reward:
            self._call_db("add_xp", guild_id, user_id, xp_reward)
        self._call_db("award_badge", guild_id, user_id, f"quest_{quest_id}")
        role_id = self._parse_int(_field(quest, "role_id"), 0)
        if role_id:
            member = await self._resolve_member(guild, user_id)
            get_role = getattr(guild, "get_role", None)
            role = get_role(role_id) if callable(get_role) else None
            if member is not None and role is not None:
                try:
                    await member.add_roles(role, reason=f"Quête {quest_id} validée par {actor_id}")
                except discord.Forbidden:
                    pass
        self._call_db("add_audit_log", guild_id, "quest_approve", user_id, actor_id, {"quest_id": quest_id})
        return {"quest_id": quest_id, "user_id": str(user_id), "xp": xp_reward}

    # ─────────────────────────────────────────────────────────────────────
    # Radio
    # ─────────────────────────────────────────────────────────────────────
    async def _action_radio_play(self, guild, guild_id, actor_id, data, perms):
        name = str(data.get("radio") or data.get("station") or "Fun Radio")
        if name not in RADIOS:
            match = next((key for key in RADIOS if key.lower() == name.lower()), None)
            if match is None:
                return _json_error("Station inconnue", 400)
            name = match
        channel_id = data.get("channel_id") or data.get("voice_channel_id")
        voice = None
        if channel_id:
            resolved = await self._resolve_channel(guild, channel_id)
            if resolved is not None:
                voice = resolved
        if voice is None:
            voice_channels = list(getattr(guild, "voice_channels", []) or [])
            voice = voice_channels[0] if voice_channels else None
        if voice is None:
            return _json_error("Aucun salon vocal disponible", 404)
        voice_client = getattr(guild, "voice_client", None)
        if voice_client is not None and getattr(voice_client, "is_playing", lambda: False)():
            voice_client.stop()
        ensure_voice_support()
        ffmpeg = ffmpeg_executable()
        if not ffmpeg:
            return _json_error(
                "ffmpeg est introuvable : déposez ffmpeg.exe dans le dossier du bot "
                "ou définissez FFMPEG_PATH, puis redémarrez.",
                502,
            )
        try:
            if voice_client is not None and getattr(getattr(voice_client, "channel", None), "id", None) != voice.id:
                await voice_client.move_to(voice)
            elif voice_client is None:
                voice_client = await voice.connect()
            source = discord.FFmpegPCMAudio(
                RADIOS[name],
                executable=ffmpeg,
                before_options="-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
                options="-vn",
            )
            voice_client.play(
                source,
                after=lambda error: logger.error(
                    "Erreur de lecture radio %s : %s", name, error
                ) if error else None,
            )
        except Exception as exc:
            logger.exception("Erreur lecture radio")
            return _json_error(f"Lecture impossible : {explain_voice_error(exc)}", 502)

        # Le lecteur tourne dans un thread : une panne ffmpeg ne remonte pas
        # dans le try ci-dessus. On vérifie activement l'état après 3 secondes.
        await asyncio.sleep(3)
        player = getattr(voice_client, "_player", None)
        player_error = getattr(player, "_current_error", None) if player else None
        me = getattr(guild, "me", None)
        bot_voice = getattr(me, "voice", None)
        muted = bool(
            getattr(bot_voice, "mute", False)
            or getattr(bot_voice, "self_mute", False)
            or getattr(bot_voice, "self_deaf", False)
        )
        logger.info(
            "Diagnostic radio dashboard %s : lecture=%s, mute=%s, ffmpeg=%s, erreur=%s",
            name,
            voice_client.is_playing(),
            muted,
            ffmpeg,
            player_error,
        )
        result: dict[str, Any] = {"radio": name, "channel_id": str(voice.id)}
        if player_error is not None:
            return _json_error(f"Échec du lecteur : {explain_voice_error(player_error)}", 502)
        if muted:
            return _json_error(
                "Le bot est mute ou sourd dans le salon vocal. Réactivez son micro.",
                502,
            )
        if not voice_client.is_playing():
            return _json_error(
                "Le lecteur ne diffuse pas. Vérifiez le droit « Parler » du bot. "
                f"ffmpeg={ffmpeg}",
                502,
            )
        return result

    async def _action_radio_stop(self, guild, guild_id, actor_id, data, perms):
        voice_client = getattr(guild, "voice_client", None)
        if voice_client is None:
            return {"stopped": False}
        if getattr(voice_client, "is_playing", lambda: False)() or getattr(voice_client, "is_paused", lambda: False)():
            voice_client.stop()
        await voice_client.disconnect(force=True)
        return {"stopped": True}

    # ─────────────────────────────────────────────────────────────────────
    # Intelligence artificielle et mémoire
    # ─────────────────────────────────────────────────────────────────────
    async def _action_ai_backend(self, guild, guild_id, actor_id, data, perms):
        backend = str(data.get("backend") or "").strip().lower()
        try:
            from cogs.ai_backends import KNOWN_BACKENDS

            available = ["auto"] + list(KNOWN_BACKENDS)
        except Exception:
            available = ["auto", "gemini", "cerebras", "groq", "openrouter", "openai", "mistral", "deepseek", "ollama"]
        if backend not in available:
            return _json_error(f"Backend invalide. Disponibles : {', '.join(available)}", 400)
        self._set_config_value(guild_id, "ai_backend", backend)
        try:
            from cogs.ai_engine import AI_ENGINE

            reset = getattr(AI_ENGINE, "reset_health", None)
            if callable(reset):
                reset()
        except Exception:
            pass
        self._call_db("add_audit_log", guild_id, "ai_backend", None, actor_id, {"backend": backend})
        return {"backend": backend}

    async def _action_ai_memory_add(self, guild, guild_id, actor_id, data, perms):
        info = str(data.get("info") or "").strip()
        if not info:
            return _json_error("Information vide", 400)
        facts = self._parse_facts(self._get_config_value(guild_id, "ai_memory_facts"))
        if info in facts:
            return {"added": False, "count": len(facts)}
        if len(facts) >= 100:
            return _json_error("Mémoire IA pleine (100 informations maximum)", 400)
        facts.append(info[:500])
        self._set_config_value(guild_id, "ai_memory_facts", json.dumps(facts, ensure_ascii=False))
        return {"added": True, "count": len(facts)}

    async def _action_ai_memory_remove(self, guild, guild_id, actor_id, data, perms):
        facts = self._parse_facts(self._get_config_value(guild_id, "ai_memory_facts"))
        index = data.get("index")
        if index is not None and str(index).isdigit() and 0 <= int(index) < len(facts):
            facts.pop(int(index))
        else:
            info = str(data.get("info") or "").strip()
            if info not in facts:
                return _json_error("Information introuvable", 404)
            facts.remove(info)
        self._set_config_value(guild_id, "ai_memory_facts", json.dumps(facts, ensure_ascii=False))
        return {"count": len(facts)}

    async def _action_ai_memory_clear(self, guild, guild_id, actor_id, data, perms):
        count = len(self._parse_facts(self._get_config_value(guild_id, "ai_memory_facts")))
        self._set_config_value(guild_id, "ai_memory_facts", "[]")
        self._call_db("add_audit_log", guild_id, "ai_memory_clear", None, actor_id, {"count": count})
        return {"cleared": count}

    # ─────────────────────────────────────────────────────────────────────
    # Réseau inter-serveur
    # ─────────────────────────────────────────────────────────────────────
    async def _action_network_create(self, guild, guild_id, actor_id, data, perms):
        code = str(data.get("code") or secrets.token_hex(4).upper()).strip().upper()[:32]
        if not code:
            return _json_error("Code réseau invalide", 400)
        self._set_config_value(guild_id, "network_code", code)
        self._call_db("add_audit_log", guild_id, "network_create", None, actor_id, {"code": code})
        return {"code": code}

    async def _action_network_join(self, guild, guild_id, actor_id, data, perms):
        code = str(data.get("code") or "").strip().upper()[:32]
        if not code:
            return _json_error("Code réseau invalide", 400)
        self._set_config_value(guild_id, "network_code", code)
        self._call_db("add_audit_log", guild_id, "network_join", None, actor_id, {"code": code})
        return {"code": code}

    async def _action_network_leave(self, guild, guild_id, actor_id, data, perms):
        self._call_db("delete_config", guild_id, "network_code")
        self._call_db("add_audit_log", guild_id, "network_leave", None, actor_id, {})
        return {"left": True}
