"""Skills de Autorreparación en Modo Seguro y Capacidades de la App Atenea."""
from __future__ import annotations

from typing import Any

from core import autoreparacion, capabilities


def _get(params: Any, key: str, default: Any = None) -> Any:
    if isinstance(params, dict):
        return params.get(key, default)
    return getattr(params, key, default)


def consultar_capacidades_app(parametros: Any = None, permisos: Any = None) -> dict[str, Any]:
    """Devuelve el inventario actual de visores UI, runtimes y hardware de Atenea."""
    caps = capabilities.obtener_capacidades_app()
    return {
        "status": "ok",
        "capacidades": {k: v.a_dict() for k, v in caps.items()},
        "resumen": capabilities.resumen_capacidades_texto(),
    }


def buscar_en_codigo_app(parametros: Any = None, permisos: Any = None) -> dict[str, Any]:
    """Descubre en qué archivos de la app vive un literal, sin conocer la ruta."""
    consulta = str(_get(parametros, "consulta", "") or "").strip()
    max_resultados = int(_get(parametros, "max_resultados", 20) or 20)
    try:
        datos = autoreparacion.buscar_en_codigo_app(consulta, max_resultados=max_resultados)
        return {"status": "ok", **datos}
    except autoreparacion.ErrorAutorreparacion as exc:
        return {"status": "error", "error": str(exc)}


def leer_codigo_app(parametros: Any = None, permisos: Any = None) -> dict[str, Any]:
    """Lee un fragmento de código fuente dentro de la app Atenea para diagnóstico."""
    ruta = str(_get(parametros, "ruta_relativa", "") or "").strip()
    inicio = int(_get(parametros, "inicio", 1) or 1)
    fin = int(_get(parametros, "fin", 200) or 200)
    buscar = str(_get(parametros, "buscar", "") or "").strip()
    try:
        datos = autoreparacion.leer_codigo_app(ruta, inicio=inicio, fin=fin, buscar=buscar)
        return {"status": "ok", **datos}
    except autoreparacion.ErrorAutorreparacion as exc:
        return {"status": "error", "error": str(exc)}


def proponer_autorreparacion(parametros: Any = None, permisos: Any = None) -> dict[str, Any]:
    """Genera y guarda un plan de autorreparación en Modo Seguro y su informe completo.

    No aplica cambios todavía: deja el plan en `pendiente_permiso` para que el
    usuario lea el informe y otorgue permiso explícito.
    """
    try:
        plan = autoreparacion.proponer_plan(
            titulo=str(_get(parametros, "titulo", "Autorreparación de Atenea")),
            que_fallo=str(_get(parametros, "que_fallo", "")),
            que_hara=str(_get(parametros, "que_hara", "")),
            cambios=list(_get(parametros, "cambios", []) or []),
            como_lo_hara=list(_get(parametros, "como_lo_hara", []) or []),
            pruebas_validar=list(_get(parametros, "pruebas_validar", []) or []),
            tipo=str(_get(parametros, "tipo", "reparacion")),
        )
        informe = autoreparacion.generar_informe_legible(plan)
        return {
            "status": "pendiente_permiso",
            "plan_id": plan.plan_id,
            "plan": plan.a_dict(),
            "informe": informe,
            "mensaje": informe,
        }
    except autoreparacion.ErrorAutorreparacion as exc:
        return {"status": "error", "error": str(exc)}


def ejecutar_autorreparacion(parametros: Any = None, permisos: Any = None) -> dict[str, Any]:
    """Aplica un plan de autorreparación aprobado en Modo Seguro con validación y rollback."""
    plan_id = str(_get(parametros, "plan_id", "") or "").strip()
    permiso = bool(_get(parametros, "permiso_explicito", False))
    try:
        return autoreparacion.ejecutar_plan(plan_id, permiso_explicito=permiso)
    except autoreparacion.ErrorAutorreparacion as exc:
        return {"status": "error", "ok": False, "error": str(exc)}
