"""Habilidad de control del Modo Juego para optimización de VRAM/CPU y overlay exclusivo."""
from __future__ import annotations

from typing import Any

from core import perfiles_qwen


def modo_juego(parametros: Any, permisos: Any) -> str:
    """Activa, desactiva o consulta el Modo Juego en Atenea."""
    accion = str(getattr(parametros, "accion", "activar") or "activar").strip().lower()

    if accion in {"desactivar", "salir", "apagar", "quitar"}:
        listo = perfiles_qwen.aplicar(
            perfiles_qwen.TRABAJO, forzar=True, motivo="modo_juego_desactivar"
        )
        cola = "" if listo else " El modelo local se está reiniciando; responderé en cuanto esté listo."
        return (
            "Modo Juego desactivado. He restaurado el perfil de trabajo con máxima velocidad "
            "y el overlay vuelve a su modo de activación habitual." + cola
        )

    if accion in {"estado", "consultar"}:
        estado = perfiles_qwen.estado()
        en_juego = bool(estado.get("en_juego", False) or estado.get("perfil") == perfiles_qwen.JUEGO)
        servidor = "" if estado.get("servidor_listo", True) else " El motor local aún no está listo."
        return (
            f"El Modo Juego está {'activado' if en_juego else 'desactivado'}. "
            f"Perfil actual del cerebro: {estado.get('perfil', 'trabajo')}.{servidor}"
        )

    # Por defecto: activar / ejecutar
    try:
        from app.voz import tts_local

        tts_local.liberar_vram()
    except Exception:
        pass
    listo = perfiles_qwen.aplicar(
        perfiles_qwen.JUEGO, forzar=True, motivo="modo_juego_activar"
    )
    cola = "" if listo else " El modelo local se está reiniciando; responderé en cuanto esté listo."
    return (
        "Modo Juego activado. He optimizado la VRAM y CPU para tu partida, "
        "pausado las animaciones secundarias y ahora el dock solo se mostrará "
        "en pantalla cuando presiones tu tecla asignada para hablar." + cola
    )
