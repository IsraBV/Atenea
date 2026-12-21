"""Regresiones de la voz real de Discord: bot en el canal, TTS y escucha local."""
from __future__ import annotations

import asyncio
import base64
import io
import logging
import struct
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from starlette.testclient import TestClient

from api.local_server import crear_app
from app.voz import discord_voz


def test_requirements_fija_davey_compatible_con_discord_py():
    """discord.py 2.7.1 rompe con davey 0.2.x en transiciones E2EE."""
    req = (Path(__file__).resolve().parents[1] / "requirements.txt").read_text(
        encoding="utf-8"
    )
    assert "davey>=0.1.0,<0.2.0" in req


class _GestorFalso:
    def __init__(self) -> None:
        self.enviados: list[bytes] = []
        self.conectado = False

    def estado(self) -> dict[str, Any]:
        return {
            "token_configurado": True,
            "bot_activo": True,
            "conectado": self.conectado,
            "hablando": False,
            "canal": "General" if self.conectado else "",
            "error": "",
        }

    def token_configurado(self) -> bool:
        return True

    def canales(self) -> list[dict[str, Any]]:
        return [{"id": "1", "nombre": "General", "servidor": "Casa", "humanos": 2}]

    def iniciar(self) -> bool:
        return True

    def conectar(self, canal_id: str = "") -> dict[str, Any]:
        self.conectado = True
        return {"ok": True, "canal": "General", "id": canal_id or "1"}

    def desconectar(self) -> dict[str, Any]:
        self.conectado = False
        return {"ok": True, "mensaje": "Atenea salió del canal de voz."}

    def hablar(self, wav: bytes) -> bool:
        self.enviados.append(wav)
        return True


@pytest.fixture
def cliente_discord(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    gestor = _GestorFalso()
    monkeypatch.setattr(discord_voz, "obtener_gestor", lambda **_: gestor)
    guardados: list[str] = []
    monkeypatch.setattr(
        discord_voz, "guardar_token", lambda token: guardados.append(token)
    )

    from app.voz import tts_local

    wav_falso = base64.b64encode(b"WAV-DE-PRUEBA").decode("ascii")
    monkeypatch.setattr(
        tts_local,
        "hablar",
        lambda texto, **_: {"audio_b64": wav_falso, "formato": "wav"},
    )
    monkeypatch.setattr(tts_local, "aplicar_volumen_wav", lambda b64, cfg: b64)

    app = crear_app(token="discord-test", dir_config=tmp_path)
    return TestClient(app), {"X-Atenea-Token": "discord-test"}, gestor, guardados


def _bot_dm_falso(monkeypatch: pytest.MonkeyPatch) -> tuple[Any, Any]:
    """Captura el `_Bot` local para probar `on_message` sin gateway real."""
    import discord

    vistos: dict[str, Any] = {}

    class ClienteFalso:
        def __init__(self, *, intents: Any) -> None:
            vistos["intents"] = intents
            vistos["cliente"] = self
            self.guilds: list[Any] = []
            self.user = SimpleNamespace(id=999)

        def run(self, *_: Any, **__: Any) -> None:
            return None

    monkeypatch.setattr(discord, "Client", ClienteFalso)
    monkeypatch.setattr(discord.opus, "is_loaded", lambda: True)
    monkeypatch.setattr(discord_voz, "leer_token", lambda: "token-falso-largo")
    gestor = discord_voz.GestorVozDiscord()
    assert gestor.iniciar() is True
    return gestor, vistos["cliente"]


def test_wav_a_pcm48_genera_bloques_estereo():
    import numpy as np
    import soundfile as sf

    sr = 8000
    muestras = np.sin(np.linspace(0, 20, sr // 10)).astype("float32")
    buf = io.BytesIO()
    sf.write(buf, muestras, sr, format="WAV", subtype="PCM_16")

    pcm = discord_voz.wav_a_pcm48(buf.getvalue())
    assert pcm
    assert len(pcm) % discord_voz.FRAME_PCM == 0
    # 0,1 s a 48 kHz, 2 canales, 16 bits.
    assert len(pcm) == 4800 * 2 * 2


def test_pcm48_a_wav16k_entrega_mono_para_stt():
    import numpy as np
    import soundfile as sf

    pcm = b"\x00\x00" * 2 * 9600  # 0,2 s, estéreo, 48 kHz
    wav = discord_voz.pcm48_a_wav16k(pcm)
    datos, sr = sf.read(io.BytesIO(wav), dtype="float32")
    assert sr == 16000
    assert datos.ndim == 1
    assert len(datos) == 3200


def test_descifrar_paquete_xsalsa20_con_suffix():
    nacl_secret = pytest.importorskip("nacl.secret")
    nacl_utils = pytest.importorskip("nacl.utils")

    clave = nacl_utils.random(32)
    nonce = nacl_utils.random(24)
    carga = b"opus-cifrado"
    cifrado = nacl_secret.SecretBox(clave).encrypt(carga, nonce).ciphertext
    cabecera = struct.pack(">BBHII", 0x80, 0x78, 7, 123, 0xCAFEBABE)

    assert discord_voz.descifrar_paquete(
        cabecera + cifrado + nonce, "xsalsa20_poly1305_suffix", clave
    ) == (0xCAFEBABE, carga)


def test_descifrar_dave_sin_grupo_devuelve_passthrough():
    class Sesion:
        ready = False
        user_id = 99

        def get_user_ids(self) -> list[int]:
            return []

        def can_passthrough(self, uid: int) -> bool:
            return False

    assert discord_voz.descifrar_dave(b"opus", Sesion()) == b"opus"


def test_api_guarda_token_y_conecta_el_bot(cliente_discord):
    client, cab, gestor, guardados = cliente_discord

    token = "MTAxMTEyMTMxNDE1MTYxNzE4"
    r = client.post("/discord/token", json={"token": token}, headers=cab)
    assert r.status_code == 200
    assert guardados == [token]
    assert "Discord: ON" not in r.json()["mensaje"]
    assert "voice chat" in r.json()["mensaje"]

    r = client.get("/discord/estado", headers=cab)
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert r.json()["canales"][0]["humanos"] == 2

    r = client.get("/discord/canales", headers=cab)
    assert r.status_code == 200
    assert r.json()["canales"][0]["nombre"] == "General"

    r = client.post("/discord/conectar", json={"canal_id": "1"}, headers=cab)
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert r.json()["canal"] == "General"
    assert gestor.estado()["conectado"] is True

    r = client.post("/discord/desconectar", headers=cab)
    assert r.status_code == 200
    assert gestor.estado()["conectado"] is False


def test_tts_se_envia_al_canal_y_no_solo_al_parlante(cliente_discord):
    client, cab, gestor, _ = cliente_discord
    gestor.conectar()

    r = client.post("/voz/hablar", json={"texto": "hola canal"}, headers=cab)
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert gestor.enviados == [b"WAV-DE-PRUEBA"]

    r = client.post("/discord/decir", json={"texto": "Atenea en el canal"}, headers=cab)
    assert r.status_code == 200
    assert r.json()["enviado"] is True
    assert gestor.enviados == [b"WAV-DE-PRUEBA", b"WAV-DE-PRUEBA"]


def test_decir_sin_canal_no_intenta_enviar(cliente_discord):
    client, cab, gestor, _ = cliente_discord
    r = client.post("/discord/decir", json={"texto": "prueba"}, headers=cab)
    assert r.status_code == 200
    assert r.json()["ok"] is False
    assert gestor.enviados == []


def test_intents_incluyen_guilds_y_voice_states(monkeypatch: pytest.MonkeyPatch):
    """Sin estos intents el bot ve 0 servidores aunque esté invitado."""
    import discord

    vistos: dict[str, Any] = {}

    class ClienteFalso:
        def __init__(self, *, intents: Any) -> None:
            vistos["intents"] = intents
            vistos["cliente"] = self
            self.guilds: list[Any] = []
            self.user = None

        def run(self, *_: Any, **__: Any) -> None:
            return None

    monkeypatch.setattr(discord, "Client", ClienteFalso)
    monkeypatch.setattr(discord.opus, "is_loaded", lambda: True)
    monkeypatch.setattr(discord_voz, "leer_token", lambda: "token-falso-largo")

    gestor = discord_voz.GestorVozDiscord()
    assert gestor.iniciar() is True
    assert vistos["intents"].guilds is True
    assert vistos["intents"].voice_states is True
    assert vistos["intents"].dm_messages is True
    # La invitación se deduce del canal de voz, no del contenido del DM.
    assert vistos["intents"].message_content is False


def test_dm_desde_canal_de_voz_invita_al_bot(monkeypatch: pytest.MonkeyPatch):
    gestor, cliente = _bot_dm_falso(monkeypatch)
    canal = SimpleNamespace(id=77, name="Juegos")
    guild = SimpleNamespace(
        _voice_states={42: SimpleNamespace(channel=canal)},
        voice_channels=[canal],
        get_member=lambda _uid: None,
    )
    cliente.guilds = [guild]

    unidos: list[str] = []

    async def unir(self: Any, canal_id: str) -> dict[str, Any]:
        unidos.append(canal_id)
        return {"ok": True, "canal": "Juegos"}

    monkeypatch.setattr(discord_voz.GestorVozDiscord, "_unir", unir)

    enviados: list[str] = []

    class CanalDM:
        async def send(self, texto: str) -> None:
            enviados.append(texto)

    mensaje = SimpleNamespace(
        author=SimpleNamespace(id=42, bot=False), guild=None, channel=CanalDM()
    )
    asyncio.run(cliente.on_message(mensaje))

    assert unidos == ["77"]
    assert enviados and "Juegos" in enviados[0]


def test_dm_sin_canal_de_voz_no_intenta_unir(monkeypatch: pytest.MonkeyPatch):
    gestor, cliente = _bot_dm_falso(monkeypatch)
    cliente.guilds = [
        SimpleNamespace(_voice_states={}, voice_channels=[], get_member=lambda _uid: None)
    ]

    async def fallo(self: Any, canal_id: str) -> dict[str, Any]:
        raise AssertionError("no debe intentar entrar sin canal de voz")

    monkeypatch.setattr(discord_voz.GestorVozDiscord, "_unir", fallo)

    enviados: list[str] = []

    class CanalDM:
        async def send(self, texto: str) -> None:
            enviados.append(texto)

    asyncio.run(
        cliente.on_message(
            SimpleNamespace(
                author=SimpleNamespace(id=42, bot=False),
                guild=None,
                channel=CanalDM(),
            )
        )
    )

    assert enviados and "canal de voz" in enviados[0]


def test_mensaje_de_servidor_no_cuenta_como_invitacion(monkeypatch: pytest.MonkeyPatch):
    _gestor, cliente = _bot_dm_falso(monkeypatch)
    canal = SimpleNamespace(id=77, name="Juegos")
    cliente.guilds = [
        SimpleNamespace(
            _voice_states={42: SimpleNamespace(channel=canal)},
            voice_channels=[canal],
            get_member=lambda _uid: None,
        )
    ]

    async def fallo(self: Any, canal_id: str) -> dict[str, Any]:
        raise AssertionError("un mensaje de servidor no es invitación")

    monkeypatch.setattr(discord_voz.GestorVozDiscord, "_unir", fallo)
    asyncio.run(
        cliente.on_message(
            SimpleNamespace(
                author=SimpleNamespace(id=42, bot=False),
                guild=SimpleNamespace(id=1),
                channel=SimpleNamespace(),
            )
        )
    )


def test_dm_durante_cooldown_4021_no_reintenta(monkeypatch: pytest.MonkeyPatch):
    gestor, cliente = _bot_dm_falso(monkeypatch)
    gestor._cooldown_hasta = time.time() + 60.0
    gestor._ultimo_error = "rate limit activo"
    canal = SimpleNamespace(id=77, name="Juegos")
    cliente.guilds = [
        SimpleNamespace(
            _voice_states={42: SimpleNamespace(channel=canal)},
            voice_channels=[canal],
            get_member=lambda _uid: None,
        )
    ]

    async def fallo(self: Any, canal_id: str) -> dict[str, Any]:
        raise AssertionError("el cooldown 4021 debe bloquear el DM")

    monkeypatch.setattr(discord_voz.GestorVozDiscord, "_unir", fallo)

    enviados: list[str] = []

    class CanalDM:
        async def send(self, texto: str) -> None:
            enviados.append(texto)

    asyncio.run(
        cliente.on_message(
            SimpleNamespace(
                author=SimpleNamespace(id=42, bot=False),
                guild=None,
                channel=CanalDM(),
            )
        )
    )

    assert enviados and "rate limit activo" in enviados[0]


def test_fuente_cola_es_audio_source_de_discord():
    import queue

    import discord

    cola: queue.Queue[bytes] = queue.Queue()
    cola.put(b"\x01" * discord_voz.FRAME_PCM)
    fuente = discord_voz.crear_fuente_cola(cola)

    assert isinstance(fuente, discord.AudioSource)
    assert fuente.is_opus() is False
    assert len(fuente.read()) == discord_voz.FRAME_PCM


def test_handshake_4006_da_pista_de_region():
    gestor = discord_voz.GestorVozDiscord()
    registro = logging.LogRecord(
        "discord.voice_state",
        logging.ERROR,
        "",
        0,
        "WebSocket closed with 4006",
        (),
        None,
    )
    discord_voz._CapturadorErrorVoz(gestor).emit(registro)
    assert "4006" in gestor._ultimo_error
    assert "Rotterdam" in gestor._ultimo_error


def test_esperar_vc_no_finge_conexion_cuando_falla_el_handshake():
    class VCFalsa:
        def is_connected(self) -> bool:
            return False

    gestor = discord_voz.GestorVozDiscord()
    assert asyncio.run(gestor._esperar_vc(VCFalsa(), segundos=0.05)) is False


def test_arranque_no_auto_conecta_al_canal_guardado(monkeypatch: pytest.MonkeyPatch):
    gestor = discord_voz.GestorVozDiscord()
    monkeypatch.setattr(discord_voz, "leer_config", lambda: {"canal_id": "123"})

    vistos: list[str] = []

    async def no_unir(self: Any, canal_id: str) -> dict[str, Any]:
        vistos.append(canal_id)
        return {"ok": True}

    monkeypatch.setattr(discord_voz.GestorVozDiscord, "_unir", no_unir)

    async def escena() -> None:
        gestor._al_listo()

    asyncio.run(escena())
    assert vistos == []


def test_4006_en_traceback_tambien_se_hace_visible():
    gestor = discord_voz.GestorVozDiscord()
    try:
        raise RuntimeError("WebSocket closed with 4006")
    except RuntimeError:
        exc_info = sys.exc_info()
    registro = logging.LogRecord(
        "discord.voice_state",
        logging.ERROR,
        "",
        0,
        "Failed to connect to voice... Retrying...",
        (),
        exc_info,
    )
    discord_voz._CapturadorErrorVoz(gestor).emit(registro)
    assert "4006" in gestor._ultimo_error
    assert "región" in gestor._ultimo_error


def test_rate_limit_4021_se_hace_visible_y_limpia_el_voice_client():
    gestor = discord_voz.GestorVozDiscord()
    gestor._vc = object()
    registro = logging.LogRecord(
        "discord.voice_state",
        logging.WARNING,
        "",
        0,
        "We are being ratelimited while trying to connect to voice. Disconnecting...",
        (),
        None,
    )
    discord_voz._CapturadorErrorVoz(gestor).emit(registro)
    assert "4021" in gestor._ultimo_error
    assert "5 minutos" in gestor._ultimo_error
    assert "Discord: ON" not in gestor._ultimo_error
    assert gestor._vc is None
    assert gestor.estado()["reconectar_en"] > 0


def test_cooldown_4021_crece_con_cada_reintento_y_tiene_tope():
    gestor = discord_voz.GestorVozDiscord()
    registro = logging.LogRecord(
        "discord.voice_state",
        logging.WARNING,
        "",
        0,
        "We are being ratelimited while trying to connect to voice. Disconnecting...",
        (),
        None,
    )
    capturador = discord_voz._CapturadorErrorVoz(gestor)
    esperas = []
    for _ in range(6):
        capturador.emit(registro)
        esperas.append(gestor.estado()["reconectar_en"])
    assert 295 <= esperas[0] <= 300
    assert 595 <= esperas[1] <= 600
    assert 1195 <= esperas[2] <= 1200
    assert esperas[-1] <= 3600


def test_cooldown_4021_bloquea_nuevos_intentos():
    gestor = discord_voz.GestorVozDiscord()
    gestor._activo = True
    gestor._cooldown_hasta = time.time() + 60.0
    gestor._ultimo_error = "rate limit activo"

    assert gestor.conectar("1") == {"ok": False, "error": "rate limit activo"}


def test_chat_conversacion_envia_el_tts_al_canal(cliente_discord, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """La rama de charla de /chat también debe hablar por Discord, no solo /voz/hablar."""
    from core.audit_log import RegistroAuditoria
    from core.orchestrator import Orquestador
    from core.permissions import Config, Permisos
    from core.schemas import Propuesta
    from app.voz import tts_local

    _, _, gestor, _ = cliente_discord
    gestor.conectar()

    class Cerebro:
        def interpretar(self, texto: str) -> Propuesta:
            return Propuesta(accion="conversacion", parametros={"texto": texto})

        def conversar_detalle(self, texto: str, **_kwargs: Any):
            return {"texto": "hola", "pensamiento": "", "metricas": {}}

    orq = Orquestador(
        permisos=Permisos(Config(modo_estricto=False, internet_habilitado=False)),
        auditoria=RegistroAuditoria(tmp_path / "auditoria.jsonl"),
        cerebro=Cerebro(),
        ejecutor=lambda *_args, **_kwargs: "",
        origen="api",
    )
    wav = base64.b64encode(b"WAV-DE-PRUEBA").decode("ascii")
    monkeypatch.setattr(
        tts_local,
        "hablar",
        lambda *_args, **_kwargs: {"audio_b64": wav, "formato": "wav"},
    )
    (tmp_path / "settings.toml").write_text(
        "[voz]\ntts_habilitado = true\ntts_voz = 'VoiceLab-atenea_natural'\n",
        encoding="utf-8",
    )

    client = TestClient(crear_app(orquestador=orq, token="discord-test", dir_config=tmp_path))
    cab = {"X-Atenea-Token": "discord-test"}
    pid = "p-discord-chat"
    r = client.post(
        "/chat",
        json={"texto": "hola", "progreso_id": pid, "origen_voz": True},
        headers=cab,
    )
    assert r.status_code == 200
    assert r.json()["mensaje"] == "hola"
    assert gestor.enviados == [b"WAV-DE-PRUEBA"]
    eventos = client.get(f"/chat/progreso/{pid}?desde=0", headers=cab).json()["eventos"]
    assert any(e.get("tipo") == "audio" for e in eventos)


def _orquestador_sin_llm(tmp_path: Path, *, falla_clasificacion: bool = False) -> Any:
    from core.audit_log import RegistroAuditoria
    from core.orchestrator import Orquestador
    from core.permissions import Config, Permisos
    from core.schemas import Propuesta

    class Cerebro:
        def interpretar(self, texto: str) -> Propuesta:
            if falla_clasificacion:
                raise AssertionError("el comando de voz no debe clasificarse con el LLM")
            return Propuesta(accion="conversacion", parametros={"texto": texto})

        def conversar_detalle(self, texto: str, **_kwargs: Any):
            return {"texto": "hola", "pensamiento": "", "metricas": {}}

    return Orquestador(
        permisos=Permisos(Config(modo_estricto=False, internet_habilitado=False)),
        auditoria=RegistroAuditoria(tmp_path / "auditoria-dc.jsonl"),
        cerebro=Cerebro(),
        ejecutor=lambda *_args, **_kwargs: "",
        origen="api",
    )


def test_chat_con_comando_de_voz_entra_al_voice_sin_clasificar(
    cliente_discord, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """«metete al voice chat» por voz entra al VC sin pasar por el LLM."""
    _cliente, _cab, gestor, _ = cliente_discord
    conexiones: list[str] = []
    original = gestor.conectar

    def contar(*args: Any, **kwargs: Any) -> dict[str, Any]:
        conexiones.append("llamada")
        return original(*args, **kwargs)

    gestor.conectar = contar

    (tmp_path / "settings.toml").write_text(
        "[voz]\ntts_habilitado = true\ntts_voz = 'VoiceLab-atenea_natural'\n",
        encoding="utf-8",
    )
    client = TestClient(
        crear_app(orquestador=_orquestador_sin_llm(tmp_path, falla_clasificacion=True),
                  token="discord-test", dir_config=tmp_path)
    )
    cab = {"X-Atenea-Token": "discord-test"}
    pid = "p-voice-join"
    r = client.post(
        "/chat",
        json={"texto": "metete a el voice chat", "origen_voz": True, "progreso_id": pid},
        headers=cab,
    )

    assert r.status_code == 200
    datos = r.json()
    assert datos["accion"] == "discord_conectar"
    assert datos["decision"] == "aceptada"
    assert datos["datos"]["canal"] == "General"
    assert conexiones == ["llamada"]
    eventos = client.get(f"/chat/progreso/{pid}?desde=0", headers=cab).json()["eventos"]
    assert any(e.get("tipo") == "audio" for e in eventos)


def test_chat_escrito_no_entra_al_voice(cliente_discord, tmp_path: Path):
    """La misma frase escrita en el chat no cuenta como comando de voz."""
    _cliente, _cab, gestor, _ = cliente_discord
    conexiones: list[str] = []

    def prohibido(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        conexiones.append("llamada")
        return {"ok": False, "error": "no debió llamarse"}

    gestor.conectar = prohibido
    client = TestClient(
        crear_app(orquestador=_orquestador_sin_llm(tmp_path),
                  token="discord-test", dir_config=tmp_path)
    )
    r = client.post(
        "/chat",
        json={"texto": "metete al voice chat", "origen_voz": False},
        headers={"X-Atenea-Token": "discord-test"},
    )

    assert r.status_code == 200
    assert conexiones == []


@pytest.mark.parametrize(
    "frase",
    [
        "salte del voice chat",
        "salte del chat",
        "sal del voice chat",
        "salte de la llamada",
        "desconectate de discord",
    ],
)
def test_chat_con_comando_de_voz_sale_del_voice_sin_clasificar(
    cliente_discord, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, frase: str
):
    """«salte del voice chat» o «salte del chat» por voz desconecta el bot sin pasar por el LLM."""
    _cliente, _cab, gestor, _ = cliente_discord
    desconexiones: list[str] = []
    original_desc = gestor.desconectar

    def contar_desc(*args: Any, **kwargs: Any) -> dict[str, Any]:
        desconexiones.append("desconectado")
        return original_desc(*args, **kwargs)

    gestor.desconectar = contar_desc

    (tmp_path / "settings.toml").write_text(
        "[voz]\ntts_habilitado = true\ntts_voz = 'VoiceLab-atenea_natural'\n",
        encoding="utf-8",
    )
    client = TestClient(
        crear_app(
            orquestador=_orquestador_sin_llm(tmp_path, falla_clasificacion=True),
            token="discord-test",
            dir_config=tmp_path,
        )
    )
    cab = {"X-Atenea-Token": "discord-test"}
    pid = "p-voice-leave"
    # Simular que estaba conectado
    gestor.conectar()
    r = client.post(
        "/chat",
        json={"texto": frase, "origen_voz": True, "progreso_id": pid},
        headers=cab,
    )

    assert r.status_code == 200
    datos = r.json()
    assert datos["accion"] == "discord_desconectar"
    assert datos["decision"] == "aceptada"
    assert "salgo" in datos["mensaje"]
    assert desconexiones == ["desconectado"]
    eventos = client.get(f"/chat/progreso/{pid}?desde=0", headers=cab).json()["eventos"]
    assert any(e.get("tipo") == "audio" for e in eventos)


def test_chat_con_comando_salir_cuando_no_estaba_conectado(
    cliente_discord, tmp_path: Path
):
    """Si no está en voz, el comando avisa amablemente sin fallar."""
    _cliente, _cab, gestor, _ = cliente_discord
    client = TestClient(
        crear_app(
            orquestador=_orquestador_sin_llm(tmp_path),
            token="discord-test",
            dir_config=tmp_path,
        )
    )
    cab = {"X-Atenea-Token": "discord-test"}
    r = client.post(
        "/chat",
        json={"texto": "salte del voice chat", "origen_voz": True},
        headers=cab,
    )
    assert r.status_code == 200
    datos = r.json()
    assert datos["accion"] == "discord_desconectar"
    assert "no está" in datos["mensaje"] or "no estaba" in datos["mensaje"]
