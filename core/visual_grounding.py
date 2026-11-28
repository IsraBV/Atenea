"""Grounding de afirmaciones visuales: capturas viejas y correcciones del usuario.

Una captura es un dato del turno en que se tomó. Este módulo evita que el modelo
la repita como si estuviera viendo la pantalla en tiempo real y registra las
correcciones explícitas ("nunca abrí X") para que no vuelvan a aparecer.
"""
from __future__ import annotations

import re
from typing import Any

_RE_CORRECCION = re.compile(
    r"\b(?:no|nunca|jam[aá]s)\s+"
    r"(?:"
    r"(?:abri|abrí|abierto|jugu[eé]|jugue)\s+"
    r"|(?:estuve|estaba)\s+(?:en\s+|jugando\s+|abierto\s+)?"
    r"|(?:ten[ií]a|tuve|tengo)\s+abierto\s+"
    r")"
    r"(?P<cosa>[A-Za-zÁÉÍÓÚÑáéíóúñ0-9][\wÁÉÍÓÚÑáéíóúñ\-'.]{1,50}"
    r"(?:\s+[A-Za-zÁÉÍÓÚÑáéíóúñ0-9][\wÁÉÍÓÚÑáéíóúñ\-'.]{1,50}){0,4})",
    re.IGNORECASE,
)

_ARTICULOS = frozenset({"el", "la", "los", "las", "un", "una", "unos", "unas"})
_RESTO_FRASE = frozenset(
    {"todo", "toda", "todos", "todas", "ayer", "hoy", "pero", "sin", "porque", "cuando", "mientras", "de", "del"}
)

_RE_SEGUIMIENTO_CORTO = re.compile(
    r"^(?:¿)?\s*(?:que|qué|cual|cuál|como|cómo|eh|mm+|hmm+|eso|esto)"
    r"(?:\s+(?:es|era|lo|dices|dijiste|hablas|dijo|dije|pues|entonces|de|que|qué)){0,5}"
    r"\s*[.?!¡¿]*$",
    re.IGNORECASE,
)

_RE_AFIRMACION_VISUAL = re.compile(
    r"\b(?:veo|vi|viste|pantalla|monitores?|tienes\s+abierto|est[aá]s\s+en|"
    r"men[uú]|jugando|partida|se\s+ve|aparece)\b",
    re.IGNORECASE,
)

_INSTRUCCION_SIN_CAPTURA = (
    "[SIN CAPTURA EN VIVO EN ESTE TURNO]: no hay monitor compartido ni captura reciente autorizada. "
    "PROHIBIDO afirmar qué hay en la pantalla de Israel ahora (ni juegos, apps, ventanas ni vídeos), "
    "aunque el historial o un bloque '[ESTADO VISUAL EN TIEMPO REAL]' lo mencionen: eso es dato anterior. "
    "Si Israel preguntó qué ves, responde con naturalidad que no ve su escritorio en este momento y que puede "
    "poner un monitor en verde o pegarte una imagen. "
    "Esta prohibición aplica SOLO a afirmar el estado visual presente: no te impide usar tus skills ni describir una imagen que sí te pasó."
)

_INSTRUCCION_CON_IMAGEN_ADJUNTA = (
    "En este turno SÍ hay una imagen pegada/subida por Israel: puedes describir ESA IMAGEN, "
    "pero jamás presentarla como tu visión en vivo de su escritorio ni decir 'ahora tienes abierto...'."
)


def _limpiar_cosa(valor: str) -> str:
    t = str(valor or "").strip(" .!?¿¡,'\"")
    partes: list[str] = []
    for parte in t.split():
        baja = parte.lower()
        if baja in _RESTO_FRASE:
            break
        if baja in _ARTICULOS and not partes:
            continue
        partes.append(parte)
    return " ".join(partes).strip(" .!?¿¡,'\"")


def detectar_correccion_visual(texto: str) -> str | None:
    """Extrae el nombre del juego/app que Israel niega haber abierto."""
    for hallazgo in _RE_CORRECCION.finditer(str(texto or "")):
        cosa = _limpiar_cosa(hallazgo.group("cosa"))
        if len(cosa) >= 2:
            return cosa
    return None


def es_seguimiento_sin_captura(texto: str, ultimo_asistente: str = "") -> bool:
    """Detecta un '¿qué es lo que?' que apunta a una descripción visual anterior."""
    t = " ".join(str(texto or "").split())
    if not _RE_SEGUIMIENTO_CORTO.fullmatch(t):
        return False
    return bool(ultimo_asistente and _RE_AFIRMACION_VISUAL.search(ultimo_asistente))


def instruccion_sin_captura(*, con_imagen_adjunta: bool = False) -> str:
    texto = _INSTRUCCION_SIN_CAPTURA
    if con_imagen_adjunta:
        texto += "\n" + _INSTRUCCION_CON_IMAGEN_ADJUNTA
    return texto


def es_afirmacion_visual(texto: str) -> bool:
    """True si el texto afirma ver contenido de pantalla en presente."""
    return bool(_RE_AFIRMACION_VISUAL.search(str(texto or "")))


def respuesta_sin_captura() -> str:
    """Respuesta honesta y determinista cuando no hay evidencia visual autorizada."""
    return (
        "No veo tu escritorio en este momento: no hay ningún monitor compartido ni captura nueva autorizada. "
        "Si quieres que le eche un ojo, pon un monitor en verde en el panel de Visión o pégame una captura y la miro."
    )


def respuesta_correccion_visual(cosa: str) -> str:
    nombre = _limpiar_cosa(cosa).title()
    return (
        f"Tienes razón, perdón. No vuelvo a decir que tenías abierto {nombre}; "
        "esa descripción vino de una captura anterior y no era confiable. "
        "¿Quieres que mire de nuevo?"
    )


def respuesta_seguimiento_sin_captura() -> str:
    return (
        "Perdón, me quedé con una captura anterior y no debo decir qué hay en pantalla ahora. "
        "Si quieres que mire de nuevo, dime 'mira mi pantalla' y tomo una captura nueva."
    )


def historial_sin_reclamo(historial: list[dict[str, Any]], cosa: str) -> list[dict[str, Any]]:
    """Quita del prompt las respuestas que afirmaban lo que Israel corrigió."""
    nombre = _limpiar_cosa(cosa).lower()
    if not nombre:
        return list(historial)
    return [
        h for h in historial
        if not (
            str(h.get("role", "")).lower() == "assistant"
            and nombre in str(h.get("content", "")).lower()
            and _RE_AFIRMACION_VISUAL.search(str(h.get("content", "")))
        )
    ]


def marcar_historial_visual_antiguo(historial: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Etiqueta las descripciones visuales anteriores para que no se lean como live."""
    salida: list[dict[str, Any]] = []
    for h in historial:
        item = dict(h)
        contenido = str(item.get("content", ""))
        rol = str(item.get("role", "")).lower()
        es_visual = (
            rol == "assistant" and bool(_RE_AFIRMACION_VISUAL.search(contenido))
        ) or (
            rol == "user"
            and ("[ESTADO VISUAL" in contenido or ("DESCRIPCI" in contenido and "VISUAL" in contenido))
        )
        if es_visual and not contenido.startswith("[CAPTURA ANTERIOR"):
            item["content"] = "[CAPTURA ANTERIOR - NO ES ESTADO ACTUAL] " + contenido
        salida.append(item)
    return salida


__all__ = [
    "detectar_correccion_visual",
    "es_afirmacion_visual",
    "es_seguimiento_sin_captura",
    "historial_sin_reclamo",
    "instruccion_sin_captura",
    "marcar_historial_visual_antiguo",
    "respuesta_correccion_visual",
    "respuesta_seguimiento_sin_captura",
    "respuesta_sin_captura",
]
