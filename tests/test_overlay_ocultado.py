"""Regresiones del auto-ocultado del overlay y del modo lectura de pantalla.

Reporte de Israel: al activar la visión el dock se quedaba arriba y, al
ocultarse, dejaba una franja de 6 px (la «barrita»). Debe salir por completo
y volver solo cuando el puntero entra en la zona de activación.
"""
from __future__ import annotations

from typing import Any

from app.voz import overlay_local


class _DockFalso:
    def __init__(self) -> None:
        self.geometria = ""

    def geometry(self, valor: str) -> None:
        self.geometria = valor


def test_y_oculto_esta_fuera_de_pantalla() -> None:
    assert overlay_local._y_oculto("top-center", 54, 1080) == -58
    for pos in ("bottom-right", "bottom-center", "bottom-left"):
        assert overlay_local._y_oculto(pos, 54, 1080) == 1084


def test_posicionar_dock_oculto_no_deja_franja(monkeypatch: Any) -> None:
    monkeypatch.setattr(
        overlay_local, "_obtener_dimensiones_pantalla", lambda root=None: (1920, 1080)
    )
    ov = overlay_local.OverlayLocal({"overlay_posicion": "top-center"})
    ov._root = object()
    dock = _DockFalso()

    _, y_oculto, _, h = ov._posicionar_dock(dock, oculto=True)
    assert y_oculto <= -h  # ni un pixel del dock dentro de la pantalla
    assert "+-58" in dock.geometria

    _, y_visible, _, _ = ov._posicionar_dock(dock, oculto=False)
    assert y_visible == 8


def test_lectura_pantalla_oculta_inmediatamente(monkeypatch: Any) -> None:
    ov = overlay_local.OverlayLocal()
    ov._ultimo_tiempo_dentro = 123.0
    ocultados: list[bool] = []
    monkeypatch.setattr(ov, "_ocultar_dock", lambda: ocultados.append(True))

    ov._activar_lectura_pantalla()

    assert ov._vision_lectura_oculta is True
    assert ov._ultimo_tiempo_dentro == 0.0  # se aparta en el próximo tick
    assert ocultados == [True]


def test_toggle_vision_auto_vs_usuario(monkeypatch: Any) -> None:
    ov = overlay_local.OverlayLocal()
    ocultados: list[bool] = []
    monkeypatch.setattr(ov, "_ocultar_dock", lambda: ocultados.append(True))

    # Atenea activó la visión por voz: se oculta y no espera gracia de 2.5 s.
    ov._toggle_vision(auto=True)
    assert ov._vision_expandido is True
    assert ov._vision_lectura_oculta is True
    assert ocultados == [True]

    # El usuario toca el botón 👁️: recupera el modo normal y ve el panel.
    ov._toggle_vision()
    assert ov._vision_expandido is False
    assert ov._vision_lectura_oculta is False
    assert ocultados == [True]
