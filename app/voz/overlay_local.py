"""Overlay local de escritorio de Atenea (D27): ventana flotante externa, siempre visible y opt-in.

Diseñado para flotar sobre el escritorio fuera de la app web:
- Animaciones suaves con cubic easing al asomarse desde el borde de la pantalla.
- Posicionamiento configurable (top-center, bottom-right, bottom-center, bottom-left).
- Sensibilidad estricta: solo se abre cuando el cursor llega al borde exacto.
- Máquina de estados robusta sin oscilaciones ni parpadeos (histeresis de 500ms).
- Visualizador animado de onda de voz con ecualizador armónico dinámico.
- Instancia única garantizada por socket local (evita procesos duplicados).
- Cierre automático inteligente al cerrarse el servidor principal de Atenea.
- Control integrado de OBS Studio: Funciones (Directo, Grabar, Captura) y selector de Escenas.
- Accesos rápidos locales (Chat Atenea, Spotify, Micrófono).
"""
from __future__ import annotations

import base64
import json
import logging
import math
import os
import re
import socket
import sys
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

# Asegurar raíz del proyecto en sys.path al ejecutarse como script independiente
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")
_RAIZ = Path(__file__).resolve().parents[2]
RAIZ = _RAIZ
if str(_RAIZ) not in sys.path:
    sys.path.insert(0, str(_RAIZ))

from core import perfiles_qwen
from core.iniciativa import DecisionIniciativa, EstadoIniciativa, MotorIniciativa

try:
    import tkinter as tk
except Exception:  # pragma: no cover
    tk = None  # type: ignore[assignment]


# Paleta Dexter / Atenea
BG = "#0D0B14"
BG_PANEL = "#171A23"
BG_CARD = "#1E2330"
BG_HOVER = "#2A3040"
PURPLE = "#7C5CFF"
PURPLE_SOFT = "#9278FF"
PURPLE_DIM = "#5838DD"
TEXT = "#F4F6FB"
TEXT_MUTED = "#9AA3B5"
BORDER = "#2A3040"
DANGER = "#EF6262"
SUCCESS = "#35D07F"


def _leer_token() -> str:
    env_tok = (os.environ.get("ATENEA_TOKEN", "") or "").strip()
    if env_tok:
        return env_tok
    try:
        from core.config_panel import leer_token_local
        tok = (leer_token_local() or "").strip()
        if tok:
            return tok
    except (ImportError, RuntimeError, AttributeError):
        pass
    for p in [
        _RAIZ / "config" / "token.txt",
        Path("config/token.txt"),
        Path.home() / ".atenea" / "token.txt",
    ]:
        try:
            if p.exists():
                t = p.read_text(encoding="utf-8").strip()
                if t:
                    return t
        except Exception:
            pass
    return ""


def _y_oculto(pos: str, h: int, sh: int) -> int:
    """Y totalmente fuera de pantalla para el dock (sin dejar ni la franja notch)."""
    return -(h + 4) if pos == "top-center" else (sh + 4)


def _factor_volumen_voz(config: dict[str, Any] | None) -> float:
    """Factor 0.0–1.0 derivado de ``tts_volumen`` para el audio que toca el overlay."""
    try:
        pct = int((config or {}).get("tts_volumen", 100))
    except (TypeError, ValueError):
        return 1.0
    return max(0.0, min(1.0, pct / 100.0))


def _api_post(
    base: str,
    ruta: str,
    token: str,
    payload: dict[str, Any],
    timeout: float = 35.0,
) -> dict[str, Any] | None:
    url = base.rstrip("/") + ruta
    data = json.dumps(payload).encode("utf-8")
    req = Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "X-Atenea-Token": token,
        },
        method="POST",
    )
    try:
        with urlopen(req, timeout=timeout) as resp:  # nosec B310
            body = resp.read().decode("utf-8", errors="replace")
            dato = json.loads(body)
            return dato if isinstance(dato, dict) else {"ok": True, "dato": dato}
    except Exception:
        return None


def _api_get(base: str, ruta: str, token: str) -> dict[str, Any] | None:
    url = base.rstrip("/") + ruta
    req = Request(url, headers={"X-Atenea-Token": token})
    try:
        with urlopen(req, timeout=5.0) as resp:  # nosec B310
            dato = json.loads(resp.read().decode("utf-8", errors="replace"))
            return dato if isinstance(dato, dict) else None
    except Exception:
        return None


def _ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def _obtener_cursor() -> tuple[int, int]:
    """Obtiene las coordenadas absolutas (x, y) del cursor en Windows o multi-monitor."""
    if sys.platform == "win32":
        try:
            import ctypes

            class POINT(ctypes.Structure):
                _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

            pt = POINT()
            if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
                return int(pt.x), int(pt.y)
        except Exception:
            pass
    try:
        import pyautogui

        p = pyautogui.position()
        return int(p.x), int(p.y)
    except Exception:
        return -1, -1


_DPI_AWARE_SET = False


def _obtener_dimensiones_pantalla(root: Any = None) -> tuple[int, int]:
    """Obtiene el ancho y alto real de la pantalla primaria."""
    global _DPI_AWARE_SET
    if sys.platform == "win32":
        try:
            import ctypes

            user32 = ctypes.windll.user32
            if not _DPI_AWARE_SET:
                _DPI_AWARE_SET = True
                try:
                    user32.SetProcessDPIAware()
                except Exception:
                    pass
            sw = user32.GetSystemMetrics(0)
            sh = user32.GetSystemMetrics(1)
            if sw > 0 and sh > 0:
                return sw, sh
        except Exception:
            pass
    if root is not None:
        try:
            return int(root.winfo_screenwidth()), int(root.winfo_screenheight())
        except Exception:
            pass
    return 1920, 1080


def _obtener_pantalla_bajo_cursor(
    root: Any = None, punto: tuple[int, int] | None = None
) -> tuple[int, int, int, int, str]:
    """Geometría global del monitor activo y su nombre de dispositivo Qt."""
    try:
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QGuiApplication

        app = QGuiApplication.instance()
        if app is not None:
            pantalla = (
                app.screenAt(QPoint(int(punto[0]), int(punto[1])))
                if punto is not None
                else app.primaryScreen()
            )
            pantalla = pantalla or app.primaryScreen()
            if pantalla is not None:
                geo = pantalla.geometry()
                return (
                    int(geo.x()),
                    int(geo.y()),
                    int(geo.width()),
                    int(geo.height()),
                    str(pantalla.name() or ""),
                )
    except (ImportError, RuntimeError, AttributeError):
        pass

    sw, sh = _obtener_dimensiones_pantalla(root)
    return 0, 0, sw, sh, ""


def _obtener_cursor_ui() -> tuple[int, int]:
    """Usa coordenadas Qt en el overlay Qt para resolver correctamente multi-monitor."""
    try:
        from PySide6.QtGui import QCursor

        punto = QCursor.pos()
        return int(punto.x()), int(punto.y())
    except (ImportError, RuntimeError, AttributeError):
        return _obtener_cursor()


def _geometria_dock(
    pantalla: tuple[int, int, int, int],
    posicion: str,
    ancho: int,
    alto: int,
    oculto: bool = False,
) -> tuple[int, int, int, int]:
    izquierda, arriba, sw, sh = pantalla
    if posicion in {"top-center", "bottom-center"}:
        x = izquierda + max(0, (sw - ancho) // 2)
    elif posicion == "bottom-right":
        x = izquierda + max(10, sw - ancho - 24)
    else:
        x = izquierda + 24

    if oculto:
        y = arriba - alto - 4 if posicion == "top-center" else arriba + sh + 4
    elif posicion == "top-center":
        y = arriba
    else:
        y = arriba + max(0, sh - alto - 16)
    return x, y, ancho, alto


def _normalizar_dispositivo_monitor(nombre: str) -> str:
    return str(nombre).upper().replace("/", "\\").split("\\")[-1]


def _elegir_ancla_ocr(
    monitor: tuple[int, int, int, int],
    posicion_actual: str,
    ancho: int,
    alto: int,
    extraer_texto: Callable[..., list[str]],
) -> str | None:
    """Elige entre arriba y abajo contando líneas OCR; no conserva el texto."""
    if posicion_actual not in {"top-center", "bottom-center"}:
        return None
    izquierda, arriba, derecha, abajo = monitor
    ancho_monitor = max(0, derecha - izquierda)
    alto_monitor = max(0, abajo - arriba)
    ancho_scan = min(ancho_monitor, max(1, ancho))
    alto_scan = min(max(1, alto_monitor // 2), max(120, alto))
    x = izquierda + max(0, (ancho_monitor - ancho_scan) // 2)
    y_top = arriba + 54
    y_bottom = abajo - alto_scan - 54
    if y_top + alto_scan > abajo or y_bottom < arriba:
        return None

    try:
        lineas_arriba = extraer_texto(
            bbox=(x, y_top, x + ancho_scan, y_top + alto_scan), max_lineas=18
        )
        lineas_abajo = extraer_texto(
            bbox=(x, y_bottom, x + ancho_scan, y_bottom + alto_scan), max_lineas=18
        )
    except Exception:
        logging.getLogger(__name__).debug(
            "No se pudo contar el texto de las regiones para ubicar el dock",
            exc_info=True,
        )
        return None

    cuenta_arriba = sum(bool(linea.strip()) for linea in lineas_arriba)
    cuenta_abajo = sum(bool(linea.strip()) for linea in lineas_abajo)
    if cuenta_arriba == cuenta_abajo:
        return None
    return "top-center" if cuenta_arriba < cuenta_abajo else "bottom-center"


def _cargar_config_local() -> dict[str, Any]:
    """Carga configuración de respaldo directamente desde settings.toml."""
    try:
        import tomllib
        from pathlib import Path

        p = Path("config/settings.toml")
        if not p.exists():
            p = Path(__file__).resolve().parent.parent.parent / "config" / "settings.toml"
        if p.exists():
            with open(p, "rb") as f:
                d = tomllib.load(f)
                return d.get("voz", {})
    except Exception:
        pass
    return {"overlay_habilitado": True, "overlay_posicion": "top-center", "overlay_sensibilidad": 10}


def _tecla_str_a_vk(tecla: str) -> int | None:
    t = tecla.lower().strip()
    if t in ("ctrl", "control"):
        return 0x11
    if t == "alt":
        return 0x12
    if t == "shift":
        return 0x10
    if t in ("win", "meta", "windows"):
        return 0x5B
    if t == "space":
        return 0x20
    if t in ("capslock", "caps"):
        return 0x14
    if t == "tab":
        return 0x09
    if t == "enter":
        return 0x0D
    if t.startswith("f") and t[1:].isdigit():
        num = int(t[1:])
        if 1 <= num <= 24:
            return 0x70 + (num - 1)
    if len(t) == 1:
        c = t.upper()
        if "A" <= c <= "Z" or "0" <= c <= "9":
            return ord(c)
    return None


def _combo_str_a_vks(combo_str: str) -> list[int]:
    return [vk for vk in (_tecla_str_a_vk(p) for p in combo_str.split("+")) if vk is not None]


def _combo_esta_presionado(vks: list[int]) -> bool:
    if not vks or sys.platform != "win32":
        return False
    try:
        import ctypes

        user32 = ctypes.windll.user32
        for vk in vks:
            if not bool(user32.GetAsyncKeyState(vk) & 0x8000):
                return False
        return True
    except (ImportError, RuntimeError, AttributeError):
        return False


class GrabadorVozOverlay:
    """Captura de audio local por micrófono para Push To Talk en el overlay."""

    def __init__(self) -> None:
        self.grabando = False
        self.frames: list[Any] = []
        self.stream: Any = None
        self.sr = 16000
        self.lock = threading.Lock()

    def iniciar(self, dispositivo: str | int | None = None) -> bool:
        with self.lock:
            if self.grabando:
                return True
            try:
                import sounddevice as sd

                self.frames = []
                self.grabando = True

                dev_idx = None
                if dispositivo is not None and str(dispositivo).strip():
                    try:
                        from app.desktop_app import resolver_dispositivo_audio
                        dev_idx = resolver_dispositivo_audio(str(dispositivo), es_entrada=True)
                    except Exception:
                        pass

                def _cb(indata: Any, frames: int, time_info: Any, status: Any) -> None:
                    if self.grabando:
                        self.frames.append(indata.copy())

                kwargs = {
                    "samplerate": self.sr,
                    "channels": 1,
                    "dtype": "float32",
                    "callback": _cb,
                }
                if dev_idx is not None:
                    kwargs["device"] = dev_idx

                self.stream = sd.InputStream(**kwargs)
                self.stream.start()
                return True
            except Exception:
                self.grabando = False
                return False

    def detener(self) -> bytes | None:
        with self.lock:
            if not self.grabando:
                return None
            self.grabando = False
            stream_local = self.stream
            self.stream = None
            frames_copia = list(self.frames)
            self.frames = []

        # Cerrar PortAudio y codificar WAV FUERA del lock para evitar bloqueos con STT en vivo.
        try:
            if stream_local is not None:
                stream_local.stop()
                stream_local.close()
        except Exception:
            pass
        if not frames_copia:
            return None
        try:
            import io

            import numpy as np
            import soundfile as sf

            audio_np = np.concatenate(frames_copia, axis=0)
            if len(audio_np) < int(0.25 * self.sr):
                return None
            buf = io.BytesIO()
            sf.write(buf, audio_np, self.sr, format="WAV")
            return buf.getvalue()
        except Exception:
            return None

    def obtener_parcial_wav(self) -> bytes | None:
        with self.lock:
            if not self.grabando or len(self.frames) < 6:
                return None
            copia = list(self.frames)
        # Codificar fuera del lock para no bloquear nunca a detener()
        try:
            import io

            import numpy as np
            import soundfile as sf

            audio_np = np.concatenate(copia, axis=0)
            if len(audio_np) < int(0.4 * self.sr):
                return None
            buf = io.BytesIO()
            sf.write(buf, audio_np, self.sr, format="WAV")
            return buf.getvalue()
        except Exception:
            return None


class CanalDiscordListener:
    """Escucha el canal de micrófono en modo WASAPI compartido para Discord/stream."""

    def __init__(
        self,
        al_detectar_audio: Callable[[float], None] | None = None,
        al_transcribir: Callable[[bytes], None] | None = None,
        sr: int = 16000,
    ) -> None:
        self.sr = sr
        self.activo = False
        self.stream: Any = None
        self._al_detectar_audio = al_detectar_audio
        self._al_transcribir = al_transcribir
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._buffer: list[Any] = []
        self._hilo_proceso: threading.Thread | None = None

    def iniciar(self, dispositivo: str | int | None = None) -> bool:
        with self._lock:
            if self.activo:
                return True
            try:
                import sounddevice as sd

                self._buffer = []
                self.activo = True
                self._stop_event.clear()

                dev_idx = None
                if dispositivo is not None and str(dispositivo).strip():
                    try:
                        from app.desktop_app import resolver_dispositivo_audio

                        dev_idx = resolver_dispositivo_audio(str(dispositivo), es_entrada=True)
                    except Exception:
                        pass

                def _callback(indata: Any, _frames: int, _time_info: Any, _status: Any) -> None:
                    if not self.activo:
                        return
                    import numpy as np

                    rms = float(np.sqrt(np.mean(indata**2)))
                    if self._al_detectar_audio is not None:
                        self._al_detectar_audio(rms)
                    if rms > 0.012:
                        self._buffer.append(indata.copy())

                kwargs: dict[str, Any] = {
                    "samplerate": self.sr,
                    "channels": 1,
                    "dtype": "float32",
                    "callback": _callback,
                }
                if dev_idx is not None:
                    kwargs["device"] = dev_idx

                self.stream = sd.InputStream(**kwargs)
                self.stream.start()

                self._hilo_proceso = threading.Thread(
                    target=self._bucle_transcripcion,
                    daemon=True,
                    name="atenea-canal-discord-listener",
                )
                self._hilo_proceso.start()
                return True
            except Exception:
                self.activo = False
                return False

    def detener(self) -> None:
        with self._lock:
            self.activo = False
            self._stop_event.set()
            try:
                if self.stream is not None:
                    self.stream.stop()
                    self.stream.close()
                    self.stream = None
            except Exception:
                pass
            self._buffer.clear()

    def _bucle_transcripcion(self) -> None:
        while not self._stop_event.is_set():
            time.sleep(2.4)
            if not self.activo or self._stop_event.is_set():
                break
            with self._lock:
                if len(self._buffer) < 8:
                    continue
                bloques = list(self._buffer)
                self._buffer.clear()
            try:
                import io

                import numpy as np
                import soundfile as sf

                audio_np = np.concatenate(bloques, axis=0)
                if len(audio_np) < int(0.6 * self.sr):
                    continue
                buf = io.BytesIO()
                sf.write(buf, audio_np, self.sr, format="WAV")
                wav_bytes = buf.getvalue()
                if self._al_transcribir is not None:
                    self._al_transcribir(wav_bytes)
            except Exception:
                pass


class OverlayLocal:
    """Overlay de escritorio flotante externo para Atenea."""

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config = config or {}
        self._mic_liberado: bool = False
        self._canal_discord_activo: bool = False
        self._canal_discord_listener: CanalDiscordListener | None = None
        self._thread: threading.Thread | None = None
        self._root: Any = None
        self._dock: Any = None
        self._dock_frame: Any = None
        self._obs_subframe: Any = None
        self._status_label: Any = None
        self._status_dot: Any = None
        self._lbl_perfil: Any = None
        self._perfil_solicitado = perfiles_qwen.nombre_activo()
        self._perfil_nombre = ""
        self._onda_canvas: Any = None
        self._stop = threading.Event()
        self._dock_visible = False
        self._target_visible = False
        self._cur_y = -54
        self._anim_id = 0
        self._tiempo_gracia = 0.50
        self._ultimo_tiempo_dentro = 0.0
        self._dock_expandido = False
        self._posicion_contextual: str | None = None
        self._monitor_contextual = ""
        self._monitor_activo: tuple[int, int, int, int, str] | None = None
        self._ocr_layout_en_vuelo = False
        self._ocr_layout_ultimo = 0.0
        self._obs_expandido = False
        self._vision_expandido = False
        self._ajustes_expandido = False
        self._overlay_cfg_expandido = False
        self._llamada_entrante: dict[str, Any] | None = None
        self._ultimo_poll_llamada = 0.0
        self._base_height = 48
        self._expanded_height = 226
        self._obs_height = 336
        self._vision_height = 356
        self._ajustes_height = 342
        self._overlay_cfg_height = 342
        self._cur_x = 0
        self._cur_w = 370
        self._cur_h = 48
        self._vol_debounce_timer: threading.Timer | None = None
        self._tema_dock: str = self._cargar_tema_dock()
        self._transparencia_dock: int = self._cargar_transparencia_dock()
        self._dock_target_alpha = 1.0
        self._qt_dock: Any = None
        self._esfera_flotante: Any = None
        self._version_pos_orbe: int = 0
        self._orbe_deriva: bool = False
        # Un único sondeo en vuelo: a 90 ms se acumulaban hilos y se congelaba Qt.
        self._orbe_fetch_activo: bool = False
        self._orbe_visual_cache: tuple[str, str, str, int] | None = None
        self._hablando_api: bool = False
        self._habilitado_api: bool = True
        self._vision_subframe: Any = None
        self._lbl_vision_resumen: Any = None
        self._mon_cards_frame: Any = None
        self._mon_card_btns: list[Any] = []
        self._vision_modo_en_vivo = False
        self._btn_modo_stream: Any = None
        self._hilo_stream_activo = False
        self._btn_chat_lg: Any = None
        self._dock_target_alpha = 0.97
        self._base = os.environ.get("ATENEA_API_URL", "http://127.0.0.1:8765").strip()
        self._token = _leer_token()
        self._obs_estado: dict[str, Any] = {}
        self._voz_activa = False
        self._fin_voz_activa = 0.0
        self._grabador = GrabadorVozOverlay()
        self._grabando_voz = False
        self._procesando_voz = False
        self._btn_mic: Any = None
        self._vision_activa = False
        # Mientras Atenea está mirando pantallas el dock se aparta: solo vuelve
        # a aparecer si el puntero entra en la zona de activación.
        self._vision_lectura_oculta = False
        self._btn_vision: Any = None
        self._subtitulo_anim_id = 0
        self._ui_thread: threading.Thread | None = None
        self._obs_sc_row: Any = None
        self._ultimo_evento_usuario: float = time.time()
        self._ocupado_api: bool = False
        self._ultima_curiosidad: float = time.time()
        self._curiosidad_en_curso: bool = False
        self._ultima_iniciativa: str = ""
        self._ultima_frase_cruda_iniciativa: str = ""
        self._historial_iniciativas: tuple[str, ...] = ()
        self._temas_recientes: tuple[str, ...] = ()
        self._actividad_actual: str = ""
        # Comentarios espontáneos de pantalla: se arranca el reloj para no
        # soltar una frase apenas abre el overlay.
        self._ultimo_comentario_pantalla: float = time.time()
        self._thumb_comentario_pantalla: bytes = b""
        self._frases_comentario_pantalla: tuple[str, ...] = ()
        self._comentarios_pantalla_recientes: list[float] = []
        self._comentario_pantalla_en_curso: bool = False

    def disponible(self) -> bool:
        try:
            import PySide6.QtWidgets  # noqa: F401
            return True
        except Exception:
            return tk is not None

    def iniciar(self) -> bool:
        if not self.disponible():
            return False
        if self._thread and self._thread.is_alive():
            return True
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="atenea-overlay-desktop", daemon=True)
        self._thread.start()
        return True

    def _cfg(self, clave: str, defecto: Any) -> Any:
        return self.config.get(clave, defecto)

    def _texto_perfil(self, perfil: str | None = None) -> str:
        """Solo el nombre del perfil, sin emojis ni adornos."""
        visible = str(getattr(self, "_perfil_nombre", "") or "").strip()
        if visible:
            return visible
        activo = perfil or self._perfil_solicitado
        if activo in perfiles_qwen.PERFILES_VISIBLES:
            return activo
        return "Modo Juego" if activo == perfiles_qwen.JUEGO else "Normal"

    def registrar_perfil(self, perfil: str | None, nombre: str | None = None) -> None:
        """Recibe el perfil que informa la API; el overlay corre en otro proceso."""
        visible = str(nombre or "").strip()
        if visible in perfiles_qwen.PERFILES_VISIBLES:
            self._perfil_nombre = visible
            self._perfil_solicitado = perfiles_qwen.PERFILES_VISIBLES[visible]
        elif perfil in (perfiles_qwen.TRABAJO, perfiles_qwen.JUEGO):
            self._perfil_solicitado = perfil
            self._perfil_nombre = ""
        else:
            return
        if self._root is not None:
            try:
                self._root.after(0, self._aplicar_perfil_ui)
            except Exception:
                pass

    def _aplicar_perfil_ui(self) -> None:
        """Aplica inmediatamente el cambio de perfil y estilo visual al dock y esfera."""
        en_juego = self._perfil_solicitado == perfiles_qwen.JUEGO
        texto = self._texto_perfil()
        if self._qt_dock is not None:
            try:
                self._qt_dock.set_perfil(texto, en_juego)
                if self._esfera_flotante is not None:
                    self._esfera_flotante.set_modo_juego(en_juego)
            except Exception:
                pass
        if hasattr(self, "_lbl_perfil") and self._lbl_perfil is not None:
            try:
                self._lbl_perfil.config(text=texto, fg=SUCCESS if en_juego else PURPLE_SOFT)
            except Exception:
                pass

    def _aplicar_config(self, cfg: dict[str, Any] | None = None) -> None:
        if cfg is not None:
            posicion_anterior = self.config.get("overlay_posicion", "top-center")
            self.config = dict(cfg)
            if self.config.get("overlay_posicion", "top-center") != posicion_anterior:
                self._posicion_contextual = None
                self._monitor_contextual = ""
            # El polling toma snapshots cada ~0.8 s. Si el usuario acaba de
            # mover el control, un snapshot viejo no debe rebobinar el valor:
            # se conserva el local durante unos segundos tras el guardado.
            if time.time() - getattr(self, "_volumen_guardado_en", 0.0) < 3.0:
                local = getattr(self, "_volumen_voz", None)
                if local is not None:
                    self.config["tts_volumen"] = local
            if time.time() - getattr(self, "_cfg_dock_guardada_en", 0.0) < 3.0:
                for k_loc, attr_loc in (
                    ("overlay_sensibilidad", "_sensibilidad_local"),
                    ("tts_velocidad", "_velocidad_local"),
                    ("overlay_dock_auto_ocultar", "_auto_ocultar_local"),
                ):
                    v_loc = getattr(self, attr_loc, None)
                    if v_loc is not None:
                        self.config[k_loc] = v_loc
        if (
            self._root is not None
            and self._ui_thread is not None
            and threading.current_thread() != self._ui_thread
        ):
            self._root.after(0, lambda: self._aplicar_config(None))
            return
        dock = self._dock
        if dock is None:
            return
        try:
            dock.attributes("-topmost", bool(self._cfg("overlay_siempre_visible", True)))
            self._dock_target_alpha = 1.0
            if self._qt_dock is not None:
                vol = int(self._cfg("tts_volumen", getattr(self, "_volumen_voz", 100)))
                self._volumen_voz = vol
                self._qt_dock.set_volumen(vol)
                if hasattr(self._qt_dock, "set_velocidad_voz"):
                    self._qt_dock.set_velocidad_voz(int(self._cfg("tts_velocidad", 0) or 0))
            elif hasattr(self, "_lbl_volumen_voz") and self._lbl_volumen_voz is not None:
                vol = int(self._cfg("tts_volumen", self._volumen_voz))
                if vol != self._volumen_voz:
                    self._volumen_voz = vol
                    ico = "🔇" if vol == 0 else ("🔉" if vol < 50 else "🔊")
                    self._lbl_volumen_voz.config(text=f"{ico} {vol}%")
        except Exception:
            pass

    def _guardar_volumen_async(self, nuevo: int) -> None:
        self._volumen_voz = nuevo
        self._volumen_guardado_en = time.time()
        if hasattr(self, "config") and isinstance(self.config, dict):
            self.config["tts_volumen"] = nuevo

        def _bg() -> None:
            token = self._token or self._cfg("auth_token", "") or _leer_token()
            guardado = _api_post(
                self._base, "/voz/volumen", token, {"volumen": nuevo}, timeout=5.0
            )
            if guardado is not None:
                self._volumen_guardado_en = time.time()

        threading.Thread(target=_bg, daemon=True, name="atenea-guardar-volumen").start()

    def _reproducir_audio_respuesta(self, audio_b64: str, msg: str) -> float:
        """Reproduce el WAV que devuelve /chat.

        La API ya entrega el audio atenuado con ``[voz].tts_volumen``, igual que
        el chat nativo y el panel. No se aplica aquí un segundo factor: eso
        doblaría la atenuación (50 % sonarían como 25 %). Devuelve la duración.
        """
        dur = max(3.0, min(90.0, len(msg) * 0.075))
        try:
            import io

            import sounddevice as sd
            import soundfile as sf

            # Detener cualquier audio previo antes de arrancar uno nuevo
            try:
                sd.stop()
            except Exception:
                pass
            try:
                import pygame
                if pygame.mixer.get_init():
                    pygame.mixer.stop()
                    pygame.mixer.music.stop()
            except Exception:
                pass

            data, sr = sf.read(io.BytesIO(base64.b64decode(audio_b64)))
            dur = float(len(data)) / float(sr)
            dev_out = str(self._cfg("dispositivo_salida", "") or "").strip()
            dev_idx = None
            if dev_out:
                try:
                    from app.desktop_app import resolver_dispositivo_audio

                    dev_idx = resolver_dispositivo_audio(dev_out, es_entrada=False)
                except Exception:
                    pass
            self.activar_voz(True, duracion=dur)
            from app.voz import tts_local

            factor_pre = max(0.05, float(getattr(self, "_volumen_voz", 100)) / 100.0)
            tts_local.fijar_volumen_vivo(int(getattr(self, "_volumen_voz", 100)))
            tts_local.reproducir_pcm_en_vivo(
                data,
                sr,
                device=dev_idx,
                factor_preaplicado=factor_pre,
                bloqueante=False,
            )
            return dur
        except Exception:
            try:
                import io

                import pygame

                if not pygame.mixer.get_init():
                    pygame.mixer.init()
                pygame.mixer.music.set_volume(1.0)
                pygame.mixer.music.load(io.BytesIO(base64.b64decode(audio_b64)))
                pygame.mixer.music.play()
                dur = max(2.5, min(15.0, len(msg) * 0.08))
                self.activar_voz(True, duracion=dur)
            except Exception:
                self.activar_voz(False)
            return dur

    def _posicion_actual(self) -> str:
        if self._posicion_contextual:
            return self._posicion_contextual
        pos = str(self._cfg("overlay_posicion", "top-center")).strip().lower()
        if pos not in {"top-center", "bottom-right", "bottom-center", "bottom-left"}:
            pos = "top-center"
        return pos

    def _toggle_dock_expandido(self) -> None:
        if (
            self._root is not None
            and self._ui_thread is not None
            and threading.current_thread() is not self._ui_thread
        ):
            self._root.after(0, self._toggle_dock_expandido)
            return

        self._dock_expandido = not self._dock_expandido
        if not self._dock_expandido:
            self._vision_expandido = False
            self._obs_expandido = False
            self._ajustes_expandido = False
            self._overlay_cfg_expandido = False
            if self._qt_dock is not None:
                self._qt_dock.mostrar_subpanel(False, False, ajustes=False, overlay_cfg=False)
        if self._qt_dock is not None:
            self._qt_dock.set_compacto(not self._dock_expandido)
            if self._dock_expandido:
                self._qt_dock.mostrar_subpanel(
                    self._vision_expandido,
                    self._obs_expandido,
                    ajustes=self._ajustes_expandido,
                    overlay_cfg=self._overlay_cfg_expandido,
                )
        self._target_visible = True
        self._ultimo_tiempo_dentro = time.time()
        if self._dock is not None:
            self._dock.deiconify()
            self._dock.lift()
            self._animar_hacia(True)
        if self._dock_expandido:
            self._iniciar_adaptacion_ocr()

    def _cargar_tema_dock(self) -> str:
        try:
            ruta = Path(os.environ.get("LOCALAPPDATA", "")) / "Atenea" / "dock_tema.txt"
            if ruta.is_file():
                val = ruta.read_text(encoding="utf-8").strip().lower()
                if val in {"negro", "morado"}:
                    return val
        except Exception:
            pass
        return "negro"

    def _guardar_tema_dock(self, tema: str) -> None:
        t = "morado" if str(tema).strip().lower() == "morado" else "negro"
        self._tema_dock = t
        try:
            ruta = Path(os.environ.get("LOCALAPPDATA", "")) / "Atenea" / "dock_tema.txt"
            ruta.parent.mkdir(parents=True, exist_ok=True)
            ruta.write_text(t, encoding="utf-8")
        except Exception:
            pass

    def _cargar_transparencia_dock(self) -> int:
        try:
            ruta = Path(os.environ.get("LOCALAPPDATA", "")) / "Atenea" / "dock_transparente.txt"
            if ruta.is_file():
                raw = ruta.read_text(encoding="utf-8").strip().lower()
                if raw in {"true", "si", "on"}:
                    return 45
                if raw in {"false", "no", "off", ""}:
                    return 0
                val = int(raw)
                if val == 1:
                    return 45
                return max(0, min(100, val))
        except Exception:
            pass
        return 0

    def _fijar_transparencia_dock(self, nivel: int) -> None:
        val = max(0, min(100, int(nivel)))
        self._transparencia_dock = val
        try:
            ruta = Path(os.environ.get("LOCALAPPDATA", "")) / "Atenea" / "dock_transparente.txt"
            ruta.parent.mkdir(parents=True, exist_ok=True)
            ruta.write_text(str(val), encoding="utf-8")
        except Exception:
            pass

    def _fijar_sensibilidad_borde(self, px_val: int) -> None:
        s = max(2, min(16, int(px_val)))
        self._sensibilidad_local = s
        self._cfg_dock_guardada_en = time.time()
        if isinstance(self.config, dict):
            self.config["overlay_sensibilidad"] = s

        def _bg() -> None:
            token = self._token or self._cfg("auth_token", "") or _leer_token()
            if token:
                ok = _api_post(
                    self._base,
                    "/configuracion/voz",
                    token,
                    {"overlay_sensibilidad": s, "confirmar": True},
                    timeout=5.0,
                )
                if ok is not None:
                    self._cfg_dock_guardada_en = time.time()

        threading.Thread(target=_bg, daemon=True, name="atenea-guardar-sens").start()

    def _fijar_auto_ocultar_dock(self, activo: bool) -> None:
        val = bool(activo)
        self._auto_ocultar_local = val
        self._cfg_dock_guardada_en = time.time()
        if isinstance(self.config, dict):
            self.config["overlay_dock_auto_ocultar"] = val

        def _bg() -> None:
            token = self._token or self._cfg("auth_token", "") or _leer_token()
            if token:
                ok = _api_post(
                    self._base,
                    "/configuracion/voz",
                    token,
                    {"overlay_dock_auto_ocultar": val, "confirmar": True},
                    timeout=5.0,
                )
                if ok is not None:
                    self._cfg_dock_guardada_en = time.time()

        threading.Thread(target=_bg, daemon=True, name="atenea-guardar-auto-ocultar").start()

    def _fijar_volumen_voz(self, nuevo: int) -> None:
        val = max(0, min(100, int(nuevo)))
        self._volumen_voz = val
        self._volumen_guardado_en = time.time()
        if isinstance(self.config, dict):
            self.config["tts_volumen"] = val
        # Aplicar EN VIVO al instante (0 ms) al audio que esté sonando ahora mismo
        try:
            from app.voz import tts_local

            tts_local.fijar_volumen_vivo(val)
        except Exception:
            pass
        if self._vol_debounce_timer is not None:
            try:
                self._vol_debounce_timer.cancel()
            except Exception:
                pass
        timer = threading.Timer(0.06, lambda v=val: self._guardar_volumen_async(v))
        timer.daemon = True
        self._vol_debounce_timer = timer
        timer.start()

    def _fijar_velocidad_voz(self, vel: int) -> None:
        v = max(-5, min(5, int(vel)))
        self._velocidad_local = v
        self._cfg_dock_guardada_en = time.time()
        if isinstance(self.config, dict):
            self.config["tts_velocidad"] = v

        def _bg() -> None:
            token = self._token or self._cfg("auth_token", "") or _leer_token()
            if token:
                ok = _api_post(
                    self._base,
                    "/configuracion/voz",
                    token,
                    {"tts_velocidad": v, "confirmar": True},
                    timeout=5.0,
                )
                if ok is not None:
                    self._cfg_dock_guardada_en = time.time()

        threading.Thread(target=_bg, daemon=True, name="atenea-guardar-vel").start()

    def _toggle_modo_juego_desde_dock(self) -> None:
        en_juego_actual = self._perfil_solicitado == perfiles_qwen.JUEGO
        nuevo = perfiles_qwen.TRABAJO if en_juego_actual else perfiles_qwen.JUEGO
        self._perfil_solicitado = nuevo

        def _bg() -> None:
            try:
                if nuevo == perfiles_qwen.JUEGO:
                    from app.voz import tts_local

                    tts_local.liberar_vram()
                perfiles_qwen.aplicar(nuevo, forzar=True, motivo="dock_rapido")
            except Exception:
                pass

        threading.Thread(target=_bg, daemon=True, name="atenea-dock-perfil").start()

    def _toggle_ajustes_panel(self) -> None:
        self._dock_expandido = True
        self._ultimo_tiempo_dentro = time.time()
        self._target_visible = True
        self._ajustes_expandido = not self._ajustes_expandido
        if self._ajustes_expandido:
            self._vision_expandido = False
            self._obs_expandido = False
            self._overlay_cfg_expandido = False
        if self._qt_dock is not None:
            self._qt_dock.set_compacto(False)
            self._qt_dock.mostrar_subpanel(
                self._vision_expandido,
                self._obs_expandido,
                ajustes=self._ajustes_expandido,
                overlay_cfg=self._overlay_cfg_expandido,
            )
        if self._dock is not None:
            self._dock.deiconify()
            self._dock.lift()
            self._animar_hacia(True)

    def _toggle_overlay_cfg_panel(self) -> None:
        self._dock_expandido = True
        self._ultimo_tiempo_dentro = time.time()
        self._target_visible = True
        self._overlay_cfg_expandido = not self._overlay_cfg_expandido
        if self._overlay_cfg_expandido:
            self._vision_expandido = False
            self._obs_expandido = False
            self._ajustes_expandido = False
        if self._qt_dock is not None:
            self._qt_dock.set_compacto(False)
            self._qt_dock.mostrar_subpanel(
                self._vision_expandido,
                self._obs_expandido,
                ajustes=self._ajustes_expandido,
                overlay_cfg=self._overlay_cfg_expandido,
            )
        if self._dock is not None:
            self._dock.deiconify()
            self._dock.lift()
            self._animar_hacia(True)

    def _tamano_dock_objetivo(self, sw: int, pos: str) -> tuple[int, int]:
        extra_call = 46 if self._llamada_entrante is not None else 0
        compacto = self._qt_dock is not None and not self._dock_expandido
        if compacto:
            return max(260, min(420 if extra_call else 370, sw - 24)), self._base_height + extra_call
        if self._vision_expandido:
            return max(380, min(540, sw - 24)), self._vision_height + extra_call
        if self._obs_expandido:
            return max(380, min(520, sw - 24)), self._obs_height + extra_call
        if self._ajustes_expandido:
            return max(360, min(472, sw - 24)), self._ajustes_height + extra_call
        if self._overlay_cfg_expandido:
            return max(360, min(472, sw - 24)), self._overlay_cfg_height + extra_call
        return max(360, min(472, sw - 24)), self._expanded_height + extra_call

    def _accion_llamada_desde_dock(self, accion: str) -> None:
        self._llamada_entrante = None
        if self._qt_dock is not None:
            self._qt_dock.set_llamada_entrante(None)

        def _bg() -> None:
            token = self._token or self._cfg("auth_token", "") or _leer_token()
            if token:
                _api_post(self._base, "/dispositivos/llamada", token, {"accion": accion}, timeout=5.0)

        threading.Thread(target=_bg, daemon=True, name="atenea-dock-llamada").start()

    def _sondear_llamada_desklink(self) -> None:
        ahora = time.time()
        if ahora - getattr(self, "_ultimo_poll_llamada", 0.0) < 2.5:
            return
        self._ultimo_poll_llamada = ahora

        def _bg() -> None:
            token = self._token or self._cfg("auth_token", "") or _leer_token()
            if not token:
                return
            est = _api_get(self._base, "/dispositivos/estado", token, timeout=1.5)
            if not isinstance(est, dict):
                return
            llamada = est.get("llamada_activa") if isinstance(est.get("llamada_activa"), dict) else None
            anterior = self._llamada_entrante
            if (llamada or {}).get("id") == (anterior or {}).get("id"):
                return
            self._llamada_entrante = llamada

            def _aplicar() -> None:
                if self._qt_dock is not None:
                    self._qt_dock.set_llamada_entrante(llamada)
                if llamada is not None:
                    self._ultimo_tiempo_dentro = time.time()
                    self._mostrar_dock()
                    self._animar_hacia(True)

            if self._root is not None:
                try:
                    self._root.after(0, _aplicar)
                except Exception:
                    pass

        threading.Thread(target=_bg, daemon=True, name="atenea-poll-llamada").start()

    def _iniciar_adaptacion_ocr(self) -> None:
        """Ajusta arriba/abajo solo en el monitor que el usuario compartió explícitamente."""
        if (
            self._ocr_layout_en_vuelo
            or (
                self._ocr_layout_ultimo > 0
                and time.monotonic() - self._ocr_layout_ultimo < 8.0
            )
            or self._cfg("vision_pantalla_habilitada", False) is not True
        ):
            return

        px, py = _obtener_cursor_ui()
        _left, _top, _sw, _sh, device_qt = _obtener_pantalla_bajo_cursor(
            self._root, (px, py)
        )
        device_qt = _normalizar_dispositivo_monitor(device_qt)
        if not device_qt:
            return

        try:
            from app.voz import vision_local

            visibles = vision_local.cargar_monitores_visibles()
            monitores = vision_local.obtener_dispositivos_monitores()
        except Exception:
            logging.getLogger(__name__).debug(
                "No se pudo consultar la selección de monitores para el OCR contextual",
                exc_info=True,
            )
            return
        indice = next(
            (
                i
                for i, monitor in enumerate(monitores)
                if _normalizar_dispositivo_monitor(monitor.get("device", ""))
                == device_qt
            ),
            None,
        )
        if indice is None or indice not in visibles:
            return

        monitor = monitores[indice]
        bbox_monitor = (
            int(monitor["left"]),
            int(monitor["top"]),
            int(monitor["right"]),
            int(monitor["bottom"]),
        )
        posicion = self._posicion_actual()
        ancho = max(240, min(900, bbox_monitor[2] - bbox_monitor[0] - 32))
        self._ocr_layout_en_vuelo = True
        self._ocr_layout_ultimo = time.monotonic()

        def analizar() -> None:
            elegida = None
            try:
                from app.voz import ocr_local

                if ocr_local.disponible():
                    elegida = _elegir_ancla_ocr(
                        bbox_monitor,
                        posicion,
                        ancho,
                        168,
                        ocr_local.extraer_texto_region,
                    )
            except Exception:
                logging.getLogger(__name__).debug(
                    "No se pudo ejecutar el OCR contextual local", exc_info=True
                )
            finally:
                def aplicar() -> None:
                    self._ocr_layout_en_vuelo = False
                    _px, _py = _obtener_cursor_ui()
                    _l, _t, _w, _h, device_actual = _obtener_pantalla_bajo_cursor(
                        self._root, (_px, _py)
                    )
                    if (
                        elegida
                        and self._dock_expandido
                        and _normalizar_dispositivo_monitor(device_actual)
                        == device_qt
                    ):
                        self._posicion_contextual = elegida
                        self._monitor_contextual = device_qt
                        if self._dock is not None:
                            self._posicionar_dock(self._dock, oculto=False)

                if self._root is not None:
                    self._root.after(0, aplicar)

        threading.Thread(
            target=analizar, name="atenea-overlay-contexto-ocr", daemon=True
        ).start()

    def _posicionar_dock(self, dock: Any, oculto: bool = False) -> tuple[int, int, int, int]:
        px, py = _obtener_cursor_ui()
        left, top, sw, sh, _device = _obtener_pantalla_bajo_cursor(
            self._root, (px, py)
        )
        device_key = _normalizar_dispositivo_monitor(_device)
        self._monitor_activo = (left, top, sw, sh, device_key)
        pos = self._posicion_actual()
        w, h = self._tamano_dock_objetivo(sw, pos)
        x, y, w, h = _geometria_dock(
            (left, top, sw, sh), pos, w, h, oculto=oculto
        )

        try:
            dock.geometry(f"{w}x{h}+{x}+{y}")
        except Exception:
            pass
        self._cur_x = x
        self._cur_y = y
        self._cur_w = w
        self._cur_h = h
        return x, y, w, h

    def _mostrar_dock(self) -> None:
        if self._root is not None and self._ui_thread is not None and threading.current_thread() != self._ui_thread:
            try:
                self._root.after(0, self._mostrar_dock)
                return
            except Exception:
                pass
        if self._target_visible:
            return
        self._target_visible = True
        if self._qt_dock is not None:
            self._qt_dock.set_compacto(not self._dock_expandido)
        self._animar_hacia(True)

    def _ocultar_dock(self, *args: Any, **kwargs: Any) -> None:
        if self._root is not None and self._ui_thread is not None and threading.current_thread() != self._ui_thread:
            try:
                self._root.after(0, self._ocultar_dock)
                return
            except Exception:
                pass
        if not self._target_visible:
            return
        if self._dock_expandido and not self._vision_lectura_oculta:
            self._dock_expandido = False
            if self._vision_expandido or self._obs_expandido or self._ajustes_expandido or self._overlay_cfg_expandido:
                self._vision_expandido = False
                self._obs_expandido = False
                self._ajustes_expandido = False
                self._overlay_cfg_expandido = False
                if self._qt_dock is not None:
                    self._qt_dock.mostrar_subpanel(False, False, ajustes=False, overlay_cfg=False)
        else:
            self._dock_expandido = False
        if self._qt_dock is not None:
            self._qt_dock.set_compacto(True)
        self._target_visible = False
        self._animar_hacia(False)

    def _animar_hacia(self, mostrar: bool) -> None:
        dock = self._dock
        if dock is None or self._root is None:
            return
        self._anim_id += 1
        my_id = self._anim_id

        px, py = _obtener_cursor_ui()
        left, top, sw, sh, _device = _obtener_pantalla_bajo_cursor(
            self._root, (px, py)
        )
        pos = self._posicion_actual()
        w_obj, h_obj = self._tamano_dock_objetivo(sw, pos)
        target_x, target_y, target_w, target_h = _geometria_dock(
            (left, top, sw, sh), pos, w_obj, h_obj, oculto=not mostrar
        )

        if mostrar and not self._dock_visible:
            start_x, start_y, start_w, start_h = _geometria_dock(
                (left, top, sw, sh), pos, target_w, target_h, oculto=True
            )
        else:
            start_x = int(getattr(self, "_cur_x", target_x))
            start_y = int(self._cur_y)
            start_w = max(120, int(getattr(self, "_cur_w", target_w)))
            start_h = max(36, int(getattr(self, "_cur_h", target_h)))
        try:
            start_a = float(dock.attributes("-alpha") or 0.0)
        except Exception:
            start_a = 0.0
        target_a = float(self._dock_target_alpha) if mostrar else 0.0

        if mostrar:
            try:
                dock.deiconify()
                dock.lift()
            except Exception:
                pass

        # Curva fluida estilo Bloom (cubic-bezier(0.16, 1, 0.3, 1) -> ease-out quartic, 210 ms @ 60fps)
        duration = 210.0 if mostrar else 170.0
        t0 = time.time()

        def step() -> None:
            if my_id != self._anim_id or self._dock is None or self._root is None:
                return
            elapsed = (time.time() - t0) * 1000.0
            p = max(0.0, min(1.0, elapsed / duration))
            e = 1.0 - ((1.0 - p) ** 4)
            cur_x = int(round(start_x + (target_x - start_x) * e))
            cur_y = int(round(start_y + (target_y - start_y) * e))
            cur_w = int(round(start_w + (target_w - start_w) * e))
            cur_h = int(round(start_h + (target_h - start_h) * e))
            cur_a = start_a + (target_a - start_a) * e
            self._cur_x = cur_x
            self._cur_y = cur_y
            self._cur_w = cur_w
            self._cur_h = cur_h
            try:
                self._dock.geometry(f"{cur_w}x{cur_h}+{cur_x}+{cur_y}")
                self._dock.attributes("-alpha", max(0.0, min(1.0, cur_a)))
            except Exception:
                return
            if p < 1.0:
                try:
                    self._dock.after(16, step)
                except Exception:
                    pass
                return
            self._cur_x = target_x
            self._cur_y = target_y
            self._cur_w = target_w
            self._cur_h = target_h
            self._dock_visible = mostrar
            if not mostrar:
                try:
                    self._dock.withdraw()
                except Exception:
                    pass

        step()

    def activar_voz(self, activo: bool, duracion: float = 3.5) -> None:
        self._voz_activa = activo
        if activo:
            self._fin_voz_activa = time.time() + duracion
        else:
            self._fin_voz_activa = 0.0
        # El sondeo de /voz/overlay llama desde su propio hilo. Tkinter no es
        # thread-safe: tocar un widget desde ahí congelaba el dock en cuanto
        # había voz activa. Todo cambio visual se encola en el hilo de la UI.
        if (
            self._root is not None
            and self._ui_thread is not None
            and threading.current_thread() is not self._ui_thread
        ):
            self._root.after(
                0, lambda a=activo, d=duracion: self.activar_voz(a, d)
            )
            return
        if self._qt_dock is not None and self._root is not None:
            grab = bool(self._grabando_voz)
            habla = bool(activo) or bool(getattr(self, "_hablando_api", False))

            def _sync_voz_qt() -> None:
                if self._qt_dock is not None:
                    self._qt_dock.set_voz_activa(habla, grab)
                if self._esfera_flotante is not None:
                    self._esfera_flotante.set_escuchando(grab)
                    self._esfera_flotante.set_hablando(habla and not grab)

            _sync_voz_qt()
            return
        if self._status_dot is not None:
            try:
                self._status_dot.config(fg="#35D07F" if activo else PURPLE)
            except Exception:
                pass

    def _es_juego_o_cursor_capturado(self) -> bool:
        """Detecta si un juego está activo o el cursor está capturado/restringido en pantalla."""
        if sys.platform != "win32":
            return False
        try:
            import ctypes

            user32 = ctypes.windll.user32
            # 1. Comprobar si el cursor está restringido (mouse clip de FPS/juegos 3D)
            class RECT(ctypes.Structure):
                _fields_ = [
                    ("left", ctypes.c_long),
                    ("top", ctypes.c_long),
                    ("right", ctypes.c_long),
                    ("bottom", ctypes.c_long),
                ]

            clip = RECT()
            if user32.GetClipCursor(ctypes.byref(clip)):
                ancho = clip.right - clip.left
                alto = clip.bottom - clip.top
                if 0 < ancho < 500 or 0 < alto < 300:
                    return True

            # 2. Comprobar si la ventana activa en primer plano es un juego
            hwnd = user32.GetForegroundWindow()
            if hwnd:
                pid = ctypes.c_ulong()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value:
                    try:
                        import psutil

                        proc_nombre = psutil.Process(pid.value).name().lower()
                        juegos_comunes = {
                            "valorant.exe", "cs2.exe", "csgo.exe", "league of legends.exe",
                            "leagueclient.exe", "fortniteclient-win64-shipping.exe", "dota2.exe",
                            "apex.exe", "r5apex.exe", "overwatch.exe", "gta5.exe", "minecraft.exe",
                            "javaw.exe", "rocketleague.exe", "pubg.exe", "destiny2.exe",
                        }
                        procesos_cfg = {p.lower() for p in self._cfg("procesos_juegos", [])}
                        if proc_nombre in juegos_comunes or proc_nombre in procesos_cfg:
                            return True
                    except Exception:
                        pass
        except Exception:
            pass
        return False

    def _activar_lectura_pantalla(self) -> None:
        """Aparta el dock mientras Atenea mira la pantalla; vuelve con el puntero."""
        self._vision_lectura_oculta = True
        self._ultimo_tiempo_dentro = 0.0
        self._ocultar_dock()

    def _toggle_vision(self, auto: bool = False) -> None:
        """Expande o colapsa el panel de selección de monitores y actualiza visibilidad.

        Con ``auto=True`` Atenea activó la visión por una orden de voz: el
        usuario no está en el overlay, así que se oculta en lugar de quedarse
        arriba tapando la pantalla que acaba de compartir.
        """
        self._vision_expandido = not self._vision_expandido
        self._vision_lectura_oculta = bool(auto and self._vision_expandido)
        if not auto:
            self._dock_expandido = True
            self._ultimo_tiempo_dentro = time.time()
            self._target_visible = True
            if self._qt_dock is not None:
                self._qt_dock.set_compacto(False)
        if self._vision_expandido and (self._obs_expandido or self._ajustes_expandido or self._overlay_cfg_expandido):
            self._obs_expandido = False
            self._ajustes_expandido = False
            self._overlay_cfg_expandido = False
            if self._obs_subframe is not None:
                self._obs_subframe.pack_forget()

        if self._qt_dock is not None:
            self._qt_dock.mostrar_subpanel(
                self._vision_expandido,
                self._obs_expandido,
                ajustes=self._ajustes_expandido,
                overlay_cfg=self._overlay_cfg_expandido,
            )
            if self._vision_expandido:
                self._actualizar_ui_monitores()
            if self._dock is not None and not auto:
                self._animar_hacia(True)
        elif self._vision_subframe is not None:
            if self._vision_expandido:
                self._vision_subframe.pack(fill="x", pady=(6, 2))
                self._actualizar_ui_monitores()
            else:
                self._vision_subframe.pack_forget()

        if self._dock is not None:
            oculto = self._vision_lectura_oculta or not self._dock_visible
            self._posicionar_dock(self._dock, oculto=oculto)

        self._actualizar_boton_vision()
        if self._vision_lectura_oculta:
            self._activar_lectura_pantalla()

    def _actualizar_boton_vision(self) -> None:
        if self._qt_dock is None and self._btn_vision is None:
            return
        try:
            from app.voz import vision_local
            visibles = vision_local.cargar_monitores_visibles()
            total = len(vision_local.obtener_telemetria().get("monitores", [])) or 3
            # Abrir el panel de visión NO es permiso para mirar: solo cuenta
            # un monitor en verde. Evita describir pantallas sin autorización.
            self._vision_activa = bool(visibles)

            if self._qt_dock is not None:
                self._qt_dock.actualizar_boton_vision(len(visibles), total, self._vision_expandido)
            elif self._btn_vision is not None and hasattr(self._btn_vision, "config"):
                if visibles:
                    self._btn_vision.config(
                        text=f"👁️ Visión: {len(visibles)}/{total}",
                        bg="#059669",
                        fg="#FFFFFF",
                    )
                elif self._vision_expandido:
                    self._btn_vision.config(
                        text="👁️ Visión: Monitores",
                        bg="#B45309",
                        fg="#FEF3C7",
                    )
                else:
                    self._btn_vision.config(
                        text="👁️ Visión: OFF",
                        bg="#7F1D1D" if self._vision_expandido else BG_CARD,
                        fg="#FECACA" if self._vision_expandido else TEXT_MUTED,
                    )
        except Exception:
            pass

    def _actualizar_ui_monitores(self) -> None:
        if self._qt_dock is None and self._mon_cards_frame is None:
            return
        try:
            from app.voz import vision_local
            tel = vision_local.obtener_telemetria()
            monitores = tel.get("monitores", [])
            visibles = vision_local.cargar_monitores_visibles()
        except Exception:
            monitores = []
            visibles = set()

        if self._qt_dock is not None:
            self._qt_dock.actualizar_monitores(monitores, visibles)
            self._actualizar_boton_vision()
            return

        for w in self._mon_cards_frame.winfo_children():
            try:
                w.destroy()
            except Exception:
                pass
        self._mon_card_btns.clear()

        total = len(monitores) or 3
        activos_cnt = len([i for i in range(total) if i in visibles])

        if self._lbl_vision_resumen is not None:
            if activos_cnt == 0:
                self._lbl_vision_resumen.config(
                    text="🔴 Todos en ROJO (Atenea no ve nada · Privado)",
                    fg="#EF4444",
                )
            else:
                self._lbl_vision_resumen.config(
                    text=f"🟢 {activos_cnt}/{total} Monitores en VERDE (Atenea viendo en vivo)",
                    fg="#34D399",
                )

        posiciones = (
            ["Izquierdo", "Principal", "Derecho"]
            if total == 3
            else (["Principal", "Secundario"] if total == 2 else ["Principal"])
        )

        for idx in range(total):
            m = monitores[idx] if idx < len(monitores) else {"ancho": 1920, "alto": 1080}
            _pos = posiciones[idx] if idx < len(posiciones) else f"Monitor {idx + 1}"
            _ancho = m.get("ancho", 0)
            _alto = m.get("alto", 0)
            esta_activo = idx in visibles

            bg_color = "#059669" if esta_activo else "#7F1D1D"
            fg_color = "#FFFFFF" if esta_activo else "#FECACA"
            hover_color = "#10B981" if esta_activo else "#991B1B"
            icono = "👁️" if esta_activo else "🔒"
            estado_txt = "VERDE (Activo)" if esta_activo else "ROJO (Oculto)"

            nombre_mon = str(m.get("nombre") or "").strip() or f"Monitor {idx + 1}"

            btn_mon = tk.Button(
                self._mon_cards_frame,
                text=f"{icono} {nombre_mon}\n[{estado_txt}]",
                command=lambda i=idx: self._toggle_monitor_click(i),
                bg=bg_color,
                fg=fg_color,
                activebackground=hover_color,
                activeforeground="#FFFFFF",
                relief="flat",
                bd=0,
                padx=8,
                pady=4,
                cursor="hand2",
                font=("Segoe UI", 8, "bold"),
            )
            btn_mon.pack(side="left", fill="both", expand=True, padx=3)
            self._mon_card_btns.append(btn_mon)

        self._actualizar_boton_vision()

    def _toggle_monitor_click(self, idx: int) -> None:
        try:
            from app.voz import vision_local
            ahora_activo = vision_local.toggle_monitor_visible(idx)
            self._actualizar_ui_monitores()
            if ahora_activo:
                self.mostrar(f"👁️ Monitor {idx + 1} puesto en VERDE (Atenea ahora lo ve)", color="#34D399")
            else:
                self.mostrar(f"🔒 Monitor {idx + 1} puesto en ROJO (Oculto para Atenea)", color="#EF4444")
        except Exception as exc:
            self.mostrar(f"Error: {exc}", color="#EF6262")

    def _activar_todos_monitores(self) -> None:
        try:
            from app.voz import vision_local
            total = len(vision_local.obtener_telemetria().get("monitores", [])) or 3
            vision_local.fijar_monitores_visibles(list(range(total)))
            self._actualizar_ui_monitores()
            self.mostrar("👁️ Todos los monitores en VERDE (Atenea ve todo en vivo)", color="#34D399")
        except Exception as exc:
            self.mostrar(f"Error: {exc}", color="#EF6262")

    def _bloquear_todos_monitores(self) -> None:
        try:
            from app.voz import vision_local
            vision_local.fijar_monitores_visibles([])
            self._actualizar_ui_monitores()
            self.mostrar("🔒 Todos los monitores en ROJO (Privacidad total)", color="#EF4444")
        except Exception as exc:
            self.mostrar(f"Error: {exc}", color="#EF6262")

    def _comentar_partida_directo(self) -> None:
        """Captura pantalla en vivo de los monitores activos en verde y pide a Atenea comentar."""
        try:
            from app.voz import vision_local
            visibles = vision_local.cargar_monitores_visibles()
            if not visibles:
                self.mostrar("⚠️ Activa al menos un monitor (en verde) para que Atenea lo vea", color="#F2B84B")
                if not self._vision_expandido:
                    self._toggle_vision()
                return
        except Exception:
            pass

        self._activar_lectura_pantalla()
        self.mostrar("👁️ Capturando y analizando tus pantallas en vivo...", color="#34D399")

        def _hilo_comentar() -> None:
            token = self._token or _leer_token()
            try:
                from app.voz import vision_local
                b64 = vision_local.capturar_b64(self.config.get("voz", {}))
                ctx_pantallas = vision_local.obtener_contexto_pantallas(
                    pregunta_usuario="Comenta lo que ves en las pantallas o lo que estoy haciendo",
                    b64=b64,
                )
                pid = f"pv{uuid.uuid4().hex[:10]}"
                payload = {
                    "texto": f"{ctx_pantallas}\n\nComenta lo que ves en las pantallas que te estoy compartiendo o lo que estoy haciendo con tu personalidad amigable, gamer y atenta.",
                    "origen_voz": True,
                    "progreso_id": pid,
                }
                if b64:
                    payload["imagenes"] = [f"data:image/jpeg;base64,{b64}"]
                res = _api_post(self._base, "/chat", token, payload, timeout=120.0)
                msg = res.get("mensaje") or "No pude analizar las pantallas." if res else "Atenea tardó en responder."
                self._animar_subtitulo("✨ Atenea: ", f'"{msg}"', color="#C4B5FD", velocidad_ms=16)
            except Exception as exc:
                self.mostrar(f"Error al analizar pantallas: {exc}", color="#EF6262")

        threading.Thread(target=_hilo_comentar, daemon=True, name="atenea-comentar-pantallas").start()

    def _toggle_modo_stream(self) -> None:
        """Alterna entre Modo Captura Manual y Modo Transmisión En Vivo adaptativo."""
        self._vision_modo_en_vivo = not getattr(self, "_vision_modo_en_vivo", False)
        if self._qt_dock is not None:
            self._qt_dock.actualizar_modo_stream(self._vision_modo_en_vivo)
        if self._vision_modo_en_vivo:
            self._activar_lectura_pantalla()
            if self._btn_modo_stream is not None:
                self._btn_modo_stream.config(
                    text="🔴 Modo: En Vivo",
                    bg="#B91C1C",
                    fg="#FFFFFF",
                    activebackground="#DC2626",
                )
            self.mostrar("Transmisión en vivo activada: Atenea ve tus pantallas", color="#34D399")
            self._iniciar_bucle_stream_en_vivo()
        else:
            if self._btn_modo_stream is not None:
                self._btn_modo_stream.config(
                    text="📸 Modo: Captura",
                    bg="#1E1B2E",
                    fg="#A78BFA",
                    activebackground=PURPLE,
                )
            self.mostrar("Modo Captura Manual activado", color="#C4B5FD")

    def _iniciar_bucle_stream_en_vivo(self) -> None:
        """Vigila en CPU (0% GPU) los monitores en verde y reacciona a buenas jugadas o momentos clave."""
        if getattr(self, "_hilo_stream_activo", False):
            return
        self._hilo_stream_activo = True

        def _bucle() -> None:
            from app.voz import vision_local

            ultimo_comentario = 0.0
            tick = 0
            while getattr(self, "_vision_modo_en_vivo", False) and not self._stop.is_set():
                try:
                    tick += 1
                    visibles = vision_local.cargar_monitores_visibles()
                    if visibles:
                        evento = vision_local.detectar_evento_en_vivo(
                            self.config.get("voz", {}),
                            revisar_ocr=(tick % 2 == 0),
                        )
                        if not evento:
                            # Aprovecha el mismo fotograma para un comentario
                            # espontáneo cuando no hay una jugada que reaccionar.
                            self._quizas_comentar_pantalla()
                        ahora = time.time()
                        cooldown = (
                            45.0
                            if evento and evento.get("tipo") in {"buena_jugada", "derrota"}
                            else 75.0
                        )
                        if (
                            evento
                            and (ahora - ultimo_comentario) >= cooldown
                            and not getattr(self, "_grabando_ptt", False)
                            and not self._voz_ocupada()
                        ):
                            ultimo_comentario = ahora
                            self._reaccionar_evento_en_vivo(evento)
                except Exception:
                    pass
                time.sleep(3.0)
            self._hilo_stream_activo = False

        threading.Thread(target=_bucle, daemon=True, name="atenea-stream-en-vivo").start()

    def _reaccionar_evento_en_vivo(self, evento: dict[str, Any]) -> None:
        """Envía una reacción gamer espontánea y corta al overlay cuando ocurre una jugada o momento clave."""
        token = self._token or _leer_token()
        tipo = str(evento.get("tipo") or "cambio_escena")
        etiqueta = str(evento.get("etiqueta") or "")
        b64 = str(evento.get("b64") or "")
        if not b64:
            return

        if tipo == "buena_jugada":
            indicacion = (
                f"Acaba de ocurrir una gran jugada o victoria en pantalla ({etiqueta}). "
                "¡Felicita a Israel con emoción genuina y energía gamer en 1 o 2 frases cortas!"
            )
        elif tipo == "derrota":
            indicacion = (
                f"Acaba de pasar un momento duro o derrota en pantalla ({etiqueta}). "
                "Reacciona con complicidad, buen humor o ánimo en 1 o 2 frases cortas."
            )
        else:
            indicacion = (
                "Hubo un cambio interesante en lo que Israel está jugando o viendo. "
                "Haz un comentario espontáneo y cercano de 1 o 2 frases sobre la escena o jugada."
            )

        prompt = (
            "[ESTADO VISUAL EN TIEMPO REAL — REACCIÓN ESPONTÁNEA]:\n"
            f"{indicacion}\n"
            "REGLAS: NO describas el navegador, ni el monitor, ni digas 'veo Twitch en Edge', ni leas la interfaz ni el chat. "
            "Habla directo sobre lo que pasa en el juego o video como una amiga sentada a su lado. "
            "Puedes iniciar con `[emocion: alegre]`, `[emocion: sorpresa]`, `[emocion: orgullosa]` o `[emocion: tierna]` "
            "y usar `[laugh]`, `[chuckle]` o `[sigh]` si queda natural (solo la voz las escucha; del chat se filtran)."
        )
        imagenes_ev = [f"data:image/jpeg;base64,{b64}"]
        b64_ant = str(evento.get("b64_anterior") or "")
        if b64_ant and tipo in {"buena_jugada", "derrota"}:
            imagenes_ev.insert(0, f"data:image/jpeg;base64,{b64_ant}")

        pid = f"live{uuid.uuid4().hex[:10]}"
        payload: dict[str, Any] = {
            "texto": prompt,
            "origen_voz": True,
            "progreso_id": pid,
            "imagenes": imagenes_ev,
        }
        try:
            res = _api_post(self._base, "/chat", token, payload, timeout=45.0)
            msg = str((res or {}).get("mensaje") or "").strip()
            if msg:
                self._animar_subtitulo("⚡ Atenea: ", msg, color="#34D399", velocidad_ms=16)
            audio = str((res or {}).get("audio_b64") or "")
            if audio:
                # /chat devuelve el WAV listo; sin esto la reacción solo se veía.
                threading.Thread(
                    target=self._reproducir_audio_respuesta,
                    args=(audio, msg),
                    daemon=True,
                    name="atenea-voz-evento",
                ).start()
        except Exception:
            pass

    def _hablar_con_seguidores_lg(self) -> None:
        """Captura el chat en el monitor LG y pide a Atenea saludar y conversar con los seguidores."""
        self.mostrar("💬 Leyendo el chat de tus seguidores en la pantalla LG...", color="#38BDF8")

        def _hilo() -> None:
            token = self._token or _leer_token()
            try:
                from app.voz import vision_local
                datos_lg = vision_local.capturar_chat_pantalla_lg()
                lineas_ocr = datos_lg.get("lineas_ocr", [])
                texto_chat = "\n".join(f"- {l}" for l in lineas_ocr[:15]) if lineas_ocr else "No se detectó texto claro en la pantalla LG en este instante."
                b64_lg = datos_lg.get("b64")

                prompt = (
                    f"[CHAT DE SEGUIDORES EN LA PANTALLA LG]:\n"
                    f"Mensajes visibles en pantalla:\n{texto_chat}\n\n"
                    f"Comenta el chat con tu estilo amigable, saluda a los seguidores y cotorrea con ellos sobre el directo."
                )
                pid = f"lg{uuid.uuid4().hex[:10]}"
                payload: dict[str, Any] = {
                    "texto": prompt,
                    "origen_voz": True,
                    "progreso_id": pid,
                    "es_chat_seguidores": True,
                }
                if b64_lg:
                    payload["imagenes"] = [f"data:image/jpeg;base64,{b64_lg}"]
                res = _api_post(self._base, "/chat", token, payload, timeout=60.0)
                msg = res.get("mensaje") or "¡Un saludo a todos los seguidores en el stream!" if res else "Atenea tardó en responder."
                self._animar_subtitulo("✨ Atenea al chat: ", f'"{msg}"', color="#38BDF8", velocidad_ms=16)
                audio = str((res or {}).get("audio_b64") or "")
                if audio:
                    self._reproducir_audio_respuesta(audio, str(msg))
            except Exception as exc:
                self.mostrar(f"Error al leer chat LG: {exc}", color="#EF6262")

        threading.Thread(target=_hilo, daemon=True, name="atenea-chat-lg").start()

    def _toggle_obs_panel(self) -> None:
        self._dock_expandido = True
        if self._qt_dock is not None:
            self._qt_dock.set_compacto(False)
        self._obs_expandido = not self._obs_expandido
        if self._obs_expandido and (self._vision_expandido or self._ajustes_expandido or self._overlay_cfg_expandido):
            self._vision_expandido = False
            self._ajustes_expandido = False
            self._overlay_cfg_expandido = False
            if self._vision_subframe is not None:
                self._vision_subframe.pack_forget()
            self._actualizar_boton_vision()
        if self._qt_dock is not None:
            self._qt_dock.mostrar_subpanel(
                self._vision_expandido,
                self._obs_expandido,
                ajustes=self._ajustes_expandido,
                overlay_cfg=self._overlay_cfg_expandido,
            )
            if self._obs_expandido:
                self._actualizar_escenas_obs()
        elif self._obs_subframe is not None:
            if self._obs_expandido:
                self._obs_subframe.pack(fill="x", pady=(6, 2))
                self._actualizar_escenas_obs()
            else:
                self._obs_subframe.pack_forget()
        if self._dock is not None:
            if self._dock_visible:
                self._animar_hacia(True)
            else:
                self._posicionar_dock(self._dock, oculto=True)

    def _actualizar_escenas_obs(self) -> None:
        token = self._token or _leer_token()
        if not token:
            return

        def tarea() -> None:
            estado = _api_get(self._base, "/obs/estado", token)
            est_ov = _api_get(self._base, "/obs/stream_overlay/estado", token)
            if not isinstance(estado, dict):
                estado = {}
            self._obs_estado = estado
            escenas = estado.get("escenas") or []
            escena_actual = str(estado.get("escena_actual", "") or "")
            conectado = bool(estado.get("conectado", False))
            esfera_activa = bool(est_ov.get("esfera_activa", False)) if isinstance(est_ov, dict) else False
            chat_activo = bool(est_ov.get("chat_activo", False)) if isinstance(est_ov, dict) else False

            if self._root is None:
                return

            def actualizar_ui() -> None:
                if self._qt_dock is not None:
                    self._qt_dock.actualizar_escenas_obs(escenas, escena_actual, conectado)
                    self._qt_dock.actualizar_estado_overlays_obs(esfera_activa, chat_activo)
                    return
                if self._obs_sc_row is None:
                    return
                for w in self._obs_sc_row.winfo_children():
                    try:
                        w.destroy()
                    except Exception:
                        pass

                lbl_color = TEXT_MUTED if conectado else "#EF4444"
                lbl_txt = "Escenas (OBS):" if conectado else "Escenas (OBS cerrado):"
                tk.Label(
                    self._obs_sc_row,
                    text=lbl_txt,
                    bg=BG_CARD,
                    fg=lbl_color,
                    font=("Segoe UI", 8, "bold"),
                ).pack(side="left", padx=(0, 4))

                if not conectado:
                    tk.Button(
                        self._obs_sc_row,
                        text="▶️ Abrir OBS",
                        command=lambda: self._ejecutar_accion_obs("escena", escenas[0] if escenas else "Scene"),
                        bg=BG_PANEL,
                        fg=PURPLE_SOFT,
                        activebackground=PURPLE,
                        activeforeground="#FFFFFF",
                        relief="flat",
                        bd=0,
                        padx=5,
                        pady=1,
                        cursor="hand2",
                        font=("Segoe UI", 8, "bold"),
                    ).pack(side="left", padx=2)

                for sc in escenas:
                    es_activa = (sc == escena_actual) and conectado
                    btn_bg = PURPLE if es_activa else BG_PANEL
                    btn_fg = "#FFFFFF" if es_activa else TEXT
                    b = tk.Button(
                        self._obs_sc_row,
                        text=f"● {sc}" if es_activa else sc,
                        command=lambda s=sc: self._ejecutar_accion_obs("escena", s),
                        bg=btn_bg,
                        fg=btn_fg,
                        activebackground=PURPLE_SOFT,
                        activeforeground="#FFFFFF",
                        relief="flat",
                        bd=0,
                        padx=6,
                        pady=2,
                        cursor="hand2",
                        font=("Segoe UI", 8, "bold" if es_activa else "normal"),
                    )
                    b.pack(side="left", padx=2)

                tk.Button(
                    self._obs_sc_row,
                    text="🔄",
                    command=self._actualizar_escenas_obs,
                    bg=BG_CARD,
                    fg=TEXT_MUTED,
                    activebackground=BG_HOVER,
                    activeforeground=TEXT,
                    relief="flat",
                    bd=0,
                    padx=3,
                    pady=2,
                    cursor="hand2",
                    font=("Segoe UI", 8),
                ).pack(side="left", padx=2)

            try:
                self._root.after(0, actualizar_ui)
            except Exception:
                pass

        threading.Thread(target=tarea, daemon=True).start()

    def _ejecutar_accion_obs(self, tipo: str, param: str = "") -> None:
        self._registrar_actividad_usuario()
        token = self._token or _leer_token()
        if not token:
            self.mostrar("Atenea: falta token local.")
            return

        def tarea() -> None:
            if tipo == "directo":
                res = _api_post(self._base, "/obs/directo", token, {})
                msg = res.get("mensaje", "Orden enviada a OBS") if res else "OBS no respondió"
                self.mostrar(f"OBS: {msg}")
            elif tipo == "grabar":
                res = _api_post(self._base, "/obs/grabar", token, {})
                msg = res.get("mensaje", "Orden de grabación enviada") if res else "OBS no respondió"
                self.mostrar(f"OBS: {msg}")
            elif tipo == "captura":
                res = _api_post(
                    self._base,
                    "/ejecutar",
                    token,
                    {"accion": "capturar_pantalla", "parametros": {"motor": "pantalla"}},
                )
                msg = res.get("mensaje", "Captura realizada") if res else "Error en captura"
                self.mostrar(f"Atenea: {msg}")
            elif tipo == "escena":
                res = _api_post(self._base, "/obs/escena", token, {"escena": param})
                msg = res.get("mensaje", f"Escena {param}") if res else "Error al cambiar escena"
                self.mostrar(f"OBS: {msg}")
                time.sleep(0.4)
                self._actualizar_escenas_obs()
            elif tipo in ("toggle_esfera_obs", "toggle_chat_obs"):
                objetivo = "esfera" if tipo == "toggle_esfera_obs" else "chat"
                res = _api_post(
                    self._base,
                    "/obs/stream_overlay/toggle",
                    token,
                    {"objetivo": objetivo},
                )
                if isinstance(res, dict) and res.get("ok"):
                    esf_on = bool(res.get("esfera_activa", False))
                    ch_on = bool(res.get("chat_activo", False))
                    if self._root is not None and self._qt_dock is not None:
                        self._root.after(
                            0,
                            lambda e=esf_on, c=ch_on: self._qt_dock.actualizar_estado_overlays_obs(e, c),
                        )
                    etq = "Esfera OBS" if objetivo == "esfera" else "Chat Multiplataforma"
                    est_txt = "activado" if (esf_on if objetivo == "esfera" else ch_on) else "desactivado"
                    self.mostrar(f"OBS: {etq} {est_txt}")

        threading.Thread(target=tarea, daemon=True).start()

    def _construir_dock(self, root: Any) -> Any:
        dock = tk.Toplevel(root)
        dock.overrideredirect(True)
        try:
            dock.attributes("-topmost", True)
            dock.attributes("-alpha", 0.0)
        except Exception:
            pass
        dock.configure(bg=BG)

        outer = tk.Frame(dock, bg=BORDER, padx=1, pady=1)
        outer.pack(fill="both", expand=True)
        # Franja indicadora notch en reposo
        notch_strip = tk.Frame(outer, bg=PURPLE, height=3)
        notch_strip.pack(side="bottom", fill="x")
        shell = tk.Frame(outer, bg=BG_PANEL, padx=10, pady=6)
        shell.pack(fill="both", expand=True)
        self._dock_frame = shell

        # Fila principal
        main_row = tk.Frame(shell, bg=BG_PANEL)
        main_row.pack(fill="x")

        # Brand pill: nombre ATENEA + esfera/indicador
        brand_frame = tk.Frame(main_row, bg=BG_CARD, padx=8, pady=4, cursor="hand2")
        brand_frame.pack(side="left", padx=(0, 6))
        tk.Label(
            brand_frame,

            bg=BG_CARD,
            fg="#E8E8F0",
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left", padx=(0, 6))
        dot = tk.Label(brand_frame, text="●", bg=BG_CARD, fg=PURPLE, font=("Segoe UI", 9))
        dot.pack(side="left")
        self._status_dot = dot

        # Perfil activo del cerebro (trabajo / juego)
        perfil_lbl = tk.Label(
            main_row,
            text=self._texto_perfil(),
            bg=BG_CARD,
            fg=SUCCESS if self._perfil_solicitado == perfiles_qwen.JUEGO else PURPLE_SOFT,
            font=("Segoe UI", 8, "bold"),
            padx=6,
            pady=4,
        )
        perfil_lbl.pack(side="left", padx=(0, 8))
        self._lbl_perfil = perfil_lbl

        # Visualizador de onda de voz animada (Equalizador reactivo)
        wave_canvas = tk.Canvas(main_row, width=76, height=24, bg=BG_PANEL, highlightthickness=0)
        wave_canvas.pack(side="left", padx=(0, 8))
        self._onda_canvas = wave_canvas

        def abrir_dashboard(_e: Any = None) -> None:
            self._abrir_ventana_principal()

        brand_frame.bind("<Button-1>", abrir_dashboard)

        # Contenedor de botones en el lateral derecho (GARANTIZA visibilidad permanente)
        btn_box = tk.Frame(main_row, bg=BG_PANEL)
        btn_box.pack(side="right", padx=(4, 0))

        # Botón Interrumpir / Parar voz de Atenea
        btn_stop = tk.Button(
            btn_box,
            text="⏹️ Parar",
            command=self._interrumpir_atenea,
            bg=BG_CARD,
            fg="#EF4444",
            activebackground="#DC2626",
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            padx=7,
            pady=4,
            cursor="hand2",
            font=("Segoe UI", 9, "bold"),
        )
        btn_stop.pack(side="right", padx=2)
        self._btn_stop = btn_stop

        # Botón OBS Studio
        btn_obs = tk.Button(
            btn_box,
            text="🎬 OBS",
            command=self._toggle_obs_panel,
            bg=BG_CARD,
            fg=TEXT,
            activebackground=PURPLE_DIM,
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            padx=8,
            pady=4,
            cursor="hand2",
            font=("Segoe UI", 9),
        )
        btn_obs.pack(side="right", padx=2)

        # Botón Visión de Pantalla (Toggle ON/OFF)
        btn_vision = tk.Button(
            btn_box,
            text="👁️ Visión: OFF",
            command=self._toggle_vision,
            bg=BG_CARD,
            fg=TEXT_MUTED,
            activebackground=PURPLE_DIM,
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            padx=8,
            pady=4,
            cursor="hand2",
            font=("Segoe UI", 9),
        )
        btn_vision.pack(side="right", padx=2)
        self._btn_vision = btn_vision

        # Control de Volumen de Voz de Atenea
        self._volumen_voz = max(0, min(100, int(self._cfg("tts_volumen", 100))))
        vol_frame = tk.Frame(btn_box, bg=BG_CARD, padx=4, pady=2)
        vol_frame.pack(side="right", padx=2)

        def _cambiar_vol(delta: int) -> None:
            nuevo = max(0, min(100, self._volumen_voz + delta))
            self._volumen_voz = nuevo
            ico = "🔇" if nuevo == 0 else ("🔉" if nuevo < 50 else "🔊")
            lbl_vol.config(text=f"{ico} {nuevo}%")
            self._guardar_volumen_async(nuevo)

        btn_v_down = tk.Button(
            vol_frame,
            text="-",
            command=lambda: _cambiar_vol(-10),
            bg=BG_CARD,
            fg=TEXT_MUTED,
            activebackground=PURPLE_DIM,
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            padx=4,
            pady=0,
            cursor="hand2",
            font=("Segoe UI", 9, "bold"),
        )
        btn_v_down.pack(side="left")

        ico_init = "🔇" if self._volumen_voz == 0 else ("🔉" if self._volumen_voz < 50 else "🔊")
        lbl_vol = tk.Label(
            vol_frame,
            text=f"{ico_init} {self._volumen_voz}%",
            bg=BG_CARD,
            fg=TEXT,
            font=("Segoe UI", 8),
            padx=2,
            cursor="hand2",
        )
        lbl_vol.pack(side="left")
        self._lbl_volumen_voz = lbl_vol

        btn_v_up = tk.Button(
            vol_frame,
            text="+",
            command=lambda: _cambiar_vol(10),
            bg=BG_CARD,
            fg=TEXT_MUTED,
            activebackground=PURPLE_DIM,
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            padx=4,
            pady=0,
            cursor="hand2",
            font=("Segoe UI", 9, "bold"),
        )
        btn_v_up.pack(side="left")

        # Status text / Subtítulos en el centro
        status_lbl = tk.Label(
            main_row,
            text="Atenea lista",
            bg=BG_PANEL,
            fg=TEXT_MUTED,
            font=("Segoe UI", 9),
            anchor="w",
        )
        status_lbl.pack(side="left", fill="x", expand=True, padx=(4, 8))
        self._status_label = status_lbl

        # Sub-panel de Visión de Pantallas (Monitores Conectados)
        vision_sub = tk.Frame(shell, bg=BG_CARD, padx=8, pady=6)
        self._vision_subframe = vision_sub

        v_hdr = tk.Frame(vision_sub, bg=BG_CARD)
        v_hdr.pack(fill="x", pady=(0, 4))
        tk.Label(v_hdr, text="🖥️ Monitores Conectados:", bg=BG_CARD, fg=PURPLE_SOFT, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 6))

        lbl_resumen = tk.Label(v_hdr, text="🔴 Todos en privado", bg=BG_CARD, fg="#EF4444", font=("Segoe UI", 8))
        lbl_resumen.pack(side="left", padx=(0, 8))
        self._lbl_vision_resumen = lbl_resumen

        tk.Button(
            v_hdr,
            text="🔴 Ocultar Todos",
            command=self._bloquear_todos_monitores,
            bg=BG_HOVER,
            fg=TEXT,
            relief="flat",
            bd=0,
            padx=6,
            pady=1,
            cursor="hand2",
            font=("Segoe UI", 7),
        ).pack(side="right", padx=2)

        tk.Button(
            v_hdr,
            text="🟢 Ver Todos",
            command=self._activar_todos_monitores,
            bg=BG_HOVER,
            fg=TEXT,
            relief="flat",
            bd=0,
            padx=6,
            pady=1,
            cursor="hand2",
            font=("Segoe UI", 7),
        ).pack(side="right", padx=2)

        mon_cards = tk.Frame(vision_sub, bg=BG_CARD)
        mon_cards.pack(fill="x", pady=(2, 4))
        self._mon_cards_frame = mon_cards

        v_act = tk.Frame(vision_sub, bg=BG_CARD)
        v_act.pack(fill="x", pady=(2, 0))

        tk.Button(
            v_act,
            text="🔄 Refrescar",
            command=self._actualizar_ui_monitores,
            bg=BG_HOVER,
            fg=TEXT,
            relief="flat",
            bd=0,
            padx=6,
            pady=2,
            cursor="hand2",
            font=("Segoe UI", 8),
        ).pack(side="left", padx=2)

        btn_stream_mode = tk.Button(
            v_act,
            text="📸 Modo: Captura",
            command=self._toggle_modo_stream,
            bg="#1E1B2E",
            fg="#A78BFA",
            activebackground=PURPLE,
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            padx=7,
            pady=2,
            cursor="hand2",
            font=("Segoe UI", 8, "bold"),
        )
        btn_stream_mode.pack(side="left", padx=2)
        self._btn_modo_stream = btn_stream_mode

        btn_chat_lg = tk.Button(
            v_act,
            text="💬 Chat Seguidores (LG)",
            command=self._hablar_con_seguidores_lg,
            bg=BG_HOVER,
            fg="#38BDF8",
            activebackground="#0284C7",
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            padx=7,
            pady=2,
            cursor="hand2",
            font=("Segoe UI", 8, "bold"),
        )
        btn_chat_lg.pack(side="left", padx=2)
        self._btn_chat_lg = btn_chat_lg

        tk.Button(
            v_act,
            text="👁️ Comentar Ahora",
            command=self._comentar_partida_directo,
            bg=BG_HOVER,
            fg=TEXT,
            relief="flat",
            bd=0,
            padx=6,
            pady=2,
            cursor="hand2",
            font=("Segoe UI", 8),
        ).pack(side="left", padx=2)

        # Sub-panel de OBS (Funciones y Escenas)
        obs_sub = tk.Frame(shell, bg=BG_CARD, padx=8, pady=6)
        self._obs_subframe = obs_sub

        # Sub-panel fila funciones
        fn_row = tk.Frame(obs_sub, bg=BG_CARD)
        fn_row.pack(fill="x", pady=(0, 4))
        tk.Label(fn_row, text="Funciones:", bg=BG_CARD, fg=PURPLE_SOFT, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 6))

        tk.Button(
            fn_row,
            text="🔴 Directo",
            command=lambda: self._ejecutar_accion_obs("directo"),
            bg=BG_HOVER,
            fg=TEXT,
            relief="flat",
            bd=0,
            padx=7,
            pady=2,
            cursor="hand2",
            font=("Segoe UI", 8),
        ).pack(side="left", padx=2)

        tk.Button(
            fn_row,
            text="⏺️ Grabar",
            command=lambda: self._ejecutar_accion_obs("grabar"),
            bg=BG_HOVER,
            fg=TEXT,
            relief="flat",
            bd=0,
            padx=7,
            pady=2,
            cursor="hand2",
            font=("Segoe UI", 8),
        ).pack(side="left", padx=2)

        tk.Button(
            fn_row,
            text="📸 Captura",
            command=lambda: self._ejecutar_accion_obs("captura"),
            bg=BG_HOVER,
            fg=TEXT,
            relief="flat",
            bd=0,
            padx=7,
            pady=2,
            cursor="hand2",
            font=("Segoe UI", 8),
        ).pack(side="left", padx=2)

        tk.Button(
            fn_row,
            text="🎮 Comentar partida",
            command=self._comentar_partida_directo,
            bg=BG_HOVER,
            fg=TEXT,
            relief="flat",
            bd=0,
            padx=7,
            pady=2,
            cursor="hand2",
            font=("Segoe UI", 8),
        ).pack(side="left", padx=2)

        # Sub-panel fila escenas (dinámicas desde OBS)
        sc_row = tk.Frame(obs_sub, bg=BG_CARD)
        sc_row.pack(fill="x")
        self._obs_sc_row = sc_row
        try:
            self._actualizar_escenas_obs()
        except Exception:
            pass

        self._posicionar_dock(dock, oculto=True)
        dock.withdraw()
        return dock

    def _interrumpir_atenea(self) -> None:
        """Detiene inmediatamente el audio de Atenea y cualquier acción en curso sin bloquear UI."""
        token = self._token or _leer_token()

        def _detener_bg() -> None:
            try:
                from app.voz import tts_local
                tts_local.detener_audio()
            except Exception:
                pass
            try:
                _api_post(self._base, "/voz/detener", token, {}, timeout=1.0)
            except Exception:
                pass

        threading.Thread(target=_detener_bg, daemon=True, name="atenea-overlay-stop").start()
        self._procesando_voz = False
        self.mostrar("⏹️ Interrumpida", color="#EF4444")
        if self._btn_mic is not None:
            try:
                self._btn_mic.config(text="🎙️ Mic", bg=BG_CARD, fg=TEXT)
            except Exception:
                pass
        if self._root is not None:
            self._root.after(1800, lambda: self.mostrar("Atenea lista", color=TEXT_MUTED))

    def _hilo_transcribir_en_vivo(self) -> None:
        """Transcribe fragmentos parciales mientras el usuario habla para mostrar sus palabras en tiempo real."""
        ultimo_texto = ""
        transcribiendo = False
        while self._grabando_voz:
            time.sleep(1.0)
            if not self._grabando_voz:
                break
            if transcribiendo:
                continue
            wav_parcial = self._grabador.obtener_parcial_wav()
            if not wav_parcial:
                continue
            token = self._token or _leer_token()
            try:
                transcribiendo = True
                b64 = base64.b64encode(wav_parcial).decode("ascii")
                res = _api_post(
                    self._base,
                    "/voz/transcribir",
                    token,
                    {"audio_b64": b64, "formato": "wav", "idioma": self._cfg("stt_idioma", "auto")},
                    timeout=5.0,
                )
                if res and res.get("texto"):
                    txt = str(res["texto"]).strip()
                    if txt and txt != ultimo_texto and self._grabando_voz:
                        ultimo_texto = txt
                        if self._root is not None:
                            self._root.after(
                                0,
                                lambda t=txt: self.mostrar(f"🎙️ {t}...", color="#35D07F") if self._grabando_voz else None,
                            )
            except Exception:
                pass
            finally:
                transcribiendo = False

    def _iniciar_grabacion_voz(self) -> None:
        if self._grabando_voz:
            return
        # El usuario vuelve a usar el dock explícitamente: recupera el
        # comportamiento normal (visible mientras escucha/habla).
        self._vision_lectura_oculta = False
        self._mostrar_dock()
        disp_in = str(self._cfg("dispositivo_entrada", "") or "").strip()
        ok = self._grabador.iniciar(dispositivo=disp_in)
        if ok:
            self._grabando_voz = True
            self.activar_voz(True, duracion=60.0)
            self.mostrar("🎙️ Escuchando... habla ahora", color="#35D07F")
            if self._btn_mic is not None:
                try:
                    self._btn_mic.config(text="🛑 Mic", bg=DANGER, fg="#FFFFFF")
                except Exception:
                    pass

            # Iniciar hilo de transcripción en tiempo real (streaming de palabras al hablar)
            th_live = threading.Thread(
                target=self._hilo_transcribir_en_vivo,
                daemon=True,
                name="atenea-overlay-live-stt",
            )
            th_live.start()

    def _detener_grabacion_voz(self) -> None:
        if not self._grabando_voz:
            return
        self._grabando_voz = False
        if self._btn_mic is not None:
            try:
                self._btn_mic.config(text="🎙️ Mic", bg=BG_CARD, fg=TEXT)
            except Exception:
                pass
        self._procesando_voz = True
        self._mostrar_dock()
        self.mostrar("🎙️ Procesando voz...", color="#A78BFA")

        def _enviar() -> None:
            # Cerrar PortAudio y codificar WAV SIEMPRE fuera del hilo GUI para evitar congelamientos.
            wav_bytes = self._grabador.detener()
            if not wav_bytes:
                self._procesando_voz = False
                self.activar_voz(False)
                self.mostrar("Atenea lista", color=TEXT_MUTED)
                return
            self._procesando_voz = True
            token = self._token or _leer_token()
            try:
                b64 = base64.b64encode(wav_bytes).decode("ascii")
                res = _api_post(
                    self._base,
                    "/voz/transcribir",
                    token,
                    {"audio_b64": b64, "formato": "wav", "idioma": self._cfg("stt_idioma", "auto")},
                    timeout=35.0,
                )
                texto = (res.get("texto") or "").strip() if res else ""
                if not texto:
                    self.mostrar("⚠️ No se detectó voz clara", color="#F2B84B")
                    self.activar_voz(False)
                    self._procesando_voz = False
                    time.sleep(2.0)
                    self.mostrar("Atenea lista", color=TEXT_MUTED)
                    if self._mic_liberado and self._root is not None:
                        self._root.after(350, self._iniciar_grabacion_voz)
                    return

                # 1. Animar lo que habló el usuario (letras apareciendo para el usuario)
                self._animar_subtitulo("🎙️ Tú: ", f'"{texto}"', color="#35D07F", velocidad_ms=15)

                pid_overlay = f"pv{uuid.uuid4().hex[:10]}"
                detener_poll = threading.Event()

                def _poll_ack() -> None:
                    desde = 0
                    for _ in range(30):
                        if detener_poll.is_set():
                            break
                        try:
                            r_ev = _api_get(self._base, f"/chat/progreso/{pid_overlay}?desde={desde}", token)
                            if r_ev and isinstance(r_ev, dict):
                                desde = int(r_ev.get("siguiente") or desde)
                                for ev in r_ev.get("eventos") or []:
                                    if ev.get("tipo") == "ack" and ev.get("texto"):
                                        self._animar_subtitulo("✨ Atenea: ", f'"{ev["texto"]}"', color="#C4B5FD", velocidad_ms=14)
                                        return
                                if r_ev.get("fin"):
                                    return
                        except Exception:
                            pass
                        time.sleep(0.15)

                th_poll = threading.Thread(target=_poll_ack, daemon=True, name="atenea-overlay-ack-poll")
                th_poll.start()

                pide_vision = bool(re.search(
                    r"\b(partida|juego|pantalla|ves|mira|mirar|cómo voy|como voy|que opinas|qué opinas|comenta|comentame|coméntame|jugada|gameplay|observa|revisa)\b",
                    texto.lower(),
                ))
                if pide_vision:
                    if not self._vision_activa and not self._vision_expandido:
                        if self._root is not None:
                            self._root.after(0, lambda: self._toggle_vision(auto=True))
                        else:
                            self._toggle_vision(auto=True)
                    # Monitores ya activos: tampoco se queda arriba tapando la
                    # pantalla que Atenea acaba de pedir ver.
                    if self._root is not None:
                        self._root.after(0, self._activar_lectura_pantalla)
                    else:
                        self._activar_lectura_pantalla()

                payload_chat: dict[str, Any] = {"texto": texto, "origen_voz": True, "progreso_id": pid_overlay}
                if pide_vision and self._vision_activa:
                    try:
                        from app.voz.vision_local import capturar_b64
                        b64_img = capturar_b64(self.config.get("voz", {}))
                        if b64_img:
                            payload_chat["imagenes"] = [f"data:image/jpeg;base64,{b64_img}"]
                    except Exception:
                        pass

                chat_res = _api_post(
                    self._base,
                    "/chat",
                    token,
                    payload_chat,
                    # Un link de video puede tardar varios minutos (descarga +
                    # transcripción + visión). Antes cortaba a los 120 s y la
                    # respuesta se perdía aunque el servidor sí terminara.
                    timeout=900.0,
                )
                detener_poll.set()
                if isinstance(chat_res, dict):
                    perf_res = chat_res.get("perfil") or chat_res.get("perfil_qwen")
                    if perf_res:
                        self.registrar_perfil(perf_res, chat_res.get("perfil_nombre"))
                    emo_res = str(chat_res.get("emocion") or "").strip().lower()
                    dur_res = int(chat_res.get("duracion_emocion") or 0)
                    if emo_res and self._root is not None:
                        from core.estado_orbe import PALETA_ORBE

                        info_o = PALETA_ORBE.get(emo_res, {})
                        col_o = info_o.get("color", "")
                        etq_o = info_o.get("etiqueta", emo_res.title())

                        def _sync_emo_resp() -> None:
                            if self._qt_dock is not None:
                                self._qt_dock.set_emocion_orbe(emo_res, col_o)
                            if self._esfera_flotante is not None:
                                self._esfera_flotante.set_emocion(emo_res, col_o, etq_o, dur_res)

                        try:
                            self._root.after(0, _sync_emo_resp)
                        except Exception:
                            pass
                msg = (chat_res.get("mensaje") or "Ejecutado") if chat_res else "Atenea tardó en responder"

                # 2. Animar lo que responde Atenea (letras apareciendo para Atenea)
                self._animar_subtitulo("✨ Atenea: ", f'"{msg}"', color="#C4B5FD", velocidad_ms=16)

                dur = max(3.0, min(90.0, len(msg) * 0.075))
                if chat_res and chat_res.get("audio_b64"):
                    dur = self._reproducir_audio_respuesta(chat_res["audio_b64"], msg)
                else:
                    # En modo streaming, el servidor local reproduce la voz oración por oración de forma secuencial.
                    # Activamos el orbe de voz por la duración estimada del discurso.
                    self.activar_voz(True, duracion=dur)

                # 3. Tras terminar de hablar, volver al estado normal "Atenea lista" sin quedarse congelado
                def _restaurar() -> None:
                    time.sleep(dur + 0.6)
                    self.activar_voz(False)
                    self._procesando_voz = False
                    if not self._grabando_voz and not self._voz_activa:
                        self.mostrar("Atenea lista", color=TEXT_MUTED)
                        if self._mic_liberado and self._root is not None:
                            self._root.after(350, self._iniciar_grabacion_voz)

                threading.Thread(target=_restaurar, daemon=True).start()

            except Exception as ex:
                self.mostrar(f"Error: {ex}", color="#EF6262")
                self.activar_voz(False)
                self._procesando_voz = False
                time.sleep(3.0)
                self.mostrar("Atenea lista", color=TEXT_MUTED)

        threading.Thread(target=_enviar, daemon=True).start()

    def _toggle_grabacion_voz(self) -> None:
        if self._grabando_voz:
            self._detener_grabacion_voz()
        else:
            self._iniciar_grabacion_voz()

    def _loop_hotkey_ptt(self) -> None:
        if sys.platform != "win32":
            return
        presionado_prev = False
        while not self._stop.is_set():
            time.sleep(0.025)
            if self._mic_liberado:
                time.sleep(0.08)
                continue
            ptt_habilitado = bool(self._cfg("push_to_talk", True))
            if not ptt_habilitado:
                continue
            combo = str(self._cfg("push_to_talk_tecla", "ctrl+space"))
            modo = str(self._cfg("push_to_talk_modo", "hold")).lower()
            vks = _combo_str_a_vks(combo)
            if not vks:
                continue

            presionado = _combo_esta_presionado(vks)
            if modo == "hold":
                if presionado and not presionado_prev:
                    presionado_prev = True
                    if self._root is not None:
                        self._root.after(0, self._iniciar_grabacion_voz)
                elif not presionado and presionado_prev:
                    presionado_prev = False
                    if self._root is not None:
                        self._root.after(0, self._detener_grabacion_voz)
            else:  # toggle
                if presionado and not presionado_prev:
                    presionado_prev = True
                    if self._root is not None:
                        self._root.after(0, self._toggle_grabacion_voz)
                elif not presionado:
                    presionado_prev = False

    def _abrir_ventana_principal(self) -> None:
        token = self._token or _leer_token()

        def _t() -> None:
            if token:
                _api_post(self._base, "/app/mostrar", token, {}, timeout=2.0)

        threading.Thread(target=_t, daemon=True, name="atenea-overlay-abrir").start()

    def _publicar_estado_orbe(self, **datos: Any) -> None:
        def _bg() -> None:
            token = self._token or _leer_token()
            if not token:
                return
            # No escribir version_pos desde aquí: compite con el sondeo GET y
            # puede hacer que se omita o se reaplique un paso de la deriva.
            _api_post(self._base, "/orbe/estado", token, datos, timeout=3.0)

        threading.Thread(target=_bg, daemon=True, name="atenea-ov-orbe-post").start()

    def _toggle_esfera_flotante(self) -> None:
        esf = self._esfera_flotante
        dock = self._qt_dock
        if esf is None:
            return
        if esf.isVisible():
            esf.animar_acople_a_dock()
            self._publicar_estado_orbe(flotante=False)
        else:
            if dock is not None:
                dock.animar_desacople_esfera()
            else:
                esf.mostrar_esfera()
            self._publicar_estado_orbe(flotante=True)

    def _cambiar_volumen_delta(self, delta: int) -> None:
        nuevo = max(0, min(100, getattr(self, "_volumen_voz", 100) + delta))
        self._volumen_voz = nuevo
        if self._qt_dock is not None:
            self._qt_dock.set_volumen(nuevo)
        self._guardar_volumen_async(nuevo)

    def _construir_dock_qt(self) -> Any:
        from app.ui.overlay_dock import DockOverlayQt, EsferaFlotanteQt

        self._volumen_voz = max(0, min(100, int(self._cfg("tts_volumen", 100))))
        en_juego = self._perfil_solicitado == perfiles_qwen.JUEGO
        dock = DockOverlayQt(
            volumen_inicial=self._volumen_voz,
            velocidad_inicial=int(self._cfg("tts_velocidad", 0) or 0),
            tema_inicial=self._tema_dock,
            transparencia_inicial=self._transparencia_dock,
            sensibilidad_inicial=int(self._cfg("overlay_sensibilidad", 5) or 5),
            auto_ocultar_inicial=bool(self._cfg("overlay_dock_auto_ocultar", True)),
            texto_perfil=self._texto_perfil(),
            en_juego=en_juego,
            al_abrir_app=self._abrir_ventana_principal,
            al_parar=self._interrumpir_atenea,
            al_toggle_obs=self._toggle_obs_panel,
            al_toggle_vision=self._toggle_vision,
            al_cambiar_volumen=self._cambiar_volumen_delta,
            al_fijar_volumen=self._fijar_volumen_voz,
            al_cambiar_velocidad=self._fijar_velocidad_voz,
            al_toggle_modo_juego=self._toggle_modo_juego_desde_dock,
            al_cambiar_tema=self._guardar_tema_dock,
            al_toggle_ajustes=self._toggle_ajustes_panel,
            al_toggle_overlay_cfg=self._toggle_overlay_cfg_panel,
            al_cambiar_transparencia=self._fijar_transparencia_dock,
            al_cambiar_sensibilidad=self._fijar_sensibilidad_borde,
            al_cambiar_auto_ocultar=self._fijar_auto_ocultar_dock,
            al_accion_llamada=self._accion_llamada_desde_dock,
            al_accion_obs=self._ejecutar_accion_obs,
            al_actualizar_obs=self._actualizar_escenas_obs,
            al_comentar_partida=self._comentar_partida_directo,
            al_toggle_modo_stream=self._toggle_modo_stream,
            al_chat_lg=self._hablar_con_seguidores_lg,
            al_actualizar_monitores=self._actualizar_ui_monitores,
            al_ver_todos=self._activar_todos_monitores,
            al_ocultar_todos=self._bloquear_todos_monitores,
            al_toggle_monitor=self._toggle_monitor_click,
            al_toggle_esfera=self._toggle_esfera_flotante,
            al_toggle_mic_usuario=self._toggle_mic_usuario,
            al_toggle_canal_discord=self._consultar_canal_discord,
            al_cambiar_color=lambda emo: self._publicar_estado_orbe(
                emocion=emo, duracion=0 if emo == "automatico" else 60
            ),
            al_toggle_expandir=self._toggle_dock_expandido,
            al_toggle_comentario_pantalla=self._toggle_comentario_pantalla,
        )
        dock.set_compacto(True)
        self._qt_dock = dock
        self._actualizar_boton_comentario_pantalla()
        self._esfera_flotante = EsferaFlotanteQt(
            al_abrir_app=self._abrir_ventana_principal,
            al_ocultar=lambda: self._publicar_estado_orbe(flotante=False),
            al_acoplar=lambda: self._publicar_estado_orbe(flotante=False),
            al_cambiar_color=lambda emo: self._publicar_estado_orbe(
                emocion=emo, duracion=0 if emo == "automatico" else 60
            ),
            al_cambiar_posicion=lambda pos, rx, ry: (
                self._publicar_estado_orbe(posicion=pos, flotante=True)
                if pos
                else self._publicar_estado_orbe(x_rel=rx, y_rel=ry, flotante=True)
            ),
            al_cambiar_tamano=lambda px: self._publicar_estado_orbe(tamano=px, flotante=True),
        )
        self._esfera_flotante.set_modo_juego(en_juego)
        dock.vincular_esfera_flotante(self._esfera_flotante)
        self._status_label = dock.status_label
        self._onda_canvas = None
        self._posicionar_dock(dock, oculto=True)
        dock.attributes("-alpha", 0.0)
        dock.withdraw()
        try:
            self._actualizar_escenas_obs()
        except Exception:
            pass
        return dock

    def _toggle_mic_usuario(self, liberado: bool) -> None:
        self._mic_liberado = bool(liberado)
        if self._mic_liberado:
            self._iniciar_grabacion_voz()
            self.mostrar("🎙️ Micrófono libre: habla a Atenea sin pulsar la tecla", color="#35D07F")
        else:
            self._procesando_voz = False
            if self._grabando_voz:
                self._grabando_voz = False
                try:
                    self._grabador.detener()
                except Exception:
                    pass
                self.activar_voz(False)
            self.mostrar("🔒 Micrófono bloqueado (PTT)", color="#00E5FF")

    def _consultar_canal_discord(self, _activo: bool = False) -> None:
        """Solo consulta el estado; el botón del dock NUNCA conecta al bot."""

        def _t() -> None:
            token = self._token or _leer_token()
            estado = _api_get(self._base, "/discord/estado", token) if token else None
            if not isinstance(estado, dict):
                self.mostrar(
                    "No pude consultar Discord. Dime «metete al voice chat» por voz "
                    "o mándame un DM desde el canal.",
                    color="#EF4444",
                )
                return
            conectado = bool(estado.get("conectado"))
            canal = str(estado.get("canal") or "")
            error = str(estado.get("error") or "")
            reconectar_en = int(estado.get("reconectar_en") or 0)
            self._canal_discord_activo = conectado
            if conectado:
                if self._canal_discord_listener is not None:
                    self._canal_discord_listener.detener()
                self.mostrar(
                    f"🔊 Atenea en Discord: {canal or 'voz'} (habla y escucha)",
                    color="#A78BFA",
                )
            elif error:
                self.mostrar(
                    f"Discord: {error}"
                    + (f" (reintento en {reconectar_en} s)" if reconectar_en else ""),
                    color="#EF4444",
                )
            else:
                self.mostrar(
                    "Atenea no está en Discord. Dime «metete al voice chat» por voz "
                    "o mándame un DM desde el canal.",
                    color=TEXT_MUTED,
                )
            if self._qt_dock is not None:
                try:
                    self._qt_dock.set_canal_discord_activo(conectado, canal)
                except TypeError:
                    self._qt_dock.set_canal_discord_activo(conectado)

        threading.Thread(target=_t, daemon=True, name="atenea-overlay-discord-estado").start()

    def _al_audio_discord_rms(self, rms: float) -> None:
        if self._qt_dock is not None and rms > 0.015 and not self._grabando_voz:
            ahora = time.monotonic()
            if ahora - getattr(self, "_ultimo_rms_ui", 0.0) < 0.15:
                return
            self._ultimo_rms_ui = ahora
            if self._root is not None:
                try:
                    self._root.after(
                        0,
                        lambda: self._qt_dock.onda.set_estado(activa=True, grabando=True)
                        if self._qt_dock is not None
                        else None,
                    )
                except Exception:
                    pass

    def _al_transcribir_discord(self, wav_bytes: bytes) -> None:
        token = self._token or _leer_token()
        try:
            import base64
            b64 = base64.b64encode(wav_bytes).decode("ascii")
            res = _api_post(
                self._base,
                "/voz/transcribir",
                token,
                {"audio_b64": b64, "formato": "wav", "idioma": self._cfg("stt_idioma", "auto")},
                timeout=8.0,
            )
            if res and res.get("texto"):
                txt = str(res["texto"]).strip()
                if txt:
                    self.mostrar(f"🎧 Discord: {txt[:55]}...", color="#A78BFA")
                    txt_lower = txt.lower()
                    if any(k in txt_lower for k in ("atenea", "oye atenea", "ayuda atenea")):
                        pid = f"dc{uuid.uuid4().hex[:8]}"
                        payload = {
                            "texto": txt,
                            "origen_voz": True,
                            "progreso_id": pid,
                        }
                        _api_post(self._base, "/chat", token, payload, timeout=30.0)
        except Exception:
            pass

    def ejecutar_en_hilo_principal(self) -> None:
        """Ejecuta el bucle gráfico (Qt en el hilo principal, o Tkinter si Qt falta)."""
        try:
            from PySide6.QtWidgets import QApplication

            from app.ui.overlay_dock import RootQtAdapter
            from app.ui.theme import construir_qss
            tiene_qt = True
        except Exception:
            tiene_qt = False

        if tiene_qt:
            app = QApplication.instance()
            if app is None:
                app = QApplication(["AteneaOverlay"])
            app.setStyle("Fusion")
            app.setStyleSheet(construir_qss())
            root = RootQtAdapter(app)
            self._ui_thread = threading.current_thread()
            self._root = root
            self._dock = self._construir_dock_qt()
            self._aplicar_config(self.config)
            self._iniciar_hilos_y_loops(root)
            try:
                app.exec()
            except Exception:
                pass
            return

        self._run_tk()

    def _run_tk(self) -> None:
        if tk is None:
            return
        self._ui_thread = threading.current_thread()
        root = tk.Tk()
        self._root = root
        root.title("Atenea Desktop Overlay")
        try:
            root.overrideredirect(True)
            root.withdraw()
        except Exception:
            pass

        self._dock = self._construir_dock(root)
        self._aplicar_config(self.config)
        self._iniciar_hilos_y_loops(root)
        try:
            root.mainloop()
        except Exception:
            pass

    def _run(self) -> None:
        if threading.current_thread() is threading.main_thread():
            self.ejecutar_en_hilo_principal()
            return
        self._run_tk()

    def _aplicar_estado_orbe(self, e_dict: dict[str, Any]) -> None:
        """Aplica un snapshot del orbe en el hilo de Qt, sin repintar de más."""
        emo = str(e_dict.get("emocion") or "serena")
        col = str(e_dict.get("color") or "")
        etq = str(e_dict.get("etiqueta") or emo.title())
        dur = int(e_dict.get("duracion") or 0)
        habla_srv = bool(e_dict.get("hablando", False))
        self._hablando_api = habla_srv
        self._orbe_deriva = bool(e_dict.get("deriva", False))
        ahora_o = time.time()
        habla = habla_srv or bool(self._voz_activa) or ahora_o < float(self._fin_voz_activa)
        grab = bool(self._grabando_voz)

        # set_emocion y los stylesheet son caros: solo cuando cambian de verdad.
        clave_visual = (emo, col, etq, dur)
        if clave_visual != self._orbe_visual_cache:
            self._orbe_visual_cache = clave_visual
            if self._qt_dock is not None:
                self._qt_dock.set_emocion_orbe(emo, col)
            esf_visual = self._esfera_flotante
            if esf_visual is not None:
                esf_visual.set_emocion(emo, col, etq, dur)
        if self._qt_dock is not None:
            self._qt_dock.set_voz_activa(habla, grab)

        esf = self._esfera_flotante
        if esf is None:
            return
        esf.set_escuchando(grab)
        esf.set_hablando(habla and not grab)

        ver_pos = int(e_dict.get("version_pos") or 0)
        if ver_pos == self._version_pos_orbe:
            return
        self._version_pos_orbe = ver_pos
        esf.set_tamano_px(int(e_dict.get("tamano") or 144))
        if bool(e_dict.get("flotante", False)):
            if not esf.isVisible():
                esf.mostrar_esfera()
            esf.mover_a_posicion(
                str(e_dict.get("posicion") or ""),
                e_dict.get("x_rel"),
                e_dict.get("y_rel"),
                animar=True,
            )
        else:
            esf.ocultar_esfera()

    def _sondear_orbe(self, token: str) -> None:
        """Un solo GET /orbe/estado en vuelo; nunca acumula hilos ni trabajos en Qt."""
        if self._orbe_fetch_activo:
            return
        self._orbe_fetch_activo = True

        def _fetch() -> None:
            try:
                est = _api_get(self._base, "/orbe/estado", token)
                if isinstance(est, dict) and self._root is not None:
                    self._root.after(0, lambda e=est: self._aplicar_estado_orbe(e))
            finally:
                self._orbe_fetch_activo = False

        threading.Thread(target=_fetch, daemon=True, name="atenea-ov-orbe").start()

    def _iniciar_hilos_y_loops(self, root: Any) -> None:
        # Iniciar escucha de tecla PTT global en Windows
        threading.Thread(target=self._loop_hotkey_ptt, daemon=True, name="atenea-overlay-ptt").start()
        # Iniciar bucle de curiosidad proactiva
        threading.Thread(target=self._loop_curiosidad_proactiva, daemon=True, name="atenea-curiosidad-proactiva").start()
        # Capturas periódicas de pantalla y comentarios hablados no pedidos.
        threading.Thread(target=self._loop_comentario_pantalla, daemon=True, name="atenea-comentario-pantalla").start()

        self._ultimo_tiempo_dentro = 0.0

        def tick_orbe() -> None:
            if self._stop.is_set():
                return
            if self._qt_dock is not None or self._esfera_flotante is not None:
                token = self._token or _leer_token()
                if token:
                    self._sondear_orbe(token)
            try:
                root.after(160 if self._orbe_deriva else 180, tick_orbe)
            except Exception:
                pass

        root.after(160 if self._orbe_deriva else 180, tick_orbe)

        def tick_onda() -> None:
            if self._stop.is_set():
                return
            ahora = time.time()
            if self._fin_voz_activa > 0 and ahora > self._fin_voz_activa:
                self.activar_voz(False)

            can = self._onda_canvas
            if can is not None:
                try:
                    can.delete("all")
                    activa = self._voz_activa
                    num_barras = 7
                    w_barra = 4
                    espacio = 6
                    start_x = 4
                    max_h = 20
                    base_h = 3

                    for i in range(num_barras):
                        if activa:
                            # Ondulación viva y reactiva a la voz
                            factor = abs(
                                math.sin(ahora * 7.5 + i * 0.95) * 0.65
                                + math.cos(ahora * 4.2 + i * 1.3) * 0.35
                            )
                            altura = max(4, min(max_h, int(base_h + (max_h - base_h) * factor)))
                            color = PURPLE_SOFT if i % 2 == 0 else "#35D07F"
                        else:
                            # Reposo sereno
                            pulso = abs(math.sin(ahora * 1.8 + i * 0.4)) * 1.2
                            altura = int(base_h + pulso)
                            color = "#3A2F6E"

                        x0 = start_x + i * (w_barra + espacio)
                        x1 = x0 + w_barra
                        y0 = (24 - altura) // 2
                        y1 = y0 + altura
                        can.create_rectangle(x0, y0, x1, y1, fill=color, width=0)
                except Exception:
                    pass

            try:
                # En modo Qt la onda se dibuja en OndaVozQt; solo hace falta vigilar
                # el vencimiento de _fin_voz_activa cada 250 ms (no 33 veces/seg).
                root.after(30 if can is not None else 250, tick_onda)
            except Exception:
                pass

        root.after(30, tick_onda)

        def tick_perfil() -> None:
            if self._stop.is_set():
                return
            en_juego = self._perfil_solicitado == perfiles_qwen.JUEGO
            texto = self._texto_perfil()
            if self._qt_dock is not None:
                try:
                    self._qt_dock.set_perfil(texto, en_juego)
                    if self._esfera_flotante is not None:
                        self._esfera_flotante.set_modo_juego(en_juego)
                except Exception:  # noqa: BLE001, S110  # nosec B110
                    pass
            else:
                lbl = self._lbl_perfil
                if lbl is not None:
                    try:
                        if lbl.cget("text") != texto:
                            lbl.config(text=texto, fg=SUCCESS if en_juego else PURPLE_SOFT)
                    except Exception:  # noqa: BLE001, S110  # nosec B110 - la etiqueta nunca tumba el overlay
                        pass
            try:
                root.after(1000, tick_perfil)
            except Exception:  # noqa: BLE001, S110  # nosec B110
                pass

        root.after(500, tick_perfil)

        def tick() -> None:
            if self._stop.is_set():
                try:
                    if self._esfera_flotante is not None:
                        self._esfera_flotante.close()
                        self._esfera_flotante.deleteLater()
                    if self._dock is not None:
                        self._dock.destroy()
                    root.destroy()
                except Exception:
                    pass
                return

            try:
                if not getattr(self, "_habilitado_api", True):
                    if self._target_visible:
                        self._ocultar_dock()
                    root.after(250, tick)
                    return
                modo_lectura = bool(getattr(self, "_vision_lectura_oculta", False))
                modo_juego = (
                    self._perfil_solicitado == perfiles_qwen.JUEGO
                    or bool(perfiles_qwen.estado().get("en_juego", False))
                )

                ahora = time.time()
                hablando_o_respondiendo = (
                    self._grabando_voz
                    or self._voz_activa
                    or (ahora < getattr(self, "_fin_voz_activa", 0.0))
                    or getattr(self, "_procesando_voz", False)
                ) and not modo_lectura

                # En modo juego, el dock ÚNICAMENTE se muestra si se presiona la tecla programada
                # para desbloquear el micrófono (mientras graba, procesa o responde por voz).
                # No se muestra jamás por proximidad o hover del cursor para no interrumpir la partida.
                if modo_juego:
                    if hablando_o_respondiendo:
                        self._ultimo_tiempo_dentro = ahora
                        self._mostrar_dock()
                    else:
                        if self._target_visible:
                            self._ocultar_dock()
                    root.after(60, tick)
                    return

                px, py = _obtener_cursor_ui()
                screen_left, screen_top, sw, sh, active_device = (
                    _obtener_pantalla_bajo_cursor(root, (px, py))
                )
                active_device = _normalizar_dispositivo_monitor(active_device)
                pantalla_actual = (
                    screen_left,
                    screen_top,
                    sw,
                    sh,
                    active_device,
                )
                if (
                    self._monitor_contextual
                    and active_device != self._monitor_contextual
                ):
                    self._posicion_contextual = None
                    self._monitor_contextual = ""
                pos = self._posicion_actual()
                sens = max(2, min(16, int(self._cfg("overlay_sensibilidad", 5))))
                w, h = self._tamano_dock_objetivo(sw, pos)
                dock_x, dock_y, w, h = _geometria_dock(
                    (screen_left, screen_top, sw, sh), pos, w, h
                )

                # 1. Zona de activación estricta: respeta overlay_sensibilidad (sin forzar 30px ni desbordes laterales)
                near_edge = False
                if pos == "top-center":
                    near_edge = (
                        screen_top - 4 <= py <= screen_top + sens
                        and dock_x <= px <= dock_x + w
                    )
                elif pos == "bottom-right":
                    near_edge = (
                        screen_top + sh - sens <= py <= screen_top + sh + 4
                        and dock_x <= px <= screen_left + sw + 4
                    )
                elif pos == "bottom-center":
                    near_edge = (
                        screen_top + sh - sens <= py <= screen_top + sh + 4
                        and dock_x <= px <= dock_x + w
                    )
                elif pos == "bottom-left":
                    near_edge = (
                        screen_top + sh - sens <= py <= screen_top + sh + 4
                        and screen_left - 4 <= px <= dock_x + w
                    )

                # 2. Zona de interacción: mantener abierto mientras el cursor esté sobre el dock o la zona superior
                inside_dock = False
                if self._target_visible and self._dock is not None:
                    try:
                        dw = self._dock.winfo_width()
                        dh = self._dock.winfo_height()
                        dx = self._dock.winfo_rootx()
                        dy = self._dock.winfo_rooty()
                    except Exception:
                        dw = dh = dx = dy = 0

                    if dw > 100 and dh > 30:
                        pad_x = 24 if modo_lectura else 40
                        pad_y = 16 if modo_lectura else 24
                        inside_dock = (
                            dx - pad_x <= px <= dx + dw + pad_x
                            and dy - pad_y <= py <= dy + dh + pad_y
                        )

                ahora = time.time()
                hablando_o_respondiendo = (
                    self._grabando_voz
                    or self._voz_activa
                    or (ahora < getattr(self, "_fin_voz_activa", 0.0))
                    or getattr(self, "_procesando_voz", False)
                ) and not modo_lectura

                # Retardo intencional de 0.22s en el borde cuando está oculto para evitar
                # que se dispare al pasar el cursor por pestañas o cambiar de ventana.
                if near_edge:
                    if not getattr(self, "_inicio_en_borde", 0.0):
                        self._inicio_en_borde = ahora
                else:
                    self._inicio_en_borde = 0.0

                activar_por_borde = near_edge and (
                    self._target_visible
                    or (ahora - getattr(self, "_inicio_en_borde", ahora)) >= 0.22
                )

                # En modo normal, el dock SOLO se asoma si el cursor pasa por el borde,
                # si el usuario activó PTT explícitamente, o si entra una llamada real.
                self._sondear_llamada_desklink()
                ptt_activo = bool(self._grabando_voz or getattr(self, "_procesando_voz", False))
                debe_mostrar = activar_por_borde or inside_dock or ptt_activo or (self._llamada_entrante is not None)

                if (
                    self._target_visible
                    and self._dock is not None
                    and debe_mostrar
                    and self._monitor_activo != pantalla_actual
                ):
                    self._posicionar_dock(self._dock, oculto=False)

                if debe_mostrar:
                    self._ultimo_tiempo_dentro = ahora
                    self._mostrar_dock()
                elif bool(self._cfg("overlay_dock_auto_ocultar", True)):
                    # Margen de gracia tras salir del área para evitar oscilaciones.
                    if modo_lectura:
                        tiempo_gracia = 0.25
                    elif self._vision_expandido or self._obs_expandido or self._ajustes_expandido or self._overlay_cfg_expandido:
                        tiempo_gracia = 2.5
                    else:
                        tiempo_gracia = 0.80
                    if ahora - getattr(self, "_ultimo_tiempo_dentro", 0) > tiempo_gracia:
                        self._ocultar_dock()
            except Exception:
                pass

            try:
                root.after(35, tick)
            except Exception:
                pass

        try:
            root.after(40, tick)
        except Exception:
            pass

    def _animar_subtitulo(
        self,
        prefijo: str,
        texto: str,
        color: str = TEXT,
        velocidad_ms: int = 20,
    ) -> None:
        """Muestra texto con efecto progresivo letra a letra tanto para el usuario como para Atenea."""
        lbl = self._status_label
        root = self._root
        if (lbl is None and self._qt_dock is None) or root is None:
            return

        self._subtitulo_anim_id += 1
        anim_id = self._subtitulo_anim_id

        limpio = (texto or "").strip()
        max_chars = 46
        if len(limpio) > max_chars:
            limpio = limpio[:max_chars - 3] + "..."

        full_text = f"{prefijo}{limpio}"

        def _aplicar_lbl(txt: str, c: str) -> None:
            if self._qt_dock is not None:
                self._qt_dock.set_status(txt, c)
            elif lbl is not None:
                lbl.config(text=txt, fg=c)

        def paso(i: int) -> None:
            if anim_id != self._subtitulo_anim_id or self._root is None:
                return
            if i <= len(full_text):
                try:
                    _aplicar_lbl(full_text[:i], color)
                except Exception:
                    pass
                if i < len(full_text):
                    root.after(velocidad_ms, lambda: paso(i + 1))

        try:
            root.after(0, lambda: paso(1))
        except Exception:
            try:
                _aplicar_lbl(full_text, color)
            except Exception:
                pass

    def mostrar(self, texto: str, color: str | None = None) -> None:
        self._subtitulo_anim_id += 1  # Cancela animación de subtítulo previa
        msg = (texto or "").strip()[:140] or "Atenea lista"
        lbl = self._status_label
        if (lbl is None and self._qt_dock is None) or self._root is None:
            return
        col = color or TEXT_MUTED

        def _set(m: str = msg, c: str = col) -> None:
            if self._qt_dock is not None:
                self._qt_dock.set_status(m, c)
            elif lbl is not None:
                lbl.config(text=m, fg=c)

        try:
            self._root.after(0, _set)
        except Exception:
            try:
                _set()
            except Exception:
                pass

    def _registrar_actividad_usuario(self) -> None:
        """Reinicia el temporizador de inactividad cuando el usuario interactúa."""
        self._ultimo_evento_usuario = time.time()

    def registrar_actividad_api(
        self, ultima_interaccion: float, ocupado: bool = False
    ) -> None:
        """Sincroniza la actividad real que reporta la API local.

        El overlay corre en otro proceso: sin esto, un chat reciente no reseteba
        el silencio y Atenea soltaba una frase proactiva en medio del trabajo.
        """
        if float(ultima_interaccion or 0.0) > self._ultimo_evento_usuario:
            self._ultimo_evento_usuario = float(ultima_interaccion)
        self._ocupado_api = bool(ocupado)

    def _estado_para_iniciativa(self, actividad: str) -> EstadoIniciativa:
        """Estado del motor: ocupado también si hay voz, trabajo en API o generando."""
        ahora = time.time()
        return EstadoIniciativa(
            last_interaction=self._ultimo_evento_usuario,
            current_activity=actividad,
            recent_topics=tuple(self._temas_recientes),
            last_initiative=self._ultima_iniciativa,
            last_initiative_at=self._ultima_curiosidad,
            user_is_busy=bool(
                self._procesando_voz
                or self._grabando_voz
                or self._voz_activa
                or ahora < self._fin_voz_activa
                or self._curiosidad_en_curso
                or self._ocupado_api
            ),
            historial=tuple(self._historial_iniciativas),
        )

    # ------------------------------------------------------------------
    # Capturas periódicas y comentarios hablados no solicitados
    # ------------------------------------------------------------------
    def _loop_comentario_pantalla(self) -> None:
        """Captura cada 3-5 s y comenta sola cuando la pantalla cambia.

        Solo se activa si Israel puso al menos un monitor en VERDE; nunca se
        captura en privado. En Modo En Vivo el otro bucle ya captura y llama a
        ``_quizas_comentar_pantalla``, así que aquí no se duplica la captura.
        """
        from app.voz import vision_local
        from core import config_panel
        from core.comentario_pantalla import (
            INTERVALO_MAX_SEGUNDOS,
            INTERVALO_MIN_SEGUNDOS,
        )

        while not self._stop.is_set():
            intervalo = 4.0
            habilitado = False
            voz: dict[str, Any] = {}
            try:
                voz = config_panel.leer_voz()
                habilitado = bool(voz.get("comentario_pantalla_habilitado", True))
                intervalo = max(
                    INTERVALO_MIN_SEGUNDOS,
                    min(
                        INTERVALO_MAX_SEGUNDOS,
                        float(voz.get("comentario_pantalla_intervalo_segundos", 4) or 4),
                    ),
                )
            except Exception:  # noqa: BLE001 - configuración opcional
                pass

            if not habilitado:
                time.sleep(2.0)
                continue

            try:
                if not vision_local.cargar_monitores_visibles():
                    # Sin monitor compartido no hay captura ni comentario.
                    time.sleep(max(2.0, intervalo))
                    continue
                if getattr(self, "_vision_modo_en_vivo", False):
                    time.sleep(intervalo)
                    continue
                vision_local.actualizar_stream_keyframe(voz)
                self._quizas_comentar_pantalla()
            except Exception:  # noqa: BLE001, S110 - bucle best-effort
                pass
            time.sleep(intervalo)

    def _voz_ocupada(self) -> bool:
        """True si hablar ahora pisaría al usuario, a la API u otra iniciativa."""
        ahora = time.time()
        return bool(
            self._procesando_voz
            or self._grabando_voz
            or self._voz_activa
            or ahora < self._fin_voz_activa
            or self._curiosidad_en_curso
            or self._comentario_pantalla_en_curso
            or self._ocupado_api
            or self._hablando_api
        )

    def _quizas_comentar_pantalla(self) -> bool:
        """Decide y lanza un comentario espontáneo sobre la captura más reciente."""
        from app.voz import vision_local
        from core import config_panel
        from core.comentario_pantalla import MotorComentarioPantalla

        try:
            voz = config_panel.leer_voz()
        except Exception:  # noqa: BLE001 - configuración opcional
            return False
        if not bool(voz.get("comentario_pantalla_habilitado", True)):
            return False

        intervalo = max(
            3.0,
            min(
                5.0,
                float(voz.get("comentario_pantalla_intervalo_segundos", 4) or 4),
            ),
        )
        frame = vision_local.obtener_ultimo_stream_keyframe(
            max_antiguedad_seg=float(intervalo) + 4.0
        )
        if not frame or not frame.get("b64"):
            return False

        ahora = time.time()
        cambio = vision_local.calcular_diferencia_visual(
            getattr(self, "_thumb_comentario_pantalla", b"") or b"",
            frame.get("thumb", b"") or b"",
        )
        motor = MotorComentarioPantalla(
            cooldown_segundos=float(
                voz.get("comentario_pantalla_cooldown_segundos", 90) or 90
            ),
            cambio_minimo=float(
                voz.get("comentario_pantalla_cambio_minimo", 0.08) or 0.08
            ),
            silencio_usuario_segundos=float(
                voz.get("comentario_pantalla_silencio_usuario_segundos", 12) or 12
            ),
            max_por_hora=int(voz.get("comentario_pantalla_max_por_hora", 30) or 30),
        )
        decision = motor.decidir(
            ahora=ahora,
            ultimo_comentario=self._ultimo_comentario_pantalla,
            ultima_interaccion=self._ultimo_evento_usuario,
            cambio_visual=cambio,
            hay_pantalla=True,
            ocupado=self._voz_ocupada(),
            comentarios_recientes=tuple(self._comentarios_pantalla_recientes),
        )
        if not decision.hablar:
            return False

        self._ultimo_comentario_pantalla = ahora
        self._ultima_curiosidad = ahora
        self._thumb_comentario_pantalla = frame.get("thumb", b"") or b""
        self._comentarios_pantalla_recientes = [
            t for t in self._comentarios_pantalla_recientes if ahora - t < 3600.0
        ]
        self._comentarios_pantalla_recientes.append(ahora)

        b64 = str(frame.get("b64") or "")
        if not b64:
            return False
        actividad = str(getattr(self, "_actividad_actual", "") or "").strip()
        inicio_interaccion = self._ultimo_evento_usuario
        self._comentario_pantalla_en_curso = True

        def tarea() -> None:
            try:
                frase = self._generar_comentario_pantalla(b64, actividad)
                if not frase:
                    return
                ahora_t = time.time()
                if (
                    self._ultimo_evento_usuario > inicio_interaccion
                    or self._procesando_voz
                    or self._grabando_voz
                    or self._voz_activa
                    or ahora_t < self._fin_voz_activa
                    or self._ocupado_api
                    or self._hablando_api
                ):
                    return

                self._frases_comentario_pantalla = (
                    tuple(self._frases_comentario_pantalla) + (frase,)
                )[-4:]
                self.mostrar(f"Atenea: {frase}")

                token = self._token or _leer_token()
                if token:
                    _api_post(
                        self._base,
                        "/chat/mensaje_asistente",
                        token,
                        {"mensaje": frase},
                        timeout=3.0,
                    )

                try:
                    if bool(voz.get("tts_habilitado")):
                        # El TTS vive en la API principal: el overlay solo pide
                        # hablar y sigue capturando sin cargar otra copia.
                        _api_post(
                            self._base,
                            "/voz/hablar",
                            token,
                            {
                                "texto": frase,
                                "voz": str(voz.get("tts_voz") or ""),
                                "velocidad": int(voz.get("tts_velocidad") or 0),
                                "reproducir": True,
                            },
                            timeout=30.0,
                        )
                except Exception:  # noqa: BLE001, S110 - TTS opcional
                    pass
            finally:
                self._comentario_pantalla_en_curso = False

        try:
            threading.Thread(
                target=tarea, daemon=True, name="atenea-comentario-pantalla-voz"
            ).start()
        except Exception:  # noqa: BLE001 - si no arranca, liberar el cerrojo
            self._comentario_pantalla_en_curso = False
            return False
        return True

    def _generar_comentario_pantalla(self, b64: str, actividad: str) -> str:
        """Qwen local escribe el comentario desde la captura; nunca un guion fijo."""
        if not b64:
            return ""
        recientes = " | ".join(self._frases_comentario_pantalla[-2:]) or "ninguno"
        try:
            from brain.qwen import crear_cerebro_qwen

            cerebro = crear_cerebro_qwen()
            prompt = (
                "[CAPTURA FRESCA AUTORIZADA — MONITOR COMPARTIDO EN VERDE]\n"
                "[EVENTO CONTEXTUAL] La pantalla del directo cambió y Atenea quiere "
                "comentar algo por iniciativa propia.\n"
                f"[ACTIVIDAD OBSERVADA] {actividad or 'contenido en pantalla'}\n"
                f"[COMENTARIOS RECIENTES DE ATENEA] {recientes}\n"
                "[OBJETIVO] Comenta en una o dos frases cortas, con energía y "
                "naturalidad, lo que está pasando en la pantalla. Habla como una "
                "amiga que está viendo el directo al lado de Israel.\n"
                "[REGLAS] No describas la interfaz ni recites URLs; no digas que "
                "estás analizando la pantalla ni que eres una IA; no saludes de "
                "forma genérica; no repitas los comentarios recientes. Si no hay "
                "nada claro o interesante que comentar, responde exactamente: "
                "[silencio]."
            )
            r = cerebro.conversar_detalle(
                prompt,
                imagenes=[f"data:image/jpeg;base64,{b64}"],
                origen_voz=True,
            )
            frase = r.get("texto") if isinstance(r, dict) else r
            frase = str(frase or "").strip()
            if not frase or "[silencio]" in frase.lower():
                return ""
            frase = re.sub(r"\[\[\s*PERFIL[^\]]*\]\]", "", frase, flags=re.IGNORECASE)
            frase = re.sub(
                r"\[(?:emocion|orbe(?:_(?:pos|mover|tamano|esfera))?|"
                r"laugh|chuckle|sigh|gasp|snort)\s*:?[^\]]*\]",
                "",
                frase,
                flags=re.IGNORECASE,
            ).strip()
            try:
                from core.validacion_temporal import validar_respuesta

                frase = validar_respuesta(
                    frase, conversacion_actual=actividad or "pantalla del directo"
                ).texto
            except Exception:  # nosec B110 - validación best-effort
                pass
            if re.search(
                r"(aqu[ií]\s+ando|aqu[ií]\s+estoy|lista\s+para\s+lo\s+que|"
                r"lo\s+que\s+ocupes|para\s+lo\s+que\s+necesites|"
                r"en\s+qu[eé]\s+(?:te\s+)?puedo\s+(?:ayudar|apoyar)|"
                r"a\s+sus\s+[oó]rdenes|no\s+(?:puedo|logro)\s+ver|"
                r"no\s+tengo\s+acceso|como\s+(?:una\s+)?ia)",
                frase,
                re.IGNORECASE,
            ):
                return ""
            normalizada = re.sub(r"\W+", " ", frase.lower()).strip()
            repetidas = {
                re.sub(r"\W+", " ", f.lower()).strip()
                for f in self._frases_comentario_pantalla[-3:]
            }
            if normalizada and normalizada in repetidas:
                return ""
            if 3 <= len(frase) <= 220:
                return frase
        except Exception:  # noqa: BLE001, S110 - sin comentario si falla el modelo
            pass
        return ""

    def _toggle_comentario_pantalla(self) -> None:
        """Activa o desactiva los comentarios espontáneos desde el dock."""
        try:
            from core import config_panel

            voz = config_panel.leer_voz()
            activo = not bool(voz.get("comentario_pantalla_habilitado", True))
            config_panel.guardar_voz({"comentario_pantalla_habilitado": activo})
            self._actualizar_boton_comentario_pantalla(activo)
            if activo:
                self.mostrar(
                    "💬 Comentarios automáticos de pantalla activados "
                    "(solo con monitores en verde)",
                    color="#34D399",
                )
            else:
                self.mostrar("🔇 Comentarios automáticos de pantalla desactivados", color="#F2B84B")
        except Exception as exc:  # noqa: BLE001 - la UI no debe romperse
            self.mostrar(f"No pude cambiar los comentarios: {exc}", color="#EF6262")

    def _actualizar_boton_comentario_pantalla(self, activo: bool | None = None) -> None:
        if self._qt_dock is None or not hasattr(
            self._qt_dock, "actualizar_comentario_pantalla"
        ):
            return
        if activo is None:
            try:
                from core import config_panel

                activo = bool(config_panel.leer_voz().get("comentario_pantalla_habilitado", True))
            except Exception:  # noqa: BLE001 - configuración opcional
                activo = True
        try:
            self._qt_dock.actualizar_comentario_pantalla(bool(activo))
        except Exception:  # noqa: BLE001, S110 - UI opcional
            pass

    def _loop_curiosidad_proactiva(self) -> None:
        """Curiosity Engine: decide con contexto, no por reloj ni por NPC."""
        from core import config_panel

        while not self._stop.is_set():
            time.sleep(25)
            if self._stop.is_set():
                break
            try:
                voz = config_panel.leer_voz()
                if not bool(voz.get("curiosidad_proactiva", True)):
                    continue
                motor = MotorIniciativa(
                    silencio_minutos=max(
                        5.0, float(voz.get("intervalo_curiosidad_minutos", 12) or 12)
                    ),
                    cooldown_minutos=float(
                        voz.get("iniciativa_cooldown_minutos", 30) or 30
                    ),
                    confianza_minima=float(
                        voz.get("iniciativa_confianza_minima", 0.75) or 0.75
                    ),
                    permitir_en_juego=not bool(
                        voz.get("iniciativa_no_interrumpir_juego", True)
                    ),
                )

                actividad = ""
                visibles = False
                try:
                    from app.voz import vision_local
                    tel = vision_local.obtener_telemetria()
                    actividad = str(tel.get("activa", "")).strip()
                    visibles = bool(vision_local.cargar_monitores_visibles())
                except Exception:  # noqa: BLE001, S110  # nosec B110 - telemetria opcional
                    pass
                self._actividad_actual = actividad
                confianza = 0.86 if (actividad or visibles) else 0.55

                estado = self._estado_para_iniciativa(actividad)
                decision = motor.decidir(
                    estado,
                    confianza=confianza,
                    en_juego=self._perfil_solicitado == perfiles_qwen.JUEGO,
                )
                if decision.should_speak:
                    self._disparar_iniciativa(decision, actividad, visibles)
            except Exception:  # noqa: BLE001, S110  # nosec B110 - bucle best-effort
                pass

    def _disparar_iniciativa(
        self, decision: DecisionIniciativa, actividad: str, visibles: bool
    ) -> None:
        if self._curiosidad_en_curso or not decision.should_speak:
            return
        self._curiosidad_en_curso = True
        self._ultima_curiosidad = time.time()
        self._ultimo_evento_usuario = time.time()
        self._ultima_iniciativa = decision.initiative
        self._historial_iniciativas = tuple(self._historial_iniciativas) + (
            decision.initiative,
        )
        # Si el usuario vuelve a interactuar mientras Qwen escribe la frase,
        # la iniciativa se descarta: no se habla encima de una interacción.
        inicio_decision = self._ultimo_evento_usuario

        def tarea() -> None:
            try:
                frase = self._generar_frase_iniciativa(decision, actividad, visibles)
                if not frase:
                    return
                ahora = time.time()
                if (
                    self._ultimo_evento_usuario > inicio_decision
                    or self._procesando_voz
                    or self._grabando_voz
                    or self._voz_activa
                    or ahora < self._fin_voz_activa
                    or self._ocupado_api
                ):
                    return

                self.mostrar(f"Atenea: {frase}")

                token = self._token or _leer_token()
                if token:
                    payload_ini: dict[str, Any] = {"mensaje": frase}
                    crudo = getattr(self, "_ultima_frase_cruda_iniciativa", "")
                    if crudo:
                        payload_ini["texto_orbe"] = crudo
                        self._ultima_frase_cruda_iniciativa = ""
                    _api_post(
                        self._base,
                        "/chat/mensaje_asistente",
                        token,
                        payload_ini,
                        timeout=3.0,
                    )

                try:
                    from core import config_panel
                    voz = config_panel.leer_voz()
                    if bool(voz.get("tts_habilitado")):
                        # Delegar TTS a la API principal (/voz/hablar) para no cargar
                        # una segunda copia de PyTorch/CUDA/Chatterbox (~5.4 GB RAM) en el overlay.
                        _api_post(
                            self._base,
                            "/voz/hablar",
                            token,
                            {
                                "texto": frase,
                                "voz": str(voz.get("tts_voz") or ""),
                                "velocidad": int(voz.get("tts_velocidad") or 0),
                                "reproducir": True,
                            },
                            timeout=30.0,
                        )
                except Exception:  # noqa: BLE001, S110  # nosec B110 - TTS opcional
                    pass
            finally:
                self._curiosidad_en_curso = False

        threading.Thread(
            target=tarea, daemon=True, name="atenea-disparo-iniciativa"
        ).start()

    def _generar_frase_iniciativa(
        self, decision: DecisionIniciativa, actividad: str, visibles: bool
    ) -> str:
        """Qwen local escribe la frase desde el evento; nunca un guion fijo."""
        # Sin algo concreto que observar, callarse: así nunca sale un
        # "aquí ando, lista para lo que ocupes" a mitad de un trabajo.
        if not str(actividad or "").strip():
            return ""
        try:
            from brain.qwen import crear_cerebro_qwen

            cerebro = crear_cerebro_qwen()
            prompt = (
                f"[EVENTO CONTEXTUAL] {decision.message}\n"
                f"[ACTIVIDAD OBSERVADA] {actividad}\n"
                f"[MONITORES COMPARTIDOS] {'si' if visibles else 'no'}\n"
                f"[INTENCION] {decision.initiative}\n"
                "[OBJETIVO] expresarlo con una sola frase natural, cercana y genuina.\n"
                "[RESTRICCION] máximo 25 palabras; sin saludo genérico; sin '¿cómo vas?'; "
                "sin 'aquí ando', 'aquí estoy', 'lista para lo que ocupes', "
                "'para lo que necesites' ni 'en qué puedo ayudarte'; "
                "si no hay algo concreto y observable, devuelve solo texto vacío; "
                "sin decir que es automática; sin marcas internas ni etiquetas."
            )
            r = cerebro.conversar_detalle(prompt, origen_voz=True)
            frase = r.get("texto") if isinstance(r, dict) else r
            frase = str(frase or "").strip()
            self._ultima_frase_cruda_iniciativa = frase
            frase = re.sub(r"\[\[\s*PERFIL[^\]]*\]\]", "", frase, flags=re.IGNORECASE)
            frase = re.sub(
                r"\[(?:emocion|orbe(?:_(?:pos|mover|tamano|esfera))?):\s*[^\]]+\]",
                "",
                frase,
                flags=re.IGNORECASE,
            ).strip()
            try:
                # La iniciativa tambien pasa por el checker antes de hablar.
                from core.validacion_temporal import validar_respuesta

                frase = validar_respuesta(
                    frase, conversacion_actual=f"{decision.message} | {actividad}"
                ).texto
            except Exception:  # nosec B110 - validacion best-effort
                pass
            if re.search(
                r"(aqu[ií]\s+ando|aqu[ií]\s+estoy|aki\s+ando|lista\s+para\s+lo\s+que|"
                r"lo\s+que\s+ocupes|para\s+lo\s+que\s+necesites|"
                r"en\s+qu[eé]\s+(?:te\s+)?puedo\s+(?:ayudar|apoyar)|"
                r"a\s+sus\s+[oó]rdenes)",
                frase,
                re.IGNORECASE,
            ):
                return ""
            if 3 <= len(frase) <= 220:
                return frase
        except Exception:  # noqa: BLE001, S110  # nosec B110 - fallback determinista
            pass
        # Si el motor local no responde, se mantiene la frase de respaldo de siempre.
        return self._generar_pregunta_curiosidad(actividad, visibles)

    def _generar_pregunta_curiosidad(self, activa: str, monitores_verdes: bool) -> str:
        import random
        act_lower = activa.lower()

        # Si los monitores están en privado (rojo), proponer proactivamente ver su pantalla
        if not monitores_verdes and random.random() < 0.65:
            opciones_pedir_pantalla = [
                "Oye Israel, ¿me dejas ver qué estás haciendo en tu pantalla? Si quieres pon tu monitor en verde para echarle un ojo.",
                "Israel, ¿qué andas viendo de bueno? Pon tu monitor en verde en el overlay un ratito y te hago compañía.",
                "Oye Israel, andas muy metido... ¿me dejas ver tu pantalla para ver qué andas armando?",
                "¿Qué tienes abierto en pantalla, Israel? Pon tu monitor en verde si quieres que lo revise contigo.",
            ]
            return random.choice(opciones_pedir_pantalla)

        if any(k in act_lower for k in ("visual studio", "code", "terminal", "powershell", "python", "git", "sublime", "pycharm")):
            opciones = [
                "Oye Israel, ¿qué módulo estás armando ahorita en el código?",
                "¿Qué onda Israel? ¿Se dejó compilar esa función o te está dando lata?",
                "Israel, te veo bien concentrado programando. ¿Ocupas que te ayude a revisar algo de la lógica?",
                "Oye Israel, ¿qué feature le andas metiendo hoy al proyecto?",
            ]
        elif any(k in act_lower for k in ("batman", "arkham", "counter", "cs2", "god of war", "steam", "valorant", "minecraft", "fortnite", "game", "juego", "deadpool")):
            opciones = [
                "¡Qué buena partida, Israel! ¿Qué tal va la racha hoy?",
                "¡Esa misión se ve intensa! ¿En qué parte del juego vas, Israel?",
                "Oye Israel, ¡esa jugada se ve buena! ¡Rómpela en esa partida!",
                "¿Qué tal se siente ese juego, Israel? ¿Está entretenida la campaña?",
            ]
        elif any(k in act_lower for k in ("youtube", "twitch", "netflix", "video", "kick")):
            opciones = [
                "Oye Israel, ¿qué estás viendo de bueno? ¿De qué trata el video?",
                "¿Qué tal ese video, Israel? ¿Andas descansando un ratito o aprendiendo algo nuevo?",
                "Oye Israel, ¿está interesante lo que estás viendo o buscamos otra cosa?",
            ]
        elif any(k in act_lower for k in ("discord", "whatsapp", "telegram")):
            opciones = [
                "Oye Israel, ¿con quién platicas tan entretenido o qué cuentan de bueno en el chat?",
                "¿Qué se cuenta de bueno en Discord hoy, Israel?",
            ]
        elif any(k in act_lower for k in ("word", "excel", "powerpoint", "docs", "classroom", "tareas")):
            opciones = [
                "Israel, si ocupas que te redacte algo para esa presentación o te arme un guion, me dices y le damos.",
                "Oye Israel, ¿de qué materia es esa tarea? Si quieres una mano con las ideas me avisas.",
                "¿Qué tal ese documento, Israel? Si quieres que le eche un ojo a la redacción, dime.",
            ]
        else:
            opciones = [
                "Oye Israel, andas muy calladito... ¿en qué andas trabajando ahorita?",
                "¿Qué plan traemos para hoy, Israel? ¿Qué andas armando?",
                "Oye Israel, ¿qué estás haciendo de interesante en la compu hoy?",
            ]
        return random.choice(opciones)

    def detener(self) -> None:
        self._stop.set()
        if self._canal_discord_listener is not None:
            try:
                self._canal_discord_listener.detener()
            except Exception:
                pass
        root = self._root
        if root is not None:
            try:
                if self._esfera_flotante is not None:
                    root.after(0, self._esfera_flotante.close)
                root.after(0, root.destroy)
            except Exception:
                pass


_OVERLAY_MUTEX_HANDLE = None


def _adquirir_instancia_unica() -> Any:
    """Evita múltiples overlays superpuestos con mutex exclusivo en Windows y fallback a socket."""
    global _OVERLAY_MUTEX_HANDLE
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            name = "Local\\AteneaOverlaySingleInstance"
            kernel32 = ctypes.windll.kernel32
            CreateMutexW = kernel32.CreateMutexW
            CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
            CreateMutexW.restype = wintypes.HANDLE
            handle = CreateMutexW(None, False, name)
            ERROR_ALREADY_EXISTS = 183
            if handle and kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
                try:
                    kernel32.CloseHandle(handle)
                except Exception:
                    pass
                return None
            _OVERLAY_MUTEX_HANDLE = handle
            return handle
        except Exception:
            pass

    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", 48765))
        s.listen(1)
        return s
    except OSError:
        return None


def _liberar_instancia_unica(sock: Any) -> None:
    global _OVERLAY_MUTEX_HANDLE
    if _OVERLAY_MUTEX_HANDLE is not None:
        try:
            import ctypes

            ctypes.windll.kernel32.CloseHandle(_OVERLAY_MUTEX_HANDLE)
        except Exception:
            pass
        _OVERLAY_MUTEX_HANDLE = None
    if sock is not None:
        try:
            if hasattr(sock, "close"):
                sock.close()
        except Exception:
            pass


def main() -> int:
    overlay = OverlayLocal()
    if not overlay.disponible():
        return 1
    bloqueo = _adquirir_instancia_unica()
    if bloqueo is None:
        print("Ya existe una instancia de Atenea Overlay activa. Saliendo.")
        return 0
    base = os.environ.get("ATENEA_API_URL", "http://127.0.0.1:8765").strip()
    token = _leer_token()
    padre_pid_str = os.environ.get("ATENEA_PADRE_PID", "").strip()
    padre_pid = int(padre_pid_str) if padre_pid_str.isdigit() else None

    # Guardar PID para cierre forzado rápido
    pid_file = _RAIZ / ".pid_overlay"
    try:
        pid_file.write_text(str(os.getpid()), encoding="utf-8")
    except Exception:
        pass

    overlay._base = base
    overlay._token = token
    # Lectura inicial síncrona para abrir con la configuración real desde el frame 0
    if token:
        try:
            est_ini = _api_get(base, "/voz/overlay", token)
            if isinstance(est_ini, dict):
                overlay.config = est_ini.get("voz") or {}
                overlay.registrar_perfil(
                    est_ini.get("perfil"), est_ini.get("perfil_nombre")
                )
                overlay._habilitado_api = bool(overlay.config.get("overlay_habilitado", True))
        except Exception:
            pass

    def _bucle_polling() -> None:
        nonlocal token
        ultimo = ""
        while not overlay._stop.is_set():
            if padre_pid is not None:
                try:
                    import psutil
                    if not psutil.pid_exists(padre_pid):
                        print(f"Proceso padre de Atenea (PID {padre_pid}) no existe. Cerrando overlay.")
                        overlay.detener()
                        break
                except Exception:
                    pass

            if not token:
                token = _leer_token()
            # El bot puede entrar por comando de voz o por DM, no desde el dock.
            # Sincronizamos el indicador y apagamos el mic compartido viejo para
            # no transcribir dos veces la misma voz en el canal.
            if token:
                est_discord = _api_get(base, "/discord/estado", token)
                if isinstance(est_discord, dict):
                    en_discord = bool(est_discord.get("conectado"))
                    if en_discord and overlay._canal_discord_listener is not None:
                        try:
                            overlay._canal_discord_listener.detener()
                        except Exception:
                            pass
                        overlay._canal_discord_listener = None
                    if en_discord != overlay._canal_discord_activo:
                        overlay._canal_discord_activo = en_discord
                        if overlay._qt_dock is not None:
                            try:
                                overlay._qt_dock.set_canal_discord_activo(
                                    en_discord, str(est_discord.get("canal") or "")
                                )
                            except TypeError:
                                overlay._qt_dock.set_canal_discord_activo(en_discord)
            estado = _api_get(base, "/voz/overlay", token) if token else None

            if estado is None:
                if padre_pid is not None:
                    try:
                        import psutil
                        if not psutil.pid_exists(padre_pid):
                            print(f"Proceso padre (PID {padre_pid}) terminado. Cerrando overlay.")
                            overlay.detener()
                            break
                    except Exception:
                        pass
                time.sleep(1.0)
                continue

            overlay.registrar_actividad_api(
                float(estado.get("ultima_interaccion") or 0.0),
                bool(estado.get("ocupado")),
            )

            voz = estado.get("voz") or {}
            habilitado = bool(voz.get("overlay_habilitado", True))
            overlay._habilitado_api = habilitado
            if not habilitado:
                time.sleep(1.2)
                continue

            overlay.registrar_perfil(
                estado.get("perfil"), estado.get("perfil_nombre")
            )
            overlay._base = base
            overlay._token = token
            overlay._aplicar_config(voz)

            if estado.get("voz_activa"):
                overlay.activar_voz(True, duracion=3.5)

            msg = str(estado.get("mensaje") or "").strip()
            if not msg:
                partes = ["Atenea lista"]
                if bool(voz.get("vision_pantalla_habilitada")):
                    partes.append("visión activa")
                msg = " • ".join(partes)
            if msg != ultimo:
                overlay.mostrar(msg)
                ultimo = msg
            time.sleep(0.8)

    threading.Thread(target=_bucle_polling, daemon=True, name="atenea-overlay-poll").start()

    try:
        overlay.ejecutar_en_hilo_principal()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            pid_file.unlink(missing_ok=True)
        except Exception:
            pass
        try:
            overlay.detener()
        except Exception:
            pass
        _liberar_instancia_unica(bloqueo)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
