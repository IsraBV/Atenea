import pytest

from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos

pytestmark = pytest.mark.at


def test_at_04_desconocido(tmp_path):
    """AT-04 (actualizado): entrada ambigua no ejecuta y pide aclaración conversacional."""
    llamadas = []
    auditoria = RegistroAuditoria(tmp_path / "auditoria.jsonl")
    orquestador = Orquestador(
        permisos=Permisos(Config()),
        auditoria=auditoria,
        ejecutor=lambda accion, parametros, permisos: llamadas.append(accion) or "no",
    )

    resultado = orquestador.procesar_texto("el caballo azul vuela verde")

    assert resultado.ok is True
    assert resultado.decision == "aceptada"
    assert resultado.accion == "conversacion"
    assert isinstance(resultado.mensaje, str) and resultado.mensaje.strip()
    assert llamadas == []

    lineas = auditoria.leer()
    assert len(lineas) == 1
    assert lineas[0]["decision"] == "aceptada"
    assert lineas[0]["accion"] == "conversacion"
