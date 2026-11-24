"""Respuestas conversacionales: plantillas eliminadas.

La conversación debe venir de Gemma/local LLM. Este módulo se conserva solo
como stub compatible para imports antiguos; no contiene plantillas de charla.
"""
from __future__ import annotations

from brain.persona.tono import EstadoTono


def normalizar_texto(texto: str) -> str:
    return " ".join((texto or "").lower().split())


def categoria_de(texto: str) -> str:
    _ = texto
    return "charla"


def es_tecnico(texto: str) -> bool:
    _ = texto
    return False


def detectar_seguimiento(texto: str) -> bool:
    _ = texto
    return False


def categoria_para(texto: str, anterior: str = "", seguimiento: bool = False) -> str:
    _ = (texto, anterior, seguimiento)
    return "charla"


def responder(
    texto: str,
    tono: EstadoTono | str = EstadoTono.ALTIVA,
    *,
    anterior: str = "",
    evitar: tuple[str, ...] = (),
    app: str = "",
) -> str:
    _ = (texto, tono, anterior, evitar, app)
    return ""
