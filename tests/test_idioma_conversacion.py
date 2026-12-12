"""Atenea responde en el idioma de Israel y lo mantiene hasta que él cambie."""
from __future__ import annotations

from core import prompt_rapido
from core.idioma import (
    detectar_idioma,
    directiva_idioma,
    idioma_conversacion,
)


def test_detecta_espanol_e_ingles() -> None:
    assert detectar_idioma("hola, ¿cómo estás?") == "es"
    assert detectar_idioma("quiero que me expliques esto") == "es"
    assert detectar_idioma("hello, how are you?") == "en"
    assert detectar_idioma("can you help me with this?") == "en"


def test_mensajes_ambiguos_no_cambian_el_idioma() -> None:
    assert detectar_idioma("ok") is None
    assert detectar_idioma("jaja") is None
    assert detectar_idioma("123") is None


def test_hereda_el_ultimo_idioma_claro() -> None:
    historial = [
        {"role": "user", "content": "hello there"},
        {"role": "assistant", "content": "Hi Israel!"},
    ]
    # Un "ok" suelto sigue en inglés hasta que Israel hable español.
    assert idioma_conversacion("ok", historial) == "en"
    # Al escribir en español, cambia de inmediato.
    historial.append({"role": "assistant", "content": "Sure"})
    assert idioma_conversacion("ahora explícame esto", historial) == "es"


def test_cambio_explicito_de_idioma() -> None:
    assert detectar_idioma("ok ahora en inglés") == "en"
    assert detectar_idioma("now in spanish") == "es"
    assert detectar_idioma("I want to switch to Spanish") == "es"


def test_sin_pistas_usa_espanol() -> None:
    assert idioma_conversacion("", []) == "es"
    assert idioma_conversacion("123", []) == "es"


def test_directiva_en_ingles_pide_mantener_ingles() -> None:
    texto = directiva_idioma("en")
    assert "inglés" in texto.lower()
    assert "mant" in texto.lower()


def test_prompt_compacto_respeta_el_idioma_del_mensaje_original() -> None:
    # Aunque el prompt aumentado traiga contexto en español, el mensaje real
    # del usuario en inglés debe decidir la respuesta.
    mensajes = prompt_rapido.mensajes_conversacion_compacta(
        "Contexto del proyecto:\nEsta app está en español.\n\nhello, can you help me?",
        [],
        origen_voz=False,
        pregunta_usuario="hello, can you help me?",
    )
    sistema = mensajes[0]["content"]
    assert "IDIOMA:" in sistema
    assert "inglés" in sistema


def test_prompt_compacto_se_mantiene_estable_en_el_mismo_idioma() -> None:
    historial = [{"role": "user", "content": "hello"}]
    a = prompt_rapido.mensajes_conversacion_compacta(
        "what is the weather like today?", historial, origen_voz=False
    )[0]["content"]
    b = prompt_rapido.mensajes_conversacion_compacta(
        "can you tell me a joke?", historial, origen_voz=False
    )[0]["content"]
    assert a == b


def test_tts_elige_fonetica_inglesa_en_respuestas_en_ingles() -> None:
    from app.voz.tts_local import detectar_idioma as tts

    assert tts("Hey Israel! I'm doing great, thanks for asking.") == "en"
    assert tts("Sure, what would you like to talk about?") == "en"
    assert tts("Claro que sí, ahora te lo explico.") == "es"
