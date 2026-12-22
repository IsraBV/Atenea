import pytest
from fastapi.testclient import TestClient

from api.local_server import crear_app
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos

pytestmark = pytest.mark.at

TOKEN = "token-de-prueba"


def _orquestador(tmp_path, llamadas):
    return Orquestador(
        permisos=Permisos(
            Config(modo_estricto=True, apps={"calculadora": "calc.exe"})
        ),
        auditoria=RegistroAuditoria(tmp_path / "auditoria.jsonl"),
        origen="api",
        ejecutor=lambda accion, parametros, permisos: llamadas.append(accion)
        or "Abriendo calc.exe",
    )


def test_at_13_alto_detiene_skill(tmp_path):
    """AT-13. Con la parada activa, ni una accion N0 se ejecuta."""
    llamadas = []
    orquestador = _orquestador(tmp_path, llamadas)

    orquestador.alto()
    resultado = orquestador.ejecutar_propuesta({"accion": "consultar_hora"})

    assert resultado.ok is False
    assert resultado.decision == "detenida"
    assert llamadas == []

    orquestador.reanudar()
    resultado = orquestador.ejecutar_propuesta({"accion": "consultar_hora"})
    assert resultado.ok is True
    assert llamadas == ["consultar_hora"]


def test_at_13_alto_detiene_grabacion_activa(tmp_path, monkeypatch):
    from skills import screen_capture

    llamadas = []
    monkeypatch.setattr(
        screen_capture,
        "detener_grabacion_activa",
        lambda: llamadas.append("detener") or "Grabación detenida",
    )
    orquestador = _orquestador(tmp_path, [])

    resultado = orquestador.alto()

    assert resultado == "Grabación detenida"
    assert llamadas == ["detener"]


def test_at_13_alto_cancela_confirmaciones_pendientes(tmp_path):
    """AT-13. /alto cancela pendientes y evita ejecutar hasta /reanudar."""
    llamadas = []
    orquestador = _orquestador(tmp_path, llamadas)
    cliente = TestClient(crear_app(orquestador=orquestador, token=TOKEN))
    cabeceras = {"X-Atenea-Token": TOKEN}
    # N2 exige 1 confirmacion (politica 2026-12-18: N0/N1=0, N2/N3=1).
    # grabar_pantalla: N2, sin rama especial del orquestador, pasa permisos.
    peticion = {
        "accion": "grabar_pantalla",
        "parametros": {"accion": "iniciar", "motor": "ffmpeg"},
    }

    pendiente = cliente.post("/ejecutar", json=peticion, headers=cabeceras)
    assert pendiente.status_code == 200
    datos = pendiente.json()
    assert datos["decision"] == "pendiente_confirmacion"
    assert datos["confirmaciones_requeridas"] == 1
    pendiente_id = datos["id"]

    alto = cliente.post("/alto", headers=cabeceras)
    assert alto.status_code == 200
    assert alto.json() == {"estado": "detenido", "confirmaciones_canceladas": 1}
    assert cliente.get("/estado", headers=cabeceras).json()["parada_activa"] is True

    # La confirmacion pendiente ya no existe.
    confirmacion = cliente.post(
        "/confirmar",
        json={"id": pendiente_id, "respuesta": "s"},
        headers=cabeceras,
    )
    assert confirmacion.status_code == 404

    # Aunque llegue otra peticion, no se ejecuta.
    detenida = cliente.post("/ejecutar", json=peticion, headers=cabeceras)
    assert detenida.json()["decision"] == "detenida"
    assert llamadas == []

    assert cliente.post("/reanudar", headers=cabeceras).json() == {"estado": "activo"}
    reanudada = cliente.post("/ejecutar", json=peticion, headers=cabeceras)
    assert reanudada.json()["decision"] == "pendiente_confirmacion"
    confirmada = cliente.post(
        "/confirmar",
        json={"id": reanudada.json()["id"], "respuesta": "s"},
        headers=cabeceras,
    )
    assert confirmada.json()["decision"] == "aceptada"
    assert llamadas == ["grabar_pantalla"]


def test_api_alto_informa_detencion_de_grabacion(tmp_path, monkeypatch):
    from skills import screen_capture

    monkeypatch.setattr(
        screen_capture, "detener_grabacion_activa", lambda: "Grabación detenida"
    )
    orquestador = _orquestador(tmp_path, [])
    cliente = TestClient(crear_app(orquestador=orquestador, token=TOKEN))
    cabeceras = {"X-Atenea-Token": TOKEN}

    respuesta = cliente.post("/alto", headers=cabeceras)

    assert respuesta.status_code == 200
    assert respuesta.json() == {
        "estado": "detenido",
        "confirmaciones_canceladas": 0,
        "grabacion": "Grabación detenida",
    }


def test_at_13_alto_durante_confirmacion(tmp_path):
    """AT-13. Si la parada se activa al confirmar, la skill no corre."""
    llamadas = []
    orquestador = _orquestador(tmp_path, llamadas)

    def confirmar_y_detener(*_args):
        orquestador.alto()
        return "si"

    resultado = orquestador.ejecutar_propuesta(
        {"accion": "apagar"}, confirmador=confirmar_y_detener
    )

    assert resultado.decision == "detenida"
    assert llamadas == []
    assert orquestador.parada_activa() is True
