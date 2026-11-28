"""Pruebas unitarias para la generación de modelos 3D y el visor interactivo."""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from PIL import Image

from brain.rules import CerebroReglas
from core.schemas import ACCIONES, Nivel, ParamGenerarModelo3D, validar
from skills import REGISTRO
from skills.modelo_3d import generar_modelo_3d
from app.ui.visor_3d import _generar_html_visor


def test_esquema_generar_modelo_3d():
    """Valida el esquema de parámetros de generar_modelo_3d y su nivel N1."""
    assert ACCIONES["generar_modelo_3d"] == Nivel.N1
    param = validar("generar_modelo_3d", {"imagen": "test.png", "nombre": "dino", "formato": "glb"})
    assert isinstance(param, ParamGenerarModelo3D)
    assert param.nombre == "dino"
    assert param.formato == "glb"


def test_registro_skill_3d():
    """Verifica que generar_modelo_3d esté en el registro de skills."""
    assert "generar_modelo_3d" in REGISTRO


def test_generacion_real_glb_en_disco(tmp_path, monkeypatch):
    """Prueba la generación física de un archivo GLB a partir de una imagen."""
    # Redirigir carpeta de Descargas a tmp_path para la prueba
    monkeypatch.setattr("skills.modelo_3d.RUTA_DESCARGAS_DEFAULT", tmp_path)

    # Crear imagen de prueba 16x16
    img = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    for x in range(4, 12):
        for y in range(4, 12):
            img.putpixel((x, y), (34, 197, 94, 255))
    ruta_img = tmp_path / "dino_test.png"
    img.save(ruta_img)

    resultado = generar_modelo_3d({
        "imagen": str(ruta_img),
        "nombre": "test_salida",
        "formato": "glb",
        "abrir_visor": False,
    })

    assert resultado["status"] == "completado"
    assert resultado["nombre_archivo"] == "test_salida.glb"
    assert resultado["vertices"] > 0
    assert resultado["caras"] > 0

    ruta_glb = Path(resultado["ruta_archivo"])
    assert ruta_glb.is_file()
    assert ruta_glb.stat().st_size > 1000


def test_generador_html_visor(tmp_path):
    """Verifica que el visor 3D genere HTML con GLB embebido en base64 y model-viewer."""
    # Crear un dummy GLB
    dummy_glb = tmp_path / "modelo.glb"
    dummy_glb.write_bytes(b"glTF" + b"\x00" * 100)

    html = _generar_html_visor(dummy_glb)
    assert "<model-viewer" in html
    assert "data:model/gltf-binary;base64," in html
    assert "modelo.glb" in html
    assert "Orbit 360" in html or "360°" in html


def test_reglas_cerebro_detectan_prueba_3d():
    """Verifica que el cerebro por reglas reconozca peticiones para probar la skill 3D."""
    cerebro = CerebroReglas()

    # Caso 1: La frase exacta que envió el usuario
    p1 = cerebro.interpretar("Ahora pon a prueba esa skill con esta imagen")
    assert p1.accion == "generar_modelo_3d"

    # Caso 2: Petición directa de modelo 3D
    p2 = cerebro.interpretar("genera el modelo 3D de esta figura")
    assert p2.accion == "generar_modelo_3d"

    # Caso 3: Convertir imagen a 3D
    p3 = cerebro.interpretar("convierte esta imagen a 3D")
    assert p3.accion == "generar_modelo_3d"

    # Caso 4: Ver o abrir el visor 3D
    p4 = cerebro.interpretar("muestra el visor 3D")
    assert p4.accion == "generar_modelo_3d"


def test_abrir_visor_envia_token_y_no_crea_widgets_en_worker(tmp_path, monkeypatch):
    """El aviso al visor debe autenticarse y nunca tocar Qt desde el worker."""
    import urllib.request

    from skills import modelo_3d

    token_file = tmp_path / "token.txt"
    token_file.write_text("token-de-prueba", encoding="utf-8")
    monkeypatch.setenv("ATENEA_TOKEN_PATH", str(token_file))
    monkeypatch.delenv("ATENEA_TOKEN", raising=False)

    vistos: dict[str, object] = {}

    class _Respuesta:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return None

    def urlopen(req, timeout=None):
        vistos["headers"] = dict(req.header_items())
        vistos["timeout"] = timeout
        return _Respuesta()

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)

    def prohibido(*_a, **_kw):
        raise AssertionError("no se puede crear el visor desde el hilo del servidor")

    monkeypatch.setattr("app.ui.visor_3d.mostrar_modelo_en_visor", prohibido, raising=False)

    assert modelo_3d.abrir_visor_3d_local(tmp_path / "modelo.glb") is True
    headers = {k.lower(): v for k, v in dict(vistos["headers"]).items()}
    assert headers.get("x-atenea-token") == "token-de-prueba"


def test_visor_se_programa_en_el_hilo_gui(monkeypatch):
    """solicitar_mostrar_modelo() encola la apertura si no estamos en la GUI."""
    from PySide6.QtCore import QCoreApplication, QThread
    from PySide6.QtWidgets import QApplication

    from app.ui import visor_3d

    app = QApplication.instance() or QApplication([])
    app.thread()
    llamadas: list[str] = []
    monkeypatch.setattr(
        visor_3d, "mostrar_modelo_en_visor", lambda ruta: llamadas.append(ruta) or True
    )
    visor_3d._PUENTE_VISOR = None

    # Desde el hilo GUI se ejecuta directo.
    assert visor_3d.solicitar_mostrar_modelo("modelo.glb") is True
    assert llamadas and llamadas[0].endswith("modelo.glb")

    # Desde otro hilo solo se programa: nunca se crea el widget allí.
    resultado: list[bool] = []

    def worker():
        resultado.append(visor_3d.solicitar_mostrar_modelo("otro.glb"))

    import threading

    hilo = threading.Thread(target=worker)
    hilo.start()
    hilo.join(timeout=5)

    assert resultado == [True]
    assert visor_3d._PUENTE_VISOR.thread() is app.thread()
    assert QThread.currentThread() is app.thread()
    # No dejar un QObject vivo hasta el cierre del interprete: PySide6 puede
    # fallar si se destruye despues del QApplication.
    from PySide6.QtWidgets import QApplication as _QApplication

    _QApplication.processEvents()
    visor_3d._PUENTE_VISOR = None
