"""Bus de progreso por petición: etapas visibles en el chat ("pensando", "buscando"...).

Una petición abre un canal (``iniciar``). Quien trabaje en ella (orquestador,
skills, servidor) llama a ``emitir``/``etapa`` sin pasar el id: se resuelve con
un ContextVar. El panel lee los eventos con ``leer`` (polling corto).
No guarda texto del usuario: solo etiquetas de etapa cortas.
"""
from __future__ import annotations

import re
import threading
import time
from contextvars import ContextVar
from typing import Any

_ACTUAL: ContextVar[str | None] = ContextVar("atenea_progreso_id", default=None)
_LOCK = threading.Lock()
_CANALES: dict[str, dict[str, Any]] = {}
_MAX_CANALES = 40
_TTL_SEGUNDOS = 300
_CREDENCIAL = re.compile(
    r"""(?i)(\b(?:api[_-]?key|access[_-]?token|auth(?:orization)?|"""
    r"""client[_-]?secret|password|passwd|secret|token)\b\s*[:=]\s*)"""
    r"""(?:"[^"]*"|'[^']*'|[^\s,;]+)"""
)
_OPCION_CREDENCIAL = re.compile(
    r"""(?i)(--?(?:api[_-]?key|access[_-]?token|password|passwd|secret|token)\s+)"""
    r"""(?:"[^"]*"|'[^']*'|[^\s,;]+)"""
)
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")


def _limpiar() -> None:
    ahora = time.time()
    viejos = [k for k, v in _CANALES.items() if ahora - v["t0"] > _TTL_SEGUNDOS]
    for k in viejos:
        _CANALES.pop(k, None)
    while len(_CANALES) > _MAX_CANALES:
        _CANALES.pop(next(iter(_CANALES)), None)


def iniciar(pid: str | None) -> str | None:
    """Abre el canal y lo deja como actual para este contexto."""
    pid = (pid or "").strip()[:64]
    if not pid:
        return None
    with _LOCK:
        _limpiar()
        ya_cancelado = bool(_CANALES.get(pid, {}).get("cancelado"))
        _CANALES[pid] = {"t0": time.time(), "eventos": [], "fin": False, "cancelado": ya_cancelado}
    _ACTUAL.set(pid)
    return pid


def actual() -> str | None:
    return _ACTUAL.get()


def usar(pid: str | None) -> None:
    """Fija el canal actual (para hilos secundarios)."""
    _ACTUAL.set(pid)


def emitir(tipo: str, texto: str = "", *, estado: str = "", detalle: str = "", pid: str | None = None, **extra: Any) -> int:
    """Agrega un evento. ``tipo``: etapa | ack | audio | fin. Devuelve el índice."""
    pid = pid or _ACTUAL.get()
    if not pid:
        return -1
    with _LOCK:
        canal = _CANALES.get(pid)
        if canal is None or (canal["fin"] and tipo != "audio"):
            return -1
        evento = {
            "tipo": tipo,
            "texto": texto,
            "estado": estado,
            "detalle": detalle,
            "ms": int((time.time() - canal["t0"]) * 1000),
            **extra,
        }
        canal["eventos"].append(evento)
        return len(canal["eventos"]) - 1


class Etapa:
    """Contexto: emite 'en curso' al entrar y 'listo/error' al salir."""

    def __init__(self, texto: str, detalle: str = "") -> None:
        self.texto = texto
        self.detalle = detalle
        self.pid = _ACTUAL.get()

    def __enter__(self) -> "Etapa":
        emitir("etapa", self.texto, estado="en_curso", detalle=self.detalle, pid=self.pid)
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        emitir(
            "etapa",
            self.texto,
            estado="error" if exc_type else "listo",
            detalle=self.detalle if not exc_type else str(exc)[:160],
            pid=self.pid,
        )
        return False


def registrar_paso(pid: str | None, texto: str, estado: str = "listo", detalle: str = "") -> int:
    return emitir("etapa", texto, estado=estado, detalle=detalle, pid=pid)


def registrar_actividad(
    categoria: str,
    texto: str,
    *,
    recurso: str = "",
    detalle: str = "",
    estado: str = "listo",
    pid: str | None = None,
) -> int:
    """Publica una acción observada sin guardar contenido de archivos ni secretos."""
    return emitir(
        "actividad",
        redactar_detalle(texto)[:160],
        estado=estado,
        detalle=redactar_detalle(detalle),
        categoria=str(categoria or "")[:48],
        recurso=redactar_detalle(recurso)[:500],
        pid=pid,
    )


def redactar_detalle(texto: Any) -> str:
    """Redacta credenciales comunes antes de conservar texto en el historial."""
    detalle = str(texto or "")
    detalle = _BEARER.sub("Bearer [REDACTADO]", detalle)
    detalle = _CREDENCIAL.sub(r"\1[REDACTADO]", detalle)
    detalle = _OPCION_CREDENCIAL.sub(r"\1[REDACTADO]", detalle)
    return detalle[:4000]


def marcar_respondida(pid: str | None = None) -> None:
    pid = pid or _ACTUAL.get()
    with _LOCK:
        canal = _CANALES.get(pid or "")
        if canal is not None:
            canal["respondida"] = True


def respondida(pid: str | None = None) -> bool:
    pid = pid or _ACTUAL.get()
    with _LOCK:
        canal = _CANALES.get(pid or "")
        return True if canal is None else bool(canal.get("respondida"))


def finalizar(pid: str | None = None) -> None:
    pid = pid or _ACTUAL.get()
    if not pid:
        return
    with _LOCK:
        canal = _CANALES.get(pid)
        if canal is not None:
            canal["fin"] = True


def cancelar_todo() -> None:
    """Cancela todos los canales activos inmediatamente."""
    with _LOCK:
        for canal in _CANALES.values():
            canal["fin"] = True
            canal["cancelado"] = True


def cancelar(pid: str | None = None) -> None:
    pid = pid or _ACTUAL.get()
    if not pid:
        return
    with _LOCK:
        canal = _CANALES.get(pid)
        if canal is not None:
            canal["fin"] = True
            canal["cancelado"] = True


def hay_activos() -> bool:
    """Indica si hay peticiones en curso (no finalizadas ni canceladas)."""
    ahora = time.time()
    with _LOCK:
        _limpiar()
        return any(not canal.get("fin") for canal in _CANALES.values())


def cancelado(pid: str | None = None) -> bool:
    pid = pid or _ACTUAL.get()
    with _LOCK:
        canal = _CANALES.get(pid or "")
        return bool(canal.get("cancelado")) if canal is not None else False


def terminada(pid: str | None = None) -> bool:
    pid = pid or _ACTUAL.get()
    with _LOCK:
        canal = _CANALES.get(pid or "")
        return True if canal is None else bool(canal["fin"])


def marcar_tts_stream(pid: str | None = None, valor: bool = True) -> None:
    """Marca que la voz de esta petición se está sintetizando desde el stream de Qwen."""
    pid = pid or _ACTUAL.get()
    if not pid:
        return
    with _LOCK:
        canal = _CANALES.get(pid)
        if canal is not None:
            canal["tts_stream"] = bool(valor)


def tts_stream(pid: str | None = None) -> bool:
    """Indica si el worker de voz en streaming tomó esta petición."""
    pid = pid or _ACTUAL.get()
    if not pid:
        return False
    with _LOCK:
        canal = _CANALES.get(pid)
        return bool(canal.get("tts_stream")) if canal is not None else False


def obtener_pasos(pid: str | None = None) -> list[dict[str, Any]]:
    """Devuelve la lista consolidada de etapas para guardar en el historial del chat."""
    pid = pid or _ACTUAL.get()
    if not pid:
        return []
    with _LOCK:
        canal = _CANALES.get(pid)
        if canal is None:
            return []
        pasos: list[dict[str, Any]] = []
        pasos_map: dict[str, dict[str, Any]] = {}
        for ev in canal["eventos"]:
            if ev.get("tipo") == "actividad":
                pasos.append({
                    "tipo": "actividad",
                    "categoria": str(ev.get("categoria") or ""),
                    "texto": str(ev.get("texto") or ""),
                    "estado": str(ev.get("estado") or "listo"),
                    "detalle": str(ev.get("detalle") or ""),
                    "recurso": str(ev.get("recurso") or ""),
                    "ms": ev.get("ms", 0),
                })
            elif ev.get("tipo") == "etapa":
                k = str(ev.get("texto", "")).strip()
                if not k:
                    continue
                if k not in pasos_map:
                    paso = {
                        "tipo": "etapa",
                        "texto": k,
                        "estado": ev.get("estado", "en_curso"),
                        "detalle": ev.get("detalle", ""),
                        "t0_ms": ev.get("ms", 0),
                        "ms": ev.get("ms", 0),
                    }
                    pasos_map[k] = paso
                    pasos.append(paso)
                else:
                    pasos_map[k]["estado"] = ev.get("estado", "listo")
                    if ev.get("detalle"):
                        pasos_map[k]["detalle"] = ev.get("detalle")
                    dur = max(10, ev.get("ms", 0) - pasos_map[k].pop("t0_ms", 0))
                    pasos_map[k]["ms"] = dur
        # Limpiar residuos de t0_ms y consolidar estados finales
        for p in pasos_map.values():
            p.pop("t0_ms", None)
            if p.get("estado") != "error":
                p["estado"] = "listo"
        return [paso.copy() for paso in pasos]


def leer(pid: str, desde: int = 0) -> dict[str, Any]:
    with _LOCK:
        canal = _CANALES.get(pid)
        if canal is None:
            return {"eventos": [], "siguiente": desde, "fin": True}
        eventos = canal["eventos"][max(0, desde):]
        return {
            "eventos": eventos,
            "siguiente": max(0, desde) + len(eventos),
            "fin": bool(canal["fin"]),
        }
