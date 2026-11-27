"""Vistas secundarias nativas de Atenea (OBS, Rutinas, Notas, Recordatorios, Integraciones).

Se integran directo en el sidebar de la ventana principal (sin Notebooks duplicados)
y exportan también ``PanelVistas`` para compatibilidad con pruebas y módulos previos.
"""
from __future__ import annotations

import json
import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.ui.icons import svg_icon, svg_pixmap
from app.ui.theme import (
    ACCENT_BRIGHT,
    BG_BASE,
    BG_ELEVATED,
    BORDER_SUBTLE,
    CYAN,
    DANGER,
    SUCCESS,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
)
from app.ui.widgets import PillBadge, PuenteHilos, etiqueta_seccion

RUTINAS: tuple[tuple[str, str, str, str], ...] = (
    (
        "Modo Juego / Game Mode",
        "Activa el modo juego",
        "Optimiza VRAM y CPU para tu partida, pausa animaciones secundarias y activa overlay exclusivo por tecla.",
        "gamepad",
    ),
    (
        "Modo Stream",
        "Modo stream",
        "Abre OBS Studio, Spotify y NohBoard desde tu carpeta configurada para preparar el directo.",
        "broadcast",
    ),
    (
        "Iniciar Directo",
        "Atenea, empezamos directo",
        "Abre OBS, cambia a escena de bienvenida y silencia aplicaciones secundarias.",
        "rocket",
    ),
    (
        "Pausa / Volvemos",
        "Pausa de 5 minutos",
        "Cambia a escena BRB en OBS y pone música lofi relajante en Spotify.",
        "coffee",
    ),
    (
        "Cierre de Directo",
        "Terminamos directo",
        "Guarda repetición, apaga la transmisión en OBS y se despide de la audiencia por voz.",
        "flag",
    ),
    (
        "Modo Trabajo / Enfoque",
        "Activa el modo trabajo",
        "Restaura la máxima velocidad del cerebro local MoE y enfoca recursos para desarrollo y tareas.",
        "brain",
    ),
    (
        "Descanso / Noche",
        "Buenas noches Atenea",
        "Atenúa la esfera, suspende la escucha activa y reduce el volumen general del sistema.",
        "sparkles",
    ),
    (
        "Lectura de Pantalla",
        "Mira mi pantalla y dime qué ves",
        "Captura los monitores autorizados y describe lo que ocurre con visión por computadora.",
        "eye",
    ),
    (
        "Optimizar Recursos",
        "Limpia memoria y caché",
        "Libera memoria RAM y VRAM residual no utilizada por procesos en segundo plano.",
        "refresh",
    ),
    (
        "Chat con Seguidores",
        "Lee el chat de seguidores",
        "Sintoniza el chat en vivo en la pantalla LG y lee comentarios destacados de la transmisión.",
        "discord",
    ),
)

RECORDATORIOS: tuple[tuple[str, str, str], ...] = (
    ("Hidratación (Beber agua)", "Cada 45 minutos durante transmisiones.", "clock"),
    ("Postura & Descanso visual", "Cada 60 minutos: pausa de 2 minutos para descansar los ojos.", "bell"),
)

ESCENAS_FALLBACK: tuple[str, ...] = (
    "Charla / Cámara",
    "Juego / Pantalla",
    "Pausa / BRB",
    "Starting Soon",
    "Fin de Stream",
)

RUTA_NOTAS = Path(__file__).resolve().parents[2] / "config" / "notas_locales.json"


def _scrollable_page() -> tuple[QScrollArea, QVBoxLayout]:
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    cont = QWidget()
    cont.setStyleSheet(f"background-color: {BG_BASE};")
    lay = QVBoxLayout(cont)
    lay.setContentsMargins(24, 20, 24, 24)
    lay.setSpacing(14)
    scroll.setWidget(cont)
    return scroll, lay


class VistaOBS(QWidget):
    """Control completo de OBS Studio, Overlay de escritorio, Browser Source y Chat de stream."""

    def __init__(
        self,
        api: Any,
        puente: PuenteHilos,
        *,
        avisar: Callable[[str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.api = api
        self._puente = puente
        self._avisar = avisar
        self._escenas: list[str] = list(ESCENAS_FALLBACK)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll, lay = _scrollable_page()
        outer.addWidget(scroll)

        lay.addWidget(etiqueta_seccion("Overlays & OBS Studio", "Control en loopback (127.0.0.1:4455), escenas y dock de escritorio."))

        # Tarjeta OBS principal
        card_obs = QFrame()
        card_obs.setObjectName("Card")
        obs_lay = QVBoxLayout(card_obs)
        obs_lay.setContentsMargins(18, 16, 18, 16)
        obs_lay.setSpacing(12)

        top_obs = QHBoxLayout()
        self.badge_obs = PillBadge("OBS: consultando…", TEXT_MUTED)
        btn_ref = QPushButton("Actualizar")
        btn_ref.setIcon(svg_icon("refresh", TEXT_SECONDARY, 14))
        btn_ref.clicked.connect(self.recargar)
        top_obs.addWidget(self.badge_obs)
        top_obs.addStretch(1)
        top_obs.addWidget(btn_ref)
        obs_lay.addLayout(top_obs)

        btns_obs = QHBoxLayout()
        btns_obs.setSpacing(10)
        self.btn_directo = QPushButton("Directo")
        self.btn_directo.setIcon(svg_icon("broadcast", DANGER, 16))
        self.btn_directo.clicked.connect(lambda: self._accion_obs("directo"))
        self.btn_grabar = QPushButton("Grabar")
        self.btn_grabar.setIcon(svg_icon("record", ACCENT_BRIGHT, 16))
        self.btn_grabar.clicked.connect(lambda: self._accion_obs("grabar"))
        btn_cap = QPushButton("Capturar pantalla")
        btn_cap.setIcon(svg_icon("camera", CYAN, 16))
        btn_cap.clicked.connect(self._capturar)
        btns_obs.addWidget(self.btn_directo)
        btns_obs.addWidget(self.btn_grabar)
        btns_obs.addWidget(btn_cap)
        btns_obs.addStretch(1)
        obs_lay.addLayout(btns_obs)

        lbl_esc = QLabel("Escenas de OBS")
        lbl_esc.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12.5px; font-weight: 600;")
        obs_lay.addWidget(lbl_esc)
        self.marco_escenas = QWidget()
        self._lay_escenas = QHBoxLayout(self.marco_escenas)
        self._lay_escenas.setContentsMargins(0, 0, 0, 0)
        self._lay_escenas.setSpacing(8)
        obs_lay.addWidget(self.marco_escenas)
        lay.addWidget(card_obs)

        # Tarjeta Overlay + Browser Source (2 columnas)
        fila_media = QHBoxLayout()
        fila_media.setSpacing(14)

        card_ov = QFrame()
        card_ov.setObjectName("Card")
        ov_lay = QVBoxLayout(card_ov)
        ov_lay.setContentsMargins(18, 16, 18, 16)
        ov_lay.setSpacing(10)
        ov_lay.addWidget(etiqueta_seccion("Overlay de escritorio", "Dock flotante siempre visible sobre ventanas."))
        self.badge_overlay = PillBadge("Overlay: consultando…", TEXT_MUTED)
        ov_lay.addWidget(self.badge_overlay, 0, Qt.AlignmentFlag.AlignLeft)
        ov_btns = QHBoxLayout()
        btn_ov_on = QPushButton("Lanzar overlay")
        btn_ov_on.setProperty("variant", "primary")
        btn_ov_on.setIcon(svg_icon("overlay", "#FFFFFF", 15))
        btn_ov_on.clicked.connect(lambda: self._accion_overlay("abrir"))
        btn_ov_off = QPushButton("Detener overlay")
        btn_ov_off.setIcon(svg_icon("stop", DANGER, 14))
        btn_ov_off.clicked.connect(lambda: self._accion_overlay("cerrar"))
        ov_btns.addWidget(btn_ov_on)
        ov_btns.addWidget(btn_ov_off)
        ov_btns.addStretch(1)
        ov_lay.addLayout(ov_btns)

        card_bs = QFrame()
        card_bs.setObjectName("Card")
        bs_lay = QVBoxLayout(card_bs)
        bs_lay.setContentsMargins(18, 16, 18, 16)
        bs_lay.setSpacing(10)
        bs_hdr = QHBoxLayout()
        bs_hdr.addWidget(
            etiqueta_seccion(
                "Browser Source para OBS (Esfera Atenea)",
                "Muestra únicamente la esferita animada de Atenea con fondo transparente y color sincronizado.",
            ),
            1,
        )
        from app.ui.orb_widget import AteneaOrbWidget

        self.orbe_obs_preview = AteneaOrbWidget(44, interactivo=True, mostrar_particulas=False)
        self.orbe_obs_preview.setToolTip("Vista previa de la esfera de OBS · Clic derecho: cambiar color")
        self.orbe_obs_preview.color_cambiado.connect(self._cambiar_color_obs_preview)
        bs_hdr.addWidget(self.orbe_obs_preview)
        bs_lay.addLayout(bs_hdr)
        fila_url = QHBoxLayout()
        self.url_overlay = QLineEdit("http://127.0.0.1:8765/overlay")
        self.url_overlay.setReadOnly(True)
        btn_copiar_url = QPushButton("Copiar URL")
        btn_copiar_url.setIcon(svg_icon("copy", TEXT_PRIMARY, 14))
        btn_copiar_url.clicked.connect(self._copiar_url)
        fila_url.addWidget(self.url_overlay, 1)
        fila_url.addWidget(btn_copiar_url)
        bs_lay.addLayout(fila_url)
        bs_lay.addStretch(1)

        fila_media.addWidget(card_ov, 1)
        fila_media.addWidget(card_bs, 1)
        lay.addLayout(fila_media)

        # Tarjeta Chat del directo
        card_chat = QFrame()
        card_chat.setObjectName("Card")
        c_lay = QVBoxLayout(card_chat)
        c_lay.setContentsMargins(18, 16, 18, 16)
        c_lay.setSpacing(10)
        c_lay.addWidget(etiqueta_seccion("Chat del directo", "Conecta un canal de Twitch y monitorea mensajes en local."))

        fila_con = QHBoxLayout()
        self.canal_chat = QLineEdit()
        self.canal_chat.setPlaceholderText("Canal de Twitch (sin #)")
        btn_con = QPushButton("Conectar")
        btn_con.setProperty("variant", "primary")
        btn_con.clicked.connect(self._conectar_chat)
        fila_con.addWidget(self.canal_chat, 1)
        fila_con.addWidget(btn_con)
        c_lay.addLayout(fila_con)

        self.lista_chat = QListWidget()
        self.lista_chat.setFixedHeight(140)
        self.lista_chat.setStyleSheet(
            f"QListWidget {{ background-color: {BG_ELEVATED}; border: 1px solid {BORDER_SUBTLE}; border-radius: 10px; padding: 4px; }}"
        )
        c_lay.addWidget(self.lista_chat)

        fila_msg = QHBoxLayout()
        self.mensaje_chat = QLineEdit()
        self.mensaje_chat.setPlaceholderText("Enviar mensaje al búfer local del directo…")
        self.mensaje_chat.returnPressed.connect(self._enviar_chat_obs)
        btn_env = QPushButton("Enviar")
        btn_env.setIcon(svg_icon("send", TEXT_PRIMARY, 14))
        btn_env.clicked.connect(self._enviar_chat_obs)
        fila_msg.addWidget(self.mensaje_chat, 1)
        fila_msg.addWidget(btn_env)
        c_lay.addLayout(fila_msg)
        lay.addWidget(card_chat)
        lay.addStretch(1)

        self._aplicar_escenas_ui("")

    def _en_hilo(self, fn: Callable[[], None], nombre: str) -> None:
        threading.Thread(target=fn, daemon=True, name=nombre).start()

    def recargar(self) -> None:
        def tarea() -> None:
            estado: dict[str, Any] = {}
            overlay: dict[str, Any] = {}
            mensajes: list[Any] = []
            try:
                estado = self.api.obs_estado()
            except Exception:
                pass
            try:
                overlay = self.api.overlay_estado()
            except Exception:
                pass
            try:
                vals = self.api.obs_chat_mensajes().get("mensajes")
                if isinstance(vals, list):
                    mensajes = vals
            except Exception:
                pass
            self._puente.publicar(self._aplicar_estado, estado, overlay, mensajes)

        self._en_hilo(tarea, "atenea-obs-recargar")

    def _aplicar_escenas_ui(self, escena_actual: str) -> None:
        while self._lay_escenas.count():
            item = self._lay_escenas.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()
        for esc in self._escenas[:10]:
            b = QPushButton(esc)
            if esc == escena_actual:
                b.setProperty("variant", "primary")
            b.clicked.connect(lambda _=False, e=esc: self._accion_obs("escena", {"escena": e}))
            self._lay_escenas.addWidget(b)
        self._lay_escenas.addStretch(1)

    def _aplicar_estado(
        self, estado: dict[str, Any], overlay: dict[str, Any], mensajes: list[Any]
    ) -> None:
        if estado:
            conectado = bool(estado.get("conectado"))
            esc_actual = str(estado.get("escena_actual") or "")
            dir_txt = "en vivo" if estado.get("transmitiendo") else "inactivo"
            grab_txt = "grabando" if estado.get("grabando") else "en espera"
            self.badge_obs.set_estado(
                f"OBS {'conectado' if conectado else 'desconectado'} · {esc_actual or '—'} · {dir_txt} · {grab_txt}",
                SUCCESS if conectado else DANGER,
            )
            escenas = estado.get("escenas")
            if isinstance(escenas, list) and escenas:
                self._escenas = [str(e) for e in escenas]
            self._aplicar_escenas_ui(esc_actual)

        if overlay:
            activo = bool(overlay.get("activo") or overlay.get("visible"))
            self.badge_overlay.set_estado(
                "Overlay: visible" if activo else "Overlay: oculto",
                SUCCESS if activo else TEXT_MUTED,
            )

        self.lista_chat.clear()
        for m in mensajes[-20:]:
            if isinstance(m, dict):
                u = str(m.get("usuario") or "Espectador")
                t = str(m.get("texto") or "")
            else:
                u, t = "Espectador", str(m)
            self.lista_chat.addItem(f"{u}: {t[:180]}")

    def _accion_obs(self, accion: str, datos: dict[str, Any] | None = None) -> None:
        def tarea() -> None:
            try:
                resp = self.api.obs(accion, datos or {})
                self._puente.publicar(self._avisar, str(resp.get("mensaje") or f"OBS: {accion}"))
            except Exception as exc:
                self._puente.publicar(self._avisar, f"No pude ejecutar {accion} en OBS: {exc}")
            self.recargar()

        self._en_hilo(tarea, f"atenea-obs-{accion}")

    def _capturar(self) -> None:
        def tarea() -> None:
            try:
                resp = self.api.capturar_pantalla()
                self._puente.publicar(self._avisar, str(resp.get("mensaje") or "Captura solicitada"))
            except Exception as exc:
                self._puente.publicar(self._avisar, f"No pude capturar: {exc}")

        self._en_hilo(tarea, "atenea-captura")

    def _accion_overlay(self, accion: str) -> None:
        def tarea() -> None:
            try:
                self.api.overlay(accion)
                self._puente.publicar(self._avisar, f"Overlay {accion}")
            except Exception as exc:
                self._puente.publicar(self._avisar, f"No pude {accion} el overlay: {exc}")
            self.recargar()

        self._en_hilo(tarea, f"atenea-overlay-{accion}")

    def _copiar_url(self) -> None:
        cb = QGuiApplication.clipboard()
        if cb is not None:
            cb.setText(self.url_overlay.text())
        self._avisar("URL de Browser Source copiada")

    def actualizar_orbe_preview(self, emocion: str, color: str = "", hablando: bool = False) -> None:
        self.orbe_obs_preview.set_emocion(emocion, color)
        self.orbe_obs_preview.set_hablando(hablando)

    def _cambiar_color_obs_preview(self, emo: str) -> None:
        dur = 0 if emo == "automatico" else 60

        def tarea() -> None:
            try:
                self.api.actualizar_orbe(emocion=emo, duracion=dur)
            except Exception:
                pass

        self._en_hilo(tarea, "atenea-obs-orbe-color")

    def _conectar_chat(self) -> None:
        canal = self.canal_chat.text().strip().lstrip("#")
        if not canal:
            self._avisar("Escribe el canal de Twitch")
            return

        def tarea() -> None:
            try:
                resp = self.api.obs_chat_conectar(canal)
                self._puente.publicar(self._avisar, str(resp.get("mensaje") or f"Conectando a #{canal}"))
            except Exception as exc:
                self._puente.publicar(self._avisar, f"No pude conectar el chat: {exc}")

        self._en_hilo(tarea, "atenea-obs-chat-con")

    def _enviar_chat_obs(self) -> None:
        texto = self.mensaje_chat.text().strip()
        if not texto:
            return
        self.mensaje_chat.clear()

        def tarea() -> None:
            try:
                self.api.obs_chat_mensaje("Panel", texto)
                self.recargar()
            except Exception as exc:
                self._puente.publicar(self._avisar, f"No pude enviar el mensaje: {exc}")

        self._en_hilo(tarea, "atenea-obs-chat-msg")


class VistaRutinas(QWidget):
    """Cuadrícula 2x2 de rutinas rápidas enviadas al chat de Atenea."""

    def __init__(self, enviar_chat: Callable[[str], None], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll, lay = _scrollable_page()
        outer.addWidget(scroll)

        lay.addWidget(etiqueta_seccion(
            "Rutinas y automatizaciones",
            "Secuencias preparadas en lenguaje natural. Al activarlas se envían al orquestador por el chat.",
        ))

        grid = QGridLayout()
        grid.setSpacing(14)
        for idx, (nombre, frase, detalle, icono) in enumerate(RUTINAS):
            card = QFrame()
            card.setObjectName("Card")
            c_lay = QVBoxLayout(card)
            c_lay.setContentsMargins(18, 16, 18, 16)
            c_lay.setSpacing(10)

            top = QHBoxLayout()
            ico = QLabel()
            ico.setPixmap(svg_pixmap(icono, ACCENT_BRIGHT, 22))
            ico.setStyleSheet("background: transparent;")
            tit = QLabel(nombre)
            tit.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 14.5px; font-weight: 700; background: transparent;")
            top.addWidget(ico)
            top.addWidget(tit, 1)
            c_lay.addLayout(top)

            lbl_frase = QLabel(f"«{frase}»")
            lbl_frase.setStyleSheet(f"color: {CYAN}; font-size: 12.5px; font-weight: 600; background: transparent;")
            lbl_det = QLabel(detalle)
            lbl_det.setWordWrap(True)
            lbl_det.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12.5px; background: transparent;")
            c_lay.addWidget(lbl_frase)
            c_lay.addWidget(lbl_det, 1)

            btn = QPushButton("Ejecutar por voz")
            btn.setProperty("variant", "primary")
            btn.setIcon(svg_icon("play", "#FFFFFF", 14))
            btn.clicked.connect(lambda _=False, f=frase: enviar_chat(f))
            c_lay.addWidget(btn, 0, Qt.AlignmentFlag.AlignLeft)

            grid.addWidget(card, idx // 2, idx % 2)
        lay.addLayout(grid)
        lay.addStretch(1)


class VistaNotas(QWidget):
    """Notas locales persistidas en config/notas_locales.json."""

    def __init__(self, avisar: Callable[[str], None], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._avisar = avisar
        self._notas: list[dict[str, str]] = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(14)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        lay.addWidget(etiqueta_seccion(
            "Notas & Memoria rápida",
            "Notas de stream y recordatorios personales guardados localmente en config/notas_locales.json.",
        ))

        cuerpo = QHBoxLayout()
        cuerpo.setSpacing(14)

        card_lista = QFrame()
        card_lista.setObjectName("Card")
        card_lista.setFixedWidth(280)
        cl_lay = QVBoxLayout(card_lista)
        cl_lay.setContentsMargins(12, 12, 12, 12)
        cl_lay.setSpacing(8)
        self.lista_notas = QListWidget()
        self.lista_notas.currentRowChanged.connect(self._seleccionar_nota)
        btn_nueva = QPushButton("Nueva nota")
        btn_nueva.setIcon(svg_icon("plus", ACCENT_BRIGHT, 15))
        btn_nueva.clicked.connect(self._nueva_nota)
        cl_lay.addWidget(self.lista_notas, 1)
        cl_lay.addWidget(btn_nueva)
        cuerpo.addWidget(card_lista)

        card_ed = QFrame()
        card_ed.setObjectName("Card")
        ed_lay = QVBoxLayout(card_ed)
        ed_lay.setContentsMargins(16, 16, 16, 16)
        ed_lay.setSpacing(10)
        self.texto_nota = QPlainTextEdit()
        self.texto_nota.setPlaceholderText("Escribe aquí tu nota o guion de directo…")
        ed_lay.addWidget(self.texto_nota, 1)
        btns = QHBoxLayout()
        btn_guardar = QPushButton("Guardar nota")
        btn_guardar.setProperty("variant", "primary")
        btn_guardar.setIcon(svg_icon("check", "#FFFFFF", 15))
        btn_guardar.clicked.connect(self._guardar_nota)
        btn_borrar = QPushButton("Borrar nota")
        btn_borrar.setProperty("variant", "danger")
        btn_borrar.setIcon(svg_icon("trash", "#FFFFFF", 15))
        btn_borrar.clicked.connect(self._borrar_nota)
        btns.addWidget(btn_guardar)
        btns.addWidget(btn_borrar)
        btns.addStretch(1)
        ed_lay.addLayout(btns)
        cuerpo.addWidget(card_ed, 1)

        lay.addLayout(cuerpo, 1)
        self.cargar_notas()

    def cargar_notas(self) -> None:
        try:
            datos = json.loads(RUTA_NOTAS.read_text(encoding="utf-8"))
            self._notas = [n for n in datos if isinstance(n, dict)] if isinstance(datos, list) else []
        except Exception:
            self._notas = []
        self._mostrar_notas()

    def _mostrar_notas(self) -> None:
        self.lista_notas.blockSignals(True)
        self.lista_notas.clear()
        for nota in self._notas:
            txt = str(nota.get("texto") or "").replace("\n", " ")
            self.lista_notas.addItem(txt[:70] or "Nota sin texto")
        self.lista_notas.blockSignals(False)

    def _nueva_nota(self) -> None:
        self.lista_notas.clearSelection()
        self.lista_notas.setCurrentRow(-1)
        self.texto_nota.clear()
        self.texto_nota.setFocus()

    def _seleccionar_nota(self, fila: int) -> None:
        if 0 <= fila < len(self._notas):
            self.texto_nota.setPlainText(str(self._notas[fila].get("texto") or ""))

    def _guardar_nota(self) -> None:
        texto = self.texto_nota.toPlainText().strip()
        if not texto:
            return
        fila = self.lista_notas.currentRow()
        if 0 <= fila < len(self._notas):
            self._notas[fila]["texto"] = texto
        else:
            self._notas.append({
                "texto": texto,
                "creado": datetime.now().astimezone().isoformat(timespec="seconds"),
            })
            fila = len(self._notas) - 1
        try:
            RUTA_NOTAS.parent.mkdir(parents=True, exist_ok=True)
            RUTA_NOTAS.write_text(json.dumps(self._notas, ensure_ascii=False, indent=2), encoding="utf-8")
            self._mostrar_notas()
            self.lista_notas.setCurrentRow(fila)
            self._avisar("Nota guardada en local")
        except Exception as exc:
            self._avisar(f"No pude guardar la nota: {exc}")

    def _borrar_nota(self) -> None:
        fila = self.lista_notas.currentRow()
        if not (0 <= fila < len(self._notas)):
            return
        self._notas.pop(fila)
        try:
            RUTA_NOTAS.parent.mkdir(parents=True, exist_ok=True)
            RUTA_NOTAS.write_text(json.dumps(self._notas, ensure_ascii=False, indent=2), encoding="utf-8")
            self.texto_nota.clear()
            self._mostrar_notas()
            self._avisar("Nota borrada")
        except Exception as exc:
            self._avisar(f"No pude borrar la nota: {exc}")


class VistaRecordatorios(QWidget):
    """Recordatorios periódicos activos de bienestar y transmisión."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll, lay = _scrollable_page()
        outer.addWidget(scroll)

        lay.addWidget(etiqueta_seccion(
            "Recordatorios por Hora y Evento",
            "Avisos periódicos audibles o en pantalla mientras trabajas o transmites.",
        ))
        for nombre, detalle, icono in RECORDATORIOS:
            card = QFrame()
            card.setObjectName("Card")
            c_lay = QHBoxLayout(card)
            c_lay.setContentsMargins(18, 16, 18, 16)
            c_lay.setSpacing(14)

            ico = QLabel()
            ico.setPixmap(svg_pixmap(icono, CYAN, 24))
            ico.setStyleSheet("background: transparent;")
            c_lay.addWidget(ico)

            txt_col = QVBoxLayout()
            t = QLabel(nombre)
            t.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 14.5px; font-weight: 700; background: transparent;")
            d = QLabel(detalle)
            d.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12.5px; background: transparent;")
            txt_col.addWidget(t)
            txt_col.addWidget(d)
            c_lay.addLayout(txt_col, 1)

            c_lay.addWidget(PillBadge("Activo", SUCCESS))
            lay.addWidget(card)
        lay.addStretch(1)


class VistaIntegraciones(QWidget):
    """Integraciones locales y enlace directo a configuración de Spotify."""

    def __init__(
        self,
        api: Any,
        puente: PuenteHilos,
        abrir_config: Callable[[str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.api = api
        self._puente = puente
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll, lay = _scrollable_page()
        outer.addWidget(scroll)

        lay.addWidget(etiqueta_seccion(
            "Integraciones Locales",
            "Servicios vinculados a Atenea. Todas las credenciales se resguardan en tu equipo.",
        ))

        grid = QGridLayout()
        grid.setSpacing(14)

        self._badge_obs = PillBadge("Local · 4455", SUCCESS)
        self._badge_spotify = PillBadge("OAuth PKCE", TEXT_MUTED)

        tarjetas = (
            ("OBS Studio", "OBS WebSocket v5 en 127.0.0.1:4455 para escenas y grabación.", "obs", self._badge_obs, None),
            ("Spotify Web API", "Control multimedia y playlists vía OAuth PKCE local.", "spotify", self._badge_spotify, lambda: abrir_config("Spotify")),
            ("Discord", "Envío de notificaciones y alertas mediante webhooks locales.", "discord", PillBadge("Opcional", TEXT_MUTED), None),
            ("Telegram", "Bot de alertas privadas y recordatorios móviles.", "telegram", PillBadge("Opcional", TEXT_MUTED), None),
        )
        for idx, (nombre, detalle, icono, badge, accion) in enumerate(tarjetas):
            card = QFrame()
            card.setObjectName("Card")
            c_lay = QVBoxLayout(card)
            c_lay.setContentsMargins(18, 16, 18, 16)
            c_lay.setSpacing(10)

            top = QHBoxLayout()
            ico = QLabel()
            ico.setPixmap(svg_pixmap(icono, ACCENT_BRIGHT, 22))
            ico.setStyleSheet("background: transparent;")
            tit = QLabel(nombre)
            tit.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 14.5px; font-weight: 700; background: transparent;")
            top.addWidget(ico)
            top.addWidget(tit, 1)
            top.addWidget(badge)
            c_lay.addLayout(top)

            det = QLabel(detalle)
            det.setWordWrap(True)
            det.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12.5px; background: transparent;")
            c_lay.addWidget(det, 1)

            if accion is not None:
                btn = QPushButton("Configurar Spotify")
                btn.setProperty("variant", "primary")
                btn.setIcon(svg_icon("configuracion", "#FFFFFF", 14))
                btn.clicked.connect(accion)
                c_lay.addWidget(btn, 0, Qt.AlignmentFlag.AlignLeft)

            grid.addWidget(card, idx // 2, idx % 2)

        lay.addLayout(grid)
        lay.addStretch(1)

    def recargar(self) -> None:
        def tarea() -> None:
            sp_ok = False
            obs_ok = False
            try:
                cfg = self.api.configuracion()
                sp = cfg.get("spotify") or {}
                sp_ok = bool(sp.get("conectado") or sp.get("autorizado"))
            except Exception:
                pass
            try:
                obs_ok = bool(self.api.obs_estado().get("conectado"))
            except Exception:
                pass
            self._puente.publicar(self._aplicar, obs_ok, sp_ok)

        threading.Thread(target=tarea, daemon=True, name="atenea-integ").start()

    def _aplicar(self, obs_ok: bool, sp_ok: bool) -> None:
        self._badge_obs.set_estado("Conectado" if obs_ok else "En espera", SUCCESS if obs_ok else TEXT_MUTED)
        self._badge_spotify.set_estado("Conectado" if sp_ok else "Desconectado", SUCCESS if sp_ok else TEXT_MUTED)


class PanelVistas(QWidget):
    """Contenedor unificado de las 5 vistas complementarias (sin Notebook anidado)."""

    def __init__(
        self,
        master: QWidget | None,
        api: Any,
        *,
        avisar: Callable[[str], None],
        enviar_chat: Callable[[str], None],
        abrir_config: Callable[[str], None],
    ) -> None:
        super().__init__(master)
        self.api = api
        self._puente = PuenteHilos(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        barra = QHBoxLayout()
        barra.setContentsMargins(16, 10, 16, 0)
        barra.setSpacing(6)
        self.stack = QStackedWidget()
        self.vista_obs = VistaOBS(api, self._puente, avisar=avisar)
        self.vista_rutinas = VistaRutinas(enviar_chat)
        self.vista_notas = VistaNotas(avisar)
        self.vista_recordatorios = VistaRecordatorios()
        self.vista_integraciones = VistaIntegraciones(api, self._puente, abrir_config)

        self._vistas: dict[str, QWidget] = {
            "Overlays/OBS": self.vista_obs,
            "Rutinas": self.vista_rutinas,
            "Notas": self.vista_notas,
            "Recordatorios": self.vista_recordatorios,
            "Integraciones": self.vista_integraciones,
        }
        self._botones: dict[str, QPushButton] = {}
        for nombre, widget in self._vistas.items():
            self.stack.addWidget(widget)
            b = QPushButton(nombre)
            b.setProperty("variant", "seg")
            b.clicked.connect(lambda _=False, n=nombre: self.seleccionar(n))
            barra.addWidget(b)
            self._botones[nombre] = b
        barra.addStretch(1)
        lay.addLayout(barra)
        lay.addWidget(self.stack, 1)
        self.seleccionar("Overlays/OBS")
        self.recargar()

    def seleccionar(self, nombre: str) -> None:
        widget = self._vistas.get(nombre)
        if widget is None:
            return
        self.stack.setCurrentWidget(widget)
        for k, b in self._botones.items():
            b.setProperty("active", k == nombre)
            b.style().unpolish(b)
            b.style().polish(b)

    def recargar(self) -> None:
        self.vista_obs.recargar()
        self.vista_integraciones.recargar()
