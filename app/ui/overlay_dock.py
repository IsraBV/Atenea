"""Cápsula flotante PySide6 del Overlay de escritorio de Atenea (Obsidian Cyber-Arcane)."""
from __future__ import annotations

import math
import re
import time
from typing import Any, Callable

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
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
)
from app.ui.widgets import PillBadge, PuenteHilos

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
        self._activa = bool(activa)
        self._grabando = bool(grabando)
        self._evaluar_timer()
        self.update()

    def set_modo_juego(self, activo: bool) -> None:
        self._modo_juego = bool(activo)
        self._evaluar_timer()

    def _evaluar_timer(self) -> None:
        correr = self.isVisible() and not self._modo_juego
        if correr and not self._timer.isActive():
            self._timer.start()
        elif not correr and self._timer.isActive():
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

        self._volumen = max(0, min(100, int(volumen_inicial)))
        self._acento_borde = QColor(ACCENT)
        self._topmost = True
        self._puente = PuenteHilos(self)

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

        # Brand Pill interactiva
        self.brand_btn = QFrame()
        self.brand_btn.setObjectName("DockBrandPill")
        self.brand_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.brand_btn.setStyleSheet(
            f"QFrame#DockBrandPill {{ background-color: {BG_ELEVATED}; border: 1px solid {BORDER_HOVER}; border-radius: 13px; }}"
            f"QFrame#DockBrandPill:hover {{ border-color: {CYAN}; }}"
        )
        bp_lay = QHBoxLayout(self.brand_btn)
        bp_lay.setContentsMargins(6, 3, 10, 3)
        bp_lay.setSpacing(6)
        self.orbe = AteneaOrbWidget(24, mostrar_particulas=False)
        self.orbe.set_emocion("serena")
        self.lbl_brand = QLabel("ATENEA")
        self.lbl_brand.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 10.5px; font-weight: 800; letter-spacing: 1.6px; border: none; background: transparent;"
        )
        bp_lay.addWidget(self.orbe)
        bp_lay.addWidget(self.lbl_brand)
        self.brand_btn.mouseReleaseEvent = lambda _e: self._al_abrir_app()  # type: ignore[method-assign]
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
    def set_volumen(self, vol: int) -> None:
        self._volumen = max(0, min(100, int(vol)))
        ico = "volume_mute" if self._volumen == 0 else "volume"
        col = TEXT_MUTED if self._volumen == 0 else CYAN
        self._ico_vol.setPixmap(svg_pixmap(ico, col, 13))
        self._lbl_vol.setText(f"{self._volumen}%")

    def set_perfil(self, texto: str, en_juego: bool) -> None:
        limpio = texto.replace("🎮 ", "").replace("⚙️ ", "")
        self.lbl_perfil.set_estado(limpio, SUCCESS if en_juego else ACCENT_BRIGHT)
        self.orbe.set_modo_juego(en_juego)
        self.onda.set_modo_juego(en_juego)

    def set_emocion_orbe(self, emocion: str, color: str = "") -> None:
        self.orbe.set_emocion(emocion, color)
        if color and color.startswith("#"):
            self._acento_borde = QColor(color)
            self.update()

    def set_voz_activa(self, activa: bool, grabando: bool = False) -> None:
        self.onda.set_estado(activa, grabando)
        if grabando:
            self.orbe.set_emocion("escuchando")
            self._acento_borde = QColor(DANGER)
        elif activa:
            self.orbe.set_emocion("generando")
            self._acento_borde = QColor(SUCCESS)
        else:
            self.orbe.set_emocion("serena")
            self._acento_borde = QColor(ACCENT)
        self.update()

    def set_status(self, texto: str, color: str = TEXT_SECONDARY) -> None:
        self.status_label.setText(texto)
        self.status_label.setStyleSheet(
            f"color: {color}; font-size: 12px; font-weight: 500; border: none; background: transparent;"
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
        self.update()

    # --- API puente compatible con OverlayLocal -------------------------------
    def geometry(self, spec: str | None = None) -> Any:
        if spec is None:
            return super().geometry()
        m = _GEOM_RE.match(str(spec).strip())
        if m:
            w, h, x, y = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
            self.setGeometry(x, y, w, h)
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

    def destroy(self) -> None:
        self.close()
        self.deleteLater()
