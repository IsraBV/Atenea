"""``tts_volumen`` debe bajar la voz en todos los reproductores, no solo en uno."""
import base64
import io
import time

import numpy as np
import pytest
import soundfile as sf

from app.voz import overlay_local, tts_local


def _wav_b64(valor: float = 0.8) -> str:
    buf = io.BytesIO()
    sf.write(buf, np.full(800, valor, dtype="float32"), 8000, format="WAV")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _amplitud(audio_b64: str) -> float:
    datos, _sr = sf.read(io.BytesIO(base64.b64decode(audio_b64)))
    return float(np.max(np.abs(datos)))


def test_factor_volumen_voz_lee_la_unica_fuente():
    assert tts_local.factor_volumen_voz({"tts_volumen": 30}) == pytest.approx(0.3)
    assert tts_local.factor_volumen_voz({"tts_volumen": 0}) == 0.0
    assert tts_local.factor_volumen_voz({"tts_volumen": 150}) == 1.0
    assert tts_local.factor_volumen_voz({"tts_volumen": "raro"}) == 1.0


def test_api_entrega_el_audio_ya_atenuado():
    """Overlay, chat nativo y panel reciben la misma copia escalada."""
    original = _wav_b64()

    atenuado = tts_local.aplicar_volumen_wav(original, {"tts_volumen": 25})

    assert _amplitud(original) == pytest.approx(0.8, abs=0.01)
    assert _amplitud(atenuado) == pytest.approx(0.2, abs=0.01)


def test_volumen_100_no_reescribe_el_audio():
    original = _wav_b64()

    assert tts_local.aplicar_volumen_wav(original, {"tts_volumen": 100}) == original


def test_fallback_sapi_tambien_fija_el_volumen(monkeypatch):
    monkeypatch.setattr(tts_local, "factor_volumen_voz", lambda *args, **kwargs: 0.3)

    comando = tts_local._ps_command("hola", "", 0)

    assert "$s.Volume = 30;" in comando


def test_el_polling_no_rebota_el_volumen_que_el_usuario_bajo():
    overlay = overlay_local.OverlayLocal.__new__(overlay_local.OverlayLocal)
    overlay.config = {}
    overlay._volumen_voz = 30
    overlay._volumen_guardado_en = time.time()
    overlay._root = None
    overlay._ui_thread = None
    overlay._dock = None

    overlay_local.OverlayLocal._aplicar_config(
        overlay, {"tts_volumen": 100, "overlay_opacidad": 0.9}
    )

    assert overlay.config["tts_volumen"] == 30


def test_un_snapshot_viejo_si_actualiza_el_volumen():
    overlay = overlay_local.OverlayLocal.__new__(overlay_local.OverlayLocal)
    overlay.config = {}
    overlay._volumen_voz = 100
    overlay._volumen_guardado_en = time.time() - 30
    overlay._root = None
    overlay._ui_thread = None
    overlay._dock = None

    overlay_local.OverlayLocal._aplicar_config(overlay, {"tts_volumen": 40})

    assert overlay.config["tts_volumen"] == 40


def test_chat_sin_progreso_id_entrega_el_audio_atenuado(tmp_path, monkeypatch):
    """La ruta del chat nativo (sin progreso_id) también baja con el dock."""
    from fastapi.testclient import TestClient

    from api.local_server import crear_app
    from app.voz import tts_local
    from core.audit_log import RegistroAuditoria
    from core.orchestrator import Orquestador
    from core.permissions import Config, Permisos
    from core.schemas import Propuesta

    (tmp_path / "settings.toml").write_text(
        "[voz]\ntts_habilitado = true\ntts_volumen = 25\ntts_voz = 'VoiceLab-Atenea'\n",
        encoding="utf-8",
    )

    class Cerebro:
        def interpretar(self, texto: str) -> Propuesta:
            return Propuesta(accion="conversacion", parametros={"texto": texto})

        def conversar_detalle(self, texto: str, **_kwargs):
            return {"texto": "hola", "pensamiento": "", "metricas": {}}

    orq = Orquestador(
        permisos=Permisos(Config(modo_estricto=False, internet_habilitado=False)),
        auditoria=RegistroAuditoria(tmp_path / "a.jsonl"),
        cerebro=Cerebro(),
        ejecutor=lambda *_args, **_kwargs: "",
        origen="api",
    )
    cliente = TestClient(crear_app(orquestador=orq, token="t", dir_config=tmp_path))
    monkeypatch.setattr(
        tts_local,
        "hablar",
        lambda *_args, **_kwargs: {"audio_b64": _wav_b64(), "formato": "wav"},
    )

    r = cliente.post("/chat", json={"texto": "hola"}, headers={"X-Atenea-Token": "t"})

    assert r.status_code == 200
    assert _amplitud(r.json()["audio_b64"]) == pytest.approx(0.2, abs=0.02)
