"""Exploración de proyectos de programación del usuario (solo lectura).

No sustituye a la autorreparación: aquella solo puede tocar el código de
Atenea. Aquí Atenea investiga código ajeno dentro de las carpetas autorizadas
para entender dónde está lo que el usuario le pidió arreglar o explicar.
"""
from __future__ import annotations

from typing import Any

from core import descubrimiento, mapa_app, project_workspace
from core.permissions import PermissionDenied


def _get(params: Any, clave: str, default: Any = None) -> Any:
    if isinstance(params, dict):
        return params.get(clave, default)
    return getattr(params, clave, default)


def buscar_en_proyecto(parametros: Any = None, permisos: Any = None) -> dict[str, Any]:
    """Localiza literales/símbolos en un proyecto sin que nadie dé la ruta exacta."""
    consulta = str(_get(parametros, "consulta", "") or "").strip()
    carpeta = str(_get(parametros, "carpeta", "") or "").strip()
    max_resultados = int(_get(parametros, "max_resultados", 20) or 20)
    if permisos is None:
        return {"status": "error", "error": "Sin permisos para explorar proyectos."}
    from core import progreso

    try:
        # ``Permisos.validar_ruta`` canoniza y bloquea UNC/'..', pero permite
        # leer cualquier ruta absoluta. El explorador de proyectos es mas
        # estricto: solo trabaja dentro de allowed_folders.toml.
        raiz = project_workspace.resolver_proyecto(permisos, carpeta)
        with progreso.Etapa("Indexando archivos del proyecto", detalle=str(raiz)):
            indice = project_workspace.indexar_proyecto(raiz)
        candidatos = project_workspace.buscar_candidatos(raiz, consulta)
        with progreso.Etapa(
            "Buscando en el código del proyecto",
            detalle=f"{raiz.name}: {consulta[:120]}",
        ):
            datos = descubrimiento.buscar(
                consulta,
                raiz=raiz,
                max_resultados=max_resultados,
                rutas_candidatas=candidatos or None,
            )
    except (PermissionDenied, ValueError, OSError) as exc:
        return {"status": "error", "error": str(exc)}

    # Mapa derivado del AST del proyecto, calculado en memoria: no se escribe
    # nada en el proyecto del usuario durante una simple exploración.
    try:
        mapa_txt = mapa_app.resumen_mapa_app_texto(
            base=raiz, destino=raiz / ".atenea_mapa.json", max_items=8
        )
    except Exception:
        mapa_txt = ""

    rutas = datos.get("rutas_sugeridas") or []
    progreso.registrar_actividad(
        "busqueda_codigo",
        f"Buscó en proyecto: {consulta[:100]}",
        recurso=str(raiz),
        detalle=", ".join(str(ruta) for ruta in rutas[:30])
        + (f", y {len(rutas) - 30} archivo(s) más" if len(rutas) > 30 else ""),
    )
    return {
        "status": "ok",
        **datos,
        "mapa": mapa_txt,
        "indice": {
            "archivos": indice["archivos"],
            "indexados_o_actualizados": indice["indexados_o_actualizados"],
            "reutilizados": indice["reutilizados"],
            "duracion_ms": indice["duracion_ms"],
            "candidatos_preseleccionados": len(candidatos),
        },
        "siguiente_paso": (
            f"Usa leer_archivo con la ruta {rutas[0]!r} para confirmar el bloque exacto."
            if rutas
            else "No hubo coincidencias; prueba con otro literal o lista el proyecto."
        ),
    }
