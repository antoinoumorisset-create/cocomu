"""Moteur IA résilient : un seul point d'entrée, bascule automatique de fournisseur.

Quand le fournisseur demandé échoue (crédit épuisé, clé refusée, timeout,
modèle absent...), le moteur essaie automatiquement les suivants. Le repli
privilégie Ollama pour rester disponible même sans API payante.

Un fournisseur franchement en panne est mis en quarantaine quelques minutes :
les messages suivants ne perdent plus de temps à le contacter.
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
import json
import logging
import time
from typing import Any

import aiohttp

from cogs.ai_backends import (
    KNOWN_BACKENDS,
    BackendError,
    backend_chain,
    backend_label,
    build_deepseek_chat_payload,
    classify_backend_error,
)
from cogs.ai_personality import clean_ai_text
from cogs.attachments import build_ollama_chat_payload
from config import (
    AI_BACKEND_COOLDOWN_SECONDS,
    AI_OLLAMA_HISTORY_CHARS,
    AI_TEMPERATURE,
    CEREBRAS_API_KEY,
    CEREBRAS_BASE_URL,
    CEREBRAS_MODEL,
    DEEPSEEK_API_KEY,
    DEEPSEEK_BASE_URL,
    DEEPSEEK_MODEL,
    GEMINI_API_KEY,
    GEMINI_BASE_URL,
    GEMINI_MODEL,
    GROQ_API_KEY,
    GROQ_MODEL,
    OLLAMA_ENABLED,
    OLLAMA_HOST,
    OLLAMA_KEEP_ALIVE,
    OLLAMA_MODEL,
    OLLAMA_NUM_CTX,
    OLLAMA_VISION_MODEL,
    MISTRAL_API_KEY,
    MISTRAL_BASE_URL,
    MISTRAL_MODEL,
    OPENAI_API_KEY,
    OPENAI_BASE_URL,
    OPENAI_MODEL,
    OPENROUTER_API_KEY,
    OPENROUTER_BASE_URL,
    OPENROUTER_MODEL,
)

logger = logging.getLogger("bot.ai")

# Une clé absente n'est pas une panne : inutile de la mettre en quarantaine.
_QUARANTINE_ONLY = {"balance", "auth", "model", "rate_limit", "server", "timeout", "network"}

_TIMEOUTS: dict[str, float] = {
    "deepseek": 45.0,
    "gemini": 45.0,
    "cerebras": 30.0,
    "openai": 45.0,
    "mistral": 45.0,
    "groq": 30.0,
    "openrouter": 45.0,
    "ollama": 75.0,
}
_VISION_TIMEOUTS: dict[str, float] = {
    "deepseek": 60.0,
    "gemini": 60.0,
    "ollama": 180.0,
}

_THINKING_MODEL_MARKERS = ("qwen3", "deepseek-r1", "gpt-oss", "magistral", "reasoning")

# Modèle gratuit d'OpenRouter, utilisé en secours quand le compte est à sec.
_OPENROUTER_FREE_MODEL = "openrouter/free"


@dataclass(frozen=True)
class AiSettings:
    """Configuration figée d'un appel (facilite les tests et les surcharges)."""

    groq_api_key: str = GROQ_API_KEY
    groq_model: str = GROQ_MODEL
    openrouter_api_key: str = OPENROUTER_API_KEY
    openrouter_base_url: str = OPENROUTER_BASE_URL
    openrouter_model: str = OPENROUTER_MODEL
    deepseek_api_key: str = DEEPSEEK_API_KEY
    deepseek_base_url: str = DEEPSEEK_BASE_URL
    deepseek_model: str = DEEPSEEK_MODEL
    gemini_api_key: str = GEMINI_API_KEY
    gemini_base_url: str = GEMINI_BASE_URL
    gemini_model: str = GEMINI_MODEL
    cerebras_api_key: str = CEREBRAS_API_KEY
    cerebras_base_url: str = CEREBRAS_BASE_URL
    cerebras_model: str = CEREBRAS_MODEL
    openai_api_key: str = OPENAI_API_KEY
    openai_base_url: str = OPENAI_BASE_URL
    openai_model: str = OPENAI_MODEL
    mistral_api_key: str = MISTRAL_API_KEY
    mistral_base_url: str = MISTRAL_BASE_URL
    mistral_model: str = MISTRAL_MODEL
    ollama_enabled: bool = OLLAMA_ENABLED
    ollama_host: str = OLLAMA_HOST
    ollama_model: str = OLLAMA_MODEL
    ollama_vision_model: str = OLLAMA_VISION_MODEL

    def configured(self) -> dict[str, bool]:
        return {
            "groq": bool(self.groq_api_key),
            "openrouter": bool(self.openrouter_api_key),
            "deepseek": bool(self.deepseek_api_key),
            "gemini": bool(self.gemini_api_key),
            "cerebras": bool(self.cerebras_api_key),
            "openai": bool(self.openai_api_key),
            "mistral": bool(self.mistral_api_key),
            "ollama": bool(self.ollama_enabled),
        }


@dataclass(frozen=True)
class AiReply:
    """Réponse générée, avec le fournisseur réellement utilisé."""

    text: str
    backend: str
    model: str
    fallback: bool = False

    @property
    def label(self) -> str:
        return f"{backend_label(self.backend)} ({self.model})"


class AllBackendsFailed(RuntimeError):
    """Tous les fournisseurs de la chaîne ont échoué."""

    def __init__(
        self,
        errors: Sequence[tuple[str, BackendError]],
        *,
        has_images: bool = False,
    ) -> None:
        self.errors = list(errors)
        self.has_images = has_images
        super().__init__("; ".join(str(error) for _, error in self.errors))

    def friendly_message(self, *, purpose: str = "chat") -> str:
        """Message Discord lisible qui explique quoi corriger."""
        if not self.errors:
            if self.has_images:
                return (
                    "⚠️ Aucun modèle capable de lire les images n'est configuré. "
                    "Active Ollama avec un modèle vision (ex. `ollama pull qwen3-vl:4b-instruct`)."
                )
            return (
                "⚠️ Aucun fournisseur IA n'est configuré. Ajoute une clé API "
                "ou active Ollama, puis réessaie."
            )

        title = (
            "⚠️ **L'analyse d'image a échoué sur tous les fournisseurs.**"
            if self.has_images and purpose == "vision"
            else "⚠️ **Aucun fournisseur IA n'a pu répondre.**"
        )
        details = "\n".join(
            f"• **{backend_label(backend)}** : {error.message[:220]}"
            for backend, error in self.errors[:7]
        )
        if len(self.errors) > 7:
            details += f"\n• … et {len(self.errors) - 7} autre(s)"

        hints: list[str] = []
        kinds = {error.kind for _, error in self.errors}
        if "balance" in kinds:
            broke = [
                backend_label(backend)
                for backend, error in self.errors
                if error.kind == "balance"
            ]
            names = ", ".join(dict.fromkeys(broke)) or "le fournisseur"
            needs_subscription = any(
                "abonnement" in error.message.casefold()
                for _, error in self.errors
                if error.kind == "balance"
            )
            if needs_subscription:
                hints.append(
                    f"la clé {names} est valide, mais aucun abonnement/budget API "
                    "n'est activé sur le compte : souscris au plan API dans la "
                    "console du fournisseur (Mistral : console.mistral.ai → Billing)"
                )
            else:
                hints.append(
                    f"le compte {names} n'a plus de crédit : recharge-le ou laisse "
                    "Ollama prendre le relais"
                )
        if "cooling" in kinds:
            hints.append(
                "certains fournisseurs sont en quarantaine après des erreurs "
                "récentes : réessaie dans une minute"
            )
        if "auth" in kinds:
            hints.append("vérifie la clé API concernée dans le fichier `.env`")
        if "network" in kinds or "timeout" in kinds:
            hints.append(
                f"vérifie qu'Ollama tourne bien sur `{OLLAMA_HOST}` "
                f"(`ollama serve`) et que le modèle `{OLLAMA_MODEL}` est installé"
            )
        if "model" in kinds:
            hints.append("installe le modèle demandé (`ollama pull <modèle>`)")
        if not hints:
            hints.append("réessaie dans un instant ou choisis un autre backend avec `/ai-backend`")

        return f"{title}\n{details}\n💡 {' ; '.join(hints)}."


@dataclass
class _BackendState:
    failures: int = 0
    blocked_until: float = 0.0
    last_error: str = ""
    last_success: float = 0.0


def _supports_thinking(model: str) -> bool:
    name = model.casefold()
    # Les variantes `-instruct` sont déjà entraînées sans raisonnement : leur
    # envoyer `think: false` peut au contraire faire fuir le monologue intérieur
    # dans `content` sur certaines versions d'Ollama.
    if "instruct" in name:
        return False
    return any(marker in name for marker in _THINKING_MODEL_MARKERS)


def fit_messages(messages: Sequence[dict], max_chars: int) -> list[dict]:
    """Garde le prompt système et les messages les plus récents dans un budget."""
    copied = [dict(message) for message in messages]

    def size(message: Mapping[str, Any]) -> int:
        content = message.get("content")
        if isinstance(content, str):
            return len(content)
        return len(json.dumps(content, ensure_ascii=False)) if content else 0

    if sum(size(message) for message in copied) <= max_chars:
        return copied

    system = [message for message in copied if message.get("role") == "system"]
    rest = [message for message in copied if message.get("role") != "system"]
    budget = max(0, max_chars - sum(size(message) for message in system))

    kept: list[dict] = []
    for message in reversed(rest):
        cost = size(message)
        if not kept:
            # Le tout dernier message est toujours conservé, quitte à le réduire.
            if cost > budget and isinstance(message.get("content"), str):
                message = dict(message)
                message["content"] = message["content"][:max(0, budget)]
                cost = size(message)
            kept.append(message)
            budget -= cost
            continue
        if cost > budget:
            # Un vieux message trop gros est ignoré, mais on garde les plus
            # anciens qui tiennent : un seul échange énorme ne doit pas effacer
            # tout le reste du contexte.
            continue
        kept.append(message)
        budget -= cost
        if budget <= 0:
            break
    return system + list(reversed(kept))


def _openai_error_message(data: Any) -> str:
    if not isinstance(data, dict):
        return str(data)[:300]
    error = data.get("error")
    if isinstance(error, dict):
        return str(error.get("message") or error.get("type") or error)[:300]
    if error:
        return str(error)[:300]
    return str(data.get("message") or data.get("detail") or data)[:300]


def _gemini_error_message(data: Any) -> str:
    """Extrait le message d'erreur d'une réponse Gemini generateContent."""
    if not isinstance(data, dict):
        return str(data)[:300]
    error = data.get("error")
    if isinstance(error, dict):
        return str(error.get("message") or error.get("status") or error)[:300]
    if error:
        return str(error)[:300]
    return str(data)[:300]


def _openai_content(data: Any) -> str:
    try:
        message = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as exc:
        raise BackendError(
            "unknown", "réponse inattendue du fournisseur", kind="bad_response", cooldown=60
        ) from exc

    content = message.get("content")
    if isinstance(content, list):
        content = "".join(
            part.get("text", "")
            for part in content
            if isinstance(part, dict) and part.get("type") in (None, "text")
        )
    if not isinstance(content, str) or not content.strip():
        raise BackendError("unknown", "réponse vide", kind="empty", cooldown=30)
    return content


class AiEngine:
    """Exécute une génération avec repli automatique entre fournisseurs."""

    def __init__(
        self,
        settings_factory: Callable[[], AiSettings] = AiSettings,
    ) -> None:
        self._settings_factory = settings_factory
        self._states: dict[str, _BackendState] = {}
        self._models_cache: dict[str, tuple[float, set[str]]] = {}

    # ── Diagnostic ────────────────────────────────────────────────────────
    def settings(self) -> AiSettings:
        return self._settings_factory()

    def chain(self, selected: str = "auto", *, has_images: bool = False) -> list[str]:
        return backend_chain(
            selected,
            self.settings().configured(),
            has_images=has_images,
        )

    def can_answer(self, selected: str = "auto", *, has_images: bool = False) -> bool:
        return bool(self.chain(selected, has_images=has_images))

    def reset_health(self) -> None:
        """Oublie les pannes (après un changement de clé ou de backend)."""
        self._states.clear()
        self._models_cache.clear()

    def status(self, selected: str = "auto") -> list[dict[str, Any]]:
        settings = self.settings()
        configured = settings.configured()
        active = set(backend_chain(selected, configured))
        now = time.monotonic()
        rows: list[dict[str, Any]] = []
        for name in KNOWN_BACKENDS:
            state = self._states.get(name) or _BackendState()
            rows.append(
                {
                    "backend": name,
                    "label": backend_label(name),
                    "configured": configured.get(name, False),
                    "active": name in active,
                    "blocked_for": max(0, int(state.blocked_until - now)),
                    "last_error": state.last_error,
                    "model": self.model_for(name, settings),
                }
            )
        return rows

    # ── Point d'entrée ────────────────────────────────────────────────────
    async def generate(
        self,
        messages: Sequence[dict],
        *,
        selected: str = "auto",
        images: Sequence[str] = (),
        temperature: float | None = None,
        max_tokens: int = 2048,
        purpose: str = "chat",
        settings: AiSettings | None = None,
    ) -> AiReply:
        """Génère une réponse en essayant chaque fournisseur de la chaîne."""
        settings = settings or self.settings()
        has_images = bool(images)
        chain = backend_chain(
            selected,
            settings.configured(),
            has_images=has_images,
        )
        errors: list[tuple[str, BackendError]] = []
        if not chain:
            raise AllBackendsFailed(errors, has_images=has_images)

        preferred = selected if selected in KNOWN_BACKENDS else None
        for backend in chain:
            if self._is_blocked(backend):
                state = self._states[backend]
                errors.append(
                    (
                        backend,
                        BackendError(
                            backend,
                            f"en quarantaine encore {max(0, int(state.blocked_until - time.monotonic()))} s "
                            f"(dernière erreur : {state.last_error})",
                            kind="cooling",
                        ),
                    )
                )
                continue

            for attempt in (1, 2):
                try:
                    text, model = await self._call(
                        backend,
                        messages,
                        images=images,
                        temperature=AI_TEMPERATURE if temperature is None else temperature,
                        max_tokens=max_tokens,
                        settings=settings,
                    )
                    cleaned = clean_ai_text(text)
                    if not cleaned:
                        raise BackendError(
                            backend, "réponse vide", kind="empty", cooldown=30
                        )
                    self._mark_success(backend)
                    if preferred and backend != preferred:
                        logger.warning(
                            "Bascule IA automatique : %s → %s (%s)",
                            backend_label(preferred),
                            backend_label(backend),
                            model,
                        )
                    return AiReply(
                        text=cleaned,
                        backend=backend,
                        model=model,
                        fallback=bool(preferred and backend != preferred),
                    )
                except asyncio.CancelledError:
                    raise
                except BackendError as exc:
                    if exc.backend == "unknown":
                        exc.backend = backend
                    if attempt == 1 and exc.retryable:
                        await asyncio.sleep(1.0)
                        continue
                    self._mark_failure(backend, exc)
                    errors.append((backend, exc))
                    logger.warning("Fournisseur IA %s indisponible : %s", backend_label(backend), exc.message)
                    break
                except Exception as exc:  # garde-fou : jamais bloquer le bot
                    wrapped = BackendError(
                        backend,
                        f"erreur inattendue ({exc})",
                        kind="unknown",
                        cooldown=60,
                    )
                    self._mark_failure(backend, wrapped)
                    errors.append((backend, wrapped))
                    logger.exception("Erreur inattendue du fournisseur IA %s", backend)
                    break

        raise AllBackendsFailed(errors, has_images=has_images)

    # ── Sélection et quarantaine ──────────────────────────────────────────
    def _is_blocked(self, backend: str) -> bool:
        state = self._states.get(backend)
        return bool(state and state.blocked_until > time.monotonic())

    def _mark_success(self, backend: str) -> None:
        state = self._states.setdefault(backend, _BackendState())
        state.failures = 0
        state.blocked_until = 0.0
        state.last_error = ""
        state.last_success = time.monotonic()

    def _mark_failure(self, backend: str, error: BackendError) -> None:
        state = self._states.setdefault(backend, _BackendState())
        state.failures += 1
        state.last_error = error.message[:200]
        if error.kind in _QUARANTINE_ONLY:
            base = error.cooldown if error.cooldown is not None else AI_BACKEND_COOLDOWN_SECONDS
            # Une panne qui se répète mérite une quarantaine plus longue.
            multiplier = min(4, 2 ** max(0, state.failures - 1))
            state.blocked_until = time.monotonic() + min(1800.0, base * multiplier)

    # ── Appels fournisseurs ───────────────────────────────────────────────
    async def _call(
        self,
        backend: str,
        messages: Sequence[dict],
        *,
        images: Sequence[str],
        temperature: float,
        max_tokens: int,
        settings: AiSettings,
    ) -> tuple[str, str]:
        if backend == "deepseek":
            return await self._call_deepseek(
                messages, images, temperature, max_tokens, settings
            )
        if backend == "gemini":
            return await self._call_gemini(
                messages, images, temperature, max_tokens, settings
            )
        if backend == "ollama":
            return await self._call_ollama(
                messages, images, temperature, max_tokens, settings
            )
        if backend == "groq":
            return await self._call_groq(messages, temperature, max_tokens, settings)
        if backend == "cerebras":
            return await self._call_cerebras(
                messages, temperature, max_tokens, settings
            )
        if backend == "openrouter":
            return await self._call_openrouter(
                messages, temperature, max_tokens, settings
            )
        if backend == "openai":
            return await self._call_openai(
                messages, temperature, max_tokens, settings
            )
        if backend == "mistral":
            return await self._call_mistral(
                messages, temperature, max_tokens, settings
            )
        raise BackendError(backend, "fournisseur inconnu", kind="bad_request")

    async def _post_json(
        self,
        backend: str,
        url: str,
        payload: dict,
        *,
        timeout: float,
        headers: Mapping[str, str] | None = None,
    ) -> tuple[int, Any]:
        try:
            async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=timeout)
            ) as session:
                async with session.post(url, json=payload, headers=headers) as resp:
                    raw = await resp.text()
                    status = resp.status
        except asyncio.TimeoutError as exc:
            raise BackendError(
                backend,
                f"délai dépassé après {int(timeout)} s",
                kind="timeout",
                retryable=True,
                cooldown=45,
            ) from exc
        except aiohttp.ClientError as exc:
            raise BackendError(
                backend,
                f"connexion impossible ({exc})",
                kind="network",
                retryable=True,
                cooldown=30,
            ) from exc

        try:
            data = json.loads(raw) if raw else {}
        except ValueError:
            data = {"raw": raw[:300]}
        return status, data

    async def _get_json(
        self,
        backend: str,
        url: str,
        *,
        timeout: float,
    ) -> tuple[int, Any]:
        try:
            async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=timeout)
            ) as session:
                async with session.get(url) as resp:
                    raw = await resp.text()
                    status = resp.status
        except asyncio.TimeoutError as exc:
            raise BackendError(
                backend,
                f"délai dépassé après {int(timeout)} s",
                kind="timeout",
                retryable=True,
                cooldown=45,
            ) from exc
        except aiohttp.ClientError as exc:
            raise BackendError(
                backend,
                f"connexion impossible ({exc})",
                kind="network",
                retryable=True,
                cooldown=30,
            ) from exc

        try:
            data = json.loads(raw) if raw else {}
        except ValueError:
            data = {"raw": raw[:300]}
        return status, data

    async def _call_openai_compatible(
        self,
        backend: str,
        url: str,
        payload: dict,
        headers: Mapping[str, str],
        *,
        timeout: float,
    ) -> str:
        status, data = await self._post_json(
            backend, url, payload, timeout=timeout, headers=headers
        )
        if status != 200:
            raise classify_backend_error(backend, status, _openai_error_message(data))
        return _openai_content(data)

    async def _call_groq(
        self,
        messages: Sequence[dict],
        temperature: float,
        max_tokens: int,
        settings: AiSettings,
    ) -> tuple[str, str]:
        payload: dict[str, Any] = {
            "model": settings.groq_model,
            "messages": list(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if "gpt-oss" in settings.groq_model.casefold():
            # gpt-oss raisonne : sans ce réglage, les petits max_tokens partent
            # entièrement dans le raisonnement et le contenu revient vide.
            payload["reasoning_effort"] = "low"
        text = await self._call_openai_compatible(
            "groq",
            "https://api.groq.com/openai/v1/chat/completions",
            payload,
            {
                "Authorization": f"Bearer {settings.groq_api_key}",
                "Content-Type": "application/json",
            },
            timeout=_TIMEOUTS["groq"],
        )
        return text, settings.groq_model

    async def _call_cerebras(
        self,
        messages: Sequence[dict],
        temperature: float,
        max_tokens: int,
        settings: AiSettings,
    ) -> tuple[str, str]:
        """Appelle Cerebras (compatible OpenAI, palier gratuit généreux)."""
        payload: dict[str, Any] = {
            "model": settings.cerebras_model,
            "messages": list(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if "gpt-oss" in settings.cerebras_model.casefold():
            # gpt-oss raisonne : sans ce réglage, les petits max_tokens partent
            # entièrement dans le raisonnement et le contenu revient vide.
            payload["reasoning_effort"] = "low"
        text = await self._call_openai_compatible(
            "cerebras",
            f"{settings.cerebras_base_url.rstrip('/')}/chat/completions",
            payload,
            {
                "Authorization": f"Bearer {settings.cerebras_api_key}",
                "Content-Type": "application/json",
            },
            timeout=_TIMEOUTS["cerebras"],
        )
        return text, settings.cerebras_model

    async def _call_openrouter(
        self,
        messages: Sequence[dict],
        temperature: float,
        max_tokens: int,
        settings: AiSettings,
    ) -> tuple[str, str]:
        # Si le compte n'a plus de crédit, OpenRouter offre encore des requêtes
        # gratuites (50/jour) via « openrouter/free ». On tente donc le modèle
        # configuré, puis le routeur gratuit, au lieu de perdre le fournisseur.
        models = [settings.openrouter_model]
        if settings.openrouter_model != _OPENROUTER_FREE_MODEL:
            models.append(_OPENROUTER_FREE_MODEL)

        last_error: BackendError | None = None
        for model in models:
            payload = {
                "model": model,
                "messages": list(messages),
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            try:
                text = await self._call_openai_compatible(
                    "openrouter",
                    f"{settings.openrouter_base_url.rstrip('/')}/chat/completions",
                    payload,
                    {
                        "Authorization": f"Bearer {settings.openrouter_api_key}",
                        "Content-Type": "application/json",
                        "X-Title": "Cocomu Discord Bot",
                    },
                    timeout=_TIMEOUTS["openrouter"],
                )
                return text, model
            except BackendError as exc:
                last_error = exc
                if exc.kind != "balance" or model == _OPENROUTER_FREE_MODEL:
                    raise
                logger.warning(
                    "OpenRouter %s sans crédit, bascule sur le modèle gratuit %s",
                    model,
                    _OPENROUTER_FREE_MODEL,
                )

        assert last_error is not None
        raise last_error

    async def _call_openai(
        self,
        messages: Sequence[dict],
        temperature: float,
        max_tokens: int,
        settings: AiSettings,
    ) -> tuple[str, str]:
        """Appelle l'API OpenAI (ChatGPT) avec le modèle le moins coûteux."""
        model = settings.openai_model
        payload: dict[str, Any] = {
            "model": model,
            "messages": list(messages),
        }
        name = model.casefold()
        if name.startswith(("gpt-5", "o1", "o3", "o4")):
            # Les modèles récents de raisonnement refusent `max_tokens` et une
            # température personnalisée. `minimal` réduit au maximum les tokens
            # de raisonnement, donc le coût.
            payload["max_completion_tokens"] = max_tokens
            payload["reasoning_effort"] = "minimal"
        else:
            payload["temperature"] = temperature
            payload["max_tokens"] = max_tokens

        url = f"{settings.openai_base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {settings.openai_api_key}",
            "Content-Type": "application/json",
        }

        for _ in range(2):
            status, data = await self._post_json(
                "openai", url, payload, timeout=_TIMEOUTS["openai"], headers=headers
            )
            if status == 200:
                return _openai_content(data), model

            error_text = _openai_error_message(data)
            lowered = error_text.casefold()
            # Certains modèles/comptes refusent un paramètre optionnel : on le
            # retire et on retente une fois.
            if status in (400, 422):
                removed = False
                for key in ("reasoning_effort", "temperature", "max_tokens", "max_completion_tokens"):
                    if key in payload and key in lowered:
                        payload.pop(key, None)
                        removed = True
                if removed:
                    continue
            raise classify_backend_error("openai", status, error_text)

        raise BackendError(
            "openai", "paramètres refusés par l'API", kind="bad_request", cooldown=120
        )

    async def _call_mistral(
        self,
        messages: Sequence[dict],
        temperature: float,
        max_tokens: int,
        settings: AiSettings,
    ) -> tuple[str, str]:
        """Appelle l'API Mistral (compatible OpenAI)."""
        payload = {
            "model": settings.mistral_model,
            "messages": list(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        text = await self._call_openai_compatible(
            "mistral",
            f"{settings.mistral_base_url.rstrip('/')}/chat/completions",
            payload,
            {
                "Authorization": f"Bearer {settings.mistral_api_key}",
                "Content-Type": "application/json",
            },
            timeout=_TIMEOUTS["mistral"],
        )
        return text, settings.mistral_model

    async def _call_deepseek(
        self,
        messages: Sequence[dict],
        images: Sequence[str],
        temperature: float,
        max_tokens: int,
        settings: AiSettings,
    ) -> tuple[str, str]:
        model = settings.deepseek_model
        payload = build_deepseek_chat_payload(model, messages, images)
        payload["temperature"] = temperature
        payload["max_tokens"] = max_tokens
        url = f"{settings.deepseek_base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {settings.deepseek_api_key}",
            "Content-Type": "application/json",
        }
        timeout = (
            _VISION_TIMEOUTS["deepseek"] if images else _TIMEOUTS["deepseek"]
        )

        for _ in range(3):
            status, data = await self._post_json(
                "deepseek", url, payload, timeout=timeout, headers=headers
            )
            if status == 200:
                return _openai_content(data), model

            error_text = _openai_error_message(data)
            lowered = error_text.casefold()
            # Certaines versions de l'API refusent le paramètre `thinking`.
            if status in (400, 422) and "thinking" in lowered and "thinking" in payload:
                payload.pop("thinking", None)
                continue
            # Modèle configuré indisponible : on retente avec le modèle standard.
            if (
                status in (400, 404)
                and "model" in lowered
                and model != "deepseek-chat"
            ):
                model = "deepseek-chat"
                payload["model"] = model
                continue
            raise classify_backend_error("deepseek", status, error_text)

        raise BackendError(
            "deepseek", "paramètres refusés par l'API", kind="bad_request", cooldown=120
        )

    async def _call_gemini(
        self,
        messages: Sequence[dict],
        images: Sequence[str],
        temperature: float,
        max_tokens: int,
        settings: AiSettings,
    ) -> tuple[str, str]:
        """Appelle Gemini via l'Interactions API (interface recommandée depuis 2026)."""
        system_texts: list[str] = []
        steps: list[dict[str, Any]] = []

        for message in messages:
            role = message.get("role")
            content = message.get("content")
            if role == "system":
                if isinstance(content, str):
                    system_texts.append(content)
                elif content:
                    system_texts.append(json.dumps(content, ensure_ascii=False))
                continue

            parts: list[dict[str, Any]] = []
            if isinstance(content, str):
                if content.strip():
                    parts.append({"type": "text", "text": content})
            elif isinstance(content, list):
                for part in content:
                    if not isinstance(part, dict):
                        continue
                    if part.get("type") in (None, "text") and part.get("text"):
                        parts.append({"type": "text", "text": str(part["text"])})
            if not parts:
                continue
            steps.append(
                {
                    "type": "model_output" if role == "assistant" else "user_input",
                    "content": parts,
                }
            )

        for image in images:
            for step in reversed(steps):
                if step["type"] == "user_input":
                    step["content"].append(
                        {"type": "image", "data": image, "mime_type": "image/jpeg"}
                    )
                    break
            else:
                steps.append(
                    {
                        "type": "user_input",
                        "content": [
                            {"type": "image", "data": image, "mime_type": "image/jpeg"}
                        ],
                    }
                )

        generation_config: dict[str, Any] = {
            "temperature": temperature,
            "max_output_tokens": max_tokens,
            "thinking_level": "low",
        }
        payload: dict[str, Any] = {
            "model": settings.gemini_model,
            "store": False,
            "input": steps or [{"type": "user_input", "content": [{"type": "text", "text": "Bonjour"}]}],
            "generation_config": generation_config,
        }
        if system_texts:
            payload["system_instruction"] = "\n\n".join(system_texts)

        url = f"{settings.gemini_base_url.rstrip('/')}/interactions"
        headers = {
            "x-goog-api-key": settings.gemini_api_key,
            "Content-Type": "application/json",
            "Api-Revision": "2026-05-20",
        }
        timeout = _VISION_TIMEOUTS["gemini"] if images else _TIMEOUTS["gemini"]

        for _ in range(2):
            status, data = await self._post_json(
                "gemini", url, payload, timeout=timeout, headers=headers
            )
            if status == 200:
                text = ""
                for step in data.get("steps") or []:
                    if not isinstance(step, dict) or step.get("type") != "model_output":
                        continue
                    for part in step.get("content") or []:
                        if isinstance(part, dict) and part.get("text"):
                            text += str(part["text"])
                if not text.strip():
                    raise BackendError("gemini", "réponse vide", kind="empty", cooldown=30)
                return text, settings.gemini_model

            error_text = _gemini_error_message(data)
            lowered = error_text.casefold()
            if status in (400, 422) and "thinking" in lowered:
                generation_config.pop("thinking_level", None)
                continue
            raise classify_backend_error("gemini", status, error_text)

        raise BackendError(
            "gemini", "paramètres refusés par l'API", kind="bad_request", cooldown=120
        )

    async def _call_ollama(
        self,
        messages: Sequence[dict],
        images: Sequence[str],
        temperature: float,
        max_tokens: int,
        settings: AiSettings,
    ) -> tuple[str, str]:
        wants_vision = bool(images)
        installed = await self._installed_models(settings)
        model = self._choose_ollama_model(settings, installed, vision=wants_vision)

        prepared = fit_messages(messages, AI_OLLAMA_HISTORY_CHARS)
        if len(prepared) < len(messages):
            logger.debug(
                "Historique Ollama réduit de %d à %d messages (%d caractères max)",
                len(messages),
                len(prepared),
                AI_OLLAMA_HISTORY_CHARS,
            )
        payload = build_ollama_chat_payload(model, prepared, images)
        options = payload.setdefault("options", {})
        options.update(
            {
                "temperature": temperature,
                "top_p": 0.9,
                "repeat_penalty": 1.05,
                "num_ctx": OLLAMA_NUM_CTX,
                "num_predict": max_tokens,
            }
        )
        payload["keep_alive"] = OLLAMA_KEEP_ALIVE
        if _supports_thinking(model):
            payload["think"] = False

        timeout = _VISION_TIMEOUTS["ollama"] if wants_vision else _TIMEOUTS["ollama"]
        url = f"{settings.ollama_host.rstrip('/')}/api/chat"

        for attempt in range(2):
            status, data = await self._post_json(
                "ollama", url, payload, timeout=timeout
            )
            if status == 200:
                message = data.get("message") or {}
                content = message.get("content")
                if not isinstance(content, str) or not content.strip():
                    # Un premier appel à froid peut revenir vide (chargement du
                    # modèle ou raisonnement qui mange le budget de tokens).
                    if attempt == 0:
                        payload["think"] = False
                        options["num_predict"] = max(max_tokens, 1024)
                        continue
                    raise BackendError(
                        "ollama", "réponse vide", kind="empty", cooldown=30
                    )
                return content, model

            error_text = _openai_error_message(data)
            lowered = error_text.casefold()
            if status == 400 and "think" in lowered and "think" in payload:
                payload.pop("think", None)
                continue
            if status == 404 and "model" in lowered and installed:
                # Cache obsolète ou modèle supprimé : on redécouvre une fois.
                self._models_cache.pop(settings.ollama_host, None)
                installed = await self._installed_models(settings)
                model = self._choose_ollama_model(
                    settings, installed, vision=wants_vision
                )
                payload["model"] = model
                continue
            raise classify_backend_error("ollama", status, error_text)

        raise BackendError(
            "ollama", "modèle local refusé", kind="bad_request", cooldown=120
        )

    # ── Découverte des modèles Ollama ─────────────────────────────────────
    async def _installed_models(self, settings: AiSettings) -> set[str]:
        host = settings.ollama_host
        cached = self._models_cache.get(host)
        if cached and time.monotonic() - cached[0] < 60:
            return set(cached[1])

        status, data = await self._get_json(
            "ollama", f"{host.rstrip('/')}/api/tags", timeout=6
        )
        if status != 200:
            raise classify_backend_error(
                "ollama", status, _openai_error_message(data)
            )
        models = {
            str(item.get("name") or item.get("model"))
            for item in (data.get("models") or [])
            if item.get("name") or item.get("model")
        }
        self._models_cache[host] = (time.monotonic(), models)
        return models

    @staticmethod
    def _choose_ollama_model(
        settings: AiSettings,
        installed: set[str],
        *,
        vision: bool,
    ) -> str:
        configured = settings.ollama_vision_model if vision else settings.ollama_model
        if not installed:
            return configured
        if configured in installed:
            return configured

        base = configured.split(":", 1)[0].casefold()
        for name in sorted(installed):
            if name.split(":", 1)[0].casefold() == base:
                return name

        candidates = sorted(
            name for name in installed if "embed" not in name.casefold()
        )
        if vision:
            markers = ("vl", "vision", "llava", "minicpm", "moondream", "gemma3")
            for name in candidates:
                if any(marker in name.casefold() for marker in markers):
                    logger.warning(
                        "Modèle vision Ollama %s absent, utilisation de %s",
                        configured,
                        name,
                    )
                    return name

        # Ne jamais prendre un modèle arbitraire « au hasard » : un petit modèle
        # de test ou un embedding peut répondre n'importe quoi et donner
        # l'illusion d'un bot qui a perdu le contexte.
        conversation_models = (
            "qwen", "llama", "mistral", "gemma", "deepseek", "phi", "tinyllama"
        )
        for name in candidates:
            if any(marker in name.casefold() for marker in conversation_models):
                logger.warning(
                    "Modèle Ollama %s absent, utilisation de %s (vérifie OLLAMA_MODEL)",
                    configured,
                    name,
                )
                return name

        raise BackendError(
            "ollama",
            f"modèle {configured} non installé "
            f"(disponibles : {', '.join(sorted(installed)) or 'aucun'})",
            kind="bad_request",
            cooldown=60,
        )

    @staticmethod
    def model_for(name: str, settings: AiSettings) -> str:
        return {
            "deepseek": settings.deepseek_model,
            "gemini": settings.gemini_model,
            "cerebras": settings.cerebras_model,
            "groq": settings.groq_model,
            "openrouter": settings.openrouter_model,
            "openai": settings.openai_model,
            "mistral": settings.mistral_model,
            "ollama": settings.ollama_model,
        }.get(name, "")


# Instance partagée par les cogs : la quarantaine est ainsi commune à tout le bot.
AI_ENGINE = AiEngine()
