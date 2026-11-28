"""Visor 3D Interactivo de Atenea (Obsidian Cyber-Arcane).

Proporciona un espacio flotante con controles de órbita 360° para inspeccionar,
girar, hacer zoom y revisar modelos 3D (.glb, .gltf, .obj) generados por Atenea.
"""
from __future__ import annotations

import atexit
import base64
import json
import logging
import os
import subprocess
from pathlib import Path
from typing import Any

from PySide6.QtCore import QCoreApplication, QPoint, QThread, Qt, QUrl
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.ui.theme import (
    ACCENT,
    ACCENT_BRIGHT,
    BG_ELEVATED,
    BG_SURFACE,
    BORDER_SUBTLE,
    CYAN,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
)

logger = logging.getLogger("atenea.ui.visor_3d")

DIR_ACTUAL = Path(__file__).resolve().parent
RUTA_MODEL_VIEWER_JS = DIR_ACTUAL / "assets" / "model-viewer.min.js"


def _generar_html_visor(ruta_glb: str | Path, auto_rotar: bool = True) -> str:
    """Genera el HTML5/WebGL embebido con model-viewer para renderizado 3D interactivo."""
    ruta = Path(ruta_glb).resolve()
    if not ruta.is_file():
        return f"<html><body style='background:#0c0d14;color:#ff4466;font-family:sans-serif;padding:30px;'><h3>Archivo no encontrado</h3><p>{ruta}</p></body></html>"

    tamano_kb = round(ruta.stat().st_size / 1024, 1)
    nombre_archivo = ruta.name

    # Codificar GLB en base64 para evitar bloqueos CORS en esquemas locales
    with ruta.open("rb") as f:
        glb_b64 = base64.b64encode(f.read()).decode("ascii")

    # Cargar script local si existe, o usar CDN como respaldo
    script_src = ""
    if RUTA_MODEL_VIEWER_JS.is_file():
        try:
            contenido_js = RUTA_MODEL_VIEWER_JS.read_text(encoding="utf-8")
            script_src = f"<script>{contenido_js}</script>"
        except Exception as exc:
            logger.warning(f"No se pudo leer model-viewer.min.js local: {exc}")

    if not script_src:
        script_src = '<script type="module" src="https://ajax.googleapis.com/ajax/libs/model-viewer/3.5.0/model-viewer.min.js"></script>'

    auto_rotate_attr = "auto-rotate" if auto_rotar else ""

    return f"""<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Atenea 3D Viewer</title>
    {script_src}
    <style>
        * {{
            box-sizing: border-box;
            user-select: none;
            -webkit-user-select: none;
        }}
        html, body {{
            margin: 0;
            padding: 0;
            width: 100%;
            height: 100%;
            overflow: hidden;
            background: radial-gradient(circle at 50% 40%, #161828 0%, #090a10 100%);
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        }}
        model-viewer {{
            width: 100%;
            height: 100%;
            --poster-color: transparent;
            outline: none;
        }}
        .hud-top {{
            position: absolute;
            top: 14px;
            left: 16px;
            pointer-events: none;
            z-index: 10;
        }}
        .hud-badge {{
            display: inline-block;
            background: rgba(0, 240, 255, 0.12);
            color: #00f0ff;
            border: 1px solid rgba(0, 240, 255, 0.35);
            font-size: 10px;
            font-weight: 700;
            padding: 2px 8px;
            border-radius: 4px;
            letter-spacing: 0.5px;
            text-transform: uppercase;
            margin-bottom: 4px;
            box-shadow: 0 0 10px rgba(0, 240, 255, 0.2);
        }}
        .hud-title {{
            color: #f0f2ff;
            font-size: 14px;
            font-weight: 600;
            text-shadow: 0 2px 8px rgba(0,0,0,0.8);
        }}
        .hud-meta {{
            color: #7a829e;
            font-size: 11px;
            margin-top: 2px;
        }}
        .controls-hint {{
            position: absolute;
            bottom: 12px;
            left: 50%;
            transform: translateX(-50%);
            color: rgba(220, 230, 255, 0.65);
            font-size: 11px;
            background: rgba(12, 14, 22, 0.75);
            padding: 5px 14px;
            border-radius: 20px;
            border: 1px solid rgba(255, 255, 255, 0.08);
            backdrop-filter: blur(8px);
            pointer-events: none;
            white-space: nowrap;
            z-index: 10;
        }}
    </style>
</head>
<body>
    <div class="hud-top">
        <div class="hud-badge">Atenea 3D Engine</div>
        <div class="hud-title">{nombre_archivo}</div>
        <div class="hud-meta">{tamano_kb} KB • GLTF Binario PBR</div>
    </div>
    
    <div class="controls-hint">
        🖱️ Clic y arrastra para girar 360° &nbsp;•&nbsp; 🔍 Rueda para zoom &nbsp;•&nbsp; ↔️ Clic derecho para mover
    </div>

    <model-viewer
        id="mv"
        src="data:model/gltf-binary;base64,{glb_b64}"
        alt="{nombre_archivo}"
        camera-controls
        {auto_rotate_attr}
        rotation-per-second="25deg"
        shadow-intensity="1.4"
        shadow-softness="0.8"
        exposure="1.15"
        camera-orbit="0deg 75deg 105%"
        field-of-view="30deg"
        interaction-prompt="none">
    </model-viewer>

    <script>
        window.toggleAutoGirar = function() {{
            const mv = document.getElementById('mv');
            if (mv.hasAttribute('auto-rotate')) {{
                mv.removeAttribute('auto-rotate');
                return false;
            }} else {{
                mv.setAttribute('auto-rotate', '');
                return true;
            }}
        }};

        window.centrarCamara = function() {{
            const mv = document.getElementById('mv');
            mv.cameraOrbit = '0deg 75deg 105%';
            mv.cameraTarget = 'auto auto auto';
        }};
    </script>
</body>
</html>
"""


class Visor3DFlotante(QWidget):
    """Ventana flotante translúcida de inspección 3D (similar a la esfera flotante)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ruta_actual: str = ""
        self._arrastrando: bool = False
        self._pos_arrastre: QPoint = QPoint()
        self._auto_girar: bool = True

        self.setWindowTitle("Atenea - Visor 3D Interactivo")
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.resize(520, 620)
        self.setMinimumSize(380, 440)

        self._init_ui()

    def _init_ui(self) -> None:
        layout_principal = QVBoxLayout(self)
        layout_principal.setContentsMargins(10, 10, 10, 10)
        layout_principal.setSpacing(0)

        # Marco contenedor con estilo Cyber-Arcane
        self._frame = QFrame(self)
        self._frame.setStyleSheet(
            """
            QFrame {
                background-color: #0b0c14;
                border: 1px solid #1c1e2e;
                border-radius: 16px;
            }
            """
        )
        layout_frame = QVBoxLayout(self._frame)
        layout_frame.setContentsMargins(0, 0, 0, 0)
        layout_frame.setSpacing(0)

        # 1. Barra de Título (Header) Arrastrable
        header = QFrame(self._frame)
        header.setFixedHeight(46)
        header.setStyleSheet(
            """
            QFrame {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #10121d, stop:1 #141726);
                border-top-left-radius: 15px;
                border-top-right-radius: 15px;
                border-bottom: 1px solid #1a1d2c;
            }
            """
        )
        layout_header = QHBoxLayout(header)
        layout_header.setContentsMargins(14, 0, 12, 0)
        layout_header.setSpacing(8)

        # Indicador holográfico
        lbl_icono = QLabel("💠", header)
        lbl_icono.setStyleSheet("font-size: 15px; background: transparent; border: none;")

        lbl_titulo = QLabel("Atenea • Visor 3D Interactivo", header)
        lbl_titulo.setStyleSheet(
            "color: #e0e4f8; font-size: 13px; font-weight: 700; background: transparent; border: none;"
        )

        badge_orbit = QLabel("Orbit 360°", header)
        badge_orbit.setStyleSheet(
            """
            background-color: rgba(0, 240, 255, 0.15);
            color: #00f0ff;
            border: 1px solid rgba(0, 240, 255, 0.4);
            border-radius: 9px;
            padding: 2px 8px;
            font-size: 10px;
            font-weight: 600;
            """
        )

        layout_header.addWidget(lbl_icono)
        layout_header.addWidget(lbl_titulo)
        layout_header.addWidget(badge_orbit)
        layout_header.addStretch(1)

        # Botón minimizar
        btn_min = QPushButton("─", header)
        btn_min.setFixedSize(28, 28)
        btn_min.setCursor(Qt.PointingHandCursor)
        btn_min.setStyleSheet(
            """
            QPushButton {
                background: transparent;
                color: #8b92b0;
                border: none;
                font-size: 13px;
                font-weight: bold;
                border-radius: 6px;
            }
            QPushButton:hover {
                background: rgba(255, 255, 255, 0.08);
                color: #ffffff;
            }
            """
        )
        btn_min.clicked.connect(self.showMinimized)

        # Botón cerrar
        btn_cerrar = QPushButton("✕", header)
        btn_cerrar.setFixedSize(28, 28)
        btn_cerrar.setCursor(Qt.PointingHandCursor)
        btn_cerrar.setStyleSheet(
            """
            QPushButton {
                background: transparent;
                color: #8b92b0;
                border: none;
                font-size: 12px;
                font-weight: bold;
                border-radius: 6px;
            }
            QPushButton:hover {
                background: #e63946;
                color: #ffffff;
            }
            """
        )
        btn_cerrar.clicked.connect(self.hide)

        layout_header.addWidget(btn_min)
        layout_header.addWidget(btn_cerrar)

        layout_frame.addWidget(header)

        # 2. Viewport 3D WebGL (QWebEngineView)
        self._webview = QWebEngineView(self._frame)
        self._webview.setStyleSheet("background: transparent; border: none;")
        layout_frame.addWidget(self._webview, 1)

        # 3. Barra de Controles Inferior (Footer)
        footer = QFrame(self._frame)
        footer.setFixedHeight(50)
        footer.setStyleSheet(
            """
            QFrame {
                background: #090a10;
                border-bottom-left-radius: 15px;
                border-bottom-right-radius: 15px;
                border-top: 1px solid #1a1d2c;
            }
            """
        )
        layout_footer = QHBoxLayout(footer)
        layout_footer.setContentsMargins(14, 0, 14, 0)
        layout_footer.setSpacing(10)

        # Botón auto-girar
        self._btn_girar = QPushButton("🔄 Auto-Girar", footer)
        self._btn_girar.setCursor(Qt.PointingHandCursor)
        self._btn_girar.setStyleSheet(
            """
            QPushButton {
                background: #141724;
                color: #00f0ff;
                border: 1px solid rgba(0, 240, 255, 0.3);
                border-radius: 7px;
                padding: 6px 14px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton:hover {
                background: rgba(0, 240, 255, 0.15);
                border-color: #00f0ff;
            }
            """
        )
        self._btn_girar.clicked.connect(self._toggle_auto_girar)

        # Botón centrar
        btn_centrar = QPushButton("🎯 Centrar", footer)
        btn_centrar.setCursor(Qt.PointingHandCursor)
        btn_centrar.setStyleSheet(
            """
            QPushButton {
                background: #141724;
                color: #c0c6e0;
                border: 1px solid #23273c;
                border-radius: 7px;
                padding: 6px 12px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton:hover {
                background: #1f2337;
                color: #ffffff;
            }
            """
        )
        btn_centrar.clicked.connect(self._centrar_camara)

        # Botón abrir en descargas
        btn_descargas = QPushButton("📂 Abrir en Descargas", footer)
        btn_descargas.setCursor(Qt.PointingHandCursor)
        btn_descargas.setStyleSheet(
            """
            QPushButton {
                background: #1a1e30;
                color: #a78bfa;
                border: 1px solid rgba(167, 139, 250, 0.35);
                border-radius: 7px;
                padding: 6px 14px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton:hover {
                background: rgba(167, 139, 250, 0.2);
                border-color: #a78bfa;
            }
            """
        )
        btn_descargas.clicked.connect(self._abrir_en_descargas)

        layout_footer.addWidget(self._btn_girar)
        layout_footer.addWidget(btn_centrar)
        layout_footer.addStretch(1)
        layout_footer.addWidget(btn_descargas)

        layout_frame.addWidget(footer)
        layout_principal.addWidget(self._frame)

    # ------------------ Drag / Mover Ventana ------------------
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and event.pos().y() < 46:
            self._arrastrando = True
            self._pos_arrastre = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._arrastrando and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._pos_arrastre)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._arrastrando = False
        super().mouseReleaseEvent(event)

    # ------------------ Acciones 3D ------------------
    def cargar_modelo(self, ruta_glb: str | Path) -> bool:
        """Carga e interactúa con un modelo 3D en el viewport."""
        p = Path(ruta_glb).resolve()
        if not p.is_file():
            logger.warning(f"No existe el archivo 3D: {p}")
            return False

        self._ruta_actual = str(p)
        html = _generar_html_visor(p, auto_rotar=self._auto_girar)
        self._webview.setHtml(html)
        return True

    def _toggle_auto_girar(self) -> None:
        self._webview.page().runJavaScript(
            "window.toggleAutoGirar ? window.toggleAutoGirar() : false;",
            self._on_auto_girar_resultado,
        )

    def _on_auto_girar_resultado(self, resultado: Any) -> None:
        if isinstance(resultado, bool):
            self._auto_girar = resultado
            texto = "🔄 Auto-Girar: ON" if self._auto_girar else "⏸️ Auto-Girar: OFF"
            self._btn_girar.setText(texto)

    def _centrar_camara(self) -> None:
        self._webview.page().runJavaScript("window.centrarCamara ? window.centrarCamara() : null;")

    def _abrir_en_descargas(self) -> None:
        ruta = self._ruta_actual or os.path.expanduser("~/Downloads/output.glb")
        if os.path.exists(ruta):
            subprocess.Popen(f'explorer.exe /select,"{ruta}"')
        else:
            descargas = os.path.expanduser("~/Downloads")
            subprocess.Popen(f'explorer.exe "{descargas}"')

    def mostrar_flotante(self, ruta_glb: str | Path | None = None) -> None:
        """Muestra la ventana flotante en el escritorio, centrada o cerca de la esfera."""
        if ruta_glb:
            self.cargar_modelo(ruta_glb)
        self.show()
        self.raise_()
        self.activateWindow()


# Instancia única reutilizable
_INSTANCIA_VISOR: Visor3DFlotante | None = None


def obtener_visor_3d() -> Visor3DFlotante:
    """Devuelve la instancia activa del visor 3D flotante."""
    global _INSTANCIA_VISOR
    if _INSTANCIA_VISOR is None:
        _INSTANCIA_VISOR = Visor3DFlotante()
    return _INSTANCIA_VISOR


def mostrar_modelo_en_visor(ruta_glb: str | Path) -> bool:
    """Abre el visor 3D flotante mostrando el modelo especificado."""
    visor = obtener_visor_3d()
    ok = visor.cargar_modelo(ruta_glb)
    visor.mostrar_flotante()
    # Constancia para la autoverificacion: la API esta en otro proceso y no
    # puede preguntar por la ventana, asi que dejamos el resultado en disco.
    try:
        from core import visor_solicitud

        visor_solicitud.registrar_apertura(ruta_glb, ok)
    except Exception as exc:
        logger.warning("No se pudo registrar la apertura del visor: %s", exc)
    return ok


_PUENTE_VISOR: Any = None


def solicitar_mostrar_modelo(ruta_glb: str | Path) -> bool:
    """Programa el visor en el hilo GUI, aunque se llame desde un worker.

    Crear widgets/WebEngine desde el hilo del servidor congelaba la app. Este
    helper usa el mismo patron de conexion encolada que el resto de la UI.
    """
    global _PUENTE_VISOR
    app = QCoreApplication.instance()
    ruta = str(Path(ruta_glb).resolve())
    if app is None:
        # Proceso API: no hay Qt, se deja la peticion para la ventana nativa.
        from core import visor_solicitud

        visor_solicitud.solicitar(ruta)
        return True
    if QThread.currentThread() is app.thread():
        return mostrar_modelo_en_visor(ruta)
    try:
        from app.ui.widgets import PuenteHilos

        if _PUENTE_VISOR is None:
            _PUENTE_VISOR = PuenteHilos()
            _PUENTE_VISOR.moveToThread(app.thread())
        _PUENTE_VISOR.publicar(mostrar_modelo_en_visor, ruta)
        return True
    except Exception as exc:
        logger.warning("No se pudo programar el visor 3D en el hilo GUI: %s", exc)
        return False


_SONDEO_VISOR: Any = None
_ULTIMO_ID_VISOR = ""


def _detener_sondeo_al_salir() -> None:
    """Evita que un QTimer activo sobreviva al QApplication al cerrar Python."""
    global _SONDEO_VISOR, _PUENTE_VISOR
    temporizador = _SONDEO_VISOR
    _SONDEO_VISOR = None
    _PUENTE_VISOR = None
    if temporizador is not None:
        try:
            temporizador.stop()
        except Exception:
            pass


atexit.register(_detener_sondeo_al_salir)


def iniciar_sondeo_solicitudes(intervalo_ms: int = 700) -> bool:
    """Arranca en el hilo GUI un sondeo de las peticiones que deja la API."""
    global _SONDEO_VISOR, _ULTIMO_ID_VISOR
    from PySide6.QtCore import QTimer

    app = QCoreApplication.instance()
    if app is None or QThread.currentThread() is not app.thread():
        return False
    if _SONDEO_VISOR is not None and _SONDEO_VISOR.isActive():
        return True

    def revisar() -> None:
        global _ULTIMO_ID_VISOR
        from core import visor_solicitud

        dato = visor_solicitud.leer()
        if not dato or str(dato.get("id")) == _ULTIMO_ID_VISOR:
            return
        _ULTIMO_ID_VISOR = str(dato["id"])
        visor_solicitud.consumir(_ULTIMO_ID_VISOR)
        try:
            mostrar_modelo_en_visor(str(dato["ruta"]))
        except Exception as exc:
            logger.warning("No se pudo mostrar el modelo 3D solicitado: %s", exc)

    temporizador = QTimer(app)
    temporizador.setInterval(intervalo_ms)
    temporizador.timeout.connect(revisar)
    temporizador.start()
    _SONDEO_VISOR = temporizador
    return True
