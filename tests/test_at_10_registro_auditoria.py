import pytest

from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos

pytestmark = pytest.mark.at

CLAVES = {
    "fecha",
    "origen",
    "accion",
    "parametros",
    "nivel",
    "decision",
    "resultado",
}


def test_at_10_registro_auditoria(tmp_path):
    """AT-10. Toda accion deja una linea append-only con los campos exigidos."""
    ruta = tmp_path / "auditoria.jsonl"
    auditoria = RegistroAuditoria(ruta)
    orquestador = Orquestador(
        permisos=Permisos(Config()),
        auditoria=auditoria,
        origen="prueba",
    )

    aceptada = orquestador.ejecutar_propuesta({"accion": "consultar_hora"})
    rechazada = orquestador.ejecutar_propuesta(
        {"accion": "abrir_aplicacion", "parametros": {"app": "no_autorizada"}}
    )

    assert aceptada.ok is True
    assert rechazada.decision == "denegada"

    lineas = auditoria.leer()
    assert len(lineas) == 2
    assert set(lineas[0]) == CLAVES
    assert lineas[0]["origen"] == "prueba"
    assert lineas[0]["decision"] == "aceptada"
    assert lineas[1]["decision"] == "denegada"

    # Append-only: una tercera accion no reescribe las dos anteriores.
    contenido_previo = ruta.read_text(encoding="utf-8")
    orquestador.ejecutar_propuesta({"accion": "consultar_hora"})
    contenido_nuevo = ruta.read_text(encoding="utf-8")
    assert contenido_nuevo.startswith(contenido_previo)
    assert len(auditoria.leer()) == 3
