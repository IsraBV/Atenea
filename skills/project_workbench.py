"""Herramientas de lectura, cambios transaccionales y pruebas para proyectos."""
from __future__ import annotations

from typing import Any

from core import project_workspace
from core.permissions import PermissionDenied, proyecto_autorizado_actual


def _get(params: Any, key: str, default: Any = None) -> Any:
    if isinstance(params, dict):
        return params.get(key, default)
    return getattr(params, key, default)


def analizar_proyecto(parametros: Any = None, permisos: Any = None) -> dict[str, Any]:
    try:
        root = project_workspace.resolver_proyecto(
            permisos, str(_get(parametros, "carpeta", "") or "")
        )
        return {"status": "ok", **project_workspace.indexar_proyecto(
            root, forzar=bool(_get(parametros, "forzar_reindexado", False))
        )}
    except (OSError, ValueError, PermissionDenied) as exc:
        return {"status": "error", "error": str(exc)}


def aplicar_cambios_proyecto(parametros: Any = None, permisos: Any = None) -> dict[str, Any]:
    try:
        root = project_workspace.resolver_proyecto(
            permisos, str(_get(parametros, "carpeta", "") or ""), escritura=True
        )
        cambios = _get(parametros, "cambios", []) or []
        normalizados: list[dict[str, Any]] = []
        for cambio in cambios:
            relativo = str(_get(cambio, "ruta_relativa", "") or "")
            contenido = _get(cambio, "contenido")
            ediciones_raw = _get(cambio, "ediciones")
            ediciones_norm: list[dict[str, str]] | None = None
            if isinstance(ediciones_raw, list) and ediciones_raw:
                ediciones_norm = [
                    {
                        "buscar": str(_get(ed, "buscar", "") or ""),
                        "reemplazar": str(_get(ed, "reemplazar", "") or ""),
                    }
                    for ed in ediciones_raw
                ]
            existe_esperado = _get(cambio, "existe_esperado")
            sha256_esperado = str(_get(cambio, "sha256_esperado", "") or "")
            if permisos is not None:
                permisos.validar_ruta(root / relativo, escritura=True)
            item_norm: dict[str, Any] = {
                "ruta_relativa": relativo,
                "existe_esperado": existe_esperado,
                "sha256_esperado": sha256_esperado,
            }
            if bool(_get(cambio, "permitir_reemplazo_completo", False)):
                item_norm["permitir_reemplazo_completo"] = True
            for clave_lista in (
                "firmas_protegidas",
                "prohibidos",
                "etiquetas_contrato",
                "claves_pubspec_permitidas",
            ):
                valores = _get(cambio, clave_lista)
                if isinstance(valores, list) and valores:
                    item_norm[clave_lista] = [str(v) for v in valores]
            max_lineas = _get(cambio, "max_lineas_cambiadas")
            if max_lineas is not None:
                item_norm["max_lineas_cambiadas"] = int(max_lineas)
            if ediciones_norm:
                item_norm["ediciones"] = ediciones_norm
            else:
                item_norm["contenido"] = str(contenido or "")
            normalizados.append(item_norm)
        return project_workspace.aplicar_cambios(root, normalizados)
    except (OSError, ValueError, PermissionDenied) as exc:
        return {"status": "error", "error": str(exc)}


def ejecutar_pruebas_proyecto(parametros: Any = None, permisos: Any = None) -> dict[str, Any]:
    if permisos is None or (
        not bool(getattr(permisos.config, "terminal_habilitada", False))
        and proyecto_autorizado_actual() is None
    ):
        return {
            "status": "error",
            "error": "la ejecución de pruebas requiere permisos de terminal habilitados",
        }
    try:
        root = project_workspace.resolver_proyecto(
            permisos, str(_get(parametros, "carpeta", "") or "")
        )
        return project_workspace.ejecutar_pruebas(
            root,
            str(_get(parametros, "runner", "") or ""),
            timeout=int(_get(parametros, "timeout", 600) or 600),
        )
    except (OSError, ValueError, PermissionDenied) as exc:
        return {"status": "error", "error": str(exc)}


def revertir_cambios_proyecto(parametros: Any = None, permisos: Any = None) -> dict[str, Any]:
    try:
        root = project_workspace.resolver_proyecto(
            permisos, str(_get(parametros, "carpeta", "") or ""), escritura=True
        )
        transaction_id = str(_get(parametros, "transaction_id", "") or "")
        return project_workspace.revertir_cambios(root, transaction_id)
    except (OSError, ValueError, PermissionDenied) as exc:
        return {"status": "error", "error": str(exc)}
