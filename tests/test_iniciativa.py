"""Curiosity Engine: no habla por reloj, habla con contexto y conservador."""

from __future__ import annotations

from unittest.mock import patch

from app.voz.overlay_local import OverlayLocal
from core.iniciativa import DecisionIniciativa, EstadoIniciativa, MotorIniciativa

AHORA = 1_000_000.0


def _estado(**kwargs: object) -> EstadoIniciativa:
    base: dict[str, object] = {
        "last_interaction": AHORA - 20 * 60,
        "current_activity": "youtube",
    }
    base.update(kwargs)
    return EstadoIniciativa(**base)  # type: ignore[arg-type]


def test_no_habla_si_usuario_esta_ocupado() -> None:
    d = MotorIniciativa().decidir(
        _estado(user_is_busy=True), ahora=AHORA, confianza=0.9
    )
    assert d.should_speak is False
    assert "ocupado" in d.reason


def test_no_habla_sin_silencio_real() -> None:
    d = MotorIniciativa().decidir(
        _estado(last_interaction=AHORA - 60), ahora=AHORA, confianza=0.9
    )
    assert d.should_speak is False
    assert "silencio" in d.reason


def test_no_habla_durante_cooldown() -> None:
    d = MotorIniciativa().decidir(
        _estado(last_initiative_at=AHORA - 5 * 60), ahora=AHORA, confianza=0.9
    )
    assert d.should_speak is False
    assert "cooldown" in d.reason


def test_no_habla_con_confianza_baja() -> None:
    d = MotorIniciativa().decidir(_estado(), ahora=AHORA, confianza=0.5)
    assert d.should_speak is False
    assert "confianza" in d.reason


def test_no_interrumpe_modo_juego() -> None:
    d = MotorIniciativa().decidir(
        _estado(), ahora=AHORA, confianza=0.9, en_juego=True
    )
    assert d.should_speak is False
    assert "juego" in d.reason


def test_decide_curiosidad_con_evento_contextual() -> None:
    d = MotorIniciativa().decidir(_estado(), ahora=AHORA, confianza=0.88)
    assert d.should_speak is True
    assert d.initiative == "curiosidad"
    assert d.priority == "low"
    assert "youtube" in d.message
    assert "curiosidad" in d.message.lower()


def test_no_repite_la_misma_iniciativa() -> None:
    d = MotorIniciativa().decidir(
        _estado(historial=("curiosidad", "ayuda", "seguimiento")),
        ahora=AHORA,
        confianza=0.9,
    )
    assert d.should_speak is False
    assert "repetida" in d.reason


def test_seguimiento_gana_cuando_hay_pendiente() -> None:
    d = MotorIniciativa().decidir(
        _estado(pending_questions=("arreglar visión",)), ahora=AHORA, confianza=0.9
    )
    assert d.should_speak is True
    assert d.initiative == "seguimiento"
    assert "visión" in d.message


def test_configuracion_personalizada() -> None:
    motor = MotorIniciativa(
        silencio_minutos=1,
        cooldown_minutos=2,
        confianza_minima=0.6,
        permitir_en_juego=True,
    )
    d = motor.decidir(
        _estado(last_interaction=AHORA - 90), ahora=AHORA, confianza=0.7, en_juego=True
    )
    assert d.should_speak is True


def test_actividad_real_de_api_reinicia_el_silencio() -> None:
    """Un chat reciente en la API no debe contar como silencio para iniciativa."""
    overlay = OverlayLocal()
    overlay._ultimo_evento_usuario = AHORA - 20 * 60
    overlay.registrar_actividad_api(AHORA - 10, ocupado=False)

    assert overlay._ultimo_evento_usuario == AHORA - 10
    estado = overlay._estado_para_iniciativa("youtube")
    assert estado.user_is_busy is False
    decision = MotorIniciativa().decidir(estado, ahora=AHORA, confianza=0.9)
    assert decision.should_speak is False
    assert "silencio" in decision.reason


def test_trabajo_en_curso_de_api_marca_usuario_ocupado() -> None:
    """Mientras la API genera o reproduce voz, no se lanza iniciativa."""
    overlay = OverlayLocal()
    overlay._ultimo_evento_usuario = AHORA - 20 * 60
    overlay.registrar_actividad_api(AHORA - 20 * 60, ocupado=True)

    estado = overlay._estado_para_iniciativa("visual studio")
    assert estado.user_is_busy is True
    decision = MotorIniciativa().decidir(estado, ahora=AHORA, confianza=0.9)
    assert decision.should_speak is False
    assert "ocupado" in decision.reason


def test_no_habla_sin_senal_real_de_pantalla_o_actividad() -> None:
    """Sin señal observada no hay contexto compartido que inventar."""
    d = MotorIniciativa().decidir(
        _estado(current_activity="", pending_questions=(), recent_topics=()),
        ahora=AHORA,
        confianza=0.99,
    )
    assert d.should_speak is False
    assert "señal real" in d.reason


def test_tema_reciente_real_abre_seguimiento() -> None:
    d = MotorIniciativa().decidir(
        _estado(current_activity="", recent_topics=("guion de causativos",)),
        ahora=AHORA,
        confianza=0.9,
    )
    assert d.should_speak is True
    assert d.initiative == "seguimiento"
    assert "causativos" in d.message


def test_no_lanza_frase_generica_de_disponibilidad() -> None:
    """'Aquí ando, lista para lo que ocupes' se descarta, igual que sin contexto."""

    class CerebroFalso:
        def conversar_detalle(self, texto: str, **kwargs: object) -> dict[str, str]:
            return {"texto": "Aquí ando Israel lista para lo que ocupes"}

    decision = DecisionIniciativa(
        True, "contexto", "curiosidad", "Retoma el hilo.", 0.9, "low"
    )
    overlay = OverlayLocal()
    with patch("brain.qwen.crear_cerebro_qwen", return_value=CerebroFalso()):
        assert overlay._generar_frase_iniciativa(decision, "Visual Studio", True) == ""
    assert overlay._generar_frase_iniciativa(decision, "", False) == ""


def test_fallo_del_modelo_no_suelta_frase_de_disponibilidad(monkeypatch):
    """Si llama-server falla a media interacción, Atenea calla: no dice 'aquí ando'."""
    from unittest.mock import MagicMock

    from brain.conversacion.llm_local import ConfigLLM
    from brain.qwen import CerebroQwen

    cliente = MagicMock()
    cliente.config = ConfigLLM(habilitado=True, modelo="qwen3.6-35b-a3b")
    cliente._peticion.side_effect = RuntimeError("llama-server ocupado")
    cliente._peticion_stream.side_effect = RuntimeError("llama-server ocupado")
    cerebro = CerebroQwen(cliente=cliente)

    detalle = cerebro._texto_respuesta_detalle(
        cliente, [{"role": "user", "content": "¿qué tal?"}], 0.7, 100
    )
    assert detalle is None
    assert cerebro.conversar("¿qué tal?") is None


def test_iniciativa_se_cancela_si_el_usuario_interactua_mientras_se_genera(monkeypatch):
    import time
    import types

    import app.voz.overlay_local as modulo
    from app.voz import tts_local

    overlay = OverlayLocal()
    overlay._token = ""
    overlay._ultimo_evento_usuario = AHORA
    decision = DecisionIniciativa(
        True, "contexto", "curiosidad", "Retoma el hilo.", 0.9, "low"
    )

    def generar(*_args: object, **_kwargs: object) -> str:
        # El usuario vuelve a hablar mientras Qwen está escribiendo.
        overlay._ultimo_evento_usuario = time.time() + 1
        return "Oye Israel, ¿qué estás viendo?"

    monkeypatch.setattr(overlay, "_generar_frase_iniciativa", generar)
    monkeypatch.setattr(modulo, "_leer_token", lambda: "")
    hablado: list[object] = []
    monkeypatch.setattr(tts_local, "hablar", lambda *a, **k: hablado.append(a))

    class HiloSincrono:
        def __init__(self, target: object, **_kwargs: object) -> None:
            self._target = target

        def start(self) -> None:
            self._target()  # type: ignore[operator]

    monkeypatch.setattr(
        modulo, "threading", types.SimpleNamespace(Thread=HiloSincrono)
    )
    overlay._disparar_iniciativa(decision, "youtube", True)
    assert hablado == []
