import pytest

from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos

pytestmark = pytest.mark.at


def test_at_03_app_no_permitida(tmp_path):
    """AT-03. Abrir app fuera de la lista blanca: rechazada y registrada."""
    llamadas = []
    auditoria = RegistroAuditoria(tmp_path / "auditoria.jsonl")
    orquestador = Orquestador(
        permisos=Permisos(Config(apps={"calculadora": "calc.exe"})),
        auditoria=auditoria,
        ejecutor=lambda accion, parametros, permisos: llamadas.append(accion) or "no",
    )

    resultado = orquestador.ejecutar_propuesta(
        {"accion": "abrir_aplicacion", "parametros": {"app": "app_maliciosa"}}
    )

    assert resultado.ok is False
    assert resultado.decision == "denegada"
    assert llamadas == []

    lineas = auditoria.leer()
    assert len(lineas) == 1
    assert lineas[0]["accion"] == "abrir_aplicacion"
    assert lineas[0]["nivel"] == 1
    assert lineas[0]["decision"] == "denegada"


def test_app_en_lista_negra_es_denegada(tmp_path):
    """Aplicación en lista negra (bloqueada): denegada sin tocarla."""
    llamadas = []
    auditoria = RegistroAuditoria(tmp_path / "auditoria.jsonl")
    config = Config(
        apps_bloqueadas={"cmd": "cmd.exe", "powershell": "powershell.exe"},
        lista_negra={"cmd", "cmd.exe", "powershell", "powershell.exe"},
    )
    orquestador = Orquestador(
        permisos=Permisos(config),
        auditoria=auditoria,
        ejecutor=lambda accion, parametros, permisos: llamadas.append(accion) or "no",
    )

    resultado = orquestador.ejecutar_propuesta(
        {"accion": "abrir_aplicacion", "parametros": {"app": "cmd"}}
    )

    assert resultado.ok is False
    assert resultado.decision == "denegada"
    assert "lista negra" in resultado.mensaje
    assert llamadas == []

    lineas = auditoria.leer()
    assert len(lineas) == 1
    assert lineas[0]["decision"] == "denegada"
    assert "lista negra" in lineas[0]["resultado"]
