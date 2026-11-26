"""Paleta emocional ampliada y estado del Orbe de Atenea (100 % local).

Fuente unica de verdad para los colores que Atenea puede poner en su esfera.
No lanza procesos, no toca la GPU y no escribe archivos: solo guarda en memoria
que color esta fijado y hasta cuando, para que el panel web lo aplique y pueda
mostrar cuantos segundos faltan.

Un color fijado por orden de Israel manda sobre la emocion automatica mientras
este vigente. Al vencer el tiempo, el orbe vuelve a reaccionar solo.
"""
from __future__ import annotations

import math
import re
import time
import unicodedata
from typing import Any

# Estado actual -> color, etiqueta visible y descripcion en español para la voz.
PALETA_ORBE: dict[str, dict[str, str]] = {
    "serena": {"color": "#00e5ff", "etiqueta": "Serena", "descripcion": "cian y púrpura"},
    "pensativa": {"color": "#ec4899", "etiqueta": "Pensativa", "descripcion": "magenta"},
    "alegre": {"color": "#fbbf24", "etiqueta": "Entusiasta", "descripcion": "oro"},
    "triste": {"color": "#60a5fa", "etiqueta": "Melancólica", "descripcion": "azul"},
    "enojada": {"color": "#ff1744", "etiqueta": "Firme", "descripcion": "rojo"},
    "sorpresa": {"color": "#22d3ee", "etiqueta": "Sorprendida", "descripcion": "cian eléctrico"},
    "curiosa": {"color": "#34d399", "etiqueta": "Curiosa", "descripcion": "verde esmeralda"},
    "orgullosa": {"color": "#a78bfa", "etiqueta": "Orgullosa", "descripcion": "violeta"},
    "tierna": {"color": "#fb7185", "etiqueta": "Tierna", "descripcion": "rosa"},
    "nerviosa": {"color": "#fb923c", "etiqueta": "Nerviosa", "descripcion": "naranja"},
}

# Palabras que Israel puede decir en voz o chat. Se ordenan por longitud para
# que "cian eléctrico" gane a "cian" y "violeta" no se confunda con "morado".
_ALIAS_COLOR: dict[str, str] = {
    "rojo": "enojada", "roja": "enojada", "carmesi": "enojada", "rubi": "enojada",
    "escarlata": "enojada", "firme": "enojada", "enojada": "enojada", "alerta": "enojada",
    "azul": "triste", "azul marino": "triste", "melancolica": "triste", "melancólica": "triste",
    "triste": "triste", "luto": "triste",
    "oro": "alegre", "dorado": "alegre", "amarillo": "alegre", "ambar": "alegre",
    "alegre": "alegre", "entusiasta": "alegre", "feliz": "alegre",
    "magenta": "pensativa", "fucsia": "pensativa", "morado": "pensativa",
    "pensativa": "pensativa", "duda": "pensativa",
    "cian": "serena", "turquesa": "serena", "serena": "serena", "neutro": "serena",
    "electrico": "sorpresa", "sorpresa": "sorpresa", "asombro": "sorpresa",
    "verde": "curiosa", "esmeralda": "curiosa", "curiosa": "curiosa",
    "violeta": "orgullosa", "lila": "orgullosa", "orgullosa": "orgullosa",
    "rosa": "tierna", "tierna": "tierna", "cariñosa": "tierna",
    "naranja": "nerviosa", "nerviosa": "nerviosa", "ansiosa": "nerviosa",
}
_ALIAS_ORDENADOS = tuple(sorted(_ALIAS_COLOR, key=len, reverse=True))

# Segundos por defecto cuando Atenea cambia sola (no por orden explicita).
_DURACION_DEFECTO = {"serena": 0, "pensativa": 10}
_DURACION_GENERAL = 12
_MAX_SEGUNDOS = 600

# Tiempo que una reaccion automatica se muestra antes de volver a serena.
_DURACION_REACCION = 8.5

# Marca invisible con la que Atenea elige su propio color: [orbe: curiosa, 30].
_MARCA_ORBE = re.compile(
    r"\[orbe:\s*([A-Za-zÁÉÍÓÚáéíóúÑñ]+)\s*(?:[,;]\s*(\d{1,3}))?\]",
    re.IGNORECASE,
)

_estado: dict[str, Any] = {"emocion": "", "inicio": 0.0, "segundos": 0}
# Ultima emocion automatica, para que el panel la vea aunque el mensaje haya
# llegado por el overlay en vez de por el chat del panel.
_reaccion: dict[str, Any] = {"emocion": "serena", "inicio": 0.0}
_version = 0


def _sin_acentos(texto: str) -> str:
    return "".join(
        c
        for c in unicodedata.normalize("NFKD", str(texto or "").strip().lower())
        if not unicodedata.combining(c)
    )


def resolver_emocion(valor: str) -> str:
    """Convierte un nombre de color, emocion o etiqueta en una clave de paleta.

    Devuelve '' si no corresponde a ningun color conocido (nunca adivina).
    """
    t = _sin_acentos(valor)
    if not t:
        return ""
    if t.startswith("automatico") or t.startswith("auto"):
        return "automatico"
    if t in PALETA_ORBE:
        return t
    # La etiqueta puede venir como "#22d3ee" o "color cian electrico".
    for clave, info in PALETA_ORBE.items():
        if t == info["color"].lower() or t == info["etiqueta"].lower():
            return clave
    for alias in _ALIAS_ORDENADOS:
        if re.search(rf"\b{re.escape(_sin_acentos(alias))}\b", t):
            return _ALIAS_COLOR[alias]
    return ""


def emocion_en_texto(texto: str) -> str:
    """Color/emocion mencionado en una frase.

    Se recorren los alias de mas largos a cortos: asi "cian electrico" gana a
    "cian" y "azul marino" no se pierde dentro de "azul". Un color compuesto
    manda sobre el simple aunque aparezca despues.
    """
    t = _sin_acentos(texto)
    for alias in _ALIAS_ORDENADOS:
        if re.search(rf"\b{re.escape(_sin_acentos(alias))}\b", t):
            return _ALIAS_COLOR[alias]
    return ""


def duracion_en_texto(texto: str) -> int:
    """Extrae '30 segundos', '45 s', '2 minutos', etc. Devuelve 0 si no hay."""
    t = _sin_acentos(texto)
    m = re.search(r"\b(?:durante|por|dura|deja(?:r)?|fija(?:r)?)?\s*(\d{1,6})\s*(min|minuto|minutos|s|seg|segs|segundo|segundos)\b", t)
    if not m:
        return 0
    cantidad = int(m.group(1))
    return min(_MAX_SEGUNDOS, max(1, cantidad * 60 if m.group(2).startswith("min") else cantidad))


def duracion_por_defecto(emocion: str) -> int:
    return _DURACION_DEFECTO.get(emocion, _DURACION_GENERAL if emocion else 0)


def informacion(emocion: str) -> dict[str, Any]:
    clave = resolver_emocion(emocion)
    datos = PALETA_ORBE.get(clave)
    if not datos:
        return {}
    return {"emocion": clave, **datos}


def fijar(emocion: str, segundos: int = 0) -> dict[str, Any]:
    """Fija un color de la paleta durante N segundos."""
    clave = resolver_emocion(emocion)
    if clave not in PALETA_ORBE:
        raise ValueError(f"color de orbe desconocido: {emocion!r}")
    dur = int(segundos or 0)
    if dur < 1:
        dur = duracion_por_defecto(clave)
    dur = min(_MAX_SEGUNDOS, max(1, dur))
    global _estado, _version
    _estado = {"emocion": clave, "inicio": time.time(), "segundos": dur}
    _version += 1
    return informacion(clave) | {"segundos": dur}


def limpiar() -> None:
    """Vuelve al modo automatico: el orbe reacciona segun la emocion del momento."""
    global _estado, _reaccion, _version
    _estado = {"emocion": "", "inicio": 0.0, "segundos": 0}
    _reaccion = {"emocion": "serena", "inicio": time.time()}
    _version += 1


def aplicar_marca_orbe(texto: str) -> dict[str, Any] | None:
    """Ejecuta la marca [orbe: emocion, segundos] que Atenea escribió sola.

    Si no hay marca o el color no existe, no hace nada: nunca adivina. La
    duración por defecto es la de la paleta (12 s, 10 s si es pensativa).
    """
    m = _MARCA_ORBE.search(str(texto or ""))
    if not m:
        return None
    clave = resolver_emocion(m.group(1))
    if not clave or clave == "automatico":
        return None
    segundos = int(m.group(2)) if m.group(2) else duracion_por_defecto(clave)
    return fijar(clave, segundos)


# Cues de primera persona: Atenea habla de SU esfera, no del color de Israel ni
# de una pregunta. Sin este filtro, "me gustó el color rojo de tu esfera" sería
# confundido con un cambio de color.
_DECLARACION_ORBE = re.compile(
    r"\b(?:me puse|me pongo|me pondre|me quede|me quedo|cambio mi (?:orbe|esfera|color)"
    r"|puse mi (?:orbe|esfera)|mi (?:orbe|esfera) (?:esta|es|se puso)|estoy de color)\b"
)


def aplicar_declaracion_orbe(texto: str) -> dict[str, Any] | None:
    """Detecta que Atenea dijo en texto natural que cambió su propio color.

    Ej.: «me entró nostalgia y me puse azul marino por 30 segundos». No adivina:
    exige un verbo en primera persona referido a su orbe y un color de la
    paleta en la misma frase. Si no dice duración, usa la de la paleta.
    """
    t = _sin_acentos(texto)
    m = _DECLARACION_ORBE.search(t)
    if not m:
        return None
    # "No me puse rojo" no es un cambio.
    if t[max(0, m.start() - 4):m.start()].strip().endswith("no"):
        return None
    frase = re.split(r"[.!?\n]", t[m.end(): m.end() + 32], maxsplit=1)[0]
    clave = emocion_en_texto(frase)
    if not clave or clave == "automatico":
        return None
    segundos = duracion_en_texto(frase) or duracion_por_defecto(clave)
    return fijar(clave, segundos)


def registrar_reaccion(emocion: str) -> None:
    """Publica la emocion de una respuesta aunque venga del overlay por voz.

    No pisa un color fijado por orden explicita: mientras ese color este
    vigente, el panel debe seguir viéndolo.
    """
    global _reaccion, _version
    if estado_vigente() is not None:
        return
    clave = resolver_emocion(emocion) or "serena"
    _reaccion = {"emocion": clave, "inicio": time.time()}
    _version += 1


def estado_para_panel() -> dict[str, Any]:
    """Estado completo que el panel consulta para pintar el orbe.

    Incluye una version monotona: el panel solo repinta cuando cambia, para
    no pelear con sus propios estados transitorios (escuchando/generando).
    """
    global _reaccion, _version
    vigente = estado_vigente()
    if vigente is not None:
        return {
            "emocion": vigente["emocion"],
            "color": vigente["color"],
            "etiqueta": vigente["etiqueta"],
            "duracion": vigente["segundos"],
            "fijado": True,
            "version": _version,
        }
    ahora = time.time()
    if ahora - _reaccion["inicio"] > _DURACION_REACCION:
        if _reaccion["emocion"] != "serena":
            _reaccion = {"emocion": "serena", "inicio": ahora}
            _version += 1
        reaccion = "serena"
    else:
        reaccion = _reaccion["emocion"]
    info = informacion(reaccion) or informacion("serena")
    return {
        "emocion": info["emocion"],
        "color": info["color"],
        "etiqueta": info["etiqueta"],
        "duracion": 0,
        "fijado": False,
        "version": _version,
    }


def estado_vigente() -> dict[str, Any] | None:
    """Color fijado y segundos restantes, o None si ya vencio / no hay."""
    global _estado
    if not _estado.get("emocion"):
        return None
    restante = _estado["inicio"] + _estado["segundos"] - time.time()
    if restante <= 0:
        limpiar()
        return None
    return informacion(_estado["emocion"]) | {
        "segundos": int(math.ceil(restante)),
        "segundos_totales": _estado["segundos"],
    }


def resolver_respuesta(texto: str) -> tuple[str, int]:
    """Emocion y duracion que el panel debe aplicar a una respuesta.

    Un color fijado gana mientras este vigente. Si no hay, se clasifica el
    texto y se usa una duracion corta por defecto.
    """
    vigente = estado_vigente()
    if vigente:
        return vigente["emocion"], vigente["segundos"]
    try:
        from api.local_server import detectar_emocion_texto

        emocion = detectar_emocion_texto(texto)
    except Exception:
        emocion = "serena"
    registrar_reaccion(emocion)
    # Reaccion automatica: el panel aplica su retorno corto de siempre (8,5 s)
    # y sigue pudiendo mostrar "Escuchando". Solo un color FIJADO por orden
    # explicita bloquea los estados transitorios y lleva duracion.
    return emocion, 0
