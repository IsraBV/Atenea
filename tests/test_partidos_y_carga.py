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


def test_hoy_o_cuando_con_equipo_cualquiera_tambien_investiga():
    """General, sin hardcodear Steelers: cualquier equipo dispara research web."""
    cerebro = CerebroReglas()
    for frase in (
        "¿hoy hay partido de los Steelers?",
        "¿cuándo juegan los Steelers?",
        "¿hay partido de los Broncos hoy?",
        "¿qué resultado hubo ayer de los Ravens?",
    ):
        prop = cerebro.interpretar(frase)
        assert prop.accion == "investigar_y_abrir", frase
        assert prop.parametros.get("tipo") == "web"
        assert prop.parametros.get("query")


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


def test_investigar_en_internet_no_confunde_con_repositorios():
    """Regresión: investigar un tema general no debe buscar la orden literal ni repo."""
    cerebro = CerebroReglas()

    prop = cerebro.interpretar("¿Podrías investigarme los partidos de hoy?")
    assert prop.accion == "investigar_y_abrir"
    consulta = prop.parametros.get("query", "").lower()
    assert "partidos" in consulta and "hoy" in consulta
    assert "podrias" not in consulta
    assert "investiga" not in consulta and "investigame" not in consulta
    assert prop.parametros.get("tipo") == "web"

    repo = cerebro.interpretar("Investígame el repo de VoiceStudio en GitHub")
    assert repo.accion == "investigar_y_abrir"
    assert repo.parametros.get("tipo") == "github"
    assert "voicestudio" in repo.parametros.get("query", "").lower()


def test_investigacion_larga_con_por_que_no_cae_en_conversacion():
    """Regresión: '¿podrías investigarme por qué el Seiren V2 Pro...?' debe abrir fuentes."""
    from brain.qwen import CerebroQwen, es_claramente_conversacion

    cerebro = CerebroReglas()
    cerebro_qwen = CerebroQwen(cliente=None, respaldo=cerebro)
    frases = [
        "Oye, Atenea, ¿podrías investigarme por qué el Razer Seiren V2 Pro cuando lo enciendo está como que un modo de que me escucho a mí mismo?",
        "¿Podrías investigarme por qué el Razer Seiren V2 Pro está como que en modo que me escucho a mí mismo por los audífonos?",
        "¿Podrías investigarme por qué mi Seiren V2 Pro al encender la PC y ponerme los audífonos me escuchaba a mí mismo?",
    ]
    for frase in frases:
        prop = cerebro.interpretar(frase)
        assert prop.accion == "investigar_y_abrir", frase
        assert prop.parametros.get("tipo") == "web"
        assert prop.parametros.get("open_results") is True
        consulta = prop.parametros.get("query", "").lower()
        assert "seiren" in consulta and "v2 pro" in consulta
        assert "podrias" not in consulta
        assert "investiga" not in consulta and "investigame" not in consulta
        assert "por que" not in consulta
        # El atajo conversacional de Qwen tampoco debe truncar esta intención.
        assert es_claramente_conversacion(frase) is False
        assert cerebro_qwen.interpretar(frase).accion == "investigar_y_abrir"

    # Una duda directa sin verbo de investigación sigue siendo conversación.
    assert es_claramente_conversacion("¿Por qué me escucho a mí mismo?") is True


def test_investigacion_general_no_llama_a_github():
    """Con tipo='web' la skill usa DuckDuckGo, nunca la API de repositorios."""
    from unittest.mock import patch

    from core.schemas import validar
    from skills.research_and_open import investigar_y_abrir

    prop = validar("investigar_y_abrir", {"query": "partidos de hoy", "tipo": "web"})
    hallazgo = {
        "titulo": "Partidos de hoy",
        "url": "https://ejemplo.local/partidos",
        "descripcion": "Calendario del día",
    }
    with patch("skills.research_and_open.buscar_repositorios_github") as github, \
         patch("skills.research_and_open.buscar_web_ddgs", return_value=[hallazgo]) as web, \
         patch("skills.research_and_open.abrir_pestanas", return_value=1), \
         patch("skills.research_and_open._cliente_llm", return_value=None):
        resultado = investigar_y_abrir(prop)

    assert not github.called
    assert web.called
    assert "partidos de hoy" in resultado.lower()
    assert "tilde" not in resultado.lower()


def test_skill_limpia_orden_literal_antes_de_buscar():
    """Aunque Qwen envíe la frase completa, el buscador recibe solo el tema."""
    from unittest.mock import patch

    from core.schemas import validar
    from skills.research_and_open import investigar_y_abrir

    prop = validar(
        "investigar_y_abrir",
        {"query": "¿Podrías investigarme los partidos de hoy?", "tipo": "auto"},
    )
    with patch("skills.research_and_open.buscar_repositorios_github") as github, \
         patch("skills.research_and_open.buscar_web_ddgs", return_value=[]) as web, \
         patch("skills.research_and_open.abrir_pestanas", return_value=0):
        investigar_y_abrir(prop)

    assert not github.called
    assert web.called
    assert web.call_args.args[0] == "partidos de hoy"
