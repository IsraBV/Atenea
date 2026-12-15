"""Regresiones de los Ojos de Atenea (cámara trasera del teléfono).

El módulo solo guarda el último fotograma en memoria; estas pruebas cubren que
un fotograma válido llega al chat, que se puede apagar y que un cliente no
puede colar datos que no sean una imagen real.
"""
from __future__ import annotations

import time

import pytest

from core import ojos_telefono

_JPEG = b"\xff\xd8\xff\xe0" + b"0" * 200
_PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 120


@pytest.fixture(autouse=True)
def _limpiar():
    ojos_telefono.desactivar()
    yield
    ojos_telefono.desactivar()


def test_activar_sin_frame_no_se_hace_pasar_por_vivo():
    est = ojos_telefono.activar(dispositivo="Huawei")

    assert est["activo"] is True
    assert est["tiene_frame"] is False
    assert est["fresco"] is False


def test_publicar_frame_data_url_y_recuperarlo():
    import base64

    ok, msg = ojos_telefono.publicar_frame(
        "data:image/jpeg;base64," + base64.b64encode(_JPEG).decode(),
        ancho=640,
        alto=480,
        dispositivo="Huawei",
    )

    assert ok is True, msg
    assert ojos_telefono.ultimo_frame() == _JPEG
    est = ojos_telefono.estado()
    assert est["activo"] is True
    assert est["fresco"] is True
    assert (est["ancho"], est["alto"]) == (640, 480)
    assert est["dispositivo"] == "Huawei"
    url = ojos_telefono.data_url()
    assert url is not None
    assert url.startswith("data:image/jpeg;base64,")


def test_acepta_png_y_solo_imagenes_reales():
    ok, _ = ojos_telefono.publicar_frame(_PNG, ancho=10, alto=10)
    assert ok is True
    assert ojos_telefono.estado()["tiene_frame"] is True

    ok, msg = ojos_telefono.publicar_frame(b"no soy una imagen", ancho=1, alto=1)
    assert ok is False
    assert "no reconocido" in msg


def test_desactivar_borra_el_ultimo_frame():
    ojos_telefono.publicar_frame(_JPEG)
    assert ojos_telefono.estado()["tiene_frame"] is True

    est = ojos_telefono.desactivar(motivo="prueba")

    assert est["activo"] is False
    assert est["tiene_frame"] is False
    assert ojos_telefono.ultimo_frame() is None


def test_frame_viejo_no_cuenta_como_vivo():
    ojos_telefono.publicar_frame(_JPEG)
    with ojos_telefono._lock:
        ojos_telefono._estado["ts"] = time.time() - ojos_telefono.TTL_FRAME_S - 5

    assert ojos_telefono.ultimo_frame() is None
    assert ojos_telefono.estado()["fresco"] is False
