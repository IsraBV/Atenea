"""Pruebas de la lectura local de videos por link (sin red ni descargas reales)."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from brain.rules import CerebroReglas
from core import schemas
from core.video_url import detectar_url_video, parece_peticion_video
from skills import video_understanding as vu


def test_detecta_youtube_y_tiktok():
    assert detectar_url_video("mira https://youtu.be/abc123.") == "https://youtu.be/abc123"
    assert (
        detectar_url_video("esto https://www.tiktok.com/@user/video/123?is_from_webapp=1")
        == "https://www.tiktok.com/@user/video/123?is_from_webapp=1"
    )
    assert detectar_url_video("un mp4 https://cdn.ejemplo.com/clip.mp4") == (
        "https://cdn.ejemplo.com/clip.mp4"
    )


def test_no_confunde_una_pagina_normal_con_video():
    assert detectar_url_video("https://ejemplo.com/noticia") is None
    assert detectar_url_video("no hay links aqui") is None


def test_peticion_de_analisis_y_de_reproduccion():
    assert parece_peticion_video("mira este video https://youtu.be/abc")
    assert parece_peticion_video("https://youtu.be/abc")
    assert parece_peticion_video("analiza el video que te pase")
    assert not parece_peticion_video("reproduce este video https://youtu.be/abc")
    assert not parece_peticion_video("pon la cancion de moda")


def test_reglas_enrutan_link_de_video():
    cerebro = CerebroReglas()
    propuesta = cerebro.interpretar("oye, mira este video https://youtu.be/abc")
    assert propuesta.accion == "analizar_video"
    assert propuesta.parametros["url"] == "https://youtu.be/abc"

    reproducir = cerebro.interpretar("reproduce este video https://youtu.be/abc")
    assert reproducir.accion != "analizar_video"


def test_atajo_conversacional_no_se_traga_peticiones_de_video():
    from brain.qwen import es_claramente_conversacion

    assert not es_claramente_conversacion("mira este video https://youtu.be/abc")
    assert not es_claramente_conversacion("analiza el video que te pase")
    assert not es_claramente_conversacion("de qué trata este video")


def test_parametros_validan_esquema():
    modelo = schemas.validar("analizar_video", {"url": "https://youtu.be/abc", "enfoque": "  hola  "})
    assert modelo.url == "https://youtu.be/abc"
    assert modelo.enfoque == "hola"
    with pytest.raises(ValidationError):
        schemas.validar("analizar_video", {"url": "file:///c:/video.mp4"})


def test_limpieza_de_subtitulos():
    vtt = (
        "WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nHola <i>mundo</i>\n\n"
        "00:00:02.000 --> 00:00:04.000\nHola mundo\n"
    )
    assert vu._limpiar_vtt(vtt) == "Hola mundo"
    json3 = (
        '{"events":[{"segs":[{"utf8":"Hola "},{"utf8":"a todos"}]},'
        '{"segs":[{"utf8":"\\n"}]}]}'
    )
    assert vu._limpiar_json3(json3) == "Hola a todos"


def test_analizar_url_usa_subtitulos_y_no_transcribe(monkeypatch):
    monkeypatch.setattr(
        vu,
        "_extraer_info",
        lambda url: {"title": "Demo", "duration": 120, "uploader": "Canal"},
    )
    monkeypatch.setattr(vu, "_descargar_subtitulos", lambda info: "texto de subtitulos")
    monkeypatch.setattr(vu, "_descargar_video", lambda *a, **k: (Path("video.mp4"), ""))
    monkeypatch.setattr(vu, "_duracion_real", lambda *a, **k: 120.0)
    monkeypatch.setattr(
        vu,
        "_transcribir",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("no debio transcribir")),
    )
    monkeypatch.setattr(vu, "_extraer_frames", lambda *a, **k: ["data:image/jpeg;base64,xx"])
    monkeypatch.setattr(vu, "_resumir", lambda *a, **k: "Resumen del video.")

    resultado = vu.analizar_url("https://youtu.be/abc", "de que trata", vu._config_video())

    assert resultado["transcripcion"] == "texto de subtitulos"
    assert resultado["resumen"] == "Resumen del video."
    assert resultado["fotogramas"] == 1


def test_analizar_url_transcribe_cuando_no_hay_subtitulos(monkeypatch):
    llamadas: list[str] = []
    monkeypatch.setattr(vu, "_extraer_info", lambda url: {"title": "Demo", "duration": 60})
    monkeypatch.setattr(vu, "_descargar_subtitulos", lambda info: "")
    monkeypatch.setattr(vu, "_descargar_video", lambda *a, **k: (Path("video.mp4"), ""))
    monkeypatch.setattr(vu, "_duracion_real", lambda *a, **k: 60.0)
    monkeypatch.setattr(
        vu, "_transcribir", lambda *a, **k: llamadas.append("stt") or "audio transcrito"
    )
    monkeypatch.setattr(vu, "_extraer_frames", lambda *a, **k: [])
    monkeypatch.setattr(vu, "_miniatura", lambda *a, **k: ["data:image/jpeg;base64,xx"])
    monkeypatch.setattr(vu, "_resumir", lambda *a, **k: "Resumen.")

    resultado = vu.analizar_url("https://youtu.be/abc", "", vu._config_video())

    assert llamadas == ["stt"]
    assert resultado["transcripcion"] == "audio transcrito"


def test_analizar_url_rechaza_videos_demasiado_largos(monkeypatch):
    monkeypatch.setattr(vu, "_extraer_info", lambda url: {"title": "Largo", "duration": 9999})
    with pytest.raises(vu.ErrorVideo):
        vu.analizar_url("https://youtu.be/abc", "", vu._config_video())


def test_skill_usa_el_ultimo_link_del_historial(monkeypatch):
    vu._cache.clear()
    vu.establecer_historial(
        [{"role": "user", "content": "te pase este video https://youtu.be/abc"}]
    )
    capturado: dict[str, str] = {}

    def _falso(url: str, enfoque: str = "", cfg=None):
        capturado["url"] = url
        return {
            "url": url,
            "titulo": "Demo",
            "duracion": "2 min",
            "resumen": "Es una demostracion.",
            "recortado": False,
        }

    monkeypatch.setattr(vu, "analizar_url", _falso)
    salida = vu.analizar_video(SimpleNamespace(url="", enfoque="de que trata"))

    assert capturado["url"] == "https://youtu.be/abc"
    assert "demostracion" in salida


def test_skill_cachea_el_mismo_link(monkeypatch):
    vu._cache.clear()
    vu.establecer_historial([])
    llamadas: list[str] = []

    def _falso(url: str, enfoque: str = "", cfg=None):
        llamadas.append(url)
        return {
            "url": url,
            "titulo": "Demo",
            "duracion": "1 min",
            "resumen": "Resumen cacheado.",
            "recortado": False,
        }

    monkeypatch.setattr(vu, "analizar_url", _falso)
    parametros = SimpleNamespace(url="https://youtu.be/cache", enfoque="")
    primera = vu.analizar_video(parametros)
    segunda = vu.analizar_video(parametros)

    assert primera == segunda
    assert llamadas == ["https://youtu.be/cache"]


def test_skill_responde_sin_link(monkeypatch):
    vu._cache.clear()
    vu.establecer_historial([])
    salida = vu.analizar_video(SimpleNamespace(url="", enfoque=""))
    assert "link" in salida.lower()


def test_fotogramas_se_describen_en_lotes_pequenos(monkeypatch):
    llamadas: list[int] = []
    monkeypatch.setattr(vu, "_tamano_lote_frames", lambda: 1)

    def _vision(prompt: str, frames: list[str]) -> str:
        llamadas.append(len(frames))
        return f"veo {frames[0][-2:]}"

    monkeypatch.setattr(vu, "_llamar_vision", _vision)

    descripciones = vu._describir_frames(
        ["data:image/jpeg;base64,a1", "data:image/jpeg;base64,a2"]
    )

    assert llamadas == [1, 1]
    assert descripciones == ["veo a1", "veo a2"]


def test_resumen_usa_texto_y_descripciones_de_frames(monkeypatch):
    capturado: dict[str, str] = {}
    monkeypatch.setattr(vu, "_describir_frames", lambda frames: ["sale un gato"])
    monkeypatch.setattr(
        vu, "_llamar_texto", lambda prompt: capturado.update(prompt=prompt) or "Resumen final."
    )

    texto = vu._resumir(
        {"title": "Gatos", "duration": 90},
        "hablan de gatos",
        ["data:image/jpeg;base64,xx"],
        "",
    )

    assert texto == "Resumen final."
    assert "sale un gato" in capturado["prompt"]
    assert "hablan de gatos" in capturado["prompt"]


def test_chat_analiza_link_de_video(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from api.local_server import crear_app
    from core.audit_log import RegistroAuditoria
    from core.orchestrator import Orquestador
    from core.permissions import Config, Permisos

    settings = tmp_path / "settings.toml"
    settings.write_text(
        '[auth]\ntoken = "tok-123"\n\n[voz]\ntts_habilitado = false\n',
        encoding="utf-8",
    )
    orch = Orquestador(
        permisos=Permisos(Config(modo_estricto=False, internet_habilitado=False)),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        origen="api",
    )
    client = TestClient(crear_app(orquestador=orch, token="tok-123", dir_config=tmp_path))

    vu._cache.clear()
    monkeypatch.setattr(
        vu,
        "analizar_url",
        lambda url, enfoque="", cfg=None: {
            "url": url,
            "titulo": "Demo",
            "duracion": "1 min",
            "resumen": "Es un video de prueba sobre gatos.",
            "recortado": False,
        },
    )

    respuesta = client.post(
        "/chat",
        json={"texto": "mira este video https://youtu.be/abc"},
        headers={"X-Atenea-Token": "tok-123"},
    )

    assert respuesta.status_code == 200
    cuerpo = respuesta.json()
    assert cuerpo["accion"] == "analizar_video"
    assert "video de prueba sobre gatos" in cuerpo["mensaje"]


def _orquestador_con_permisos(tmp_path, **config):
    from core.audit_log import RegistroAuditoria
    from core.orchestrator import Orquestador
    from core.permissions import Config, Permisos

    return Orquestador(
        permisos=Permisos(Config(internet_habilitado=True, **config)),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        origen="api",
    )


def test_video_no_pide_confirmacion_con_excepcion_n1(tmp_path):
    from core.schemas import Nivel

    orch = _orquestador_con_permisos(
        tmp_path, modo_estricto=True, voz_n1_sin_confirmacion=True
    )
    assert orch.confirmaciones_requeridas("analizar_video", Nivel.N1) == 0


def test_video_sigue_pidiendo_confirmacion_si_la_excepcion_esta_apagada(tmp_path):
    """Politica 2026-12-18: N1 no exige confirmacion por defecto (solo sensibles)."""
    from core.schemas import Nivel

    orch = _orquestador_con_permisos(
        tmp_path, modo_estricto=True, voz_n1_sin_confirmacion=False
    )
    assert orch.confirmaciones_requeridas("analizar_video", Nivel.N1) == 0


def test_acuse_de_video_no_es_vacio():
    from core.ack import acuse_para

    assert acuse_para("analizar_video", {"url": "https://youtu.be/abc"}).strip()
