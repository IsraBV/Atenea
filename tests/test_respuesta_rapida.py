"""Charla social breve: mismo modelo local, mucho menos prefill."""
from types import SimpleNamespace

from core import prompt_rapido
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos


def test_detecta_solo_charla_breve():
    assert prompt_rapido.es_charla_rapida("hola")
    assert prompt_rapido.es_charla_rapida("felicita a carlos porque es su cumpleaños")
    assert prompt_rapido.es_charla_rapida("gracias, te admiro")
    assert not prompt_rapido.es_charla_rapida("abre spotify y pon la canción")
    assert not prompt_rapido.es_charla_rapida("explica el código del módulo")
    assert not prompt_rapido.es_charla_rapida("describe lo que ves en pantalla")
    assert not prompt_rapido.es_charla_rapida("x" * 200)


def test_un_saludo_no_saca_el_tema_de_skills():
    """Regresión: 'Hola, Tania.' soltaba TripoSR sin que nadie lo preguntara."""
    for frase in (
        "hola",
        "Hola, Tania.",
        "Hola, ¿cómo estás?",
        "buenas noches, Atenea",
    ):
        assert prompt_rapido.es_saludo_corto(frase), frase
        assert prompt_rapido.es_charla_rapida(frase), frase
        assert not prompt_rapido.pregunta_por_capacidades(frase), frase
        sistema = prompt_rapido.sistema_conversacion_compacta(
            origen_voz=False, pregunta_usuario=frase
        )
        assert "SKILLS INSTALADAS" not in sistema, frase
        assert "TripoSR" not in sistema, frase
        assert "INICIATIVA CONSERVADORA" in sistema, frase


def test_si_pregunta_por_una_skill_si_recibe_el_resumen():
    frase = "Hola Atenea, ¿me puedes decir para qué es tu skill de TripoSR?"

    assert prompt_rapido.pregunta_por_capacidades(frase)
    sistema = prompt_rapido.sistema_conversacion_compacta(
        origen_voz=False, pregunta_usuario=frase
    )

    assert "SKILLS INSTALADAS" in sistema
    assert "Responde SOLAMENTE" in sistema


def test_system_prompt_es_compacto_y_conserva_identidad():
    sistema = prompt_rapido.sistema_charla_rapida(origen_voz=True)

    assert len(sistema) < 2000
    assert "Atenea" in sistema
    assert "Israel" in sistema
    assert "No inventes fechas" in sistema
    assert "No ofrezcas skills" in sistema
    assert "[emocion" in sistema


def test_mensajes_incluyen_ultimos_y_no_el_historial_largo():
    mensajes = prompt_rapido.mensajes_charla_rapida(
        "felicita a carlos",
        [{"role": "user", "content": f"viejo {i}"} for i in range(10)],
        origen_voz=False,
    )

    assert mensajes[0]["role"] == "system"
    assert mensajes[-1] == {"role": "user", "content": "felicita a carlos"}
    assert len(mensajes) == 5  # system + 3 recientes + turno actual


def test_un_saludo_no_arrastra_historial_de_otras_skills():
    mensajes = prompt_rapido.mensajes_charla_rapida(
        "Hola, Tania.",
        [
            {"role": "user", "content": "¿para qué es tu skill de TripoSR?"},
            {"role": "assistant", "content": "Es un modelo de reconstrucción 3D."},
        ],
        origen_voz=False,
        conversacion_actual="Israel: ¿para qué es tu skill de TripoSR?",
    )

    assert len(mensajes) == 2
    assert mensajes[-1] == {"role": "user", "content": "Hola, Tania."}
    assert all("TripoSR" not in m["content"] for m in mensajes)


def test_orquestador_usa_la_ruta_rapida_con_el_mismo_cliente(tmp_path):
    visto = {}

    class Cerebro:
        def _cliente_activo(self):
            return SimpleNamespace(
                config=SimpleNamespace(habilitado=True, max_tokens_voz=512, temperatura=0.7)
            )

        def _texto_respuesta_detalle(self, cliente, mensajes, temperatura, max_tokens, *, origen_voz=False):
            visto["mensajes"] = mensajes
            visto["max_tokens"] = max_tokens
            visto["origen_voz"] = origen_voz
            return {
                "texto": "¡Feliz cumpleaños, Carlos! Que la pases increíble.",
                "pensamiento": "",
                "metricas": {"tokens_por_segundo": 42.0},
            }

    orq = Orquestador(
        permisos=Permisos(Config(modo_estricto=False, internet_habilitado=False)),
        auditoria=RegistroAuditoria(tmp_path / "a.jsonl"),
        cerebro=Cerebro(),
        ejecutor=lambda *_args, **_kwargs: "",
        origen="api",
    )

    texto, _pensamiento = orq.responder_charla_rapida(
        "felicita a carlos porque es su cumpleaños",
        origen_voz=True,
        conversacion_actual="Israel: felicita a carlos porque es su cumpleaños",
    )

    assert "Feliz cumpleaños" in texto
    assert visto["origen_voz"] is True
    assert visto["max_tokens"] <= 512
    assert len(visto["mensajes"][0]["content"]) < 2000
    assert orq.metricas_llm_actuales()["tokens_por_segundo"] == 42.0


def test_orquestador_cede_a_la_ruta_completa_si_no_hay_cliente(tmp_path):
    class Cerebro:
        def _cliente_activo(self):
            return None

    orq = Orquestador(
        permisos=Permisos(Config(modo_estricto=False, internet_habilitado=False)),
        auditoria=RegistroAuditoria(tmp_path / "a.jsonl"),
        cerebro=Cerebro(),
        ejecutor=lambda *_args, **_kwargs: "",
        origen="api",
    )

    assert orq.responder_charla_rapida("hola") is None


def test_la_ruta_compacta_es_general_no_solo_social():
    assert prompt_rapido.es_conversacion_segura("¿qué opinas de la inteligencia artificial?")
    assert prompt_rapido.es_conversacion_segura("explícame por qué llueve")
    assert prompt_rapido.es_conversacion_segura("dime tres ideas para ordenar mi escritorio")
    assert not prompt_rapido.es_conversacion_segura("abre spotify y pon mi playlist")
    assert not prompt_rapido.es_conversacion_segura("pausa la música")


def test_preguntas_de_actualidad_no_son_charla_segura():
    for frase in (
        "¿hoy hay partido de los Steelers?",
        "¿cuándo juegan los Steelers?",
        "¿por qué no hay partido hoy?",
        "¿qué hora es?",
    ):
        assert prompt_rapido.requiere_datos_actuales(frase), frase
        assert not prompt_rapido.es_conversacion_segura(frase), frase
    assert not prompt_rapido.requiere_datos_actuales("¿por qué llueve?")


def test_sistema_general_conserva_reglas_y_es_corto():
    sistema = prompt_rapido.sistema_conversacion_compacta(
        origen_voz=False,
        conversacion_actual="Israel: dime tres ideas",
        contexto_proyecto="Proyecto Atenea",
        con_imagenes=True,
        es_seguidores=True,
    )

    assert len(sistema) < 3000
    assert "GROUNDING" in sistema
    assert "[[PERFIL:juego]]" in sistema
    assert "[orbe:" in sistema
    assert "Visión:" in sistema
    assert "Chat de seguidores" in sistema
    assert "VISIÓN DE PANTALLA EN TIEMPO REAL" not in sistema


def test_orquestador_compacta_preguntas_y_explicaciones(tmp_path):
    visto = {}

    class Cerebro:
        def _cliente_activo(self):
            return SimpleNamespace(
                config=SimpleNamespace(habilitado=True, max_tokens=3500, temperatura=0.7)
            )

        def _texto_respuesta_detalle(self, cliente, mensajes, temperatura, max_tokens, *, origen_voz=False):
            visto["mensajes"] = mensajes
            visto["max_tokens"] = max_tokens
            return {
                "texto": "La lluvia pasa porque el vapor se enfría y forma gotas.",
                "pensamiento": "",
                "metricas": {"tokens_por_segundo": 38.0},
            }

    orq = Orquestador(
        permisos=Permisos(Config(modo_estricto=False, internet_habilitado=False)),
        auditoria=RegistroAuditoria(tmp_path / "a.jsonl"),
        cerebro=Cerebro(),
        ejecutor=lambda *_args, **_kwargs: "",
        origen="api",
    )

    texto, _ = orq.responder_conversacion_compacta(
        "explícame por qué llueve como si tuviera ocho años",
        historial=[{"role": "user", "content": "hola"}],
    )

    assert "lluvia" in texto
    sistema = visto["mensajes"][0]["content"]
    assert len(sistema) < 3000
    assert visto["max_tokens"] == 3500
    assert orq.metricas_llm_actuales()["tokens_por_segundo"] == 38.0


def test_orquestador_no_inyecta_skills_en_un_saludo(tmp_path):
    visto = {}

    class Cerebro:
        def _cliente_activo(self):
            return SimpleNamespace(
                config=SimpleNamespace(habilitado=True, max_tokens=3500, temperatura=0.7)
            )

        def _texto_respuesta_detalle(self, cliente, mensajes, temperatura, max_tokens, *, origen_voz=False):
            visto["mensajes"] = mensajes
            return {"texto": "Hola, Israel. ¿Qué onda?", "pensamiento": ""}

    orq = Orquestador(
        permisos=Permisos(Config(modo_estricto=False, internet_habilitado=False)),
        auditoria=RegistroAuditoria(tmp_path / "a.jsonl"),
        cerebro=Cerebro(),
        ejecutor=lambda *_args, **_kwargs: "",
        origen="api",
    )

    orq.responder_conversacion_compacta("Hola, Tania.", pregunta_usuario="Hola, Tania.")

    sistema = visto["mensajes"][0]["content"]
    assert "TripoSR" not in sistema
    assert "SKILLS INSTALADAS" not in sistema


def test_chat_de_pregunta_general_tambien_usa_prompt_compacto(tmp_path):
    from fastapi.testclient import TestClient
    from api.local_server import crear_app
    from core.audit_log import RegistroAuditoria
    from core.orchestrator import Orquestador
    from core.permissions import Config, Permisos
    from core.schemas import Propuesta

    visto = {}

    class Cerebro:
        def interpretar(self, texto: str) -> Propuesta:
            visto["clasificaciones"] = visto.get("clasificaciones", 0) + 1
            return Propuesta(accion="conversacion", parametros={"texto": texto})

        def _cliente_activo(self):
            return SimpleNamespace(
                config=SimpleNamespace(habilitado=True, max_tokens=3500, max_tokens_voz=512, temperatura=0.7)
            )

        def _texto_respuesta_detalle(self, cliente, mensajes, temperatura, max_tokens, *, origen_voz=False):
            visto["mensajes"] = mensajes
            return {"texto": "Tres ideas: agrupa por uso, usa cajas y deja un espacio libre.", "pensamiento": "", "metricas": {}}

    orq = Orquestador(
        permisos=Permisos(Config(modo_estricto=False, internet_habilitado=False)),
        auditoria=RegistroAuditoria(tmp_path / "a.jsonl"),
        cerebro=Cerebro(),
        ejecutor=lambda *_args, **_kwargs: "",
        origen="api",
    )
    cliente = TestClient(crear_app(orquestador=orq, token="t", dir_config=tmp_path))

    r = cliente.post(
        "/chat",
        json={"texto": "dime tres ideas para ordenar mi escritorio"},
        headers={"X-Atenea-Token": "t"},
    )

    assert r.status_code == 200
    assert "Tres ideas" in r.json()["mensaje"]
    sistema = visto["mensajes"][0]["content"]
    assert len(sistema) < 3000
    assert "VISIÓN DE PANTALLA EN TIEMPO REAL" not in sistema
    # Una pregunta sin verbos de acción no paga la inferencia de clasificación.
    assert visto.get("clasificaciones", 0) == 0


def test_pregunta_con_orden_si_pasa_por_clasificacion(tmp_path):
    """La ruta compacta no debe ocultar órdenes reales al clasificador."""
    from fastapi.testclient import TestClient

    from api.local_server import crear_app
    from core.audit_log import RegistroAuditoria
    from core.orchestrator import Orquestador
    from core.permissions import Config, Permisos
    from core.schemas import Propuesta

    visto = {}

    class Cerebro:
        def interpretar(self, texto: str) -> Propuesta:
            visto["clasificaciones"] = visto.get("clasificaciones", 0) + 1
            return Propuesta(accion="conversacion", parametros={"texto": texto})

        def _cliente_activo(self):
            return SimpleNamespace(config=SimpleNamespace(habilitado=False))

        def _texto_respuesta_detalle(self, cliente, mensajes, temperatura, max_tokens, *, origen_voz=False):
            return {"texto": "Voy a investigarlo.", "pensamiento": "", "metricas": {}}

    orq = Orquestador(
        permisos=Permisos(Config(modo_estricto=False, internet_habilitado=False)),
        auditoria=RegistroAuditoria(tmp_path / "a.jsonl"),
        cerebro=Cerebro(),
        ejecutor=lambda *_args, **_kwargs: "",
        origen="api",
    )
    cliente = TestClient(crear_app(orquestador=orq, token="t", dir_config=tmp_path))

    r = cliente.post(
        "/chat",
        json={"texto": "investiga quién ganó la final"},
        headers={"X-Atenea-Token": "t"},
    )

    assert r.status_code == 200
    assert visto.get("clasificaciones", 0) == 1


def test_pregunta_de_actualidad_tambien_pasa_por_clasificacion(tmp_path):
    """Regresión del caso Steelers: 'hoy + partido' no debe tomar el atajo."""
    from fastapi.testclient import TestClient

    from api.local_server import crear_app
    from core.audit_log import RegistroAuditoria
    from core.orchestrator import Orquestador
    from core.permissions import Config, Permisos
    from core.schemas import Propuesta

    visto = {}

    class Cerebro:
        def interpretar(self, texto: str) -> Propuesta:
            visto["clasificaciones"] = visto.get("clasificaciones", 0) + 1
            return Propuesta(accion="conversacion", parametros={"texto": texto})

        def _cliente_activo(self):
            return SimpleNamespace(config=SimpleNamespace(habilitado=False))

        def conversar_detalle(self, texto: str, **_kwargs):
            return {"texto": "Lo revisaré en fuentes actuales.", "pensamiento": "", "metricas": {}}

        def _texto_respuesta_detalle(self, cliente, mensajes, temperatura, max_tokens, *, origen_voz=False):
            return {"texto": "Lo revisaré en fuentes actuales.", "pensamiento": "", "metricas": {}}

    orq = Orquestador(
        permisos=Permisos(Config(modo_estricto=False, internet_habilitado=False)),
        auditoria=RegistroAuditoria(tmp_path / "a.jsonl"),
        cerebro=Cerebro(),
        ejecutor=lambda *_args, **_kwargs: "",
        origen="api",
    )
    cliente = TestClient(crear_app(orquestador=orq, token="t", dir_config=tmp_path))

    r = cliente.post(
        "/chat",
        json={"texto": "¿hoy hay partido de los Steelers?"},
        headers={"X-Atenea-Token": "t"},
    )

    assert r.status_code == 200
    assert visto.get("clasificaciones", 0) == 1
