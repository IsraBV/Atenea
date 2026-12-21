"""Pruebas unitarias para STT y TTS (D27).

Valida integración de faster-whisper en CPU (int8) para percepción de voz ligera
y edge-tts para síntesis de voz neuronal natural en español de México.
"""
from __future__ import annotations

import base64
import pytest
from app.voz import stt_local, tts_local


def test_stt_disponible() -> None:
    assert stt_local.disponible() is True
    assert stt_local.backend_nombre() == "faster_whisper"


def test_stt_audio_vacio_falla() -> None:
    with pytest.raises(stt_local.ErrorSTT, match="datos de audio vacios"):
        stt_local.transcribir_audio(b"")


def test_tts_disponible() -> None:
    assert tts_local.disponible() is True


def test_tts_voces_incluyen_neurales() -> None:
    voces = tts_local.voces()
    assert len(voces) > 0
    # Verifica que la voz neuronal mexicana natural esté presente
    assert any("es-MX-DaliaNeural" in v for v in voces)
    assert any("es-MX-JorgeNeural" in v for v in voces)


def test_tts_texto_vacio_falla() -> None:
    with pytest.raises(tts_local.ErrorTTS, match="texto vacio"):
        tts_local.hablar("   ")


def test_tts_sintetiza_audio_mp3_base64() -> None:
    res = tts_local.hablar("Hola, prueba de voz natural.", voz_nombre="es-MX-DaliaNeural", reproducir_local=False)
    assert res.get("backend") == "edge_tts"
    assert "audio_b64" in res
    assert len(res["audio_b64"]) > 500
    # Verifica que los datos decodifican a bytes MP3 válidos
    audio_bytes = base64.b64decode(res["audio_b64"])
    assert len(audio_bytes) > 500
    # Valida transcripción directa de este audio por faster-whisper en CPU
    stt_res = stt_local.transcribir_audio(audio_bytes, formato="mp3", idioma="es")
    assert stt_res.get("ok") is True
    assert stt_res.get("backend") == "faster_whisper"
    assert len(stt_res.get("texto", "")) > 0


def test_stt_autodetecta_es_y_en() -> None:
    # Transcribe con idioma='auto' (por defecto) en español
    res_es = tts_local.hablar("Hola Atenea abre YouTube", voz_nombre="es-MX-DaliaNeural", reproducir_local=False)
    if res_es.get("audio_b64"):
        raw_es = base64.b64decode(res_es["audio_b64"])
        stt_es = stt_local.transcribir_audio(raw_es, formato="mp3", idioma="auto")
        assert stt_es.get("ok") is True
        assert stt_es.get("idioma") == "es"
        assert len(stt_es.get("texto", "")) > 0

    # Transcribe con idioma='auto' (por defecto) en inglés
    res_en = tts_local.hablar("Hello Atenea open YouTube", voz_nombre="en-US-JennyNeural", reproducir_local=False)
    if res_en.get("audio_b64"):
        raw_en = base64.b64decode(res_en["audio_b64"])
        stt_en = stt_local.transcribir_audio(raw_en, formato="mp3", idioma="auto")
        assert stt_en.get("ok") is True
        assert stt_en.get("idioma") == "en"
        assert len(stt_en.get("texto", "")) > 0


def test_matar_procesos_overlay_seguro() -> None:
    from app.desktop_app import matar_procesos_overlay, matar_procesos_servidor

    # Debe ejecutarse limpiamente sin lanzar excepciones
    matar_procesos_overlay()
    matar_procesos_servidor()


def test_consultar_y_configurar_inicio_windows() -> None:
    from core import config_panel

    actual = config_panel.consultar_inicio_windows()
    assert isinstance(actual, bool)
    # Configurar y verificar lectura
    config_panel.configurar_inicio_windows(False)
    assert config_panel.consultar_inicio_windows() is False


def test_tts_voces_voicelab_detectadas() -> None:
    vcs = tts_local.voces_clonadas()
    assert len(vcs) > 0
    assert any("VoiceLab-Atenea" in v["id"] for v in vcs)
    voces_todas = tts_local.voces()
    assert any("VoiceLab-Atenea" in v for v in voces_todas)


def test_tts_hablar_voz_voicelab_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    # Simula inferencia de voz voicelab para verificar pipeline completo sin latencia
    fake_wav_bytes = b"RIFF" + b"\x00" * 200 + b"WAVEfmt "
    monkeypatch.setattr(
        tts_local,
        "_sintetizar_clonada",
        lambda texto, voz: (fake_wav_bytes, "VoiceLab-Atenea"),
    )
    res = tts_local.hablar("Hola mundo", voz_nombre="VoiceLab-Atenea", reproducir_local=False)
    assert res.get("ok") is True
    assert res.get("backend") in ("chatterbox", "chatterbox_turbo", "xtts_v2")
    assert res.get("voz") == "VoiceLab-Atenea"
    assert res.get("formato") == "wav"
    assert base64.b64decode(res["audio_b64"]) == fake_wav_bytes


def test_comandos_voz_sin_confirmacion():
    """Politica 2026-12-18: por voz N0/N1 no confirman; N2/N3 si confirman."""
    from core.permissions import Config, Permisos
    from core.schemas import Nivel
    permisos = Permisos(Config(modo_estricto=True))
    assert permisos.exige_confirmacion(Nivel.N1, "abrir_aplicacion", origen_voz=True) is False
    assert permisos.exige_confirmacion(Nivel.N1, "control_multimedia", origen_voz=True) is False
    # N2 exige confirmacion (la voz no exime N2/N3).
    assert permisos.exige_confirmacion(Nivel.N2, "spotify_reproducir", origen_voz=True) is True
    # Acciones destructivas N3 siguen exigiendo confirmacion siempre
    assert permisos.exige_confirmacion(Nivel.N3, "eliminar_archivo", origen_voz=True) is True

def test_dividir_en_oraciones() -> None:
    # 1. Caso texto simple
    t1 = "¡Hola, Israel! Esta es una prueba. ¿Cómo estás?"
    frags1 = tts_local.dividir_en_oraciones(t1)
    assert len(frags1) == 3
    assert frags1[0] == "¡Hola, Israel!"
    assert frags1[1] == "Esta es una prueba."
    assert frags1[2] == "¿Cómo estás?"

    # 2. Caso con abreviaturas (no debe romper en "Dr." o "ej.")
    t2 = "El Dr. Gómez vino hoy, ej. para la consulta. Todo salió bien."
    frags2 = tts_local.dividir_en_oraciones(t2)
    assert len(frags2) == 2
    assert "Dr. Gómez" in frags2[0]
    assert "ej." in frags2[0]

    # 3. Caso texto largo sin puntos: debe dividir en comas manteniendo límites
    t3 = "Esta es una oración bastante larga con muchos detalles técnicos, pero que debe dividirse suavemente en las comas para que la síntesis de voz no se retrase y comience inmediatamente a hablarle al usuario sin silencios incómodos ni esperas innecesarias."
    frags3 = tts_local.dividir_en_oraciones(t3, max_chars=120)
    assert len(frags3) > 1
    for f in frags3:
        assert len(f) <= 125


def test_reproducir_audio_local_cola_y_detener() -> None:
    # Buffer WAV de prueba mínimo
    wav_dummy = b"RIFF$" + b"\x00" * 36 + b"WAVEfmt " + b"\x10\x00\x00\x00\x01\x00\x01\x00\x80>\x00\x00\x00}\x00\x00\x02\x00\x10\x00data" + b"\x00" * 20
    # No debe arrojar error
    ok = tts_local.reproducir_audio_local(wav_dummy)
    assert ok is True
    # Detener audio debe limpiar inmediatamente
    tts_local.detener_audio()
    assert tts_local._cola_audio_local.empty()
