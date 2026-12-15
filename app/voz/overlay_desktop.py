"""Overlay de escritorio de Atenea (estilo Kyndred).

Ventana pequeña, transparente, siempre visible y click-through que deambula
por el escritorio. A diferencia de un overlay fullscreen, sólo compone el
rectángulo del avatar (~320x440 px), así que no calienta la GPU.

Características:
- WebView VRM/Three.js transparente (``/overlay/vrm?transparent=1&embed=1``).
- Movimiento autónomo suave (paseo/trote) entre destinos del escritorio.
- **Perching** en bordes de monitor/ventanas (estilo Kyndred).
- **Física de ledge**: se sienta en el borde y cae tras timeout.
- **Grab/helicopter**: al arrastrar y soltar, reacciona con animaciones.
- **Doze/idle**: tras 120s sin interacción entra en reposo (ahorra CPU).
- **Click-through automático** sobre apps fullscreen (juegos).
- Orientación del modelo según la dirección de la marcha.
- Click-through por defecto para no bloquear el escritorio.
- ``Ctrl+Alt+D`` alterna modo interacción (permite arrastrar el avatar).
- Instancia única (mutex Win32) para evitar duplicados.
- Se cierra solo si muere el backend que lo lanzó.
"""
from __future__ import annotations

import json
import logging
import math
import os
import random
import sys
import threading
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

# Asegurar raíz del proyecto en sys.path al ejecutarse como script
_RAIZ = Path(__file__).resolve().parents[2]
if str(_RAIZ) not in sys.path:
    sys.path.insert(0, str(_RAIZ))


def _configurar_entorno_render() -> None:
    """Evita estelas/ghosting de transparencia en Qt6 + WebEngine + Windows DWM."""
    if sys.platform != "win32":
        return
    os.environ.setdefault("QSG_RHI_BACKEND", "opengl")
    flags_actuales = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "").split()
    requeridos = [
        "--ignore-gpu-blocklist",
        "--enable-webgl",
        "--disable-direct-composition",
        "--no-sandbox",
    ]
    for flag in requeridos:
        if flag not in flags_actuales:
            flags_actuales.append(flag)
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = " ".join(flags_actuales)


if __name__ == "__main__":
    _configurar_entorno_render()

from PySide6.QtCore import QCoreApplication, QPoint, QRect, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QMenu, QVBoxLayout, QWidget

logger = logging.getLogger("atenea.overlay_desktop")

# --- Win32 ---
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_NOACTIVATE = 0x08000000
HWND_TOPMOST = -1
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020

VK_LBUTTON = 0x01
VK_CTRL = 0x11
VK_ALT = 0x12
VK_D = 0x44

# GWL_STYLE for GetWindowLong
GWL_STYLE = -16
WS_VISIBLE = 0x10000000
WS_POPUP = 0x80000000

_MUTEX_HANDLE = None

# --- Configuración comportamiento estilo Kyndred ---
@dataclass(frozen=True)
class KyndredConfig:
    # Perching / Ledge / Taskbar sitting & lying (solo camina horizontal sobre la barra de tareas)
    perch_enabled: bool = False
    perch_edge_margin_px: int = 8
    perch_window_gap_px: int = 12
    perch_chance: float = 0.0              # solo sentarse en ventanas si el usuario la arrastra ahí
    sit_taskbar_chance: float = 0.28       # probabilidad de sentarse directo en la barra de tareas (incluye rodillas/cruzada/chill)
    sit_taskbar_time_s: tuple[float, float] = (9.0, 20.0)
    idle_sway_chance: float = 0.42         # probabilidad de balanceo natural suave al hacer pausa de pie
    lie_down_chance: float = 0.22          # probabilidad de acostarse relajada sobre la barra de tareas
    lie_down_time_s: tuple[float, float] = (10.0, 22.0)
    ledge_time_s: tuple[float, float] = (10.0, 22.0)
    ledge_fall_lift_px: int = 120
    stretch_chance: float = 0.30           # estiramiento ocasional al levantarse
    
    # Grab / Drag reactions
    grab_enabled: bool = True
    grab_min_drag_px: int = 30             # min drag distance to count as grab (reduced)
    helicopter_chance: float = 0.0         # desactivado: al soltarla siempre cae por gravedad sin levitar
    grab_protest_chance: float = 0.6       # chance to protest when grabbed
    grab_without_interaction_mode: bool = True  # allow grab with left-click hold even in click-through
    
    # Doze / Idle
    doze_enabled: bool = True
    doze_idle_s: float = 120.0             # seconds of no interaction before doze
    doze_quiet_chance: float = 0.6         # silent doze vs face user
    doze_approach_px: int = 300            # approach user when dozing
    doze_face_every_s: tuple[float, float] = (30.0, 60.0)  # look at user interval
    
    # Fullscreen detection
    fullscreen_check_enabled: bool = True
    fullscreen_check_interval_ms: int = 1000
    
    # Movement (calibrado para que cada paso coincida con el desplazamiento visual en px/s)
    walk_speed_range: tuple[float, float] = (95.0, 125.0)
    trot_speed: float = 185.0
    trot_chance: float = 0.1
    pause_range_s: tuple[float, float] = (2.0, 6.0)  # longer pauses
    cursor_seek_chance: float = 0.12  # much lower - only occasionally seeks cursor
    
    # Glances / Look-at behavior (Kyndred-style)
    glance_enabled: bool = True
    glance_interval_s: tuple[float, float] = (4.0, 12.0)  # glance at cursor every 4-12s
    glance_duration_s: tuple[float, float] = (0.8, 2.5)   # how long to look
    glance_chance_when_idle: float = 0.4  # chance to glance when idle/paused
    
    # Micro-movements while idle
    idle_micro_move_enabled: bool = True
    idle_micro_move_chance: float = 0.15
    idle_micro_move_max_px: int = 40

CONFIG = KyndredConfig()


# --- Estado interno del avatar ---
class AvatarState:
    IDLE = "idle"
    IDLE_SWAY = "idle_sway"
    WALK = "walk"
    TROT = "trot"
    PERCH = "perch"
    LEDGE = "ledge"
    SIT_TASKBAR = "sit_taskbar"
    SIT_CROSSED = "sit_crossed"
    SIT_KNEES = "sit_knees"
    SIT_CHILL = "sit_chill"
    LIE_DOWN = "lie_down"
    FALL = "fall"
    LANDING = "landing"
    GRABBED = "grabbed"
    HELICOPTER = "helicopter"
    DOZE = "doze"
    WAKE = "wake"
    STRETCH = "stretch"
    PAT = "pat"
    BOOP = "boop"


_FRASES_PAT_LOVE = (
    "Mmm… qué lindo, sigue así.",
    "Jeje, me gusta cuando haces eso.",
    "Ay… qué suave.",
    "Mmm… así se siente bien.",
)
_FRASES_PAT_SHY = (
    "Oye… ya déjame en paz, me vas a despeinar.",
    "¡B-basta ya! Déjame tranquila…",
    "¡Oye! No me toques tanto, déjame en paz…",
    "Mmm… ya estuvo bueno, ¿no? Déjame en paz.",
)
_FRASES_GRAB = (
    "¡Oye, oye, oye, bájame!",
    "¡Hey! ¿A dónde me llevas? ¡Bájame!",
    "¡Cuidado, bájame ya!",
)
_FRASES_BOOP = (
    "¡Oye! ¿Qué fue eso?",
    "¡Hey, no me piques!",
    "¿Mmm? ¿Me llamabas?",
)
_FRASES_FALL = (
    "¡Auch… un poco más suave la próxima!",
    "¡Uf! Qué susto me diste.",
)
_FRASES_WAKE = (
    "Mmm… ¿eh? Ya desperté, ya desperté.",
    "Ay… creo que me quedé dormidita.",
)


def _instancia_unica() -> bool:
    """True si somos la única instancia del overlay."""
    global _MUTEX_HANDLE
    if sys.platform != "win32":
        return True
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        _MUTEX_HANDLE = kernel32.CreateMutexW(None, False, "Local\\AteneaOverlayDesktop")
        err = kernel32.GetLastError()
        if err == 183:  # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(_MUTEX_HANDLE)
            _MUTEX_HANDLE = None
            return False
        return True
    except Exception:
        return True


def _backend_url() -> str:
    return (
        os.environ.get("ATENEA_API_URL", "http://127.0.0.1:8765")
        .strip()
        .rstrip("/")
    )


class OverlayDesktop(QWidget):
    """Ventana flotante que pasea el avatar VRM por el escritorio (estilo Kyndred)."""

    def __init__(
        self,
        *,
        avatar_url: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)

        self.avatar_url = self._url_avatar(
            avatar_url or f"{_backend_url()}/overlay/vrm?transparent=1&embed=1"
        )
        self._interaccion = False
        self._hotkey_previo = False
        self._arrastre: QPoint | None = None
        self._facing = 0
        self._facing_enviado: int | None = None
        self._ruta_js_pendiente = True

        # --- Estado avatar estilo Kyndred ---
        self._estado = AvatarState.IDLE
        self._estado_anterior = AvatarState.IDLE
        self._ultima_interaccion = time.monotonic()
        self._arrastre_inicio: QPoint | None = None
        self._arrastre_dist = 0.0
        self._grab_protestado = False
        self._grab_lifted = False
        self._perch_target: tuple[str, QRect, int] | None = None  # ("screen"/"window", rect, hwnd)
        self._perch_hwnd: int = 0
        self._perch_offset_x: float = 0.0
        self._ledge_timer = 0.0
        self._ledge_timeout = 0.0
        self._sit_until = 0.0
        self._lie_until = 0.0
        self._stretch_until = 0.0
        self._post_stand_action: str | None = None
        self._post_stand_at: float = 0.0
        self._pat_until = 0.0
        self._pat_last_x: float | None = None
        self._pat_accum = 0.0
        self._pat_alt: int = 0
        self._ultima_voz_reaccion: float = 0.0
        self._hover_interactive = False
        self._click_through_actual = True
        self._drag_last_x: float | None = None
        self._drag_last_t: float = 0.0
        self._fall_velocity = 0.0
        self._fall_start_y = 0.0
        self._doze_timer = 0.0
        self._doze_face_timer = 0.0
        self._doze_quiet = True
        self._fullscreen_covering = False
        self._click_through_forzado = False
        
        # Glances / look-at behavior (cursor cercano + clicks lejanos en ventanas)
        self._next_glance_time = 0.0
        self._glance_active = False
        self._glance_end_time = 0.0
        self._idle_micro_move_timer = 0.0
        self._lbutton_prev = False
        self._cursor_cerca_prev = False
        self._ultimo_envio_mirada = 0.0
        self._mirada_click_hasta = 0.0
        self._ultima_reaccion_cursor = 0.0
        
        # Movement state tracking for VRM
        self._moving = False
        self._move_start_time = 0.0
        self._ultimo_envio_vel = 0.0
        self._vel_enviada = -1.0

        # --- Ventana ---
        self.setWindowTitle("Atenea")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.setStyleSheet("background: transparent;")

        self._pantalla_nombre: str = ""
        self._actualizar_geometria_pantallas(adaptar_tamano=True)
        # Posición inicial: abajo, centrada sobre la barra de tareas
        self._x = float(self._pantalla.center().x() - self._ancho / 2)
        self._y = self._suelo_y
        self.move(int(self._x), int(self._y))

        # --- WebView ---
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.webview = QWebEngineView(self)
        self.webview.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        # Dejar pasar TODOS los clicks/arrastres directamente a OverlayDesktop para cargar/acariciar a Atenea
        self.webview.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.webview.setStyleSheet("background: transparent;")
        self.webview.page().setBackgroundColor(QColor(0, 0, 0, 0))
        self.webview.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)

        # Cursor por defecto: mano abierta para indicar que se puede cargar
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        sep = "&" if "?" in self.avatar_url else "?"
        self.webview.load(QUrl(f"{self.avatar_url}{sep}v={int(time.time())}"))
        self.webview.loadFinished.connect(self._al_cargar)
        self.webview.renderProcessTerminated.connect(self._al_reiniciar_render)
        lay.addWidget(self.webview)

        # --- Movimiento ---
        self._pausa_hasta = 0.0
        self._necesita_objetivo = False
        self._objetivo = (self._x, self._y)
        self._velocidad = 90.0
        self._ultimo_envio_facing = 0.0
        self._elegir_objetivo(inicial=True)

        self._timer = QTimer(self)
        self._timer.setInterval(33)  # ~30 FPS
        self._timer.timeout.connect(self._tick)
        self._timer.start()

        # --- Hotkey Ctrl+Alt+D ---
        self._hotkey_timer = QTimer(self)
        self._hotkey_timer.setInterval(120)
        self._hotkey_timer.timeout.connect(self._poll_hotkey)
        self._hotkey_timer.start()

        # --- Vigilar backend ---
        pid_txt = (os.environ.get("ATENEA_PADRE_PID", "") or "").strip()
        self._padre_pid = int(pid_txt) if pid_txt.isdigit() else 0
        if self._padre_pid:
            self._padre_timer = QTimer(self)
            self._padre_timer.setInterval(3000)
            self._padre_timer.timeout.connect(self._vigilar_padre)
            self._padre_timer.start()

        # --- Fullscreen detection (auto click-through over games) ---
        if CONFIG.fullscreen_check_enabled and sys.platform == "win32":
            self._fs_timer = QTimer(self)
            self._fs_timer.setInterval(CONFIG.fullscreen_check_interval_ms)
            self._fs_timer.timeout.connect(self._check_fullscreen_covering)
            self._fs_timer.start()

        QTimer.singleShot(0, lambda: self._aplicar_click_through(True))

    # ------------------------------------------------------------------ JS
    @staticmethod
    def _url_avatar(base: str) -> str:
        """Añade parámetros de bajo consumo si no vienen ya en la URL."""
        extra: list[str] = []
        if "fps=" not in base:
            extra.append("fps=60")
        if "poll=" not in base:
            extra.append("poll=50")
        if "desktop=" not in base:
            extra.append("desktop=1")  # Mantiene lip-sync/emociones/gestos activos junto con locomoción desktop
        if not extra:
            return base
        sep = "&" if "?" in base else "?"
        return base + sep + "&".join(extra)

    def paintEvent(self, _event) -> None:  # noqa: N802
        """Limpia explícitamente el backing store transparente para evitar estelas en Windows."""
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        p.fillRect(self.rect(), Qt.GlobalColor.transparent)
        p.end()

    def _al_reiniciar_render(self, status, exit_code: int) -> None:
        """Recarga el avatar si el proceso GPU/WebEngine se reinicia (p. ej. al cambiar VRAM del LLM)."""
        logger.warning("WebEngine render terminado (%s, code=%s); recargando avatar", status, exit_code)
        QTimer.singleShot(450, lambda: self.webview.load(QUrl(self.avatar_url)))

    def _al_cargar(self, ok: bool) -> None:
        if not ok:
            logger.warning("No se pudo cargar el avatar en el overlay")
            return
        logger.info("Avatar cargado en overlay desktop")
        # Transparencia real del documento.
        self.webview.page().runJavaScript(
            """
            document.documentElement.classList.add('transparent');
            document.body.classList.add('transparent');
            document.documentElement.style.background = 'transparent';
            document.body.style.background = 'transparent';
            document.documentElement.style.overflow = 'hidden';
            document.body.style.overflow = 'hidden';
            """
        )
        # Encuadre de cuerpo completo con holgura para botas, cabeza y brazos al estirarse.
        # No inyectar velocidad/estado congelado aquí (el VRM puede tardar varios segundos en cargar
        # y el estado vivo lo sincroniza _tick() solo cuando la ventana realmente avanza).
        alto_ini = int(self._alto)
        self.webview.page().runJavaScript(
            f"""
            (function () {{
                let intentos = 0;
                const id = setInterval(function () {{
                    intentos += 1;
                    if (window.ateneaCamera) {{
                        window.ateneaCamera({{ dist: 3.68, targetY: 0.89, pitch: 0.02, yaw: 0 }});
                        if (window.ateneaMoveSpeed) {{ window.ateneaMoveSpeed(0.0, {alto_ini}); }}
                        if (window.ateneaSetState) {{ window.ateneaSetState('idle', 0.2); }}
                        if (window.ateneaPlayAnim) {{ setTimeout(function () {{ window.ateneaPlayAnim('saluda_iniciar'); }}, 550); }}
                        clearInterval(id);
                    }} else if (intentos > 150) {{
                        clearInterval(id);
                    }}
                }}, 100);
            }})();
            """
        )
        self._facing_enviado = None
        self._vel_enviada = -1.0

    def _inyectar_hooks_vrm(self) -> None:
        """Compatibilidad: los hooks viven de forma nativa en avatar.js sin sobreescribirlos."""
        return

    def _js(self, codigo: str) -> None:
        if hasattr(self, "webview"):
            self.webview.page().runJavaScript(codigo)

    def _set_estado(self, nuevo: str, blend: float = 0.3, *, forzar: bool = False) -> None:
        """Cambia estado del avatar con blending suave."""
        if not forzar and nuevo == self._estado:
            return
        self._estado_anterior = self._estado
        self._estado = nuevo
        if nuevo not in (AvatarState.WALK, AvatarState.TROT, AvatarState.PERCH):
            self._enviar_velocidad(0.0, forzar=True)
        self._js(f"window.ateneaSetState && window.ateneaSetState('{nuevo}', {blend});")
        logger.debug("Avatar estado: %s -> %s", self._estado_anterior, nuevo)

    def _orientar(self, sentido: int, *, forzar: bool = False) -> None:
        """Envía orientación al avatar VRM (1 = derecha, -1 = izquierda, 0 = frente) sin perder cambios."""
        sentido_int = 1 if sentido > 0 else (-1 if sentido < 0 else 0)
        self._facing = sentido_int
        ahora = time.monotonic()
        cambio = sentido_int != self._facing_enviado
        if forzar or cambio or (ahora - self._ultimo_envio_facing > 0.35):
            self._facing_enviado = sentido_int
            self._ultimo_envio_facing = ahora
            self._js(f"window.ateneaFacing && window.ateneaFacing({float(sentido_int)});")

    # --------------------------------------------------- Geometría / Pantallas
    def _calcular_tamano_para_pantalla(self, rect_avail: QRect) -> tuple[int, int]:
        """Escala el widget proporcionalmente al alto útil del monitor (soporta 768p, 1080p, 1440p, 4K)."""
        alto = max(250, min(640, int(rect_avail.height() * 0.53)))
        ancho = max(225, int(alto * 0.90))
        return ancho, alto

    def _screen_mas_cercana(self, punto: QPoint):
        """Devuelve el QScreen que contiene `punto`, o el más cercano por distancia (nunca salta a primaria por error)."""
        scr = QGuiApplication.screenAt(punto)
        if scr is not None:
            return scr
        pantallas = QGuiApplication.screens()
        if not pantallas:
            return QGuiApplication.primaryScreen()

        def dist2(s) -> int:
            r = s.geometry()
            cx = max(r.left(), min(r.right(), punto.x()))
            cy = max(r.top(), min(r.bottom(), punto.y()))
            return (punto.x() - cx) ** 2 + (punto.y() - cy) ** 2

        return min(pantallas, key=dist2)

    def _actualizar_geometria_pantallas(
        self,
        *,
        punto_ref: QPoint | None = None,
        adaptar_tamano: bool = False,
    ) -> None:
        """Actualiza rectángulos de pantallas, adapta tamaño al monitor actual y recalcula `_suelo_y` sobre su barra."""
        pantallas = QGuiApplication.screens()
        # availableGeometry = área de trabajo (excluye barra de tareas) -> para movimiento X y suelo Y
        self._pantallas = [s.availableGeometry() for s in pantallas]
        # geometry = pantalla completa (incluye barra de tareas) -> para detección de fullscreen real
        self._pantallas_full = [s.geometry() for s in pantallas]

        if punto_ref is not None:
            ref = punto_ref
        elif hasattr(self, "_x") and hasattr(self, "_y") and hasattr(self, "_ancho"):
            ref = QPoint(int(self._x + self._ancho / 2), int(self._y + self._alto / 2))
        else:
            ref = QCursor.pos()

        scr = self._screen_mas_cercana(ref)
        self._pantalla = scr.availableGeometry()
        self._pantalla_full = scr.geometry()

        nombre_scr = scr.name()
        cambio_monitor = nombre_scr != getattr(self, "_pantalla_nombre", "")
        self._pantalla_nombre = nombre_scr

        nuevo_ancho, nuevo_alto = self._calcular_tamano_para_pantalla(self._pantalla)
        if not hasattr(self, "_ancho") or not hasattr(self, "_alto"):
            self._ancho, self._alto = nuevo_ancho, nuevo_alto
            self.resize(self._ancho, self._alto)
        elif (adaptar_tamano or cambio_monitor) and (nuevo_ancho != self._ancho or nuevo_alto != self._alto):
            viejo_ancho, viejo_alto = self._ancho, self._alto
            cx = self._x + viejo_ancho * 0.5
            cy = self._y + viejo_alto * 0.5
            self._ancho, self._alto = nuevo_ancho, nuevo_alto
            self.resize(self._ancho, self._alto)
            if self._arrastre is not None and viejo_ancho > 0 and viejo_alto > 0:
                # Mantener el punto de agarre proporcional bajo el cursor al cruzar a un monitor más chico/grande
                self._arrastre = QPoint(
                    int(round(self._arrastre.x() * (nuevo_ancho / viejo_ancho))),
                    int(round(self._arrastre.y() * (nuevo_alto / viejo_alto))),
                )
            else:
                self._x = max(
                    float(self._pantalla.left() + 8),
                    min(float(self._pantalla.right() - self._ancho - 8), cx - self._ancho * 0.5),
                )
                self._y = cy - self._alto * 0.5

        # Suelo exacto ENCIMA de la barra de tareas del monitor actual (sin cubrirla ni hundirse)
        self._suelo_y = float(self._pantalla.bottom() - self._alto)
        if hasattr(self, "_objetivo"):
            self._objetivo = (
                max(float(self._pantalla.left() + 8), min(float(self._pantalla.right() - self._ancho - 8), float(self._objetivo[0]))),
                self._suelo_y,
            )
        if hasattr(self, "_y") and self._arrastre is None and self._estado not in (AvatarState.LEDGE, AvatarState.FALL):
            if self._y > self._suelo_y:
                self._y = self._suelo_y
                self.move(int(round(self._x)), int(round(self._y)))

    def _enumerar_ventanas_visibles(self) -> list[tuple[int, QRect]]:
        """Win32: lista (hwnd, rect) de ventanas visibles útiles del escritorio (excluye la nuestra)."""
        if sys.platform != "win32":
            return []
        try:
            import ctypes
            import ctypes.wintypes
            user32 = ctypes.windll.user32
            rects: list[tuple[int, QRect]] = []
            hwnd_self = int(self.winId())

            def enum_cb(hwnd, _):
                if hwnd == hwnd_self:
                    return True
                if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                    return True
                length = user32.GetWindowTextLengthW(hwnd)
                if length <= 0:
                    return True
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = (buf.value or "").strip().lower()
                if title in ("program manager", "atenea", "kyndred", "atenea desktop overlay"):
                    return True
                r = ctypes.wintypes.RECT()
                if user32.GetWindowRect(hwnd, ctypes.byref(r)):
                    w = r.right - r.left
                    h = r.bottom - r.top
                    if w > 240 and h > 160:
                        style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
                        if not (style & WS_POPUP and w > 1800):
                            rects.append((int(hwnd), QRect(r.left, r.top, w, h)))
                return True

            EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            user32.EnumWindows(EnumWindowsProc(enum_cb), 0)
            return rects
        except Exception:
            return []

    def _rect_ventana(self, hwnd: int) -> QRect | None:
        """Devuelve el rect actual de un HWND visible y no minimizado, o None si desapareció."""
        if sys.platform != "win32" or not hwnd:
            return None
        try:
            import ctypes
            import ctypes.wintypes
            user32 = ctypes.windll.user32
            if not user32.IsWindow(hwnd) or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                return None
            r = ctypes.wintypes.RECT()
            if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
                return None
            w = r.right - r.left
            h = r.bottom - r.top
            if w < 100 or h < 80:
                return None
            return QRect(r.left, r.top, w, h)
        except Exception:
            return None

    # ------------------------------------------------------- Movimiento / IA
    def _banda_suelo(self) -> tuple[float, float]:
        """Suelo fijo: siempre la barra de tareas (Y constante)."""
        return self._suelo_y, self._suelo_y

    def _elegir_objetivo(self, inicial: bool = False) -> None:
        """Elige siguiente destino: solo horizontal (X), Y fijo en el suelo."""
        self._actualizar_geometria_pantallas()
        margen = 14
        izq = float(self._pantalla.left() + margen)
        der = float(max(izq, self._pantalla.right() - self._ancho - margen))

        # 1. Intentar sentarse en el borde superior de una ventana visible (estilo Kyndred)
        if CONFIG.perch_enabled and not inicial and self._estado not in (
            AvatarState.LEDGE, AvatarState.FALL, AvatarState.GRABBED,
            AvatarState.HELICOPTER, AvatarState.DOZE, AvatarState.SIT_TASKBAR,
            AvatarState.SIT_CROSSED, AvatarState.SIT_KNEES, AvatarState.SIT_CHILL,
        ):
            perch = self._buscar_perching()
            if perch:
                self._perch_target = perch
                self._iniciar_perching(*perch)
                return

        # 1b. Sentarse (rodillas, chill, cruzada o barra) o acostarse directamente sobre la barra de tareas
        if not inicial and self._estado not in (
            AvatarState.SIT_TASKBAR, AvatarState.SIT_CROSSED, AvatarState.SIT_KNEES,
            AvatarState.SIT_CHILL, AvatarState.LIE_DOWN, AvatarState.LEDGE, AvatarState.FALL,
            AvatarState.GRABBED, AvatarState.HELICOPTER, AvatarState.DOZE,
        ):
            roll = random.random()
            if roll < CONFIG.sit_taskbar_chance:
                pick = random.random()
                if pick < 0.34:
                    self._iniciar_sentada_rodillas()
                elif pick < 0.62:
                    self._iniciar_sentada_chill()
                elif pick < 0.84:
                    self._iniciar_sentada_cruzada()
                else:
                    self._iniciar_sentada_barra()
                return
            if roll < CONFIG.sit_taskbar_chance + CONFIG.lie_down_chance:
                self._iniciar_acostada()
                return

        # 2. Comportamiento normal: cursor (raro) o aleatorio - SOLO X (garantizar distancia >= 160 px)
        if not inicial and random.random() < CONFIG.cursor_seek_chance:
            cursor = QCursor.pos()
            tx = float(cursor.x()) - self._ancho / 2.0
        else:
            tx = random.uniform(izq, der)
            # Evitar destinos demasiado cerca que hagan micro-pasos sin avanzar
            for _ in range(6):
                if abs(tx - self._x) >= 160.0 or (der - izq) < 220.0:
                    break
                tx = random.uniform(izq, der)

        tx = max(izq, min(der, tx))
        self._perch_target = None
        self._objetivo = (tx, self._suelo_y)

        # Si el destino quedó demasiado cerca (pantalla muy estrecha), pausar en IDLE en vez de caminar en el sitio
        if abs(tx - self._x) < 12.0:
            self._orientar(0)
            self._enviar_velocidad(0.0, forzar=True)
            self._set_estado(AvatarState.IDLE, 0.35)
            self._pausa_hasta = time.monotonic() + random.uniform(*CONFIG.pause_range_s)
            self._necesita_objetivo = True
            return

        # Velocidad: walk normal o trot ocasional (siempre horizontal sobre la barra de tareas)
        self._y = self._suelo_y
        if random.random() < CONFIG.trot_chance:
            self._velocidad = CONFIG.trot_speed
            self._set_estado(AvatarState.TROT, 0.2)
        else:
            self._velocidad = random.uniform(*CONFIG.walk_speed_range)
            self._set_estado(AvatarState.WALK, 0.2)
        self._orientar(1 if tx > self._x else -1, forzar=True)
        
        # Programar siguiente glance
        self._programar_glance()
        
        # Reset idle micro-move timer
        self._idle_micro_move_timer = time.monotonic() + random.uniform(3.0, 8.0)

    def _reaccionar_con_voz(
        self,
        texto: str,
        *,
        emocion: str = "",
        gesto: str = "",
        duracion: float = 0.0,
        cooldown: float = 2.8,
        hablar: bool = True,
    ) -> None:
        """Muestra el globo de diálogo sobre Atenea y dispara voz TTS en segundo plano sin bloquear la UI."""
        msg = (texto or "").strip()
        if msg:
            js_txt = json.dumps(msg, ensure_ascii=False)
            self._js(f"window.ateneaSayBubble && window.ateneaSayBubble({js_txt}, {float(duracion):.2f});")
        if not hablar or not msg:
            return
        ahora = time.monotonic()
        if (ahora - self._ultima_voz_reaccion) < cooldown:
            return
        self._ultima_voz_reaccion = ahora
        payload = json.dumps(
            {
                "texto": msg,
                "emocion": emocion,
                "gesto": gesto,
                "hablar": True,
                "solo_overlay": True,
            },
            ensure_ascii=False,
        ).encode("utf-8")
        url = f"{_backend_url()}/overlay/avatar/reaccion"

        def _post() -> None:
            try:
                req = urllib.request.Request(
                    url,
                    data=payload,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=4) as resp:  # noqa: S310 - localhost backend
                    if resp.status == 200:
                        return
            except Exception:
                pass
            # Respaldo instantáneo local: si el backend aún no reinició, reproducir el WAV pre-generado directo
            try:
                audio_dir = _RAIZ / "assets" / "avatar_vrm" / "atenea" / "audio_reacciones"
                man_path = audio_dir / "manifest.json"
                if man_path.is_file():
                    clips = (json.loads(man_path.read_text(encoding="utf-8")).get("clips") or {})
                    info = clips.get(msg)
                    if info and info.get("file"):
                        wav_p = audio_dir / str(info["file"])
                        if wav_p.is_file():
                            from app.voz import tts_local
                            if not tts_local.esta_reproduciendo():
                                tts_local.reproducir_audio_local(wav_p.read_bytes(), texto=msg)
            except Exception:
                pass

        threading.Thread(target=_post, daemon=True, name="overlay-reaccion-voz").start()

    def _programar_glance(self) -> None:
        """Programa el próximo glance al cursor."""
        if not CONFIG.glance_enabled:
            self._next_glance_time = float('inf')
            return
        ahora = time.monotonic()
        interval = random.uniform(*CONFIG.glance_interval_s)
        self._next_glance_time = ahora + interval

    def _buscar_perching(self) -> tuple[str, QRect, int] | None:
        """Busca el borde superior de una ventana visible con espacio encima para sentarse (estilo Kyndred)."""
        if random.random() > CONFIG.perch_chance:
            return None

        candidatos: list[tuple[str, QRect, int]] = []
        min_top = self._pantalla.top() + int(self._alto * 0.45)
        max_top = int(self._suelo_y + self._alto * 0.45)

        for hwnd, wr in self._enumerar_ventanas_visibles():
            # Solo ventanas dentro de nuestra pantalla actual y con espacio encima para el torso/cabeza
            if wr.right() < self._pantalla.left() + 80 or wr.left() > self._pantalla.right() - 80:
                continue
            if min_top <= wr.top() <= max_top and wr.width() >= int(self._ancho * 0.85):
                candidatos.append(("window", QRect(wr.left(), wr.top(), wr.width(), 1), hwnd))

        if candidatos:
            return random.choice(candidatos)
        return None

    def _iniciar_perching(self, tipo: str, rect: QRect, hwnd: int = 0) -> None:
        """Inicia estado perch/ledge sobre el borde superior de una ventana, siempre dentro del área visible."""
        min_x = float(self._pantalla.left() + 8)
        max_x = float(max(min_x, self._pantalla.right() - self._ancho - 8))
        min_y = float(self._pantalla.top() + 4)
        max_y = self._suelo_y

        if tipo == "window":
            # Elegir un punto cómodo a lo largo del borde superior de la ventana
            margen_w = min(40, max(0, (rect.width() - self._ancho) // 4))
            lo_x = rect.left() + margen_w
            hi_x = max(lo_x, rect.right() - self._ancho - margen_w)
            tx = float(random.uniform(lo_x, hi_x))
            # Alinear caderas de Atenea con el borde superior de la ventana (~68% de la altura del widget)
            ty = float(rect.top() - int(self._alto * 0.68))
            self._perch_hwnd = hwnd
            self._perch_offset_x = tx - float(rect.left())
        else:
            tx = float(self._x)
            ty = self._suelo_y
            self._perch_hwnd = 0

        tx = max(min_x, min(max_x, tx))
        ty = max(min_y, min(max_y, ty))

        self._objetivo = (tx, ty)
        self._velocidad = random.uniform(110.0, 155.0)
        self._set_estado(AvatarState.PERCH, 0.3)
        self._ledge_timeout = time.monotonic() + random.uniform(*CONFIG.ledge_time_s)

    def _actualizar_hover_interactivo(self, ahora: float) -> None:
        """Click-through inteligente estilo Kyndred con histéresis para evitar parpadeo DWM."""
        if self._fullscreen_covering or self._interaccion or self._arrastre is not None:
            return
        cur = QCursor.pos()
        # Histéresis de 18px al salir para evitar alternancias rápidas cerca del borde
        pad = 18.0 if self._hover_interactive else 0.0
        if self._estado in (AvatarState.LIE_DOWN, AvatarState.SIT_CHILL, AvatarState.SIT_KNEES):
            # Acostada o sentada relajada ocupa más ancho en la mitad inferior de la ventana
            body_x1 = self._x + self._ancho * 0.04 - pad
            body_x2 = self._x + self._ancho * 0.96 + pad
            body_y1 = self._y + self._alto * 0.36 - pad
            body_y2 = self._y + self._alto * 1.00 + pad
        else:
            body_x1 = self._x + self._ancho * 0.16 - pad
            body_x2 = self._x + self._ancho * 0.84 + pad
            body_y1 = self._y + self._alto * 0.10 - pad
            body_y2 = self._y + self._alto * 0.98 + pad
        sobre_cuerpo = (body_x1 <= cur.x() <= body_x2) and (body_y1 <= cur.y() <= body_y2)

        if sobre_cuerpo != self._hover_interactive or self._click_through_actual == sobre_cuerpo:
            self._hover_interactive = sobre_cuerpo
            self._aplicar_click_through(not sobre_cuerpo, reposition=False)

        # Detección de caricia en la cabeza (alterna enamorada <-> ruborizada tímida pidiendo que la dejen en paz)
        sobre_cabeza = sobre_cuerpo and (cur.y() <= self._y + self._alto * 0.42)
        if sobre_cabeza and self._estado not in (AvatarState.GRABBED, AvatarState.FALL, AvatarState.HELICOPTER):
            if self._pat_last_x is not None:
                dx = abs(cur.x() - self._pat_last_x)
                if 2 <= dx <= 60:
                    self._pat_accum += dx
                    if self._pat_accum >= 75:
                        self._pat_accum = 0.0
                        self._ultima_interaccion = ahora
                        if self._estado == AvatarState.DOZE:
                            self._despertar_doze("pat")
                        else:
                            nueva_sesion = self._estado != AvatarState.PAT
                            self._pat_until = ahora + 2.4
                            self._set_estado(AvatarState.PAT, 0.25)
                            if nueva_sesion:
                                modo_timida = (self._pat_alt % 2) == 1
                                self._pat_alt += 1
                                if modo_timida:
                                    self._js("window.ateneaGesture && window.ateneaGesture('pat_shy');")
                                    self._reaccionar_con_voz(
                                        random.choice(_FRASES_PAT_SHY),
                                        emocion="shy_pout",
                                        gesto="negar",
                                        duracion=3.4,
                                        cooldown=3.2,
                                    )
                                else:
                                    self._js("window.ateneaGesture && window.ateneaGesture('pat_love');")
                                    self._reaccionar_con_voz(
                                        random.choice(_FRASES_PAT_LOVE),
                                        emocion="alegre",
                                        duracion=3.0,
                                        cooldown=3.2,
                                    )
            self._pat_last_x = float(cur.x())
        else:
            self._pat_last_x = None
            self._pat_accum = max(0.0, self._pat_accum - 6.0)

    def _actualizar_atencion_cursor_y_clicks(self, ahora: float) -> None:
        """Voltea cara/ojos hacia el cursor cuando está cerca y mira la ventana al detectar un click lejano."""
        if self._estado in (AvatarState.GRABBED, AvatarState.FALL, AvatarState.HELICOPTER):
            return
        cur = QCursor.pos()
        # Posición aproximada de la cabeza de Atenea en pantalla según su postura
        if self._estado == AvatarState.LIE_DOWN:
            head_x = self._x + self._ancho * 0.62
            head_y = self._y + self._alto * 0.72
        elif self._estado in (AvatarState.SIT_TASKBAR, AvatarState.SIT_CROSSED, AvatarState.SIT_KNEES, AvatarState.SIT_CHILL, AvatarState.DOZE):
            head_x = self._x + self._ancho * 0.50
            head_y = self._y + (self._alto * 0.46 if self._estado in (AvatarState.SIT_CHILL, AvatarState.SIT_KNEES) else self._alto * 0.36)
        else:
            head_x = self._x + self._ancho * 0.50
            head_y = self._y + self._alto * 0.24

        en_widget = (
            self._x <= cur.x() <= self._x + self._ancho
            and self._y <= cur.y() <= self._y + self._alto
        )

        # 1. Detectar click izquierdo global lejano -> voltear a ver la ventana / punto donde hiciste click
        if sys.platform == "win32":
            try:
                import ctypes
                import ctypes.wintypes
                user32 = ctypes.windll.user32
                pulsado = bool(user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000)
                if pulsado and not self._lbutton_prev and not en_widget:
                    tx, ty = float(cur.x()), float(cur.y())
                    hwnd_fg = user32.GetForegroundWindow()
                    if hwnd_fg and hwnd_fg != int(self.winId()):
                        r = ctypes.wintypes.RECT()
                        if user32.GetWindowRect(hwnd_fg, ctypes.byref(r)):
                            w = r.right - r.left
                            h = r.bottom - r.top
                            if 120 < w < self._pantalla.width() + 200 and h > 100:
                                # Mirar hacia un punto entre tu click y el centro de esa ventana
                                cx_w = r.left + w * 0.5
                                cy_w = r.top + h * 0.42
                                tx = tx * 0.65 + cx_w * 0.35
                                ty = ty * 0.65 + cy_w * 0.35
                    nx = max(-1.0, min(1.0, (tx - head_x) / 360.0))
                    ny = max(-1.0, min(1.0, (ty - head_y) / 280.0))
                    self._mirada_click_hasta = ahora + 2.6
                    self._ultimo_envio_mirada = ahora
                    self._js(f"window.ateneaLookAtScreen && window.ateneaLookAtScreen({nx:.3f}, {ny:.3f}, 2.8);")
                    self._js("window.ateneaExpression && window.ateneaExpression('curious', 0.55, 0.35);")
                self._lbutton_prev = pulsado
            except Exception:
                pass

        # 2. Seguimiento suave de cara y ojos cuando el cursor se acerca a Atenea
        dist_cursor = math.hypot(cur.x() - head_x, cur.y() - head_y)
        cerca = dist_cursor <= 340.0
        if cerca and ahora >= self._mirada_click_hasta:
            if ahora - self._ultimo_envio_mirada >= 0.055:
                self._ultimo_envio_mirada = ahora
                nx = max(-1.0, min(1.0, (cur.x() - head_x) / 250.0))
                ny = max(-1.0, min(1.0, (cur.y() - head_y) / 220.0))
                self._js(f"window.ateneaLookAtScreen && window.ateneaLookAtScreen({nx:.3f}, {ny:.3f}, 0.55);")
            if not self._cursor_cerca_prev and (ahora - self._ultima_reaccion_cursor) > 4.5:
                self._ultima_reaccion_cursor = ahora
                emo = "smile_soft" if self._estado in (AvatarState.LIE_DOWN, AvatarState.SIT_TASKBAR) else "curious"
                self._js(f"window.ateneaExpression && window.ateneaExpression('{emo}', 0.6, 0.3);")
        elif self._cursor_cerca_prev and not cerca and ahora >= self._mirada_click_hasta:
            self._js("window.ateneaExpression && window.ateneaExpression('neutral', 0.35, 0.8);")
        self._cursor_cerca_prev = cerca

    def _tick(self) -> None:
        if not self.isVisible():
            return
        ahora = time.monotonic()

        # Click-through inteligente + caricias en cabeza
        self._actualizar_hover_interactivo(ahora)

        # Limpiar backing store transparente en cada tick para evitar estelas cuando está quieta/acostada
        self.update()

        # Ejecutar acción encadenada después de terminar de levantarse (p. ej. acostada -> pararse -> sentarse)
        if self._post_stand_action and ahora >= self._post_stand_at:
            acc = self._post_stand_action
            self._post_stand_action = None
            if self._estado == AvatarState.IDLE:
                if acc == "sit":
                    self._iniciar_sentada_barra(duracion=35.0)
                    return
                if acc == "sit_knees":
                    self._iniciar_sentada_rodillas(duracion=40.0)
                    return
                if acc == "sit_crossed":
                    self._iniciar_sentada_cruzada(duracion=40.0)
                    return
                if acc == "sit_chill":
                    self._iniciar_sentada_chill(duracion=40.0)
                    return
                elif acc == "lie":
                    self._iniciar_acostada(duracion=45.0)
                    return
                elif acc == "stretch":
                    self._iniciar_estiramiento()
                    return

        # Atención reactiva al cursor cercano y a clicks lejanos en ventanas
        self._actualizar_atencion_cursor_y_clicks(ahora)

        # --- Estado PAT (caricia): volver a idle/sit al terminar ---
        if self._estado == AvatarState.PAT:
            if ahora >= self._pat_until:
                self._set_estado(AvatarState.IDLE, 0.4)
                self._pausa_hasta = ahora + 1.5
            return

        # --- Estado STRETCH (estiramiento .vrma: alterna entre estirarse y estirarse2) ---
        if self._estado == AvatarState.STRETCH:
            if ahora >= self._stretch_until:
                self._js("window.ateneaStopAnim && window.ateneaStopAnim(0.38);")
                self._set_estado(AvatarState.IDLE, 0.35)
                self._elegir_objetivo()
            return

        # --- Estado SIT_TASKBAR / SIT_CROSSED / SIT_KNEES / SIT_CHILL (sentada en la barra de tareas) ---
        if self._estado in (AvatarState.SIT_TASKBAR, AvatarState.SIT_CROSSED, AvatarState.SIT_KNEES, AvatarState.SIT_CHILL):
            if ahora >= self._sit_until:
                if random.random() < CONFIG.stretch_chance:
                    self._iniciar_estiramiento()
                else:
                    self._set_estado(AvatarState.IDLE, 0.4)
                    self._elegir_objetivo()
            return

        # --- Estado LIE_DOWN (acostada descansando sobre la barra de tareas) ---
        if self._estado == AvatarState.LIE_DOWN:
            if ahora >= self._lie_until:
                # Estiramiento acostada breve tras descansar largo rato, luego pararse con calma
                self._moving = False
                self._orientar(0, forzar=True)
                self._enviar_velocidad(0.0, forzar=True)
                self._objetivo = (self._x, self._suelo_y)
                if random.random() < 0.65:
                    self._js("window.ateneaPlayAnim && window.ateneaPlayAnim('estirarse_acostada');")
                    self._pausa_hasta = ahora + 5.2
                else:
                    self._pausa_hasta = ahora + 3.75
                self._necesita_objetivo = True
                self._set_estado(AvatarState.IDLE, 0.5)
            return

        # --- Doze / Idle detection ---
        if CONFIG.doze_enabled and self._estado not in (AvatarState.DOZE, AvatarState.WAKE, AvatarState.GRABBED, AvatarState.HELICOPTER, AvatarState.FALL):
            idle = ahora - self._ultima_interaccion
            if idle > CONFIG.doze_idle_s:
                self._iniciar_doze()
                return

        # --- Estado LEDGE: seguir la ventana donde está sentada y caer si desaparece o expira ---
        if self._estado == AvatarState.LEDGE:
            if self._perch_hwnd:
                wr = self._rect_ventana(self._perch_hwnd)
                if wr is None:
                    # La ventana se cerró o minimizó -> caer estilo Kyndred!
                    self._perch_hwnd = 0
                    self._iniciar_caida_ledge()
                    return
                nx = max(float(self._pantalla.left() + 8), min(float(self._pantalla.right() - self._ancho - 8), float(wr.left()) + self._perch_offset_x))
                ny = max(float(self._pantalla.top() + 4), min(self._suelo_y, float(wr.top() - int(self._alto * 0.68))))
                if abs(nx - self._x) > 1.0 or abs(ny - self._y) > 1.0:
                    self._x, self._y = nx, ny
                    self.move(int(round(self._x)), int(round(self._y)))
            if ahora > self._ledge_timeout:
                self._perch_hwnd = 0
                self._iniciar_caida_ledge()
            return

        # --- Estado FALL: física de caída ---
        if self._estado == AvatarState.FALL:
            self._tick_fall(ahora)
            return

        # --- Estado DOZE: comportamiento pasivo ---
        if self._estado == AvatarState.DOZE:
            self._tick_doze(ahora)
            return

        # --- Estado GRABBED o mouse presionado sobre Atenea: gestionado por eventos mouse ---
        if self._estado == AvatarState.GRABBED or self._arrastre is not None:
            return

        # Seguro de gravedad: si por cualquier motivo quedó arriba de la barra sin estar agarrada ni sentada en ventana, caer
        if self._estado not in (AvatarState.LEDGE, AvatarState.FALL) and self._y < self._suelo_y - 4.0:
            self._iniciar_caida_ledge()
            return

        # --- Glances (miradas al cursor) ---
        if CONFIG.glance_enabled and self._estado in (AvatarState.IDLE, AvatarState.IDLE_SWAY, AvatarState.WALK, AvatarState.TROT, AvatarState.PERCH):
            if not self._glance_active and ahora >= self._next_glance_time:
                # Iniciar glance
                if random.random() < CONFIG.glance_chance_when_idle or self._estado in (AvatarState.WALK, AvatarState.TROT):
                    self._iniciar_glance(ahora)
            elif self._glance_active and ahora >= self._glance_end_time:
                # Terminar glance
                self._terminar_glance()

        # --- Micro-movimientos en idle ---
        if CONFIG.idle_micro_move_enabled and self._estado in (AvatarState.IDLE, AvatarState.IDLE_SWAY) and ahora >= self._idle_micro_move_timer:
            if random.random() < CONFIG.idle_micro_move_chance:
                self._hacer_micro_movimiento()
            self._idle_micro_move_timer = ahora + random.uniform(3.0, 8.0)

        # --- Movimiento normal ---
        if ahora < self._pausa_hasta:
            # En pausa: permanecer quieta en IDLE o IDLE_SWAY (nunca caminar en el sitio)
            if self._moving or self._estado in (AvatarState.WALK, AvatarState.TROT):
                self._moving = False
                self._enviar_velocidad(0.0, forzar=True)
                self._orientar(0)
                estado_pausa = AvatarState.IDLE_SWAY if random.random() < CONFIG.idle_sway_chance else AvatarState.IDLE
                self._set_estado(estado_pausa, 0.45)
            return

        if self._necesita_objetivo:
            self._necesita_objetivo = False
            self._elegir_objetivo()
            return

        tx, _ty = self._objetivo
        # Caminata estrictamente horizontal sobre la barra: medir solo |dx| para que un cambio de _suelo_y jamás la trabe oscilando
        tx = max(float(self._pantalla.left() + 8), min(float(self._pantalla.right() - self._ancho - 8), float(tx)))
        dx = tx - self._x
        dist = abs(dx)

        if dist < 2.0:
            self._x, self._y = tx, self._suelo_y
            self.move(int(round(self._x)), int(round(self._y)))
            self._enviar_velocidad(0.0, forzar=True)

            # Si estábamos perchando, pasar a LEDGE
            if self._estado == AvatarState.PERCH and self._perch_target:
                self._set_estado(AvatarState.LEDGE, 0.5)
                self._ledge_timeout = ahora + random.uniform(*CONFIG.ledge_time_s)
                self._js("window.ateneaGesture && window.ateneaGesture('perch');")
            else:
                self._pausa_hasta = ahora + random.uniform(*CONFIG.pause_range_s)
                self._necesita_objetivo = True
                self._orientar(0, forzar=True)
                r_idle = random.random()
                if r_idle < 0.45:
                    # Alternar entre los 5 balanceos naturales .vrma de la carpeta
                    clip_bal = random.choice(("balanceo1", "balanceo2", "balanceo3", "balanceo4", "balanceo5"))
                    self._set_estado(AvatarState.IDLE, 0.45)
                    self._js(f"window.ateneaPlayAnim && window.ateneaPlayAnim('{clip_bal}');")
                elif r_idle < 0.72:
                    self._set_estado(AvatarState.IDLE_SWAY, 0.45)
                elif r_idle < 0.84:
                    clip_expr = random.choice(("posando", "sonrisa_timida", "estirarse", "estirarse2"))
                    self._set_estado(AvatarState.IDLE, 0.40)
                    self._js(f"window.ateneaPlayAnim && window.ateneaPlayAnim('{clip_expr}');")
                    self._pausa_hasta = max(self._pausa_hasta, ahora + 4.4)
                else:
                    self._set_estado(AvatarState.IDLE, 0.40)
                self._objetivo = (self._x, self._suelo_y)
            self._moving = False
            return

        # Movimiento activo estrictamente horizontal sobre la barra de tareas (nunca de lado mirando al frente)
        sentido = 1 if dx > 0 else -1
        self._orientar(sentido)

        if not self._moving:
            self._moving = True
            self._move_start_time = ahora
            if self._estado not in (AvatarState.WALK, AvatarState.TROT, AvatarState.PERCH):
                self._set_estado(AvatarState.WALK, 0.2)

        freno = min(1.0, max(0.35, dist / 45.0))
        vel_actual = self._velocidad * freno
        paso = min(dist, vel_actual * 0.033)
        prev_x_px = int(round(self._x))
        prev_x = self._x
        self._x += (1.0 if dx > 0 else -1.0) * paso
        self._y = self._suelo_y
        nuevo_x_px = int(round(self._x))
        self.move(nuevo_x_px, int(round(self._y)))
        vel_real = abs(self._x - prev_x) / 0.033 if abs(nuevo_x_px - prev_x_px) >= 1 else 0.0
        if vel_real < 6.0:
            self._enviar_velocidad(0.0, forzar=True)
            if self._estado in (AvatarState.WALK, AvatarState.TROT):
                self._set_estado(AvatarState.IDLE, 0.25)
        else:
            if self._estado not in (AvatarState.WALK, AvatarState.TROT):
                self._set_estado(AvatarState.WALK, 0.2)
            else:
                # Re-afirmar estado de marcha si JS arrancó en idle tras cargar el VRM
                if ahora - self._ultimo_envio_vel >= 0.12:
                    self._js(f"window.ateneaSetState && window.ateneaSetState('{self._estado}', 0.2);")
            self._enviar_velocidad(vel_real)

    def _enviar_velocidad(self, px_s: float, forzar: bool = False) -> None:
        """Envía la velocidad real de desplazamiento al VRM (heartbeat cada 0.12s mientras avanza)."""
        ahora = time.monotonic()
        intervalo = 0.12 if px_s > 6.0 else 0.25
        if not forzar and abs(px_s - self._vel_enviada) < 4.0 and (ahora - self._ultimo_envio_vel) < intervalo:
            return
        self._vel_enviada = px_s
        self._ultimo_envio_vel = ahora
        self._js(f"window.ateneaMoveSpeed && window.ateneaMoveSpeed({px_s:.1f}, {self._alto});")

    def _iniciar_glance(self, ahora: float) -> None:
        """Inicia una mirada al cursor."""
        self._glance_active = True
        dur = random.uniform(*CONFIG.glance_duration_s)
        self._glance_end_time = ahora + dur
        cursor = QCursor.pos()
        # Convertir cursor a coordenadas normalizadas (-1 a 1)
        norm_x = (cursor.x() - self._pantalla.center().x()) / (self._pantalla.width() / 2)
        norm_y = (cursor.y() - self._pantalla.center().y()) / (self._pantalla.height() / 2)
        # Clampear
        norm_x = max(-1.0, min(1.0, norm_x))
        norm_y = max(-1.0, min(1.0, norm_y))
        # Mirar al cursor suavemente
        self._js(f"window.ateneaLookAtScreen && window.ateneaLookAtScreen({norm_x:.3f}, {norm_y:.3f}, {dur});")
        # Expresión de curiosidad
        self._js(f"window.ateneaExpression && window.ateneaExpression('curious', 0.6, {dur * 0.5});")

    def _terminar_glance(self) -> None:
        """Termina la mirada y vuelve a mirada normal."""
        self._glance_active = False
        self._programar_glance()
        # Volver a expresión neutral
        self._js("window.ateneaExpression && window.ateneaExpression('neutral', 0.4, 1.0);")

    def _iniciar_sentada_barra(self, duracion: float | None = None) -> None:
        self._moving = False
        self._perch_target = None
        self._perch_hwnd = 0
        self._y = self._suelo_y
        self.move(int(round(self._x)), int(round(self._y)))
        self._objetivo = (self._x, self._suelo_y)
        self._orientar(0, forzar=True)
        self._enviar_velocidad(0.0, forzar=True)
        self._sit_until = time.monotonic() + (
            duracion if duracion is not None else random.uniform(*CONFIG.sit_taskbar_time_s)
        )
        self._set_estado(AvatarState.SIT_TASKBAR, 0.45)

    def _iniciar_sentada_chill(self, duracion: float | None = None) -> None:
        self._moving = False
        self._perch_target = None
        self._perch_hwnd = 0
        self._y = self._suelo_y
        self.move(int(round(self._x)), int(round(self._y)))
        self._objetivo = (self._x, self._suelo_y)
        self._orientar(0, forzar=True)
        self._enviar_velocidad(0.0, forzar=True)
        self._sit_until = time.monotonic() + (
            duracion if duracion is not None else random.uniform(*CONFIG.sit_taskbar_time_s)
        )
        self._set_estado(AvatarState.SIT_CHILL, 0.45)

    def _iniciar_sentada_rodillas(self, duracion: float | None = None) -> None:
        self._moving = False
        self._perch_target = None
        self._perch_hwnd = 0
        self._y = self._suelo_y
        self.move(int(round(self._x)), int(round(self._y)))
        self._objetivo = (self._x, self._suelo_y)
        self._orientar(0, forzar=True)
        self._enviar_velocidad(0.0, forzar=True)
        self._sit_until = time.monotonic() + (
            duracion if duracion is not None else random.uniform(*CONFIG.sit_taskbar_time_s)
        )
        self._set_estado(AvatarState.SIT_KNEES, 0.5)

    def _iniciar_sentada_cruzada(self, duracion: float | None = None) -> None:
        self._moving = False
        self._perch_target = None
        self._perch_hwnd = 0
        self._y = self._suelo_y
        self.move(int(round(self._x)), int(round(self._y)))
        self._objetivo = (self._x, self._suelo_y)
        self._orientar(0, forzar=True)
        self._enviar_velocidad(0.0, forzar=True)
        self._sit_until = time.monotonic() + (
            duracion if duracion is not None else random.uniform(*CONFIG.sit_taskbar_time_s)
        )
        self._set_estado(AvatarState.SIT_CROSSED, 0.48)

    def _iniciar_estiramiento(self, clip: str | None = None) -> None:
        """Reemplaza el estiramiento antiguo usando los 2 clips de la carpeta (estirarse / estirarse2)."""
        self._moving = False
        self._perch_target = None
        self._perch_hwnd = 0
        self._y = self._suelo_y
        self.move(int(round(self._x)), int(round(self._y)))
        self._objetivo = (self._x, self._suelo_y)
        self._orientar(0, forzar=True)
        self._enviar_velocidad(0.0, forzar=True)
        elegido = clip or random.choice(("estirarse", "estirarse2"))
        self._stretch_until = time.monotonic() + 3.9
        self._set_estado(AvatarState.STRETCH, 0.35, forzar=True)
        self._js(f"window.ateneaPlayAnim && window.ateneaPlayAnim('{elegido}');")

    def _iniciar_acostada(self, duracion: float | None = None) -> None:
        self._moving = False
        self._perch_target = None
        self._perch_hwnd = 0
        self._y = self._suelo_y
        self.move(int(round(self._x)), int(round(self._y)))
        self._objetivo = (self._x, self._suelo_y)
        self._orientar(0, forzar=True)
        self._enviar_velocidad(0.0, forzar=True)
        self._lie_until = time.monotonic() + (
            duracion if duracion is not None else random.uniform(*CONFIG.lie_down_time_s)
        )
        self._set_estado(AvatarState.LIE_DOWN, 0.5)

    def _hacer_micro_movimiento(self) -> None:
        """Ajuste de peso en el lugar mientras está idle (sin deslizarse de lado mirando al frente)."""
        self._y = self._suelo_y
        self._js("window.ateneaGesture && window.ateneaGesture('weight_shift');")

    def _tick_fall(self, ahora: float) -> None:
        """Física de caída con intensidad proporcional a la altura de caída."""
        dt = 1 / 30.0
        gravity = 1950.0  # px/s^2
        self._fall_velocity += gravity * dt
        self._y += self._fall_velocity * dt

        # Suelo
        _, y_max = self._banda_suelo()
        if self._y >= y_max:
            altura_caida = max(0.0, y_max - self._fall_start_y)
            ref_h = max(180.0, float(self._pantalla.height()) * 0.52)
            # Intensidad de impacto 0.15 (caída bajita) .. 1.0 (soltada desde arriba de la pantalla)
            impacto = max(0.15, min(1.0, max(altura_caida / ref_h, self._fall_velocity / 1350.0)))
            self._y = y_max
            self.move(int(round(self._x)), int(round(self._y)))
            self._js(f"window.ateneaLandImpact && window.ateneaLandImpact({impacto:.3f});")
            self._set_estado(AvatarState.LANDING, 0.12)
            self._js("window.ateneaGesture && window.ateneaGesture('landing');")
            if impacto >= 0.45:
                self._reaccionar_con_voz(
                    random.choice(_FRASES_FALL),
                    emocion="sorprendida",
                    duracion=3.0,
                    cooldown=3.5,
                )
            self._fall_velocity = 0.0
            recup_ms = int(380 + impacto * 1120)
            self._pausa_hasta = ahora + 1.4 + impacto * 1.5
            QTimer.singleShot(recup_ms, lambda: self._post_landing())
        else:
            self.move(int(round(self._x)), int(round(self._y)))
            vel_norm = min(1.0, self._fall_velocity / 1200.0)
            self._js(f"window.ateneaFallSpeed && window.ateneaFallSpeed({vel_norm:.3f});")

    def _post_landing(self) -> None:
        if self._estado == AvatarState.LANDING:
            self._moving = False
            self._enviar_velocidad(0.0, forzar=True)
            self._orientar(0)
            self._objetivo = (self._x, self._y)
            self._necesita_objetivo = True
            self._set_estado(AvatarState.IDLE, 0.35)

    def _tick_doze(self, ahora: float) -> None:
        """Comportamiento en reposo: permanece quieta sobre la barra sin deslizarse de lado."""
        if not self._doze_quiet and ahora > self._doze_face_timer:
            cursor = QCursor.pos()
            self._js(f"window.ateneaLookAt && window.ateneaLookAt({cursor.x()}, {cursor.y()}, 0, 2.0);")
            self._doze_face_timer = ahora + random.uniform(*CONFIG.doze_face_every_s)

    def _iniciar_doze(self) -> None:
        self._doze_quiet = random.random() < CONFIG.doze_quiet_chance
        self._doze_face_timer = time.monotonic() + random.uniform(*CONFIG.doze_face_every_s)
        self._set_estado(AvatarState.DOZE, 0.8)
        self._js("window.ateneaGesture && window.ateneaGesture('doze');")
        # Reducir FPS timer para ahorrar CPU
        self._timer.setInterval(100)  # 10 FPS en doze

    def _despertar_doze(self, razon: str = "interacción") -> None:
        if self._estado != AvatarState.DOZE:
            return
        self._set_estado(AvatarState.WAKE, 0.4)
        self._js("window.ateneaGesture && window.ateneaGesture('wake');")
        self._reaccionar_con_voz(
            random.choice(_FRASES_WAKE),
            emocion="sorprendida",
            duracion=3.2,
            cooldown=3.0,
        )
        self._timer.setInterval(33)  # Restaurar 30 FPS
        self._ultima_interaccion = time.monotonic()
        QTimer.singleShot(1500, lambda: self._elegir_objetivo())

    def _iniciar_caida_ledge(self) -> None:
        # Caída pura hacia abajo por gravedad desde el punto donde se soltó (sin brinco doble ni rebote en JS)
        self._fall_velocity = 0.0
        self._fall_start_y = self._y
        self._set_estado(AvatarState.FALL, 0.25)
        self._js("window.ateneaGesture && window.ateneaGesture('ledge_fall');")

    # --------------------------------------------------- Fullscreen Detection
    def _check_fullscreen_covering(self) -> None:
        """Detecta si hay app/juego fullscreen real cubriendo nuestro monitor (ignora el escritorio de Windows)."""
        if sys.platform != "win32":
            return
        try:
            import ctypes
            import ctypes.wintypes
            user32 = ctypes.windll.user32
            hwnd_fg = user32.GetForegroundWindow()
            hwnd_self = int(self.winId())
            covering = False

            if hwnd_fg and hwnd_fg != hwnd_self:
                shell_hwnd = user32.GetShellWindow()
                desk_hwnd = user32.GetDesktopWindow()
                cls_buf = ctypes.create_unicode_buffer(128)
                user32.GetClassNameW(hwnd_fg, cls_buf, 128)
                cls_name = cls_buf.value
                # El escritorio (Progman/WorkerW), Wallpaper Engine y la barra de tareas ocupan toda la pantalla
                # pero NO son juegos ni apps fullscreen: jamás deben bloquear el agarre de Atenea.
                es_escritorio = (
                    hwnd_fg in (shell_hwnd, desk_hwnd)
                    or cls_name in (
                        "Progman",
                        "WorkerW",
                        "Shell_TrayWnd",
                        "Shell_SecondaryTrayWnd",
                        "NotifyIconOverflowWindow",
                        "DV2ControlHost",
                        "TaskListThumbnailWnd",
                    )
                )
                if not es_escritorio:
                    r = ctypes.wintypes.RECT()
                    if user32.GetWindowRect(hwnd_fg, ctypes.byref(r)):
                        covering = (
                            r.left <= self._pantalla_full.left() and
                            r.top <= self._pantalla_full.top() and
                            r.right >= self._pantalla_full.right() and
                            r.bottom >= self._pantalla_full.bottom()
                        )

            if covering != self._fullscreen_covering:
                self._fullscreen_covering = covering
                if covering and not self._interaccion:
                    self._click_through_forzado = True
                    self._hover_interactive = False
                    self._aplicar_click_through(True)
                    logger.debug("Fullscreen detectado -> click-through forzado")
                elif not covering:
                    self._click_through_forzado = False
                    self._hover_interactive = False
                    self._actualizar_hover_interactivo(time.monotonic())
                    logger.debug("Fullscreen terminado -> click-through normal")
        except Exception:
            pass

    # --------------------------------------------------------- Win32 helpers
    def _aplicar_click_through(self, activo: bool, *, reposition: bool = True) -> None:
        if sys.platform != "win32":
            return
        if not reposition and activo == self._click_through_actual:
            return
        try:
            import ctypes
            user32 = ctypes.windll.user32
            hwnd = int(self.winId())
            ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
            nuevo = ex | WS_EX_LAYERED | WS_EX_NOACTIVATE
            if activo:
                nuevo |= WS_EX_TRANSPARENT
            else:
                nuevo &= ~WS_EX_TRANSPARENT
            if nuevo != ex:
                user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, nuevo)
                if reposition:
                    flags_swp = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED
                    user32.SetWindowPos(
                        hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                        flags_swp,
                    )
            elif reposition:
                user32.SetWindowPos(
                    hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
                )
            self._click_through_actual = activo
        except Exception as exc:
            logger.debug("No se pudo aplicar click-through: %s", exc)

    def _poll_hotkey(self) -> None:
        if sys.platform != "win32":
            return
        try:
            import ctypes
            u = ctypes.windll.user32
            pulsado = bool(
                u.GetAsyncKeyState(VK_CTRL) & 0x8000
                and u.GetAsyncKeyState(VK_ALT) & 0x8000
                and u.GetAsyncKeyState(VK_D) & 0x8000
            )
            if pulsado and not self._hotkey_previo:
                self._interaccion = not self._interaccion
                self._aplicar_click_through(not self._interaccion)
                logger.info(
                    "Modo interacción overlay: %s",
                    "ON (arrastrable)" if self._interaccion else "OFF (click-through)",
                )
            self._hotkey_previo = pulsado
        except Exception:
            pass

    def _vigilar_padre(self) -> None:
        # Solo vigilar si tenemos PID de padre válido
        if not self._padre_pid:
            return
        try:
            import psutil
            if not psutil.pid_exists(self._padre_pid):
                # PID padre muerto - verificar si el backend sigue accesible vía HTTP
                # antes de cerrar (el backend podría haber reiniciado con nuevo PID)
                import requests
                try:
                    r = requests.get(f"{_backend_url()}/salud", timeout=2)
                    if r.ok:
                        logger.debug("Padre muerto pero backend accesible; actualizando PID")
                        # Obtener nuevo PID del backend (aproximado)
                        for p in psutil.process_iter(['pid', 'cmdline']):
                            try:
                                cmd = ' '.join(p.info.get('cmdline') or [])
                                if 'api.local_server' in cmd:
                                    self._padre_pid = p.pid
                                    logger.info(f"Backend reiniciado con PID {p.pid}; continuando")
                                    return
                            except Exception:
                                continue
                except Exception:
                    pass
                # Backend no accesible - cerrar
                logger.info("Backend no accesible; cerrando overlay")
                self.close()
        except Exception:
            pass

    # ------------------------------------------------------- Interacción Mouse
    def enterEvent(self, event) -> None:  # noqa: N802
        """Cursor entra en el avatar: cambiar a mano abierta para indicar que se puede cargar."""
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        """Cursor sale del avatar: restaurar cursor por defecto."""
        if self._arrastre is None:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        super().leaveEvent(event)

    def _mostrar_menu_posturas(self, pos_global: QPoint) -> None:
        """Menú rápido con clic derecho para pedirle a Atenea que se acueste, siente o camine."""
        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { background: #141520; color: #eceef4; border: 1px solid #2d3145; border-radius: 8px; padding: 4px; }"
            "QMenu::item { padding: 6px 14px; border-radius: 5px; }"
            "QMenu::item:selected { background: #7c3aed; color: #ffffff; }"
        )
        act_acostar = menu.addAction("Acostarse")
        act_sentar_rodillas = menu.addAction("Sentarse (abrazar rodillas)")
        act_sentar_cruzada = menu.addAction("Sentarse (piernas cruzadas)")
        act_sentar_chill = menu.addAction("Sentarse relajada")
        act_sentar = menu.addAction("Sentarse")
        act_balanceo = menu.addAction("Balancearse suave")
        act_caminar = menu.addAction("Caminar")
        act_estirar = menu.addAction("Estirarse")
        act_quieta = menu.addAction("Quedarse quieta")
        sub_anims = menu.addMenu("Animaciones y gestos")
        sub_anims.setStyleSheet(menu.styleSheet())
        mapa_anims = {}
        for etiqueta, clip_id, dur_s in (
            ("Estirarse 1", "estirarse", 4.0),
            ("Estirarse 2", "estirarse2", 4.0),
            ("Estirarse acostada", "estirarse_acostada", 4.8),
            ("Riendo (con cara)", "riendo", 3.6),
            ("Avergonzada (rubor)", "avergonzada", 4.5),
            ("Tímida", "timida", 4.8),
            ("Sonrisa tímida", "sonrisa_timida", 4.6),
            ("¡Súper feliz! (Elated)", "elated", 3.0),
            ("¡Eso!", "esoo", 3.2),
            ("¡Perdimos!", "perdimoos", 3.8),
            ("Posando", "posando", 4.8),
            ("Hey (juguetona)", "hey", 3.5),
            ("Holaaa", "holaaa", 3.4),
            ("Saludo de inicio", "saluda_iniciar", 3.8),
            ("Recostada boca arriba", "recostada", 14.0),
            ("Balanceo 1", "balanceo1", 12.0),
            ("Balanceo 2 (cadera)", "balanceo2", 12.0),
            ("Balanceo 3 (cabello)", "balanceo3", 12.0),
            ("Balanceo 4 (pensativa)", "balanceo4", 12.0),
            ("Balanceo 5 (brazos cruzados)", "balanceo5", 12.0),
        ):
            mapa_anims[sub_anims.addAction(etiqueta)] = (clip_id, dur_s)
        elegida = menu.exec(pos_global)
        if elegida is None:
            return
        self._ultima_interaccion = time.monotonic()
        self._post_stand_action = None
        if elegida in mapa_anims:
            clip_id, dur_s = mapa_anims[elegida]
            self._moving = False
            self._lie_until = 0.0
            self._sit_until = 0.0
            self._stretch_until = 0.0
            self._orientar(0, forzar=True)
            self._enviar_velocidad(0.0, forzar=True)
            self._objetivo = (self._x, self._suelo_y)
            self._pausa_hasta = time.monotonic() + dur_s
            self._necesita_objetivo = True
            self._set_estado(AvatarState.IDLE, 0.30, forzar=True)
            self._js(f"window.ateneaPlayAnim && window.ateneaPlayAnim('{clip_id}');")
            return
        if elegida == act_acostar:
            if self._estado in (AvatarState.SIT_TASKBAR, AvatarState.SIT_CROSSED, AvatarState.SIT_KNEES, AvatarState.SIT_CHILL):
                # Pararse primero brevemente antes de iniciar el proceso de acostarse
                self._moving = False
                self._sit_until = 0.0
                self._orientar(0, forzar=True)
                self._enviar_velocidad(0.0, forzar=True)
                self._pausa_hasta = time.monotonic() + 2.0
                self._set_estado(AvatarState.IDLE, 0.30, forzar=True)
                self._post_stand_action = "lie"
                self._post_stand_at = time.monotonic() + 0.65
            else:
                self._iniciar_acostada(duracion=45.0)
        elif elegida == act_sentar_rodillas:
            if self._estado == AvatarState.LIE_DOWN:
                self._moving = False
                self._lie_until = 0.0
                self._orientar(0, forzar=True)
                self._enviar_velocidad(0.0, forzar=True)
                self._objetivo = (self._x, self._suelo_y)
                self._pausa_hasta = time.monotonic() + 4.0
                self._set_estado(AvatarState.IDLE, 0.35, forzar=True)
                self._post_stand_action = "sit_knees"
                self._post_stand_at = time.monotonic() + 2.55
            else:
                self._iniciar_sentada_rodillas(duracion=40.0)
        elif elegida == act_sentar_cruzada:
            if self._estado == AvatarState.LIE_DOWN:
                self._moving = False
                self._lie_until = 0.0
                self._orientar(0, forzar=True)
                self._enviar_velocidad(0.0, forzar=True)
                self._objetivo = (self._x, self._suelo_y)
                self._pausa_hasta = time.monotonic() + 4.0
                self._set_estado(AvatarState.IDLE, 0.35, forzar=True)
                self._post_stand_action = "sit_crossed"
                self._post_stand_at = time.monotonic() + 2.55
            else:
                self._iniciar_sentada_cruzada(duracion=40.0)
        elif elegida == act_balanceo:
            self._moving = False
            self._lie_until = 0.0
            self._sit_until = 0.0
            self._stretch_until = 0.0
            self._orientar(0, forzar=True)
            self._enviar_velocidad(0.0, forzar=True)
            self._objetivo = (self._x, self._suelo_y)
            self._pausa_hasta = time.monotonic() + 25.0
            self._necesita_objetivo = True
            self._set_estado(AvatarState.IDLE_SWAY, 0.45, forzar=True)
        elif elegida == act_sentar_chill:
            if self._estado == AvatarState.LIE_DOWN:
                self._moving = False
                self._lie_until = 0.0
                self._orientar(0, forzar=True)
                self._enviar_velocidad(0.0, forzar=True)
                self._objetivo = (self._x, self._suelo_y)
                self._pausa_hasta = time.monotonic() + 4.0
                self._set_estado(AvatarState.IDLE, 0.35, forzar=True)
                self._post_stand_action = "sit_chill"
                self._post_stand_at = time.monotonic() + 2.55
            else:
                self._iniciar_sentada_chill(duracion=40.0)
        elif elegida == act_sentar:
            if self._estado == AvatarState.LIE_DOWN:
                # Pararse completamente primero (~2.55 s) antes de sentarse (evita mezclar piernas de acostada + sentada)
                self._moving = False
                self._lie_until = 0.0
                self._orientar(0, forzar=True)
                self._enviar_velocidad(0.0, forzar=True)
                self._objetivo = (self._x, self._suelo_y)
                self._pausa_hasta = time.monotonic() + 4.0
                self._set_estado(AvatarState.IDLE, 0.35, forzar=True)
                self._post_stand_action = "sit"
                self._post_stand_at = time.monotonic() + 2.55
            else:
                self._iniciar_sentada_barra(duracion=35.0)
        elif elegida == act_caminar:
            estaba_acostada = self._estado == AvatarState.LIE_DOWN
            self._lie_until = 0.0
            self._sit_until = 0.0
            self._set_estado(AvatarState.IDLE, 0.35)
            if estaba_acostada:
                # Esperar a que termine de apoyarse brazo por brazo y ponerse de pie antes de empezar a caminar
                self._moving = False
                self._objetivo = (self._x, self._suelo_y)
                self._pausa_hasta = time.monotonic() + 2.65
                self._necesita_objetivo = True
            else:
                self._pausa_hasta = 0.0
                self._necesita_objetivo = False
                self._elegir_objetivo(inicial=True)
        elif elegida == act_estirar:
            if self._estado == AvatarState.LIE_DOWN:
                self._moving = False
                self._lie_until = 0.0
                self._orientar(0, forzar=True)
                self._enviar_velocidad(0.0, forzar=True)
                self._pausa_hasta = time.monotonic() + 4.0
                self._set_estado(AvatarState.IDLE, 0.35, forzar=True)
                self._post_stand_action = "stretch"
                self._post_stand_at = time.monotonic() + 2.55
            else:
                self._iniciar_estiramiento()
        elif elegida == act_quieta:
            estaba_acostada = self._estado == AvatarState.LIE_DOWN
            self._moving = False
            self._lie_until = 0.0
            self._sit_until = 0.0
            self._stretch_until = 0.0
            self._orientar(0, forzar=True)
            self._enviar_velocidad(0.0, forzar=True)
            self._objetivo = (self._x, self._suelo_y)
            self._pausa_hasta = time.monotonic() + (33.0 if estaba_acostada else 30.0)
            self._necesita_objetivo = True
            self._set_estado(AvatarState.IDLE, 0.35, forzar=True)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.RightButton:
            self._mostrar_menu_posturas(event.globalPosition().toPoint())
            event.accept()
            return
        puede_grabar = (self._interaccion or CONFIG.grab_without_interaction_mode)
        if puede_grabar and event.button() == Qt.MouseButton.LeftButton:
            if not self._interaccion:
                self._aplicar_click_through(False, reposition=False)
                self._click_through_forzado = True
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.grabMouse()
            self._perch_hwnd = 0
            self._post_stand_action = None
            self._arrastre = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._arrastre_inicio = event.globalPosition().toPoint()
            self._arrastre_dist = 0.0
            self._grab_protestado = False
            self._moving = False
            self._enviar_velocidad(0.0, forzar=True)
            self._pausa_hasta = time.monotonic() + 5.0
            self._ultima_interaccion = time.monotonic()

            if self._estado == AvatarState.DOZE:
                self._despertar_doze("grab")
            elif self._estado in (AvatarState.WALK, AvatarState.TROT):
                self._set_estado(AvatarState.IDLE, 0.15, forzar=True)

            # Solo entrar en postura colgante (GRABBED) si YA está elevada; si sigue en la barra, esperar a que la eleven
            self._grab_lifted = self._y < (self._suelo_y - 18.0)
            if self._grab_lifted:
                self._set_estado(AvatarState.GRABBED, 0.16, forzar=True)
                self._orientar(0, forzar=True)
                if CONFIG.grab_enabled and random.random() < CONFIG.grab_protest_chance:
                    self._js("window.ateneaGesture && window.ateneaGesture('grab_protest');")
                    self._reaccionar_con_voz(
                        random.choice(_FRASES_GRAB),
                        emocion="sorprendida",
                        gesto="negar",
                        duracion=3.2,
                        cooldown=2.5,
                    )
                    self._grab_protestado = True
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._arrastre is not None and event.buttons() & Qt.MouseButton.LeftButton:
            pos = event.globalPosition().toPoint()
            # Adaptar tamaño y suelo en vivo si cruzas a otro monitor con distinta resolución
            self._actualizar_geometria_pantallas(punto_ref=pos, adaptar_tamano=True)
            punto = pos - self._arrastre
            # Nunca recortar la cabeza fuera del borde superior del monitor al arrastrarla arriba
            min_y = float(self._pantalla.top() - int(self._alto * 0.04))
            self._x = float(punto.x())
            self._y = max(min_y, min(self._suelo_y, float(punto.y())))
            self.move(int(self._x), int(self._y))
            self._objetivo = (self._x, self._y)

            # Activar piernas/brazos colgantes SOLO cuando realmente se eleva sobre la barra de tareas (>= 18 px)
            lift_px = self._suelo_y - self._y
            if lift_px >= 18.0 and not self._grab_lifted:
                self._grab_lifted = True
                self._set_estado(AvatarState.GRABBED, 0.18, forzar=True)
                self._orientar(0, forzar=True)
                if CONFIG.grab_enabled and not self._grab_protestado and random.random() < CONFIG.grab_protest_chance:
                    self._js("window.ateneaGesture && window.ateneaGesture('grab_protest');")
                    self._reaccionar_con_voz(
                        random.choice(_FRASES_GRAB),
                        emocion="sorprendida",
                        gesto="negar",
                        duracion=3.2,
                        cooldown=2.5,
                    )
                    self._grab_protestado = True
            elif lift_px <= 5.0 and self._grab_lifted:
                self._grab_lifted = False
                self._js("window.ateneaGrabVelocity && window.ateneaGrabVelocity(0);")
                self._set_estado(AvatarState.IDLE, 0.22, forzar=True)

            # Velocidad horizontal para balanceo de péndulo estilo Kyndred (solo cuando está elevada en el aire)
            ahora = time.monotonic()
            if self._grab_lifted and self._drag_last_x is not None and (ahora - self._drag_last_t) > 0.015:
                vx = (pos.x() - self._drag_last_x) / max(0.016, ahora - self._drag_last_t)
                norm_vx = max(-1.0, min(1.0, vx / 900.0))
                self._js(f"window.ateneaGrabVelocity && window.ateneaGrabVelocity({norm_vx:.3f});")
                self._drag_last_x = float(pos.x())
                self._drag_last_t = ahora
            elif self._drag_last_x is None or not self._grab_lifted:
                self._drag_last_x = float(pos.x())
                self._drag_last_t = ahora

            # Distancia arrastrada
            if self._arrastre_inicio:
                dx = pos.x() - self._arrastre_inicio.x()
                dy = pos.y() - self._arrastre_inicio.y()
                self._arrastre_dist = math.hypot(dx, dy)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._arrastre is not None:
            fue_elevada = self._grab_lifted
            self._arrastre = None
            self._arrastre_inicio = None
            self._drag_last_x = None
            self._grab_lifted = False
            self.releaseMouse()
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self._ultima_interaccion = time.monotonic()
            self._js("window.ateneaGrabVelocity && window.ateneaGrabVelocity(0);")

            # Re-evaluar hover real al soltar (evita quedar trabada en click-through si el cursor sigue encima)
            if self._click_through_forzado and not self._interaccion:
                self._click_through_forzado = False
                self._hover_interactive = False
                self._actualizar_hover_interactivo(time.monotonic())

            # Click rápido sin arrastrar -> Boop juguetón estilo Kyndred!
            if self._arrastre_dist < 12.0 and not fue_elevada:
                self._set_estado(AvatarState.BOOP, 0.2)
                self._js("window.ateneaGesture && window.ateneaGesture('boop');")
                self._reaccionar_con_voz(
                    random.choice(_FRASES_BOOP),
                    emocion="sorprendida",
                    duracion=2.8,
                    cooldown=2.6,
                )
                self._pausa_hasta = time.monotonic() + 1.6
                QTimer.singleShot(1400, lambda: self._estado == AvatarState.BOOP and self._set_estado(AvatarState.IDLE, 0.35))
                event.accept()
                return

            # Si la soltaste justo encima del borde superior de una ventana -> ¡se sienta ahí!
            hip_y = self._y + self._alto * 0.68
            cx = self._x + self._ancho * 0.5
            for hwnd, wr in self._enumerar_ventanas_visibles():
                if wr.left() <= cx <= wr.right() and abs(hip_y - wr.top()) <= 48:
                    self._perch_hwnd = hwnd
                    self._perch_offset_x = self._x - float(wr.left())
                    self._y = float(wr.top() - int(self._alto * 0.68))
                    self.move(int(round(self._x)), int(round(self._y)))
                    self._set_estado(AvatarState.LEDGE, 0.3)
                    self._ledge_timeout = time.monotonic() + random.uniform(*CONFIG.ledge_time_s)
                    self._js("window.ateneaGesture && window.ateneaGesture('perch');")
                    event.accept()
                    return

            # Actualizar monitor, tamaño proporcional y suelo exacto donde la soltaste (soporta varios monitores)
            drop_pos = event.globalPosition().toPoint()
            self._actualizar_geometria_pantallas(punto_ref=drop_pos, adaptar_tamano=True)
            self._x = max(
                float(self._pantalla.left() + 8),
                min(float(self._pantalla.right() - self._ancho - 8), self._x),
            )
            if self._y > self._suelo_y:
                self._y = self._suelo_y
                self.move(int(round(self._x)), int(round(self._y)))

            # Reacción al soltar: siempre cae por gravedad hacia la barra si está en el aire (nunca levita)
            if self._y < self._suelo_y - 6.0 and CONFIG.grab_enabled:
                self._js("window.ateneaGesture && window.ateneaGesture('drop_again');")
                self._iniciar_caida_ledge()
            elif fue_elevada or self._estado == AvatarState.GRABBED:
                self._y = self._suelo_y
                self.move(int(round(self._x)), int(round(self._y)))
                self._set_estado(AvatarState.LANDING, 0.15)
                self._pausa_hasta = time.monotonic() + 1.2
                QTimer.singleShot(420, lambda: self._post_landing())
            else:
                # Nunca se elevó de la barra (solo se sujetó o recorrió horizontalmente): mantener calma en la barra
                self._y = self._suelo_y
                self.move(int(round(self._x)), int(round(self._y)))
                self._objetivo = (self._x, self._suelo_y)
                self._pausa_hasta = time.monotonic() + 1.5
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _fin_helicopter(self) -> None:
        self._js("window.ateneaGesture && window.ateneaGesture('heli_landed');")
        self._js("window.ateneaExpression && window.ateneaExpression('relieved', 0.8, 0.5);")
        if self._y < self._suelo_y - 10:
            self._iniciar_caida_ledge()
        else:
            self._elegir_objetivo()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        self._hotkey_timer.stop()
        if hasattr(self, "_padre_timer"):
            self._padre_timer.stop()
        if hasattr(self, "_fs_timer"):
            self._fs_timer.stop()
        # Liberar mutex al cerrar
        global _MUTEX_HANDLE
        if sys.platform == "win32" and _MUTEX_HANDLE:
            try:
                import ctypes
                ctypes.windll.kernel32.CloseHandle(_MUTEX_HANDLE)
                _MUTEX_HANDLE = None
            except Exception:
                pass
        super().closeEvent(event)


def crear_overlay_desktop(avatar_url: str = "") -> OverlayDesktop:
    """Factory para crear el overlay desktop."""
    return OverlayDesktop(avatar_url=avatar_url)


def main() -> int:
    if not _instancia_unica():
        logger.info("Ya hay un overlay de escritorio activo; saliendo")
        return 0

    _configurar_entorno_render()
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    if sys.platform == "win32":
        try:
            from PySide6.QtQuick import QQuickWindow, QSGRendererInterface

            QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.OpenGL)
        except Exception:
            pass

    app = QApplication(sys.argv)
    app.setApplicationName("Atenea Overlay")
    overlay = crear_overlay_desktop()
    overlay.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
