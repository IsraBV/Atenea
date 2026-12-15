"""El perfil elegido en Configuraciones se aplica y se ve en el overlay.

Antes el panel guardaba los números pero nunca cambiaba `perfiles_qwen`, así
que la etiqueta del overlay seguía mostrando el perfil anterior. Además la
etiqueta traía emojis insertados en dos capas distintas.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api.local_server import crear_app
from core import config_panel
from core import perfiles_qwen as pq
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos
from core.schemas import Propuesta

TOKEN = "token-de-prueba"
CABECERA = {"X-Atenea-Token": TOKEN}


class _CerebroFalso:
    def interpretar(self, texto: str) -> Propuesta:
        return Propuesta(accion="conversacion", parametros={"texto": texto})


@pytest.fixture(autouse=True)
def estado_limpio(monkeypatch: pytest.MonkeyPatch):
    pq._reset()
    monkeypatch.setattr(pq, "_auditar", lambda *args, **kwargs: None)
    yield
    pq._reset()


def _cliente(tmp_path):
    # `_actualizar_literal` solo edita un settings.toml existente.
    (tmp_path / "settings.toml").write_text("[llm_local]\n", encoding="utf-8")
    orch = Orquestador(
        permisos=Permisos(Config()),
        auditoria=RegistroAuditoria(tmp_path / "auditoria.jsonl"),
        cerebro=_CerebroFalso(),
        ejecutor=lambda *args, **kwargs: "hecho",
        origen="api",
    )
    return TestClient(crear_app(orquestador=orch, token=TOKEN, dir_config=tmp_path))


def test_post_configuracion_cerebro_actualiza_el_perfil_y_el_overlay(tmp_path):
    cliente = _cliente(tmp_path)
    respuesta = cliente.post(
        "/configuracion/cerebro",
        json={"confirmar": True, "perfil": "Razonamiento Máximo"},
        headers=CABECERA,
    )
    assert respuesta.status_code == 200
    cuerpo = respuesta.json()
    assert cuerpo["perfil"] == "Razonamiento Máximo"
    assert cuerpo["perfil_nombre"] == "Razonamiento Máximo"
    assert config_panel.leer_llm(tmp_path)["perfil"] == "Razonamiento Máximo"

    overlay = cliente.get("/voz/overlay", headers=CABECERA).json()
    assert overlay["perfil_nombre"] == "Razonamiento Máximo"
    assert overlay["perfil"] == pq.TRABAJO
    modelo = cliente.get("/estado/modelo", headers=CABECERA).json()
    assert modelo["perfil_nombre"] == "Razonamiento Máximo"


def test_perfil_invalido_no_se_guarda(tmp_path):
    cliente = _cliente(tmp_path)
    respuesta = cliente.post(
        "/configuracion/cerebro",
        json={"confirmar": True, "perfil": "perfil inventado"},
        headers=CABECERA,
    )
    assert respuesta.status_code == 200
    assert config_panel.leer_llm(tmp_path)["perfil"] == "Normal"


def test_guardar_parametros_qwen_no_modifica_settings_versionado(tmp_path):
    settings = tmp_path / "settings.toml"
    settings.write_text(
        "[llm_local]\nmax_tokens = 3500\nbatch_size = 512\n",
        encoding="utf-8",
    )

    guardado = config_panel.guardar_llm(
        {"perfil": "Razonamiento Máximo", "max_tokens": 6000, "batch_size": 1024},
        tmp_path,
    )

    assert settings.read_text(encoding="utf-8") == (
        "[llm_local]\nmax_tokens = 3500\nbatch_size = 512\n"
    )
    assert guardado["perfil"] == "Razonamiento Máximo"
    assert guardado["max_tokens"] == 6000
    assert guardado["batch_size"] == 1024
    assert (tmp_path / "qwen.local.toml").is_file()


def test_sincronizar_no_reinicia_el_motor(monkeypatch: pytest.MonkeyPatch) -> None:
    llamadas: list[object] = []

    def falso_reinicio(**kwargs):
        llamadas.append(kwargs)
        return True

    monkeypatch.setattr("app.desktop_app.reiniciar_llama_server", falso_reinicio)
    assert pq.sincronizar("Modo Juego", motivo="panel") is True
    assert pq.nombre_visible() == "Modo Juego"
    assert pq.estado()["en_juego"] is True
    assert pq.nombre_activo() == pq.JUEGO
    assert llamadas == []


def test_overlay_muestra_solo_el_nombre_del_perfil() -> None:
    from app.voz import overlay_local

    overlay = overlay_local.OverlayLocal()
    overlay.registrar_perfil("juego", "Modo Juego")
    assert overlay._texto_perfil() == "Modo Juego"
    assert "🎮" not in overlay._texto_perfil()
    overlay.registrar_perfil("trabajo", "Normal")
    assert overlay._texto_perfil() == "Normal"
    assert "⚙️" not in overlay._texto_perfil()
    overlay.registrar_perfil("trabajo", "Razonamiento Máximo")
    assert overlay._texto_perfil() == "Razonamiento Máximo"
    overlay.registrar_perfil("trabajo")
    assert overlay._texto_perfil() == "Normal"


def test_solo_tres_modos_y_modificaciones_persisten(tmp_path) -> None:
    from app.ui.config_panel import PERFILES_CEREBRO

    assert tuple(PERFILES_CEREBRO.keys()) == ("Normal", "Modo Juego", "Razonamiento Máximo")
    cliente = _cliente(tmp_path)

    # 1. Guardar ajuste personalizado dentro de "Normal"
    r1 = cliente.post(
        "/configuracion/cerebro",
        json={"confirmar": True, "perfil": "Normal", "temperatura": 0.42, "max_tokens": 2222},
        headers=CABECERA,
    )
    assert r1.status_code == 200
    assert r1.json()["perfiles_cerebro"]["Normal"]["temperatura"] == 0.42
    assert r1.json()["perfiles_cerebro"]["Normal"]["max_tokens"] == 2222

    # 2. Cambiar a "Modo Juego"
    r2 = cliente.post(
        "/configuracion/cerebro",
        json={"confirmar": True, "perfil": "Modo Juego", "temperatura": 0.88, "max_tokens": 512},
        headers=CABECERA,
    )
    assert r2.status_code == 200

    # 3. Al consultar configuración, los ajustes de AMBOS modos siguen exactamente como se dejaron
    cfg = cliente.get("/configuracion", headers=CABECERA).json()
    assert tuple(cfg["perfiles_cerebro"].keys()) == ("Normal", "Modo Juego", "Razonamiento Máximo")
    assert cfg["perfiles_cerebro"]["Normal"]["temperatura"] == 0.42
    assert cfg["perfiles_cerebro"]["Normal"]["max_tokens"] == 2222
    assert cfg["perfiles_cerebro"]["Modo Juego"]["temperatura"] == 0.88
    assert cfg["perfiles_cerebro"]["Modo Juego"]["max_tokens"] == 512
