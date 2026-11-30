"""Registro 100 % local de cierre limpio vs. inesperado de Atenea.

La GUI escribe ``running`` al arrancar y ``clean`` en cuanto el usuario pulsa
Salir. Si la próxima sesión encuentra ``running`` con el PID ya muerto, deja un
aviso pendiente con los últimos errores de los logs locales. Ese aviso se
consume una sola vez desde el primer turno de ``/chat``; nunca se habla por TTS
ni se envía a Discord.

Dos archivos separados a propósito: ``cierre_estado.json`` describe el ciclo de
vida y ``cierre_aviso.json`` es el mensaje pendiente. Así ``marcar_inicio()`` no
puede borrar un aviso que el API ya detectó antes de que la GUI terminara de
arrancar.
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.config_panel import RUTA_DATOS_LOCAL

_BASE = Path(
    os.environ.get("ATENEA_CIERRE_ESTADO_DIR", str(RUTA_DATOS_LOCAL))
).expanduser()
RUTA_ESTADO = _BASE / "cierre_estado.json"
RUTA_AVISO = _BASE / "cierre_aviso.json"

_BLOQUEO = threading.RLock()
_MAX_FALLOS = 6
_MARCADORES = ("traceback", "error", "exception", "fatal", "fallo", "crash")


def _ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _leer(ruta: Path) -> dict[str, Any] | None:
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        return datos if isinstance(datos, dict) else None
    except Exception:  # noqa: BLE001 - archivo ausente o corrupto = sin estado
        return None


def _escribir(ruta: Path, datos: dict[str, Any]) -> bool:
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        temporal = ruta.with_name(ruta.name + ".tmp")
        temporal.write_text(
            json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(temporal, ruta)
        return True
    except Exception:  # noqa: BLE001 - el registro nunca tumba Atenea
        return False


def _limpio(texto: Any) -> str:
    limpio = str(texto or "").strip()
    if not limpio:
        return ""
    try:
        from memory.bitacora import redactar

        limpio = redactar(limpio)
    except Exception:  # noqa: BLE001 - redacción best-effort
        pass
    return limpio[:240]


def _vivo(pid: Any) -> bool:
    """Sin psutil no afirmamos que murió: mejor no avisar que avisar de más."""
    try:
        import psutil

        return bool(psutil.pid_exists(int(pid)))
    except Exception:  # noqa: BLE001
        return True


def marcar_inicio(pid_gui: int | None = None, pid_api: int | None = None) -> None:
    """Marca la sesión como corriendo. No toca un aviso pendiente."""
    with _BLOQUEO:
        _escribir(
            RUTA_ESTADO,
            {
                "version": 1,
                "fase": "running",
                "pid_gui": int(pid_gui or os.getpid()),
                "pid_api": int(pid_api) if pid_api else 0,
                "iniciado": _ahora(),
                "actualizado": _ahora(),
                "motivo": "",
                "fallos": [],
            },
        )


def marcar_limpio(motivo: str = "salir") -> None:
    """Marca cierre controlado. Solo aplica si la sesión estaba ``running``."""
    with _BLOQUEO:
        estado = _leer(RUTA_ESTADO)
        if not estado or estado.get("fase") != "running":
            return
        estado["fase"] = "clean"
        estado["motivo"] = str(motivo)[:80]
        estado["actualizado"] = _ahora()
        _escribir(RUTA_ESTADO, estado)


def registrar_fallo(texto: Any) -> None:
    """Añade un fallo breve y redactado al estado de la sesión actual."""
    limpio = _limpio(texto)
    if not limpio:
        return
    with _BLOQUEO:
        estado = _leer(RUTA_ESTADO) or {"version": 1, "fase": "running", "fallos": []}
        fallos = list(estado.get("fallos") or [])
        fallos.append(limpio)
        estado["fallos"] = fallos[-_MAX_FALLOS:]
        estado["actualizado"] = _ahora()
        _escribir(RUTA_ESTADO, estado)


def _fallos_de_logs() -> list[str]:
    """Últimas líneas con error de los logs locales, redactadas y sin rutas."""
    encontrados: list[str] = []
    for nombre in ("atenea-debug.log", "servidor.err.log"):
        try:
            lineas = (_BASE / nombre).read_text(
                encoding="utf-8", errors="replace"
            ).splitlines()[-150:]
        except Exception:  # noqa: BLE001 - log opcional
            continue
        for linea in reversed(lineas):
            if any(m in linea.lower() for m in _MARCADORES):
                texto = _limpio(linea)
                if texto and texto not in encontrados:
                    encontrados.append(texto)
                if len(encontrados) >= 4:
                    break
        if len(encontrados) >= 4:
            break
    return encontrados


def detectar_al_arranque() -> dict[str, Any] | None:
    """Convierte un cierre inesperado en aviso pendiente. Idempotente."""
    with _BLOQUEO:
        estado = _leer(RUTA_ESTADO)
        if not estado:
            return None
        fase = estado.get("fase")
        if fase == "clean":
            try:  # cierre limpio: no queda nada que contar
                RUTA_ESTADO.unlink()
            except Exception:  # noqa: BLE001
                pass
            return None
        if fase != "running":
            return None
        pid = estado.get("pid_gui")
        if pid and _vivo(pid):
            # Otra instancia sigue viva: no es un cierre, no tocamos nada.
            return None
        fallos = list(estado.get("fallos") or [])
        for fallo in _fallos_de_logs():
            if fallo not in fallos:
                fallos.append(fallo)
        aviso = {
            "hubo_cierre_inesperado": True,
            "momento": str(estado.get("actualizado") or estado.get("iniciado") or ""),
            "motivo": "cierre inesperado",
            "fallos": fallos[-_MAX_FALLOS:],
        }
        _escribir(RUTA_AVISO, aviso)
        _escribir(RUTA_ESTADO, {**estado, "fase": "unexpected", "actualizado": _ahora()})
        return aviso


def leer_aviso() -> dict[str, Any] | None:
    """Devuelve el aviso pendiente sin consumirlo."""
    with _BLOQUEO:
        aviso = _leer(RUTA_AVISO)
        if isinstance(aviso, dict) and aviso.get("hubo_cierre_inesperado"):
            return aviso
        return None


def consumir_aviso() -> dict[str, Any] | None:
    """Devuelve el aviso y lo borra para que no se repita en otro chat."""
    with _BLOQUEO:
        aviso = leer_aviso()
        if aviso is not None:
            try:
                RUTA_AVISO.unlink()
            except Exception:  # noqa: BLE001
                pass
        return aviso
