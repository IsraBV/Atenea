"""Pruebas para Chatterbox Turbo, expresividad vocal, continuidad de pantalla y formato Markdown."""
import re
import pytest
from app.voz.tts_local import preprocesar_prosodia_expresiva, limpiar_texto_para_tts
from core.ack import acuse_pantalla, _RELLENO_PENSAMIENTO, _RELLENO_PANTALLA


def test_preprocesar_prosodia_chatterbox():
    # Hmm y mmm al inicio o tras puntuacion deben convertirse en pausas naturales y no leerse como letras
    t1 = "Hmm... deja lo checo."
    res1 = preprocesar_prosodia_expresiva(t1, backend="chatterbox")
    assert not re.search(r"\bhmm\b", res1, re.I)
    assert "A ver..." in res1

    # Risas deben convertirse en tags de Chatterbox
    t2 = "Jajaja qué risa me dio eso, jejeje."
    res2 = preprocesar_prosodia_expresiva(t2, backend="chatterbox")
    assert "[laugh]" in res2
    assert "[chuckle]" in res2

    # Suspiros
    t3 = "*suspiro* estuvo pesado el día."
    res3 = preprocesar_prosodia_expresiva(t3, backend="chatterbox")
    assert "[sigh]" in res3


def test_preprocesar_prosodia_fallback():
    # Para backends que no son chatterbox, los tags o interjecciones se normalizan limpiamente
    t = "Hmm... [laugh] qué chido."
    res = preprocesar_prosodia_expresiva(t, backend="edge_tts")
    assert "A ver," in res
    assert "ja, ja" in res
    assert "[laugh]" not in res


def test_relleno_pensamiento_no_tiene_frases_evasivas():
    # 'Va, déjame revisar los detalles' ya no debe estar en frases de pensamiento
    assert "Va, déjame revisar los detalles." not in _RELLENO_PENSAMIENTO
    frase_pantalla = acuse_pantalla()
    assert frase_pantalla in _RELLENO_PANTALLA
    assert any(k in frase_pantalla.lower() for k in ("pantalla", "ojo", "abierto", "acá", "aca"))


def test_deteccion_confirmacion_pantalla():
    _re_confirmacion_pantalla = re.compile(
        r"\b(?:ya\s+(?:lo\s+)?(?:ves|viendo|mira|puedes\s+ver)|(?:te\s+la|te\s+lo)\s+estoy\s+enseñando|ahi\s+esta|aquí\s+está|checala|chécala|mira\s+mi\s+(?:pantalla|monitor)|mira\s+lo\s+que\s+tengo|ya\s+la\s+puse|ya\s+puse\s+el\s+monitor|ya\s+esta\s+en\s+verde|ya\s+está\s+en\s+verde)\b"
        r"|^(?:ya|listo|mira|checa|chécalo|checalo|a\s+ver)[.!]?$",
        re.IGNORECASE,
    )
    assert _re_confirmacion_pantalla.search("ya lo ves")
    assert _re_confirmacion_pantalla.search("ya ves")
    assert _re_confirmacion_pantalla.search("ya")
    assert _re_confirmacion_pantalla.search("listo")
    assert _re_confirmacion_pantalla.search("te la estoy enseñando")
    assert _re_confirmacion_pantalla.search("aquí está")
    assert _re_confirmacion_pantalla.search("mira mi pantalla")
