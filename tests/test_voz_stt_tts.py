"""Pruebas unitarias para STT y TTS con la voz única de Atenea (`VoiceLab-atenea_natural`).

Valida integración de faster-whisper en CPU (int8) y el motor único de voz
local de Atenea (`VoiceLab-atenea_natural`, sin Edge-TTS ni SAPI Windows).
"""
from __future__ import annotations

import base64
from pathlib import Path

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


def test_tts_solo_expone_voz_unica_atenea() -> None:
    vcs = tts_local.voces_clonadas()
    assert len(vcs) == 1
    assert vcs[0]["id"] == "VoiceLab-atenea_natural"

    voces = tts_local.voces()
    assert len(voces) == 1
    assert "VoiceLab-atenea_natural" in voces[0]
    assert not any("DaliaNeural" in v or "SAPI" in v for v in voces)


def test_tts_texto_vacio_falla() -> None:
    with pytest.raises(tts_local.ErrorTTS, match="texto vacio"):
        tts_local.hablar("   ")


def test_stt_transcribe_voz_de_atenea() -> None:
    """Transcribe directamente la muestra real de voz de Atenea (`atenea_natural.wav`)."""
    wav_atenea = Path(tts_local.VOCES_DIR) / "atenea_natural.wav"
    assert wav_atenea.is_file()
    audio_bytes = wav_atenea.read_bytes()
    stt_res = stt_local.transcribir_audio(audio_bytes, formato="wav", idioma="auto")
    assert stt_res.get("ok") is True
    assert stt_res.get("backend") == "faster_whisper"
    assert stt_res.get("idioma") == "es"
    assert len(stt_res.get("texto", "")) > 0


def test_matar_procesos_overlay_seguro() -> None:
    from app.desktop_app import matar_procesos_overlay, matar_procesos_servidor

    # Debe ejecutarse limpiamente sin lanzar excepciones
    matar_procesos_overlay()
    matar_procesos_servidor()


def test_consultar_y_configurar_inicio_windows() -> None:
    from core import config_panel

    actual = config_panel.consultar_inicio_windows()
    assert isinstance(actual, bool)
    # Configurar y verificar lectura, restaurando siempre la preferencia real del usuario
    try:
        config_panel.configurar_inicio_windows(False)
        assert config_panel.consultar_inicio_windows() is False
    finally:
        config_panel.configurar_inicio_windows(actual)


def test_tts_hablar_voz_atenea_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verifica el pipeline completo de hablar() con la voz única de Atenea sin GPU."""
    fake_wav_bytes = b"RIFF" + b"\x00" * 200 + b"WAVEfmt "
    monkeypatch.setattr(
        tts_local,
        "_sintetizar_clonada",
        lambda texto, voz, **_kw: (fake_wav_bytes, "VoiceLab-atenea_natural"),
    )
    res = tts_local.hablar(
        "Hola mundo", voz_nombre="VoiceLab-atenea_natural", reproducir_local=False
    )
    assert res.get("ok") is True
    assert res.get("backend") == "chatterbox"
    assert res.get("voz") == "VoiceLab-atenea_natural"
    assert res.get("formato") == "wav"
    assert base64.b64decode(res["audio_b64"]) == fake_wav_bytes


def test_comandos_voz_sin_confirmacion() -> None:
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
