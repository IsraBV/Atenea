"""Skills de tareas programadas y recordatorios persistentes."""
from __future__ import annotations

from typing import Any

from core.scheduler import obtener_planificador


def programar_tarea(parametros: Any, permisos: Any = None) -> dict[str, Any]:
    plan = obtener_planificador()
    try:
        tarea = plan.programar(
            titulo=str(getattr(parametros, "titulo", "") or ""),
            instruccion=str(getattr(parametros, "instruccion", "") or ""),
            en_minutos=getattr(parametros, "en_minutos", None),
            cada_minutos=getattr(parametros, "cada_minutos", None),
            hora_diaria=str(getattr(parametros, "hora_diaria", "") or ""),
        )
    except ValueError as exc:
        return {"status": "error", "error": str(exc), "mensaje": str(exc)}
    return {
        "status": "ok",
        "tarea": tarea,
        "mensaje": (
            f"Tarea programada `{tarea['id']}` ({tarea['tipo']}): {tarea['titulo']} "
            f"— próxima ejecución: {tarea['proxima_ejecucion']}."
        ),
    }


def listar_tareas_programadas(parametros: Any = None, permisos: Any = None) -> dict[str, Any]:
    plan = obtener_planificador()
    tareas = plan.listar(solo_activas=True)
    if not tareas:
        return {"status": "ok", "tareas": [], "mensaje": "No hay tareas ni recordatorios programados activos."}
    lineas = [
        f"- `{t['id']}` [{t['tipo']}] {t['titulo']} (próxima: {t['proxima_ejecucion']})"
        for t in tareas
    ]
    return {
        "status": "ok",
        "tareas": tareas,
        "mensaje": "Tareas programadas activas:\n" + "\n".join(lineas),
    }


def cancelar_tarea_programada(parametros: Any, permisos: Any = None) -> dict[str, Any]:
    plan = obtener_planificador()
    tid = str(getattr(parametros, "id_tarea", "") or "").strip()
    ok = plan.cancelar(tid)
    if not ok:
        return {"status": "error", "mensaje": f"No encontré ninguna tarea activa con id '{tid}'."}
    return {"status": "ok", "id_tarea": tid, "mensaje": f"Tarea programada `{tid}` cancelada."}
