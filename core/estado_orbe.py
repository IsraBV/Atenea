"""Paleta emocional ampliada y estado del Orbe de Atenea (100 % local).

Fuente unica de verdad para los colores que Atenea puede poner en su esfera.
No lanza procesos, no toca la GPU y no escribe archivos: solo guarda en memoria
que color esta fijado y hasta cuando, para que el panel web lo aplique y pueda
mostrar cuantos segundos faltan.

Un color fijado por orden de Israel manda sobre la emocion automatica mientras
este vigente. Al vencer el tiempo, el orbe vuelve a reaccionar solo.
"""
from __future__ import annotations

import functools
import math
import random
import re
import threading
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

# Deriva autonoma ("aburrida"): movimiento libre tipo puntero, nunca a puntos fijos.
_DERIVA_INACTIVIDAD = 2.5          # segundos sin orden del usuario para empezar a vagar
_DERIVA_MARGEN = 0.06              # no se pega a los bordes de la pantalla
_DERIVA_VEL = 0.030                # fraccion de pantalla por segundo
_DERIVA_VEL_MIN = 0.012
_DERIVA_VEL_MAX = 0.048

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

# FastAPI atiende los GET en hilos del pool: panel, OBS y overlay consultan a la
# vez. Un RLock evita perder incrementos de version_pos al derivar.
_lock_estado = threading.RLock()


def _sincronizado(fn: Any) -> Any:
    @functools.wraps(fn)
    def _envuelto(*args: Any, **kwargs: Any) -> Any:
        with _lock_estado:
            return fn(*args, **kwargs)

    return _envuelto


POSICIONES_ORBE: dict[str, dict[str, Any]] = {
    "arriba_izquierda": {"x": 0.0, "y": 0.0, "etiqueta": "arriba a la izquierda"},
    "arriba_centro": {"x": 0.5, "y": 0.0, "etiqueta": "arriba al centro"},
    "arriba_derecha": {"x": 1.0, "y": 0.0, "etiqueta": "arriba a la derecha"},
    "centro_izquierda": {"x": 0.0, "y": 0.5, "etiqueta": "a la izquierda"},
    "centro": {"x": 0.5, "y": 0.5, "etiqueta": "al centro"},
    "centro_derecha": {"x": 1.0, "y": 0.5, "etiqueta": "a la derecha"},
    "abajo_izquierda": {"x": 0.0, "y": 1.0, "etiqueta": "abajo a la izquierda"},
    "abajo_centro": {"x": 0.5, "y": 1.0, "etiqueta": "abajo al centro"},
    "abajo_derecha": {"x": 1.0, "y": 1.0, "etiqueta": "abajo a la derecha"},
}
TAMANOS_ORBE: dict[str, int] = {
    "pequena": 92,
    "mediana": 144,
    "grande": 210,
    "gigante": 280,
}
_esfera: dict[str, Any] = {
    "flotante": False,
    "posicion": "abajo_derecha",
    "tamano": 144,
    "x_rel": None,
    "y_rel": None,
    "version_pos": 0,
    "stream_activo": False,
    "deriva": False,
    "deriva_automatica": False,
    "vel_x": 0.0,
    "vel_y": 0.0,
    "ultima_interaccion": time.time(),
    "ultimo_tick_deriva": time.time(),
    "proximo_cambio_vel": 0.0,
}

_MARCA_ORBE_POS = re.compile(r"\[orbe_(?:pos|mover):\s*([^\]]+)\]", re.IGNORECASE)
_MARCA_ORBE_COORDS = re.compile(
    r"^\s*(-?\d+(?:\.\d+)?)\s*(%?)\s*[,;/]\s*(-?\d+(?:\.\d+)?)\s*(%?)\s*$"
)
_MARCA_ORBE_TAM = re.compile(r"\[orbe_tamano:\s*([^\]]+)\]", re.IGNORECASE)
_MARCA_ORBE_ESFERA = re.compile(r"\[orbe_esfera:\s*([^\]]+)\]", re.IGNORECASE)
_MARCA_ORBE_DERIVA = re.compile(
    r"\[orbe_deriva:\s*(activar|iniciar|on|si|detener|parar|desactivar|off|no)\s*\]",
    re.IGNORECASE,
)
_DECLARACION_ESFERA = re.compile(
    r"\b(?:"
    r"(?:me\s+(?:muevo|movi|paso|pase|voy|fui|acomodo|acomode|coloco|coloque|pongo|puse|quedo|quede))"
    r"|(?:(?:la|el)\s+(?:saque|saco|puse|pongo|movi|muevo|deje|dejo|pase|paso|lleve|llevo|mande|mando|coloque|coloco|guarde|guardo|oculte|oculto|escondi|escondo))"
    r"|(?:(?:muevo|movi|pongo|puse|llevo|lleve|paso|pase|saco|saque|guardo|guarde|oculto|oculte|escondo|escondi|dejo|deje|coloco|coloque)\s+mi\s+(?:orbe|esfera))"
    r")\b"
)
_VERBO_ESFERA_AMBIGUO = re.compile(
    r"^(?:me\s+(?:pongo|puse|quedo|quede)|(?:la|el)\s+(?:pongo|puse|dejo|deje)|(?:pongo|puse|dejo|deje)\s+mi\s+(?:orbe|esfera))$"
)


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
    r"\b(?:me puse|me pongo|me pondre|me quede|me quedo|cambi[eo] mi (?:orbe|esfera|esferita|color)"
    r"|puse mi (?:orbe|esfera|esferita)|mi (?:orbe|esfera|esferita) (?:esta|es|se puso)|estoy de color)\b"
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


@_sincronizado
def estado_para_panel() -> dict[str, Any]:
    """Estado completo que el panel consulta para pintar el orbe.

    Incluye una version monotona: el panel solo repinta cuando cambia, para
    no pelear con sus propios estados transitorios (escuchando/generando).
    """
    global _reaccion, _version
    vigente = estado_vigente()
    datos_esfera = {
        "flotante": bool(_esfera["flotante"]),
        "posicion": str(_esfera["posicion"]),
        "tamano": int(_esfera["tamano"]),
        "x_rel": _esfera["x_rel"],
        "y_rel": _esfera["y_rel"],
        "version_pos": int(_esfera["version_pos"]),
        "stream_activo": bool(_esfera.get("stream_activo", False)),
        "deriva": bool(_esfera.get("deriva", False)),
    }
    if vigente is not None:
        return {
            "emocion": vigente["emocion"],
            "color": vigente["color"],
            "etiqueta": vigente["etiqueta"],
            "duracion": vigente["segundos"],
            "fijado": True,
            "version": _version,
            **datos_esfera,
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
        **datos_esfera,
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


_ALIAS_POS_ALEATORIA = {
    "aleatoria",
    "aleatorio",
    "random",
    "azar",
    "al_azar",
    "donde_quieras",
    "donde_tu_quieras",
    "cualquiera",
    "otro_lado",
    "otro_lugar",
    "por_ahi",
}


def _elegir_posicion_distinta() -> str:
    actual = str(_esfera.get("posicion") or "")
    candidatas = [k for k in POSICIONES_ORBE if k != actual]
    if not candidatas:
        candidatas = list(POSICIONES_ORBE)
    return random.choice(candidatas)


def resolver_posicion(valor: str) -> str:
    """Normaliza una posición de pantalla para la esfera flotante."""
    t = _sin_acentos(valor).replace("-", "_").replace(" ", "_")
    if not t:
        return ""
    if t in _ALIAS_POS_ALEATORIA:
        return "aleatoria"
    if t in POSICIONES_ORBE:
        return t
    return posicion_en_texto(t)


def posicion_en_texto(texto: str) -> str:
    """Extrae una posición en pantalla desde lenguaje natural."""
    t = _sin_acentos(texto).replace("_", " ")
    if not t:
        return ""
    if re.search(r"\b(arriba|superior|tope)\b", t):
        vert = "arriba"
    elif re.search(r"\b(abajo|inferior|fondo)\b", t):
        vert = "abajo"
    else:
        vert = ""

    if re.search(r"\b(izquierda|izq)\b", t):
        horiz = "izquierda"
    elif re.search(r"\b(derecha|der)\b", t):
        horiz = "derecha"
    elif re.search(r"\b(centro|centrada|centrado|medio)\b", t):
        horiz = "centro"
    else:
        horiz = ""

    if vert and horiz:
        return f"{vert}_{horiz}"
    if vert:
        return f"{vert}_centro"
    if horiz == "centro":
        return "centro"
    if horiz in ("izquierda", "derecha"):
        if "esquina" in t:
            return f"abajo_{horiz}"
        return f"centro_{horiz}"
    return ""


def resolver_tamano(valor: Any) -> int:
    """Convierte nombre ('pequeña', 'grande') o píxeles a 72..320 px."""
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        n = int(valor)
        return max(72, min(320, n)) if n > 0 else 0
    t = _sin_acentos(str(valor or ""))
    if not t:
        return 0
    if t.isdigit():
        n = int(t)
        return max(72, min(320, n)) if n > 0 else 0
    return tamano_en_texto(t)


def tamano_en_texto(texto: str) -> int:
    """Extrae tamaño de esfera desde una frase en español."""
    t = _sin_acentos(texto)
    if not t:
        return 0
    if re.search(r"\b(gigante|enorme|maxima|maximo)\b", t):
        return TAMANOS_ORBE["gigante"]
    if re.search(r"\b(grande|agrandar|agranda)\b", t):
        return TAMANOS_ORBE["grande"]
    if re.search(r"\b(mediana|mediano|normal|medio)\b", t):
        return TAMANOS_ORBE["mediana"]
    if re.search(r"\b(pequena|pequeno|chica|chico|chiquita|mini|achica)\b", t):
        return TAMANOS_ORBE["pequena"]
    m = re.search(r"\b(\d{2,3})\s*(?:px|pixeles|puntos)\b", t)
    if m:
        return max(72, min(320, int(m.group(1))))
    return 0


@_sincronizado
def mover_esfera(
    posicion: str = "",
    *,
    x_rel: float | None = None,
    y_rel: float | None = None,
    flotante: bool | None = None,
    tamano: Any = None,
) -> dict[str, Any]:
    """Actualiza posición, tamaño o visibilidad de la esfera flotante."""
    global _version
    registrar_interaccion_orbe()
    cambio = False
    pos_res = resolver_posicion(posicion) if posicion else ""
    if pos_res == "aleatoria":
        pos_res = _elegir_posicion_distinta()
    if pos_res in POSICIONES_ORBE:
        _esfera["posicion"] = pos_res
        _esfera["x_rel"] = None
        _esfera["y_rel"] = None
        if flotante is None:
            _esfera["flotante"] = True
        cambio = True
    elif x_rel is not None and y_rel is not None:
        _esfera["x_rel"] = max(0.0, min(1.0, float(x_rel)))
        _esfera["y_rel"] = max(0.0, min(1.0, float(y_rel)))
        _esfera["posicion"] = "libre"
        if flotante is None:
            _esfera["flotante"] = True
        cambio = True

    tam_px = resolver_tamano(tamano) if tamano not in (None, "", 0) else 0
    if tam_px > 0:
        _esfera["tamano"] = tam_px
        if flotante is None:
            _esfera["flotante"] = True
        cambio = True

    if flotante is not None:
        _esfera["flotante"] = bool(flotante)
        cambio = True

    if cambio:
        _esfera["version_pos"] = int(_esfera["version_pos"]) + 1
        _version += 1

    return {
        "flotante": bool(_esfera["flotante"]),
        "posicion": str(_esfera["posicion"]),
        "tamano": int(_esfera["tamano"]),
        "x_rel": _esfera["x_rel"],
        "y_rel": _esfera["y_rel"],
        "version_pos": int(_esfera["version_pos"]),
    }


@_sincronizado
def obtener_coords_actuales() -> tuple[float, float]:
    """Devuelve las coordenadas relativas actuales (x_rel, y_rel) entre 0.0 y 1.0."""
    xr = _esfera.get("x_rel")
    yr = _esfera.get("y_rel")
    if xr is not None and yr is not None:
        try:
            return float(xr), float(yr)
        except Exception:
            pass
    pos = str(_esfera.get("posicion") or "abajo_derecha")
    if pos in POSICIONES_ORBE:
        return float(POSICIONES_ORBE[pos]["x"]), float(POSICIONES_ORBE[pos]["y"])
    return 1.0, 1.0


@_sincronizado
def mover_esfera_delta(
    dx: float,
    dy: float,
    *,
    flotante: bool = True,
) -> dict[str, Any]:
    """Desplaza la esfera en pantalla según deltas relativos (cursor autónomo).

    No mueve ni afecta el cursor físico del ratón de Windows (user32.SetCursorPos).
    """
    cur_x, cur_y = obtener_coords_actuales()
    nx = round(max(0.0, min(1.0, cur_x + float(dx))), 3)
    ny = round(max(0.0, min(1.0, cur_y + float(dy))), 3)
    return mover_esfera("", x_rel=nx, y_rel=ny, flotante=flotante)


@_sincronizado
def _resultado_esfera() -> dict[str, Any]:
    """Snapshot de posición/tamaño/visibilidad con el estado de deriva libre."""
    return {
        "flotante": bool(_esfera["flotante"]),
        "posicion": str(_esfera["posicion"]),
        "tamano": int(_esfera["tamano"]),
        "x_rel": _esfera["x_rel"],
        "y_rel": _esfera["y_rel"],
        "version_pos": int(_esfera["version_pos"]),
        "deriva": bool(_esfera.get("deriva", False)),
        "deriva_automatica": bool(_esfera.get("deriva_automatica", True)),
    }


@_sincronizado
def registrar_interaccion_orbe() -> None:
    """El usuario mandó algo: pausa la deriva unos segundos para no pelear con él."""
    ahora = time.time()
    _esfera["ultima_interaccion"] = ahora
    _esfera["ultimo_tick_deriva"] = ahora


def _velocidad_deriva_inicial() -> tuple[float, float]:
    angulo = random.uniform(0.0, 2.0 * math.pi)
    velocidad = random.uniform(_DERIVA_VEL_MIN, _DERIVA_VEL_MAX)
    return math.cos(angulo) * velocidad, math.sin(angulo) * velocidad


@_sincronizado
def activar_deriva_orbe(
    activo: bool = True, *, now: float | None = None
) -> dict[str, Any]:
    """Activa o detiene la deriva libre; convierte el punto fijo actual en coordenada libre."""
    global _version
    ahora = float(now if now is not None else time.time())
    if activo:
        x, y = obtener_coords_actuales()
        _esfera["x_rel"] = round(max(0.0, min(1.0, x)), 4)
        _esfera["y_rel"] = round(max(0.0, min(1.0, y)), 4)
        _esfera["posicion"] = "libre"
        _esfera["flotante"] = True
        if _esfera.get("vel_x", 0.0) == 0.0 and _esfera.get("vel_y", 0.0) == 0.0:
            _esfera["vel_x"], _esfera["vel_y"] = _velocidad_deriva_inicial()
        _esfera["deriva"] = True
        _esfera["deriva_automatica"] = True
        _esfera["ultima_interaccion"] = 0.0
        _esfera["ultimo_tick_deriva"] = ahora
        _esfera["proximo_cambio_vel"] = ahora + random.uniform(1.5, 3.5)
    else:
        _esfera["deriva"] = False
        _esfera["deriva_automatica"] = False
        _esfera["vel_x"] = 0.0
        _esfera["vel_y"] = 0.0
        _esfera["ultimo_tick_deriva"] = ahora
    _esfera["version_pos"] = int(_esfera["version_pos"]) + 1
    _version += 1
    return _resultado_esfera()


@_sincronizado
def avanzar_deriva_orbe(now: float | None = None) -> dict[str, Any]:
    """Mueve la esfera un paso pequeño y continuo, rebotando en los bordes.

    No elige esquinas ni centros: solo integra una velocidad suave. Si lleva
    varios segundos sin que el usuario la toque, arranca sola ("aburrida").
    Se llama desde GET /orbe/estado, así panel, overlay y OBS ven lo mismo.
    """
    global _version
    ahora = float(now if now is not None else time.time())
    if not bool(_esfera.get("flotante")):
        return _resultado_esfera()

    if not bool(_esfera.get("deriva")):
        # La esfera no vaga sola de forma automática por inactividad.
        if not bool(_esfera.get("deriva_automatica", False)):
            return _resultado_esfera()
        if ahora - float(_esfera.get("ultima_interaccion") or 0.0) < _DERIVA_INACTIVIDAD:
            return _resultado_esfera()
        activar_deriva_orbe(True, now=ahora)
        return _resultado_esfera()

    ultimo = float(_esfera.get("ultimo_tick_deriva") or ahora)
    dt = ahora - ultimo
    if dt <= 0.0:
        return _resultado_esfera()
    _esfera["ultimo_tick_deriva"] = ahora

    # Mientras el usuario está interactuando, la esfera se queda quieta.
    if ahora - float(_esfera.get("ultima_interaccion") or 0.0) < _DERIVA_INACTIVIDAD:
        return _resultado_esfera()

    dt = min(dt, 0.25)
    x, y = obtener_coords_actuales()
    vx = float(_esfera.get("vel_x") or 0.0)
    vy = float(_esfera.get("vel_y") or 0.0)

    if ahora >= float(_esfera.get("proximo_cambio_vel") or 0.0):
        vx += random.uniform(-0.010, 0.010)
        vy += random.uniform(-0.010, 0.010)
        modulo = math.hypot(vx, vy)
        if modulo < _DERIVA_VEL_MIN:
            vx, vy = _velocidad_deriva_inicial()
        elif modulo > _DERIVA_VEL_MAX:
            escala = _DERIVA_VEL_MAX / modulo
            vx, vy = vx * escala, vy * escala
        _esfera["vel_x"], _esfera["vel_y"] = vx, vy
        _esfera["proximo_cambio_vel"] = ahora + random.uniform(1.5, 3.5)

    nx = max(0.0, min(1.0, x + vx * dt))
    ny = max(0.0, min(1.0, y + vy * dt))
    if nx <= _DERIVA_MARGEN:
        nx = _DERIVA_MARGEN
        _esfera["vel_x"] = abs(vx)
    elif nx >= 1.0 - _DERIVA_MARGEN:
        nx = 1.0 - _DERIVA_MARGEN
        _esfera["vel_x"] = -abs(vx)
    if ny <= _DERIVA_MARGEN:
        ny = _DERIVA_MARGEN
        _esfera["vel_y"] = abs(vy)
    elif ny >= 1.0 - _DERIVA_MARGEN:
        ny = 1.0 - _DERIVA_MARGEN
        _esfera["vel_y"] = -abs(vy)

    _esfera["x_rel"] = round(nx, 4)
    _esfera["y_rel"] = round(ny, 4)
    _esfera["posicion"] = "libre"
    _esfera["version_pos"] = int(_esfera["version_pos"]) + 1
    _version += 1
    return _resultado_esfera()


def parsear_comando_movimiento_esfera(
    texto: str,
    *,
    aplicar: bool = True,
) -> dict[str, Any] | None:
    """Interpreta órdenes de movimiento de la esfera tipo cursor autónomo o posiciones fijas.

    Soporta:
    - Movimiento relativo tipo cursor: 'mueve tu esfera a la derecha', 'sube un poco',
      'bájala más', 'muévete a la izquierda', 'desplaza tu orbe hacia arriba', etc.
    - Acciones de visibilidad: 'saca tu esfera', 'guarda tu esfera', 'ocúltala'.
    - Posiciones absolutas: 'muévete al centro', 'arriba a la derecha', 'a la esquina'.
    - Tamaño: 'haz tu esfera grande', 'achica tu esfera'.

    Devuelve un diccionario con el resultado de la acción y la respuesta hablada,
    o None si el texto no corresponde a un comando de movimiento de esfera.
    """
    raw = str(texto or "").strip()
    if not raw:
        return None

    t = _sin_acentos(raw)

    # Exclusiones claras: volumen, música, archivos, terminal, etc.
    if re.search(
        r"\b(?:volumen|musica|cancion|pista|spotify|discord|microfono|mic|brillo|"
        r"ventana|pestana|archivo|codigo|terminal|programa)\b",
        t,
    ):
        return None

    # Menciones directas a la presencia física de Atenea en pantalla
    tiene_sujeto = bool(re.search(r"\b(?:esfera|orbe|esferita|cursor|bola|circulo)\b", t))
    es_movimiento_reflexivo = bool(
        re.search(r"\b(?:muevete|desplazate|acomodate|subete|bajate|ponte)\b", t)
    )

    # Verbos de movimiento
    verbo_mover = bool(
        re.search(
            r"\b(?:mueve|mover|muevela|desplaza|desplazar|acomoda|acomodar|lleva|llevar|"
            r"pasa|pasar|dirige|arrastra|sube|subir|subela|baja|bajar|bajala)\b",
            t,
        )
    )

    # Si no tiene sujeto ni verbo reflexivo ni es un comando corto imperativo de cursor, descartar
    es_cursor_directo = bool(
        re.search(
            r"^(?:(?:un\s+poco\s+)?m[aá]s\s+)?(?:a\s+la\s+)?(?:derecha|izquierda|arriba|abajo)(?:\s+(?:un\s+poco|otro\s+poco|m[aá]s))?[.!]?$",
            t,
        )
        or re.search(
            r"^(?:sube|baja)(?:\s+(?:un\s+poco|otro\s+poco|m[aá]s))?[.!]?$",
            t,
        )
        or re.search(
            r"^(?:al\s+centro|en\s+medio|centra(?:la)?)[.!]?$",
            t,
        )
    )

    # Movimiento 100 % libre / deriva autónoma: nunca salta al centro ni a esquinas.
    libre = bool(
        re.search(
            r"\b(?:libremente|como\s+un\s+puntero|como\s+puntero|por\s+todo\s+el\s+escritorio"
            r"|por\s+toda\s+la\s+pantalla|cuando\s+(?:te\s+)?aburras|cuando\s+te\s+aburra"
            r"|cuando\s+(?:este|esta)\s+aburrida|cuando\s+aburrida|aburrida"
            r"|cuando\s+quiera(?:s)?|cuanto\s+quiera(?:s)?|a\s+tu\s+antojo|autonoma|autonomo"
            r"|sin\s+parar|nunca\s+pare|vagar|vagues)\b",
            t,
        )
    )
    if libre:
        detener = bool(
            re.search(r"\b(?:para|deten|deja|quita|desactiva|no\s+te\s+muevas)\b", t)
        ) and not bool(re.search(r"\b(?:no\s+pare|sin\s+parar|nunca\s+pare)\b", t))
        activar = not detener
        mensaje = (
            "Listo, me quedo quieta por ahora."
            if detener
            else "Listo, me muevo libremente por el escritorio como un puntero."
        )
        res = activar_deriva_orbe(activar) if aplicar else {"deriva": activar, "flotante": activar}
        return {
            "ok": True,
            "accion": "orbe_mover",
            "tipo": "libre",
            "deriva": activar,
            "mensaje": mensaje,
            "estado": res,
        }

    if not (tiene_sujeto or es_movimiento_reflexivo or es_cursor_directo):
        return None

    # Descarte de negaciones ("no muevas", "no la saques")
    if re.search(r"\b(?:no|nunca|jamas)\s+(?:muevas?|muevete|saques?|guardes?|subas?|bajes?)\b", t):
        return None

    # Descarte de invitaciones abiertas o libertad conversacional (el LLM decide de forma autónoma)
    if re.search(r"\b(?:donde\s+quieras|como\s+quieras|a\s+tu\s+gusto|puedes\s+intentar)\b", t):
        return None

    # 1. Visibilidad: sacar / guardar esfera
    es_guardar = bool(re.search(r"\b(?:guarda|guardar|oculta|ocultar|esconde|esconder)\b", t))
    es_sacar = bool(re.search(r"\b(?:saca|sacar|muestra|mostrar|desacopla|desacoplar)\b", t))
    if es_guardar and not (verbo_mover and not re.search(r"\b(?:guarda|guardar)\b", t)):
        res = mover_esfera(flotante=False) if aplicar else {"flotante": False}
        return {
            "ok": True,
            "accion": "orbe_mover",
            "tipo": "visibilidad",
            "mensaje": "Listo, guardé mi esfera en el dock.",
            "estado": res,
        }
    if es_sacar and not (verbo_mover and not re.search(r"\b(?:saca|sacar)\b", t)):
        res = mover_esfera(flotante=True) if aplicar else {"flotante": True}
        return {
            "ok": True,
            "accion": "orbe_mover",
            "tipo": "visibilidad",
            "mensaje": "Listo, saqué mi esfera flotante al escritorio.",
            "estado": res,
        }

    # 2. Tamaño
    tam_solicitado = tamano_en_texto(t)
    if tam_solicitado > 0 and not verbo_mover and not es_cursor_directo:
        res = mover_esfera(tamano=tam_solicitado, flotante=True) if aplicar else {"tamano": tam_solicitado, "flotante": True}
        return {
            "ok": True,
            "accion": "orbe_mover",
            "tipo": "tamano",
            "mensaje": f"Listo, ajusté mi esfera a {res.get('tamano', tam_solicitado)} píxeles.",
            "estado": res,
        }

    # 3. Determinación de paso (magnitud del movimiento)
    paso = 0.15  # Paso estándar (~15% de la pantalla)
    if re.search(r"\b(?:un\s+poco|poquito|tantito|un\s+toque|leve|ligero|ligeramente|despacio)\b", t):
        paso = 0.07
    elif re.search(r"\b(?:mucho|bastante|harto|todo|hasta\s+el\s+(?:tope|borde|fondo))\b", t):
        paso = 0.30
    elif re.search(r"\b(?:m[aá]s|otro\s+poco)\b", t):
        paso = 0.18

    # Si especificó un porcentaje explícito (ej. 25%)
    m_pct = re.search(r"\b(\d{1,2})\s*%", t)
    if m_pct:
        try:
            paso = max(0.02, min(0.8, float(m_pct.group(1)) / 100.0))
        except Exception:
            pass

    # 4. Posiciones fijas o esquinas (ej. arriba a la derecha, al centro)
    # Si tiene modificadores de delta ("un poco", "más"), se trata como movimiento relativo de cursor.
    es_delta_relativo = bool(re.search(r"\b(?:un\s+poco|poquito|tantito|m[aá]s|otro\s+poco|leve|ligero)\b", t))
    pos_nom = posicion_en_texto(t)
    if pos_nom in ("arriba_derecha", "arriba_izquierda", "abajo_derecha", "abajo_izquierda") and not es_delta_relativo:
        res = mover_esfera(pos_nom, flotante=True) if aplicar else {"posicion": pos_nom, "flotante": True}
        etq = POSICIONES_ORBE[pos_nom]["etiqueta"]
        return {
            "ok": True,
            "accion": "orbe_mover",
            "tipo": "posicion",
            "mensaje": f"Listo, muevo mi esfera {etq}.",
            "estado": res,
        }

    # Centro
    if re.search(r"\b(?:al\s+centro|en\s+medio|centrada?|al\s+medio)\b", t):
        res = mover_esfera("centro", flotante=True) if aplicar else {"posicion": "centro", "flotante": True}
        return {
            "ok": True,
            "accion": "orbe_mover",
            "tipo": "posicion",
            "mensaje": "Listo, muevo mi esfera al centro de la pantalla.",
            "estado": res,
        }

    # Esquinas fijas explícitas (si menciona "esquina")
    if "esquina" in t:
        if "superior" in t or "arriba" in t:
            if "derecha" in t:
                res = mover_esfera("arriba_derecha", flotante=True) if aplicar else {"posicion": "arriba_derecha", "flotante": True}
                return {"ok": True, "accion": "orbe_mover", "tipo": "posicion", "mensaje": "Listo, me muevo a la esquina superior derecha.", "estado": res}
            if "izquierda" in t:
                res = mover_esfera("arriba_izquierda", flotante=True) if aplicar else {"posicion": "arriba_izquierda", "flotante": True}
                return {"ok": True, "accion": "orbe_mover", "tipo": "posicion", "mensaje": "Listo, me muevo a la esquina superior izquierda.", "estado": res}
        if "inferior" in t or "abajo" in t:
            if "derecha" in t:
                res = mover_esfera("abajo_derecha", flotante=True) if aplicar else {"posicion": "abajo_derecha", "flotante": True}
                return {"ok": True, "accion": "orbe_mover", "tipo": "posicion", "mensaje": "Listo, me muevo a la esquina inferior derecha.", "estado": res}
            if "izquierda" in t:
                res = mover_esfera("abajo_izquierda", flotante=True) if aplicar else {"posicion": "abajo_izquierda", "flotante": True}
                return {"ok": True, "accion": "orbe_mover", "tipo": "posicion", "mensaje": "Listo, me muevo a la esquina inferior izquierda.", "estado": res}

    # 5. Movimiento relativo tipo cursor (deltas dx, dy)
    dx = 0.0
    dy = 0.0
    desc_dir = ""

    # Detección de direcciones
    es_arriba = bool(re.search(r"\b(?:arriba|sube|subela|hacia\s+arriba|subete)\b", t))
    es_abajo = bool(re.search(r"\b(?:abajo|baja|bajala|hacia\s+abajo|bajate)\b", t))
    es_derecha = bool(re.search(r"\b(?:derecha|hacia\s+la\s+derecha|a\s+la\s+derecha)\b", t))
    es_izquierda = bool(re.search(r"\b(?:izquierda|hacia\s+la\s+izquierda|a\s+la\s+izquierda)\b", t))

    if es_arriba and es_derecha:
        dx, dy = +paso, -paso
        desc_dir = "en diagonal hacia arriba a la derecha"
    elif es_arriba and es_izquierda:
        dx, dy = -paso, -paso
        desc_dir = "en diagonal hacia arriba a la izquierda"
    elif es_abajo and es_derecha:
        dx, dy = +paso, +paso
        desc_dir = "en diagonal hacia abajo a la derecha"
    elif es_abajo and es_izquierda:
        dx, dy = -paso, +paso
        desc_dir = "en diagonal hacia abajo a la izquierda"
    elif es_arriba:
        dy = -paso
        desc_dir = "hacia arriba"
    elif es_abajo:
        dy = +paso
        desc_dir = "hacia abajo"
    elif es_derecha:
        dx = +paso
        desc_dir = "a la derecha"
    elif es_izquierda:
        dx = -paso
        desc_dir = "a la izquierda"
    elif tiene_sujeto and (verbo_mover or es_movimiento_reflexivo):
        # Mover libremente tipo puntero a una nueva posición sin activar deriva continua
        cur_x, cur_y = obtener_coords_actuales()
        sign_x = -1 if cur_x > 0.6 else (1 if cur_x < 0.4 else random.choice([-1, 1]))
        sign_y = -1 if cur_y > 0.6 else (1 if cur_y < 0.4 else random.choice([-1, 1]))
        dx = round(sign_x * random.uniform(0.12, 0.22), 3)
        dy = round(sign_y * random.uniform(0.12, 0.22), 3)
        res = mover_esfera_delta(dx, dy, flotante=True) if aplicar else {"dx": dx, "dy": dy, "flotante": True}
        return {
            "ok": True,
            "accion": "orbe_mover",
            "tipo": "delta",
            "dx": dx,
            "dy": dy,
            "mensaje": "Listo, muevo mi esfera a una nueva posición.",
            "estado": res,
        }

    if dx != 0.0 or dy != 0.0:
        res = mover_esfera_delta(dx, dy, flotante=True) if aplicar else {"dx": dx, "dy": dy, "flotante": True}
        magnitud_txt = " un poco " if paso < 0.10 else (" " if paso < 0.25 else " bastante ")
        return {
            "ok": True,
            "accion": "orbe_mover",
            "tipo": "delta",
            "dx": dx,
            "dy": dy,
            "mensaje": f"Listo, muevo mi esfera{magnitud_txt}{desc_dir}.",
            "estado": res,
        }

    return None


@_sincronizado
def fijar_stream_overlay(activo: bool) -> bool:
    """Activa o desactiva la visibilidad de la esfera en el overlay de OBS (/overlay)."""
    global _version
    nuevo = bool(activo)
    if bool(_esfera.get("stream_activo", False)) != nuevo:
        _esfera["stream_activo"] = nuevo
        _version += 1
    else:
        _esfera["stream_activo"] = nuevo
    return nuevo


def stream_overlay_activo() -> bool:
    """Devuelve True si el modo stream está activo para mostrar el overlay de OBS."""
    return bool(_esfera.get("stream_activo", False))


@_sincronizado
def reiniciar_esfera() -> None:
    """Restaura la esfera flotante a su estado inicial (útil en pruebas)."""
    global _version
    _esfera.update(
        {
            "flotante": False,
            "posicion": "abajo_derecha",
            "tamano": 144,
            "x_rel": None,
            "y_rel": None,
            "version_pos": 0,
            "stream_activo": False,
            "deriva": False,
            "deriva_automatica": False,
            "vel_x": 0.0,
            "vel_y": 0.0,
            "ultima_interaccion": time.time(),
            "ultimo_tick_deriva": time.time(),
            "proximo_cambio_vel": 0.0,
        }
    )
    _version += 1


def aplicar_marcas_esfera(texto: str) -> dict[str, Any] | None:
    """Ejecuta marcas de posición, tamaño, visibilidad, deriva o frase autónoma."""
    raw = str(texto or "")
    if not raw.strip():
        return None
    pos = ""
    x_rel: float | None = None
    y_rel: float | None = None
    tam = 0
    flotante: bool | None = None
    deriva: bool | None = None

    m_pos = _MARCA_ORBE_POS.search(raw)
    if m_pos:
        val_pos = m_pos.group(1).strip()
        m_coords = _MARCA_ORBE_COORDS.match(val_pos)
        if m_coords:
            vx = float(m_coords.group(1))
            vy = float(m_coords.group(3))
            if m_coords.group(2) == "%" or vx > 1.0:
                vx = vx / 100.0
            if m_coords.group(4) == "%" or vy > 1.0:
                vy = vy / 100.0
            x_rel = max(0.0, min(1.0, vx))
            y_rel = max(0.0, min(1.0, vy))
        else:
            pos = resolver_posicion(val_pos)
    m_tam = _MARCA_ORBE_TAM.search(raw)
    if m_tam:
        tam = resolver_tamano(m_tam.group(1))
    m_esf = _MARCA_ORBE_ESFERA.search(raw)
    if m_esf:
        val = _sin_acentos(m_esf.group(1))
        if val in ("mostrar", "sacar", "visible", "flotante", "si", "on"):
            flotante = True
        elif val in ("ocultar", "guardar", "esconder", "dock", "no", "off"):
            flotante = False
    m_deriva = _MARCA_ORBE_DERIVA.search(raw)
    if m_deriva:
        val_deriva = _sin_acentos(m_deriva.group(1))
        deriva = val_deriva in ("activar", "iniciar", "on", "si")

    resultado: dict[str, Any] | None = None
    if pos or (x_rel is not None and y_rel is not None) or tam or flotante is not None:
        resultado = mover_esfera(
            pos, x_rel=x_rel, y_rel=y_rel, flotante=flotante, tamano=tam or None
        )
    if deriva is not None:
        resultado = activar_deriva_orbe(deriva)
    if resultado is not None:
        return resultado

    # Frase natural en primera persona ("me muevo arriba a la derecha", "la puse arriba a la derecha").
    t = _sin_acentos(raw)
    pos_final = ""
    tam_final = 0
    flot_final: bool | None = None
    for m_nat in _DECLARACION_ESFERA.finditer(t):
        if t[max(0, m_nat.start() - 4):m_nat.start()].strip().endswith("no"):
            continue
        verbo = m_nat.group(0).strip()
        frase = re.split(r"[.!?\n]", t[m_nat.start(): m_nat.end() + 55], maxsplit=1)[0]
        pos_nat = posicion_en_texto(frase)
        tam_nat = tamano_en_texto(frase)
        es_guardar = bool(re.search(r"\b(guardo|guarde|oculto|oculte|escondo|escondi)\b", verbo))
        es_sacar = bool(re.search(r"\b(saco|saque|muestro|mostre|desacoplo|desacople)\b", verbo))

        # Verbos ambiguos ("me puse...", "la puse...") requieren posición o tamaño explícito.
        if _VERBO_ESFERA_AMBIGUO.match(verbo) and not pos_nat and not tam_nat:
            continue

        if pos_nat:
            pos_final = pos_nat
        if tam_nat:
            tam_final = tam_nat
        if es_guardar:
            flot_final = False
        elif es_sacar or pos_nat:
            flot_final = True

    if not pos_final and not tam_final and flot_final is None:
        return None
    return mover_esfera(pos_final, flotante=flot_final, tamano=tam_final or None)
