"""Pruebas de normalización de expresiones para TTS (fonemas alargados).

La interfaz muestra el texto original; la voz recibe una copia normalizada.
La limpieza ocurre antes de dividir en fragmentos para no partir una risa o
una palabra alargada por la mitad.
"""
from __future__ import annotations

from app.voz.tts_local import (
    dividir_en_oraciones,
    limpiar_texto_para_tts,
    normalizar_expresiones,
    preprocesar_prosodia_expresiva,
)
from skills.apps import sanitizar_texto_salida


def test_normalizar_letras_repetidas() -> None:
    assert normalizar_expresiones("holaaaaaa") == "holaa"
    assert normalizar_expresiones("siiiiiiii") == "sii"
    assert normalizar_expresiones("holiisssss") == "holiiss"
    assert normalizar_expresiones("HOLAAAAAA") == "HOLAA"


def test_normalizar_risas_e_interjecciones() -> None:
    assert normalizar_expresiones("jajajajajajajaja") == "jaja"
    assert normalizar_expresiones("jejejeje") == "jeje"
    assert normalizar_expresiones("hmmmmmmmm") == "hmm"
    assert normalizar_expresiones("mmmmmm") == "mm"


def test_normalizar_es_idempotente() -> None:
    original = "holaaaaaa, jajajajajajajaja y hmmmmmmmm"
    una = normalizar_expresiones(original)
    assert normalizar_expresiones(una) == una


def test_normalizar_no_toca_puntuacion_de_pausa() -> None:
    # Los puntos suspensivos tienen significado de pausa: no se acortan.
    assert normalizar_expresiones("Alto..... comando") == "Alto..... comando"


def test_limpiar_voz_quita_markdown_separadores_y_emojis() -> None:
    limpio = limpiar_texto_para_tts("**negritas** y ### título\n--- separadores --- 🙂🙂")
    assert "negritas y título" in limpio
    assert "*" not in limpio
    assert "#" not in limpio
    assert "-" not in limpio
    assert "🙂" not in limpio


def test_limpiar_voz_normaliza_antes_de_dividir() -> None:
    texto = "Pues holaaaaaa, jajajajajajajaja, hmmmmmmmm. Ya listo."
    listo_para_voz = limpiar_texto_para_tts(texto)
    fragmentos = dividir_en_oraciones(listo_para_voz)

    assert "holaa" in listo_para_voz and "holaaaaaa" not in listo_para_voz
    assert "ja, ja" in " ".join(fragmentos)
    assert "jajaja" not in " ".join(fragmentos)
    assert any("holaa" in f for f in fragmentos)


def test_interfaz_conserva_el_texto_original() -> None:
    original = "holaaaaaa, jajajajajajajaja"
    assert sanitizar_texto_salida(original) == original
    assert limpiar_texto_para_tts(original) != original


def test_tags_solo_para_backend_que_los_soporta() -> None:
    chatterbox = preprocesar_prosodia_expresiva("jajajajajajaja", backend="chatterbox")
    sapi = preprocesar_prosodia_expresiva("[laugh] hmmmmmmmm", backend="sapi")

    assert "[laugh]" in chatterbox
    assert "[laugh]" not in sapi
    assert "ja, ja" in sapi
    assert "hmm" not in sapi
    assert "......" not in sapi
