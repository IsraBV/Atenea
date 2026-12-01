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
    assert config_panel.leer_llm(tmp_path)["perfil"] == "Trabajo"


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
    assert pq.sincronizar("RAM 64GB + Juegos", motivo="panel") is True
    assert pq.nombre_visible() == "RAM 64GB + Juegos"
    assert pq.estado()["en_juego"] is True
    assert pq.nombre_activo() == pq.JUEGO
    assert llamadas == []


def test_overlay_muestra_solo_el_nombre_del_perfil() -> None:
    from app.voz import overlay_local

    overlay = overlay_local.OverlayLocal()
    overlay.registrar_perfil("juego", "RAM 64GB + Juegos")
    assert overlay._texto_perfil() == "RAM 64GB + Juegos"
    assert "🎮" not in overlay._texto_perfil()
    assert "⚙️" not in overlay._texto_perfil()

    overlay.registrar_perfil("trabajo")
    assert overlay._texto_perfil() == "Trabajo"
