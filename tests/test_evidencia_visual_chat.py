"""Regresiones: una imagen pegada se mira; un escritorio sin captura no se inventa."""
from __future__ import annotations

import pytest

from api.local_server import PeticionTexto
from core import evidencia_visual, visual_grounding

_PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUg=="
_JPEG = "data:image/jpeg;base64,/9j/4AAQSkZJRg=="


def test_imagen_pegada_autoriza_describir_la_imagen_pero_no_el_escritorio():
    ev = evidencia_visual.desde_adjuntas([_PNG])

    assert ev.fresca_y_autorizada is True
    assert ev.estado_actual_autorizado is False
    assert "IMAGEN ADJUNTA" in ev.etiqueta()


def test_sin_evidencia_la_respuesta_es_honesta():
    ev = evidencia_visual.sin_evidencia()

    assert ev.fresca_y_autorizada is False
    assert ev.estado_actual_autorizado is False
    respuesta = visual_grounding.respuesta_sin_captura().lower()
    assert "no veo" in respuesta
    assert "captura" in respuesta


def test_solo_texto_no_es_captura_en_vivo():
    """Un bloque '[ESTADO VISUAL...]' sin imagen no crea evidencia."""
    ev = evidencia_visual.desde_adjuntas([], origen="stream")

    assert ev.fresca_y_autorizada is False
    assert ev.estado_actual_autorizado is False


def test_captura_sin_monitor_compartido_no_autoriza_estado_actual(monkeypatch):
    monkeypatch.setattr(
        evidencia_visual, "_monitores_visibles", lambda: ()
    )
    ev = evidencia_visual.desde_captura(_JPEG)

    assert ev.fresca_y_autorizada is False
    assert ev.estado_actual_autorizado is False


def test_captura_reciente_con_monitor_verde_autoriza_estado_actual(monkeypatch):
    monkeypatch.setattr(
        evidencia_visual, "_monitores_visibles", lambda: (0,)
    )
    ev = evidencia_visual.desde_captura(_JPEG)

    assert ev.fresca_y_autorizada is True
    assert ev.estado_actual_autorizado is True
    assert "CAPTURA FRESCA AUTORIZADA" in ev.etiqueta()


def test_camara_del_telefono_autoriza_estado_actual_sin_monitores(monkeypatch):
    """Los ojos son un permiso explícito: no dependen de los monitores de la PC."""
    monkeypatch.setattr(evidencia_visual, "_monitores_visibles", lambda: ())
    ev = evidencia_visual.desde_camara(_JPEG)

    assert ev.fresca_y_autorizada is True
    assert ev.estado_actual_autorizado is True
    assert "CÁMARA DEL TELÉFONO" in ev.etiqueta()


def test_camara_vacia_no_crea_evidencia():
    ev = evidencia_visual.desde_camara("")

    assert ev.fresca_y_autorizada is False
    assert ev.estado_actual_autorizado is False


def test_historial_visual_se_marca_incluso_con_imagen_nueva():
    historial = [
        {"role": "assistant", "content": "Veo que tienes YouTube abierto"},
        {"role": "assistant", "content": "Hola, ¿cómo vas?"},
    ]

    marcado = visual_grounding.marcar_historial_visual_antiguo(historial)

    assert marcado[0]["content"].startswith("[CAPTURA ANTERIOR")
    assert marcado[1]["content"] == "Hola, ¿cómo vas?"
    # Idempotente: no duplica el prefijo si se vuelve a aplicar.
    assert visual_grounding.marcar_historial_visual_antiguo(marcado) == marcado


def test_instruccion_sin_captura_no_prohibe_describir_imagen_pegada():
    texto = visual_grounding.instruccion_sin_captura(con_imagen_adjunta=True)

    assert "SÍ hay una imagen pegada" in texto
    assert "PROHIBIDO afirmar qué hay en la pantalla" in texto


def test_peticion_rechaza_imagen_descartada_en_lugar_de_ignorarla():
    with pytest.raises(Exception):
        PeticionTexto(texto="hola", imagenes=["data:image/png;base64," + "x" * 6_000_001])
    with pytest.raises(Exception):
        PeticionTexto(texto="", imagenes=["https://ejemplo.invalid/imagen.png"])


def test_peticion_acepta_alias_de_imagen_y_data_url_valida():
    p = PeticionTexto(texto="", image=[_PNG])

    assert p.imagenes == [_PNG]
