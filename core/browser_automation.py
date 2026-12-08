"""Módulo de automatización de navegador y búsqueda (DEX-inspired).

Proporciona capacidades de:
1. Búsqueda web directa con DuckDuckGo (ddgs).
2. Búsqueda en API pública de GitHub para repositorios y código.
3. Apertura masiva de pestañas en el navegador activo del usuario.
4. Extracción de contenido DOM e inspección headless con Playwright (Microsoft Edge / Chrome).
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any

logger = logging.getLogger("atenea.browser")


def resolver_ejecutable_navegador(navegador: str) -> Path | None:
    """Busca el ejecutable instalado de Edge, Brave o Chrome sin abrirlo."""
    clave = str(navegador or "").strip().lower()
    if clave not in {"edge", "brave", "chrome"}:
        raise ValueError("Navegador no soportado.")

    if clave == "edge":
        nombre = "msedge.exe" if os.name == "nt" else "msedge"
        ubicaciones = ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")
        subruta = Path("Microsoft") / "Edge" / "Application" / nombre
    elif clave == "brave":
        nombre = "brave.exe" if os.name == "nt" else "brave"
        ubicaciones = ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)")
        subruta = Path("BraveSoftware") / "Brave-Browser" / "Application" / nombre
    else:
        nombre = "chrome.exe" if os.name == "nt" else "chrome"
        ubicaciones = ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")
        subruta = Path("Google") / "Chrome" / "Application" / nombre

    candidatos = []
    for variable in ubicaciones:
        base = os.environ.get(variable)
        if base:
            candidatos.append(Path(base) / subruta)

    for candidato in candidatos:
        if candidato.is_file():
            return candidato
    encontrado = shutil.which(nombre) or shutil.which(clave)
    return Path(encontrado) if encontrado else None


def _lanzar_browser_playwright(playwright: Any, navegador: str | None = None) -> Any:
    """Lanza el motor disponible; una selección explícita no cambia de navegador."""
    clave = str(navegador or "").strip().lower()
    if clave and clave not in {"edge", "brave", "chrome"}:
        raise ValueError("Navegador no soportado.")

    candidatos = [clave] if clave else ["edge", "brave", "chrome"]
    canales = {"edge": "msedge", "chrome": "chrome"}
    for candidato in candidatos:
        ejecutable = resolver_ejecutable_navegador(candidato)
        try:
            if ejecutable:
                return playwright.chromium.launch(
                    executable_path=str(ejecutable), headless=True
                )
            canal = canales.get(candidato)
            if canal:
                return playwright.chromium.launch(channel=canal, headless=True)
        except Exception as exc:
            logger.debug("No se pudo lanzar %s con Playwright: %s", candidato, type(exc).__name__)

    if clave:
        raise RuntimeError(f"No se pudo iniciar el navegador seleccionado: {clave}.")
    return playwright.chromium.launch(headless=True)


DOMINIOS_COMPRAS_FISICAS: set[str] = {
    "mercadolibre.com",
    "mercadolibre.com.mx",
    "homedepot.com",
    "homedepot.com.mx",
    "amazon.com",
    "amazon.com.mx",
    "walmart.com",
    "walmart.com.mx",
    "aliexpress.com",
    "temu.com",
    "shein.com",
    "coppel.com",
    "liverpool.com.mx",
    "steren.com.mx",
    "truper.com",
    "sodimac.com.mx",
    "autozone.com.mx",
    "elpalaciodehierro.com",
    "sears.com.mx",
}

_STOP_WORDS_GITHUB: set[str] = {
    "de", "del", "la", "el", "los", "las", "un", "una", "unos", "unas",
    "con", "en", "por", "para", "que", "y", "o", "a", "al", "su", "sus",
    "muchas", "muchos", "buena", "buen", "mejores", "mejor", "cantidad",
    "populares", "popular", "estrellas", "stars", "star", "github",
    "repos", "repo", "repositorios", "repositorio", "busca", "buscame",
    "investiga", "investigame", "encuentra", "dame", "muestra", "muestrame",
    "abre", "abrelos", "ábrelos", "unas", "algunas", "algunos", "utilidad",
    "hacer", "mejorar", "ser", "te", "puedan", "mas", "sobre", "tengan",
    "me", "puedes", "podrias", "podrías", "quiero", "ocupo", "ocupa",
    "necesito", "necesita", "buscar", "busques", "buscas", "se", "llama",
    "llamado", "llamada", "llamados", "pero", "es", "son", "medio",
    "famosillo", "famoso", "famosos", "tiene", "tienen", "debe", "deben",
    "haber", "varias", "varios", "ese", "esa", "esos", "esas", "este",
    "esta", "estos", "estas", "aquel", "aquella", "dime", "cuentame",
    "cual", "cuales", "algo", "favor",
}

_MAPEO_GITHUB: dict[str, str] = {
    "herramientas": "tools",
    "herramienta": "tools",
    "diseño": "design",
    "diseno": "design",
    "aplicacion": "app",
    "aplicación": "app",
    "aplicaciones": "apps",
    "agentes": "agents",
    "agente": "agent",
    "locales": "local",
    "interfaz": "ui",
    "desarrollo": "development",
    "codigo": "code",
    "código": "code",
    "bibliotecas": "libraries",
    "librerias": "libraries",
    "libreria": "library",
}


def limpiar_query_github(query: str) -> str:
    """Extrae términos clave y los normaliza para búsquedas efectivas en GitHub API."""
    q_str = str(query or "").strip()
    if not q_str:
        return ""

    # 1. Patrón explícito de nombre: "que se llama X", "llamado X", etc.
    m_nom = re.search(
        r"\b(?:que\s+se\s+llama|llamado|llamada|nombrado|nombre\s+es)\s+([a-zA-Z0-9_\-\.\s]+?)(?:[,\.]|\bpero\b|\by\b|\bque\b|\bcon\b|\btiene\b|\bes\b|$)",
        q_str,
        re.IGNORECASE,
    )
    if m_nom and m_nom.group(1).strip():
        candidato = m_nom.group(1).strip()
        # Si tiene 1 a 4 palabras, es el nombre directo
        if len(candidato.split()) <= 4:
            return candidato

    # 2. Si contiene un identificador estilo owner/repo (ej. debpalash/VoiceStudio)
    m_repo_slug = re.search(r"\b([a-zA-Z0-9_\-]+/[a-zA-Z0-9_\-]+)\b", q_str)
    if m_repo_slug:
        return m_repo_slug.group(1)

    # 3. Si contiene una palabra CamelCase o PascalCase de al menos 4 caracteres (ej. VoiceStudio)
    palabras_camel = re.findall(r"\b[A-Z][a-z0-9]+[A-Z][a-zA-Z0-9]*\b", q_str)
    if palabras_camel:
        return palabras_camel[0]

    # 4. Normalización estándar descartando stop words conversacionales
    palabras = re.findall(r"[a-zA-Z0-9/áéíóúÁÉÍÓÚñÑ]+", q_str)
    filtradas = []
    for p in palabras:
        p_low = p.lower()
        if p_low in _STOP_WORDS_GITHUB:
            continue
        filtradas.append(_MAPEO_GITHUB.get(p_low, p))
    limpia = " ".join(filtradas[:8]).strip()
    return limpia or q_str


def abrir_pestanas(urls: list[str]) -> int:
    """Abre una lista de URLs en pestañas del navegador del usuario."""
    abiertas = 0
    for u in urls:
        u_limpia = str(u).strip()
        if not u_limpia:
            continue
        if any(dom in u_limpia.lower() for dom in DOMINIOS_COMPRAS_FISICAS):
            continue
        if not (u_limpia.startswith("http://") or u_limpia.startswith("https://")):
            u_limpia = f"https://{u_limpia}"
        try:
            webbrowser.open(u_limpia)
            abiertas += 1
        except Exception as exc:
            logger.warning("No se pudo abrir %s: %s", u_limpia, exc)
    return abiertas


def _consultar_api_github(q: str, max_results: int) -> list[dict[str, Any]]:
    # Buscar en nombre y descripción para evitar READMEs con spam de palabras clave
    q_final = q
    if "in:" not in q_final:
        q_final = f"{q_final} in:name,description"
    encoded = urllib.parse.quote(q_final)
    url = f"https://api.github.com/search/repositories?q={encoded}&sort=stars&order=desc&per_page={max(1, min(max_results * 2, 20))}"
    headers = {
        "User-Agent": "Atenea-Assistant-Local",
        "Accept": "application/vnd.github.v3+json",
    }
    gh_tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if gh_tok.strip():
        headers["Authorization"] = f"Bearer {gh_tok.strip()}"
    req = urllib.request.Request(url, headers=headers)
    resultados: list[dict[str, Any]] = []
    spam_prefixes = ("cirosantilli/", "gege-circle/", "996icu/")
    try:
        with urllib.request.urlopen(req, timeout=6.0) as resp:  # nosec B310
            data = json.loads(resp.read().decode("utf-8"))
            for item in data.get("items", []):
                full_name = str(item.get("full_name", "")).strip()
                if any(full_name.lower().startswith(p) for p in spam_prefixes):
                    continue
                resultados.append(
                    {
                        "titulo": full_name,
                        "url": item.get("html_url", ""),
                        "estrellas": item.get("stargazers_count", 0),
                        "descripcion": (item.get("description", "") or "").strip(),
                        "lenguaje": item.get("language", "") or "General",
                    }
                )
                if len(resultados) >= max_results:
                    break
    except Exception as exc:
        logger.warning("Error buscando en GitHub API con '%s': %s", q, exc)
    return resultados


def buscar_repositorios_github(query: str, max_results: int = 5) -> list[dict[str, Any]]:
    """Consulta la API pública de GitHub para encontrar repositorios relevantes."""
    q_limpia = limpiar_query_github(query)
    resultados = _consultar_api_github(q_limpia, max_results)

    # Si busca algo tipo voice studio / voicestudio o términos clave específicos
    if not resultados and ("voice studio" in query.lower() or "voicestudio" in query.lower()):
        for alt in ("voice studio", "VoiceStudio"):
            resultados = _consultar_api_github(alt, max_results)
            if resultados:
                break

    # Si con la consulta limpia completa no hubo resultados, intentar con términos más concisos
    if not resultados and len(q_limpia.split()) > 2:
        palabras = q_limpia.split()
        q_corta = " ".join(palabras[:2])
        resultados = _consultar_api_github(q_corta, max_results)

    if not resultados and q_limpia:
        q_url = urllib.parse.quote(q_limpia)
        resultados.append(
            {
                "titulo": f"Buscar '{q_limpia}' en GitHub",
                "url": f"https://github.com/search?q={q_url}&type=repositories&s=stars&o=desc",
                "estrellas": 0,
                "descripcion": f"Resultados de repositorios en GitHub para {q_limpia}.",
                "lenguaje": "GitHub",
            }
        )
    return resultados


def buscar_web_ddgs(query: str, max_results: int = 5) -> list[dict[str, Any]]:
    """Busca en la web usando DuckDuckGo (ddgs), filtrando tiendas de compras físicas."""
    # Si la consulta parece de software/tecnología pero usa palabras ambiguas como 'herramientas',
    # reforzar para evitar que el buscador devuelva martillos, taladros o ferreterías.
    q_busqueda = query
    palabras_tec = ("diseño", "diseno", "herramientas", "tools", "aplicacion", "app", "ui", "ux", "codigo", "código")
    if any(p in query.lower() for p in palabras_tec) and not any(w in query.lower() for w in ("software", "digital", "github", "web")):
        q_busqueda = f"{query} software digital"

    resultados: list[dict[str, Any]] = []
    try:
        from ddgs import DDGS

        ddgs = DDGS()
        raw = list(ddgs.text(q_busqueda, max_results=max(1, min(max_results * 2, 15))))
        for r in raw:
            href = r.get("href", "") or ""
            # Descartar tiendas de compras físicas (Mercado Libre, Home Depot, etc.)
            if any(dom in href.lower() for dom in DOMINIOS_COMPRAS_FISICAS):
                continue
            resultados.append(
                {
                    "titulo": r.get("title", ""),
                    "url": href,
                    "descripcion": (r.get("body", "") or "").strip(),
                }
            )
            if len(resultados) >= max_results:
                break
    except Exception as exc:
        logger.warning("Error buscando con ddgs: %s", exc)
        try:
            from duckduckgo_search import DDGS as DDGS_old

            raw = list(DDGS_old().text(q_busqueda, max_results=max_results * 2))
            for r in raw:
                href = r.get("href", "") or ""
                if any(dom in href.lower() for dom in DOMINIOS_COMPRAS_FISICAS):
                    continue
                resultados.append(
                    {
                        "titulo": r.get("title", ""),
                        "url": href,
                        "descripcion": (r.get("body", "") or "").strip(),
                    }
                )
                if len(resultados) >= max_results:
                    break
        except Exception:
            pass
    return resultados


def extraer_pagina_playwright(
    url: str, timeout_ms: int = 8000, navegador: str | None = None
) -> dict[str, str]:
    """Extrae el título y texto limpio usando Edge, Brave o Chrome headless."""
    resultado = {"titulo": "", "texto": "", "url": url}
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = _lanzar_browser_playwright(p, navegador)

            try:
                page = browser.new_page()
                page.goto(url, timeout=timeout_ms, wait_until="domcontentloaded")
                titulo = page.title()
                # Extraer texto visible del body
                body_elem = page.locator("body")
                texto_crudo = body_elem.inner_text() if body_elem.count() > 0 else ""
                # Limpiar texto
                texto_limpio = re.sub(r"\n{3,}", "\n\n", texto_crudo).strip()[:3500]
                resultado["titulo"] = titulo
                resultado["texto"] = texto_limpio
            finally:
                browser.close()
    except Exception as exc:
        logger.warning("Playwright no disponible o falló para %s: %s", url, exc)
        if navegador:
            raise
        return _extraer_pagina_fallback(url)
    return resultado


def _extraer_pagina_fallback(url: str) -> dict[str, str]:
    """Respaldo HTTP estándar cuando Playwright no está disponible."""
    res = {"titulo": "", "texto": "", "url": url}
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:  # nosec B310
            html = resp.read().decode("utf-8", errors="ignore")
            m_title = re.search(r"<title[^>]*>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
            if m_title:
                res["titulo"] = re.sub(r"\s+", " ", m_title.group(1)).strip()
            # Limpiar etiquetas HTML básicas
            sin_script = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", html, flags=re.IGNORECASE | re.DOTALL)
            texto = re.sub(r"<[^>]+>", " ", sin_script)
            res["texto"] = re.sub(r"\s+", " ", texto).strip()[:2000]
    except Exception:
        pass
    return res


def capturar_pagina_playwright(
    url: str,
    ruta_salida: str | Path,
    timeout_ms: int = 10000,
    navegador: str | None = None,
) -> str | None:
    """Toma una captura de pantalla de una URL web y la guarda en disco."""
    ruta = Path(ruta_salida)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = _lanzar_browser_playwright(p, navegador)

            try:
                page = browser.new_page(viewport={"width": 1280, "height": 800})
                page.goto(url, timeout=timeout_ms, wait_until="domcontentloaded")
                page.screenshot(path=str(ruta), full_page=False)
                return str(ruta)
            finally:
                browser.close()
    except Exception as exc:
        logger.warning("Fallo al capturar página con Playwright: %s", exc)
        if navegador:
            raise
        return None
