"""Búsqueda y reproducción de videos de YouTube en Edge o Brave."""
from __future__ import annotations

from typing import Any

from core.browser_session import obtener_gestor_navegador


def control_youtube(parametros: Any, permisos: Any = None) -> str:
    """Busca videos o reproduce el primer resultado en el navegador de Atenea."""
    _ = permisos
    return obtener_gestor_navegador().controlar_youtube(
        str(getattr(parametros, "navegador", "edge")),
        str(getattr(parametros, "accion", "")),
        str(getattr(parametros, "consulta", "")),
    )
