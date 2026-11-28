"""Relevo de peticiones del visor 3D entre la API y la ventana nativa.

La API corre en su propio proceso (sin QApplication) y la interfaz en otro.
Escribir widgets desde la API congelaba Atenea, asi que la API solo deja una
peticion pequena en disco y la ventana la recoge en su hilo GUI.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import Any


def _ruta_datos() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    base = Path(local) if local else Path.home() / "AppData" / "Local"
    return base / "Atenea"


def ruta_solicitud() -> Path:
    """Archivo de relevo; se puede aislar con ATENEA_VISOR_SOLICITUD en tests."""
    return Path(
        os.environ.get("ATENEA_VISOR_SOLICITUD", str(_ruta_datos() / "visor_solicitud.json"))
    ).expanduser()


def solicitar(ruta: str | Path) -> str:
    """Deja una peticion nueva para que la ventana abra el visor."""
    dato = {
        "id": uuid.uuid4().hex,
        "ruta": str(Path(ruta).resolve()),
        "t": time.time(),
    }
    destino = ruta_solicitud()
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = destino.with_name(destino.name + ".tmp")
    temporal.write_text(json.dumps(dato, ensure_ascii=False), encoding="utf-8")
    os.replace(temporal, destino)
    return str(dato["id"])


def leer() -> dict[str, Any] | None:
    """Devuelve la peticion pendiente, o None si no hay ninguna."""
    try:
        dato = json.loads(ruta_solicitud().read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(dato, dict):
        return None
    if not dato.get("id") or not dato.get("ruta"):
        return None
    return dato


def consumir(id_solicitud: str) -> None:
    """Borra la peticion solo si sigue siendo la que se atendio."""
    try:
        actual = leer()
        if actual and str(actual.get("id")) == str(id_solicitud):
            ruta_solicitud().unlink(missing_ok=True)
    except Exception:
        pass


def ruta_apertura() -> Path:
    """Constancia de la ultima apertura real; la escribe la ventana nativa."""
    return Path(
        os.environ.get(
            "ATENEA_VISOR_APERTURA", str(_ruta_datos() / "visor_ultimo.json")
        )
    ).expanduser()


def registrar_apertura(ruta: str | Path, ok: bool = True) -> None:
    """La GUI deja constancia de que el visor mostro (o no) el modelo."""
    dato = {"ruta": str(Path(ruta).resolve()), "ok": bool(ok), "t": time.time()}
    destino = ruta_apertura()
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = destino.with_name(destino.name + ".tmp")
    temporal.write_text(json.dumps(dato, ensure_ascii=False), encoding="utf-8")
    os.replace(temporal, destino)


def ultima_apertura() -> dict[str, Any] | None:
    """Devuelve la constancia de apertura mas reciente, o None."""
    try:
        dato = json.loads(ruta_apertura().read_text(encoding="utf-8"))
    except Exception:
        return None
    return dato if isinstance(dato, dict) else None


__all__ = [
    "ruta_solicitud",
    "solicitar",
    "leer",
    "consumir",
    "ruta_apertura",
    "registrar_apertura",
    "ultima_apertura",
]
