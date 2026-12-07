"""Chat de directo multiplataforma (Twitch + Kick + TikTok) para Atenea y OBS.

Conecta de forma simultánea y local a:
- Twitch (IRC WebSocket anónimo `wss://irc-ws.chat.twitch.tv:443`)
- Kick (Pusher WebSocket oficial `chatrooms.<id>.v2`)
- TikTok (TikTokLive si está disponible, o puente local)

Todos los mensajes convergen en un solo búfer ordenado con insignia de plataforma,
visible tanto en la vista Overlays/OBS de Atenea como en el panel/dock de OBS
(`http://127.0.0.1:8765/overlay/chat`).
"""
from __future__ import annotations

import json
import logging
import os
import random
import re
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

_LOGGER = logging.getLogger("atenea.skills.stream_chat")
_ARCHIVO_CANALES = Path(__file__).resolve().parent.parent / "config" / "stream_chat.json"

_COLORES_PLATAFORMA: dict[str, str] = {
    "twitch": "#9146FF",
    "kick": "#53FC18",
    "tiktok": "#FE2C55",
    "panel": "#6E7BF2",
}

_BUFFER_CHAT: list[dict[str, Any]] = []
_LOCK = threading.Lock()
_SEQ_MSG = 0

_CANALES: dict[str, str] = {"twitch": "", "kick": "", "tiktok": ""}
_ESTADOS: dict[str, str] = {"twitch": "desconectado", "kick": "desconectado", "tiktok": "desconectado"}
_HILOS: dict[str, threading.Thread | None] = {"twitch": None, "kick": None, "tiktok": None}
_EVENTOS: dict[str, threading.Event] = {
    "twitch": threading.Event(),
    "kick": threading.Event(),
    "tiktok": threading.Event(),
}

# Compatibilidad con código previo que importa _CANAL_ACTUAL
_CANAL_ACTUAL: str = ""


def _cargar_canales_guardados() -> None:
    global _CANAL_ACTUAL
    try:
        if _ARCHIVO_CANALES.exists():
            data = json.loads(_ARCHIVO_CANALES.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                for p in ("twitch", "kick", "tiktok"):
                    val = str(data.get(p) or "").strip().lstrip("#@")
                    _CANALES[p] = val
                _CANAL_ACTUAL = _CANALES["twitch"]
    except Exception:
        pass


def _guardar_canales() -> None:
    try:
        _ARCHIVO_CANALES.parent.mkdir(parents=True, exist_ok=True)
        _ARCHIVO_CANALES.write_text(
            json.dumps(_CANALES, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass


_cargar_canales_guardados()


def _limpiar_buffer() -> None:
    global _BUFFER_CHAT
    with _LOCK:
        if len(_BUFFER_CHAT) > 150:
            _BUFFER_CHAT = _BUFFER_CHAT[-150:]


def registrar_mensaje_chat(
    usuario: str,
    texto: str,
    plataforma: str = "twitch",
    color: str = "",
) -> dict[str, Any]:
    """Registra un mensaje entrante en el búfer unificado multiplataforma."""
    global _SEQ_MSG
    plat = str(plataforma or "twitch").strip().lower()
    if plat not in _COLORES_PLATAFORMA:
        plat = "panel"
    col = color or _COLORES_PLATAFORMA[plat]
    with _LOCK:
        _SEQ_MSG += 1
        msg = {
            "id": _SEQ_MSG,
            "plataforma": plat,
            "color": col,
            "usuario": str(usuario or "Espectador").strip()[:64],
            "texto": str(texto or "").strip()[:500],
            "timestamp": time.time(),
        }
        _BUFFER_CHAT.append(msg)
    _limpiar_buffer()
    return msg


def obtener_mensajes_recientes(
    limite: int = 40,
    max_antiguedad_seg: float = 1800.0,
    desde_id: int = 0,
) -> list[dict[str, Any]]:
    """Obtiene los mensajes más recientes del chat unificado."""
    ahora = time.time()
    with _LOCK:
        recientes = [
            dict(m)
            for m in _BUFFER_CHAT
            if (ahora - float(m.get("timestamp", 0)) <= max_antiguedad_seg)
            and (int(m.get("id", 0)) > int(desde_id or 0))
        ]
        return recientes[-limite:]


def estado_chat_multiplataforma() -> dict[str, Any]:
    """Devuelve el estado actual de Twitch, Kick y TikTok."""
    with _LOCK:
        return {
            "canales": dict(_CANALES),
            "estados": dict(_ESTADOS),
            "total_mensajes": len(_BUFFER_CHAT),
        }


# ------------------------------------------------------------------ Twitch IRC WS
def _escuchar_twitch_ws(canal: str, detener: threading.Event) -> None:
    from websockets.sync.client import connect

    canal_limpio = canal.strip().lower().lstrip("#@")
    nick = f"justinfan{random.randint(10000, 99999)}"
    uri = "wss://irc-ws.chat.twitch.tv:443"

    _ESTADOS["twitch"] = "conectando"
    reintentos = 0
    while not detener.is_set() and reintentos < 5:
        try:
            with connect(uri, open_timeout=6.0) as ws:
                ws.send("CAP REQ :twitch.tv/tags twitch.tv/commands\r\n")
                ws.send(f"NICK {nick}\r\n")
                ws.send(f"JOIN #{canal_limpio}\r\n")
                _ESTADOS["twitch"] = "conectado"
                reintentos = 0

                while not detener.is_set():
                    try:
                        raw = ws.recv(timeout=1.0)
                    except TimeoutError:
                        continue
                    except Exception:
                        break
                    if not raw or not isinstance(raw, str):
                        continue
                    for linea in raw.split("\r\n"):
                        if not linea.strip():
                            continue
                        if linea.startswith("PING"):
                            ws.send("PONG :tmi.twitch.tv\r\n")
                            continue
                        m = re.search(r":(\w+)!.*PRIVMSG\s+#\w+\s+:(.+)", linea)
                        if m:
                            registrar_mensaje_chat(m.group(1), m.group(2), plataforma="twitch")
        except Exception as exc:
            _LOGGER.debug("Desconexión Twitch (%s): %s", canal_limpio, exc)
            _ESTADOS["twitch"] = "reconectando"
            reintentos += 1
            time.sleep(2.5)
    if not detener.is_set():
        _ESTADOS["twitch"] = "desconectado"


# ------------------------------------------------------------------ Kick Pusher WS
def _obtener_chatroom_kick(canal: str) -> int | None:
    slug_raw = canal.strip().lower().lstrip("@#")
    # Kick convierte guiones bajos '_' a guiones '-' en el slug del canal (ej. isra_210 -> isra-210)
    candidatos = [slug_raw]
    slug_guion = slug_raw.replace("_", "-")
    if slug_guion != slug_raw:
        candidatos.append(slug_guion)

    for slug in candidatos:
        for url in (
            f"https://kick.com/api/v2/channels/{slug}",
            f"https://kick.com/api/v1/channels/{slug}",
        ):
            try:
                req = urllib.request.Request(
                    url,
                    headers={
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                        "Accept": "application/json",
                    },
                )
                with urllib.request.urlopen(req, timeout=6.0) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                chatroom = data.get("chatroom") or {}
                cid = chatroom.get("id")
                if cid:
                    return int(cid)
            except Exception:
                continue
    return None


def _escuchar_kick_ws(canal: str, detener: threading.Event) -> None:
    from websockets.sync.client import connect

    slug = canal.strip().lower().lstrip("@#")
    _ESTADOS["kick"] = "conectando"
    chatroom_id = _obtener_chatroom_kick(slug)
    if not chatroom_id:
        _ESTADOS["kick"] = "sin_chatroom"
        _LOGGER.warning("Kick: no se pudo resolver chatroom para '%s'", slug)
        return

    uri = "wss://ws-us2.pusher.com/app/32cbd69e4b950bf97679?protocol=7&client=js&version=8.4.0-rc2&flash=false"
    reintentos = 0
    while not detener.is_set() and reintentos < 5:
        try:
            with connect(uri, open_timeout=6.0) as ws:
                sub = json.dumps({
                    "event": "pusher:subscribe",
                    "data": {"auth": "", "channel": f"chatrooms.{chatroom_id}.v2"},
                })
                ws.send(sub)
                _ESTADOS["kick"] = "conectado"
                reintentos = 0

                while not detener.is_set():
                    try:
                        raw = ws.recv(timeout=1.0)
                    except TimeoutError:
                        continue
                    except Exception:
                        break
                    if not raw or not isinstance(raw, str):
                        continue
                    try:
                        pkt = json.loads(raw)
                    except Exception:
                        continue
                    ev = str(pkt.get("event") or "")
                    if ev == "pusher:ping":
                        ws.send(json.dumps({"event": "pusher:pong", "data": {}}))
                        continue
                    if "ChatMessageEvent" in ev:
                        datos = pkt.get("data")
                        if isinstance(datos, str):
                            try:
                                datos = json.loads(datos)
                            except Exception:
                                datos = {}
                        if isinstance(datos, dict):
                            sender = datos.get("sender") or {}
                            user = str(sender.get("username") or "KickUser")
                            texto = str(datos.get("content") or "").strip()
                            if texto:
                                registrar_mensaje_chat(user, texto, plataforma="kick")
        except Exception as exc:
            _LOGGER.debug("Desconexión Kick (%s): %s", slug, exc)
            _ESTADOS["kick"] = "reconectando"
            reintentos += 1
            time.sleep(2.5)
    if not detener.is_set():
        _ESTADOS["kick"] = "desconectado"


# ------------------------------------------------------------------ TikTok Live
def _escuchar_tiktok(usuario: str, detener: threading.Event) -> None:
    handle = usuario.strip().lstrip("@#")
    _ESTADOS["tiktok"] = "conectando"
    try:
        from TikTokLive import TikTokLiveClient  # type: ignore[import-not-found]
        from TikTokLive.events import CommentEvent  # type: ignore[import-not-found]
    except Exception:
        # Sin dependencia opcional TikTokLive: dejamos registrado el usuario en espera
        _ESTADOS["tiktok"] = "listo (instala TikTokLive para directo)"
        return

    import asyncio

    async def _run() -> None:
        client = TikTokLiveClient(unique_id=f"@{handle}")

        @client.on(CommentEvent)
        async def on_comment(event: Any) -> None:
            try:
                user = str(getattr(event.user, "nickname", "") or getattr(event.user, "unique_id", "TikTok"))
                txt = str(getattr(event, "comment", "") or "").strip()
                if txt:
                    registrar_mensaje_chat(user, txt, plataforma="tiktok")
            except Exception:
                pass

        try:
            _ESTADOS["tiktok"] = "conectado"
            await client.start()
        except Exception as exc:
            _LOGGER.debug("TikTok Live (%s) no disponible/offline: %s", handle, exc)
            _ESTADOS["tiktok"] = "offline"

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(_run())
    except Exception:
        _ESTADOS["tiktok"] = "offline"
    finally:
        try:
            loop.close()
        except Exception:
            pass


# ------------------------------------------------------------------ Control unificado
def _conectar_plataforma(plat: str, usuario: str) -> bool:
    global _CANAL_ACTUAL
    limpio = str(usuario or "").strip().lstrip("#@")
    _EVENTOS[plat].set()
    hilo_prev = _HILOS.get(plat)
    if hilo_prev and hilo_prev.is_alive():
        hilo_prev.join(timeout=0.8)

    _CANALES[plat] = limpio
    if plat == "twitch":
        _CANAL_ACTUAL = limpio
    _guardar_canales()

    if not limpio:
        _ESTADOS[plat] = "desconectado"
        _HILOS[plat] = None
        return False

    ev = threading.Event()
    _EVENTOS[plat] = ev
    target = (
        _escuchar_twitch_ws
        if plat == "twitch"
        else _escuchar_kick_ws
        if plat == "kick"
        else _escuchar_tiktok
    )
    hilo = threading.Thread(
        target=target,
        args=(limpio, ev),
        daemon=True,
        name=f"atenea-chat-{plat}-{limpio}",
    )
    _HILOS[plat] = hilo
    hilo.start()
    return True


def conectar_chat(canal: str) -> bool:
    """Compatibilidad: conecta únicamente el canal de Twitch."""
    return _conectar_plataforma("twitch", canal)


def conectar_multiplataforma(
    twitch: str = "",
    kick: str = "",
    tiktok: str = "",
) -> dict[str, Any]:
    """Conecta simultáneamente Twitch, Kick y TikTok al chat unificado."""
    if twitch is not None:
        _conectar_plataforma("twitch", twitch)
    if kick is not None:
        _conectar_plataforma("kick", kick)
    if tiktok is not None:
        _conectar_plataforma("tiktok", tiktok)
    return estado_chat_multiplataforma()


def leer_chat_stream(parametros: Any, permisos: Any) -> str:
    """Lee y comenta los mensajes recientes del chat de transmisión (Twitch/Kick/TikTok o LG)."""
    monitor_pedido = str(getattr(parametros, "monitor", "") or "").upper()
    mensajes = obtener_mensajes_recientes(limite=6)

    if not mensajes or monitor_pedido == "LG":
        try:
            from app.voz import vision_local

            datos_lg = vision_local.capturar_chat_pantalla_lg()
            lineas_ocr = datos_lg.get("lineas_ocr", [])
            if lineas_ocr:
                comentarios = [l for l in lineas_ocr if len(l) > 3 and not l.startswith("http")][:6]
                if comentarios:
                    resumen_lg = "; ".join(f"'{c}'" for c in comentarios)
                    return random.choice([
                        f"Leyendo el chat en tu pantalla LG: {resumen_lg}. ¡Un saludo enorme a todos en el directo!",
                        f"En el chat de la pantalla LG veo que comentan: {resumen_lg}. ¡Qué buena onda la gente en el stream!",
                    ])
        except Exception:
            pass

    canal = str(getattr(parametros, "canal", "") or "").strip()
    if not canal:
        canal = os.environ.get("ATENEA_TWITCH_CANAL", "") or os.environ.get("STREAM_CANAL", "")
    if not canal and _CANAL_ACTUAL:
        canal = _CANAL_ACTUAL
    if canal and canal != _CANAL_ACTUAL:
        conectar_chat(canal)

    mensajes = obtener_mensajes_recientes(limite=6)
    if not mensajes:
        return "El chat del directo está tranquilito por ahora, todavía no llegan mensajes nuevos."

    lineas_resumen = [
        f"[{m.get('plataforma', 'chat').upper()}] @{m.get('usuario', 'Alguien')}: '{m.get('texto', '')}'"
        for m in mensajes
    ]
    resumen = "; ".join(lineas_resumen)
    return random.choice([
        f"En el chat multiplataforma están diciendo: {resumen}. ¡Un saludo enorme a todos en el stream!",
        f"Revisando el chat: {resumen}. ¡Qué buena onda la comunidad en el directo!",
    ])
