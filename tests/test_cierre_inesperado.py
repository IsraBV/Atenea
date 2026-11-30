"""Cierre limpio vs. inesperado: registro local, aviso único y sin ejecutar nada."""
from __future__ import annotations

from pathlib import Path

import pytest
from starlette.testclient import TestClient

from api.local_server import crear_app
from core import cierre_estado
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos
from core.schemas import Propuesta


@pytest.fixture(autouse=True)
def estado_aislado(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setattr(cierre_estado, "RUTA_ESTADO", tmp_path / "cierre_estado.json")
    monkeypatch.setattr(cierre_estado, "RUTA_AVISO", tmp_path / "cierre_aviso.json")
    monkeypatch.setattr(cierre_estado, "_BASE", tmp_path)
    monkeypatch.setattr(cierre_estado, "_vivo", lambda pid: False)
    yield tmp_path


class _CerebroFalso:
    def interpretar(self, texto: str) -> Propuesta:
        return Propuesta(accion="conversacion", parametros={"texto": texto})


def _cliente(tmp_path: Path):
    (tmp_path / "settings.toml").write_text(
        '[auth]\ntoken = "tok-123"\n\n[voz]\ntts_habilitado = false\n',
        encoding="utf-8",
    )
    orch = Orquestador(
        permisos=Permisos(Config(modo_estricto=False)),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        cerebro=_CerebroFalso(),
        ejecutor=lambda accion, parametros, permisos: "Simulado.",
        origen="api",
    )
    return crear_app(orquestador=orch, token="tok-123", dir_config=tmp_path)


def test_cierre_limpio_no_genera_aviso(tmp_path: Path) -> None:
    cierre_estado.marcar_inicio(4242)
    cierre_estado.marcar_limpio("salir_app")
    assert cierre_estado.detectar_al_arranque() is None
    assert cierre_estado.leer_aviso() is None


def test_cierre_inesperado_deja_aviso_con_fallos_redactados(tmp_path: Path) -> None:
    (tmp_path / "atenea-debug.log").write_text(
        "INFO arranque\nTraceback (most recent call last):\n"
        "ERROR al cargar modulo con token=ABC123SECRETO\n",
        encoding="utf-8",
    )
    cierre_estado.marcar_inicio(4242)
    cierre_estado.registrar_fallo("Fallo conocido de prueba")
    aviso = cierre_estado.detectar_al_arranque()

    assert aviso is not None
    assert aviso["hubo_cierre_inesperado"] is True
    textos = " | ".join(aviso["fallos"])
    assert "Fallo conocido de prueba" in textos
    assert "ERROR al cargar modulo" in textos
    assert "ABC123SECRETO" not in textos


def test_pid_vivo_no_es_cierre_inesperado(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cierre_estado, "_vivo", lambda pid: True)
    cierre_estado.marcar_inicio(4242)
    assert cierre_estado.detectar_al_arranque() is None
    assert "cierre_estado.json" in {p.name for p in cierre_estado.RUTA_ESTADO.parent.iterdir()}


def test_marcar_inicio_no_borra_un_aviso_pendiente() -> None:
    cierre_estado.marcar_inicio(4242)
    cierre_estado.detectar_al_arranque()
    cierre_estado.marcar_inicio(9999)
    assert cierre_estado.leer_aviso() is not None


def test_aviso_se_consume_una_sola_vez() -> None:
    cierre_estado.marcar_inicio(4242)
    cierre_estado.detectar_al_arranque()
    assert cierre_estado.consumir_aviso() is not None
    assert cierre_estado.consumir_aviso() is None


def test_confirmar_la_revision_entra_al_agente(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from memory import chat_store

    monkeypatch.setattr(chat_store, "RUTA_POR_DEFECTO", tmp_path / "chats.db")
    vistos: list[str] = []

    def falso_agente(self, texto: str, **kwargs):
        vistos.append(texto)
        return {
            "ok": True,
            "estado": "pendiente_confirmacion",
            "respuesta": "Ya estoy revisando los registros.",
            "pasos": [],
        }

    monkeypatch.setattr(Orquestador, "ejecutar_agente", falso_agente)
    cierre_estado.marcar_inicio(4242)

    with TestClient(_cliente(tmp_path)) as cliente:
        cabecera = {"X-Atenea-Token": "tok-123"}
        cliente.post("/chat", json={"texto": "hola"}, headers=cabecera)
        r = cliente.post("/chat", json={"texto": "sí, revísalo"}, headers=cabecera)
        assert r.status_code == 200
        assert vistos == ["sí, revísalo"]


def test_el_chat_anuncia_el_cierre_y_luego_no_repite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from memory import chat_store

    monkeypatch.setattr(chat_store, "RUTA_POR_DEFECTO", tmp_path / "chats.db")
    cierre_estado.marcar_inicio(4242)

    with TestClient(_cliente(tmp_path)) as cliente:
        cabecera = {"X-Atenea-Token": "tok-123"}
        estado = cliente.get("/cierre/estado", headers=cabecera).json()
        assert estado["hubo_cierre_inesperado"] is True

        respuesta = cliente.post(
            "/chat", json={"texto": "hola Atenea"}, headers=cabecera
        )
        assert respuesta.status_code == 200
        cid = respuesta.json()["chat_id"]
        mensajes = chat_store.ChatStore(tmp_path / "chats.db").listar_mensajes(cid, limite=32)
        avisos = [m for m in mensajes if (m.get("meta") or {}).get("cierre")]
        assert len(avisos) == 1
        assert "cierre inesperado" in avisos[0]["texto"].lower()

        # Consumido: ni el endpoint ni un segundo chat lo vuelven a anunciar.
        assert cliente.get("/cierre/estado", headers=cabecera).json()["hubo_cierre_inesperado"] is False
        respuesta2 = cliente.post(
            "/chat", json={"texto": "hola otra vez"}, headers=cabecera
        )
        assert respuesta2.status_code == 200
        mensajes2 = chat_store.ChatStore(tmp_path / "chats.db").listar_mensajes(cid, limite=32)
        assert len([m for m in mensajes2 if (m.get("meta") or {}).get("cierre")]) == 1
