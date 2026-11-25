"""Modo de confirmación conmutable desde el chat (R5, auditoría continua).

Dos modos:

- ``por_comando`` (defecto): cada acción N1/N2/N3 pide confirmación; N3 exige
  un ``sí`` literal y borrar/sobrescribir pide dos.
- ``desarrollador``: suspende las confirmaciones por un tiempo acotado para
  trabajo pesado. **No** relaja permisos, rutas protegidas, cuotas ni la parada
  de emergencia; todo sigue pasando por el orquestador y su auditoría.

El estado vive en memoria (no se persiste en ``settings.toml``) y caduca solo:
al reiniciar Atenea se vuelve al modo seguro.
"""
from __future__ import annotations

import threading
import time
from typing import Any

POR_COMANDO = "por_comando"
DESARROLLADOR = "desarrollador"
MODOS = frozenset({POR_COMANDO, DESARROLLADOR})
MINUTOS_POR_DEFECTO = 30
MINUTOS_MAXIMOS = 60

_bloqueo = threading.Lock()
_modo = POR_COMANDO
_vence_en = 0.0
_minutos = MINUTOS_POR_DEFECTO


def activar(modo: str, duracion_minutos: int = MINUTOS_POR_DEFECTO) -> dict[str, Any]:
    """Activa un modo. ``desarrollador`` caduca en ``duracion_minutos`` (1..60)."""
    normalizado = str(modo).strip().lower()
    if normalizado not in MODOS:
        raise ValueError(f"modo de confirmacion desconocido: {modo}")
    minutos = int(duracion_minutos)
    if normalizado == DESARROLLADOR and not 1 <= minutos <= MINUTOS_MAXIMOS:
        raise ValueError(
            f"la duracion del modo desarrollador debe estar entre 1 y {MINUTOS_MAXIMOS} minutos"
        )

    global _modo, _vence_en, _minutos
    with _bloqueo:
        _modo = normalizado
        _minutos = minutos if normalizado == DESARROLLADOR else MINUTOS_POR_DEFECTO
        _vence_en = (
            time.monotonic() + minutos * 60 if normalizado == DESARROLLADOR else 0.0
        )
    return estado()


def estado() -> dict[str, Any]:
    """Devuelve el modo vigente y el tiempo restante del modo desarrollador."""
    with _bloqueo:
        restante = max(0.0, _vence_en - time.monotonic())
        activo = _modo == DESARROLLADOR and restante > 0
        return {
            "modo": _modo,
            "activo": activo,
            "segundos_restantes": round(restante if activo else 0.0, 1),
            "minutos_configurados": _minutos if activo else 0,
        }


def esta_activo() -> bool:
    """True mientras el modo desarrollador no haya caducado."""
    return bool(estado()["activo"])


def restablecer() -> None:
    """Vuelve al modo seguro. Útil en pruebas y en el arranque."""
    global _modo, _vence_en, _minutos
    with _bloqueo:
        _modo = POR_COMANDO
        _vence_en = 0.0
        _minutos = MINUTOS_POR_DEFECTO
