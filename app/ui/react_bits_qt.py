"""Componentes animados nativos en PySide6 inspirados en React Bits + Impeccable + Linear/Raycast.

Implementa versiones de alto rendimiento (QPainter + QPropertyAnimation) de:
- AuroraHeroCanvas: fondo Aurora suave + DotGrid arquitectónico con deriva orgánica.
- ShinyTextLabel: tipografía display con barrido metálico luminoso (ShinyText).
- MagicBentoCard: tarjeta interactiva con SpotlightCard + BorderGlow + ClickSpark al pulsar.
- AnimatedPromptBar: barra de entrada estilo PromptBar con borde luminoso giratorio y ThoughtLine.
- GlidingNavIndicator: indicador lateral deslizante con física OutCubic para la barra de navegación.
- VoicePillBadge: chip de estado vivo con anillo pulsante (VoicePill / StatusMark).

Todos los timers se pausan automáticamente cuando el widget no es visible o en entorno offscreen.
"""
from __future__ import annotations

import math
import os
import time
from typing import Any

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QConicalGradient,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from app.ui.icons import svg_pixmap
from app.ui.theme import (
    ACCENT,
    ACCENT_BRIGHT,
    BG_INPUT,
    BG_SURFACE,
    BORDER_HOVER,
    BORDER_SUBTLE,
    CYAN,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
)

_ES_OFFSCREEN = os.environ.get("QT_QPA_PLATFORM") == "offscreen"


class AuroraHeroCanvas(QFrame):
    """Lienzo interactivo con Aurora suave + DotGrid técnico (React Bits Aurora & DotGrid)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self._fase = 0.0
        self._animaciones_activas = not _ES_OFFSCREEN
        self._timer = QTimer(self)
        self._timer.setInterval(36)  # ~28 FPS suave, <1% CPU
        self._timer.timeout.connect(self._tick)

    def set_animaciones_activas(self, activo: bool) -> None:
        self._animaciones_activas = bool(activo) and not _ES_OFFSCREEN
        if not self._animaciones_activas:
            self._timer.stop()
        elif self.isVisible():
            self._timer.start()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._animaciones_activas:
            self._timer.start()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _tick(self) -> None:
        self._fase = (self._fase + 0.024) % (2.0 * math.pi)
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        if w <= 2 or h <= 2:
            p.end()
            return

        # Marco redondeado limpio
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), 16.0, 16.0)
        p.setClipPath(clip)

        # Base oscura
        p.fillRect(self.rect(), QColor("#0C0D10"))

        # DotGrid técnico muy sutil
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 13))
        paso = 22
        for gx in range(12, int(w), paso):
            for gy in range(12, int(h), paso):
                p.drawEllipse(QPointF(gx, gy), 1.0, 1.0)

        # 3 lóbulos Aurora con deriva sinusoidal
        t = self._fase
        lobulos = [
            (w * (0.28 + 0.14 * math.sin(t)), h * (0.22 + 0.12 * math.cos(t * 0.8)), max(w, h) * 0.48, QColor(110, 123, 242, 34)),
            (w * (0.72 + 0.12 * math.cos(t * 0.9)), h * (0.26 + 0.14 * math.sin(t * 1.1)), max(w, h) * 0.44, QColor(56, 189, 248, 24)),
            (w * (0.50 + 0.16 * math.sin(t * 0.7 + 1.8)), h * (0.78 + 0.10 * math.cos(t)), max(w, h) * 0.42, QColor(139, 92, 246, 22)),
        ]
        for cx, cy, radio, color in lobulos:
            grad = QRadialGradient(cx, cy, max(40.0, radio))
            grad.setColorAt(0.0, color)
            c_fin = QColor(color)
            c_fin.setAlpha(0)
            grad.setColorAt(1.0, c_fin)
            p.setBrush(grad)
            p.drawEllipse(QPointF(cx, cy), radio, radio)

        # Borde hairline sutil
        p.setClipping(False)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(BORDER_SUBTLE), 1.0))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), 16.0, 16.0)
        p.end()


class ShinyTextLabel(QWidget):
    """Título display con barrido metálico luminoso animado (React Bits ShinyText)."""

    def __init__(
        self,
        texto: str,
        font_size: int = 24,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._texto = texto
        self._font_size = font_size
        self._pos = -0.35
        self._animaciones_activas = not _ES_OFFSCREEN
        self.setMinimumHeight(int(font_size * 1.65))
        self._timer = QTimer(self)
        self._timer.setInterval(32)
        self._timer.timeout.connect(self._tick)

    def setText(self, texto: str) -> None:
        self._texto = texto
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._animaciones_activas:
            self._timer.start()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _tick(self) -> None:
        self._pos += 0.016
        if self._pos > 1.55:
            self._pos = -0.45
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        fuente = QFont("Segoe UI Variable Display", self._font_size, QFont.Weight.DemiBold)
        fuente.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -0.5)
        p.setFont(fuente)

        w = max(1.0, float(self.width()))
        grad = QLinearGradient(0.0, 0.0, w, 0.0)
        base = QColor("#CFD4DF")
        brillo = QColor("#FFFFFF")
        acento = QColor("#A5B0FF")
        c0 = max(0.0, min(1.0, self._pos - 0.16))
        c1 = max(0.0, min(1.0, self._pos))
        c2 = max(0.0, min(1.0, self._pos + 0.16))
        grad.setColorAt(0.0, base)
        if c0 > 0.01:
            grad.setColorAt(c0, base)
        grad.setColorAt(c1, brillo)
        if c2 < 0.99:
            grad.setColorAt(min(0.99, (c1 + c2) * 0.5), acento)
            grad.setColorAt(c2, base)
        grad.setColorAt(1.0, base)

        p.setPen(QPen(grad, 1.0))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._texto)
        p.end()


class MagicBentoCard(QFrame):
    """Tarjeta interactiva MagicBento: SpotlightCard + BorderGlow + ClickSpark al hacer clic."""

    clicked = Signal(str)

    def __init__(
        self,
        titulo: str,
        descripcion: str,
        icono: str,
        prompt: str,
        acento: str = ACCENT,
        tag: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._prompt = prompt
        self._acento = QColor(acento)
        self._hover = False
        self._mouse_pos = QPointF(0.0, 0.0)
        self._sparks: list[tuple[QPointF, float]] = []  # (origin, progress 0..1)
        self._spark_timer = QTimer(self)
        self._spark_timer.setInterval(20)
        self._spark_timer.timeout.connect(self._tick_sparks)

        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(92)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(15, 13, 15, 13)
        lay.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(8)
        ico_lbl = QLabel()
        ico_lbl.setPixmap(svg_pixmap(icono, acento, 17))
        ico_lbl.setStyleSheet("background: transparent; border: none;")
        ico_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        tit_lbl = QLabel(titulo)
        tit_lbl.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 13px; font-weight: 600; letter-spacing: -0.15px; background: transparent; border: none;"
        )
        tit_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        top.addWidget(ico_lbl)
        top.addWidget(tit_lbl, 1)

        if tag:
            tag_lbl = QLabel(tag)
            tag_lbl.setStyleSheet(
                f"color: {TEXT_MUTED}; font-size: 10.5px; font-weight: 500; "
                "background: rgba(255,255,255,0.04); border: 1px solid rgba(255,255,255,0.08); "
                "border-radius: 6px; padding: 1px 6px;"
            )
            tag_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            top.addWidget(tag_lbl)
        lay.addLayout(top)

        desc_lbl = QLabel(descripcion)
        desc_lbl.setWordWrap(True)
        desc_lbl.setStyleSheet(
            f"color: {TEXT_SECONDARY}; font-size: 12px; line-height: 1.35; background: transparent; border: none;"
        )
        desc_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        lay.addWidget(desc_lbl)
        lay.addStretch(1)

    def enterEvent(self, event) -> None:
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mouseMoveEvent(self, event) -> None:
        self._mouse_pos = event.position()
        if self._hover:
            self.update()
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if not _ES_OFFSCREEN:
                self._sparks.append((event.position(), 0.0))
                if not self._spark_timer.isActive():
                    self._spark_timer.start()
            self.clicked.emit(self._prompt)
        super().mousePressEvent(event)

    def _tick_sparks(self) -> None:
        vivos: list[tuple[QPointF, float]] = []
        for origen, prog in self._sparks:
            nxt = prog + 0.085
            if nxt < 1.0:
                vivos.append((origen, nxt))
        self._sparks = vivos
        if not self._sparks:
            self._spark_timer.stop()
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(0.75, 0.75, self.width() - 1.5, self.height() - 1.5)

        # Superficie base
        bg = QColor("#15171D" if self._hover else "#111216")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(r, 12.0, 12.0)

        # Spotlight radial interior siguiendo al cursor
        if self._hover:
            clip = QPainterPath()
            clip.addRoundedRect(r, 12.0, 12.0)
            p.save()
            p.setClipPath(clip)
            spot = QRadialGradient(self._mouse_pos, 175.0)
            c0 = QColor(self._acento)
            c0.setAlpha(38)
            c1 = QColor(self._acento)
            c1.setAlpha(0)
            spot.setColorAt(0.0, c0)
            spot.setColorAt(1.0, c1)
            p.setBrush(spot)
            p.drawRect(r)
            p.restore()

        # BorderGlow: borde hairline base + borde iluminado radialmente cerca del cursor
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(BORDER_HOVER if self._hover else BORDER_SUBTLE), 1.0))
        p.drawRoundedRect(r, 12.0, 12.0)

        if self._hover:
            bgrad = QRadialGradient(self._mouse_pos, 130.0)
            b0 = QColor(self._acento)
            b0.setAlpha(210)
            b1 = QColor(self._acento)
            b1.setAlpha(0)
            bgrad.setColorAt(0.0, b0)
            bgrad.setColorAt(1.0, b1)
            p.setPen(QPen(bgrad, 1.4))
            p.drawRoundedRect(r, 12.0, 12.0)

        # ClickSpark: 8 destellos radiales suaves al hacer clic
        for origen, prog in self._sparks:
            ease = 1.0 - (1.0 - prog) ** 3
            alpha = int(220 * (1.0 - prog))
            pen_spark = QPen(QColor(self._acento.red(), self._acento.green(), self._acento.blue(), alpha), 1.6)
            pen_spark.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen_spark)
            r_in = 6.0 + 18.0 * ease
            r_out = r_in + 10.0 * (1.0 - prog * 0.5)
            for k in range(8):
                ang = k * (math.pi / 4.0)
                p1 = QPointF(origen.x() + math.cos(ang) * r_in, origen.y() + math.sin(ang) * r_in)
                p2 = QPointF(origen.x() + math.cos(ang) * r_out, origen.y() + math.sin(ang) * r_out)
                p.drawLine(p1, p2)

        p.end()


class AnimatedPromptBar(QFrame):
    """Composer estilo React Bits PromptBar: borde luminoso giratorio al enfocar + ThoughtLine al pensar."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ComposerBox")
        self._enfocado = False
        self._pensando = False
        self._angulo = 0.0
        self._shimmer = -0.25
        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._tick)

    def set_enfocado(self, activo: bool) -> None:
        self._enfocado = bool(activo)
        self._actualizar_timer()
        self.update()

    def set_pensando(self, activo: bool) -> None:
        self._pensando = bool(activo)
        self._actualizar_timer()
        self.update()

    def _actualizar_timer(self) -> None:
        if _ES_OFFSCREEN:
            return
        if self._enfocado or self._pensando:
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

    def _tick(self) -> None:
        if self._enfocado:
            self._angulo = (self._angulo + 2.4) % 360.0
        if self._pensando:
            self._shimmer += 0.028
            if self._shimmer > 1.35:
                self._shimmer = -0.35
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)

        # Fondo limpio
        bg = QColor("#15171E" if (self._enfocado or self._pensando) else BG_INPUT)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(r, 14.0, 14.0)

        # Borde hairline o BorderGlow cónico giratorio
        p.setBrush(Qt.BrushStyle.NoBrush)
        if self._enfocado or self._pensando:
            conic = QConicalGradient(r.center(), self._angulo)
            conic.setColorAt(0.0, QColor(110, 123, 242, 220))
            conic.setColorAt(0.22, QColor(56, 189, 248, 190))
            conic.setColorAt(0.45, QColor(42, 46, 58, 160))
            conic.setColorAt(0.75, QColor(139, 92, 246, 170))
            conic.setColorAt(1.0, QColor(110, 123, 242, 220))
            p.setPen(QPen(conic, 1.5))
            p.drawRoundedRect(r, 14.0, 14.0)
        else:
            p.setPen(QPen(QColor(BORDER_HOVER), 1.0))
            p.drawRoundedRect(r, 14.0, 14.0)

        # ThoughtLine: barra luminosa superior mientras Atenea piensa/genera
        if self._pensando:
            clip = QPainterPath()
            clip.addRoundedRect(r, 14.0, 14.0)
            p.save()
            p.setClipPath(clip)
            w = float(self.width())
            lg = QLinearGradient(0.0, 0.0, w, 0.0)
            c0 = max(0.0, min(1.0, self._shimmer - 0.18))
            c1 = max(0.0, min(1.0, self._shimmer))
            c2 = max(0.0, min(1.0, self._shimmer + 0.18))
            lg.setColorAt(0.0, QColor(110, 123, 242, 0))
            if c0 > 0.01:
                lg.setColorAt(c0, QColor(110, 123, 242, 0))
            lg.setColorAt(c1, QColor(165, 176, 255, 240))
            if c2 < 0.99:
                lg.setColorAt(c2, QColor(56, 189, 248, 0))
            lg.setColorAt(1.0, QColor(56, 189, 248, 0))
            p.fillRect(QRectF(1.0, 1.0, w - 2.0, 2.5), lg)
            p.restore()

        p.end()


class GlidingNavIndicator(QWidget):
    """Indicador vertical luminoso que se desliza con física suave entre secciones del sidebar."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFixedSize(4, 22)
        self._color = QColor(ACCENT)
        self._anim = QPropertyAnimation(self, b"pos", self)
        self._anim.setDuration(220)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.hide()

    def mover_a(self, target_widget: QWidget, animado: bool = True) -> None:
        if target_widget is None or not target_widget.isVisible():
            return
        pos_rel = target_widget.mapTo(self.parentWidget(), QPoint(0, 0))
        dest_x = max(2, pos_rel.x() + 2)
        dest_y = pos_rel.y() + max(0, (target_widget.height() - self.height()) // 2)
        destino = QPoint(dest_x, dest_y)
        if not self.isVisible() or not animado or _ES_OFFSCREEN:
            self.move(destino)
            self.show()
            self.raise_()
            return
        self._anim.stop()
        self._anim.setStartValue(self.pos())
        self._anim.setEndValue(destino)
        self.show()
        self.raise_()
        self._anim.start()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self._color)
        p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0), 2.0, 2.0)
        p.end()


class VoicePillBadge(QFrame):
    """Chip de estado estilo React Bits VoicePill con pulso vivo alrededor del indicador."""

    def __init__(self, texto: str = "Serena", color: str = CYAN, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("PillBadge")
        self._color = QColor(color)
        self._pulso = 0.0
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 11, 4)
        lay.setSpacing(7)

        self._dot_w = QWidget()
        self._dot_w.setFixedSize(12, 12)
        self._dot_w.setStyleSheet("background: transparent; border: none;")
        self._dot_w.paintEvent = self._paint_dot  # type: ignore[method-assign]

        self._lbl = QLabel(texto)
        self._lbl.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 12px; font-weight: 500; background: transparent; border: none;"
        )
        lay.addWidget(self._dot_w)
        lay.addWidget(self._lbl)

        self._timer = QTimer(self)
        self._timer.setInterval(45)
        self._timer.timeout.connect(self._tick)
        if not _ES_OFFSCREEN:
            self._timer.start()

    def set_estado(self, texto: str, color: str = ACCENT) -> None:
        self._color = QColor(color)
        self._lbl.setText(texto)
        self._dot_w.update()

    def text(self) -> str:
        return self._lbl.text()

    def _tick(self) -> None:
        self._pulso = (self._pulso + 0.06) % (2.0 * math.pi)
        self._dot_w.update()

    def _paint_dot(self, _event: Any) -> None:
        p = QPainter(self._dot_w)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        cx, cy = 6.0, 6.0
        s = 0.5 + 0.5 * math.sin(self._pulso)
        halo = QColor(self._color)
        halo.setAlpha(int(35 + 55 * s))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QPointF(cx, cy), 3.4 + 2.2 * s, 3.4 + 2.2 * s)
        p.setBrush(self._color)
        p.drawEllipse(QPointF(cx, cy), 3.0, 3.0)
        p.end()
