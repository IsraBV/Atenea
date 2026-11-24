"""Chat experimental de Laguna, separado del cerebro de acciones."""
from __future__ import annotations

import json
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from json import JSONDecodeError

_HOST = "127.0.0.1"
_PUERTO = 11434
_RUTA = "/api/chat"
_MODELO = "hf.co/poolside/Laguna-XS-2.1-GGUF:latest"
_MAX_MENSAJES = 12
_MAX_CARACTERES_ENTRADA = 8_000
_PROMPT_SISTEMA = (
    "Eres un modelo conversacional en una prueba aislada. No estas conectado a Atenea y no "
    "tienes herramientas, ejecucion, acceso a archivos, red, dispositivos ni memoria persistente. "
    "Nunca afirmes que realizaste una accion o que viste datos locales. Si te piden actuar, explica "
    "que en este modo solo puedes responder texto. No inventes capacidades de Atenea. Responde en "
    "espanol claro; si no sabes algo, dilo."
)


class ErrorChatLaguna(Exception):
    """Error explícito al comunicarse con el servicio local de Ollama."""


class ChatLaguna:
    """Cliente de conversación de texto; nunca envía herramientas ni ejecuta propuestas."""

    def __init__(self, timeout_segundos: float = 120.0) -> None:
        if timeout_segundos <= 0:
            raise ValueError("timeout_segundos debe ser mayor que cero")
        self.timeout_segundos = timeout_segundos
        self._historial: list[dict[str, str]] = []

    def limpiar(self) -> None:
        """Borra el historial temporal de esta sesión."""
        self._historial.clear()

    def responder(self, texto: str) -> str:
        """Envía un turno al endpoint loopback y devuelve únicamente texto."""
        contenido = texto.strip()
        if not contenido:
            raise ErrorChatLaguna("El mensaje no puede estar vacio.")
        if len(contenido) > _MAX_CARACTERES_ENTRADA:
            raise ErrorChatLaguna(
                f"El mensaje supera el limite de {_MAX_CARACTERES_ENTRADA} caracteres."
            )

        turno_usuario = {"role": "user", "content": contenido}
        mensajes = [
            {"role": "system", "content": _PROMPT_SISTEMA},
            *self._historial,
            turno_usuario,
        ]
        cuerpo = json.dumps(
            {
                "model": _MODELO,
                "messages": mensajes,
                "stream": False,
                "keep_alive": "5m",
                "options": {
                    "temperature": 0.2,
                    "num_ctx": 4096,
                    "num_predict": 384,
                },
            },
            ensure_ascii=False,
        ).encode("utf-8")

        try:
            with closing(
                HTTPConnection(_HOST, _PUERTO, timeout=self.timeout_segundos)
            ) as conexion:
                conexion.request(
                    "POST",
                    _RUTA,
                    body=cuerpo,
                    headers={"Content-Type": "application/json"},
                )
                respuesta = conexion.getresponse()
                estado = respuesta.status
                datos_crudos = respuesta.read()
        except (HTTPException, OSError) as exc:
            raise ErrorChatLaguna(
                "No se pudo conectar con Ollama en 127.0.0.1:11434."
            ) from exc

        if estado != 200:
            raise ErrorChatLaguna(f"Ollama respondio con HTTP {estado}.")

        try:
            datos = json.loads(datos_crudos.decode("utf-8"))
        except (UnicodeDecodeError, JSONDecodeError) as exc:
            raise ErrorChatLaguna("Ollama devolvio una respuesta JSON invalida.") from exc

        if not isinstance(datos, dict) or not isinstance(datos.get("message"), dict):
            raise ErrorChatLaguna("Ollama devolvio una respuesta sin mensaje.")

        mensaje = datos["message"]
        if mensaje.get("tool_calls"):
            raise ErrorChatLaguna(
                "Ollama intento devolver herramientas; la respuesta se descarto."
            )
        respuesta_texto = mensaje.get("content")
        if not isinstance(respuesta_texto, str) or not respuesta_texto.strip():
            raise ErrorChatLaguna("Ollama devolvio una respuesta vacia.")

        self._historial.extend(
            [
                turno_usuario,
                {"role": "assistant", "content": respuesta_texto.strip()},
            ]
        )
        self._historial = self._historial[-_MAX_MENSAJES:]
        return respuesta_texto.strip()
