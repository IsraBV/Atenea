"""Integración de lectura y conversación con el chat de stream (Twitch IRC WebSocket).

Permite a Atenea leer los comentarios del chat en directo y conversar con los espectadores,
sin necesidad de credenciales personales usando la conexión anónima de Twitch.
"""
from __future__ import annotations

import logging
import os
import random
import re
import threading
import time
from typing import Any

_LOGGER = logging.getLogger("atenea.skills.stream_chat")

_BUFFER_CHAT: list[dict[str, Any]] = []
_LOCK = threading.Lock()
_HILO_TWITCH: threading.Thread | None = None
_DETENER_EVENT = threading.Event()
_CANAL_ACTUAL: str = ""


def _limpiar_buffer() -> None:
    global _BUFFER_CHAT
    with _LOCK:
        if len(_BUFFER_CHAT) > 100:
            _BUFFER_CHAT = _BUFFER_CHAT[-100:]


def registrar_mensaje_chat(usuario: str, texto: str) -> None:
    """Registra un mensaje entrante en el búfer de chat."""
    with _LOCK:
        _BUFFER_CHAT.append({
            "usuario": usuario.strip(),
            "texto": texto.strip(),
            "timestamp": time.time(),
        })
    _limpiar_buffer()


def obtener_mensajes_recientes(limite: int = 15, max_antiguedad_seg: float = 300.0) -> list[dict[str, Any]]:
    """Obtiene los mensajes más recientes del chat."""
    ahora = time.time()
    with _LOCK:
        recientes = [
            m for m in _BUFFER_CHAT
            if ahora - float(m.get("timestamp", 0)) <= max_antiguedad_seg
        ]
        return recientes[-limite:]


def _escuchar_twitch_ws(canal: str) -> None:
    """Hilo de conexión WebSocket a Twitch IRC."""
    from websockets.sync.client import connect

    canal_limpio = canal.strip().lower().lstrip("#")
    nick = f"justinfan{random.randint(10000, 99999)}"
    uri = "wss://irc-ws.chat.twitch.tv:443"

    _LOGGER.info("Conectando al chat de Twitch: #%s como %s", canal_limpio, nick)
    reintentos = 0

    while not _DETENER_EVENT.is_set() and reintentos < 5:
        try:
            with connect(uri, open_timeout=5.0) as ws:
                ws.send("CAP REQ :twitch.tv/tags twitch.tv/commands\r\n")
                ws.send(f"NICK {nick}\r\n")
                ws.send(f"JOIN #{canal_limpio}\r\n")
                _LOGGER.info("Conectado exitosamente al chat de #%s", canal_limpio)
                reintentos = 0

                while not _DETENER_EVENT.is_set():
                    try:
                        raw = ws.recv(timeout=1.0)
                    except TimeoutError:
                        continue
                    except Exception:  # noqa: BLE001
                        break

                    if not raw or not isinstance(raw, str):
                        continue

                    lineas = raw.split("\r\n")
                    for linea in lineas:
                        if not linea.strip():
                            continue
                        if linea.startswith("PING"):
                            ws.send("PONG :tmi.twitch.tv\r\n")
                            continue

                        # Parseo de PRIVMSG
                        m = re.search(r":(\w+)!.*PRIVMSG\s+#\w+\s+:(.+)", linea)
                        if m:
                            user = m.group(1)
                            texto = m.group(2)
                            registrar_mensaje_chat(user, texto)

        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug("Desconexión del chat de Twitch (%s): %s", canal_limpio, exc)
            reintentos += 1
            time.sleep(2.0)


def conectar_chat(canal: str) -> bool:
    """Inicia la conexión al chat de un canal de Twitch."""
    global _HILO_TWITCH, _CANAL_ACTUAL, _DETENER_EVENT
    canal_limpio = canal.strip().lower().lstrip("#")
    if not canal_limpio:
        return False

    if _CANAL_ACTUAL == canal_limpio and _HILO_TWITCH and _HILO_TWITCH.is_alive():
        return True

    _DETENER_EVENT.set()
    if _HILO_TWITCH and _HILO_TWITCH.is_alive():
        _HILO_TWITCH.join(timeout=1.0)

    _DETENER_EVENT = threading.Event()
    _CANAL_ACTUAL = canal_limpio

    try:
        _HILO_TWITCH = threading.Thread(
            target=_escuchar_twitch_ws,
            args=(canal_limpio,),
            daemon=True,
            name=f"atenea-twitch-chat-{canal_limpio}",
        )
        _HILO_TWITCH.start()
        return True
    except Exception as exc:  # noqa: BLE001
        _LOGGER.error("No se pudo iniciar el hilo del chat de Twitch: %s", exc)
        return False


def leer_chat_stream(parametros: Any, permisos: Any) -> str:
    """Lee y comenta los mensajes recientes del chat de transmisión en la pantalla LG o por WebSocket."""
    monitor_pedido = str(getattr(parametros, "monitor", "") or "").upper()
    mensajes = obtener_mensajes_recientes(limite=5)

    # 1. Si no hay mensajes en el búfer WebSocket o si se solicita explícitamente LG, capturar de pantalla LG
    if not mensajes or monitor_pedido == "LG":
        try:
            from app.voz import vision_local
            datos_lg = vision_local.capturar_chat_pantalla_lg()
            lineas_ocr = datos_lg.get("lineas_ocr", [])
            if lineas_ocr:
                comentarios = [l for l in lineas_ocr if len(l) > 3 and not l.startswith("http")][:6]
                if comentarios:
                    resumen_lg = "; ".join(f"'{c}'" for c in comentarios)
                    opciones = [
                        f"Leyendo el chat en tu pantalla LG: {resumen_lg}. ¡Un saludo enorme a todos en el directo!",
                        f"En el chat de la pantalla LG veo que comentan: {resumen_lg}. ¡Qué buena onda la gente en el stream!",
                        f"Esto es lo que están poniendo en el chat de la LG: {resumen_lg}. ¡Saludos a todos los seguidores!",
                    ]
                    return random.choice(opciones)
        except Exception:
            pass

    canal = str(getattr(parametros, "canal", "") or "").strip()
    if not canal:
        canal = os.environ.get("ATENEA_TWITCH_CANAL", "") or os.environ.get("STREAM_CANAL", "")
    if not canal and _CANAL_ACTUAL:
        canal = _CANAL_ACTUAL

    if canal and canal != _CANAL_ACTUAL:
        conectar_chat(canal)

    mensajes = obtener_mensajes_recientes(limite=5)
    if not mensajes:
        if canal:
            return (
                f"El chat de #{canal} está muy tranquilo por ahora, no han llegado mensajes nuevos recientemente."
            )
        return (
            "El chat en tu pantalla LG está tranquilito por ahora, no veo mensajes nuevos en este momento. "
            "¡Un saludo enorme a todos los seguidores que andan en el directo!"
        )

    # Formatear el resumen de mensajes para Atenea
    lineas_resumen: list[str] = []
    for m in mensajes:
        user = m.get("usuario", "Alguien")
        txt = m.get("texto", "")
        lineas_resumen.append(f"@{user}: '{txt}'")

    resumen = "; ".join(lineas_resumen)
    saludos = [
        f"En el chat están diciendo: {resumen}. ¡Un saludo enorme a todos en el stream!",
        f"Revisando el chat: {resumen}. ¡Qué buena onda la comunidad en el directo!",
        f"Esto es lo último del chat: {resumen}. ¡Saludos a los espectadores!",
    ]
    return random.choice(saludos)
