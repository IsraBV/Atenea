"""Respuestas sociales breves con un system prompt compacto.

El prompt conversacional completo de Qwen es deliberadamente muy rico (identidad,
visión, orbe, tareas, stream...). Para frases sociales cortas —un saludo, una
felicitación, un "gracias"— casi todo ese contexto es peso muerto: se paga en
prompt eval antes de escribir la primera palabra.

Este módulo no cambia el modelo, el GGUF ni el ``reasoning``. Solo decides
cuándo una frase es inequívocamente charla breve y entrega un system prompt
mucho más corto al mismo cliente local.
"""
from __future__ import annotations

import re
from typing import Any

# No debe dispararse con tareas, código, visión, multimedia ni proyectos.
_EXCLUIR = re.compile(
    r"\b(?:"
    r"pantalla|monitores?|escritorio|imagen|imágenes|captura|foto|video|vídeo|"
    r"c[oó]digo|programa|script|guion|guión|speaking|presentaci[oó]n|tarea|"
    r"redacta|redactar|escribe|escribir|explica|explicame|explícame|investiga|"
    r"busca|buscar|abre|abrir|cierra|cerrar|reproduce|reproducir|pausa|pausar|"
    r"siguiente|anterior|volumen|spotify|discord|obs|terminal|comando|archivo|"
    r"pestana|pestaña|carpeta|proyecto|settings|config|permiso|token"
    r")\b",
    re.IGNORECASE,
)

_SOCIAL = re.compile(
    r"(?:"
    r"^(?:hola|buenas|buen\s+d[ií]a|buenos\s+d[ií]as|buenas\s+noches|"
    r"qu[eé]\s+tal|que\s+tal|c[oó]mo\s+est[aá]s|como\s+estas|"
    r"qu[eé]\s+onda|que\s+onda)[.!?\s]*$"
    r"|\b(?:felicita|felicitar|felicidades|feliz\s+cumplea[nñ]os|cumplea[nñ]os|"
    r"saluda|saludar|agradece|agradecer|gracias|te\s+quiero|te\s+admiro|"
    r"qu[eé]\s+gusto|que\s+gusto|qu[eé]\s+bueno|que\s+bueno|"
    r"qu[eé]\s+bonito|que\s+bonito|bienvenid[ao])\b"
    r")",
    re.IGNORECASE,
)

_LONGITUD_MAX = 180


def es_charla_rapida(texto: Any) -> bool:
    """True solo para charla social breve que no necesita contexto pesado."""
    limpio = str(texto or "").strip()
    if not limpio or len(limpio) > _LONGITUD_MAX:
        return False
    if _EXCLUIR.search(limpio):
        return False
    return bool(_SOCIAL.search(limpio))


def sistema_charla_rapida(*, origen_voz: bool, conversacion_actual: str = "") -> str:
    """System prompt corto, suficiente para sonar como Atenea sin 4k tokens."""
    partes = [
        "Eres Atenea, asistente local de Israel. Hablas español de México en femenino, "
        "cerca, natural, con carácter y humor ligero. Nada de tono de robot ni clichés "
        "de atención al cliente.",
        "En charla breve responde en una o dos oraciones, sin listas ni rodeos y sin "
        "cerrar con preguntas de relleno.",
    ]
    if origen_voz:
        partes.append(
            "Estás respondiendo por voz en tiempo real: sé ultra concisa, menos de "
            "30 palabras. La entrada viene de STT y puede traer errores; interpreta "
            "la intención probable."
        )
    if conversacion_actual:
        partes.append(
            "Contexto inmediato (solo para dar continuidad, no para inventar): "
            + str(conversacion_actual)[:400]
        )
    partes.append(
        "No inventes fechas, lugares ni recuerdos que no estén confirmados; si no "
        "sabes algo, dilo con naturalidad. No menciones URLs. La barra 'ATENEA' de "
        "pantalla eres tú; Israel es Israel."
    )
    partes.append(
        "Opcional: si quieres marcar tono u orbe, escribe al inicio una marca invisible "
        "[emocion: ...] o [orbe: <emocion>, <segundos>]; el sistema la elimina antes "
        "de mostrarla o leerla. No hables de la marca ni la leas en voz alta."
    )
    return "\n\n".join(partes)


def mensajes_charla_rapida(
    texto: str,
    historial: list[dict[str, Any]] | None,
    *,
    origen_voz: bool,
    conversacion_actual: str = "",
    max_historial: int = 3,
) -> list[dict[str, str]]:
    """System corto + los últimos mensajes + el turno actual."""
    recientes = [
        {
            "role": str(h.get("role") or h.get("rol") or "user"),
            "content": str(h.get("content") or h.get("texto") or ""),
        }
        for h in (historial or [])
        if str(h.get("content") or h.get("texto") or "").strip()
    ][-max(0, int(max_historial)):]
    return [
        {"role": "system", "content": sistema_charla_rapida(
            origen_voz=origen_voz, conversacion_actual=conversacion_actual
        )},
        *recientes,
        {"role": "user", "content": str(texto or "")[:1000]},
    ]
