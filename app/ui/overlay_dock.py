"""Cápsula flotante PySide6 del Overlay de escritorio de Atenea (Obsidian Cyber-Arcane)."""
from __future__ import annotations

import math
import re
import time
from typing import Any, Callable

from PySide6.QtCore import (
    QCoreApplication,
    QEasingCurve,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    QThread,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QGuiApplication,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.ui.icons import svg_icon, svg_pixmap
from app.ui.orb_widget import AteneaOrbWidget
from app.ui.theme import (
    ACCENT,
    ACCENT_BRIGHT,
    BG_ELEVATED,
    BG_SURFACE,
    BORDER_HOVER,
    BORDER_SUBTLE,
    CYAN,
    DANGER,
    SUCCESS,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    WARNING,
    resolver_paleta_emocion,
)
from app.ui.widgets import PillBadge, PuenteHilos, reproducir_tono_suave

_GEOM_RE = re.compile(r"^(\d+)x(\d+)\+(-?\d+)\+(-?\d+)$")


class OndaVozQt(QWidget):
    """Ecualizador armónico vectorial de 9 barras con auto-pausa en reposo oculto."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(74, 24)
        self._activa = False
        self._grabando = False
        self._modo_juego = False
        self._t0 = time.monotonic()

        self._timer = QTimer(self)
        self._timer.setInterval(28)
        self._timer.timeout.connect(self.update)

    def set_estado(self, activa: bool, grabando: bool = False) -> None:
        a, g = bool(activa), bool(grabando)
        if a == self._activa and g == self._grabando:
            return
        self._activa = a
        self._grabando = g
        self._evaluar_timer()
        self.update()

    def set_modo_juego(self, activo: bool) -> None:
        m = bool(activo)
        if m == self._modo_juego:
            return
        self._modo_juego = m
        self._evaluar_timer()

    def _evaluar_timer(self) -> None:
        # En modo juego pausamos la onda en reposo para no gastar GPU/CPU, pero
        # si Atenea está escuchando o hablando SIEMPRE debe animarse.
        correr = self.isVisible() and (
            self._activa or self._grabando or not self._modo_juego
        )
        if correr:
            # En reposo bajar a ~8 FPS para no saturar UpdateLayeredWindow en Windows;
            # al hablar/grabar subir a ~30 FPS fluidos.
            intervalo = 33 if (self._activa or self._grabando) else 125
            if self._timer.interval() != intervalo:
                self._timer.setInterval(intervalo)
            if not self._timer.isActive():
                self._timer.start()
        elif self._timer.isActive():
            self._timer.stop()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._evaluar_timer()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        ahora = time.monotonic() - self._t0
        n = 9
        w_bar = 4.0
        gap = 4.0
        start_x = (self.width() - (n * w_bar + (n - 1) * gap)) / 2.0
        h_max = float(self.height() - 4)
        cy = self.height() / 2.0

        c_a = QColor(DANGER if self._grabando else (SUCCESS if self._activa else "#42377A"))
        c_b = QColor("#FF8AA0" if self._grabando else (CYAN if self._activa else ACCENT))

        for i in range(n):
            if self._activa or self._grabando:
                f = abs(math.sin(ahora * 7.8 + i * 0.85) * 0.65 + math.cos(ahora * 4.5 + i * 1.2) * 0.35)
                h = max(5.0, min(h_max, 4.0 + (h_max - 4.0) * f))
            else:
                f = abs(math.sin(ahora * 1.7 + i * 0.48))
                h = 3.5 + f * 3.0

            x = start_x + i * (w_bar + gap)
            y = cy - h / 2.0
            grad = QLinearGradient(QPointF(x, y), QPointF(x, y + h))
            grad.setColorAt(0.0, c_b)
            grad.setColorAt(1.0, c_a)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(grad)
            p.drawRoundedRect(QRectF(x, y, w_bar, h), 2.0, 2.0)
        p.end()


class RootQtAdapter:
    """Adaptador liviano compatible con ``root.after(...)`` y ``root.destroy()``."""

    def __init__(self, app: Any) -> None:
        self._app = app
        self._puente = PuenteHilos()

    def after(self, ms: int, fn: Callable[[], None]) -> None:
        app = QCoreApplication.instance()
        if app is not None and QThread.currentThread() == app.thread():
            if ms <= 0:
                QTimer.singleShot(0, fn)
            else:
                QTimer.singleShot(int(ms), fn)
            return

        def programar() -> None:
            if ms <= 0:
                try:
                    fn()
                except Exception:
                    pass
            else:
                QTimer.singleShot(int(ms), fn)

        self._puente.publicar(programar)

    def destroy(self) -> None:
        self._puente.publicar(self._app.quit)

    def winfo_screenwidth(self) -> int:
        scr = self._app.primaryScreen()
        return int(scr.size().width()) if scr is not None else 1920

    def winfo_screenheight(self) -> int:
        scr = self._app.primaryScreen()
        return int(scr.size().height()) if scr is not None else 1080


_FLARE_PX = 13


class _BarraSliderBloom(QWidget):
    """Pista interactiva estilo Bloom (.slider-track-premium) sin thumb, suave al clic y arrastre."""

    valor_cambiado = Signal(int)

    def __init__(self, valor: int = 100, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._valor = max(0, min(100, int(valor)))
        self._hover = False
        self._arrastrando = False
        self._tema = "negro"
        self.setFixedHeight(20)
        self.setMinimumWidth(140)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)

    def set_valor(self, valor: int) -> None:
        v = max(0, min(100, int(valor)))
        if v != self._valor:
            self._valor = v
            self.update()

    def set_tema(self, tema: str) -> None:
        self._tema = "morado" if tema == "morado" else "negro"
        self.update()

    def _valor_desde_x(self, x: float) -> int:
        margen = 4.0
        ancho = max(1.0, float(self.width()) - 2.0 * margen)
        frac = max(0.0, min(1.0, (x - margen) / ancho))
        return int(round(frac * 100.0))

    def enterEvent(self, event) -> None:
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._arrastrando = True
            v = self._valor_desde_x(event.position().x())
            self._valor = v
            self.update()
            self.valor_cambiado.emit(v)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._arrastrando:
            v = self._valor_desde_x(event.position().x())
            if v != self._valor:
                self._valor = v
                self.update()
                self.valor_cambiado.emit(v)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._arrastrando:
            self._arrastrando = False
            v = self._valor_desde_x(event.position().x())
            self._valor = v
            self.update()
            self.valor_cambiado.emit(v)
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        h_track = 7.0 if (self._hover or self._arrastrando) else 5.0
        margen = 4.0
        w_track = max(8.0, float(self.width()) - 2.0 * margen)
        y = (float(self.height()) - h_track) / 2.0
        rad = h_track / 2.0

        # Fondo de pista
        bg = QColor(255, 255, 255, 48 if self._hover else 34)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(margen, y, w_track, h_track), rad, rad)

        # Relleno proporcional
        w_fill = w_track * (self._valor / 100.0)
        if w_fill > 1.0:
            if self._tema == "morado":
                grad = QLinearGradient(QPointF(margen, y), QPointF(margen + w_track, y))
                grad.setColorAt(0.0, QColor(ACCENT_BRIGHT))
                grad.setColorAt(1.0, QColor(CYAN))
                p.setBrush(grad)
            else:
                p.setBrush(QColor(248, 248, 250, 245))
            p.drawRoundedRect(QRectF(margen, y, w_fill, h_track), rad, rad)
        p.end()


class SliderVolumenBloom(QFrame):
    """Control de volumen de voz de Atenea estilo Bloom (mute clic + barra deslizable + %)."""

    valor_cambiado = Signal(int)

    def __init__(self, valor: int = 100, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._valor = max(0, min(100, int(valor)))
        self._ultimo_no_cero = self._valor if self._valor > 0 else 70
        self._tema = "negro"
        self.setObjectName("BloomVolRow")
        self.setFixedHeight(32)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 2, 10, 2)
        lay.setSpacing(8)

        self._btn_mute = QPushButton()
        self._btn_mute.setFixedSize(22, 22)
        self._btn_mute.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_mute.setToolTip("Silenciar / activar voz de Atenea")
        self._btn_mute.setStyleSheet("QPushButton { background: transparent; border: none; padding: 0; }")
        self._btn_mute.clicked.connect(self._toggle_mute)
        lay.addWidget(self._btn_mute)

        self._barra = _BarraSliderBloom(self._valor, self)
        self._barra.valor_cambiado.connect(self._desde_barra)
        lay.addWidget(self._barra, 1)

        self._lbl_pct = QLabel(f"{self._valor}%")
        self._lbl_pct.setFixedWidth(34)
        self._lbl_pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self._lbl_pct)

        self._aplicar_estilo()
        self._refrescar_ui()

    def _toggle_mute(self) -> None:
        if self._valor > 0:
            self._ultimo_no_cero = self._valor
            nuevo = 0
        else:
            nuevo = max(20, self._ultimo_no_cero)
        self.set_valor(nuevo)
        self.valor_cambiado.emit(nuevo)

    def _desde_barra(self, val: int) -> None:
        self._valor = max(0, min(100, int(val)))
        if self._valor > 0:
            self._ultimo_no_cero = self._valor
        self._refrescar_ui()
        self.valor_cambiado.emit(self._valor)

    def set_valor(self, val: int) -> None:
        self._valor = max(0, min(100, int(val)))
        if self._valor > 0:
            self._ultimo_no_cero = self._valor
        self._barra.set_valor(self._valor)
        self._refrescar_ui()

    def set_tema(self, tema: str) -> None:
        self._tema = "morado" if tema == "morado" else "negro"
        self._barra.set_tema(self._tema)
        self._aplicar_estilo()
        self._refrescar_ui()

    def _aplicar_estilo(self) -> None:
        if self._tema == "morado":
            bg = "rgba(124, 92, 255, 0.11)"
            bd = "rgba(167, 139, 250, 0.22)"
        else:
            bg = "rgba(255, 255, 255, 0.05)"
            bd = "rgba(255, 255, 255, 0.09)"
        self.setStyleSheet(
            f"QFrame#BloomVolRow {{ background-color: {bg}; border: 1px solid {bd}; border-radius: 16px; }}"
        )
        self._lbl_pct.setStyleSheet(
            "color: rgba(255, 255, 255, 0.85); font-size: 11px; font-weight: 600; border: none; background: transparent;"
        )

    def _refrescar_ui(self) -> None:
        ico = "volume_mute" if self._valor == 0 else "volume"
        col = "#9CA3AF" if self._valor == 0 else (CYAN if self._tema == "morado" else "#FFFFFF")
        self._btn_mute.setIcon(svg_icon(ico, col, 14))
        self._lbl_pct.setText(f"{self._valor}%")


class BloomPillTile(QFrame):
    """Pastilla de control estilo Bloom (.cc-pill-tile): icono circular + título + estado + flecha opcional."""

    clicked = Signal()

    def __init__(
        self,
        icono: str,
        titulo: str,
        estado: str = "",
        *,
        con_flecha: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._icono = icono
        self._titulo = titulo
        self._estado = estado
        self._activo = False
        self._acento = SUCCESS
        self._tema = "negro"
        self._con_flecha = con_flecha
        self.setObjectName("BloomPillTile")
        self.setFixedHeight(38)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(7, 4, 9, 4)
        lay.setSpacing(8)

        self._ico_wrap = QLabel()
        self._ico_wrap.setFixedSize(24, 24)
        self._ico_wrap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self._ico_wrap)

        txt_col = QVBoxLayout()
        txt_col.setContentsMargins(0, 0, 0, 0)
        txt_col.setSpacing(0)
        self._lbl_tit = QLabel(titulo)
        self._lbl_est = QLabel(estado)
        txt_col.addWidget(self._lbl_tit)
        txt_col.addWidget(self._lbl_est)
        lay.addLayout(txt_col, 1)

        self._lbl_arrow: QLabel | None = None
        if con_flecha:
            self._lbl_arrow = QLabel()
            self._lbl_arrow.setFixedSize(14, 14)
            self._lbl_arrow.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lay.addWidget(self._lbl_arrow)

        self._aplicar_estilo()

    def set_estado(
        self,
        *,
        titulo: str | None = None,
        estado: str | None = None,
        icono: str | None = None,
        activo: bool | None = None,
        acento: str | None = None,
    ) -> None:
        if titulo is not None:
            self._titulo = titulo
            self._lbl_tit.setText(titulo)
        if estado is not None:
            self._estado = estado
            self._lbl_est.setText(estado)
        if icono is not None:
            self._icono = icono
        if activo is not None:
            self._activo = bool(activo)
        if acento is not None:
            self._acento = acento
        self._aplicar_estilo()

    def set_tema(self, tema: str) -> None:
        self._tema = "morado" if tema == "morado" else "negro"
        self._aplicar_estilo()

    def _aplicar_estilo(self) -> None:
        if self._activo:
            if self._tema == "negro":
                # Estilo monocromo puro de Bloom: pastilla blanca con texto/icono negro
                bg = "rgba(246, 246, 248, 0.96)"
                bg_hov = "rgba(255, 255, 255, 1.0)"
                bd = "rgba(255, 255, 255, 0.96)"
                fg_t = "#0B0B0E"
                fg_s = "rgba(11, 11, 14, 0.62)"
                ico_bg = "rgba(0, 0, 0, 0.09)"
                ico_col = "#0B0B0E"
                arrow_col = "#3F3F46"
            else:
                bg = "rgba(124, 92, 255, 0.28)"
                bg_hov = "rgba(124, 92, 255, 0.40)"
                bd = self._acento
                fg_t = "#FFFFFF"
                fg_s = "rgba(232, 224, 255, 0.85)"
                ico_bg = "rgba(255, 255, 255, 0.14)"
                ico_col = "#FFFFFF"
                arrow_col = "#E9D5FF"
        else:
            if self._tema == "negro":
                bg = "rgba(255, 255, 255, 0.06)"
                bg_hov = "rgba(255, 255, 255, 0.11)"
                bd = "rgba(255, 255, 255, 0.07)"
                fg_t = "rgba(255, 255, 255, 0.92)"
                fg_s = "rgba(255, 255, 255, 0.52)"
                ico_bg = "rgba(255, 255, 255, 0.10)"
                ico_col = "#F4F4F6"
                arrow_col = "#A1A1AA"
            else:
                bg = "rgba(124, 92, 255, 0.10)"
                bg_hov = "rgba(124, 92, 255, 0.18)"
                bd = "rgba(167, 139, 250, 0.20)"
                fg_t = "#F5F3FF"
                fg_s = "rgba(203, 195, 235, 0.65)"
                ico_bg = "rgba(167, 139, 250, 0.16)"
                ico_col = ACCENT_BRIGHT
                arrow_col = "#C4B5FD"

        self.setStyleSheet(
            f"QFrame#BloomPillTile {{ background-color: {bg}; border: 1px solid {bd}; border-radius: 19px; }}"
            f"QFrame#BloomPillTile:hover {{ background-color: {bg_hov}; }}"
        )
        self._ico_wrap.setStyleSheet(
            f"background-color: {ico_bg}; border-radius: 12px; border: none;"
        )
        self._ico_wrap.setPixmap(svg_pixmap(self._icono, ico_col, 14))
        self._lbl_tit.setStyleSheet(
            f"color: {fg_t}; font-size: 11px; font-weight: 600; border: none; background: transparent;"
        )
        self._lbl_est.setStyleSheet(
            f"color: {fg_s}; font-size: 9.5px; font-weight: 500; border: none; background: transparent;"
        )
        if self._lbl_arrow is not None:
            self._lbl_arrow.setStyleSheet("border: none; background: transparent;")
            self._lbl_arrow.setPixmap(svg_pixmap("chevron_right", arrow_col, 12))

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class DockOverlayQt(QWidget):
    """Dock flotante estilo Bloom adaptado a Atenea (Negro Bloom / Morado Atenea, esfera, voz y controles rápidos)."""

    def __init__(
        self,
        *,
        volumen_inicial: int = 100,
        velocidad_inicial: int = 0,
        tema_inicial: str = "negro",
        transparencia_inicial: int = 0,
        sensibilidad_inicial: int = 5,
        auto_ocultar_inicial: bool = True,
        texto_perfil: str = "Trabajo",
        en_juego: bool = False,
        al_abrir_app: Callable[[], None],
        al_parar: Callable[[], None],
        al_toggle_obs: Callable[[], None],
        al_toggle_vision: Callable[[], None],
        al_cambiar_volumen: Callable[[int], None],
        al_fijar_volumen: Callable[[int], None] | None = None,
        al_cambiar_velocidad: Callable[[int], None] | None = None,
        al_toggle_modo_juego: Callable[[], None] | None = None,
        al_cambiar_tema: Callable[[str], None] | None = None,
        al_toggle_ajustes: Callable[[], None] | None = None,
        al_toggle_overlay_cfg: Callable[[], None] | None = None,
        al_cambiar_transparencia: Callable[[int], None] | None = None,
        al_cambiar_sensibilidad: Callable[[int], None] | None = None,
        al_cambiar_auto_ocultar: Callable[[bool], None] | None = None,
        al_accion_llamada: Callable[[str], None] | None = None,
        al_accion_obs: Callable[[str, str], None],
        al_actualizar_obs: Callable[[], None],
        al_comentar_partida: Callable[[], None],
        al_toggle_modo_stream: Callable[[], None],
        al_chat_lg: Callable[[], None],
        al_actualizar_monitores: Callable[[], None],
        al_ver_todos: Callable[[], None],
        al_ocultar_todos: Callable[[], None],
        al_toggle_monitor: Callable[[int], None],
        al_toggle_esfera: Callable[[], None] | None = None,
        al_toggle_mic_usuario: Callable[[bool], None] | None = None,
        al_toggle_canal_discord: Callable[[bool], None] | None = None,
        al_cambiar_color: Callable[[str], None] | None = None,
        al_toggle_expandir: Callable[[], None] | None = None,
        al_toggle_comentario_pantalla: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(None)
        self._al_abrir_app = al_abrir_app
        self._al_parar = al_parar
        self._al_toggle_obs = al_toggle_obs
        self._al_toggle_vision = al_toggle_vision
        self._al_cambiar_volumen = al_cambiar_volumen
        self._al_fijar_volumen = al_fijar_volumen
        self._al_cambiar_velocidad = al_cambiar_velocidad
        self._al_toggle_modo_juego = al_toggle_modo_juego
        self._al_cambiar_tema = al_cambiar_tema
        self._al_toggle_ajustes = al_toggle_ajustes
        self._al_toggle_overlay_cfg = al_toggle_overlay_cfg
        self._al_cambiar_transparencia = al_cambiar_transparencia
        self._al_cambiar_sensibilidad = al_cambiar_sensibilidad
        self._al_cambiar_auto_ocultar = al_cambiar_auto_ocultar
        self._al_accion_llamada = al_accion_llamada
        self._llamada_activa_ui: dict[str, Any] | None = None
        self._al_accion_obs = al_accion_obs
        self._al_actualizar_obs = al_actualizar_obs
        self._al_comentar_partida = al_comentar_partida
        self._al_toggle_modo_stream = al_toggle_modo_stream
        self._al_chat_lg = al_chat_lg
        self._al_actualizar_monitores = al_actualizar_monitores
        self._al_ver_todos = al_ver_todos
        self._al_ocultar_todos = al_ocultar_todos
        self._al_toggle_monitor = al_toggle_monitor
        self._al_toggle_esfera = al_toggle_esfera
        self._al_toggle_mic_usuario = al_toggle_mic_usuario
        self._al_toggle_canal_discord = al_toggle_canal_discord
        self._al_cambiar_color = al_cambiar_color
        self._al_toggle_expandir = al_toggle_expandir or (lambda: None)
        self._al_toggle_comentario_pantalla = al_toggle_comentario_pantalla or (lambda: None)

        self._mic_liberado: bool = False
        self._canal_discord_activo: bool = False
        self._compacto = False
        self._tema_dock: str = "morado" if str(tema_inicial).lower() == "morado" else "negro"
        self._transparencia: int = max(0, min(100, int(transparencia_inicial)))
        self._sensibilidad_borde: int = max(2, min(16, int(sensibilidad_inicial)))
        self._auto_ocultar: bool = bool(auto_ocultar_inicial)
        self._velocidad_voz: int = max(-5, min(5, int(velocidad_inicial)))
        self._modo_juego: bool = bool(en_juego)

        self._volumen = max(0, min(100, int(volumen_inicial)))
        self._color_emocion_actual = QColor(ACCENT)
        self._grabando_actual = False
        self._acento_borde = QColor(ACCENT)
        self._topmost = True
        self._puente = PuenteHilos(self)
        self._esfera_flotante_ref: Any | None = None
        self._orbe_acoplado: bool = True
        self._socket_offset = QPoint(34, 22)

        self.setWindowTitle("Atenea Desktop Overlay")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._construir(texto_perfil, en_juego)
        self._aplicar_tema_dock()

    def _estilo_btn_circular(self, danger: bool = False, activo: bool = False) -> str:
        if danger:
            return (
                "QPushButton { background-color: rgba(239, 68, 68, 0.20); border: 1px solid rgba(239, 68, 68, 0.45); border-radius: 15px; padding: 0; }"
                "QPushButton:hover { background-color: rgba(239, 68, 68, 0.85); border-color: #EF4444; }"
            )
        if activo:
            if self._tema_dock == "negro":
                return (
                    "QPushButton { background-color: rgba(246, 246, 248, 0.96); border: 1px solid rgba(255, 255, 255, 0.95); border-radius: 14px; padding: 0; }"
                    "QPushButton:hover { background-color: #FFFFFF; }"
                )
            return (
                f"QPushButton {{ background-color: rgba(124, 92, 255, 0.35); border: 1px solid {CYAN}; border-radius: 14px; padding: 0; }}"
                "QPushButton:hover { background-color: rgba(124, 92, 255, 0.50); }"
            )
        if self._tema_dock == "negro":
            return (
                "QPushButton { background-color: rgba(255, 255, 255, 0.06); border: 1px solid rgba(255, 255, 255, 0.07); border-radius: 14px; padding: 0; }"
                "QPushButton:hover { background-color: rgba(255, 255, 255, 0.14); border-color: rgba(255, 255, 255, 0.18); }"
            )
        return (
            "QPushButton { background-color: rgba(124, 92, 255, 0.12); border: 1px solid rgba(167, 139, 250, 0.22); border-radius: 14px; padding: 0; }"
            f"QPushButton:hover {{ background-color: rgba(124, 92, 255, 0.24); border-color: {ACCENT_BRIGHT}; }}"
        )

    def _construir(self, texto_perfil: str, en_juego: bool) -> None:
        raiz = QVBoxLayout(self)
        # Margen lateral de _FLARE_PX + 10 para respetar las curvas cóncavas estilo Bloom
        raiz.setContentsMargins(_FLARE_PX + 10, 4, _FLARE_PX + 10, 10)
        raiz.setSpacing(8)

        # ---- Franja superior Bloom (38px, siempre visible al bajar el dock) ----
        top_strip = QHBoxLayout()
        top_strip.setContentsMargins(0, 2, 0, 2)
        top_strip.setSpacing(7)

        # Esfera de Atenea integrada en la cápsula
        self.brand_btn = QFrame()
        self.brand_btn.setObjectName("DockBrandPill")
        bp_lay = QHBoxLayout(self.brand_btn)
        bp_lay.setContentsMargins(3, 3, 3, 3)
        bp_lay.setSpacing(0)

        self.orbe = AteneaOrbWidget(24, interactivo=True, mostrar_particulas=False)
        self.orbe.set_emocion("serena")
        self.orbe.setToolTip("Clic: sacar/acoplar esfera flotante · Clic derecho: color")
        self.orbe.clicked.connect(self._al_clic_orbe_dock)
        self.orbe.color_cambiado.connect(self._al_cambiar_color_orbe_dock)
        bp_lay.addWidget(self.orbe)
        top_strip.addWidget(self.brand_btn)

        # Pill de perfil (visible al expandir)
        self.lbl_perfil = PillBadge(
            texto_perfil,
            SUCCESS if en_juego else ACCENT_BRIGHT,
        )
        top_strip.addWidget(self.lbl_perfil)

        # Ecualizador armónico compacto
        self.onda = OndaVozQt()
        self.onda.setFixedSize(56, 22)
        top_strip.addWidget(self.onda)

        # Estado / subtítulo en vivo
        self.status_label = QLabel("Atenea lista")
        self.status_label.setStyleSheet(
            "color: rgba(255, 255, 255, 0.85); font-size: 11.5px; font-weight: 500; border: none; background: transparent;"
        )
        self.status_label.setMinimumWidth(70)
        top_strip.addWidget(self.status_label, 1)

        # Icono de la lunita (alternar Negro Bloom <-> Morado Atenea)
        self.btn_tema = QPushButton()
        self.btn_tema.setFixedSize(28, 28)
        self.btn_tema.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_tema.setToolTip("Cambiar tema del dock: Negro (Bloom) / Morado (Atenea)")
        self.btn_tema.clicked.connect(self._al_toggle_tema_click)
        top_strip.addWidget(self.btn_tema)

        # Icono de engranaje (configuraciones rápidas de Atenea)
        self.btn_ajustes = QPushButton()
        self.btn_ajustes.setFixedSize(28, 28)
        self.btn_ajustes.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ajustes.setToolTip("Configuración rápida de Atenea")
        self.btn_ajustes.clicked.connect(self._al_toggle_ajustes_click)
        top_strip.addWidget(self.btn_ajustes)

        # Expandir / contraer centro de control Bloom
        self.btn_expandir = QPushButton()
        self.btn_expandir.setFixedSize(28, 28)
        self.btn_expandir.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_expandir.setToolTip("Expandir controles")
        self.btn_expandir.clicked.connect(self._al_toggle_expandir)
        top_strip.addWidget(self.btn_expandir)

        raiz.addLayout(top_strip)

        # ---- Barra dinámica de llamada entrante (solo aparece cuando alguien marca) ----
        self.panel_llamada = QFrame()
        self.panel_llamada.setObjectName("DockCallBanner")
        self.panel_llamada.setStyleSheet(
            "QFrame#DockCallBanner { background-color: rgba(16, 185, 129, 0.16); border: 1px solid rgba(53, 208, 127, 0.55); border-radius: 14px; }"
        )
        self.panel_llamada.setVisible(False)
        cl_lay = QHBoxLayout(self.panel_llamada)
        cl_lay.setContentsMargins(10, 5, 8, 5)
        cl_lay.setSpacing(8)
        self._lbl_call_banner = QLabel("📞 Llamada entrante")
        self._lbl_call_banner.setStyleSheet("color: #ECFDF5; font-size: 11.5px; font-weight: 700; border: none; background: transparent;")
        btn_call_ok = QPushButton("Contestar")
        btn_call_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_call_ok.setStyleSheet(
            "background-color: #10B981; color: #052E16; border: none; border-radius: 10px; padding: 4px 10px; font-size: 11px; font-weight: 700;"
        )
        btn_call_ok.clicked.connect(lambda: self._al_click_llamada("contestar"))
        btn_call_no = QPushButton("Colgar")
        btn_call_no.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_call_no.setStyleSheet(
            "background-color: #EF4444; color: #FFFFFF; border: none; border-radius: 10px; padding: 4px 10px; font-size: 11px; font-weight: 700;"
        )
        btn_call_no.clicked.connect(lambda: self._al_click_llamada("colgar"))
        cl_lay.addWidget(self._lbl_call_banner, 1)
        cl_lay.addWidget(btn_call_ok)
        cl_lay.addWidget(btn_call_no)
        raiz.addWidget(self.panel_llamada)

        # ---- Cuerpo del Centro de Control Bloom (visible al expandir) ----
        self.panel_control = QWidget()
        self.panel_control.setStyleSheet("background: transparent;")
        pc_lay = QVBoxLayout(self.panel_control)
        pc_lay.setContentsMargins(0, 2, 0, 0)
        pc_lay.setSpacing(8)

        # Cuadrícula 2x2 de pastillas Bloom adaptadas a Atenea
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)

        self.tile_mic = BloomPillTile("mic", "Micrófono", "Modo tecla (PTT)")
        self.tile_mic.setToolTip("Clic para desbloquear el micrófono y hablar sin tecla, o volver a PTT")
        self.tile_mic.clicked.connect(self._al_toggle_mic_usuario_click)

        self.tile_vision = BloomPillTile("eye_off", "Visión", "Oculto · Privado", con_flecha=True)
        self.tile_vision.setToolTip("Abrir panel de monitores, Modo En Vivo y Chat Seguidores")
        self.tile_vision.clicked.connect(self._al_toggle_vision)

        self.tile_obs = BloomPillTile("obs", "OBS Studio", "Escenas y directo", con_flecha=True)
        self.tile_obs.setToolTip("Abrir controles de OBS Studio y escenas")
        self.tile_obs.clicked.connect(self._al_toggle_obs)

        self.tile_discord = BloomPillTile("discord", "Discord", "Desconectada")
        self.tile_discord.setToolTip(
            "Estado de Atenea en Discord. Para entrar, dile por voz «métete al voice chat»."
        )
        self.tile_discord.clicked.connect(self._al_toggle_canal_discord_click)

        grid.addWidget(self.tile_mic, 0, 0)
        grid.addWidget(self.tile_vision, 0, 1)
        grid.addWidget(self.tile_obs, 1, 0)
        grid.addWidget(self.tile_discord, 1, 1)
        pc_lay.addLayout(grid)

        # Control real de volumen de la voz de Atenea estilo Bloom
        self.slider_vol = SliderVolumenBloom(self._volumen, self)
        self.slider_vol.valor_cambiado.connect(self._al_slider_volumen)
        pc_lay.addWidget(self.slider_vol)

        # Fila inferior de acciones circulares estilo Bloom (.cc-circular-actions-row)
        act_row = QHBoxLayout()
        act_row.setContentsMargins(2, 0, 2, 0)
        act_row.setSpacing(8)

        self.btn_overlay_cfg = QPushButton()
        self.btn_overlay_cfg.setFixedSize(32, 32)
        self.btn_overlay_cfg.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_overlay_cfg.setToolTip("Configuración del overlay (transparencia, borde, fijar)")
        self.btn_overlay_cfg.clicked.connect(self._al_toggle_overlay_cfg_click)

        self.btn_comentar_act = QPushButton()
        self.btn_comentar_act.setFixedSize(32, 32)
        self.btn_comentar_act.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_comentar_act.setToolTip("Comentar pantalla / partida ahora")
        self.btn_comentar_act.clicked.connect(self._al_comentar_partida)

        self.btn_app_act = QPushButton()
        self.btn_app_act.setFixedSize(32, 32)
        self.btn_app_act.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_app_act.setToolTip("Abrir ventana principal de Atenea")
        self.btn_app_act.clicked.connect(self._al_abrir_app)

        self.btn_stop = QPushButton()
        self.btn_stop.setFixedSize(32, 32)
        self.btn_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop.setToolTip("Parar / silenciar voz ahora")
        self.btn_stop.clicked.connect(self._al_parar)

        lbl_hint = QLabel("Voz Atenea")
        self._lbl_hint_vol = lbl_hint
        lbl_hint.setStyleSheet("color: rgba(255,255,255,0.45); font-size: 10px; font-weight: 500;")

        act_row.addWidget(self.btn_overlay_cfg)
        act_row.addWidget(self.btn_comentar_act)
        act_row.addWidget(self.btn_app_act)
        act_row.addStretch(1)
        act_row.addWidget(lbl_hint)
        act_row.addWidget(self.btn_stop)
        pc_lay.addLayout(act_row)

        raiz.addWidget(self.panel_control)

        # ---- Subpanel Visión (monitores) ----
        self.panel_vision = QFrame()
        self.panel_vision.setObjectName("DockSubCard")
        self.panel_vision.setVisible(False)
        pv_lay = QVBoxLayout(self.panel_vision)
        pv_lay.setContentsMargins(10, 8, 10, 8)
        pv_lay.setSpacing(6)

        v_hdr = QHBoxLayout()
        v_ico = QLabel()
        v_ico.setPixmap(svg_pixmap("monitor", ACCENT_BRIGHT, 14))
        v_tit = QLabel("Monitores")
        v_tit.setStyleSheet("color: #FFFFFF; font-size: 11.5px; font-weight: 600;")
        self.lbl_vision_resumen = PillBadge("Privado (0)", DANGER)
        btn_hide_all = QPushButton("Ocultar")
        btn_hide_all.setIcon(svg_icon("lock", DANGER, 11))
        btn_hide_all.setStyleSheet("padding: 3px 8px; font-size: 10.5px; border-radius: 9px;")
        btn_hide_all.clicked.connect(self._al_ocultar_todos)
        btn_show_all = QPushButton("Ver todos")
        btn_show_all.setIcon(svg_icon("eye", SUCCESS, 11))
        btn_show_all.setStyleSheet("padding: 3px 8px; font-size: 10.5px; border-radius: 9px;")
        btn_show_all.clicked.connect(self._al_ver_todos)
        v_hdr.addWidget(v_ico)
        v_hdr.addWidget(v_tit)
        v_hdr.addWidget(self.lbl_vision_resumen)
        v_hdr.addStretch(1)
        v_hdr.addWidget(btn_show_all)
        v_hdr.addWidget(btn_hide_all)
        pv_lay.addLayout(v_hdr)

        self.mon_cards_row = QHBoxLayout()
        self.mon_cards_row.setSpacing(6)
        pv_lay.addLayout(self.mon_cards_row)

        v_act = QHBoxLayout()
        v_act.setSpacing(6)
        btn_ref_v = QPushButton("Refrescar")
        btn_ref_v.setIcon(svg_icon("refresh", TEXT_SECONDARY, 11))
        btn_ref_v.setStyleSheet("padding: 4px 8px; font-size: 10.5px; border-radius: 9px;")
        btn_ref_v.clicked.connect(self._al_actualizar_monitores)

        self.btn_modo_stream = QPushButton("Modo: Captura")
        self.btn_modo_stream.setIcon(svg_icon("camera", ACCENT_BRIGHT, 11))
        self.btn_modo_stream.setStyleSheet("padding: 4px 8px; font-size: 10.5px; border-radius: 9px;")
        self.btn_modo_stream.clicked.connect(self._al_toggle_modo_stream)

        self.btn_comentario_auto = QPushButton("Auto: ON")
        self.btn_comentario_auto.setIcon(svg_icon("sparkles", SUCCESS, 11))
        self.btn_comentario_auto.setStyleSheet("padding: 4px 8px; font-size: 10.5px; border-radius: 9px;")
        self.btn_comentario_auto.setToolTip(
            "Comentarios hablados espontáneos sobre los monitores en verde"
        )
        self.btn_comentario_auto.clicked.connect(self._al_toggle_comentario_pantalla)

        btn_lg = QPushButton("Chat LG")
        btn_lg.setIcon(svg_icon("chat", CYAN, 11))
        btn_lg.setStyleSheet("padding: 4px 8px; font-size: 10.5px; border-radius: 9px;")
        btn_lg.clicked.connect(self._al_chat_lg)

        btn_com = QPushButton("Comentar")
        btn_com.setProperty("variant", "primary")
        btn_com.setIcon(svg_icon("sparkles", "#FFFFFF", 11))
        btn_com.setStyleSheet("padding: 4px 9px; font-size: 10.5px; border-radius: 9px;")
        btn_com.clicked.connect(self._al_comentar_partida)

        v_act.addWidget(btn_ref_v)
        v_act.addWidget(self.btn_modo_stream)
        v_act.addWidget(self.btn_comentario_auto)
        v_act.addWidget(btn_lg)
        v_act.addWidget(btn_com)
        v_act.addStretch(1)
        pv_lay.addLayout(v_act)
        raiz.addWidget(self.panel_vision)

        # ---- Subpanel OBS Studio ----
        self.panel_obs = QFrame()
        self.panel_obs.setObjectName("DockObsCard")
        self.panel_obs.setVisible(False)
        po_lay = QVBoxLayout(self.panel_obs)
        po_lay.setContentsMargins(10, 8, 10, 8)
        po_lay.setSpacing(6)

        fn_row = QHBoxLayout()
        fn_row.setSpacing(6)
        lbl_fn = QLabel("OBS Studio")
        lbl_fn.setStyleSheet("color: #FFFFFF; font-size: 11.5px; font-weight: 600;")
        fn_row.addWidget(lbl_fn)

        for texto, icono, col, fn in (
            ("Directo", "broadcast", DANGER, lambda: self._al_accion_obs("directo", "")),
            ("Grabar", "record", ACCENT_BRIGHT, lambda: self._al_accion_obs("grabar", "")),
            ("Captura", "camera", CYAN, lambda: self._al_accion_obs("captura", "")),
            ("Comentar", "gamepad", SUCCESS, self._al_comentar_partida),
        ):
            b = QPushButton(texto)
            b.setIcon(svg_icon(icono, col, 12))
            b.setStyleSheet("padding: 4px 8px; font-size: 10.5px; border-radius: 9px;")
            b.clicked.connect(fn)
            fn_row.addWidget(b)
        fn_row.addStretch(1)
        po_lay.addLayout(fn_row)

        self.obs_sc_row = QHBoxLayout()
        self.obs_sc_row.setSpacing(6)
        po_lay.addLayout(self.obs_sc_row)

        # Fila de toggles reales con estado vivo: Esfera OBS + Chat Multiplataforma
        ov_row = QHBoxLayout()
        ov_row.setSpacing(6)
        lbl_ov = QLabel("Overlays:")
        lbl_ov.setStyleSheet("color: #9EA4B0; font-size: 10.5px; font-weight: 600;")
        ov_row.addWidget(lbl_ov)

        self.btn_obs_esfera = QPushButton("○ Esfera · Inactiva")
        self.btn_obs_esfera.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_obs_esfera.clicked.connect(lambda: self._al_accion_obs("toggle_esfera_obs", ""))
        ov_row.addWidget(self.btn_obs_esfera)

        self.btn_obs_chat = QPushButton("○ Chat · Inactivo")
        self.btn_obs_chat.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_obs_chat.clicked.connect(lambda: self._al_accion_obs("toggle_chat_obs", ""))
        ov_row.addWidget(self.btn_obs_chat)
        ov_row.addStretch(1)
        po_lay.addLayout(ov_row)
        self.actualizar_estado_overlays_obs(False, False)

        raiz.addWidget(self.panel_obs)

        # ---- Subpanel Ajustes Rápidos (icono engranaje) ----
        self.panel_ajustes = QFrame()
        self.panel_ajustes.setObjectName("DockAjustesCard")
        self.panel_ajustes.setVisible(False)
        pa_lay = QVBoxLayout(self.panel_ajustes)
        pa_lay.setContentsMargins(10, 8, 10, 8)
        pa_lay.setSpacing(7)

        aj_hdr = QHBoxLayout()
        aj_ico = QLabel()
        aj_ico.setPixmap(svg_pixmap("gear", "#FFFFFF", 13))
        aj_tit = QLabel("Ajustes rápidos de Atenea")
        aj_tit.setStyleSheet("color: #FFFFFF; font-size: 11.5px; font-weight: 600;")
        btn_cfg_full = QPushButton("Abrir Config")
        btn_cfg_full.setStyleSheet("padding: 3px 9px; font-size: 10.5px; border-radius: 9px;")
        btn_cfg_full.clicked.connect(self._al_abrir_app)
        aj_hdr.addWidget(aj_ico)
        aj_hdr.addWidget(aj_tit)
        aj_hdr.addStretch(1)
        aj_hdr.addWidget(btn_cfg_full)
        pa_lay.addLayout(aj_hdr)

        # Fila 1: Velocidad de voz (-5..+5)
        vel_row = QHBoxLayout()
        vel_row.setSpacing(6)
        lbl_v = QLabel("Velocidad de voz:")
        lbl_v.setStyleSheet("color: rgba(255,255,255,0.78); font-size: 11px;")
        btn_vm = QPushButton("−")
        btn_vm.setFixedSize(24, 24)
        btn_vm.setStyleSheet("border-radius: 12px; font-weight: 700; padding: 0;")
        btn_vm.clicked.connect(lambda: self._cambiar_velocidad_delta(-1))
        self._lbl_velocidad = QLabel(f"{self._velocidad_voz:+d}" if self._velocidad_voz != 0 else "0 (Natural)")
        self._lbl_velocidad.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_velocidad.setFixedWidth(74)
        self._lbl_velocidad.setStyleSheet("color: #FFFFFF; font-size: 11px; font-weight: 600;")
        btn_vp = QPushButton("+")
        btn_vp.setFixedSize(24, 24)
        btn_vp.setStyleSheet("border-radius: 12px; font-weight: 700; padding: 0;")
        btn_vp.clicked.connect(lambda: self._cambiar_velocidad_delta(1))
        vel_row.addWidget(lbl_v)
        vel_row.addStretch(1)
        vel_row.addWidget(btn_vm)
        vel_row.addWidget(self._lbl_velocidad)
        vel_row.addWidget(btn_vp)
        pa_lay.addLayout(vel_row)

        # Fila 2: Perfil Cerebro (Trabajo / Juego) + Tema (Negro / Morado)
        modo_row = QHBoxLayout()
        modo_row.setSpacing(6)
        self.btn_perfil_rapido = QPushButton("Modo Juego" if en_juego else "Modo Trabajo")
        self.btn_perfil_rapido.setIcon(svg_icon("gamepad" if en_juego else "brain", SUCCESS if en_juego else ACCENT_BRIGHT, 12))
        self.btn_perfil_rapido.setStyleSheet("padding: 4px 10px; font-size: 11px; border-radius: 10px;")
        self.btn_perfil_rapido.clicked.connect(self._al_toggle_modo_juego_click)

        self.btn_tema_rapido = QPushButton("Tema: Negro" if self._tema_dock == "negro" else "Tema: Morado")
        self.btn_tema_rapido.setIcon(svg_icon("moon", "#FFFFFF", 12))
        self.btn_tema_rapido.setStyleSheet("padding: 4px 10px; font-size: 11px; border-radius: 10px;")
        self.btn_tema_rapido.clicked.connect(self._al_toggle_tema_click)

        modo_row.addWidget(self.btn_perfil_rapido, 1)
        modo_row.addWidget(self.btn_tema_rapido, 1)
        pa_lay.addLayout(modo_row)

        raiz.addWidget(self.panel_ajustes)

        # ---- Subpanel Configuración del Overlay (transparencia, sensibilidad, fijar) ----
        self.panel_overlay_cfg = QFrame()
        self.panel_overlay_cfg.setObjectName("DockOverlayCfgCard")
        self.panel_overlay_cfg.setVisible(False)
        pov_lay = QVBoxLayout(self.panel_overlay_cfg)
        pov_lay.setContentsMargins(10, 8, 10, 8)
        pov_lay.setSpacing(7)

        ov_hdr = QHBoxLayout()
        ov_ico = QLabel()
        ov_ico.setPixmap(svg_pixmap("sliders", "#FFFFFF", 13))
        ov_tit = QLabel("Configuración del Overlay")
        ov_tit.setStyleSheet("color: #FFFFFF; font-size: 11.5px; font-weight: 600;")
        self.btn_auto_ocultar = QPushButton()
        self.btn_auto_ocultar.setStyleSheet("padding: 3px 9px; font-size: 10.5px; border-radius: 9px;")
        self.btn_auto_ocultar.clicked.connect(self._al_toggle_auto_ocultar_click)
        ov_hdr.addWidget(ov_ico)
        ov_hdr.addWidget(ov_tit)
        ov_hdr.addStretch(1)
        ov_hdr.addWidget(self.btn_auto_ocultar)
        pov_lay.addLayout(ov_hdr)

        # Barra deslizable de transparencia en vivo (0% = 100% sólido -> 100% = más transparente)
        tr_row = QHBoxLayout()
        tr_row.setSpacing(8)
        lbl_tr = QLabel("Transparencia:")
        lbl_tr.setStyleSheet("color: rgba(255,255,255,0.80); font-size: 11px;")
        self.slider_transparencia = _BarraSliderBloom(self._transparencia, self)
        self.slider_transparencia.setToolTip("0% = 100% sólido · Arrastra a la derecha para hacerlo más transparente")
        self.slider_transparencia.valor_cambiado.connect(self._al_slider_transparencia)
        self._lbl_transparencia = QLabel(f"{self._transparencia}%")
        self._lbl_transparencia.setFixedWidth(34)
        self._lbl_transparencia.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._lbl_transparencia.setStyleSheet("color: #FFFFFF; font-size: 11px; font-weight: 600;")
        tr_row.addWidget(lbl_tr)
        tr_row.addWidget(self.slider_transparencia, 1)
        tr_row.addWidget(self._lbl_transparencia)
        pov_lay.addLayout(tr_row)

        ov_row2 = QHBoxLayout()
        ov_row2.setSpacing(6)
        lbl_sens = QLabel("Sensibilidad borde:")
        lbl_sens.setStyleSheet("color: rgba(255,255,255,0.78); font-size: 11px;")
        ov_row2.addWidget(lbl_sens)
        ov_row2.addStretch(1)
        self._btns_sens: dict[int, QPushButton] = {}
        for px_val in (3, 5, 10):
            bs = QPushButton(f"{px_val} px")
            bs.setFixedHeight(24)
            bs.setStyleSheet("padding: 2px 9px; font-size: 10.5px; border-radius: 9px;")
            bs.clicked.connect(lambda _=False, v=px_val: self._al_seleccionar_sensibilidad(v))
            self._btns_sens[px_val] = bs
            ov_row2.addWidget(bs)
        pov_lay.addLayout(ov_row2)

        raiz.addWidget(self.panel_overlay_cfg)
        self._refrescar_controles_overlay_cfg()

        self._widgets_solo_expandido = [
            self.lbl_perfil,
            self.panel_control,
        ]
        self.set_volumen(self._volumen)

    def _al_slider_volumen(self, nuevo_vol: int) -> None:
        anterior = self._volumen
        self._volumen = max(0, min(100, int(nuevo_vol)))
        if self._al_fijar_volumen is not None:
            self._al_fijar_volumen(self._volumen)
        else:
            delta = self._volumen - anterior
            if delta != 0:
                self._al_cambiar_volumen(delta)

    def _cambiar_velocidad_delta(self, delta: int) -> None:
        nuevo = max(-5, min(5, self._velocidad_voz + int(delta)))
        self.set_velocidad_voz(nuevo)
        if self._al_cambiar_velocidad is not None:
            self._al_cambiar_velocidad(nuevo)

    def set_velocidad_voz(self, vel: int) -> None:
        self._velocidad_voz = max(-5, min(5, int(vel)))
        if hasattr(self, "_lbl_velocidad"):
            self._lbl_velocidad.setText(f"{self._velocidad_voz:+d}" if self._velocidad_voz != 0 else "0 (Natural)")

    def _al_toggle_modo_juego_click(self) -> None:
        if self._al_toggle_modo_juego is not None:
            self._al_toggle_modo_juego()

    def _al_click_llamada(self, accion: str) -> None:
        self.set_llamada_entrante(None)
        if self._al_accion_llamada is not None:
            self._al_accion_llamada(accion)

    def set_llamada_entrante(self, llamada: dict[str, Any] | None) -> None:
        """Muestra u oculta el banner dinámico de llamada entrante en el overlay."""
        self._llamada_activa_ui = llamada if isinstance(llamada, dict) else None
        visible = self._llamada_activa_ui is not None
        if visible:
            tit = str(self._llamada_activa_ui.get("titulo") or "Llamada entrante")
            dev = str(self._llamada_activa_ui.get("dispositivo") or "").strip()
            etq = f"📞 {tit}" + (f" · {dev}" if dev else "")
            self._lbl_call_banner.setText(etq)
        if self.panel_llamada.isVisible() != visible:
            self.panel_llamada.setVisible(visible)
            self.updateGeometry()
            self.update()

    def _al_toggle_ajustes_click(self) -> None:
        if self._al_toggle_ajustes is not None:
            self._al_toggle_ajustes()
        else:
            abrir = not self.panel_ajustes.isVisible()
            if abrir and self._compacto:
                self._al_toggle_expandir()
            self.mostrar_subpanel(False, False, ajustes=abrir)

    def _al_toggle_overlay_cfg_click(self) -> None:
        if self._al_toggle_overlay_cfg is not None:
            self._al_toggle_overlay_cfg()
        else:
            abrir = not self.panel_overlay_cfg.isVisible()
            if abrir and self._compacto:
                self._al_toggle_expandir()
            self.mostrar_subpanel(False, False, ajustes=False, overlay_cfg=abrir)

    def _al_slider_transparencia(self, nivel: int) -> None:
        self._transparencia = max(0, min(100, int(nivel)))
        if hasattr(self, "_lbl_transparencia"):
            self._lbl_transparencia.setText(f"{self._transparencia}%")
        self.update()
        if self._al_cambiar_transparencia is not None:
            self._al_cambiar_transparencia(self._transparencia)

    def set_transparencia(self, nivel: int) -> None:
        self._transparencia = max(0, min(100, int(nivel)))
        if hasattr(self, "slider_transparencia"):
            self.slider_transparencia.set_valor(self._transparencia)
        if hasattr(self, "_lbl_transparencia"):
            self._lbl_transparencia.setText(f"{self._transparencia}%")
        self.update()

    def _al_toggle_auto_ocultar_click(self) -> None:
        self._auto_ocultar = not self._auto_ocultar
        self._refrescar_controles_overlay_cfg()
        if self._al_cambiar_auto_ocultar is not None:
            self._al_cambiar_auto_ocultar(self._auto_ocultar)

    def _al_seleccionar_sensibilidad(self, px_val: int) -> None:
        self._sensibilidad_borde = max(2, min(16, int(px_val)))
        self._refrescar_controles_overlay_cfg()
        if self._al_cambiar_sensibilidad is not None:
            self._al_cambiar_sensibilidad(self._sensibilidad_borde)

    def _refrescar_controles_overlay_cfg(self) -> None:
        if not hasattr(self, "btn_auto_ocultar"):
            return
        if self._auto_ocultar:
            self.btn_auto_ocultar.setText("Auto-ocultar: ON")
            self.btn_auto_ocultar.setStyleSheet(
                "background-color: rgba(255, 255, 255, 0.07); color: rgba(255,255,255,0.88); border: 1px solid rgba(255,255,255,0.12); padding: 3px 9px; font-size: 10.5px; font-weight: 500; border-radius: 9px;"
            )
        else:
            self.btn_auto_ocultar.setText("Dock fijado")
            self.btn_auto_ocultar.setStyleSheet(
                "background-color: rgba(246, 246, 248, 0.94); color: #0B0B0E; border: 1px solid #FFFFFF; padding: 3px 9px; font-size: 10.5px; font-weight: 600; border-radius: 9px;"
            )

        for val, btn in getattr(self, "_btns_sens", {}).items():
            if val == self._sensibilidad_borde:
                btn.setStyleSheet(
                    "background-color: rgba(246, 246, 248, 0.94); color: #0B0B0E; border: 1px solid #FFFFFF; padding: 2px 9px; font-size: 10.5px; font-weight: 600; border-radius: 9px;"
                )
            else:
                btn.setStyleSheet(
                    "background-color: rgba(255, 255, 255, 0.07); color: rgba(255,255,255,0.82); border: 1px solid rgba(255,255,255,0.12); padding: 2px 9px; font-size: 10.5px; border-radius: 9px;"
                )

    def _al_toggle_tema_click(self) -> None:
        nuevo = "morado" if self._tema_dock == "negro" else "negro"
        self.set_tema_dock(nuevo)
        if self._al_cambiar_tema is not None:
            self._al_cambiar_tema(nuevo)

    def set_tema_dock(self, tema: str) -> None:
        t = "morado" if str(tema).strip().lower() == "morado" else "negro"
        if t == self._tema_dock and getattr(self, "_tema_aplicado", False):
            return
        self._tema_dock = t
        self._aplicar_tema_dock()

    def _aplicar_tema_dock(self) -> None:
        self._tema_aplicado = True
        es_morado = self._tema_dock == "morado"
        sub_bg = "rgba(22, 16, 44, 0.92)" if es_morado else "rgba(255, 255, 255, 0.05)"
        sub_bd = "rgba(167, 139, 250, 0.24)" if es_morado else "rgba(255, 255, 255, 0.09)"
        for card, obj in (
            (self.panel_vision, "DockSubCard"),
            (self.panel_obs, "DockObsCard"),
            (self.panel_ajustes, "DockAjustesCard"),
            (self.panel_overlay_cfg, "DockOverlayCfgCard"),
        ):
            card.setStyleSheet(
                f"QFrame#{obj} {{ background-color: {sub_bg}; border: 1px solid {sub_bd}; border-radius: 14px; }}"
            )

        if self._orbe_acoplado:
            bp_bg = "rgba(124, 92, 255, 0.16)" if es_morado else "rgba(255, 255, 255, 0.06)"
            bp_bd = "rgba(167, 139, 250, 0.35)" if es_morado else "rgba(255, 255, 255, 0.12)"
            self.brand_btn.setStyleSheet(
                f"QFrame#DockBrandPill {{ background-color: {bp_bg}; border: 1px solid {bp_bd}; border-radius: 15px; }}"
                f"QFrame#DockBrandPill:hover {{ border-color: {CYAN if es_morado else '#FFFFFF'}; }}"
            )

        ico_col = ACCENT_BRIGHT if es_morado else "#F4F4F6"
        self.btn_tema.setStyleSheet(self._estilo_btn_circular(activo=es_morado))
        self.btn_tema.setIcon(svg_icon("moon", "#FFFFFF" if es_morado else "#E5E7EB", 13))

        aj_abierto = self.panel_ajustes.isVisible()
        self.btn_ajustes.setStyleSheet(self._estilo_btn_circular(activo=aj_abierto))
        self.btn_ajustes.setIcon(
            svg_icon("gear", "#0B0B0E" if (aj_abierto and not es_morado) else ico_col, 13)
        )

        self.btn_expandir.setStyleSheet(self._estilo_btn_circular())
        self.btn_expandir.setIcon(
            svg_icon("chevron_down" if self._compacto else "chevron_up", ico_col, 13)
        )

        ov_abierto = self.panel_overlay_cfg.isVisible()
        self.btn_overlay_cfg.setStyleSheet(self._estilo_btn_circular(activo=ov_abierto))
        self.btn_overlay_cfg.setIcon(
            svg_icon("sliders", "#0B0B0E" if (ov_abierto and not es_morado) else (CYAN if es_morado else "#E5E7EB"), 14)
        )
        self.btn_comentar_act.setStyleSheet(self._estilo_btn_circular())
        self.btn_comentar_act.setIcon(svg_icon("sparkles", ACCENT_BRIGHT if es_morado else "#E5E7EB", 14))
        self.btn_app_act.setStyleSheet(self._estilo_btn_circular())
        self.btn_app_act.setIcon(svg_icon("overlay", "#FFFFFF" if es_morado else "#E5E7EB", 14))
        self.btn_stop.setStyleSheet(self._estilo_btn_circular(danger=True))
        self.btn_stop.setIcon(svg_icon("stop", "#FCA5A5", 13))

        for tile in (self.tile_mic, self.tile_vision, self.tile_obs, self.tile_discord):
            tile.set_tema(self._tema_dock)
        self.slider_vol.set_tema(self._tema_dock)
        if hasattr(self, "slider_transparencia"):
            self.slider_transparencia.set_tema(self._tema_dock)
        if hasattr(self, "btn_tema_rapido"):
            self.btn_tema_rapido.setText("Tema: Morado" if es_morado else "Tema: Negro")
        self.update()

    def set_compacto(self, compacto: bool) -> None:
        """Muestra solo la franja superior Bloom hasta que el usuario expanda el dock."""
        self._compacto = bool(compacto)
        for widget in self._widgets_solo_expandido:
            widget.setVisible(not self._compacto)
        if self._compacto:
            self.panel_vision.setVisible(False)
            self.panel_obs.setVisible(False)
            self.panel_ajustes.setVisible(False)
            self.panel_overlay_cfg.setVisible(False)
        self.status_label.setMinimumWidth(64 if self._compacto else 90)
        self.status_label.setMaximumWidth(170 if self._compacto else 16777215)
        ico_col = ACCENT_BRIGHT if self._tema_dock == "morado" else "#F4F4F6"
        self.btn_expandir.setIcon(
            svg_icon("chevron_down" if self._compacto else "chevron_up", ico_col, 13)
        )
        self.btn_expandir.setToolTip(
            "Expandir controles" if self._compacto else "Contraer controles"
        )
        self.btn_ajustes.setStyleSheet(self._estilo_btn_circular(activo=self.panel_ajustes.isVisible()))
        self.updateGeometry()
        self.update()

    # --- Pintado superficie Bloom con curvas cóncavas superiores --------------
    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        fl = float(_FLARE_PX)
        rad = 20.0 if (not self.panel_vision.isVisible() and not self.panel_obs.isVisible() and not self.panel_ajustes.isVisible()) else 18.0
        rad = min(rad, max(8.0, (h - fl) / 2.0))

        # Silueta continua estilo Bloom EdgeSurface (flares cóncavos 13px arriba + bordes redondeados abajo)
        path = QPainterPath()
        path.moveTo(0.0, 0.0)
        path.cubicTo(10.0, 0.0, fl, 3.0, fl, fl)
        path.lineTo(fl, h - rad - 1.0)
        path.quadTo(fl, h - 1.0, fl + rad, h - 1.0)
        path.lineTo(w - fl - rad, h - 1.0)
        path.quadTo(w - fl, h - 1.0, w - fl, h - rad - 1.0)
        path.lineTo(w - fl, fl)
        path.cubicTo(w - fl, 3.0, w - 10.0, 0.0, w, 0.0)
        path.closeSubpath()

        # 0% = 255 (100% sólido) -> 100% = 75 (muy transparente, texto e íconos siguen nítidos)
        alpha_fondo = int(round(255 - (self._transparencia / 100.0) * 180))
        if self._tema_dock == "morado":
            fill_col = QColor(17, 11, 32, alpha_fondo)
        else:
            fill_col = QColor(10, 10, 13, alpha_fondo)
        p.fillPath(path, fill_col)

        # Borde reflectante continuo estilo Bloom (sutil en negro, luminoso en morado)
        rim = QPainterPath()
        rim.moveTo(0.5, 0.5)
        rim.cubicTo(10.0, 0.5, fl, 3.2, fl, fl)
        rim.lineTo(fl, h - rad - 1.2)
        rim.quadTo(fl, h - 1.2, fl + rad, h - 1.2)
        rim.lineTo(w - fl - rad, h - 1.2)
        rim.quadTo(w - fl, h - 1.2, w - fl, h - rad - 1.2)
        rim.lineTo(w - fl, fl)
        rim.cubicTo(w - fl, 3.2, w - 10.0, 0.5, w - 0.5, 0.5)

        if self._grabando_actual:
            rim_col = QColor(DANGER)
            rim_col.setAlpha(210)
            p.setPen(QPen(rim_col, 1.4))
        elif self._tema_dock == "morado":
            grad = QLinearGradient(QPointF(fl, 0.0), QPointF(w - fl, h))
            grad.setColorAt(0.0, QColor(167, 139, 250, 140))
            grad.setColorAt(0.5, QColor(self._acento_borde.red(), self._acento_borde.green(), self._acento_borde.blue(), 170))
            grad.setColorAt(1.0, QColor(34, 211, 238, 140))
            p.setPen(QPen(grad, 1.3))
        else:
            p.setPen(QPen(QColor(255, 255, 255, 38), 1.1))
        p.drawPath(rim)
        p.end()

    # --- Actualizadores de UI -------------------------------------------------
    def vincular_esfera_flotante(self, esfera: Any) -> None:
        self._esfera_flotante_ref = esfera
        try:
            esfera.vincular_dock(self)
        except Exception:
            pass

    def posicion_socket_global(self) -> QPoint:
        try:
            if self.brand_btn and self._orbe_acoplado and self.isVisible():
                self._socket_offset = self.brand_btn.geometry().center()
            if self.isVisible():
                return self.mapToGlobal(self._socket_offset)
        except Exception:
            pass
        return self.pos() + QPoint(34, 22)

    def marcar_orbe_acoplado(self, acoplado: bool) -> None:
        self._orbe_acoplado = bool(acoplado)
        self.orbe.setVisible(self._orbe_acoplado)
        self.brand_btn.setVisible(self._orbe_acoplado)
        if self._orbe_acoplado:
            self._aplicar_tema_dock()
            self.brand_btn.setToolTip("Clic: sacar esfera flotante · Clic derecho: cambiar color")

    def resaltar_socket_magnetico(self, resaltar: bool) -> None:
        if self._orbe_acoplado:
            return
        res = bool(resaltar)
        if getattr(self, "_socket_resaltado", None) == res:
            return
        self._socket_resaltado = res
        if res:
            self.brand_btn.setStyleSheet(
                f"QFrame#DockBrandPill {{ background-color: rgba(34, 211, 238, 0.25); border: 2px solid {CYAN}; border-radius: 15px; }}"
            )
        else:
            self.marcar_orbe_acoplado(False)

    def animar_desacople_esfera(self) -> None:
        reproducir_tono_suave("orbe_desacoplar")
        origen = self.posicion_socket_global()
        self.marcar_orbe_acoplado(False)
        if self._esfera_flotante_ref is not None:
            self._esfera_flotante_ref.animar_desacople_desde_dock(origen)

    def _al_clic_brand_label(self, _evento: Any = None) -> None:
        if self._al_abrir_app is not None:
            self._al_abrir_app()

    def _al_clic_orbe_dock(self) -> None:
        if self._esfera_flotante_ref is not None and self._esfera_flotante_ref.isVisible():
            self._esfera_flotante_ref.animar_acople_a_dock()
        elif self._al_toggle_esfera is not None:
            self._al_toggle_esfera()
        else:
            self.animar_desacople_esfera()

    def set_mic_usuario_liberado(self, liberado: bool) -> None:
        self._mic_liberado = bool(liberado)
        if self._mic_liberado:
            self.tile_mic.set_estado(estado="Libre (activo)", icono="mic", activo=True, acento=SUCCESS)
            self.tile_mic.setToolTip("Micrófono DESBLOQUEADO: habla sin pulsar tecla. Clic para volver a PTT.")
            reproducir_tono_suave("hablar_inicio")
        else:
            self.tile_mic.set_estado(estado="Modo tecla (PTT)", icono="mic", activo=False, acento=CYAN)
            self.tile_mic.setToolTip("Modo Tecla: mantén presionada tu tecla para hablar. Clic para desbloquear.")
            reproducir_tono_suave("hablar_fin")

    def set_canal_discord_activo(self, activo: bool, detalle: str = "") -> None:
        """Refleja el estado real del bot; el clic del dock nunca lo conecta."""
        app = QCoreApplication.instance()
        if app is not None and QThread.currentThread() != app.thread():
            self._puente.publicar(lambda: self.set_canal_discord_activo(activo, detalle))
            return
        nuevo = bool(activo)
        estado_clave = (nuevo, str(detalle or ""))
        if getattr(self, "_ultimo_estado_discord", None) == estado_clave:
            return
        self._ultimo_estado_discord = estado_clave
        self._canal_discord_activo = nuevo
        if self._canal_discord_activo:
            self.tile_discord.set_estado(
                estado=(detalle[:20] if detalle else "En canal"),
                icono="discord",
                activo=True,
                acento="#5865F2",
            )
            self.tile_discord.setToolTip(f"Atenea está en {detalle or 'el canal de voz de Discord'}.")
            reproducir_tono_suave("hablar_inicio")
        else:
            self.tile_discord.set_estado(estado="Desconectada", icono="discord", activo=False, acento="#5865F2")
            self.tile_discord.setToolTip(
                "Estado de Atenea en Discord. Dile por voz «métete al voice chat» para entrar."
                + (f" {detalle}" if detalle else "")
            )
            reproducir_tono_suave("hablar_fin")

    def _al_toggle_mic_usuario_click(self) -> None:
        self.set_mic_usuario_liberado(not self._mic_liberado)
        if self._al_toggle_mic_usuario is not None:
            self._al_toggle_mic_usuario(self._mic_liberado)

    def _al_toggle_canal_discord_click(self) -> None:
        if self._al_toggle_canal_discord is not None:
            self._al_toggle_canal_discord(self._canal_discord_activo)

    def set_volumen(self, vol: int) -> None:
        self._volumen = max(0, min(100, int(vol)))
        if hasattr(self, "slider_vol"):
            self.slider_vol.set_valor(self._volumen)

    def set_perfil(self, texto: str, en_juego: bool) -> None:
        clave = (str(texto), bool(en_juego))
        if getattr(self, "_ultimo_perfil_clave", None) == clave:
            return
        self._ultimo_perfil_clave = clave
        self._modo_juego = bool(en_juego)
        self.lbl_perfil.set_estado(texto, SUCCESS if en_juego else ACCENT_BRIGHT)
        if hasattr(self, "btn_perfil_rapido"):
            self.btn_perfil_rapido.setText("Modo Juego" if en_juego else "Modo Trabajo")
            self.btn_perfil_rapido.setIcon(
                svg_icon("gamepad" if en_juego else "brain", SUCCESS if en_juego else ACCENT_BRIGHT, 12)
            )
        self.orbe.set_modo_juego(en_juego)
        self.onda.set_modo_juego(en_juego)
        if en_juego:
            self._acento_borde = QColor(SUCCESS)
        elif not getattr(self, "_grabando_actual", False):
            self._acento_borde = QColor(self._color_emocion_actual)
        if hasattr(self, "_esfera_flotante_ref") and self._esfera_flotante_ref is not None:
            try:
                self._esfera_flotante_ref.set_modo_juego(en_juego)
            except Exception:
                pass
        self.update()

    def set_emocion_orbe(self, emocion: str, color: str = "") -> None:
        self.orbe.set_emocion(emocion, color)
        paleta = resolver_paleta_emocion(emocion, color)
        c_hex = color if (color and color.startswith("#")) else paleta.get("primary", CYAN)
        self._color_emocion_actual = QColor(c_hex)
        if not self._grabando_actual:
            self._acento_borde = QColor(self._color_emocion_actual)
        self.update()

    def _al_cambiar_color_orbe_dock(self, emo: str) -> None:
        if emo == "automatico":
            self.set_emocion_orbe("serena", CYAN)
            if self._esfera_flotante_ref is not None:
                self._esfera_flotante_ref.set_emocion("serena", CYAN, "Serena", 0)
        else:
            from core.estado_orbe import PALETA_ORBE

            info = PALETA_ORBE.get(emo, {})
            col = info.get("color", CYAN)
            self.set_emocion_orbe(emo, col)
            if self._esfera_flotante_ref is not None:
                self._esfera_flotante_ref.set_emocion(emo, col, info.get("etiqueta", emo.title()), 60)
        if self._al_cambiar_color is not None:
            self._al_cambiar_color(emo)

    def set_voz_activa(self, activa: bool, grabando: bool = False) -> None:
        a, g = bool(activa), bool(grabando)
        if getattr(self, "_ultima_voz_clave", None) == (a, g):
            return
        self._ultima_voz_clave = (a, g)
        self.onda.set_estado(a, g)
        self._grabando_actual = g
        self.orbe.set_escuchando(g)
        self.orbe.set_hablando(a and not g)
        if g:
            self._acento_borde = QColor(DANGER)
        else:
            self._acento_borde = QColor(self._color_emocion_actual)
        self.update()

    def set_status(self, texto: str, color: str = TEXT_SECONDARY) -> None:
        if self.status_label.text() != texto:
            self.status_label.setText(texto)
        bg = "transparent"
        border = "none"
        c = color or "rgba(255, 255, 255, 0.85)"
        if "🎙️ Tú:" in texto:
            bg = "rgba(0, 229, 255, 0.12)"
            border = "1px solid rgba(0, 229, 255, 0.35)"
            c = "#38BDF8"
        elif "✨ Atenea" in texto:
            bg = "rgba(163, 139, 255, 0.14)"
            border = "1px solid rgba(163, 139, 255, 0.40)"
            c = "#C4B5FD"
        estilo_clave = (c, border, bg)
        if getattr(self, "_ultimo_status_estilo", None) != estilo_clave:
            self._ultimo_status_estilo = estilo_clave
            self.status_label.setStyleSheet(
                f"color: {c}; font-size: 11.5px; font-weight: 500; border: {border}; background: {bg}; border-radius: 9px; padding: 2px 7px;"
            )

    def actualizar_boton_vision(self, visibles_count: int, total: int, expandido: bool) -> None:
        if visibles_count > 0:
            self.tile_vision.set_estado(
                estado=f"{visibles_count}/{total} en vivo",
                icono="eye",
                activo=True,
                acento=SUCCESS,
            )
        elif expandido:
            self.tile_vision.set_estado(
                estado="Monitores...",
                icono="monitor",
                activo=True,
                acento=WARNING,
            )
        else:
            self.tile_vision.set_estado(
                estado="Oculto · Privado",
                icono="eye_off",
                activo=False,
                acento=SUCCESS,
            )

    def actualizar_monitores(self, monitores: list[dict[str, Any]], visibles: set[int]) -> None:
        while self.mon_cards_row.count():
            item = self.mon_cards_row.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()

        total = len(monitores) or 3
        activos = len([i for i in range(total) if i in visibles])
        if activos == 0:
            self.lbl_vision_resumen.set_estado("Privado (0)", DANGER)
        else:
            self.lbl_vision_resumen.set_estado(f"{activos}/{total} en vivo", SUCCESS)

        for idx in range(total):
            m = monitores[idx] if idx < len(monitores) else {}
            nombre = str(m.get("nombre") or "").strip() or f"Monitor {idx + 1}"
            on = idx in visibles
            btn = QPushButton(f"{nombre} · {'Activo' if on else 'Oculto'}")
            btn.setIcon(svg_icon("eye" if on else "lock", "#FFFFFF" if on else "#FCA5A5", 12))
            if on:
                btn.setStyleSheet(
                    "background-color: #065F46; color: #FFFFFF; border: 1px solid #35D07F; border-radius: 10px; padding: 5px 8px; font-size: 10.5px; font-weight: 600;"
                )
            else:
                btn.setStyleSheet(
                    "background-color: rgba(127, 29, 29, 0.45); color: #FECACA; border: 1px solid rgba(239, 68, 68, 0.35); border-radius: 10px; padding: 5px 8px; font-size: 10.5px; font-weight: 500;"
                )
            btn.clicked.connect(lambda _=False, i=idx: self._al_toggle_monitor(i))
            self.mon_cards_row.addWidget(btn, 1)

    def actualizar_modo_stream(self, en_vivo: bool) -> None:
        if en_vivo:
            self.btn_modo_stream.setText("En Vivo")
            self.btn_modo_stream.setIcon(svg_icon("broadcast", "#FFFFFF", 11))
            self.btn_modo_stream.setStyleSheet(
                "background-color: #991B1B; color: #FFFFFF; border: 1px solid #EF4444; padding: 4px 8px; font-size: 10.5px; border-radius: 9px;"
            )
        else:
            self.btn_modo_stream.setText("Modo: Captura")
            self.btn_modo_stream.setIcon(svg_icon("camera", ACCENT_BRIGHT, 11))
            self.btn_modo_stream.setStyleSheet("padding: 4px 8px; font-size: 10.5px; border-radius: 9px;")

    def actualizar_comentario_pantalla(self, activo: bool) -> None:
        """Refleja si los comentarios automáticos de pantalla están encendidos."""
        self.btn_comentario_auto.setText("Auto: ON" if activo else "Auto: OFF")
        if activo:
            self.btn_comentario_auto.setIcon(svg_icon("sparkles", "#FFFFFF", 11))
            self.btn_comentario_auto.setStyleSheet(
                "background-color: #065F46; color: #FFFFFF; border: 1px solid #35D07F; "
                "padding: 4px 8px; font-size: 10.5px; border-radius: 9px;"
            )
        else:
            self.btn_comentario_auto.setIcon(svg_icon("sparkles", TEXT_SECONDARY, 11))
            self.btn_comentario_auto.setStyleSheet(
                "padding: 4px 8px; font-size: 10.5px; border-radius: 9px;"
            )

    def actualizar_estado_overlays_obs(
        self,
        esfera_activa: bool,
        chat_activo: bool,
    ) -> None:
        """Actualiza el indicador visual real (ON/OFF) de Esfera OBS y Chat Multiplataforma."""
        estilo_on = (
            "QPushButton { background-color: rgba(46, 204, 113, 0.22); "
            "color: #6EE7B7; border: 1px solid rgba(53, 208, 127, 0.65); "
            "border-radius: 9px; padding: 4px 10px; font-size: 10.5px; font-weight: 600; }"
            "QPushButton:hover { background-color: rgba(46, 204, 113, 0.34); }"
        )
        estilo_off = (
            "QPushButton { background-color: rgba(255, 255, 255, 0.06); "
            "color: #9EA4B0; border: 1px solid rgba(255, 255, 255, 0.14); "
            "border-radius: 9px; padding: 4px 10px; font-size: 10.5px; font-weight: 500; }"
            "QPushButton:hover { background-color: rgba(255, 255, 255, 0.12); color: #FFFFFF; }"
        )
        self.btn_obs_esfera.setText("● Esfera · Activa" if esfera_activa else "○ Esfera · Inactiva")
        self.btn_obs_esfera.setStyleSheet(estilo_on if esfera_activa else estilo_off)
        self.btn_obs_chat.setText("● Chat · Activo" if chat_activo else "○ Chat · Inactivo")
        self.btn_obs_chat.setStyleSheet(estilo_on if chat_activo else estilo_off)

    def actualizar_escenas_obs(
        self, escenas: list[str], escena_actual: str, conectado: bool
    ) -> None:
        while self.obs_sc_row.count():
            item = self.obs_sc_row.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()

        self.tile_obs.set_estado(
            estado=(escena_actual[:18] if (conectado and escena_actual) else ("Conectado" if conectado else "Cerrado")),
            icono="obs",
            activo=conectado,
            acento=ACCENT_BRIGHT,
        )

        lbl = QLabel("Escenas:" if conectado else "OBS cerrado:")
        lbl.setStyleSheet(
            f"color: {TEXT_SECONDARY if conectado else DANGER}; font-size: 11px; font-weight: 600;"
        )
        self.obs_sc_row.addWidget(lbl)

        if not conectado:
            b_open = QPushButton("Abrir OBS")
            b_open.setIcon(svg_icon("play", ACCENT_BRIGHT, 11))
            b_open.setStyleSheet("padding: 3px 8px; font-size: 10.5px; border-radius: 9px;")
            prim = escenas[0] if escenas else "Scene"
            b_open.clicked.connect(lambda: self._al_accion_obs("escena", prim))
            self.obs_sc_row.addWidget(b_open)

        for sc in escenas[:6]:
            activa = conectado and (sc == escena_actual)
            b = QPushButton(sc)
            if activa:
                b.setProperty("variant", "primary")
            b.setStyleSheet("padding: 3px 8px; font-size: 10.5px; border-radius: 9px;")
            b.clicked.connect(lambda _=False, s=sc: self._al_accion_obs("escena", s))
            self.obs_sc_row.addWidget(b)

        b_ref = QPushButton()
        b_ref.setProperty("variant", "ghost")
        b_ref.setIcon(svg_icon("refresh", TEXT_SECONDARY, 11))
        b_ref.setFixedSize(24, 24)
        b_ref.clicked.connect(self._al_actualizar_obs)
        self.obs_sc_row.addWidget(b_ref)
        self.obs_sc_row.addStretch(1)

    def mostrar_subpanel(
        self, vision: bool, obs: bool, ajustes: bool = False, overlay_cfg: bool = False
    ) -> None:
        self.panel_vision.setVisible(bool(vision))
        self.panel_obs.setVisible(bool(obs))
        self.panel_ajustes.setVisible(bool(ajustes))
        self.panel_overlay_cfg.setVisible(bool(overlay_cfg))
        es_morado = self._tema_dock == "morado"
        ico_col = ACCENT_BRIGHT if es_morado else "#F4F4F6"
        self.btn_ajustes.setStyleSheet(self._estilo_btn_circular(activo=bool(ajustes)))
        self.btn_ajustes.setIcon(
            svg_icon("gear", "#0B0B0E" if (ajustes and not es_morado) else ico_col, 13)
        )
        self.btn_overlay_cfg.setStyleSheet(self._estilo_btn_circular(activo=bool(overlay_cfg)))
        self.btn_overlay_cfg.setIcon(
            svg_icon("sliders", "#0B0B0E" if (overlay_cfg and not es_morado) else (CYAN if es_morado else "#E5E7EB"), 14)
        )
        self.setMinimumHeight(0)
        self.setMaximumHeight(16777215)
        if self.layout() is not None:
            self.layout().invalidate()
            self.layout().activate()
        self.update()

    # --- API puente compatible con OverlayLocal -------------------------------
    def geometry(self, spec: str | None = None) -> Any:
        if spec is None:
            return super().geometry()
        m = _GEOM_RE.match(str(spec).strip())
        if m:
            w, h, x, y = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
            if self.width() != w or self.height() != h:
                self.setFixedSize(w, h)
            if self.x() != x or self.y() != y:
                self.move(x, y)
        return None

    def attributes(self, nombre: str, valor: Any = None) -> Any:
        if nombre == "-alpha":
            if valor is None:
                return float(self.windowOpacity())
            alpha = max(0.0, min(1.0, float(valor)))
            self.setWindowOpacity(alpha)
            return None
        if nombre == "-topmost":
            if valor is None:
                return self._topmost
            nuevo = bool(valor)
            if nuevo != self._topmost:
                self._topmost = nuevo
                self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, nuevo)
                if self.isVisible():
                    self.show()
            return None
        return None

    def after(self, ms: int, fn: Callable[[], None]) -> None:
        app = QCoreApplication.instance()
        if app is not None and QThread.currentThread() == app.thread():
            if ms <= 0:
                QTimer.singleShot(0, fn)
            else:
                QTimer.singleShot(int(ms), fn)
            return

        def programar() -> None:
            if ms <= 0:
                try:
                    fn()
                except Exception:
                    pass
            else:
                QTimer.singleShot(int(ms), fn)

        self._puente.publicar(programar)

    def deiconify(self) -> None:
        self.show()
        self.raise_()
        self.orbe._evaluar_timer()
        self.onda._evaluar_timer()

    def lift(self) -> None:
        self.raise_()

    def withdraw(self) -> None:
        self.hide()

    def winfo_width(self) -> int:
        return int(self.width())

    def winfo_height(self) -> int:
        return int(self.height())

    def winfo_rootx(self) -> int:
        return int(self.x())

    def winfo_rooty(self) -> int:
        return int(self.y())

    def destroy(self) -> None:
        self.close()
        self.deleteLater()


def _color_dot_icon(hex_color: str) -> QIcon:
    px = QPixmap(14, 14)
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(QPen(QColor(255, 255, 255, 110), 1.0))
    p.setBrush(QColor(hex_color))
    p.drawEllipse(QRectF(2.0, 2.0, 10.0, 10.0))
    p.end()
    return QIcon(px)


class EsferaFlotanteQt(QWidget):
    """Esfera flotante independiente en el escritorio, movible y redimensionable."""

    _TAMANOS_PRESET: tuple[tuple[str, int], ...] = (
        ("Pequeña (92 px)", 92),
        ("Mediana (144 px)", 144),
        ("Grande (210 px)", 210),
        ("Gigante (280 px)", 280),
    )

    def __init__(
        self,
        *,
        tamano_inicial: int = 144,
        al_abrir_app: Callable[[], None] | None = None,
        al_ocultar: Callable[[], None] | None = None,
        al_acoplar: Callable[[], None] | None = None,
        al_cambiar_color: Callable[[str], None] | None = None,
        al_cambiar_posicion: Callable[[str, float, float], None] | None = None,
        al_cambiar_tamano: Callable[[int], None] | None = None,
    ) -> None:
        super().__init__(None)
        self._al_abrir_app = al_abrir_app
        self._al_ocultar = al_ocultar
        self._al_acoplar = al_acoplar
        self._al_cambiar_color = al_cambiar_color
        self._al_cambiar_posicion = al_cambiar_posicion
        self._al_cambiar_tamano = al_cambiar_tamano

        self._tamano_px = max(72, min(320, int(tamano_inicial)))
        self._modo_juego = False
        self._emocion = "serena"
        self._color_hex = CYAN
        self._arrastrando = False
        self._drag_origin = QPoint()
        self._drag_offset = QPoint()
        self._movio_en_drag = False
        self._hover = False
        self._anim_pos: QPropertyAnimation | None = None
        self._anim_kind: str = ""
        self._acople_publicado: bool = False
        self._dock_ref: Any | None = None
        self._ultima_pos_valida: QPoint | None = None
        self._dockeando: bool = False

        self.setWindowTitle("Atenea Esfera Flotante")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("Arrastra para mover · Clic derecho: tamaño y color · Doble clic: abrir Atenea")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(4)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.orbe = AteneaOrbWidget(self._tamano_px, interactivo=False, mostrar_particulas=True)
        self.orbe.set_emocion("serena")
        lay.addWidget(self.orbe, 0, Qt.AlignmentFlag.AlignCenter)

        self.lbl_badge = QLabel("Serena")
        self.lbl_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_badge.setStyleSheet(
            f"background-color: rgba(12, 10, 22, 220); color: {TEXT_PRIMARY}; "
            f"border: 1px solid {BORDER_HOVER}; border-radius: 9px; "
            "padding: 2px 8px; font-size: 10.5px; font-weight: 600;"
        )
        self.lbl_badge.setVisible(False)
        lay.addWidget(self.lbl_badge, 0, Qt.AlignmentFlag.AlignCenter)

        self._timer_badge = QTimer(self)
        self._timer_badge.setSingleShot(True)
        self._timer_badge.timeout.connect(self._ocultar_badge_si_no_hover)

        self._aplicar_dimensiones_ventana()
        self.mover_a_posicion("abajo_derecha", animar=False)

    def _aplicar_dimensiones_ventana(self) -> None:
        w = self._tamano_px + 24
        h = self._tamano_px + 38
        self.setFixedSize(w, h)

    def _pantalla_disponible(self) -> Any:
        scr = QGuiApplication.primaryScreen()
        if scr is not None:
            return scr.availableGeometry()
        from PySide6.QtCore import QRect

        return QRect(0, 0, 1920, 1080)

    def set_tamano_px(self, px: int) -> None:
        nuevo = max(72, min(320, int(px)))
        if nuevo == self._tamano_px and self.orbe.width() == nuevo:
            return
        centro = self.frameGeometry().center()
        self._tamano_px = nuevo
        self.orbe.set_tamano(nuevo)
        self._aplicar_dimensiones_ventana()
        avail = self._pantalla_disponible()
        nx = max(avail.x() + 8, min(avail.right() - self.width() - 8, centro.x() - self.width() // 2))
        ny = max(avail.y() + 8, min(avail.bottom() - self.height() - 8, centro.y() - self.height() // 2))
        self.move(nx, ny)
        self.update()

    def mover_a_posicion(
        self,
        posicion: str = "",
        x_rel: float | None = None,
        y_rel: float | None = None,
        *,
        animar: bool = True,
    ) -> None:
        from core.estado_orbe import POSICIONES_ORBE, resolver_posicion

        # Un sondeo de deriva no debe cortar el acople/desacople ni un arrastre:
        # stop() no emite finished(), y eso dejaba _dockeando clavado en True.
        if self._dockeando or self._arrastrando or self._anim_kind in ("acople", "desacople"):
            return

        avail = self._pantalla_disponible()
        margin = 24
        w, h = self.width(), self.height()
        rx, ry = 1.0, 1.0
        pos_key = resolver_posicion(posicion) if posicion else ""
        if pos_key in POSICIONES_ORBE:
            rx = float(POSICIONES_ORBE[pos_key]["x"])
            ry = float(POSICIONES_ORBE[pos_key]["y"])
        elif x_rel is not None and y_rel is not None:
            rx = max(0.0, min(1.0, float(x_rel)))
            ry = max(0.0, min(1.0, float(y_rel)))

        usable_w = max(0, avail.width() - w - margin * 2)
        usable_h = max(0, avail.height() - h - margin * 2)
        dest_x = int(avail.x() + margin + usable_w * rx)
        dest_y = int(avail.y() + margin + usable_h * ry)
        destino = QPoint(dest_x, dest_y)
        curr = self.pos()
        dist = math.hypot(destino.x() - curr.x(), destino.y() - curr.y())
        if dist < 3:
            return

        if self._anim_pos is not None:
            self._anim_pos.stop()
            self._anim_pos = None

        if animar and self.isVisible():
            # Movimiento dinámico y suave tipo puntero: entre 260ms y 520ms según distancia
            dur = int(max(260, min(520, 200 + dist * 0.30)))
            anim = QPropertyAnimation(self, b"pos", self)
            anim.setDuration(dur)
            anim.setStartValue(curr)
            anim.setEndValue(destino)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            anim.finished.connect(self._limpiar_anim_pos)
            anim.start()
            self._anim_pos = anim
        else:
            self.move(destino)

    def _limpiar_anim_pos(self) -> None:
        self._anim_pos = None

    def set_emocion(self, emocion: str, color: str = "", etiqueta: str = "", duracion: int = 0) -> None:
        cambio = emocion != self._emocion or (color and color != self._color_hex)
        self._emocion = emocion or "serena"
        if color:
            self._color_hex = color
        self.orbe.set_emocion(self._emocion, color)
        texto = etiqueta or self._emocion.title()
        if duracion > 0:
            texto = f"{texto} · {duracion}s"
        self.lbl_badge.setText(texto)
        if color and color.startswith("#"):
            self.lbl_badge.setStyleSheet(
                f"background-color: rgba(12, 10, 22, 225); color: {TEXT_PRIMARY}; "
                f"border: 1px solid {color}; border-radius: 9px; "
                "padding: 2px 8px; font-size: 10.5px; font-weight: 600;"
            )
        if cambio and self.isVisible():
            self.lbl_badge.setVisible(True)
            self._timer_badge.start(2400)

    def set_hablando(self, activo: bool) -> None:
        self.orbe.set_hablando(activo)

    def set_escuchando(self, activo: bool) -> None:
        self.orbe.set_escuchando(activo)

    def set_modo_juego(self, activo: bool) -> None:
        self._modo_juego = bool(activo)
        self.orbe.set_modo_juego(self._modo_juego)

    def vincular_dock(self, dock: Any) -> None:
        self._dock_ref = dock

    def animar_desacople_desde_dock(self, origen: QPoint) -> None:
        self._dockeando = False
        self.show()
        self.raise_()
        self.activateWindow()
        self.orbe._evaluar_timer()
        if self._dock_ref is not None:
            self._dock_ref.marcar_orbe_acoplado(False)

        avail = self._pantalla_disponible()
        target = self._ultima_pos_valida or QPoint(
            max(avail.x() + 24, min(avail.right() - self.width() - 24, origen.x() - self.width() // 2)),
            min(avail.bottom() - self.height() - 40, origen.y() + 85),
        )
        start_pos = origen - QPoint(self.width() // 2, self.height() // 2)
        self.move(start_pos)

        if self._anim_pos is not None:
            self._anim_pos.stop()
        anim = QPropertyAnimation(self, b"pos", self)
        anim.setDuration(420)
        anim.setStartValue(start_pos)
        anim.setEndValue(target)
        anim.setEasingCurve(QEasingCurve.Type.OutBack)
        anim.finished.connect(lambda: self._limpiar_anim("desacople"))
        anim.start()
        self._anim_pos = anim
        self._anim_kind = "desacople"

    def _limpiar_anim(self, kind: str) -> None:
        if self._anim_kind == kind:
            self._anim_kind = ""
        if self._anim_pos is not None and self._anim_pos.state() != QPropertyAnimation.State.Running:
            self._anim_pos = None

    def animar_acople_a_dock(self) -> None:
        if self._dockeando or not self.isVisible():
            return
        self._dockeando = True
        self._anim_kind = "acople"
        self._acople_publicado = False
        # El servidor debe dejar de derivar ya, no 320 ms después al terminar.
        if self._al_acoplar is not None:
            self._al_acoplar()
            self._acople_publicado = True
        reproducir_tono_suave("orbe_acoplar")
        if self._dock_ref is not None:
            self._dock_ref.resaltar_socket_magnetico(False)
            destino = self._dock_ref.posicion_socket_global() - QPoint(self.width() // 2, self.height() // 2)
        else:
            destino = self.pos()

        if self._anim_pos is not None:
            self._anim_pos.stop()

        anim = QPropertyAnimation(self, b"pos", self)
        anim.setDuration(320)
        anim.setStartValue(self.pos())
        anim.setEndValue(destino)
        anim.setEasingCurve(QEasingCurve.Type.InCubic)

        def _finalizar_acople() -> None:
            self._dockeando = False
            self._limpiar_anim("acople")
            self.hide()
            if self._dock_ref is not None:
                self._dock_ref.marcar_orbe_acoplado(True)
            if self._al_ocultar is not None and not self._acople_publicado:
                self._al_ocultar()

        anim.finished.connect(_finalizar_acople)
        anim.start()
        self._anim_pos = anim

    def mostrar_esfera(self) -> None:
        self._dockeando = False
        self.show()
        self.raise_()
        self.orbe._evaluar_timer()
        if self._dock_ref is not None:
            self._dock_ref.marcar_orbe_acoplado(False)

    def ocultar_esfera(self) -> None:
        self._dockeando = False
        self.hide()
        if self._dock_ref is not None:
            self._dock_ref.marcar_orbe_acoplado(True)

    def _ocultar_badge_si_no_hover(self) -> None:
        if not self._hover:
            self.lbl_badge.setVisible(False)

    def enterEvent(self, event) -> None:
        self._hover = True
        self.lbl_badge.setVisible(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self._timer_badge.start(600)
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._arrastrando = True
            self._movio_en_drag = False
            g = event.globalPosition().toPoint()
            self._drag_origin = g
            self._drag_offset = g - self.frameGeometry().topLeft()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._arrastrando and (event.buttons() & Qt.MouseButton.LeftButton):
            g = event.globalPosition().toPoint()
            if (g - self._drag_origin).manhattanLength() > 4:
                self._movio_en_drag = True
            if self._anim_pos is not None:
                self._anim_pos.stop()
                self._anim_pos = None
                self._anim_kind = ""
            self.move(g - self._drag_offset)
            if self._dock_ref is not None and self._dock_ref.isVisible():
                centro = self.geometry().center()
                dock_sock = self._dock_ref.posicion_socket_global()
                dist = (centro - dock_sock).manhattanLength()
                dock_box = self._dock_ref.frameGeometry()
                en_zona = dist < 140 or (
                    abs(centro.x() - dock_box.center().x()) < (dock_box.width() // 2 + 50)
                    and self.geometry().top() <= dock_box.bottom() + 40
                )
                self._dock_ref.resaltar_socket_magnetico(en_zona)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._arrastrando:
            self._arrastrando = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self._ultima_pos_valida = self.pos()

            if self._dock_ref is not None and self._dock_ref.isVisible():
                self._dock_ref.resaltar_socket_magnetico(False)
                centro = self.geometry().center()
                dock_sock = self._dock_ref.posicion_socket_global()
                dist = (centro - dock_sock).manhattanLength()
                dock_box = self._dock_ref.frameGeometry()
                cerca_dock = dist < 140 or (
                    abs(centro.x() - dock_box.center().x()) < (dock_box.width() // 2 + 50)
                    and self.geometry().top() <= dock_box.bottom() + 40
                )
                if cerca_dock:
                    self.animar_acople_a_dock()
                    event.accept()
                    return

            if self._movio_en_drag and self._al_cambiar_posicion is not None:
                avail = self._pantalla_disponible()
                margin = 24
                usable_w = max(1, avail.width() - self.width() - margin * 2)
                usable_h = max(1, avail.height() - self.height() - margin * 2)
                rx = max(0.0, min(1.0, (self.x() - avail.x() - margin) / usable_w))
                ry = max(0.0, min(1.0, (self.y() - avail.y() - margin) / usable_h))
                self._al_cambiar_posicion("", rx, ry)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._al_abrir_app is not None:
            self._al_abrir_app()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event) -> None:
        delta = 16 if event.angleDelta().y() > 0 else -16
        self.set_tamano_px(self._tamano_px + delta)
        if self._al_cambiar_tamano is not None:
            self._al_cambiar_tamano(self._tamano_px)
        event.accept()

    def contextMenuEvent(self, event) -> None:
        from core.estado_orbe import PALETA_ORBE, POSICIONES_ORBE

        menu = QMenu(self)
        menu.setStyleSheet(
            f"QMenu {{ background-color: {BG_ELEVATED}; color: {TEXT_PRIMARY}; "
            f"border: 1px solid {BORDER_HOVER}; border-radius: 10px; padding: 6px; font-size: 12px; }}"
            f"QMenu::item {{ padding: 6px 18px 6px 12px; border-radius: 6px; }}"
            f"QMenu::item:selected {{ background-color: {ACCENT}; color: #FFFFFF; }}"
            f"QMenu::separator {{ height: 1px; background: {BORDER_SUBTLE}; margin: 4px 8px; }}"
        )

        # Submenú de tamaño
        m_tam = menu.addMenu("Tamaño")
        cercano = min(self._TAMANOS_PRESET, key=lambda it: abs(it[1] - self._tamano_px))[1]
        for etiqueta_t, px_val in self._TAMANOS_PRESET:
            act = QAction(etiqueta_t, m_tam, checkable=True)
            act.setChecked(px_val == cercano)
            act.triggered.connect(lambda _=False, p=px_val: self._aplicar_tamano_menu(p))
            m_tam.addAction(act)

        # Submenú de movimiento rápido
        m_pos = menu.addMenu("Mover a")
        claves_pos = (
            "arriba_izquierda",
            "arriba_centro",
            "arriba_derecha",
            "centro",
            "abajo_izquierda",
            "abajo_centro",
            "abajo_derecha",
        )
        for pk in claves_pos:
            info_p = POSICIONES_ORBE[pk]
            act = QAction(info_p["etiqueta"].capitalize(), m_pos)
            act.triggered.connect(lambda _=False, k=pk: self._aplicar_pos_menu(k))
            m_pos.addAction(act)

        # Submenú de color
        m_col = menu.addMenu("Color / Emoción")
        act_auto = QAction("Automático (según emoción)", m_col)
        act_auto.triggered.connect(lambda: self._aplicar_color_menu("automatico"))
        m_col.addAction(act_auto)
        m_col.addSeparator()
        for emo_k, info_c in PALETA_ORBE.items():
            act_c = QAction(f"{info_c['etiqueta']} ({info_c['descripcion']})", m_col)
            act_c.setIcon(_color_dot_icon(info_c["color"]))
            act_c.triggered.connect(lambda _=False, k=emo_k: self._aplicar_color_menu(k))
            m_col.addAction(act_c)

        menu.addSeparator()
        if self._al_abrir_app is not None:
            act_open = QAction("Abrir ventana de Atenea", menu)
            act_open.setIcon(svg_icon("sparkles", CYAN, 14))
            act_open.triggered.connect(self._al_abrir_app)
            menu.addAction(act_open)

        act_hide = QAction("Volver al dock (ocultar esfera)", menu)
        act_hide.setIcon(svg_icon("eye_off", TEXT_SECONDARY, 14))
        act_hide.triggered.connect(self._ocultar_desde_menu)
        menu.addAction(act_hide)

        menu.exec(event.globalPos())

    def _aplicar_tamano_menu(self, px: int) -> None:
        self.set_tamano_px(px)
        if self._al_cambiar_tamano is not None:
            self._al_cambiar_tamano(self._tamano_px)

    def _aplicar_pos_menu(self, pos: str) -> None:
        self.mover_a_posicion(pos, animar=True)
        if self._al_cambiar_posicion is not None:
            self._al_cambiar_posicion(pos, 0.0, 0.0)

    def _aplicar_color_menu(self, emo: str) -> None:
        if emo == "automatico":
            self.set_emocion("serena", CYAN, "Serena", 0)
            if self._dock_ref is not None:
                self._dock_ref.set_emocion_orbe("serena", CYAN)
        else:
            from core.estado_orbe import PALETA_ORBE

            info = PALETA_ORBE.get(emo, {})
            col = info.get("color", CYAN)
            self.set_emocion(emo, col, info.get("etiqueta", emo.title()), 60)
            if self._dock_ref is not None:
                self._dock_ref.set_emocion_orbe(emo, col)
        if self._al_cambiar_color is not None:
            self._al_cambiar_color(emo)

    def _ocultar_desde_menu(self) -> None:
        self.animar_acople_a_dock()
