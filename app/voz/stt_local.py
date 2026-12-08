"""STT local (D27). Reconocimiento de voz sin nube cuando hay backend local.

Opt-in y silenciable. La transcripción es DATO de entrada: se envía como texto
al flujo normal (H4 + orquestador) y nunca ejecuta acciones por sí sola (R4).
"""
from __future__ import annotations

import gc
import importlib.util
import io
import os
import re
import sys
import threading
from pathlib import Path
from typing import Any

# En Windows, registrar las DLLs de CUDA de PyTorch (cublas64_12.dll, cudnn, etc.)
# para que ctranslate2 / faster-whisper las encuentre inmediatamente sin fallos.
if sys.platform == "win32":
    try:
        _torch_lib = Path(sys.prefix) / "Lib" / "site-packages" / "torch" / "lib"
        if _torch_lib.exists():
            os.add_dll_directory(str(_torch_lib))
            if str(_torch_lib) not in os.environ.get("PATH", ""):
                os.environ["PATH"] = str(_torch_lib) + os.pathsep + os.environ.get("PATH", "")
    except Exception:
        pass


class ErrorSTT(RuntimeError):
    """Fallo o indisponibilidad del reconocimiento local."""


_MODELO_WHISPER: Any = None
_NOMBRE_MODELO_WHISPER: str | None = None
_DISPOSITIVO_WHISPER: str | None = None
_LOCK_WHISPER = threading.Lock()


def _tiene(modulo: str) -> bool:
    try:
        return importlib.util.find_spec(modulo) is not None
    except Exception:
        return False


def disponible() -> bool:
    # Backends locales conocidos (opcionales). Sin ninguno, STT no disponible.
    if _tiene("faster_whisper") or _tiene("whisper"):
        return True
    if _tiene("vosk") and _tiene("sounddevice"):
        return True
    if _tiene("speech_recognition"):
        return _tiene("pocketsphinx")
    return False


def backend_nombre() -> str | None:
    if _tiene("faster_whisper"):
        return "faster_whisper"
    if _tiene("whisper"):
        return "whisper"
    if _tiene("vosk") and _tiene("sounddevice"):
        return "vosk"
    if _tiene("speech_recognition") and _tiene("pocketsphinx"):
        return "pocketsphinx"
    return None


def _normalizar_nombre_modelo(modelo: str | None = None) -> str:
    m = (modelo or os.environ.get("ATENEA_WHISPER_MODEL", "")).strip()
    if not m:
        try:
            from core.config_panel import leer_voz

            v = leer_voz()
            m = str(v.get("stt_modelo", "")).strip()
        except Exception:
            pass
    if not m:
        m = "large-v3-turbo"
    m_clean = m.lower().replace("_", "-")
    if m_clean in {"faster-whisper-large-v3-turbo", "large-v3-turbo", "turbo", "whisper-turbo", "large-turbo"}:
        return "large-v3-turbo"
    return m


def _debe_usar_cuda() -> bool:
    """Usa CUDA en Modo Trabajo para transcripción instantánea (~0.15-0.25s).

    En Modo Juego o Razonamiento Máximo mantiene Whisper en CPU (0 MB VRAM)
    para no quitar memoria de video al juego ni al cerebro Qwen.
    """
    if os.environ.get("ATENEA_WHISPER_FORCE_CPU", "0") == "1":
        return False
    forzar_cuda = os.environ.get("ATENEA_WHISPER_FORCE_CUDA", "0") == "1"
    if not forzar_cuda:
        try:
            from core import perfiles_qwen

            if perfiles_qwen.es_modo_juego() or perfiles_qwen.es_razonamiento_maximo():
                return False
        except Exception:
            pass
    try:
        import ctranslate2
        import torch

        return bool(torch.cuda.is_available() and ctranslate2.get_cuda_device_count() > 0)
    except Exception:
        return False


def liberar_vram() -> bool:
    """Libera Whisper de la VRAM (p. ej. al entrar a Modo Juego o Razonamiento Máximo)."""
    global _MODELO_WHISPER, _NOMBRE_MODELO_WHISPER, _DISPOSITIVO_WHISPER
    with _LOCK_WHISPER:
        if _MODELO_WHISPER is None or _DISPOSITIVO_WHISPER != "cuda":
            return False
        _MODELO_WHISPER = None
        _NOMBRE_MODELO_WHISPER = None
        _DISPOSITIVO_WHISPER = None
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass
    return True


def _obtener_modelo_faster_whisper(nombre_modelo: str | None = None) -> Any:
    global _MODELO_WHISPER, _NOMBRE_MODELO_WHISPER, _DISPOSITIVO_WHISPER
    modelo_objetivo = _normalizar_nombre_modelo(nombre_modelo)
    usar_cuda = _debe_usar_cuda()
    dispositivo_deseado = "cuda" if usar_cuda else "cpu"
    with _LOCK_WHISPER:
        if (
            _MODELO_WHISPER is not None
            and _NOMBRE_MODELO_WHISPER == modelo_objetivo
            and _DISPOSITIVO_WHISPER == dispositivo_deseado
        ):
            return _MODELO_WHISPER
        if _MODELO_WHISPER is not None:
            era_cuda = _DISPOSITIVO_WHISPER == "cuda"
            _MODELO_WHISPER = None
            _NOMBRE_MODELO_WHISPER = None
            _DISPOSITIVO_WHISPER = None
            gc.collect()
            if era_cuda:
                try:
                    import torch

                    if torch.cuda.is_available():
                        torch.cuda.empty_cache()
                except Exception:
                    pass
        try:
            from faster_whisper import WhisperModel

            if usar_cuda:
                try:
                    modelo_cuda = WhisperModel(modelo_objetivo, device="cuda", compute_type="int8_float16")
                    import numpy as np

                    dummy = np.zeros(1600, dtype=np.float32)
                    modelo_cuda.transcribe(dummy, beam_size=1)
                    _MODELO_WHISPER = modelo_cuda
                    _DISPOSITIVO_WHISPER = "cuda"
                    _NOMBRE_MODELO_WHISPER = modelo_objetivo
                    return _MODELO_WHISPER
                except Exception:
                    _MODELO_WHISPER = None

            hilos = min(8, max(4, (os.cpu_count() or 8) // 2))
            _MODELO_WHISPER = WhisperModel(modelo_objetivo, device="cpu", compute_type="int8", cpu_threads=hilos)
            _DISPOSITIVO_WHISPER = "cpu"
            _NOMBRE_MODELO_WHISPER = modelo_objetivo
            return _MODELO_WHISPER
        except Exception as exc:
            raise ErrorSTT(f"Error al inicializar faster-whisper ({modelo_objetivo}): {exc}") from exc


def precargar_modelo() -> str:
    """Carga STT al arrancar para que la primera frase no pague la inicialización."""
    try:
        modelo = _obtener_modelo_faster_whisper()
        return str(_DISPOSITIVO_WHISPER or "cpu") if modelo is not None else ""
    except Exception:  # noqa: BLE001  # nosec B110 - el backend ya caerá a CPU en su momento
        return ""


def _colapsar_repeticiones_stt(texto: str) -> str:
    """Elimina alucinaciones de repetición en bucle típicas de modelos Whisper."""
    if not texto:
        return ""
    # Colapsar oraciones o cláusulas idénticas repetidas 2 o más veces
    t = re.sub(r"([¡¿\w\s,?.!-]{4,60}?)(?:\s*\1){2,}", r"\1", texto, flags=re.IGNORECASE).strip()
    # Si al final quedó un fragmento truncado de la repetición
    m = re.match(r"^([¡¿\w\s,?.!-]{4,60}?[.?!])\s*(.*)$", t)
    if m:
        frase, resto = m.group(1).strip(), m.group(2).strip()
        if resto and (frase.startswith(resto) or resto.startswith(frase[:6])):
            t = frase
    # Colapsar palabras individuales repetidas consecutivamente (ej: "hola hola hola")
    t = re.sub(r"(\b\w+\b)(?:\s+\1){2,}", r"\1", t, flags=re.IGNORECASE).strip()
    return t


# Correcciones fonéticas de nombres propios que Whisper deforma al transcribir
# español mexicano con artistas/ canciones en inglés. Se aplican SOLO cuando la
# frase es una orden de música: nunca se reescribe una conversación normal.
_CORRECCIONES_MUSICA: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"\b(?:cubeless|kubeless|quiuboles)\s+(?:que\s+)?de\s+"
            r"(?:ck|c[\s.-]?k|c\.k\.?)\s+nidarius\b",
            re.IGNORECASE,
        ),
        "Quiuboles Que de C-Kan y Dharius",
    ),
    (re.compile(r"\b(?:cubeless|kubeless)\b", re.IGNORECASE), "Quiuboles"),
    (re.compile(r"\b(?:ck|c[\s.-]?k)\b|\bc\.k\.", re.IGNORECASE), "C-Kan"),
    (re.compile(r"\bnidarius\b", re.IGNORECASE), "Dharius"),
    (
        re.compile(
            r"\bt[\s,]*(?:que\s+embaixo|qion\s+bajo|que\s+quedo\s+bajo|guion\s+bajo|guión\s+bajo)[\s.]*t[eé]?\b",
            re.IGNORECASE,
        ),
        "T_T",
    ),
)


def aplicar_correcciones_musica(texto: str) -> str:
    """Deja intactos los nombres de artistas/canciones en órdenes de Spotify."""
    t = str(texto or "")
    if not re.search(
        r"\b(?:spotify|spotifai|spoty|cancion|canción|musica|música|playlist|track|pon|reproduce|reproducir)\b",
        t,
        re.IGNORECASE,
    ):
        return t
    for patron, reemplazo in _CORRECCIONES_MUSICA:
        t = patron.sub(reemplazo, t)
    return t


def transcribir_audio(datos: bytes, formato: str = "wav", idioma: str = "auto") -> dict[str, Any]:
    """Transcribe audio a texto en memoria sin dependencias de nube.

    Por defecto usa detección automática bilingüe (español e inglés).
    Si se especifica un código explícito (ej: 'es' o 'en'), transcribe en ese idioma.
    """
    global _MODELO_WHISPER, _NOMBRE_MODELO_WHISPER, _DISPOSITIVO_WHISPER
    if not datos:
        raise ErrorSTT("datos de audio vacios")
    nombre = backend_nombre()
    if nombre is None:
        raise ErrorSTT(
            "No hay motor STT local disponible. Instala un backend local "
            "(p. ej. faster-whisper) o usa el chat por texto."
        )

    # Si idioma es 'auto', 'detect', None o vacío, Whisper ejecuta auto-detección bilingüe de lenguaje
    lang = None
    if idioma and str(idioma).strip().lower() not in {"auto", "detect", "auto-detect", "es+en", "bilingual", "all", "none", ""}:
        lang = str(idioma).strip().lower()

    if nombre == "faster_whisper":
        model = _obtener_modelo_faster_whisper(None)
        try:
            buffer = io.BytesIO(datos)
            # Glosario bilingüe de palabras clave con modismos mexicanos para sesgar el vocabulario en español e inglés sin provocar bucles
            prompt_contexto = (
                "Conversación cotidiana en español de México con modismos: "
                "wey, güey, qué onda, neta, compa, no manches, bro, simón, chido. "
                "Atenea, Israel, Spotify, YouTube, Twitch, Discord, Steam, OBS, "
                "Edge, Chrome, Google, Windows, playlist, track, song, album, volume, "
                "fútbol, fútbol americano, música, canción, abre, busca, reproduce, "
                "despausa, pon, quita, sube, baja, "
                "what time is it, how are you, open, play, pause, stop."
            )
            def _ejecutar_transcribe(l_code: str | None) -> tuple[list[Any], Any]:
                with _LOCK_WHISPER:
                    buffer.seek(0)
                    try:
                        segs, inf = model.transcribe(
                            buffer,
                            language=l_code,
                            beam_size=1,
                            best_of=1,
                            temperature=0.0,
                            repetition_penalty=1.2,
                            vad_filter=True,
                            vad_parameters=dict(min_silence_duration_ms=400),
                            condition_on_previous_text=False,
                            initial_prompt=prompt_contexto,
                        )
                    except TypeError:
                        buffer.seek(0)
                        segs, inf = model.transcribe(
                            buffer,
                            language=l_code,
                            beam_size=1,
                            best_of=1,
                            temperature=0.0,
                            condition_on_previous_text=False,
                            initial_prompt=prompt_contexto,
                        )
                    return list(segs), inf

            try:
                segments, info = _ejecutar_transcribe(lang)
            except Exception:
                # Si falló en CUDA en caliente (DLL o VRAM), cambiar a CPU inmediatamente y reintentar
                if _DISPOSITIVO_WHISPER == "cuda":
                    hilos = min(8, max(4, (os.cpu_count() or 8) // 2))
                    from faster_whisper import WhisperModel
                    modelo_fallback = _normalizar_nombre_modelo(None)
                    model = WhisperModel(modelo_fallback, device="cpu", compute_type="int8", cpu_threads=hilos)
                    _MODELO_WHISPER = model
                    _NOMBRE_MODELO_WHISPER = modelo_fallback
                    _DISPOSITIVO_WHISPER = "cpu"
                    buffer.seek(0)
                    segments, info = _ejecutar_transcribe(lang)
                else:
                    raise
            idioma_detectado = getattr(info, "language", lang or "es")
            texto_completo = " ".join(s.text.strip() for s in segments).strip()

            # Guardia de idioma: si Whisper autodetectó un idioma foráneo no deseado (ej. japonés, italiano, chino)
            # o si aparecen caracteres asiáticos/cirílicos por alucinación en silencio, retranscribir forzando español ('es')
            tiene_caracteres_asiaticos = bool(re.search(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]", texto_completo))
            if lang is None and (idioma_detectado not in ("es", "en") or tiene_caracteres_asiaticos):
                buffer.seek(0)
                segments, info = _ejecutar_transcribe("es")
                idioma_detectado = "es"
                texto_completo = " ".join(s.text.strip() for s in segments).strip()

            texto_completo = _colapsar_repeticiones_stt(texto_completo)
            # Corrección de modismos mexicanos y términos bilingües
            texto_completo = re.sub(r"\bguay\b", "wey", texto_completo, flags=re.IGNORECASE)
            texto_completo = re.sub(r"\bguays\b", "weys", texto_completo, flags=re.IGNORECASE)
            texto_completo = re.sub(r"\bvro\b", "bro", texto_completo, flags=re.IGNORECASE)
            texto_completo = re.sub(r"\bdesposa\b", "despausa", texto_completo, flags=re.IGNORECASE)
            texto_completo = re.sub(r"\bdespose\b", "despause", texto_completo, flags=re.IGNORECASE)
            texto_completo = re.sub(r"\bdesposar\b", "despausar", texto_completo, flags=re.IGNORECASE)
            # Corrección de términos bilingües y nombres en inglés comunes
            texto_completo = re.sub(
                r"\b(?:los\s+)?(?:styler|stylers|stiler|stilers|steeler)\b",
                "steelers",
                texto_completo,
                flags=re.IGNORECASE,
            )
            texto_completo = re.sub(r"\b(?:spotifai|espotifai|spoty)\b", "spotify", texto_completo, flags=re.IGNORECASE)
            texto_completo = re.sub(r"\b(?:tuich|tuis)\b", "twitch", texto_completo, flags=re.IGNORECASE)
            texto_completo = re.sub(r"\b(?:iutub|yutub|llutub)\b", "youtube", texto_completo, flags=re.IGNORECASE)
            texto_completo = re.sub(r"\b(?:discor|discot)\b", "discord", texto_completo, flags=re.IGNORECASE)
            texto_completo = re.sub(r"\b(?:g[\s-]?mail|yimeil|yimeyl|yemail)\b", "gmail", texto_completo, flags=re.IGNORECASE)
            texto_completo = re.sub(r"\babrick\b", "abre", texto_completo, flags=re.IGNORECASE)
            texto_completo = re.sub(r"\b(?:estim)\b", "steam", texto_completo, flags=re.IGNORECASE)
            texto_completo = re.sub(r"\b(?:jim|llim)\b", "gym", texto_completo, flags=re.IGNORECASE)
            texto_completo = re.sub(r"\b(?:bad\s+buni|bad\s+boni)\b", "bad bunny", texto_completo, flags=re.IGNORECASE)
            texto_completo = re.sub(
                r"\b(?:fotboonsoker|fotbonsoker|futbolsoker|futbol\s+soker|football\s+soker)\b",
                "football soccer",
                texto_completo,
                flags=re.IGNORECASE,
            )
            texto_completo = re.sub(r"\b(?:fubol|futvol|futval)\b", "fútbol", texto_completo, flags=re.IGNORECASE)
            # Corrección de falsos positivos fonéticos comunes para el saludo a Atenea
            texto_completo = re.sub(
                r"^¿?\s*(?:o\s+lo\s+atenea|ola\s+atenea|o\s+la\s+atenea|hola\s+ten[íi]a)\b",
                "Hola Atenea",
                texto_completo,
                flags=re.IGNORECASE,
            ).strip()
            # Corrección de b/v y prefijos fonéticos en verbos de apertura
            texto_completo = re.sub(r"\bavre(s)?\b", r"abre\1", texto_completo, flags=re.IGNORECASE)
            texto_completo = re.sub(r"\bavrir\b", "abrir", texto_completo, flags=re.IGNORECASE)
            texto_completo = re.sub(r"\bdesabrir?\b", "abrir", texto_completo, flags=re.IGNORECASE)
            texto_completo = re.sub(r"\bdesabres?\b", "abre", texto_completo, flags=re.IGNORECASE)
            # Whisper small a veces transcribe "investígalo" como "investirlo" en seguimientos cortos
            texto_completo = re.sub(r"^\s*investirlo([.!?]*)\s*$", r"investígalo\1", texto_completo, flags=re.IGNORECASE)
            texto_completo = aplicar_correcciones_musica(texto_completo)
            return {
                "ok": True,
                "backend": "faster_whisper",
                "modelo": _NOMBRE_MODELO_WHISPER or "large-v3-turbo",
                "dispositivo": _DISPOSITIVO_WHISPER or "cpu",
                "texto": texto_completo,
                "idioma": idioma_detectado,
                "duracion": getattr(info, "duration", 0.0),
            }
        except Exception as exc:
            raise ErrorSTT(f"Error al transcribir con faster-whisper: {exc}") from exc

    raise ErrorSTT(
        f"Backend STT ({nombre}) detectado pero la transcripción directa en memoria requiere faster-whisper."
    )
