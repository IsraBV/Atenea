"""Sesiones persistentes y aisladas de Edge y Brave para control web local."""
from __future__ import annotations

import atexit
import logging
import os
import queue
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urlsplit

from core.browser_automation import resolver_ejecutable_navegador

logger = logging.getLogger("atenea.browser.session")

_NAVEGADORES = {"edge": "Microsoft Edge", "brave": "Brave"}
_CENTINELA = object()


@dataclass
class _Solicitud:
    navegador: str
    accion: str
    parametros: dict[str, str]
    terminado: threading.Event = field(default_factory=threading.Event)
    resultado: Any = None
    error: Exception | None = None


def validar_url_navegador(url: str) -> str:
    """Acepta solo URLs HTTP(S), sin credenciales embebidas."""
    valor = str(url or "").strip()
    partes = urlsplit(valor)
    if (
        partes.scheme.lower() not in {"http", "https"}
        or not partes.hostname
        or partes.username is not None
        or partes.password is not None
        or any(c in valor for c in "\r\n")
    ):
        raise ValueError("La navegación solo acepta URLs HTTP o HTTPS válidas.")
    return valor


def url_busqueda_youtube(consulta: str) -> str:
    texto = str(consulta or "").strip()
    if not texto or len(texto) > 200 or any(ord(caracter) < 32 for caracter in texto):
        raise ValueError("Indica una búsqueda de YouTube válida.")
    return f"https://www.youtube.com/results?search_query={quote_plus(texto)}"


def _directorio_perfiles() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "Atenea" / "browser_profiles"


class GestorSesionesNavegador:
    """Mantiene contextos Playwright en un hilo para no mezclar sus bucles."""

    def __init__(
        self,
        directorio_perfiles: Path | None = None,
        *,
        headless: bool = False,
        timeout_segundos: float = 45.0,
    ) -> None:
        self.directorio_perfiles = Path(directorio_perfiles or _directorio_perfiles())
        self.headless = headless
        self.timeout_segundos = timeout_segundos
        self._cola: queue.Queue[_Solicitud | object] = queue.Queue()
        self._candado = threading.Lock()
        self._hilo: threading.Thread | None = None
        self._listo = threading.Event()
        self._error_inicio: Exception | None = None
        self._cerrado = False

    def navegar(self, navegador: str, url: str) -> str:
        navegador = self._validar_navegador(navegador)
        url = validar_url_navegador(url)
        return str(self._enviar(navegador, "navegar", {"url": url}))

    def leer(self, navegador: str) -> dict[str, str]:
        navegador = self._validar_navegador(navegador)
        return self._enviar(navegador, "leer", {})

    def interactuar(
        self,
        navegador: str,
        accion: str,
        objetivo: str,
        texto: str | None = None,
    ) -> str:
        navegador = self._validar_navegador(navegador)
        if accion not in {"clic_boton", "clic_enlace", "escribir"}:
            raise ValueError("La interacción debe ser clic_boton, clic_enlace o escribir.")
        objetivo = str(objetivo or "").strip()
        if not objetivo:
            raise ValueError("Indica el nombre accesible del elemento web.")
        if accion == "escribir" and texto is None:
            raise ValueError("Indica el texto que se colocará en el campo.")
        return str(
            self._enviar(
                navegador,
                "interactuar",
                {"accion": accion, "objetivo": objetivo, "texto": texto or ""},
            )
        )

    def controlar_youtube(self, navegador: str, accion: str, consulta: str) -> str:
        navegador = self._validar_navegador(navegador)
        if accion not in {"buscar", "reproducir"}:
            raise ValueError("La acción de YouTube debe ser buscar o reproducir.")
        consulta = str(consulta or "").strip()
        url = url_busqueda_youtube(consulta)
        return str(
            self._enviar(
                navegador,
                "youtube",
                {"accion": accion, "consulta": consulta, "url": url},
            )
        )

    @staticmethod
    def _validar_navegador(navegador: str) -> str:
        clave = str(navegador or "edge").strip().lower()
        if clave not in _NAVEGADORES:
            raise ValueError("El navegador debe ser 'edge' o 'brave'.")
        return clave

    def _iniciar_hilo(self) -> None:
        with self._candado:
            if self._cerrado:
                raise RuntimeError("El gestor de navegador ya se cerró.")
            if self._hilo is None:
                self._hilo = threading.Thread(
                    target=self._servir,
                    name="AteneaBrowser",
                    daemon=True,
                )
                self._hilo.start()
        if not self._listo.wait(timeout=15):
            raise TimeoutError("Playwright tardó demasiado en iniciar.")
        if self._error_inicio is not None:
            raise RuntimeError(f"No se pudo iniciar Playwright: {self._error_inicio}") from self._error_inicio
        if self._hilo is None or not self._hilo.is_alive():
            raise RuntimeError("El hilo de automatización del navegador se detuvo.")

    def _enviar(self, navegador: str, accion: str, parametros: dict[str, str]) -> Any:
        self._iniciar_hilo()
        solicitud = _Solicitud(navegador, accion, parametros)
        self._cola.put(solicitud)
        if not solicitud.terminado.wait(timeout=self.timeout_segundos):
            raise TimeoutError(f"La operación '{accion}' en {navegador} excedió el tiempo límite.")
        if solicitud.error is not None:
            raise RuntimeError(str(solicitud.error)) from solicitud.error
        return solicitud.resultado

    def _servir(self) -> None:
        contextos: dict[str, Any] = {}
        paginas: dict[str, Any] = {}
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as playwright:
                self._listo.set()
                try:
                    while True:
                        solicitud = self._cola.get()
                        if solicitud is _CENTINELA:
                            break
                        assert isinstance(solicitud, _Solicitud)
                        try:
                            contexto = contextos.get(solicitud.navegador)
                            if contexto is None:
                                ejecutable = resolver_ejecutable_navegador(solicitud.navegador)
                                if ejecutable is None:
                                    raise FileNotFoundError(
                                        f"No se encontró {_NAVEGADORES[solicitud.navegador]} instalado."
                                    )
                                perfil = self.directorio_perfiles / solicitud.navegador
                                perfil.mkdir(parents=True, exist_ok=True)
                                contexto = playwright.chromium.launch_persistent_context(
                                    user_data_dir=str(perfil),
                                    executable_path=str(ejecutable),
                                    headless=self.headless,
                                    args=["--no-first-run", "--no-default-browser-check"],
                                )
                                contexto.set_default_timeout(10_000)
                                contextos[solicitud.navegador] = contexto
                            solicitud.resultado = self._ejecutar(
                                contexto, paginas, solicitud
                            )
                        except Exception as exc:
                            solicitud.error = exc
                            logger.warning(
                                "Falló %s en %s (%s)",
                                solicitud.accion,
                                solicitud.navegador,
                                type(exc).__name__,
                            )
                        finally:
                            solicitud.terminado.set()
                finally:
                    for contexto in contextos.values():
                        try:
                            contexto.close()
                        except Exception as exc:
                            logger.warning(
                                "No se pudo cerrar el contexto del navegador: %s",
                                exc,
                            )
        except Exception as exc:
            self._error_inicio = exc
            self._listo.set()
            logger.warning("No se pudo iniciar Playwright (%s)", type(exc).__name__)
            while True:
                try:
                    solicitud = self._cola.get_nowait()
                except queue.Empty:
                    break
                if solicitud is _CENTINELA:
                    break
                assert isinstance(solicitud, _Solicitud)
                solicitud.error = exc
                solicitud.terminado.set()

    @staticmethod
    def _pagina_actual(paginas: dict[str, Any], navegador: str) -> Any:
        pagina = paginas.get(navegador)
        if pagina is None or pagina.is_closed():
            raise RuntimeError(
                f"No hay una pestaña abierta por Atenea en {_NAVEGADORES[navegador]}; navega a una página primero."
            )
        return pagina

    def _ejecutar(
        self,
        contexto: Any,
        paginas: dict[str, Any],
        solicitud: _Solicitud,
    ) -> Any:
        navegador = solicitud.navegador
        if solicitud.accion == "youtube":
            return self._ejecutar_youtube(contexto, paginas, solicitud)
        if solicitud.accion == "navegar":
            pagina = contexto.new_page()
            pagina.goto(
                solicitud.parametros["url"],
                wait_until="domcontentloaded",
                timeout=20_000,
            )
            paginas[navegador] = pagina
            titulo = pagina.title().strip()
            return f"Página abierta en {_NAVEGADORES[navegador]}: {titulo or 'sin título'}."

        pagina = self._pagina_actual(paginas, navegador)
        if solicitud.accion == "leer":
            texto = pagina.locator("body").inner_text(timeout=10_000).strip()[:4000]
            return {
                "titulo": pagina.title().strip(),
                "url": pagina.url,
                "texto": texto,
            }

        accion = solicitud.parametros["accion"]
        objetivo = solicitud.parametros["objetivo"]
        if accion == "escribir":
            localizador = pagina.get_by_role("textbox", name=objetivo, exact=True)
            if localizador.count() == 0:
                localizador = pagina.get_by_role("searchbox", name=objetivo, exact=True)
        else:
            rol = "button" if accion == "clic_boton" else "link"
            localizador = pagina.get_by_role(rol, name=objetivo, exact=True)
        cantidad = localizador.count()
        if cantidad != 1:
            raise LookupError(
                f"Se esperaba un elemento accesible llamado '{objetivo}', pero se encontraron {cantidad}."
            )
        if accion == "escribir":
            localizador.fill(solicitud.parametros["texto"])
            return "Texto colocado en el campo indicado."
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

        clic_completado = False
        try:
            with contexto.expect_page(timeout=1_000) as nueva_pagina:
                localizador.click()
                clic_completado = True
        except PlaywrightTimeoutError:
            if not clic_completado:
                raise
        else:
            nueva_pagina.value.wait_for_load_state(
                "domcontentloaded",
                timeout=10_000,
            )
            paginas[navegador] = nueva_pagina.value
        return f"Se hizo clic en '{objetivo}'."

    @staticmethod
    def _ejecutar_youtube(
        contexto: Any,
        paginas: dict[str, Any],
        solicitud: _Solicitud,
    ) -> str:
        pagina = contexto.new_page()
        pagina.goto(
            solicitud.parametros["url"],
            wait_until="domcontentloaded",
            timeout=20_000,
        )
        paginas[solicitud.navegador] = pagina
        videos = pagina.locator("a#video-title[href*='/watch']")
        videos.first.wait_for(state="visible", timeout=15_000)
        cantidad = min(videos.count(), 5)
        titulos = [
            (
                videos.nth(indice).get_attribute("title")
                or videos.nth(indice).inner_text()
            ).strip()
            for indice in range(cantidad)
        ]
        titulos = [titulo for titulo in titulos if titulo]
        if not titulos:
            raise LookupError("YouTube no mostró resultados de video para esa búsqueda.")
        if solicitud.parametros["accion"] == "buscar":
            return "Resultados de YouTube:\n" + "\n".join(
                f"{indice}. {titulo}" for indice, titulo in enumerate(titulos, start=1)
            )

        titulo = titulos[0]
        videos.first.click(timeout=10_000)
        pagina.wait_for_url("**/watch*", timeout=20_000)
        video = pagina.locator("video").first
        video.wait_for(state="visible", timeout=15_000)
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

        try:
            pagina.wait_for_function(
                "() => {"
                "const video = document.querySelector('video');"
                "return Boolean(video && !video.paused && video.currentTime > 0);"
                "}",
                timeout=15_000,
            )
        except PlaywrightTimeoutError as exc:
            raise RuntimeError(
                f"YouTube abrió «{titulo}», pero no inició la reproducción."
            ) from exc
        paginas[solicitud.navegador] = pagina
        return f"Reproduciendo «{titulo}» en YouTube."

    def cerrar(self) -> None:
        with self._candado:
            if self._cerrado:
                return
            self._cerrado = True
            hilo = self._hilo
            if hilo is not None and hilo.is_alive():
                self._cola.put(_CENTINELA)
        if hilo is not None and hilo.is_alive():
            hilo.join(timeout=15)
            if hilo.is_alive():
                logger.warning("El hilo del navegador no terminó dentro del tiempo esperado.")


_GESTOR: GestorSesionesNavegador | None = None
_GESTOR_CANDADO = threading.Lock()


def obtener_gestor_navegador() -> GestorSesionesNavegador:
    global _GESTOR
    with _GESTOR_CANDADO:
        if _GESTOR is None:
            _GESTOR = GestorSesionesNavegador()
            atexit.register(_GESTOR.cerrar)
        return _GESTOR
