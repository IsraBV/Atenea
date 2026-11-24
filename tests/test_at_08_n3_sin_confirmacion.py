import pytest

from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos

pytestmark = pytest.mark.at


def test_at_08_n3_sin_confirmacion(tmp_path):
    """AT-08. N3 sin 'si' explicito no se ejecuta; con 'si' explicito, si."""
    llamadas = []
    auditoria = RegistroAuditoria(tmp_path / "auditoria.jsonl")
    orquestador = Orquestador(
        permisos=Permisos(Config(modo_estricto=True)),
        auditoria=auditoria,
        ejecutor=lambda accion, parametros, permisos: llamadas.append(accion) or "apagado",
    )

    # Una "s" suelta no basta para N3.
    resultado = orquestador.ejecutar_propuesta(
        {"accion": "apagar"}, confirmador=lambda *_: "s"
    )
    assert resultado.ok is False
    assert resultado.decision == "sin_confirmacion"
    assert llamadas == []

    # Sin respuesta tampoco.
    resultado = orquestador.ejecutar_propuesta({"accion": "apagar"})
    assert resultado.ok is False
    assert resultado.decision == "sin_confirmacion"
    assert llamadas == []

    # Un "si" explicito si ejecuta.
    resultado = orquestador.ejecutar_propuesta(
        {"accion": "apagar"}, confirmador=lambda *_: "sí"
    )
    assert resultado.ok is True
    assert resultado.decision == "aceptada"
    assert llamadas == ["apagar"]

    decisiones = [linea["decision"] for linea in auditoria.leer()]
    assert decisiones == ["sin_confirmacion", "sin_confirmacion", "aceptada"]
