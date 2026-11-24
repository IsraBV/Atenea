import pytest
from fastapi.testclient import TestClient

from api.local_server import crear_app
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos
from memory.sqlite_store import Memoria
from skills import memory as skills_memory

pytestmark = pytest.mark.at

TOKEN = "token-de-prueba"


def test_at_11_memoria_crud(tmp_path):
    """AT-11. Guardar, consultar, editar y borrar un recuerdo por comando."""
    memoria = Memoria(tmp_path / "memoria.db")
    skills_memory.configurar_memoria(memoria)
    try:
        auditoria = RegistroAuditoria(tmp_path / "auditoria.jsonl")
        orquestador = Orquestador(
            permisos=Permisos(Config(modo_estricto=True)),
            auditoria=auditoria,
        )
        def confirmar(*_args):
            return "s"

        guardado = orquestador.ejecutar_propuesta(
            {
                "accion": "recordar",
                "parametros": {"clave": "color_favorito", "valor": "azul"},
            },
            confirmador=confirmar,
        )
        assert guardado.ok is True

        consultado = orquestador.ejecutar_propuesta(
            {"accion": "consultar_memoria_usuario", "parametros": {"clave": "color_favorito"}},
            confirmador=confirmar,
        )
        assert consultado.ok is True
        assert "azul" in consultado.mensaje

        # Editar = volver a recordar la misma clave (upsert explicito).
        editado = orquestador.ejecutar_propuesta(
            {
                "accion": "recordar",
                "parametros": {"clave": "color_favorito", "valor": "rojo"},
            },
            confirmador=confirmar,
        )
        assert editado.ok is True
        assert memoria.consultar("color_favorito") == "rojo"

        listado = orquestador.ejecutar_propuesta(
            {"accion": "consultar_memoria_usuario", "parametros": {}},
            confirmador=confirmar,
        )
        assert "color_favorito" in listado.mensaje
        assert "rojo" in listado.mensaje

        borrado = orquestador.ejecutar_propuesta(
            {"accion": "olvidar", "parametros": {"clave": "color_favorito"}},
            confirmador=confirmar,
        )
        assert borrado.ok is True
        assert memoria.consultar("color_favorito") is None
        assert memoria.listar() == []

        # Edicion interna y borrado efectivo de la fila.
        memoria.recordar("ciudad", "Madrid")
        memoria.editar("ciudad", "Barcelona")
        assert memoria.consultar("ciudad") == "Barcelona"
        assert memoria.olvidar("ciudad") is True

        # Privacidad: nunca se guardan datos sensibles.
        with pytest.raises(ValueError):
            memoria.recordar("password_wifi", "secreto")
    finally:
        skills_memory.configurar_memoria(None)
        memoria.cerrar()


def test_at_11_api_memoria(tmp_path):
    """La API /memoria solo lee, con token y dejando auditoria."""
    memoria = Memoria(tmp_path / "memoria.db")
    memoria.recordar("ciudad", "Madrid")
    skills_memory.configurar_memoria(memoria)
    try:
        auditoria = RegistroAuditoria(tmp_path / "auditoria.jsonl")
        orquestador = Orquestador(
            permisos=Permisos(Config()), auditoria=auditoria, origen="api"
        )
        cliente = TestClient(crear_app(orquestador=orquestador, token=TOKEN))
        cabeceras = {"X-Atenea-Token": TOKEN}

        listado = cliente.get("/memoria", headers=cabeceras)
        assert listado.status_code == 200
        assert listado.json()["recuerdos"][0]["clave"] == "ciudad"

        detalle = cliente.get("/memoria/ciudad", headers=cabeceras)
        assert detalle.status_code == 200
        assert detalle.json() == {"clave": "ciudad", "valor": "Madrid"}

        ausente = cliente.get("/memoria/no_existe", headers=cabeceras)
        assert ausente.status_code == 404

        assert len(auditoria.leer()) == 2
    finally:
        skills_memory.configurar_memoria(None)
        memoria.cerrar()
