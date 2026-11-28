"""Voz de Discord: Atenea entra al canal como participante real.

El dock solo muestra el estado: Atenea entra al canal **únicamente** si Israel
dice por voz «metete al voice chat» o si le escribe por DM mientras está en un
canal de voz. Aquí hay un bot de Discord que se une al canal, **envía el TTS
como audio del bot** (para que se vea como participante y lo escuchen los demás)
y **recibe la voz de los demás**, que se manda al STT local para responder.

El token nunca se guarda en el repo: vive en ``%LOCALAPPDATA%\\Atenea``.
Los modelos (STT/TTS/LLM) siguen siendo 100 % locales; Discord solo es el
transporte de voz.
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import queue
import struct
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable

RUTA_DATOS = Path(
    os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))
) / "Atenea"
RUTA_TOKEN = RUTA_DATOS / "discord_token.txt"
RUTA_CONFIG = RUTA_DATOS / "discord.json"

FRAME_PCM = 3840  # 20 ms a 48 kHz, estéreo, s16le (lo que espera Discord)
SR_ENTRADA = 48000
SR_STT = 16000


def leer_token() -> str:
    try:
        return RUTA_TOKEN.read_text(encoding="utf-8").strip()
    except Exception:
        return ""


def guardar_token(token: str) -> None:
    RUTA_DATOS.mkdir(parents=True, exist_ok=True)
    RUTA_TOKEN.write_text(str(token or "").strip() + "\n", encoding="utf-8")


def leer_config() -> dict[str, Any]:
    try:
        dato = json.loads(RUTA_CONFIG.read_text(encoding="utf-8"))
        return dict(dato) if isinstance(dato, dict) else {}
    except Exception:
        return {}


def guardar_config(cambios: dict[str, Any]) -> dict[str, Any]:
    actual = leer_config()
    actual.update({k: v for k, v in cambios.items() if v is not None})
    RUTA_DATOS.mkdir(parents=True, exist_ok=True)
    RUTA_CONFIG.write_text(
        json.dumps(actual, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return actual


def wav_a_pcm48(wav_bytes: bytes) -> bytes:
    """WAV (lo que entrega el TTS) -> PCM s16le 48 kHz estéreo para Discord."""
    import numpy as np
    import soundfile as sf

    datos, sr = sf.read(io.BytesIO(wav_bytes), dtype="float32", always_2d=True)
    if datos.size == 0:
        return b""
    if sr != SR_ENTRADA:
        objetivo = int(len(datos) * SR_ENTRADA / sr)
        x_orig = np.linspace(0.0, 1.0, len(datos), endpoint=False)
        x_nuevo = np.linspace(0.0, 1.0, objetivo, endpoint=False)
        datos = np.stack(
            [np.interp(x_nuevo, x_orig, datos[:, i]) for i in range(datos.shape[1])],
            axis=1,
        )
    if datos.shape[1] == 1:
        datos = np.repeat(datos, 2, axis=1)
    elif datos.shape[1] > 2:
        datos = datos[:, :2]
    pcm = np.clip(datos, -1.0, 1.0)
    crudos = (pcm * 32767.0).astype("<i2").tobytes()
    sobrante = len(crudos) % FRAME_PCM
    if sobrante:
        crudos += b"\x00" * (FRAME_PCM - sobrante)
    return crudos


def pcm48_a_wav16k(pcm: bytes) -> bytes:
    """PCM 48 kHz estéreo recibido -> WAV mono 16 kHz para faster-whisper."""
    import numpy as np
    import soundfile as sf

    muestras = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
    if muestras.size < 2:
        return b""
    muestras = muestras.reshape(-1, 2)[::3].mean(axis=1)
    buf = io.BytesIO()
    sf.write(buf, muestras, SR_STT, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def descifrar_paquete(
    packet: bytes, modo: str, clave: bytes
) -> tuple[int, bytes] | None:
    """Quita RTP y descifra el transporte. Devuelve ``(ssrc, carga DAVE/Opus)``."""
    if len(packet) < 12:
        return None
    cabecera = packet[:12]
    ssrc = struct.unpack_from(">I", cabecera, 8)[0]
    carga = packet[12:]
    try:
        from nacl.secret import Aead, SecretBox

        if modo == "aead_xchacha20_poly1305_rtpsize":
            if len(carga) < 5:
                return None
            nonce = bytearray(24)
            nonce[:4] = carga[-4:]
            carga = Aead(clave).decrypt(carga[:-4], cabecera, bytes(nonce))
        elif modo == "xsalsa20_poly1305":
            nonce = bytearray(24)
            nonce[:12] = cabecera
            carga = SecretBox(clave).decrypt(carga, bytes(nonce))
        elif modo == "xsalsa20_poly1305_suffix":
            carga = SecretBox(clave).decrypt(carga[:-24], carga[-24:])
        elif modo == "xsalsa20_poly1305_lite":
            nonce = bytearray(24)
            nonce[:4] = carga[-4:]
            carga = SecretBox(clave).decrypt(carga[:-4], bytes(nonce))
        else:
            return None
    except Exception:
        return None
    return ssrc, bytes(carga)


def descifrar_dave(carga: bytes, sesion: Any) -> bytes | None:
    """Quita la capa E2EE de Discord (DAVE) y devuelve el Opus dentro."""
    if sesion is None:
        return carga
    try:
        import davey

        media = davey.MediaType.audio
        usuarios = [int(u) for u in (sesion.get_user_ids() or [])]
        if not usuarios:
            return carga if not getattr(sesion, "ready", False) else None
        for uid in usuarios:
            if uid == int(getattr(sesion, "user_id", -1)):
                continue
            try:
                return sesion.decrypt(uid, media, bytes(carga))
            except Exception:
                continue
        # Sesión en modo passthrough: la carga ya venía en claro.
        for uid in usuarios:
            try:
                if sesion.can_passthrough(uid):
                    return carga
            except Exception:
                pass
    except Exception:
        return carga
    return None


_FUENTE_CLASE: Any = None


def crear_fuente_cola(cola: "queue.Queue[bytes]") -> Any:
    """Crea un ``AudioSource`` real de discord.py que lee PCM de la cola."""
    global _FUENTE_CLASE
    if _FUENTE_CLASE is None:
        import discord

        class _FuenteCola(discord.AudioSource):
            def __init__(self, cola: "queue.Queue[bytes]") -> None:
                super().__init__()
                self._cola = cola
                self._pendiente = b""

            def read(self) -> bytes:
                while len(self._pendiente) < FRAME_PCM:
                    try:
                        self._pendiente += self._cola.get_nowait()
                    except queue.Empty:
                        break
                if not self._pendiente:
                    return b""
                bloque = self._pendiente[:FRAME_PCM]
                self._pendiente = self._pendiente[FRAME_PCM:]
                if len(bloque) < FRAME_PCM:
                    bloque += b"\x00" * (FRAME_PCM - len(bloque))
                return bloque

            def is_opus(self) -> bool:
                return False

        _FUENTE_CLASE = _FuenteCola
    return _FUENTE_CLASE(cola)


class _CapturadorErrorVoz(logging.Handler):
    """ Traduce el 4006 de Discord a una pista accionable para el usuario. """

    def __init__(self, gestor: "GestorVozDiscord") -> None:
        super().__init__()
        self._gestor = gestor

    def emit(self, record: logging.LogRecord) -> None:
        # discord.py deja el 4006 en el traceback; `getMessage()` no lo ve.
        # Al sumar exc_info el error «región rechazada» llega a /discord/estado.
        mensaje = record.getMessage()
        if record.exc_info:
            mensaje += " " + "".join(traceback.format_exception(*record.exc_info))
        if "4006" in mensaje:
            self._gestor._ultimo_error = (
                "Discord rechazó la voz (4006) en este servidor de voz. "
                "Cambia la región del canal (Rotterdam o Japón) y espera un momento "
                "antes de volver a intentarlo."
            )
        elif "4021" in mensaje or "ratelimited" in mensaje.lower():
            # La doc oficial de Discord dice expresamente: "Should not reconnect".
            # Cada reintento extendía el castigo, así que la espera crece:
            # 5 -> 10 -> 20 -> 40 -> 60 min (tope).
            gestor = self._gestor
            gestor._reintentos_4021 += 1
            espera = min(300 * (2 ** (gestor._reintentos_4021 - 1)), 3600)
            gestor._cooldown_hasta = time.time() + espera
            gestor._ultimo_error = (
                "Discord limitó las conexiones de voz (4021). "
                f"No intentes entrar de nuevo hasta que pasen {espera // 60} minutos."
            )
            gestor._al_desconectado()


class GestorVozDiscord:
    """Único bot de voz del proceso. No lanza procesos ni servidores nuevos."""

    def __init__(self, al_transcribir: Callable[[bytes], None] | None = None) -> None:
        self._al_transcribir = al_transcribir
        self._client: Any = None
        self._loop: Any = None
        self._hilo: threading.Thread | None = None
        self._vc: Any = None
        self._oyente: Any = None
        self._decoder: Any = None
        self._cola: "queue.Queue[bytes]" = queue.Queue()
        self._cola_stt: "queue.Queue[bytes]" = queue.Queue()
        self._buffers: dict[int, list[bytes]] = {}
        self._silencio: dict[int, int] = {}
        self._lock = threading.RLock()
        self._activo = False
        self._ultimo_error = ""
        self._canal_actual = ""
        self._cooldown_hasta = 0.0
        self._reintentos_4021 = 0
        self._ultimo_fin_habla: float = 0.0
        self._capturador: _CapturadorErrorVoz | None = None
        self._hilo_stt = threading.Thread(
            target=self._bucle_stt, daemon=True, name="atenea-discord-stt"
        )
        self._hilo_stt.start()

    # ---------- configuración ----------

    def token_configurado(self) -> bool:
        return bool(leer_token())

    def estado(self) -> dict[str, Any]:
        vc = self._vc
        conectado = bool(vc is not None and vc.is_connected())
        if conectado:
            try:
                self._canal_actual = str(vc.channel.name)
            except Exception:
                pass
        cfg = leer_config()
        return {
            "token_configurado": self.token_configurado(),
            "bot_activo": self._activo,
            "conectado": conectado,
            "hablando": bool(conectado and vc.is_playing()),
            "canal": self._canal_actual if conectado else "",
            "canal_guardado": str(cfg.get("canal_id") or ""),
            "error": self._ultimo_error,
            "reconectar_en": max(0, int(self._cooldown_hasta - time.time())),
        }

    def _al_desconectado(self) -> None:
        """Descarta el VoiceClient muerto cuando Discord cierra la sesión."""
        with self._lock:
            self._vc = None
            self._oyente = None
            self._buffers.clear()
            self._silencio.clear()

    # ---------- ciclo de vida ----------

    def iniciar(self) -> bool:
        token = leer_token()
        if not token:
            self._ultimo_error = "Falta el token del bot en %LOCALAPPDATA%\\Atenea\\discord_token.txt"
            return False
        with self._lock:
            if self._activo and self._client is not None:
                return True
            try:
                import discord

                if not discord.opus.is_loaded():
                    dll = Path(discord.__file__).parent / "bin" / "libopus-0.x64.dll"
                    if dll.exists():
                        discord.opus.load_opus(str(dll))

                gestor = self

                class _Bot(discord.Client):
                    async def on_ready(self) -> None:
                        gestor._al_listo()

                    async def on_message(self, message: Any) -> None:
                        """Un DM mientras el usuario está en voz es una invitación.

                        No leemos `message.content`: así no hace falta el intent
                        privilegiado MESSAGE_CONTENT. Tampoco llamamos a
                        `conectar()` (sincrónico): eso bloquearía el loop del
                        gateway. Usamos `_unir()` directamente dentro del loop.
                        """
                        autor = getattr(message, "author", None)
                        if autor is None or bool(getattr(autor, "bot", False)):
                            return
                        if getattr(message, "guild", None) is not None:
                            return
                        yo = getattr(self.user, "id", None)
                        if yo is not None and int(getattr(autor, "id", -1)) == int(yo):
                            return
                        if time.time() < gestor._cooldown_hasta:
                            await gestor._responder_dm(
                                message,
                                "Ahora no puedo entrar: " + (gestor._ultimo_error or "Discord me limitó."),
                            )
                            return
                        canal = gestor._canal_voz_de_usuario(getattr(autor, "id", 0))
                        if canal is None:
                            await gestor._responder_dm(
                                message,
                                "Métete primero a un canal de voz y mándame otro mensaje privado; ahí me uno.",
                            )
                            return
                        canal_id = str(getattr(canal, "id", "") or "")
                        if gestor._ya_en_canal(canal_id):
                            await gestor._responder_dm(message, "Ya estoy en tu canal de voz.")
                            return
                        try:
                            res = await gestor._unir(canal_id)
                        except Exception as exc:
                            gestor._ultimo_error = str(exc)[:300]
                            await gestor._responder_dm(
                                message, "No pude entrar: " + gestor._ultimo_error
                            )
                            return
                        nombre = str(
                            res.get("canal") if isinstance(res, dict) else ""
                        ) or str(getattr(canal, "name", "el canal"))
                        await gestor._responder_dm(message, f"Listo, ya estoy en {nombre}.")

                    async def on_voice_state_update(
                        self, member: Any, before: Any, after: Any
                    ) -> None:
                        yo = getattr(self.user, "id", None)
                        if yo is None or int(getattr(member, "id", -1)) != int(yo):
                            return
                        if (
                            getattr(before, "channel", None) is not None
                            and getattr(after, "channel", None) is None
                        ):
                            gestor._al_desconectado()

                # Sin `guilds`, discord.py no cachea los servidores y `on_ready`
                # ve `client.guilds == []` aunque el bot ya esté invitado.
                # `voice_states` además permite contar quién hay en cada canal.
                # `dm_messages` basta para leer quién escribió; NO activamos
                # `message_content` porque la invitación se deduce del canal de
                # voz del autor, no del texto (evita un intent privilegiado).
                intents = discord.Intents(
                    guilds=True, voice_states=True, dm_messages=True
                )
                self._client = _Bot(intents=intents)
                self._activo = True
                self._ultimo_error = ""
                if self._capturador is None:
                    self._capturador = _CapturadorErrorVoz(self)
                    for nombre in ("discord.voice_state", "discord.voice_client"):
                        logging.getLogger(nombre).addHandler(self._capturador)

                def _correr() -> None:
                    try:
                        self._client.run(token, reconnect=True)
                    except Exception as exc:
                        self._ultimo_error = str(exc)[:300]
                    finally:
                        self._activo = False
                        self._vc = None
                        self._loop = None

                self._hilo = threading.Thread(
                    target=_correr, daemon=True, name="atenea-discord-bot"
                )
                self._hilo.start()
                return True
            except Exception as exc:
                self._activo = False
                self._ultimo_error = str(exc)[:300]
                return False

    def _al_listo(self) -> None:
        # Solo guardamos el loop. La conexión la pide explícitamente el dock o
        # un endpoint: auto-conectar aquí duplicaba handshakes y disparaba el
        # rate limit 4021 de Discord al arrancar.
        self._loop = asyncio.get_running_loop()

    def detener(self) -> None:
        cliente, loop = self._client, self._loop
        if cliente is None:
            return
        try:
            self._desregistrar_oyente()
            if loop is not None and loop.is_running():
                asyncio.run_coroutine_threadsafe(cliente.close(), loop).result(timeout=5)
        except Exception:
            pass
        if self._capturador is not None:
            for nombre in ("discord.voice_state", "discord.voice_client"):
                logging.getLogger(nombre).removeHandler(self._capturador)
            self._capturador = None
        self._activo = False
        self._vc = None
        self._client = None
        self._loop = None

    def _ejecutar(self, coro: Any, timeout: float = 30.0) -> Any:
        if self._loop is None or not self._loop.is_running():
            raise RuntimeError("El bot de Discord todavía no está listo")
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout=timeout)

    async def _esperar_vc(self, vc: Any, segundos: float = 12.0) -> bool:
        """`connect()` puede 'terminar' aunque Discord cerrara el handshake."""
        inicio = time.monotonic()
        while time.monotonic() - inicio < segundos:
            try:
                if vc.is_connected():
                    return True
            except Exception:
                return False
            await asyncio.sleep(0.25)
        return False

    # ---------- canal ----------

    def _ya_en_canal(self, canal_id: str = "") -> bool:
        """Evita repetir handshake: cada `change_voice_state` cuenta para el 4021."""
        if not self.estado().get("conectado"):
            return False
        actual = str(getattr(getattr(self._vc, "channel", None), "id", "") or "")
        return not str(canal_id or "").strip() or actual == str(canal_id).strip()

    def _canal_voz_de_usuario(self, usuario_id: Any) -> Any | None:
        """Canal de voz del autor de un DM, sin intents de miembros privilegiados."""
        cliente = self._client
        if cliente is None:
            return None
        try:
            uid = int(usuario_id)
        except (TypeError, ValueError):
            return None
        for g in getattr(cliente, "guilds", []):
            estados = getattr(g, "_voice_states", {}) or {}
            estado = estados.get(uid) or estados.get(str(uid))
            canal = getattr(estado, "channel", None)
            if canal is not None:
                return canal
            miembro = None
            try:
                miembro = g.get_member(uid)
            except Exception:
                pass
            canal = getattr(getattr(miembro, "voice", None), "channel", None)
            if canal is not None:
                return canal
        return None

    async def _responder_dm(self, mensaje: Any, texto: str) -> None:
        try:
            await mensaje.channel.send(texto)
        except Exception:
            pass

    def canales(self) -> list[dict[str, Any]]:
        """Canales de voz visibles, con cuántos humanos hay en cada uno."""
        if self._client is None:
            return []
        resultado = []
        yo = getattr(getattr(self._client, "user", None), "id", -1)
        for g in getattr(self._client, "guilds", []):
            estados = getattr(g, "_voice_states", {}) or {}
            for c in getattr(g, "voice_channels", []):
                if estados:
                    humanos = sum(
                        1
                        for uid, st in estados.items()
                        if int(uid) != int(yo) and getattr(st, "channel", None) == c
                    )
                else:
                    humanos = sum(
                        1 for m in getattr(c, "members", []) if not getattr(m, "bot", False)
                    )
                resultado.append(
                    {
                        "id": str(c.id),
                        "nombre": str(c.name),
                        "servidor": str(g.name),
                        "humanos": humanos,
                    }
                )
        return resultado

    def conectar(self, canal_id: str = "") -> dict[str, Any]:
        if not self._activo and not self.iniciar():
            return {"ok": False, "error": self._ultimo_error}
        # Si ya estamos en el canal pedido, no repetir el handshake: cada
        # `change_voice_state` cuenta para el límite de voz de Discord.
        if self._ya_en_canal(str(canal_id or "").strip()):
            actual = str(getattr(getattr(self._vc, "channel", None), "id", "") or "")
            servidor = str(
                getattr(getattr(getattr(self._vc, "channel", None), "guild", None), "name", "")
                or ""
            )
            return {
                "ok": True,
                "canal": self._canal_actual,
                "id": actual,
                "servidor": servidor,
            }
        if time.time() < self._cooldown_hasta:
            return {"ok": False, "error": self._ultimo_error}
        # Espera corta a que el gateway entregue los GUILD_CREATE; sin esto,
        # `on_ready` puede dispararse antes de que `client.guilds` esté lleno.
        for _ in range(40):
            if (
                self._loop is not None
                and self._loop.is_running()
                and getattr(self._client, "guilds", None)
            ):
                break
            time.sleep(0.25)
        try:
            # discord.py reintenta el handshake hasta 5 veces antes de rendirse.
            return self._ejecutar(self._unir(str(canal_id or "")), timeout=60.0)
        except Exception as exc:
            self._ultimo_error = str(exc)[:300]
            return {"ok": False, "error": self._ultimo_error}

    async def _unir(self, canal_id: str) -> dict[str, Any]:
        import discord

        cliente = self._client
        canal = None
        objetivo = canal_id.strip() or str(leer_config().get("canal_id") or "").strip()
        if objetivo.isdigit():
            canal = cliente.get_channel(int(objetivo))
        if canal is None:
            candidatos = [
                c
                for g in cliente.guilds
                for c in g.voice_channels
            ]
            if candidatos:
                canal = max(
                    candidatos,
                    key=lambda c: sum(
                        1 for m in getattr(c, "members", []) if not getattr(m, "bot", False)
                    ),
                )
        if canal is None:
            raise RuntimeError("El bot no ve ningún canal de voz. Invítalo al servidor.")

        vc = None
        for actual in cliente.voice_clients:
            if getattr(actual, "guild", None) is getattr(canal, "guild", None):
                vc = actual
                break
        if vc is not None and getattr(vc, "channel", None) is canal:
            pass
        elif vc is not None:
            await vc.move_to(canal)
        else:
            vc = await canal.connect(reconnect=True, self_deaf=False, self_mute=False)

        self._vc = vc
        if not await self._esperar_vc(vc):
            self._vc = None
            try:
                await vc.disconnect(force=True)
            except Exception:
                pass
            raise RuntimeError(
                self._ultimo_error
                or "Discord no completó el handshake de voz. Cambia la región del canal e inténtalo de nuevo."
            )
        self._registrar_oyente()
        if not discord.opus.is_loaded():
            dll = Path(discord.__file__).parent / "bin" / "libopus-0.x64.dll"
            if dll.exists():
                discord.opus.load_opus(str(dll))
        if discord.opus.is_loaded() and self._decoder is None:
            try:
                self._decoder = discord.opus.Decoder()
            except Exception:
                pass
        guardar_config({"canal_id": str(canal.id)})
        self._canal_actual = str(canal.name)
        self._cooldown_hasta = 0.0
        self._reintentos_4021 = 0
        self._ultimo_error = ""
        return {
            "ok": True,
            "canal": str(canal.name),
            "id": str(canal.id),
            "servidor": str(canal.guild.name),
        }

    def desconectar(self) -> dict[str, Any]:
        self._desregistrar_oyente()
        vc = self._vc
        self._vc = None
        self._buffers.clear()
        self._silencio.clear()
        while True:
            try:
                self._cola.get_nowait()
            except queue.Empty:
                break
        if vc is None:
            return {"ok": True, "mensaje": "Atenea no estaba en un canal de voz."}
        try:
            self._ejecutar(vc.disconnect(force=False), timeout=10)
        except Exception as exc:
            self._ultimo_error = str(exc)[:300]
            return {"ok": False, "error": self._ultimo_error}
        return {"ok": True, "mensaje": "Atenea salió del canal de voz."}

    def _registrar_oyente(self) -> None:
        vc = self._vc
        if vc is None or self._oyente is not None:
            return
        try:
            vc._connection.add_socket_listener(self._on_paquete)
            self._oyente = self._on_paquete
        except Exception:
            pass

    def _desregistrar_oyente(self) -> None:
        vc, cb = self._vc, self._oyente
        if vc is not None and cb is not None:
            try:
                vc._connection.remove_socket_listener(cb)
            except Exception:
                pass
        self._oyente = None

    # ---------- hablar ----------

    def hablar(self, wav_bytes: bytes) -> bool:
        """Envía el WAV del TTS al canal; devuelve False si no hay canal."""
        vc = self._vc
        if vc is None or not vc.is_connected():
            return False
        try:
            pcm = wav_a_pcm48(wav_bytes)
            if pcm:
                self._cola.put(pcm)
            if self._loop is not None:
                self._loop.call_soon_threadsafe(self._reproducir_siguiente)
            return bool(pcm)
        except Exception:
            return False

    def _reproducir_siguiente(self) -> None:
        vc = self._vc
        if vc is None or not vc.is_connected() or vc.is_playing():
            return
        if self._cola.empty():
            return
        try:
            fuente = crear_fuente_cola(self._cola)

            def _despues(error: Any) -> None:
                self._ultimo_fin_habla = time.time()
                if error:
                    _log.warning("Error reproduciendo audio en Discord: %s", error)
                if self._loop is not None and self._loop.is_running() and not self._cola.empty():
                    self._loop.call_soon_threadsafe(self._reproducir_siguiente)

            vc.play(fuente, after=_despues)
        except Exception as exc:
            self._ultimo_error = str(exc)[:300]

    # ---------- escuchar ----------

    def _on_paquete(self, packet: bytes) -> None:
        vc = self._vc
        if vc is None or self._decoder is None or not packet:
            return
        try:
            desencriptado = descifrar_paquete(
                bytes(packet), str(getattr(vc, "mode", "")), bytes(vc.secret_key)
            )
            if not desencriptado:
                return
            ssrc, carga = desencriptado
            if ssrc == getattr(vc, "ssrc", -1) or not carga:
                return
            opus = descifrar_dave(carga, getattr(vc._connection, "dave_session", None))
            if not opus:
                return
            pcm = self._decoder.decode(opus)
            if not pcm:
                return
            import numpy as np

            muestras = np.frombuffer(pcm, dtype="<i2")
            rms = float(np.sqrt(np.mean(muestras.astype(np.float32) ** 2))) / 32768.0
            with self._lock:
                if rms > 0.008:
                    self._buffers.setdefault(ssrc, []).append(bytes(pcm))
                    self._silencio[ssrc] = 0
                else:
                    self._silencio[ssrc] = self._silencio.get(ssrc, 0) + 1
                    if self._silencio[ssrc] >= 12:
                        bufs = self._buffers.pop(ssrc, [])
                        self._silencio[ssrc] = 0
                        if len(bufs) >= 15:
                            wav = pcm48_a_wav16k(b"".join(bufs))
                            if wav:
                                self._cola_stt.put(wav)
        except Exception:
            pass

    def _bucle_stt(self) -> None:
        while True:
            wav = self._cola_stt.get()
            if self._al_transcribir is not None:
                try:
                    self._al_transcribir(wav)
                except Exception:
                    pass


_GESTOR: GestorVozDiscord | None = None
_GESTOR_LOCK = threading.Lock()


def obtener_gestor(al_transcribir: Callable[[bytes], None] | None = None) -> GestorVozDiscord:
    global _GESTOR
    with _GESTOR_LOCK:
        if _GESTOR is None:
            _GESTOR = GestorVozDiscord(al_transcribir=al_transcribir)
        elif al_transcribir is not None:
            _GESTOR._al_transcribir = al_transcribir
        return _GESTOR
