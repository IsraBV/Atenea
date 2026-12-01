"""Acceso controlado al conocimiento técnico persistente de Atenea."""
from __future__ import annotations

from typing import Any

from memory import programming_knowledge
from core.browser_automation import buscar_web_ddgs
from core.permissions import PermissionDenied


def _get(params: Any, key: str, default: Any = None) -> Any:
    if isinstance(params, dict):
        return params.get(key, default)
    return getattr(params, key, default)


def guardar_aprendizaje_programacion(
    parametros: Any = None, permisos: Any = None
) -> dict[str, Any]:
    proyecto = str(_get(parametros, "proyecto", "") or "")
    return programming_knowledge.guardar(
        str(_get(parametros, "tema", "") or ""),
        str(_get(parametros, "conocimiento", "") or ""),
        list(_get(parametros, "fuentes", []) or []),
        proyecto=proyecto,
        root=permisos,
    )


def consultar_aprendizaje_programacion(
    parametros: Any = None, permisos: Any = None
) -> dict[str, Any]:
    return programming_knowledge.consultar(
        str(_get(parametros, "consulta", "") or ""),
        incluir_borradores=bool(_get(parametros, "incluir_borradores", False)),
    )


def verificar_aprendizaje_programacion(
    parametros: Any = None, permisos: Any = None
) -> dict[str, Any]:
    return programming_knowledge.verificar(
        str(_get(parametros, "aprendizaje_id", "") or ""),
        str(_get(parametros, "run_id", "") or ""),
    )


def investigar_programacion(parametros: Any = None, permisos: Any = None) -> dict[str, Any]:
    if permisos is None or not bool(getattr(permisos.config, "internet_habilitado", False)):
        raise PermissionDenied("la investigación web requiere internet habilitado")
    consulta = str(_get(parametros, "consulta", "") or "").strip()
    if not consulta:
        raise ValueError("especifica el concepto o tecnología que se investigará")
    limite = int(_get(parametros, "max_resultados", 5) or 5)
    hallazgos = buscar_web_ddgs(consulta, max_results=max(2, min(limite, 8)))
    fuentes: list[dict[str, str]] = []
    vistas: set[str] = set()
    for hallazgo in hallazgos:
        url = str(hallazgo.get("url") or "").strip()
        if not url.startswith("https://") or url in vistas:
            continue
        vistas.add(url)
        fuentes.append({
            "titulo": str(hallazgo.get("titulo") or "")[:300],
            "url": url[:2000],
            "descripcion": str(hallazgo.get("descripcion") or "")[:1000],
        })
    if len(fuentes) < 2:
        return {
            "status": "error",
            "consulta": consulta,
            "fuentes": fuentes,
            "mensaje": (
                "No encontré dos fuentes HTTPS para contrastar. No guardé aprendizaje "
                "ni afirmé que investigué suficientemente."
            ),
        }
    return {
        "status": "ok",
        "consulta": consulta,
        "fuentes": fuentes,
        "mensaje": (
            "Resultados de búsqueda, no contenido verificado. Lee las páginas y contrasta "
            "la documentación antes de aplicar o guardar conocimiento."
        ),
    }
