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


def test_reglas_y_router_cubren_el_modelado_con_imagen_adjunta():
    """Regresión: frases del test en vivo que antes caían en conversación."""
    from core.skill_router import enrutar_intencion_skill

    cerebro = CerebroReglas()
    frases = (
        "Usando la skill de modelado 3D quiero que transformes la imagen en un modelo",
        "Ahora usa tu skill de modelado para poner esta imagen en un modelado 3D",
        "Ahora pon a prueba esa skill con esta imagen",
    )
    imagen = "data:image/jpeg;base64,abc"
    for frase in frases:
        assert cerebro.interpretar(frase).accion == "generar_modelo_3d", frase
        propuesta = enrutar_intencion_skill(frase, imagenes=[imagen])
        assert propuesta is not None, frase
        assert propuesta.accion == "generar_modelo_3d", frase
        assert propuesta.parametros["imagen"] == imagen, frase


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


def test_mensaje_no_dice_visor_abierto_cuando_falla_el_aviso(tmp_path, monkeypatch):
    import urllib.request

    from PIL import Image as _Image

    from skills import modelo_3d

    monkeypatch.setattr("skills.modelo_3d.RUTA_DESCARGAS_DEFAULT", tmp_path)
    img = _Image.new("RGBA", (8, 8), (0, 0, 0, 0))
    img.putpixel((4, 4), (200, 100, 50, 255))
    ruta_img = tmp_path / "fig.png"
    img.save(ruta_img)

    def falla(*_a, **_kw):
        raise OSError("sin servidor")

    monkeypatch.setattr(urllib.request, "urlopen", falla)

    resultado = modelo_3d.generar_modelo_3d(
        {"imagen": str(ruta_img), "nombre": "sin_visor", "abrir_visor": True}
    )

    assert resultado["status"] == "completado"
    assert resultado["visor_abierto"] is False
    assert "se abrirá" not in resultado["mensaje"]
    assert "Descargas" in resultado["mensaje"]


def test_solicitar_mostrar_modelo_sin_qt_deja_peticion(tmp_path, monkeypatch):
    """Sin QApplication (proceso API) se deja el relevo, no se toca Qt."""
    from app.ui import visor_3d
    from core import visor_solicitud

    destino = tmp_path / "visor_solicitud.json"
    monkeypatch.setenv("ATENEA_VISOR_SOLICITUD", str(destino))
    monkeypatch.setattr("app.ui.visor_3d.QCoreApplication.instance", lambda: None)

    assert visor_3d.solicitar_mostrar_modelo(tmp_path / "modelo.glb") is True
    pendiente = visor_solicitud.leer()
    assert pendiente is not None
    assert pendiente["ruta"].endswith("modelo.glb")


def test_multiturno_y_enrutamiento_triposr():
    """Verifica que 'Ahora pon a prueba esa skill con esta imagen' y flujos multiturno enruten a generar_modelo_3d."""
    from core.skill_router import enrutar_intencion_skill

    # Petición con imagen y orden directa
    p1 = enrutar_intencion_skill(
        "Ahora pon a prueba esa skill con esta imagen",
        imagenes=["data:image/png;base64,abc1234"],
    )
    assert p1 is not None
    assert p1.accion == "generar_modelo_3d"
    assert p1.parametros["imagen"] == "data:image/png;base64,abc1234"

    # Multiturno: turno previo sobre 3D/TripoSR y turno actual entregando material
    historial = [
        {"role": "user", "content": "Atenea, ¿sabes para qué sirve la skill de Tripo SR?"},
        {"role": "assistant", "content": "TripoSR es para reconstrucción 3D rápida."},
    ]
    p2 = enrutar_intencion_skill(
        "Mira esta es la imagen",
        imagenes=["data:image/png;base64,dragon567"],
        historial=historial,
    )
    assert p2 is not None
    assert p2.accion == "generar_modelo_3d"
    assert p2.parametros["imagen"] == "data:image/png;base64,dragon567"


def test_qwen_reconoce_triposr_y_skills_dinamicas():
    """Verifica que el prompt de conversación de Qwen incluya la skill de modelado 3D y repos dinámicos."""
    from brain import qwen

    assert "Modelado 3D y Visor Interactivo" in qwen._SISTEMA_CONVERSA
    assert "Instalación de Repositorios y Skills Dinámicas" in qwen._SISTEMA_CONVERSA
    assert "TripoSR" in qwen._SISTEMA_CONVERSA

