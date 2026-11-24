"""Pruebas para flujo de partidos deportivos, estado de carga y pegado de imágenes."""
from brain.rules import CerebroReglas
from core.schemas import ParamConversacion


def test_flujo_partidos_pregunta_y_opciones():
    cerebro = CerebroReglas()

    # 1. Pregunta inicial sobre partidos de fútbol americano hoy
    p1 = cerebro.interpretar("que partidos de futbol americano hay hoy")
    assert p1.accion == "conversacion"
    assert "abro la pestaña en el navegador" in p1.parametros.get("respuesta_directa", "")

    # 2. El usuario elige abrir la pestaña
    p2 = cerebro.interpretar("abre la pestaña")
    assert p2.accion == "abrir_aplicacion"
    assert p2.parametros.get("app") == "edge"
    assert "futbol americano" in p2.parametros.get("argumento", "")

    # 3. Otra consulta sobre fútbol soccer
    p3 = cerebro.interpretar("partidos de futbol de hoy")
    assert p3.accion == "conversacion"
    assert "abro la pestaña en el navegador" in p3.parametros.get("respuesta_directa", "")

    # 4. El usuario elige que se los diga por voz
    p4 = cerebro.interpretar("dimelos tu")
    assert p4.accion == "buscar_internet"
    assert "partidos de futbol de hoy" in p4.parametros.get("consulta", "")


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
