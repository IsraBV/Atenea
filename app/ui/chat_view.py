"""Vista de Chat completa de Atenea: Subpanel Chats/Proyectos, Burbujas Markdown,
razonamiento en streaming, cola TTS secuencial, drag & drop nativo y micrófono.
"""
from __future__ import annotations

import base64
import html
import io
import mimetypes
import os
import queue
import re
import threading
import uuid
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QBuffer, QEvent, QIODevice, QMimeData, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QDragEnterEvent,
    QDropEvent,
    QGuiApplication,
    QImage,
    QKeyEvent,
    QPixmap,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from app.ui.api_client import _hora_relativa
from app.ui.icons import svg_icon, svg_pixmap
from app.ui.orb_widget import AteneaOrbWidget
from app.ui.react_bits_qt import (
    AnimatedPromptBar,
    AuroraHeroCanvas,
    MagicBentoCard,
    ShinyTextLabel,
)
from app.ui.theme import (
    ACCENT,
    ACCENT_BRIGHT,
    BG_BASE,
    BG_CODE,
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
from app.ui.widgets import ConfirmModal, PuenteHilos
from core.adjuntos_chat import MAX_ADJUNTO_CHAT_BYTES

_EXT_IMAGEN = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")
_EXT_TEXTO = {
    ".txt", ".md", ".py", ".js", ".ts", ".tsx", ".jsx", ".json", ".csv",
    ".html", ".xml", ".yaml", ".yml", ".sql", ".toml", ".ini", ".css", ".log",
}
_BLOQUE_CODIGO_RE = re.compile(r"```([a-zA-Z0-9_+-]*)\n?(.*?)```", re.DOTALL)

# El servidor rechaza data URLs de más de 6.000.000 de caracteres. Comprimimos
# antes de codificar para que una captura pegada nunca llegue a descartarse.
_MAX_DATA_URL_IMAGEN = 5_500_000
_LADO_MAX_IMAGEN = 1800


def _codificar_imagen(imagen: QImage, nombre: str) -> tuple[str, str]:
    """Convierte un QImage a data URL JPEG dentro del límite aceptado por /chat."""
    if imagen.isNull():
        raise ValueError("La imagen está vacía")
    ancho, alto = imagen.width(), imagen.height()
    lado = max(ancho, alto)
    if lado > _LADO_MAX_IMAGEN:
        imagen = imagen.scaled(
            _LADO_MAX_IMAGEN,
            max(1, int(alto * _LADO_MAX_IMAGEN / lado)),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    if imagen.format() != QImage.Format.Format_RGB888:
        imagen = imagen.convertToFormat(QImage.Format.Format_RGB888)
    calidad = 88
    while True:
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        if not imagen.save(buf, "JPEG", calidad):
            raise ValueError("No pude codificar la imagen")
        b64 = base64.b64encode(bytes(buf.data())).decode("ascii")
        if len(b64) <= _MAX_DATA_URL_IMAGEN or calidad <= 50:
            return f"data:image/jpeg;base64,{b64}", nombre
        calidad -= 10


def _mime_a_imagen(mime: QMimeData | None) -> tuple[str, str] | None:
    """Extrae una imagen pegada/soltada, ya sea QImage o archivo local."""
    if mime is None:
        return None
    if mime.hasImage():
        imagen = mime.imageData()
        if isinstance(imagen, QImage) and not imagen.isNull():
            try:
                return _codificar_imagen(imagen, "imagen_portapapeles.jpg")
            except Exception:
                pass
    for url in mime.urls() or []:
        ruta = url.toLocalFile()
        if not ruta or not ruta.lower().endswith(_EXT_IMAGEN):
            continue
        try:
            imagen = QImage(ruta)
            if not imagen.isNull():
                return _codificar_imagen(imagen, Path(ruta).name)
        except Exception:
            pass
    return None


def _inline_markdown_html(texto: str) -> str:
    """Convierte inline markdown básico a HTML escapado sin alterar el texto fuente."""
    escapado = html.escape(texto)
    escapado = re.sub(
        r"`([^`]+)`",
        rf'<code style="background:{BG_CODE}; color:{CYAN}; padding:1px 5px; border-radius:4px; font-family:Consolas, monospace;">\1</code>',
        escapado,
    )
    escapado = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escapado)
    escapado = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<i>\1</i>", escapado)
    return escapado


def _fragmento_markdown_a_html(texto: str) -> str:
    """Convierte párrafos, encabezados, listas y citas a HTML limpio."""
    lineas_html: list[str] = []
    en_lista = False
    for linea in texto.splitlines():
        s = linea.strip()
        if s.startswith(("- ", "* ")) or re.match(r"^\d+\.\s+", s):
            if not en_lista:
                lineas_html.append('<ul style="margin:4px 0 4px 18px; padding:0;">')
                en_lista = True
            cuerpo = re.sub(r"^(?:[-*]|\d+\.)\s+", "", s)
            lineas_html.append(f"<li style='margin:2px 0;'>{_inline_markdown_html(cuerpo)}</li>")
            continue
        if en_lista:
            lineas_html.append("</ul>")
            en_lista = False
        if s.startswith("### "):
            lineas_html.append(f"<div style='font-size:14px; font-weight:700; margin:6px 0 3px; color:{ACCENT_BRIGHT};'>{_inline_markdown_html(s[4:])}</div>")
        elif s.startswith("## "):
            lineas_html.append(f"<div style='font-size:15px; font-weight:700; margin:8px 0 4px; color:{TEXT_PRIMARY};'>{_inline_markdown_html(s[3:])}</div>")
        elif s.startswith("# "):
            lineas_html.append(f"<div style='font-size:16.5px; font-weight:800; margin:8px 0 4px; color:{TEXT_PRIMARY};'>{_inline_markdown_html(s[2:])}</div>")
        elif s.startswith("> "):
            lineas_html.append(
                f"<div style='border-left:3px solid {ACCENT}; padding-left:10px; margin:4px 0; color:{TEXT_SECONDARY};'>{_inline_markdown_html(s[2:])}</div>"
            )
        elif not s:
            lineas_html.append("<div style='height:6px;'></div>")
        else:
            lineas_html.append(f"<div style='margin:2px 0; line-height:1.45;'>{_inline_markdown_html(linea)}</div>")
    if en_lista:
        lineas_html.append("</ul>")
    return "".join(lineas_html)


def _es_bloque_diff(lenguaje: str, codigo: str) -> bool:
    if (lenguaje or "").strip().lower() == "diff":
        return True
    return ("--- a/" in codigo and "+++ b/" in codigo) or ("\n@@ " in codigo) or codigo.startswith("@@ ")


def _diff_a_html(codigo: str) -> str:
    """Resalta líneas de un unified diff en verde (+), rojo (-) y cian (@@)."""
    lineas_html: list[str] = []
    for lin in codigo.rstrip("\n").splitlines():
        esc = html.escape(lin).replace(" ", "&nbsp;")
        if lin.startswith("+++") or lin.startswith("---"):
            lineas_html.append(f'<div style="color:{TEXT_MUTED}; font-weight:600;">{esc}</div>')
        elif lin.startswith("@@"):
            lineas_html.append(f'<div style="color:{CYAN}; font-weight:600;">{esc}</div>')
        elif lin.startswith("+"):
            lineas_html.append(
                f'<div style="color:{SUCCESS}; background:rgba(46, 204, 113, 0.12);">{esc}</div>'
            )
        elif lin.startswith("-"):
            lineas_html.append(
                f'<div style="color:{DANGER}; background:rgba(231, 76, 60, 0.14);">{esc}</div>'
            )
        else:
            lineas_html.append(f'<div style="color:#C8BFFF;">{esc or "&nbsp;"}</div>')
    return "".join(lineas_html)


class CodeBlockCard(QFrame):
    """Tarjeta de bloque de código con etiqueta de lenguaje y botón copiar inline."""

    def __init__(
        self,
        codigo: str,
        lenguaje: str,
        al_copiar: Callable[[str], None],
        *,
        no_ejecutado: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("CodeBlock")
        self._codigo = codigo
        self._al_copiar = al_copiar

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        head = QFrame()
        head.setStyleSheet(
            f"QFrame {{ background-color: #161329; border-bottom: 1px solid {BORDER_SUBTLE}; "
            "border-top-left-radius: 10px; border-top-right-radius: 10px; }}"
        )
        h_lay = QHBoxLayout(head)
        h_lay.setContentsMargins(12, 5, 8, 5)
        lbl_lang = QLabel((lenguaje or "código").lower())
        lbl_lang.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11.5px; font-family: Consolas, monospace; background: transparent;")
        lbl_estado: QLabel | None = None
        if no_ejecutado:
            lbl_estado = QLabel("No ejecutado")
            lbl_estado.setToolTip(
                "Este bloque se mostró como texto; no hay evidencia de que se ejecutara."
            )
            lbl_estado.setStyleSheet(
                f"color: {WARNING}; font-size: 10.5px; background: transparent;"
            )
        self._btn_copy = QPushButton("Copiar código")
        self._btn_copy.setProperty("variant", "ghost")
        self._btn_copy.setIcon(svg_icon("copy", TEXT_SECONDARY, 14))
        self._btn_copy.setStyleSheet("padding: 3px 8px; font-size: 11.5px;")
        self._btn_copy.clicked.connect(self._copiar)
        h_lay.addWidget(lbl_lang)
        if lbl_estado is not None:
            h_lay.addWidget(lbl_estado)
        h_lay.addStretch(1)
        h_lay.addWidget(self._btn_copy)
        lay.addWidget(head)

        if _es_bloque_diff(lenguaje, codigo):
            lbl_code = QLabel(_diff_a_html(codigo))
            lbl_code.setTextFormat(Qt.TextFormat.RichText)
        else:
            lbl_code = QLabel(codigo.rstrip("\n"))
        lbl_code.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lbl_code.setWordWrap(True)
        lbl_code.setStyleSheet(
            "color: #C8BFFF; font-family: 'Cascadia Code', Consolas, monospace; "
            "font-size: 12.5px; padding: 10px 12px; background: transparent;"
        )
        lay.addWidget(lbl_code)

    def _copiar(self) -> None:
        self._al_copiar(self._codigo)
        self._btn_copy.setText("Copiado")
        self._btn_copy.setIcon(svg_icon("check", SUCCESS, 14))
        QTimer.singleShot(1600, self._restaurar)

    def _restaurar(self) -> None:
        try:
            self._btn_copy.setText("Copiar código")
            self._btn_copy.setIcon(svg_icon("copy", TEXT_SECONDARY, 14))
        except Exception:
            pass


def _paso_interno(texto: Any) -> bool:
    nombre = str(texto or "").strip().casefold()
    return (
        nombre.startswith("analyzed user prompt")
        or nombre == "thinking conversational response"
        or nombre == "compact conversational reply"
    )


def _pasos_visibles(pasos: list[dict[str, Any]]) -> list[dict[str, Any]]:
    visibles: list[dict[str, Any]] = []
    indices: dict[tuple[str, ...], int] = {}
    for paso in pasos:
        if not isinstance(paso, dict) or _paso_interno(paso.get("texto")):
            continue
        tipo = str(paso.get("tipo") or "etapa")
        if tipo == "actividad":
            clave = (
                tipo,
                str(paso.get("categoria") or ""),
                str(paso.get("texto") or ""),
                str(paso.get("recurso") or ""),
            )
        else:
            clave = (tipo, str(paso.get("texto") or paso.get("etapa") or ""))
        existente = indices.get(clave)
        if existente is None:
            indices[clave] = len(visibles)
            visibles.append(dict(paso))
        else:
            visibles[existente].update(paso)
    return visibles


def _titulo_proceso(pasos: list[dict[str, Any]], *, en_vivo: bool) -> str:
    estados_activos = {"en_curso", "search", "reading", "think"}
    activos = [
        p for p in pasos if str(p.get("estado") or "") in estados_activos
    ]
    if activos:
        acciones_en_curso = any(
            p.get("tipo") == "actividad"
            or str(p.get("texto") or "").casefold().startswith(
                (
                    "ejecutando",
                    "leyendo",
                    "editando",
                    "buscando",
                    "creando",
                    "escribiendo",
                    "compilando",
                    "running",
                    "reading",
                    "editing",
                    "searching",
                    "creating",
                    "installing",
                )
            )
            for p in activos
        )
        if acciones_en_curso:
            return "En proceso"
        return "Analizando"
    if any(
        p.get("estado") == "ack"
        and p.get("categoria") == "terminal_propuesta"
        for p in pasos
    ):
        return "Esperando confirmación"
    acciones = sum(1 for p in pasos if p.get("tipo") == "actividad")
    if acciones:
        sustantivo = "acción" if acciones == 1 else "acciones"
        return f"{'Actividad en vivo' if en_vivo else 'Proceso'} · {acciones} {sustantivo}"
    return f"{'Analizando' if en_vivo else 'Proceso'} · {len(pasos)} pasos"


class PasoReasoningAccordion(QFrame):
    """Acordeón colapsable de pasos / razonamiento (React Bits ThoughtLine + Stepper + StatusMark)."""

    def __init__(
        self,
        titulo: str,
        pasos: list[dict[str, Any]],
        abierto: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ReasoningCard")
        self.setStyleSheet(
            f"QFrame#ReasoningCard {{ background-color: #111216; border: 1px solid {BORDER_SUBTLE}; border-radius: 12px; }}"
        )
        self._abierto = abierto
        self._en_curso = False
        self._shimmer_pos = -0.25
        self._timer_shimmer = QTimer(self)
        self._timer_shimmer.setInterval(32)
        self._timer_shimmer.timeout.connect(self._tick_shimmer)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(6)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)

        self._btn_toggle = QPushButton(titulo)
        self._btn_toggle.setProperty("variant", "ghost")
        self._btn_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_toggle.setIcon(svg_icon("chevron_down" if abierto else "chevron_right", ACCENT_BRIGHT, 14))
        self._btn_toggle.setStyleSheet(
            f"text-align: left; font-size: 12px; font-weight: 600; color: {TEXT_PRIMARY}; padding: 2px 4px; border: none;"
        )
        self._btn_toggle.clicked.connect(self._alternar)
        head.addWidget(self._btn_toggle, 1)

        self._badge_resumen = QLabel("")
        self._badge_resumen.setStyleSheet(
            f"color: {TEXT_MUTED}; font-family: Consolas, monospace; font-size: 10.5px; "
            "background: rgba(255,255,255,0.04); border: 1px solid rgba(255,255,255,0.07); "
            "border-radius: 6px; padding: 1px 6px;"
        )
        self._badge_resumen.setVisible(False)
        head.addWidget(self._badge_resumen)
        lay.addLayout(head)

        self._sep = QFrame()
        self._sep.setFixedHeight(1)
        self._sep.setStyleSheet(f"background-color: {BORDER_SUBTLE}; border: none;")
        self._sep.setVisible(abierto)
        lay.addWidget(self._sep)

        self._cuerpo_scroll = QScrollArea()
        self._cuerpo_scroll.setWidgetResizable(True)
        self._cuerpo_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._cuerpo_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._cuerpo_scroll.setStyleSheet("background: transparent; border: none;")

        self._cuerpo = QWidget()
        self._cuerpo.setStyleSheet("background: transparent;")
        self._cuerpo_lay = QVBoxLayout(self._cuerpo)
        self._cuerpo_lay.setContentsMargins(2, 4, 2, 4)
        self._cuerpo_lay.setSpacing(6)
        self._cuerpo_scroll.setWidget(self._cuerpo)
        self._cuerpo_scroll.setVisible(abierto)
        lay.addWidget(self._cuerpo_scroll)
        self.actualizar_pasos(pasos)

    def _tick_shimmer(self) -> None:
        self._shimmer_pos += 0.03
        if self._shimmer_pos > 1.35:
            self._shimmer_pos = -0.35
        self.update()

    def paintEvent(self, event: Any) -> None:
        super().paintEvent(event)
        if not self._en_curso:
            return
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(1.0, 1.0, w - 2.0, self.height() - 2.0), 12.0, 12.0)
        p.setClipPath(clip)
        lg = QLinearGradient(0.0, 0.0, w, 0.0)
        c0 = max(0.0, min(1.0, self._shimmer_pos - 0.18))
        c1 = max(0.0, min(1.0, self._shimmer_pos))
        c2 = max(0.0, min(1.0, self._shimmer_pos + 0.18))
        lg.setColorAt(0.0, QColor(110, 123, 242, 0))
        if c0 > 0.01:
            lg.setColorAt(c0, QColor(110, 123, 242, 0))
        lg.setColorAt(c1, QColor(165, 176, 255, 230))
        if c2 < 0.99:
            lg.setColorAt(c2, QColor(56, 189, 248, 0))
        lg.setColorAt(1.0, QColor(56, 189, 248, 0))
        p.fillRect(QRectF(1.0, 1.0, w - 2.0, 2.0), lg)
        p.end()

    def _ajustar_altura_scroll(self) -> None:
        if not self._abierto:
            self._cuerpo_scroll.setFixedHeight(0)
            return
        self._cuerpo_lay.invalidate()
        self._cuerpo_lay.activate()
        self._cuerpo.adjustSize()
        alto = self._cuerpo.sizeHint().height() + 8
        self._cuerpo_scroll.setFixedHeight(max(36, min(260, alto)))
        self.updateGeometry()

    def _alternar(self) -> None:
        self._abierto = not self._abierto
        self._sep.setVisible(self._abierto)
        self._cuerpo_scroll.setVisible(self._abierto)
        self._btn_toggle.setIcon(
            svg_icon("chevron_down" if self._abierto else "chevron_right", ACCENT_BRIGHT, 14)
        )
        if self._abierto:
            QTimer.singleShot(0, self._ajustar_altura_scroll)

    def actualizar_pasos(self, pasos: list[dict[str, Any]], titulo: str | None = None) -> None:
        firma = (
            titulo or self._btn_toggle.text(),
            tuple(
                (
                    str(p.get("tipo") or ""),
                    str(p.get("texto") or p.get("etapa") or ""),
                    str(p.get("estado") or "listo"),
                    str(p.get("detalle") or ""),
                    str(p.get("recurso") or ""),
                )
                for p in pasos[-25:]
                if isinstance(p, dict)
            ),
        )
        if getattr(self, "_ultima_firma_pasos", None) == firma:
            return
        self._ultima_firma_pasos = firma
        if titulo and self._btn_toggle.text() != titulo:
            self._btn_toggle.setText(titulo)
        while self._cuerpo_lay.count():
            item = self._cuerpo_lay.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()

        lista_valida = [p for p in pasos[-25:] if isinstance(p, dict)]
        alguno_activo = False
        total_ms = 0.0

        for idx, paso in enumerate(lista_valida):
            estado = str(paso.get("estado") or "listo")
            activo = estado in {"en_curso", "search", "reading", "think"}
            if activo:
                alguno_activo = True
            texto = str(paso.get("texto") or paso.get("etapa") or "Paso")
            detalle = str(paso.get("detalle") or "")
            recurso = str(paso.get("recurso") or "")
            ms = paso.get("ms")
            if isinstance(ms, (int, float)) and ms > 0:
                total_ms += float(ms)

            color = (
                CYAN
                if activo
                else DANGER
                if estado == "error"
                else ACCENT_BRIGHT
                if estado == "ack"
                else SUCCESS
            )
            bg_pill = (
                "rgba(56, 189, 248, 0.12)"
                if activo
                else "rgba(239, 68, 68, 0.12)"
                if estado == "error"
                else "rgba(110, 123, 242, 0.14)"
                if estado == "ack"
                else "rgba(46, 204, 113, 0.11)"
            )
            bd_pill = (
                "rgba(56, 189, 248, 0.30)"
                if activo
                else "rgba(239, 68, 68, 0.30)"
                if estado == "error"
                else "rgba(110, 123, 242, 0.32)"
                if estado == "ack"
                else "rgba(46, 204, 113, 0.28)"
            )

            fila = QHBoxLayout()
            fila.setContentsMargins(4, 3, 4, 3)
            fila.setSpacing(8)

            # Columna timeline (StatusMark + línea vertical conectora)
            col_tl = QVBoxLayout()
            col_tl.setContentsMargins(0, 2, 0, 0)
            col_tl.setSpacing(2)
            col_tl.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)

            simbolo = (
                "●" if activo
                else "✕" if estado == "error"
                else "!" if estado == "ack"
                else "✓"
            )
            dot = QLabel(simbolo)
            dot.setFixedSize(16, 16)
            dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
            dot.setStyleSheet(
                f"color: {color}; font-size: 9.5px; font-weight: 700; "
                f"background: {bg_pill}; border: 1px solid {bd_pill}; border-radius: 8px;"
            )
            col_tl.addWidget(dot, 0, Qt.AlignmentFlag.AlignHCenter)
            if idx < len(lista_valida) - 1:
                linea = QFrame()
                linea.setFixedWidth(1)
                linea.setMinimumHeight(10)
                linea.setStyleSheet(f"background-color: {BORDER_SUBTLE}; border: none;")
                col_tl.addWidget(linea, 1, Qt.AlignmentFlag.AlignHCenter)
            fila.addLayout(col_tl)

            if paso.get("tipo") == "actividad":
                partes = [texto]
                if recurso:
                    partes.append(recurso)
                if detalle:
                    partes.append(detalle)
                txt_str = "\n".join(partes)
            else:
                txt_str = f"{texto}" + (f" — {detalle[:120]}" if detalle else "")

            lbl = QLabel(txt_str)
            lbl.setWordWrap(True)
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            lbl.setStyleSheet(
                f"color: {TEXT_PRIMARY if activo else TEXT_SECONDARY}; font-size: 12px; background: transparent; border: none;"
            )
            fila.addWidget(lbl, 1)

            # Derecha: duración en mono + pill de estado
            der = QHBoxLayout()
            der.setContentsMargins(0, 0, 0, 0)
            der.setSpacing(6)
            if isinstance(ms, (int, float)) and ms > 0 and not activo:
                ms_txt = f"{ms / 1000.0:.1f}s" if ms >= 1000 else f"{int(ms)} ms"
                lbl_ms = QLabel(ms_txt)
                lbl_ms.setStyleSheet(
                    f"color: {TEXT_MUTED}; font-family: Consolas, monospace; font-size: 10.5px; background: transparent; border: none;"
                )
                der.addWidget(lbl_ms, 0, Qt.AlignmentFlag.AlignTop)

            texto_estado = (
                "En curso"
                if activo
                else "Error"
                if estado == "error"
                else "Permiso"
                if estado == "ack" and paso.get("categoria") == "terminal_propuesta"
                else "Aviso"
                if estado == "ack"
                else "Listo"
            )
            lbl_estado = QLabel(texto_estado)
            lbl_estado.setStyleSheet(
                f"color: {color}; font-size: 10px; font-weight: 600; "
                f"background: {bg_pill}; border: 1px solid {bd_pill}; border-radius: 6px; padding: 1px 7px;"
            )
            der.addWidget(lbl_estado, 0, Qt.AlignmentFlag.AlignTop)
            fila.addLayout(der)

            w = QWidget()
            w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            w.setStyleSheet("background: transparent;")
            w.setLayout(fila)
            self._cuerpo_lay.addWidget(w)

        self._en_curso = alguno_activo
        if alguno_activo and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            if not self._timer_shimmer.isActive():
                self._timer_shimmer.start()
        else:
            self._timer_shimmer.stop()
            self.update()

        if total_ms > 0:
            tot_txt = f"{total_ms / 1000.0:.1f}s" if total_ms >= 1000 else f"{int(total_ms)} ms"
            self._badge_resumen.setText(tot_txt)
            self._badge_resumen.setVisible(True)
        else:
            self._badge_resumen.setVisible(False)

        if self._abierto:
            QTimer.singleShot(0, self._ajustar_altura_scroll)


def _texto_visible_usuario(mensaje: dict[str, Any]) -> str:
    texto = str(mensaje.get("texto") or "")
    meta = mensaje.get("meta") if isinstance(mensaje.get("meta"), dict) else {}
    texto_meta = meta.get("texto_usuario")
    if isinstance(texto_meta, str):
        texto = texto_meta

    archivos = meta.get("archivos_info")
    if isinstance(archivos, list):
        for indice, archivo in enumerate(archivos, 1):
            if not isinstance(archivo, dict):
                continue
            nombre = str(archivo.get("nombre") or "")
            marca = f"### Archivo {indice}: {nombre}"
            posicion = texto.find(marca) if nombre else -1
            if posicion >= 0:
                texto = texto[:posicion].rstrip()
                break
    return texto


class MessageBubbleWidget(QFrame):
    """Burbuja real de mensaje con Markdown, bloques de código, meta y acciones."""

    def __init__(
        self,
        mensaje: dict[str, Any],
        *,
        al_copiar: Callable[[str], None],
        al_editar: Callable[[dict[str, Any]], None],
        al_borrar: Callable[[dict[str, Any]], None],
        al_ver_imagen: Callable[[str, str], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.mensaje = mensaje
        self.rol = str(mensaje.get("rol") or mensaje.get("role") or "assistant")
        self.texto_original = (
            _texto_visible_usuario(mensaje)
            if self.rol == "user"
            else str(mensaje.get("texto") or "")
        )
        self._al_copiar = al_copiar
        self._al_editar = al_editar
        self._al_borrar = al_borrar
        self._al_ver_imagen = al_ver_imagen

        if self.rol == "user":
            self.setObjectName("UserBubble")
        elif self.rol == "assistant":
            self.setObjectName("AssistantBubble")
        else:
            self.setObjectName("SystemBubble")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 13, 18, 12)
        lay.setSpacing(8)

        # Cabecera de la burbuja
        head = QHBoxLayout()
        head.setSpacing(8)
        nombre = "Tú" if self.rol == "user" else "Atenea" if self.rol == "assistant" else "Sistema"
        color_nom = TEXT_PRIMARY if self.rol == "user" else ACCENT_BRIGHT if self.rol == "assistant" else WARNING
        ico = QLabel()
        ico.setPixmap(svg_pixmap("user" if self.rol == "user" else "atenea", color_nom, 15))
        ico.setStyleSheet("background: transparent; border: none;")
        lbl_nom = QLabel(nombre)
        lbl_nom.setStyleSheet(f"color: {color_nom}; font-weight: 600; font-size: 12.5px; background: transparent; border: none;")
        hora = _hora_relativa(str(mensaje.get("creado") or ""))
        lbl_hora = QLabel(hora)
        lbl_hora.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11.5px; background: transparent; border: none;")
        head.addWidget(ico)
        head.addWidget(lbl_nom)
        head.addWidget(lbl_hora)
        head.addStretch(1)

        btn_copy = QPushButton()
        btn_copy.setProperty("variant", "ghost")
        btn_copy.setIcon(svg_icon("copy", TEXT_SECONDARY, 14))
        btn_copy.setToolTip("Copiar mensaje")
        btn_copy.setStyleSheet("padding: 3px 6px;")
        btn_copy.clicked.connect(lambda: self._al_copiar(self.texto_original))
        head.addWidget(btn_copy)

        if self.rol == "user" and mensaje.get("id"):
            btn_edit = QPushButton()
            btn_edit.setProperty("variant", "ghost")
            btn_edit.setIcon(svg_icon("edit", TEXT_SECONDARY, 14))
            btn_edit.setToolTip("Editar y retroceder desde aquí")
            btn_edit.setStyleSheet("padding: 3px 6px;")
            btn_edit.clicked.connect(lambda: self._al_editar(self.mensaje))
            head.addWidget(btn_edit)

        if mensaje.get("id"):
            btn_del = QPushButton()
            btn_del.setProperty("variant", "ghost")
            btn_del.setIcon(svg_icon("trash", TEXT_MUTED, 14))
            btn_del.setToolTip("Eliminar mensaje")
            btn_del.setStyleSheet("padding: 3px 6px;")
            btn_del.clicked.connect(lambda: self._al_borrar(self.mensaje))
            head.addWidget(btn_del)

        lay.addLayout(head)

        # Miniaturas de las imágenes pegadas/adjuntas guardadas en meta.
        meta = mensaje.get("meta") if isinstance(mensaje.get("meta"), dict) else {}
        self._pasos = meta.get("pasos") if isinstance(meta.get("pasos"), list) else []
        imagenes = meta.get("imagenes") if isinstance(meta.get("imagenes"), list) else []
        if imagenes:
            fila_imagenes = QHBoxLayout()
            fila_imagenes.setSpacing(8)
            for dato in imagenes[:4]:
                if not isinstance(dato, str) or not dato.startswith("data:image/"):
                    continue
                try:
                    pix = QPixmap()
                    if not pix.loadFromData(base64.b64decode(dato.split(",", 1)[1])):
                        continue
                except Exception:
                    continue
                lbl_img = QLabel()
                lbl_img.setPixmap(
                    pix.scaled(
                        320,
                        200,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
                lbl_img.setStyleSheet(
                    f"background: transparent; border: 1px solid {BORDER_SUBTLE}; border-radius: 8px;"
                )
                lbl_img.setCursor(Qt.PointingHandCursor)
                lbl_img.setToolTip("Imagen adjunta")
                lbl_img.mousePressEvent = lambda _e, d=dato: (
                    self._al_ver_imagen(d, "Imagen adjunta") if self._al_ver_imagen else None
                )
                fila_imagenes.addWidget(lbl_img)
            if fila_imagenes.count():
                fila_imagenes.addStretch(1)
                lay.addLayout(fila_imagenes)

        archivos = meta.get("archivos_info")
        if self.rol == "user" and isinstance(archivos, list):
            for archivo in archivos:
                if not isinstance(archivo, dict):
                    continue
                nombre_archivo = str(archivo.get("nombre") or "").strip()
                if not nombre_archivo:
                    continue
                chip_archivo = QFrame()
                chip_archivo.setStyleSheet(
                    f"QFrame {{ background-color: {BG_ELEVATED}; border: 1px solid "
                    f"{BORDER_SUBTLE}; border-radius: 8px; }}"
                )
                fila_archivo = QHBoxLayout(chip_archivo)
                fila_archivo.setContentsMargins(8, 5, 10, 5)
                fila_archivo.setSpacing(7)
                icono_archivo = QLabel()
                icono_archivo.setPixmap(svg_pixmap("document", CYAN, 15))
                icono_archivo.setStyleSheet("background: transparent; border: none;")
                nombre_label = QLabel(nombre_archivo)
                nombre_label.setStyleSheet(
                    f"color: {TEXT_PRIMARY}; font-size: 12px; background: transparent; border: none;"
                )
                fila_archivo.addWidget(icono_archivo)
                fila_archivo.addWidget(nombre_label)
                lay.addWidget(chip_archivo, 0, Qt.AlignmentFlag.AlignLeft)

        # Cuerpo con Markdown y bloques de código sin modificar self.texto_original
        cuerpo = "" if self.texto_original == "[imagen]" and imagenes else self.texto_original
        self._renderizar_cuerpo(lay, cuerpo)

        # Pie con tok/s
        if meta.get("tps"):
            lbl_tps = QLabel(f"⚡ {meta['tps']} tok/s")
            lbl_tps.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11px; background: transparent; border: none;")
            lay.addWidget(lbl_tps, 0, Qt.AlignmentFlag.AlignRight)

        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._abrir_menu)

    def _renderizar_cuerpo(self, lay: QVBoxLayout, texto: str) -> None:
        pos = 0
        for m in _BLOQUE_CODIGO_RE.finditer(texto):
            previo = texto[pos:m.start()].strip("\n")
            if previo:
                lay.addWidget(self._crear_label_html(previo))
            lang = m.group(1) or ""
            cod = m.group(2) or ""
            lenguaje_shell = lang.strip().lower() in {
                "bash", "sh", "shell", "zsh", "powershell", "pwsh", "ps1", "cmd", "bat",
            }
            comando_ejecutado = any(
                paso.get("categoria") == "terminal"
                and str(cod).strip()
                and str(cod).strip() in str(paso.get("detalle") or "")
                for paso in self._pasos
                if isinstance(paso, dict)
            )
            lay.addWidget(
                CodeBlockCard(
                    cod,
                    lang,
                    self._al_copiar,
                    no_ejecutado=(
                        self.rol == "assistant"
                        and lenguaje_shell
                        and not comando_ejecutado
                    ),
                )
            )
            pos = m.end()
        resto = texto[pos:].strip("\n")
        if resto:
            lay.addWidget(self._crear_label_html(resto))

        # Tarjeta interactiva si el mensaje menciona modelo 3D o archivo .glb
        if any(term in texto.lower() for term in (".glb", "output.glb", "modelo 3d", "figura 3d", "visor 3d")):
            tarjeta = self._crear_tarjeta_3d()
            if tarjeta is not None:
                lay.addWidget(tarjeta)

    def _crear_tarjeta_3d(self) -> QWidget | None:
        """Crea una tarjeta interactiva con botón para girar el modelo 3D en el visor."""
        import subprocess
        from pathlib import Path

        meta = self.mensaje.get("meta") if isinstance(self.mensaje.get("meta"), dict) else {}
        ruta_candidata = meta.get("ruta_archivo") or meta.get("archivo_3d") or meta.get("archivo")
        ruta_glb: Path | None = None
        if ruta_candidata and Path(ruta_candidata).is_file():
            ruta_glb = Path(ruta_candidata).resolve()
        else:
            descargas = Path(os.path.expanduser("~/Downloads"))
            glbs = sorted(descargas.glob("*.glb"), key=lambda p: p.stat().st_mtime, reverse=True)
            if glbs:
                ruta_glb = glbs[0].resolve()

        if not ruta_glb or not ruta_glb.is_file():
            return None

        nombre_archivo = ruta_glb.name

        frame = QFrame()
        frame.setStyleSheet(
            f"""
            QFrame {{
                background-color: {BG_SURFACE};
                border: 1px solid rgba(0, 240, 255, 0.35);
                border-radius: 10px;
                padding: 6px;
            }}
            """
        )
        h = QHBoxLayout(frame)
        h.setContentsMargins(10, 6, 10, 6)
        h.setSpacing(10)

        lbl = QLabel(f"💠 Modelo 3D Listo ({nombre_archivo})")
        lbl.setStyleSheet("color: #00f0ff; font-weight: 700; font-size: 12px; background: transparent; border: none;")
        h.addWidget(lbl)
        h.addStretch(1)

        btn_ver = QPushButton("🔄 Girar en Visor 3D")
        btn_ver.setCursor(Qt.PointingHandCursor)
        btn_ver.setStyleSheet(
            """
            QPushButton {
                background: #141726;
                color: #00f0ff;
                border: 1px solid #00f0ff;
                border-radius: 6px;
                padding: 4px 12px;
                font-size: 11px;
                font-weight: 700;
            }
            QPushButton:hover {
                background: rgba(0, 240, 255, 0.2);
            }
            """
        )

        def _abrir():
            try:
                from app.ui.visor_3d import mostrar_modelo_en_visor
                mostrar_modelo_en_visor(ruta_glb)
            except Exception:
                pass

        btn_ver.clicked.connect(_abrir)
        h.addWidget(btn_ver)

        btn_carp = QPushButton("📂 Abrir Carpeta")
        btn_carp.setCursor(Qt.PointingHandCursor)
        btn_carp.setStyleSheet(
            """
            QPushButton {
                background: #1b1c2b;
                color: #c0c6e8;
                border: 1px solid #282a3e;
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 11px;
            }
            QPushButton:hover {
                background: #25283f;
                color: #fff;
            }
            """
        )
        btn_carp.clicked.connect(lambda: subprocess.Popen(f'explorer.exe /select,"{ruta_glb}"'))
        h.addWidget(btn_carp)

        return frame

    def _crear_label_html(self, fragmento: str) -> QLabel:
        lbl = QLabel(_fragmento_markdown_a_html(fragmento))
        lbl.setTextFormat(Qt.TextFormat.RichText)
        lbl.setWordWrap(True)
        lbl.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.LinksAccessibleByMouse
        )
        lbl.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 13.5px; background: transparent; border: none;")
        return lbl

    def _abrir_menu(self, punto) -> None:
        menu = QMenu(self)
        act_copy = menu.addAction(svg_icon("copy", TEXT_PRIMARY, 14), "Copiar mensaje")
        act_code = None
        if "```" in self.texto_original:
            act_code = menu.addAction(svg_icon("copy", CYAN, 14), "Copiar código")
        act_edit = None
        if self.rol == "user" and self.mensaje.get("id"):
            act_edit = menu.addAction(svg_icon("edit", ACCENT_BRIGHT, 14), "Editar y retroceder")
        act_del = None
        if self.mensaje.get("id"):
            act_del = menu.addAction(svg_icon("trash", DANGER, 14), "Eliminar")
        elegida = menu.exec(self.mapToGlobal(punto))
        if elegida is act_copy:
            self._al_copiar(self.texto_original)
        elif act_code is not None and elegida is act_code:
            bloques = [m.group(2).strip("\n") for m in _BLOQUE_CODIGO_RE.finditer(self.texto_original)]
            if bloques:
                self._al_copiar("\n\n".join(bloques))
        elif act_edit is not None and elegida is act_edit:
            self._al_editar(self.mensaje)
        elif act_del is not None and elegida is act_del:
            self._al_borrar(self.mensaje)


class ComposerTextEdit(QPlainTextEdit):
    """Caja de entrada del chat: Enter envía, Mayús+Enter salta línea, Ctrl+V pega imagen."""

    enviar_solicitado = Signal()
    imagen_pegada = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setPlaceholderText("Escribe a Atenea")
        self._altura_expandida = 0
        self.setMinimumHeight(46)
        self.setMaximumHeight(320)
        self.setStyleSheet(
            f"QPlainTextEdit {{ background: transparent; border: none; color: {TEXT_PRIMARY}; "
            "font-size: 13.5px; padding: 8px 4px; }}"
        )
        self.textChanged.connect(self._ajustar_altura)
        self._ajustar_altura()

    def _ajustar_altura(self) -> None:
        doc = self.document()
        lineas = max(1, min(6, int(doc.blockCount())))
        normal = max(46, 28 + lineas * 21)
        # Mayús+Enter agranda la caja al doble; el resto del tiempo crece solo
        # con el número de líneas, como antes.
        if self._altura_expandida:
            self.setFixedHeight(min(320, max(self._altura_expandida, normal)))
        else:
            self.setFixedHeight(normal)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                # Solo Mayús+Enter dispara el crecimiento, una sola vez por
                # hasta que se envía el mensaje.
                if not self._altura_expandida:
                    self._altura_expandida = min(320, self.height() * 2)
                super().keyPressEvent(event)
                self._ajustar_altura()
                return
            self._altura_expandida = 0
            self._ajustar_altura()
            self.enviar_solicitado.emit()
            return
        if (event.modifiers() & Qt.KeyboardModifier.ControlModifier) and event.key() == Qt.Key.Key_V:
            cb = QGuiApplication.clipboard()
            imagen = _mime_a_imagen(cb.mimeData() if cb else None)
            if imagen:
                self.imagen_pegada.emit(*imagen)
                return
        super().keyPressEvent(event)

    def insertFromMimeData(self, source: QMimeData) -> None:
        """Cubre Ctrl+V, pegar del menú contextual y pegar con botón central."""
        imagen = _mime_a_imagen(source)
        if imagen:
            self.imagen_pegada.emit(*imagen)
            return
        super().insertFromMimeData(source)


class NuevoProyectoModal(QDialog):
    """Modal estilizado para crear un proyecto con selector de carpeta vía API."""

    def __init__(self, parent: QWidget | None, api: Any) -> None:
        super().__init__(parent)
        self.api = api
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
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(12)

        tit = QLabel("Nuevo proyecto")
        tit.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 16px; font-weight: 700; background: transparent;")
        lay.addWidget(tit)

        lay.addWidget(QLabel("Nombre del proyecto"))
        self.inp_nombre = QLineEdit()
        self.inp_nombre.setPlaceholderText("Ej. Atenea UI")
        self.inp_nombre.setMinimumWidth(340)
        lay.addWidget(self.inp_nombre)

        lay.addWidget(QLabel("Carpeta de trabajo (opcional)"))
        fila = QHBoxLayout()
        self.inp_carpeta = QLineEdit()
        self.inp_carpeta.setPlaceholderText("C:\\ruta\\proyecto")
        btn_ex = QPushButton("Examinar…")
        btn_ex.setIcon(svg_icon("folder", ACCENT_BRIGHT, 15))
        btn_ex.clicked.connect(self._examinar)
        fila.addWidget(self.inp_carpeta, 1)
        fila.addWidget(btn_ex)
        lay.addLayout(fila)

        btns = QHBoxLayout()
        btns.addStretch(1)
        b_can = QPushButton("Cancelar")
        b_can.clicked.connect(self.reject)
        b_ok = QPushButton("Crear proyecto")
        b_ok.setProperty("variant", "primary")
        b_ok.clicked.connect(self._aceptar)
        btns.addWidget(b_can)
        btns.addWidget(b_ok)
        lay.addLayout(btns)
        self.inp_nombre.setFocus()

    def _examinar(self) -> None:
        try:
            carpeta = self.api.elegir_carpeta()
            if carpeta:
                self.inp_carpeta.setText(carpeta)
        except Exception:
            pass

    def _aceptar(self) -> None:
        if self.inp_nombre.text().strip():
            self.accept()


class VisorImagenModal(QDialog):
    """Modal emergente para inspeccionar una imagen en alta resolución antes o después de enviarla."""

    def __init__(
        self,
        parent: QWidget | None,
        dato_o_ruta: str,
        titulo: str = "Vista previa de imagen",
    ) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)

        pix = QPixmap()
        if str(dato_o_ruta).startswith("data:image/"):
            try:
                b64 = str(dato_o_ruta).split(",", 1)[1]
                pix.loadFromData(base64.b64decode(b64))
            except Exception:
                pass
        elif os.path.isfile(str(dato_o_ruta)):
            pix.load(str(dato_o_ruta))

        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(16, 16, 16, 16)

        card = QFrame()
        card.setStyleSheet(
            f"QFrame {{ background-color: #0c0e1a; border: 1px solid rgba(0, 240, 255, 0.45); border-radius: 16px; }}"
        )
        raiz.addWidget(card)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(18, 14, 18, 18)
        lay.setSpacing(12)

        # Barra superior con título y botón de cerrar
        top = QHBoxLayout()
        lbl_tit = QLabel(titulo)
        lbl_tit.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 14px; font-weight: 700; background: transparent; border: none;"
        )
        top.addWidget(lbl_tit)
        top.addStretch(1)

        btn_cerrar = QPushButton("✕")
        btn_cerrar.setCursor(Qt.PointingHandCursor)
        btn_cerrar.setStyleSheet(
            f"""
            QPushButton {{
                background: #1b1c2b;
                color: #c0c6e8;
                border: 1px solid {BORDER_SUBTLE};
                border-radius: 14px;
                font-size: 13px;
                font-weight: bold;
                min-width: 28px;
                max-width: 28px;
                min-height: 28px;
                max-height: 28px;
            }}
            QPushButton:hover {{
                background: rgba(255, 0, 85, 0.3);
                color: #ff3366;
                border-color: #ff3366;
            }}
            """
        )
        btn_cerrar.clicked.connect(self.accept)
        top.addWidget(btn_cerrar)
        lay.addLayout(top)

        # Imagen
        lbl_img = QLabel()
        lbl_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_img.setStyleSheet("background: #05060c; border: 1px solid #1c1e30; border-radius: 10px; padding: 6px;")
        if not pix.isNull():
            screen = QGuiApplication.primaryScreen()
            tam_max = screen.availableGeometry().size() if screen else QSize(1200, 800)
            max_w = max(450, min(1000, int(tam_max.width() * 0.72)))
            max_h = max(350, min(750, int(tam_max.height() * 0.72)))
            lbl_img.setPixmap(
                pix.scaled(
                    max_w,
                    max_h,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        else:
            lbl_img.setText("No se pudo cargar la vista previa de la imagen.")
            lbl_img.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 13px;")

        lay.addWidget(lbl_img, 1)

    def mousePressEvent(self, event) -> None:
        super().mousePressEvent(event)


class _SilentItemDelegate(QStyledItemDelegate):
    """Evita pintar texto duplicado detrás de los widgets de fila en la lista."""

    def paint(self, _painter, _option, _index) -> None:
        return


class VistaChat(QWidget):
    """Vista completa de conversación + subpanel de chats y proyectos."""

    estado_microfono = Signal(bool, float)
    estado_generando = Signal(bool)

    def __init__(
        self,
        api: Any,
        puente: PuenteHilos,
        *,
        avisar: Callable[[str, str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.api = api
        self._puente = puente
        self._avisar = avisar

        self._tab_lista = "chats"
        self._chat_actual: str | None = None
        self._mensaje_en_edicion_id: str | None = None
        self._mensaje_en_edicion_chat_id: str | None = None
        # Generacion de recarga: descarta respuestas viejas de abrir_chat que
        # llegaban tarde y sobrescribian el mensaje recien editado/enviado.
        self._gen_recarga = 0
        self._proyecto_actual: str | None = None
        self._proyecto_nombre = ""
        self._chats_cache: list[dict[str, Any]] = []
        self._proyectos_cache: list[dict[str, Any]] = []
        self._proyectos_abiertos: set[str] = set()
        self._mensajes_cache: list[dict[str, Any]] = []
        self._adjuntos: list[dict[str, Any]] = []
        self._seleccionados: set[str] = set()
        self._filas_sel: dict[str, tuple[QCheckBox, QFrame]] = {}
        # Copia local de los permisos del chat abierto. El backend guarda la
        # versión real por chat; aquí solo se refleja para pintar los botones.
        self._permisos_chat: dict[str, bool] = {
            "leer_archivos": True,
            "editar_archivos": True,
            "ejecutar_comandos": True,
            "investigar_web": True,
        }

        self._enviando = False
        self._pid_actual = ""
        self._progreso_cursor = 0
        self._pasos_vivos: list[dict[str, Any]] = []
        self._sondeando_progreso = False
        self._audio_streaming_visto = False

        self._grabando = False
        self._audio_bloques: list[bytes] = []
        self._stream_mic: Any = None
        self._rms_actual = 0.0

        self._cola_audio: queue.Queue[str | None] = queue.Queue()
        self._hilo_audio_iniciado = False
        self._detener_audio_evento = threading.Event()

        self.setAcceptDrops(True)
        self._scroll_final_pendiente = False
        self._scroll_final_reintentos = 0
        self._scroll_final_max_observado: int | None = None
        self._scroll_final_rango_estable = 0
        self._construir()

        self._timer_scroll_final = QTimer(self)
        self._timer_scroll_final.setSingleShot(True)
        self._timer_scroll_final.setInterval(120)
        self._timer_scroll_final.timeout.connect(self._finalizar_scroll_al_final)
        barra_scroll = self.scroll.verticalScrollBar()
        barra_scroll.rangeChanged.connect(self._al_cambiar_rango_scroll)
        barra_scroll.actionTriggered.connect(self._cancelar_scroll_al_final)
        barra_scroll.sliderPressed.connect(self._cancelar_scroll_al_final)

        self._mic_meter_timer = QTimer(self)
        self._mic_meter_timer.setInterval(60)
        self._mic_meter_timer.timeout.connect(self._actualizar_medidor_mic)

        # El overlay y Discord escriben en la BD desde otro proceso: sondeo local
        # para que el historial y los chats nuevos aparezcan sin tocar la lista.
        self._sincronizando_chat = False
        self._timer_sync_chat = QTimer(self)
        self._timer_sync_chat.setInterval(1600)
        self._timer_sync_chat.timeout.connect(self.sincronizar_chat_activo)
        self._timer_sync_chat.start()

    def _en_hilo(self, fn: Callable[[], None], nombre: str) -> None:
        threading.Thread(target=fn, daemon=True, name=nombre).start()

    def _construir(self) -> None:
        raiz = QHBoxLayout(self)
        raiz.setContentsMargins(0, 0, 0, 0)
        raiz.setSpacing(0)

        # ---- Subpanel izquierdo (Chats / Proyectos) ----
        self.subpanel = QWidget()
        self.subpanel.setObjectName("SubpanelChats")
        self.subpanel.setFixedWidth(268)
        sub_lay = QVBoxLayout(self.subpanel)
        sub_lay.setContentsMargins(12, 12, 12, 12)
        sub_lay.setSpacing(10)

        # Pestañas segmentadas
        seg = QFrame()
        seg.setStyleSheet(f"QFrame {{ background-color: {BG_BASE}; border: 1px solid {BORDER_SUBTLE}; border-radius: 10px; }}")
        seg_lay = QHBoxLayout(seg)
        seg_lay.setContentsMargins(3, 3, 3, 3)
        seg_lay.setSpacing(4)
        self.btn_tab_chats = QPushButton("Chats")
        self.btn_tab_chats.setProperty("variant", "seg")
        self.btn_tab_chats.setProperty("active", True)
        self.btn_tab_chats.clicked.connect(lambda: self._cambiar_tab_lista("chats"))
        self.btn_tab_proyectos = QPushButton("Proyectos")
        self.btn_tab_proyectos.setProperty("variant", "seg")
        self.btn_tab_proyectos.setProperty("active", False)
        self.btn_tab_proyectos.clicked.connect(lambda: self._cambiar_tab_lista("proyectos"))
        seg_lay.addWidget(self.btn_tab_chats, 1)
        seg_lay.addWidget(self.btn_tab_proyectos, 1)
        sub_lay.addWidget(seg)

        # Buscador
        busc_row = QHBoxLayout()
        busc_row.setSpacing(6)
        self.inp_buscar = QLineEdit()
        self.inp_buscar.setPlaceholderText("Buscar chats o proyectos…")
        self.inp_buscar.setClearButtonEnabled(True)
        self.inp_buscar.addAction(svg_icon("search", TEXT_MUTED, 15), QLineEdit.ActionPosition.LeadingPosition)
        self.inp_buscar.textChanged.connect(self._filtrar_lista)
        self.btn_multi = QPushButton()
        self.btn_multi.setProperty("variant", "ghost")
        self.btn_multi.setIcon(svg_icon("select_multi", TEXT_SECONDARY, 16))
        self.btn_multi.setToolTip("Selección múltiple")
        self.btn_multi.setFixedSize(34, 34)
        self.btn_multi.clicked.connect(lambda: self._cambiar_modo_seleccion(not self._modo_seleccion))
        busc_row.addWidget(self.inp_buscar, 1)
        busc_row.addWidget(self.btn_multi)
        sub_lay.addLayout(busc_row)

        # Filtro para no mezclar las conversaciones de Israel con las de los
        # seguidores del stream. Por defecto solo se ven los chats de Israel.
        self._filtro_chats = "mios"
        self.fila_filtro_chats = QFrame()
        ff_lay = QHBoxLayout(self.fila_filtro_chats)
        ff_lay.setContentsMargins(0, 0, 0, 0)
        ff_lay.setSpacing(4)
        self._btns_filtro_chats: dict[str, QPushButton] = {}
        for clave, etiqueta, tip in (
            ("mios", "Míos", "Tus conversaciones con Atenea"),
            ("seguidores", "Seguidores", "Chats de seguidores del stream"),
            ("todos", "Todos", "Mostrar todos los chats"),
        ):
            b = QPushButton(etiqueta)
            b.setProperty("variant", "seg")
            b.setProperty("active", clave == self._filtro_chats)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, k=clave: self._cambiar_filtro_chats(k))
            ff_lay.addWidget(b, 1)
            self._btns_filtro_chats[clave] = b
        sub_lay.addWidget(self.fila_filtro_chats)

        # Chip de filtro de proyecto activo
        self.chip_proyecto = QFrame()
        self.chip_proyecto.setStyleSheet(
            f"QFrame {{ background-color: rgba(110, 123, 242, 0.14); border: 1px solid {ACCENT}; border-radius: 9px; }}"
        )
        cp_lay = QHBoxLayout(self.chip_proyecto)
        cp_lay.setContentsMargins(10, 4, 6, 4)
        self.lbl_chip_proy = QLabel("Proyecto")
        self.lbl_chip_proy.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 12px; font-weight: 600; background: transparent;")
        btn_quitar_proy = QPushButton()
        btn_quitar_proy.setProperty("variant", "ghost")
        btn_quitar_proy.setIcon(svg_icon("close", TEXT_PRIMARY, 12))
        btn_quitar_proy.setFixedSize(22, 22)
        btn_quitar_proy.clicked.connect(self._limpiar_filtro_proyecto)
        cp_lay.addWidget(self.lbl_chip_proy, 1)
        cp_lay.addWidget(btn_quitar_proy)
        self.chip_proyecto.setVisible(False)
        sub_lay.addWidget(self.chip_proyecto)

        # Barra de selección múltiple (2 filas compactas para caber sin recortes)
        self._modo_seleccion = False
        self._seleccion_es_proyecto = False
        self.barra_seleccion = QFrame()
        self.barra_seleccion.setObjectName("BarraSeleccionChats")
        self.barra_seleccion.setStyleSheet(
            f"QFrame#BarraSeleccionChats {{ background-color: {BG_ELEVATED}; border: 1px solid {BORDER_HOVER}; border-radius: 10px; }}"
        )
        bs_lay = QVBoxLayout(self.barra_seleccion)
        bs_lay.setContentsMargins(8, 7, 8, 7)
        bs_lay.setSpacing(6)

        bs_top = QHBoxLayout()
        bs_top.setSpacing(6)
        self.btn_sel_todos = QPushButton("Seleccionar todos")
        self.btn_sel_todos.setIcon(svg_icon("select_multi", CYAN, 14))
        self.btn_sel_todos.setStyleSheet("padding: 5px 10px; font-size: 12px;")
        self.btn_sel_todos.clicked.connect(self._alternar_seleccionar_todos)
        btn_can_sel = QPushButton()
        btn_can_sel.setProperty("variant", "ghost")
        btn_can_sel.setIcon(svg_icon("close", TEXT_SECONDARY, 14))
        btn_can_sel.setToolTip("Cancelar selección")
        btn_can_sel.setFixedSize(28, 28)
        btn_can_sel.clicked.connect(lambda: self._cambiar_modo_seleccion(False))
        bs_top.addWidget(self.btn_sel_todos, 1)
        bs_top.addWidget(btn_can_sel)
        bs_lay.addLayout(bs_top)

        self.btn_del_sel = QPushButton("Eliminar (0)")
        self.btn_del_sel.setProperty("variant", "danger")
        self.btn_del_sel.setIcon(svg_icon("trash", "#FFFFFF", 14))
        self.btn_del_sel.setStyleSheet("padding: 6px 10px; font-size: 12px;")
        self.btn_del_sel.setEnabled(False)
        self.btn_del_sel.clicked.connect(self._eliminar_seleccion)
        bs_lay.addWidget(self.btn_del_sel)

        self.barra_seleccion.setVisible(False)
        sub_lay.addWidget(self.barra_seleccion)

        # Lista de chats / proyectos
        self.lista = QListWidget()
        self.lista.setItemDelegate(_SilentItemDelegate(self.lista))
        self.lista.setStyleSheet(
            "QListWidget { background: transparent; border: none; outline: none; }"
            "QListWidget::item { background: transparent; border: none; padding: 2px 0px; }"
            "QListWidget::item:selected { background: transparent; }"
        )
        self.lista.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.lista.setWordWrap(True)
        self.lista.itemClicked.connect(self._al_clic_item)
        self.lista.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.lista.customContextMenuRequested.connect(self._menu_item_lista)
        sub_lay.addWidget(self.lista, 1)

        # CTA contextual
        self.btn_cta = QPushButton("Nuevo chat")
        self.btn_cta.setProperty("variant", "primary")
        self.btn_cta.setIcon(svg_icon("plus", "#FFFFFF", 16))
        self.btn_cta.clicked.connect(self._cta_contextual)
        sub_lay.addWidget(self.btn_cta)

        raiz.addWidget(self.subpanel)

        # ---- Área derecha (Conversación) ----
        conv = QWidget()
        conv.setStyleSheet(f"background-color: {BG_BASE};")
        conv_lay = QVBoxLayout(conv)
        conv_lay.setContentsMargins(16, 10, 16, 14)
        conv_lay.setSpacing(10)

        # Subcabecera del chat
        sub_head = QHBoxLayout()
        btn_toggle_sub = QPushButton()
        btn_toggle_sub.setProperty("variant", "ghost")
        btn_toggle_sub.setIcon(svg_icon("menu_collapse", TEXT_SECONDARY, 16))
        btn_toggle_sub.setToolTip("Mostrar u ocultar lista de chats")
        btn_toggle_sub.setFixedSize(32, 32)
        btn_toggle_sub.clicked.connect(lambda: self.subpanel.setVisible(not self.subpanel.isVisible()))
        # El título ya se muestra en la lista de chats de la derecha: aquí no
        # se repite. Se conserva el objeto porque otras rutas le escriben texto.
        self.lbl_titulo_chat = QLabel("Conversación local")
        self.lbl_titulo_chat.setVisible(False)
        sub_head.addWidget(btn_toggle_sub)
        sub_head.addStretch(1)
        conv_lay.addLayout(sub_head)

        # ---- Permisos SOLO de esta conversación ----
        # Cada chat guarda su propia copia. Encender o apagar aquí no cambia
        # los permisos de ningún otro chat (ni los de Israel, ni los de un
        # seguidor).
        self.fila_permisos_chat = QFrame()
        self.fila_permisos_chat.setObjectName("PermisosChat")
        self.fila_permisos_chat.setStyleSheet(
            f"QFrame#PermisosChat {{ background-color: {BG_SURFACE}; "
            f"border: 1px solid {BORDER_SUBTLE}; border-radius: 10px; }}"
        )
        perm_lay = QHBoxLayout(self.fila_permisos_chat)
        perm_lay.setContentsMargins(8, 4, 8, 4)
        perm_lay.setSpacing(6)
        lbl_perm = QLabel("Permisos de este chat")
        lbl_perm.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 11px;")
        perm_lay.addWidget(lbl_perm)
        perm_lay.addStretch(1)
        self._btns_permisos_chat: dict[str, QPushButton] = {}
        for clave, etiqueta, tip in (
            ("leer_archivos", "Leer archivos", "Permite leer archivos solo en este chat"),
            (
                "editar_archivos",
                "Editar archivos",
                "Permite crear, editar o borrar archivos solo en este chat",
            ),
            ("ejecutar_comandos", "Comandos", "Permite ejecutar comandos solo en este chat"),
            ("investigar_web", "Internet", "Permite investigar y navegar por la web solo en este chat"),
        ):
            b = QPushButton(etiqueta)
            b.setProperty("variant", "seg")
            b.setProperty("active", True)
            b.setCheckable(False)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, k=clave: self._alternar_permiso_chat(k))
            perm_lay.addWidget(b)
            self._btns_permisos_chat[clave] = b
        self.fila_permisos_chat.setVisible(False)
        conv_lay.addWidget(self.fila_permisos_chat)

        # Scroll de burbujas
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.installEventFilter(self)
        self.scroll.viewport().installEventFilter(self)
        self._cont_msgs = QWidget()
        self._cont_msgs.setStyleSheet("background: transparent;")
        self._lay_msgs = QVBoxLayout(self._cont_msgs)
        self._lay_msgs.setContentsMargins(4, 6, 8, 6)
        self._lay_msgs.setSpacing(12)
        self._lay_msgs.addStretch(1)
        self.scroll.setWidget(self._cont_msgs)
        conv_lay.addWidget(self.scroll, 1)

        # Panel vivo de pasos/razonamiento: alineado únicamente del lado de Atenea (izquierda)
        # y colapsado por defecto para no empujar ni hacer saltar los mensajes del usuario.
        self.marco_progreso = QFrame()
        self.marco_progreso.setVisible(False)
        self.marco_progreso.setStyleSheet("background: transparent; border: none;")
        mp_lay = QHBoxLayout(self.marco_progreso)
        mp_lay.setContentsMargins(4, 2, 4, 2)
        mp_lay.setSpacing(0)
        self._acordeon_vivo = PasoReasoningAccordion("En proceso", [], abierto=False)
        self._acordeon_vivo.setMaximumWidth(460)
        mp_lay.addWidget(self._acordeon_vivo)
        mp_lay.addStretch(1)
        conv_lay.addWidget(self.marco_progreso)

        # Indicador de escucha activa
        self.banner_mic = QFrame()
        self.banner_mic.setVisible(False)
        self.banner_mic.setStyleSheet(
            f"QFrame {{ background-color: rgba(255, 83, 112, 0.14); border: 1px solid {DANGER}; border-radius: 12px; }}"
        )
        bm_lay = QHBoxLayout(self.banner_mic)
        bm_lay.setContentsMargins(12, 6, 12, 6)
        bm_ico = QLabel()
        bm_ico.setPixmap(svg_pixmap("mic", DANGER, 16))
        bm_ico.setStyleSheet("background: transparent; border: none;")
        bm_lbl = QLabel("Escuchando… habla ahora (pulsa de nuevo para enviar)")
        bm_lbl.setStyleSheet(f"color: {TEXT_PRIMARY}; font-weight: 600; font-size: 12.5px; background: transparent; border: none;")
        self.barra_rms = QProgressBar()
        self.barra_rms.setRange(0, 100)
        self.barra_rms.setTextVisible(False)
        self.barra_rms.setFixedSize(110, 6)
        self.barra_rms.setStyleSheet(
            f"QProgressBar {{ background: {BG_BASE}; border-radius: 3px; border: none; }}"
            f"QProgressBar::chunk {{ background: {DANGER}; border-radius: 3px; }}"
        )
        bm_lay.addWidget(bm_ico)
        bm_lay.addWidget(bm_lbl, 1)
        bm_lay.addWidget(self.barra_rms)
        conv_lay.addWidget(self.banner_mic)

        # Tira de adjuntos
        self.visor_adjuntos = QFrame()
        self.visor_adjuntos.setVisible(False)
        self._lay_adjuntos = QHBoxLayout(self.visor_adjuntos)
        self._lay_adjuntos.setContentsMargins(0, 0, 0, 0)
        self._lay_adjuntos.setSpacing(8)
        self._lay_adjuntos.addStretch(1)
        conv_lay.addWidget(self.visor_adjuntos)

        # Composer flotante animado (React Bits PromptBar + BorderGlow + ThoughtLine)
        self._composer = AnimatedPromptBar()
        composer = self._composer
        self.estado_generando.connect(self._composer.set_pensando)
        comp_lay = QHBoxLayout(composer)
        comp_lay.setContentsMargins(10, 6, 10, 6)
        comp_lay.setSpacing(6)

        btn_img = QPushButton()
        btn_img.setProperty("variant", "ghost")
        btn_img.setIcon(svg_icon("image", TEXT_SECONDARY, 18))
        btn_img.setToolTip("Adjuntar imagen (o Ctrl+V / arrastrar)")
        btn_img.setFixedSize(36, 36)
        btn_img.clicked.connect(self._adjuntar_imagen)

        btn_doc = QPushButton()
        btn_doc.setProperty("variant", "ghost")
        btn_doc.setIcon(svg_icon("document", TEXT_SECONDARY, 18))
        btn_doc.setToolTip("Adjuntar documento local")
        btn_doc.setFixedSize(36, 36)
        btn_doc.clicked.connect(self._adjuntar_documento)

        self.btn_mic = QPushButton()
        self.btn_mic.setProperty("variant", "ghost")
        self.btn_mic.setIcon(svg_icon("mic", TEXT_SECONDARY, 18))
        self.btn_mic.setToolTip("Micrófono local (Whisper)")
        self.btn_mic.setFixedSize(36, 36)
        self.btn_mic.clicked.connect(self.alternar_microfono)

        self.entrada = ComposerTextEdit()
        self.entrada.enviar_solicitado.connect(self.enviar)
        self.entrada.imagen_pegada.connect(self._pegar_imagen_portapapeles)
        # El editor hijo consume los drops: reenviamos los de imagen al chat.
        self.entrada.installEventFilter(self)

        self.btn_detener = QPushButton("Detener")
        self.btn_detener.setProperty("variant", "danger")
        self.btn_detener.setIcon(svg_icon("stop", "#FFFFFF", 14))
        self.btn_detener.setVisible(False)
        self.btn_detener.clicked.connect(self.detener)

        self.btn_enviar = QPushButton("Enviar")
        self.btn_enviar.setProperty("variant", "primary")
        self.btn_enviar.setIcon(svg_icon("send", "#FFFFFF", 15))
        self.btn_enviar.clicked.connect(self.enviar)

        comp_lay.addWidget(btn_img, 0, Qt.AlignmentFlag.AlignBottom)
        comp_lay.addWidget(btn_doc, 0, Qt.AlignmentFlag.AlignBottom)
        comp_lay.addWidget(self.btn_mic, 0, Qt.AlignmentFlag.AlignBottom)
        comp_lay.addWidget(self.entrada, 1)
        comp_lay.addWidget(self.btn_detener, 0, Qt.AlignmentFlag.AlignBottom)
        comp_lay.addWidget(self.btn_enviar, 0, Qt.AlignmentFlag.AlignBottom)
        conv_lay.addWidget(composer)

        raiz.addWidget(conv, 1)
        self._mostrar_estado_vacio("Escribe para hablar con Atenea o usa el micrófono local.")

    # --- Mensajes en el área de conversación ------------------------------------
    def _limpiar_burbujas(self) -> None:
        while self._lay_msgs.count() > 1:
            item = self._lay_msgs.takeAt(0)
            if item and item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        self._cont_msgs.setMinimumHeight(0)
        self._lay_msgs.invalidate()

    def set_animaciones_activas(self, activo: bool) -> None:
        self._animaciones_hero = bool(activo)
        hero = getattr(self, "_hero_aurora", None)
        if hero is not None:
            try:
                hero.set_animaciones_activas(self._animaciones_hero)
            except Exception:
                pass

    def _lanzar_sugerencia_bento(self, prompt: str) -> None:
        if not prompt or self._enviando:
            return
        self.entrada.setPlainText(prompt)
        self.entrada.setFocus()
        QTimer.singleShot(150, self.enviar)

    def _mostrar_estado_vacio(self, texto: str) -> None:
        if hasattr(self, "fila_permisos_chat"):
            self.fila_permisos_chat.setVisible(False)
        self._limpiar_burbujas()
        hero = AuroraHeroCanvas()
        hero.set_animaciones_activas(getattr(self, "_animaciones_hero", True))
        self._hero_aurora = hero
        hero.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        hero.setMinimumHeight(240)

        h_lay = QVBoxLayout(hero)
        h_lay.setContentsMargins(24, 38, 24, 38)
        h_lay.setSpacing(12)
        h_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # Orbe vivo centrado
        orbe = AteneaOrbWidget(60, interactivo=False, mostrar_particulas=True)
        h_lay.addWidget(orbe, 0, Qt.AlignmentFlag.AlignCenter)

        # Título ShinyText animado (React Bits)
        titulo = ShinyTextLabel("¿En qué trabajamos hoy, Israel?", font_size=20)
        titulo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        h_lay.addWidget(titulo)

        # Subtítulo editorial limpio
        lbl = QLabel(texto or "Escribe para hablar con Atenea o usa el micrófono local.")
        lbl.setStyleSheet(
            f"color: {TEXT_SECONDARY}; font-size: 13px; background: transparent; border: none;"
        )
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setWordWrap(True)
        h_lay.addWidget(lbl)

        self._lay_msgs.insertWidget(0, hero)
        QTimer.singleShot(0, self._ajustar_altura_contenido)

    def _mensaje_aviso(self, texto: str) -> None:
        lbl = QLabel(texto)
        lbl.setWordWrap(True)
        lbl.setStyleSheet(
            f"color: {TEXT_SECONDARY}; background-color: {BG_SURFACE}; border: 1px solid {BORDER_SUBTLE}; "
            "border-radius: 10px; padding: 8px 12px; font-size: 12.5px;"
        )
        self._lay_msgs.insertWidget(max(0, self._lay_msgs.count() - 1), lbl)
        QTimer.singleShot(0, self._ajustar_altura_contenido)
        self._bajar_scroll()

    def _ancho_max_burbuja(self) -> int:
        ancho = self.scroll.viewport().width()
        return min(720, max(1, int(ancho * 0.9))) if ancho > 0 else 720

    def _ajustar_ancho_burbujas(self) -> None:
        ancho = self._ancho_max_burbuja()
        for burbuja in self._cont_msgs.findChildren(MessageBubbleWidget):
            burbuja.setMaximumWidth(ancho)
        for acordeon in self._cont_msgs.findChildren(PasoReasoningAccordion):
            acordeon.setMaximumWidth(ancho)
        QTimer.singleShot(0, self._ajustar_altura_contenido)

    def _ajustar_altura_contenido(self) -> None:
        self._lay_msgs.invalidate()
        self._lay_msgs.activate()
        self._cont_msgs.setMinimumHeight(self._lay_msgs.sizeHint().height())
        self._cont_msgs.updateGeometry()

    def _insertar_burbuja(self, mensaje: dict[str, Any]) -> None:
        """Coloca 'Tú' a la derecha y 'Atenea' a la izquierda, sin encimarlos."""
        burbuja = MessageBubbleWidget(
            mensaje,
            al_copiar=self._copiar_texto,
            al_editar=self._editar_mensaje,
            al_borrar=self._borrar_mensaje,
            al_ver_imagen=self._mostrar_visor_imagen,
        )
        ancho = self._ancho_max_burbuja()
        burbuja.setMaximumWidth(ancho)

        es_usuario = str(mensaje.get("rol") or mensaje.get("role") or "") == "user"
        meta = mensaje.get("meta") if isinstance(mensaje.get("meta"), dict) else {}
        pasos_meta = meta.get("pasos") if isinstance(meta.get("pasos"), list) else []
        pasos = _pasos_visibles(pasos_meta)

        if not es_usuario and pasos:
            acordeon = PasoReasoningAccordion(
                _titulo_proceso(pasos, en_vivo=False),
                pasos,
                abierto=False,
            )
            acordeon.setMaximumWidth(ancho)
            fila_ac = QHBoxLayout()
            fila_ac.setContentsMargins(0, 0, 0, 0)
            fila_ac.setSpacing(0)
            fila_ac.addWidget(acordeon, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            fila_ac.addStretch(1)
            cont_ac = QWidget()
            cont_ac.setStyleSheet("background: transparent;")
            cont_ac.setLayout(fila_ac)
            self._lay_msgs.insertWidget(max(0, self._lay_msgs.count() - 1), cont_ac)

        fila = QHBoxLayout()
        fila.setContentsMargins(0, 0, 0, 0)
        fila.setSpacing(0)
        if es_usuario:
            fila.addStretch(1)
            fila.addWidget(burbuja, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        else:
            fila.addWidget(burbuja, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            fila.addStretch(1)
        contenedor = QWidget()
        contenedor.setStyleSheet("background: transparent;")
        contenedor.setLayout(fila)
        self._lay_msgs.insertWidget(max(0, self._lay_msgs.count() - 1), contenedor)
        QTimer.singleShot(0, self._ajustar_altura_contenido)

    def _mostrar_visor_imagen(self, dato_o_ruta: str, titulo: str = "Vista previa de imagen") -> None:
        try:
            modal = VisorImagenModal(self, dato_o_ruta, titulo)
            modal.exec()
        except Exception:
            pass

    def _bajar_scroll(self) -> None:
        self._scroll_final_pendiente = True
        self._scroll_final_reintentos = 0
        self._scroll_final_max_observado = None
        self._scroll_final_rango_estable = 0
        self._reprogramar_scroll_al_final()

    def _reprogramar_scroll_al_final(self, *_rango: int) -> None:
        if self._scroll_final_pendiente:
            self._timer_scroll_final.start()

    def _al_cambiar_rango_scroll(self, *_rango: int) -> None:
        if not self._scroll_final_pendiente:
            return
        self._scroll_final_reintentos = 0
        self._scroll_final_max_observado = None
        self._scroll_final_rango_estable = 0
        self._reprogramar_scroll_al_final()

    def _cancelar_scroll_al_final(self, *_args: Any) -> None:
        self._scroll_final_pendiente = False
        self._timer_scroll_final.stop()

    def _finalizar_scroll_al_final(self) -> None:
        if not self._scroll_final_pendiente or not self.scroll.isVisible():
            return
        barra = self.scroll.verticalScrollBar()
        maximo = barra.maximum()
        barra.setValue(maximo)
        self._scroll_final_reintentos += 1
        if maximo == self._scroll_final_max_observado:
            self._scroll_final_rango_estable += 1
        else:
            self._scroll_final_max_observado = maximo
            self._scroll_final_rango_estable = 0
        if (
            self._scroll_final_reintentos < 8
            or self._scroll_final_rango_estable < 3
        ):
            self._timer_scroll_final.start()
        else:
            self._scroll_final_pendiente = False

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._reprogramar_scroll_al_final()

    def aplicar_mensajes(self, mensajes: list[dict[str, Any]]) -> None:
        self._mensajes_cache = list(mensajes)
        self._limpiar_burbujas()
        if not mensajes:
            self._mostrar_estado_vacio("Chat vacío. Escribe el primer mensaje para iniciar.")
            return
        for mensaje in mensajes:
            contenido = str(mensaje.get("texto") or "")
            meta_m = mensaje.get("meta") if isinstance(mensaje.get("meta"), dict) else {}
            if not contenido and not meta_m.get("imagenes"):
                continue
            self._insertar_burbuja(mensaje)
        self._bajar_scroll()

    def _fin_sincronizacion_chat(self) -> None:
        self._sincronizando_chat = False

    def sincronizar_chat_activo(self) -> None:
        """Trae mensajes y chats nuevos (voz, pruebas u otro proceso) sin parpadear."""
        if self._enviando or getattr(self, "_sincronizando_chat", False):
            return
        self._sincronizando_chat = True
        cid = self._chat_actual

        def tarea() -> None:
            chats: list[dict[str, Any]] = []
            nuevos: list[dict[str, Any]] = []
            chat_obj: dict[str, Any] = {}
            proyecto: dict[str, Any] = {}
            try:
                chats = self.api.listar_chats()
            except Exception:
                pass
            if cid:
                try:
                    datos = self.api.obtener_chat(cid)
                    mensajes = datos.get("mensajes")
                    nuevos = [m for m in mensajes if isinstance(m, dict)] if isinstance(mensajes, list) else []
                    chat_obj = datos.get("chat") or {}
                    proyecto = datos.get("proyecto") or {}
                except Exception:
                    pass
            try:
                self._puente.publicar(
                    self._aplicar_sincronizacion_chat, cid, nuevos, chat_obj, proyecto, chats
                )
            except Exception:
                self._puente.publicar(self._fin_sincronizacion_chat)

        self._en_hilo(tarea, "atenea-sync-chat")

    def _aplicar_sincronizacion_chat(
        self,
        cid: str,
        nuevos: list[dict[str, Any]],
        chat_obj: dict[str, Any],
        proyecto: dict[str, Any],
        chats: list[dict[str, Any]],
    ) -> None:
        self._sincronizando_chat = False
        if self._enviando:
            return

        # Si el chat abierto cambió de proyecto fuera de la ventana, conserva su
        # contexto para los siguientes mensajes.
        if isinstance(proyecto, dict) and proyecto.get("id"):
            pid_sync = str(proyecto["id"])
            if pid_sync != (self._proyecto_actual or ""):
                self._aplicar_proyecto_del_chat(pid_sync, str(proyecto.get("nombre") or ""))

        # La lista de chats puede haber cambiado fuera de esta ventana (pruebas, voz).
        firma_nueva = [
            (str(c.get("id") or ""), str(c.get("titulo") or ""), str(c.get("actualizado") or ""))
            for c in chats
        ]
        firma_actual = [
            (str(c.get("id") or ""), str(c.get("titulo") or ""), str(c.get("actualizado") or ""))
            for c in self._chats_cache
        ]
        if firma_nueva != firma_actual:
            self._chats_cache = chats
            if self._tab_lista == "chats":
                self._filtrar_lista()
                if cid:
                    self.lista.blockSignals(True)
                    try:
                        self._seleccionar_id_en_lista(cid)
                    finally:
                        self.lista.blockSignals(False)

        if not cid or not nuevos:
            return
        # Un cambio de chat mientras llegaba la respuesta no debe pintarse aquí.
        if cid != self._chat_actual:
            return

        sig_nueva = [(str(m.get("id") or ""), str(m.get("rol") or "")) for m in nuevos]
        sig_actual = [(str(m.get("id") or ""), str(m.get("rol") or "")) for m in self._mensajes_cache]
        if sig_nueva == sig_actual:
            return

        if isinstance(chat_obj, dict) and chat_obj.get("titulo"):
            contexto = str(chat_obj.get("titulo") or "Chat")
            if isinstance(proyecto, dict) and proyecto.get("nombre"):
                contexto = f"{proyecto['nombre']} · {contexto}"
            self.lbl_titulo_chat.setText(contexto)

        if sig_actual and len(sig_nueva) > len(sig_actual) and sig_nueva[: len(sig_actual)] == sig_actual:
            self._mensajes_cache = list(nuevos)
            for mensaje in nuevos[len(sig_actual) :]:
                self._insertar_burbuja(mensaje)
            self._bajar_scroll()
        else:
            self.aplicar_mensajes(nuevos)

    def _copiar_texto(self, texto: str) -> None:
        cb = QGuiApplication.clipboard()
        if cb is not None:
            cb.setText(texto)
        self._avisar("Copiado al portapapeles", "ok")

    # --- Chats y Proyectos -----------------------------------------------------
    def _cambiar_tab_lista(self, tab: str) -> None:
        self._tab_lista = tab
        self.btn_tab_chats.setProperty("active", tab == "chats")
        self.btn_tab_proyectos.setProperty("active", tab == "proyectos")
        for b in (self.btn_tab_chats, self.btn_tab_proyectos):
            b.style().unpolish(b)
            b.style().polish(b)
        self.btn_cta.setText("Nuevo chat" if tab == "chats" else "Nuevo proyecto")
        self._cambiar_modo_seleccion(False, recargar=False)
        self.fila_filtro_chats.setVisible(tab == "chats")
        if tab == "chats":
            self.cargar_chats()
        else:
            self.cargar_proyectos()

    def _es_chat_seguidor_ui(self, chat: dict[str, Any]) -> bool:
        try:
            from memory.stream_chats import es_chat_seguidor

            return es_chat_seguidor(chat)
        except Exception:
            return False

    def _chat_pasa_filtro(self, chat: dict[str, Any]) -> bool:
        es_seguidor = self._es_chat_seguidor_ui(chat)
        if self._filtro_chats == "mios":
            return not es_seguidor
        if self._filtro_chats == "seguidores":
            return es_seguidor
        return True

    def _cambiar_filtro_chats(self, filtro: str) -> None:
        if filtro not in self._btns_filtro_chats:
            return
        self._filtro_chats = filtro
        for clave, boton in self._btns_filtro_chats.items():
            boton.setProperty("active", clave == filtro)
            boton.style().unpolish(boton)
            boton.style().polish(boton)
        if self._tab_lista != "chats":
            return
        self._filtrar_lista()
        actual = next(
            (
                c
                for c in self._chats_cache
                if str(c.get("id") or "") == str(self._chat_actual or "")
            ),
            None,
        )
        if actual is None or not self._chat_pasa_filtro(actual):
            cid = self._primer_chat_visible_id()
            if cid and cid != self._chat_actual:
                self.abrir_chat(cid)

    def _aplicar_permisos_chat(self, permisos: dict[str, Any]) -> None:
        """Pinta los permisos del chat recién abierto (aislados por chat)."""
        for clave in self._permisos_chat:
            self._permisos_chat[clave] = bool(permisos.get(clave, True))
        self._pintar_permisos_chat()
        self.fila_permisos_chat.setVisible(bool(self._chat_actual))

    def _pintar_permisos_chat(self) -> None:
        for clave, boton in self._btns_permisos_chat.items():
            activo = bool(self._permisos_chat.get(clave, True))
            boton.setProperty("active", activo)
            boton.style().unpolish(boton)
            boton.style().polish(boton)

    def _revertir_permiso_chat(self, clave: str, valor_anterior: bool) -> None:
        self._permisos_chat[clave] = bool(valor_anterior)
        self._pintar_permisos_chat()

    def _alternar_permiso_chat(self, clave: str) -> None:
        """Cambia un permiso SOLO en el chat abierto y lo persiste."""
        if clave not in self._permisos_chat:
            return
        anterior = bool(self._permisos_chat.get(clave, True))
        self._permisos_chat[clave] = not anterior
        self._pintar_permisos_chat()
        chat_id = str(self._chat_actual or "").strip()
        if not chat_id:
            return
        nuevos = dict(self._permisos_chat)

        def tarea() -> None:
            try:
                guardados = self.api.guardar_permisos_chat(chat_id, nuevos)
                permisos = guardados.get("permisos") if isinstance(guardados, dict) else None
                if isinstance(permisos, dict):
                    self._puente.publicar(self._aplicar_permisos_chat, permisos)
            except Exception as exc:
                self._puente.publicar(
                    self._avisar, f"No pude guardar el permiso del chat: {exc}", "error"
                )
                # Revertir el estado visual para no mentir sobre lo guardado.
                self._puente.publicar(self._revertir_permiso_chat, clave, anterior)

        self._en_hilo(tarea, "atenea-permisos-chat")

    def _cta_contextual(self) -> None:
        if self._tab_lista == "chats":
            self._nuevo_chat()
        else:
            self._nuevo_proyecto()

    def _limpiar_filtro_proyecto(self) -> None:
        self._proyecto_actual = None
        self._proyecto_nombre = ""
        self.chip_proyecto.setVisible(False)
        self.lbl_titulo_chat.setText("Conversación local")
        self.cargar_chats()

    def cargar_chats(self, seleccionar_actual: bool = True) -> None:
        def tarea() -> None:
            try:
                chats = self.api.listar_chats()
            except Exception:
                chats = []
            self._puente.publicar(self._aplicar_chats, chats, seleccionar_actual)

        self._en_hilo(tarea, "atenea-chats-ui")

    def _aplicar_chats(self, chats: list[dict[str, Any]], seleccionar_actual: bool) -> None:
        self._chats_cache = chats
        if self._tab_lista != "chats":
            return
        self._filtrar_lista()
        if seleccionar_actual and self._chat_actual:
            self._seleccionar_id_en_lista(self._chat_actual)
        elif not self._chat_actual:
            cid = self._primer_chat_visible_id()
            if cid:
                self._seleccionar_id_en_lista(cid)
                self.abrir_chat(cid)

    def cargar_proyectos(self) -> None:
        def tarea() -> None:
            try:
                proyectos = self.api.proyectos()
            except Exception:
                proyectos = []
            self._puente.publicar(self._aplicar_proyectos, proyectos)

        self._en_hilo(tarea, "atenea-proyectos-ui")

    def _aplicar_proyectos(self, proyectos: list[dict[str, Any]]) -> None:
        self._proyectos_cache = proyectos
        if self._tab_lista == "proyectos":
            self._filtrar_lista()

    def _crear_fila_lista(
        self,
        oid: str,
        titulo: str,
        subtitulo: str,
        icono: str,
        color_icono: str,
        *,
        indent: int = 0,
        permitir_eliminar: bool = True,
        mostrar_checkbox: bool | None = None,
        es_proyecto: bool = False,
    ) -> QFrame:
        seleccionado = oid in self._seleccionados
        if mostrar_checkbox is None:
            mostrar_checkbox = self._modo_seleccion
        card = QFrame()
        card.setObjectName("ChatListRow")
        borde = ACCENT if (self._modo_seleccion and seleccionado) else "transparent"
        fondo = "rgba(110, 123, 242, 0.14)" if (self._modo_seleccion and seleccionado) else "transparent"
        card.setStyleSheet(
            f"QFrame#ChatListRow {{ background-color: {fondo}; border: 1px solid {borde}; border-radius: 8px; }}"
            f"QFrame#ChatListRow:hover {{ background-color: rgba(255, 255, 255, 0.04); border-color: {BORDER_SUBTLE}; }}"
        )
        lay = QHBoxLayout(card)
        lay.setContentsMargins(6 + indent, 5, 4, 5)
        lay.setSpacing(7)

        if mostrar_checkbox:
            chk = QCheckBox()
            chk.setChecked(seleccionado)
            chk.setToolTip("Seleccionar para eliminar")
            chk.clicked.connect(lambda _=False, i=oid: self._toggle_seleccion_id(i))
            lay.addWidget(chk)
            if oid:
                self._filas_sel[oid] = (chk, card)
        else:
            lbl_ico = QLabel()
            lbl_ico.setPixmap(svg_pixmap(icono, color_icono, 15))
            lbl_ico.setStyleSheet("background: transparent; border: none;")
            lay.addWidget(lbl_ico)

        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(1)
        lbl_t = QLabel(titulo)
        lbl_t.setStyleSheet(
            f"color: {TEXT_PRIMARY}; font-size: 12.5px; font-weight: 600; background: transparent; border: none;"
        )
        col.addWidget(lbl_t)
        if subtitulo:
            lbl_s = QLabel(subtitulo)
            lbl_s.setStyleSheet(
                f"color: {TEXT_MUTED}; font-size: 10.5px; background: transparent; border: none;"
            )
            col.addWidget(lbl_s)
        lay.addLayout(col, 1)

        if not self._modo_seleccion and oid and permitir_eliminar:
            btn_trash = QPushButton()
            btn_trash.setProperty("variant", "ghost")
            btn_trash.setIcon(svg_icon("trash", TEXT_MUTED, 14))
            btn_trash.setToolTip("Seleccionar para eliminar")
            btn_trash.setFixedSize(26, 26)
            btn_trash.clicked.connect(
                lambda _=False, i=oid, p=es_proyecto: self._iniciar_seleccion_con(
                    i, es_proyecto=p
                )
            )
            lay.addWidget(btn_trash)

        return card

    def _filtrar_lista(self) -> None:
        filtro = self.inp_buscar.text().strip().lower()
        self.lista.blockSignals(True)
        self.lista.clear()
        self._filas_sel.clear()
        if self._tab_lista == "chats":
            for chat in self._chats_cache:
                if chat.get("proyecto_id"):
                    continue
                if not self._chat_pasa_filtro(chat):
                    continue
                titulo = str(chat.get("titulo") or "Sin título")
                if filtro and filtro not in titulo.lower():
                    continue
                fecha = _hora_relativa(str(chat.get("actualizado") or chat.get("creado") or ""))
                texto = f"{titulo[:46]}" + (f"\n{fecha}" if fecha else "")
                oid = str(chat.get("id") or "")
                item = QListWidgetItem(texto)
                item.setForeground(Qt.GlobalColor.transparent)
                item.setSizeHint(QSize(0, 48))
                item.setData(Qt.ItemDataRole.UserRole, oid)
                item.setData(Qt.ItemDataRole.UserRole + 2, "chat_libre")
                self.lista.addItem(item)
                subtitulo = fecha
                if self._es_chat_seguidor_ui(chat):
                    subtitulo = "Seguidor · " + (fecha or "sin actividad")
                self.lista.setItemWidget(
                    item,
                    self._crear_fila_lista(oid, titulo[:28], subtitulo, "chat", ACCENT_BRIGHT),
                )
        else:
            for proy in self._proyectos_cache:
                oid_proyecto = str(proy.get("id") or "")
                nombre = str(proy.get("nombre") or "Proyecto")
                carpeta = str(proy.get("carpeta") or "")
                chats_proyecto = proy.get("chats") or []
                abierto = oid_proyecto in self._proyectos_abiertos
                n_chats = len(chats_proyecto)
                subtitulo = carpeta + (f" · {n_chats} chat(es)" if n_chats else "")
                if filtro and filtro not in nombre.lower() and filtro not in subtitulo.lower():
                    continue
                texto = f"{'▾' if abierto else '▸'} {nombre[:38]}"
                item = QListWidgetItem(texto)
                item.setForeground(Qt.GlobalColor.transparent)
                item.setSizeHint(QSize(0, 48))
                item.setData(Qt.ItemDataRole.UserRole, oid_proyecto)
                item.setData(Qt.ItemDataRole.UserRole + 1, nombre)
                item.setData(Qt.ItemDataRole.UserRole + 2, "proyecto")
                self.lista.addItem(item)
                self.lista.setItemWidget(
                    item,
                    self._crear_fila_lista(
                        oid_proyecto,
                        nombre[:26],
                        subtitulo[:28],
                        "folder",
                        CYAN,
                        mostrar_checkbox=(
                            self._modo_seleccion and self._seleccion_es_proyecto
                        ),
                        es_proyecto=True,
                    ),
                )

                if not abierto:
                    continue

                if not self._modo_seleccion:
                    item_nuevo = QListWidgetItem("＋ Nuevo chat")
                    item_nuevo.setForeground(Qt.GlobalColor.transparent)
                    item_nuevo.setSizeHint(QSize(0, 42))
                    item_nuevo.setData(Qt.ItemDataRole.UserRole, oid_proyecto)
                    item_nuevo.setData(Qt.ItemDataRole.UserRole + 2, "nuevo_chat_proyecto")
                    self.lista.addItem(item_nuevo)
                    self.lista.setItemWidget(
                        item_nuevo,
                        self._crear_fila_lista(
                            "", "＋ Nuevo chat", "", "plus", ACCENT_BRIGHT,
                            indent=18, permitir_eliminar=False,
                        ),
                    )

                if self._modo_seleccion and self._seleccion_es_proyecto:
                    continue

                for chat in chats_proyecto:
                    chat_id = str(chat.get("id") or "")
                    titulo_chat = str(chat.get("titulo") or "Sin título")
                    if filtro and filtro not in titulo_chat.lower() and filtro not in nombre.lower():
                        continue
                    item_chat = QListWidgetItem(titulo_chat[:42])
                    item_chat.setForeground(Qt.GlobalColor.transparent)
                    item_chat.setSizeHint(QSize(0, 44))
                    item_chat.setData(Qt.ItemDataRole.UserRole, chat_id)
                    item_chat.setData(Qt.ItemDataRole.UserRole + 1, titulo_chat)
                    item_chat.setData(Qt.ItemDataRole.UserRole + 2, "chat_proyecto")
                    self.lista.addItem(item_chat)
                    self.lista.setItemWidget(
                        item_chat,
                        self._crear_fila_lista(
                            chat_id,
                            titulo_chat[:28],
                            "",
                            "chat",
                            ACCENT_BRIGHT,
                            indent=18,
                            permitir_eliminar=True,
                            es_proyecto=False,
                        ),
                    )
        self.lista.blockSignals(False)
        if self._modo_seleccion:
            self._actualizar_barra_seleccion()

    def _primer_chat_visible_id(self) -> str:
        for i in range(self.lista.count()):
            it = self.lista.item(i)
            if it.data(Qt.ItemDataRole.UserRole + 2) == "chat_libre":
                oid = str(it.data(Qt.ItemDataRole.UserRole) or "")
                if oid:
                    return oid
        return ""

    def _seleccionar_id_en_lista(self, target_id: str) -> None:
        for i in range(self.lista.count()):
            it = self.lista.item(i)
            if str(it.data(Qt.ItemDataRole.UserRole) or "") == target_id:
                self.lista.setCurrentItem(it)
                break

    def _al_clic_item(self, item: QListWidgetItem) -> None:
        oid = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if not oid:
            return
        if self._modo_seleccion:
            tipo = item.data(Qt.ItemDataRole.UserRole + 2)
            if self._tab_lista == "proyectos":
                if self._seleccion_es_proyecto and tipo != "proyecto":
                    return
                if not self._seleccion_es_proyecto and tipo != "chat_proyecto":
                    return
            elif tipo != "chat_libre":
                return
            self._toggle_seleccion_id(oid)
            return
        if self._tab_lista == "proyectos":
            tipo = item.data(Qt.ItemDataRole.UserRole + 2)
            if tipo == "chat_proyecto":
                self.abrir_chat(oid)
            elif tipo == "nuevo_chat_proyecto":
                self._nuevo_chat(oid)
            else:
                if oid in self._proyectos_abiertos:
                    self._proyectos_abiertos.remove(oid)
                else:
                    self._proyectos_abiertos.add(oid)
                self._filtrar_lista()
            return
        self.abrir_chat(oid)

    def _ids_visibles(self) -> list[str]:
        visibles = []
        for i in range(self.lista.count()):
            item = self.lista.item(i)
            tipo = item.data(Qt.ItemDataRole.UserRole + 2)
            if self._tab_lista == "proyectos":
                es_seleccionable = (
                    tipo == "proyecto"
                    if self._seleccion_es_proyecto
                    else tipo == "chat_proyecto"
                )
            else:
                es_seleccionable = tipo == "chat_libre"
            oid = str(item.data(Qt.ItemDataRole.UserRole) or "")
            if es_seleccionable and oid:
                visibles.append(oid)
        return visibles

    def _iniciar_seleccion_con(self, oid: str, *, es_proyecto: bool = False) -> None:
        self._modo_seleccion = True
        self._seleccion_es_proyecto = es_proyecto
        self._seleccionados = {oid} if oid else set()
        self.barra_seleccion.setVisible(True)
        self.lista.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self._filtrar_lista()
        self._actualizar_barra_seleccion()

    def _toggle_seleccion_id(self, oid: str) -> None:
        if not oid:
            return
        if oid in self._seleccionados:
            self._seleccionados.remove(oid)
        else:
            self._seleccionados.add(oid)
        self._sincronizar_estilo_fila(oid)
        self._actualizar_barra_seleccion()

    def _sincronizar_estilo_fila(self, oid: str) -> None:
        ref = self._filas_sel.get(oid)
        if not ref:
            return
        chk, card = ref
        sel = oid in self._seleccionados
        chk.blockSignals(True)
        chk.setChecked(sel)
        chk.blockSignals(False)
        borde = ACCENT if sel else "transparent"
        fondo = "rgba(110, 123, 242, 0.14)" if sel else "transparent"
        card.setStyleSheet(
            f"QFrame#ChatListRow {{ background-color: {fondo}; border: 1px solid {borde}; border-radius: 8px; }}"
        )

    def _cambiar_modo_seleccion(self, activo: bool, recargar: bool = True) -> None:
        self._modo_seleccion = activo
        self._seleccion_es_proyecto = activo and self._tab_lista == "proyectos"
        self.barra_seleccion.setVisible(activo)
        self.lista.setSelectionMode(
            QListWidget.SelectionMode.NoSelection if activo else QListWidget.SelectionMode.SingleSelection
        )
        if not activo:
            self._seleccionados.clear()
            self.lista.clearSelection()
        self._filtrar_lista()
        if activo:
            self._actualizar_barra_seleccion()
        elif recargar:
            self.cargar_chats(seleccionar_actual=True) if self._tab_lista == "chats" else self.cargar_proyectos()

    def salir_modo_seleccion(self) -> bool:
        if self._modo_seleccion:
            self._cambiar_modo_seleccion(False)
            return True
        return False

    def _alternar_seleccionar_todos(self) -> None:
        visibles = self._ids_visibles()
        if not visibles:
            return
        if all(oid in self._seleccionados for oid in visibles):
            self._seleccionados.difference_update(visibles)
        else:
            self._seleccionados.update(visibles)
        for oid in visibles:
            self._sincronizar_estilo_fila(oid)
        self._actualizar_barra_seleccion()

    def _actualizar_barra_seleccion(self) -> None:
        visibles = self._ids_visibles()
        n = len(self._seleccionados)
        self.btn_del_sel.setText(f"Eliminar ({n})")
        self.btn_del_sel.setEnabled(n > 0)
        todos_marcados = bool(visibles) and all(oid in self._seleccionados for oid in visibles)
        self.btn_sel_todos.setText("Deseleccionar todos" if todos_marcados else "Seleccionar todos")

    def _menu_item_lista(self, punto) -> None:
        item = self.lista.itemAt(punto)
        if item is None:
            return
        tipo = item.data(Qt.ItemDataRole.UserRole + 2)
        if self._tab_lista == "proyectos" and tipo != "proyecto":
            if tipo != "chat_proyecto":
                return
        oid = str(item.data(Qt.ItemDataRole.UserRole) or "")
        menu = QMenu(self)
        act_sel = menu.addAction(svg_icon("select_multi", CYAN, 14), "Seleccionar para eliminar")
        act_del = menu.addAction(svg_icon("trash", DANGER, 14), "Eliminar")
        elegida = menu.exec(self.lista.mapToGlobal(punto))
        if elegida is act_sel and oid:
            self._iniciar_seleccion_con(oid, es_proyecto=tipo == "proyecto")
        elif elegida is act_del and oid:
            self._borrar_items([oid], es_proyecto=tipo == "proyecto")

    def _eliminar_seleccion(self) -> None:
        ids = [i for i in self._seleccionados if i]
        if ids:
            self._borrar_items(ids, es_proyecto=self._seleccion_es_proyecto)

    def _borrar_items(self, ids: list[str], *, es_proyecto: bool | None = None) -> None:
        es_proy = (
            self._seleccion_es_proyecto if es_proyecto is None else es_proyecto
        )
        sust = "proyecto" if es_proy else "chat"
        et = sust if len(ids) == 1 else f"{sust}s"
        if not ConfirmModal.preguntar(
            self,
            f"¿Eliminar {len(ids)} {et}?",
            "Esta acción eliminará el historial seleccionado de forma permanente.",
            "Eliminar",
            peligro=True,
            icono="trash",
        ):
            return

        def tarea() -> None:
            for oid in ids:
                try:
                    if es_proy:
                        self.api.borrar_proyecto(oid)
                    else:
                        self.api.borrar_chat(oid)
                except Exception:
                    pass
            self._puente.publicar(self._fin_borrar_items, ids, es_proy)

        self._en_hilo(tarea, "atenea-borrar-items")

    def _fin_borrar_items(self, ids: list[str], es_proy: bool) -> None:
        self._cambiar_modo_seleccion(False, recargar=False)
        if es_proy:
            self._proyectos_abiertos.difference_update(ids)
            if self._proyecto_actual in ids:
                self._limpiar_filtro_proyecto()
            self.cargar_proyectos()
        else:
            if self._chat_actual in ids:
                self._chat_actual = None
                self._proyecto_actual = None
                self._proyecto_nombre = ""
                self._mostrar_estado_vacio("Chat eliminado. Crea o abre otra conversación.")
            if self._tab_lista == "proyectos":
                self.cargar_proyectos()
            else:
                self.cargar_chats()

    def _aplicar_mensajes_si_actual(
        self, gen: int, mensajes: list[dict[str, Any]]
    ) -> None:
        """Solo la recarga mas reciente puede pintar la conversacion."""
        if gen != self._gen_recarga or not self._chat_actual:
            return
        self.aplicar_mensajes(mensajes)

    def _aplicar_proyecto_del_chat(self, pid: str, nombre: str) -> None:
        """Conserva el proyecto asociado al chat para los siguientes mensajes."""
        self._proyecto_actual = pid or None
        self._proyecto_nombre = nombre
        self.chip_proyecto.setVisible(False)

    def abrir_chat(self, chat_id: str) -> None:
        self._chat_actual = chat_id
        self._gen_recarga += 1
        gen = self._gen_recarga

        def tarea() -> None:
            try:
                datos = self.api.obtener_chat(chat_id)
                try:
                    self.api.marcar_chat_activo(chat_id)
                except Exception:
                    pass
            except Exception as exc:
                self._puente.publicar(self._mensaje_aviso, f"No pude abrir el chat: {exc}")
                return
            mensajes = datos.get("mensajes")
            proyecto = datos.get("proyecto") or {}
            chat_obj = datos.get("chat") or {}
            contexto = str(chat_obj.get("titulo") or "Chat")
            pid_proy = str(proyecto.get("id") or "") if isinstance(proyecto, dict) else ""
            nom_proy = str(proyecto.get("nombre") or "") if isinstance(proyecto, dict) else ""
            if nom_proy:
                contexto = f"{nom_proy} · {contexto}"
            self._puente.publicar(self._aplicar_proyecto_del_chat, pid_proy, nom_proy)
            self._puente.publicar(self.lbl_titulo_chat.setText, contexto)
            self._puente.publicar(
                self._aplicar_permisos_chat, datos.get("permisos") or {}
            )
            self._puente.publicar(
                self._aplicar_mensajes_si_actual,
                gen,
                [m for m in mensajes if isinstance(m, dict)] if isinstance(mensajes, list) else [],
            )

        self._en_hilo(tarea, "atenea-abrir-chat")

    def _nuevo_chat(self, proyecto_id: str | None = None) -> None:
        pid = proyecto_id

        def tarea() -> None:
            try:
                chat = self.api.crear_chat(proyecto_id=pid)
            except Exception as exc:
                self._puente.publicar(self._avisar, f"No pude crear el chat: {exc}", "error")
                return
            if chat:
                cid = str(chat.get("id") or "")
                self._puente.publicar(self.abrir_chat, cid)
            self._puente.publicar(self.cargar_chats, True)
            if pid:
                self._puente.publicar(self.cargar_proyectos)

        self._en_hilo(tarea, "atenea-nuevo-chat")

    def _nuevo_proyecto(self) -> None:
        dlg = NuevoProyectoModal(self, self.api)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        nombre = dlg.inp_nombre.text().strip()
        carpeta = dlg.inp_carpeta.text().strip()

        def tarea() -> None:
            try:
                proy = self.api.crear_proyecto(nombre, carpeta)
                if proy:
                    self.api.crear_chat(proyecto_id=str(proy.get("id") or ""))
            except Exception as exc:
                self._puente.publicar(self._avisar, f"No pude crear el proyecto: {exc}", "error")
            self._puente.publicar(self.cargar_proyectos)

        self._en_hilo(tarea, "atenea-nuevo-proyecto")

    # --- Envío, progreso en streaming y cola TTS -------------------------------
    def enviar_texto_directo(self, texto: str) -> None:
        if self._enviando:
            self._avisar("Espera a que termine la respuesta actual", "warn")
            return
        self.entrada.setPlainText(texto)
        self.enviar()

    def _iniciar_progreso_visible(self, pid: str, mensaje: str) -> None:
        self._vaciar_cola_audio()
        self._enviando = True
        self._pid_actual = pid
        self._progreso_cursor = 0
        self._pasos_vivos = []
        self._sondeando_progreso = False
        self._audio_streaming_visto = False
        self._detener_audio_evento.clear()
        self.estado_generando.emit(True)
        self.btn_enviar.setEnabled(False)
        self.btn_detener.setVisible(True)
        self.marco_progreso.setVisible(True)
        self._acordeon_vivo.actualizar_pasos([], mensaje)

    def enviar(self, origen_voz: bool = False) -> None:
        if self._enviando:
            return
        texto_usuario = self.entrada.toPlainText().strip()
        adjuntos = list(self._adjuntos)
        if not texto_usuario and not adjuntos:
            return

        partes: list[str] = [texto_usuario] if texto_usuario else []
        imagenes: list[str] = []
        archivos: list[dict[str, Any]] = []
        for idx, adj in enumerate(adjuntos, 1):
            if adj.get("tipo") == "imagen":
                imagenes.append(str(adj.get("dato") or ""))
            else:
                nombre = str(adj.get("nombre") or "archivo")
                contenido = str(adj.get("texto") or "")[:120_000]
                if contenido:
                    tipo_informe = (
                        " · análisis estático"
                        if adj.get("analisis_estatico")
                        else ""
                    )
                    partes.append(
                        f"### Archivo {idx}: {nombre}{tipo_informe}\n{contenido}"
                    )
                else:
                    partes.append(
                        f"### Archivo adjunto: {nombre} (contenido no extraído)"
                    )
                archivos.append({
                    "nombre": nombre,
                    "formato": str(adj.get("formato") or ""),
                    "tamano": int(adj.get("tamano") or 0),
                    "paginas": adj.get("paginas"),
                    "analisis_estatico": bool(adj.get("analisis_estatico")),
                })

        texto = "\n\n".join(partes)
        pid = uuid.uuid4().hex[:12]
        self._iniciar_progreso_visible(
            pid, "Analizando la solicitud…"
        )
        self.entrada.clear()
        self._limpiar_adjuntos()

        mid_edicion = getattr(self, "_mensaje_en_edicion_id", None)
        self._mensaje_en_edicion_id = None
        self._mensaje_en_edicion_chat_id = None
        if mid_edicion:
            indice_edicion = next(
                (
                    indice
                    for indice, mensaje in enumerate(self._mensajes_cache)
                    if str(mensaje.get("id") or "") == str(mid_edicion)
                ),
                -1,
            )
            if indice_edicion >= 0:
                self.aplicar_mensajes(self._mensajes_cache[:indice_edicion])

        # Burbuja optimista para que el usuario vea su mensaje de inmediato sin desaparecer
        msg_optimista = {
            "id": f"temp_{pid}",
            "rol": "user",
            "texto": texto_usuario or ("Imagen adjunta" if imagenes else "Archivo"),
            "meta": {
                "texto_usuario": texto_usuario,
                "imagenes": imagenes,
                "archivos_info": archivos,
            },
        }
        self._insertar_burbuja(msg_optimista)
        self._mensajes_cache.append(msg_optimista)
        self._bajar_scroll()

        chat_id = self._chat_actual
        proyecto_id = self._proyecto_actual

        def tarea() -> None:
            try:
                if mid_edicion and chat_id:
                    try:
                        resultado_retroceso = self.api.retroceder(
                            chat_id, mid_edicion
                        )
                        eliminados = (
                            resultado_retroceso.get("eliminados", [])
                            if isinstance(resultado_retroceso, dict)
                            else []
                        )
                        if (
                            not isinstance(resultado_retroceso, dict)
                            or not resultado_retroceso.get("ok")
                            or mid_edicion not in eliminados
                        ):
                            raise RuntimeError(
                                "el servidor no confirmó el retroceso del mensaje"
                            )
                    except Exception as exc:
                        self._puente.publicar(
                            self._respuesta_error,
                            f"No se pudo editar el mensaje: {exc}",
                            pid,
                        )
                        return
                    # Iniciar el sondeo DESPUÉS de retroceder para que `progreso.cancelar_todo()`
                    # en el servidor nunca cancele el nuevo `pid` del mensaje editado.
                    self._puente.publicar(self._sondear_progreso, pid)
                resp = self.api.enviar(
                    texto,
                    chat_id,
                    proyecto_id,
                    imagenes,
                    archivos,
                    origen_voz,
                    pid,
                    texto_usuario,
                )
                self._puente.publicar(self._respuesta_lista, resp, pid)
            except Exception as exc:
                self._puente.publicar(self._respuesta_error, str(exc), pid)

        self._en_hilo(tarea, "atenea-enviar")
        if not (mid_edicion and chat_id):
            self._sondear_progreso(pid)

    def _sondear_progreso(self, pid: str) -> None:
        if not self._enviando or pid != self._pid_actual or self._sondeando_progreso:
            return
        self._sondeando_progreso = True

        def tarea() -> None:
            try:
                datos = self.api.progreso(pid, self._progreso_cursor)
                self._puente.publicar(self._aplicar_progreso, pid, datos)
            except Exception:
                self._puente.publicar(self._fin_sondeo_progreso, pid)

        self._en_hilo(tarea, "atenea-progreso")

    def _fin_sondeo_progreso(self, pid: str) -> None:
        self._sondeando_progreso = False
        if self._enviando and pid == self._pid_actual:
            QTimer.singleShot(220, lambda: self._sondear_progreso(pid))

    def _aplicar_progreso(self, pid: str, datos: dict[str, Any]) -> None:
        self._sondeando_progreso = False
        if pid != self._pid_actual:
            return
        siguiente = datos.get("siguiente")
        if isinstance(siguiente, int) and siguiente > self._progreso_cursor:
            self._progreso_cursor = siguiente

        eventos = datos.get("eventos")
        if isinstance(eventos, list):
            for ev in eventos:
                if not isinstance(ev, dict):
                    continue
                tipo = str(ev.get("tipo") or "")
                if tipo == "etapa":
                    self._integrar_etapa(ev)
                elif tipo == "actividad":
                    self._integrar_actividad(ev)
                elif tipo == "ack" and ev.get("texto"):
                    self._pasos_vivos.append({
                        "tipo": "etapa",
                        "texto": str(ev.get("texto")),
                        "estado": "ack",
                        "detalle": "",
                    })
                elif tipo == "plan_paso" and ev.get("texto"):
                    titulo_p = str(ev.get("texto"))
                    est_p = str(ev.get("estado") or "pendiente")
                    actualizado_p = False
                    for existente_p in self._pasos_vivos:
                        if existente_p.get("tipo") == "plan_paso" and existente_p.get("texto") == titulo_p:
                            existente_p["estado"] = est_p
                            actualizado_p = True
                            break
                    if not actualizado_p:
                        self._pasos_vivos.append({
                            "tipo": "plan_paso",
                            "texto": titulo_p,
                            "estado": est_p,
                            "detalle": "",
                        })
                elif tipo == "think" and ev.get("texto"):
                    txt_th = str(ev.get("texto"))
                    actualizado_th = False
                    for existente_th in self._pasos_vivos:
                        if existente_th.get("tipo") == "think_vivo":
                            existente_th["texto"] = txt_th
                            existente_th["estado"] = "think"
                            actualizado_th = True
                            break
                    if not actualizado_th:
                        self._pasos_vivos.append({
                            "tipo": "think_vivo",
                            "texto": txt_th,
                            "estado": "think",
                            "detalle": "",
                        })
                elif tipo == "audio" and ev.get("audio_b64"):
                    self._audio_streaming_visto = True
                    self._encolar_audio(str(ev["audio_b64"]))

        # Respaldo por si un mock devuelve 'pasos'
        pasos_compat = datos.get("pasos")
        if isinstance(pasos_compat, list) and not eventos:
            self._pasos_vivos = [
                {
                    "tipo": "etapa",
                    "texto": str(p.get("etapa") or p.get("tipo") or p.get("texto") or "Paso"),
                    "estado": str(p.get("estado") or "listo"),
                    "detalle": str(p.get("detalle") or ""),
                }
                for p in pasos_compat
                if isinstance(p, dict)
            ]

        pasos_visibles = _pasos_visibles(self._pasos_vivos)
        if pasos_visibles:
            self._acordeon_vivo.actualizar_pasos(
                pasos_visibles,
                _titulo_proceso(pasos_visibles, en_vivo=True),
            )
        else:
            self._acordeon_vivo.actualizar_pasos([], "Analizando la solicitud…")
        # A poll can beat POST /chat and see an unknown (therefore finished)
        # progress channel. Keep polling until the chat response actually ends.
        if self._enviando:
            QTimer.singleShot(220, lambda: self._sondear_progreso(pid))

    def _integrar_etapa(self, ev: dict[str, Any]) -> None:
        nombre = str(ev.get("texto") or "Paso").strip()
        if _paso_interno(nombre):
            return
        estado = str(ev.get("estado") or "en_curso")
        detalle = str(ev.get("detalle") or "")
        ms = ev.get("ms")
        for p in self._pasos_vivos:
            if p.get("texto") == nombre:
                p["estado"] = estado
                if detalle:
                    p["detalle"] = detalle
                if ms is not None:
                    p["ms"] = ms
                return
        self._pasos_vivos.append({
            "texto": nombre, "estado": estado, "detalle": detalle, "ms": ms or 0
        })

    def _integrar_actividad(self, ev: dict[str, Any]) -> None:
        actividad = {
            "tipo": "actividad",
            "categoria": str(ev.get("categoria") or ""),
            "texto": str(ev.get("texto") or "Actividad"),
            "estado": str(ev.get("estado") or "listo"),
            "detalle": str(ev.get("detalle") or ""),
            "recurso": str(ev.get("recurso") or ""),
            "ms": ev.get("ms", 0),
        }
        clave = (
            actividad["categoria"],
            actividad["texto"],
            actividad["recurso"],
        )
        for paso in self._pasos_vivos:
            if (
                paso.get("tipo") == "actividad"
                and (
                    str(paso.get("categoria") or ""),
                    str(paso.get("texto") or ""),
                    str(paso.get("recurso") or ""),
                ) == clave
            ):
                paso.update(actividad)
                return
        self._pasos_vivos.append(actividad)

    def detener(self) -> None:
        self._pid_actual = ""
        self._enviando = False
        self._sondeando_progreso = False
        self.estado_generando.emit(False)
        self.btn_detener.setVisible(False)
        self.btn_enviar.setEnabled(True)
        self.marco_progreso.setVisible(False)
        self._vaciar_cola_audio()

        def tarea() -> None:
            try:
                self.api.cancelar_progreso()
            except Exception:
                pass
            try:
                self.api.detener_voz()
            except Exception:
                pass

        self._en_hilo(tarea, "atenea-detener")

    def _respuesta_lista(
        self, respuesta: dict[str, Any], pid: str | None = None
    ) -> None:
        if pid is not None and pid != self._pid_actual:
            return
        self._pid_actual = ""
        self._enviando = False
        self._sondeando_progreso = False
        self.estado_generando.emit(False)
        self.btn_detener.setVisible(False)
        self.btn_enviar.setEnabled(True)
        self.marco_progreso.setVisible(False)

        chat_id = str(respuesta.get("chat_id") or self._chat_actual or "")
        self._chat_actual = chat_id or None
        # Recarga autoritativa tambien cuando queda pendiente una confirmacion:
        # el mensaje del usuario ya se guardo en la BD antes de pedirla.
        if chat_id:
            self.abrir_chat(chat_id)
        if respuesta.get("historial_guardado") is False:
            self._mensaje_aviso(
                "La acción terminó, pero no se pudo guardar el resultado en el chat."
            )

        reparacion = respuesta.get("reparacion")
        if (
            isinstance(reparacion, dict)
            and reparacion.get("plan_id")
            and reparacion.get("estado") == "pendiente_permiso"
        ):
            archivos = [str(a) for a in (reparacion.get("archivos") or [])]
            objetivo = ", ".join(archivos[:3]) or "la app Atenea"
            aplicar = ConfirmModal.preguntar(
                self,
                "Plan de Modo Seguro",
                (
                    f"Atenea preparó un plan para modificar {objetivo}. El informe "
                    "completo está en el chat. ¿Quieres que lo aplique ahora? Si algo "
                    "falla, se revierte automáticamente."
                ),
                "Sí, aplicar",
                icono="shield",
            )

            def _resolver_reparacion() -> None:
                try:
                    r = (
                        self.api.aprobar_reparacion(str(reparacion["plan_id"]), chat_id)
                        if aplicar
                        else self.api.rechazar_reparacion(str(reparacion["plan_id"]))
                    )
                    if chat_id:
                        self._puente.publicar(self.abrir_chat, chat_id)
                    if isinstance(r, dict) and r.get("audio_b64"):
                        self._puente.publicar(self._encolar_audio, str(r["audio_b64"]))
                except Exception as exc:
                    self._puente.publicar(
                        self._mensaje_aviso, f"No pude resolver el plan: {exc}"
                    )

            self._en_hilo(_resolver_reparacion, "atenea-reparacion")
            return

        if str(respuesta.get("decision") or "") == "pendiente_confirmacion":
            pendiente = str(respuesta.get("id") or "")
            mensaje = str(respuesta.get("mensaje") or "¿Confirmas la acción?")
            nivel = respuesta.get("nivel", "?")
            self._mensaje_aviso(f"(Nivel N{nivel}) {mensaje}")
            if pendiente and ConfirmModal.preguntar(
                self, f"Confirmación requerida (N{nivel})", mensaje, "Sí, confirmar", icono="shield"
            ):
                progreso_id = uuid.uuid4().hex[:12]
                self._iniciar_progreso_visible(
                    progreso_id, "Iniciando la acción autorizada…"
                )

                def confirmar() -> None:
                    try:
                        r = self.api.confirmar(pendiente, "si", progreso_id)
                        self._puente.publicar(
                            self._respuesta_lista, r, progreso_id
                        )
                        if isinstance(r, dict) and r.get("audio_b64"):
                            self._puente.publicar(self._encolar_audio, str(r["audio_b64"]))
                    except Exception as exc:
                        self._puente.publicar(
                            self._respuesta_error,
                            f"No pude confirmar: {exc}",
                            progreso_id,
                        )

                self._en_hilo(confirmar, "atenea-confirmar")
                self._sondear_progreso(progreso_id)
            return

        self.cargar_chats(seleccionar_actual=True)
        if respuesta.get("audio_b64") and not self._audio_streaming_visto:
            self._encolar_audio(str(respuesta["audio_b64"]))

    def _respuesta_error(self, error: str, pid: str | None = None) -> None:
        if pid is not None and pid != self._pid_actual:
            return
        self._pid_actual = ""
        self._enviando = False
        self._sondeando_progreso = False
        self.estado_generando.emit(False)
        self.btn_detener.setVisible(False)
        self.btn_enviar.setEnabled(True)
        self.marco_progreso.setVisible(False)
        self._mensaje_aviso(f"No pude responder: {error}")
        if self._chat_actual:
            self.abrir_chat(self._chat_actual)
            self.cargar_chats(False)

    def _encolar_audio(self, audio_b64: str) -> None:
        if not audio_b64:
            return
        # Si el overlay est? activo, es ?l quien reproduce el audio para evitar doble reproducci?n
        try:
            from core import config_panel
            cfg = config_panel.leer_voz()
            if bool(cfg.get("chat_reproducir_audio", False)) is False:
                return
        except Exception:
            pass
        if not self._hilo_audio_iniciado:
            self._hilo_audio_iniciado = True
            self._en_hilo(self._bucle_audio, "atenea-tts-queue")
        self._cola_audio.put(audio_b64)

    def _vaciar_cola_audio(self) -> None:
        self._detener_audio_evento.set()
        while True:
            try:
                self._cola_audio.get_nowait()
            except queue.Empty:
                break
        try:
            from app.voz import tts_local

            tts_local.detener_audio()
        except Exception:
            pass
        try:
            import pygame

            if pygame.mixer.get_init():
                pygame.mixer.stop()
                pygame.mixer.music.stop()
        except Exception:
            pass

    def _bucle_audio(self) -> None:
        import time

        while True:
            item = self._cola_audio.get()
            try:
                if item is None or self._detener_audio_evento.is_set():
                    self._cola_audio.task_done()
                    continue
                try:
                    import soundfile as sf
                    from app.voz import tts_local

                    wav_bytes = base64.b64decode(item)
                    data, sr = sf.read(io.BytesIO(wav_bytes))
                    factor_pre = max(0.05, tts_local.obtener_factor_volumen_vivo())
                    ok = tts_local.reproducir_pcm_en_vivo(
                        data,
                        sr,
                        evento_detener=self._detener_audio_evento,
                        factor_preaplicado=factor_pre,
                        bloqueante=True,
                    )
                    if ok:
                        continue
                except Exception:
                    pass
                finally:
                    self._cola_audio.task_done()
                try:
                    import pygame
                    from app.voz import tts_local

                    if not pygame.mixer.get_init():
                        pygame.mixer.init()
                    pygame.mixer.music.load(io.BytesIO(base64.b64decode(item)))
                    pygame.mixer.music.play()
                    factor_pre = max(0.05, tts_local.obtener_factor_volumen_vivo())
                    while pygame.mixer.music.get_busy():
                        if self._detener_audio_evento.is_set():
                            pygame.mixer.music.stop()
                            break
                        vol_rel = min(1.0, tts_local.obtener_factor_volumen_vivo() / factor_pre)
                        pygame.mixer.music.set_volume(vol_rel)
                        time.sleep(0.05)
                except Exception:
                    pass
                finally:
                    self._cola_audio.task_done()
            except Exception:
                # Safety net: ensure task_done is called even on unexpected errors
                try:
                    self._cola_audio.task_done()
                except Exception:
                    pass

    # --- Editar / Borrar mensajes ----------------------------------------------
    def _editar_mensaje(self, mensaje: dict[str, Any]) -> None:
        mid = str(mensaje.get("id") or "")
        chat_id = self._chat_actual or ""
        if not mid or not chat_id:
            return
        # Detener inmediatamente cualquier respuesta en curso o audio que siga sonando
        self.detener()
        self._mensaje_en_edicion_id = mid
        self._mensaje_en_edicion_chat_id = chat_id
        self.entrada.setPlainText(_texto_visible_usuario(mensaje))
        # Conservar imágenes adjuntas del mensaje original al editar y reenviar
        self._limpiar_adjuntos()
        meta_m = mensaje.get("meta") if isinstance(mensaje.get("meta"), dict) else {}
        imgs_prev = meta_m.get("imagenes")
        if isinstance(imgs_prev, list):
            for idx, img_url in enumerate(imgs_prev):
                if isinstance(img_url, str) and img_url.startswith("data:image/"):
                    self._anadir_adjunto({
                        "tipo": "imagen",
                        "nombre": f"Imagen {idx + 1}",
                        "data_url": img_url,
                    })
        self.entrada.setFocus()

    def _borrar_mensaje(self, mensaje: dict[str, Any]) -> None:
        mid = str(mensaje.get("id") or "")
        chat_id = self._chat_actual or ""
        if not mid or not chat_id:
            return
        self.detener()

        def tarea() -> None:
            try:
                self.api.borrar_mensaje(chat_id, mid)
            except Exception as exc:
                self._puente.publicar(self._mensaje_aviso, f"No pude borrar el mensaje: {exc}")
            self._puente.publicar(self.abrir_chat, chat_id)

        self._en_hilo(tarea, "atenea-borrar-mensaje")

    # --- Adjuntos, Ctrl+V y Drag & Drop nativo ---------------------------------
    def _limpiar_adjuntos(self) -> None:
        self._adjuntos.clear()
        while self._lay_adjuntos.count() > 1:
            item = self._lay_adjuntos.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()
        self.visor_adjuntos.setVisible(False)

    def _anadir_adjunto(self, adjunto: dict[str, Any]) -> None:
        self._adjuntos.append(adjunto)
        self.visor_adjuntos.setVisible(True)
        chip = QFrame()
        chip.setStyleSheet(
            f"QFrame {{ background-color: {BG_ELEVATED}; border: 1px solid {BORDER_HOVER}; border-radius: 10px; }}"
        )
        lay = QHBoxLayout(chip)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.setSpacing(8)

        dato_img = str(adjunto.get("dato") or "")
        nombre_adj = str(adjunto.get("nombre") or "adjunto")
        es_img = adjunto.get("tipo") == "imagen" and dato_img.startswith("data:image/")

        if es_img:
            thumb = QLabel()
            thumb.setCursor(Qt.PointingHandCursor)
            thumb.setToolTip("Clic para ver imagen en tamaño completo antes de enviar")
            try:
                pix_th = QPixmap()
                pix_th.loadFromData(base64.b64decode(dato_img.split(",", 1)[1]))
                thumb.setPixmap(
                    pix_th.scaled(28, 28, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                )
                thumb.setStyleSheet("background: #080a14; border: 1px solid #00f0ff; border-radius: 6px;")
            except Exception:
                thumb.setPixmap(svg_pixmap("image", CYAN, 14))
            thumb.mousePressEvent = lambda _e, d=dato_img, n=nombre_adj: self._mostrar_visor_imagen(d, n)
            lay.addWidget(thumb)
        else:
            ico = QLabel()
            ico.setPixmap(svg_pixmap("document", CYAN, 14))
            ico.setStyleSheet("background: transparent; border: none;")
            lay.addWidget(ico)

        lbl = QLabel(nombre_adj[:28])
        lbl.setStyleSheet(f"color: {TEXT_PRIMARY}; font-size: 12px; background: transparent; border: none;")
        if es_img:
            lbl.setCursor(Qt.PointingHandCursor)
            lbl.setToolTip("Clic para ver imagen en tamaño completo antes de enviar")
            lbl.mousePressEvent = lambda _e, d=dato_img, n=nombre_adj: self._mostrar_visor_imagen(d, n)
        lay.addWidget(lbl)

        btn_x = QPushButton()
        btn_x.setProperty("variant", "ghost")
        btn_x.setIcon(svg_icon("close", TEXT_SECONDARY, 12))
        btn_x.setFixedSize(20, 20)
        btn_x.clicked.connect(lambda: self._quitar_adjunto(adjunto, chip))
        lay.addWidget(btn_x)
        self._lay_adjuntos.insertWidget(max(0, self._lay_adjuntos.count() - 1), chip)

    def _quitar_adjunto(self, adjunto: dict[str, Any], chip: QFrame) -> None:
        try:
            self._adjuntos.remove(adjunto)
        except ValueError:
            pass
        chip.deleteLater()
        if not self._adjuntos:
            self.visor_adjuntos.setVisible(False)

    def _adjuntar_imagen(self) -> None:
        rutas, _ = QFileDialog.getOpenFileNames(
            self, "Adjuntar imágenes", "", "Imágenes (*.png *.jpg *.jpeg *.gif *.bmp *.webp)"
        )
        for ruta in rutas:
            self._agregar_imagen_archivo(ruta)

    def _agregar_imagen_archivo(self, ruta: str) -> None:
        try:
            imagen = QImage(ruta)
            if imagen.isNull():
                raise ValueError("formato de imagen no soportado")
            dato, nombre = _codificar_imagen(imagen, Path(ruta).name)
        except Exception:
            # Si Qt no puede decodizarlo, se envía tal cual siempre que quepa.
            try:
                datos = Path(ruta).read_bytes()
                tipo = mimetypes.guess_type(ruta)[0] or "image/png"
                dato = f"data:{tipo};base64,{base64.b64encode(datos).decode('ascii')}"
                nombre = Path(ruta).name
                if len(dato) > _MAX_DATA_URL_IMAGEN:
                    raise ValueError("la imagen es demasiado grande")
            except Exception as exc:
                self._avisar(f"No pude adjuntar la imagen: {exc}", "error")
                return
        self._anadir_adjunto({"tipo": "imagen", "nombre": nombre, "dato": dato})

    def _adjuntar_documento(self) -> None:
        rutas, _ = QFileDialog.getOpenFileNames(self, "Adjuntar documento")
        for ruta in rutas:
            self._procesar_documento(ruta)

    def _pegar_imagen_portapapeles(
        self, dato: str | None = None, nombre: str = "imagen_portapapeles.jpg"
    ) -> None:
        if dato is None:
            cb = QGuiApplication.clipboard()
            imagen = _mime_a_imagen(cb.mimeData() if cb else None)
            if not imagen:
                return
            dato, nombre = imagen
        self._anadir_adjunto({
            "tipo": "imagen",
            "nombre": nombre,
            "dato": dato,
        })
        self._avisar("Imagen pegada del portapapeles", "ok")

    def eventFilter(self, obj: Any, event: Any) -> bool:
        """El composer hijo se queda los drops; aquí los rescatamos si son imagen."""
        if (
            obj is getattr(getattr(self, "scroll", None), "viewport", lambda: None)()
            and event.type() == QEvent.Type.Resize
            and hasattr(self, "_cont_msgs")
        ):
            self._ajustar_ancho_burbujas()
        if (
            obj is getattr(self, "scroll", None)
            and event.type() == QEvent.Type.Show
            and self._scroll_final_pendiente
        ):
            self._reprogramar_scroll_al_final()
        if (
            (
                obj is getattr(self, "scroll", None)
                or obj is getattr(
                    getattr(self, "scroll", None), "viewport", lambda: None
                )()
            )
            and event.type() == QEvent.Type.Wheel
        ):
            self._cancelar_scroll_al_final()
        if obj is getattr(self, "entrada", None):
            if event.type() == QEvent.Type.FocusIn and hasattr(self, "_composer"):
                self._composer.set_enfocado(True)
            elif event.type() == QEvent.Type.FocusOut and hasattr(self, "_composer"):
                self._composer.set_enfocado(False)
        if obj is getattr(self, "entrada", None) and isinstance(
            event, (QDragEnterEvent, QDropEvent)
        ):
            imagen = _mime_a_imagen(event.mimeData())
            if imagen:
                event.acceptProposedAction()
                if isinstance(event, QDropEvent):
                    dato, nombre = imagen
                    self._anadir_adjunto({
                        "tipo": "imagen", "nombre": nombre, "dato": dato
                    })
                    self._avisar(f"Imagen adjuntada: {nombre}", "ok")
                return True
        return super().eventFilter(obj, event)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls() or _mime_a_imagen(event.mimeData()):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        imagen = _mime_a_imagen(event.mimeData())
        if imagen:
            dato, nombre = imagen
            self._anadir_adjunto({"tipo": "imagen", "nombre": nombre, "dato": dato})
            self._avisar(f"Imagen adjuntada: {nombre}", "ok")
            event.acceptProposedAction()
            return
        urls = event.mimeData().urls()
        if not urls:
            return
        for u in urls:
            ruta = u.toLocalFile()
            if not ruta:
                continue
            if ruta.lower().endswith(_EXT_IMAGEN):
                self._agregar_imagen_archivo(ruta)
            else:
                self._procesar_documento(ruta)
        event.acceptProposedAction()

    def _procesar_documento(self, ruta: str) -> None:
        def tarea() -> None:
            try:
                p = Path(ruta)
                extension = p.suffix.lower()
                tamano = p.stat().st_size
                if tamano > MAX_ADJUNTO_CHAT_BYTES:
                    limite_mib = MAX_ADJUNTO_CHAT_BYTES // (1024 * 1024)
                    raise ValueError(
                        f"el adjunto supera el límite de {limite_mib} MiB"
                    )
                if extension in _EXT_TEXTO and tamano < 10_000_000:
                    datos = p.read_bytes()
                    adj = {
                        "tipo": "documento",
                        "nombre": p.name,
                        "formato": p.suffix.lstrip("."),
                        "tamano": tamano,
                        "paginas": None,
                        "texto": datos.decode("utf-8", errors="replace"),
                    }
                else:
                    datos = p.read_bytes()
                    extraido = self.api.extraer_archivo(p.name, datos)
                    adj = {
                        "tipo": "documento",
                        "nombre": str(extraido.get("nombre") or p.name),
                        "formato": str(extraido.get("formato") or ""),
                        "tamano": int(extraido.get("tamano") or tamano),
                        "paginas": extraido.get("paginas"),
                        "texto": str(extraido.get("texto") or ""),
                        "analisis_estatico": bool(
                            extraido.get("analisis_estatico")
                        ),
                    }
                self._puente.publicar(self._anadir_adjunto, adj)
            except Exception as exc:
                self._puente.publicar(self._avisar, f"No pude leer el documento: {exc}", "error")

        self._en_hilo(tarea, "atenea-documento")

    # --- Micrófono local (PTT / Toggle + RMS en vivo) --------------------------
    def alternar_microfono(self) -> None:
        if self._grabando:
            self._parar_grabacion()
            return

        def tarea() -> None:
            try:
                self.api.actividad_voz()
            except Exception:
                pass
            self._puente.publicar(self._iniciar_grabacion)

        self._en_hilo(tarea, "atenea-mic-prep")

    def _iniciar_grabacion(self) -> None:
        try:
            import numpy as np
            import sounddevice as sd

            self._grabando = True
            self._audio_bloques = []
            self._rms_actual = 0.0
            self.btn_mic.setIcon(svg_icon("mic_off", DANGER, 18))
            self.banner_mic.setVisible(True)
            self._mic_meter_timer.start()
            self.estado_microfono.emit(True, 0.0)

            def entrada(datos, _frames, _tiempo, _estado) -> None:
                if self._grabando:
                    self._audio_bloques.append(bytes(datos))
                    arr = np.frombuffer(datos, dtype=np.int16).astype(np.float32)
                    if arr.size:
                        rms = float(np.sqrt(np.mean(arr * arr))) / 6500.0
                        self._rms_actual = min(1.0, max(0.0, rms))

            stream = sd.InputStream(samplerate=16000, channels=1, dtype="int16", callback=entrada)
            stream.start()
            self._stream_mic = stream
            self._beep(440, 880)
        except Exception as exc:
            self._grabando = False
            self._mic_meter_timer.stop()
            self.banner_mic.setVisible(False)
            self.estado_microfono.emit(False, 0.0)
            self._avisar(f"Micrófono no disponible: {exc}", "error")

    def _actualizar_medidor_mic(self) -> None:
        if not self._grabando:
            return
        self.barra_rms.setValue(int(self._rms_actual * 100))
        self.estado_microfono.emit(True, self._rms_actual)

    def _parar_grabacion(self) -> None:
        self._grabando = False
        self._mic_meter_timer.stop()
        self.btn_mic.setIcon(svg_icon("mic", TEXT_SECONDARY, 18))
        self.banner_mic.setVisible(False)
        self.barra_rms.setValue(0)
        self.estado_microfono.emit(False, 0.0)
        self._beep(660, 330)
        try:
            if self._stream_mic is not None:
                self._stream_mic.stop()
                self._stream_mic.close()
        except Exception:
            pass
        bloques = list(self._audio_bloques)
        if not bloques:
            return

        def tarea() -> None:
            try:
                buffer = io.BytesIO()
                with wave.open(buffer, "wb") as wav:
                    wav.setnchannels(1)
                    wav.setsampwidth(2)
                    wav.setframerate(16000)
                    wav.writeframes(b"".join(bloques))
                resp = self.api.transcribir(
                    base64.b64encode(buffer.getvalue()).decode("ascii"), "wav", "es"
                )
                texto = str(resp.get("texto") or "").strip()
                if texto:
                    self._puente.publicar(self._transcripcion_lista, texto)
                else:
                    self._puente.publicar(self._avisar, "No se entendió el audio", "warn")
            except Exception as exc:
                self._puente.publicar(self._avisar, f"No pude transcribir: {exc}", "error")

        self._en_hilo(tarea, "atenea-mic-transcribir")

    def _transcripcion_lista(self, texto: str) -> None:
        self.entrada.setPlainText(texto)
        self._avisar(f"Comando recibido: {texto[:55]}", "ok")
        self.enviar(origen_voz=True)

    def _beep(self, desde: int, hasta: int) -> None:
        try:
            from app.ui.widgets import reproducir_tono_suave

            tipo = "hablar_inicio" if hasta > desde else "hablar_fin"
            reproducir_tono_suave(tipo)
        except Exception:
            pass
