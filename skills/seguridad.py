"""Cambio del modo de confirmación desde el lenguaje natural (N3).

Esta skill no desactiva permisos: solo alterna entre pedir confirmación por
cada comando y el modo desarrollador con caducidad. Cualquier otra acción
sigue pasando por el orquestador, la cuota y la auditoría.
"""
from __future__ import annotations

from typing import Any

from core import modo_confirmacion


def configurar_confirmacion(parametros: Any, permisos: Any) -> str:
    del permisos  # la validación del modo ya la hizo el orquestador
    modo = str(getattr(parametros, "modo", "")).strip().lower()
    minutos = int(getattr(parametros, "duracion_minutos", 30) or 30)
    estado = modo_confirmacion.activar(modo, minutos)
    if estado["activo"]:
        return (
            "Modo desarrollador activo: sin confirmaciones por "
            f"{estado['segundos_restantes'] / 60:.1f} minutos. Permisos, cuotas, "
            "rutas protegidas y auditoría siguen activos. Di 'modo por comando' para volver."
        )
    return "Modo por comando activo: cada acción N1/N2/N3 vuelve a pedir confirmación."
