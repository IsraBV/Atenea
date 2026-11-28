"""Regresiones del relevo de visor 3D entre la API y la ventana nativa."""
from __future__ import annotations

from core import visor_solicitud


def test_solicitar_guardar_y_consumir(tmp_path, monkeypatch) -> None:
    destino = tmp_path / "visor_solicitud.json"
    monkeypatch.setenv("ATENEA_VISOR_SOLICITUD", str(destino))
    modelo = tmp_path / "modelo.glb"
    modelo.write_bytes(b"glTF")

    identificador = visor_solicitud.solicitar(modelo)

    pendiente = visor_solicitud.leer()
    assert pendiente is not None
    assert pendiente["id"] == identificador
    assert pendiente["ruta"] == str(modelo.resolve())

    visor_solicitud.consumir("otro-id")
    assert visor_solicitud.leer() is not None

    visor_solicitud.consumir(identificador)
    assert visor_solicitud.leer() is None


def test_leer_sin_archivo_devuelve_none(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("ATENEA_VISOR_SOLICITUD", str(tmp_path / "no-existe.json"))

    assert visor_solicitud.leer() is None
