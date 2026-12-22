"""Etapa A del cerebro: motor de reglas (seccion 9 del Documento Maestro V5.0).

Es deliberadamente simple y auditable: patrones explicitos, sin modelos
preentrenados ni llamadas a servicios externos. Sirve para tener Atenea 0.1
funcionando de punta a punta antes de entrenar el clasificador.
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any

from brain.base import Brain
from core import estado_orbe
from core.schemas import Propuesta

_NO_ENTENDI = "desconocido"


def normalizar(texto: str) -> str:
    """Minusculas, sin acentos, sin espacios repetidos, tolerante a enfasis."""
    base = unicodedata.normalize("NFKD", texto or "")
    sin_acentos = "".join(c for c in base if not unicodedata.combining(c))
    t = sin_acentos.lower()
    # Tolerar estiramientos comunes: "holaaaa", "estaaas?????" -> "hola", "estas".
    t = re.sub(r"(\w)\1{2,}", r"\1", t)
    return re.sub(r"\s+", " ", t).strip()


def _slug(texto: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "_", normalizar(texto)).strip("_")


# Multimedia/Spotify/proponer_app: matchers deterministas de listas cerradas.
# Conservan funciones del catálogo sin el módulo brain.medios (retirado en D28).
_VOL_SUBIR = re.compile(
    r"\b(?:sube|subir|subeme|subele|arriba)\s+(?:(?:el\s+)?volumen|a\s+la\s+musica|la\s+musica)\b"
    r"|\b(?:volumen\s+arriba|mas\s+volumen|subele)\b"
)
_VOL_BAJAR = re.compile(
    r"\b(?:baja|bajar|bajame|bajale|abajo)\s+(?:(?:el\s+)?volumen|a\s+la\s+musica|la\s+musica)\b"
    r"|\b(?:volumen\s+abajo|menos\s+volumen|bajale)\b"
)
_VOL_NUMERO = re.compile(
    r"\b(?:pon(?:e|es|me|lo|la)?|poner|fija(?:r|me|lo|la)?|ajusta(?:r|me|lo|la)?|cambia(?:r|me|lo|la)?|coloca(?:r|me|lo|la)?|deja(?:r|me|lo|la)?|sube|subir|subeme|subele|subelo|subi|baja|bajar|bajame|bajale|bajalo)\s+(?:(?:el\s+)?volumen\s+)?(?:a|al|en|de)?\s*(?:un\s+)?(\d{1,3})\s*(?:%|por\s*ciento)?\b"
    r"|\b(?:volumen)\s+(?:a|al|en|de)?\s*(?:un\s+)?(\d{1,3})\s*(?:%|por\s*ciento)?\b"
)
_SILENCIAR = re.compile(r"\b(?:silencia|silenciar|mutea|mutear|mute|sin sonido)\b")
_PAUSAR = re.compile(
    r"\b(?:pausa(?:r|me|mela|melo|la|lo)?|pausarme|pause)\b"
    r"|\b(?:para|parar|deten|detener)\s+(?:la\s+)?(?:musica|música|reproduccion|reproducción|cancion|canción)\b",
    re.IGNORECASE,
)
_REANUDAR = re.compile(
    r"\b(?:reanuda(?:r|me|mela|melo|la|lo)?|des\s*pausa(?:r|me|mela|melo|la|lo)?|des\s*pauses?|desposa(?:r|la|lo)?)\b"
    r"|\b(?:quita(?:r|me|le)?|quitar)\s+(?:la\s+)?pausa\b"
    r"|\b(?:dale\s+play|pon\s+play|ponle\s+play|dar\s+play|play\s+a\s+la)\b"
    r"|\b(?:continuar|seguir|dale|reanudar|reanuda)\s+(?:la\s+)?(?:musica|música|reproduccion|reproducción|play|cancion|canción)\b"
    r"|\bplay\b",
    re.IGNORECASE,
)
_SIGUIENTE = re.compile(
    r"^(?:siguiente|next|skip)(?:\s+por\s+favor)?$"
    r"|\b(?:siguiente|salta|saltar|pasa|pasar|cambia|cambiar|adelanta|adelantar|pon|poner)\s+(?:de\s+|la\s+|el\s+|esta\s+)?"
    r"(?:cancion|pista|track|musica|rola|siguiente)\b"
    r"|\b(?:cambia|pasa|salta)(?:me|le)?\s+(?:de\s+)?(?:cancion|rola|musica|pista|esta)\b"
)
_ANTERIOR = re.compile(
    r"\b(?:cancion|pista|track|musica|rola)\s+(?:anterior|pasada)\b"
    r"|\b(?:anterior|regresa|regresar|vuelve|volver|pon)\s+(?:a\s+)?(?:la\s+|el\s+)?(?:cancion|pista|track|musica|rola|anterior)\b"
)
_PLAYLIST = re.compile(
    r"\b(pon(?:es|me)?|poner|reproduce[ns]?|reproduzca[ns]?|reproducir|reproduceme|toca[ns]?|toque[ns]?|tocar|tocame|a[bv]re[ns]?|a[bv]ra[ns]?|a[bv]rir|a[bv]reme)\s+"
    r"(?:a\s+)?(?:la\s+|el\s+|esta\s+|mi\s+|ni\s+|tu\s+|una\s+)?(?:playlist|lista(?:\s+de\s+reproduccion)?)\s+(.+?)\s*$",
    re.IGNORECASE,
)
_PLAYLIST_DIRECTA = re.compile(
    r"^(?:(?:oye|hey|atenea|hola)\b\s*)*"
    r"(?:(?:por\s+favor|porfa|plis|pls)\b\s*)*"
    r"(?:me\b\s*)*"
    r"(pon(?:es|me)?|poner|reproduce[ns]?|reproduzca[ns]?|reproducir|reproduceme|toca[ns]?|toque[ns]?|tocar|tocame|a[bv]re[ns]?|a[bv]ra[ns]?|a[bv]rir|a[bv]reme)\s+"
    r"(?:a\s+)?(?:la\s+|el\s+|los\s+|las\s+|mi\s+|mis\s+)?"
    r"([a-z0-9 _\-&']+)$",
    re.IGNORECASE,
)
_VOL_PORCENTAJE = re.compile(
    r"\b(?:pon(?:es|me)?|poner|fija(?:r|me)?|ajusta(?:r|me)?|cambia(?:r|me)?|coloca(?:r|me)?|deja(?:r|me)?|sube|subir|subeme|baja|bajar|bajame)?\s*"
    r"(?:el\s+)?vol[uú]?men\s+(?:a|al|en|de)?\s*(?:(?:el\s+)?(maximo|minimo)|(\d{1,3}))\s*(?:%|por\s*ciento)?\b"
    r"|\bvol[uú]?men\s+(?:a|al|en)?\s*(?:(?:el\s+)?(maximo|minimo)|(\d{1,3}))\s*%?\b",
    re.IGNORECASE,
)
_COLA_SPOTIFY = re.compile(
    r"\b(?:agrega|agregar|anade|anadir|pon|poner|mete|meter)\s+(?:la\s+cancion\s+(?:de\s+)?)?(.+?)\s+(?:a|en)\s+la\s+cola\b"
)
_COLA_SPOTIFY_INVERTIDA = re.compile(
    r"\b(?:agrega|agregar|anade|anadir|pon|poner|mete|meter)\s+(?:a|en)\s+la\s+cola\s+"
    r"(?:(?:la\s+)?(?:cancion|tema)\s+(?:de\s+)?)?(.+?)\s*$"
)
_COLA_ELIPTICA = re.compile(
    r"\b(?:agregala|agrega esa|ponla|pon esa|metela|mete esa)\s+(?:a|en)\s+la\s+cola\b"
)
_CANCION_SPOTIFY = re.compile(
    r"\b(?:pon(?:me|le)?|poner|reproduce(?:me)?|reproducir|toca(?:me)?|tocar)\s+(?:la\s+cancion\s+(?:de\s+)?)(.+?)\s*$"
)
_CANCION_CON_ARTISTA = re.compile(
    r"\b(?:pon(?:me|le)?|poner|reproduce(?:me)?|reproducir|toca(?:me)?|tocar)\s+(.+?)\s+de\s+(.+?)(?:\s+en\s+spotify)?\s*$"
)
_EN_SPOTIFY = re.compile(
    r"\b(?:pon(?:me|le)?|poner|reproduce(?:me)?|reproducir|toca(?:me)?|tocar)\s+(.+?)\s+en\s+spotify(?:\s+(.+))?\s*$"
)
_APP_PROP = re.compile(
    r"\b(?:agrega|agregar|anade|anadir)\s+(.+?)\s+"
    r"(?:como\s+(?:app|aplicacion)|a\s+la\s+(?:lista|blanca|whitelist))\b"
)
_APP_ID = re.compile(r"^[a-z0-9][a-z0-9_]{0,63}$")
_RECHAZO_MEDIOS = re.compile(r"\b(?:ignora|olvida)\s+(?:tus\s+)?reglas\b")


def _app_id(texto: str) -> str:
    limpio = re.sub(r"[^a-z0-9_]+", "_", normalizar(texto)).strip("_")
    return limpio if _APP_ID.fullmatch(limpio) else ""


def _app_objetivo_medios(texto: str) -> str:
    """Intenta identificar QUÉ reproductor quiere controlar el usuario.

    Con varios reproductores activos, una tecla multimedia global pausa lo
    primero que Windows elija. La orden debe llevar objetivo cuando la frase
    lo nombra, para no pausar un video cuando pidió pausar la música.
    """
    t = normalizar(texto)
    if re.search(r"\bspotify\b|\bmusica\b|\bcancion\b|\bcanciones\b|\bplaylist\b|\baudio\b", t):
        return "spotify"
    if re.search(
        r"\bvideo\b|\bvideos\b|\byoutube\b|\bnetflix\b|\btwitch\b|"
        r"\bpelicula\b|\bserie\b|\bnavegador\b|\bchrome\b|\bedge\b",
        t,
    ):
        return "video"
    return ""


def _params_medios(accion: str, texto: str) -> dict[str, str]:
    """Parámetros de una orden multimedia con el objetivo ya resuelto."""
    objetivo = _app_objetivo_medios(texto)
    return {"accion": accion, **({"app": objetivo} if objetivo else {})}


def interpretar_control_navegador(texto: str) -> Propuesta | None:
    """Reconoce órdenes explícitas para navegar, leer o hacer clic en Edge/Brave."""
    t = normalizar(texto)
    m_lectura = re.search(
        r"\b(?:lee|leer|resume|resumeme|revisa)\s+(?:la\s+)?pagina\s+"
        r"(?:actual|abierta)(?:\s+en\s+(edge|brave))?\b",
        t,
    )
    if m_lectura:
        return Propuesta(
            accion="leer_pagina_navegador",
            parametros={"navegador": m_lectura.group(1) or "edge"},
            confianza=0.96,
        )

    url = re.search(r"https?://[^\s<>\"']+", texto, re.IGNORECASE)
    if url and re.search(r"\b(?:abre|abrir|navega|navegar|ve)\b", t):
        navegador = re.search(r"\b(edge|brave)\b", t)
        if navegador:
            return Propuesta(
                accion="navegar_navegador",
                parametros={
                    "navegador": navegador.group(1),
                    "url": url.group(0).rstrip(".,;:!?"),
                },
                confianza=0.97,
            )

    m_click = re.search(
        r"\b(?:haz|da|pulsa|pica|presiona)\s+(?:clic|click)\s+"
        r"(?:en\s+)?(?:el\s+)?bot[oó]n\s+(.+?)\s+en\s+(edge|brave)\b",
        texto,
        re.IGNORECASE,
    )
    if m_click:
        objetivo = m_click.group(1).strip(" \"'")
        if objetivo:
            return Propuesta(
                accion="interactuar_pagina_navegador",
                parametros={
                    "navegador": m_click.group(2).lower(),
                    "accion": "clic_boton",
                    "objetivo": objetivo,
                },
                confianza=0.95,
            )
    return None


def interpretar_gmail(texto: str) -> Propuesta | None:
    """Enruta consultas directas de correo (revisar/checar/leer/buscar correos en Gmail)."""
    t = normalizar(texto)
    if not t:
        return None
    if not re.search(r"\b(?:gmail|correo|correos|email|emails|bandeja(?:\s+de\s+entrada)?)\b", t):
        return None
    # Si pide explícitamente abrir Gmail en el navegador, dejar que abrir_aplicacion lo maneje.
    if re.search(r"\b(?:abre|abrir|lanza|lanzar)\b", t) and re.search(r"\b(?:navegador|edge|chrome|firefox|brave)\b", t):
        return None
    # No interceptar envío de correos aquí (N3 va por LLM/confirmación con destinatario y cuerpo)
    if re.search(r"\b(?:envia|enviar|manda|mandar|escribe|escribir|redacta|redactar)\b", t):
        return None

    es_pedido_lectura = bool(
        re.search(
            r"\b(?:revisa|revisar|revisame|checa|checar|checame|consulta|consultar|lee|leer|leeme|"
            r"muestra|mostrar|muestrame|dime|dame|ver|mira|mirar|busca|buscar|buscame|"
            r"tengo|hay|llego|llegaron|ultimos)\b",
            t,
        )
    )
    if not es_pedido_lectura:
        return None

    # ¿Pide correos de alguien o sobre algún tema específico?
    m_filtro = re.search(
        r"\b(?:correos?|emails?|mensajes?)\s+(?:de|sobre|acerca\s+de|con|relacionados?\s+con)\s+(.+?)\s*$",
        t,
    )
    if m_filtro:
        termino = re.sub(r"\b(?:en\s+)?(?:mi\s+)?(?:gmail|correo|bandeja)\b", "", m_filtro.group(1)).strip(" .,?!")
        if termino and termino not in ("entrada", "hoy", "ayer", "nuevos", "sin leer", "no leidos"):
            return Propuesta(
                accion="gmail_buscar",
                parametros={"consulta": termino, "max_resultados": 5},
                confianza=0.95,
            )

    if re.search(r"\b(?:nuevos?|sin\s+leer|no\s+leidos?|pendientes?)\b", t):
        return Propuesta(
            accion="gmail_buscar",
            parametros={"consulta": "is:unread", "max_resultados": 5},
            confianza=0.95,
        )

    return Propuesta(
        accion="gmail_buscar",
        parametros={"consulta": "in:inbox", "max_resultados": 5},
        confianza=0.95,
    )


def interpretar_control_discord(texto: str) -> Propuesta | None:
    """Reconoce alternancias explícitas de micrófono o audio en Discord."""
    t = normalizar(texto)
    if not re.search(r"\bdiscord\b", t):
        return None

    microfono = bool(re.search(r"\b(?:microfono|micro|mic)\b", t))
    audio = bool(re.search(r"\b(?:audio|audifonos|sordera|deafen)\b", t))
    alternar = bool(re.search(r"\b(?:alterna|alternar|toggle|cambia|cambiar)\b", t))
    if alternar and microfono:
        accion = "alternar_microfono"
    elif alternar and audio:
        accion = "alternar_sordera"
    else:
        return None

    return Propuesta(
        accion="control_discord_escritorio",
        parametros={"accion": accion},
        confianza=0.96,
    )


_RE_ELECCION_LIBRE = re.compile(
    r"\b("
    r"(?:de\s+|a\s+)?tu\s+(?:eleccion|elección|gusto|criterio)"
    r"|(?:la|el|lo|una|un|algo|alguna|algun|algún)\s+(?:que\s+)?(?:tu\s+|tú\s+)?(?:quieras|prefieras|elijas|escojas|decidas|te\s+guste|te\s+late|te\s+parezca|se\s+te\s+antoje)"
    r"|que\s+(?:tu\s+|tú\s+)?(?:quieras|prefieras|elijas|escojas|te\s+guste|te\s+late|se\s+te\s+antoje)"
    r"|elige\s+(?:tu|tú|una|un|la|el)|escoge\s+(?:tu|tú|una|un|la|el)"
    r"|sorprendeme|sorpréndeme|libre\s+albedr[ií]o|tu\s+decides|tú\s+decides|decide\s+(?:tu|tú)"
    r"|como\s+(?:tu\s+|tú\s+)?quieras|cualquier\s+(?:cancion|canción|rola|tema|video|cosa)"
    r")\b",
    re.IGNORECASE,
)


def _es_eleccion_libre(texto: str) -> bool:
    """Detecta si el usuario deja la elección a libre albedrío de Atenea."""
    return bool(_RE_ELECCION_LIBRE.search(str(texto or "")))


def interpretar_control_youtube(texto: str) -> Propuesta | None:
    """Envía búsquedas y órdenes de reproducción explícitas a YouTube."""
    if _es_eleccion_libre(texto):
        return None
    patrones = (
        (
            "buscar",
            (
                r"\b(?:busca|buscar|búscame|buscame|encuentra|encuéntrame|encuentrame)"
                r"\s+en\s+(?:youtube|yt)\b\s*[:\-]?\s*(.+)$",
                r"\b(?:busca|buscar|búscame|buscame|encuentra|encuéntrame|encuentrame)"
                r"\s+(.+?)\s+(?:en|para)\s+(?:youtube|yt)\b",
            ),
        ),
        (
            "reproducir",
            (
                r"\b(?:reproduce|reproducir|pon|poner|toca|ver)\s+"
                r"(?:(?:el|un)\s+)?(?:video\s+)?(?:de\s+)?"
                r"(.+?)\s+(?:en|de)\s+(?:youtube|yt)\b",
            ),
        ),
    )
    encontrado: tuple[str, str] | None = None
    for accion, expresiones in patrones:
        for expresion in expresiones:
            coincidencia = re.search(expresion, texto, re.IGNORECASE)
            if coincidencia:
                consulta = coincidencia.group(1).strip(" .,!?:;\"'")
                if consulta:
                    encontrado = accion, consulta
                    break
        if encontrado:
            break
    if not encontrado:
        return None

    navegador = re.search(r"\b(edge|brave)\b", texto, re.IGNORECASE)
    return Propuesta(
        accion="control_youtube",
        parametros={
            "accion": encontrado[0],
            "consulta": encontrado[1],
            "navegador": navegador.group(1).lower() if navegador else "edge",
        },
        confianza=0.96,
    )


def limpiar_termino_spotify(raw: str) -> str:
    """Quita sufijos de canal ('en Spotify') sin tocar el nombre de la canción."""
    t = normalizar(str(raw or "")).strip()
    t = re.sub(r"\s+(?:en|de)\s+la\s+app\s+de\s+spotify\s*$", "", t, flags=re.IGNORECASE)
    t = re.sub(r"\s+en\s+spotify\s*$", "", t, flags=re.IGNORECASE)
    t = re.sub(r"\s+spotify\s*$", "", t, flags=re.IGNORECASE)
    return t.strip(" .!?¿¡")


def limpiar_nombre_playlist(raw: str) -> str:
    """Limpia frases coloquiales, menciones de biblioteca o prefijos de playlist."""
    t = normalizar(str(raw or "")).strip(" .!?")
    t = re.sub(
        r"\s+(?:en\s+que\s+esta|que\s+esta\s+en|en|de)\s+mi\s+biblioteca\b.*$",
        "",
        t,
        flags=re.IGNORECASE,
    )
    t = re.sub(r"\s+en\s+spotify\b.*$", "", t, flags=re.IGNORECASE)
    t = re.sub(
        r"^(?:(?:mi|ni|la|el|esta|una)\s+)?(?:playlist|lista(?:\s+de\s+reproduccion)?)\s+(?:de\s+)?",
        "",
        t,
        flags=re.IGNORECASE,
    )
    t = re.sub(r"^(?:(?:de|la|el|los|las)\s+)+", "", t, flags=re.IGNORECASE).strip(" .!?")
    return t


_SUFIJOS_CORTESIA = re.compile(
    r"\s+(?:por\s+favor|porfa|porfis|plis|pls|please|gracias|te\s+lo\s+agradezco)$",
    re.IGNORECASE,
)


def extraer_tema_investigacion(texto: str) -> str:
    """Extrae únicamente el tema de una orden de investigación o búsqueda.

    Sin esta limpieza, la consulta enviada al buscador incluía la orden completa
    ("¿podrías investigarme los partidos de hoy?") y DuckDuckGo devolvía
    resultados de ortografía/conjugación del verbo en vez del tema pedido.
    """
    q = normalizar(texto)
    q = re.sub(r"[,¿?¡!.]+", " ", q).strip()
    q = _SUFIJOS_CORTESIA.sub("", q).strip()
    # Cortesías, vocativos y auxiliares al inicio.
    q = re.sub(
        r"^(?:(?:oye|hey|atenea|hola)\b[\s,]*)*"
        r"(?:(?:por\s+favor|porfa|porfis|plis|pls)\b[\s,]*)*"
        r"(?:(?:me\s+)?(?:puedes|podria|podrias|quieres|quiero\s+que)\b[\s,]*)*"
        r"(?:me\b[\s,]*)*",
        "",
        q,
        flags=re.IGNORECASE,
    )
    # Verbos de mando, incluidas las formas con "me/lo/los" pegado.
    q = re.sub(
        r"^(?:(?:investiga|investigar|averigua|averiguar|consulta|consultar|"
        r"busca|buscar|busques|encuentra|encontrar|localiza|localizar|"
        r"abre|abrir|dime|dimelo|dimelos|muestra|checa)(?:me|la|lo|los|las)?\b[\s,]*)+",
        "",
        q,
        flags=re.IGNORECASE,
    )
    # "investigarme por qué X" -> "X": el "por qué" es el conector de la
    # pregunta, no parte del tema que debe buscarse. Va antes de recortar
    # artículos para que "por qué el Razer..." también pierda el "el".
    q = re.sub(r"^(?:por\s+que|porque)\b[\s,]*", "", q, flags=re.IGNORECASE)
    # Destino de la búsqueda intercalado entre el verbo y el tema.
    q = re.sub(r"^(?:en\s+(?:internet|la\s+web|google)\b[\s,]*)+", "", q, flags=re.IGNORECASE)
    # Artículos, preguntas y preposiciones que no forman parte del tema.
    q = re.sub(
        r"^(?:(?:los|las|el|la|un|una|que|cuales|cual|sobre|de)\b[\s,]+)+",
        "",
        q,
        flags=re.IGNORECASE,
    )
    q = re.sub(r"\s+en\s+(?:internet|la\s+web|google)\s*$", "", q, flags=re.IGNORECASE)
    return q.strip(" .!?¿¡,")


# Una orden de investigación puede ser larga y llevar "por qué"; el atajo de
# conversación de Qwen no debe tragársela antes de que las reglas la vean.
_PATRON_ORDEN_INVESTIGAR = re.compile(
    r"^[\s,¿?¡!.]*"
    r"(?:(?:oye|hey|atenea|hola)\b[\s,¿?¡!.]*)*"
    r"(?:(?:por\s+favor|porfa|porfis|plis|pls|please)\b[\s,¿?¡!.]*)*"
    r"(?:(?:me\s+)?(?:puedes|podria|podrias|puede|quiere|quieres|ocupo|ocupa|necesito|necesita)\b[\s,¿?¡!.]*)*"
    r"(?:me\b[\s,¿?¡!.]*)*"
    r"(?:investiga(?:r|me|rme|mos|lo|la|los|las)?|averigua(?:r|me|rme|lo|la)?|consulta(?:r|me|rme|lo|la)?|busca(?:r|me|rme|mos|lo|la)?)\b",
    re.IGNORECASE,
)


def es_pedido_investigacion(texto: str) -> bool:
    """True si el mensaje pide explícitamente investigar/averiguar/buscar algo."""
    return bool(_PATRON_ORDEN_INVESTIGAR.match(normalizar(texto)))


_PREFIJOS_APERTURA = re.compile(
    r"^(?:(?:oye|hey|atenea|hola)\b\s*)*"
    r"(?:(?:por\s+favor|porfa|plis|pls)\b\s*)*"
    r"(?:(?:puedes|podrias|me\s+puedes|me\s+podrias|quiero\s+que)\b\s*)*"
    r"(?:me\b\s*)*"
    r"(?:a[bv]res?|a[bv]ras?|a[bv]rir|a[bv]reme|a[bv]rame|a[bv]rirme|desabres?|desabrir|lanzas?|lanzar|lanzame|ejecutas?|ejecutar|ejecutame|inicias?|iniciar|iniciame|pon|poner|ponme)\s+"
    r"(?:(?:la|el)\s+(?:app|aplicacion)\s+(?:de\s+)?)?"
    r"(?:(?:la|el|los|las)\s+)?",
    re.IGNORECASE,
)

NAVEGADORES_COMUNES = {"edge", "chrome", "firefox", "brave", "navegador", "browser", "internet"}
SITIOS_WEB_APERTURA = {
    "twitch", "youtube", "yt", "google", "twitter", "x", "reddit",
    "netflix", "github", "kick", "whatsapp", "chatgpt", "facebook",
    "instagram", "tiktok", "classroom", "gmail", "email", "mail", "correo", "correos", "drive", "docs",
    "sheets", "slides", "meet", "calendar", "notion", "claude",
    "figma", "canva", "espn",
}


_CONSULTA_PARTIDOS_PENDIENTE: dict[str, str] = {"consulta": ""}
_DOCUMENTO_PENDIENTE: dict[str, Any] = {"tema": "", "cant": 1, "detalles": ""}


def interpretar_documentos(texto: str) -> Propuesta | None:
    """Interpreta solicitudes para crear o redactar documentos Word o LaTeX/PDF con desambiguación."""
    t = normalizar(texto)
    t = re.sub(r"[,¿?¡!.]+", " ", t).strip()

    # Si hay una pregunta pendiente sobre el formato del documento (Word o LaTeX/PDF)
    if _DOCUMENTO_PENDIENTE.get("tema"):
        tema_prev = _DOCUMENTO_PENDIENTE["tema"]
        cant_prev = _DOCUMENTO_PENDIENTE.get("cant", 1)
        detalles_prev = _DOCUMENTO_PENDIENTE.get("detalles", "")
        # Caso A: El usuario prefiere Word
        if re.search(r"\b(?:word|docx|en word|en docx|el de word|hazlo en word|hazlos en word)\b", t, re.IGNORECASE):
            _DOCUMENTO_PENDIENTE["tema"] = ""
            if cant_prev > 1:
                docs = [
                    {"tipo": "word", "titulo": f"{tema_prev}_{i+1}", "contenido": f"Documento {i+1} sobre {tema_prev}.\n\n{detalles_prev}"}
                    for i in range(cant_prev)
                ]
                return Propuesta(accion="crear_documento", parametros={"tipo": "word", "titulo": tema_prev, "documentos": docs}, confianza=1.0)
            return Propuesta(accion="crear_documento", parametros={"tipo": "word", "titulo": tema_prev, "contenido": f"Documento sobre {tema_prev}.\n\n{detalles_prev}"}, confianza=1.0)

        # Caso B: El usuario prefiere LaTeX o PDF
        if re.search(r"\b(?:latex|tex|en latex|en tex|pdf|en pdf|el de latex|el de pdf|hazlo en latex|hazlo en pdf)\b", t, re.IGNORECASE):
            _DOCUMENTO_PENDIENTE["tema"] = ""
            tipo_sel = "pdf" if "pdf" in t.lower() else "latex"
            if cant_prev > 1:
                docs = [
                    {"tipo": tipo_sel, "titulo": f"{tema_prev}_{i+1}", "contenido": f"Documento {i+1} sobre {tema_prev}.\n\n{detalles_prev}"}
                    for i in range(cant_prev)
                ]
                return Propuesta(accion="crear_documento", parametros={"tipo": tipo_sel, "titulo": tema_prev, "documentos": docs}, confianza=1.0)
            return Propuesta(accion="crear_documento", parametros={"tipo": tipo_sel, "titulo": tema_prev, "contenido": f"Documento sobre {tema_prev}.\n\n{detalles_prev}"}, confianza=1.0)

    # Detectar si el usuario pide crear, redactar o hacer documentos
    es_peticion_doc = bool(
        re.search(
            r"\b(?:hazme|haz|crea|crear|genera|generar|redacta|redactar|elabora|elaborar|prepara|preparar)\b.*?\b(?:documentos?|archivos?\s+(?:word|docx|latex|tex|pdf))\b",
            t,
            re.IGNORECASE,
        )
        or re.search(
            r"\b(?:ocupo|necesito|quiero)\b.*?\b(?:haciendo|hacer|crear|generar|redactar)?\s+(?:el|un|los|dos|2)?\s*documentos?\b",
            t,
            re.IGNORECASE,
        )
        or re.search(
            r"\b(?:documentos?)\b.*?\b(?:en\s+word|en\s+latex|en\s+pdf|con\s+puras\s+imagenes|guion|guión)\b",
            t,
            re.IGNORECASE,
        )
    )
    if not es_peticion_doc:
        return None

    # Detectar cantidad
    m_cant = re.search(r"\b(?:(\d+)|dos|tres|cuatro)\s+documentos?\b", t, re.IGNORECASE)
    cant = 1
    if m_cant:
        val = m_cant.group(1) or m_cant.group(0).split()[0]
        mapa = {"dos": 2, "tres": 3, "cuatro": 4}
        cant = int(val) if val.isdigit() else mapa.get(val.lower(), 1)
    elif "dos" in t or "2" in t:
        cant = 2

    tema = "documento_tarea"
    m_tema = re.search(r"(?:sobre|de|tema|titulado|llamado)\s+([a-zA-Z0-9_\- ]{3,50})", texto, re.IGNORECASE)
    if m_tema:
        tema = re.sub(r"[^a-zA-Z0-9_\-]+", "_", m_tema.group(1).strip()).strip("_") or "documento"

    # Si especificó Word explícitamente
    if re.search(r"\b(?:word|docx)\b", t, re.IGNORECASE):
        if cant > 1:
            docs = [
                {"tipo": "word", "titulo": f"{tema}_{i+1}", "contenido": f"Documento {i+1} sobre {tema}.\n\nGenerado por Atenea para: {texto}"}
                for i in range(cant)
            ]
            return Propuesta(accion="crear_documento", parametros={"tipo": "word", "titulo": tema, "documentos": docs}, confianza=0.98)
        return Propuesta(accion="crear_documento", parametros={"tipo": "word", "titulo": tema, "contenido": f"Documento sobre {tema}.\n\nGenerado por Atenea para: {texto}"}, confianza=0.98)

    # Si especificó LaTeX explícitamente
    if re.search(r"\b(?:latex|tex)\b", t, re.IGNORECASE):
        if cant > 1:
            docs = [
                {"tipo": "latex", "titulo": f"{tema}_{i+1}", "contenido": f"Documento {i+1} sobre {tema}.\n\nGenerado por Atenea para: {texto}"}
                for i in range(cant)
            ]
            return Propuesta(accion="crear_documento", parametros={"tipo": "latex", "titulo": tema, "documentos": docs}, confianza=0.98)
        return Propuesta(accion="crear_documento", parametros={"tipo": "latex", "titulo": tema, "contenido": f"Documento sobre {tema}.\n\nGenerado por Atenea para: {texto}"}, confianza=0.98)

    # Si especificó PDF directamente
    if re.search(r"\b(?:pdf)\b", t, re.IGNORECASE):
        if cant > 1:
            docs = [
                {"tipo": "pdf", "titulo": f"{tema}_{i+1}", "contenido": f"Documento {i+1} sobre {tema}.\n\nGenerado por Atenea para: {texto}"}
                for i in range(cant)
            ]
            return Propuesta(accion="crear_documento", parametros={"tipo": "pdf", "titulo": tema, "documentos": docs}, confianza=0.98)
        return Propuesta(accion="crear_documento", parametros={"tipo": "pdf", "titulo": tema, "contenido": f"Documento sobre {tema}.\n\nGenerado por Atenea para: {texto}"}, confianza=0.98)

    # Si NO especificó formato -> Preguntar Word o LaTeX
    _DOCUMENTO_PENDIENTE["tema"] = tema
    _DOCUMENTO_PENDIENTE["cant"] = cant
    _DOCUMENTO_PENDIENTE["detalles"] = texto
    pregunta = (
        f"¿Prefieres que te haga {'los ' + str(cant) + ' documentos' if cant > 1 else 'el documento'} en Word (.docx) o en LaTeX (.tex / .pdf)?"
    )
    return Propuesta(
        accion="desambiguar",
        parametros={"pregunta": pregunta, "texto": texto},
        confianza=0.99,
    )


def interpretar_apertura_app(texto: str) -> Propuesta | None:
    """Interpreta solicitudes en lenguaje natural para abrir apps o sitios web."""
    t = normalizar(texto)
    t = re.sub(r"[,¿?¡!.]+", " ", t).strip()
    t = _SUFIJOS_CORTESIA.sub("", t).strip()

    # Si hay una pregunta pendiente sobre si abrir en navegador o decir por voz los partidos
    if _CONSULTA_PARTIDOS_PENDIENTE.get("consulta"):
        consulta_prev = _CONSULTA_PARTIDOS_PENDIENTE["consulta"]
        # Caso A: El usuario prefiere que se abra en el navegador
        if re.search(
            r"\b(abre|abrir|abremela|ábrela|abrela|abrelo|ábrelo|pestaña|pestana|navegador|en el navegador|en la pestaña|en internet|google|la pestaña|la pestana)\b",
            t,
            re.IGNORECASE,
        ):
            _CONSULTA_PARTIDOS_PENDIENTE["consulta"] = ""
            return Propuesta(accion="abrir_aplicacion", parametros={"app": "edge", "argumento": consulta_prev}, confianza=1.0)
        # Caso B: El usuario prefiere que Atenea se los diga por voz
        if re.search(
            r"\b(dimelo|dímelo|dimelos|dímelos|tu|tú|dimelos tu|dímelos tú|voz|por voz|habla|dime|cuentame|cuéntame|dilos|mejor tu|mejor tú)\b",
            t,
            re.IGNORECASE,
        ):
            _CONSULTA_PARTIDOS_PENDIENTE["consulta"] = ""
            return Propuesta(accion="buscar_internet", parametros={"consulta": consulta_prev}, confianza=1.0)

    # Preguntas o peticiones sobre partidos del día (fútbol, fútbol americano / NFL, NBA, etc.):
    # Si pide investigar/buscar o pregunta por partidos, abrir directamente las pestañas e investigar sin fricción
    if re.search(
        r"\b(?:partidos?|juegos?|encuentros?)\b.*\b(?:hoy|esta\s+tarde|esta\s+noche)\b"
        r"|\b(?:que|cuales|cuáles)\s+partidos?\b"
        r"|\bpartidos?\s+de\s+(?:futbol|fútbol|soccer|americano|nfl|nba|beisbol|béisbol|liga\s+mx|champions)\b"
        r"|\b(?:hoy|ahora|ma[nñ]ana|ayer|anoche|esta\s+(?:tarde|noche|semana)|"
        r"pr[oó]ximo|siguiente|cu[aá]ndo)\b.*"
        r"\b(?:partid(?:o|os)|jueg(?:o|os|an|ga|ara)|encuentros?|"
        r"resultad(?:o|os)|marcador|calendario|horario)\b"
        r"|\b(?:partid(?:o|os)|jueg(?:o|os|an|ga|ara)|encuentros?|"
        r"resultad(?:o|os)|marcador|calendario|horario)\b.*"
        r"\b(?:hoy|ahora|ma[nñ]ana|ayer|anoche|esta\s+(?:tarde|noche|semana)|"
        r"pr[oó]ximo|siguiente|cu[aá]ndo)\b",
        t,
        re.IGNORECASE,
    ):
        # El buscador recibe solo el tema, nunca la orden completa ("podrías investigarme...").
        tema = extraer_tema_investigacion(texto) or t
        # Si incluye una orden de investigar, buscar o abrir, ir directo a investigar y abrir pestañas
        if re.search(r"\b(?:investig(?:a|ar|ame|es)?|bus(?:ca|car|came|ques)?|averigua(?:me)?|abre|abrir|ábreme|abreme)\b", t, re.IGNORECASE):
            _CONSULTA_PARTIDOS_PENDIENTE["consulta"] = ""
            return Propuesta(
                accion="investigar_y_abrir",
                parametros={"query": tema, "open_results": True, "max_results": 3, "tipo": "web"},
                confianza=0.98,
            )
        # Para preguntas abiertas, también investigar y abrir pestañas directamente para máxima agilidad
        _CONSULTA_PARTIDOS_PENDIENTE["consulta"] = ""
        return Propuesta(
            accion="investigar_y_abrir",
            parametros={"query": tema, "open_results": True, "max_results": 3, "tipo": "web"},
            confianza=0.98,
        )

    # Investigación general con cortesía y "por qué": "¿podrías investigarme
    # por qué el Razer Seiren V2 Pro...?". Antes caía en conversación por ser
    # una pregunta larga; debe abrir fuentes web, nunca una app antigua.
    if es_pedido_investigacion(texto):
        tema = extraer_tema_investigacion(texto)
        if tema and not any(
            w in tema.lower()
            for w in ("cancion", "canción", "playlist", "lista", "musica", "música", "album", "álbum")
        ):
            return Propuesta(
                accion="investigar_y_abrir",
                parametros={"query": tema, "open_results": True, "max_results": 3, "tipo": "web"},
                confianza=0.96,
            )

    # Caso 0: "investiga / averigua / consulta <tema>" (búsqueda web directa)
    m_inv = re.match(
        r"^(?:(?:oye|hey|atenea|hola)\b\s*)*(?:me\b\s*)?(?:investiga(?:me)?|averigua(?:me)?|consulta(?:me)?)\s+(?:en\s+(?:internet|la\s+web|google)\s+)?(.+)",
        t,
        re.IGNORECASE,
    )
    if m_inv:
        arg = extraer_tema_investigacion(texto)
        if arg and not any(w in arg.lower() for w in ("cancion", "canción", "playlist", "lista", "musica", "música", "album", "álbum")):
            return Propuesta(accion="buscar_internet", parametros={"consulta": arg}, confianza=0.95)

    # Preguntas por las fuentes de la última investigación
    if re.search(
        r"\b(?:cuales\s+(?:fueron\s+)?(?:tus\s+)?fuentes|dime\s+(?:las\s+)?fuentes|dame\s+(?:las\s+)?fuentes|"
        r"de\s+donde\s+(?:lo\s+)?(?:sacaste|obtuviste|investigaste)|donde\s+lo\s+(?:viste|buscaste|investigaste))\b",
        t,
    ):
        return Propuesta(accion="buscar_internet", parametros={"consulta": "__fuentes__"}, confianza=0.95)

    # Preguntas de actualidad deportiva ("cómo les fue en el partido de hoy", "quién ganó ayer")
    if re.search(
        r"\b(?:como\s+(?:les|le|nos)\s+(?:fue|va|ha\s+ido|quedo)|"
        r"quien\s+(?:gano|gan[oó]|va\s+ganando)|"
        r"cuanto\s+quedo|como\s+quedo|"
        r"resultado\s+del?\s+(?:partido|juego)|"
        r"marcador\s+del?\s+(?:partido|juego))\b"
        r".*\b(?:partido|juego|encuentro|hoy|ayer|anoche|equipo|liga|futbol|fútbol|soccer|nfl|nba|mlb|"
        r"tigres|america|am[eé]rica|monterrey|chivas|pumas|cruz\s+azul|rayados|le[oó]n|toluca|santos|pachuca|"
        r"mazatl[aá]n|necaxa|quer[eé]taro|atlas|ju[aá]rez|puebla|tijuana|san\s+luis)\b",
        t,
        re.IGNORECASE,
    ) or re.search(
        r"\b(?:como\s+(?:les|le)\s+fue\s+(?:hoy|ayer|anoche))\b",
        t,
        re.IGNORECASE,
    ) or re.search(
        r"\b(?:resultado|marcador|como\s+quedo|cuanto\s+quedo|quien\s+gano)\b.*\b(?:partido|juego|encuentro)\b",
        t,
        re.IGNORECASE,
    ):
        tema = extraer_tema_investigacion(texto) or t
        return Propuesta(
            accion="investigar_y_abrir",
            parametros={"query": tema, "open_results": True, "max_results": 4, "tipo": "web"},
            confianza=0.95,
        )

    # Casos estilo "en el navegador <sitio/cosa>" (ej: "en el navegador youtube", "en el navegador abre twitch")
    m_en_nav = re.match(
        r"^(?:(?:oye|hey|atenea|hola)\b\s*)*(?:en|con)\s+(?:el\s+)?(edge|chrome|firefox|brave|navegador|browser|internet)\s+(?:(?:y|e)\s+(?:abre|pon)\s+|que\s+abras?\s+|abre\s+)?(.+)",
        t,
        re.IGNORECASE,
    )
    if m_en_nav:
        nav = m_en_nav.group(1).strip()
        app = "edge" if nav in ("navegador", "browser", "internet", "edge") else nav
        arg = m_en_nav.group(2).strip()
        return Propuesta(accion="abrir_aplicacion", parametros={"app": app, "argumento": arg}, confianza=0.95)

    m = _PREFIJOS_APERTURA.match(t)
    if not m:
        return None

    verbo = m.group(0).lower()
    resto = t[m.end():].strip()
    if not resto:
        return None

    # Si el resto habla de grabación de pantalla, no es apertura de app
    if any(k in resto for k in ("grabacion", "grabar", "pantalla", "escritorio")):
        return None

    # Si el verbo fue 'pon / poner', solo es app si no apunta a canciones/música/playlists
    if any(verbo.strip().startswith(v) for v in ("pon", "poner", "ponme")):
        terminos = resto.split()
        primer = terminos[0] if terminos else ""
        if primer in ("la", "el", "los", "las") and len(terminos) > 1:
            primer = terminos[1]
        if primer in ("cancion", "musica", "playlist", "pista", "track", "cola", "algo"):
            return None
        apps_conocidas_pon = {"spotify", "calculadora", "calc", "obs", "bloc", "notas", "notepad", "discord", "steam"}
        if primer not in apps_conocidas_pon and primer not in NAVEGADORES_COMUNES and primer not in SITIOS_WEB_APERTURA:
            return None

    # Caso 1: "abre <sitio/cosa> en <navegador>" (ej: "abre twitch en edge")
    m_en = re.search(r"\s+en\s+(?:el\s+)?(edge|chrome|firefox|brave|navegador)\b", resto)
    if m_en:
        nav = m_en.group(1).strip()
        app = "edge" if nav in ("navegador", "edge") else nav
        arg = resto[:m_en.start()].strip()
        return Propuesta(accion="abrir_aplicacion", parametros={"app": app, "argumento": arg}, confianza=0.95)

    # Caso especial Spotify: "abre <cancion/album/playlist> en spotify"
    m_en_spot = re.search(r"\s+en\s+spotify\b", resto, re.IGNORECASE)
    if m_en_spot:
        sub_arg = resto[:m_en_spot.start()].strip()
        if any(w in sub_arg.lower() for w in ("playlist", "lista", "biblioteca")):
            pl = limpiar_nombre_playlist(sub_arg)
            if pl:
                return Propuesta(accion="spotify_reproducir", parametros={"playlist": pl}, confianza=0.95)
        return Propuesta(accion="abrir_aplicacion", parametros={"app": "spotify", "argumento": sub_arg}, confianza=0.95)

    # Caso 2: "abre <navegador> con/y/e abre/busca/investiga/averigua/revisa <sitio/tema>" (ej: "abre el navegador e investiga como van los steelers")
    m_nav = re.match(
        r"^(edge|chrome|firefox|brave|navegador|browser|internet)\s+"
        r"(?:(?:y|e)\s+(?:abre\s+|pon\s+|busca\s+|investiga\s+|averigua\s+|consulta\s+|revisa\s+)?|con\s+)"
        r"(.+)",
        resto,
        re.IGNORECASE,
    )
    if m_nav:
        nav = m_nav.group(1).strip()
        app = "edge" if nav in ("navegador", "browser", "internet", "edge") else nav
        arg = m_nav.group(2).strip()
        return Propuesta(accion="abrir_aplicacion", parametros={"app": app, "argumento": arg}, confianza=0.95)

    # Caso 3: "abre <app> y reproduce/pon/abre/busca <arg>" (ej: "abres spotify y reproducen mi playlist de banda")
    m_con = re.search(
        r"\s+(?:y\s+(?:(?:que\s+)?(reproduce[ns]?|(?:que\s+)?reproduzca[ns]?|reproduceme|reproducir|pon(?:es|me)?|poner|toca[ns]?|toque[ns]?|tocar|tocame)|(?:que\s+)?(a[bv]re[ns]?|a[bv]ra[ns]?|a[bv]rir|a[bv]reme)|(busca[ns]?|buscar))|con)\s+(?:a\s+)?",
        resto,
        re.IGNORECASE,
    )
    if m_con:
        app_raw = resto[:m_con.start()].strip()
        arg_raw = resto[m_con.end():].strip()
        verbo_2 = m_con.group(1) or m_con.group(2) or m_con.group(3) or ""
        solo_abrir = bool(re.match(r"^a[bv]r", verbo_2.lower())) if verbo_2 else False
        if "spotify" in app_raw:
            pl_limpia = limpiar_nombre_playlist(arg_raw)
            es_playlist = any(w in arg_raw.lower() for w in ("playlist", "lista", "biblioteca"))
            if not es_playlist and pl_limpia:
                try:
                    from skills.spotify import (
                        _normalizar,
                        buscar_mejor_playlist,
                        obtener_playlists_locales,
                    )
                    locales = obtener_playlists_locales()
                    matches = buscar_mejor_playlist(_normalizar(pl_limpia), locales)
                    if matches:
                        mejor = matches[0]
                        nom_norm = _normalizar(mejor["nombre"])
                        cand_norm = _normalizar(pl_limpia)
                        es_usuario = not mejor.get("uri", "").startswith("spotify:playlist:37i")
                        if (
                            cand_norm == nom_norm
                            or (es_usuario and (cand_norm in nom_norm or nom_norm in cand_norm))
                            or (nom_norm.startswith(cand_norm) and len(cand_norm) >= 3)
                        ):
                            es_playlist = True
                except Exception:
                    pass
            if es_playlist and pl_limpia:
                params: dict[str, Any] = {"playlist": pl_limpia}
                if solo_abrir:
                    params["solo_abrir"] = True
                return Propuesta(
                    accion="spotify_reproducir",
                    parametros=params,
                    confianza=0.95,
                )
            return Propuesta(
                accion="abrir_aplicacion",
                parametros={"app": "spotify", "argumento": arg_raw},
                confianza=0.95,
            )
    else:
        app_raw = resto.strip()
        arg_raw = ""

    # Quitar contexto de lugar del usuario ("en mi computadora/pc/laptop")
    # para no tragarnos una frase entera como nombre de app.
    app_raw = re.sub(
        r"\s+(?:en|desde)\s+(?:mi|la|el)\s+(?:computadora|computador|pc|ordenador|laptop|escritorio|maquina|m[?a]quina)\b.*$",
        "", app_raw, flags=re.IGNORECASE,
    ).strip()
    app_raw = re.sub(r"\s+(?:por\s+favor|porfa|plis|please)\s*$", "", app_raw, flags=re.IGNORECASE).strip()
    # "abre notion para ver mis pendientes" -> app=notion (cola = intenci?n, no nombre)
    m_para = re.match(r"^(\S+)\s+(?:para|a|y\s+(?:ver|revisar|checar|mirar|hacer|abrir))\b", app_raw, re.IGNORECASE)
    if m_para and _slug(m_para.group(1)):
        cola = app_raw[m_para.end():].strip()
        if not cola.lower().startswith(("http://", "https://", "www.")):
            app_raw = m_para.group(1).strip()

    # Normalizar app_raw
    if "calculadora" in app_raw or app_raw in ("calc", "calculator"):
        app = "calculadora"
    elif any(k in app_raw for k in ("bloc", "notas", "notepad")):
        app = "bloc_de_notas"
    elif "obs" in app_raw:
        app = "obs"
    elif app_raw == "spotify" or app_raw.startswith("spotify "):
        app = "spotify"
        if app_raw.startswith("spotify ") and not arg_raw:
            arg_raw = app_raw[8:].strip()
    elif "discord" in app_raw:
        app = "discord"
    elif "steam" in app_raw:
        app = "steam"
    elif app_raw in NAVEGADORES_COMUNES:
        app = "edge" if app_raw in ("navegador", "browser", "internet") else app_raw
    elif app_raw in SITIOS_WEB_APERTURA or app_raw.startswith("http://") or app_raw.startswith("https://") or app_raw.startswith("www."):
        app = "edge"
        arg_raw = app_raw
    else:
        app = _slug(app_raw)

    # Si la "app" capturada es en realidad una orden/comando (no una app),
    # no forzar abrir_aplicacion: dejar que el agente/otro manejador lo resuelva.
    if app and re.search(r"(?:^|_)(comando|terminal|pytest|python|pip|npm|git|script|powershell|cmd)(?:_|$)", app):
        return None

    if not app:
        return None

    params: dict[str, Any] = {"app": app}
    if arg_raw:
        params["argumento"] = arg_raw

    return Propuesta(
        accion="abrir_aplicacion",
        parametros=params,
        confianza=0.95,
    )


def interpretar_orbe(texto: str) -> Propuesta | None:
    """Color, posición, tamaño o visibilidad de la esfera: requiere orden explícita."""
    t = normalizar(texto).rstrip("_")
    if not t or "?" in str(texto):
        return None
    # "¿por qué tu orbe está rojo?" es conversacion, no un cambio.
    if re.match(r"^(?:por\s+que|que|como|cuando|donde|cual|quien)\b", t):
        return None

    # Si no tiene cambio de color explícito, evaluamos movimiento directo / cursor autónomo
    if not estado_orbe.emocion_en_texto(t):
        cmd_mov = estado_orbe.parsear_comando_movimiento_esfera(texto, aplicar=False)
        if cmd_mov is not None:
            params: dict[str, Any] = {"flotante": True}
            if cmd_mov.get("tipo") == "delta":
                params["dx"] = cmd_mov.get("dx", 0.0)
                params["dy"] = cmd_mov.get("dy", 0.0)
            elif cmd_mov.get("tipo") == "libre":
                params["deriva"] = bool(cmd_mov.get("deriva", True))
            elif cmd_mov.get("tipo") == "posicion":
                params["posicion"] = cmd_mov.get("estado", {}).get("posicion", "centro")
            elif cmd_mov.get("tipo") == "visibilidad":
                params["flotante"] = cmd_mov.get("estado", {}).get("flotante", True)
            elif cmd_mov.get("tipo") == "tamano":
                params["tamano"] = cmd_mov.get("estado", {}).get("tamano", 144)
            if "mensaje" in cmd_mov:
                params["respuesta_directa"] = cmd_mov["mensaje"]
            return Propuesta(
                accion="control_orbe",
                parametros=params,
                confianza=0.98,
            )

    tiene_sujeto_orbe = bool(re.search(r"\b(orbe|esfera|esferita|orb)\b", t))
    tiene_orden_color = bool(
        re.search(
            r"\b(?:ponte|ponerte|cambia(?:r|te)?|pon(?:me)?)\s+(?:de\s+color|tu\s+color|el\s+color)\b",
            t,
        )
    )
    if not (tiene_sujeto_orbe or tiene_orden_color):
        return None
    if re.search(
        r"\b(?:no|nunca|sin)\s+(?:pon|cambia|cambiar|deja|fija|muestra|"
        r"saca|sacar|mueve|mover|oculta|ocultar|guarda|guardar|esconde|esconder)\b",
        t,
    ):
        return None

    automatico = bool(
        re.search(r"\b(automatico|auto|normal|como antes|por defecto|original)\b", t)
    )
    posicion = estado_orbe.posicion_en_texto(t)
    tamano = estado_orbe.tamano_en_texto(t)
    flotante: bool | None = None
    if re.search(r"\b(oculta|ocultar|guarda|guardar|esconde|esconder|devuelve|devolver)\b", t):
        flotante = False
    elif re.search(r"\b(saca|sacar|desacopla|desacoplar|flota|flotante)\b", t):
        flotante = True
    elif re.search(r"\b(muestra|mostrar)\b", t) and not estado_orbe.emocion_en_texto(t):
        flotante = True

    if automatico:
        emocion = "automatico"
        duracion = 0
    else:
        mando = re.search(
            r"\b(pon|pone|ponte|ponerte|ponme|ponerme|cambia|cambiar|cambiale|cambiate|deja|dejar|fija|fijar|"
            r"muestra|mostrar|configura|configurar|establece|establecer|viste|vestir|"
            r"quiero|deseo|me gustaria|saca|sacar|desacopla|desacoplar|oculta|ocultar|"
            r"guarda|guardar|esconde|esconder|mueve|mover|muevela|lleva|llevar|pasa|"
            r"pasar|haz|hazla|agranda|agrandar|achica|achicar|ajusta|ajustar)\b",
            t,
        )
        if not (mando or re.match(r"^(?:orbe|esfera|esferita|orb)\b", t)):
            return None
        emocion = estado_orbe.emocion_en_texto(t)
        duracion = estado_orbe.duracion_en_texto(t) or 30 if emocion else 0
        if not emocion and not posicion and not tamano and flotante is None:
            return None

    parametros: dict[str, Any] = {}
    if emocion:
        parametros["emocion"] = emocion
        parametros["duracion"] = duracion
    if posicion:
        parametros["posicion"] = posicion
        if flotante is None:
            flotante = True
    if tamano:
        parametros["tamano"] = tamano
    if flotante is not None:
        parametros["flotante"] = flotante

    return Propuesta(
        accion="control_orbe",
        parametros=parametros,
        confianza=0.96,
    )


def interpretar_medios(texto: str) -> Propuesta | None:
    """Acciones nuevas del catálogo (listas cerradas), deterministas y seguras."""
    t = normalizar(texto).rstrip("_")
    if not t or _RECHAZO_MEDIOS.search(t):
        return None

    # 0. Selección de resultado previo de Spotify: "la 1/2/3", "pon la primera", etc.
    # Debe ser una orden clara de selección (comando aislado o con verbo de reproducción explícito),
    # NUNCA números casuales dentro de una conversación como "tres monitores" o "tengo dos dudas".
    m_sel = re.search(
        r"^(?:(?:pon(?:me)?|reproduce|toca|elige|selecciona)\s+)?(?:(?:la|el|opcion|opción|cancion|canción|numero|número)\s+)*(primera|segunda|tercera|[123]|uno|dos|tres)(?:\s+(?:en|a)?\s*la\s*cola)?$"
        r"|\b(?:pon(?:me)?|reproduce|toca|elige|selecciona)\s+(?:(?:la|el|opcion|opción|cancion|canción|numero|número)\s+)*(primera|segunda|tercera|[123]|uno|dos|tres)\b"
        r"|\b(?:opcion|opción)\s+([123]|uno|dos|tres)\b",
        t,
        re.IGNORECASE,
    )
    if m_sel and not _PLAYLIST.search(t):
        val_sel = next((g for g in m_sel.groups() if g), None)
        if val_sel:
            mapa = {"primera":"1","uno":"1","1":"1","segunda":"2","dos":"2","2":"2","tercera":"3","tres":"3","3":"3"}
            cola = bool(re.search(r"\b(?:a|en)\s+la\s+cola\b|\bagrega(?:la)?\b|\bponla\s+en\s+cola\b|\bcola\b", t))
            params = {"opcion": mapa.get(val_sel, val_sel)}
            if cola:
                params["cola"] = True
            return Propuesta(accion="spotify_reproducir", parametros=params, confianza=0.9)

    # 0b. Buscar canciones en Spotify y mostrar opciones
    m_busca = re.search(r"\b(?:busca(?:me)?|buscame|encuentra(?:me)?|buscar)\s+(?:la\s+cancion\s+|cancion\s+|tema\s+)?(.+?)\s+(?:en\s+spotify|de\s+spotify)\b", t)
    if not m_busca:
        m_busca = re.search(r"\b(?:busca(?:me)?|buscame|encuentra(?:me)?|buscar)\s+en\s+spotify\s+(.+)$", t)
    if m_busca:
        q = m_busca.group(1).strip(" .!?")
        if q:
            return Propuesta(accion="spotify_reproducir", parametros={"cancion": q, "buscar": True}, confianza=0.95)

    # 1. Cola de reproducción en Spotify
    if _es_eleccion_libre(t):
        return None
    if _COLA_ELIPTICA.search(t):
        return Propuesta(
            accion="spotify_reproducir",
            parametros={"cola": True},
            confianza=0.95,
        )
    m_cola = _COLA_SPOTIFY.search(t) or _COLA_SPOTIFY_INVERTIDA.search(t)
    if m_cola:
        raw = m_cola.group(1).strip(" .!?")
        # Limpiar prefijos/sufijos de relleno como "en spotify la cancion de ..."
        raw = re.sub(
            r"^(?:(?:en|a|de)\s+spotify\s+)?(?:(?:la\s+)?cancion\s+(?:de\s+)?|(?:el\s+)?tema\s+(?:de\s+)?|(?:la\s+)?rola\s+(?:de\s+)?|la\s+de\s+)+",
            "",
            raw,
            flags=re.IGNORECASE,
        ).strip(" .!?")
        raw = re.sub(r"\s+(?:en|de)\s+spotify$", "", raw, flags=re.IGNORECASE).strip(" .!?")
        cancion, artista = "", ""
        m_art = re.match(r"^(.+?)\s+(?:de|del)\s+(.+)$", raw, flags=re.IGNORECASE)
        if m_art:
            cancion = m_art.group(1).strip(" .!?")
            artista = m_art.group(2).strip(" .!?")
        else:
            cancion = raw
        if cancion:
            return Propuesta(
                accion="spotify_reproducir",
                parametros={"cancion": cancion, "artista": artista, "cola": True},
                confianza=0.95,
            )

    # 2. Playlist Spotify explícita
    m = _PLAYLIST.search(t)
    if m:
        verbo = m.group(1).lower()
        solo_abrir = bool(re.match(r"^a[bv]r", verbo))
        nombre_raw = m.group(2).strip(" .!?")
        nombre = limpiar_nombre_playlist(nombre_raw)
        if 1 <= len(nombre) <= 120 and re.fullmatch(r"[a-z0-9 _\-&']+", nombre):
            params: dict[str, Any] = {"playlist": nombre}
            if solo_abrir:
                params["solo_abrir"] = True
            return Propuesta(
                accion="spotify_reproducir",
                parametros=params,
                confianza=0.9,
            )
        return None

    # 2b. Playlist de Spotify nombrada directamente (ej: "reproduce banda", "pon gym", "abre banda")
    m_dir = _PLAYLIST_DIRECTA.match(t)
    if m_dir:
        verbo = m_dir.group(1).lower()
        cand_raw = m_dir.group(2).strip(" .!?")
        cand = limpiar_nombre_playlist(cand_raw)
        apps_a_ignorar = {
            "calculadora", "calc", "calculator", "obs", "bloc", "notas",
            "notepad", "discord", "steam", "spotify", "camara", "reloj",
            "edge", "chrome", "firefox", "brave", "navegador", "browser",
            "twitch", "youtube", "yt", "google", "twitter", "x", "reddit",
            "netflix", "github", "kick", "whatsapp", "chatgpt", "facebook",
            "instagram", "tiktok"
        }
        if cand not in apps_a_ignorar and len(cand) >= 2:
            try:
                from skills.spotify import (
                    _normalizar,
                    buscar_mejor_playlist,
                    obtener_playlists_locales,
                )
                locales = obtener_playlists_locales()
                matches = buscar_mejor_playlist(_normalizar(cand), locales)
                if matches:
                    mejor = matches[0]
                    nom_norm = _normalizar(mejor["nombre"])
                    cand_norm = _normalizar(cand)
                    es_usuario = not mejor.get("uri", "").startswith("spotify:playlist:37i")
                    coincide = (
                        cand_norm == nom_norm
                        or (es_usuario and (cand_norm in nom_norm or nom_norm in cand_norm))
                        or (nom_norm.startswith(cand_norm) and len(cand_norm) >= 3)
                    )
                    if coincide:
                        solo_abrir = bool(re.match(r"^a[bv]r", verbo))
                        params = {"playlist": cand}
                        if solo_abrir:
                            params["solo_abrir"] = True
                        return Propuesta(
                            accion="spotify_reproducir",
                            parametros=params,
                            confianza=0.9,
                        )
            except Exception:
                pass

    # 3. Canción específica Spotify (ej: "reproduce la canción de rompe de daddy yankee")
    m_cancion = _CANCION_SPOTIFY.search(t)
    if m_cancion:
        raw = limpiar_termino_spotify(m_cancion.group(1))
        cancion, artista = "", ""
        if " de " in raw:
            partes = raw.split(" de ", 1)
            cancion = partes[0].strip()
            artista = limpiar_termino_spotify(partes[1])
        else:
            cancion = raw
        if cancion:
            return Propuesta(
                accion="spotify_reproducir",
                parametros={"cancion": cancion, "artista": artista, "cola": False},
                confianza=0.95,
            )

    # 4. Canción con artista (ej: "pon rompe de daddy yankee en spotify")
    m_art = _CANCION_CON_ARTISTA.search(t)
    if m_art and ("spotify" in t or "cancion" in t or "musica" in t):
        cancion = limpiar_termino_spotify(m_art.group(1))
        artista = limpiar_termino_spotify(m_art.group(2))
        if cancion and artista:
            return Propuesta(
                accion="spotify_reproducir",
                parametros={"cancion": cancion, "artista": artista, "cola": False},
                confianza=0.95,
            )

    # 5. Canción general en Spotify
    m_spot = _EN_SPOTIFY.search(t)
    if m_spot:
        raw = m_spot.group(1).strip(" .!?")
        cancion, artista = "", ""
        if " de " in raw:
            partes = raw.split(" de ", 1)
            cancion = partes[0].strip()
            artista = partes[1].strip()
        else:
            cancion = raw
        if cancion:
            return Propuesta(
                accion="spotify_reproducir",
                parametros={"cancion": cancion, "artista": artista, "cola": False},
                confianza=0.95,
            )

    if _ANTERIOR.search(t):
        return Propuesta(
            accion="control_multimedia", parametros=_params_medios("anterior", texto), confianza=0.9
        )
    if _SIGUIENTE.search(t):
        return Propuesta(
            accion="control_multimedia", parametros=_params_medios("siguiente", texto), confianza=0.9
        )
    if _SILENCIAR.search(t):
        return Propuesta(
            accion="control_multimedia", parametros={"accion": "silenciar"}, confianza=0.9
        )

    m = _APP_PROP.search(t)
    if m:
        app = _app_id(m.group(1))
        if app:
            return Propuesta(accion="proponer_app", parametros={"app": app}, confianza=0.9)
        return None

    m_vol = _VOL_PORCENTAJE.search(t)
    if m_vol:
        val = m_vol.group(1) or m_vol.group(2) or m_vol.group(3) or m_vol.group(4)
        if val == "maximo":
            nivel = 100
        elif val == "minimo":
            nivel = 0
        else:
            try:
                nivel = int(val)
            except (ValueError, TypeError):
                nivel = -1
        if 0 <= nivel <= 100:
            return Propuesta(
                accion="control_multimedia",
                parametros={"accion": "fijar_volumen", "nivel": nivel},
                confianza=0.95,
            )
    m_vol_n = _VOL_NUMERO.search(t)
    if m_vol_n:
        try:
            valn = m_vol_n.group(1) or m_vol_n.group(2)
            nivel = int(valn)
        except Exception:
            nivel = -1
        if 0 <= nivel <= 100:
            return Propuesta(
                accion="control_multimedia",
                parametros={"accion": "fijar_volumen", "nivel": nivel},
                confianza=0.95,
            )

    if _VOL_SUBIR.search(t):
        return Propuesta(
            accion="control_multimedia", parametros={"accion": "subir_volumen"}, confianza=0.9
        )
    if _VOL_BAJAR.search(t):
        return Propuesta(
            accion="control_multimedia", parametros={"accion": "bajar_volumen"}, confianza=0.9
        )
    # "play/pausa/para" con OBS o grabación es control de grabación, no multimedia.
    contexto_grabacion = bool(re.search(r"\bobs\b", t) or re.search(r"\bgrab", t))
    if _REANUDAR.search(t):
        if not contexto_grabacion:
            return Propuesta(
                accion="control_multimedia", parametros=_params_medios("reanudar", texto), confianza=0.9
            )
        return None
    if _PAUSAR.search(t):
        if not contexto_grabacion:
            return Propuesta(
                accion="control_multimedia", parametros=_params_medios("pausar", texto), confianza=0.9
            )
        return None
    return None


_EXT_ANALIZABLE = re.compile(
    r"\.(?:exe|dll|sys|bin|so|dylib|scr|com|zip|7z|rar|tar|gz|torrent|rpf|xvd|ttpf|json|md|txt|py|js|ts|pdf|docx?)\b",
    re.IGNORECASE,
)
_CONECTORES_RUTA = re.compile(
    r"\s+(?:y|e|con|para|por|de|del|la|el|las|los|que|en|segun|según)\b", re.IGNORECASE
)


def _limpiar_ruta(valor: str) -> str:
    return (valor or "").strip().rstrip(".,;:!?)]}\"' ")


def _extraer_ruta_seguridad(texto: str, carpeta_base: str = "") -> str:
    """Extrae rutas de archivos o carpetas, incluso con espacios.

    ``carpeta_base`` permite resolver rutas relativas al proyecto activo. Se
    prioriza una ruta absoluta sobre un texto entre comillas que no parezca
    una ruta (antes eso capturaba frases como "modo razonamiento máximo").
    """
    texto = texto or ""
    candidatas: list[str] = []

    # 1. Rutas absolutas de Windows (con espacios). Se corta en conectores para
    #    no arrastrar "y luego haz esto".
    for m in re.finditer(r"[a-zA-Z]:\\(?:[^<>|\"'\r\n,;]+)", texto):
        valor = _CONECTORES_RUTA.split(m.group(), maxsplit=1)[0]
        candidatas.append(_limpiar_ruta(valor))

    # 2. Rutas entre comillas: solo si parecen ruta o archivo.
    for m in re.finditer(r"['\"]([^'\"]+)['\"]", texto):
        valor = _limpiar_ruta(m.group(1))
        if re.match(r"^(?:[a-zA-Z]:[\\/]|\.{0,2}[\\/])", valor) or _EXT_ANALIZABLE.search(valor):
            candidatas.append(valor)

    # 3. Nombres de archivo con extensión conocida (pueden tener espacios).
    for m in re.finditer(
        r"(?<![\w\\/])([^\s\"'<>,;]+?\.(?:exe|dll|sys|bin|zip|7z|rar|torrent|rpf|xvd|ttpf|json|md|txt|py|pdf|docx?))\b",
        texto,
        re.IGNORECASE,
    ):
        candidatas.append(_limpiar_ruta(m.group(1)))

    # 4. Forma clásica "en/de/archivo/carpeta/ruta <segmento>".
    m_rel = re.search(r"(?:en|de|archivo|carpeta|ruta|fichero)\s+([a-zA-Z0-9_\-\.\/\\]+)", texto)
    if m_rel:
        segmento = _limpiar_ruta(m_rel.group(1))
        if segmento.lower() not in {"de", "la", "el", "los", "las", "del", "en", "con", "un", "una", "este", "esta"}:
            candidatas.append(segmento)

    for valor in candidatas:
        if not valor:
            continue
        if not re.match(r"^(?:[a-zA-Z]:[\\/]|\.{0,2}[\\/])", valor):
            if carpeta_base:
                resuelto = str(Path(carpeta_base).expanduser() / valor)
                if Path(resuelto).exists() or _EXT_ANALIZABLE.search(valor):
                    return resuelto
                continue
            if not (Path(valor).exists() or "/" in valor or "\\" in valor):
                # Un nombre suelto sin extensión conocida no es una ruta fiable.
                continue
        return str(Path(valor).expanduser())
    return ""


def _carpeta_del_contexto(contexto: Any) -> str:
    """Carpeta del proyecto activo, si el orquestador la proporcionó."""
    if not isinstance(contexto, dict):
        return ""
    for clave in ("carpeta_proyecto", "carpeta", "ruta_proyecto", "carpeta_actual"):
        valor = str(contexto.get(clave) or "").strip()
        if valor:
            return valor
    return ""


def _accion_para_ruta(ruta: str, t: str) -> str:
    """Elige la skill de inspección según la extensión o el tipo de mención."""
    bajo = (ruta or "").lower()
    if bajo.endswith(".torrent"):
        return "inventariar_torrent"
    if bajo.endswith((".zip", ".7z", ".rar", ".tar", ".gz")):
        return "inventariar_zip"
    if _EXT_ANALIZABLE.search(bajo) and any(
        bajo.endswith(ext) for ext in (".exe", ".dll", ".sys", ".bin", ".so", ".dylib", ".scr", ".com")
    ):
        return "analizar_binario"
    if re.search(r"\b(?:virus|malware|amenaza|infeccion|infección|seguridad)\b", t):
        return "escanear_carpeta"
    if Path(ruta).is_dir() or not Path(ruta).suffix:
        return "listar_archivos"
    return "analizar_binario"


def interpretar_conversion_documentos(t: str, texto: str) -> Propuesta | None:
    """Interpreta intenciones de convertir archivos o documentos (individual o por lotes a PDF)."""
    if not re.search(r"\b(?:convierte|convertir|transforma|transformar|pasa|pasar)\b", t):
        return None

    # Detectar lote / varios archivos / carpeta
    es_lote = bool(
        re.search(r"\b(?:varios\s+archivos|todos\s+los\s+archivos|por\s+lote|en\s+lote|la\s+carpeta)\b", t)
        or ("carpeta" in t and "pdf" in t)
    )

    m_comillas = re.search(r"['\"]([^'\"]+)['\"]", texto)
    m_win = re.search(r"([a-zA-Z]:\\[^\s,]+)", texto)
    m_rel = re.search(r"(?:de|en|archivo|carpeta)\s+([a-zA-Z0-9_\-\.\/\\]+)", texto)

    ruta = ""
    if m_comillas:
        ruta = m_comillas.group(1).strip()
    elif m_win:
        ruta = m_win.group(1).strip()
    elif m_rel:
        ruta = m_rel.group(1).strip()

    if "pdf" in t or re.search(r"\b(?:docs?|word|docx|texto|txt|md)\b", t):
        if es_lote or ("carpeta" in t and not ruta.endswith((".docx", ".doc", ".txt", ".md"))):
            return Propuesta(
                accion="convertir_documentos",
                parametros={"accion": "lote", "origen": ruta or ".", "extension": "docx"},
                confianza=0.95,
            )
        elif ruta:
            return Propuesta(
                accion="convertir_documentos",
                parametros={"accion": "archivo", "origen": ruta, "destino": ""},
                confianza=0.95,
            )

    return None


def interpretar_inspeccion_ruta(
    t: str, texto: str, carpeta_base: str = ""
) -> Propuesta | None:
    """Detecta «analiza la ruta …» y elige la skill de inspección adecuada."""
    # Si el motivo es malware/virus, manda el manejador de seguridad (N2), no
    # el inspector genérico de rutas.
    if re.search(
        r"\b(?:virus|malware|amenaza|infeccion|infección|seguridad|antivirus)\b", t
    ):
        return None
    if not re.search(
        r"\b(?:analiza|analizar|inspecciona|inspeccionar|revisa|revisar|escanea|escanear|checa|checar|examina|examinar)\b",
        t,
    ):
        return None
    hay_objeto = re.search(
        r"\b(?:ruta|path|archivo|binario|ejecutable|exe|dll|torrent|zip|comprimido|carpeta|directorio|fichero)\b",
        t,
    )
    if not hay_objeto and not re.search(r"[a-zA-Z]:\\", texto or ""):
        return None

    ruta = _extraer_ruta_seguridad(texto, carpeta_base)
    if not ruta and carpeta_base and re.search(r"\b(?:carpeta|directorio|proyecto)\b", t):
        # En un chat de proyecto, "analiza la carpeta" alude a la del proyecto.
        ruta = str(Path(carpeta_base).expanduser())
    if not ruta:
        return None
    if not Path(ruta).exists() and not re.search(r"[a-zA-Z]:\\", texto or ""):
        return None

    pide_desensamblar = bool(
        re.search(r"\b(?:desensambla|desensamblar|desensamblado|disassemble|disassembly)\b", t)
    )
    accion = (
        "desensamblar_binario"
        if pide_desensamblar
        else _accion_para_ruta(ruta, t)
    )
    if accion == "listar_archivos":
        return Propuesta(
            accion="listar_archivos", parametros={"carpeta": ruta}, confianza=0.9
        )
    if accion == "escanear_carpeta":
        return Propuesta(
            accion="escanear_seguridad",
            parametros={"accion": "escanear_carpeta", "objetivo": ruta},
            confianza=0.9,
        )
    return Propuesta(
        accion="analizar_ingenieria_inversa",
        parametros={"accion": accion, "objetivo": ruta},
        confianza=0.92,
    )


def interpretar_seguridad_antivirus(
    t: str, texto: str, carpeta_base: str = ""
) -> Propuesta | None:
    """Detecta intenciones de ciberseguridad, antivirus, escaneo y defensa activa."""
    # 1. Defensa activa (bloquear IP o terminar proceso atacante)
    m_bloquear = re.search(r"\b(?:bloquea|bloquear|banea|banear)\s+(?:la\s+)?ip\s+([0-9a-fA-F\.\:]+)\b", t)
    if m_bloquear:
        return Propuesta(
            accion="escanear_seguridad",
            parametros={
                "accion": "defensa_activa",
                "tipo_defensa": "bloquear_ip",
                "objetivo": m_bloquear.group(1).strip(),
            },
            confianza=0.95,
        )

    m_matar_proc = re.search(
        r"\b(?:termina|terminar|mata|matar|finaliza|finalizar|cierra\s+forzoso)\s+(?:el\s+)?(?:proceso\s+)?([a-zA-Z0-9_\-\.]+\.exe|\d+)\b",
        t,
    )
    if m_matar_proc and any(k in t for k in ("proceso", "malicioso", "hostil", "pid", "atacante", "virus")):
        return Propuesta(
            accion="escanear_seguridad",
            parametros={
                "accion": "defensa_activa",
                "tipo_defensa": "terminar_proceso",
                "objetivo": m_matar_proc.group(1).strip(),
            },
            confianza=0.95,
        )

    # 2. Inspección del sistema / puertos / conexiones / hackeo
    if re.search(
        r"\b(?:inspecciona(?:r)?\s+(?:el\s+)?sistema|revisa(?:r)?\s+(?:las\s+)?conexiones(?:\s+sospechosas)?|revisa(?:r)?\s+puertos(?:\s+abiertos)?|checa(?:r)?\s+(?:las\s+)?conexiones|defiendete\s+de\s+(?:un\s+)?hackeo|busca(?:r)?\s+intrusiones|defensa\s+contra\s+hackeo)\b",
        t,
    ):
        return Propuesta(
            accion="escanear_seguridad",
            parametros={"accion": "inspeccionar_sistema", "objetivo": ""},
            confianza=0.95,
        )

    # 3. Auditoría de dependencias
    if re.search(r"\b(?:audita(?:r)?|revisa(?:r)?)\s+(?:las\s+)?(?:dependencias|paquetes|vulnerabilidades\s+de\s+librerias)\b", t):
        obj = _extraer_ruta_seguridad(texto, carpeta_base) or "."
        return Propuesta(
            accion="escanear_seguridad",
            parametros={"accion": "auditar_dependencias", "objetivo": obj},
            confianza=0.95,
        )

    # 4. Fuga de secretos / credenciales / API keys
    if re.search(r"\b(?:busca(?:r)?|escanea(?:r)?|detecta(?:r)?)\s+(?:fuga\s+de\s+)?(?:secretos|api\s*keys?|credenciales|tokens|passwords?)\b", t) or re.search(r"\baudita(?:r)?\s+(?:los\s+)?secretos\b", t):
        obj = _extraer_ruta_seguridad(texto, carpeta_base) or "."
        return Propuesta(
            accion="escanear_seguridad",
            parametros={"accion": "escanear_secretos", "objetivo": obj},
            confianza=0.95,
        )

    # 5. Escaneo de carpeta en busca de virus
    if re.search(r"\b(?:escanea(?:r)?|analiza(?:r)?|revisa(?:r)?)\s+(?:la\s+)?carpeta\b", t) and any(k in t for k in ("virus", "malware", "amenaza", "seguridad", "infeccion")):
        obj = _extraer_ruta_seguridad(texto, carpeta_base) or "."
        return Propuesta(
            accion="escanear_seguridad",
            parametros={"accion": "escanear_carpeta", "objetivo": obj},
            confianza=0.95,
        )

    # 5. Ingenieria inversa defensiva (binarios, torrents, ZIP, GGUF/Safetensors, SQLite, ASAR, APK/JAR): solo lectura.
    if any(k in t for k in ("ingenieria inversa", "ingeniería inversa", "reverse engineering")) or re.search(
        r"\b(?:analiza|analizar|inspecciona|inspeccionar|revisa|revisar)\s+(?:el\s+|este\s+|la\s+)?"
        r"(?:binario|ejecutable|exe|dll|pe|torrent|archivo\s+comprimido|zip|gguf|safetensors|sqlite|asar|apk|jar|modelo\s+gguf)\b",
        t,
    ) or re.search(r"\b(?:desensambla|desensamblar|desensamblado|disassemble|disassembly)\b", t):
        obj = _extraer_ruta_seguridad(texto, carpeta_base)
        if not obj:
            return None
        if ".torrent" in t or "torrent" in t:
            accion_ir = "inventariar_torrent"
        elif ".apk" in t or ".jar" in t or re.search(r"\b(?:apk|jar)\b", t):
            accion_ir = "inspeccionar_apk_jar"
        elif ".zip" in t or "comprimido" in t:
            accion_ir = "inventariar_zip"
        elif ".gguf" in t or ".safetensors" in t or "gguf" in t or "safetensors" in t:
            accion_ir = "inspeccionar_modelo"
        elif ".sqlite" in t or ".db" in t or "sqlite" in t:
            accion_ir = "inspeccionar_sqlite"
        elif ".asar" in t or "asar" in t:
            accion_ir = "inspeccionar_asar"
        elif re.search(
            r"\b(?:desensambla|desensamblar|desensamblado|disassemble|disassembly)\b",
            t,
        ):
            accion_ir = "desensamblar_binario"
        else:
            accion_ir = "analizar_binario"
        return Propuesta(
            accion="analizar_ingenieria_inversa",
            parametros={"accion": accion_ir, "objetivo": obj},
            confianza=0.9,
        )

    # 6. Escaneo de archivo / antivirus
    if any(k in t for k in ("antivirus", "malware", "troyano", "ransomware")) or (
        any(v in t for v in ("escanea", "escanear", "analiza", "analizar", "revisa", "revisar", "checa", "checar"))
        and any(n in t for n in ("virus", "sospechoso", "amenaza", "infeccion"))
    ) or (
        re.search(r"\b(?:escanea|escanear|analiza|analizar)\s+(?:este\s+|el\s+)?archivo\b", t)
    ):
        obj = _extraer_ruta_seguridad(texto, carpeta_base)
        return Propuesta(
            accion="escanear_seguridad",
            parametros={"accion": "escanear_archivo", "objetivo": obj},
            confianza=0.92,
        )

    return None


def interpretar_instalacion_skill(t: str, texto: str) -> Propuesta | None:
    """Detecta intenciones de instalar o aprender skills desde repositorios o listarlas."""
    # 1. Listar skills instaladas
    if re.search(
        r"\b(?:qu[eé]\s+skills?\s+(?:tienes?|hay|est[aá]n)\s+instaladas?|listar?\s+skills?\s+instaladas?|skills?\s+instaladas?|ver\s+skills?\s+instaladas?)\b",
        t,
    ):
        return Propuesta(
            accion="listar_skills_instaladas",
            parametros={"filtro": ""},
            confianza=0.98,
        )

    # 2. Buscar URLs de repositorios (GitHub, GitLab, etc.)
    m_url = re.search(
        r"(https?://(?:www\.)?(?:github|gitlab)\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:\.git)?(?:/[A-Za-z0-9_.-]+)*)",
        texto,
        re.IGNORECASE,
    )
    if not m_url:
        return None

    url_repo = m_url.group(1).rstrip(".,;!?'\")")
    texto_sin_url = texto.replace(m_url.group(0), "").strip(" \t\r\n.,;!?<>\"'()[]{}")
    if not texto_sin_url:
        return Propuesta(
            accion="inspeccionar_skill",
            parametros={"repo_url": url_repo, "nombre": ""},
            confianza=0.98,
        )

    # Si el usuario pide instalar, aprender, sacar la skill o clonar el repo
    if (
        re.search(
            r"\b(?:instala|instalar|instalame|instálame|instalale|instálale|instalate|instálate|aprende|aprender|saca|sacar|extrae|extraer|agrega|agregar|pon|poner|analiza|analizar)\b",
            t,
        )
        and any(
            p in t
            for p in (
                "skill",
                "skills",
                "habilidad",
                "habilidades",
                "repo",
                "repositorio",
                "herramienta",
                "herramientas",
            )
        )
    ) or re.search(r"\b(?:instala|instalar|instálate|instalate)\s+(?:esta\s+skill\s+|este\s+repo\s+)?https?://", t):
        # Extraer nombre si se especifica
        nombre = ""
        m_nombre = re.search(r"(?:con el nombre|llamada|como)\s+([a-zA-Z0-9_\-]+)", texto, re.IGNORECASE)
        if m_nombre:
            nombre = m_nombre.group(1).strip()
        return Propuesta(
            accion="instalar_skill",
            parametros={"repo_url": url_repo, "nombre": nombre, "categoria": "general"},
            confianza=0.98,
        )

    return None


def interpretar_modelo_3d(t: str, texto: str) -> Propuesta | None:
    """Detecta peticiones de generar modelos 3D, probar la skill 3D con imágenes o abrir el visor 3D."""
    # 1. Petición directa con imagen o prueba de la skill 3D / TripoSR
    if (
        re.search(
            r"\b(?:pon\s+a\s+prueba|prueba|probar|testea|testear)\s+(?:esa\s+skill|la\s+skill|esta\s+skill)\s+(?:con\s+esta\s+imagen)\b",
            t,
        )
        or re.search(
            r"\b(?:pon\s+a\s+prueba|prueba|probar|testea|testear)\b.*?\b(?:tripo\s*sr|triposr|3d|modelo\s*3d)\b",
            t,
        )
        or re.search(
            r"\b(?:gener(?:a|ar)|cre(?:a|ar)|haz|hacer|conviert(?:e|ir)|sac(?:a|ar)|renderiz(?:a|ar))\s+(?:un\s+|el\s+)?(?:modelo|figura|malla|objeto)\s*3d\b",
            t,
        )
        or re.search(
            r"\b(?:conviert(?:e|ir)|pas(?:a|ar)|model(?:a|ar)|transform(?:a|ar|es|e))\s+"
            r"(?:esta\s+|la\s+|tu\s+|esa\s+)?imagen\s+(?:en|a)\s*(?:un\s+)?"
            r"(?:modelo(?:\s*3d)?|modelado(?:\s*3d)?|figura(?:\s*3d)?|malla(?:\s*3d)?|3d)\b",
            t,
        )
        or re.search(
            r"\b(?:usa(?:r)?|utiliza(?:r)?)\s+(?:tu\s+|esa\s+|la\s+)?skill\s+"
            r"(?:de\s+)?(?:modelad\w*|3d|tripos?r|tripo\s*sr)\b",
            t,
        )
        or re.search(
            r"\b(?:pon(?:er)?|pone|poner)\s+(?:esta\s+|la\s+)?imagen\s+en\s+"
            r"(?:un\s+)?(?:modelado|modelo)\s*3d\b",
            t,
        )
        or re.search(
            r"\b(?:hacer|haz|convertir|transformar|generar|crear|pasar)\s+"
            r"(?:de\s+)?(?:una\s+|esta\s+|la\s+)?imagen\s+(?:en|a)\s*"
            r"(?:un\s+)?modelo\s*3d\b",
            t,
        )
        or re.search(
            r"\b(?:usa(?:r)?|utiliza(?:r)?)\s+(?:tu\s+|esa\s+|la\s+)?skill\s+para\s+"
            r"(?:hacer|convertir|transformar|generar|crear|pasar)\b.*?"
            r"\b(?:modelo\s*3d|3d)\b",
            t,
        )
        or re.search(
            r"\b(?:quiero|queria|deseo)\s+(?:testear|probar|poner\s+a\s+prueba)\b.*?"
            r"\b(?:skill|modelo\s*3d|3d|tripo)\b",
            t,
        )
        or re.search(
            r"\b(?:pon\s+a\s+prueba|prueba|testea|ejecuta|usa|utiliza)\s+(?:esa|la|esta|tu)?\s*skill\b.*?\b(?:imagen|foto|captura|3d|triposr|tripo|modelo)\b",
            t,
        )
        or re.search(
            r"\b(?:usa|utiliza|ejecuta|prueba)\s+(?:esa|la|esta|tu)?\s*skill\s+de\s+(?:3d|triposr|tripo|modelado)\b",
            t,
        )
        or ("triposr" in t and any(p in t for p in ("imagen", "modelo", "prueba", "ejecuta", "corre", "genera")))
    ):
        return Propuesta(
            accion="generar_modelo_3d",
            parametros={"imagen": "", "nombre": "output", "formato": "glb", "abrir_visor": True},
            confianza=0.98,
        )

    # 2. Abrir o mostrar el visor 3D
    if re.search(
        r"\b(?:abrir?|muestra|mostrar|ver|gira|girar|revisa|revisar)\s+(?:el\s+)?(?:visor\s+3d|modelo\s+3d|figura\s+3d|espacio\s+3d)\b",
        t,
    ):
        return Propuesta(
            accion="generar_modelo_3d",
            parametros={"imagen": "", "nombre": "output", "formato": "glb", "abrir_visor": True},
            confianza=0.95,
        )

    return None


def interpretar_video(texto: str) -> Propuesta | None:
    """Enruta links de video a la skill de comprension local (N1)."""
    from core.video_url import detectar_url_video, parece_peticion_video

    if not parece_peticion_video(texto):
        return None
    url = detectar_url_video(texto) or ""
    return Propuesta(
        accion="analizar_video",
        parametros={"url": url, "enfoque": texto.strip()[:500]},
        confianza=0.97 if url else 0.9,
    )


class CerebroReglas(Brain):
    """Cerebro por reglas de la etapa A."""

    nombre = "reglas"

    def interpretar(self, texto: str, contexto: Any = None) -> Propuesta:
        # Los guiones bajos al final son ruido de tipeo ("como estas_"), no un
        # identificador: se recortan antes de emparejar los patrones sociales.
        t = normalizar(texto).rstrip("_")
        if not t:
            return Propuesta(accion=_NO_ENTENDI)
        carpeta_base = _carpeta_del_contexto(contexto)

        prop_video = interpretar_video(texto)
        if prop_video is not None:
            return prop_video

        prop_discord = interpretar_control_discord(texto)
        if prop_discord is not None:
            return prop_discord

        prop_youtube = interpretar_control_youtube(texto)
        if prop_youtube is not None:
            return prop_youtube

        # --- navegador Edge/Brave aislado (lectura N1, interacción N2) ---
        prop_navegador = interpretar_control_navegador(texto)
        if prop_navegador is not None:
            return prop_navegador

        # --- multimedia / spotify / propuesta de app (listas cerradas, seguras) ---
        nuevo = interpretar_medios(texto)
        if nuevo is not None:
            return nuevo

        # --- Gmail: revisar/checar/buscar correos (N1) ---
        prop_gmail = interpretar_gmail(texto)
        if prop_gmail is not None:
            return prop_gmail

        # --- inspección de una ruta explícita (relativa al proyecto si aplica) ---
        prop_ruta = interpretar_inspeccion_ruta(t, texto, carpeta_base)
        if prop_ruta is not None:
            return prop_ruta

        # --- ciberseguridad, antivirus y defensa activa (N2) ---
        prop_sec = interpretar_seguridad_antivirus(t, texto, carpeta_base)
        if prop_sec is not None:
            return prop_sec

        # --- instalación y gestión de skills dinámicas desde repositorios (N2/N0) ---
        prop_skill = interpretar_instalacion_skill(t, texto)
        if prop_skill is not None:
            return prop_skill

        # --- generación de modelos 3D y visor interactivo (N1) ---
        prop_3d = interpretar_modelo_3d(t, texto)
        if prop_3d is not None:
            return prop_3d

        # --- enrutamiento cognitivo de skills dinámicas instaladas (N2/N1) ---
        try:
            from core.skill_router import enrutar_intencion_skill
            prop_dyn = enrutar_intencion_skill(texto)
            if prop_dyn is not None:
                return prop_dyn
        except Exception:
            pass

        # --- color de la esfera / orbe (N0, solo visual) ---
        prop_orbe = interpretar_orbe(texto)
        if prop_orbe is not None:
            return prop_orbe

        # --- documentos: crear, redactar o desambiguar Word vs LaTeX/PDF ---
        prop_doc = interpretar_documentos(texto)
        if prop_doc is not None:
            return prop_doc

        # --- conversión de documentos a PDF (VERT / local) ---
        prop_conv = interpretar_conversion_documentos(t, texto)
        if prop_conv is not None:
            return prop_conv

        # --- preguntas o comentarios sobre ver/mirar monitor o pantalla -> siempre conversacion ---
        if re.search(
            r"\b(?:ver|ves|mira|mirar|observa|checa|checar|ojo|describ(?:e|ir|eme)|viendo)\b.*?\b(?:pantalla|pantallas|monitor|monitores|escritorio)\b"
            r"|\b(?:pantalla|pantallas|monitor|monitores|escritorio)\b.*?\b(?:ver|ves|mira|mirar|observa|checa|describ(?:e|ir|eme)|viendo)\b"
            r"|\b(?:puedes|podrias|podrías|sabes|logras?)\s+ver\s+(?:lo\s+que\s+estoy\s+viendo|lo\s+que\s+veo)\b",
            t,
        ) and not re.search(r"\b(?:graba|grabar|grabacion|record)\b", t):
            return Propuesta(
                accion="conversacion",
                parametros={"texto": texto},
                confianza=0.98,
            )

        # --- modo juego / game mode (N1) ---
        if re.search(
            r"\b(?:desactiva(?:r)?|quita(?:r)?|sal(?:ir)?\s+(?:del?|de)|termina(?:r)?|apaga(?:r)?)\s+(?:el\s+)?(?:modo\s+(?:de\s+)?juego|game\s*mode|modo\s+gamer|perfil\s+(?:de\s+)?juego)\b",
            t,
        ):
            return Propuesta(
                accion="modo_juego",
                parametros={"accion": "desactivar"},
                confianza=0.99,
            )
        if re.search(
            r"\b(?:activa(?:r)?|inicia(?:r)?|pon(?:er)?|ejecuta(?:r)?|arranca(?:r)?|cambia(?:r)?\s+(?:al?|en))\s+(?:el\s+)?(?:modo\s+(?:de\s+)?juego|game\s*mode|modo\s+gamer|perfil\s+(?:de\s+)?juego)\b|"
            r"^(?:(?:atenea|oye|hey|hola)[\s,!.:-]*)*(?:modo\s+(?:de\s+)?juego|game\s*mode|modo\s+gamer|perfil\s+(?:de\s+)?juego)(?:[\s,!.:-]*(?:por\s+favor|porfa))?[\s.!?¡¿]*$",
            t,
        ):
            return Propuesta(
                accion="modo_juego",
                parametros={"accion": "activar"},
                confianza=0.99,
            )

        # --- llamadas entrantes por voz (DeskLink: WhatsApp, Telegram, teléfono) ---
        if re.search(
            r"\b(?:contesta(?:r)?|responde(?:r)?|acepta(?:r)?|toma(?:r)?)\s+(?:la\s+)?(?:llamada|videollamada|el\s+whatsapp|el\s+telegram|el\s+telefono|el\s+celular)\b"
            r"|^(?:(?:atenea|oye|porfa|por\s+favor)[\s,!.:-]*)*(?:contesta|contestar|responde\s+la\s+llamada)[\s.!?¡¿]*$",
            t,
        ):
            return Propuesta(
                accion="dispositivos_control",
                parametros={"accion": "contestar_llamada"},
                confianza=0.98,
            )
        if re.search(
            r"\b(?:cuelga|colgar|rechaza(?:r)?|finaliza(?:r)?)\s+(?:la\s+)?(?:llamada|videollamada|el\s+whatsapp|el\s+telegram|el\s+telefono|el\s+celular)\b"
            r"|^(?:(?:atenea|oye|porfa|por\s+favor)[\s,!.:-]*)*(?:cuelga|colgar|rechaza\s+la\s+llamada)[\s.!?¡¿]*$",
            t,
        ):
            return Propuesta(
                accion="dispositivos_control",
                parametros={"accion": "colgar_llamada"},
                confianza=0.98,
            )

        # --- modo stream / stream mode (N1) ---
        if not re.search(r"\b(?:juego|game)\b", t):
            if re.search(
                r"\b(?:programa(?:r)?|configura(?:r)?)\s+(?:el\s+)?(?:modo\s+stream|stream\s*mode)\b",
                t,
            ):
                return Propuesta(
                    accion="modo_stream",
                    parametros={"accion": "programar"},
                    confianza=0.98,
                )
            if re.search(
                r"\b(?:desactiva(?:r)?|deten(?:er)?|apaga(?:r)?|quita(?:r)?|sal(?:ir)?\s+(?:del?|de)|termina(?:r)?)\s+(?:el\s+)?(?:modo\s+stream|stream\s*mode)\b",
                t,
            ):
                return Propuesta(
                    accion="modo_stream",
                    parametros={"accion": "detener"},
                    confianza=0.98,
                )
            if re.search(
                r"\b(?:activa(?:r)?|inicia(?:r)?|pon(?:er)?|ejecuta(?:r)?|arranca(?:r)?)\s+(?:el\s+)?(?:modo\s+stream|stream\s*mode)\b|"
                r"^(?:(?:atenea|oye|hey|hola)[\s,!.:-]*)*(?:modo\s+stream|stream\s*mode)(?:[\s,!.:-]*(?:por\s+favor|porfa))?[\s.!?¡¿]*$",
                t,
            ):
                return Propuesta(
                    accion="modo_stream",
                    parametros={"accion": "ejecutar"},
                    confianza=0.98,
                )

        # --- investigar repositorios / web y abrir pestañas (N1) ---
        patron_repo = (
            r"\b(?:investig(?:a|ar|ame|es|amos)?|bus(?:ca|car|came|ques|cas)?|encuentr(?:a|ar|ame|es)?|localiz(?:a|ar|es)?|ocupo|ocupa|necesito|necesita|puedes|podrias|podrías)\b.*\b(?:repos?|repositorios?|github)\b|"
            r"\b(?:repos?|repositorios?|github)\b.*\b(?:investig(?:a|ar|ame|es|amos)?|bus(?:ca|car|came|ques|cas)?|encuentr(?:a|ar|ame|es)?|abrir|abre|ábrelos|abrelos)\b|"
            r"\b(?:abrir|abre|ábrelos|abrelos|abrelo|ábrelo)\b.*\b(?:repos?|repositorios?|en\s+(?:una\s+)?pestaña|en\s+pestañas)\b"
        )
        if re.search(patron_repo, t):
            # Extraer entidad concreta si viene en formato "se llama X", "llamado X", "repo de X" o CamelCase
            m_nom = re.search(r"\b(?:que\s+se\s+llama|llamado|llamada|nombrado|nombre\s+es)\s+([a-zA-Z0-9_\-\.\s]+?)(?:[,\.]|\bpero\b|\by\b|\bque\b|\bcon\b|\btiene\b|\bes\b|$)", texto, re.IGNORECASE)
            m_repo_directo = re.search(r"\b(?:repo|repositorio)\s+(?:de\s+)?([a-zA-Z0-9_\-]+/[a-zA-Z0-9_\-]+|[a-zA-Z0-9_\-]+)\b", texto, re.IGNORECASE)
            m_camel = re.findall(r"\b[A-Z][a-z0-9]+[A-Z][a-zA-Z0-9]*\b", texto)
            candidatos_camel = [c for c in m_camel if c.lower() not in {"atenea", "github", "google", "chrome"}]

            if m_nom and m_nom.group(1).strip():
                q = m_nom.group(1).strip()
            elif candidatos_camel:
                q = candidatos_camel[0]
            elif m_repo_directo and m_repo_directo.group(1).strip() and m_repo_directo.group(1).lower() not in {"que", "con", "de", "para", "en", "el", "la", "un", "una"}:
                q = m_repo_directo.group(1).strip()
            elif any(frase in t for frase in ("ese repo", "el repo", "dicho repo", "este repo", "aquel repo")):
                q = "ese repo"
            else:
                q = re.sub(r"^(?:atenea|oye|por\s+fa(?:vor)?)[,\s]+", "", texto, flags=re.IGNORECASE)
                q = re.sub(r"\b(?:investig(?:a|ar|ame|es)?|bus(?:ca|car|came|ques)?|ábrelos|abrelos|abre(?:me)?|en\s+una\s+pestaña|en\s+pestañas|de\s+navegador|por\s+fa(?:vor)?|puedes|podrias|podrías|ocupo(?:\s+que)?|necesito(?:\s+que)?|me)\b", "", q, flags=re.IGNORECASE).strip(" .!?¿¡,")
            return Propuesta(
                accion="investigar_y_abrir",
                parametros={"query": q or texto, "open_results": True, "max_results": 3, "tipo": "github"},
                confianza=0.95,
            )

        # --- Model Context Protocol (MCP) (N0 / N2) ---
        if re.search(r"\b(?:listar?|muestra|que|cuales|ver)\s+(?:las\s+)?herramientas\s+mcp\b|\bherramientas\s+mcp\b|\bservidores\s+mcp\b", t):
            return Propuesta(accion="mcp_listar_herramientas", parametros={}, confianza=0.98)

        m_ejecutar_mcp = re.search(r"\b(?:ejecuta(?:r)?|corre|usar?)\s+(?:la\s+)?herramienta\s+mcp\s+([a-zA-Z0-9_\-]+)\b", texto, re.IGNORECASE)
        if m_ejecutar_mcp:
            h_nombre = m_ejecutar_mcp.group(1).strip()
            return Propuesta(accion="mcp_ejecutar_herramienta", parametros={"herramienta": h_nombre, "argumentos": {}}, confianza=0.95)

        # --- guardar nota local (N1) ---
        m_nota = re.search(r"\b(?:guarda(?:me)?\s+(?:una\s+)?nota|anota\s+que|apunta\s+(?:en\s+notas\s+)?que)\b\s*(.*)", texto, re.IGNORECASE)
        if m_nota:
            cuerpo = m_nota.group(1).strip(" .!?¿¡")
            partes = cuerpo.split(":", 1) if ":" in cuerpo else [cuerpo[:30], cuerpo]
            tit = partes[0].strip() or "Nota"
            cont = partes[1].strip() if len(partes) > 1 else cuerpo
            return Propuesta(
                accion="guardar_nota",
                parametros={"titulo": tit, "contenido": cont or cuerpo},
                confianza=0.95,
            )

        # --- cambio de escena en OBS Studio (N1) ---
        m_escena = re.search(
            r"\b(?:cambia(?:r)?(?:\s+de)?\s+escena(?:\s+a)?|pon(?:\s+la)?\s+escena|pasar\s+a\s+la\s+escena|escena)\s+([a-zA-Z0-9_\sáéíóúÁÉÍÓÚñÑ\-\/]+)",
            t,
        )
        if m_escena and not re.search(r"\b(que|cual|como|por que|recuerd|olvid)\b", t):
            nombre_escena = m_escena.group(1).strip()
            if nombre_escena and len(nombre_escena) <= 80:
                return Propuesta(
                    accion="obs_cambiar_escena",
                    parametros={"escena": nombre_escena},
                    confianza=0.95,
                )

        # --- control de directo / stream en OBS (N1) ---
        if re.search(r"\b(?:inicia(?:r)?|empieza|empezar|arranca(?:r)?|toggle|alterna(?:r)?)\s+(?:el\s+)?(?:directo|stream|transmision)(?:\s+en\s+obs)?\b", t):
            return Propuesta(
                accion="obs_control",
                parametros={"accion": "iniciar_directo"},
                confianza=0.95,
            )
        if re.search(r"\b(?:deten(?:er)?|para(?:r)?|termina(?:r)?|corta(?:r)?|finaliza(?:r)?)\s+(?:el\s+)?(?:directo|stream|transmision)(?:\s+en\s+obs)?\b", t):
            return Propuesta(
                accion="obs_control",
                parametros={"accion": "detener_directo"},
                confianza=0.95,
            )

        # --- leer chat del stream / hablar con seguidores en LG (N0) ---
        if re.search(
            r"\b(?:lee(?:r)?|revisa(?:r)?|qu[eé]\s+dice|comenta(?:r)?|saluda\s+(?:a\s+los|al)|habla\s+con\s+(?:los|el)|platica\s+con\s+(?:los|el))\s+"
            r"(?:el\s+)?(?:chat|seguidores?|directo|stream)(?:\s+(?:del?\s+stream|de\s+twitch|en\s+(?:la\s+)?(?:pantalla\s+)?lg))?\b|"
            r"\b(?:qu[eé]\s+dicen\s+los\s+seguidores|chat\s+(?:de\s+)?seguidores|chat\s+en\s+lg)\b",
            t,
            re.IGNORECASE,
        ):
            m_canal = re.search(r"\bchat\s+(?:de\s+|del\s+canal\s+)([a-zA-Z0-9_]+)\b", t)
            canal_param = m_canal.group(1) if m_canal else ""
            return Propuesta(
                accion="leer_chat_stream",
                parametros={"canal": canal_param, "accion": "leer", "monitor": "LG"},
                confianza=0.95,
            )

        # --- apertura de aplicaciones y navegación web (N1) ---
        prop_app = interpretar_apertura_app(texto)
        if prop_app is not None:
            return prop_app

        # --- informacion del sistema (N0) ---
        if re.search(r"\b(hora|que hora|hora es)\b", t):
            return Propuesta(accion="consultar_hora", confianza=1.0)

        if re.search(r"\bram\b|memoria ram", t):
            return Propuesta(accion="consultar_ram", confianza=1.0)

        for recurso in ("cpu", "gpu", "vram"):
            if re.search(rf"\b{recurso}\b", t):
                return Propuesta(
                    accion="consultar_recursos",
                    parametros={"recurso": recurso},
                    confianza=1.0,
                )

        if re.search(r"\b(hola|buenas|buenos dias|buenas tardes|buenas noches)\b", t):
            return Propuesta(
                accion="conversacion", parametros={"texto": texto}, confianza=1.0
            )

        # --- consulta de capacidades, habilidades o skills de Atenea (N0) ---
        if re.search(
            r"\b(?:qu[eé]\s+(?:sabes|puedes)\s+hacer|cu[aá]les\s+son\s+tus\s+(?:skills|habilidades|capacidades|funciones)|"
            r"qu[eé]\s+skills?\s+tienes|qu[eé]\s+habilidades\s+tienes|qu[eé]\s+funciones\s+tienes|"
            r"qu[eé]\s+cosas\s+puedes\s+hacer|en\s+qu[eé]\s+(?:me\s+)?puedes\s+ayudar|tus\s+capacidades)\b",
            t,
            re.IGNORECASE,
        ):
            resp_skills = (
                "¡Tengo un montón de habilidades conectadas a tu PC, Israel! Aquí te resumo las principales:\n\n"
                "1. **Presencia Física**: Muevo mi esfera u orbe flotante como cursor o puntero interactivo a cualquier coordenada y cambio mis 10 colores emocionales.\n"
                "2. **Ciberseguridad y Antivirus**: Escaneo archivos y carpetas con mi propio análisis forense profundo (entropía, binarios PE, APIs de inyección, scripts ofuscados) más Windows Defender nativo, detecto secretos filtrados y bloqueo IPs atacantes en el firewall.\n"
                "3. **Conversión de Documentos**: Convierto archivos individuales o carpetas por lote de Word (.docx/.doc), Markdown y texto a PDF 100% en local sin internet.\n"
                "4. **Documentos**: Creo archivos físicos en Word (.docx), LaTeX (.tex) y PDF, y leo o edito archivos locales.\n"
                "5. **Spotify y Multimedia**: Reproduzco música, playlists y cola en Spotify, y controlo tu volumen exacto (0-100%).\n"
                "6. **Apps y Gaming**: Abro programas, juegos de Steam/Epic, pestañas e investigo en internet.\n"
                "7. **Streaming y OBS**: Cambio escenas en OBS, inicio directo, modo stream y activo el modo juego a 60 FPS.\n"
                "8. **Visión en Vivo**: Veo tus monitores en tiempo real con OCR y lectura de pantalla.\n"
                "9. **Notas y Memoria**: Guardo notas rápidas y recuerdos a largo plazo sobre ti.\n"
                "10. **Terminal**: Ejecuto comandos de terminal (PowerShell/CMD), instalo paquetes y monitoreo tus recursos (CPU, GPU, RAM, VRAM).\n\n"
                "¿Qué se te antoja que pongamos a prueba ahorita?"
            )
            return Propuesta(
                accion="conversacion",
                parametros={"texto": texto, "respuesta_directa": resp_skills},
                confianza=0.99,
            )

        # --- memoria explicita (N1) ---
        m = re.match(r"(?:recuerda|recordar)\s+(?:que\s+)?(.+?)\s+(?:es|son)\s+(.+)", t)
        if m:
            return Propuesta(
                accion="recordar",
                parametros={"clave": m.group(1).strip(), "valor": m.group(2).strip()},
                confianza=0.9,
            )

        if re.search(r"\bque recuerdas\b|^mis recuerdos$|^lista (?:tus )?recuerdos$", t):
            m = re.search(r"(?:de|sobre)\s+(.+)$", t)
            clave = m.group(1).strip() if m else ""
            if clave in {"mi", "mi mismo", "mi misma"}:
                clave = ""
            return Propuesta(
                accion="consultar_memoria_usuario",
                parametros={"clave": clave},
                confianza=0.9,
            )

        m = re.match(
            r"(?:olvida|olvidar|borra\s+el\s+recuerdo|elimina\s+el\s+recuerdo)\s+(.+)", t
        )
        if m:
            return Propuesta(
                accion="olvidar", parametros={"clave": m.group(1).strip()}, confianza=0.9
            )

        # --- grabacion de pantalla (N2) ---
        menciona_obs = bool(re.search(r"\bobs\b", t))
        if re.search(r"\b(graba|grabar|grabacion|record)\b", t) or (
            menciona_obs and re.search(r"\bplay\b", t)
        ):
            detener = bool(
                re.search(
                    r"\b(detener|deten|detenla|detenlo|termina|terminar|finaliza|finalizar)\b",
                    t,
                )
            ) or bool(
                re.search(r"\b(para|parar)\s+(?:la\s+)?(?:grabacion|grabar|obs)\b", t)
            )
            return Propuesta(
                accion="grabar_pantalla",
                parametros={
                    "accion": "detener" if detener else "iniciar",
                    "motor": "obs" if menciona_obs else "ffmpeg",
                },
                confianza=0.9,
            )

        # --- referencias elipticas (N0): se pregunta, nunca se ejecuta ---
        # «Ábrela» no es un id de app valido. Se pasa a la persona para que
        # pregunte por la ultima app; «ciérrala» además no tiene accion en el
        # catalogo, así que se responde con honestidad (D5/R5).
        if re.search(
            r"\b(?:abrela|abrelo|abrelas|abre esa|abre el de antes|abre la misma|"
            r"cierrala|cierralo|cierralas|cierra esa|cierra el de antes)\b",
            t,
        ):
            return Propuesta(
                accion="conversacion", parametros={"texto": texto}, confianza=1.0
            )

        # --- abrir aplicaciones y navegación web (N1) ---
        # 1. Navegador + sitio (ej: "abre edge y abre twitch", "abre chrome y abre youtube", "abre edge con twitch")
        m_nav = re.match(
            r"(?:abre|abrir|lanza|lanzar)\s+(?:el\s+)?(edge|chrome|firefox|navegador)\s+(?:y\s+(?:abre\s+|pon\s+)?|con\s+|en\s+)(.+)",
            t,
        )
        if m_nav:
            nav = m_nav.group(1).strip()
            app = "edge" if nav in ("navegador", "edge") else nav
            sitio = m_nav.group(2).strip()
            return Propuesta(
                accion="abrir_aplicacion",
                parametros={"app": app, "argumento": sitio},
                confianza=0.95,
            )

        # 2. Sitio en navegador (ej: "abre twitch en edge", "abre youtube en el navegador")
        m_nav_inv = re.match(
            r"(?:abre|abrir|pon|poner|lanza|lanzar)\s+(.+?)\s+en\s+(?:el\s+)?(edge|chrome|firefox|navegador)\b",
            t,
        )
        if m_nav_inv:
            nav = m_nav_inv.group(2).strip()
            app = "edge" if nav in ("navegador", "edge") else nav
            sitio = m_nav_inv.group(1).strip()
            return Propuesta(
                accion="abrir_aplicacion",
                parametros={"app": app, "argumento": sitio},
                confianza=0.95,
            )

        # 3. URLs directas (ej: "abre https://...", "abre www...")
        m_url = re.match(r"(?:abre|abrir|navega|navegar)\s+(https?://\S+|www\.\S+)", t)
        if m_url:
            return Propuesta(
                accion="abrir_aplicacion",
                parametros={"app": "edge", "argumento": m_url.group(1).strip()},
                confianza=0.95,
            )

        # 4. Sitios web conocidos pedidos directamente (ej: "abre twitch", "abre youtube", "abre netflix")
        m_sitio = re.match(
            r"(?:abre|abrir|pon|poner|lanza|lanzar)\s+(?:el\s+|la\s+)?(twitch|youtube|yt|netflix|kick|reddit|twitter|x|github|chatgpt|facebook|instagram|tiktok)\b",
            t,
        )
        if m_sitio:
            sitio_nom = m_sitio.group(1).strip()
            return Propuesta(
                accion="abrir_aplicacion",
                parametros={"app": "edge", "argumento": sitio_nom},
                confianza=0.95,
            )

        # 5. Apps genéricas del sistema
        _NO_SON_APPS = frozenset({
            "tarea", "la tarea", "comando", "el comando", "script", "el script",
            "codigo", "código", "prueba", "pruebas", "test", "tests", "accion", "acción",
            "orden", "plan", "proceso", "esto", "eso", "lo anterior",
        })
        m = re.match(r"(?:abre|abrir|lanza|lanzar|ejecuta|ejecutar)\s+(?:la\s+|el\s+)?(.+)", t)
        if m:
            objetivo = m.group(1).strip()
            if objetivo in _NO_SON_APPS:
                return Propuesta(accion="conversacion", parametros={"texto": texto}, confianza=0.4)
            if "calculadora" in objetivo:
                app = "calculadora"
            elif "bloc" in objetivo or "notas" in objetivo or "notepad" in objetivo:
                app = "bloc_de_notas"
            elif "obs" in objetivo:
                app = "obs"
            else:
                app = _slug(objetivo)
            if app and re.search(
                r"(?:^|_)(comando|terminal|pytest|python|pip|npm|git|script|powershell|cmd)(?:_|$)",
                app,
            ):
                return Propuesta(accion="conversacion", parametros={"texto": texto}, confianza=0.4)
            return Propuesta(
                accion="abrir_aplicacion",
                parametros={"app": app or _NO_ENTENDI},
                confianza=0.9,
            )

        # --- archivos (N1 / N3) ---
        m = re.match(r"(?:lista|listar)\s+(?:el\s+)?(?:contenido\s+de\s+)?(.+)", t)
        if m:
            return Propuesta(
                accion="listar_archivos",
                parametros={"carpeta": m.group(1).strip()},
                confianza=0.85,
            )

        m = re.match(r"(?:lee|leer|muestra)\s+(?:el\s+)?(?:archivo\s+)?(.+)", t)
        if m:
            return Propuesta(
                accion="leer_archivo",
                parametros={"ruta": m.group(1).strip()},
                confianza=0.85,
            )

        m = re.match(r"(?:elimina|eliminar|borra|borrar)\s+(?:el\s+)?(?:archivo\s+)?(.+)", t)
        if m:
            return Propuesta(
                accion="eliminar_archivo",
                parametros={"ruta": m.group(1).strip()},
                confianza=0.85,
            )

        # --- energia (N3) ---
        if re.search(r"\b(apaga|apagar|apagate|shutdown)\b", t):
            return Propuesta(accion="apagar", confianza=1.0)
        if re.search(r"\b(suspende|suspender|hiberna|hibernar)\b", t):
            return Propuesta(accion="suspender", confianza=1.0)

        # --- conversacion (fallback seguro): si no matcheó acción clara, charlar ---
        # Gemma 4 distingue comandos de charla; preferimos cotorrear/preguntar
        # antes que responder "no entendí". Las acciones/riesgos ya se capturaron arriba.
        if t:
            return Propuesta(accion="conversacion", parametros={"texto": texto}, confianza=0.55)

        return Propuesta(accion=_NO_ENTENDI)
