"""Motor de animaciones del Orbe Atenea, Splash de arranque y Modo Esfera (60 FPS)."""
from __future__ import annotations

import math
import random
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import (
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QConicalGradient,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QProgressBar,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from app.ui.icons import svg_icon
from app.ui.theme import (
    ACCENT,
    BG_BASE,
    BG_ELEVATED,
    BG_SURFACE,
    BORDER_HOVER,
    BORDER_SUBTLE,
    CYAN,
    SUCCESS,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    WARNING,
    resolver_paleta_emocion,
)


def _lerp_color(c1: QColor, c2: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    return QColor(
        int(c1.red() + (c2.red() - c1.red()) * t),
        int(c1.green() + (c2.green() - c1.green()) * t),
        int(c1.blue() + (c2.blue() - c1.blue()) * t),
        int(c1.alpha() + (c2.alpha() - c1.alpha()) * t),
    )


class AteneaOrbWidget(QWidget):
    """Orbe vectorial animado a 60 FPS con 11 emociones y auto-pausa inteligente."""

    clicked = Signal()
    color_cambiado = Signal(str)

    def __init__(
        self,
        size: int = 38,
        *,
        interactivo: bool = False,
        mostrar_particulas: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._base_size = size
        self._interactivo = interactivo
        self._mostrar_particulas = mostrar_particulas and size >= 72
        self.setMinimumSize(size, size)
        if size <= 64:
            self.setFixedSize(size, size)
        if interactivo:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._emocion = "serena"
        self._pattern = "orbital"
        paleta = resolver_paleta_emocion("serena")
        self._c_prim = QColor(paleta["primary"])
        self._c_sec = QColor(paleta["secondary"])
        self._c_glow = QColor(paleta["glow"])
        self._target_prim = QColor(self._c_prim)
        self._target_sec = QColor(self._c_sec)
        self._target_glow = QColor(self._c_glow)

        self._fase = 0.0
        self._audio_level = 0.0
        self._audio_suave = 0.0
        self._hablando = False
        self._escuchando = False
        self._nivel_habla = 0.0
        self._nivel_escucha = 0.0
        self._animaciones_activas = True
        self._modo_juego = False

        rng = random.Random(42)
        self._particulas: list[dict[str, float]] = [
            {
                "ang": rng.uniform(0, math.tau),
                "dist": rng.uniform(0.55, 1.15),
                "vel": rng.uniform(0.35, 1.15) * (1 if i % 2 == 0 else -1),
                "radio": rng.uniform(1.4, 3.2),
                "fase": rng.uniform(0, math.tau),
            }
            for i in range(18)
        ]

        self._timer = QTimer(self)
        self._timer.setInterval(16 if size >= 72 else 33)
        self._timer.timeout.connect(self._tick)

    def set_emocion(self, emocion: str, color_hex: str = "") -> None:
        paleta = resolver_paleta_emocion(emocion, color_hex)
        self._emocion = str(emocion or "serena").strip().lower()
        self._pattern = paleta["pattern"]
        self._target_prim = QColor(paleta["primary"])
        self._target_sec = QColor(paleta["secondary"])
        self._target_glow = QColor(paleta["glow"])
        if not self._timer.isActive() or not self.isVisible():
            self._c_prim = QColor(self._target_prim)
            self._c_sec = QColor(self._target_sec)
            self._c_glow = QColor(self._target_glow)
        self.update()

    def set_audio_level(self, level: float) -> None:
        self._audio_level = max(0.0, min(1.0, float(level)))

    def set_hablando(self, activo: bool) -> None:
        """Activa el efecto sónico de habla preservando el color/emoción elegido."""
        nuevo = bool(activo)
        if nuevo != self._hablando:
            self._hablando = nuevo
            self._evaluar_timer()
            self.update()

    def set_escuchando(self, activo: bool) -> None:
        """Activa el pulso de escucha sin borrar el color emocional vigente."""
        nuevo = bool(activo)
        if nuevo != self._escuchando:
            self._escuchando = nuevo
            self._evaluar_timer()
            self.update()

    def set_tamano(self, size: int) -> None:
        """Redimensiona el orbe en vivo adaptando partículas y cadencia de FPS."""
        size = max(24, min(320, int(size)))
        self._base_size = size
        self._mostrar_particulas = size >= 72
        self.setMinimumSize(size, size)
        self.setFixedSize(size, size)
        self._timer.setInterval(16 if size >= 72 else 33)
        self.update()

    def set_modo_juego(self, activo: bool) -> None:
        self._modo_juego = bool(activo)
        self._evaluar_timer()

    def set_animaciones_activas(self, activo: bool) -> None:
        self._animaciones_activas = bool(activo)
        self._evaluar_timer()

    def _evaluar_timer(self) -> None:
        debe_correr = (
            self._animaciones_activas
            and self.isVisible()
        )
        if debe_correr:
            if self._modo_juego:
                intervalo = 66  # ~15 FPS en modo juego para no competir por CPU/DWM
            else:
                intervalo = 24 if self._base_size >= 72 else 33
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

    def mouseReleaseEvent(self, event) -> None:
        if self._interactivo and event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:
        if not self._interactivo:
            super().contextMenuEvent(event)
            return
        from core.estado_orbe import PALETA_ORBE

        menu = QMenu(self)
        menu.setStyleSheet(
            f"QMenu {{ background-color: {BG_ELEVATED}; color: {TEXT_PRIMARY}; "
            f"border: 1px solid {BORDER_HOVER}; border-radius: 10px; padding: 6px; font-size: 12px; }}"
            f"QMenu::item {{ padding: 6px 18px 6px 12px; border-radius: 6px; }}"
            f"QMenu::item:selected {{ background-color: {ACCENT}; color: #FFFFFF; }}"
            f"QMenu::separator {{ height: 1px; background: {BORDER_SUBTLE}; margin: 4px 8px; }}"
        )
        act_auto = QAction("Automático (según emoción)", menu)
        act_auto.triggered.connect(lambda: self._seleccionar_color_menu("automatico"))
        menu.addAction(act_auto)
        menu.addSeparator()
        for emo_k, info_c in PALETA_ORBE.items():
            act_c = QAction(f"{info_c['etiqueta']} ({info_c['descripcion']})", menu)
            px = QPixmap(14, 14)
            px.fill(Qt.GlobalColor.transparent)
            p = QPainter(px)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(QPen(QColor(255, 255, 255, 110), 1.0))
            p.setBrush(QColor(info_c["color"]))
            p.drawEllipse(QRectF(2.0, 2.0, 10.0, 10.0))
            p.end()
            act_c.setIcon(QIcon(px))
            act_c.triggered.connect(lambda _=False, k=emo_k: self._seleccionar_color_menu(k))
            menu.addAction(act_c)
        menu.exec(event.globalPos())

    def _seleccionar_color_menu(self, emo: str) -> None:
        if emo == "automatico":
            self.set_emocion("serena", CYAN)
        else:
            from core.estado_orbe import PALETA_ORBE

            info = PALETA_ORBE.get(emo, {})
            self.set_emocion(emo, info.get("color", ""))
        self.color_cambiado.emit(emo)

    def _tick(self) -> None:
        dt = self._timer.interval() / 1000.0
        vel_mul = {
            "nerviosa": 2.1,
            "enojada": 1.8,
            "sorpresa": 1.6,
            "escuchando": 1.9,
            "generando": 1.5,
            "triste": 0.55,
        }.get(self._emocion, 1.0)
        if self._hablando:
            vel_mul *= 1.4
        elif self._escuchando:
            vel_mul *= 1.3
        self._fase += dt * 1.45 * vel_mul
        self._audio_suave += (self._audio_level - self._audio_suave) * 0.28
        target_habla = 1.0 if self._hablando else 0.0
        self._nivel_habla += (target_habla - self._nivel_habla) * (0.22 if self._hablando else 0.15)
        target_escucha = 1.0 if self._escuchando else 0.0
        self._nivel_escucha += (target_escucha - self._nivel_escucha) * (0.24 if self._escuchando else 0.16)
        self._c_prim = _lerp_color(self._c_prim, self._target_prim, 0.14)
        self._c_sec = _lerp_color(self._c_sec, self._target_sec, 0.14)
        self._c_glow = _lerp_color(self._c_glow, self._target_glow, 0.14)
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        cx, cy = w / 2.0, h / 2.0
        radio = min(w, h) * 0.305
        energia_habla = self._nivel_habla * (
            0.55 + 0.45 * abs(math.sin(self._fase * 6.4) * 0.6 + math.cos(self._fase * 10.3) * 0.4)
        )
        respiracion = (
            1.0
            + 0.042 * math.sin(self._fase * 1.8)
            + 0.14 * self._audio_suave
            + 0.11 * energia_habla
        )
        r_core = radio * respiracion

        # Halo ambiental externo
        r_halo = min(min(w, h) * 0.49, radio * (1.42 + 0.14 * energia_habla))
        halo = QRadialGradient(QPointF(cx, cy), r_halo)
        g1 = QColor(self._c_glow)
        g1.setAlpha(int(min(245, 95 + 75 * self._audio_suave + 85 * energia_habla)))
        g2 = QColor(self._c_sec)
        g2.setAlpha(int(35 + 45 * energia_habla))
        g3 = QColor(self._c_prim)
        g3.setAlpha(0)
        halo.setColorAt(0.0, g1)
        halo.setColorAt(0.55, g2)
        halo.setColorAt(1.0, g3)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QPointF(cx, cy), r_halo, r_halo)

        # Efecto sónico mientras Atenea habla (mantiene el color emocional elegido)
        if self._nivel_habla > 0.02:
            for k in range(3):
                prog = (self._fase * 0.95 + k * 0.333) % 1.0
                r_rip = min(min(w, h) * 0.48, r_core * (1.02 + prog * 0.42))
                c_rip = QColor(self._c_prim if k % 2 == 0 else self._c_glow)
                c_rip.setAlpha(int(max(0, min(230, 210 * (1.0 - prog) * self._nivel_habla))))
                p.setPen(QPen(c_rip, max(1.3, radio * (0.045 - 0.02 * prog))))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QPointF(cx, cy), r_rip, r_rip)

            # Corona armónica modulada alrededor del núcleo (84 puntos para curva fluida)
            puntos = 84
            corona = QPainterPath()
            for i in range(puntos):
                ang = (i / puntos) * math.tau
                onda = (
                    math.sin(ang * 6.0 + self._fase * 8.0)
                    * math.cos(ang * 3.0 - self._fase * 5.0)
                )
                r_c = r_core * (1.08 + 0.12 * energia_habla * onda + 0.03 * energia_habla)
                px = cx + math.cos(ang) * r_c
                py = cy + math.sin(ang) * r_c
                if i == 0:
                    corona.moveTo(px, py)
                else:
                    corona.lineTo(px, py)
            corona.closeSubpath()
            c_cor = QColor(self._c_prim)
            c_cor.setAlpha(int(215 * self._nivel_habla))
            p.setPen(QPen(c_cor, max(1.4, radio * 0.045)))
            p.drawPath(corona)
            c_luz = QColor("#FFFFFF")
            c_luz.setAlpha(int(115 * self._nivel_habla))
            p.setPen(QPen(c_luz, max(0.8, radio * 0.018)))
            p.drawPath(corona)
        elif self._nivel_escucha > 0.02:
            # Pulso concéntrico de escucha sin alterar la paleta activa
            for k in range(2):
                prog = (self._fase * 0.8 + k * 0.5) % 1.0
                r_in = radio * (1.42 - prog * 0.36)
                c_in = QColor(self._c_prim)
                c_in.setAlpha(int(175 * math.sin(prog * math.pi) * self._nivel_escucha))
                p.setPen(QPen(c_in, max(1.2, radio * 0.036)))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QPointF(cx, cy), r_in, r_in)

        # Anillos orbitales o giroscópicos según patrón emocional
        deg = math.degrees(self._fase)
        pen1 = QPen(QColor(self._c_prim.red(), self._c_prim.green(), self._c_prim.blue(), 170))
        pen1.setWidthF(max(1.3, radio * 0.045))
        pen1.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen1)
        p.setBrush(Qt.BrushStyle.NoBrush)

        r_orb1 = radio * (1.14 + 0.06 * math.sin(self._fase))
        rect1 = QRectF(cx - r_orb1, cy - r_orb1, r_orb1 * 2, r_orb1 * 2)
        if self._pattern in ("gyro", "radar", "jitter"):
            p.drawArc(rect1, int((deg * 28) % 360) * 16, 110 * 16)
            p.drawArc(rect1, int((deg * 28 + 180) % 360) * 16, 95 * 16)
        elif self._pattern in ("ripple", "voice"):
            for k in range(2):
                prog = ((self._fase * 0.65 + k * 0.5) % 1.0)
                rr = r_core * (1.0 + prog * (0.48 + self._audio_suave * 0.4))
                c_rip = QColor(self._c_prim)
                c_rip.setAlpha(int(190 * (1.0 - prog)))
                p.setPen(QPen(c_rip, max(1.2, radio * 0.035)))
                p.drawEllipse(QPointF(cx, cy), rr, rr)
        else:
            p.drawArc(rect1, int((deg * 18) % 360) * 16, 220 * 16)

        if radio >= 20:
            pen2 = QPen(QColor(self._c_sec.red(), self._c_sec.green(), self._c_sec.blue(), 145))
            pen2.setWidthF(max(1.1, radio * 0.032))
            pen2.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen2)
            r_orb2 = radio * 1.27
            rect2 = QRectF(cx - r_orb2, cy - r_orb2, r_orb2 * 2, r_orb2 * 2)
            p.drawArc(rect2, int((-deg * 22) % 360) * 16, 140 * 16)

        # Núcleo bioluminiscente multicapa
        grad_core = QRadialGradient(QPointF(cx - r_core * 0.25, cy - r_core * 0.28), r_core * 1.2)
        c_centro = QColor("#FFFFFF")
        c_centro.setAlpha(235)
        grad_core.setColorAt(0.0, c_centro)
        grad_core.setColorAt(0.28, self._c_prim)
        grad_core.setColorAt(0.85, self._c_sec)
        c_borde = QColor(self._c_sec).darker(140)
        grad_core.setColorAt(1.0, c_borde)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad_core)
        p.drawEllipse(QPointF(cx, cy), r_core, r_core)

        # Vórtice cónico interior sutil
        if radio >= 18:
            conico = QConicalGradient(QPointF(cx, cy), deg * 30.0)
            c_a = QColor(self._c_glow)
            c_a.setAlpha(90)
            c_b = QColor(self._c_sec)
            c_b.setAlpha(15)
            conico.setColorAt(0.0, c_a)
            conico.setColorAt(0.5, c_b)
            conico.setColorAt(1.0, c_a)
            p.setBrush(conico)
            p.drawEllipse(QPointF(cx, cy), r_core * 0.92, r_core * 0.92)

        # Corona o pétalos suaves para emociones específicas en orbe grande
        if radio >= 40 and self._pattern in ("crown", "bloom", "flare"):
            punt = 8 if self._pattern == "flare" else 6
            path = QPainterPath()
            for i in range(punt * 2):
                ang = (i * math.pi / punt) + self._fase * 0.4
                r_p = r_core * (1.12 if i % 2 == 0 else 0.96)
                px = cx + math.cos(ang) * r_p
                py = cy + math.sin(ang) * r_p
                if i == 0:
                    path.moveTo(px, py)
                else:
                    path.lineTo(px, py)
            path.closeSubpath()
            c_fl = QColor(self._c_glow)
            c_fl.setAlpha(65)
            p.setPen(QPen(c_fl, 1.4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)

        # Partículas orbitales en orbes medianos/grandes
        if self._mostrar_particulas:
            for pt in self._particulas:
                ang = pt["ang"] + self._fase * pt["vel"]
                dist = radio * (pt["dist"] + 0.08 * math.sin(self._fase * 1.4 + pt["fase"]))
                if self._pattern == "rain":
                    px = cx + math.cos(pt["ang"]) * radio * 0.9
                    fall = ((self._fase * 0.45 + pt["fase"]) % 2.0) - 1.0
                    py = cy + fall * radio * 1.2
                elif self._pattern == "spark":
                    px = cx + math.cos(ang) * dist * 1.1
                    py = cy + math.sin(ang) * dist * 1.1 - abs(math.sin(self._fase + pt["fase"])) * 12
                else:
                    px = cx + math.cos(ang) * dist
                    py = cy + math.sin(ang) * dist
                alpha = int(120 + 100 * math.sin(self._fase * 2 + pt["fase"]))
                c_pt = QColor(self._c_glow if int(pt["fase"]) % 2 == 0 else self._c_prim)
                c_pt.setAlpha(max(30, min(230, alpha)))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(c_pt)
                p.drawEllipse(QPointF(px, py), pt["radio"], pt["radio"])

        p.end()


class _HardwareChip(QFrame):
    def __init__(self, texto: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 5, 10, 5)
        lay.setSpacing(6)
        self._dot = QLabel("●")
        self._lbl = QLabel(texto)
        self._lbl.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 11.5px; font-weight: 500; background: transparent;")
        lay.addWidget(self._dot)
        lay.addWidget(self._lbl)
        self.set_estado("pendiente")

    def set_estado(self, estado: str) -> None:
        color = {
            "listo": SUCCESS,
            "cargando": WARNING,
            "iniciando": ACCENT,
        }.get(estado, TEXT_MUTED)
        self.setObjectName("HwChip")
        self.setStyleSheet(
            f"QFrame#HwChip {{ background-color: {BG_ELEVATED}; border: 1px solid {BORDER_SUBTLE}; border-radius: 11px; }}"
        )
        self._dot.setStyleSheet(f"color: {color}; font-size: 9px; background: transparent; border: none;")


class SplashAtenea(QWidget):
    """Splash screen animado con Orbe, chips de hardware y progreso /app/estado_carga."""

    completado = Signal()

    def __init__(self, api: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.api = api
        self._intentos = 0
        self._cerrando = False
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.SplashScreen
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(660, 410)

        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(16, 16, 16, 16)
        card = QFrame()
        card.setObjectName("SplashCard")
        card.setStyleSheet(
            f"QFrame#SplashCard {{ background-color: {BG_BASE}; border: 1px solid {BORDER_HOVER}; border-radius: 22px; }}"
        )
        raiz.addWidget(card)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(32, 26, 32, 24)
        lay.setSpacing(10)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.orbe = AteneaOrbWidget(112, mostrar_particulas=True)
        self.orbe.set_emocion("serena")
        lay.addWidget(self.orbe, 0, Qt.AlignmentFlag.AlignCenter)

        titulo = QLabel("A T E N E A")
        titulo.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 26px; font-weight: 800; letter-spacing: 5px; background: transparent;"
        )
        titulo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(titulo)

        prog_row = QHBoxLayout()
        prog_row.setSpacing(12)
        self.barra = QProgressBar()
        self.barra.setRange(0, 100)
        self.barra.setValue(10)
        self.barra.setTextVisible(False)
        self.barra.setFixedHeight(8)
        self.barra.setStyleSheet(
            f"QProgressBar {{ background-color: {BG_ELEVATED}; border-radius: 4px; border: none; }}"
            f"QProgressBar::chunk {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {ACCENT}, stop:1 {CYAN}); border-radius: 4px; }}"
        )
        self.lbl_pct = QLabel("10 %")
        self.lbl_pct.setStyleSheet(f"color: {CYAN}; font-size: 12.5px; font-weight: 700; min-width: 42px; background: transparent;")
        prog_row.addWidget(self.barra, 1)
        prog_row.addWidget(self.lbl_pct)
        lay.addSpacing(8)
        lay.addLayout(prog_row)

        self.lbl_mensaje = QLabel("Iniciando servidores locales…")
        self.lbl_mensaje.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12.5px; background: transparent;")
        self.lbl_mensaje.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_mensaje.setWordWrap(True)
        lay.addWidget(self.lbl_mensaje)

        self._centrar()

    def _centrar(self) -> None:
        pantalla = self.screen()
        if pantalla is not None:
            geo = pantalla.availableGeometry()
            self.move(
                geo.x() + (geo.width() - self.width()) // 2,
                geo.y() + (geo.height() - self.height()) // 2,
            )

    def aplicar_estado(self, datos: dict[str, Any]) -> bool:
        """Actualiza barra, chips y devuelve True cuando debe desbloquearse."""
        porcentaje = int(datos.get("porcentaje") or 0)
        listo = bool(datos.get("listo"))
        if not listo and porcentaje >= 90:
            porcentaje = 88
        self.barra.setValue(max(0, min(100, porcentaje)))
        self.lbl_pct.setText(f"{self.barra.value()} %")
        self.lbl_mensaje.setText(str(datos.get("mensaje") or "Cargando…"))
        if listo:
            self.orbe.set_emocion("alegre")

        self._intentos += 1
        return (listo and porcentaje >= 100) or self._intentos >= 240

    def cerrar_suave(self) -> None:
        if self._cerrando:
            return
        self._cerrando = True
        self.orbe.set_animaciones_activas(False)
        anim = QPropertyAnimation(self, b"windowOpacity", self)
        anim.setDuration(180)
        anim.setStartValue(1.0)
        anim.setEndValue(0.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.finished.connect(self._finalizar)
        self._anim_cierre = anim
        anim.start()

    def _finalizar(self) -> None:
        self.hide()
        self.completado.emit()
        self.deleteLater()


class ModoEsferaDialog(QDialog):
    """Modo Esfera a pantalla completa sincronizado con /orbe/estado y micrófono."""

    def __init__(
        self,
        parent: QWidget | None,
        *,
        al_enviar: Callable[[str], None],
        al_mic: Callable[[], None],
        chat_widget: QWidget | None = None,
        al_cerrar_chat: Callable[[QWidget], None] | None = None,
        al_abrir_flotante: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._al_enviar = al_enviar
        self._al_mic = al_mic
        self._chat_widget = chat_widget
        self._al_cerrar_chat = al_cerrar_chat
        self._al_abrir_flotante = al_abrir_flotante
        self.setWindowTitle("Atenea · Modo Inmersivo 3D")
        self.setModal(False)
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowMinimizeButtonHint
            | Qt.WindowType.WindowMaximizeButtonHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        self.setMinimumSize(940, 580)
        self.resize(1280, 760)
        self.setStyleSheet("QDialog { background-color: #07060D; }")
        self._flotante: QDialog | None = None
        self._chat_prev_style: str = ""
        self._splitter: QSplitter | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # Barra superior Obsidian-Violet con acento rosa a juego con el escenario 3D
        top_wrap = QFrame(self)
        top_wrap.setStyleSheet(
            "QFrame { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, "
            "stop:0 #0A0816, stop:0.5 #120D24, stop:1 #0C0818); "
            "border-bottom: 1px solid rgba(167, 139, 250, 0.16); }"
        )
        top = QHBoxLayout(top_wrap)
        top.setContentsMargins(18, 10, 18, 10)
        top.setSpacing(10)

        self.lbl_emocion = QLabel("●  Serena")
        self.lbl_emocion.setStyleSheet(
            f"color: {CYAN}; font-size: 13px; font-weight: 700; "
            "background: rgba(22, 18, 40, 0.88); "
            "border: 1px solid rgba(167, 139, 250, 0.28); border-radius: 14px; padding: 5px 14px;"
        )
        top.addWidget(self.lbl_emocion)
        top.addStretch(1)

        btn_icon_css = (
            "QPushButton { background: rgba(22, 18, 40, 0.88); color: #E9E5F5; "
            "border: 1px solid rgba(167, 139, 250, 0.24); border-radius: 10px; "
            "font-size: 15px; font-weight: 600; padding: 0; }"
            "QPushButton:hover { background: rgba(38, 30, 68, 0.92); "
            "border-color: rgba(167, 139, 250, 0.72); color: #FFFFFF; }"
            "QPushButton:checked { background: rgba(167, 139, 250, 0.22); "
            "border-color: rgba(167, 139, 250, 0.65); color: #FFFFFF; }"
        )

        self._chat_outer: QWidget | None = None
        self._last_splitter_sizes: list[int] = [780, 560]

        self.btn_toggle_chat: QPushButton | None = None
        if chat_widget is not None:
            btn_chat = QPushButton()
            btn_chat.setFixedSize(34, 34)
            btn_chat.setCheckable(True)
            btn_chat.setChecked(True)
            btn_chat.setIcon(svg_icon("chat", "#E9E5F5", 16))
            btn_chat.setToolTip("Ocultar chat")
            btn_chat.setStyleSheet(btn_icon_css)
            btn_chat.toggled.connect(self._alternar_chat)
            top.addWidget(btn_chat)
            self.btn_toggle_chat = btn_chat

        self.btn_fullscreen = QPushButton("⛶")
        self.btn_fullscreen.setFixedSize(34, 34)
        self.btn_fullscreen.setToolTip("Pantalla completa (F11)")
        self.btn_fullscreen.setStyleSheet(btn_icon_css)
        self.btn_fullscreen.clicked.connect(self._alternar_fullscreen)
        top.addWidget(self.btn_fullscreen)

        btn_flot = QPushButton()
        btn_flot.setFixedSize(34, 34)
        btn_flot.setIcon(svg_icon("overlay", "#E9E5F5", 16))
        btn_flot.setToolTip("Ventana flotante")
        btn_flot.setStyleSheet(btn_icon_css)
        btn_flot.clicked.connect(self._abrir_flotante)
        top.addWidget(btn_flot)

        btn_salir = QPushButton("←")
        btn_salir.setFixedSize(34, 34)
        btn_salir.setToolTip("Volver al chat (Esc)")
        btn_salir.setStyleSheet(
            "QPushButton { background: rgba(22, 18, 40, 0.88); color: #F1F5F9; "
            "border: 1px solid rgba(167, 139, 250, 0.24); border-radius: 10px; "
            "font-size: 16px; font-weight: 700; padding: 0; }"
            "QPushButton:hover { border-color: rgba(244, 114, 182, 0.82); "
            "background: rgba(54, 22, 52, 0.88); color: #FFFFFF; }"
        )
        btn_salir.clicked.connect(self.close)
        top.addWidget(btn_salir)
        lay.addWidget(top_wrap)

        # Conservamos self.orbe oculto para compatibilidad de señales/modo juego con main_window
        self.orbe = AteneaOrbWidget(64, interactivo=True, mostrar_particulas=False)
        self.orbe.hide()

        # Visor 3D VRM nativo embebido (Three.js + three-vrm, 100% local)
        self.web_vrm = None
        self.avatar_kira = None
        avatar_widget: QWidget
        try:
            from PySide6.QtCore import QUrl
            from PySide6.QtWebEngineWidgets import QWebEngineView

            import time as _t_vrm
            web = QWebEngineView(self)
            web.page().setBackgroundColor(QColor(7, 6, 13, 255))
            web.setStyleSheet("background: #07060D; border: none;")
            web.load(QUrl(f"http://127.0.0.1:8765/overlay/vrm?embed=1&v={int(_t_vrm.time())}"))
            self.web_vrm = web
            avatar_widget = web
        except Exception:
            from app.ui.avatar_view import KiraAvatarWidget

            self.avatar_kira = KiraAvatarWidget(transparente=False, parent=self)
            avatar_widget = self.avatar_kira

        self.btn_mic: QPushButton | None = None
        self.entrada: QLineEdit | None = None

        if chat_widget is not None:
            body_wrap = QWidget(self)
            body_wrap.setStyleSheet("background: #07060D;")
            body_lay = QHBoxLayout(body_wrap)
            body_lay.setContentsMargins(0, 0, 0, 0)
            body_lay.setSpacing(0)

            splitter = QSplitter(Qt.Orientation.Horizontal, body_wrap)
            splitter.setChildrenCollapsible(False)
            splitter.setHandleWidth(6)
            splitter.setStyleSheet(
                "QSplitter { background: #07060D; }"
                "QSplitter::handle { background: rgba(167, 139, 250, 0.08); margin: 16px 2px; border-radius: 2px; }"
                "QSplitter::handle:hover { background: rgba(244, 114, 182, 0.55); }"
            )
            avatar_widget.setMinimumWidth(340)
            splitter.addWidget(avatar_widget)

            # Contenedor externo con margen para que el chat flote como tarjeta obsidian-violet
            chat_outer = QWidget(splitter)
            chat_outer.setMinimumWidth(420)
            chat_outer.setStyleSheet("background: #07060D;")
            outer_lay = QVBoxLayout(chat_outer)
            outer_lay.setContentsMargins(6, 10, 14, 14)
            outer_lay.setSpacing(0)

            chat_card = QFrame(chat_outer)
            chat_card.setObjectName("ImmersiveChatCard")
            chat_card.setStyleSheet(
                "QFrame#ImmersiveChatCard { "
                "background: qlineargradient(x1:0, y1:0, x2:0, y2:1, "
                "stop:0 #120F22, stop:0.5 #0B0916, stop:1 #130B1D); "
                "border: 1px solid rgba(167, 139, 250, 0.24); "
                "border-radius: 18px; }"
            )
            chat_lay = QVBoxLayout(chat_card)
            chat_lay.setContentsMargins(6, 8, 6, 8)
            chat_lay.setSpacing(0)

            self._chat_prev_style = chat_widget.styleSheet()
            chat_widget.setParent(chat_card)
            chat_widget.setStyleSheet("background: transparent;")
            chat_widget.show()
            chat_lay.addWidget(chat_widget, 1)

            outer_lay.addWidget(chat_card, 1)
            self._chat_outer = chat_outer
            splitter.addWidget(chat_outer)
            splitter.setStretchFactor(0, 11)
            splitter.setStretchFactor(1, 9)
            splitter.setSizes([780, 560])
            splitter.splitterMoved.connect(self._reajustar_chat)
            self._splitter = splitter

            body_lay.addWidget(splitter, 1)
            lay.addWidget(body_wrap, 1)
        else:
            lay.addWidget(avatar_widget, 1)

            bottom_wrap = QWidget(self)
            bottom_wrap.setStyleSheet("background: #07060D;")
            bot_lay = QVBoxLayout(bottom_wrap)
            bot_lay.setContentsMargins(24, 6, 24, 14)
            bot_lay.setSpacing(6)
            lay.addWidget(bottom_wrap)

            barra = QFrame()
            barra.setStyleSheet(
                f"QFrame {{ background-color: {BG_SURFACE}; border: 1px solid {BORDER_HOVER}; border-radius: 20px; }}"
            )
            barra.setMaximumWidth(720)
            b_lay = QHBoxLayout(barra)
            b_lay.setContentsMargins(12, 10, 12, 10)
            b_lay.setSpacing(10)

            self.btn_mic = QPushButton("Hablar")
            self.btn_mic.setIcon(svg_icon("mic", TEXT_PRIMARY, 18))
            self.btn_mic.clicked.connect(self._al_mic)
            b_lay.addWidget(self.btn_mic)

            self.entrada = QLineEdit()
            self.entrada.setPlaceholderText("Háblale o escribe a Atenea…")
            self.entrada.setMinimumWidth(360)
            self.entrada.returnPressed.connect(self._enviar)
            b_lay.addWidget(self.entrada, 1)

            btn_send = QPushButton("Enviar")
            btn_send.setProperty("variant", "primary")
            btn_send.setIcon(svg_icon("send", "#FFFFFF", 16))
            btn_send.clicked.connect(self._enviar)
            b_lay.addWidget(btn_send)

            bot_lay.addWidget(barra, 0, Qt.AlignmentFlag.AlignCenter)
            ayuda = QLabel("Escape para volver · Todo procesado 100 % en local")
            ayuda.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 12px; background: transparent;")
            ayuda.setAlignment(Qt.AlignmentFlag.AlignCenter)
            bot_lay.addWidget(ayuda)

    def actualizar_orbe(self, emocion: str, color: str, etiqueta: str, restante: int) -> None:
        self.orbe.set_emocion(emocion, color)
        if getattr(self, "web_vrm", None) is not None:
            emo_js = str(emocion or "serena").replace("'", "")
            self.web_vrm.page().runJavaScript(
                f"window.setAteneaEmotion && window.setAteneaEmotion('{emo_js}');"
            )
        elif getattr(self, "avatar_kira", None) is not None:
            self.avatar_kira.set_emocion(emocion)
        suf = f"  ·  ⏱ {restante}s" if restante > 0 else ""
        self.lbl_emocion.setText(f"●  {etiqueta}{suf}")
        self.lbl_emocion.setStyleSheet(
            f"color: {color or CYAN}; font-size: 14px; font-weight: 700; background: {BG_SURFACE}; "
            f"border: 1px solid {BORDER_SUBTLE}; border-radius: 14px; padding: 6px 14px;"
        )

    def marcar_grabando(self, grabando: bool) -> None:
        if grabando:
            self.orbe.set_emocion("escuchando")
        if self.btn_mic is None:
            return
        if grabando:
            self.btn_mic.setText("Detener")
            self.btn_mic.setProperty("variant", "danger")
            self.btn_mic.setIcon(svg_icon("mic_off", "#FFFFFF", 18))
        else:
            self.btn_mic.setText("Hablar")
            self.btn_mic.setProperty("variant", "")
            self.btn_mic.setIcon(svg_icon("mic", TEXT_PRIMARY, 18))
        self.btn_mic.style().unpolish(self.btn_mic)
        self.btn_mic.style().polish(self.btn_mic)

    def _alternar_demo(self, activo: bool) -> None:
        if getattr(self, "web_vrm", None) is not None:
            self.web_vrm.page().runJavaScript(
                f"window.setAteneaDemo && window.setAteneaDemo({'true' if activo else 'false'});"
            )
        elif getattr(self, "avatar_kira", None) is not None:
            self.avatar_kira.set_demo(activo)

    def _alternar_chat(self, visible: bool) -> None:
        if self._chat_outer is None:
            return
        if not visible:
            if self._splitter is not None:
                sizes = self._splitter.sizes()
                if len(sizes) == 2 and sizes[1] > 0:
                    self._last_splitter_sizes = sizes
            self._chat_outer.hide()
            if self.btn_toggle_chat is not None:
                self.btn_toggle_chat.setToolTip("Mostrar chat")
        else:
            self._chat_outer.show()
            if self._splitter is not None and len(self._last_splitter_sizes) == 2:
                self._splitter.setSizes(self._last_splitter_sizes)
            if self.btn_toggle_chat is not None:
                self.btn_toggle_chat.setToolTip("Ocultar chat")
            QTimer.singleShot(20, self._reajustar_chat)

    def _alternar_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showMaximized()
            self.btn_fullscreen.setText("⛶")
            self.btn_fullscreen.setToolTip("Pantalla completa (F11)")
        else:
            self.showFullScreen()
            self.btn_fullscreen.setText("🗗")
            self.btn_fullscreen.setToolTip("Salir de pantalla completa (F11)")
        QTimer.singleShot(40, self._reajustar_chat)

    def _reajustar_chat(self, *_args) -> None:
        cw = self._chat_widget
        if cw is not None and hasattr(cw, "_ajustar_ancho_burbujas"):
            try:
                cw._ajustar_ancho_burbujas()
            except Exception:
                pass

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._chat_widget is not None:
            QTimer.singleShot(0, self._reajustar_chat)

    def _restaurar_chat(self) -> None:
        if self._chat_widget is not None and self._al_cerrar_chat is not None:
            widget = self._chat_widget
            self._chat_widget = None
            widget.setStyleSheet(self._chat_prev_style)
            self._al_cerrar_chat(widget)

    def closeEvent(self, event) -> None:
        self._restaurar_chat()
        super().closeEvent(event)

    def _abrir_flotante(self) -> None:
        if self._al_abrir_flotante is not None:
            self.close()
            self._al_abrir_flotante()
            return
        from app.ui.avatar_view import VentanaAvatarFlotante

        if self._flotante is not None and self._flotante.isVisible():
            self._flotante.close()
            self._flotante = None
            return
        self._flotante = VentanaAvatarFlotante(self.parentWidget())
        self._flotante.show()
        self._flotante.raise_()
        self.close()

    def _enviar(self) -> None:
        if self.entrada is None:
            return
        txt = self.entrada.text().strip()
        if not txt:
            return
        self.entrada.clear()
        self._al_enviar(txt)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_F11:
            self._alternar_fullscreen()
            return
        if event.key() == Qt.Key.Key_Escape:
            if self.isFullScreen():
                self._alternar_fullscreen()
            else:
                self.close()
            return
        super().keyPressEvent(event)


class ModalCambioModoQt(QWidget):
    """Animación flotante al cambiar de modo (Razonamiento Máximo, Modo Juego, etc.).

    Muestra el orbe animado en el color del modo destino, una barra de progreso
    fluida mientras se reconfigura/reinicia el motor local y un destello dorado
    con el aviso «¡Lista!» en cuanto Atenea está disponible para usarse.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Atenea — Cambiando modo")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(440, 236)

        self._anim_opacidad: QPropertyAnimation | None = None
        self._progreso_sim = 12
        self._finalizado = False

        self._timer_pulso = QTimer(self)
        self._timer_pulso.setInterval(120)
        self._timer_pulso.timeout.connect(self._avanzar_pulso)

        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(10, 10, 10, 10)

        self._card = QFrame()
        self._card.setObjectName("ModeSwitchCard")
        self._card.setStyleSheet(
            f"QFrame#ModeSwitchCard {{ background-color: {BG_BASE}; "
            f"border: 1.5px solid {BORDER_HOVER}; border-radius: 20px; }}"
        )
        raiz.addWidget(self._card)

        lay = QVBoxLayout(self._card)
        lay.setContentsMargins(24, 18, 24, 18)
        lay.setSpacing(10)

        self.orbe = AteneaOrbWidget(74, mostrar_particulas=True)
        self.orbe.set_emocion("pensativa")
        lay.addWidget(self.orbe, 0, Qt.AlignmentFlag.AlignCenter)

        self.lbl_titulo = QLabel("Cambiando de modo…")
        self.lbl_titulo.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 16px; font-weight: 700; background: transparent;"
        )
        self.lbl_titulo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.lbl_titulo)

        prog_row = QHBoxLayout()
        prog_row.setSpacing(10)
        self.barra = QProgressBar()
        self.barra.setRange(0, 100)
        self.barra.setValue(12)
        self.barra.setTextVisible(False)
        self.barra.setFixedHeight(7)
        self.barra.setStyleSheet(
            f"QProgressBar {{ background-color: {BG_ELEVATED}; border-radius: 3px; border: none; }}"
            f"QProgressBar::chunk {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {ACCENT}, stop:1 {CYAN}); border-radius: 3px; }}"
        )
        self.lbl_pct = QLabel("12 %")
        self.lbl_pct.setStyleSheet(
            f"color: {CYAN}; font-size: 11.5px; font-weight: 700; min-width: 38px; background: transparent;"
        )
        prog_row.addWidget(self.barra, 1)
        prog_row.addWidget(self.lbl_pct)
        lay.addLayout(prog_row)

        self.lbl_estado = QLabel("Aplicando configuración y preparando el motor local…")
        self.lbl_estado.setStyleSheet(
            f"color: {TEXT_SECONDARY}; font-size: 12px; background: transparent;"
        )
        self.lbl_estado.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_estado.setWordWrap(True)
        lay.addWidget(self.lbl_estado)

    @staticmethod
    def _estilo_modo(nombre_modo: str) -> tuple[str, str, str]:
        low = (nombre_modo or "").lower()
        if "juego" in low or "vram" in low:
            return "curiosa", SUCCESS, "#34D399"
        if "razonamiento" in low or "máximo" in low or "maximo" in low:
            return "pensativa", ACCENT, CYAN
        return "serena", CYAN, ACCENT

    def _centrar(self) -> None:
        padre = self.parentWidget()
        if padre is not None and padre.isVisible():
            geo = padre.frameGeometry()
            self.move(
                geo.x() + (geo.width() - self.width()) // 2,
                geo.y() + (geo.height() - self.height()) // 2,
            )
            return
        pantalla = self.screen()
        if pantalla is not None:
            geo = pantalla.availableGeometry()
            self.move(
                geo.x() + (geo.width() - self.width()) // 2,
                geo.y() + (geo.height() - self.height()) // 2,
            )

    def iniciar(self, nombre_modo: str, detalle: str = "") -> None:
        """Muestra la animación de transición hacia el modo elegido."""
        self._finalizado = False
        self._progreso_sim = 12
        emo, col_a, col_b = self._estilo_modo(nombre_modo)
        self.orbe.set_animaciones_activas(True)
        self.orbe.set_emocion(emo)
        self._card.setStyleSheet(
            f"QFrame#ModeSwitchCard {{ background-color: {BG_BASE}; "
            f"border: 1.5px solid {col_a}; border-radius: 20px; }}"
        )
        self.barra.setStyleSheet(
            f"QProgressBar {{ background-color: {BG_ELEVATED}; border-radius: 3px; border: none; }}"
            f"QProgressBar::chunk {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {col_a}, stop:1 {col_b}); border-radius: 3px; }}"
        )
        self.lbl_pct.setStyleSheet(
            f"color: {col_b}; font-size: 11.5px; font-weight: 700; min-width: 38px; background: transparent;"
        )
        etiqueta = (nombre_modo or "nuevo modo").strip()
        self.lbl_titulo.setText(f"Cambiando a {etiqueta}")
        self.lbl_estado.setText(detalle or "Aplicando parámetros y preparando el motor local…")
        self.barra.setValue(12)
        self.lbl_pct.setText("12 %")

        self._centrar()
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self._animar_opacidad(0.0, 1.0, 180)
        if not self._timer_pulso.isActive():
            self._timer_pulso.start()

    def _avanzar_pulso(self) -> None:
        if self._finalizado:
            self._timer_pulso.stop()
            return
        if self._progreso_sim < 88:
            paso = 3 if self._progreso_sim < 55 else 1
            self._progreso_sim = min(88, self._progreso_sim + paso)
            self.barra.setValue(self._progreso_sim)
            self.lbl_pct.setText(f"{self._progreso_sim} %")

    def actualizar_progreso(self, porcentaje: int, detalle: str = "") -> None:
        if self._finalizado:
            return
        val = max(self._progreso_sim, min(95, int(porcentaje)))
        self._progreso_sim = val
        self.barra.setValue(val)
        self.lbl_pct.setText(f"{val} %")
        if detalle:
            self.lbl_estado.setText(detalle)

    def marcar_lista(self, nombre_modo: str, detalle: str = "") -> None:
        """Indica visualmente con destello dorado que Atenea ya está lista para usarse."""
        self._finalizado = True
        self._timer_pulso.stop()
        self.orbe.set_emocion("alegre")
        self._card.setStyleSheet(
            f"QFrame#ModeSwitchCard {{ background-color: {BG_BASE}; "
            f"border: 1.5px solid {SUCCESS}; border-radius: 20px; }}"
        )
        self.barra.setStyleSheet(
            f"QProgressBar {{ background-color: {BG_ELEVATED}; border-radius: 3px; border: none; }}"
            f"QProgressBar::chunk {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {SUCCESS}, stop:1 {CYAN}); border-radius: 3px; }}"
        )
        self.barra.setValue(100)
        self.lbl_pct.setText("100 %")
        self.lbl_pct.setStyleSheet(
            f"color: {SUCCESS}; font-size: 11.5px; font-weight: 700; min-width: 38px; background: transparent;"
        )
        etiqueta = (nombre_modo or "nuevo modo").strip()
        self.lbl_titulo.setText(f"✨ ¡Lista! {etiqueta}")
        self.lbl_estado.setText(detalle or "Atenea ya está lista para usarse en este modo.")
        QTimer.singleShot(1350, self._cerrar_suave)

    def marcar_error(self, detalle: str) -> None:
        self._finalizado = True
        self._timer_pulso.stop()
        self.orbe.set_emocion("enojada")
        self.lbl_titulo.setText("No se pudo completar el cambio")
        self.lbl_estado.setText(detalle or "Error al reiniciar el motor local.")
        QTimer.singleShot(2200, self._cerrar_suave)

    def _animar_opacidad(self, inicio: float, fin: float, dur_ms: int, al_terminar: Any = None) -> None:
        anim = QPropertyAnimation(self, b"windowOpacity", self)
        anim.setDuration(dur_ms)
        anim.setStartValue(inicio)
        anim.setEndValue(fin)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        if callable(al_terminar):
            anim.finished.connect(al_terminar)
        self._anim_opacidad = anim
        anim.start()

    def _cerrar_suave(self) -> None:
        if not self.isVisible():
            return

        def _ocultar() -> None:
            self.orbe.set_animaciones_activas(False)
            self.hide()

        self._animar_opacidad(float(self.windowOpacity()), 0.0, 220, al_terminar=_ocultar)
