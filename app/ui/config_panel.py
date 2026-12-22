"""Panel de configuración nativo de Atenea (PySide6, 7 pestañas).

Todas las escrituras pasan por ``POST /configuracion/{seccion}`` con
``confirmar=True``. Nunca escribe archivos TOML desde la GUI ni abre navegadores.
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.ui.icons import svg_icon
from app.ui.theme import (
    ACCENT,
    ACCENT_BRIGHT,
    BG_BASE,
    BG_ELEVATED,
    BG_SURFACE,
    BORDER_SUBTLE,
    CYAN,
    DANGER,
    SUCCESS,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
)
from app.ui.react_bits_qt import AuroraHeroCanvas, VoicePillBadge
from app.ui.widgets import (
    AnimatedStackedWidget,
    PillBadge,
    PuenteHilos,
    SpotlightCard,
    ToggleSwitch,
    etiqueta_seccion,
)

CEREBRO_CAMPOS: tuple[tuple[str, str, Any], ...] = (
    ("temperatura", "Temperatura", 0.70),
    ("top_p", "Top_p", 0.80),
    ("top_k", "Top_k", 20),
    ("min_p", "Min_p", 0.0),
    ("typical_p", "Typical_p", 1.0),
    ("presence_penalty", "Presence penalty", 1.5),
    ("frequency_penalty", "Frequency penalty", 0.0),
    ("repeat_penalty", "Repeat penalty", 1.0),
    ("repeat_last_n", "Repeat last N", 64),
    ("dynatemp_range", "Dynatemp range", 0.0),
    ("dry_multiplier", "DRY multiplier", 0.0),
    ("seed", "Seed", -1),
    ("thinking_habilitado", "Thinking activo", False),
    ("thinking_en_voz", "Thinking en voz", False),
    ("reasoning_budget", "Budget de razonamiento", 0),
    ("max_tokens", "Máx. tokens texto", 3500),
    ("max_tokens_voz", "Máx. tokens voz", 512),
    ("max_historial", "Turnos de historial", 12),
    ("timeout_segundos", "Timeout (s)", 120.0),
    ("cpu_moe", "CPU-MoE", True),
    ("n_cpu_moe", "Threads CPU-MoE", 0),
    ("moe_cache_mib", "Caché MoE (MiB)", 0),
    ("ngl", "Capas en GPU (ngl)", 99),
    ("mmproj_offload", "mmproj en GPU", False),
    ("kv_offload", "K/V offload", True),
    ("fit_habilitado", "Fit automático", False),
    ("fit_target", "Fit target", 4096),
    ("ctx_size", "Contexto", 8192),
    ("cache_type_k", "Caché K", "q8_0"),
    ("cache_type_v", "Caché V", "q8_0"),
    ("batch_size", "Batch", 512),
    ("ubatch_size", "Ubatch", 128),
    ("flash_attn", "Flash attention", True),
    ("threads", "Threads", 8),
    ("threads_batch", "Threads batch", 16),
    ("parallel", "Slots (-np)", 1),
    ("load_mode", "Modo de carga", "auto"),
)

PERFILES_CEREBRO: dict[str, dict[str, Any]] = {
    "Normal": {
        "temperatura": 0.70, "top_p": 0.80, "top_k": 20, "presence_penalty": 1.5,
        "cpu_moe": True, "n_cpu_moe": 0, "ngl": 99, "ctx_size": 16384, "batch_size": 1024,
        "ubatch_size": 512, "cache_type_k": "q8_0", "cache_type_v": "q8_0",
        "flash_attn": True, "thinking_habilitado": False, "reasoning_budget": 0,
        "max_tokens": 3500, "kv_offload": True, "mmproj_offload": True,
        "moe_cache_mib": 1024, "threads_batch": 16,
    },
    "Modo Juego": {
        "temperatura": 0.75, "top_p": 0.85, "top_k": 40, "presence_penalty": 0.2,
        "cpu_moe": True, "n_cpu_moe": 0, "ngl": 99, "ctx_size": 8192, "batch_size": 512,
        "ubatch_size": 128, "cache_type_k": "q8_0", "cache_type_v": "q8_0",
        "flash_attn": True, "thinking_habilitado": False, "reasoning_budget": 0,
        "max_tokens": 384, "kv_offload": True, "mmproj_offload": False,
        "moe_cache_mib": 0, "threads_batch": 8,
    },
    "Razonamiento Máximo": {
        "temperatura": 0.60, "top_p": 0.95, "top_k": 40, "presence_penalty": 0.0,
        "cpu_moe": True, "n_cpu_moe": 0, "ngl": 99, "ctx_size": 16384, "batch_size": 2048,
        "ubatch_size": 2048, "cache_type_k": "q8_0", "cache_type_v": "q8_0",
        "flash_attn": True, "thinking_habilitado": True, "reasoning_budget": 4096,
        "max_tokens": 6000, "kv_offload": True, "mmproj_offload": True,
        "moe_cache_mib": 2048, "threads_batch": 8,
    },
}

_PESTANAS_META: tuple[tuple[str, str], ...] = (
    ("Permisos", "shield"),
    ("Apps", "ban"),
    ("Integraciones", "integraciones"),
    ("Voz y Audio", "mic"),
    ("Modo juego", "gamepad"),
    ("Cerebro", "brain"),
    ("Inicio", "power"),
)


class _ModalAtajo(QDialog):
    """Captura una combinación de teclas nativa con Qt sin depender de keyboard."""

    def __init__(self, parent: QWidget | None) -> None:
        super().__init__(parent)
        self.combinacion = ""
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)

        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(12, 12, 12, 12)
        card = QFrame()
        card.setStyleSheet(
            f"QFrame {{ background-color: {BG_SURFACE}; border: 1px solid {ACCENT}; border-radius: 16px; }}"
        )
        raiz.addWidget(card)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(10)
        tit = QLabel("Pulsa la combinación para el micrófono")
        tit.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 14px; font-weight: 700; background: transparent;")
        self.lbl = QLabel("Por ejemplo: Ctrl + Espacio (Escape cancela)")
        self.lbl.setStyleSheet(f"color: {CYAN}; font-size: 13px; font-weight: 600; background: transparent;")
        self.lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(tit)
        lay.addWidget(self.lbl)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        tecla = event.key()
        if tecla == Qt.Key.Key_Escape:
            self.reject()
            return
        if tecla in (
            Qt.Key.Key_Control, Qt.Key.Key_Shift, Qt.Key.Key_Alt, Qt.Key.Key_Meta
        ):
            return
        mods: list[str] = []
        m = event.modifiers()
        if m & Qt.KeyboardModifier.ControlModifier:
            mods.append("ctrl")
        if m & Qt.KeyboardModifier.ShiftModifier:
            mods.append("shift")
        if m & Qt.KeyboardModifier.AltModifier:
            mods.append("alt")
        if m & Qt.KeyboardModifier.MetaModifier:
            mods.append("win")
        if tecla == Qt.Key.Key_Space:
            nombre = "space"
        else:
            nombre = (event.text() or "").strip().lower()
            if not nombre and Qt.Key.Key_F1 <= tecla <= Qt.Key.Key_F24:
                nombre = f"f{tecla - Qt.Key.Key_F1 + 1}"
            elif not nombre:
                nombre = f"key_{tecla}"
        self.combinacion = "+".join(mods + [nombre])
        self.lbl.setText(self.combinacion)
        QTimer.singleShot(220, self.accept)


def _scroll_tab() -> tuple[QScrollArea, QVBoxLayout]:
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    cont = QWidget()
    cont.setStyleSheet(f"background-color: {BG_BASE};")
    lay = QVBoxLayout(cont)
    lay.setContentsMargins(20, 16, 20, 24)
    lay.setSpacing(14)
    scroll.setWidget(cont)
    return scroll, lay


class PanelConfiguracion(QWidget):
    """Panel nativo de configuración con integraciones y API local."""

    def __init__(
        self,
        master: QWidget | None,
        api: Any,
        *,
        confirmar: Callable[[str, str, str], bool],
        avisar: Callable[[str], None],
        enviar_chat: Callable[[str], None],
        salir_app: Callable[[], None],
    ) -> None:
        super().__init__(master)
        self.api = api
        self._confirmar = confirmar
        self._avisar = avisar
        self._enviar_chat = enviar_chat
        self._salir_app = salir_app
        self._puente = PuenteHilos(self)
        self._config: dict[str, Any] = {}
        self._controles: dict[str, Any] = {}
        self._cerebro_controles: dict[str, Any] = {}
        self._perfil_cerebro: str = "Normal"
        self._perfiles_guardados: dict[str, dict[str, Any]] = {
            k: dict(v) for k, v in PERFILES_CEREBRO.items()
        }
        self._botones_perfil: dict[str, QPushButton] = {}
        self._playlists_data: list[dict[str, Any]] = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # Barra de pestañas pill
        bar = QFrame()
        bar.setStyleSheet(f"QFrame {{ background-color: {BG_SURFACE}; border-bottom: 1px solid {BORDER_SUBTLE}; }}")
        bar_lay = QHBoxLayout(bar)
        bar_lay.setContentsMargins(18, 10, 18, 10)
        bar_lay.setSpacing(6)

        self.stack = AnimatedStackedWidget()
        self._pestanas: dict[str, QWidget] = {}
        self._tab_btns: dict[str, QPushButton] = {}
        for nombre, icono in _PESTANAS_META:
            btn = QPushButton(nombre)
            btn.setProperty("variant", "seg")
            btn.setIcon(svg_icon(icono, TEXT_PRIMARY, 15))
            btn.clicked.connect(lambda _=False, n=nombre: self.seleccionar_pestana(n))
            bar_lay.addWidget(btn)
            self._tab_btns[nombre] = btn
        bar_lay.addStretch(1)
        lay.addWidget(bar)
        lay.addWidget(self.stack, 1)

        self._construir_permisos()
        self._construir_apps()
        self._construir_integraciones()
        self._construir_voz()
        self._construir_juego()
        self._construir_cerebro()
        self._construir_inicio()

        self.seleccionar_pestana("Permisos")
        self.recargar()

    def seleccionar_pestana(self, nombre: str) -> None:
        if nombre in ("Spotify", "Gmail"):
            nombre = "Integraciones"
        w = self._pestanas.get(nombre)
        if w is None:
            return
        self.stack.setCurrentWidgetAnimated(w)
        for k, b in self._tab_btns.items():
            b.setProperty("active", k == nombre)
            b.style().unpolish(b)
            b.style().polish(b)

    def _en_hilo(self, fn: Callable[[], None], nombre: str) -> None:
        threading.Thread(target=fn, daemon=True, name=nombre).start()

    def _fila_control(self, lay: QVBoxLayout, etiqueta: str, widget: QWidget) -> None:
        fila = QHBoxLayout()
        fila.setSpacing(12)
        lbl = QLabel(etiqueta)
        lbl.setMinimumWidth(220)
        lbl.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 13px; background: transparent;")
        fila.addWidget(lbl)
        fila.addWidget(widget, 1)
        lay.addLayout(fila)

    def _toggle_fila(self, lay: QVBoxLayout, clave: str, texto: str, sub: str = "") -> ToggleSwitch:
        fila = QHBoxLayout()
        col = QVBoxLayout()
        col.setSpacing(1)
        lbl = QLabel(texto)
        lbl.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 13px; font-weight: 500; background: transparent;")
        col.addWidget(lbl)
        if sub:
            s = QLabel(sub)
            s.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11.5px; background: transparent;")
            col.addWidget(s)
        sw = ToggleSwitch()
        fila.addLayout(col, 1)
        fila.addWidget(sw)
        lay.addLayout(fila)
        self._controles[clave] = sw
        return sw

    # ---------------------------------------------------------------- Permisos
    def _construir_permisos(self) -> None:
        scroll, lay = _scroll_tab()
        self._pestanas["Permisos"] = scroll
        self.stack.addWidget(scroll)

        card = QFrame()
        card.setObjectName("Card")
        c_lay = QVBoxLayout(card)
        c_lay.setContentsMargins(20, 18, 20, 18)
        c_lay.setSpacing(14)
        c_lay.addWidget(etiqueta_seccion(
            "Permisos de ejecución local",
            "Los niveles N2 y N3 siempre piden confirmación explícita y quedan auditados.",
        ))
        self._toggle_fila(
            c_lay,
            "multimedia_sin_confirmacion",
            "Permitir control multimedia (N1) sin pedir confirmación",
            "Aplica únicamente a reproducción, pausa y volumen local.",
        )
        btn = QPushButton("Guardar permisos")
        btn.setProperty("variant", "primary")
        btn.setIcon(svg_icon("check", "#FFFFFF", 15))
        btn.clicked.connect(lambda: self._guardar(
            "multimedia",
            {"sin_confirmacion": bool(self._controles["multimedia_sin_confirmacion"].isChecked()), "confirmar": True},
        ))
        c_lay.addWidget(btn, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(card)
        lay.addStretch(1)

    # -------------------------------------------------------------------- Apps
    def _construir_apps(self) -> None:
        scroll, lay = _scroll_tab()
        self._pestanas["Apps"] = scroll
        self.stack.addWidget(scroll)

        card1 = QFrame()
        card1.setObjectName("Card")
        c1 = QVBoxLayout(card1)
        c1.setContentsMargins(20, 18, 20, 18)
        c1.setSpacing(10)
        c1.addWidget(etiqueta_seccion("Lista negra de aplicaciones", "Aplicaciones bloqueadas para la ejecución automática de Atenea."))
        self.lista_apps = QListWidget()
        self.lista_apps.setFixedHeight(140)
        self.lista_apps.setStyleSheet(
            f"QListWidget {{ background-color: {BG_ELEVATED}; border: 1px solid {BORDER_SUBTLE}; border-radius: 10px; }}"
        )
        c1.addWidget(self.lista_apps)
        btn_un = QPushButton("Desbloquear seleccionada")
        btn_un.setIcon(svg_icon("check", SUCCESS, 15))
        btn_un.clicked.connect(self._desbloquear_app)
        c1.addWidget(btn_un, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(card1)

        card2 = QFrame()
        card2.setObjectName("Card")
        c2 = QVBoxLayout(card2)
        c2.setContentsMargins(20, 18, 20, 18)
        c2.setSpacing(10)
        c2.addWidget(etiqueta_seccion("Bloquear aplicación", "Requiere confirmación humana explícita."))
        self._controles["app_id"] = QLineEdit()
        self._controles["app_id"].setPlaceholderText("Ej. Discord")
        self._controles["app_ejecutable"] = QLineEdit()
        self._controles["app_ejecutable"].setPlaceholderText("Ej. discord.exe")
        self._fila_control(c2, "Identificador", self._controles["app_id"])
        self._fila_control(c2, "Ejecutable", self._controles["app_ejecutable"])
        self._toggle_fila(c2, "app_confirmo", "Confirmo bloquear esta aplicación en la lista negra")
        btn_bl = QPushButton("Bloquear en lista negra")
        btn_bl.setProperty("variant", "danger")
        btn_bl.setIcon(svg_icon("ban", "#FFFFFF", 15))
        btn_bl.clicked.connect(self._bloquear_app)
        c2.addWidget(btn_bl, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(card2)

        card3 = QFrame()
        card3.setObjectName("Card")
        c3 = QVBoxLayout(card3)
        c3.setContentsMargins(20, 18, 20, 18)
        c3.setSpacing(8)
        c3.addWidget(etiqueta_seccion("Propuestas pendientes de Atenea"))
        self.lista_propuestas = QListWidget()
        self.lista_propuestas.setFixedHeight(110)
        self.lista_propuestas.setStyleSheet(
            f"QListWidget {{ background-color: {BG_ELEVATED}; border: 1px solid {BORDER_SUBTLE}; border-radius: 10px; }}"
        )
        c3.addWidget(self.lista_propuestas)
        lay.addWidget(card3)
        lay.addStretch(1)

    def _bloquear_app(self) -> None:
        app = self._controles["app_id"].text().strip()
        exe = self._controles["app_ejecutable"].text().strip()
        if not app or not exe:
            self._avisar("Faltan identificador o ejecutable")
            return
        if not self._controles["app_confirmo"].isChecked():
            self._avisar("Marca la confirmación para bloquear")
            return
        if not self._confirmar("Bloquear aplicación", f"¿Bloquear {app} ({exe})?", "Bloquear"):
            return
        self._guardar("apps", {"app": app, "ejecutable": exe, "confirmar": True})

    def _desbloquear_app(self) -> None:
        it = self.lista_apps.currentItem()
        if it is None:
            return
        app = it.text().split(" ")[0]
        if not self._confirmar("Desbloquear aplicación", f"¿Quitar {app} de la lista negra?", "Quitar"):
            return
        self._guardar("apps", {"app": app, "quitar": True, "confirmar": True})

    # ------------------------------------------------------------ Integraciones (Spotify + Gmail)
    def _construir_integraciones(self) -> None:
        scroll, lay = _scroll_tab()
        self._pestanas["Integraciones"] = scroll
        self.stack.addWidget(scroll)

        hero = AuroraHeroCanvas()
        hero.setMinimumHeight(84)
        h_lay = QVBoxLayout(hero)
        h_lay.setContentsMargins(20, 14, 20, 14)
        h_lay.setSpacing(3)
        h_tit = QLabel("Integraciones conectadas")
        h_tit.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 16px; font-weight: 700; letter-spacing: -0.3px; background: transparent;"
        )
        h_sub = QLabel("Spotify y Gmail unificados en un solo lugar con autorización OAuth 100% local.")
        h_sub.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12.5px; background: transparent;")
        h_lay.addWidget(h_tit)
        h_lay.addWidget(h_sub)
        lay.addWidget(hero)

        # ---- Tarjeta Spotify ----
        card_sp = SpotlightCard("#1DB954", radius=12)
        c_lay = QVBoxLayout(card_sp)
        c_lay.setContentsMargins(20, 18, 20, 18)
        c_lay.setSpacing(12)

        top = QHBoxLayout()
        top.addWidget(etiqueta_seccion("Spotify Web API (OAuth PKCE)", "Control de música, playlists y cola local."))
        self.badge_spotify = VoicePillBadge("Desconectado", DANGER)
        top.addWidget(self.badge_spotify)
        c_lay.addLayout(top)

        btns = QHBoxLayout()
        btn_con = QPushButton("Conectar Spotify")
        btn_con.setProperty("variant", "primary")
        btn_con.setIcon(svg_icon("spotify", "#FFFFFF", 15))
        btn_con.clicked.connect(self._conectar_spotify)
        btn_des = QPushButton("Desvincular cuenta")
        btn_des.setProperty("variant", "danger")
        btn_des.clicked.connect(self._desvincular_spotify)
        btns.addWidget(btn_con)
        btns.addWidget(btn_des)
        btns.addStretch(1)
        c_lay.addLayout(btns)

        lbl_pl = QLabel("Playlists disponibles")
        lbl_pl.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12.5px; font-weight: 600;")
        c_lay.addWidget(lbl_pl)
        self.lista_playlists = QListWidget()
        self.lista_playlists.setFixedHeight(150)
        self.lista_playlists.setStyleSheet(
            f"QListWidget {{ background-color: {BG_ELEVATED}; border: 1px solid {BORDER_SUBTLE}; border-radius: 10px; }}"
        )
        c_lay.addWidget(self.lista_playlists)
        btn_put = QPushButton("Reproducir playlist")
        btn_put.setIcon(svg_icon("play", CYAN, 14))
        btn_put.clicked.connect(self._poner_playlist)
        c_lay.addWidget(btn_put, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(card_sp)

        # ---- Tarjeta Gmail ----
        card_gm = SpotlightCard("#EA4335", radius=12)
        g_lay = QVBoxLayout(card_gm)
        g_lay.setContentsMargins(20, 18, 20, 18)
        g_lay.setSpacing(12)

        top_g = QHBoxLayout()
        top_g.addWidget(
            etiqueta_seccion(
                "Gmail (OAuth)",
                "Lectura y envío local; cada envío requiere confirmación explícita.",
            )
        )
        self.badge_gmail = VoicePillBadge("Sin configurar", DANGER)
        top_g.addWidget(self.badge_gmail)
        g_lay.addLayout(top_g)

        lbl_gm = QLabel(
            "Configura tu OAuth Client ID en %LOCALAPPDATA%\\Atenea\\gmail.env. "
            "Atenea nunca solicita tu contraseña ni guarda credenciales dentro del proyecto."
        )
        lbl_gm.setWordWrap(True)
        lbl_gm.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12px; background: transparent;")
        g_lay.addWidget(lbl_gm)

        btns_g = QHBoxLayout()
        btn_con_g = QPushButton("Conectar Gmail")
        btn_con_g.setProperty("variant", "primary")
        btn_con_g.setIcon(svg_icon("mail", "#FFFFFF", 15))
        btn_con_g.clicked.connect(self._conectar_gmail)
        btn_des_g = QPushButton("Desvincular cuenta")
        btn_des_g.setProperty("variant", "danger")
        btn_des_g.clicked.connect(self._desvincular_gmail)
        btns_g.addWidget(btn_con_g)
        btns_g.addWidget(btn_des_g)
        btns_g.addStretch(1)
        g_lay.addLayout(btns_g)

        lay.addWidget(card_gm)
        lay.addStretch(1)

    def _conectar_spotify(self) -> None:
        def tarea() -> None:
            try:
                self.api.spotify("autorizar", {})
                self._puente.publicar(self._avisar, "Esperando confirmación en el navegador…")
                for _ in range(40):
                    cfg = self.api.configuracion()
                    sp = cfg.get("spotify") or {}
                    if sp.get("conectado") or sp.get("autorizado"):
                        self._puente.publicar(self._aplicar_config, cfg, None, None)
                        return
                    time.sleep(1.5)
            except Exception as exc:
                self._puente.publicar(self._avisar, f"No pude conectar Spotify: {exc}")

        self._en_hilo(tarea, "atenea-spotify-con")

    def _desvincular_spotify(self) -> None:
        if not self._confirmar("Desvincular Spotify", "Se perderá la autorización guardada.", "Desvincular"):
            return

        def tarea() -> None:
            try:
                self.api.spotify("desvincular", {})
                self._puente.publicar(self.recargar)
            except Exception as exc:
                self._puente.publicar(self._avisar, f"No pude desvincular Spotify: {exc}")

        self._en_hilo(tarea, "atenea-spotify-des")

    # --------------------------------------------------------------------- Gmail (integrado en Integraciones)

    def _conectar_gmail(self) -> None:
        def tarea() -> None:
            try:
                resultado = self.api.gmail("autorizar", {})
                if not resultado.get("abierto") and resultado.get("url"):
                    self._puente.publicar(
                        self._avisar,
                        "No pude abrir el navegador. Abre esta URL para autorizar Gmail: "
                        + str(resultado["url"]),
                    )
                else:
                    self._puente.publicar(
                        self._avisar, "Esperando la autorización de Gmail en el navegador…"
                    )
                for _ in range(60):
                    cfg = self.api.configuracion()
                    gmail = cfg.get("gmail") or {}
                    if gmail.get("autorizado"):
                        self._puente.publicar(self._aplicar_config, cfg, None, None)
                        return
                    time.sleep(1.0)
                self._puente.publicar(
                    self._avisar,
                    "La autorización sigue pendiente; vuelve a intentarlo desde Ajustes.",
                )
            except (OSError, RuntimeError, ValueError) as exc:
                self._puente.publicar(self._avisar, f"No pude conectar Gmail: {exc}")

        self._en_hilo(tarea, "atenea-gmail-con")

    def _desvincular_gmail(self) -> None:
        aviso = (
            "Se eliminará el token guardado localmente. Para revocar el permiso en Google, "
            "hazlo también desde la seguridad de tu cuenta."
        )
        if not self._confirmar("Desvincular Gmail", aviso, "Desvincular"):
            return

        def tarea() -> None:
            try:
                self.api.gmail("desvincular", {})
                self._puente.publicar(self.recargar)
            except (OSError, RuntimeError, ValueError) as exc:
                self._puente.publicar(self._avisar, f"No pude desvincular Gmail: {exc}")

        self._en_hilo(tarea, "atenea-gmail-des")

    def _poner_playlist(self) -> None:
        it = self.lista_playlists.currentItem()
        if it is None:
            return
        self._enviar_chat(f"pon la playlist {it.text()}")

    # --------------------------------------------------------------- Voz y Audio
    def _construir_voz(self) -> None:
        scroll, lay = _scroll_tab()
        self._pestanas["Voz y Audio"] = scroll
        self.stack.addWidget(scroll)

        card1 = QFrame()
        card1.setObjectName("Card")
        c1 = QVBoxLayout(card1)
        c1.setContentsMargins(20, 18, 20, 18)
        c1.setSpacing(10)
        c1.addWidget(etiqueta_seccion("Motores de voz y permisos", "Whisper STT + Chatterbox / XTTS-v2 locales."))
        for clave, texto in (
            ("stt_habilitado", "Transcripción de voz (STT)"),
            ("tts_habilitado", "Síntesis de voz (TTS)"),
            ("overlay_habilitado", "Overlay flotante en escritorio"),
            ("push_to_talk", "Activar Push-to-Talk"),
            ("ocr_habilitado", "Lectura OCR local"),
            ("n1_sin_confirmacion", "Permitir N1 por voz sin confirmación"),
            ("push_to_talk_sonido", "Sonido de feedback PTT"),
            ("push_to_talk_indicador", "Indicador visual del micrófono"),
        ):
            self._toggle_fila(c1, clave, texto)
        lay.addWidget(card1)

        card2 = QFrame()
        card2.setObjectName("Card")
        c2 = QVBoxLayout(card2)
        c2.setContentsMargins(20, 18, 20, 18)
        c2.setSpacing(10)
        c2.addWidget(etiqueta_seccion("Voz neuronal, atajo y dispositivos"))

        cmb_voz = QComboBox()
        self._controles["tts_voz"] = cmb_voz
        self._fila_control(c2, "Voz neuronal", cmb_voz)

        sp_vel = QSpinBox()
        sp_vel.setRange(-5, 5)
        sp_vel.setToolTip("Ajusta el ritmo de la voz (incluyendo cfg_weight y expresividad en Chatterbox): -5 más pausada, 0 natural, +5 más rápida.")
        self._controles["tts_velocidad"] = sp_vel
        self._fila_control(c2, "Velocidad (-5..+5)", sp_vel)

        cmb_modo = QComboBox()
        cmb_modo.addItems(["hold", "toggle", "overlay_btn"])
        cmb_modo.activated.connect(lambda _idx: self._guardar_voz())
        self._controles["push_to_talk_modo"] = cmb_modo
        self._fila_control(c2, "Modo de activación", cmb_modo)

        fila_key = QWidget()
        fila_key.setStyleSheet("background: transparent;")
        fk_lay = QHBoxLayout(fila_key)
        fk_lay.setContentsMargins(0, 0, 0, 0)
        inp_key = QLineEdit("ctrl+space")
        self._controles["push_to_talk_tecla"] = inp_key
        btn_grab = QPushButton("Grabar tecla")
        btn_grab.setIcon(svg_icon("keyboard", ACCENT_BRIGHT, 14))
        btn_grab.clicked.connect(self._capturar_atajo)
        btn_rst = QPushButton("Restablecer")
        btn_rst.clicked.connect(self._restablecer_atajo)
        fk_lay.addWidget(inp_key, 1)
        fk_lay.addWidget(btn_grab)
        fk_lay.addWidget(btn_rst)
        self._fila_control(c2, "Atajo del micrófono", fila_key)

        cmb_in = QComboBox()
        cmb_out = QComboBox()
        self._controles["dispositivo_entrada"] = cmb_in
        self._controles["dispositivo_salida"] = cmb_out
        self._fila_control(c2, "Entrada de audio", cmb_in)
        self._fila_control(c2, "Salida de audio", cmb_out)

        self.barra_test_mic = QProgressBar()
        self.barra_test_mic.setRange(0, 100)
        self.barra_test_mic.setTextVisible(False)
        self.barra_test_mic.setFixedHeight(6)
        self.barra_test_mic.setVisible(False)
        c2.addWidget(self.barra_test_mic)

        btns = QHBoxLayout()
        btn_ref = QPushButton("Actualizar dispositivos")
        btn_ref.setIcon(svg_icon("refresh", TEXT_PRIMARY, 14))
        btn_ref.clicked.connect(self.recargar)
        btn_pv = QPushButton("Probar voz")
        btn_pv.setIcon(svg_icon("volume", CYAN, 14))
        btn_pv.clicked.connect(self._probar_voz)
        btn_pm = QPushButton("Probar micrófono")
        btn_pm.setIcon(svg_icon("mic", ACCENT_BRIGHT, 14))
        btn_pm.clicked.connect(self._probar_microfono)
        btn_pa = QPushButton("Probar audio")
        btn_pa.clicked.connect(self._probar_audio)
        btn_gv = QPushButton("Guardar voz")
        btn_gv.setProperty("variant", "primary")
        btn_gv.setIcon(svg_icon("check", "#FFFFFF", 14))
        btn_gv.clicked.connect(self._guardar_voz)
        for b in (btn_ref, btn_pv, btn_pm, btn_pa, btn_gv):
            btns.addWidget(b)
        btns.addStretch(1)
        c2.addLayout(btns)
        lay.addWidget(card2)
        lay.addStretch(1)

    def _valores_voz(self) -> dict[str, Any]:
        claves = (
            "stt_habilitado", "tts_habilitado", "overlay_habilitado", "push_to_talk",
            "ocr_habilitado", "n1_sin_confirmacion", "push_to_talk_sonido",
            "push_to_talk_indicador", "push_to_talk_modo", "push_to_talk_tecla",
            "tts_voz", "tts_velocidad", "dispositivo_entrada", "dispositivo_salida",
            "overlay_posicion", "overlay_sensibilidad", "overlay_bloquear_juegos",
        )
        res: dict[str, Any] = {}
        for k in claves:
            w = self._controles.get(k)
            if isinstance(w, ToggleSwitch):
                res[k] = bool(w.isChecked())
            elif isinstance(w, QComboBox):
                val = w.currentText()
                if k == "overlay_sensibilidad":
                    try:
                        res[k] = int(val)
                    except Exception:
                        res[k] = 5
                else:
                    res[k] = val
            elif isinstance(w, QSpinBox):
                res[k] = int(w.value())
            elif isinstance(w, QLineEdit):
                res[k] = w.text().strip()
        return res

    def _guardar_voz(self) -> None:
        datos = self._valores_voz()
        datos["confirmar"] = True

        def tarea() -> None:
            try:
                self.api.guardar_configuracion("voz", datos)
                self._puente.publicar(self._avisar, "Configuración de voz guardada")
            except Exception as exc:
                self._puente.publicar(self._avisar, f"No pude guardar la voz: {exc}")

        self._en_hilo(tarea, "atenea-voz-guardar")

    def _probar_voz(self) -> None:
        voz = self._controles["tts_voz"].currentText()
        vel = int(self._controles["tts_velocidad"].value())

        def tarea() -> None:
            try:
                self.api.hablar(
                    "Hola, soy Atenea. Tu asistente local está funcionando.",
                    voz=voz,
                    velocidad=vel,
                    reproducir=True,
                )
            except Exception as exc:
                self._puente.publicar(self._avisar, f"No pude probar la voz: {exc}")

        self._en_hilo(tarea, "atenea-probar-voz")

    def _capturar_atajo(self) -> None:
        dlg = _ModalAtajo(self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.combinacion:
            self._controles["push_to_talk_tecla"].setText(dlg.combinacion)
            self._guardar_voz()
            self._avisar(f"Atajo guardado: {dlg.combinacion}")

    def _restablecer_atajo(self) -> None:
        self._controles["push_to_talk_tecla"].setText("ctrl+space")
        self._guardar_voz()
        self._avisar("Atajo restablecido: ctrl+space")

    def _probar_microfono(self) -> None:
        self.barra_test_mic.setVisible(True)
        self.barra_test_mic.setValue(0)

        def tarea() -> None:
            try:
                import numpy as np
                import sounddevice as sd

                def cb(indata, _f, _t, _s) -> None:
                    arr = np.frombuffer(indata, dtype=np.float32)
                    if arr.size:
                        lvl = min(100, int(float(np.sqrt(np.mean(arr * arr))) * 500))
                        self._puente.publicar(self.barra_test_mic.setValue, lvl)

                with sd.InputStream(samplerate=16000, channels=1, dtype="float32", callback=cb):
                    time.sleep(2.0)
                self._puente.publicar(self.barra_test_mic.setVisible, False)
                self._puente.publicar(self._avisar, "Micrófono respondiendo correctamente")
            except Exception as exc:
                self._puente.publicar(self.barra_test_mic.setVisible, False)
                self._puente.publicar(self._avisar, f"Micrófono no disponible: {exc}")

        self._en_hilo(tarea, "atenea-probar-mic")

    def _probar_audio(self) -> None:
        def tarea() -> None:
            try:
                import winsound

                for f in (523, 659, 784, 1046):
                    winsound.Beep(f, 120)
            except Exception:
                pass

        self._en_hilo(tarea, "atenea-probar-audio")

    # --------------------------------------------------------------- Modo juego
    def _construir_juego(self) -> None:
        scroll, lay = _scroll_tab()
        self._pestanas["Modo juego"] = scroll
        self.stack.addWidget(scroll)

        card = QFrame()
        card.setObjectName("Card")
        c_lay = QVBoxLayout(card)
        c_lay.setContentsMargins(20, 18, 20, 18)
        c_lay.setSpacing(12)
        c_lay.addWidget(etiqueta_seccion(
            "Asistente flotante y Modo Juego (H10)",
            "Configura el dock flotante y la pausa automática de animaciones al jugar.",
        ))
        self._toggle_fila(c_lay, "overlay_dock_habilitado", "Habilitar asistente flotante")

        cmb_pos = QComboBox()
        cmb_pos.addItems(["top-center", "bottom-right", "bottom-center", "bottom-left"])
        self._controles["overlay_posicion"] = cmb_pos
        self._fila_control(c_lay, "Posición en pantalla", cmb_pos)

        cmb_sens = QComboBox()
        cmb_sens.addItems(["3", "5", "10", "16"])
        self._controles["overlay_sensibilidad"] = cmb_sens
        self._fila_control(c_lay, "Sensibilidad de borde (px)", cmb_sens)

        self._toggle_fila(
            c_lay,
            "overlay_bloquear_juegos",
            "Bloquear apertura si hay juego o cursor capturado",
        )
        btn = QPushButton("Guardar ajustes del asistente")
        btn.setProperty("variant", "primary")
        btn.setIcon(svg_icon("check", "#FFFFFF", 15))
        btn.clicked.connect(self._guardar_voz)
        c_lay.addWidget(btn, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(card)
        lay.addStretch(1)

    # ------------------------------------------------------------------ Cerebro
    def _construir_cerebro(self) -> None:
        scroll, lay = _scroll_tab()
        self._pestanas["Cerebro"] = scroll
        self.stack.addWidget(scroll)

        card_p = QFrame()
        card_p.setObjectName("Card")
        cp_lay = QVBoxLayout(card_p)
        cp_lay.setContentsMargins(20, 16, 20, 16)
        cp_lay.setSpacing(10)
        cp_lay.addWidget(etiqueta_seccion(
            "Qwen4 35B · Modos",
            "Normal, Modo Juego y Razonamiento Máximo. Cada ajuste que guardes se conserva en su modo hasta que lo cambies.",
        ))
        fila_p = QHBoxLayout()
        for nombre in PERFILES_CEREBRO:
            b = QPushButton(nombre)
            b.setIcon(svg_icon("sparkles", ACCENT_BRIGHT, 14))
            b.clicked.connect(
                lambda _=False, n=nombre: self._aplicar_perfil(
                    self._perfiles_guardados.get(n, PERFILES_CEREBRO[n]), n
                )
            )
            self._botones_perfil[nombre] = b
            fila_p.addWidget(b)
        fila_p.addStretch(1)
        cp_lay.addLayout(fila_p)
        lay.addWidget(card_p)

        card_f = QFrame()
        card_f.setObjectName("Card")
        cf_lay = QVBoxLayout(card_f)
        cf_lay.setContentsMargins(20, 18, 20, 18)
        cf_lay.setSpacing(12)
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(10)

        for idx, (clave, etiqueta, defecto) in enumerate(CEREBRO_CAMPOS):
            row = idx // 2
            col = (idx % 2) * 2
            lbl = QLabel(etiqueta)
            lbl.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12.5px; background: transparent;")
            if isinstance(defecto, bool):
                ctrl: QWidget = ToggleSwitch(defecto)
            elif isinstance(defecto, float):
                sb = QDoubleSpinBox()
                sb.setRange(-1000.0, 100000.0)
                sb.setDecimals(2)
                sb.setSingleStep(0.05)
                sb.setValue(defecto)
                ctrl = sb
            elif isinstance(defecto, int):
                si = QSpinBox()
                si.setRange(-10, 262144)
                si.setValue(defecto)
                ctrl = si
            else:
                opciones = (
                    ("q4_0", "q8_0", "f16")
                    if clave.startswith("cache_type")
                    else ("auto", "none", "mmap", "mlock", "mmap+mlock", "dio")
                    if clave == "load_mode"
                    else None
                )
                if opciones:
                    cb = QComboBox()
                    cb.addItems(list(opciones))
                    cb.setCurrentText(str(defecto))
                    ctrl = cb
                else:
                    le = QLineEdit(str(defecto))
                    ctrl = le
            self._cerebro_controles[clave] = ctrl
            grid.addWidget(lbl, row, col)
            grid.addWidget(ctrl, row, col + 1)

        cf_lay.addLayout(grid)
        btn_save = QPushButton("Guardar y aplicar al motor")
        btn_save.setProperty("variant", "primary")
        btn_save.setIcon(svg_icon("check", "#FFFFFF", 15))
        btn_save.clicked.connect(self._guardar_cerebro)
        cf_lay.addWidget(btn_save, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(card_f)
        lay.addStretch(1)

    def _resaltar_boton_perfil(self, activo: str) -> None:
        for nombre, btn in self._botones_perfil.items():
            btn.setProperty("variant", "primary" if nombre == activo else "")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _aplicar_perfil(self, valores: dict[str, Any], nombre: str | None = None) -> None:
        for k, v in valores.items():
            self._asignar_cerebro(k, v)
        if nombre:
            self._perfil_cerebro = nombre
            self._resaltar_boton_perfil(nombre)
        self._avisar(
            f"Modo {nombre or 'personalizado'} cargado. "
            "Pulsa Guardar y aplicar al motor."
        )

    def _asignar_cerebro(self, clave: str, valor: Any) -> None:
        ctrl = self._cerebro_controles.get(clave)
        if ctrl is None:
            return
        try:
            if isinstance(ctrl, ToggleSwitch):
                ctrl.setChecked(bool(valor))
            elif isinstance(ctrl, QDoubleSpinBox):
                ctrl.setValue(float(valor))
            elif isinstance(ctrl, QSpinBox):
                ctrl.setValue(int(valor))
            elif isinstance(ctrl, QComboBox):
                ctrl.setCurrentText(str(valor))
            elif isinstance(ctrl, QLineEdit):
                ctrl.setText(str(valor))
        except Exception:
            pass

    def _guardar_cerebro(self) -> None:
        datos: dict[str, Any] = {}
        for clave, ctrl in self._cerebro_controles.items():
            if isinstance(ctrl, ToggleSwitch):
                datos[clave] = bool(ctrl.isChecked())
            elif isinstance(ctrl, QDoubleSpinBox):
                datos[clave] = float(ctrl.value())
            elif isinstance(ctrl, QSpinBox):
                datos[clave] = int(ctrl.value())
            elif isinstance(ctrl, QComboBox):
                datos[clave] = ctrl.currentText()
            elif isinstance(ctrl, QLineEdit):
                datos[clave] = ctrl.text()
        datos["confirmar"] = True
        perfil = str(getattr(self, "_perfil_cerebro", "") or "").strip()
        if not perfil:
            perfil = "Razonamiento Máximo" if datos.get("thinking_habilitado") else "Normal"
        datos["perfil"] = perfil
        nombre_visible = perfil
        modal = getattr(self, "_modal_cambio_modo", None)
        if modal is None:
            from app.ui.orb_widget import ModalCambioModoQt

            modal = ModalCambioModoQt(self.window())
            self._modal_cambio_modo = modal
        modal.iniciar(nombre_visible, "Guardando parámetros y aplicando al motor local…")

        def tarea() -> None:
            import time

            try:
                resp = self.api.guardar_configuracion("cerebro", datos)
                if isinstance(resp.get("perfiles_cerebro"), dict):
                    self._puente.publicar(self._actualizar_perfiles_guardados, resp["perfiles_cerebro"])
                nombre = str(resp.get("perfil_nombre") or nombre_visible or "").strip()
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
                msg = f"Cerebro guardado: {nombre}" if nombre else "Cerebro guardado"
                if resp.get("servidor_reiniciado") or resp.get("servidor_listo"):
                    msg += " y motor reiniciado"
                self._puente.publicar(modal.marcar_lista, nombre or "Modo aplicado")
                self._puente.publicar(self._avisar, msg)
            except Exception as exc:
                self._puente.publicar(modal.marcar_error, str(exc))
                self._puente.publicar(self._avisar, f"No pude guardar el cerebro: {exc}")

        self._en_hilo(tarea, "atenea-cerebro-guardar")

    # ------------------------------------------------------------------- Inicio
    def _construir_inicio(self) -> None:
        scroll, lay = _scroll_tab()
        self._pestanas["Inicio"] = scroll
        self.stack.addWidget(scroll)

        card = QFrame()
        card.setObjectName("Card")
        c_lay = QVBoxLayout(card)
        c_lay.setContentsMargins(20, 18, 20, 18)
        c_lay.setSpacing(14)
        c_lay.addWidget(etiqueta_seccion("Inicio con Windows y cierre de ventana"))

        self._toggle_fila(c_lay, "iniciar_con_windows", "Iniciar Atenea automáticamente al encender Windows")
        btn_win = QPushButton("Guardar inicio con Windows")
        btn_win.setProperty("variant", "primary")
        btn_win.clicked.connect(self._guardar_sistema)
        c_lay.addWidget(btn_win, 0, Qt.AlignmentFlag.AlignLeft)

        lbl_c = QLabel("Comportamiento al cerrar la ventana (X)")
        lbl_c.setStyleSheet(f"color: {TEXT_PRIMARY}; font-weight: 600; background: transparent;")
        c_lay.addWidget(lbl_c)
        self.rb_minimizar = QRadioButton("Mantener en segundo plano (bandeja del sistema)")
        self.rb_cerrar = QRadioButton("Cerrar definitivamente")
        self.rb_minimizar.setChecked(True)
        self.rb_minimizar.toggled.connect(lambda checked: self._guardar_sistema() if checked else None)
        self.rb_cerrar.toggled.connect(lambda checked: self._guardar_sistema() if checked else None)
        c_lay.addWidget(self.rb_minimizar)
        c_lay.addWidget(self.rb_cerrar)

        fila_acc = QHBoxLayout()
        btn_olv = QPushButton("Olvidar clave local")
        btn_olv.clicked.connect(self._olvidar_clave)
        btn_salir = QPushButton("Cerrar Atenea definitivamente")
        btn_salir.setProperty("variant", "danger")
        btn_salir.setIcon(svg_icon("power", "#FFFFFF", 15))
        btn_salir.clicked.connect(self._salir_app)
        fila_acc.addWidget(btn_olv)
        fila_acc.addWidget(btn_salir)
        fila_acc.addStretch(1)
        c_lay.addLayout(fila_acc)
        lay.addWidget(card)
        lay.addStretch(1)

    def _guardar_sistema(self) -> None:
        datos = {
            "iniciar_con_windows": bool(self._controles["iniciar_con_windows"].isChecked()),
            "minimizar_al_cerrar": bool(self.rb_minimizar.isChecked()),
            "confirmar": True,
        }
        self._guardar("sistema", datos)

    def _olvidar_clave(self) -> None:
        if not self._confirmar("Olvidar clave local", "¿Borrar la clave guardada en este equipo?", "Borrar"):
            return
        try:
            from core.config_panel import borrar_token_local

            borrar_token_local()
            self._avisar("Clave olvidada. Reinicia Atenea para regenerarla.")
        except Exception as exc:
            self._avisar(f"No pude olvidar la clave: {exc}")

    def _guardar(self, seccion: str, datos: dict[str, Any]) -> None:
        def tarea() -> None:
            try:
                self.api.guardar_configuracion(seccion, datos)
                self._puente.publicar(self._avisar, f"{seccion}: guardado")
                self._puente.publicar(self.recargar)
            except Exception as exc:
                self._puente.publicar(self._avisar, f"No pude guardar {seccion}: {exc}")

        self._en_hilo(tarea, f"atenea-cfg-{seccion}")

    # --------------------------------------------------------------- Recarga
    def recargar(self) -> None:
        def tarea() -> None:
            cfg: dict[str, Any] = {}
            disp: dict[str, Any] = {}
            voces: list[str] = []
            playlists: list[dict[str, Any]] = []
            try:
                cfg = self.api.configuracion()
            except Exception:
                pass
            try:
                disp = self.api.audio_dispositivos()
            except Exception:
                pass
            try:
                voces = self.api.voces()
            except Exception:
                pass
            try:
                vals = self.api.spotify_playlists().get("playlists")
                if isinstance(vals, list):
                    playlists = [p for p in vals if isinstance(p, dict)]
            except Exception:
                pass
            self._puente.publicar(self._aplicar_config, cfg, disp, voces)
            self._puente.publicar(self._aplicar_playlists, playlists)

        self._en_hilo(tarea, "atenea-cfg-recargar")

    def _aplicar_config(
        self,
        configuracion: dict[str, Any],
        dispositivos: dict[str, Any] | None = None,
        voces: list[str] | None = None,
    ) -> None:
        self._config = configuracion or {}
        voz = dict(self._config.get("voz") or {})
        if "voz" in voz and isinstance(voz["voz"], dict):
            voz = voz["voz"]
        sistema = dict(self._config.get("sistema") or {})
        cerebro = dict(self._config.get("cerebro") or {})

        self._asignar("multimedia_sin_confirmacion", bool(self._config.get("multimedia_sin_confirmacion")))
        for k, v in voz.items():
            self._asignar(k, v)
        if "overlay_habilitado" in voz and "overlay_dock_habilitado" not in voz:
            self._asignar("overlay_dock_habilitado", bool(voz.get("overlay_habilitado")))
        self._asignar("iniciar_con_windows", bool(sistema.get("iniciar_con_windows")))

        minimizar = bool(sistema.get("minimizar_al_cerrar", True))
        self.rb_minimizar.blockSignals(True)
        self.rb_cerrar.blockSignals(True)
        self.rb_minimizar.setChecked(minimizar)
        self.rb_cerrar.setChecked(not minimizar)
        self.rb_minimizar.blockSignals(False)
        self.rb_cerrar.blockSignals(False)

        perfiles_srv = self._config.get("perfiles_cerebro")
        if isinstance(perfiles_srv, dict):
            self._actualizar_perfiles_guardados(perfiles_srv)

        perfil_actual = str(cerebro.get("perfil") or "Normal").strip()
        if perfil_actual in ("Modo Trabajo", "Trabajo"):
            perfil_actual = "Normal"
        if perfil_actual in PERFILES_CEREBRO:
            self._perfil_cerebro = perfil_actual
            self._resaltar_boton_perfil(perfil_actual)

        for k, v in cerebro.items():
            self._asignar_cerebro(k, v)

        bloqueadas = self._config.get("lista_negra") or self._config.get("apps_bloqueadas") or {}
        self.lista_apps.clear()
        if isinstance(bloqueadas, dict):
            for app in bloqueadas:
                self.lista_apps.addItem(str(app))

        propuestas = self._config.get("propuestas") or []
        self.lista_propuestas.clear()
        if isinstance(propuestas, list):
            for prop in propuestas:
                self.lista_propuestas.addItem(str(prop.get("app") or prop) if isinstance(prop, dict) else str(prop))

        sp = dict(self._config.get("spotify") or {})
        error_spotify = str(sp.get("error") or "")
        self.badge_spotify.setToolTip(error_spotify)
        if error_spotify:
            self.badge_spotify.set_estado("Error local", DANGER)
            self._avisar(f"Estado de Spotify: {error_spotify}")
        else:
            conectado = bool(sp.get("conectado") or sp.get("autorizado"))
            self.badge_spotify.set_estado("Conectado" if conectado else "Desconectado", SUCCESS if conectado else DANGER)
        gmail = dict(self._config.get("gmail") or {})
        error_gmail = str(gmail.get("error") or "")
        self.badge_gmail.setToolTip(error_gmail)
        if error_gmail:
            self.badge_gmail.set_estado("Error local", DANGER)
            self._avisar(f"Estado de Gmail: {error_gmail}")
        elif gmail.get("autorizado"):
            self.badge_gmail.set_estado("Conectado", SUCCESS)
        elif gmail.get("configurado"):
            self.badge_gmail.set_estado("Desconectado", DANGER)
        else:
            self.badge_gmail.set_estado("Falta Client ID", DANGER)

        cmb_voz: QComboBox = self._controles["tts_voz"]
        if voces:
            cmb_voz.clear()
            cmb_voz.addItems(voces)
            actual = str(voz.get("tts_voz") or "")
            if actual and actual in voces:
                cmb_voz.setCurrentText(actual)
        elif voz.get("tts_voz"):
            val = str(voz["tts_voz"])
            if cmb_voz.findText(val) < 0:
                cmb_voz.addItem(val)
            cmb_voz.setCurrentText(val)

        if dispositivos:
            entradas = dispositivos.get("entradas") or dispositivos.get("input") or []
            salidas = dispositivos.get("salidas") or dispositivos.get("output") or []
            for clave, valores in (("dispositivo_entrada", entradas), ("dispositivo_salida", salidas)):
                cmb: QComboBox = self._controles[clave]
                nombres = [
                    str(d.get("nombre") or d.get("name") or "") if isinstance(d, dict) else str(d)
                    for d in valores
                ]
                nombres = [n for n in nombres if n]
                if nombres:
                    cmb.clear()
                    cmb.addItems(nombres)
                    actual = str(voz.get(clave) or "")
                    cmb.setCurrentText(actual if actual in nombres else nombres[0])

    def _actualizar_perfiles_guardados(self, perfiles: dict[str, Any]) -> None:
        for nombre in PERFILES_CEREBRO:
            vals = perfiles.get(nombre)
            if isinstance(vals, dict):
                self._perfiles_guardados[nombre] = dict(vals)

    def _aplicar_playlists(self, playlists: list[dict[str, Any]]) -> None:
        self._playlists_data = playlists
        self.lista_playlists.clear()
        for pl in playlists:
            nombre = str(pl.get("nombre") or pl.get("name") or "")
            if nombre:
                self.lista_playlists.addItem(nombre)

    def _asignar(self, clave: str, valor: Any) -> None:
        w = self._controles.get(clave)
        if w is None:
            return
        try:
            if isinstance(w, ToggleSwitch):
                w.setChecked(bool(valor))
            elif isinstance(w, QSpinBox):
                w.setValue(int(valor))
            elif isinstance(w, QComboBox):
                txt = str(valor)
                if w.findText(txt) < 0 and txt:
                    w.addItem(txt)
                w.setCurrentText(txt)
            elif isinstance(w, QLineEdit):
                w.setText(str(valor))
        except Exception:
            pass
