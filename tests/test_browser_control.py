from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from brain.rules import CerebroReglas
from core.browser_session import validar_url_navegador
from core.schemas import Nivel, nivel_de, validar
from skills import REGISTRO, browser_control


def test_browser_schemas_limit_urls_and_gate_interactions():
    navegar = validar(
        "navegar_navegador",
        {"navegador": "Brave", "url": "https://example.com/a"},
    )
    assert navegar.navegador == "brave"
    assert nivel_de("navegar_navegador") == Nivel.N1
    assert nivel_de("leer_pagina_navegador") == Nivel.N1
    assert nivel_de("interactuar_pagina_navegador") == Nivel.N2
    assert REGISTRO["navegar_navegador"] is browser_control.navegar_navegador

    with pytest.raises(ValidationError):
        validar("navegar_navegador", {"url": "javascript:alert(1)"})
    with pytest.raises(ValidationError):
        validar(
            "interactuar_pagina_navegador",
            {"accion": "escribir", "objetivo": "Buscar"},
        )
    with pytest.raises(ValidationError):
        validar(
            "interactuar_pagina_navegador",
            {"accion": "clic_boton", "objetivo": "Enviar", "texto": "inesperado"},
        )


def test_browser_url_rejects_non_web_schemes_and_embedded_credentials():
    assert validar_url_navegador("https://example.com") == "https://example.com"
    with pytest.raises(ValueError):
        validar_url_navegador("file:///C:/Users/test/file.html")
    with pytest.raises(ValueError):
        validar_url_navegador("https://user:password@example.com")


def test_browser_manager_reports_playwright_startup_failure(monkeypatch, tmp_path):
    import sys
    from types import ModuleType

    from core.browser_session import GestorSesionesNavegador

    def fail_startup():
        raise RuntimeError("startup failure")

    playwright_sync_api = ModuleType("playwright.sync_api")
    playwright_sync_api.sync_playwright = fail_startup
    monkeypatch.setitem(sys.modules, "playwright.sync_api", playwright_sync_api)
    manager = GestorSesionesNavegador(tmp_path, timeout_segundos=0.1)

    with pytest.raises(RuntimeError, match="No se pudo iniciar Playwright"):
        manager.navegar("edge", "https://example.com")
    assert manager._hilo is not None
    manager._hilo.join(timeout=1)
    assert not manager._hilo.is_alive()


@pytest.mark.parametrize(
    ("texto", "accion", "parametros_esperados"),
    [
        (
            "Navega en Brave a https://example.com/CaseSensitive",
            "navegar_navegador",
            {"navegador": "brave", "url": "https://example.com/CaseSensitive"},
        ),
        (
            "Lee la página actual en Edge",
            "leer_pagina_navegador",
            {"navegador": "edge"},
        ),
        (
            "Haz clic en el botón Sign In en Brave",
            "interactuar_pagina_navegador",
            {"navegador": "brave", "accion": "clic_boton", "objetivo": "Sign In"},
        ),
    ],
)
def test_browser_rules_route_explicit_edge_and_brave_commands(
    texto: str, accion: str, parametros_esperados: dict[str, str]
):
    propuesta = CerebroReglas().interpretar(texto)
    assert propuesta.accion == accion
    assert propuesta.parametros == parametros_esperados


def test_browser_skills_forward_to_the_session_manager(monkeypatch):
    class GestorFalso:
        def navegar(self, navegador: str, url: str) -> str:
            return f"{navegador}:{url}"

        def leer(self, navegador: str) -> dict[str, str]:
            assert navegador in {"edge", "brave"}
            return {"titulo": "Prueba", "texto": "Contenido local"}

        def interactuar(
            self, navegador: str, accion: str, objetivo: str, texto: str | None
        ) -> str:
            return f"{navegador}:{accion}:{objetivo}:{texto or ''}"

    monkeypatch.setattr(
        browser_control, "obtener_gestor_navegador", lambda: GestorFalso()
    )
    assert browser_control.navegar_navegador(
        SimpleNamespace(navegador="brave", url="https://example.com")
    ) == "brave:https://example.com"
    assert browser_control.leer_pagina_navegador(
        SimpleNamespace(navegador="edge")
    ) == "Página en Edge: Prueba\n\nContenido local"
    assert browser_control.interactuar_pagina_navegador(
        SimpleNamespace(
            navegador="edge", accion="escribir", objetivo="Buscar", texto="Atenea"
        )
    ) == "edge:escribir:Buscar:Atenea"
