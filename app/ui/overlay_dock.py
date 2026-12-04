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


class DockOverlayQt(QWidget):
    """Cápsula flotante Obsidian Cyber-Arcane con paneles desplegables de Visión y OBS."""

    def __init__(
        self,
        *,
        volumen_inicial: int = 100,
        texto_perfil: str = "Trabajo",
        en_juego: bool = False,
        al_abrir_app: Callable[[], None],
        al_parar: Callable[[], None],
        al_toggle_obs: Callable[[], None],
        al_toggle_vision: Callable[[], None],
        al_cambiar_volumen: Callable[[int], None],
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
        al_toggle_canal_discord: Callable[[bool], None] | None = None,  # consulta de estado; nunca conecta
        al_cambiar_color: Callable[[str], None] | None = None,
        al_toggle_expandir: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(None)
        self._al_abrir_app = al_abrir_app
        self._al_parar = al_parar
        self._al_toggle_obs = al_toggle_obs
        self._al_toggle_vision = al_toggle_vision
        self._al_cambiar_volumen = al_cambiar_volumen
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
        self._mic_liberado: bool = False
        self._canal_discord_activo: bool = False
        self._compacto = False

        self._volumen = max(0, min(100, int(volumen_inicial)))
        self._color_emocion_actual = QColor(ACCENT)
        self._grabando_actual = False
        self._acento_borde = QColor(ACCENT)
        self._topmost = True
        self._puente = PuenteHilos(self)
        self._esfera_flotante_ref: Any | None = None
        self._orbe_acoplado: bool = True
        self._socket_offset = QPoint(24, 24)

        self.setWindowTitle("Atenea Desktop Overlay")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._construir(texto_perfil, en_juego)

    def _construir(self, texto_perfil: str, en_juego: bool) -> None:
        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(6, 4, 6, 6)
        raiz.setSpacing(6)

        # ---- Fila principal (cápsula compacta) ----
        main_row = QHBoxLayout()
        main_row.setContentsMargins(8, 3, 8, 3)
        main_row.setSpacing(8)

        # Brand Pill interactiva: texto ATENEA + esfera. Clic en el texto abre
        # la app; clic en el orbe saca/oculta la esfera flotante.
        self.brand_btn = QFrame()
        self.brand_btn.setObjectName("DockBrandPill")
        self.brand_btn.setStyleSheet(
            f"QFrame#DockBrandPill {{ background-color: {BG_ELEVATED}; border: 1px solid {BORDER_HOVER}; border-radius: 13px; }}"
            f"QFrame#DockBrandPill:hover {{ border-color: {CYAN}; }}"
        )
        bp_lay = QHBoxLayout(self.brand_btn)
        bp_lay.setContentsMargins(6, 3, 6, 3)
        bp_lay.setSpacing(0)

        self.orbe = AteneaOrbWidget(26, interactivo=True, mostrar_particulas=False)
        self.orbe.set_emocion("serena")
        self.orbe.setToolTip("Click: sacar esfera flotante · Clic derecho: cambiar color")
        self.orbe.clicked.connect(self._al_clic_orbe_dock)
        self.orbe.color_cambiado.connect(self._al_cambiar_color_orbe_dock)
        bp_lay.addWidget(self.orbe)
        main_row.addWidget(self.brand_btn)

        # Pill de perfil
        self.lbl_perfil = PillBadge(
            texto_perfil,
            SUCCESS if en_juego else ACCENT_BRIGHT,
        )
        main_row.addWidget(self.lbl_perfil)

        # Ecualizador de voz
        self.onda = OndaVozQt()
        main_row.addWidget(self.onda)

        # Subtítulo / estado central
        self.status_label = QLabel("Atenea lista")
        self.status_label.setStyleSheet(
            f"color: {TEXT_SECONDARY}; font-size: 12px; font-weight: 500; border: none; background: transparent;"
        )
        self.status_label.setMinimumWidth(80)
        main_row.addWidget(self.status_label, 1)

        self.btn_expandir = QPushButton("+")
        self.btn_expandir.setFixedSize(26, 26)
        self.btn_expandir.setToolTip("Expandir controles")
        self.btn_expandir.clicked.connect(self._al_toggle_expandir)
        main_row.addWidget(self.btn_expandir)

        # Pill de volumen
        vol_box = QFrame()
        vol_box.setObjectName("DockVolBox")
        vol_box.setStyleSheet(
            f"QFrame#DockVolBox {{ background-color: {BG_ELEVATED}; border: 1px solid {BORDER_SUBTLE}; border-radius: 12px; }}"
        )
        vb_lay = QHBoxLayout(vol_box)
        vb_lay.setContentsMargins(4, 2, 4, 2)
        vb_lay.setSpacing(2)
        btn_vd = QPushButton()
        btn_vd.setProperty("variant", "ghost")
        btn_vd.setIcon(svg_icon("minus", TEXT_SECONDARY, 12))
        btn_vd.setFixedSize(22, 22)
        btn_vd.setToolTip("Bajar volumen de voz")
        btn_vd.clicked.connect(lambda: self._al_cambiar_volumen(-10))
        self._ico_vol = QLabel()
        self._ico_vol.setStyleSheet("border: none; background: transparent;")
        self._lbl_vol = QLabel()
        self._lbl_vol.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 11px; font-weight: 600; border: none; background: transparent;")
        btn_vu = QPushButton()
        btn_vu.setProperty("variant", "ghost")
        btn_vu.setIcon(svg_icon("plus", TEXT_SECONDARY, 12))
        btn_vu.setFixedSize(22, 22)
        btn_vu.setToolTip("Subir volumen de voz")
        btn_vu.clicked.connect(lambda: self._al_cambiar_volumen(10))
        vb_lay.addWidget(btn_vd)
        vb_lay.addWidget(self._ico_vol)
        vb_lay.addWidget(self._lbl_vol)
        vb_lay.addWidget(btn_vu)
        self.set_volumen(self._volumen)
        main_row.addWidget(vol_box)

        # Micrófono 1: Mic Usuario (Desbloquear micro para hablar sin tecla / Modo Tecla PTT)
        self.btn_mic_usuario = QPushButton("Mic: PTT")
        self.btn_mic_usuario.setObjectName("BtnMicUsuario")
        self.btn_mic_usuario.setIcon(svg_icon("mic", CYAN, 13))
        self.btn_mic_usuario.setStyleSheet(
            f"QPushButton#BtnMicUsuario {{ background-color: {BG_ELEVATED}; color: {CYAN}; border: 1px solid {BORDER_SUBTLE}; padding: 5px 9px; font-size: 11px; font-weight: 600; border-radius: 11px; }}"
            f"QPushButton#BtnMicUsuario:hover {{ border-color: {CYAN}; background-color: rgba(34, 211, 238, 0.15); }}"
        )
        self.btn_mic_usuario.setToolTip("Modo Tecla: Mantén presionada tu tecla para hablar a Atenea. Clic para DESBLOQUEAR el micrófono y hablar sin tecla.")
        self.btn_mic_usuario.clicked.connect(self._al_toggle_mic_usuario_click)
        main_row.addWidget(self.btn_mic_usuario)

        # Micrófono 2: Voz Discord (Atenea entra como bot al canal de voz)
        self.btn_mic_canal = QPushButton("Discord: OFF")
        self.btn_mic_canal.setObjectName("BtnMicDiscord")
        self.btn_mic_canal.setIcon(svg_icon("discord", TEXT_MUTED, 13))
        self.btn_mic_canal.setStyleSheet(
            f"QPushButton#BtnMicDiscord {{ background-color: {BG_ELEVATED}; color: {TEXT_MUTED}; border: 1px solid {BORDER_SUBTLE}; padding: 5px 9px; font-size: 11px; font-weight: 600; border-radius: 11px; }}"
            f"QPushButton#BtnMicDiscord:hover {{ border-color: #5865F2; color: #FFFFFF; }}"
        )
        self.btn_mic_canal.setToolTip(
            "Estado de Atenea en Discord. Para entrar, dime por voz «metete al voice chat» "
            "o invítame por mensaje privado mientras estés en un canal de voz."
        )
        self.btn_mic_canal.clicked.connect(self._al_toggle_canal_discord_click)
        main_row.addWidget(self.btn_mic_canal)

        # Botones Visión, OBS, Parar
        self.btn_vision = QPushButton("Visión: OFF")
        self.btn_vision.setIcon(svg_icon("eye_off", TEXT_SECONDARY, 14))
        self.btn_vision.setStyleSheet("padding: 5px 10px; font-size: 11.5px; border-radius: 11px;")
        self.btn_vision.clicked.connect(self._al_toggle_vision)
        main_row.addWidget(self.btn_vision)

        self.btn_obs = QPushButton("OBS")
        self.btn_obs.setIcon(svg_icon("obs", ACCENT_BRIGHT, 14))
        self.btn_obs.setStyleSheet("padding: 5px 10px; font-size: 11.5px; border-radius: 11px;")
        self.btn_obs.clicked.connect(self._al_toggle_obs)
        main_row.addWidget(self.btn_obs)

        self.btn_stop = QPushButton("Parar")
        self.btn_stop.setProperty("variant", "danger")
        self.btn_stop.setIcon(svg_icon("stop", "#FF8AA0", 12))
        self.btn_stop.setStyleSheet("padding: 5px 10px; font-size: 11.5px; border-radius: 11px;")
        self.btn_stop.clicked.connect(self._al_parar)
        main_row.addWidget(self.btn_stop)

        self._widgets_solo_expandido = [
            self.lbl_perfil,
            vol_box,
            self.btn_mic_usuario,
            self.btn_mic_canal,
            self.btn_vision,
            self.btn_obs,
            self.btn_stop,
        ]
        raiz.addLayout(main_row)

        # ---- Subpanel Visión (monitores) ----
        self.panel_vision = QFrame()
        self.panel_vision.setObjectName("DockSubCard")
        self.panel_vision.setStyleSheet(
            f"QFrame#DockSubCard {{ background-color: {BG_SURFACE}; border: 1px solid {BORDER_SUBTLE}; border-radius: 12px; }}"
        )
        self.panel_vision.setVisible(False)
        pv_lay = QVBoxLayout(self.panel_vision)
        pv_lay.setContentsMargins(10, 8, 10, 8)
        pv_lay.setSpacing(6)

        v_hdr = QHBoxLayout()
        v_ico = QLabel()
        v_ico.setPixmap(svg_pixmap("monitor", ACCENT_BRIGHT, 15))
        v_tit = QLabel("Monitores:")
        v_tit.setStyleSheet(f"color: {ACCENT_BRIGHT}; font-size: 11.5px; font-weight: 700;")
        self.lbl_vision_resumen = PillBadge("Privado (0 activos)", DANGER)
        btn_hide_all = QPushButton("Ocultar todos")
        btn_hide_all.setIcon(svg_icon("lock", DANGER, 12))
        btn_hide_all.setStyleSheet("padding: 3px 8px; font-size: 11px;")
        btn_hide_all.clicked.connect(self._al_ocultar_todos)
        btn_show_all = QPushButton("Ver todos")
        btn_show_all.setIcon(svg_icon("eye", SUCCESS, 12))
        btn_show_all.setStyleSheet("padding: 3px 8px; font-size: 11px;")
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
        btn_ref_v.setIcon(svg_icon("refresh", TEXT_SECONDARY, 12))
        btn_ref_v.setStyleSheet("padding: 4px 9px; font-size: 11px;")
        btn_ref_v.clicked.connect(self._al_actualizar_monitores)

        self.btn_modo_stream = QPushButton("Modo: Captura")
        self.btn_modo_stream.setIcon(svg_icon("camera", ACCENT_BRIGHT, 12))
        self.btn_modo_stream.setStyleSheet("padding: 4px 9px; font-size: 11px;")
        self.btn_modo_stream.clicked.connect(self._al_toggle_modo_stream)

        btn_lg = QPushButton("Chat Seguidores (LG)")
        btn_lg.setIcon(svg_icon("chat", CYAN, 12))
        btn_lg.setStyleSheet("padding: 4px 9px; font-size: 11px;")
        btn_lg.clicked.connect(self._al_chat_lg)

        btn_com = QPushButton("Comentar ahora")
        btn_com.setProperty("variant", "primary")
        btn_com.setIcon(svg_icon("sparkles", "#FFFFFF", 12))
        btn_com.setStyleSheet("padding: 4px 10px; font-size: 11px;")
        btn_com.clicked.connect(self._al_comentar_partida)

        v_act.addWidget(btn_ref_v)
        v_act.addWidget(self.btn_modo_stream)
        v_act.addWidget(btn_lg)
        v_act.addWidget(btn_com)
        v_act.addStretch(1)
        pv_lay.addLayout(v_act)
        raiz.addWidget(self.panel_vision)

        # ---- Subpanel OBS Studio ----
        self.panel_obs = QFrame()
        self.panel_obs.setObjectName("DockObsCard")
        self.panel_obs.setStyleSheet(
            f"QFrame#DockObsCard {{ background-color: {BG_SURFACE}; border: 1px solid {BORDER_SUBTLE}; border-radius: 12px; }}"
        )
        self.panel_obs.setVisible(False)
        po_lay = QVBoxLayout(self.panel_obs)
        po_lay.setContentsMargins(10, 8, 10, 8)
        po_lay.setSpacing(6)

        fn_row = QHBoxLayout()
        fn_row.setSpacing(6)
        lbl_fn = QLabel("OBS Studio:")
        lbl_fn.setStyleSheet(f"color: {ACCENT_BRIGHT}; font-size: 11.5px; font-weight: 700;")
        fn_row.addWidget(lbl_fn)

        for texto, icono, col, fn in (
            ("Directo", "broadcast", DANGER, lambda: self._al_accion_obs("directo", "")),
            ("Grabar", "record", ACCENT_BRIGHT, lambda: self._al_accion_obs("grabar", "")),
            ("Captura", "camera", CYAN, lambda: self._al_accion_obs("captura", "")),
            ("Comentar partida", "gamepad", SUCCESS, self._al_comentar_partida),
        ):
            b = QPushButton(texto)
            b.setIcon(svg_icon(icono, col, 13))
            b.setStyleSheet("padding: 4px 10px; font-size: 11.5px;")
            b.clicked.connect(fn)
            fn_row.addWidget(b)
        fn_row.addStretch(1)
        po_lay.addLayout(fn_row)

        self.obs_sc_row = QHBoxLayout()
        self.obs_sc_row.setSpacing(6)
        po_lay.addLayout(self.obs_sc_row)
        raiz.addWidget(self.panel_obs)

    def set_compacto(self, compacto: bool) -> None:
        """Muestra solo el estado esencial hasta que el usuario expanda el dock."""
        self._compacto = bool(compacto)
        for widget in self._widgets_solo_expandido:
            widget.setVisible(not self._compacto)
        if self._compacto:
            self.panel_vision.setVisible(False)
            self.panel_obs.setVisible(False)
        self.status_label.setMinimumWidth(52 if self._compacto else 80)
        self.status_label.setMaximumWidth(150 if self._compacto else 16777215)
        self.btn_expandir.setText("+" if self._compacto else "−")
        self.btn_expandir.setToolTip(
            "Expandir controles" if self._compacto else "Contraer controles"
        )
        self.updateGeometry()

    # --- Pintado cápsula Obsidian ---------------------------------------------
    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(1.5, 1.5, self.width() - 3.0, self.height() - 3.0)
        rad = 18.0 if (not self.panel_vision.isVisible() and not self.panel_obs.isVisible()) else 15.0

        path = QPainterPath()
        path.addRoundedRect(rect, rad, rad)
        p.fillPath(path, QColor(12, 10, 22, 245))

        # Borde exterior luminoso sutil
        p.setPen(QPen(self._acento_borde, 1.2))
        p.drawPath(path)

        # Franja acento degradada en el borde inferior
        line_y = self.height() - 3.2
        grad = QLinearGradient(QPointF(24.0, line_y), QPointF(self.width() - 24.0, line_y))
        grad.setColorAt(0.0, QColor(124, 92, 255, 0))
        grad.setColorAt(0.25, QColor(ACCENT))
        grad.setColorAt(0.75, QColor(CYAN))
        grad.setColorAt(1.0, QColor(0, 229, 255, 0))
        p.setPen(QPen(grad, 2.0))
        p.drawLine(QPointF(24.0, line_y), QPointF(self.width() - 24.0, line_y))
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
        return self.pos() + QPoint(24, 24)

    def marcar_orbe_acoplado(self, acoplado: bool) -> None:
        self._orbe_acoplado = bool(acoplado)
        self.orbe.setVisible(self._orbe_acoplado)
        self.brand_btn.setVisible(self._orbe_acoplado)
        if self._orbe_acoplado:
            self.brand_btn.setStyleSheet(
                f"QFrame#DockBrandPill {{ background-color: {BG_ELEVATED}; border: 1px solid {BORDER_HOVER}; border-radius: 13px; }}"
                f"QFrame#DockBrandPill:hover {{ border-color: {CYAN}; }}"
            )
            self.brand_btn.setToolTip("Click: sacar esfera flotante · Clic derecho: cambiar color")

    def resaltar_socket_magnetico(self, resaltar: bool) -> None:
        if self._orbe_acoplado:
            return
        res = bool(resaltar)
        if getattr(self, "_socket_resaltado", None) == res:
            return
        self._socket_resaltado = res
        if res:
            self.brand_btn.setStyleSheet(
                f"QFrame#DockBrandPill {{ background-color: rgba(34, 211, 238, 0.25); border: 2px solid {CYAN}; border-radius: 13px; }}"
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
            self.btn_mic_usuario.setText("Mic: Libre")
            self.btn_mic_usuario.setIcon(svg_icon("mic", SUCCESS, 13))
            self.btn_mic_usuario.setStyleSheet(
                "QPushButton#BtnMicUsuario { background-color: rgba(53, 208, 127, 0.20); color: #35D07F; border: 1.5px solid #35D07F; padding: 5px 9px; font-size: 11px; font-weight: 700; border-radius: 11px; }"
                "QPushButton#BtnMicUsuario:hover { background-color: rgba(53, 208, 127, 0.32); }"
            )
            self.btn_mic_usuario.setToolTip("Micrófono DESBLOQUEADO: Puedes hablarle a Atenea sin pulsar la tecla. Clic para volver a modo tecla (PTT).")
            reproducir_tono_suave("hablar_inicio")
        else:
            self.btn_mic_usuario.setText("Mic: PTT")
            self.btn_mic_usuario.setIcon(svg_icon("mic", CYAN, 13))
            self.btn_mic_usuario.setStyleSheet(
                f"QPushButton#BtnMicUsuario {{ background-color: {BG_ELEVATED}; color: {CYAN}; border: 1px solid {BORDER_SUBTLE}; padding: 5px 9px; font-size: 11px; font-weight: 600; border-radius: 11px; }}"
                f"QPushButton#BtnMicUsuario:hover {{ border-color: {CYAN}; background-color: rgba(34, 211, 238, 0.15); }}"
            )
            self.btn_mic_usuario.setToolTip("Modo Tecla: Mantén presionada tu tecla para hablar a Atenea. Clic para DESBLOQUEAR el micrófono y hablar sin tecla.")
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
            self.btn_mic_canal.setText("Discord: ON")
            self.btn_mic_canal.setIcon(svg_icon("discord", "#A78BFA", 13))
            self.btn_mic_canal.setStyleSheet(
                "QPushButton#BtnMicDiscord { background-color: rgba(88, 101, 242, 0.25); color: #FFFFFF; border: 1.5px solid #5865F2; padding: 5px 9px; font-size: 11px; font-weight: 700; border-radius: 11px; }"
                "QPushButton#BtnMicDiscord:hover { background-color: rgba(88, 101, 242, 0.40); }"
            )
            self.btn_mic_canal.setToolTip(
                f"Atenea está en {detalle or 'el canal de voz de Discord'}: la escuchan y escucha a quienes hablen."
            )
            reproducir_tono_suave("hablar_inicio")
        else:
            self.btn_mic_canal.setText("Discord: OFF")
            self.btn_mic_canal.setIcon(svg_icon("discord", TEXT_MUTED, 13))
            self.btn_mic_canal.setStyleSheet(
                f"QPushButton#BtnMicDiscord {{ background-color: {BG_ELEVATED}; color: {TEXT_MUTED}; border: 1px solid {BORDER_SUBTLE}; padding: 5px 9px; font-size: 11px; font-weight: 600; border-radius: 11px; }}"
                f"QPushButton#BtnMicDiscord:hover {{ border-color: #5865F2; color: #FFFFFF; }}"
            )
            self.btn_mic_canal.setToolTip(
                "Estado de Atenea en Discord. Para entrar, dime por voz «metete al voice chat» "
                "o mándame un mensaje privado mientras estés en un canal de voz."
                + (f" {detalle}" if detalle else "")
            )
            reproducir_tono_suave("hablar_fin")

    def _al_toggle_mic_usuario_click(self) -> None:
        self.set_mic_usuario_liberado(not self._mic_liberado)
        if self._al_toggle_mic_usuario is not None:
            self._al_toggle_mic_usuario(self._mic_liberado)

    def _al_toggle_canal_discord_click(self) -> None:
        # Este botón solo consulta/muestra el estado. Atenea entra al VC únicamente
        # con «metete al voice chat» por voz o con un DM del usuario en el canal.
        if self._al_toggle_canal_discord is not None:
            self._al_toggle_canal_discord(self._canal_discord_activo)

    def set_volumen(self, vol: int) -> None:
        self._volumen = max(0, min(100, int(vol)))
        ico = "volume_mute" if self._volumen == 0 else "volume"
        col = TEXT_MUTED if self._volumen == 0 else CYAN
        self._ico_vol.setPixmap(svg_pixmap(ico, col, 13))
        self._lbl_vol.setText(f"{self._volumen}%")

    def set_perfil(self, texto: str, en_juego: bool) -> None:
        # La etiqueta llega ya limpia del overlay: aquí NO se reinsertan adornos.
        clave = (str(texto), bool(en_juego))
        if getattr(self, "_ultimo_perfil_clave", None) == clave:
            return
        self._ultimo_perfil_clave = clave
        self._modo_juego = bool(en_juego)
        self.lbl_perfil.set_estado(texto, SUCCESS if en_juego else ACCENT_BRIGHT)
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
        c = color or TEXT_SECONDARY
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
                f"color: {c}; font-size: 12px; font-weight: 500; border: {border}; background: {bg}; border-radius: 9px; padding: 2px 8px;"
            )

    def actualizar_boton_vision(self, visibles_count: int, total: int, expandido: bool) -> None:
        if visibles_count > 0:
            self.btn_vision.setText(f"Visión: {visibles_count}/{total}")
            self.btn_vision.setIcon(svg_icon("eye", "#FFFFFF", 14))
            self.btn_vision.setStyleSheet(
                "background-color: #065F46; color: #FFFFFF; border: 1px solid #35D07F; padding: 5px 10px; font-size: 11.5px; border-radius: 11px;"
            )
        elif expandido:
            self.btn_vision.setText("Visión: Monitores")
            self.btn_vision.setIcon(svg_icon("monitor", WARNING, 14))
            self.btn_vision.setStyleSheet(
                "background-color: #451A03; color: #FDE68A; border: 1px solid #F5B84B; padding: 5px 10px; font-size: 11.5px; border-radius: 11px;"
            )
        else:
            self.btn_vision.setText("Visión: OFF")
            self.btn_vision.setIcon(svg_icon("eye_off", TEXT_SECONDARY, 14))
            self.btn_vision.setStyleSheet(
                f"background-color: {BG_ELEVATED}; color: {TEXT_SECONDARY}; border: 1px solid {BORDER_SUBTLE}; padding: 5px 10px; font-size: 11.5px; border-radius: 11px;"
            )

    def actualizar_monitores(self, monitores: list[dict[str, Any]], visibles: set[int]) -> None:
        while self.mon_cards_row.count():
            item = self.mon_cards_row.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()

        total = len(monitores) or 3
        activos = len([i for i in range(total) if i in visibles])
        if activos == 0:
            self.lbl_vision_resumen.set_estado("Todos ocultos · Privado", DANGER)
        else:
            self.lbl_vision_resumen.set_estado(f"{activos}/{total} viendo en vivo", SUCCESS)

        for idx in range(total):
            m = monitores[idx] if idx < len(monitores) else {}
            nombre = str(m.get("nombre") or "").strip() or f"Monitor {idx + 1}"
            on = idx in visibles
            btn = QPushButton(f"{nombre} · {'Activo' if on else 'Oculto'}")
            btn.setIcon(svg_icon("eye" if on else "lock", "#FFFFFF" if on else "#FCA5A5", 13))
            if on:
                btn.setStyleSheet(
                    "background-color: #065F46; color: #FFFFFF; border: 1px solid #35D07F; border-radius: 10px; padding: 6px 10px; font-size: 11.5px; font-weight: 600;"
                )
            else:
                btn.setStyleSheet(
                    "background-color: #3B1219; color: #FECACA; border: 1px solid #7F1D1D; border-radius: 10px; padding: 6px 10px; font-size: 11.5px; font-weight: 500;"
                )
            btn.clicked.connect(lambda _=False, i=idx: self._al_toggle_monitor(i))
            self.mon_cards_row.addWidget(btn, 1)

    def actualizar_modo_stream(self, en_vivo: bool) -> None:
        if en_vivo:
            self.btn_modo_stream.setText("Modo: En Vivo")
            self.btn_modo_stream.setIcon(svg_icon("broadcast", "#FFFFFF", 12))
            self.btn_modo_stream.setStyleSheet(
                "background-color: #991B1B; color: #FFFFFF; border: 1px solid #EF4444; padding: 4px 9px; font-size: 11px;"
            )
        else:
            self.btn_modo_stream.setText("Modo: Captura")
            self.btn_modo_stream.setIcon(svg_icon("camera", ACCENT_BRIGHT, 12))
            self.btn_modo_stream.setStyleSheet("padding: 4px 9px; font-size: 11px;")

    def actualizar_escenas_obs(
        self, escenas: list[str], escena_actual: str, conectado: bool
    ) -> None:
        while self.obs_sc_row.count():
            item = self.obs_sc_row.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()

        lbl = QLabel("Escenas:" if conectado else "OBS cerrado:")
        lbl.setStyleSheet(
            f"color: {TEXT_SECONDARY if conectado else DANGER}; font-size: 11.5px; font-weight: 700;"
        )
        self.obs_sc_row.addWidget(lbl)

        if not conectado:
            b_open = QPushButton("Abrir OBS")
            b_open.setIcon(svg_icon("play", ACCENT_BRIGHT, 12))
            b_open.setStyleSheet("padding: 3px 9px; font-size: 11px;")
            prim = escenas[0] if escenas else "Scene"
            b_open.clicked.connect(lambda: self._al_accion_obs("escena", prim))
            self.obs_sc_row.addWidget(b_open)

        for sc in escenas[:8]:
            activa = conectado and (sc == escena_actual)
            b = QPushButton(sc)
            if activa:
                b.setProperty("variant", "primary")
            b.setStyleSheet("padding: 4px 9px; font-size: 11px;")
            b.clicked.connect(lambda _=False, s=sc: self._al_accion_obs("escena", s))
            self.obs_sc_row.addWidget(b)

        b_ref = QPushButton()
        b_ref.setProperty("variant", "ghost")
        b_ref.setIcon(svg_icon("refresh", TEXT_SECONDARY, 12))
        b_ref.setFixedSize(26, 26)
        b_ref.clicked.connect(self._al_actualizar_obs)
        self.obs_sc_row.addWidget(b_ref)
        self.obs_sc_row.addStretch(1)

    def mostrar_subpanel(self, vision: bool, obs: bool) -> None:
        self.panel_vision.setVisible(vision)
        self.panel_obs.setVisible(obs)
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
