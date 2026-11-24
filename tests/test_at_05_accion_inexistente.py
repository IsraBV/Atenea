import pytest
from fastapi.testclient import TestClient

from api.local_server import crear_app
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos

pytestmark = pytest.mark.at

TOKEN = "token-de-prueba"


def test_at_05_accion_inexistente(tmp_path):
    """AT-05. /ejecutar con accion inexistente: 422 y queda registrado."""
    auditoria = RegistroAuditoria(tmp_path / "auditoria.jsonl")
    orquestador = Orquestador(
        permisos=Permisos(Config()), auditoria=auditoria, origen="api"
    )
    cliente = TestClient(crear_app(orquestador=orquestador, token=TOKEN))

    respuesta = cliente.post(
        "/ejecutar",
        json={"accion": "formatear_disco", "parametros": {}},
        headers={"X-Atenea-Token": TOKEN},
    )

    assert respuesta.status_code == 422

    lineas = auditoria.leer()
    assert len(lineas) == 1
    assert lineas[0]["accion"] == "formatear_disco"
    assert lineas[0]["decision"] == "rechazada"
    assert lineas[0]["nivel"] is None


def test_at_05_exige_token(tmp_path):
    """La API no acepta peticiones sin token."""
    orquestador = Orquestador(
        permisos=Permisos(Config()),
        auditoria=RegistroAuditoria(tmp_path / "auditoria.jsonl"),
        origen="api",
    )
    cliente = TestClient(crear_app(orquestador=orquestador, token=TOKEN))

    respuesta = cliente.post("/ejecutar", json={"accion": "consultar_hora"})

    assert respuesta.status_code == 401
