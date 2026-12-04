"""Compuerta local de intención de perfil Qwen para comandos de voz.

No es un recognition de frases rígidas: entiende peticiones naturales en
español o inglés, pero exige que exista una acción real. Mencionar "juego" en
una plática normal ("¿qué juego estás viendo?", "hablamos del juego") NO cambia
el perfil. Esa es la compuerta que Israel pidió explícitamente.

Todo se resuelve con regex y normalize local: sin nube, sin llamadas al modelo
y sin pasar por el orquestador. La voz ejecuta directo.
"""
from __future__ import annotations

import re
import unicodedata

JUEGO = "juego"
TRABAJO = "trabajo"
_PERFILES = frozenset({JUEGO, TRABAJO})

# Marca invisible que Atenea puede escribir al final de su respuesta cuando
# decide por su cuenta que viene al caso cambiar de perfil.
_MARCADOR = re.compile(r"\[\[\s*PERFIL\s*:\s*(juego|trabajo)\s*\]\]", re.IGNORECASE)

# Se revisan ANTES que cualquier verbo de acción. Son frases donde "juego" es
# tema de conversación, no una petición de cambio.
_EXCLUSIONES = (
    re.compile(
        r"\b(?:ver|viendo|vi|visto|mira|mirando|veo)\s+"
        r"(?:el|la|un|una|ese|esa|este|esta|tu|mi)?\s*"
        r"(?:juego|partida|video|vídeo|partido)\b"
    ),
    re.compile(
        r"\b(?:hablamos|hablar|hablabamos|platicamos|platicar|platicando|"
        r"recuerdo|recuerdas|me\s+gusta|me\s+gusto|me\s+encanta|odio|amo)\b"
        r"[^.]{0,60}\b(?:juego|partida|game)\b"
    ),
    re.compile(r"\b(?:juego|partida)\s+de\s+(?:palabras|azar|tablero|mesa)\b"),
    re.compile(
        r"\b(?:sabes|sabe|sabias|sabía)\s+"
        r"(?:que|qué|cual|cuál|quien|quién|donde|dónde|como|cómo)\b"
    ),
    re.compile(
        r"\b(?:cuando\s+no\s+(?:estoy|ando)|no\s+(?:estoy|ando)|sin\s+estar)\s+"
        r"(?:jugando|trabajando)\b"
    ),
)

# Limpieza: cualquier marca interna se va, aunque el valor sea desconocido.
_MARCADOR_LIMPIEZA = re.compile(r"\[\[\s*PERFIL\s*:[^\]]*\]\]", re.IGNORECASE)

# Cualquier verbo que indique que Israel está pidiendo o decidiendo algo.
_ACCION = re.compile(
    r"\b(?:activa(?:r|me)?|activate|enable|switch|pon(?:er|ga|gas|gale)?|"
    r"cambia(?:r|le)?|usa(?:r)?|entr(?:a|ar|ando)|met(?:e|erse)|"
    r"prende(?:r)?|enciende(?:r)?|abre(?:r)?|configura(?:r)?|set|"
    r"haz(?:lo|le)?|hacer|hac|dale|dame|vamos\s+a|vayamos\s+a|voy\s+a|me\s+voy\s+a|"
    r"sab(?:es|er|e)|"
    r"quiero|necesito|ocupo|pasa(?:r)?|mueve|sube(?:r)?|baja(?:r)?|"
    r"sal(?:ir|go|te)?|termin(?:e|é|o|ar|ando)?|acab(?:e|é|o|ar)|"
    r"ya\s+no|deja(?:r|me)?|dejo|volver|vuelve|regres(?:a|ar|o)|regreso|"
    r"apaga(?:r)?|desactiva(?:r)?|quit[ae]|quitar)\b"
)

# "Salir del juego" manda a trabajo aunque también aparezca la palabra juego.
_SALIR_DE_JUEGO = re.compile(
    r"\b(?:sal(?:ir|go|te)?|termin(?:e|é|o|ar|ando)?|acab(?:e|é|o|ar)|"
    r"ya\s+no|deja(?:r|me)?|dejo|volver|vuelve|regres(?:a|ar|o)|regreso|"
    r"apaga(?:r)?|desactiva(?:r)?|quit[ae]|quitar)\b"
)

_MODO_JUEGO = re.compile(
    r"\b(?:modo\s+(?:de\s+)?juego|perfil\s+(?:de\s+)?juego|"
    r"game\s*mode|modo\s+gamer)\b"
)
_MODO_TRABAJO = re.compile(
    r"\b(?:modo\s+(?:de\s+)?trabajo|perfil\s+(?:de\s+)?trabajo|modo\s+normal)\b"
)

_CUES_JUEGO = (
    "juego", "juegos", "jugar", "jugando", "partida", "partidas", "racha",
    "ranked", "ranking", "vram", "fps", "rendimiento", "graficos", "graphics",
    "game", "gaming", "gamer", "stream", "streamear", "streaming", "steam",
    "epic", "valorant", "rocket league", "cs2", "counter strike", "fortnite",
    "minecraft", "batman", "arkham", "god of war", "deadpool", "consola",
    "mando", "controller",
)
_CUES_TRABAJO = (
    "trabajo", "trabajar", "trabajando", "code", "coding", "codigo",
    "programar", "programando", "programacion", "compilar", "debug", "git",
    "terminal", "powershell", "escritorio", "panel", "documento", "redaccion",
    "tarea", "presentacion", "reunion", "llamada", "correo", "office",
    "word", "excel", "powerpoint", "normal",
)


def _normalizar(texto: str) -> str:
    """Minúsculas, sin tildes y sin puntuación: así el STT puede variar."""
    t = unicodedata.normalize("NFKD", str(texto or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[^a-z0-9\s]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _tiene(normalizado: str, palabras: tuple[str, ...]) -> bool:
    return any(re.search(r"\b" + re.escape(p) + r"\b", normalizado) for p in palabras)


def detectar_intencion(texto: str) -> str | None:
    """Devuelve ``juego``, ``trabajo`` o ``None`` para el texto de voz dado.

    Regla de oro: sin verbo de acción no hay cambio. Un sustantivo suelto
    ("juego", "partida", "game mode" dentro de una pregunta) nunca dispara.
    """
    n = _normalizar(texto)
    if not n or any(p.search(n) for p in _EXCLUSIONES):
        return None

    # Frases completas y cortas: son la única excepción al verbo de acción.
    if n in {"game mode", "modo juego", "modo de juego", "perfil juego", "modo gamer"}:
        return JUEGO
    if n in {"modo trabajo", "perfil trabajo", "modo normal"}:
        return TRABAJO

    if not _ACCION.search(n):
        return None

    # Salir del juego gana sobre el resto: "ya terminé de jugar" es trabajo.
    if _SALIR_DE_JUEGO.search(n) and (
        _tiene(n, _CUES_JUEGO) or _MODO_JUEGO.search(n)
    ):
        return TRABAJO
    if _MODO_JUEGO.search(n):
        return JUEGO
    if _MODO_TRABAJO.search(n):
        return TRABAJO
    if _tiene(n, _CUES_JUEGO):
        return JUEGO
    if _tiene(n, _CUES_TRABAJO):
        return TRABAJO
    return None


def extraer_marcador(texto: str) -> str | None:
    """Última marca ``[[PERFIL:...]]`` válida emitida por el modelo."""
    encontrados = _MARCADOR.findall(str(texto or ""))
    if not encontrados:
        return None
    valor = str(encontrados[-1]).strip().lower()
    return valor if valor in _PERFILES else None


def limpiar_marcadores(texto: str) -> str:
    """Quita las marcas internas antes de mostrar o leer la respuesta."""
    if not texto:
        return ""
    sin_marcas = _MARCADOR_LIMPIEZA.sub(" ", str(texto))
    return re.sub(r"[ \t]{2,}", " ", sin_marcas).strip()


__all__ = [
    "JUEGO",
    "TRABAJO",
    "detectar_intencion",
    "extraer_marcador",
    "limpiar_marcadores",
]
