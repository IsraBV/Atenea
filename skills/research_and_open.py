"""Skill de investigación automatizada con navegador (DEX-inspired).

Busca repositorios (GitHub API) o contenido web (DuckDuckGo), abre las pestañas
automáticamente en el navegador del usuario y resume los hallazgos con Qwen.
"""
from __future__ import annotations

import re
from typing import Any

from core.browser_automation import (
    abrir_pestanas,
    buscar_repositorios_github,
    buscar_web_ddgs,
)

_historial_contexto: list[dict[str, str]] | None = None


def establecer_historial(historial: list[dict[str, str]] | None) -> None:
    """Recibe el historial reciente de conversación para resolver deícticos (ej. 'ese repo')."""
    global _historial_contexto
    _historial_contexto = historial


def _resolver_deictico_repo(query: str) -> str:
    """Si la consulta dice 'ese repo', 'el repo', etc., busca en el historial el nombre real."""
    q_low = query.lower()
    es_deictico = any(
        frase in q_low
        for frase in (
            "ese repo", "el repo", "dicho repo", "aquel repo", "este repo",
            "ese repositorio", "el repositorio", "buscar ese", "busques ese",
            "abrir ese", "abre ese"
        )
    )
    if not es_deictico or not _historial_contexto:
        return query

    for msg in reversed(_historial_contexto):
        txt = str(msg.get("content") or msg.get("texto") or "").strip()
        if not txt:
            continue
        if "voicestudio" in txt.lower() or "voice studio" in txt.lower():
            return "VoiceStudio"
        m_llama = re.search(r"\b(?:se\s+llama|llamado)\s+([a-zA-Z0-9_\-\.]+)", txt, re.IGNORECASE)
        if m_llama:
            return m_llama.group(1).strip()
        m_camel = re.findall(r"\b[A-Z][a-z0-9]+[A-Z][a-zA-Z0-9]*\b", txt)
        candidatos = [c for c in m_camel if c.lower() not in {"atenea", "github", "google", "chrome"}]
        if candidatos:
            return candidatos[0]
        m_repo = re.search(
            r"\b(?:repo(?:sitorio)?|proyecto)\s+(?:de\s+)?([a-zA-Z0-9_\-]+/[a-zA-Z0-9_\-]+|[a-zA-Z0-9_\-]+)\b",
            txt,
            re.IGNORECASE,
        )
        if m_repo and m_repo.group(1).lower() not in {"un", "una", "el", "la", "ese", "este", "que", "con"}:
            return m_repo.group(1).strip()

    return query


def _cliente_llm() -> Any | None:
    try:
        from brain.conversacion.llm_local import ClienteLLMLocal, config_desde_entorno

        cfg = config_desde_entorno()
        if not getattr(cfg, "habilitado", False):
            return None
        return ClienteLLMLocal(cfg)
    except Exception:
        return None


def _resumir_con_llm(cliente: Any, query: str, hallazgos: list[dict[str, Any]], abrio_pestanas: bool) -> str:
    """Usa Qwen para generar un resumen conversacional cercano, fluido y natural."""
    try:
        from brain.qwen import obtener_contexto_temporal
        ctx_temp = obtener_contexto_temporal()
    except Exception:
        ctx_temp = ""

    try:
        lista_texto = "\n".join(
            f"- {item.get('titulo', '')}: {item.get('descripcion', '')} (URL: {item.get('url', '')})"
            for item in hallazgos
        )
        sistema = (
            "Eres Atenea, la compañera digital y asistente local de Israel. "
            "Hablas en español de México, con calidez, inteligencia, tono femenino y directo.\n\n"
            f"{ctx_temp}\n\n"
            "Israel te pidió investigar un tema o próximos eventos/partidos. Explícale de forma concisa y amena "
            "lo que encontraste y confírmale que ya le dejaste abiertas las pestañas en su navegador.\n"
            "CONSCIENCIA TEMPORAL Y EVENTOS FUTUROS:\n"
            "- Debes tener plena consciencia del día de hoy. Toda fecha anterior a hoy ya ocurrió y es pasada.\n"
            "- Si Israel pregunta por el 'próximo partido', 'siguiente juego', 'próximo concierto' o similar, "
            "debes indicar el juego que se llevará a cabo en el FUTURO (después de hoy).\n"
            "- Si entre los resultados ves un partido o evento de ayer o fechas pasadas, aclara con naturalidad que ese ya se jugó "
            "e indica el siguiente partido programado en el calendario.\n"
            "Máximo 2 o 3 párrafos cortos. No uses formalismos aburridos ni clichés."
        )
        usuario = (
            f"Búsqueda realizada: '{query}'.\n"
            f"Pestañas abiertas en el navegador: {'Sí' if abrio_pestanas else 'No'}.\n"
            f"Resultados encontrados:\n{lista_texto}"
        )
        res = cliente.responder(
            [
                {"role": "system", "content": sistema},
                {"role": "user", "content": usuario},
            ]
        )
        texto = str(res or "").strip()
        if texto:
            return texto
    except Exception:
        pass

    # Fallback determinista limpio si el LLM no responde
    lineas = [f"¡Listo, Israel! Te investigué sobre '{query}'."]
    if abrio_pestanas:
        lineas.append(f"Ya te abrí {len(hallazgos)} pestañas en tu navegador con los enlaces:")
    for i, h in enumerate(hallazgos, 1):
        desc = f" - {h['descripcion']}" if h.get("descripcion") else ""
        lineas.append(f"{i}. {h.get('titulo', '')}{desc}")
    return "\n".join(lineas)


def investigar_y_abrir(parametros: Any, permisos: Any = None) -> str:
    query = str(getattr(parametros, "query", "") or getattr(parametros, "consulta", "") or "").strip()
    open_results = bool(getattr(parametros, "open_results", True))
    max_results = int(getattr(parametros, "max_results", 3) or 3)
    tipo = str(getattr(parametros, "tipo", "auto") or "auto").lower()

    if not query:
        raise ValueError("falta la consulta de investigacion (query)")

    # Resolver referencias a mensajes anteriores (ej. "ese repo" -> VoiceStudio)
    query = _resolver_deictico_repo(query)

    # Red de seguridad: si llegó la orden completa (por ejemplo desde tool-calling),
    # buscar solo el tema; si no, el buscador devuelve páginas de ortografía/conjugación
    # del verbo en lugar de información sobre lo que pidió Israel.
    try:
        from brain.rules import extraer_tema_investigacion

        tema = extraer_tema_investigacion(query)
        if tema and tema.lower() != query.lower():
            query = tema
    except Exception:
        pass

    # 1. Determinar si es búsqueda de repositorios GitHub o web general.
    # Solo menciones explícitas de repositorios activan GitHub: palabras genéricas
    # como "herramientas", "código" o "framework" deben investigarse en la web.
    es_github = tipo == "github" or (
        tipo != "web"
        and re.search(
            r"\b(?:repos?|repositorios?|github|branch|pull\s+requests?|merge\s+requests?)\b",
            query,
            re.IGNORECASE,
        )
        is not None
    )

    hallazgos: list[dict[str, Any]] = []
    if es_github:
        hallazgos = buscar_repositorios_github(query, max_results=max_results)

    # Si no es GitHub o GitHub no arrojó resultados, buscar en la web vía DDGS
    if not hallazgos:
        hallazgos = buscar_web_ddgs(query, max_results=max_results)

    # Descartar enlaces de tiendas físicas / ferreterías (Mercado Libre, Home Depot, etc.)
    from core.browser_automation import DOMINIOS_COMPRAS_FISICAS
    hallazgos = [
        h for h in hallazgos
        if not any(dom in h.get("url", "").lower() for dom in DOMINIOS_COMPRAS_FISICAS)
    ]

    if not hallazgos:
        return f"Investigué sobre '{query}', pero no encontré enlaces ni repositorios recientes."

    # 2. Abrir pestañas en el navegador del usuario de inmediato si open_results está activado
    urls = [h["url"] for h in hallazgos if h.get("url")]
    abrio = False
    if open_results:
        # Si no hubo URLs específicas pero sí consulta, abrir la búsqueda web directa para respuesta instantánea
        if not urls and query:
            import urllib.parse
            urls = [f"https://www.google.com/search?q={urllib.parse.quote(query)}"]
        if urls:
            abiertas = abrir_pestanas(urls)
            abrio = abiertas > 0

    # 3. Resumir con Qwen o generar respuesta completa
    c = _cliente_llm()
    if c is not None:
        resumen = _resumir_con_llm(c, query, hallazgos, abrio)
        if resumen:
            from skills.apps import sanitizar_texto_salida
            return sanitizar_texto_salida(resumen)

    # Fallback
    lineas = [f"Te encontré estos resultados sobre '{query}':"]
    for i, h in enumerate(hallazgos, 1):
        stars = f" (⭐ {h['estrellas']})" if h.get("estrellas") else ""
        desc = f": {h['descripcion']}" if h.get("descripcion") else ""
        lineas.append(f"{i}. {h.get('titulo', '')}{stars}{desc}")
    if abrio:
        lineas.append(f"\nYa te abrí las {len(urls)} pestañas en tu navegador.")
    from skills.apps import sanitizar_texto_salida
    return sanitizar_texto_salida("\n".join(lineas))


# Alias en inglés para compatibilidad directa con tool-calling estilo DEX
research_and_open = investigar_y_abrir
