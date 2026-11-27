"""Control multimedia local de Windows sin dependencias ni nube.

Se envian unicamente codigos virtuales de tecla fijos con la API de Win32,
o se fija el volumen a un porcentaje exacto (0-100) usando CoreAudio COM nativo.
Las ordenes de reproduccion (pausa/play/siguiente/anterior) se dirigen a una
ventana concreta con WM_APPCOMMAND: así "pausa la musica" no le pausa a un
video que este sonando al mismo tiempo. Sin objetivo explícito se elige la app
en primer plano; si hay varias y ninguna tiene el foco, se pide aclaracion en
lugar de adivinar.
No se acepta texto libre ni se lanza ningun proceso: la skill solo puede
hacer las operaciones de su lista cerrada (C3/R5).
"""
from __future__ import annotations

import sys
import time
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

# APPCOMMAND_MEDIA_* (winuser.h) -> se pasa en la palabra alta de lParam de WM_APPCOMMAND.
_APPCOMMAND: dict[str, int] = {
    "pausar": 14,  # APPCOMMAND_MEDIA_PLAY_PAUSE
    "reanudar": 14,
    "siguiente": 11,  # APPCOMMAND_MEDIA_NEXTTRACK
    "anterior": 12,  # APPCOMMAND_MEDIA_PREVIOUSTRACK
}

_PROCESOS: dict[str, tuple[str, ...]] = {
    "spotify": ("spotify.exe",),
    "video": (
        "msedge.exe", "chrome.exe", "firefox.exe", "opera.exe", "brave.exe",
        "vlc.exe", "mpv.exe", "potplayer.exe", "wmplayer.exe", "tvp.exe",
    ),
}
_TODOS_PROCESOS = frozenset(p for procesos in _PROCESOS.values() for p in procesos)
_WM_APPCOMMAND = 0x0319


def _enviar_tecla(codigo: int) -> None:
    """Pulsa y suelta una tecla multimedia; las pruebas pueden sustituirla."""
    if sys.platform != "win32":
        raise RuntimeError("el control multimedia local requiere Windows")
    import ctypes  # nosec B404 - unico uso: codigos fijos, sin shell ni punteros

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    user32.keybd_event(codigo, 0, 0, 0)
    user32.keybd_event(codigo, 0, 2, 0)  # KEYEVENTF_KEYUP


def _tecla_en_ventana(hwnd: int, codigo: int) -> bool:
    """Enfoca la ventana objetivo, envía la tecla y devuelve el foco original.

    Es el último recurso para Spotify cuando WM_APPCOMMAND y la Web API fallan:
    la tecla multimedia va dirigida al reproductor elegido, nunca a un video.
    """
    if sys.platform != "win32" or not hwnd:
        return False
    import ctypes  # nosec B404 - solo focus y teclas multimedia fijas
    from ctypes import wintypes

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    anterior = _foreground_hwnd()
    # GetCurrentThreadId vive en kernel32, no en user32: pedírselo a user32
    # lanza AttributeError y el fallback determinista nunca llega a ejecutarse.
    hilo_actual = int(ctypes.windll.kernel32.GetCurrentThreadId())  # type: ignore[attr-defined]
    pid = wintypes.DWORD()
    hilo_destino = int(user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)))
    adjunto = False
    try:
        user32.ShowWindow(hwnd, 5)  # SW_SHOW: no maximiza ni cambia el tamaño
        # Windows bloquea SetForegroundWindow desde un proceso en segundo plano.
        # Adjuntar al hilo de la ventana objetivo lo permite sin shell ni PIDs nuevos.
        if hilo_destino and hilo_destino != hilo_actual:
            adjunto = bool(user32.AttachThreadInput(hilo_actual, hilo_destino, True))
        if not user32.SetForegroundWindow(hwnd):
            user32.BringWindowToTop(hwnd)
            if not user32.SetForegroundWindow(hwnd):
                return False
        time.sleep(0.05)
        _enviar_tecla(codigo)
        return True
    except Exception:
        return False
    finally:
        if adjunto:
            try:
                user32.AttachThreadInput(hilo_actual, hilo_destino, False)
            except Exception:
                pass
        if anterior and anterior != hwnd:
            try:
                user32.SetForegroundWindow(anterior)
            except Exception:
                pass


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


def _ventanas_media() -> list[tuple[int, str]]:
    """Ventanas visibles de reproductores conocidos: (hwnd, ejecutable)."""
    if sys.platform != "win32":
        return []
    import ctypes  # nosec B404 - solo enumeracion de ventanas, sin procesos nuevos
    from ctypes import wintypes
    from pathlib import Path

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    encontradas: list[tuple[int, str]] = []
    proc_tipo = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _callback(hwnd: int, _: int) -> bool:
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if not pid.value:
                return True
            proceso = kernel32.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
            if not proceso:
                return True
            try:
                buffer = ctypes.create_unicode_buffer(260)
                tamano = wintypes.DWORD(260)
                if kernel32.QueryFullProcessImageNameW(
                    proceso, 0, buffer, ctypes.byref(tamano)
                ):
                    exe = Path(buffer.value).name.lower()
                    if exe in _TODOS_PROCESOS:
                        encontradas.append((int(hwnd), exe))
            finally:
                kernel32.CloseHandle(proceso)
        except Exception:
            pass
        return True

    user32.EnumWindows(proc_tipo(_callback), 0)
    return encontradas


def _foreground_hwnd() -> int:
    """Ventana con el foco; las pruebas pueden sustituirla."""
    if sys.platform != "win32":
        return -1
    import ctypes  # nosec B404 - solo lectura del foco

    try:
        return int(ctypes.windll.user32.GetForegroundWindow())
    except Exception:
        return -1


def _familia(exe: str) -> str:
    for familia, procesos in _PROCESOS.items():
        if exe in procesos:
            return familia
    return ""


def _elegir_ventana(app: str) -> tuple[int, str]:
    """Elige el reproductor. Etiqueta: spotify|video|ambiguo|no_encontrada|sin_ventanas|spotify_sin_ventana."""
    ventanas = _ventanas_media()
    if not ventanas:
        return 0, "sin_ventanas"
    if app in _PROCESOS:
        candidatas = [(h, exe) for h, exe in ventanas if exe in _PROCESOS[app]]
        if not candidatas:
            return 0, "no_encontrada"
        foco = _foreground_hwnd()
        for hwnd, _exe in candidatas:
            if hwnd == foco:
                return hwnd, app
        return candidatas[0][0], app
    foco = _foreground_hwnd()
    for hwnd, exe in ventanas:
        if hwnd == foco:
            return hwnd, _familia(exe)
    familias = {_familia(exe) for _hwnd, exe in ventanas}
    # Spotify en bandeja no tiene ventana, pero si está sonando también cuenta:
    # así "pausa" con música + video abiertos pregunta, no elige el video.
    if not app and "spotify" not in familias and _spotify_reproduciendo():
        familias.add("spotify")
    if len(familias) == 1:
        familia = familias.pop()
        if familia == "spotify" and not any(exe == "spotify.exe" for _h, exe in ventanas):
            return 0, "spotify_sin_ventana"
        return ventanas[0][0], familia
    return 0, "ambiguo"


def _enviar_appcommand(hwnd: int, comando: int) -> bool:
    """Manda un APPCOMMAND directo a la ventana; True si la app lo aceptó."""
    if sys.platform != "win32" or not hwnd:
        return False
    import ctypes  # nosec B404 - mensaje fijo, sin shell ni punteros arbitrarios

    try:
        resultado = ctypes.windll.user32.SendMessageW(
            hwnd, _WM_APPCOMMAND, 0, ctypes.LPARAM(comando << 16)
        )
        return int(resultado) != 0
    except Exception:
        return False


def _controlar_spotify_api(accion: str) -> bool:
    """Ultimo recurso para Spotify (cuando no hay ventana visible)."""
    try:
        from skills import spotify

        return bool(spotify.control_reproduccion(accion))
    except Exception:
        return False


def _spotify_reproduciendo() -> bool:
    """Spotify puede estar sonando en la bandeja, sin ventana visible."""
    try:
        from skills import spotify

        return bool(spotify.esta_reproduciendo())
    except Exception:
        return False


def _hay_video_abierto() -> bool:
    """¿Hay alguna ventana de video que pueda capturar una tecla global?"""
    return any(_familia(exe) == "video" for _hwnd, exe in _ventanas_media())


def _mensaje_dirigido(accion: str, etiqueta: str) -> str:
    objeto = "Spotify" if etiqueta == "spotify" else "el video"
    if accion == "pausar":
        return f"Pausé {objeto}."
    if accion == "reanudar":
        return f"Reanudé {objeto}."
    if accion == "siguiente":
        return "Pasé a la siguiente canción." if etiqueta == "spotify" else "Pasé al siguiente video."
    return "Volví a la canción anterior." if etiqueta == "spotify" else "Volví al video anterior."


def control_multimedia(parametros: Any, _permisos: Any) -> str:
    """Ejecuta una operacion multimedia de la lista cerrada."""
    accion = str(getattr(parametros, "accion", ""))
    nivel = getattr(parametros, "nivel", None)
    app = str(getattr(parametros, "app", "") or "").strip().lower()
    if accion in ("fijar_volumen", "subir_volumen", "bajar_volumen", "silenciar"):
        if accion == "fijar_volumen":
            if nivel is None:
                raise ValueError("nivel de volumen no especificado")
            real = _fijar_volumen(int(nivel))
            return f"Puse el volumen al {real}%."
        codigo_vol = _TECLAS.get(accion)
        if codigo_vol is None:
            raise ValueError(f"operacion multimedia no permitida: {accion}")
        _enviar_tecla(codigo_vol)
        return _MENSAJES[accion]

    codigo = _TECLAS.get(accion)
    if codigo is None or accion not in _APPCOMMAND:
        raise ValueError(f"operacion multimedia no permitida: {accion}")

    hwnd, etiqueta = _elegir_ventana(app)
    if etiqueta == "ambiguo":
        # Nunca adivinar: con musica y video abiertos, preguntar.
        return "Tengo Spotify y un video abiertos. ¿Cuál pauso: la música o el video?"
    if etiqueta in ("no_encontrada", "spotify_sin_ventana"):
        if _controlar_spotify_api(accion):
            return _mensaje_dirigido(accion, "spotify")
        if etiqueta == "spotify_sin_ventana":
            return "Spotify está sonando, pero no respondió el control; no toqué el video."
        return f"No encontré {app} abierto, así que no toqué los otros reproductores."
    if etiqueta == "sin_ventanas":
        # No hay reproductor identificable: conservar la tecla global de siempre.
        _enviar_tecla(codigo)
        return _MENSAJES[accion]
    if not hwnd:
        return "No pude identificar qué reproductor controlar, así que no hice nada."
    if _enviar_appcommand(hwnd, _APPCOMMAND[accion]):
        return _mensaje_dirigido(accion, etiqueta)
    if etiqueta == "spotify" and _controlar_spotify_api(accion):
        return _mensaje_dirigido(accion, "spotify")
    if etiqueta == "spotify" and _tecla_en_ventana(hwnd, codigo):
        return _mensaje_dirigido(accion, "spotify")
    # La tecla global solo es segura si el objetivo ya tiene el foco o si no
    # hay ningún video abierto que pueda capturarla. Spotify sin video es el
    # único reproductor con ventana: rendirse aquí era el falso "no pude".
    if hwnd == _foreground_hwnd() or (etiqueta == "spotify" and not _hay_video_abierto()):
        _enviar_tecla(codigo)
        return _mensaje_dirigido(accion, etiqueta)
    if etiqueta == "spotify":
        return (
            "Spotify no respondió al control y hay un video abierto, así que no toqué el video. "
            "Enfoca Spotify y vuelve a pedirlo."
        )
    return f"No pude controlar {etiqueta}; no toqué otros reproductores."
