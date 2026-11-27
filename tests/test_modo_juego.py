"""Pruebas unitarias para Modo Juego, distinción con Modo Stream y catálogo de Rutinas."""
from __future__ import annotations

from unittest.mock import MagicMock
import pytest

from brain.rules import CerebroReglas
from core import perfiles_qwen
from core.ack import acuse_para
from core.schemas import ACCIONES, MODELOS, ParamModoJuego, validar
from skills import REGISTRO
from skills.game_mode import modo_juego
from app.ui.views_panel import RUTINAS


@pytest.fixture(autouse=True)
def motor_sin_procesos_reales(monkeypatch: pytest.MonkeyPatch):
    """Estas pruebas no deben matar ni lanzar el llama-server del usuario."""
    monkeypatch.setattr(
        "app.desktop_app.reiniciar_llama_server", lambda **kwargs: True
    )


def test_reglas_modo_juego_vs_modo_stream():
    cerebro = CerebroReglas()
    # Frases que deben activar modo_juego
    frases_juego = [
        "game mode",
        "modo juego",
        "activa el modo juego",
        "inicia modo juego",
        "pon game mode",
        "activar game mode",
        "modo gamer",
        "perfil juego",
    ]
    for f in frases_juego:
        p = cerebro.interpretar(f)
        assert p is not None, f"Fallo al reconocer: {f}"
        assert p.accion == "modo_juego", f"Esperaba modo_juego para '{f}', obtuvo '{p.accion}'"
        assert p.parametros.get("accion") == "activar"

    # Frases para desactivar modo_juego
    frases_desactivar = [
        "desactiva el modo juego",
        "salir de modo juego",
        "terminar game mode",
        "quitar modo gamer",
    ]
    for f in frases_desactivar:
        p = cerebro.interpretar(f)
        assert p is not None, f"Fallo al reconocer: {f}"
        assert p.accion == "modo_juego", f"Esperaba modo_juego para '{f}', obtuvo '{p.accion}'"
        assert p.parametros.get("accion") == "desactivar"

    # Frases de modo stream deben seguir siendo modo_stream y NO modo_juego
    frases_stream = [
        "modo stream",
        "activa el modo stream",
        "iniciar modo stream",
        "programa el modo stream",
    ]
    for f in frases_stream:
        p = cerebro.interpretar(f)
        assert p is not None, f"Fallo al reconocer stream: {f}"
        assert p.accion == "modo_stream", f"Esperaba modo_stream para '{f}', obtuvo '{p.accion}'"


def test_skill_modo_juego_cambia_perfil():
    permisos = MagicMock()

    # Activar
    res_act = modo_juego(ParamModoJuego(accion="activar"), permisos)
    assert "Modo Juego activado" in res_act
    assert perfiles_qwen.nombre_activo() == perfiles_qwen.JUEGO

    # Consultar
    res_est = modo_juego(ParamModoJuego(accion="estado"), permisos)
    assert "activado" in res_est

    # Desactivar
    res_des = modo_juego(ParamModoJuego(accion="desactivar"), permisos)
    assert "Modo Juego desactivado" in res_des
    assert perfiles_qwen.nombre_activo() == perfiles_qwen.TRABAJO


def test_skill_modo_juego_avisa_si_el_motor_no_arranca(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        "app.desktop_app.reiniciar_llama_server", lambda **kwargs: False
    )
    resultado = modo_juego(ParamModoJuego(accion="activar"), MagicMock())
    assert "Modo Juego activado" in resultado
    assert "reiniciando" in resultado.lower()


def test_schemas_y_registro_modo_juego():
    assert "modo_juego" in ACCIONES
    assert "modo_juego" in MODELOS
    assert "modo_juego" in REGISTRO

    val = validar("modo_juego", {"accion": "activar"})
    assert isinstance(val, ParamModoJuego)
    assert val.accion == "activar"

    ac = acuse_para("modo_juego", {"accion": "activar"})
    assert "modo juego" in ac.lower()


def test_catalogo_rutinas_completo():
    nombres_rutinas = [r[0] for r in RUTINAS]
    assert any("Modo Juego" in n for n in nombres_rutinas), "Debe incluir Modo Juego"
    assert any("Modo Stream" in n for n in nombres_rutinas), "Debe incluir Modo Stream"
    assert any("Modo Trabajo" in n for n in nombres_rutinas), "Debe incluir Modo Trabajo"
    assert any("Descanso" in n for n in nombres_rutinas), "Debe incluir Descanso / Noche"
    assert any("Lectura de Pantalla" in n for n in nombres_rutinas), "Debe incluir Lectura de Pantalla"
    assert any("Recursos" in n for n in nombres_rutinas), "Debe incluir Optimizar Recursos"
    assert len(RUTINAS) >= 8, "Debe tener el inventario amplio de rutinas"


def test_overlay_actualiza_dock_al_registrar_perfil_juego():
    from app.voz.overlay_local import OverlayLocal

    overlay = OverlayLocal()
    mock_dock = MagicMock()
    mock_esfera = MagicMock()
    overlay._qt_dock = mock_dock
    overlay._esfera_flotante = mock_esfera

    overlay.registrar_perfil("juego")
    overlay._aplicar_perfil_ui()

    assert overlay._perfil_solicitado == "juego"
    mock_dock.set_perfil.assert_called_with("🎮 Juego", True)
    mock_esfera.set_modo_juego.assert_called_with(True)

    overlay.registrar_perfil("trabajo")
    overlay._aplicar_perfil_ui()
    assert overlay._perfil_solicitado == "trabajo"
    mock_dock.set_perfil.assert_called_with("⚙️ Trabajo", False)
    mock_esfera.set_modo_juego.assert_called_with(False)

