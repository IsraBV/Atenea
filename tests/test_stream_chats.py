"""Un chat por seguidor: historial propio sin llenar el panel de chats."""
from __future__ import annotations

import pytest

from memory import stream_chats
from memory.chat_store import ChatStore


@pytest.fixture(autouse=True)
def mapa_limpio(monkeypatch):
    monkeypatch.setattr(stream_chats, "_mapa", None)
    monkeypatch.setattr(stream_chats, "_ruta_cargada", None)


def test_el_mismo_seguidor_reutiliza_su_chat(tmp_path):
    chats = ChatStore(tmp_path / "chats.db")
    ruta = tmp_path / "stream_chats.json"

    primero = stream_chats.chat_para_seguidor(chats, "tiktok", "Fernando", ruta)
    segundo = stream_chats.chat_para_seguidor(chats, "tiktok", "Fernando", ruta)

    assert primero["id"] == segundo["id"]
    assert primero["titulo"] == "TIKTOK · Fernando"
    assert len(chats.listar_chats()) == 1


def test_usuario_distinto_o_plataforma_distinta_crea_otro_chat(tmp_path):
    chats = ChatStore(tmp_path / "chats.db")
    ruta = tmp_path / "stream_chats.json"

    fernando = stream_chats.chat_para_seguidor(chats, "tiktok", "Fernando", ruta)
    otra_persona = stream_chats.chat_para_seguidor(chats, "tiktok", "Mauricio", ruta)
    fernando_kick = stream_chats.chat_para_seguidor(chats, "kick", "Fernando", ruta)

    assert len({fernando["id"], otra_persona["id"], fernando_kick["id"]}) == 3
    assert len(chats.listar_chats()) == 3


def test_el_nombre_no_distingue_mayusculas(tmp_path):
    chats = ChatStore(tmp_path / "chats.db")
    ruta = tmp_path / "stream_chats.json"

    primero = stream_chats.chat_para_seguidor(chats, "tiktok", "Fernando", ruta)
    segundo = stream_chats.chat_para_seguidor(chats, "TikTok", "fernando", ruta)

    assert primero["id"] == segundo["id"]


def test_el_mapa_sobrevive_al_reinicio(tmp_path, monkeypatch):
    chats = ChatStore(tmp_path / "chats.db")
    ruta = tmp_path / "stream_chats.json"

    original = stream_chats.chat_para_seguidor(chats, "tiktok", "Fernando", ruta)
    # Simula un reinicio de la app: se pierde la caché en memoria.
    monkeypatch.setattr(stream_chats, "_mapa", None)
    monkeypatch.setattr(stream_chats, "_ruta_cargada", None)

    recuperado = stream_chats.chat_para_seguidor(chats, "tiktok", "Fernando", ruta)

    assert recuperado["id"] == original["id"]
    assert len(chats.listar_chats()) == 1


def test_si_el_chat_se_borro_se_crea_uno_nuevo(tmp_path):
    chats = ChatStore(tmp_path / "chats.db")
    ruta = tmp_path / "stream_chats.json"

    original = stream_chats.chat_para_seguidor(chats, "tiktok", "Fernando", ruta)
    # Simula que Israel borró ese chat desde el panel.
    stream_chats._mapa["tiktok:fernando"] = "chat-inexistente"

    nuevo = stream_chats.chat_para_seguidor(chats, "tiktok", "Fernando", ruta)

    assert nuevo["id"] != original["id"]
    assert chats.obtener_chat(original["id"]) is not None


def test_reconoce_un_chat_de_seguidor_por_titulo(tmp_path):
    chats = ChatStore(tmp_path / "chats.db")
    ruta = tmp_path / "stream_chats.json"

    seguidor = stream_chats.chat_para_seguidor(chats, "twitch", "Fernando", ruta)
    propio = chats.crear_chat(titulo="Charla con Atenea")

    assert stream_chats.es_chat_seguidor(seguidor, ruta) is True
    assert stream_chats.es_chat_seguidor(propio, ruta) is False


def test_reconoce_un_chat_de_seguidor_renombrado_por_su_id(tmp_path):
    chats = ChatStore(tmp_path / "chats.db")
    ruta = tmp_path / "stream_chats.json"

    seguidor = stream_chats.chat_para_seguidor(chats, "kick", "Mauricio", ruta)
    renombrado = dict(seguidor, titulo="Conversación vieja")

    assert stream_chats.es_chat_seguidor(renombrado, ruta) is True
    assert stream_chats.es_id_chat_seguidor(seguidor["id"], ruta) is True
    assert stream_chats.es_id_chat_seguidor("otro-chat", ruta) is False
