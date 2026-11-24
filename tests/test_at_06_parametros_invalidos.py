import pytest

from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador, ParametrosInvalidos
from core.permissions import Config, Permisos

pytestmark = pytest.mark.at


@pytest.mark.parametrize(
    "propuesta",
    [
        # Campo extra: Pydantic lo prohíbe (extra="forbid").
        {"accion": "consultar_hora", "parametros": {"extra": 1}},
        # Tipo incorrecto para un Literal.
        {"accion": "consultar_recursos", "parametros": {"recurso": 123}},
        # Falta un parametro obligatorio.
        {"accion": "abrir_aplicacion", "parametros": {}},
        # Propuesta con campo desconocido.
        {"accion": "consultar_hora", "parametros": {}, "confianza": 0.9, "otro": True},
    ],
)
def test_at_06_parametros_invalidos(propuesta, tmp_path):
    """AT-06. Parametro extra o de tipo incorrecto: rechazado por Pydantic."""
    llamadas = []
    auditoria = RegistroAuditoria(tmp_path / "auditoria.jsonl")
    orquestador = Orquestador(
        permisos=Permisos(Config()),
        auditoria=auditoria,
        ejecutor=lambda accion, parametros, permisos: llamadas.append(accion) or "no",
    )

    with pytest.raises(ParametrosInvalidos):
        orquestador.ejecutar_propuesta(propuesta)

    assert llamadas == []
    lineas = auditoria.leer()
    assert len(lineas) == 1
    assert lineas[0]["decision"] == "rechazada"
