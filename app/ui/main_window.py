"""Ventana principal nativa de Atenea (PySide6, Obsidian Cyber-Arcane).

Mantiene exactamente la misma API pública que usaba ``app/desktop_app.py``:
``VentanaAtenea(token, al_salir=..., al_cerrar=...)``, ``mainloop()``,
``mostrar()``, ``ocultar()`` y ``minimizar()``.
"""
from __future__ import annotations

import os
import sys
import threading
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.ui.api_client import RAIZ, ApiLocal
from app.ui.chat_view import VistaChat
from app.ui.config_panel import PERFILES_CEREBRO, PanelConfiguracion
from app.ui.dispositivos_view import VistaDispositivos
from app.ui.icons import svg_icon, svg_pixmap
from app.ui.orb_widget import AteneaOrbWidget, ModoEsferaDialog, SplashAtenea
from app.ui.react_bits_qt import GlidingNavIndicator, VoicePillBadge
from app.ui.theme import (
    ACCENT_BRIGHT,
    BG_BASE,
    CYAN,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    construir_qss,
)
from app.ui.views_panel import (
    VistaIntegraciones,
    VistaNotas,
    VistaOBS,
    VistaRecordatorios,
    VistaRutinas,
)
from app.ui.widgets import (
    AnimatedStackedWidget,
    ConfirmModal,
    PillBadge,
    PuenteHilos,
    SpotlightCard,
    ToastManager,
)

_SECCIONES: tuple[tuple[str, str], ...] = (
    ("Chat", "chat"),
    ("Overlays/OBS", "obs"),
    ("Dispositivos", "devices"),
    ("Recordatorios", "recordatorios"),
    ("Configuración", "configuracion"),
)


def _asegurar_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        os.environ.setdefault(
            "QTWEBENGINE_CHROMIUM_FLAGS",
            "--ignore-gpu-blocklist --enable-webgl --use-gl=angle --use-angle=d3d11 --no-sandbox",
        )
        try:
            from PySide6.QtCore import QCoreApplication

            QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
            import PySide6.QtWebEngineWidgets  # noqa: F401
        except Exception:
            pass
        app = QApplication(sys.argv if sys.argv else ["Atenea"])
    app.setStyle("Fusion")
    app.setApplicationName("Atenea")
    icono = RAIZ / "app" / "assets" / "icon-atenea.ico"
    if icono.exists():
        app.setWindowIcon(QIcon(str(icono)))
    app.setStyleSheet(construir_qss())
    return app


class _AteneaMainWindow(QMainWindow):
    def __init__(self, controlador: VentanaAtenea) -> None:
        super().__init__()
        self._ctrl = controlador
        self.setWindowTitle("Atenea")
        self.resize(1220, 820)
        self.setMinimumSize(940, 640)
        icono = RAIZ / "app" / "assets" / "icon-atenea.ico"
        if icono.exists():
            self.setWindowIcon(QIcon(str(icono)))

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._ctrl._cerrando_forzado:
            event.accept()
            return
        if self._ctrl._al_cerrar is not None:
            event.ignore()
            self._ctrl._al_cerrar()
            return
        super().closeEvent(event)


class VentanaAtenea:
    """Orquestador de la ventana nativa PySide6 de Atenea."""

    def __init__(
        self,
        token: str,
        al_salir: Callable[[], None] | None = None,
        al_cerrar: Callable[[], None] | None = None,
        *,
        mostrar_splash: bool = True,
    ) -> None:
        self.app = _asegurar_qapp()
        self.api = ApiLocal(token)
        self._al_salir = al_salir
        self._al_cerrar = al_cerrar
        self._cerrando_forzado = False

        self.root = _AteneaMainWindow(self)
        self._puente = PuenteHilos(self.root)
        # La API corre en otro proceso sin Qt: recogemos aqui sus peticiones
        # de visor 3D y las abrimos en el hilo de la interfaz.
        from app.ui.visor_3d import iniciar_sondeo_solicitudes

        iniciar_sondeo_solicitudes()
        self._toast_mgr = ToastManager(self.root)

        self._sidebar_colapsado = False
        self._sondeando = False
        self._ciclo_estado = 0
        self._version_orbe: Any = None
        self._restante_orbe = 0
        self._atajo_mic_actual = ""
        self._shortcut_mic: QShortcut | None = None
        self._esfera: ModoEsferaDialog | None = None
        self._avatar_flotante: QDialog | None = None
        self._splash: SplashAtenea | None = None
        self._modo_juego_activo = False
        self._vistas_construidas: dict[str, QWidget] = {}
        self._nav_btns: dict[str, QPushButton] = {}

        self._construir_ui()

        self._shortcut_esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self.root)
        self._shortcut_esc.activated.connect(self._al_escape)

        self._timer_estado = QTimer(self.root)
        self._timer_estado.setInterval(550)
        self._timer_estado.timeout.connect(self._consultar_estado)
        self._timer_estado.start()

        self.vista_chat.cargar_chats()

        if mostrar_splash and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            self.root.hide()
            QTimer.singleShot(0, self._mostrar_splash)
        elif mostrar_splash:
            # En pruebas offscreen también arrancamos el ciclo de splash para verificar estado_carga.
            self.root.hide()
            QTimer.singleShot(0, self._mostrar_splash)
        else:
            self.root.show()

    def _en_hilo(self, fn: Callable[[], None], nombre: str) -> None:
        threading.Thread(target=fn, daemon=True, name=nombre).start()

    def _toast(self, texto: str, nivel: str = "info") -> None:
        self._toast_mgr.mostrar(texto, nivel)

    def _construir_ui(self) -> None:
        central = QWidget()
        central.setStyleSheet(f"background-color: {BG_BASE};")
        self.root.setCentralWidget(central)
        raiz = QHBoxLayout(central)
        raiz.setContentsMargins(0, 0, 0, 0)
        raiz.setSpacing(0)

        # ---- Sidebar izquierdo colapsable ----
        self.sidebar = QWidget()
        self.sidebar.setObjectName("SidebarRoot")
        self.sidebar.setFixedWidth(226)
        sb_lay = QVBoxLayout(self.sidebar)
        sb_lay.setContentsMargins(12, 14, 12, 14)
        sb_lay.setSpacing(8)

        # Marca + botón colapsar (estilo Linear: limpio, sin ruido)
        brand_row = QHBoxLayout()
        brand_row.setSpacing(9)
        self._lbl_logo = QLabel()
        self._lbl_logo.setPixmap(svg_pixmap("atenea", ACCENT_BRIGHT, 24))
        self._lbl_logo.setStyleSheet("background: transparent;")
        self._lbl_brand = QLabel("Atenea")
        self._lbl_brand.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 15.5px; font-weight: 700; letter-spacing: -0.3px; background: transparent;"
        )
        btn_col = QPushButton()
        btn_col.setProperty("variant", "ghost")
        btn_col.setIcon(svg_icon("menu_collapse", TEXT_SECONDARY, 15))
        btn_col.setToolTip("Colapsar o expandir barra lateral")
        btn_col.setFixedSize(28, 28)
        btn_col.clicked.connect(self._alternar_sidebar)
        brand_row.addWidget(self._lbl_logo)
        brand_row.addWidget(self._lbl_brand, 1)
        brand_row.addWidget(btn_col)
        sb_lay.addLayout(brand_row)
        sb_lay.addSpacing(10)

        # Botones de navegación (7 secciones)
        for nombre, icono in _SECCIONES:
            b = QPushButton(nombre)
            b.setProperty("variant", "nav")
            b.setProperty("active", nombre == "Chat")
            b.setIcon(svg_icon(icono, TEXT_PRIMARY if nombre == "Chat" else TEXT_SECONDARY, 17))
            b.clicked.connect(lambda _=False, n=nombre: self.seleccionar_seccion(n))
            sb_lay.addWidget(b)
            self._nav_btns[nombre] = b

        sb_lay.addStretch(1)

        # Tarjeta Usuario con efecto SpotlightCard (React Bits)
        self.card_usuario = SpotlightCard(ACCENT_BRIGHT, radius=12)
        cu_lay = QHBoxLayout(self.card_usuario)
        cu_lay.setContentsMargins(11, 9, 11, 9)
        cu_lay.setSpacing(9)
        cu_lay.setAlignment(Qt.AlignVCenter)
        u_ico = QLabel()
        u_ico.setPixmap(svg_pixmap("user", TEXT_SECONDARY, 17))
        u_ico.setStyleSheet("background: transparent;")
        u_col = QVBoxLayout()
        u_col.setSpacing(1)
        u_nom = QLabel("Israel")
        u_nom.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 12.5px; font-weight: 600; background: transparent;")
        u_sub = QLabel("Workspace local")
        u_sub.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11px; background: transparent;")
        u_col.addWidget(u_nom)
        u_col.addWidget(u_sub)
        cu_lay.addWidget(u_ico)
        cu_lay.addLayout(u_col, 1)
        sb_lay.addWidget(self.card_usuario)

        self._nav_indicator = GlidingNavIndicator(self.sidebar)
        QTimer.singleShot(
            60,
            lambda: self._nav_indicator.mover_a(self._nav_btns.get("Chat"), animado=False),
        )

        raiz.addWidget(self.sidebar)

        # ---- Columna principal derecha (Topbar + Stack) ----
        derecha = QWidget()
        der_lay = QVBoxLayout(derecha)
        der_lay.setContentsMargins(0, 0, 0, 0)
        der_lay.setSpacing(0)

        topbar = QWidget()
        topbar.setObjectName("TopbarRoot")
        topbar.setFixedHeight(52)
        tb_lay = QHBoxLayout(topbar)
        tb_lay.setContentsMargins(18, 6, 16, 6)
        tb_lay.setSpacing(10)

        self.orbe_top = AteneaOrbWidget(34, interactivo=True, mostrar_particulas=False)
        self.orbe_top.setToolTip("Click: Avatar 2D de Atenea · Clic derecho: cambiar emoción")
        self.orbe_top.clicked.connect(self._alternar_esfera)
        self.orbe_top.color_cambiado.connect(self._cambiar_color_orbe_manual)
        tb_lay.addWidget(self.orbe_top)

        self._lbl_seccion_top = QLabel("Chat")
        self._lbl_seccion_top.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 13.5px; font-weight: 600; letter-spacing: -0.2px; background: transparent;"
        )
        tb_lay.addWidget(self._lbl_seccion_top)

        self.pill_emocion = VoicePillBadge("Serena", CYAN)
        tb_lay.addWidget(self.pill_emocion)
        tb_lay.addStretch(1)

        self.combo_modo_top = QComboBox()
        self.combo_modo_top.addItems(["Normal", "Modo Juego", "Razonamiento Máximo"])
        self.combo_modo_top.setToolTip("Cambiar modo del cerebro Qwen4 (Normal / Modo Juego / Razonamiento Máximo)")
        self.combo_modo_top.setFixedHeight(30)
        self.combo_modo_top.setMinimumWidth(168)
        self.combo_modo_top.setStyleSheet(
            "QComboBox {"
            "  background: rgba(255, 255, 255, 0.05);"
            "  color: #E2E8F0;"
            "  border: 1px solid rgba(148, 163, 184, 0.22);"
            "  border-radius: 8px;"
            "  padding: 2px 10px;"
            "  font-size: 12px;"
            "  font-weight: 600;"
            "}"
            "QComboBox:hover { border-color: rgba(139, 92, 246, 0.65); }"
            "QComboBox::drop-down { border: none; width: 20px; }"
            "QComboBox QAbstractItemView {"
            "  background: #11131A;"
            "  color: #E2E8F0;"
            "  border: 1px solid rgba(148, 163, 184, 0.25);"
            "  selection-background-color: rgba(139, 92, 246, 0.35);"
            "}"
        )
        self.combo_modo_top.currentTextChanged.connect(self._cambiar_modo_desde_topbar)
        tb_lay.addWidget(self.combo_modo_top)

        btn_salir = QPushButton("Salir")
        btn_salir.setProperty("variant", "ghost")
        btn_salir.setIcon(svg_icon("power", TEXT_SECONDARY, 14))
        btn_salir.setToolTip("Cerrar Atenea definitivamente")
        btn_salir.clicked.connect(self._salir)

        tb_lay.addWidget(btn_salir)
        der_lay.addWidget(topbar)

        self.stack = AnimatedStackedWidget()
        self.vista_chat = VistaChat(self.api, self._puente, avisar=self._toast)
        self.vista_chat.estado_microfono.connect(self._al_estado_microfono)
        self.vista_chat.estado_generando.connect(self._al_estado_generando)
        self._vistas_construidas["Chat"] = self.vista_chat
        self.stack.addWidget(self.vista_chat)

        for nombre, _ico in _SECCIONES[1:]:
            placeholder = QWidget()
            self._vistas_construidas[nombre] = placeholder
            self.stack.addWidget(placeholder)

        der_lay.addWidget(self.stack, 1)
        raiz.addWidget(derecha, 1)

    def _alternar_sidebar(self) -> None:
        self._sidebar_colapsado = not self._sidebar_colapsado
        ancho_destino = 68 if self._sidebar_colapsado else 226
        self._lbl_brand.setVisible(not self._sidebar_colapsado)
        self.card_usuario.setVisible(not self._sidebar_colapsado)
        for nombre, btn in self._nav_btns.items():
            btn.setText("" if self._sidebar_colapsado else nombre)
            btn.setToolTip(nombre if self._sidebar_colapsado else "")

        anim = QPropertyAnimation(self.sidebar, b"minimumWidth", self.sidebar)
        anim2 = QPropertyAnimation(self.sidebar, b"maximumWidth", self.sidebar)
        for a in (anim, anim2):
            a.setDuration(170)
            a.setStartValue(self.sidebar.width())
            a.setEndValue(ancho_destino)
            a.setEasingCurve(QEasingCurve.Type.OutCubic)
            a.start()
        self._anim_sb = (anim, anim2)

    def seleccionar_seccion(self, nombre: str, subpestana: str | None = None) -> None:
        if nombre == "Integraciones":
            nombre = "Configuración"
            subpestana = subpestana or "Integraciones"
        widget = self._construir_vista_si_falta(nombre)
        if widget is None:
            return
        if hasattr(self, "_lbl_seccion_top"):
            self._lbl_seccion_top.setText(nombre)
        self.stack.setCurrentWidgetAnimated(widget)
        for k, b in self._nav_btns.items():
            activo = k == nombre
            b.setProperty("active", activo)
            ico_nombre = dict(_SECCIONES)[k]
            b.setIcon(svg_icon(ico_nombre, TEXT_PRIMARY if activo else TEXT_SECONDARY, 17))
            b.style().unpolish(b)
            b.style().polish(b)
        if hasattr(self, "_nav_indicator") and nombre in self._nav_btns:
            self._nav_indicator.mover_a(self._nav_btns[nombre], animado=not self._modo_juego_activo)

        if nombre == "Configuración" and isinstance(widget, PanelConfiguracion):
            if subpestana:
                widget.seleccionar_pestana(subpestana)
            widget.recargar()
        elif hasattr(widget, "recargar"):
            try:
                widget.recargar()  # type: ignore[attr-defined]
            except Exception:
                pass
        elif isinstance(widget, VistaNotas):
            widget.cargar_notas()

    def _construir_vista_si_falta(self, nombre: str) -> QWidget | None:
        actual = self._vistas_construidas.get(nombre)
        if actual is None:
            return None
        # Si ya no es un placeholder QWidget vacío, devolverla.
        if type(actual) is not QWidget:
            return actual

        nueva: QWidget
        if nombre == "Overlays/OBS":
            nueva = VistaOBS(self.api, self._puente, avisar=lambda t: self._toast(t, "info"))
        elif nombre == "Dispositivos":
            nueva = VistaDispositivos(self.api, self._puente, avisar=lambda t: self._toast(t, "info"))
        elif nombre == "Rutinas":
            nueva = VistaRutinas(self._enviar_desde_rutina)
        elif nombre == "Notas":
            nueva = VistaNotas(lambda t: self._toast(t, "info"))
        elif nombre == "Recordatorios":
            nueva = VistaRecordatorios(self.api, self._puente, avisar=lambda t: self._toast(t, "info"))
        elif nombre == "Integraciones":
            nueva = VistaIntegraciones(
                self.api,
                self._puente,
                abrir_config=lambda tab: self.seleccionar_seccion("Configuración", tab),
            )
        elif nombre == "Configuración":
            nueva = PanelConfiguracion(
                self.root,
                self.api,
                confirmar=lambda t, m, a: ConfirmModal.preguntar(self.root, t, m, a),
                avisar=lambda t: self._toast(t, "info"),
                enviar_chat=self._enviar_desde_rutina,
                salir_app=self._salir,
            )
        else:
            return actual

        idx = self.stack.indexOf(actual)
        self.stack.removeWidget(actual)
        actual.deleteLater()
        self.stack.insertWidget(idx, nueva)
        self._vistas_construidas[nombre] = nueva
        return nueva

    def _enviar_desde_rutina(self, texto: str) -> None:
        self.seleccionar_seccion("Chat")
        self.vista_chat.enviar_texto_directo(texto)

    # --- Splash de arranque ----------------------------------------------------
    def _mostrar_splash(self) -> None:
        splash = SplashAtenea(self.api)
        self._splash = splash
        splash.completado.connect(self._al_completar_splash)
        splash.show()
        self._sondear_carga()

    def _sondear_carga(self) -> None:
        def tarea() -> None:
            try:
                datos = self.api.estado_carga()
            except Exception:
                datos = {"porcentaje": 20, "mensaje": "Iniciando API y entorno de Atenea…"}
            self._puente.publicar(self._aplicar_carga, datos)

        self._en_hilo(tarea, "atenea-splash-carga")

    def _aplicar_carga(self, datos: dict[str, Any]) -> None:
        splash = self._splash
        if splash is None:
            return
        if splash.aplicar_estado(datos):
            splash.cerrar_suave()
        else:
            QTimer.singleShot(500, self._sondear_carga)

    def _al_completar_splash(self) -> None:
        self._splash = None
        self.root.show()
        self.root.raise_()
        self.root.activateWindow()
        self.vista_chat.entrada.setFocus()

    # --- Modo Esfera -----------------------------------------------------------
    def _abrir_avatar_flotante(self) -> None:
        from app.ui.avatar_view import VentanaAvatarFlotante

        if self._avatar_flotante is not None and self._avatar_flotante.isVisible():
            self._avatar_flotante.raise_()
            return
        flot = VentanaAvatarFlotante(self.root, al_regresar=self._alternar_esfera)
        flot.finished.connect(lambda _r: setattr(self, "_avatar_flotante", None))
        self._avatar_flotante = flot
        flot.show()
        flot.raise_()

    def _alternar_esfera(self) -> None:
        if self._avatar_flotante is not None and self._avatar_flotante.isVisible():
            self._avatar_flotante.close()
            self._avatar_flotante = None
        if self._esfera is not None and self._esfera.isVisible():
            self._esfera.close()
            self._esfera = None
            return

        prev_idx = self.stack.currentIndex()
        chat_idx = self.stack.indexOf(self.vista_chat)
        subpanel = getattr(self.vista_chat, "subpanel", None)
        subpanel_vis = subpanel.isVisible() if subpanel is not None else False
        placeholder = QWidget(self.stack)

        if chat_idx >= 0:
            self.stack.removeWidget(self.vista_chat)
            self.stack.insertWidget(chat_idx, placeholder)
        if subpanel is not None:
            subpanel.hide()

        def _restaurar_chat(widget: QWidget) -> None:
            idx = self.stack.indexOf(placeholder)
            if idx >= 0:
                self.stack.removeWidget(placeholder)
                placeholder.deleteLater()
                self.stack.insertWidget(idx, widget)
            else:
                self.stack.insertWidget(0, widget)
            if subpanel is not None:
                subpanel.setVisible(subpanel_vis)
            widget.show()
            if 0 <= prev_idx < self.stack.count():
                self.stack.setCurrentIndex(prev_idx)
            if not self.root.isVisible():
                self.root.show()
            self.root.raise_()
            self.root.activateWindow()

        dlg = ModoEsferaDialog(
            None,
            al_enviar=self.vista_chat.enviar_texto_directo,
            al_mic=self.vista_chat.alternar_microfono,
            chat_widget=self.vista_chat,
            al_cerrar_chat=_restaurar_chat,
            al_abrir_flotante=self._abrir_avatar_flotante,
        )
        if not self.root.windowIcon().isNull():
            dlg.setWindowIcon(self.root.windowIcon())
        dlg.orbe.color_cambiado.connect(self._cambiar_color_orbe_manual)
        dlg.finished.connect(lambda _r: setattr(self, "_esfera", None))
        self._esfera = dlg
        self.root.hide()
        dlg.showMaximized()

    def _cambiar_color_orbe_manual(self, emo: str) -> None:
        from core.estado_orbe import PALETA_ORBE

        if emo == "automatico":
            clave, color, etiqueta, dur = "serena", CYAN, "Serena", 0
        else:
            info = PALETA_ORBE.get(emo, {})
            clave = emo
            color = info.get("color", CYAN)
            etiqueta = info.get("etiqueta", emo.title())
            dur = 60
        self._restante_orbe = dur
        suf = f" · ⏱ {dur}s" if dur > 0 else ""
        self.pill_emocion.set_estado(f"{etiqueta}{suf}", color)
        self.orbe_top.set_emocion(clave, color)
        if self._esfera is not None and self._esfera.isVisible():
            self._esfera.actualizar_orbe(clave, color, etiqueta, dur)
        v_obs = self._vistas_construidas.get("Overlays/OBS")
        if v_obs is not None and hasattr(v_obs, "actualizar_orbe_preview"):
            try:
                v_obs.actualizar_orbe_preview(clave, color, False)  # type: ignore[attr-defined]
            except Exception:
                pass

        def tarea() -> None:
            try:
                est = self.api.actualizar_orbe(emocion=emo, duracion=dur)
                if isinstance(est, dict):
                    self._puente.publicar(self._aplicar_estado, est, {}, None)
            except Exception:
                pass

        self._en_hilo(tarea, "atenea-orbe-color")

    def _al_estado_microfono(self, grabando: bool, rms: float) -> None:
        self.orbe_top.set_audio_level(rms if grabando else 0.0)
        self.orbe_top.set_escuchando(grabando)
        if self._esfera is not None and self._esfera.isVisible():
            self._esfera.orbe.set_audio_level(rms if grabando else 0.0)
            self._esfera.orbe.set_escuchando(grabando)
            self._esfera.marcar_grabando(grabando)

    def _al_estado_generando(self, generando: bool) -> None:
        if generando:
            if self._restante_orbe <= 0:
                self.orbe_top.set_emocion("generando")
                self.pill_emocion.set_estado("Pensando…", ACCENT_BRIGHT)
        else:
            self._consultar_estado()

    # --- Sondeo periódico (Orbe / Modelo / Voz / Modo Juego) -------------------
    def _consultar_estado(self) -> None:
        if self._sondeando:
            return
        self._sondeando = True
        consultar_cfg = (self._ciclo_estado % 8 == 0)
        self._ciclo_estado += 1

        def tarea() -> None:
            orbe: dict[str, Any] = {}
            modelo: dict[str, Any] = {}
            voz: dict[str, Any] | None = None
            try:
                orbe = self.api.orbe_estado()
            except Exception:
                pass
            try:
                modelo = self.api.estado_modelo()
            except Exception:
                pass
            if consultar_cfg:
                try:
                    cfg = self.api.configuracion()
                    v = cfg.get("voz") or {}
                    if isinstance(v, dict) and isinstance(v.get("voz"), dict):
                        v = v["voz"]
                    if isinstance(v, dict):
                        voz = v
                except Exception:
                    pass
            self._puente.publicar(self._aplicar_estado, orbe, modelo, voz)

        self._en_hilo(tarea, "atenea-estado-ui")

    def _aplicar_estado(
        self,
        orbe: dict[str, Any],
        modelo: dict[str, Any],
        voz: dict[str, Any] | None,
    ) -> None:
        self._sondeando = False
        if not orbe:
            self.pill_emocion.set_estado("Orbe: sin conexión", TEXT_MUTED)
        else:
            clave = str(orbe.get("emocion") or "serena")
            etiqueta = str(orbe.get("etiqueta") or clave.title())
            color = str(orbe.get("color") or CYAN)
            version = orbe.get("version")
            duracion = int(orbe.get("duracion") or 0)
            if version != self._version_orbe:
                self._version_orbe = version
                self._restante_orbe = duracion
            elif self._restante_orbe > 0:
                self._restante_orbe = max(0, self._restante_orbe - 1)
            suf = f" · ⏱ {self._restante_orbe}s" if self._restante_orbe > 0 else ""
            self.pill_emocion.set_estado(f"{etiqueta}{suf}", color)
            hablando = bool(orbe.get("hablando", False))
            fijado = bool(orbe.get("fijado", False))
            self.orbe_top.set_hablando(hablando)
            if not self.vista_chat._enviando or fijado:
                self.orbe_top.set_emocion(clave, color)
            if self._esfera is not None and self._esfera.isVisible():
                self._esfera.orbe.set_hablando(hablando)
                self._esfera.actualizar_orbe(clave, color, etiqueta, self._restante_orbe)
            v_obs = self._vistas_construidas.get("Overlays/OBS")
            if v_obs is not None and hasattr(v_obs, "actualizar_orbe_preview"):
                try:
                    v_obs.actualizar_orbe_preview(clave, color, hablando)  # type: ignore[attr-defined]
                except Exception:
                    pass

        if modelo:
            perfil = str(modelo.get("perfil") or "trabajo")
            perfil_nombre = str(modelo.get("perfil_nombre") or ("Modo Juego" if perfil == "juego" else perfil.title()))
            en_juego = bool(modelo.get("modo_juego", False)) or perfil == "juego"
            servidor_listo = bool(modelo.get("servidor_listo", True))
            self._sincronizar_combo_modo(perfil_nombre, en_juego)
            clave_modo = f"{perfil_nombre}|{int(en_juego)}"
            prev_clave = getattr(self, "_ultimo_modo_clave", None)
            if prev_clave is None:
                self._ultimo_modo_clave = clave_modo
            elif clave_modo != prev_clave:
                self._ultimo_modo_clave = clave_modo
                etiqueta_modo = "Modo Juego" if en_juego else perfil_nombre
                modal = getattr(self, "_modal_cambio_modo", None)
                if modal is None:
                    from app.ui.orb_widget import ModalCambioModoQt

                    modal = ModalCambioModoQt(self.root)
                    self._modal_cambio_modo = modal
                modal.iniciar(etiqueta_modo, "Sincronizando motor local con el nuevo modo…")
                if servidor_listo:
                    QTimer.singleShot(550, lambda m=modal, e=etiqueta_modo: m.marcar_lista(e))
            elif getattr(self, "_modal_cambio_modo", None) is not None and self._modal_cambio_modo.isVisible():
                if servidor_listo and not getattr(self._modal_cambio_modo, "_finalizado", False):
                    etiqueta_modo = "Modo Juego" if en_juego else perfil_nombre
                    self._modal_cambio_modo.marcar_lista(etiqueta_modo)
            if en_juego != self._modo_juego_activo:
                self._modo_juego_activo = en_juego
                self.orbe_top.set_modo_juego(en_juego)
                self.stack.animaciones_activas = not en_juego
                if hasattr(self.vista_chat, "set_animaciones_activas"):
                    self.vista_chat.set_animaciones_activas(not en_juego)
                if self._esfera is not None:
                    self._esfera.orbe.set_modo_juego(en_juego)

        if isinstance(voz, dict) and voz:
            tecla = str(voz.get("push_to_talk_tecla") or "ctrl+space")
            if tecla != self._atajo_mic_actual:
                self._atajo_mic_actual = tecla
                self._enlazar_atajo_mic(tecla)

    def _sincronizar_combo_modo(self, perfil_nombre: str, en_juego: bool) -> None:
        combo = getattr(self, "combo_modo_top", None)
        if combo is None or getattr(self, "_cambiando_modo_top", False):
            return
        low = str(perfil_nombre or "").strip().lower()
        if "razonamiento" in low:
            objetivo = "Razonamiento Máximo"
        elif en_juego or "juego" in low:
            objetivo = "Modo Juego"
        else:
            objetivo = "Normal"
        if combo.currentText() != objetivo:
            combo.blockSignals(True)
            combo.setCurrentText(objetivo)
            combo.blockSignals(False)

    def _cambiar_modo_desde_topbar(self, nombre_modo: str) -> None:
        preset_base = PERFILES_CEREBRO.get(nombre_modo)
        if not preset_base or getattr(self, "_cambiando_modo_top", False):
            return
        self._cambiando_modo_top = True

        modal = getattr(self, "_modal_cambio_modo", None)
        if modal is None:
            from app.ui.orb_widget import ModalCambioModoQt

            modal = ModalCambioModoQt(self.root)
            self._modal_cambio_modo = modal
        modal.iniciar(nombre_modo, f"Aplicando {nombre_modo} al motor local…")

        def tarea() -> None:
            import time

            try:
                # Cargar primero la versión personalizada guardada del modo para NO perder cambios del usuario
                preset = dict(preset_base)
                try:
                    cfg_srv = self.api.configuracion()
                    guardados = (cfg_srv or {}).get("perfiles_cerebro")
                    if isinstance(guardados, dict) and isinstance(guardados.get(nombre_modo), dict):
                        preset.update(guardados[nombre_modo])
                except Exception:
                    pass
                datos = dict(preset)
                datos["perfil"] = nombre_modo
                datos["confirmar"] = True

                resp = self.api.guardar_configuracion("cerebro", datos)
                if not resp.get("servidor_listo") and hasattr(self.api, "estado_carga"):
                    self._puente.publicar(
                        modal.actualizar_progreso,
                        55,
                        "Reiniciando motor local para aplicar el nuevo modo…",
                    )
                    for _ in range(90):
                        try:
                            est = self.api.estado_carga()
                            pct = int(est.get("porcentaje") or 60)
                            det = str(est.get("mensaje") or "Preparando modelo local…")
                            if est.get("listo"):
                                break
                            self._puente.publicar(modal.actualizar_progreso, max(55, min(95, pct)), det)
                        except Exception:
                            pass
                        time.sleep(0.4)
                extra = " (solo chat, voz pausada)" if nombre_modo == "Razonamiento Máximo" else ""
                self._puente.publicar(modal.marcar_lista, nombre_modo)
                self._puente.publicar(self._toast, f"{nombre_modo} activado{extra}")
                v_cfg = self._vistas_construidas.get("Configuración")
                if v_cfg is not None and hasattr(v_cfg, "recargar"):
                    self._puente.publicar(v_cfg.recargar)
            except Exception as exc:
                self._puente.publicar(modal.marcar_error, str(exc))
                self._puente.publicar(self._toast, f"No pude cambiar a {nombre_modo}: {exc}")
            finally:
                self._cambiando_modo_top = False

        threading.Thread(target=tarea, daemon=True, name="atenea-modo-topbar").start()

    def _enlazar_atajo_mic(self, tecla: str) -> None:
        if self._shortcut_mic is not None:
            try:
                self._shortcut_mic.setEnabled(False)
                self._shortcut_mic.deleteLater()
            except Exception:
                pass
            self._shortcut_mic = None
        seq = QKeySequence(tecla.replace(" ", "+"))
        if seq.isEmpty():
            return
        sc = QShortcut(seq, self.root)
        sc.activated.connect(self.vista_chat.alternar_microfono)
        self._shortcut_mic = sc

    def _al_escape(self) -> None:
        if self._esfera is not None and self._esfera.isVisible():
            self._esfera.close()
        elif self.vista_chat.salir_modo_seleccion():
            return

    # --- Ciclo de vida compatible con desktop_app.py ----------------------------
    def mainloop(self) -> None:
        self.app.exec()

    def mostrar(self) -> None:
        self._puente.publicar(self._mostrar_sync)

    def _mostrar_sync(self) -> None:
        if self._esfera is not None:
            if self._esfera.isMinimized():
                self._esfera.showMaximized()
            else:
                self._esfera.show()
            self._esfera.raise_()
            self._esfera.activateWindow()
            return
        estado = self.root.windowState()
        if estado & Qt.WindowState.WindowMinimized:
            self.root.setWindowState(
                (estado & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive
            )
        self.root.show()
        self.root.showNormal()
        self.root.raise_()
        self.root.activateWindow()
        if sys.platform == "win32":
            try:
                import ctypes

                hwnd = int(self.root.winId())
                user32 = ctypes.windll.user32
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                user32.BringWindowToTop(hwnd)
                user32.SetForegroundWindow(hwnd)
            except Exception:
                pass

    def ocultar(self) -> None:
        self._puente.publicar(self.root.hide)

    def minimizar(self) -> None:
        self._puente.publicar(self.root.showMinimized)

    def _salir(self) -> None:
        self._cerrando_forzado = True
        if self._al_salir is not None:
            self._al_salir()
        else:
            self.root.close()
            self.app.quit()
