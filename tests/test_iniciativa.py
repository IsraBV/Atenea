"""Curiosity Engine: no habla por reloj, habla con contexto y conservador."""

from __future__ import annotations

from core.iniciativa import EstadoIniciativa, MotorIniciativa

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
