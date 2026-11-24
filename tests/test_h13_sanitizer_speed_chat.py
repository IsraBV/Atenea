"""Pruebas unitarias para:
1. Sanitización estricta de jerga masculina prohibida ('compa', 'bro', 'carnal', 'socio').
2. Apertura instantánea e investigación de partidos ('investigame los partidos de hoy de la nfl').
3. Búsqueda y deícticos de repositorios ('VoiceStudio', 'ese repo').
4. Retroceso de mensajes ('ultimo') en ChatStore.
"""
from __future__ import annotations

import pathlib
import tempfile
import pytest

from brain.rules import CerebroReglas
from memory.chat_store import ChatStore
from skills.apps import limpiar_jerga_prohibida, sanitizar_texto_salida
from skills.research_and_open import _resolver_deictico_repo, establecer_historial


def test_eliminacion_estricta_compa_y_jerga() -> None:
    casos = [
        ("Mira compa, ya te busqué los partidos", "Mira, Israel, ya te busqué los partidos"),
        ("Hola compa, qué tal estás?", "Hola, Israel, qué tal estás?"),
        ("Qué onda compa? Todo listo.", "Qué onda, Israel? Todo listo."),
        ("No te preocupes carnal, aquí lo tienes", "No te preocupes Israel, aquí lo tienes"),
        ("Dime socio, en qué te ayudo?", "Dime Israel, en qué te ayudo?"),
        ("Claro bro, voy abriendo el navegador", "Claro, Israel, voy abriendo el navegador"),
        ("Aquí están los datos, compa.", "Aquí están los datos, Israel."),
    ]
    for entrada, _ in casos:
        salida = sanitizar_texto_salida(entrada)
        assert not any(w in salida.lower() for w in ("compa", "compita", "bro", "carnal", "socio")), f"Falló en: {salida}"
        assert "Israel" in salida


def test_investigame_partidos_nfl_regla_directa() -> None:
    cr = CerebroReglas()
    prop = cr.interpretar("investigame los partidos de hoy de la nfl")
    assert prop.accion == "investigar_y_abrir"
    assert prop.parametros.get("open_results") is True
    assert "nfl" in prop.parametros.get("query", "").lower()


def test_buscar_repo_voicestudio_y_deictico() -> None:
    cr = CerebroReglas()
    p1 = cr.interpretar("Me puedes buscar un repo que se llama voice studio, pero es medio famosillo. Tiene debe de tener varias estrellas")
    assert p1.accion == "investigar_y_abrir"
    assert p1.parametros.get("open_results") is True
    assert "voice studio" in p1.parametros.get("query", "").lower()

    hist = [
        {"role": "user", "content": "Se llama VoiceStudio y es para clonar voces"},
        {"role": "assistant", "content": "Entendido, VoiceStudio es una gran herramienta."},
    ]
    establecer_historial(hist)
    p2 = cr.interpretar("Ocupa que me busques ese repo, tiene varias estrellas.")
    assert p2.accion == "investigar_y_abrir"
    res_deictico = _resolver_deictico_repo(p2.parametros.get("query", ""))
    assert "VoiceStudio" in res_deictico


def test_chat_store_retroceder_ultimo() -> None:
    with tempfile.TemporaryDirectory() as td:
        db_path = pathlib.Path(td) / "test_chat.db"
        cs = ChatStore(db_path)
        try:
            chat = cs.crear_chat(titulo="Conversacion")
            cid = chat["id"]
            cs.agregar_mensaje(cid, "user", "Hola Atenea")
            cs.agregar_mensaje(cid, "assistant", "Hola Israel, ¿en qué te ayudo?")
            cs.agregar_mensaje(cid, "user", "Busca VoiceStudio")
            cs.agregar_mensaje(cid, "assistant", "Investigando VoiceStudio...")

            eliminados = cs.retroceder_desde_mensaje(cid, "ultimo", incluir_mismo=True)
            assert len(eliminados) == 2  # Debe borrar el último user y el assistant posterior

            restantes = cs.listar_mensajes(cid)
            assert len(restantes) == 2
            assert restantes[0]["texto"] == "Hola Atenea"
            assert restantes[1]["texto"] == "Hola Israel, ¿en qué te ayudo?"
        finally:
            cs.cerrar()
