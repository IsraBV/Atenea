"""Vista nativa PySide6 de Atenea DeskLink (Dispositivos — estilo TwinDesk).

Conecta iPhone, iPad, Android, Mac, Linux y otras PCs en red local sin nube:
- QR escaneable + PIN de 6 dígitos + URL LAN.
- Zona Drag & Drop para enviar archivos a dispositivos y ver recibidos.
- Portapapeles compartido en vivo.
- Permisos de control remoto (trackpad, teclado, pantalla en vivo).
- Llamadas y notificaciones (Web Companion + Android ADB).
"""
from __future__ import annotations

import os
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QDragEnterEvent, QDropEvent, QPainter, QPixmap
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.ui.api_client import ApiLocal
from app.ui.icons import svg_icon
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
)
from app.ui.widgets import PillBadge, PuenteHilos, ToggleSwitch


class WidgetQR(QWidget):
    """Renderiza un código QR nítido nativamente con QPainter usando ``qrcode``."""

    def __init__(self, tamano: int = 148, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(tamano, tamano)
        self._matriz: list[list[bool]] = []
        self._texto = ""

    def set_texto(self, texto: str) -> None:
        t = str(texto or "").strip()
        if t == self._texto:
            return
        self._texto = t
        self._matriz = []
        if t:
            try:
                import qrcode

                qr = qrcode.QRCode(border=2, box_size=1)
                qr.add_data(t)
                qr.make(fit=True)
                self._matriz = qr.get_matrix()
            except Exception:
                self._matriz = []
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.fillRect(self.rect(), QColor("#FFFFFF"))
        if not self._matriz:
            p.setPen(QColor("#52525B"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Inicia DeskLink\npara ver QR")
            p.end()
            return
        n = len(self._matriz)
        celda = min(self.width(), self.height()) / float(n)
        off_x = (self.width() - n * celda) / 2.0
        off_y = (self.height() - n * celda) / 2.0
        negro = QColor("#0A0A0F")
        for r, fila in enumerate(self._matriz):
            for c, activo in enumerate(fila):
                if activo:
                    p.fillRect(QRectF(off_x + c * celda, off_y + r * celda, celda + 0.3, celda + 0.3), negro)
        p.end()


class ZonaArrastrarArchivos(QFrame):
    """Zona Drag & Drop nativa de Windows Explorer -> Atenea DeskLink."""

    archivos_soltados = Signal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName("DeskDropZone")
        self._aplicar_estilo(False)
        self.setMinimumHeight(86)

        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.setSpacing(4)
        t1 = QLabel("Arrastra aquí cualquier archivo para enviarlo a tus dispositivos")
        t1.setAlignment(Qt.AlignmentFlag.AlignCenter)
        t1.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 13px; font-weight: 600; background: transparent; border: none;")
        t2 = QLabel("O haz clic para elegir archivos · Funciona con iPhone, Android, tablets y otras PCs")
        t2.setAlignment(Qt.AlignmentFlag.AlignCenter)
        t2.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11.5px; background: transparent; border: none;")
        lay.addWidget(t1)
        lay.addWidget(t2)

    def _aplicar_estilo(self, hover: bool) -> None:
        bg = "rgba(124, 92, 255, 0.16)" if hover else "rgba(124, 92, 255, 0.06)"
        bd = CYAN if hover else "rgba(124, 92, 255, 0.45)"
        self.setStyleSheet(
            f"QFrame#DeskDropZone {{ background-color: {bg}; border: 2px dashed {bd}; border-radius: 14px; }}"
        )

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._aplicar_estilo(True)

    def dragLeaveEvent(self, _event) -> None:
        self._aplicar_estilo(False)

    def dropEvent(self, event: QDropEvent) -> None:
        self._aplicar_estilo(False)
        rutas = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if rutas:
            self.archivos_soltados.emit(rutas)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            rutas, _ = QFileDialog.getOpenFileNames(self, "Elegir archivos para compartir en DeskLink")
            if rutas:
                self.archivos_soltados.emit(rutas)
        super().mouseReleaseEvent(event)


class VistaDispositivos(QWidget):
    """Vista principal de Atenea DeskLink (multi-dispositivo local estilo TwinDesk)."""

    def __init__(
        self,
        api: ApiLocal,
        puente: PuenteHilos,
        avisar: Callable[[str], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.api = api
        self._puente = puente
        self._avisar = avisar or (lambda _t: None)
        self._estado: dict[str, Any] = {}
        self._frame_ojos_busy = False
        self._construir()

        self._timer = QTimer(self)
        self._timer.setInterval(3000)
        self._timer.timeout.connect(self.recargar)
        self._timer.start()

        self._timer_ojos = QTimer(self)
        self._timer_ojos.setInterval(1200)
        self._timer_ojos.timeout.connect(self._tick_ojos)
        self._timer_ojos.start()
        self.recargar()

    def _en_hilo(self, fn: Callable[[], None], nombre: str) -> None:
        threading.Thread(target=fn, daemon=True, name=nombre).start()

    def _tarjeta(self) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("Card")
        card.setStyleSheet(
            f"QFrame#Card {{ background-color: {BG_SURFACE}; border: 1px solid {BORDER_SUBTLE}; border-radius: 16px; }}"
        )
        lay = QVBoxLayout(card)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)
        return card, lay

    def _construir(self) -> None:
        ext = QVBoxLayout(self)
        ext.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("background: transparent;")
        cont = QWidget()
        cont.setStyleSheet("background: transparent;")
        raiz = QVBoxLayout(cont)
        raiz.setContentsMargins(24, 20, 24, 24)
        raiz.setSpacing(16)

        # ---- Encabezado + Emparejamiento QR ----
        c_top, l_top = self._tarjeta()
        hdr = QHBoxLayout()
        tit_col = QVBoxLayout()
        t_lbl = QLabel("Atenea DeskLink · Dispositivos")
        t_lbl.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 18px; font-weight: 700;")
        s_lbl = QLabel("Conecta iPhone, iPad, Android y otras PCs en tu Wi-Fi local (sin nube ni cuentas).")
        s_lbl.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12.5px;")
        tit_col.addWidget(t_lbl)
        tit_col.addWidget(s_lbl)
        hdr.addLayout(tit_col, 1)

        self.badge_estado = PillBadge("Apagado", DANGER)
        hdr.addWidget(self.badge_estado)

        self.btn_toggle_hub = QPushButton("Iniciar DeskLink")
        self.btn_toggle_hub.setProperty("variant", "primary")
        self.btn_toggle_hub.setIcon(svg_icon("devices", "#FFFFFF", 14))
        self.btn_toggle_hub.clicked.connect(self._toggle_hub)
        hdr.addWidget(self.btn_toggle_hub)
        l_top.addLayout(hdr)

        body_top = QHBoxLayout()
        body_top.setSpacing(18)

        self.qr_widget = WidgetQR(148)
        qr_wrap = QFrame()
        qr_wrap.setStyleSheet("background: #FFFFFF; border-radius: 12px; padding: 6px;")
        ql = QVBoxLayout(qr_wrap)
        ql.setContentsMargins(6, 6, 6, 6)
        ql.addWidget(self.qr_widget)
        body_top.addWidget(qr_wrap, 0, Qt.AlignmentFlag.AlignTop)

        info_col = QVBoxLayout()
        info_col.setSpacing(8)
        self.lbl_url = QLabel("URL local: —")
        self.lbl_url.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_url.setStyleSheet(f"color: {CYAN}; font-size: 13.5px; font-weight: 600;")

        pin_row = QHBoxLayout()
        self.lbl_pin = QLabel("PIN: ——")
        self.lbl_pin.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_pin.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 16px; font-weight: 700; letter-spacing: 2px;")
        btn_pin = QPushButton("Nuevo PIN")
        btn_pin.setIcon(svg_icon("refresh", TEXT_SECONDARY, 12))
        btn_pin.clicked.connect(self._regenerar_pin)
        pin_row.addWidget(self.lbl_pin)
        pin_row.addWidget(btn_pin)
        pin_row.addStretch(1)

        # Permisos opt-in
        p1_row = QHBoxLayout()
        l_p1 = QLabel("Permitir control remoto de esta PC (Mouse, Teclado y Pantalla)")
        l_p1.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12.5px;")
        self.sw_control = ToggleSwitch()
        self.sw_control.toggled.connect(self._guardar_permisos)
        p1_row.addWidget(l_p1, 1)
        p1_row.addWidget(self.sw_control)

        p2_row = QHBoxLayout()
        l_p2 = QLabel("Sincronizar portapapeles (PC ↔ Dispositivos)")
        l_p2.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12.5px;")
        self.sw_clip = ToggleSwitch()
        self.sw_clip.setChecked(True)
        self.sw_clip.toggled.connect(self._guardar_permisos)
        p2_row.addWidget(l_p2, 1)
        p2_row.addWidget(self.sw_clip)

        info_col.addWidget(self.lbl_url)
        info_col.addLayout(pin_row)
        info_col.addLayout(p1_row)
        info_col.addLayout(p2_row)
        info_col.addStretch(1)
        body_top.addLayout(info_col, 1)
        l_top.addLayout(body_top)
        raiz.addWidget(c_top)

        # ---- Ojos de Atenea: cámara trasera del teléfono (solo cable USB) ----
        c_ojos, l_ojos = self._tarjeta()
        o_hdr = QHBoxLayout()
        o_tit = QLabel("Ojos de Atenea · cámara trasera del teléfono (USB)")
        o_tit.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 14px; font-weight: 700;")
        self.badge_ojos = PillBadge("Apagados", DANGER)
        self.btn_cable_ojos = QPushButton("Ojos por cable")
        self.btn_cable_ojos.setIcon(svg_icon("camera", TEXT_SECONDARY, 13))
        self.btn_cable_ojos.setToolTip(
            "Activa la cámara del Huawei por USB directo. Mantén la app Cámara abierta en el teléfono."
        )
        self.btn_cable_ojos.clicked.connect(self._toggle_cable_ojos)
        o_hdr.addWidget(o_tit, 1)
        o_hdr.addWidget(self.badge_ojos)
        o_hdr.addWidget(self.btn_cable_ojos)
        l_ojos.addLayout(o_hdr)

        o_body = QHBoxLayout()
        o_body.setSpacing(14)
        self.preview_ojos = QLabel("Sin imagen\ntodavía")
        self.preview_ojos.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # Horizontal/landscape preview: 320x180 (16:9)
        self.preview_ojos.setFixedSize(320, 180)
        self.preview_ojos.setStyleSheet(
            f"background: {BG_ELEVATED}; border: 1px solid {BORDER_SUBTLE}; "
            f"border-radius: 12px; color: {TEXT_MUTED}; font-size: 11.5px;"
        )
        self.preview_ojos.setCursor(Qt.CursorShape.PointingHandCursor)
        self.preview_ojos.mousePressEvent = self._ampliar_preview_ojos
        o_body.addWidget(self.preview_ojos)
        o_info = QVBoxLayout()
        o_info.setSpacing(4)
        self.lbl_ojos = QLabel(
            "Apagados. Conecta el Huawei por USB y pulsa «Ojos por cable». "
            "Mantén la app Cámara abierta en el teléfono."
        )
        self.lbl_ojos.setWordWrap(True)
        self.lbl_ojos.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12px;")
        o_info.addWidget(self.lbl_ojos)
        o_info.addStretch(1)
        o_body.addLayout(o_info, 1)
        l_ojos.addLayout(o_body)
        raiz.addWidget(c_ojos)

        # ---- Dispositivos conectados + Llamadas ----
        mid_row = QHBoxLayout()
        mid_row.setSpacing(14)

        c_devs, l_devs = self._tarjeta()
        d_hdr = QHBoxLayout()
        d_tit = QLabel("Dispositivos conectados (Wi-Fi + USB ADB)")
        d_tit.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 14px; font-weight: 700;")
        btn_ref = QPushButton("Refrescar")
        btn_ref.setIcon(svg_icon("refresh", TEXT_SECONDARY, 12))
        btn_ref.clicked.connect(self.recargar)
        d_hdr.addWidget(d_tit, 1)
        d_hdr.addWidget(btn_ref)
        l_devs.addLayout(d_hdr)
        self.box_devs = QVBoxLayout()
        self.box_devs.setSpacing(6)
        l_devs.addLayout(self.box_devs)
        l_devs.addStretch(1)
        mid_row.addWidget(c_devs, 1)

        c_call, l_call = self._tarjeta()
        c_tit = QLabel("Notificaciones y Llamadas (WhatsApp, Telegram, Teléfono)")
        c_tit.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 14px; font-weight: 700;")
        l_call.addWidget(c_tit)
        self.lbl_llamada = QLabel("Sin llamadas activas. Cuando te marquen aparecerá en el Overlay o di «contesta / cuelga» por voz.")
        self.lbl_llamada.setWordWrap(True)
        self.lbl_llamada.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 12px;")
        l_call.addWidget(self.lbl_llamada)
        self.box_notifs = QVBoxLayout()
        self.box_notifs.setSpacing(4)
        l_call.addLayout(self.box_notifs)
        l_call.addStretch(1)
        mid_row.addWidget(c_call, 1)
        raiz.addLayout(mid_row)

        # ---- Archivos Drag & Drop + Portapapeles ----
        c_files, l_files = self._tarjeta()
        f_hdr = QHBoxLayout()
        f_tit = QLabel("Archivos compartidos y Portapapeles")
        f_tit.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 14px; font-weight: 700;")
        btn_folder = QPushButton("Abrir carpeta recibidos")
        btn_folder.setIcon(svg_icon("folder", ACCENT_BRIGHT, 13))
        btn_folder.clicked.connect(self._abrir_carpeta_recibidos)
        f_hdr.addWidget(f_tit, 1)
        f_hdr.addWidget(btn_folder)
        l_files.addLayout(f_hdr)

        self.drop_zone = ZonaArrastrarArchivos()
        self.drop_zone.archivos_soltados.connect(self._compartir_archivos)
        l_files.addWidget(self.drop_zone)

        clip_row = QHBoxLayout()
        self.inp_clip = QLineEdit()
        self.inp_clip.setPlaceholderText("Enviar texto o enlace rápido al portapapeles de tus dispositivos...")
        btn_clip = QPushButton("Enviar a dispositivos")
        btn_clip.setIcon(svg_icon("copy", "#FFFFFF", 13))
        btn_clip.setProperty("variant", "primary")
        btn_clip.clicked.connect(self._enviar_clip)
        clip_row.addWidget(self.inp_clip, 1)
        clip_row.addWidget(btn_clip)
        l_files.addLayout(clip_row)

        self.box_archivos = QVBoxLayout()
        self.box_archivos.setSpacing(5)
        l_files.addLayout(self.box_archivos)
        raiz.addWidget(c_files)
        raiz.addStretch(1)

        scroll.setWidget(cont)
        ext.addWidget(scroll)

    def recargar(self) -> None:
        if not self.isVisible() and self._estado:
            return

        def _t() -> None:
            try:
                est = self.api.dispositivos_estado()
                self._puente.publicar(self._aplicar_estado, est)
            except Exception:
                pass

        self._en_hilo(_t, "atenea-dispositivos-estado")

    def _aplicar_estado(self, est: dict[str, Any]) -> None:
        if not isinstance(est, dict):
            return
        self._estado = est
        activo = bool(est.get("activo"))
        self.badge_estado.set_estado("Activo en LAN" if activo else "Apagado", SUCCESS if activo else DANGER)
        self.btn_toggle_hub.setText("Detener DeskLink" if activo else "Iniciar DeskLink")
        url = str(est.get("url") or "")
        pin = str(est.get("pin") or "")
        self.lbl_url.setText(f"URL local: {url}" if activo else "URL local: (inicia DeskLink para conectar)")
        self.lbl_pin.setText(f"PIN: {pin}" if pin else "PIN: ——")
        self.qr_widget.set_texto(str(est.get("url_qr") or "") if activo else "")

        self.sw_control.blockSignals(True)
        self.sw_control.setChecked(bool(est.get("permitir_control_remoto")))
        self.sw_control.blockSignals(False)
        self.sw_clip.blockSignals(True)
        self.sw_clip.setChecked(bool(est.get("sync_portapapeles", True)))
        self.sw_clip.blockSignals(False)

        # Ojos de Atenea (cámara trasera del teléfono - solo cable USB)
        ojos = est.get("ojos") or {}
        ojos_activos = bool(ojos.get("activo"))
        ojos_fresco = bool(ojos.get("fresco"))
        if ojos_fresco:
            self.badge_ojos.set_estado("En vivo", SUCCESS)
            ancho, alto = ojos.get("ancho") or 0, ojos.get("alto") or 0
            self.lbl_ojos.setText(
                f"Recibiendo {ancho}×{alto} a {ojos.get('fps', 0)} fps desde "
                f"{ojos.get('dispositivo') or 'el teléfono'}. Atenea está viendo por la "
                "cámara trasera en este instante."
            )
        elif ojos_activos:
            self.badge_ojos.set_estado("Esperando", CYAN)
            self.lbl_ojos.setText(
                "Ojos por cable activados, esperando la primera imagen. "
                "Mantén la app Cámara abierta en el Huawei."
            )
        else:
            self.badge_ojos.set_estado("Apagados", DANGER)
            self.lbl_ojos.setText(
                "Apagados. Conecta el Huawei por USB y pulsa «Ojos por cable». "
                "Mantén la app Cámara abierta en el teléfono."
            )
        # Cable mode indicator
        modo_cable = str(ojos.get("modo") or "companion") == "cable"
        if modo_cable:
            self.btn_cable_ojos.setText("Apagar cable")
            self.btn_cable_ojos.setProperty("variant", "danger")
            self.btn_cable_ojos.setIcon(svg_icon("camera", "#FFFFFF", 13))
        else:
            self.btn_cable_ojos.setText("Ojos por cable")
            self.btn_cable_ojos.setProperty("variant", "")
            self.btn_cable_ojos.setIcon(svg_icon("camera", TEXT_SECONDARY, 13))
        self.btn_cable_ojos.style().unpolish(self.btn_cable_ojos)
        self.btn_cable_ojos.style().polish(self.btn_cable_ojos)
        if not ojos_fresco:
            actual = self.preview_ojos.pixmap()
            if actual is None or actual.isNull():
                self.preview_ojos.setText("Sin imagen\ntodavía")

        # Lista de dispositivos
        self._limpiar_layout(self.box_devs)
        devs = est.get("dispositivos") or []
        if not devs:
            lbl = QLabel("Escanea el QR desde tu celular/tablet o conecta un Android por USB.")
            lbl.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 12px;")
            lbl.setWordWrap(True)
            self.box_devs.addWidget(lbl)
        else:
            for d in devs:
                fila = QLabel(
                    f"●  {d.get('nombre', 'Dispositivo')}  ·  {d.get('plataforma', '')}  "
                    f"({'En línea' if d.get('conectado') else 'Emparejado'})"
                )
                fila.setStyleSheet(
                    f"color: {SUCCESS if d.get('conectado') else TEXT_SECONDARY}; "
                    f"background: {BG_ELEVATED}; border: 1px solid {BORDER_SUBTLE}; border-radius: 10px; padding: 7px 10px; font-size: 12px;"
                )
                self.box_devs.addWidget(fila)

        # Llamadas y avisos
        llamada = est.get("llamada_activa")
        if isinstance(llamada, dict):
            self.lbl_llamada.setText(f"📞 Llamada entrante: {llamada.get('titulo', '')} ({llamada.get('hora', '')})")
            self.lbl_llamada.setStyleSheet(f"color: {SUCCESS}; font-size: 13px; font-weight: 700;")
        else:
            self.lbl_llamada.setText("Sin llamadas activas.")
            self.lbl_llamada.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 12.5px;")

        self._limpiar_layout(self.box_notifs)
        for n in reversed((est.get("notificaciones") or [])[-5:]):
            nl = QLabel(f"[{n.get('hora', '')}] {n.get('titulo', '')}: {n.get('cuerpo', '')}")
            nl.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 11.5px;")
            nl.setWordWrap(True)
            self.box_notifs.addWidget(nl)

        # Archivos
        self._limpiar_layout(self.box_archivos)
        rec = est.get("recibidos") or []
        comp = est.get("compartidos") or []
        for a in reversed(rec[-5:]):
            al = QLabel(f"⬇ Recibido de {a.get('origen', '?')}: {a.get('nombre', '')} ({a.get('tamano_kb', 1)} KB)")
            al.setStyleSheet(f"color: {CYAN}; font-size: 12px;")
            self.box_archivos.addWidget(al)
        for a in reversed(comp[-5:]):
            al = QLabel(f"⬆ Compartido a dispositivos: {a.get('nombre', '')} ({a.get('tamano_kb', 1)} KB)")
            al.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12px;")
            self.box_archivos.addWidget(al)

    @staticmethod
    def _limpiar_layout(lay: QVBoxLayout) -> None:
        while lay.count():
            it = lay.takeAt(0)
            if it and it.widget():
                it.widget().deleteLater()

    # --- Ojos de Atenea: cámara trasera del teléfono -------------------------
    def _tick_ojos(self) -> None:
        if not self.isVisible():
            return
        ojos = self._estado.get("ojos") or {}
        if not ojos.get("activo") or not ojos.get("fresco"):
            return
        if self._frame_ojos_busy:
            return
        self._frame_ojos_busy = True

        def _t() -> None:
            try:
                datos = self.api.ojos_frame()
                self._puente.publicar(self._aplicar_frame_ojos, datos)
            except Exception:
                pass
            finally:
                self._frame_ojos_busy = False

        self._en_hilo(_t, "atenea-ojos-frame")

    @staticmethod
    def _pixmap_horizontal(pix: "QPixmap") -> "QPixmap":
        """Rota frames verticales (screenshot de tel?fono) a horizontal para la vista."""
        if pix.isNull():
            return pix
        if pix.height() > pix.width():
            from PySide6.QtGui import QTransform
            return pix.transformed(QTransform().rotate(90), Qt.TransformationMode.SmoothTransformation)
        return pix

    def _aplicar_frame_ojos(self, datos: bytes) -> None:
        if not isinstance(datos, (bytes, bytearray)) or not datos:
            return
        pix = QPixmap()
        if pix.loadFromData(bytes(datos)):
            pix = self._pixmap_horizontal(pix)
            self.preview_ojos.setPixmap(
                pix.scaled(
                    self.preview_ojos.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )

    def _ampliar_preview_ojos(self, event) -> None:
        """Abre un di?logo con la imagen en vivo a tama?o completo (horizontal)."""
        pixmap = self.preview_ojos.pixmap()
        if not pixmap or pixmap.isNull():
            return
        from PySide6.QtWidgets import QDialog, QVBoxLayout, QLabel
        from PySide6.QtCore import Qt, QTimer

        dlg = QDialog(self)
        dlg.setWindowTitle("C?mara del Huawei - Vista ampliada")
        dlg.setModal(False)  # no bloquea la app; permite seguir actualizando
        dlg.resize(960, 540)
        dlg.setMinimumSize(640, 360)
        dlg.setStyleSheet(f"background: {BG_ELEVATED};")

        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(8, 8, 8, 8)
        lbl = QLabel()
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setStyleSheet("background: #000; border-radius: 8px;")
        lay.addWidget(lbl)

        ultimo = {"px": pixmap}

        def _pintar(px: QPixmap) -> None:
            if px is None or px.isNull():
                return
            px = self._pixmap_horizontal(px)
            ultimo["px"] = px
            lbl.setPixmap(px.scaled(
                lbl.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            ))

        _pintar(pixmap)

        # refresco en vivo mientras la vista grande est? abierta
        timer = QTimer(dlg)
        timer.setInterval(700)
        busy = {"v": False}

        def _aplicar(datos: bytes) -> None:
            if not isinstance(datos, (bytes, bytearray)) or not datos:
                return
            px = QPixmap()
            if px.loadFromData(bytes(datos)):
                _pintar(px)
                # tambi?n mantiene fresca la miniatura
                self._aplicar_frame_ojos(datos)

        def _tick() -> None:
            if busy["v"]:
                return
            ojos = self._estado.get("ojos") or {}
            if not ojos.get("activo"):
                return
            busy["v"] = True

            def _t() -> None:
                try:
                    datos = self.api.ojos_frame()
                    self._puente.publicar(_aplicar, datos)
                except Exception:
                    pass
                finally:
                    busy["v"] = False

            self._en_hilo(_t, "atenea-ojos-frame-dialog")

        timer.timeout.connect(_tick)
        timer.start()

        orig_resize = dlg.resizeEvent

        def _on_resize(ev) -> None:
            cur = ultimo.get("px")
            if cur and not cur.isNull():
                cur = self._pixmap_horizontal(cur)
                lbl.setPixmap(cur.scaled(
                    lbl.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                ))
            if orig_resize:
                orig_resize(ev)

        dlg.resizeEvent = _on_resize  # type: ignore[assignment]
        dlg.destroyed.connect(timer.stop)
        dlg.show()

    def _toggle_cable_ojos(self) -> None:
        ojos = self._estado.get("ojos") or {}
        en_cable = str(ojos.get("modo") or "companion") == "cable"

        def _t() -> None:
            try:
                if en_cable:
                    res = self.api.ojos_cable_detener()
                    self._puente.publicar(self._avisar, "Ojos por cable detenidos")
                else:
                    res = self.api.ojos_cable_iniciar()
                    self._puente.publicar(
                        self._avisar,
                        "Iniciando ojos por cable: mantén la Cámara del teléfono abierta",
                    )
                if isinstance(res, dict):
                    self._puente.publicar(self._aplicar_estado, self._estado_con_ojos(res))
            except Exception as exc:
                self._puente.publicar(self._avisar, f"Error en ojos por cable: {exc}")
            finally:
                self._puente.publicar(self.recargar)

        self._en_hilo(_t, "atenea-ojos-cable-toggle")

    def _estado_con_ojos(self, ojos: dict[str, Any]) -> dict[str, Any]:
        est = dict(self._estado)
        est["ojos"] = ojos
        return est

    def _toggle_hub(self) -> None:
        activo = bool(self._estado.get("activo"))

        def _t() -> None:
            try:
                est = self.api.dispositivos_detener() if activo else self.api.dispositivos_iniciar()
                self._puente.publicar(self._aplicar_estado, est)
                self._puente.publicar(
                    self._avisar,
                    "DeskLink detenido" if activo else f"DeskLink activo en {est.get('url', '')}",
                )
            except Exception as exc:
                self._puente.publicar(self._avisar, f"Error en DeskLink: {exc}")

        self._en_hilo(_t, "atenea-dispositivos-toggle")

    def _regenerar_pin(self) -> None:
        def _t() -> None:
            try:
                est = self.api.dispositivos_nuevo_pin()
                self._puente.publicar(self._aplicar_estado, est)
                self._puente.publicar(self._avisar, f"Nuevo PIN generado: {est.get('pin', '')}")
            except Exception as exc:
                self._puente.publicar(self._avisar, f"No pude cambiar el PIN: {exc}")

        self._en_hilo(_t, "atenea-dispositivos-pin")

    def _guardar_permisos(self) -> None:
        ctrl = bool(self.sw_control.isChecked())
        clip = bool(self.sw_clip.isChecked())

        def _t() -> None:
            try:
                est = self.api.dispositivos_permisos(
                    permitir_control_remoto=ctrl,
                    sync_portapapeles=clip,
                )
                self._puente.publicar(self._aplicar_estado, est)
            except Exception:
                pass

        self._en_hilo(_t, "atenea-dispositivos-permisos")

    def _compartir_archivos(self, rutas: list[str]) -> None:
        def _t() -> None:
            for r in rutas:
                try:
                    res = self.api.dispositivos_compartir_archivo(r)
                    nom = (res.get("archivo") or {}).get("nombre") or Path(r).name
                    self._puente.publicar(self._avisar, f"Compartido en DeskLink: {nom}")
                except Exception as exc:
                    self._puente.publicar(self._avisar, f"Error compartiendo archivo: {exc}")
            self.recargar()

        self._en_hilo(_t, "atenea-dispositivos-compartir")

    def _enviar_clip(self) -> None:
        txt = self.inp_clip.text().strip()
        if not txt:
            return
        self.inp_clip.clear()

        def _t() -> None:
            try:
                res = self.api.dispositivos_enviar_portapapeles(txt)
                self._puente.publicar(self._avisar, f"Enviado a {res.get('enviados', 0)} dispositivo(s)")
            except Exception as exc:
                self._puente.publicar(self._avisar, f"Error al enviar texto: {exc}")

        self._en_hilo(_t, "atenea-dispositivos-clip")

    def _accion_llamada(self, accion: str) -> None:
        def _t() -> None:
            try:
                res = self.api.dispositivos_llamada(accion)
                self._puente.publicar(self._avisar, str(res.get("mensaje") or "Listo"))
                self.recargar()
            except Exception as exc:
                self._puente.publicar(self._avisar, f"Error de llamada: {exc}")

        self._en_hilo(_t, "atenea-dispositivos-llamada")

    def _abrir_carpeta_recibidos(self) -> None:
        carpeta = str(self._estado.get("carpeta_recibidos") or (Path.home() / "Downloads" / "Atenea_Recibidos"))
        Path(carpeta).mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(carpeta)  # nosec B606
        except Exception:
            pass
