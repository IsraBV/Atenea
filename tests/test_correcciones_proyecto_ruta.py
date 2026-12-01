"""Corrección 3: análisis de rutas y contexto de carpeta del proyecto."""
from pathlib import Path

from brain.qwen import CerebroQwen
from brain.rules import (
    CerebroReglas,
    _extraer_ruta_seguridad,
    interpretar_inspeccion_ruta,
)
from core.orchestrator import Orquestador
from memory.chat_store import ChatStore


def test_extrae_ruta_con_espacios():
    texto = 'analiza la ruta "C:\\Users\\ifgom\\Desktop\\GTA 6\\GTA6.torrent"'
    assert _extraer_ruta_seguridad(texto).endswith("GTA 6\\GTA6.torrent")


def test_no_confunde_comillas_con_ruta():
    texto = 'pon modo "razonamiento máximo" y analiza C:\\Users\\ifgom\\Downloads\\game.exe'
    assert _extraer_ruta_seguridad(texto) == "C:\\Users\\ifgom\\Downloads\\game.exe"


def test_ruta_relativa_usa_carpeta_del_proyecto(tmp_path: Path):
    (tmp_path / "game.exe").write_bytes(b"MZ")
    texto = "analiza la ruta game.exe"
    resultado = _extraer_ruta_seguridad(texto, str(tmp_path))
    assert resultado == str(tmp_path / "game.exe")


def test_inspeccion_ruta_torrent():
    prop = interpretar_inspeccion_ruta(
        "analiza la ruta GTA6.torrent",
        "analiza la ruta C:\\Users\\ifgom\\Downloads\\GTA6.torrent",
    )
    assert prop is not None
    assert prop.accion == "analizar_ingenieria_inversa"
    assert prop.parametros["accion"] == "inventariar_torrent"


def test_inspeccion_ruta_binario_con_espacios():
    prop = interpretar_inspeccion_ruta(
        "revisa el binario de la ruta",
        'revisa el binario "C:\\Users\\ifgom\\Desktop\\GTA 6\\game_scarlett_master.exe"',
    )
    assert prop is not None
    assert prop.parametros["accion"] == "analizar_binario"
    assert "GTA 6" in prop.parametros["objetivo"]


def test_inspeccion_carpeta_lista_archivos(tmp_path: Path):
    prop = interpretar_inspeccion_ruta(
        "analiza la carpeta de proyectos",
        "analiza la carpeta de proyectos",
        str(tmp_path),
    )
    assert prop is not None
    assert prop.accion == "listar_archivos"
    assert prop.parametros["carpeta"] == str(tmp_path)


def test_contexto_proyecto_incluye_nombre_y_carpeta(tmp_path: Path):
    store = ChatStore(tmp_path / "chats.db")
    proyecto = store.crear_proyecto("GTA 6", str(tmp_path / "GTA 6"))
    chat = store.crear_chat(proyecto_id=proyecto["id"], titulo="Análisis")
    store.agregar_mensaje(chat["id"], "user", "analiza la ruta game.exe")
    contexto = store.contexto_proyecto(proyecto["id"])
    assert "Proyecto: GTA 6" in contexto
    assert "Carpeta del proyecto:" in contexto
    assert str(tmp_path / "GTA 6") in contexto
    store.cerrar()


def test_orquestador_pasa_contexto_al_cerebro(tmp_path: Path):
    (tmp_path / "game.exe").write_bytes(b"MZ")
    orch = Orquestador(cerebro=CerebroReglas())
    propuesta, _params, _nivel = orch.preparar_texto(
        "analiza la ruta game.exe",
        contexto={"carpeta_proyecto": str(tmp_path)},
    )
    assert propuesta.accion == "analizar_ingenieria_inversa"
    assert propuesta.parametros["objetivo"] == str(tmp_path / "game.exe")


def test_cerebro_qwen_acepta_contexto():
    # No se llama al modelo: solo se comprueba el contrato del método.
    assert callable(CerebroQwen.interpretar)
    assert "contexto" in CerebroQwen.interpretar.__code__.co_varnames
