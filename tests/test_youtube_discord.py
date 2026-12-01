from __future__ import annotations

import sys
from types import ModuleType, SimpleNamespace

import pytest
from pydantic import ValidationError

from brain.rules import CerebroReglas
from core.browser_session import (
    GestorSesionesNavegador,
    url_busqueda_youtube,
)
from core.schemas import Nivel, nivel_de, validar
from skills import REGISTRO, discord_desktop


def test_youtube_url_encodes_query_and_rejects_empty_or_control_text():
    assert url_busqueda_youtube("rock & roll") == (
        "https://www.youtube.com/results?search_query=rock+%26+roll"
    )
    with pytest.raises(ValueError):
        url_busqueda_youtube("")
    with pytest.raises(ValueError):
        url_busqueda_youtube("video\nsegundo")


def test_youtube_action_uses_isolated_browser_session(monkeypatch, tmp_path):
    manager = GestorSesionesNavegador(tmp_path)
    llamadas = []

    def enviar(navegador, accion, parametros):
        llamadas.append((navegador, accion, parametros))
        return "Resultados de YouTube"

    monkeypatch.setattr(manager, "_enviar", enviar)
    monkeypatch.setattr(
        "skills.youtube.obtener_gestor_navegador", lambda: manager
    )
    propuesta = SimpleNamespace(
        navegador="brave", accion="buscar", consulta="gatos jugando"
    )

    from skills.youtube import control_youtube

    assert control_youtube(propuesta) == "Resultados de YouTube"
    assert llamadas == [
        (
            "brave",
            "youtube",
            {
                "accion": "buscar",
                "consulta": "gatos jugando",
                "url": "https://www.youtube.com/results?search_query=gatos+jugando",
            },
        )
    ]


def test_youtube_playback_waits_for_video_to_advance():
    titulo = "Lofi"

    class VideoResult:
        first = None

        def wait_for(self, **_kwargs):
            return None

        def count(self):
            return 1

        def nth(self, _index):
            return self

        def get_attribute(self, _name):
            return titulo

        def inner_text(self):
            return titulo

        def click(self, **_kwargs):
            return None

    class VideoPlayer:
        first = None

        def wait_for(self, **_kwargs):
            return None

    result = VideoResult()
    result.first = result
    player = VideoPlayer()
    player.first = player

    class Page:
        def __init__(self):
            self.playback_wait = None

        def goto(self, *_args, **_kwargs):
            return None

        def locator(self, selector):
            return result if selector.startswith("a#video-title") else player

        def wait_for_url(self, *_args, **_kwargs):
            return None

        def wait_for_function(self, expression, **kwargs):
            self.playback_wait = (expression, kwargs)

    class Context:
        def __init__(self):
            self.page = Page()

        def new_page(self):
            return self.page

    context = Context()
    pages = {}
    solicitud = SimpleNamespace(
        navegador="edge",
        accion="youtube",
        parametros={
            "accion": "reproducir",
            "url": "https://www.youtube.com/results?search_query=lofi",
        },
    )

    respuesta = GestorSesionesNavegador._ejecutar_youtube(
        context, pages, solicitud
    )

    assert respuesta == "Reproduciendo «Lofi» en YouTube."
    assert pages["edge"] is context.page
    assert context.page.playback_wait[1] == {"timeout": 15_000}
    assert "video.currentTime > 0" in context.page.playback_wait[0]


@pytest.mark.parametrize(
    ("texto", "accion", "consulta"),
    [
        ("Busca en YouTube: gatos jugando", "buscar", "gatos jugando"),
        ("Busca videos de jazz en YouTube", "buscar", "videos de jazz"),
        ("Reproduce el video de Daft Punk en YouTube", "reproducir", "Daft Punk"),
    ],
)
def test_rules_route_youtube_search_and_playback(texto, accion, consulta):
    propuesta = CerebroReglas().interpretar(texto)
    assert propuesta.accion == "control_youtube"
    assert propuesta.parametros == {
        "accion": accion,
        "consulta": consulta,
        "navegador": "edge",
    }


@pytest.mark.parametrize(
    ("texto", "accion"),
    [
        ("Alterna el micrófono en Discord", "alternar_microfono"),
        ("Alterna la salida de audio de Discord", "alternar_sordera"),
    ],
)
def test_rules_route_explicit_discord_toggles(texto, accion):
    propuesta = CerebroReglas().interpretar(texto)
    assert propuesta.accion == "control_discord_escritorio"
    assert propuesta.parametros == {"accion": accion}


def test_discord_control_focuses_client_and_sends_only_expected_hotkey(monkeypatch):
    ventana = SimpleNamespace(
        title="Discord",
        isMinimized=False,
        activate=lambda: None,
    )
    pygetwindow = ModuleType("pygetwindow")
    pygetwindow.getWindowsWithTitle = lambda _: [ventana]
    pygetwindow.getActiveWindow = lambda: ventana
    pyautogui = ModuleType("pyautogui")
    hotkeys = []
    pyautogui.hotkey = lambda *teclas: hotkeys.append(teclas)
    monkeypatch.setitem(sys.modules, "pygetwindow", pygetwindow)
    monkeypatch.setitem(sys.modules, "pyautogui", pyautogui)
    monkeypatch.setattr(
        discord_desktop, "sys", SimpleNamespace(platform="win32")
    )
    monkeypatch.setattr(
        discord_desktop, "time", SimpleNamespace(sleep=lambda _: None)
    )

    resultado = discord_desktop.controlar_discord_escritorio(
        SimpleNamespace(accion="alternar_microfono")
    )

    assert hotkeys == [("ctrl", "shift", "m")]
    assert "alternar" in resultado


def test_new_discord_and_youtube_actions_are_registered_and_validated():
    assert REGISTRO["control_discord_escritorio"] is (
        discord_desktop.controlar_discord_escritorio
    )
    assert nivel_de("control_discord_escritorio") == Nivel.N2
    assert nivel_de("control_youtube") == Nivel.N1
    assert validar(
        "control_youtube",
        {"accion": "reproducir", "consulta": "lofi", "navegador": "Brave"},
    ).navegador == "brave"
    with pytest.raises(ValidationError):
        validar("control_youtube", {"accion": "reproducir", "consulta": ""})
    with pytest.raises(ValidationError):
        validar(
            "control_discord_escritorio",
            {"accion": "enviar_mensaje"},
        )
