"""Skills nativas del portapapeles de Windows (N1, sin dependencias externas).

Usa Win32 API vía ``ctypes`` (``CF_UNICODETEXT``) para leer y copiar texto en
milisegundos sin abrir ventanas ni depender de PowerShell/Tkinter.
"""
from __future__ import annotations

import ctypes
import sys
from typing import Any

_CF_UNICODETEXT = 13
_GMEM_MOVEABLE = 0x0002
_MAX_CHARS_LECTURA = 20_000


def _leer_win32() -> str:
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.GetClipboardData.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]

    if not user32.OpenClipboard(None):
        raise RuntimeError("No se pudo abrir el portapapeles (puede estar ocupado por otra app).")
    try:
        if not user32.IsClipboardFormatAvailable(_CF_UNICODETEXT):
            return ""
        handle = user32.GetClipboardData(_CF_UNICODETEXT)
        if not handle:
            return ""
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def _escribir_win32(texto: str) -> None:
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p

    datos = (texto + "\x00").encode("utf-16-le")
    if not user32.OpenClipboard(None):
        raise RuntimeError("No se pudo abrir el portapapeles para escribir.")
    try:
        user32.EmptyClipboard()
        hmem = kernel32.GlobalAlloc(_GMEM_MOVEABLE, len(datos))
        if not hmem:
            raise RuntimeError("GlobalAlloc falló al copiar al portapapeles.")
        ptr = kernel32.GlobalLock(hmem)
        if not ptr:
            raise RuntimeError("GlobalLock falló al copiar al portapapeles.")
        try:
            ctypes.memmove(ptr, datos, len(datos))
        finally:
            kernel32.GlobalUnlock(hmem)
        if not user32.SetClipboardData(_CF_UNICODETEXT, hmem):
            raise RuntimeError("SetClipboardData falló.")
    finally:
        user32.CloseClipboard()


def leer_portapapeles(parametros: Any = None, permisos: Any = None) -> dict[str, Any]:
    """Lee el texto actual del portapapeles de Windows (recortado a 20k chars)."""
    if sys.platform != "win32":
        return {"status": "error", "error": "leer_portapapeles solo está soportado en Windows."}
    try:
        texto = _leer_win32()
    except Exception as exc:
        return {"status": "error", "error": str(exc), "mensaje": str(exc)}
    if not texto:
        return {"status": "ok", "texto": "", "mensaje": "El portapapeles está vacío o no contiene texto."}
    recortado = texto[:_MAX_CHARS_LECTURA]
    return {
        "status": "ok",
        "texto": recortado,
        "longitud": len(texto),
        "mensaje": recortado,
    }


def copiar_portapapeles(parametros: Any, permisos: Any = None) -> dict[str, Any]:
    """Copia texto al portapapeles de Windows."""
    if sys.platform != "win32":
        return {"status": "error", "error": "copiar_portapapeles solo está soportado en Windows."}
    texto = str(getattr(parametros, "texto", "") or "")
    try:
        _escribir_win32(texto)
    except Exception as exc:
        return {"status": "error", "error": str(exc), "mensaje": str(exc)}
    return {
        "status": "ok",
        "longitud": len(texto),
        "mensaje": f"Copiado al portapapeles ({len(texto)} caracteres).",
    }
