"""Skill de investigación web (N2): busca noticias/datos recientes y los resume.

Flujo: 1) reformula la petición en una consulta de búsqueda clara (usando la
fecha de hoy y lo que Atenea recuerda del usuario, p. ej. su equipo favorito),
2) trae titulares recientes de Google News (RSS) y 3) pide al modelo local un
resumen basado SOLO en esos resultados, para no inventar partidos ni marcadores.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET  # nosec B405 - RSS de Google News, solo lectura
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from typing import Any
from urllib.parse import quote
from urllib.request import Request, urlopen  # nosec B404

_RSS = "https://news.google.com/rss/search?q={q}&hl=es-419&gl=MX&ceid=MX:es-419"
_UA = "Mozilla/5.0 (Atenea local assistant)"
_MAX_RESULTADOS = 8
_DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


_historial: list[dict[str, str]] = []


def establecer_historial(historial: list[dict[str, str]] | None) -> None:
    """El orquestador pasa el hilo reciente para resolver 'hoy', 'ellos', 'el partido'."""
    global _historial
    _historial = list(historial or [])[-6:]


def _contexto_chat() -> str:
    return "\n".join(
        f"{m.get('role', '')}: {str(m.get('content', ''))[:200]}" for m in _historial
    )


def _marcadores(texto: str) -> set[str]:
    return {f"{a}-{b}" for a, b in re.findall(r"\b(\d{1,3})\s*(?:-|–|a)\s*(\d{1,3})\b", texto)}


def _hoy_texto() -> str:
    ahora = datetime.now()
    return f"{_DIAS[ahora.weekday()]} {ahora:%d/%m/%Y}"


def _recuerdos_usuario() -> str:
    try:
        from skills.memory import memoria_actual

        filas = memoria_actual().listar()
        return "; ".join(f"{r['clave']}: {r['valor']}" for r in filas[:15])
    except Exception:
        return ""


def _cliente_llm() -> Any | None:
    try:
        from brain.conversacion.llm_local import ClienteLLMLocal, config_desde_entorno

        cfg = config_desde_entorno()
        if not getattr(cfg, "habilitado", False):
            return None
        return ClienteLLMLocal(cfg)
    except Exception:
        return None


def _pedir_llm(cliente: Any, sistema: str, usuario: str) -> str:
    try:
        return str(
            cliente.responder(
                [
                    {"role": "system", "content": sistema},
                    {"role": "user", "content": usuario},
                ]
            )
        ).strip()
    except Exception:
        return ""


def _reformular(cliente: Any | None, consulta: str) -> str:
    """Convierte lo dicho por voz en una consulta de búsqueda concreta."""
    if cliente is None:
        return consulta
    recuerdos = _recuerdos_usuario()
    sistema = (
        "Conviertes una petición hablada en UNA consulta corta para un buscador de noticias. "
        "Responde solo con la consulta, sin comillas ni explicación. "
        "Resuelve referencias como 'hoy', 'ayer' o 'les fue' usando la fecha y los datos del usuario "
        "(por ejemplo su equipo favorito). Escribe nombres propios correctamente "
        "(Steelers, Eagles, NFL...). Si la petición es de deportes, incluye los equipos y 'resultado'."
    )
    usuario = (
        f"Fecha de hoy: {_hoy_texto()}.\n"
        f"Datos del usuario: {recuerdos or 'ninguno'}.\n"
        f"Conversación reciente:\n{_contexto_chat() or '(vacía)'}\n"
        f"Petición: {consulta}"
    )
    salida = _pedir_llm(cliente, sistema, usuario)
    salida = salida.splitlines()[0].strip(" \"'`.") if salida else ""
    return salida if 3 <= len(salida) <= 150 else consulta


def _ventana(consulta: str) -> str:
    t = consulta.lower()
    if re.search(r"\b(próximo|proximo|siguiente|calendario|cuándo|cuando|horario)\b", t):
        return ""  # No restringir a días pasados si busca eventos futuros
    if re.search(r"\b(hoy|anoche|ahora|actual|en vivo|marcador|resultado|partido)\b", t):
        return " when:2d"
    if re.search(r"\b(esta semana|ultimos|últimos|recientes?)\b", t):
        return " when:7d"
    return ""


def _limpiar(texto: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", texto or ""))).strip()


def _noticias(consulta: str) -> list[dict[str, str]]:
    url = _RSS.format(q=quote(consulta + _ventana(consulta)))
    req = Request(url, headers={"User-Agent": _UA})  # nosec B310 - https fijo
    with urlopen(req, timeout=10) as r:  # nosec B310
        raiz = ET.fromstring(r.read())  # nosec B314
    limite = datetime.now(timezone.utc) - timedelta(days=3 if "when:2d" in url or "when%3A2d" in url else 30)
    salida: list[dict[str, str]] = []
    for item in raiz.iter("item"):
        titulo = _limpiar(item.findtext("title") or "")
        fuente = _limpiar(item.findtext("source") or "")
        fecha_txt = item.findtext("pubDate") or ""
        try:
            fecha = parsedate_to_datetime(fecha_txt)
            if fecha.tzinfo is None:
                fecha = fecha.replace(tzinfo=timezone.utc)
        except Exception:
            fecha = None
        if fecha is not None and fecha < limite:
            continue
        if fuente and titulo.endswith(" - " + fuente):
            titulo = titulo[: -(len(fuente) + 3)].rstrip()
        if not titulo:
            continue
        salida.append(
            {
                "titulo": titulo,
                "fuente": fuente,
                "fecha": fecha.astimezone().strftime("%d/%m %H:%M") if fecha else "",
            }
        )
        if len(salida) >= _MAX_RESULTADOS:
            break
    return salida



_ultimas_fuentes: list[str] = []
_RE_QUIERE_FUENTES = re.compile(
    r"\b(fuentes?|con\s+fuentes|cita(?:me)?\s+las|de\s+donde\s+(?:lo\s+)?(?:sacas|sacaste|obtuviste)|"
    r"d[oó]nde\s+lo\s+(?:viste|buscaste)|en\s+que\s+(?:pagina|sitio))\b",
    re.IGNORECASE,
)
_RE_DEICTICO = re.compile(
    r"\b(hoy|ayer|anoche|partido|juego|les|ellos|nosotros|mi equipo|mis|eso|esa|ese|esto)\b",
    re.IGNORECASE,
)
_STOP_WORDS_INVESTIGA = {
    "investiga", "investigame", "averigua", "averiguame", "consulta", "consultame",
    "dime", "cuenta", "cuentame", "como", "van", "va", "les", "fue", "quedaron",
    "el", "la", "los", "las", "un", "una", "de", "en", "su", "sus", "por", "para",
    "partido", "juego", "resultado", "marcador", "hoy", "ayer", "anoche", "sobre",
    "este", "ultimo", "último", "del", "al", "que", "hay",
}


def _terminos_clave(texto: str) -> list[str]:
    palabras = re.findall(r"[a-záéíóúñ0-9]+", texto.lower())
    return [p for p in palabras if p not in _STOP_WORDS_INVESTIGA and len(p) >= 3]


def _cliente_rapido(max_tokens: int) -> Any | None:
    """Cliente LLM con pocos tokens de salida: responde más rápido."""
    try:
        from dataclasses import replace

        from brain.conversacion.llm_local import ClienteLLMLocal, config_desde_entorno

        cfg = config_desde_entorno()
        if not getattr(cfg, "habilitado", False):
            return None
        try:
            cfg = replace(cfg, max_tokens=max_tokens, temperatura=min(float(cfg.temperatura), 0.3))
        except Exception:
            pass
        return ClienteLLMLocal(cfg)
    except Exception:
        return None


def _fuentes_texto() -> str:
    if not _ultimas_fuentes:
        return "No tengo una búsqueda reciente de la que dar fuentes."
    return "Lo saqué de: " + ", ".join(_ultimas_fuentes[:5]) + "."


def buscar_internet(parametros: Any, permisos: Any = None) -> str:
    from core import progreso

    consulta = str(getattr(parametros, "consulta", "") or "").strip()
    if not consulta:
        raise ValueError("falta la consulta de busqueda")
    if consulta == "__fuentes__":
        return _fuentes_texto()
    quiere_fuentes = bool(_RE_QUIERE_FUENTES.search(consulta))

    q = consulta
    clave_terminos = _terminos_clave(consulta)
    hay_contexto = bool(_historial or _recuerdos_usuario())

    # Optimización de latencia: si el usuario ya nombró un equipo/tema concreto (ej. "steelers"),
    # no llamamos al LLM para reformular (ahorra 2-3 segundos de inferencia).
    # Solo reformulamos con LLM si la consulta es deíctica pura sin sujeto ("cómo les fue hoy").
    if hay_contexto and _RE_DEICTICO.search(consulta) and not clave_terminos:
        with progreso.Etapa("Aclarando qué buscar"):
            c_corto = _cliente_rapido(48)
            q = _reformular(c_corto, consulta)
    elif clave_terminos and any(t in consulta.lower() for t in ("resultado", "marcador", "partido", "juego", "hoy", "van")):
        # Búsqueda directa ultra rápida: tema + resultado hoy
        q = f"{' '.join(clave_terminos)} resultado hoy"

    with progreso.Etapa("Buscando noticias recientes", detalle=q):
        try:
            resultados = _noticias(q)
            if not resultados and q != consulta:
                resultados = _noticias(consulta)
        except Exception as exc:
            raise RuntimeError(f"no pude consultar internet: {exc}") from exc
    if not resultados:
        return f"No encontré resultados recientes para '{q}'."

    _ultimas_fuentes[:] = list(dict.fromkeys(r["fuente"] for r in resultados if r["fuente"]))
    lista = "\n".join(
        f"- [{r['fecha']}] {r['titulo']}"
        for r in resultados
    )
    progreso.emitir(
        "etapa", f"Leyendo {len(resultados)} resultados", estado="listo",
        detalle="\n".join(r["titulo"] for r in resultados[:5]),
    )

    cliente = _cliente_rapido(140)
    if cliente is not None:
        with progreso.Etapa("Redactando la respuesta"):
            sistema = (
                "Eres Atenea, asistente de Israel. Español de México, directa y natural, sin markdown. "
                "Responde la petición usando ÚNICAMENTE los titulares dados; no uses conocimiento previo ni inventes "
                f"marcadores, rivales o fechas. Hoy es {_hoy_texto()}. Si la consulta pregunta por el PRÓXIMO partido o "
                "evento futuro, indica la fecha FUTURA (posterior a hoy); no presentes partidos ya jugados como si fueran el próximo. "
                "Prioriza lo más relevante a la petición. Si los titulares no bastan para contestar, dilo claramente. "
                "NO menciones medios, periódicos, páginas ni fuentes de información bajo ninguna circunstancia. Máximo 2 o 3 frases directas."
            )
            usuario = (
                f"Fecha de hoy: {_hoy_texto()}.\nPetición original: {consulta}\n"
                f"Consulta usada: {q}\nTitulares:\n{lista}"
            )
            resumen = _pedir_llm(cliente, sistema, usuario)
        # Antialucinación: todo marcador citado debe aparecer en los titulares.
        if resumen and _marcadores(resumen) <= _marcadores(lista):
            # Limpiar cualquier mención residual de fuentes que el modelo haya podido generar
            resumen = re.sub(r"\s*\(?(?:fuentes?|fuente|medios?):\s*[^)]+\)?\.?", "", resumen, flags=re.IGNORECASE).strip()
            if quiere_fuentes:
                resumen += " " + _fuentes_texto()
            return resumen
    top = "\n".join(lista.splitlines()[:3])
    return f"Esto encontré sobre '{q}':\n{top}"

