"""Alias de compatibilidad hacia atrás: redirige a brain.qwen.

Atenea opera 100% con Qwen 3.6 35B-A3B local en llama-server (CPU-MoE en 64GB RAM).
Toda la lógica y definiciones residen en ``brain.qwen``.
"""
from __future__ import annotations

from brain.qwen import (
    _CATALOGO,
    _JSON_RE,
    _SISTEMA,
    _SISTEMA_CONVERSA,
    CerebroGemma,
    CerebroQwen,
    _extraer_json,
    _limpiar_canales_gemma,
    _limpiar_canales_qwen,
    crear_cerebro_gemma,
    crear_cerebro_qwen,
)

__all__ = [
    "_CATALOGO",
    "_JSON_RE",
    "_SISTEMA",
    "_SISTEMA_CONVERSA",
    "CerebroGemma",
    "CerebroQwen",
    "_extraer_json",
    "_limpiar_canales_gemma",
    "_limpiar_canales_qwen",
    "crear_cerebro_gemma",
    "crear_cerebro_qwen",
]
