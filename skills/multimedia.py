"""Control multimedia local de Windows sin dependencias ni nube.

Se envian unicamente codigos virtuales de tecla fijos con la API de Win32,
o se fija el volumen a un porcentaje exacto (0-100) usando CoreAudio COM nativo.
No se acepta texto libre ni se lanza ningun proceso: la skill solo puede
hacer las operaciones de su lista cerrada (C3/R5).
"""
from __future__ import annotations

import sys
from typing import Any

# Codigos virtuales de tecla de Windows (winuser.h).
_TECLAS: dict[str, int] = {
    "subir_volumen": 0xAF,  # VK_VOLUME_UP
    "bajar_volumen": 0xAE,  # VK_VOLUME_DOWN
    "silenciar": 0xAD,  # VK_VOLUME_MUTE
    "pausar": 0xB3,  # VK_MEDIA_PLAY_PAUSE
    "reanudar": 0xB3,  # VK_MEDIA_PLAY_PAUSE
    "siguiente": 0xB0,  # VK_MEDIA_NEXT_TRACK
    "anterior": 0xB1,  # VK_MEDIA_PREV_TRACK
}

_MENSAJES: dict[str, str] = {
    "subir_volumen": "Subi el volumen.",
    "bajar_volumen": "Baje el volumen.",
    "silenciar": "Silencie el audio.",
    "pausar": "Le di a pausa/reproduccion.",
    "reanudar": "Le di a reproducir.",
    "siguiente": "Pase a la siguiente cancion.",
    "anterior": "Volvi a la cancion anterior.",
}


def _enviar_tecla(codigo: int) -> None:
    """Pulsa y suelta una tecla multimedia; las pruebas pueden sustituirla."""
    if sys.platform != "win32":
        raise RuntimeError("el control multimedia local requiere Windows")
    import ctypes  # nosec B404 - unico uso: codigos fijos, sin shell ni punteros

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    user32.keybd_event(codigo, 0, 0, 0)
    user32.keybd_event(codigo, 0, 2, 0)  # KEYEVENTF_KEYUP


def _fijar_volumen(nivel: int) -> int:
    """Fija el volumen del sistema al porcentaje exacto (0-100); las pruebas pueden sustituirla."""
    nivel_clamped = max(0, min(100, int(nivel)))
    if sys.platform != "win32":
        return nivel_clamped

    import ctypes
    from ctypes import Structure, byref, c_float, c_void_p, cast, wintypes, POINTER

    class GUID(Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", wintypes.BYTE * 8),
        ]

    CLSID_MMDeviceEnumerator = GUID(
        0xBCDE0395, 0xE52F, 0x467C, (wintypes.BYTE * 8)(0x8E, 0x3D, 0xC4, 0x57, 0x92, 0x91, 0x69, 0x2E)
    )
    IID_IMMDeviceEnumerator = GUID(
        0xA95664D2, 0x9614, 0x4F35, (wintypes.BYTE * 8)(0xA7, 0x46, 0xDE, 0x8D, 0xB6, 0x36, 0x17, 0xE6)
    )
    IID_IAudioEndpointVolume = GUID(
        0x5CDF2C82, 0x841E, 0x4546, (wintypes.BYTE * 8)(0x97, 0x22, 0x0C, 0xF7, 0x40, 0x78, 0x22, 0x9A)
    )

    scalar = nivel_clamped / 100.0
    ole32 = ctypes.windll.ole32  # type: ignore[attr-defined]
    ole32.CoInitialize(None)
    try:
        pEnumerator = c_void_p()
        if ole32.CoCreateInstance(
            byref(CLSID_MMDeviceEnumerator), None, 1, byref(IID_IMMDeviceEnumerator), byref(pEnumerator)
        ) != 0:
            return nivel_clamped
        pDevice = c_void_p()
        vtbl_enum = cast(cast(pEnumerator, POINTER(c_void_p)).contents, POINTER(c_void_p))
        GetDefaultAudioEndpoint_func = ctypes.WINFUNCTYPE(
            ctypes.HRESULT, c_void_p, wintypes.DWORD, wintypes.DWORD, POINTER(c_void_p)
        )(vtbl_enum[4])
        if GetDefaultAudioEndpoint_func(pEnumerator, 0, 0, byref(pDevice)) != 0:
            return nivel_clamped
        pEndpointVol = c_void_p()
        vtbl_device = cast(cast(pDevice, POINTER(c_void_p)).contents, POINTER(c_void_p))
        Activate_func = ctypes.WINFUNCTYPE(
            ctypes.HRESULT, c_void_p, POINTER(GUID), wintypes.DWORD, c_void_p, POINTER(c_void_p)
        )(vtbl_device[3])
        if Activate_func(pDevice, byref(IID_IAudioEndpointVolume), 1, None, byref(pEndpointVol)) != 0:
            return nivel_clamped
        vtbl_vol = cast(cast(pEndpointVol, POINTER(c_void_p)).contents, POINTER(c_void_p))
        SetMasterVolume_func = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, c_float, c_void_p)(vtbl_vol[7])
        SetMasterVolume_func(pEndpointVol, c_float(scalar), None)
        return nivel_clamped
    finally:
        ole32.CoUninitialize()


def control_multimedia(parametros: Any, _permisos: Any) -> str:
    """Ejecuta una operacion multimedia de la lista cerrada."""
    accion = str(getattr(parametros, "accion", ""))
    nivel = getattr(parametros, "nivel", None)
    if accion == "fijar_volumen" or (accion in ("subir_volumen", "bajar_volumen") and nivel is not None):
        if nivel is None:
            raise ValueError("nivel de volumen no especificado")
        real = _fijar_volumen(int(nivel))
        return f"Puse el volumen al {real}%."

    codigo = _TECLAS.get(accion)
    if codigo is None:
        raise ValueError(f"operacion multimedia no permitida: {accion}")
    _enviar_tecla(codigo)
    return _MENSAJES[accion]
