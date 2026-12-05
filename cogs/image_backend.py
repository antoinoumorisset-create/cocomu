"""Génération d'images pour le bot.

Deux fournisseurs sont supportés :
- Gemini (Interactions API, nano banana) quand le quota le permet ;
- Pollinations (flux, sans clé) en repli automatique.

Le module ne gère pas les quotas : c'est le cog ``imagegen`` qui s'en charge.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
import urllib.parse
from dataclasses import dataclass
from typing import Any

import aiohttp

logger = logging.getLogger("bot.image")

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_IMAGE_MODEL = "gemini-3.1-flash-lite-image"
POLLINATIONS_URL = "https://image.pollinations.ai/prompt"
POLLINATIONS_MODEL = "flux"
TIMEOUT = 120.0


class ImageGenerationError(Exception):
    """Aucun fournisseur n'a pu générer l'image."""


# Pollinations limite le gratuit à 1 image par 45 s par IP : on sérialise les
# appels et on réessaie après le délai plutôt que d'envoyer une erreur.
_pollinations_lock = asyncio.Lock()

# La clé Gemini gratuite n'a souvent aucun quota image : après un 429 on ne
# retente pas inutilement pendant 24 h.
_gemini_disabled_until = 0.0


@dataclass(slots=True)
class GeneratedImage:
    data: bytes
    backend: str
    model: str

    @property
    def filename(self) -> str:
        ext = "jpg" if self.data[:2] == b"\xff\xd8" else "png"
        return f"cocomu-image.{ext}"


def _gemini_error(data: Any) -> str:
    if isinstance(data, dict):
        error = data.get("error")
        if isinstance(error, dict):
            return str(error.get("message") or error.get("code") or error)[:300]
        if error:
            return str(error)[:300]
    return str(data)[:300]


async def _generate_gemini(
    session: aiohttp.ClientSession, prompt: str, api_key: str, model: str
) -> GeneratedImage:
    if not api_key:
        raise ImageGenerationError("clé Gemini absente")
    payload: dict[str, Any] = {
        "model": model,
        "input": [{"type": "text", "text": prompt}],
        "response_format": {"type": "image", "mime_type": "image/jpeg", "image_size": "1K"},
    }
    headers = {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json",
        "Api-Revision": "2026-05-20",
    }
    global _gemini_disabled_until
    async with session.post(
        f"{GEMINI_BASE_URL}/interactions", json=payload, headers=headers
    ) as resp:
        raw = await resp.text()
        if resp.status == 429:
            _gemini_disabled_until = time.monotonic() + 86400
            raise ImageGenerationError(_gemini_error(raw))
        if resp.status != 200:
            raise ImageGenerationError(_gemini_error(raw))
        data = json.loads(raw)
        image = data.get("output_image") or {}
        encoded = image.get("data") if isinstance(image, dict) else None
        if not encoded:
            for step in data.get("steps") or []:
                if not isinstance(step, dict):
                    continue
                for part in step.get("content") or []:
                    if isinstance(part, dict) and part.get("type") == "image":
                        encoded = part.get("data")
                        if encoded:
                            break
                if encoded:
                    break
        if not encoded:
            raise ImageGenerationError("Gemini n'a renvoyé aucune image")
        return GeneratedImage(base64.b64decode(encoded), "Gemini", model)


async def _generate_pollinations(
    session: aiohttp.ClientSession, prompt: str, model: str
) -> GeneratedImage:
    url = (
        f"{POLLINATIONS_URL}/{urllib.parse.quote(prompt)}"
        f"?width=768&height=768&seed=42&nologo=true&model={model}"
    )
    async with _pollinations_lock:
        last_error = "Pollinations indisponible"
        for attempt in range(3):
            delay = 3 * (attempt + 1)
            try:
                async with session.get(url) as resp:
                    data = await resp.read()
                    status = resp.status
                if status == 200 and data.startswith((b"\xff\xd8", b"\x89PNG")):
                    return GeneratedImage(data, "Pollinations", model)
                if status == 402:
                    delay = 46
                    last_error = "limite gratuite Pollinations atteinte"
                elif status == 429 or status >= 500:
                    last_error = f"HTTP {status}"
                else:
                    raise ImageGenerationError(f"Pollinations indisponible (HTTP {status})")
            except aiohttp.ClientError as exc:
                last_error = str(exc)
            if attempt < 2:
                logger.info("Nouvel essai Pollinations dans %s s (%s)", delay, last_error)
                await asyncio.sleep(delay)
    raise ImageGenerationError(last_error)


async def generate_image(
    prompt: str,
    *,
    gemini_api_key: str = "",
    gemini_model: str = GEMINI_IMAGE_MODEL,
    prefer_gemini: bool = True,
) -> GeneratedImage:
    """Génère une image, en essayant Gemini puis Pollinations."""
    prompt = prompt.strip()
    if not prompt:
        raise ImageGenerationError("prompt vide")

    errors: list[str] = []
    async with aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=TIMEOUT)
    ) as session:
        providers: list[tuple[str, Any]] = []
        if prefer_gemini and gemini_api_key and time.monotonic() >= _gemini_disabled_until:
            providers.append(
                ("Gemini", lambda: _generate_gemini(session, prompt, gemini_api_key, gemini_model))
            )
        providers.append(
            ("Pollinations", lambda: _generate_pollinations(session, prompt, POLLINATIONS_MODEL))
        )
        for name, call in providers:
            try:
                return await call()
            except Exception as exc:
                message = str(exc)
                errors.append(f"{name}: {message}")
                logger.warning("Génération d'image échouée (%s) : %s", name, message)
    raise ImageGenerationError(" ; ".join(errors))
