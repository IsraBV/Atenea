"""El prefijo del sistema debe quedar estable para reutilizar la caché KV."""
from __future__ import annotations


def test_la_fecha_no_va_en_el_system_compacto() -> None:
    from core import prompt_rapido

    sistema = prompt_rapido.sistema_conversacion_compacta(
        origen_voz=False,
        pregunta_usuario="¿qué hora es?",
    )
    assert "FECHA/HORA REAL" not in sistema


def test_la_fecha_va_en_el_turno_del_usuario() -> None:
    from core import prompt_rapido

    mensajes = prompt_rapido.mensajes_conversacion_compacta(
        "¿qué hora es?",
        [],
        origen_voz=False,
        pregunta_usuario="¿qué hora es?",
    )
    assert mensajes[0]["role"] == "system"
    assert mensajes[-1]["role"] == "user"
    assert "FECHA/HORA REAL" in str(mensajes[-1]["content"])


def test_peticion_texto_puede_omitir_el_tts_del_chat() -> None:
    from api.local_server import PeticionTexto

    assert PeticionTexto(texto="hola").sin_tts is False
    assert PeticionTexto(texto="hola", sin_tts=True).sin_tts is True
