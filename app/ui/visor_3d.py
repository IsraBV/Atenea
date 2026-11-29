"""Visor 3D Interactivo de Atenea (Obsidian Cyber-Arcane).

Proporciona un espacio flotante con controles de órbita 360° para inspeccionar,
girar, hacer zoom y revisar modelos 3D (.glb, .gltf, .obj) generados por Atenea.
"""
from __future__ import annotations

import atexit
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import QCoreApplication, QPoint, QThread, Qt, QUrl
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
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


def _generar_html_visor(
    ruta_glb: str | Path,
    auto_rotar: bool = True,
    *,
    url_modelo: str | None = None,
    url_script: str | None = None,
) -> str:
    """Genera el HTML5/WebGL con model-viewer (ES module) para renderizado 3D interactivo."""
    ruta = Path(ruta_glb).resolve()
    if not ruta.is_file():
        return (
            "<html><body style='background:#0c0d14;color:#ff4466;font-family:sans-serif;padding:30px;'>"
            f"<h3>Archivo no encontrado</h3><p>{ruta}</p></body></html>"
        )

    tamano_kb = round(ruta.stat().st_size / 1024, 1)
    nombre_archivo = ruta.name

    # Si se pasa url_modelo (servidor local del visor), evitamos el límite de 2 MB
    # de QWebEngineView.setHtml() y la sobrecarga de base64.
    if url_modelo:
        modelo_src = url_modelo
    else:
        with ruta.open("rb") as f:
            glb_b64 = base64.b64encode(f.read()).decode("ascii")
        modelo_src = f"data:model/gltf-binary;base64,{glb_b64}"

    # model-viewer.min.js es un módulo ES (termina en `export{...}`): SIEMPRE
    # requiere type="module"; sin ello Chromium lanza SyntaxError y queda en blanco.
    script_src = ""
    if url_script:
        script_src = f'<script type="module" src="{url_script}"></script>'
    elif RUTA_MODEL_VIEWER_JS.is_file():
        try:
            contenido_js = RUTA_MODEL_VIEWER_JS.read_text(encoding="utf-8")
            script_src = f'<script type="module">{contenido_js}</script>'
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

    <div id="status-overlay" style="position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);color:#a8b2d1;font-size:13px;background:rgba(12,14,22,0.82);padding:10px 18px;border-radius:10px;border:1px solid rgba(0,240,255,0.25);z-index:12;">
        Cargando modelo 3D…
    </div>

    <model-viewer
        id="mv"
        src="{modelo_src}"
        alt="{nombre_archivo}"
        camera-controls
        {auto_rotate_attr}
        rotation-per-second="25deg"
        shadow-intensity="1.2"
        shadow-softness="0.8"
        exposure="1.15"
        camera-orbit="0deg 75deg 105%"
        field-of-view="30deg"
        interaction-prompt="none">
    </model-viewer>

    <script>
        (function() {{
            const mv = document.getElementById('mv');
            const overlay = document.getElementById('status-overlay');
            if (mv) {{
                mv.addEventListener('load', function() {{
                    if (overlay) overlay.style.display = 'none';
                    console.info('ATENEA_3D_LOADED');
                }});
                mv.addEventListener('error', function(ev) {{
                    const detalle = (ev && ev.detail && ev.detail.type) ? ev.detail.type : 'error_desconocido';
                    if (overlay) {{
                        overlay.style.color = '#ff6b81';
                        overlay.style.borderColor = 'rgba(255,107,129,0.45)';
                        overlay.textContent = 'Error al renderizar modelo 3D: ' + detalle;
                    }}
                    console.error('ATENEA_3D_ERROR:' + detalle);
                }});
            }}
        }})();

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


class _ServidorAssets3D:
    """Servidor HTTP local mínimo (127.0.0.1:0) para servir HTML, JS ES-module y GLB.

    Evita por completo:
    - el límite de 2 MB de `QWebEngineView.setHtml()`
    - los bloqueos CORS de `file://` con `<script type="module">`
    - la sobrecarga de codificar mallas grandes en base64.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._html: bytes = b""
        self._ruta_modelo: Path | None = None
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._puerto: int = 0

    def asegurar_iniciado(self) -> int:
        with self._lock:
            if self._server is not None and self._puerto:
                return self._puerto
            propietario = self

            class _Handler(BaseHTTPRequestHandler):
                def log_message(self, fmt: str, *args: Any) -> None:  # noqa: D401
                    return

                def do_GET(self) -> None:  # noqa: N802
                    path = self.path.split("?", 1)[0]
                    if path in ("/", "/viewer.html"):
                        with propietario._lock:
                            cuerpo = propietario._html
                        self._enviar(200, "text/html; charset=utf-8", cuerpo)
                        return
                    if path == "/assets/model-viewer.min.js" and RUTA_MODEL_VIEWER_JS.is_file():
                        self._enviar(
                            200,
                            "application/javascript; charset=utf-8",
                            RUTA_MODEL_VIEWER_JS.read_bytes(),
                        )
                        return
                    if path.startswith("/model."):
                        with propietario._lock:
                            ruta = propietario._ruta_modelo
                        if ruta is not None and ruta.is_file():
                            ext = ruta.suffix.lower()
                            ctype = (
                                "model/gltf+json"
                                if ext == ".gltf"
                                else "model/gltf-binary"
                            )
                            self._enviar(200, ctype, ruta.read_bytes())
                            return
                    self._enviar(404, "text/plain; charset=utf-8", b"Not Found")

                def _enviar(self, code: int, ctype: str, data: bytes) -> None:
                    self.send_response(code)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(data)

            self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
            self._puerto = int(self._server.server_address[1])
            self._thread = threading.Thread(
                target=self._server.serve_forever,
                name="atenea-visor-3d-http",
                daemon=True,
            )
            self._thread.start()
            atexit.register(self.detener)
            return self._puerto

    def preparar_modelo(self, ruta_glb: Path, auto_rotar: bool = True) -> str:
        puerto = self.asegurar_iniciado()
        token = int(time.time() * 1000)
        ext = ruta_glb.suffix.lower() or ".glb"
        url_modelo = f"/model{ext}?t={token}"
        url_script = "/assets/model-viewer.min.js" if RUTA_MODEL_VIEWER_JS.is_file() else None
        html = _generar_html_visor(
            ruta_glb,
            auto_rotar=auto_rotar,
            url_modelo=url_modelo,
            url_script=url_script,
        )
        with self._lock:
            self._ruta_modelo = ruta_glb
            self._html = html.encode("utf-8")
        return f"http://127.0.0.1:{puerto}/viewer.html?t={token}"

    def detener(self) -> None:
        srv = self._server
        self._server = None
        if srv is not None:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass


_SERVIDOR_ASSETS = _ServidorAssets3D()


class _PaginaVisor3D(QWebEnginePage):
    """Captura eventos de consola JS para verificar renderizado real del modelo 3D."""

    def __init__(self, parent: QWidget | None = None, on_estado: Any = None) -> None:
        super().__init__(parent)
        self._on_estado = on_estado

    def javaScriptConsoleMessage(self, level: Any, message: str, line_number: int, source_id: str) -> None:  # noqa: N802
        if message == "ATENEA_3D_LOADED":
            logger.info("Visor 3D renderizó el modelo correctamente.")
            if callable(self._on_estado):
                self._on_estado(True, "")
        elif message.startswith("ATENEA_3D_ERROR:"):
            detalle = message.split(":", 1)[1]
            logger.error("Error de renderizado en visor 3D: %s", detalle)
            if callable(self._on_estado):
                self._on_estado(False, detalle)
        elif level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
            logger.warning("JS Visor 3D [%s:%s]: %s", source_id, line_number, message)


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
        pagina = _PaginaVisor3D(self._webview, on_estado=self._on_render_estado)
        pagina.setBackgroundColor(QColor("#0b0c14"))
        self._webview.setPage(pagina)
        ajustes = self._webview.settings()
        ajustes.setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, True)
        ajustes.setAttribute(QWebEngineSettings.WebAttribute.Accelerated2dCanvasEnabled, True)
        ajustes.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
        self._webview.setStyleSheet("background: #0b0c14; border: none;")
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
    def _on_render_estado(self, ok: bool, detalle: str) -> None:
        """Registra el resultado real del renderizado WebGL en visor_solicitud."""
        if not self._ruta_actual:
            return
        try:
            from core import visor_solicitud

            visor_solicitud.registrar_apertura(self._ruta_actual, ok)
        except Exception as exc:
            logger.debug("No se pudo actualizar estado de renderizado 3D: %s", exc)
        if not ok and detalle:
            logger.warning("Fallo al renderizar modelo 3D (%s): %s", self._ruta_actual, detalle)

    def cargar_modelo(self, ruta_glb: str | Path) -> bool:
        """Carga e interactúa con un modelo 3D en el viewport vía servidor HTTP local."""
        p = Path(ruta_glb).resolve()
        if not p.is_file():
            logger.warning(f"No existe el archivo 3D: {p}")
            return False

        self._ruta_actual = str(p)
        try:
            url = _SERVIDOR_ASSETS.preparar_modelo(p, auto_rotar=self._auto_girar)
            self._webview.setUrl(QUrl(url))
        except Exception as exc:
            logger.warning("Fallo servidor local del visor 3D, usando respaldo HTML: %s", exc)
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
