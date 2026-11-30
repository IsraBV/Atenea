"""Deteccion determinista de pedidos que necesitan el bucle agente de Atenea.

Este modulo existia como hueco: las herramientas de autorreparacion y de skills
viven en ``core.tool_registry`` y solo se entregan a ``decidir_paso_agente``,
pero el flujo normal de ``/chat`` nunca llegaba ahi. Aqui se decide, sin LLM y
sin efectos secundarios, cuando un mensaje debe desviarse al agente antes de
caer en la respuesta conversacional.

No ejecuta nada: solo clasifica y sugiere un archivo de código para empezar el
diagnostico. La autoridad de ejecucion sigue siendo el Orquestador.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

# Objeto sobre el que puede trabajar el agente. Sin uno de estos tokens no se
# secuestra una charla normal ni un control multimedia.
_OBJETO = re.compile(
    r"(?:"
    r"autorepara(?:r|cion|ci[oó]n|do)?|autorrepara(?:r|cion|ci[oó]n|do)?|"
    r"autoarreglado|modo\s+seguro|"
    r"c[oó]digo|codigo|\.py\b|"
    r"skills?|repositorio|github\.com|gitlab\.com|"
    r"visor|modelo\s*3d|\.glb\b|"
    r"app\s+de\s+atenea|atenea|"
    r"falla|fallas|fallo|error|bug"
    r")",
    re.IGNORECASE,
)

# Accion de diagnostico o mejora. El objeto solo no basta: "mi app de Atenea
# suena bien" no debe abrir el agente.
_ACCION = re.compile(
    r"(?:"
    r"analiza(?:r|me)?|analisis|an[aá]lisis|"
    r"checa(?:r|me)?|revisa(?:r|me)?|inspecciona(?:r)?|diagnostica(?:r)?|"
    r"diagn[oó]stico|averigua(?:r)?|"
    r"repara(?:r|me)?|arregla(?:r|me)?|mejora(?:r)?|"
    r"busca\s+(?:el\s+)?error|por\s+qu[eé]\s+falla|no\s+funciona"
    r")",
    re.IGNORECASE,
)

# Frases que siempre se atienden en su ruta propia y no deben pasar por agente.
_EXCLUIR = re.compile(
    r"(?:"
    r"^\s*(?:hola|buenos|buenas|qu[eé]\s+tal|c[oó]mo\s+est[aá]s|gracias)\b"
    r"|(?:sube|baja|pausa|reanuda|silencia|play|spotify|m[uú]sica)\b"
    r"|(?:pantalla|monitor|escritorio|en\s+vivo)"
    r")",
    re.IGNORECASE,
)


def _normalizar(texto: Any) -> str:
    bruto = str(texto or "")
    return "".join(
        c for c in unicodedata.normalize("NFD", bruto) if not unicodedata.combining(c)
    ).lower()


def requiere_agente(
    texto: Any,
    *,
    imagenes: bool = False,
    es_chat_seguidores: bool = False,
    correccion_visual: bool = False,
    seguimiento_visual: bool = False,
    es_consulta_pantalla: bool = False,
) -> bool:
    """Indica si el mensaje pide diagnostico/codigo/skills de la propia Atenea."""
    t = _normalizar(texto).strip()
    if not t or len(t) > 1500:
        return False
    if (
        imagenes
        or es_chat_seguidores
        or correccion_visual
        or seguimiento_visual
        or es_consulta_pantalla
    ):
        return False
    if _EXCLUIR.search(t):
        return False
    return bool(_OBJETO.search(t) and _ACCION.search(t))


_EVASIVA = re.compile(
    r"(?:"
    r"p[aá]same\s+el\s+c[oó]digo|comp[aá]rtelo|comp[aá]rtemelo|"
    r"no\s+tengo\s+acceso|sin\s+acceso|no\s+puedo\s+(?:ver|leer|acceder)|"
    r"no\s+tengo\s+(?:los\s+)?archivos"
    r")",
    re.IGNORECASE,
)


def es_evasiva(respuesta: Any) -> bool:
    """Detecta la respuesta tipica de un LLM sin herramientas."""
    return bool(_EVASIVA.search(_normalizar(respuesta)))


def ruta_sugerida(texto: Any) -> str:
    """Devuelve el archivo mas probable para empezar a leer, solo como pista."""
    t = _normalizar(texto)
    if any(k in t for k in ("volumen", "voz", "overlay", "tts", "audio")):
        return "app/voz/overlay_local.py"
    if any(k in t for k in ("qwen", "prompt", "regla", "clasifica", "conversacion")):
        return "brain/qwen.py"
    if any(k in t for k in ("skill", "repositorio", "github", "gitlab", "visor")):
        return "core/skill_router.py"
    if any(k in t for k in ("autorepara", "autoarregla", "modo seguro", "integridad")):
        return "core/autoreparacion.py"
    return "api/local_server.py"
