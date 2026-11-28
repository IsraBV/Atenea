"""Control del Orbe emocional de Atenea (color y duracion), 100 % local.

La skill solo escribe un estado en memoria que el panel web lee con la
respuesta. No toca procesos, archivos ni la GPU. Siempre dice en voz alta
cuantos segundos durara el color, como pidió Israel.
"""
from __future__ import annotations

from typing import Any

from core import estado_orbe


def control_orbe(parametros: Any, _permisos: Any) -> str:
    """Fija color, posición, tamaño o visibilidad flotante del orbe."""
    if isinstance(parametros, dict):
        emocion = str(parametros.get("emocion") or "").strip().lower()
        segundos = int(parametros.get("duracion") or 0)
        posicion = str(parametros.get("posicion") or "").strip().lower()
        tamano = parametros.get("tamano", "")
        flotante = parametros.get("flotante", None)
        dx = parametros.get("dx", None)
        dy = parametros.get("dy", None)
        deriva = parametros.get("deriva", None)
        resp_dir = str(parametros.get("respuesta_directa") or "")
    else:
        emocion = str(getattr(parametros, "emocion", "") or "").strip().lower()
        segundos = int(getattr(parametros, "duracion", 0) or 0)
        posicion = str(getattr(parametros, "posicion", "") or "").strip().lower()
        tamano = getattr(parametros, "tamano", "")
        flotante = getattr(parametros, "flotante", None)
        dx = getattr(parametros, "dx", None)
        dy = getattr(parametros, "dy", None)
        deriva = getattr(parametros, "deriva", None)
        resp_dir = str(getattr(parametros, "respuesta_directa", "") or "")

    if deriva is not None:
        activar = bool(deriva)
        estado_orbe.activar_deriva_orbe(activar)
        if resp_dir:
            return resp_dir
        return (
            "Listo, me muevo libremente por el escritorio como un puntero."
            if activar
            else "Listo, me quedo quieta por ahora."
        )

    if dx is not None or dy is not None:
        dx_val = float(dx or 0.0)
        dy_val = float(dy or 0.0)
        if dx_val != 0.0 or dy_val != 0.0:
            esf = estado_orbe.mover_esfera_delta(dx_val, dy_val, flotante=True)
            if resp_dir:
                return resp_dir
            return "Listo, moví mi esfera."

    solo_color = (
        (not posicion)
        and (tamano in ("", None, 0))
        and (flotante is None)
        and (dx is None)
        and (dy is None)
        and (deriva is None)
    )
    if solo_color:
        if emocion in ("automatico", "auto", "normal"):
            estado_orbe.limpiar()
            return (
                "Listo, dejé mi orbe en modo automático: vuelve a cambiar de color "
                "según lo que sienta."
            )
        try:
            info = estado_orbe.fijar(emocion, segundos)
        except ValueError:
            return "No conozco ese color para mi orbe. Di rojo, azul, oro, magenta, cian, verde, rosa, naranja o violeta."
        return (
            f"Listo: puse mi orbe en {info['descripcion']} ({info['etiqueta']}) "
            f"durante {info['segundos']} segundos."
        )

    partes: list[str] = []
    if emocion:
        if emocion in ("automatico", "auto", "normal"):
            estado_orbe.limpiar()
            partes.append("dejé el color en modo automático")
        else:
            try:
                info = estado_orbe.fijar(emocion, segundos)
                partes.append(
                    f"puse mi orbe en {info['descripcion']} ({info['etiqueta']}) durante {info['segundos']} segundos"
                )
            except ValueError:
                return "No conozco ese color para mi orbe. Di rojo, azul, oro, magenta, cian, verde, rosa, naranja o violeta."

    esf = estado_orbe.mover_esfera(
        posicion=posicion,
        flotante=flotante,
        tamano=tamano if tamano not in ("", None, 0) else None,
    )
    pos_final = str(esf.get("posicion") or "")
    if posicion and pos_final in estado_orbe.POSICIONES_ORBE:
        etq_pos = estado_orbe.POSICIONES_ORBE[pos_final]["etiqueta"]
        partes.append(f"moví mi esfera {etq_pos}")
    if tamano not in ("", None, 0):
        partes.append(f"la ajusté a {esf['tamano']} píxeles")
    if flotante is True and not posicion:
        partes.append("saqué mi esfera flotante al escritorio")
    elif flotante is False:
        partes.append("guardé mi esfera flotante en el dock")

    return "Listo: " + " y ".join(partes) + "." if partes else "Listo."


def estado_orbe_actual() -> dict[str, Any] | None:
    """Expone el color vigente para el panel y las pruebas."""
    return estado_orbe.estado_vigente()
