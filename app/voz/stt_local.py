"""STT local (D27). Reconocimiento de voz sin nube cuando hay backend local.

Opt-in y silenciable. La transcripción es DATO de entrada: se envía como texto
al flujo normal (H4 + orquestador) y nunca ejecuta acciones por sí sola (R4).
"""
from __future__ import annotations

import importlib.util
import io
import os
import re
from typing import Any


class ErrorSTT(RuntimeError):
    """Fallo o indisponibilidad del reconocimiento local."""


_MODELO_WHISPER: Any = None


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


def _obtener_modelo_faster_whisper(nombre_modelo: str = "base") -> Any:
    global _MODELO_WHISPER
    if _MODELO_WHISPER is not None:
        return _MODELO_WHISPER
    try:
        from faster_whisper import WhisperModel

        # Ejecuta en CPU con cuantización int8 y multithreading optimizado,
        # dejando los 10GB de la RTX 3080 completamente libres para Gemma y juegos.
        hilos = min(8, max(2, os.cpu_count() or 4))
        _MODELO_WHISPER = WhisperModel(nombre_modelo, device="cpu", compute_type="int8", cpu_threads=hilos)
        return _MODELO_WHISPER
    except Exception as exc:
        raise ErrorSTT(f"Error al inicializar faster-whisper en CPU: {exc}") from exc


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


def transcribir_audio(datos: bytes, formato: str = "wav", idioma: str = "auto") -> dict[str, Any]:
    """Transcribe audio a texto en memoria sin dependencias de nube.

    Por defecto usa detección automática bilingüe (español e inglés).
    Si se especifica un código explícito (ej: 'es' o 'en'), transcribe en ese idioma.
    """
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
        model = _obtener_modelo_faster_whisper("base")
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

            segments, info = _ejecutar_transcribe(lang)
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
            return {
                "ok": True,
                "backend": "faster_whisper",
                "texto": texto_completo,
                "idioma": idioma_detectado,
                "duracion": getattr(info, "duration", 0.0),
            }
        except Exception as exc:
            raise ErrorSTT(f"Error al transcribir con faster-whisper: {exc}") from exc

    raise ErrorSTT(
        f"Backend STT ({nombre}) detectado pero la transcripción directa en memoria requiere faster-whisper."
    )
