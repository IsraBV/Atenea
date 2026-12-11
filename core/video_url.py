"""Deteccion de links de video, sin red ni dependencias externas.

Este modulo solo decide *si* un texto trae un enlace de video y *si* la
intencion parece ser analizarlo. La descarga y el analisis viven en
``skills/video_understanding.py``. Mantener la deteccion aqui evita que el
motor de reglas importe el paquete completo de skills (y con el, la red).
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
_EXT_VIDEO_RE = re.compile(r"\.(?:mp4|webm|mov|mkv|m3u8)(?:$|[?#])", re.IGNORECASE)

# Dominios cuyo contenido principal es video. Se comparan por host exacto o
# subdominio para no confundir, por ejemplo, un blog con "video" en la ruta.
_DOMINIOS_VIDEO = (
    "youtube.com",
    "youtube-nocookie.com",
    "youtu.be",
    "tiktok.com",
    "vm.tiktok.com",
    "instagram.com",
    "facebook.com",
    "fb.watch",
    "twitter.com",
    "x.com",
    "vimeo.com",
    "twitch.tv",
    "clips.twitch.tv",
    "dailymotion.com",
    "streamable.com",
    "rumble.com",
    "bitchute.com",
    "odysee.com",
)

_REPRODUCIR = re.compile(
    r"\b(?:reproduce|reproducir|reproducelo|pon|poner|ponlo|toca|tocar|"
    r"abre|abrir|abrelo|lanza|lanzar)\b",
    re.IGNORECASE,
)
_ANALIZAR = re.compile(
    r"\b(?:analiza|analizar|analizalo|analizar[lo]?|explica|explicar|explicame|"
    r"explicamelo|resume|resumir|resumelo|describe|describir|describelo|"
    r"mira|mirar|miralo|ve|ver|velo|comenta|comentar|comentalo|"
    r"de\s+que\s+trata|de\s+qué\s+trata|que\s+es|qué\s+es|contenido|"
    r"entiende|entender|interpreta|interpretar)\b",
    re.IGNORECASE,
)
_RE_VIDEO = re.compile(r"\b(?:video|vídeo|clip|link|enlace)\b", re.IGNORECASE)


def _limpiar_url(cruda: str) -> str:
    return cruda.rstrip(".,;:!?)]}>\"'")


def _host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def es_dominio_video(url: str) -> bool:
    """True si el host pertenece a una plataforma de video conocida."""
    host = _host(url)
    if not host:
        return False
    return any(host == dominio or host.endswith("." + dominio) for dominio in _DOMINIOS_VIDEO)


def detectar_url_video(texto: str) -> str | None:
    """Devuelve el primer link de video del texto, ya limpio, o ``None``."""
    for coincidencia in _URL_RE.finditer(texto or ""):
        url = _limpiar_url(coincidencia.group(0))
        if not url:
            continue
        partes = urlsplit(url)
        if partes.scheme not in ("http", "https") or not partes.netloc:
            continue
        if es_dominio_video(url) or _EXT_VIDEO_RE.search(url):
            return url
    return None


def parece_peticion_video(texto: str) -> bool:
    """Decide si el mensaje pide analizar/ver un video.

    Un link suelto cuenta como peticion de analisis. Si hay verbos claros de
    reproduccion (``reproduce``, ``pon``, ``abre``) y ninguno de analisis, se
    deja pasar para que lo maneje ``control_youtube`` o el navegador.
    """
    texto = (texto or "").strip()
    if not texto:
        return False
    url = detectar_url_video(texto)
    if url:
        quiere_reproducir = bool(_REPRODUCIR.search(texto))
        quiere_analizar = bool(_ANALIZAR.search(texto))
        return not (quiere_reproducir and not quiere_analizar)
    # Sin link: solo si habla de un video/link y pide analizarlo. El historial
    # del chat resuelve el link concreto dentro de la skill.
    return bool(_RE_VIDEO.search(texto) and _ANALIZAR.search(texto))
