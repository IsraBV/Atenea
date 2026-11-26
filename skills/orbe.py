"""Control del Orbe emocional de Atenea (color y duracion), 100 % local.

La skill solo escribe un estado en memoria que el panel web lee con la
respuesta. No toca procesos, archivos ni la GPU. Siempre dice en voz alta
cuantos segundos durara el color, como pidió Israel.
"""
from __future__ import annotations

from typing import Any

from core import estado_orbe


def control_orbe(parametros: Any, _permisos: Any) -> str:
    """Fija el color de la esfera o devuelve el orbe al modo automatico."""
    emocion = str(getattr(parametros, "emocion", "") or "").strip().lower()
    segundos = int(getattr(parametros, "duracion", 0) or 0)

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


def estado_orbe_actual() -> dict[str, Any] | None:
    """Expone el color vigente para el panel y las pruebas."""
    return estado_orbe.estado_vigente()
