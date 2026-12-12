"""Detección del idioma de la conversación (español / inglés).

Regla de producto: Atenea responde en el idioma en que Israel le está
hablando. Si le habla en inglés, contesta en inglés y *mantiene* el inglés
hasta que él vuelva a hablarle en español. Los mensajes ambiguos (un "ok",
un número, un bloque de código, un emoji) no cambian el idioma: heredan el
último idioma claro de la conversación.

La detección es local, barata y sin dependencias. No es un detector perfecto:
usa palabras funcionales distintivas de cada idioma más una señal fuerte para
las vocales acentuadas del español.
"""
from __future__ import annotations

import re
from typing import Any

_PALABRAS_ES = frozenset(
    {
        "que", "de", "el", "la", "los", "las", "un", "una", "unos", "unas",
        "es", "son", "era", "eran", "fue", "fueron", "ser", "estar", "estoy",
        "estas", "está", "están", "está", "estamos", "eres", "soy", "somos",
        "tengo", "tienes", "tiene", "tenemos", "hay", "pero", "como", "más",
        "mas", "menos", "muy", "también", "tambien", "porque", "aunque",
        "mientras", "cuando", "cuándo", "donde", "dónde", "como", "cómo",
        "qué", "quien", "quién", "cual", "cuál", "para", "por", "con", "sin",
        "sobre", "entre", "desde", "hasta", "todo", "toda", "todos", "todas",
        "algo", "nada", "alguien", "nadie", "otro", "otra", "otros", "otras",
        "mismo", "misma", "bien", "mal", "ahora", "después", "despues",
        "antes", "luego", "aquí", "aqui", "ahí", "ahi", "allí", "alli",
        "esto", "eso", "esa", "ese", "esos", "esas", "aquel", "aquella",
        "gracias", "hola", "buenas", "buenos", "días", "dias", "tardes",
        "noches", "quiero", "quiere", "quieres", "queremos", "podemos",
        "puede", "puedes", "puedo", "hacer", "hace", "hago", "haces",
        "dime", "dame", "cuéntame", "cuentame", "explica", "explícame",
        "explicame", "ayuda", "ayúdame", "ayudame", "busca", "buscar",
        "abre", "abrir", "cierra", "cerrar", "pon", "poner", "reproduce",
        "habla", "hablar", "español", "espanol", "inglés", "ingles", "favor",
        "perdón", "perdon", "disculpa", "claro", "órale", "orale", "ándale",
        "andale", "chido", "padre", "neta", "onda", "manches", "luego",
        "entonces", "aunque", "porque", "tampoco", "también", "además",
        "ademas", "sólo", "solo", "sí", "tu", "tus", "su", "sus", "mi", "mis",
        "te", "nos", "les", "le", "lo", "los", "se", "ya", "tan",
        "tanto", "cuanto", "cuánto", "cuanta", "cuánta", "quien", "quiénes",
        "quienes", "dónde", "adónde", "pues", "verdad", "ademas", "acá",
        "aca", "allá", "alla", "hacia", "hasta", "según", "segun", "cosa",
        "cosas", "tema", "vida", "hoy", "ayer", "mañana", "manana", "tarde",
        "noche", "semana", "mes", "año", "ano", "vez", "veces", "gente",
        "amigo", "amiga", "güey", "guey", "wey",
    }
)

_PALABRAS_EN = frozenset(
    {
        "the", "and", "is", "are", "was", "were", "be", "been", "being", "am",
        "have", "has", "had", "you", "your", "yours", "i", "we", "they", "he",
        "she", "it", "its", "this", "that", "these", "those", "what", "which",
        "who", "whom", "where", "when", "why", "how", "can", "could", "should",
        "would", "will", "shall", "may", "might", "must", "do", "does", "did",
        "not", "dont", "doesnt", "didnt", "isnt", "arent", "wasnt", "werent",
        "to", "of", "in", "on", "at", "by", "for", "with", "about", "from",
        "into", "over", "under", "again", "then", "than", "so", "if",
        "because", "while", "though", "although", "there", "here", "my",
        "him", "her", "us", "them", "our", "their", "all", "any", "some",
        "please", "thanks", "thank", "hello", "hi", "hey", "goodbye", "bye",
        "good", "great", "nice", "cool", "awesome", "sorry", "welcome",
        "today", "tomorrow", "yesterday", "now", "later", "morning", "night",
        "want", "wants", "need", "needs", "make", "makes", "get", "gets",
        "give", "gave", "take", "took", "come", "came", "go", "goes", "went",
        "see", "look", "know", "think", "tell", "say", "said", "ask", "work",
        "play", "use", "find", "help", "let", "put", "keep", "try", "call",
        "feel", "seems", "doing", "done", "going", "gonna", "wanna", "lets",
        "that's", "it's", "i'm", "you're", "we're", "they're", "what's",
        "how's", "can't", "won't", "couldn't", "wouldn't", "shouldn't",
        "really", "very", "just", "also", "still", "always", "never",
        "english", "spanish", "speak", "speaking", "write", "read", "file",
        "files", "computer", "screen", "game", "playing", "stream", "music",
    }
)

# Palabras que existen o se usan en ambos idiomas (o son muletillas). No
# deben inclinar la balanza: "ok" después de una charla en inglés debe seguir
# en inglés, y después de una en español debe seguir en español.
_NEUTRAS = frozenset(
    {
        "ok", "okay", "okey", "k", "yes", "yeah", "yep", "yup", "nope", "no",
        "nah", "si", "sí", "claro", "vale", "dale", "va", "mm", "hmm", "uh",
        "eh", "wow", "oops", "lol", "xd", "jaja", "jajaja", "bueno", "well",
        "oh", "ah", "ups",
    }
)

_ACENTOS_ES = re.compile(r"[áéíóúüñ¿¡]", re.IGNORECASE)
_LETRAS = re.compile(r"[^\W\d_]+", re.UNICODE)

# Pedidos explícitos de idioma: tienen prioridad sobre cualquier heurística.
_EN_EXPLICITO = re.compile(
    r"\b(?:in|speak|speaking|answer\s+in|reply\s+in)\s+english\b"
    r"|\bin\s+english\b|\benglish\s+please\b"
    r"|\bhabl(?:a|ar|ame)\s+en\s+ingl[eé]s\b|\ben\s+ingl[eé]s\b"
    r"|\b(?:switch|change|move|respond|reply|answer|speak)\s+to\s+english\b"
    r"|\b(?:responde|respóndeme|contesta|contéstame|escribe)\s+en\s+ingl[eé]s\b",
    re.IGNORECASE,
)
_ES_EXPLICITO = re.compile(
    r"\b(?:in|speak|speaking|answer\s+in|reply\s+in)\s+spanish\b"
    r"|\bin\s+spanish\b|\bspanish\s+please\b"
    r"|\bhabl(?:a|ar|ame)\s+en\s+espa[nñ]ol\b|\ben\s+espa[nñ]ol\b"
    r"|\b(?:switch|change|move|respond|reply|answer|speak)\s+to\s+spanish\b"
    r"|\b(?:responde|respóndeme|contesta|contéstame|escribe)\s+en\s+espa[nñ]ol\b",
    re.IGNORECASE,
)

IDIOMAS = ("es", "en")


def detectar_idioma(texto: Any) -> str | None:
    """Devuelve 'es', 'en' o None si el texto no basta para decidir."""
    limpio = str(texto or "").strip()
    if not limpio:
        return None
    if _EN_EXPLICITO.search(limpio):
        return "en"
    if _ES_EXPLICITO.search(limpio):
        return "es"

    es = 0
    en = 0
    for palabra in _LETRAS.findall(limpio.lower()):
        if len(palabra) < 2 or palabra in _NEUTRAS:
            continue
        if palabra in _PALABRAS_EN:
            en += 1
        elif palabra in _PALABRAS_ES:
            es += 1
    # Las vocales acentuadas y los signos de apertura son muy específicos del
    # español; valen más que una palabra funcional suelta.
    if _ACENTOS_ES.search(limpio):
        es += 3

    if es == 0 and en == 0:
        return None
    if es > en:
        return "es"
    if en > es:
        return "en"
    return None


def idioma_conversacion(
    texto: Any, historial: list[dict[str, Any]] | None = None
) -> str:
    """Idioma que debe usar la respuesta en este turno.

    Prioriza el mensaje actual; si es ambiguo, hereda el último idioma claro
    de los mensajes del usuario. Sin pistas, español (idioma base de Atenea).
    """
    directo = detectar_idioma(texto)
    if directo is not None:
        return directo
    for mensaje in reversed(historial or []):
        if not isinstance(mensaje, dict):
            continue
        rol = str(mensaje.get("role") or mensaje.get("rol") or "").lower()
        if rol not in {"user", "usuario", "human"}:
            continue
        detectado = detectar_idioma(
            mensaje.get("content") or mensaje.get("texto") or ""
        )
        if detectado is not None:
            return detectado
    return "es"


def directiva_idioma(idioma: str) -> str:
    """Instrucción de idioma para el system prompt (breve, va en cada turno)."""
    if str(idioma).lower().startswith("en"):
        return (
            "IDIOMA: Israel te habla en inglés; responde en inglés natural y "
            "mantenlo hasta que él vuelva a hablar español."
        )
    return (
        "IDIOMA: responde en español mexicano; cambia a inglés solo si Israel "
        "te habla en inglés."
    )
