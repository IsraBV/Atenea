"""Perfiles trabajo/juego de Qwen: mismo GGUF y mmproj, solo banderas del motor."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from core import config_panel
from core import perfiles_qwen as pq


@pytest.fixture(autouse=True)
def estado_limpio(monkeypatch: pytest.MonkeyPatch):
    pq._reset()
    monkeypatch.setattr(pq, "_auditar", lambda *args, **kwargs: None)
    yield
    pq._reset()


def test_overrides_son_distintos_y_no_alteran_personalidad() -> None:
    trabajo = pq._OVERRIDES[pq.TRABAJO]
    juego = pq._OVERRIDES[pq.JUEGO]
    assert trabajo == {
        "moe_cache_mib": 1024,
        "batch_size": 1024,
        "ubatch_size": 512,
        "ctx_size": 16384,
        "mmproj_offload": True,
    }
    assert juego == {
        "moe_cache_mib": 0,
        "batch_size": 512,
        "ubatch_size": 128,
        "ctx_size": 16384,
        "mmproj_offload": False,
        "thinking_habilitado": False,
        "reasoning_budget": 0,
    }
    claves = set(trabajo) | set(juego)
    assert "temperatura" not in claves
    assert "top_p" not in claves
    assert "mmproj" not in claves


def test_sin_iniciar_no_hay_overrides() -> None:
    assert pq.nombre_activo() == pq.TRABAJO
    assert pq.overrides_activos() == {}


def test_aplicar_pasa_overrides_al_reinicio(monkeypatch: pytest.MonkeyPatch) -> None:
    vistos: list[dict] = []

    def falso_reinicio(**kwargs):
        vistos.append(kwargs)
        return True

    monkeypatch.setattr("app.desktop_app.reiniciar_llama_server", falso_reinicio)
    assert pq.aplicar(pq.JUEGO, motivo="prueba") is True
    assert vistos[0]["overrides"] == pq._OVERRIDES[pq.JUEGO]
    assert pq.nombre_activo() == pq.JUEGO
    assert pq.overrides_activos()["moe_cache_mib"] == 0
    assert pq.estado()["servidor_listo"] is True


def test_reinicio_fallido_conserva_el_perfil(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.desktop_app.reiniciar_llama_server", lambda **kwargs: False)
    assert pq.aplicar(pq.JUEGO) is False
    assert pq.nombre_activo() == pq.TRABAJO
    assert pq.overrides_activos() == {}
    assert pq.estado()["servidor_listo"] is False


def test_orden_explicita_no_miente_si_falla_el_motor(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regresión: el modo juego se auditaba como bueno aunque 1234 quedara caído."""
    auditados: list[tuple[str, bool]] = []
    monkeypatch.setattr("app.desktop_app.reiniciar_llama_server", lambda **kwargs: False)
    monkeypatch.setattr(pq, "_auditar", lambda perfil, motivo, exito: auditados.append((motivo, exito)))

    assert pq.aplicar(pq.JUEGO, forzar=True, motivo="modo_juego_activar") is False
    # El overlay sigue en juego, pero el auditor y /estado/modelo no mienten.
    assert pq.estado()["en_juego"] is True
    assert pq.nombre_activo() == pq.JUEGO
    assert pq.estado()["servidor_listo"] is False
    assert auditados == [("modo_juego_activar", False)]


def test_voz_desde_razonamiento_maximo_actualiza_la_etiqueta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regresión: «Razonamiento Máximo» + «modo juego» por voz debe decir «Juego»."""
    monkeypatch.setattr("app.desktop_app.reiniciar_llama_server", lambda **kwargs: False)
    assert pq.sincronizar("Razonamiento Máximo", motivo="panel") is True
    assert pq.nombre_visible() == "Razonamiento Máximo"
    assert pq.nombre_activo() == pq.TRABAJO

    pq.aplicar(pq.JUEGO, forzar=True, motivo="voz")

    assert pq.nombre_activo() == pq.JUEGO
    assert pq.estado()["en_juego"] is True
    assert pq.nombre_visible() == "Modo Juego"


def test_perfil_desconocido_se_rechaza() -> None:
    with pytest.raises(ValueError):
        pq.aplicar("otro")


def test_debounce_exige_tres_muestras(monkeypatch: pytest.MonkeyPatch) -> None:
    aplicados: list[str] = []

    def falso_aplicar(perfil: str, **kwargs: object) -> bool:
        aplicados.append(perfil)
        return True

    monkeypatch.setattr(pq, "aplicar", falso_aplicar)
    pq.notar_muestra(True)
    pq.notar_muestra(True)
    assert aplicados == []
    pq.notar_muestra(True)
    assert aplicados == [pq.JUEGO]


def test_muestra_estable_resetea_el_contador() -> None:
    pq.notar_muestra(True)
    pq.notar_muestra(False)
    assert pq.estado()["muestras"] == 0


def test_el_enfriamiento_evita_oscilar_entre_perfiles(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regresion: `_ultimo_cambio` era local y el motor se reiniciaba cada 15 s."""
    reloj = [1000.0]
    monkeypatch.setattr(pq, "time", SimpleNamespace(monotonic=lambda: reloj[0]))
    monkeypatch.setattr("app.desktop_app.reiniciar_llama_server", lambda **kwargs: True)

    for _ in range(3):
        pq.notar_muestra(True)
    assert pq.nombre_activo() == pq.JUEGO

    reloj[0] += 10
    for _ in range(3):
        pq.notar_muestra(False)
    assert pq.nombre_activo() == pq.JUEGO

    reloj[0] += 50
    for _ in range(3):
        pq.notar_muestra(False)
    assert pq.nombre_activo() == pq.TRABAJO


def test_no_reinicia_mientras_el_modelo_esta_respondiendo(monkeypatch: pytest.MonkeyPatch) -> None:
    vistos: list[dict] = []

    def falso_reinicio(**kwargs):
        vistos.append(kwargs)
        return True

    monkeypatch.setattr("app.desktop_app.reiniciar_llama_server", falso_reinicio)
    monkeypatch.setattr("brain.conversacion.llm_local.hay_peticiones_activas", lambda: True)

    for _ in range(3):
        pq.notar_muestra(True)
    assert vistos == []
    assert pq.nombre_activo() == pq.TRABAJO


def test_umbral_de_gpu_solo_cuenta_si_se_sostiene() -> None:
    """Un pico de inferencia propia no debe provocar un cambio de perfil."""
    pico = SimpleNamespace(
        procesos_detectados=(), umbral_alto=True, modo_gaming=True
    )
    consecutivas = 0
    for _ in range(pq._UMBRAL_MUESTRAS_SOSTENIDAS - 1):
        activo, consecutivas = pq._evaluar_telemetria(pico, consecutivas)
        assert activo is False
    activo, consecutivas = pq._evaluar_telemetria(pico, consecutivas)
    assert activo is True

    calmado = SimpleNamespace(
        procesos_detectados=(), umbral_alto=False, modo_gaming=False
    )
    assert pq._evaluar_telemetria(calmado, consecutivas) == (False, 0)

    juego = SimpleNamespace(
        procesos_detectados=("valorant.exe",), umbral_alto=False, modo_gaming=True
    )
    assert pq._evaluar_telemetria(juego, 0) == (True, 0)


def test_ruta_modelo_solo_acepta_gguf_absoluto() -> None:
    defecto = config_panel._LLM_DEFAULTS["ruta_modelo"]
    valida = config_panel._normalizar_valor_llm("ruta_modelo", r"C:\modelos\qwen.gguf", defecto)
    assert valida == r"C:\modelos\qwen.gguf"
    assert config_panel._normalizar_valor_llm("ruta_modelo", "qwen.gguf", defecto) == defecto
    assert config_panel._normalizar_valor_llm("ruta_modelo", r"C:\modelos\qwen.bin", defecto) == defecto


def test_default_ruta_modelo_es_el_gguf_oficial() -> None:
    ruta = config_panel._LLM_DEFAULTS["ruta_modelo"]
    assert ruta.endswith("Qwen4-35B-A3B-Q4_K_M-00001-of-00003.gguf")


def test_overlay_muestra_el_perfil_que_informa_la_api() -> None:
    from app.voz import overlay_local

    overlay = overlay_local.OverlayLocal()
    overlay.registrar_perfil(pq.TRABAJO)
    assert overlay._texto_perfil() == "Normal"
    overlay.registrar_perfil(pq.JUEGO)
    assert overlay._texto_perfil() == "Modo Juego"
    overlay.registrar_perfil("desconocido")
    assert overlay._texto_perfil() == "Modo Juego"


def test_detener_mata_duplicados_pero_no_toca_otros_llama_server(monkeypatch: pytest.MonkeyPatch) -> None:
    from app import desktop_app

    matados: list[int] = []
    modelo = r"C:\Users\ifgom\Atenea\models\Qwen\Qwen3.6-35B-A3B-Q4_K_M-oficial.gguf"

    class Proceso:
        def __init__(self, pid: int, puerto: str, nuestro: bool = False) -> None:
            self.pid = pid
            self.info = {"name": "llama-server.exe", "exe": "llama-server.exe"}
            self._cmd = (
                ["llama-server.exe", "-m", modelo, "--port", puerto]
                if nuestro
                else ["llama-server.exe", "--port", puerto]
            )

        def cmdline(self) -> list[str]:
            return self._cmd

        def kill(self) -> None:
            matados.append(self.pid)

    class Procesos:
        def __init__(self, pid: int) -> None:
            self._pid = pid

        def kill(self) -> None:
            matados.append(self._pid)

    class PsutilFalso:
        class NoSuchProcess(Exception):
            pass

        class AccessDenied(Exception):
            pass

        @staticmethod
        def net_connections(kind: str) -> list:
            return []

        @staticmethod
        def Process(pid: int) -> Procesos:
            return Procesos(pid)

    procesos = [
        Proceso(111, "1234"),  # servidor canonico
        Proceso(222, "8081", nuestro=True),  # duplicado heredado con el mismo GGUF
        Proceso(333, "9000"),  # llama-server de otra aplicacion
    ]
    PsutilFalso.process_iter = staticmethod(lambda attrs: procesos)  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "psutil", PsutilFalso)
    monkeypatch.setattr(desktop_app.sys, "platform", "linux")

    desktop_app.detener_llama_server()
    assert sorted(matados) == [111, 222]
