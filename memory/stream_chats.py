"""Un chat por seguidor del stream, con historial propio y persistente.

Antes cada comentario con ``.`` creaba un chat nuevo en el panel. Ahora el
primer mensaje de un seguidor crea su chat ``PLATAFORMA · usuario`` y los
siguientes se guardan ahí, de modo que la conversación conserva el hilo sin
llenar la lista de chats.
"""
from __future__ import annotations

import json
import logging
import re as _re
import threading
from pathlib import Path
from typing import Any

_PATRON_EMOJIS = _re.compile(
    "["
    "😀-🙏"  # Emoticonos
    "🌀-🗿"  # S?mbolos y pictogramas
    "🚀-🛿"  # Transporte y mapas
    "🇠-🇿"  # Banderas
    "🤀-🧿"  # S?mbolos suplementarios
    "🩰-🫿"  # S?mbolos extendidos
    "✂-➰"  # Dingbats
    "Ⓜ-🉑"  # Varios
    "🀄-🃏"
    "☀-⛿"  # S?mbolos miscel?neos
    "]+",
    flags=_re.UNICODE,
)

logger = logging.getLogger(__name__)

NOMBRE_MAPA = "stream_chats.json"

_lock = threading.Lock()
_mapa: dict[str, str] | None = None
_ruta_cargada: Path | None = None


def _ruta_por_defecto() -> Path:
    from memory.chat_store import DIR_DATOS

    return Path(DIR_DATOS) / NOMBRE_MAPA


def _clave(plataforma: str, usuario: str) -> str:
    plat = str(plataforma).strip().lower()
    user = str(usuario).strip().lower()
    # Normalizar TikTok: quitar emojis y espacios extra para clave estable
    if plat == "tiktok":
        user = _PATRON_EMOJIS.sub("", user)
        user = _re.sub(r"\s+", "", user)  # sin espacios
    return f"{plat}:{user}"


def _leer_mapa(ruta: Path) -> dict[str, str]:
    global _mapa, _ruta_cargada
    with _lock:
        if _mapa is None or _ruta_cargada != ruta:
            datos: dict[str, str] = {}
            try:
                bruto = json.loads(ruta.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                bruto = None
            if isinstance(bruto, dict):
                datos = {
                    str(k): str(v) for k, v in bruto.items() if str(v).strip()
                }
            _mapa = datos
            _ruta_cargada = ruta
        return _mapa


def _escribir_mapa(ruta: Path, datos: dict[str, str]) -> None:
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        temporal = ruta.with_suffix(".tmp")
        temporal.write_text(
            json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        temporal.replace(ruta)
    except OSError:
        logger.warning("No se pudo guardar el mapa de chats del stream", exc_info=True)


_PREFIJOS_SEGUIDOR = ("twitch", "kick", "tiktok", "panel")


def es_chat_seguidor(chat: Any, ruta: Path | None = None) -> bool:
    """True si ``chat`` es un chat de un seguidor del stream, no de Israel.

    Se reconoce por el título que crea :func:`chat_para_seguidor`
    (``PLATAFORMA · usuario``) o porque su id aparece en el mapa persistente
    (cubre chats renombrados desde el panel).
    """
    if not isinstance(chat, dict):
        return False
    titulo = str(chat.get("titulo") or "").strip().lower()
    if "·" in titulo and titulo.split("·", 1)[0].strip() in _PREFIJOS_SEGUIDOR:
        return True
    cid = str(chat.get("id") or "").strip()
    if not cid:
        return False
    destino = Path(ruta) if ruta is not None else _ruta_por_defecto()
    mapa = _leer_mapa(destino)
    with _lock:
        return cid in mapa.values()


def es_id_chat_seguidor(chat_id: str, ruta: Path | None = None) -> bool:
    """Igual que :func:`es_chat_seguidor` pero recibiendo solo el id."""
    cid = str(chat_id or "").strip()
    if not cid:
        return False
    destino = Path(ruta) if ruta is not None else _ruta_por_defecto()
    mapa = _leer_mapa(destino)
    with _lock:
        return cid in mapa.values()


def chat_para_seguidor(
    chats: Any,
    plataforma: str,
    usuario: str,
    ruta: Path | None = None,
) -> dict[str, Any]:
    """Devuelve el chat persistente del seguidor, creándolo la primera vez.

    ``chats`` es un ``ChatStore`` (se pasa para poder aislarlo en pruebas).
    """
    destino = Path(ruta) if ruta is not None else _ruta_por_defecto()
    clave = _clave(plataforma, usuario)
    mapa = _leer_mapa(destino)

    with _lock:
        cid = mapa.get(clave, "")
    if cid:
        existente = chats.obtener_chat(cid)
        if existente:
            return existente

    titulo = f"{str(plataforma).strip().upper()} · {str(usuario).strip()}"[:120]
    chat_obj = chats.crear_chat(titulo=titulo)
    with _lock:
        mapa[clave] = str(chat_obj["id"])
        _escribir_mapa(destino, mapa)
    return chat_obj
