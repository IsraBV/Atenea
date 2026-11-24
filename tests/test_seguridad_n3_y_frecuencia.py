"""Endurecimiento de seguridad de H1 (secciones 6.2, 7.2 y 7.3).

Cubre lo que el Documento Maestro exige y aun no tenia prueba propia:

- Eliminar y sobrescribir son N3 y exigen **doble confirmacion**.
- Eliminar y sobrescribir estan **deshabilitados por defecto**.
- Existe un **limite de acciones N2/N3 por minuto**; las N0 no lo consumen.
"""
import pytest
from fastapi.testclient import TestClient

from api.local_server import crear_app
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos

pytestmark = pytest.mark.at

TOKEN = "token-de-prueba"


def _orquestador(tmp_path, llamadas, **config):
    base = {"modo_estricto": True, "carpetas": [tmp_path]}
    base.update(config)
    return Orquestador(
        permisos=Permisos(Config(**base)),
        auditoria=RegistroAuditoria(tmp_path / "auditoria.jsonl"),
        ejecutor=lambda accion, parametros, permisos: llamadas.append(accion)
        or f"hecho: {accion}",
    )


def test_n3_destructivo_exige_doble_confirmacion(tmp_path):
    """Eliminar exige dos 'si'; con la segunda negativa no se ejecuta."""
    llamadas = []
    orquestador = _orquestador(tmp_path, llamadas, eliminar_habilitado=True)
    objetivo = tmp_path / "nota.txt"
    objetivo.write_text("contenido", encoding="utf-8")
    propuesta = {"accion": "eliminar_archivo", "parametros": {"ruta": str(objetivo)}}

    respuestas = iter(["si", "n"])
    intentos = []

    def confirmar(*_args):
        intentos.append(1)
        return next(respuestas)

    negada = orquestador.ejecutar_propuesta(propuesta, confirmador=confirmar)

    assert negada.ok is False
    assert negada.decision == "sin_confirmacion"
    assert len(intentos) == 2
    assert llamadas == []

    # Dos "si" seguidos si ejecutan.
    confirmada = orquestador.ejecutar_propuesta(propuesta, confirmador=lambda *_: "si")

    assert confirmada.ok is True
    assert confirmada.decision == "aceptada"
    assert llamadas == ["eliminar_archivo"]


def test_eliminar_y_sobrescribir_deshabilitados_por_defecto(tmp_path):
    """Por defecto N3 destructivo se deniega aunque el usuario confirme."""
    llamadas = []
    orquestador = _orquestador(tmp_path, llamadas)
    objetivo = tmp_path / "nota.txt"
    objetivo.write_text("original", encoding="utf-8")

    eliminar = orquestador.ejecutar_propuesta(
        {"accion": "eliminar_archivo", "parametros": {"ruta": str(objetivo)}},
        confirmador=lambda *_: "si",
    )
    sobrescribir = orquestador.ejecutar_propuesta(
        {
            "accion": "sobrescribir_archivo",
            "parametros": {"ruta": str(objetivo), "cambios": "pisado"},
        },
        confirmador=lambda *_: "si",
    )

    assert eliminar.decision == "denegada"
    assert sobrescribir.decision == "denegada"
    assert "deshabilitado" in eliminar.mensaje
    assert "deshabilitado" in sobrescribir.mensaje
    assert llamadas == []
    assert objetivo.read_text(encoding="utf-8") == "original"

    decisiones = [linea["decision"] for linea in orquestador.auditoria.leer()]
    assert decisiones == ["denegada", "denegada"]


def test_sobrescribir_con_flag_y_doble_confirmacion(tmp_path):
    """Con la capacidad activada, sobrescribir sigue exigiendo dos 'si'."""
    llamadas = []
    orquestador = _orquestador(tmp_path, llamadas, sobrescribir_habilitado=True)
    objetivo = tmp_path / "nota.txt"
    objetivo.write_text("original", encoding="utf-8")
    propuesta = {
        "accion": "sobrescribir_archivo",
        "parametros": {"ruta": str(objetivo), "cambios": "nuevo"},
    }

    una_sola = iter(["si", "no"])
    negada = orquestador.ejecutar_propuesta(
        propuesta, confirmador=lambda *_: next(una_sola)
    )
    assert negada.decision == "sin_confirmacion"
    assert llamadas == []

    aceptada = orquestador.ejecutar_propuesta(propuesta, confirmador=lambda *_: "si")
    assert aceptada.decision == "aceptada"
    assert llamadas == ["sobrescribir_archivo"]


def test_limite_frecuencia_n2_n3(tmp_path):
    """Maximo 2 acciones N2/N3 por minuto; la tercera se deniega y audita."""
    llamadas = []
    orquestador = _orquestador(tmp_path, llamadas, max_acciones_n2_n3_por_minuto=2)
    propuesta = {
        "accion": "editar_archivo",
        "parametros": {"ruta": str(tmp_path / "nota.txt"), "cambios": "x"},
    }

    resultados = [
        orquestador.ejecutar_propuesta(propuesta, confirmador=lambda *_: "s")
        for _ in range(3)
    ]

    assert [r.decision for r in resultados] == ["aceptada", "aceptada", "denegada"]
    assert "Limite de frecuencia" in resultados[2].mensaje
    assert llamadas == ["editar_archivo", "editar_archivo"]

    decisiones = [linea["decision"] for linea in orquestador.auditoria.leer()]
    assert decisiones == ["aceptada", "aceptada", "denegada"]


def test_limite_frecuencia_no_afecta_n0(tmp_path):
    """Las consultas informativas (N0) no consumen la cuota N2/N3."""
    llamadas = []
    orquestador = _orquestador(tmp_path, llamadas, max_acciones_n2_n3_por_minuto=1)

    for _ in range(5):
        resultado = orquestador.ejecutar_propuesta({"accion": "consultar_hora"})
        assert resultado.ok is True

    assert llamadas == ["consultar_hora"] * 5


def test_api_doble_confirmacion_destructiva(tmp_path):
    """La API informa de 2 confirmaciones y solo ejecuta tras la segunda."""
    llamadas = []
    orquestador = _orquestador(tmp_path, llamadas, eliminar_habilitado=True)
    objetivo = tmp_path / "nota.txt"
    objetivo.write_text("contenido", encoding="utf-8")
    cliente = TestClient(crear_app(orquestador=orquestador, token=TOKEN))
    cabeceras = {"X-Atenea-Token": TOKEN}

    pendiente = cliente.post(
        "/ejecutar",
        json={
            "accion": "eliminar_archivo",
            "parametros": {"ruta": str(objetivo)},
        },
        headers=cabeceras,
    ).json()

    assert pendiente["decision"] == "pendiente_confirmacion"
    assert pendiente["confirmaciones_requeridas"] == 2

    primera = cliente.post(
        "/confirmar",
        json={"id": pendiente["id"], "respuesta": "si"},
        headers=cabeceras,
    ).json()
    assert primera["decision"] == "pendiente_confirmacion"
    assert primera["confirmaciones_recibidas"] == 1
    assert llamadas == []

    segunda = cliente.post(
        "/confirmar",
        json={"id": pendiente["id"], "respuesta": "si"},
        headers=cabeceras,
    ).json()
    assert segunda["decision"] == "aceptada"
    assert llamadas == ["eliminar_archivo"]
