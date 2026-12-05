"""Cooldown léger par utilisateur pour les réponses IA.

Évite qu'un seul membre épuise les requêtes des fournisseurs IA. La valeur par
défaut peut être changée avec AI_COOLDOWN_SECONDS dans le .env.
"""
from __future__ import annotations

import os
import threading
import time


def _default_seconds() -> int:
    try:
        return max(0, int(os.getenv("AI_COOLDOWN_SECONDS", "3")))
    except (TypeError, ValueError):
        return 3


AI_COOLDOWN_SECONDS = _default_seconds()

_lock = threading.Lock()
_last_calls: dict[tuple[int | None, int], float] = {}


def check_ai_cooldown(
    user_id: int,
    guild_id: int | None = None,
    *,
    seconds: int | None = None,
) -> tuple[bool, float]:
    """Autorise ou refuse un appel IA.

    Retourne ``(autorisé, secondes_restantes)``. Le calcul utilise
    ``time.monotonic()`` pour ne pas être perturbé par un changement d'horloge.
    """
    delay = AI_COOLDOWN_SECONDS if seconds is None else max(0, int(seconds))
    if delay <= 0:
        return True, 0.0

    key = (guild_id, user_id)
    now = time.monotonic()
    with _lock:
        previous = _last_calls.get(key, 0.0)
        remaining = delay - (now - previous)
        if remaining > 0:
            return False, remaining
        _last_calls[key] = now
    return True, 0.0


def clear_ai_cooldown(user_id: int | None = None) -> int:
    """Vide le cooldown (utile pour les tests ou une réinitialisation manuelle)."""
    with _lock:
        if user_id is None:
            count = len(_last_calls)
            _last_calls.clear()
            return count
        keys = [key for key in _last_calls if key[1] == user_id]
        for key in keys:
            del _last_calls[key]
        return len(keys)
