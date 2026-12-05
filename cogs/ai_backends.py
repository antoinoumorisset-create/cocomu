"""Fournisseurs IA : payloads, ordre de repli et classification des erreurs."""
from __future__ import annotations

from collections.abc import Mapping, Sequence

# Fournisseurs connus, par ordre de préférence quand aucun n'est imposé.
KNOWN_BACKENDS: tuple[str, ...] = (
    "deepseek",
    "gemini",
    "cerebras",
    "ollama",
    "groq",
    "openrouter",
    "openai",
    "mistral",
)

# Fournisseurs capables de lire des images (les autres sont ignorés pour la vision).
VISION_BACKENDS: frozenset[str] = frozenset({"deepseek", "gemini", "ollama"})

BACKEND_LABELS: dict[str, str] = {
    "deepseek": "DeepSeek",
    "gemini": "Gemini",
    "cerebras": "Cerebras",
    "ollama": "Ollama (local)",
    "groq": "Groq",
    "openrouter": "OpenRouter",
    "openai": "ChatGPT (OpenAI)",
    "mistral": "Mistral",
}

# Ordre appliqué après le fournisseur choisi : le local d'abord pour rester
# gratuit et disponible même si une API tombe ou n'a plus de crédit.
FALLBACK_ORDER: tuple[str, ...] = (
    "ollama",
    "deepseek",
    "gemini",
    "cerebras",
    "openai",
    "mistral",
    "groq",
    "openrouter",
)


def build_deepseek_chat_payload(
    model: str,
    messages: Sequence[dict],
    images: Sequence[str] = (),
    *,
    include_thinking: bool = True,
) -> dict:
    """Construit un payload DeepSeek compatible chat completions, avec images optionnelles."""
    payload_messages = [dict(message) for message in messages]
    if images:
        for message in reversed(payload_messages):
            if message.get("role") != "user":
                continue
            content = message.get("content", "")
            parts = [{"type": "text", "text": content}] if isinstance(content, str) else list(content)
            parts.extend(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{image}"},
                }
                for image in images
            )
            message["content"] = parts
            break
        else:
            raise ValueError("Impossible d'associer les images à un message utilisateur.")
    payload = {
        "model": model,
        "messages": payload_messages,
        "temperature": 0.7,
        "max_tokens": 2048,
    }
    if include_thinking:
        # Désactive le raisonnement étendu : inutile (et lent) pour de la conversation.
        payload["thinking"] = {"type": "disabled"}
    return payload


def backend_label(backend: str) -> str:
    """Nom lisible d'un fournisseur."""
    return BACKEND_LABELS.get(backend, backend)


def backend_chain(
    selected: str,
    configured: Mapping[str, bool],
    *,
    has_images: bool = False,
) -> list[str]:
    """Renvoie les fournisseurs à essayer, dans l'ordre, pour cette requête.

    Le fournisseur choisi passe en premier ; s'il échoue, on bascule
    automatiquement sur Ollama puis sur les autres API configurées.
    """
    preferred = selected if selected in KNOWN_BACKENDS else "auto"
    order = (
        KNOWN_BACKENDS
        if preferred == "auto"
        else (preferred,) + tuple(name for name in FALLBACK_ORDER if name != preferred)
    )

    chain: list[str] = []
    for name in order:
        if name in chain or not configured.get(name):
            continue
        if has_images and name not in VISION_BACKENDS:
            continue
        chain.append(name)
    return chain


class BackendError(RuntimeError):
    """Erreur d'un fournisseur, avec le type de panne et le temps de quarantaine."""

    def __init__(
        self,
        backend: str,
        message: str,
        *,
        kind: str = "unknown",
        status: int | None = None,
        retryable: bool = False,
        cooldown: float | None = None,
    ) -> None:
        super().__init__(message)
        self.backend = backend
        self.message = message
        self.kind = kind
        self.status = status
        self.retryable = retryable
        self.cooldown = cooldown

    def __str__(self) -> str:  # pragma: no cover - confort de log
        if self.status:
            return f"{backend_label(self.backend)} (HTTP {self.status}) : {self.message}"
        return f"{backend_label(self.backend)} : {self.message}"


def classify_backend_error(
    backend: str,
    status: int | None,
    message: str,
) -> BackendError:
    """Transforme une réponse HTTP en erreur exploitable par le moteur de repli."""
    text = (message or "").strip()
    lowered = text.casefold()
    short = text[:300] if text else "aucun détail fourni"

    if status is None:
        return BackendError(backend, short, kind="network", retryable=True, cooldown=30)

    if (
        "subscription" in lowered
        or "billing_no_api_budget_configured" in lowered
    ):
        # Clé valide mais aucun abonnement/budget API activé sur le compte
        # (cas typique de Mistral : le plan « Le Chat » ne couvre pas l'API).
        return BackendError(
            backend,
            "abonnement API inactif (aucun budget configuré sur le compte)",
            kind="balance",
            status=status,
            cooldown=300,
        )
    if (
        status == 402
        or "insufficient balance" in lowered
        or "insufficient_quota" in lowered
        or "quota" in lowered
        or "no credits" in lowered
        or "credit_balance_exhausted" in lowered
    ):
        return BackendError(
            backend,
            "crédit ou quota épuisé",
            kind="balance",
            status=status,
            cooldown=300,
        )
    if status in (401, 403) or "invalid api key" in lowered or "unauthorized" in lowered:
        return BackendError(
            backend,
            f"clé API refusée ({short})",
            kind="auth",
            status=status,
            cooldown=600,
        )
    if status == 429 or "rate limit" in lowered or "too many requests" in lowered:
        return BackendError(
            backend,
            f"limite de requêtes atteinte ({short})",
            kind="rate_limit",
            status=status,
            retryable=True,
            cooldown=60,
        )
    if status >= 500:
        return BackendError(
            backend,
            f"service en erreur ({short})",
            kind="server",
            status=status,
            retryable=True,
            cooldown=30,
        )
    if "model" in lowered and ("not exist" in lowered or "not found" in lowered or "unknown" in lowered):
        return BackendError(
            backend,
            f"modèle indisponible ({short})",
            kind="model",
            status=status,
            cooldown=600,
        )
    if status in (400, 404, 422):
        return BackendError(
            backend,
            f"requête refusée ({short})",
            kind="bad_request",
            status=status,
            cooldown=120,
        )
    return BackendError(backend, f"HTTP {status} ({short})", status=status, cooldown=60)


def unavailable_backend_message(
    backend: str,
    *,
    groq_api_key: str,
    openrouter_api_key: str,
    deepseek_api_key: str,
    ollama_enabled: bool,
    gemini_api_key: str = "",
    openai_api_key: str = "",
    mistral_api_key: str = "",
    cerebras_api_key: str = "",
) -> str | None:
    """Explique clairement pourquoi aucun fournisseur sélectionné ne peut répondre."""
    configured = {
        "groq": bool(groq_api_key),
        "openrouter": bool(openrouter_api_key),
        "deepseek": bool(deepseek_api_key),
        "gemini": bool(gemini_api_key),
        "cerebras": bool(cerebras_api_key),
        "openai": bool(openai_api_key),
        "mistral": bool(mistral_api_key),
        "ollama": ollama_enabled,
    }

    if backend == "auto":
        if any(configured.values()):
            return None
        return (
            "⚠️ Aucun backend IA n'est configuré. Ajoute une clé GEMINI_API_KEY, "
            "CEREBRAS_API_KEY, OPENAI_API_KEY, MISTRAL_API_KEY, GROQ_API_KEY, "
            "OPENROUTER_API_KEY ou DEEPSEEK_API_KEY, ou active Ollama."
        )

    if backend not in configured:
        return (
            f"⚠️ Backend IA inconnu : `{backend}`. "
            "Choisis auto, chatgpt (openai), cerebras, mistral, gemini, groq, "
            "openrouter, deepseek ou ollama."
        )
    if configured[backend]:
        return None
    if backend == "ollama":
        return "⚠️ Ollama est désactivé. Active OLLAMA_ENABLED ou choisis un autre backend IA."
    if backend == "deepseek":
        return "⚠️ Le backend `deepseek` est sélectionné, mais sa clé API manque (DEEPSEEK_API_KEY)."
    if backend == "gemini":
        return "⚠️ Le backend `gemini` est sélectionné, mais sa clé API manque (GEMINI_API_KEY)."
    if backend == "cerebras":
        return "⚠️ Le backend `cerebras` est sélectionné, mais sa clé API manque (CEREBRAS_API_KEY)."
    if backend == "openai":
        return "⚠️ Le backend `openai` (ChatGPT) est sélectionné, mais sa clé API manque (OPENAI_API_KEY)."
    if backend == "mistral":
        return "⚠️ Le backend `mistral` est sélectionné, mais sa clé API manque (MISTRAL_API_KEY)."
    return (
        f"⚠️ Le backend `{backend}` est sélectionné, mais sa clé API manque "
        f"({'GROQ_API_KEY' if backend == 'groq' else 'OPENROUTER_API_KEY'})."
    )
