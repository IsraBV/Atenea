"""Un solo llama-server para Atenea: chat y visión comparten el puerto 1234.

Antes existía un segundo servidor en 8081 con el mismo GGUF y mmproj. Si
sobrevivía a un reinicio del principal, se duplicaba el modelo en VRAM/RAM y
la GPU quedaba saturada. Estas regresiones impiden que vuelva a aparecer.
"""
from __future__ import annotations

import json
import subprocess
import sys
import urllib.request

from app import desktop_app
from app.voz import vision_local


def test_vision_reutiliza_el_servidor_unico_y_no_lanza_otro(monkeypatch) -> None:
    vistos: list[str] = []

    monkeypatch.setattr(
        desktop_app,
        "matar_llama_servers_duplicados",
        lambda: vistos.append("limpiar") or [],
    )
    monkeypatch.setattr(
        desktop_app,
        "asegurar_llama_server",
        lambda **_kwargs: vistos.append("asegurar") or True,
    )

    def prohibido(*_args, **_kwargs):
        raise AssertionError("la visión no debe lanzar un segundo llama-server")

    monkeypatch.setattr(subprocess, "Popen", prohibido)

    assert vision_local.asegurar_vision_server() is True
    assert vistos == ["limpiar", "asegurar"]


def test_analizar_pantalla_solo_consulta_el_puerto_unico(monkeypatch) -> None:
    urls: list[str] = []

    class Respuesta:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self) -> bytes:
            return json.dumps(
                {"choices": [{"message": {"content": "Se ve una mesa."}}]}
            ).encode("utf-8")

    def urlopen_falso(req, *_args, **_kwargs):
        urls.append(str(getattr(req, "full_url", "")))
        return Respuesta()

    monkeypatch.setattr(vision_local, "asegurar_vision_server", lambda: True)
    monkeypatch.setattr(urllib.request, "urlopen", urlopen_falso)

    resultado = vision_local.analizar_pantalla_multimodal(
        "data:image/jpeg;base64,AAAA", "¿Qué ves?"
    )

    assert resultado == "Se ve una mesa."
    assert len(urls) == 1
    assert urls[0].startswith("http://127.0.0.1:1234/")
    assert "8081" not in " ".join(urls)


def test_limpieza_no_toca_el_servidor_canonico(monkeypatch) -> None:
    """El puerto 1234 se conserva aunque su comando no traiga el modelo."""
    matados: list[int] = []

    class Proceso:
        def __init__(self, pid: int, cmd: list[str]) -> None:
            self.pid = pid
            self.info = {"name": "llama-server.exe", "exe": "llama-server.exe"}
            self._cmd = cmd

        def cmdline(self) -> list[str]:
            return self._cmd

        def kill(self) -> None:
            matados.append(self.pid)

    class PsutilFalso:
        class NoSuchProcess(Exception):
            pass

        class AccessDenied(Exception):
            pass

    modelo = r"C:\Users\ifgom\Atenea\models\Qwen\Qwen3.6-35B-A3B-Q4_K_M-oficial.gguf"
    procesos = [
        Proceso(1, ["llama-server.exe", "--port", "1234"]),
        Proceso(2, ["llama-server.exe", "-m", modelo, "--port", "8081"]),
        Proceso(3, ["llama-server.exe", "-m", modelo, "--port=9000"]),
        Proceso(4, ["llama-server.exe", "-m", "otro.gguf", "--port", "7000"]),
    ]
    PsutilFalso.process_iter = staticmethod(lambda attrs: procesos)  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "psutil", PsutilFalso)

    assert desktop_app.matar_llama_servers_duplicados() == [2, 3]
    assert matados == [2, 3]


def test_puerto_de_args_acepta_formas_con_y_sin_igual() -> None:
    assert desktop_app._puerto_de_args(["llama-server.exe", "--port", "1234"]) == "1234"
    assert desktop_app._puerto_de_args(["llama-server.exe", "--port=8081"]) == "8081"
    assert desktop_app._puerto_de_args(["llama-server.exe"]) == ""
