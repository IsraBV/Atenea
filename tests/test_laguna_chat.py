import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.interfaz import terminal
from app.interfaz.laguna_chat import ChatLaguna, ErrorChatLaguna
from core.permissions import cargar_config


def _conexion_con_respuesta(content: bytes, status: int = 200) -> MagicMock:
    conexion = MagicMock()
    conexion.__enter__.return_value = conexion
    respuesta = MagicMock()
    respuesta.status = status
    respuesta.read.return_value = content
    conexion.getresponse.return_value = respuesta
    return conexion


def _cuerpo_chat(texto: str) -> bytes:
    return json.dumps(
        {"message": {"role": "assistant", "content": texto}, "done": True}
    ).encode("utf-8")


def test_chat_usa_loopback_sin_herramientas_y_limpia_historial():
    conexiones = [
        _conexion_con_respuesta(_cuerpo_chat("Hola.")),
        _conexion_con_respuesta(_cuerpo_chat("Bien, gracias.")),
        _conexion_con_respuesta(_cuerpo_chat("Empezamos de nuevo.")),
    ]
    with patch(
        "app.interfaz.laguna_chat.HTTPConnection", side_effect=conexiones
    ) as crear_conexion:
        chat = ChatLaguna()
        assert chat.responder("hola") == "Hola."
        assert chat.responder("¿Como estas?") == "Bien, gracias."
        chat.limpiar()
        assert chat.responder("hola otra vez") == "Empezamos de nuevo."

    assert all(
        llamada.args[:2] == ("127.0.0.1", 11434)
        for llamada in crear_conexion.call_args_list
    )
    primera = json.loads(conexiones[0].request.call_args.kwargs["body"])
    segunda = json.loads(conexiones[1].request.call_args.kwargs["body"])
    tercera = json.loads(conexiones[2].request.call_args.kwargs["body"])
    assert "tools" not in primera
    assert [mensaje["role"] for mensaje in segunda["messages"]] == [
        "system",
        "user",
        "assistant",
        "user",
    ]
    assert [mensaje["role"] for mensaje in tercera["messages"]] == ["system", "user"]


def test_respuesta_con_tool_calls_se_descarta_y_no_se_guarda():
    respuesta_con_herramienta = json.dumps(
        {
            "message": {
                "role": "assistant",
                "content": "Voy a apagar el equipo.",
                "tool_calls": [{"function": {"name": "apagar"}}],
            }
        }
    ).encode("utf-8")
    conexiones = [
        _conexion_con_respuesta(respuesta_con_herramienta),
        _conexion_con_respuesta(_cuerpo_chat("No tengo herramientas.")),
    ]
    with patch("app.interfaz.laguna_chat.HTTPConnection", side_effect=conexiones):
        chat = ChatLaguna()
        with pytest.raises(ErrorChatLaguna, match="herramientas"):
            chat.responder("apaga la computadora")
        assert chat.responder("hola") == "No tengo herramientas."

    mensajes = json.loads(conexiones[1].request.call_args.kwargs["body"])["messages"]
    assert [mensaje["role"] for mensaje in mensajes] == ["system", "user"]
    assert mensajes[-1]["content"] == "hola"


def test_chat_reporta_fallo_de_conexion_y_respuesta_invalida():
    with (
        patch(
            "app.interfaz.laguna_chat.HTTPConnection",
            side_effect=ConnectionRefusedError("connection refused"),
        ),
        pytest.raises(ErrorChatLaguna, match="127.0.0.1:11434"),
    ):
        ChatLaguna().responder("hola")

    conexion = _conexion_con_respuesta(b"not-json")
    with (
        patch("app.interfaz.laguna_chat.HTTPConnection", return_value=conexion),
        pytest.raises(ErrorChatLaguna, match="JSON invalida"),
    ):
        ChatLaguna().responder("hola")


def test_chat_laguna_desactivado_por_defecto_y_opcion_estricta(tmp_path):
    assert cargar_config(tmp_path).laguna_chat_habilitado is False

    settings = tmp_path / "settings.toml"
    settings.write_text(
        "[chat_laguna]\nhabilitado = true\n",
        encoding="utf-8",
    )
    assert cargar_config(tmp_path).laguna_chat_habilitado is True

    settings.write_text(
        "[chat_laguna]\nhabilitado = 'true'\n",
        encoding="utf-8",
    )
    with pytest.raises(TypeError, match="debe ser booleano"):
        cargar_config(tmp_path)


@patch("app.interfaz.terminal.verificar_nucleo", return_value=None)
@patch("app.interfaz.terminal.Orquestador")
def test_terminal_separa_chat_de_acciones(orquestador_cls, _verificar):
    orquestador = orquestador_cls.return_value
    orquestador.permisos.config.laguna_chat_habilitado = True
    orquestador.parada_activa.return_value = True
    orquestador.procesar_texto.return_value = SimpleNamespace(mensaje="Accion normal.")
    cliente = MagicMock()
    cliente.responder.return_value = "Solo texto."

    with (
        patch("app.interfaz.terminal.ChatLaguna", return_value=cliente),
        patch(
            "builtins.input",
            side_effect=[
                "/chat",
                "apaga la computadora",
                "alto",
                "estado",
                "/salir_chat",
                "¿Que hora es?",
                "salir",
            ],
        ),
    ):
        terminal.main()

    cliente.responder.assert_called_once_with("apaga la computadora")
    cliente.limpiar.assert_called_once_with()
    orquestador.alto.assert_called_once_with()
    _verificar.assert_called_once_with()
    orquestador.procesar_texto.assert_called_once()
    assert orquestador.procesar_texto.call_args.args[0] == "¿Que hora es?"


@patch("app.interfaz.terminal.verificar_nucleo", return_value=None)
@patch("app.interfaz.terminal.Orquestador")
@patch("app.interfaz.terminal.ChatLaguna")
def test_terminal_no_inicia_chat_si_esta_deshabilitado(
    chat_cls, orquestador_cls, _verificar
):
    orquestador = orquestador_cls.return_value
    orquestador.permisos.config.laguna_chat_habilitado = False
    orquestador.procesar_texto.return_value = SimpleNamespace(mensaje="Accion normal.")

    with patch("builtins.input", side_effect=["/chat", "¿Que hora es?", "salir"]):
        terminal.main()

    chat_cls.assert_not_called()
    _verificar.assert_called_once_with()
    orquestador.procesar_texto.assert_called_once()
    assert orquestador.procesar_texto.call_args.args[0] == "¿Que hora es?"
