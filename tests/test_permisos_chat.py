"""Permisos propios de cada chat: visibles, aislados y vigentes en hilos."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from core.permissions import (
    PermissionDenied,
    Permisos,
    alcance_permisos_chat,
    copiar_contexto_permisos,
    permisos_chat_actual,
)


def test_cada_chat_guarda_sus_propios_permisos(tmp_path) -> None:
    from memory.chat_store import ChatStore

    store = ChatStore(tmp_path / "chats.db")
    chat_a = store.crear_chat("Chat A")["id"]
    chat_b = store.crear_chat("Chat B")["id"]

    assert store.obtener_permisos_chat(chat_a) == store.obtener_permisos_chat(chat_b)

    store.guardar_permisos_chat(chat_a, {"ejecutar_comandos": False})

    assert store.obtener_permisos_chat(chat_a)["ejecutar_comandos"] is False
    assert store.obtener_permisos_chat(chat_b)["ejecutar_comandos"] is True


def test_guardar_un_permiso_no_borra_los_demas(tmp_path) -> None:
    from memory.chat_store import ChatStore

    store = ChatStore(tmp_path / "chats.db")
    chat = store.crear_chat("Chat")["id"]

    store.guardar_permisos_chat(chat, {"investigar_web": False})
    guardados = store.guardar_permisos_chat(chat, {"leer_archivos": False})

    assert guardados == {
        "leer_archivos": False,
        "editar_archivos": True,
        "ejecutar_comandos": True,
        "investigar_web": False,
    }


def test_el_permiso_del_chat_controla_confirmacion_no_bloqueo_duro() -> None:
    permisos = Permisos()

    with alcance_permisos_chat({"ejecutar_comandos": False}):
        # Desactivado en el chat: no bloquea duro, pero exige confirmacion.
        assert permisos.denegacion_chat("ejecutar_terminal") == ""
        assert permisos.exige_confirmacion(3, "ejecutar_terminal") is True
        # Las demas capacidades de ese chat siguen activas y no piden confirmacion.
        assert permisos.denegacion_chat("leer_archivo") == ""
        assert permisos.exige_confirmacion(1, "leer_archivo") is False

    # Al salir del alcance no queda ningun override pegado.
    assert permisos_chat_actual() is None
    assert permisos.denegacion_chat("ejecutar_terminal") == ""

    # Activado en el chat: no pide confirmacion.
    with alcance_permisos_chat({"ejecutar_comandos": True}):
        assert permisos.exige_confirmacion(3, "ejecutar_terminal") is False


def test_los_permisos_llegan_a_los_hilos_del_lote_paralelo() -> None:
    with alcance_permisos_chat({"investigar_web": False}):
        contexto = copiar_contexto_permisos()
        with ThreadPoolExecutor(max_workers=2) as pool:
            vistos = [
                pool.submit(contexto.copy().run, permisos_chat_actual).result()
                for _ in range(2)
            ]

    for visto in vistos:
        assert visto is not None
        assert visto["investigar_web"] is False

    # Un hilo nuevo sin la copia del contexto no hereda permisos de ningún chat.
    with ThreadPoolExecutor(max_workers=1) as pool:
        assert pool.submit(permisos_chat_actual).result() is None
