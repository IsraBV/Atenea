"""Un solo llama-server para Atenea: chat y visión comparten el puerto 1234.

Antes existía un segundo servidor en 8081 con el mismo GGUF y mmproj. Si
sobrevivía a un reinicio del principal, se duplicaba el modelo en VRAM/RAM y
la GPU quedaba saturada. Estas regresiones impiden que vuelva a aparecer.
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from app import desktop_app
from app.voz import vision_local

RAIZ = Path(__file__).resolve().parents[1]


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


def test_deduplica_dos_servidores_en_el_puerto_unico(monkeypatch) -> None:
    """Dos API/GUI arrancando a la vez pueden dejar dos servidores en 1234."""
    modelo = r"C:\Users\ifgom\Atenea\models\Qwen\Qwen3.6-35B-A3B-Q4_K_M-oficial.gguf"
    matados: list[int] = []

    class Proceso:
        def __init__(self, pid: int, puerto: str, creado: float) -> None:
            self.pid = pid
            self.info = {"name": "llama-server.exe", "exe": "llama-server.exe"}
            self._cmd = ["llama-server.exe", "-m", modelo, "--port", puerto]
            self._creado = creado

        def cmdline(self) -> list[str]:
            return self._cmd

        def create_time(self) -> float:
            return self._creado

        def kill(self) -> None:
            matados.append(self.pid)

    class PsutilFalso:
        class NoSuchProcess(Exception):
            pass

        class AccessDenied(Exception):
            pass

    procesos = [
        Proceso(10, "1234", 100.0),  # el primero se queda
        Proceso(20, "1234", 101.0),  # duplicado de la GUI
        Proceso(30, "8081", 102.0),  # duplicado heredado de vision
    ]
    PsutilFalso.process_iter = staticmethod(lambda attrs: procesos)  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "psutil", PsutilFalso)

    assert desktop_app.matar_llama_servers_duplicados() == [30, 20]
    assert matados == [30, 20]


def test_no_lanza_otro_si_un_proceso_ya_carga_el_modelo(monkeypatch) -> None:
    """Durante la carga el puerto no responde, pero el proceso ya existe."""
    monkeypatch.setattr(desktop_app, "matar_llama_servers_duplicados", lambda: [])
    monkeypatch.setattr(desktop_app, "hay_llama_server_en_puerto_unico", lambda: True)

    def prohibido(*_args, **_kwargs):
        raise AssertionError("no se debe lanzar un segundo modelo")

    monkeypatch.setattr(subprocess, "Popen", prohibido)

    assert desktop_app._asegurar_llama_server_sin_lock() is True


def test_arranque_del_modelo_esta_serializado_entre_hilos(monkeypatch) -> None:
    activos = 0
    max_activos = 0
    candado = threading.Lock()

    def cuerpo(*_args, **_kwargs) -> bool:
        nonlocal activos, max_activos
        with candado:
            activos += 1
            max_activos = max(max_activos, activos)
        time.sleep(0.05)
        with candado:
            activos -= 1
        return True

    monkeypatch.setattr(desktop_app, "_asegurar_llama_server_sin_lock", cuerpo)
    hilos = [threading.Thread(target=desktop_app.asegurar_llama_server) for _ in range(3)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()

    assert max_activos == 1


def test_la_gui_no_carga_una_segunda_copia_de_la_voz() -> None:
    """La API transcribe y sintetiza; la GUI solo muestra la ventana."""
    gui = (RAIZ / "app" / "desktop_app.py").read_text(encoding="utf-8")
    api = (RAIZ / "api" / "local_server.py").read_text(encoding="utf-8")

    assert "_obtener_modelo_faster_whisper" not in gui
    assert "precargar_xtts" not in gui
    assert "stt_local.precargar_modelo()" in api
    assert "tts_local.precargar_xtts()" in api


def test_recuperacion_reutiliza_el_unico_servidor(monkeypatch) -> None:
    """Tras un cambio de perfil fallido se espera al mismo motor, no a otro."""
    estados = iter([False, True])
    asegurados: list[dict] = []

    monkeypatch.setattr(desktop_app, "llama_salud_ok", lambda: next(estados))
    monkeypatch.setattr(
        desktop_app,
        "asegurar_llama_server",
        lambda **kwargs: asegurados.append(kwargs) or True,
    )
    monkeypatch.setattr(desktop_app.time, "sleep", lambda _segundos: None)

    assert desktop_app.asegurar_modelo_para_uso(esperar_segundos=5.0) is True
    assert asegurados == [{}]


def test_recuperacion_no_intenta_nada_si_el_servidor_ya_responde(monkeypatch) -> None:
    def prohibido(**_kwargs):
        raise AssertionError("no debe lanzar otro servidor si /health ya responde")

    monkeypatch.setattr(desktop_app, "llama_salud_ok", lambda: True)
    monkeypatch.setattr(desktop_app, "asegurar_llama_server", prohibido)

    assert desktop_app.asegurar_modelo_para_uso() is True


def test_recuperacion_falla_sin_lanzar_procesos_duplicados(monkeypatch) -> None:
    monkeypatch.setattr(desktop_app, "llama_salud_ok", lambda: False)
    monkeypatch.setattr(desktop_app, "asegurar_llama_server", lambda **kwargs: False)

    assert desktop_app.asegurar_modelo_para_uso(esperar_segundos=1.0) is False


def test_el_chat_recupera_el_modelo_antes_de_inferir() -> None:
    codigo = (RAIZ / "api" / "local_server.py").read_text(encoding="utf-8")
    assert "asegurar_modelo_para_uso" in codigo
    indice_asegura = codigo.index("asegurar_modelo_para_uso")
    indice_llamada = codigo.index("orch.responder_conversacion_detalle(")
    assert indice_asegura < indice_llamada


def test_perfil_juego_no_recorta_el_contexto(monkeypatch) -> None:
    """Regresión: -c 4096 hacía que el prompt de Atenea devolviera 400."""
    cfg = {
        "moe_cache_mib": 0,
        "batch_size": 512,
        "ubatch_size": 128,
        "ctx_size": 8192,
        "temperatura": 0.7,
        "top_p": 0.8,
        "top_k": 20,
        "min_p": 0.0,
        "presence_penalty": 1.5,
        "repeat_penalty": 1.0,
        "fit_habilitado": False,
        "cache_type_k": "q8_0",
        "cache_type_v": "q8_0",
        "threads": 8,
        "threads_batch": 16,
        "parallel": 1,
    }
    args = desktop_app.construir_args_llama_server(
        Path("llama-server.exe"), Path("modelo.gguf"), None, cfg
    )
    assert args[args.index("-c") + 1] == "8192"
    assert args[args.index("-b") + 1] == "512"
    assert args[args.index("-ub") + 1] == "128"
    assert args[args.index("--moe-cache-mib") + 1] == "0"
