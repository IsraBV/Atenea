"""Memory Grounding Layer + Temporal Consistency Checker (sin inventar recuerdos)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from core.validacion_temporal import validar_respuesta
from memory.grounding import (
    GroundingMemoria,
    configurar_grounding,
    contexto_para_prompt,
    resumir_turno,
)


@pytest.fixture(autouse=True)
def memoria_aislada():
    memoria = GroundingMemoria(":memory:")
    configurar_grounding(memoria)
    yield memoria
    configurar_grounding(None)
    memoria.cerrar()


def test_hecho_confirmado_lleva_fecha_fuente_confianza_y_verificacion(memoria_aislada):
    memoria_aislada.registrar_hecho(
        "Atenea e Israel se conocieron el 14 de febrero de 2025",
        date="2025-02-14",
        source="usuario",
        confidence=1.0,
    )
    contexto = memoria_aislada.contexto()
    assert "[CONTEXTO_CONFIRMADO]" in contexto
    assert "fecha: 2025-02-14" in contexto
    assert "fuente: usuario" in contexto
    assert "verificado:" in contexto


def test_contexto_separa_confirmado_incierto_inferencia_y_turno(memoria_aislada):
    memoria_aislada.registrar_hecho(
        "A lo mejor el cumple es en marzo", confidence=0.6, categoria="incierto"
    )
    memoria_aislada.registrar_hecho(
        "Podria gustarle el rojo", confidence=0.3, categoria="inferencia"
    )
    contexto = memoria_aislada.contexto(conversacion_actual="Israel: hola")
    assert "[RECUERDOS INCIERTOS]" in contexto
    assert "[INFERENCIAS]" in contexto
    assert "[CONVERSACIÓN ACTUAL]" in contexto
    assert "Israel: hola" in contexto


def test_hecho_caducado_no_cuenta_como_confirmado(memoria_aislada):
    ayer = (date.today() - timedelta(days=1)).isoformat()
    memoria_aislada.registrar_hecho(
        "Dato viejo", date=ayer, caducidad=ayer, confidence=1.0
    )
    assert memoria_aislada.listar(categoria="confirmado") == []


def test_correccion_prioritaria_gana_y_se_inyecta_en_el_prompt(memoria_aislada):
    memoria_aislada.corregir(
        "nos conocimos en 2020", "Nos conocimos en 2025, según me corregiste."
    )
    assert "priority=high" in memoria_aislada.contexto()
    resultado = validar_respuesta(
        "Nos conocimos en 2020 en la facultad.", memoria=memoria_aislada
    )
    assert "2025" in resultado.texto
    assert "2020" not in resultado.texto
    assert "correccion prioritaria" in resultado.razones


def test_fecha_inventada_se_reemplaza_por_respuesta_honesta(memoria_aislada):
    resultado = validar_respuesta(
        "Nos conocimos hace un año, el 5 de mayo de 2024.", memoria=memoria_aislada
    )
    assert resultado.texto == "No tengo registrada esa fecha."
    assert resultado.modificado is True


def test_fecha_sin_anio_sin_respaldo_tambien_se_frena(memoria_aislada):
    resultado = validar_respuesta(
        "Su próximo partido será el 13 de octubre, hasta octubre no hay otro.",
        memoria=memoria_aislada,
    )
    assert "No tengo registrada esa fecha." in resultado.texto
    assert resultado.modificado is True


def test_recuerdo_de_relacion_sin_confirmar_se_pregunta(memoria_aislada):
    resultado = validar_respuesta(
        "Cuando nos conocimos te portabas raro.", memoria=memoria_aislada
    )
    assert resultado.texto.startswith("¿Te refieres a ")


def test_me_dijiste_sin_confirmar_se_hedgea(memoria_aislada):
    resultado = validar_respuesta(
        "Me dijiste que te gustaba el café.", memoria=memoria_aislada
    )
    assert resultado.texto == "Creo que me dijiste que te gustaba el café."


def test_hecho_confirmado_no_se_modifica(memoria_aislada):
    texto = "Nos conocimos el 14 de febrero de 2025."
    memoria_aislada.registrar_hecho(
        "Atenea e Israel se conocieron el 14 de febrero de 2025",
        date="2025-02-14",
        source="usuario",
    )
    resultado = validar_respuesta(texto, memoria=memoria_aislada)
    assert resultado.texto == texto
    assert resultado.modificado is False


def test_conversacion_actual_sirve_de_respaldo_sin_memoria_permanente(memoria_aislada):
    texto = "Me dijiste que ayer jugamos."
    resultado = validar_respuesta(
        texto,
        conversacion_actual="Israel: ayer jugamos",
        memoria=memoria_aislada,
    )
    assert resultado.texto == texto


def test_texto_ya_hedgeado_y_duracion_del_orbe_no_se_tocan(memoria_aislada):
    texto = (
        "Creo que fue en marzo. Me puse azul marino por 30 segundos. "
        "Me quedo 30 segundos así."
    )
    resultado = validar_respuesta(texto, memoria=memoria_aislada)
    assert resultado.texto == texto
    assert resultado.modificado is False


def test_resumen_extrae_hechos_explicitos_no_el_historial(memoria_aislada):
    registrados = resumir_turno(
        "Hola, me llamo Israel y vivo en Monterrey. ¿Cómo estás?"
    )
    assert any("Se llama Israel" in h for h in registrados)
    assert any("Vive en Monterrey" in h for h in registrados)
    assert not [
        h for h in memoria_aislada.listar() if "Cómo estás" in h["fact"]
    ]


def test_contexto_inyectado_es_la_fuente_unica_del_prompt(memoria_aislada):
    memoria_aislada.registrar_hecho("Dato real", source="usuario")
    assert contexto_para_prompt(contexto_confirmado="[CONTEXTO_CONFIRMADO] semilla") == (
        "[CONTEXTO_CONFIRMADO] semilla"
    )


def test_prompt_de_conversacion_lleva_reglas_y_bloque_de_memoria(memoria_aislada):
    from brain.qwen import _SISTEMA_CONVERSA, _bloque_grounding

    memoria_aislada.registrar_hecho("Dato real", source="usuario")
    bloque = _bloque_grounding(None, "Israel: hola", "hola")

    assert "CONTEXTO_CONFIRMADO" in _SISTEMA_CONVERSA
    assert "No tengo registrada esa fecha" in _SISTEMA_CONVERSA
    assert "[CONTEXTO_CONFIRMADO]" in bloque
    assert "Dato real" in bloque
    assert "Israel: hola" in bloque
