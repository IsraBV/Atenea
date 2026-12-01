"""Controles locales de Discord mediante sus atajos de teclado estándar."""
from __future__ import annotations

import sys
import time
from typing import Any

_ATAJOS: dict[str, tuple[str, ...]] = {
    "alternar_microfono": ("ctrl", "shift", "m"),
    "alternar_sordera": ("ctrl", "shift", "d"),
}


def controlar_discord_escritorio(parametros: Any, permisos: Any = None) -> str:
    """Alterna el micrófono o la salida de audio en la ventana enfocada de Discord."""
    _ = permisos
    if sys.platform != "win32":
        raise RuntimeError("El control de Discord está disponible solo en Windows.")

    accion = str(getattr(parametros, "accion", ""))
    atajo = _ATAJOS.get(accion)
    if atajo is None:
        raise ValueError("La acción de Discord no está permitida.")

    import pyautogui
    import pygetwindow

    ventanas = [
        ventana
        for ventana in pygetwindow.getWindowsWithTitle("Discord")
        if "discord" in str(ventana.title).lower()
    ]
    if not ventanas:
        raise FileNotFoundError("No encontré una ventana abierta de Discord.")

    ventana = ventanas[0]
    if ventana.isMinimized:
        ventana.restore()
    ventana.activate()
    time.sleep(0.15)
    activa = pygetwindow.getActiveWindow()
    if activa is None or "discord" not in str(activa.title).lower():
        raise RuntimeError("No pude enfocar Discord; no envié el atajo.")

    pyautogui.hotkey(*atajo)
    nombre = "micrófono" if accion == "alternar_microfono" else "salida de audio"
    teclas = "+".join(tecla.upper() for tecla in atajo)
    return f"Envié {teclas} a Discord para alternar el {nombre}; verifica el indicador de la app."
