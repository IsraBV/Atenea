"""Componentes UI animados reutilizables: Toggle, Stack, Pills, Toasts y Modales."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QObject,
    QPoint,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QPainter, QRadialGradient
from PySide6.QtWidgets import (
    QAbstractButton,
    QDialog,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.ui.icons import svg_pixmap
from app.ui.theme import (
    ACCENT,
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
)


class PuenteHilos(QObject):
    """Despacha callbacks desde hilos secundarios al hilo principal de Qt."""

    invocar = Signal(object, tuple)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.invocar.connect(self._ejecutar, Qt.ConnectionType.QueuedConnection)

    def publicar(self, fn: Callable[..., None], *args: Any) -> None:
        self.invocar.emit(fn, args)

    def _ejecutar(self, fn: Callable[..., None], args: tuple[Any, ...]) -> None:
        try:
            fn(*args)
        except Exception:
            pass


class ToggleSwitch(QAbstractButton):
    """Interruptor pill con animación suave de perilla."""

    def __init__(self, checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(44, 24)
        self._pos = 1.0 if checked else 0.0
        self._anim = QPropertyAnimation(self, b"knob_pos", self)
        self._anim.setDuration(170)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.setChecked(checked)
        self.toggled.connect(self._al_cambiar)

    def sizeHint(self) -> QSize:
        return QSize(44, 24)

    def _get_knob_pos(self) -> float:
        return self._pos

    def _set_knob_pos(self, val: float) -> None:
        self._pos = val
        self.update()

    knob_pos = Property(float, _get_knob_pos, _set_knob_pos)

    def _al_cambiar(self, estado: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if estado else 0.0)
        self._anim.start()

    def setChecked(self, checked: bool) -> None:
        super().setChecked(checked)
        self._anim.stop()
        self._pos = 1.0 if checked else 0.0
        self.update()

    def paintEvent(self, _evento) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        bg_off = QColor("#23252A")
        bg_on = QColor(ACCENT)
        t = max(0.0, min(1.0, self._pos))
        bg = QColor(
            int(bg_off.red() + (bg_on.red() - bg_off.red()) * t),
            int(bg_off.green() + (bg_on.green() - bg_off.green()) * t),
            int(bg_off.blue() + (bg_on.blue() - bg_off.blue()) * t),
        )
        p.setBrush(bg)
        borde = QColor(ACCENT) if self.hasFocus() else QColor(BORDER_HOVER if t > 0.5 else BORDER_SUBTLE)
        p.setPen(borde)
        p.drawRoundedRect(r, 11, 11)

        margen = 3.0
        diam = self.height() - 2 * margen
        x = margen + t * (self.width() - 2 * margen - diam)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF" if t > 0.4 else "#9EA4B0"))
        p.drawEllipse(QRectF(x, margen, diam, diam))
        p.end()


class AnimatedStackedWidget(QStackedWidget):
    """QStackedWidget con transición fade limpia (desactivable en Modo Juego)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.animaciones_activas = True
        self._anim: QPropertyAnimation | None = None
        self._widget_animado: QWidget | None = None

    def setCurrentWidgetAnimated(self, widget: QWidget) -> None:
        if widget is self.currentWidget():
            return
        if not self.animaciones_activas or not self.isVisible():
            self.setCurrentWidget(widget)
            return
        self._limpiar_efecto()
        self.setCurrentWidget(widget)
        efecto = QGraphicsOpacityEffect(widget)
        efecto.setOpacity(0.15)
        widget.setGraphicsEffect(efecto)
        self._widget_animado = widget
        anim = QPropertyAnimation(efecto, b"opacity", self)
        anim.setDuration(150)
        anim.setStartValue(0.15)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.finished.connect(self._limpiar_efecto)
        self._anim = anim
        anim.start()

    def _limpiar_efecto(self) -> None:
        if self._widget_animado is not None:
            try:
                self._widget_animado.setGraphicsEffect(None)
            except Exception:
                pass
            self._widget_animado = None
        self._anim = None


class PillBadge(QFrame):
    """Chip compacto con punto indicador de color y etiqueta."""

    def __init__(
        self, texto: str = "", color: str = ACCENT, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setObjectName("PillBadge")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 10, 4)
        lay.setSpacing(6)
        self._dot = QLabel("●")
        self._dot.setStyleSheet(f"color: {color}; font-size: 9px; background: transparent;")
        self._lbl = QLabel(texto)
        self._lbl.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 12px; font-weight: 500; background: transparent;")
        lay.addWidget(self._dot)
        lay.addWidget(self._lbl)

    def set_estado(self, texto: str, color: str = ACCENT) -> None:
        self._dot.setStyleSheet(f"color: {color}; font-size: 9px; background: transparent;")
        self._lbl.setText(texto)

    def text(self) -> str:
        return self._lbl.text()


class _ToastBanner(QFrame):
    def __init__(self, texto: str, nivel: str, parent: QWidget) -> None:
        super().__init__(parent)
        borde = {"ok": SUCCESS, "error": DANGER, "warn": WARNING}.get(nivel, ACCENT)
        icono = {"ok": "check", "error": "close", "warn": "bell"}.get(nivel, "sparkles")
        self.setStyleSheet(
            f"QFrame {{ background-color: {BG_ELEVATED}; border: 1px solid {borde}; border-radius: 12px; }}"
        )
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 14, 8)
        lay.setSpacing(8)
        ico = QLabel()
        ico.setPixmap(svg_pixmap(icono, borde, 16))
        ico.setStyleSheet("background: transparent; border: none;")
        lbl = QLabel(texto)
        lbl.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 12.5px; background: transparent; border: none;")
        lbl.setWordWrap(True)
        lbl.setMaximumWidth(420)
        lay.addWidget(ico)
        lay.addWidget(lbl)
        self.adjustSize()


class ToastManager(QObject):
    """Muestra avisos flotantes suaves en la parte inferior de la ventana padre."""

    def __init__(self, host: QWidget) -> None:
        super().__init__(host)
        self._host = host
        self._actual: _ToastBanner | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._cerrar)

    def mostrar(self, texto: str, nivel: str = "info", ms: int = 3400) -> None:
        self._cerrar()
        if not texto:
            return
        banner = _ToastBanner(texto, nivel, self._host)
        x = max(12, (self._host.width() - banner.width()) // 2)
        y = max(12, self._host.height() - banner.height() - 24)
        banner.move(x, y + 12)
        banner.show()
        banner.raise_()
        self._actual = banner

        anim = QPropertyAnimation(banner, b"pos", banner)
        anim.setDuration(180)
        anim.setStartValue(QPoint(x, y + 14))
        anim.setEndValue(QPoint(x, y))
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.start()
        self._timer.start(ms)

    def _cerrar(self) -> None:
        if self._actual is not None:
            try:
                self._actual.hide()
                self._actual.deleteLater()
            except Exception:
                pass
            self._actual = None


class ConfirmModal(QDialog):
    """Diálogo modal estilizado para confirmaciones N1-N3 y acciones destructivas."""

    def __init__(
        self,
        parent: QWidget | None,
        titulo: str,
        mensaje: str,
        aceptar: str = "Confirmar",
        *,
        peligro: bool = False,
        icono: str = "shield",
    ) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)

        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(12, 12, 12, 12)
        tarjeta = QFrame()
        borde = DANGER if peligro else ACCENT
        tarjeta.setStyleSheet(
            f"QFrame {{ background-color: {BG_SURFACE}; border: 1px solid {borde}; border-radius: 16px; }}"
        )
        raiz.addWidget(tarjeta)

        lay = QVBoxLayout(tarjeta)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(10)
        ico_lbl = QLabel()
        ico_lbl.setPixmap(svg_pixmap(icono, borde, 22))
        ico_lbl.setStyleSheet("background: transparent; border: none;")
        tit_lbl = QLabel(titulo)
        tit_lbl.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 15px; font-weight: 700; background: transparent; border: none;")
        tit_lbl.setWordWrap(True)
        top.addWidget(ico_lbl)
        top.addWidget(tit_lbl, 1)
        lay.addLayout(top)

        msg_lbl = QLabel(mensaje)
        msg_lbl.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 13px; background: transparent; border: none;")
        msg_lbl.setWordWrap(True)
        msg_lbl.setMinimumWidth(340)
        msg_lbl.setMaximumWidth(440)
        lay.addWidget(msg_lbl)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        btns.addStretch(1)
        btn_cancelar = QPushButton("Cancelar")
        btn_cancelar.clicked.connect(self.reject)
        btn_ok = QPushButton(aceptar)
        btn_ok.setProperty("variant", "danger" if peligro else "primary")
        btn_ok.clicked.connect(self.accept)
        btn_ok.setDefault(True)
        btns.addWidget(btn_cancelar)
        btns.addWidget(btn_ok)
        lay.addLayout(btns)

    @classmethod
    def preguntar(
        cls,
        parent: QWidget | None,
        titulo: str,
        mensaje: str,
        aceptar: str = "Confirmar",
        *,
        peligro: bool = False,
        icono: str = "shield",
    ) -> bool:
        dlg = cls(parent, titulo, mensaje, aceptar, peligro=peligro, icono=icono)
        return dlg.exec() == QDialog.DialogCode.Accepted


class SpotlightCard(QFrame):
    """Tarjeta inspirada en React Bits SpotlightCard con halo sutil que sigue al cursor."""

    def __init__(
        self,
        spotlight_color: str = ACCENT,
        radius: int = 12,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.setMouseTracking(True)
        self._spot_color = QColor(spotlight_color)
        self._radius = radius
        self._hover = False
        self._mouse_pos = QPoint(0, 0)

    def enterEvent(self, event) -> None:
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mouseMoveEvent(self, event) -> None:
        self._mouse_pos = event.position().toPoint()
        if self._hover:
            self.update()
        super().mouseMoveEvent(event)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self._hover:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        grad = QRadialGradient(self._mouse_pos.x(), self._mouse_pos.y(), 180)
        c0 = QColor(self._spot_color)
        c0.setAlpha(26)
        c1 = QColor(self._spot_color)
        c1.setAlpha(0)
        grad.setColorAt(0.0, c0)
        grad.setColorAt(1.0, c1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad)
        p.drawRoundedRect(QRectF(1, 1, self.width() - 2, self.height() - 2), self._radius, self._radius)
        p.end()


def etiqueta_seccion(titulo: str, subtitulo: str = "") -> QWidget:
    """Encabezado limpio reutilizable para tarjetas y secciones."""
    w = QWidget()
    w.setStyleSheet("background: transparent;")
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 6)
    lay.setSpacing(3)
    t = QLabel(titulo)
    t.setStyleSheet(
        f"color: {TEXT_PRIMARY}; font-size: 15px; font-weight: 600; letter-spacing: -0.2px; background: transparent;"
    )
    lay.addWidget(t)
    if subtitulo:
        s = QLabel(subtitulo)
        s.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12.5px; background: transparent;")
        s.setWordWrap(True)
        lay.addWidget(s)
    return w


def generar_wav_suave(
    frecuencias_tiempos: list[tuple[float, float]],
    volumen: float = 0.20,
    rate: int = 22050,
) -> bytes:
    """Genera audio WAV PCM 16-bit con envolvente Hann para tonos armónicos sin clics."""
    import math
    import struct

    muestras: list[int] = []
    for freq, dur in frecuencias_tiempos:
        n = max(1, int(rate * dur))
        for i in range(n):
            env = 0.5 * (1.0 - math.cos(2.0 * math.pi * i / n))
            t = float(i) / rate
            val = math.sin(2.0 * math.pi * freq * t) * env * volumen
            val_int = max(-32767, min(32767, int(val * 32767.0)))
            muestras.append(val_int)
    num = len(muestras)
    data_size = num * 2
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + data_size,
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        rate,
        rate * 2,
        2,
        16,
        b"data",
        data_size,
    )
    return header + struct.pack(f"<{num}h", *muestras)


_CACHE_TONOS: dict[str, bytes] = {}


def reproducir_tono_suave(tipo: str) -> None:
    """Reproduce en segundo plano tonos suaves y armónicos sin armónicos estridentes."""
    import sys
    import threading

    if sys.platform != "win32":
        return

    if tipo not in _CACHE_TONOS:
        if tipo == "hablar_inicio":
            _CACHE_TONOS[tipo] = generar_wav_suave([(523.25, 0.07), (783.99, 0.09)], volumen=0.18)
        elif tipo == "hablar_fin":
            _CACHE_TONOS[tipo] = generar_wav_suave([(659.25, 0.06), (440.00, 0.08)], volumen=0.15)
        elif tipo == "orbe_desacoplar":
            _CACHE_TONOS[tipo] = generar_wav_suave([(392.00, 0.04), (587.33, 0.06), (880.00, 0.08)], volumen=0.20)
        elif tipo == "orbe_acoplar":
            _CACHE_TONOS[tipo] = generar_wav_suave([(880.00, 0.04), (659.25, 0.05), (523.25, 0.07)], volumen=0.20)
        else:
            return

    wav_data = _CACHE_TONOS[tipo]

    def _play() -> None:
        try:
            import winsound

            winsound.PlaySound(wav_data, winsound.SND_MEMORY)
        except Exception:
            pass

    threading.Thread(target=_play, daemon=True, name=f"atenea-audio-{tipo}").start()
