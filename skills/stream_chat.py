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

import hashlib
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
_BUFFER_ALERTAS: list[dict[str, Any]] = []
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

_PLATAFORMAS = ("twitch", "kick", "tiktok")
_SUPERVISOR: threading.Thread | None = None
_SUPERVISION_ACTIVA = False
_LOCK_SUPERVISOR = threading.Lock()
_FALLOS_SUPERVISOR: dict[str, int] = {p: 0 for p in _PLATAFORMAS}
_PROXIMO_REINICIO: dict[str, float] = {p: 0.0 for p in _PLATAFORMAS}
_INICIO_HILO: dict[str, float] = {p: 0.0 for p in _PLATAFORMAS}
_VIGILANTE_ESTADOS: threading.Thread | None = None
_ULTIMO_ESTADO_VIVO: dict[str, float] = {p: 0.0 for p in _PLATAFORMAS}
_INTERVALO_ESTADO = 30.0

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
    global _BUFFER_CHAT, _BUFFER_ALERTAS
    with _LOCK:
        if len(_BUFFER_CHAT) > 150:
            # Nunca expulsar comentarios ni alertas (seguidores/donaciones) por ráfagas de entradas:
            # conservar hasta 150 comentarios + 40 alertas + las últimas 25 entradas.
            alertas = [m for m in _BUFFER_CHAT if m.get("tipo") in _TIPOS_ALERTA][-40:]
            comentarios = [
                m
                for m in _BUFFER_CHAT
                if m.get("tipo") not in _TIPOS_ALERTA and m.get("tipo") != "entrada"
            ][-150:]
            entradas = [m for m in _BUFFER_CHAT if m.get("tipo") == "entrada"][-25:]
            combinados = comentarios + alertas + entradas
            combinados.sort(key=lambda m: int(m.get("id") or 0))
            _BUFFER_CHAT = combinados
        if len(_BUFFER_ALERTAS) > 60:
            _BUFFER_ALERTAS = _BUFFER_ALERTAS[-60:]


_TIPOS_EVENTO = frozenset(
    {"mensaje", "entrada", "salida", "regalo", "seguidor", "donacion", "sistema"}
)
_TIPOS_ALERTA = frozenset({"seguidor", "donacion", "regalo"})
_CALLBACKS_MENSAJE: list[Any] = []
_RE_PREFIJO_INTERACTIVO = re.compile(r"^\.(?!\.)\s*(.+)$", re.DOTALL)


def extraer_mensaje_interactivo(texto: str) -> str | None:
    """Devuelve el contenido si el comentario empieza con un solo punto (ej. '.hola').

    Ignora puntos suspensivos ('...', '..hola'), texto vacío o mensajes de 1 carácter.
    """
    limpio = str(texto or "").strip()
    if not limpio:
        return None
    m = _RE_PREFIJO_INTERACTIVO.match(limpio)
    if not m:
        return None
    cuerpo = m.group(1).strip()
    if len(cuerpo) < 2 or not any(c.isalnum() for c in cuerpo):
        return None
    return cuerpo[:300]


def registrar_callback_mensaje(fn: Any) -> None:
    """Suscribe un callback para mensajes nuevos del chat de stream."""
    with _LOCK:
        if fn not in _CALLBACKS_MENSAJE:
            _CALLBACKS_MENSAJE.append(fn)


def limpiar_callbacks_mensaje() -> None:
    with _LOCK:
        _CALLBACKS_MENSAJE.clear()


def _color_usuario(usuario: str, plataforma: str) -> str:
    """Color estable y distinto por usuario, legible sobre el overlay oscuro."""
    clave = f"{str(plataforma or '').lower()}:{str(usuario or '').strip().lower()}"
    digest = hashlib.sha256(clave.encode("utf-8")).digest()
    tono = digest[0] * 360 // 256
    saturacion = 76 + digest[1] % 14  # 76-89 %
    luz = 66 + digest[2] % 10  # 66-75 %
    return f"hsl({tono}, {saturacion}%, {luz}%)"


def registrar_mensaje_chat(
    usuario: str,
    texto: str,
    plataforma: str = "twitch",
    color: str = "",
    tipo: str = "mensaje",
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Registra un mensaje o evento en el búfer unificado multiplataforma.

    ``tipo`` distingue mensajes normales, entradas al directo (TikTok),
    nuevos seguidores (``seguidor``) y donaciones/regalos/subs/bits (``donacion``).
    """
    global _SEQ_MSG
    plat = str(plataforma or "twitch").strip().lower()
    if plat not in _COLORES_PLATAFORMA:
        plat = "panel"
    tipo_limpio = str(tipo or "mensaje").strip().lower()
    if tipo_limpio not in _TIPOS_EVENTO:
        tipo_limpio = "mensaje"
    col = color or _COLORES_PLATAFORMA[plat]
    usuario_limpio = str(usuario or "Espectador").strip()[:64] or "Espectador"
    with _LOCK:
        _SEQ_MSG += 1
        msg: dict[str, Any] = {
            "id": _SEQ_MSG,
            "plataforma": plat,
            "tipo": tipo_limpio,
            "color": col,
            "color_usuario": _color_usuario(usuario_limpio, plat),
            "usuario": usuario_limpio,
            "texto": str(texto or "").strip()[:500],
            "timestamp": time.time(),
        }
        if isinstance(meta, dict) and meta:
            msg["meta"] = dict(meta)
        _BUFFER_CHAT.append(msg)
        if tipo_limpio in _TIPOS_ALERTA:
            _BUFFER_ALERTAS.append(dict(msg))
        callbacks = list(_CALLBACKS_MENSAJE) if tipo_limpio == "mensaje" else []
    _limpiar_buffer()
    for cb in callbacks:
        try:
            cb(dict(msg))
        except Exception:
            pass
    return msg


def obtener_alertas_recientes(
    limite: int = 20,
    max_antiguedad_seg: float = 7200.0,
) -> list[dict[str, Any]]:
    """Devuelve seguidores y donaciones recientes para que nunca se pierdan en el chat."""
    ahora = time.time()
    lim = max(1, int(limite or 20))
    with _LOCK:
        recientes = [
            dict(m)
            for m in _BUFFER_ALERTAS
            if (ahora - float(m.get("timestamp", 0)) <= max_antiguedad_seg)
        ]
        return recientes[-lim:]


def obtener_mensajes_recientes(
    limite: int = 40,
    max_antiguedad_seg: float = 1800.0,
    desde_id: int = 0,
) -> list[dict[str, Any]]:
    """Obtiene los mensajes más recientes del chat unificado.

    Garantiza que las ráfagas de entradas (``tipo='entrada'`` en TikTok) nunca
    desplacen a los comentarios reales ni a las alertas de seguidores/donaciones.
    """
    ahora = time.time()
    lim = max(1, int(limite or 40))
    with _LOCK:
        recientes = [
            dict(m)
            for m in _BUFFER_CHAT
            if (ahora - float(m.get("timestamp", 0)) <= max_antiguedad_seg)
            and (int(m.get("id", 0)) > int(desde_id or 0))
        ]
    if int(desde_id or 0) > 0:
        return recientes[-lim:]
    visibles = [m for m in recientes if m.get("tipo") != "entrada"][-lim:]
    entradas = [m for m in recientes if m.get("tipo") == "entrada"][-3:]
    combinados = visibles + entradas
    combinados.sort(key=lambda m: int(m.get("id") or 0))
    return combinados


def estado_chat_multiplataforma() -> dict[str, Any]:
    """Devuelve el estado actual de Twitch, Kick y TikTok."""
    with _LOCK:
        return {
            "canales": dict(_CANALES),
            "estados": dict(_ESTADOS),
            "total_mensajes": len(_BUFFER_CHAT),
        }


# ------------------------------------------------------------------ Twitch IRC WS
def _estado_por_vivo(vivo: bool | None) -> str:
    """Traduce la comprobación de directo sin confundir 'no se pudo' con 'offline'."""
    if vivo is True:
        return "en vivo"
    if vivo is False:
        return "offline"
    return "conectado"


_TWITCH_GQL_URL = "https://gql.twitch.tv/gql"
_TWITCH_WEB_CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"


def _twitch_gql_en_vivo(slug: str) -> bool | None:
    """Consulta directa y en tiempo real a Twitch GraphQL (sin caché de terceros)."""
    payload = {
        "query": "query($login: String!) { user(login: $login) { stream { id type } } }",
        "variables": {"login": slug},
    }
    req = urllib.request.Request(
        _TWITCH_GQL_URL,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "Client-Id": _TWITCH_WEB_CLIENT_ID,
            "Content-Type": "application/json",
            "User-Agent": "Atenea/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=5.0) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    user = (data.get("data") or {}).get("user")
    if not isinstance(user, dict):
        return None
    stream = user.get("stream")
    if isinstance(stream, dict) and (
        stream.get("id") or str(stream.get("type") or "").lower() == "live"
    ):
        return True
    return False


def _twitch_esta_en_vivo(canal: str) -> bool | None:
    """Consulta si un canal de Twitch está transmitiendo en vivo.

    Prioriza Twitch GraphQL en tiempo real (evita falsos 'offline' por caché
    de decapi.me) y usa decapi.me solo como respaldo si GQL falla.
    Devuelve ``None`` cuando ambos servicios fallan.
    """
    slug = canal.strip().lower().lstrip("#@")
    if not slug:
        return False
    try:
        gql = _twitch_gql_en_vivo(slug)
        if gql is not None:
            return gql
    except Exception:
        pass
    try:
        req = urllib.request.Request(
            f"https://decapi.me/twitch/uptime/{slug}",
            headers={"User-Agent": "Atenea/1.0"},
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            txt = resp.read().decode("utf-8", errors="replace").strip().lower()
    except Exception:
        return None
    if not txt:
        return None
    if "offline" in txt:
        return False
    if "error" in txt or "not found" in txt:
        return None
    return True


_TWITCH_BOTS_ALERTA = frozenset(
    {"streamelements", "streamlabs", "nightbot", "fossabot", "wizebot", "botrix", "botrixoficial", "moobot"}
)
_RE_BOT_FOLLOW = re.compile(
    r"(?:^|¡|!|\s)@?([A-Za-z0-9_.\-]{2,32})\s+(?:just followed|followed the channel|acaba de seguir|te acaba de seguir|te comenz[oó] a seguir|te ha seguido|ahora te sigue)",
    re.IGNORECASE,
)


def _unescape_irc_tag(val: str) -> str:
    return (
        val.replace("\\s", " ")
        .replace("\\:", ";")
        .replace("\\r", "")
        .replace("\\n", " ")
        .replace("\\\\", "\\")
    )


def _parsear_tags_irc(linea: str) -> tuple[dict[str, str], str]:
    """Separa los tags IRCv3 (@k=v;...) del resto de la línea de Twitch."""
    if not linea.startswith("@"):
        return {}, linea
    espacio = linea.find(" ")
    if espacio <= 1:
        return {}, linea
    crudo = linea[1:espacio]
    resto = linea[espacio + 1 :]
    tags: dict[str, str] = {}
    for par in crudo.split(";"):
        if "=" in par:
            k, v = par.split("=", 1)
            tags[k] = _unescape_irc_tag(v)
    return tags, resto


def _nombre_plan_twitch(plan: str) -> str:
    p = str(plan or "").strip().lower()
    if p == "prime":
        return "Prime"
    if p == "2000":
        return "Tier 2"
    if p == "3000":
        return "Tier 3"
    return "Tier 1"


def _procesar_linea_twitch(linea: str) -> bool:
    """Procesa una línea IRC de Twitch (chat, Bits/Cheers, Subs, Gift Subs y Raids)."""
    tags, resto = _parsear_tags_irc(linea)

    # 1) USERNOTICE: suscripciones, resubs, subs regaladas y raids
    m_un = re.search(r"USERNOTICE\s+#\w+(?:\s+:(.*))?$", resto)
    if m_un:
        msg_id = str(tags.get("msg-id") or "").lower()
        cuerpo = str(m_un.group(1) or "").strip()
        usuario = str(
            tags.get("display-name")
            or tags.get("login")
            or tags.get("msg-param-displayName")
            or "Espectador"
        ).strip()
        plan = _nombre_plan_twitch(tags.get("msg-param-sub-plan", ""))

        if msg_id in ("sub", "resub"):
            try:
                meses = max(
                    1,
                    int(
                        tags.get("msg-param-cumulative-months")
                        or tags.get("msg-param-months")
                        or 1
                    ),
                )
            except Exception:
                meses = 1
            txt_base = (
                f"se suscribió ({plan}, {meses} meses)"
                if meses > 1
                else f"se suscribió ({plan})"
            )
            txt = f"{txt_base}: {cuerpo}" if cuerpo else txt_base
            registrar_mensaje_chat(
                usuario,
                txt,
                plataforma="twitch",
                tipo="donacion",
                meta={
                    "categoria": "suscripcion",
                    "item": f"Suscripción {plan}",
                    "cantidad": meses,
                    "valor": f"{meses} mes" if meses == 1 else f"{meses} meses",
                },
            )
            return True

        if msg_id in ("subgift", "anonsubgift"):
            destino = str(
                tags.get("msg-param-recipient-display-name")
                or tags.get("msg-param-recipient-user-name")
                or "alguien"
            ).strip()
            quien = "Anónimo" if msg_id == "anonsubgift" else usuario
            registrar_mensaje_chat(
                quien,
                f"regaló 1 suscripción ({plan}) a {destino}",
                plataforma="twitch",
                tipo="donacion",
                meta={
                    "categoria": "suscripcion",
                    "item": f"Sub regalada ({plan})",
                    "cantidad": 1,
                    "valor": f"para {destino}",
                },
            )
            return True

        if msg_id in ("submysterygift", "anonsubmysterygift"):
            try:
                cant = max(1, int(tags.get("msg-param-mass-gift-count") or 1))
            except Exception:
                cant = 1
            quien = "Anónimo" if msg_id == "anonsubmysterygift" else usuario
            registrar_mensaje_chat(
                quien,
                f"regaló {cant} suscripciones ({plan}) a la comunidad",
                plataforma="twitch",
                tipo="donacion",
                meta={
                    "categoria": "suscripcion",
                    "item": f"{cant}× Sub ({plan})",
                    "cantidad": cant,
                    "valor": f"{cant} subs",
                },
            )
            return True

        if msg_id == "raid":
            try:
                viewers = max(1, int(tags.get("msg-param-viewerCount") or 1))
            except Exception:
                viewers = 1
            raider = str(tags.get("msg-param-displayName") or usuario).strip()
            registrar_mensaje_chat(
                raider,
                f"hizo raid con {viewers} espectadores",
                plataforma="twitch",
                tipo="seguidor",
                meta={
                    "categoria": "raid",
                    "item": f"Raid ({viewers})",
                    "cantidad": viewers,
                    "valor": f"{viewers} viewers",
                },
            )
            return True

        return False

    # 2) PRIVMSG: mensajes normales + Bits (Cheers) + alertas de bots de follow
    m_pm = re.search(r":(\w+)!.*PRIVMSG\s+#\w+\s+:(.+)", resto)
    if not m_pm:
        return False
    nick_raw = m_pm.group(1)
    cuerpo = m_pm.group(2).strip()
    usuario = str(tags.get("display-name") or nick_raw).strip() or nick_raw

    bits_raw = str(tags.get("bits") or "").strip()
    if bits_raw.isdigit() and int(bits_raw) > 0:
        bits = int(bits_raw)
        txt = f"donó {bits} Bits: {cuerpo}" if cuerpo else f"donó {bits} Bits"
        registrar_mensaje_chat(
            usuario,
            txt,
            plataforma="twitch",
            tipo="donacion",
            meta={
                "categoria": "bits",
                "item": "Bits",
                "cantidad": bits,
                "valor": f"{bits} Bits",
            },
        )
        return True

    if nick_raw.lower() in _TWITCH_BOTS_ALERTA:
        mf = _RE_BOT_FOLLOW.search(cuerpo)
        if mf:
            registrar_mensaje_chat(
                mf.group(1),
                "te comenzó a seguir",
                plataforma="twitch",
                tipo="seguidor",
                meta={"categoria": "follow", "item": "Seguidor"},
            )
            return True

    registrar_mensaje_chat(usuario, cuerpo, plataforma="twitch")
    return True


def _escuchar_twitch_ws(canal: str, detener: threading.Event) -> None:
    try:
        from websockets.sync.client import connect
    except Exception:
        _ESTADOS["twitch"] = "falta websockets"
        _LOGGER.warning("Twitch: falta la dependencia 'websockets'")
        return

    canal_limpio = canal.strip().lower().lstrip("#@")
    nick = f"justinfan{random.randint(10000, 99999)}"
    uri = "wss://irc-ws.chat.twitch.tv:443"

    _ESTADOS["twitch"] = "conectando"
    reintentos = 0
    # Nunca rendirse: si Twitch corta, la red falla o el socket queda mudo, se
    # reintenta con espera progresiva hasta que el usuario desconecte el chat.
    while not detener.is_set():
        try:
            with connect(uri, open_timeout=6.0) as ws:
                ws.send("CAP REQ :twitch.tv/tags twitch.tv/commands\r\n")
                ws.send(f"NICK {nick}\r\n")
                ws.send(f"JOIN #{canal_limpio}\r\n")
                reintentos = 0
                ultimo_dato = time.monotonic()
                ultimo_envio = time.monotonic()
                # El estado "en vivo/offline" lo refresca el vigilante de estados
                # en otro hilo; aquí nunca se bloquea la lectura de mensajes.
                _ESTADOS["twitch"] = "conectado"

                while not detener.is_set():
                    # Keepalive propio: evita que routers/NAT cierren la conexión
                    # muda y detecta un socket que ya no recibe nada.
                    if time.monotonic() - ultimo_dato > 600.0:
                        raise RuntimeError("Twitch dejó de responder")
                    if time.monotonic() - ultimo_envio > 60.0:
                        ws.send("PING :atenea\r\n")
                        ultimo_envio = time.monotonic()
                    try:
                        raw = ws.recv(timeout=1.0)
                    except TimeoutError:
                        continue
                    except Exception:
                        break
                    if not raw or not isinstance(raw, str):
                        continue
                    ultimo_dato = time.monotonic()
                    for linea in raw.split("\r\n"):
                        if not linea.strip():
                            continue
                        if linea.startswith("PING"):
                            ws.send("PONG :tmi.twitch.tv\r\n")
                            ultimo_envio = time.monotonic()
                            continue
                        _procesar_linea_twitch(linea)
        except Exception as exc:
            _LOGGER.debug("Desconexión Twitch (%s): %s", canal_limpio, exc)
            _ESTADOS["twitch"] = "reconectando"
            reintentos += 1
            espera = min(30.0, 2.0 * (2 ** min(reintentos, 4)))
            detener.wait(espera)
    _ESTADOS["twitch"] = "desconectado"


# ------------------------------------------------------------------ Kick realtime (Centrifugo)
# Desde octubre de 2026 Kick abandonó Pusher y sirve el chat por Centrifugo.
# El flujo (igual que kick.com) es:
#   1. POST /realtime/channels/<channel_id>/chat/connection -> URL del WebSocket.
#   2. POST /realtime/auth/connection con un client_id -> token de invitado (45 min).
#   3. Conectar el WebSocket con Origin https://kick.com, enviar "connect" y
#      suscribirse a "chatrooms.<chatroom_id>.v2".
_KICK_REALTIME_BASE = "https://web.kick.com/api/v1/realtime"
_KICK_ORIGIN = "https://kick.com"
_KICK_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _kick_post_json(url: str, payload: dict[str, Any]) -> dict[str, Any]:
    """POST JSON contra los endpoints realtime de Kick (exigen Origin de kick.com)."""
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "User-Agent": _KICK_UA,
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Origin": _KICK_ORIGIN,
            "Referer": _KICK_ORIGIN + "/",
        },
    )
    with urllib.request.urlopen(req, timeout=8.0) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _obtener_ids_kick(canal: str) -> tuple[int | None, int | None]:
    """Devuelve (channel_id, chatroom_id) de un canal de Kick."""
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
                    headers={"User-Agent": _KICK_UA, "Accept": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=6.0) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                chatroom = data.get("chatroom") or {}
                cid = chatroom.get("id")
                chid = data.get("id")
                if cid:
                    return (
                        int(chid) if chid is not None else None,
                        int(cid),
                    )
            except Exception:
                continue
    return (None, None)


def _kick_esta_en_vivo(canal: str) -> bool | None:
    """Devuelve True/False si Kick reporta el directo; None si no se pudo verificar."""
    slug_raw = canal.strip().lower().lstrip("@#")
    candidatos = [slug_raw]
    slug_guion = slug_raw.replace("_", "-")
    if slug_guion != slug_raw:
        candidatos.append(slug_guion)
    for slug in candidatos:
        try:
            req = urllib.request.Request(
                f"https://kick.com/api/v2/channels/{slug}",
                headers={"User-Agent": _KICK_UA, "Accept": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=6.0) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            ls = data.get("livestream")
            return isinstance(ls, dict) and bool(ls.get("is_live", True))
        except Exception:
            continue
    return None


def _obtener_chatroom_kick(canal: str) -> int | None:
    """Compatibilidad: solo el id de chatroom."""
    return _obtener_ids_kick(canal)[1]


def _kick_resolver_ws(channel_id: int, client_id: str) -> str | None:
    """Pregunta a Kick qué servidor Centrifugo sirve el chat de este canal."""
    try:
        data = _kick_post_json(
            f"{_KICK_REALTIME_BASE}/channels/{channel_id}/chat/connection",
            {
                "client": {"id": client_id, "type": "web"},
                "capabilities": {"accepted_providers": [{"provider": "centrifugo"}]},
            },
        )
    except Exception as exc:
        _LOGGER.debug("Kick: no se pudo negociar el realtime: %s", exc)
        return None
    for conexion in (data.get("data") or {}).get("connections") or []:
        if str(conexion.get("provider") or "") == "centrifugo":
            url = (conexion.get("credentials") or {}).get("url")
            if url:
                return str(url)
    return None


def _kick_token_invitado(client_id: str) -> str | None:
    """Obtiene un token de invitado (JWT ~45 min) para el WebSocket de Kick."""
    try:
        data = _kick_post_json(
            f"{_KICK_REALTIME_BASE}/auth/connection",
            {"client_id": client_id},
        )
    except Exception as exc:
        _LOGGER.debug("Kick: no se pudo obtener el token de invitado: %s", exc)
        return None
    token = (data.get("data") or {}).get("token")
    return str(token) if token else None


def _procesar_push_kick(pkt: dict[str, Any]) -> None:
    """Extrae mensajes, seguidores y donaciones/subs/Kicks de un paquete push de Centrifugo."""
    push = pkt.get("push")
    if not isinstance(push, dict):
        return
    pub = push.get("pub")
    if not isinstance(pub, dict):
        return
    payload = pub.get("data")
    if not isinstance(payload, dict):
        return
    evento = str(payload.get("event") or "")
    datos = payload.get("data")
    if isinstance(datos, str):
        try:
            datos = json.loads(datos)
        except Exception:
            return
    if not isinstance(datos, dict):
        return

    # 1) Chat normal
    if "ChatMessageEvent" in evento or "ChatMessageSentEvent" in evento:
        sender = datos.get("sender") or {}
        user = str(sender.get("username") or "KickUser")
        texto = str(datos.get("content") or "").strip()
        if texto:
            registrar_mensaje_chat(user, texto, plataforma="kick")
        return

    ev_low = evento.lower()

    # 2) Suscripciones regaladas en Kick
    if "giftedsubscriptions" in ev_low:
        gifter = str(
            datos.get("gifter_username")
            or (datos.get("gifter") or {}).get("username")
            or "Anónimo"
        ).strip()
        destinos = datos.get("gifted_usernames") or []
        cant = len(destinos) if isinstance(destinos, list) and destinos else max(
            1, int(datos.get("quantity") or datos.get("gifted_count") or 1)
        )
        if cant == 1 and isinstance(destinos, list) and destinos:
            txt = f"regaló 1 suscripción en Kick a {destinos[0]}"
        else:
            txt = f"regaló {cant} suscripciones en Kick"
        registrar_mensaje_chat(
            gifter,
            txt,
            plataforma="kick",
            tipo="donacion",
            meta={
                "categoria": "suscripcion",
                "item": f"{cant}× Sub Kick",
                "cantidad": cant,
                "valor": f"{cant} sub" if cant == 1 else f"{cant} subs",
            },
        )
        return

    # 3) Suscripción individual en Kick
    if "subscriptionevent" in ev_low or "channelsubscription" in ev_low:
        user = str(
            datos.get("username")
            or (datos.get("subscriber") or {}).get("username")
            or (datos.get("user") or {}).get("username")
            or "KickUser"
        ).strip()
        try:
            meses = max(1, int(datos.get("months") or datos.get("duration") or 1))
        except Exception:
            meses = 1
        txt = (
            f"se suscribió en Kick ({meses} meses)"
            if meses > 1
            else "se suscribió en Kick"
        )
        registrar_mensaje_chat(
            user,
            txt,
            plataforma="kick",
            tipo="donacion",
            meta={
                "categoria": "suscripcion",
                "item": "Suscripción Kick",
                "cantidad": meses,
                "valor": f"{meses} mes" if meses == 1 else f"{meses} meses",
            },
        )
        return

    # 4) Kicks / Regalos / Recompensas en Kick
    if "kicksgifted" in ev_low or "kickgifted" in ev_low or "giftevent" in ev_low or "rewardredeemed" in ev_low:
        sender = datos.get("sender") or datos.get("user") or {}
        user = str(
            (sender.get("username") if isinstance(sender, dict) else "")
            or datos.get("username")
            or datos.get("gifter_username")
            or "KickUser"
        ).strip()
        gift = datos.get("gift") or {}
        nombre_item = str(
            (gift.get("name") if isinstance(gift, dict) else "")
            or datos.get("gift_name")
            or datos.get("reward_title")
            or "Kicks"
        ).strip()
        monto_raw = (
            (gift.get("amount") if isinstance(gift, dict) else None)
            or datos.get("amount")
            or datos.get("kicks")
            or datos.get("cost")
        )
        try:
            monto = int(monto_raw) if monto_raw is not None else 0
        except Exception:
            monto = 0
        nota = str(datos.get("message") or datos.get("user_input") or "").strip()
        valor = f"{monto} Kicks" if monto > 0 else ""
        if monto > 0 and nombre_item.lower() != "kicks":
            txt = f"donó {nombre_item} ({monto} Kicks)"
        elif monto > 0:
            txt = f"donó {monto} Kicks"
        else:
            txt = f"donó {nombre_item}"
        if nota:
            txt = f"{txt}: {nota}"
        registrar_mensaje_chat(
            user,
            txt,
            plataforma="kick",
            tipo="donacion",
            meta={
                "categoria": "kicks",
                "item": nombre_item,
                "cantidad": monto or 1,
                "valor": valor,
            },
        )
        return

    # 5) Seguidores en Kick (channel.<id> / FollowEvent)
    if "follow" in ev_low:
        follower = datos.get("follower") or datos.get("user") or {}
        user = str(
            (follower.get("username") if isinstance(follower, dict) else "")
            or datos.get("username")
            or datos.get("follower_username")
            or ""
        ).strip()
        if user:
            registrar_mensaje_chat(
                user,
                "te comenzó a seguir",
                plataforma="kick",
                tipo="seguidor",
                meta={"categoria": "follow", "item": "Seguidor"},
            )


def _escuchar_kick_ws(canal: str, detener: threading.Event) -> None:
    import uuid

    try:
        from websockets.sync.client import connect
    except Exception:
        _ESTADOS["kick"] = "falta websockets"
        _LOGGER.warning("Kick: falta la dependencia 'websockets'")
        return

    slug = canal.strip().lower().lstrip("@#")
    _ESTADOS["kick"] = "conectando"

    reintentos = 0
    # Nunca rendirse: si Kick cambia de servidor, el token expira o la red
    # falla, se vuelve a negociar la conexión con espera progresiva.
    while not detener.is_set():
        try:
            channel_id, chatroom_id = _obtener_ids_kick(slug)
            if not chatroom_id:
                _ESTADOS["kick"] = "sin_chatroom"
                _LOGGER.warning("Kick: no se pudo resolver chatroom para '%s'", slug)
                reintentos += 1
                detener.wait(min(60.0, 5.0 * (2 ** min(reintentos, 4))))
                continue

            # Cada conexión usa un client_id nuevo, como el navegador de Kick.
            client_id = str(uuid.uuid4())
            url = _kick_resolver_ws(channel_id, client_id) if channel_id else None
            token = _kick_token_invitado(client_id)
            if not url or not token:
                _ESTADOS["kick"] = "reconectando"
                reintentos += 1
                detener.wait(min(30.0, 2.0 * (2 ** min(reintentos, 4))))
                continue

            inicio = time.time()
            with connect(
                url,
                open_timeout=8.0,
                additional_headers={"Origin": _KICK_ORIGIN, "User-Agent": _KICK_UA},
            ) as ws:
                # 1) Handshake Centrifugo.
                ws.send(json.dumps({"connect": {"token": token}, "id": 1}))
                conectado = False
                while not detener.is_set() and time.time() - inicio < 12.0:
                    try:
                        raw = ws.recv(timeout=3.0)
                    except TimeoutError:
                        break
                    if raw == "{}":
                        ws.send("{}")
                        continue
                    try:
                        pkt = json.loads(raw)
                    except Exception:
                        continue
                    if pkt.get("connect") is not None:
                        conectado = True
                        break
                    if pkt.get("error"):
                        _LOGGER.debug("Kick: error de conexión: %s", pkt.get("error"))
                        break
                if not conectado:
                    raise RuntimeError("Kick no confirmó la conexión Centrifugo")

                # 2) Suscripción al feed de chat y al canal (seguidores/subs/regalos).
                ws.send(json.dumps({
                    "subscribe": {"channel": f"chatrooms.{chatroom_id}.v2", "flag": 1},
                    "id": 2,
                }))
                if channel_id:
                    ws.send(json.dumps({
                        "subscribe": {"channel": f"channel.{channel_id}", "flag": 1},
                        "id": 3,
                    }))
                _ESTADOS["kick"] = "conectado"
                ultimo_dato = time.monotonic()
                reintentos = 0

                # 3) Bucle de mensajes. El token vive ~45 min: reconectamos antes.
                while not detener.is_set():
                    if time.time() - inicio > 2400.0:
                        break
                    if time.monotonic() - ultimo_dato > 600.0:
                        raise RuntimeError("Kick dejó de responder")
                    try:
                        raw = ws.recv(timeout=1.0)
                    except TimeoutError:
                        continue
                    except Exception:
                        break
                    if not raw or not isinstance(raw, str):
                        continue
                    ultimo_dato = time.monotonic()
                    if raw == "{}":
                        ws.send("{}")
                        continue
                    try:
                        pkt = json.loads(raw)
                    except Exception:
                        continue
                    _procesar_push_kick(pkt)
        except Exception as exc:
            _LOGGER.debug("Desconexión Kick (%s): %s", slug, exc)
            _ESTADOS["kick"] = "reconectando"
            reintentos += 1
            detener.wait(min(30.0, 2.0 * (2 ** min(reintentos, 4))))
    _ESTADOS["kick"] = "desconectado"


# ------------------------------------------------------------------ TikTok Live
def _usuario_tiktok(event: Any) -> str:
    """Nombre visible del usuario de un evento de TikTokLive."""
    user_obj = getattr(event, "user", None)
    return str(
        getattr(user_obj, "nickname", "")
        or getattr(user_obj, "unique_id", "")
        or getattr(user_obj, "uniqueId", "")
        or "TikTok"
    ).strip() or "TikTok"


def _id_tiktok(event: Any) -> str:
    """Identificador estable para no repetir la misma entrada varias veces."""
    user_obj = getattr(event, "user", None)
    return str(
        getattr(user_obj, "unique_id", "")
        or getattr(user_obj, "uniqueId", "")
        or getattr(user_obj, "id", "")
        or ""
    ).strip()


def _escuchar_tiktok(usuario: str, detener: threading.Event) -> None:
    handle = usuario.strip().lstrip("@#")
    _ESTADOS["tiktok"] = "conectando"
    try:
        from TikTokLive import TikTokLiveClient  # type: ignore[import-not-found]
        from TikTokLive.events import CommentEvent  # type: ignore[import-not-found]

        try:
            from TikTokLive.events import JoinEvent  # type: ignore[import-not-found]
        except Exception:  # pragma: no cover - versiones antiguas sin JoinEvent
            JoinEvent = None  # type: ignore[assignment]
        try:
            from TikTokLive.events import EmoteChatEvent  # type: ignore[import-not-found]
        except Exception:  # pragma: no cover
            EmoteChatEvent = None  # type: ignore[assignment]
        try:
            from TikTokLive.events import FollowEvent  # type: ignore[import-not-found]
        except Exception:  # pragma: no cover
            FollowEvent = None  # type: ignore[assignment]
        try:
            from TikTokLive.events import GiftEvent  # type: ignore[import-not-found]
        except Exception:  # pragma: no cover
            GiftEvent = None  # type: ignore[assignment]
        try:
            from TikTokLive.events import SubNotifyEvent  # type: ignore[import-not-found]
        except Exception:  # pragma: no cover
            SubNotifyEvent = None  # type: ignore[assignment]
    except Exception:
        # Sin dependencia opcional TikTokLive: dejamos registrado el usuario en espera
        _ESTADOS["tiktok"] = "falta TikTokLive"
        _LOGGER.warning(
            "TikTok: instala la dependencia 'TikTokLive' para leer el chat en directo"
        )
        return

    try:
        from TikTokLive.client.errors import UserOfflineError  # type: ignore[import-not-found]
    except Exception:  # pragma: no cover - versiones antiguas
        class UserOfflineError(Exception):
            pass

    import asyncio

    async def _dormir_corto(segundos: float) -> None:
        """Espera en trozos pequeños para reaccionar al stop del hilo."""
        fin = time.time() + segundos
        while not detener.is_set() and time.time() < fin:
            await asyncio.sleep(0.5)

    async def _run() -> None:
        reintentos = 0
        # TikTok puede repetir JoinEvent/FollowEvent al reconectar. Se recuerda cada
        # usuario durante unos minutos para no llenar el overlay con duplicados.
        ultimos_join: dict[str, float] = {}
        ultimos_follow: dict[str, float] = {}
        # Nunca rendirse: TikTok corta el WebSocket al terminar el directo o al
        # cambiar de red. Cuando vuelva a haber live, se reconecta solo.
        while not detener.is_set():
            client = TikTokLiveClient(unique_id=f"@{handle}")

            @client.on(CommentEvent)
            async def on_comment(event: Any) -> None:
                try:
                    user = _usuario_tiktok(event)
                    txt = str(
                        getattr(event, "comment", "")
                        or getattr(event, "content", "")
                        or ""
                    ).strip()
                    if txt:
                        registrar_mensaje_chat(user, txt, plataforma="tiktok")
                except Exception as exc:
                    _LOGGER.debug("TikTok on_comment error: %s", exc)

            if EmoteChatEvent is not None:

                @client.on(EmoteChatEvent)
                async def on_emote(event: Any) -> None:
                    try:
                        user = _usuario_tiktok(event)
                        registrar_mensaje_chat(user, "[sticker]", plataforma="tiktok")
                    except Exception:
                        pass

            if FollowEvent is not None:

                @client.on(FollowEvent)
                async def on_follow(event: Any) -> None:
                    try:
                        nombre = _usuario_tiktok(event)
                        clave = _id_tiktok(event) or nombre
                        ahora = time.time()
                        if clave:
                            if ahora - ultimos_follow.get(clave, 0.0) < 300.0:
                                return
                            ultimos_follow[clave] = ahora
                        registrar_mensaje_chat(
                            nombre,
                            "te comenzó a seguir",
                            plataforma="tiktok",
                            tipo="seguidor",
                            meta={"categoria": "follow", "item": "Seguidor", "solo_chat": True},
                        )
                    except Exception as exc:
                        _LOGGER.debug("TikTok on_follow error: %s", exc)

            if GiftEvent is not None:

                @client.on(GiftEvent)
                async def on_gift(event: Any) -> None:
                    try:
                        # Para regalos en racha (ej. 10 rosas), esperar al final de la racha
                        # para registrar una sola línea clara con el total exacto.
                        if bool(getattr(event, "streaking", False)):
                            return
                        nombre = _usuario_tiktok(event)
                        gift_obj = getattr(event, "gift", None)
                        gift_id = getattr(event, "gift_id", "")
                        nombre_regalo = str(
                            getattr(gift_obj, "name", "")
                            or (f"Regalo #{gift_id}" if gift_id else "un regalo")
                        ).strip()
                        try:
                            cant = max(1, int(getattr(event, "repeat_count", 1) or 1))
                        except Exception:
                            cant = 1
                        try:
                            diamantes = max(0, int(getattr(gift_obj, "diamond_count", 0) or 0))
                        except Exception:
                            diamantes = 0
                        monedas = diamantes * cant
                        if cant > 1:
                            desc = f"te regaló {cant}× {nombre_regalo}"
                        else:
                            desc = f"te regaló {nombre_regalo}"
                        if monedas > 0:
                            desc = f"{desc} ({monedas} monedas)"
                        registrar_mensaje_chat(
                            nombre,
                            desc,
                            plataforma="tiktok",
                            tipo="donacion",
                            meta={
                                "categoria": "regalo",
                                "item": nombre_regalo,
                                "cantidad": cant,
                                "monedas": monedas,
                                "valor": f"{monedas} monedas" if monedas > 0 else "",
                                "solo_chat": True,
                            },
                        )
                    except Exception as exc:
                        _LOGGER.debug("TikTok on_gift error: %s", exc)

            if SubNotifyEvent is not None:

                @client.on(SubNotifyEvent)
                async def on_sub(event: Any) -> None:
                    try:
                        nombre = _usuario_tiktok(event)
                        try:
                            meses = max(1, int(getattr(event, "sub_month", 1) or 1))
                        except Exception:
                            meses = 1
                        txt = (
                            f"se suscribió en TikTok ({meses} meses)"
                            if meses > 1
                            else "se suscribió en TikTok"
                        )
                        registrar_mensaje_chat(
                            nombre,
                            txt,
                            plataforma="tiktok",
                            tipo="donacion",
                            meta={
                                "categoria": "suscripcion",
                                "item": "Suscripción TikTok",
                                "cantidad": meses,
                                "valor": f"{meses} mes" if meses == 1 else f"{meses} meses",
                                "solo_chat": True,
                            },
                        )
                    except Exception as exc:
                        _LOGGER.debug("TikTok on_sub error: %s", exc)

            if JoinEvent is not None:

                @client.on(JoinEvent)
                async def on_join(event: Any) -> None:
                    try:
                        nombre = _usuario_tiktok(event)
                        clave = _id_tiktok(event) or nombre
                        ahora = time.time()
                        if clave:
                            if ahora - ultimos_join.get(clave, 0.0) < 300.0:
                                return
                            ultimos_join[clave] = ahora
                            if len(ultimos_join) > 400:
                                for viejo in [
                                    k
                                    for k, v in ultimos_join.items()
                                    if ahora - v > 600.0
                                ]:
                                    ultimos_join.pop(viejo, None)
                        registrar_mensaje_chat(
                            nombre,
                            "se unió al directo",
                            plataforma="tiktok",
                            tipo="entrada",
                        )
                    except Exception:
                        pass

            try:
                # En TikTokLive >=6 'start()' devuelve la tarea del WebSocket; hay
                # que esperarla o el chat se cierra al terminar esta corrutina.
                tarea = await client.start()
            except UserOfflineError:
                # No está en vivo: reintentar por si inicia el directo después.
                _ESTADOS["tiktok"] = "offline"
                reintentos = 0
                await _dormir_corto(10.0)
                continue
            except Exception as exc:
                _LOGGER.debug("TikTok Live (%s) no disponible: %s", handle, exc)
                _ESTADOS["tiktok"] = "reconectando"
                reintentos += 1
                await _dormir_corto(min(30.0, 5.0 * (2 ** min(reintentos, 3))))
                continue

            _ESTADOS["tiktok"] = "en vivo"
            reintentos = 0
            try:
                while not detener.is_set() and not tarea.done():
                    await asyncio.sleep(0.5)
                if not tarea.done():
                    try:
                        await client.disconnect()
                    except Exception:
                        pass
                try:
                    await tarea
                except asyncio.CancelledError:
                    pass
                except Exception as exc:
                    _LOGGER.debug("TikTok Live (%s) terminó: %s", handle, exc)
            finally:
                if detener.is_set():
                    return
                _ESTADOS["tiktok"] = "reconectando"
                await _dormir_corto(3.0)

        if not detener.is_set():
            _ESTADOS["tiktok"] = "desconectado"

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(_run())
    except Exception:
        if not detener.is_set():
            _ESTADOS["tiktok"] = "offline"
    finally:
        try:
            loop.close()
        except Exception:
            pass


# ------------------------------------------------------------------ Control unificado
def _objetivo_plataforma(plat: str) -> Any:
    if plat == "twitch":
        return _escuchar_twitch_ws
    if plat == "kick":
        return _escuchar_kick_ws
    return _escuchar_tiktok


def _lanzar_hilo(plat: str, canal: str) -> None:
    """Arranca un hilo de escucha nuevo con su propio evento de parada.
    
    Si ya hay un hilo vivo para esta plataforma, lo detiene primero
    para evitar duplicados (p.ej. tras reconexi?n del supervisor).
    """
    # Detener hilo anterior ANTES de crear el nuevo evento
    hilo_prev = _HILOS.get(plat)
    ev_prev = _EVENTOS.get(plat)
    if hilo_prev is not None and hilo_prev.is_alive() and ev_prev is not None:
        ev_prev.set()  # Se?alar al hilo viejo que pare
        try:
            hilo_prev.join(timeout=2.0)
        except Exception:
            pass
    
    ev = threading.Event()
    _EVENTOS[plat] = ev
    hilo = threading.Thread(
        target=_objetivo_plataforma(plat),
        args=(canal, ev),
        daemon=True,
        name=f"atenea-chat-{plat}-{canal}",
    )
    _HILOS[plat] = hilo
    _INICIO_HILO[plat] = time.monotonic()
    hilo.start()


def _iniciar_supervisor() -> None:
    global _SUPERVISOR, _SUPERVISION_ACTIVA, _VIGILANTE_ESTADOS
    _SUPERVISION_ACTIVA = True
    with _LOCK_SUPERVISOR:
        if _SUPERVISOR is None or not _SUPERVISOR.is_alive():
            _SUPERVISOR = threading.Thread(
                target=_supervisar_conexiones,
                daemon=True,
                name="atenea-chat-supervisor",
            )
            _SUPERVISOR.start()
        if _VIGILANTE_ESTADOS is None or not _VIGILANTE_ESTADOS.is_alive():
            _VIGILANTE_ESTADOS = threading.Thread(
                target=_vigilar_estados,
                daemon=True,
                name="atenea-chat-estados",
            )
            _VIGILANTE_ESTADOS.start()


def _estado_vivo(plat: str, canal: str) -> bool | None:
    """Consulta el estado del directo sin bloquear los hilos de escucha."""
    if plat == "twitch":
        return _twitch_esta_en_vivo(canal)
    if plat == "kick":
        return _kick_esta_en_vivo(canal)
    return None


def _actualizar_estado_vivo(plat: str, canal: str) -> None:
    estado = _estado_por_vivo(_estado_vivo(plat, canal))
    if estado == "conectado":
        # No se pudo verificar (servicio caído o sin internet): no se pisa el
        # estado útil que ya publicó el propio hilo de escucha.
        hilo = _HILOS.get(plat)
        if hilo is not None and hilo.is_alive():
            return
    _ESTADOS[plat] = estado


def _vigilar_estados() -> None:
    """Refresca 'en vivo/offline' de Twitch y Kick fuera del bucle de mensajes."""
    while True:
        time.sleep(15.0)
        if not _SUPERVISION_ACTIVA:
            continue
        ahora = time.monotonic()
        for plat in ("twitch", "kick"):
            canal = str(_CANALES.get(plat) or "").strip()
            if not canal:
                continue
            if ahora - _ULTIMO_ESTADO_VIVO.get(plat, 0.0) < _INTERVALO_ESTADO:
                continue
            _ULTIMO_ESTADO_VIVO[plat] = ahora
            try:
                _actualizar_estado_vivo(plat, canal)
            except Exception:
                pass


def _supervisar_conexiones() -> None:
    """Vigila que Twitch, Kick y TikTok sigan escuchando y los relanza si mueren.

    Los propios hilos reintentan para siempre; este supervisor cubre el caso
    extremo de un hilo que terminó por un error no controlado (dependencia,
    excepción inesperada) y vuelve a levantarlo con espera progresiva.
    """
    while True:
        time.sleep(10.0)
        _revisar_conexiones()


def _revisar_conexiones() -> None:
    if not _SUPERVISION_ACTIVA:
        return
    for plat in _PLATAFORMAS:
        canal = str(_CANALES.get(plat) or "").strip()
        if not canal:
            continue
        hilo = _HILOS.get(plat)
        if hilo is not None and hilo.is_alive():
            if time.monotonic() - _INICIO_HILO.get(plat, 0.0) > 90.0:
                _FALLOS_SUPERVISOR[plat] = 0
            continue
        ahora = time.monotonic()
        if ahora < _PROXIMO_REINICIO.get(plat, 0.0):
            continue
        fallos = _FALLOS_SUPERVISOR.get(plat, 0) + 1
        _FALLOS_SUPERVISOR[plat] = fallos
        espera = min(300.0, 10.0 * (2 ** min(fallos - 1, 4)))
        _PROXIMO_REINICIO[plat] = ahora + espera
        _LOGGER.warning(
            "Chat %s dejó de escuchar; reiniciando conexión (intento %s)",
            plat,
            fallos,
        )
        _ESTADOS[plat] = "reconectando"
        _lanzar_hilo(plat, canal)


def _conectar_plataforma(plat: str, usuario: str) -> bool:
    global _CANAL_ACTUAL
    limpio = str(usuario or "").strip().lstrip("#@")
    anterior = str(_CANALES.get(plat) or "").strip()
    cambio = anterior != limpio
    if cambio:
        _EVENTOS[plat].set()
        hilo_prev = _HILOS.get(plat)
        if hilo_prev and hilo_prev.is_alive():
            hilo_prev.join(timeout=2.0)

    _CANALES[plat] = limpio
    if plat == "twitch":
        _CANAL_ACTUAL = limpio
    _guardar_canales()

    if not limpio:
        _EVENTOS[plat].set()
        _HILOS[plat] = None
        _ESTADOS[plat] = "desconectado"
        return False

    hilo_actual = _HILOS.get(plat)
    if hilo_actual is not None and hilo_actual.is_alive():
        # Ya está escuchando: no abrir una segunda conexión al mismo chat.
        _iniciar_supervisor()
        return True

    _FALLOS_SUPERVISOR[plat] = 0
    _PROXIMO_REINICIO[plat] = 0.0
    _lanzar_hilo(plat, limpio)
    _iniciar_supervisor()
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


def conectar_guardados() -> dict[str, Any]:
    """Reconecta todas las plataformas guardadas en config/stream_chat.json."""
    _cargar_canales_guardados()
    return conectar_multiplataforma(
        twitch=_CANALES.get("twitch", ""),
        kick=_CANALES.get("kick", ""),
        tiktok=_CANALES.get("tiktok", ""),
    )


def desconectar_multiplataforma() -> dict[str, Any]:
    """Detiene los hilos activos de Twitch, Kick y TikTok sin borrar los usuarios guardados."""
    global _SUPERVISION_ACTIVA
    _SUPERVISION_ACTIVA = False
    for plat in _PLATAFORMAS:
        _EVENTOS[plat].set()
        hilo = _HILOS.get(plat)
        if hilo and hilo.is_alive():
            hilo.join(timeout=0.5)
        _HILOS[plat] = None
        _ESTADOS[plat] = "desconectado"
    return estado_chat_multiplataforma()


def chat_activo() -> bool:
    """Devuelve True si hay algún hilo de escucha activo o alguna plataforma en vivo."""
    with _LOCK:
        if any(st == "en vivo" for st in _ESTADOS.values()):
            return True
        return any(h is not None and h.is_alive() for h in _HILOS.values())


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
