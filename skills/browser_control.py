"""Control web local mediante sesiones aisladas de Edge y Brave."""
from __future__ import annotations

from typing import Any

from core.browser_session import obtener_gestor_navegador


def navegar_navegador(parametros: Any, permisos: Any = None) -> str:
    """Abre una URL HTTP(S) en el perfil propio de Atenea del navegador elegido."""
    _ = permisos
    gestor = obtener_gestor_navegador()
    return gestor.navegar(
        str(getattr(parametros, "navegador", "edge")),
        str(getattr(parametros, "url", "")),
    )


def leer_pagina_navegador(parametros: Any, permisos: Any = None) -> str:
    """Devuelve título y texto visible de la última pestaña abierta por Atenea."""
    _ = permisos
    navegador = str(getattr(parametros, "navegador", "edge"))
    pagina = obtener_gestor_navegador().leer(navegador)
    titulo = pagina.get("titulo", "").strip() or "Sin título"
    texto = pagina.get("texto", "").strip() or "(La página no contiene texto visible.)"
    return f"Página en {navegador.title()}: {titulo}\n\n{texto}"


def interactuar_pagina_navegador(parametros: Any, permisos: Any = None) -> str:
    """Hace clic por nombre accesible o rellena un campo de texto identificado."""
    _ = permisos
    texto = getattr(parametros, "texto", None)
    return obtener_gestor_navegador().interactuar(
        str(getattr(parametros, "navegador", "edge")),
        str(getattr(parametros, "accion", "")),
        str(getattr(parametros, "objetivo", "")),
        texto,
    )
