"""H8 legado: plantillas de conversación eliminadas.

El comportamiento conversacional ahora depende de Gemma/LLM local; sin
plantillas guionizadas. Se conserva un smoke test mínimo.
"""
import pytest

from brain.persona import Conversador, EstadoTono, ConfianzaSesion


pytestmark = pytest.mark.h8


def test_stub_persona_no_devuelve_plantillas():
    c = Conversador()
    assert c.responder("hola") == ""
    assert c.responder("Por que tan agresiva?") == ""
    assert c.sesion.estado in {EstadoTono.ALTIVA, EstadoTono.TECNICA, EstadoTono.CALIDA}


def test_confianza_sigue_existiendo():
    s = ConfianzaSesion()
    s.registrar_turno("charla")
    assert s.confianza > 0
