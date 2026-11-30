"""Regresiones del desbloqueo agéntico: /chat deja de tragarse el diagnóstico.

Antes Qwen recibía el catalogo dinamico solo en `/agente/ejecutar`, endpoint que
ninguna UI llamaba. Estas pruebas fijan que un pedido de analisis de codigo,
skills o autorreparacion entra al bucle agente y que una respuesta en prosa del
modelo no se convierte en la respuesta final sin antes leer codigo local.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from api.local_server import crear_app
from core import intencion_agente
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos
from core.schemas import Propuesta

TEXTO_DIAGNOSTICO = (
    "Analiza a qwen3.6 si la culpa de que se autolimite este en lo mas interior "
    "de su modelo porque se supone que ya se puede autoreparar y nada mas no lo "
    "hace y luego le pasa asi con unas skills checa super a profundidad"
)


class CerebroSinHerramientas:
    """Imita al fallo real: contesta prosa, nunca emite JSON de accion."""

    nombre = "sin_herramientas"

    def interpretar(self, texto: str) -> Propuesta:
        return Propuesta(
            accion="conversacion", parametros={"texto": texto}, confianza=0.9
        )

    def decidir_paso_agente(self, texto: str, **kwargs: Any) -> dict[str, Any]:
        return {
            "tipo": "respuesta",
            "razonamiento": "Sin herramientas visibles.",
            "respuesta": "Pásame el código y te digo en qué línea está.",
        }


@pytest.fixture
def cliente_agente(tmp_path: Path):
    settings = tmp_path / "settings.toml"
    settings.write_text(
        '[auth]\ntoken = "tok-123"\n\n[voz]\ntts_habilitado = false\ntts_volumen = 100\n',
        encoding="utf-8",
    )
    orch = Orquestador(
        permisos=Permisos(Config(modo_estricto=False, internet_habilitado=True)),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        cerebro=CerebroSinHerramientas(),
        ejecutor=lambda accion, parametros, permisos: "Simulado.",
        origen="api",
    )
    app = crear_app(orquestador=orch, token="tok-123", dir_config=tmp_path)
    return TestClient(app), tmp_path, orch


def test_detector_no_se_secuestra_de_charla_ni_multimedia():
    assert intencion_agente.requiere_agente(TEXTO_DIAGNOSTICO) is True
    assert intencion_agente.requiere_agente("Hola Atenea, ¿cómo estás?") is False
    assert intencion_agente.requiere_agente("Baja el volumen al 20%") is False
    assert intencion_agente.requiere_agente(
        TEXTO_DIAGNOSTICO, es_chat_seguidores=True
    ) is False
    assert intencion_agente.requiere_agente(
        TEXTO_DIAGNOSTICO, es_consulta_pantalla=True
    ) is False
    assert intencion_agente.ruta_sugerida(TEXTO_DIAGNOSTICO) in {
        "brain/qwen.py",
        "core/autoreparacion.py",
        "api/local_server.py",
    }


def test_orquestador_fuerza_lectura_si_modelo_respondio_prosa(tmp_path: Path):
    orch = Orquestador(
        permisos=Permisos(Config(modo_estricto=False, internet_habilitado=True)),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        cerebro=CerebroSinHerramientas(),
        ejecutor=lambda accion, parametros, permisos: "Simulado.",
        origen="api",
    )
    res = orch.ejecutar_agente(TEXTO_DIAGNOSTICO, max_pasos=2)
    assert res["pasos"], "El agente debe registrar al menos un paso."
    assert res["pasos"][0]["accion"] == "leer_codigo_app"
    assert "Pásame el código" not in str(res.get("respuesta") or "")


def test_chat_no_paga_clasificacion_extra_en_diagnostico(cliente_agente, monkeypatch):
    """El agente ya trae el catálogo vivo: no se clasifica dos veces."""
    client, _tmp, orch = cliente_agente
    vistos: dict[str, int] = {"clasificaciones": 0}

    def falsa_clasificacion(texto: str):
        vistos["clasificaciones"] += 1
        return Propuesta(accion="conversacion", parametros={}), None, 0

    monkeypatch.setattr(orch, "preparar_texto", falsa_clasificacion)
    monkeypatch.setattr(
        orch,
        "ejecutar_agente",
        lambda texto, **kw: {
            "ok": True,
            "estado": "completado",
            "respuesta": "Listo, ya leí el código.",
            "pasos": [],
        },
    )
    r = client.post(
        "/chat",
        json={"texto": TEXTO_DIAGNOSTICO},
        headers={"X-Atenea-Token": "tok-123"},
    )
    assert r.status_code == 200
    assert vistos["clasificaciones"] == 0


def test_chat_desvia_diagnostico_al_agente(cliente_agente, monkeypatch):
    client, _tmp, orch = cliente_agente
    vistos: dict[str, Any] = {}

    def falso_agente(texto: str, **kwargs: Any) -> dict[str, Any]:
        vistos["texto"] = texto
        vistos["kwargs"] = kwargs
        return {
            "ok": True,
            "estado": "completado",
            "respuesta": "Ya revisé el código: el fallo está en el enrutamiento de /chat.",
            "razonamiento": "Leí el código relevante.",
            "pasos": [{"accion": "leer_codigo_app", "ok": True}],
        }

    monkeypatch.setattr(orch, "ejecutar_agente", falso_agente)
    r = client.post(
        "/chat",
        json={"texto": TEXTO_DIAGNOSTICO},
        headers={"X-Atenea-Token": "tok-123"},
    )
    assert r.status_code == 200
    cuerpo = r.json()
    assert "Ya revisé el código" in cuerpo["mensaje"]
    assert cuerpo["agente"]["estado"] == "completado"
    assert cuerpo["agente"]["pasos"] == ["leer_codigo_app"]
    assert vistos["texto"] == TEXTO_DIAGNOSTICO
