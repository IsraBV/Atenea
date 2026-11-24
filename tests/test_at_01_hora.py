import re

import pytest

from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos

pytestmark = pytest.mark.at


def test_at_01_hora(tmp_path):
    """AT-01. Preguntar la hora: responde sin confirmacion y queda registrado."""
    auditoria = RegistroAuditoria(tmp_path / "auditoria.jsonl")
    orquestador = Orquestador(
        permisos=Permisos(Config(modo_estricto=True)),
        auditoria=auditoria,
        origen="terminal",
    )
    confirmaciones = []

    def confirmar(*args):
        confirmaciones.append(args)
        return "s"

    resultado = orquestador.procesar_texto("¿Que hora es?", confirmador=confirmar)

    assert resultado.ok is True
    assert resultado.decision == "aceptada"
    assert resultado.accion == "consultar_hora"
    assert resultado.nivel == 0
    assert re.fullmatch(r"\d{2}:\d{2}:\d{2}", resultado.mensaje)
    assert confirmaciones == []

    lineas = auditoria.leer()
    assert len(lineas) == 1
    assert lineas[0]["accion"] == "consultar_hora"
    assert lineas[0]["nivel"] == 0
    assert lineas[0]["decision"] == "aceptada"
