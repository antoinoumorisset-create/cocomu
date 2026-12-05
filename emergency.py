"""Mode arrêt d'urgence partagé entre le site et le bot Discord.

Quand il est actif, toutes les commandes slash répondent avec le même message
d'erreur. L'état est volontairement conservé en mémoire : il suffit au site de
demander ``/api/mini-admin`` pour le lire ou le changer.
"""
from __future__ import annotations

EMERGENCY_CODE = "2713873189"
EMERGENCY_PASSWORD = "123"

EMERGENCY_MESSAGE = (
    "le bot a u un petit proleme ou a du etre arreter en urgence "
    f"code d'ereur {EMERGENCY_CODE} donne le a un admin du bot "
    "pour plus d'information est si tes pressé de m'utiliser ba chéééééééé"
)

_active = False


def is_emergency() -> bool:
    """Vrai quand le mode arrêt d'urgence est enclenché."""
    return _active


def set_emergency(active: bool) -> bool:
    """Enclenche ou coupe le mode urgence et renvoie l'état appliqué."""
    global _active
    _active = bool(active)
    return _active


def emergency_message() -> str:
    """Message unique renvoyé par toutes les commandes en mode urgence."""
    return EMERGENCY_MESSAGE


def proactive_allowed() -> bool:
    """Vrai si une tâche automatique peut publier un message."""
    return not _active


def status() -> dict[str, object]:
    """État public (sans mot de passe) consommé par le mini-site."""
    return {
        "active": _active,
        "code": EMERGENCY_CODE,
        "message": EMERGENCY_MESSAGE,
    }
