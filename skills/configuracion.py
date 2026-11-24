"""Skill N0 que solo propone cambios de configuracion (nunca los aplica)."""
from __future__ import annotations

from typing import Any

from core.config_panel import registrar_propuesta


def proponer_app(parametros: Any, _permisos: Any) -> str:
    """Deja la sugerencia exacta en el panel; no escribe ningun archivo."""
    return registrar_propuesta(str(getattr(parametros, "app", "")))
