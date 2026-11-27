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
    emocion = str(getattr(parametros, "emocion", "") or "").strip().lower()
    segundos = int(getattr(parametros, "duracion", 0) or 0)
    posicion = str(getattr(parametros, "posicion", "") or "").strip().lower()
    tamano = getattr(parametros, "tamano", "")
    flotante = getattr(parametros, "flotante", None)

    solo_color = (not posicion) and (tamano in ("", None, 0)) and (flotante is None)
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
