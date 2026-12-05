"""Diagnostics et réparation des dépendances vocales.

Évite le message trompeur « ffmpeg installé ? » et corrige le cas fréquent où
PyNaCl est installé dans le venv mais où discord.py a figé ``has_nacl = False``
(parce que le bot est lancé avec un autre interpréteur, ou avant que le chemin
du venv soit disponible).
"""
from __future__ import annotations

import importlib
import logging
import os
import shutil
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger("bot.voice")


def _details(exc: BaseException) -> str:
    text = " ".join(str(arg) for arg in getattr(exc, "args", ()) if str(arg)).strip()
    return text or exc.__class__.__name__


def _local_site_packages() -> Path | None:
    """Chemin site-packages du venv local, uniquement si sa version correspond."""
    root = Path(__file__).resolve().parent / "venv"
    candidate = root / "Lib" / "site-packages"
    if not candidate.is_dir():
        return None
    try:
        for line in (root / "pyvenv.cfg").read_text(encoding="utf-8").splitlines():
            if line.strip().lower().startswith("version"):
                venv_version = line.split("=", 1)[1].strip().split(".")[:2]
                if venv_version != [str(sys.version_info.major), str(sys.version_info.minor)]:
                    return None
                break
    except OSError:
        pass
    return candidate


def _import_nacl() -> tuple[bool, str]:
    try:
        importlib.import_module("nacl.secret")
        importlib.import_module("nacl.utils")
        return True, ""
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


def _import_davey() -> tuple[bool, str]:
    """Importe davey, en contournant son ``__init__.py`` défectueux si besoin.

    Certaines versions de davey font ``__doc__ = davey.__doc__`` sans que le
    nom ``davey`` soit lié, ce qui lève ``NameError``. Dans ce cas on charge
    directement l'extension ``davey.davey`` et on la réenregistre comme module
    ``davey`` : c'est elle qui expose ``DAVE_PROTOCOL_VERSION`` et ``DaveSession``.
    """
    module = None
    try:
        module = importlib.import_module("davey")
    except NameError:
        pass
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"

    if (
        module is not None
        and hasattr(module, "DAVE_PROTOCOL_VERSION")
        and hasattr(module, "DaveSession")
    ):
        return True, ""

    # Module absent ou partiellement initialisé : charger l'extension directement.
    try:
        extension = importlib.import_module("davey.davey")
        sys.modules["davey"] = extension
        if hasattr(extension, "DAVE_PROTOCOL_VERSION") and hasattr(extension, "DaveSession"):
            return True, ""
        return False, "extension davey incomplète (DAVE_PROTOCOL_VERSION / DaveSession absents)"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


def _disable_dave_e2ee() -> None:
    """Annonce version DAVE 0 : Discord envoie/attend un audio non chiffré.

    ``has_dave`` doit rester True pour satisfaire la validation de
    ``VoiceClient.__init__``, mais le chiffrement de bout en bout casse la
    lecture des sources PCM classiques (le flux part chiffré d'un côté et en
    clair de l'autre, d'où un silence complet).
    """
    try:
        from discord.voice_state import VoiceConnectionState

        VoiceConnectionState.max_dave_protocol_version = property(lambda self: 0)
        logger.info("Chiffrement vocal DAVE désactivé (audio en clair).")
    except Exception as exc:
        logger.warning("Impossible de désactiver DAVE : %s", exc)


def ffmpeg_executable() -> str | None:
    """Résout ffmpeg : variable FFMPEG_PATH, dossier du bot, puis PATH."""
    configured = os.getenv("FFMPEG_PATH", "").strip().strip('"')
    if configured and Path(configured).is_file():
        return configured
    root = Path(__file__).resolve().parent
    for name in ("ffmpeg.exe", "ffmpeg"):
        candidate = root / name
        if candidate.is_file():
            return str(candidate)
    return shutil.which("ffmpeg")


def voice_support_state() -> dict[str, Any]:
    """Retourne l'état des dépendances vocales pour un diagnostic explicite."""
    nacl_ok, nacl_error = _import_nacl()
    davey_ok, davey_error = _import_davey()
    ffmpeg = ffmpeg_executable()
    return {
        "pynacl": nacl_ok,
        "pynacl_error": nacl_error,
        "davey": davey_ok,
        "davey_error": davey_error,
        "ffmpeg": ffmpeg is not None,
        "ffmpeg_path": ffmpeg or "",
        "python": sys.executable,
        "version": sys.version.split()[0],
    }


def ensure_voice_support() -> dict[str, Any]:
    """Charge PyNaCl si possible et resynchronise le drapeau de discord.py."""
    site = _local_site_packages()
    if site is not None and str(site) not in sys.path:
        sys.path.insert(0, str(site))
        logger.info("Dépendances vocales chargées depuis %s", site)

    ok, error = _import_nacl()

    try:
        from discord import voice_client as _voice_client
        from discord import voice_state as _voice_state

        if ok and not getattr(_voice_client, "has_nacl", False):
            _voice_client.has_nacl = True
            logger.info("Drapeau vocal discord.py réactivé (PyNaCl disponible).")
        elif not ok and getattr(_voice_client, "has_nacl", False):
            _voice_client.has_nacl = False

        davey_ok, davey_error = _import_davey()
        if davey_ok:
            module_davey = sys.modules.get("davey")
            if module_davey is not None:
                _voice_state.davey = module_davey
            for module in (_voice_state, _voice_client):
                if not getattr(module, "has_dave", False):
                    module.has_dave = True
                    logger.info("Drapeau davey réactivé dans discord.%s", module.__name__)
            _disable_dave_e2ee()
        else:
            for module in (_voice_state, _voice_client):
                if getattr(module, "has_dave", False):
                    module.has_dave = False
            logger.warning("davey indisponible : %s", davey_error)
    except Exception:
        pass

    state = voice_support_state()
    if not state["pynacl"]:
        logger.warning(
            "PyNaCl indisponible : %s (Python %s, interpréteur %s)",
            state["pynacl_error"],
            state["version"],
            state["python"],
        )
    return state


def explain_voice_error(exc: BaseException) -> str:
    """Explique une erreur vocale en identifiant la dépendance réellement manquante."""
    text = _details(exc)
    lowered = text.casefold()

    if "pynacl" in lowered or ("nacl" in lowered and "secret" in lowered):
        state = voice_support_state()
        if state["pynacl"]:
            return (
                "PyNaCl est installé mais discord.py ne l'avait pas détecté au démarrage. "
                "Le drapeau vocal a été corrigé : réessayez la commande. "
                f"Détail : {text}"
            )
        return (
            "PyNaCl n'est pas importable par l'interpréteur qui exécute le bot. "
            "Lancez le bot avec `venv\\Scripts\\python.exe main.py` (et non le Python "
            "système), puis réinstallez si besoin avec "
            "`venv\\Scripts\\python.exe -m pip install --force-reinstall PyNaCl==1.6.2`. "
            f"Diagnostic : Python {state['version']} ({state['python']}), "
            f"erreur d'import : {state['pynacl_error']}. Détail : {text}"
        )
    if "davey" in lowered:
        state = voice_support_state()
        if state["davey"]:
            return (
                "davey est disponible mais discord.py ne l'avait pas détecté. "
                "Le drapeau vocal a été corrigé : réessayez la commande. "
                f"Détail : {text}"
            )
        return (
            "davey n'est pas importable par l'interpréteur du bot. Lancez le bot avec "
            "`venv\\Scripts\\python.exe main.py`, puis réinstallez avec "
            "`venv\\Scripts\\python.exe -m pip install --force-reinstall davey`. "
            f"Diagnostic : {state['davey_error']}. Détail : {text}"
        )
    if "ffmpeg" in lowered or "ffprobe" in lowered:
        return (
            "ffmpeg est introuvable ou inaccessible. Installez-le et ajoutez-le au PATH. "
            f"Détail : {text}"
        )
    if (
        "permission" in lowered
        or "forbidden" in lowered
        or "connect" in lowered
        or "parler" in lowered
    ):
        return (
            "Permissions vocales insuffisantes : vérifiez les droits « Connect » et "
            f"« Parler » du bot sur ce salon. Détail : {text}"
        )
    return f"Erreur vocale : {text}"
