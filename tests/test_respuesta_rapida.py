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


def test_system_prompt_es_compacto_y_conserva_identidad():
    sistema = prompt_rapido.sistema_charla_rapida(origen_voz=True)

    assert len(sistema) < 2000
    assert "Atenea" in sistema
    assert "Israel" in sistema
    assert "No inventes fechas" in sistema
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
