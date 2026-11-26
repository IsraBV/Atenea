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
from app.ui.config_panel import PanelConfiguracion
from app.ui.icons import svg_icon, svg_pixmap
from app.ui.orb_widget import AteneaOrbWidget, ModoEsferaDialog, SplashAtenea
from app.ui.theme import (
    ACCENT_BRIGHT,
    BG_BASE,
    CYAN,
    DANGER,
    SUCCESS,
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
    ToastManager,
)

_SECCIONES: tuple[tuple[str, str], ...] = (
    ("Chat", "chat"),
    ("Overlays/OBS", "obs"),
    ("Rutinas", "rutinas"),
    ("Notas", "notas"),
    ("Recordatorios", "recordatorios"),
    ("Integraciones", "integraciones"),
    ("Configuración", "configuracion"),
)


def _asegurar_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv if sys.argv else ["Atenea"])
    app.setStyle("Fusion")
    app.setApplicationName("Atenea")
    icono = RAIZ / "api" / "panel" / "icon-atenea.ico"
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
        icono = RAIZ / "api" / "panel" / "icon-atenea.ico"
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
        self._toast_mgr = ToastManager(self.root)

        self._sidebar_colapsado = False
        self._sondeando = False
        self._ciclo_estado = 0
        self._version_orbe: Any = None
        self._restante_orbe = 0
        self._atajo_mic_actual = ""
        self._shortcut_mic: QShortcut | None = None
        self._esfera: ModoEsferaDialog | None = None
        self._splash: SplashAtenea | None = None
        self._modo_juego_activo = False
        self._vistas_construidas: dict[str, QWidget] = {}
        self._nav_btns: dict[str, QPushButton] = {}

        self._construir_ui()

        self._shortcut_esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self.root)
        self._shortcut_esc.activated.connect(self._al_escape)

        self._timer_estado = QTimer(self.root)
        self._timer_estado.setInterval(1400)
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

        # Marca + botón colapsar
        brand_row = QHBoxLayout()
        brand_row.setSpacing(8)
        self._lbl_logo = QLabel()
        self._lbl_logo.setPixmap(svg_pixmap("atenea", ACCENT_BRIGHT, 26))
        self._lbl_logo.setStyleSheet("background: transparent;")
        self._lbl_brand = QLabel("ATENEA")
        self._lbl_brand.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 15px; font-weight: 800; letter-spacing: 2px; background: transparent;"
        )
        btn_col = QPushButton()
        btn_col.setProperty("variant", "ghost")
        btn_col.setIcon(svg_icon("menu_collapse", TEXT_SECONDARY, 16))
        btn_col.setToolTip("Colapsar o expandir barra lateral")
        btn_col.setFixedSize(30, 30)
        btn_col.clicked.connect(self._alternar_sidebar)
        brand_row.addWidget(self._lbl_logo)
        brand_row.addWidget(self._lbl_brand, 1)
        brand_row.addWidget(btn_col)
        sb_lay.addLayout(brand_row)
        sb_lay.addSpacing(8)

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

        # Tarjeta Modelo
        self.card_modelo = QFrame()
        self.card_modelo.setObjectName("CardElevated")
        cm_lay = QVBoxLayout(self.card_modelo)
        cm_lay.setContentsMargins(12, 10, 12, 10)
        cm_lay.setSpacing(4)
        cm_top = QHBoxLayout()
        self._dot_modelo = QLabel("●")
        self._dot_modelo.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 9px; background: transparent;")
        self._lbl_modelo_card = QLabel("Modelo: …")
        self._lbl_modelo_card.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 12px; font-weight: 600; background: transparent;")
        cm_top.addWidget(self._dot_modelo)
        cm_top.addWidget(self._lbl_modelo_card, 1)
        self._lbl_perfil_card = QLabel("Perfil: trabajo")
        self._lbl_perfil_card.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11px; background: transparent;")
        cm_lay.addLayout(cm_top)
        cm_lay.addWidget(self._lbl_perfil_card)
        sb_lay.addWidget(self.card_modelo)

        # Tarjeta Usuario
        self.card_usuario = QFrame()
        self.card_usuario.setObjectName("Card")
        cu_lay = QHBoxLayout(self.card_usuario)
        cu_lay.setContentsMargins(12, 9, 12, 9)
        cu_lay.setSpacing(8)
        u_ico = QLabel()
        u_ico.setPixmap(svg_pixmap("user", CYAN, 18))
        u_ico.setStyleSheet("background: transparent;")
        u_col = QVBoxLayout()
        u_col.setSpacing(0)
        u_nom = QLabel("Israel")
        u_nom.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 12.5px; font-weight: 600; background: transparent;")
        u_sub = QLabel("Local · 127.0.0.1")
        u_sub.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 10.5px; background: transparent;")
        u_col.addWidget(u_nom)
        u_col.addWidget(u_sub)
        cu_lay.addWidget(u_ico)
        cu_lay.addLayout(u_col, 1)
        sb_lay.addWidget(self.card_usuario)

        raiz.addWidget(self.sidebar)

        # ---- Columna principal derecha (Topbar + Stack) ----
        derecha = QWidget()
        der_lay = QVBoxLayout(derecha)
        der_lay.setContentsMargins(0, 0, 0, 0)
        der_lay.setSpacing(0)

        topbar = QWidget()
        topbar.setObjectName("TopbarRoot")
        topbar.setFixedHeight(56)
        tb_lay = QHBoxLayout(topbar)
        tb_lay.setContentsMargins(16, 6, 16, 6)
        tb_lay.setSpacing(10)

        self.orbe_top = AteneaOrbWidget(36, interactivo=True, mostrar_particulas=False)
        self.orbe_top.setToolTip("Abrir Modo Esfera")
        self.orbe_top.clicked.connect(self._alternar_esfera)
        tb_lay.addWidget(self.orbe_top)

        self.pill_emocion = PillBadge("Serena", CYAN)
        self.pill_modelo = PillBadge("Modelo: …", TEXT_MUTED)
        self.pill_voz = PillBadge("Voz: STT+TTS+Dock", ACCENT_BRIGHT)
        tb_lay.addWidget(self.pill_emocion)
        tb_lay.addWidget(self.pill_modelo)
        tb_lay.addWidget(self.pill_voz)
        tb_lay.addStretch(1)

        btn_esfera = QPushButton("Esfera")
        btn_esfera.setIcon(svg_icon("sphere", CYAN, 15))
        btn_esfera.setToolTip("Modo Esfera a pantalla completa (Escape para salir)")
        btn_esfera.clicked.connect(self._alternar_esfera)

        btn_cfg = QPushButton("Config")
        btn_cfg.setIcon(svg_icon("configuracion", TEXT_PRIMARY, 15))
        btn_cfg.clicked.connect(lambda: self.seleccionar_seccion("Configuración"))

        btn_salir = QPushButton("Salir")
        btn_salir.setProperty("variant", "danger")
        btn_salir.setIcon(svg_icon("power", "#FFFFFF", 14))
        btn_salir.setToolTip("Cerrar Atenea definitivamente")
        btn_salir.clicked.connect(self._salir)

        tb_lay.addWidget(btn_esfera)
        tb_lay.addWidget(btn_cfg)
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
        self.card_modelo.setVisible(not self._sidebar_colapsado)
        self.card_usuario.setVisible(not self._sidebar_colapsado)
        for nombre, btn in self._nav_btns.items():
            btn.setText("" if self._sidebar_colapsado else nombre)
            btn.setToolTip(nombre if self._sidebar_colapsado else "")

        if self._modo_juego_activo:
            self.sidebar.setFixedWidth(ancho_destino)
            return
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
        widget = self._construir_vista_si_falta(nombre)
        if widget is None:
            return
        self.stack.setCurrentWidgetAnimated(widget)
        for k, b in self._nav_btns.items():
            activo = k == nombre
            b.setProperty("active", activo)
            ico_nombre = dict(_SECCIONES)[k]
            b.setIcon(svg_icon(ico_nombre, TEXT_PRIMARY if activo else TEXT_SECONDARY, 17))
            b.style().unpolish(b)
            b.style().polish(b)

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
        elif nombre == "Rutinas":
            nueva = VistaRutinas(self._enviar_desde_rutina)
        elif nombre == "Notas":
            nueva = VistaNotas(lambda t: self._toast(t, "info"))
        elif nombre == "Recordatorios":
            nueva = VistaRecordatorios()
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
    def _alternar_esfera(self) -> None:
        if self._esfera is not None and self._esfera.isVisible():
            self._esfera.close()
            self._esfera = None
            return
        dlg = ModoEsferaDialog(
            self.root,
            al_enviar=self.vista_chat.enviar_texto_directo,
            al_mic=self.vista_chat.alternar_microfono,
        )
        dlg.finished.connect(lambda _r: setattr(self, "_esfera", None))
        self._esfera = dlg
        dlg.showFullScreen()

    def _al_estado_microfono(self, grabando: bool, rms: float) -> None:
        self.orbe_top.set_audio_level(rms if grabando else 0.0)
        if grabando:
            self.orbe_top.set_emocion("escuchando")
        if self._esfera is not None and self._esfera.isVisible():
            self._esfera.orbe.set_audio_level(rms if grabando else 0.0)
            self._esfera.marcar_grabando(grabando)

    def _al_estado_generando(self, generando: bool) -> None:
        if generando:
            self.orbe_top.set_emocion("generando")
            self.pill_emocion.set_estado("Pensando…", ACCENT_BRIGHT)

    # --- Sondeo periódico (Orbe / Modelo / Voz / Modo Juego) -------------------
    def _consultar_estado(self) -> None:
        if self._sondeando:
            return
        self._sondeando = True
        consultar_cfg = (self._ciclo_estado % 4 == 0)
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
            if not self.vista_chat._enviando and not self.vista_chat._grabando:
                self.orbe_top.set_emocion(clave, color)
            if self._esfera is not None and self._esfera.isVisible():
                self._esfera.actualizar_orbe(clave, color, etiqueta, self._restante_orbe)

        if modelo:
            listo = bool(modelo.get("servidor_ok"))
            perfil = str(modelo.get("perfil") or "trabajo")
            en_juego = bool(modelo.get("modo_juego", False)) or perfil == "juego"
            color_mod = SUCCESS if listo else DANGER
            txt_mod = f"{'Listo' if listo else 'Offline'} · {perfil}"
            self.pill_modelo.set_estado(f"Modelo: {txt_mod}", color_mod)
            self._dot_modelo.setStyleSheet(f"color: {color_mod}; font-size: 9px; background: transparent;")
            self._lbl_modelo_card.setText(f"Modelo: {'Listo' if listo else 'Offline'}")
            self._lbl_perfil_card.setText(f"Perfil: {perfil}" + (" (Modo Juego)" if en_juego else ""))
            if en_juego != self._modo_juego_activo:
                self._modo_juego_activo = en_juego
                self.orbe_top.set_modo_juego(en_juego)
                self.stack.animaciones_activas = not en_juego
                if self._esfera is not None:
                    self._esfera.orbe.set_modo_juego(en_juego)

        if isinstance(voz, dict) and voz:
            stt = bool(voz.get("stt_habilitado", True))
            tts = bool(voz.get("tts_habilitado", True))
            tecla = str(voz.get("push_to_talk_tecla") or "ctrl+space")
            self.pill_voz.set_estado(
                f"Voz: {'STT' if stt else '—'}+{'TTS' if tts else '—'}+Dock",
                ACCENT_BRIGHT if (stt or tts) else TEXT_MUTED,
            )
            if tecla != self._atajo_mic_actual:
                self._atajo_mic_actual = tecla
                self._enlazar_atajo_mic(tecla)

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
        self.root.showNormal()
        self.root.raise_()
        self.root.activateWindow()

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
