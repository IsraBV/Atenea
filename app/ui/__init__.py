"""Paquete de interfaz nativa moderna de Atenea (PySide6, Obsidian Cyber-Arcane)."""
from __future__ import annotations

from app.ui.api_client import BASE_API, RAIZ, ApiLocal, _hora_relativa, _lista
from app.ui.config_panel import CEREBRO_CAMPOS, PERFILES_CEREBRO, PanelConfiguracion
from app.ui.main_window import VentanaAtenea
from app.ui.views_panel import (
    ESCENAS_FALLBACK,
    RECORDATORIOS,
    RUTA_NOTAS,
    RUTINAS,
    PanelVistas,
)

__all__ = [
    "BASE_API",
    "CEREBRO_CAMPOS",
    "ESCENAS_FALLBACK",
    "PERFILES_CEREBRO",
    "RAIZ",
    "RECORDATORIOS",
    "RUTA_NOTAS",
    "RUTINAS",
    "ApiLocal",
    "PanelConfiguracion",
    "PanelVistas",
    "VentanaAtenea",
    "_hora_relativa",
    "_lista",
]
