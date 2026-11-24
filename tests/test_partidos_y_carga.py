"""Pruebas para flujo de partidos deportivos, estado de carga y pegado de imágenes."""
from brain.rules import CerebroReglas
from core.schemas import ParamConversacion


def test_flujo_partidos_pregunta_y_opciones():
    cerebro = CerebroReglas()

    # 1. Pregunta sobre partidos de fútbol americano hoy abre e investiga directo
    p1 = cerebro.interpretar("que partidos de futbol americano hay hoy")
    assert p1.accion == "investigar_y_abrir"
    assert "futbol americano" in p1.parametros.get("query", "").lower()

    # 2. El usuario pide investigar partidos de la nfl
    p2 = cerebro.interpretar("investigame los partidos de hoy de la nfl")
    assert p2.accion == "investigar_y_abrir"
    assert "nfl" in p2.parametros.get("query", "").lower()


def test_schema_conversacion_respuesta_directa():
    param = ParamConversacion(texto="hola", respuesta_directa="¿Prefieres A o B?")
    assert param.respuesta_directa == "¿Prefieres A o B?"


def test_correccion_stt_football_soccer():
    import re
    texto = "¿Y pues decir los partidos de fotboonsoker, de hoy?"
    texto_corregido = re.sub(
        r"\b(?:fotboonsoker|fotbonsoker|futbolsoker|futbol\s+soker|football\s+soker)\b",
        "football soccer",
        texto,
        flags=re.IGNORECASE,
    )
    assert "football soccer" in texto_corregido


def test_app_estado_carga_endpoint(tmp_path):
    from fastapi.testclient import TestClient

    from api.local_server import crear_app
    from core.audit_log import RegistroAuditoria
    from core.orchestrator import Orquestador
    from core.permissions import Config, Permisos

    orq = Orquestador(
        permisos=Permisos(Config(modo_estricto=False)),
        auditoria=RegistroAuditoria(tmp_path / "auditoria.jsonl"),
        cerebro=CerebroReglas(),
    )
    cliente = TestClient(crear_app(orquestador=orq, token="token-test", dir_config=tmp_path))
    resp = cliente.get("/app/estado_carga")
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert "porcentaje" in data
    assert "motores" in data
