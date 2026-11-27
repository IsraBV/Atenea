"""Pruebas unitarias para las 5 correcciones de Atenea:
1. Persistencia y no reseteo del volumen del overlay.
2. Cancelación limpia en segundo plano sin mensajes duplicados.
3. Retroceder seguro y atómico en SQLite.
4. Optimización de latencia directa con reglas deterministas.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any
import time
import pytest
from starlette.testclient import TestClient

from api.local_server import crear_app
from core import config_panel, progreso
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos
from core.schemas import Propuesta


class DummyBrain:
    nombre = "dummy"

    def interpretar(self, texto: str) -> Propuesta:
        if "reproduce" in texto.lower() or "spotify" in texto.lower():
            return Propuesta(accion="spotify_reproducir", parametros={"cancion": "cancion test"}, confianza=0.9)
        return Propuesta(accion="conversacion", parametros={"texto": texto}, confianza=0.9)

    def conversar(self, texto: str) -> str:
        return "Respuesta dummy de Atenea."

    def conversar_detalle(self, texto: str, **kwargs: Any) -> tuple[str, str]:
        return "Respuesta dummy detallada.", "Pensamiento dummy."


@pytest.fixture
def cliente_app(tmp_path: Path):
    settings_toml = tmp_path / "settings.toml"
    settings_toml.write_text(
        '[auth]\ntoken = "tok-123"\n\n[voz]\ntts_habilitado = false\ntts_volumen = 100\n',
        encoding="utf-8",
    )
    orch = Orquestador(
        permisos=Permisos(Config(modo_estricto=False, internet_habilitado=True)),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        cerebro=DummyBrain(),
        ejecutor=lambda accion, parametros, permisos: "Ejecución simulada exitosa.",
        origen="api",
    )
    app = crear_app(orquestador=orch, token="tok-123", dir_config=tmp_path)
    return TestClient(app), tmp_path


def test_fijar_volumen_persiste_y_no_se_resetea(cliente_app):
    client, tmp_path = cliente_app
    cab = {"X-Atenea-Token": "tok-123"}

    # 1. Fijar volumen al 30%
    r = client.post("/voz/volumen", json={"volumen": 30}, headers=cab)
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert r.json()["volumen"] == 30

    # 2. Obtener volumen por API
    r_get = client.get("/voz/volumen", headers=cab)
    assert r_get.status_code == 200
    assert r_get.json()["volumen"] == 30

    # 3. Verificar que settings.toml realmente se actualizó
    voz = config_panel.leer_voz(tmp_path)
    assert int(voz.get("tts_volumen", 0)) == 30


def test_overlay_ve_actividad_real_y_trabajo_en_curso(cliente_app):
    """El overlay debe saber si el usuario habló o si hay trabajo en la API."""
    client, _ = cliente_app
    cab = {"X-Atenea-Token": "tok-123"}

    antes = client.get("/voz/overlay", headers=cab).json()
    assert 0 < antes["ultima_interaccion"] <= time.time()
    assert antes["ocupado"] is False

    pid = progreso.iniciar("p_actividad_iniciativa_test")
    try:
        en_trabajo = client.get("/voz/overlay", headers=cab).json()
        assert en_trabajo["ocupado"] is True
    finally:
        progreso.finalizar(pid)

    t0 = time.time()
    client.post("/voz/actividad", headers=cab)
    despues = client.get("/voz/overlay", headers=cab).json()
    assert despues["ultima_interaccion"] >= t0


def test_mensaje_proactivo_no_cuenta_como_interaccion(cliente_app):
    """La frase que lanza Atenea no debe resetear su propio temporizador."""
    client, _ = cliente_app
    cab = {"X-Atenea-Token": "tok-123"}
    r_chat = client.post("/chats", json={"titulo": "Proactivo reloj"}, headers=cab)
    cid = r_chat.json()["chat"]["id"]

    antes = client.get("/voz/overlay", headers=cab).json()["ultima_interaccion"]
    client.post(
        "/chat/mensaje_asistente",
        json={"mensaje": "Vine sola", "chat_id": cid},
        headers=cab,
    )
    despues = client.get("/voz/overlay", headers=cab).json()["ultima_interaccion"]
    assert despues == antes


def test_mensaje_asistente_sin_chat_id_usa_el_reciente(cliente_app):
    """La iniciativa proactiva no debe llamar a ChatStore.chat_activo (no existe)."""
    client, _ = cliente_app
    cab = {"X-Atenea-Token": "tok-123"}

    r_chat = client.post("/chats", json={"titulo": "Proactivo"}, headers=cab)
    cid = r_chat.json()["chat"]["id"]

    r = client.post(
        "/chat/mensaje_asistente",
        json={"mensaje": "Hola, vine sola"},
        headers=cab,
    )
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert r.json()["chat_id"] == cid


def test_cancelacion_impide_guardado_de_mensaje_asistente(cliente_app):
    client, _ = cliente_app
    cab = {"X-Atenea-Token": "tok-123"}

    # Crear chat
    r_chat = client.post("/chats", json={"titulo": "Test Cancel"}, headers=cab)
    cid = r_chat.json()["chat"]["id"]

    # Simular una cancelación activa de progreso
    pid = "p_canc_test_99"
    progreso.iniciar(pid)
    progreso.cancelar(pid)

    # Llamar a /chat con el pid cancelado
    r_post = client.post("/chat", json={"texto": "Hola Atenea", "chat_id": cid, "progreso_id": pid}, headers=cab)
    assert r_post.status_code == 200
    data = r_post.json()
    assert data.get("cancelado") is True or data.get("ok") is False

    # Verificar que el mensaje del asistente NO fue agregado al chat
    r_det = client.get(f"/chats/{cid}", headers=cab)
    mensajes = r_det.json()["mensajes"]
    roles = [m["rol"] for m in mensajes]
    assert "assistant" not in roles


def test_retroceder_chat_cancela_y_remueve_mensajes(cliente_app):
    client, _ = cliente_app
    cab = {"X-Atenea-Token": "tok-123"}

    # Crear chat
    r_chat = client.post("/chats", json={"titulo": "Test Retroceder"}, headers=cab)
    cid = r_chat.json()["chat"]["id"]

    # Enviar mensaje 1
    r_m1 = client.post("/chat", json={"texto": "Primer mensaje", "chat_id": cid}, headers=cab)
    mid_u1 = r_m1.json()["user_mensaje_id"]

    # Enviar mensaje 2
    r_m2 = client.post("/chat", json={"texto": "Segundo mensaje para retroceder", "chat_id": cid}, headers=cab)
    mid_u2 = r_m2.json()["user_mensaje_id"]

    # Retroceder desde mensaje 2
    r_retro = client.post(
        f"/chats/{cid}/retroceder",
        json={"mensaje_id": mid_u2, "incluir_mismo": True},
        headers=cab,
    )
    assert r_retro.status_code == 200
    assert r_retro.json()["ok"] is True
    assert mid_u2 in r_retro.json()["eliminados"]

    # Verificar que el mensaje 2 ya no está pero el mensaje 1 sigue intacto
    r_det = client.get(f"/chats/{cid}", headers=cab)
    mensajes = r_det.json()["mensajes"]
    textos = [m["texto"] for m in mensajes]
    assert "Primer mensaje" in textos
    assert "Segundo mensaje para retroceder" not in textos


def test_chat_preserva_archivos_info_y_texto_usuario(cliente_app):
    client, _ = cliente_app
    cab = {"X-Atenea-Token": "tok-123"}

    r_chat = client.post("/chats", json={"titulo": "Test Archivos"}, headers=cab)
    cid = r_chat.json()["chat"]["id"]

    texto_largo = "Contenido extraído del documento: " + ("lorem ipsum " * 2000)
    archivos = [
        {"nombre": "reporte.docx", "tamano": 10240, "texto": texto_largo},
        {"nombre": "datos.pdf", "tamano": 20480, "texto": "Datos de prueba"},
    ]

    r_post = client.post(
        "/chat",
        json={
            "texto": "Prompt con archivos: " + texto_largo,
            "texto_usuario": "Por favor revisa estos 2 documentos adjuntos",
            "archivos_info": archivos,
            "chat_id": cid,
        },
        headers=cab,
    )
    assert r_post.status_code == 200
    mid_u = r_post.json()["user_mensaje_id"]

    r_det = client.get(f"/chats/{cid}", headers=cab)
    assert r_det.status_code == 200
    mensajes = r_det.json()["mensajes"]
    m_user = next(m for m in mensajes if m["id"] == mid_u)

    assert m_user["meta"]["texto_usuario"] == "Por favor revisa estos 2 documentos adjuntos"
    assert len(m_user["meta"]["archivos_info"]) == 2
    assert m_user["meta"]["archivos"] == ["reporte.docx", "datos.pdf"]


def test_retroceder_no_borra_archivos_de_usuario_por_defecto(cliente_app):
    client, _ = cliente_app
    cab = {"X-Atenea-Token": "tok-123"}

    r_chat = client.post("/chats", json={"titulo": "Test No Borrar Archivos"}, headers=cab)
    cid = r_chat.json()["chat"]["id"]

    r_msg = client.post(
        "/chat",
        json={
            "texto": "Mensaje con archivo",
            "texto_usuario": "Adjunto este archivo",
            "archivos_info": [{"nombre": "mi_archivo.pdf", "tamano": 100, "texto": "abc"}],
            "chat_id": cid,
        },
        headers=cab,
    )
    mid = r_msg.json()["user_mensaje_id"]

    # Retroceder sin especificar revertir_archivos (debe ser False por defecto)
    r_retro = client.post(
        f"/chats/{cid}/retroceder",
        json={"mensaje_id": mid, "incluir_mismo": True},
        headers=cab,
    )
    assert r_retro.status_code == 200
    assert r_retro.json()["ok"] is True
    # No se reportan archivos eliminados de snapshots
    assert r_retro.json().get("archivos_revertidos", []) == []


def test_overlay_aplica_volumen_al_audio_de_chat(monkeypatch):
    """El -/+ del dock baja la voz en overlay, chat nativo y panel.

    Regresión: antes el overlay escalaba su copia y el chat/panel reproducían
    la suya a volumen completo. Ahora la API atenúa el único WAV que distribuye
    y el overlay lo toca sin doble atenuación.
    """
    import base64
    import io
    import sys

    import numpy as np
    import soundfile as sf

    from app.voz import overlay_local, tts_local

    assert overlay_local._factor_volumen_voz({"tts_volumen": 30}) == pytest.approx(0.3)
    assert overlay_local._factor_volumen_voz({"tts_volumen": 0}) == 0.0
    assert overlay_local._factor_volumen_voz({"tts_volumen": 150}) == 1.0
    assert overlay_local._factor_volumen_voz({"tts_volumen": "raro"}) == 1.0

    buf = io.BytesIO()
    sf.write(
        buf,
        np.array([[0.5, -0.5], [0.5, -0.5]], dtype=np.float32),
        24000,
        format="WAV",
    )
    original = base64.b64encode(buf.getvalue()).decode("ascii")
    atenuado = tts_local.aplicar_volumen_wav(original, {"tts_volumen": 30})
    muestra, sr = sf.read(io.BytesIO(base64.b64decode(atenuado)))
    assert np.max(np.abs(muestra)) == pytest.approx(0.15, abs=0.01)
    assert sr == 24000

    # Al 0 % la API entrega muestras en cero: silencio real para los tres reproductores.
    silencio = tts_local.aplicar_volumen_wav(original, {"tts_volumen": 0})
    mudo, _sr = sf.read(io.BytesIO(base64.b64decode(silencio)))
    assert float(np.max(np.abs(mudo))) == 0.0

    reproducido: list[tuple[np.ndarray, int]] = []

    class _Sd:
        @staticmethod
        def play(data, sr, device=None):
            reproducido.append((np.array(data, copy=True), sr))

    class _Sf:
        @staticmethod
        def read(_buf):
            return muestra, sr

    monkeypatch.setitem(sys.modules, "sounddevice", _Sd)
    monkeypatch.setitem(sys.modules, "soundfile", _Sf)

    ov = overlay_local.OverlayLocal({"tts_volumen": 30})
    ov.activar_voz = lambda *a, **k: None  # type: ignore[method-assign]
    dur = ov._reproducir_audio_respuesta(atenuado, "hola")

    assert dur == pytest.approx(2 / 24000)
    assert len(reproducido) == 1
    np.testing.assert_allclose(reproducido[0][0], muestra)
