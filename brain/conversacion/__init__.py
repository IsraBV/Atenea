"""Cliente y configuración de LLM local de Atenea (llama-server / Qwen 35B).

El modelo solo produce texto. Nunca decide acciones, permisos ni confirmaciones:
eso sigue siendo del orquestador (D5/D13).
"""
from __future__ import annotations

from brain.conversacion.llm_local import (
    ClienteLLMLocal,
    ConfigLLM,
    ErrorLLM,
    ProveedorTexto,
    VozLocal,
    config_desde_entorno,
    crear_voz,
    validar_url,
)

__all__ = [
    "ClienteLLMLocal",
    "ConfigLLM",
    "ErrorLLM",
    "ProveedorTexto",
    "VozLocal",
    "config_desde_entorno",
    "crear_voz",
    "validar_url",
]
