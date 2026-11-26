"""Fachada compatible de la ventana nativa de Atenea (PySide6, sin WebView2)."""
from __future__ import annotations

from urllib.request import urlopen

from app.ui.api_client import BASE_API, RAIZ, ApiLocal, _hora_relativa, _lista
from app.ui.main_window import VentanaAtenea

__all__ = [
    "BASE_API",
    "RAIZ",
    "ApiLocal",
    "VentanaAtenea",
    "_hora_relativa",
    "_lista",
    "urlopen",
]
