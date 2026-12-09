"""TTS local y neuronal de alta fidelidad (D27).

Prioriza síntesis neuronal ultra-ligera y humana (sin sonido robótico) vía edge-tts
con voces en español (ej. es-MX-DaliaNeural para acento mexicano natural).
Soporta clonación zero-shot de voz en local ejecutada 100% en CPU y memoria RAM
(dejando la GPU y VRAM totalmente libres para el modelo LLM y juegos) mediante F5-TTS
con muestras de referencia en app/voz/voces_personalizadas/.
Incluye fallback automático a voces SAPI de Windows cuando está sin conexión.

Opt-in: solo se invoca si [voz].tts_habilitado = true. El texto hablado es
salida de Atenea; no otorga permisos ni ejecuta acciones (R4).
"""
from __future__ import annotations

import asyncio
import base64
import concurrent.futures
import importlib.util
import io
import queue
import re
import subprocess  # nosec B404
import sys
import threading
import time
from pathlib import Path
from typing import Any


class ErrorTTS(RuntimeError):
    """Fallo al sintetizar voz local o neuronal."""


VOZ_PREDETERMINADA = "es-MX-DaliaNeural"

VOCES_DIR = Path(__file__).resolve().parent / "voces_personalizadas"

PALABRAS_INGLES: set[str] = {
    "the", "is", "are", "was", "were", "with", "for", "and", "or", "you", "your",
    "this", "that", "these", "those", "from", "have", "has", "not", "can", "will",
    "open", "source", "alternative", "voice", "cloning", "design", "audiobook",
    "creation", "languages", "speaking", "presentation", "script", "task",
    "code", "repository", "branch", "pull", "request", "feature", "tool",
    "frontend", "backend", "roadmap", "developer", "engineering",
}

PALABRAS_ESPANOL: set[str] = {
    "el", "la", "los", "las", "un", "una", "de", "del", "en", "por", "para",
    "que", "y", "o", "es", "son", "fue", "con", "tu", "tus", "mi", "mis",
    "este", "esta", "estos", "estas", "como", "pero", "mas", "más", "ya",
    "todo", "toda", "hacer", "puedo", "puedes", "tienes", "claro", "listo",
}

_PATRON_EMOJIS = re.compile(
    "["
    "\U0001F600-\U0001F64F"  # Emoticonos
    "\U0001F300-\U0001F5FF"  # Símbolos y pictogramas
    "\U0001F680-\U0001F6FF"  # Transporte y mapas
    "\U0001F1E0-\U0001F1FF"  # Banderas
    "\U0001F900-\U0001F9FF"  # Símbolos suplementarios
    "\U0001FA70-\U0001FAFF"  # Símbolos extendidos
    "\U00002702-\U000027B0"  # Dingbats
    "\U000024C2-\U0001F251"  # Varios
    "\U0001F004-\U0001F0CF"
    "\U00002600-\U000026FF"  # Símbolos misceláneos
    "]+",
    flags=re.UNICODE,
)

# Solo letras: no se tocan "...." ni otros signos, que tienen significado de pausa.
_RE_LETRAS_REPETIDAS = re.compile(r"([A-Za-zÁÉÍÓÚÜÑáéíóúüñ])\1{3,}")
# Reglas horizontales Markdown (---, ***, ___) que el TTS no debe deletrear.
_RE_SEPARADORES_MD = re.compile(r"(?m)^[ \t]*(?:[-*_][ \t]*){3,}$")

SIGLAS_FONETICAS: dict[str, str] = {
    "URL": "u-erre-ele",
    "PDF": "pe-de-efe",
    "API": "a-pe-i",
    "OBS": "o-be-ese",
    "PC": "pe-ce",
    "TTS": "te-te-ese",
    "STT": "ese-te-te",
    "LLM": "ele-ele-eme",
    "CPU": "ce-pe-u",
    "GPU": "ge-pe-u",
    "RAM": "ram",
    "AI": "a-i",
    "IA": "i-a",
    "USB": "u-ese-be",
    "HTML": "hache-te-eme-ele",
    "CSS": "ce-ese-ese",
    "JS": "jota-ese",
    "VS Code": "Visual Studio Code",
    "VSCode": "Visual Studio Code",
    "GitHub": "Git-Hub",
    "VoiceStudio": "Voice-Studio",
}

# Perfiles acústicos emocionales (Arquitectura Dexter: emoción -> prosodia -> TTS)
PERFILES_EMOCIONALES: dict[str, dict[str, Any]] = {
    "serena": {
        "velocidad": 0.92,
        "pitch": 0,
        "pitch_hz": "+0Hz",
        "energia": 0.52,
        "temperatura": 0.65,  # Tono suave, sedoso, estable y sereno
        "pausa_sec": 0.48,
        "volumen_gain": 0.95,
    },
    "alegre": {
        "velocidad": 0.98,
        "pitch": 2,
        "pitch_hz": "+2Hz",
        "energia": 0.72,
        "temperatura": 0.80,  # Tono vivaz, brillante y animado
        "pausa_sec": 0.34,
        "volumen_gain": 1.04,
    },
    "triste": {
        "velocidad": 0.84,
        "pitch": -2,
        "pitch_hz": "-2Hz",
        "energia": 0.35,
        "temperatura": 0.55,  # Tono pausado, tenue, melancólico
        "pausa_sec": 0.68,
        "volumen_gain": 0.84,
    },
    "enojada": {
        "velocidad": 0.92,
        "pitch": -1,
        "pitch_hz": "-1Hz",
        "energia": 0.85,
        "temperatura": 0.74,  # Tono firme, autoritario, articulación tajante
        "pausa_sec": 0.36,
        "volumen_gain": 1.08,
    },
    "pensativa": {
        "velocidad": 0.88,
        "pitch": 1,
        "pitch_hz": "+1Hz",
        "energia": 0.60,
        "temperatura": 0.68,  # Tono curioso, contemplativo, reflexivo
        "pausa_sec": 0.62,
        "volumen_gain": 0.95,
    },
    "sorpresa": {
        "velocidad": 1.01,
        "pitch": 3,
        "pitch_hz": "+3Hz",
        "energia": 0.82,
        "temperatura": 0.82,  # Tono enérgico, asombro, entonación elevada
        "pausa_sec": 0.30,
        "volumen_gain": 1.06,
    },
    "curiosa": {
        "velocidad": 0.95,
        "pitch": 2,
        "pitch_hz": "+2Hz",
        "energia": 0.68,
        "temperatura": 0.75,  # Tono inquisitivo, ligero y explorador
        "pausa_sec": 0.44,
        "volumen_gain": 1.00,
    },
    "orgullosa": {
        "velocidad": 0.91,
        "pitch": 1,
        "pitch_hz": "+1Hz",
        "energia": 0.74,
        "temperatura": 0.72,  # Tono seguro y satisfecho tras un logro
        "pausa_sec": 0.48,
        "volumen_gain": 1.04,
    },
    "tierna": {
        "velocidad": 0.86,
        "pitch": 1,
        "pitch_hz": "+1Hz",
        "energia": 0.48,
        "temperatura": 0.66,  # Tono dulce, cercano y afectuoso
        "pausa_sec": 0.58,
        "volumen_gain": 0.92,
    },
    "nerviosa": {
        "velocidad": 1.03,
        "pitch": 2,
        "pitch_hz": "+2Hz",
        "energia": 0.78,
        "temperatura": 0.80,  # Tono algo acelerado, anticipación/inquietud
        "pausa_sec": 0.26,
        "volumen_gain": 1.02,
    },
}


def obtener_perfil_emocional(emocion_o_texto: str | None = None) -> dict[str, Any]:
    """Devuelve el perfil acústico (velocidad, tono, energía, temperatura y pausa) según la emoción."""
    if not emocion_o_texto:
        return dict(PERFILES_EMOCIONALES["serena"], emocion="serena")

    t = str(emocion_o_texto).strip().lower()
    # 1. Si contiene etiqueta explícita [emocion: <estado>]
    m = re.search(r"\[emocion:\s*([a-zA-ZáéíóúÁÉÍÓÚñÑ]+)\]", t)
    if m:
        tag = m.group(1).lower()
        if tag in {"serena", "neutral", "calmada", "lista"}:
            return dict(PERFILES_EMOCIONALES["serena"], emocion="serena")
        if tag in {"alegre", "feliz", "entusiasta", "oro", "dorado"}:
            return dict(PERFILES_EMOCIONALES["alegre"], emocion="alegre")
        if tag in {"triste", "melancolica", "melancólica", "azul"}:
            return dict(PERFILES_EMOCIONALES["triste"], emocion="triste")
        if tag in {"enojada", "molesta", "firme", "alerta", "rojo"}:
            return dict(PERFILES_EMOCIONALES["enojada"], emocion="enojada")
        if tag in {"sorpresa", "asombro"}:
            return dict(PERFILES_EMOCIONALES["sorpresa"], emocion="sorpresa")
        if tag in {"pensativa", "duda", "hmm", "morado"}:
            return dict(PERFILES_EMOCIONALES["pensativa"], emocion="pensativa")
        # El tag debe respetar la paleta ampliada: si Atenea etiquetó
        # [emocion: curiosa], su voz debe sonar curiosa, no pensativa.
        if tag in PERFILES_EMOCIONALES:
            return dict(PERFILES_EMOCIONALES[tag], emocion=tag)

    # 2. Si es clave directa o sinónimo
    if t in PERFILES_EMOCIONALES:
        return dict(PERFILES_EMOCIONALES[t], emocion=t)
    if t in {"neutral", "calma", "calmada", "tranquila", "normal"}:
        return dict(PERFILES_EMOCIONALES["serena"], emocion="serena")
    if t in {"feliz", "entusiasta", "animada", "contenta"}:
        return dict(PERFILES_EMOCIONALES["alegre"], emocion="alegre")
    if t in {"melancolica", "melancólica", "deprimida", "desanimada"}:
        return dict(PERFILES_EMOCIONALES["triste"], emocion="triste")
    if t in {"molesta", "firme", "brava", "furiosa", "estricta"}:
        return dict(PERFILES_EMOCIONALES["enojada"], emocion="enojada")
    if t in {"sorpresa", "asombro"}:
        return dict(PERFILES_EMOCIONALES["sorpresa"], emocion="sorpresa")
    if t in {"duda", "reflexiva"}:
        return dict(PERFILES_EMOCIONALES["pensativa"], emocion="pensativa")

    # 3. Fallback a clasificador de emoción por texto
    try:
        from api.local_server import detectar_emocion_texto
        clas = detectar_emocion_texto(t)
        if clas in PERFILES_EMOCIONALES:
            return dict(PERFILES_EMOCIONALES[clas], emocion=clas)
    except Exception:
        pass

    return dict(PERFILES_EMOCIONALES["serena"], emocion="serena")


def preprocesar_prosodia_expresiva(texto: str, backend: str = "chatterbox", emocion: str | None = None) -> str:
    """Modela prosodia, pausas, interjecciones y eventos emocionales para evitar fonética robótica."""
    if not isinstance(texto, str) or not texto.strip():
        return ""
    t = normalizar_expresiones(texto)

    # Retirar cualquier etiqueta de emoción residual
    t = re.sub(r"\[(?:emocion|orbe):\s*[^\]]+\]", "", t, flags=re.IGNORECASE).strip()

    perfil = obtener_perfil_emocional(emocion or t)
    emo = perfil["emocion"]

    # Modelado de pausas y entonación por emoción
    if emo == "serena":
        # Entonación cálida y natural: evitar exagerar signos múltiples sin aplanar la expresividad
        t = re.sub(r"!{2,}", "!", t)
    elif emo == "triste":
        # Entonación melancólica: pausas más lentas con puntos suspensivos
        t = re.sub(r"[!¡]", "", t)
        t = re.sub(r",\s*", "... ", t)
    elif emo == "enojada":
        # Firme y tajante: pausas limpias y cortes secos
        t = re.sub(r"\.{3,}", ".", t)
    elif emo == "pensativa":
        # Curiosa y contemplativa: mantener o insinuar puntos de reflexión
        if not t.endswith("...") and not t.endswith("?"):
            t = t + "..."

    if backend == "chatterbox":
        # Eventos emocionales soportados por Chatterbox: [laugh], [chuckle], [sigh]
        # Risas abiertas
        t = re.sub(r"\b(?:ja){2,}j*a?\b", "[laugh]", t, flags=re.IGNORECASE)
        t = re.sub(r"\b(?:haha|hahaha)\b", "[laugh]", t, flags=re.IGNORECASE)
        # Risitas o sonrisas cómplices
        t = re.sub(r"\b(?:je){2,}j*e?\b", "[chuckle]", t, flags=re.IGNORECASE)
        t = re.sub(r"\b(?:ji){2,}j*i?\b", "[chuckle]", t, flags=re.IGNORECASE)
        # Suspiros
        t = re.sub(r"(?:\*suspiro\*|\(suspira\)|\*suspira\*|\bsuspiro\b)", "[sigh]", t, flags=re.IGNORECASE)
        # Interjecciones tipo "hmm...", "mmm..." -> convertirlas en pausas naturales o expresiones fluidas
        t = re.sub(r"^\s*(?:h+m+|m{2,})\.{1,3}\s*", "A ver... ", t, flags=re.IGNORECASE)
        t = re.sub(r"(?<=[.!?,\n])\s*(?:h+m+|m{2,})\.{1,3}\s*", " A ver... ", t, flags=re.IGNORECASE)
        t = re.sub(r"\b(?:h+m+|m{3,})\b", "...", t, flags=re.IGNORECASE)
    else:
        # Para Edge-TTS / XTTS / SAPI:
        # Convertir tags a pausas naturales o entonaciones humanas
        t = re.sub(r"\[laugh\]", "ja, ja", t, flags=re.IGNORECASE)
        t = re.sub(r"\[chuckle\]", "je, je", t, flags=re.IGNORECASE)
        t = re.sub(r"\[sigh\]", "...", t, flags=re.IGNORECASE)
        t = re.sub(r"^\s*(?:h+m+|m{2,})\.{1,3}\s*", "A ver, ", t, flags=re.IGNORECASE)
        t = re.sub(r"(?<=[.!?,\n])\s*(?:h+m+|m{2,})\.{1,3}\s*", " a ver, ", t, flags=re.IGNORECASE)
        t = re.sub(r"\b(?:h+m+|m{3,})\b", "...", t, flags=re.IGNORECASE)

    # Pausas largas: nunca más de tres puntos, para no alargar la pronunciación
    t = re.sub(r"\.{4,}", "...", t)

    return t.strip()


def detectar_idioma(oracion: str) -> str:
    """Detecta si una oración debe sintetizarse con fonética en inglés o español."""
    tokens = set(re.findall(r"[a-zA-ZáéíóúñÁÉÍÓÚÑ]+", oracion.lower()))
    en_count = sum(1 for t in tokens if t in PALABRAS_INGLES)
    es_count = sum(1 for t in tokens if t in PALABRAS_ESPANOL)
    if en_count > es_count and en_count >= 2:
        return "en"
    return "es"


def normalizar_expresiones(texto: str) -> str:
    """Acorta fonemas alargados y risas SOLO en la representación para voz.

    Se aplica antes de dividir en fragmentos para que nunca se corte una palabra
    alargada o una risa por la mitad. Es idempotente: puede ejecutarse tanto en
    el límite de la API como dentro de ``hablar`` sin efectos acumulados.
    El texto que se muestra en el chat no se toca.
    """
    if not isinstance(texto, str) or not texto.strip():
        return ""
    t = texto

    # holaaaaaa -> holaa ; siiiiiiii -> sii ; holiisssss -> holiiss
    t = _RE_LETRAS_REPETIDAS.sub(lambda m: m.group(1) * 2, t)

    # Risas exageradas -> forma corta. Cada backend decide si usa [laugh] o "ja, ja".
    t = re.sub(r"\b(?:ja){2,}j*a?\b", "jaja", t, flags=re.IGNORECASE)
    t = re.sub(r"\b(?:je){2,}j*e?\b", "jeje", t, flags=re.IGNORECASE)
    t = re.sub(r"\b(?:ji){2,}j*i?\b", "jiji", t, flags=re.IGNORECASE)

    # Interjecciones: hmmmmmmmm -> hmm ; mmmmmm -> mm ; uuuuh -> uh
    t = re.sub(r"\bh+m+\b", "hmm", t, flags=re.IGNORECASE)
    t = re.sub(r"\bm{3,}\b", "mm", t, flags=re.IGNORECASE)
    t = re.sub(r"\bu{3,}\b", "uh", t, flags=re.IGNORECASE)

    return t


def limpiar_texto_para_tts(texto: str) -> str:
    """Limpia el texto antes de pasarlo al motor TTS sin alterar lo mostrado en el chat."""
    if not isinstance(texto, str) or not texto.strip():
        return ""
    t = texto.strip()

    # 0. Limpiar etiquetas internas: [emocion: alegre], [Alegre], [orbe: ...], [orbe_pos: ...]
    t = re.sub(
        r"\[(?:emocion|orbe(?:_(?:pos|mover|tamano|esfera|deriva))?):\s*[^\]]+\]"
        r"|\[(?:alegre|feliz|serena|neutral|triste|enojada|enfadada|pensativa|curiosa|sorpresa|sorprendida|tierna|orgullosa|nerviosa|firme|emocionada|divertida|juguetona|sarc[aá]stica)\]",
        "",
        t,
        flags=re.IGNORECASE,
    ).strip()

    # 0.1 Normalizar fonemas alargados ANTES de dividir en oraciones: así una risa
    # o una palabra exagerada nunca se parte por la mitad entre fragmentos.
    t = normalizar_expresiones(t)

    # 0.2 Limpiar jerga prohibida (compa, bro, carnal, socio) de la voz
    try:
        from skills.apps import limpiar_jerga_prohibida
        t = limpiar_jerga_prohibida(t)
    except Exception:
        pass

    # 1. Preprocesar y erradicar interjecciones que provocan chirridos robóticos (hmm, mmm, um, etc.)
    t = re.sub(r"^\s*(?:h+m+|m{2,}|u+m+)\.{0,3}\s*,?\s*", "A ver, ", t, flags=re.IGNORECASE)
    t = re.sub(r"(?<=[.!?,\n])\s*(?:h+m+|m{2,}|u+m+)\.{0,3}\s*,?\s*", " a ver, ", t, flags=re.IGNORECASE)
    t = re.sub(r"\b(?:h+m+|m{2,}|u+m+|umm+)\b", "...", t, flags=re.IGNORECASE)
    t = re.sub(r",\s*,+", ",", t)

    # 2. Eliminar bloques de código markdown triple backtick
    t = re.sub(r"```[\s\S]*?```", "", t)

    # 3. Reemplazar URLs completas con dominio simple
    t = re.sub(r"https?://(?:www\.)?([a-zA-Z0-9\-\.]+)[^\s]*", r"\1", t)

    # 4. Eliminar reglas horizontales (---, ***, ___), guiones de separación y caracteres Markdown
    t = _RE_SEPARADORES_MD.sub("", t)
    t = re.sub(r"-{3,}", " ", t)
    t = re.sub(r"[\*\_`#>]", "", t)

    # 5. Normalizar risas (ej. jajaja -> ja, ja) para evitar chirridos o distorsiones
    t = re.sub(r"\b(?:ja){2,}j*a?\b", "ja, ja", t, flags=re.IGNORECASE)
    t = re.sub(r"\b(?:je){2,}j*e?\b", "je, je", t, flags=re.IGNORECASE)

    # 6. Normalizar iniciales y siglas técnicas
    for sig, fon in SIGLAS_FONETICAS.items():
        flags = re.IGNORECASE if sig in ("VS Code", "VSCode", "GitHub", "VoiceStudio") else 0
        t = re.sub(rf"\b{re.escape(sig)}\b", fon, t, flags=flags)

    # 7. Eliminar emojis de forma absoluta para que el TTS nunca los lea en voz alta
    t = _PATRON_EMOJIS.sub("", t)

    # 8. Limpiar espacios y saltos de línea redundantes
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{2,}", "\n", t)
    return t.strip()

VOCES_NEURALES: list[dict[str, str]] = [
    {"id": "es-MX-DaliaNeural", "nombre": "es-MX-DaliaNeural (Neuronal Mexicana - Natural)"},
    {"id": "es-MX-JorgeNeural", "nombre": "es-MX-JorgeNeural (Neuronal Mexicano - Natural)"},
    {"id": "es-ES-ElviraNeural", "nombre": "es-ES-ElviraNeural (Neuronal España - Natural)"},
    {"id": "es-ES-AlvaroNeural", "nombre": "es-ES-AlvaroNeural (Neuronal España - Natural)"},
    {"id": "es-US-PalomaNeural", "nombre": "es-US-PalomaNeural (Neuronal Latino - Natural)"},
]

_f5_model: Any = None
_f5_lock = threading.Lock()
_xtts_model: Any = None
_xtts_lock = threading.Lock()
_xtts_latents_cache: dict[str, tuple[Any, Any]] = {}
_xtts_en_cuda: bool = False
_xtts_idle_timer: threading.Timer | None = None
_chatterbox_model: Any = None
_chatterbox_lock = threading.Lock()


def _tiene(modulo: str) -> bool:
    try:
        return importlib.util.find_spec(modulo) is not None
    except Exception:
        return False


def voces_clonadas() -> list[dict[str, Any]]:
    """Devuelve la lista de voces personalizadas/clonadas disponibles localmente en CPU/RAM."""
    if not VOCES_DIR.exists():
        return []
    resultado: list[dict[str, Any]] = []
    for archivo in sorted(VOCES_DIR.glob("*.wav")):
        nombre_base = archivo.stem
        # Omitir archivos temporales o de salida de prueba
        if nombre_base.startswith(("test_", "tmp_", "temp_")) or nombre_base in ("test_output", "output"):
            continue
        txt_path = archivo.with_suffix(".txt")
        ref_text = ""
        if txt_path.exists():
            try:
                ref_text = txt_path.read_text(encoding="utf-8").strip()
            except Exception:
                pass
        if nombre_base in ("atenea2.0", "atenea_2.0", "atenea2"):
            voice_id = "atenea2.0"
            label = "atenea2.0 (Atenea 2.0 - Voz Natural Bilingüe VoiceStudio)"
        elif nombre_base == "atenea_referencia":
            voice_id = "VoiceLab-Atenea"
            label = "VoiceLab-Atenea (Español Nativo - Voz 1)"
        elif nombre_base == "atenea_voz_2":
            voice_id = "VoiceLab-Atenea-Voz2"
            label = "VoiceLab-Atenea-Voz2 (Español Nativo - Voz 2)"
        else:
            nombre_limpio = nombre_base.replace("_", " ").title()
            voice_id = f"VoiceLab-{nombre_base}"
            label = f"{voice_id} ({nombre_limpio} - VoiceStudio / Local)"
        resultado.append({
            "id": voice_id,
            "nombre": label,
            "archivo_wav": str(archivo),
            "ref_text": ref_text,
        })
    return resultado


def _aplicar_parche_soundfile() -> None:
    """Parche para torchaudio en Windows sin dependencia de torchcodec."""
    try:
        import soundfile as sf
        import torch
        import torchaudio

        def soundfile_load(uri: Any, *args: Any, **kwargs: Any) -> tuple[torch.Tensor, int]:
            data, sr = sf.read(uri)
            tensor = torch.from_numpy(data).float()
            if tensor.ndim == 1:
                tensor = tensor.unsqueeze(0)
            elif tensor.ndim == 2:
                tensor = tensor.t()
            return tensor, sr

        torchaudio.load = soundfile_load
    except Exception:
        pass


def _aparcar_xtts_en_ram() -> None:
    """Mueve XTTS-v2 a la RAM del sistema (0 MB VRAM) cuando queda en reposo."""
    global _xtts_en_cuda
    with _xtts_lock:
        if _xtts_model is None:
            _xtts_en_cuda = False
            return
        try:
            import torch

            if torch.cuda.is_available() and _xtts_en_cuda:
                _xtts_model.to("cpu")
                _xtts_en_cuda = False
                torch.cuda.empty_cache()
        except Exception:
            pass


def _asegurar_xtts_en_cuda() -> str:
    """Debe llamarse bajo _xtts_lock; devuelve el dispositivo activo ('cuda' o 'cpu')."""
    global _xtts_en_cuda, _xtts_idle_timer
    if _xtts_idle_timer is not None:
        try:
            _xtts_idle_timer.cancel()
        except Exception:
            pass
        _xtts_idle_timer = None
    try:
        import torch

        if torch.cuda.is_available() and _xtts_model is not None:
            if not _xtts_en_cuda:
                _xtts_model.to("cuda")
                _xtts_en_cuda = True
            return "cuda"
    except Exception:
        pass
    return "cpu"


def _programar_aparcado_xtts(segundos: float | None = None) -> None:
    """Programa el traslado de XTTS-v2 a RAM tras un periodo muy breve sin hablar.

    Libera la GPU en segundos (3 s en Modo Juego, 8 s en uso normal) para no
    acaparar VRAM frente a juegos ni llama-server.
    """
    global _xtts_idle_timer
    if segundos is None:
        en_juego = False
        try:
            from core import perfiles_qwen

            en_juego = bool(perfiles_qwen.estado().get("en_juego", False))
        except Exception:
            en_juego = False
        segundos = 3.0 if en_juego else 8.0
    if _xtts_idle_timer is not None:
        try:
            _xtts_idle_timer.cancel()
        except Exception:
            pass
    timer = threading.Timer(segundos, _aparcar_xtts_en_ram)
    timer.daemon = True
    _xtts_idle_timer = timer
    timer.start()


def _obtener_modelo_xtts() -> Any:
    """Obtiene el singleton de XTTS-v2 para clonación zero-shot en español nativo."""
    global _xtts_model, _xtts_en_cuda
    with _xtts_lock:
        if _xtts_model is None:
            _aplicar_parche_soundfile()
            import os
            os.environ["COQUI_TOS_AGREED"] = "1"
            import torch
            from TTS.api import TTS

            disp = "cuda" if torch.cuda.is_available() else "cpu"
            _xtts_model = TTS("tts_models/multilingual/multi-dataset/xtts_v2").to(disp)
            _xtts_en_cuda = disp == "cuda"
        return _xtts_model


def precargar_xtts() -> None:
    """Precarga el modelo XTTS-v2, cachea latentes en RAM y lo aparca en RAM libre de VRAM."""
    try:
        xtts = _obtener_modelo_xtts()
        vcs = voces_clonadas()
        for vc in vcs:
            ref_audio = vc["archivo_wav"]
            if ref_audio not in _xtts_latents_cache:
                with _xtts_lock:
                    if ref_audio not in _xtts_latents_cache:
                        _asegurar_xtts_en_cuda()
                        latents = xtts.synthesizer.tts_model.get_conditioning_latents(audio_path=ref_audio)
                        _xtts_latents_cache[ref_audio] = (
                            latents[0].detach().cpu(),
                            latents[1].detach().cpu(),
                        )
        _aparcar_xtts_en_ram()
    except Exception:
        pass


def _calcular_speed_factor(velocidad: int) -> float:
    """Mapea velocidad (-10 a 10) a un factor multiplicador de velocidad (0.6x a 1.8x)."""
    v = max(-5, min(5, int(velocidad)))
    if v == 0:
        return 1.0
    if v > 0:
        return round(1.0 + v * 0.12, 2)
    return round(max(0.6, 1.0 + v * 0.10), 2)


def dividir_en_oraciones(texto: str, max_chars: int = 220) -> list[str]:
    """Divide un texto en oraciones naturales y compactas para síntesis fluida e instantánea."""
    if not isinstance(texto, str) or not texto.strip():
        return []

    texto = texto.strip()

    # Proteger abreviaturas comunes en español
    abrevs = {
        "Sr.": "Sr@@@", "Sra.": "Sra@@@", "Dr.": "Dr@@@", "Dra.": "Dra@@@",
        "ej.": "ej@@@", "vs.": "vs@@@", "etc.": "etc@@@", "pág.": "pág@@@",
        "EE.UU.": "EE@@@UU@@@", "U.S.": "U@@@S@@@", "No.": "No@@@",
    }
    t_mod = texto
    for ab, rep in abrevs.items():
        t_mod = t_mod.replace(ab, rep)

    # Separar por saltos de línea y signos de fin de oración (. ! ? …)
    patron_fin = re.compile(r'(?<=[.!?…\n])\s+')
    bloques = [b.strip() for b in patron_fin.split(t_mod) if b.strip()]

    oraciones: list[str] = []
    for b in bloques:
        # Restaurar abreviaturas
        for ab, rep in abrevs.items():
            b = b.replace(rep, ab)

        if len(b) <= max_chars:
            oraciones.append(b)
            continue

        # Si el bloque excede max_chars, dividir por signos de pausa (, ; :)
        sub_patron = re.compile(r'(?<=[,;:\n])\s+')
        sub_frags = [sf.strip() for sf in sub_patron.split(b) if sf.strip()]

        acum = ""
        for sf in sub_frags:
            if not acum:
                acum = sf
            elif len(acum) + len(sf) + 1 <= max_chars:
                acum = f"{acum} {sf}"
            else:
                oraciones.append(acum)
                acum = sf
        if acum:
            if len(acum) > max_chars:
                # Fallback por palabras si una sola cláusula no tiene pausas
                palabras = acum.split()
                linea = ""
                for p in palabras:
                    if not linea:
                        linea = p
                    elif len(linea) + len(p) + 1 <= max_chars:
                        linea = f"{linea} {p}"
                    else:
                        oraciones.append(linea)
                        linea = p
                if linea:
                    oraciones.append(linea)
            else:
                oraciones.append(acum)

    return [o for o in oraciones if o.strip()]


def _sintetizar_xtts(
    texto: str, voz_solicitada: str = "", velocidad: int = 0, emocion: str | None = None
) -> tuple[bytes, str]:
    """Sintetiza audio con XTTS-v2 nativo adaptando prosodia, velocidad y energía según el perfil emocional."""
    vcs = voces_clonadas()
    if not vcs:
        raise ErrorTTS("No hay audios de referencia en app/voz/voces_personalizadas")

    elegida = vcs[0]
    # 1. Coincidencia exacta primero (ej: "atenea2.0", "VoiceLab-Atenea-Voz2")
    for vc in vcs:
        if vc["id"].lower() == voz_solicitada.lower() or vc["nombre"].lower() == voz_solicitada.lower():
            elegida = vc
            break
    else:
        # Coincidencias específicas para alias de atenea2.0
        if voz_solicitada.lower() in ("atenea2.0", "atenea 2.0", "atenea2", "atenea 2"):
            for vc in vcs:
                if vc["id"].lower() in ("atenea2.0", "voicelab-atenea-voz2"):
                    elegida = vc
                    break
        else:
            # 2. Coincidencia por subcadena ordenada de más específica/larga a más corta
            for vc in sorted(vcs, key=lambda x: len(x["id"]), reverse=True):
                if vc["id"].lower() in voz_solicitada.lower() or vc["nombre"].lower() in voz_solicitada.lower():
                    elegida = vc
                    break

    ref_audio = elegida["archivo_wav"]
    xtts = _obtener_modelo_xtts()

    perfil = obtener_perfil_emocional(emocion or texto)
    factor_speed = _calcular_speed_factor(velocidad) * perfil.get("velocidad", 1.0)
    temperatura = float(perfil.get("temperatura", 0.75))
    volumen_gain = float(perfil.get("volumen_gain", 1.0))

    texto_procesado = preprocesar_prosodia_expresiva(texto, backend="xtts", emocion=emocion)
    if not texto_procesado:
        texto_procesado = texto

    try:
        import io
        import numpy as np
        import soundfile as sf
        import torch

        # Sintetizar directamente en memoria usando latentes cacheados en CPU y subiendo a CUDA solo al hablar
        with _xtts_lock:
            disp = _asegurar_xtts_en_cuda()
            if ref_audio not in _xtts_latents_cache:
                latents = xtts.synthesizer.tts_model.get_conditioning_latents(audio_path=ref_audio)
                _xtts_latents_cache[ref_audio] = (
                    latents[0].detach().cpu(),
                    latents[1].detach().cpu(),
                )

            gpt_cond_cpu, spk_emb_cpu = _xtts_latents_cache[ref_audio]
            gpt_cond_latent = gpt_cond_cpu.to(disp)
            speaker_embedding = spk_emb_cpu.to(disp)

            oraciones = dividir_en_oraciones(texto_procesado, max_chars=220)
            if not oraciones:
                oraciones = [texto_procesado]

            pausa_base = float(perfil.get("pausa_sec", 0.28))
            wav_list: list[np.ndarray] = []
            for idx_or, oracion in enumerate(oraciones):
                idioma_oracion = detectar_idioma(oracion)
                out = xtts.synthesizer.tts_model.inference(
                    text=oracion,
                    language=idioma_oracion,
                    gpt_cond_latent=gpt_cond_latent,
                    speaker_embedding=speaker_embedding,
                    temperature=temperatura,
                    repetition_penalty=3.0,
                    speed=factor_speed,
                    enable_text_splitting=False,
                )
                wav_list.append(np.array(out["wav"], dtype=np.float32))
                if idx_or < len(oraciones) - 1:
                    pausa_s = _pausa_oracion_segundos(oracion, pausa_base, factor_speed)
                    wav_list.append(np.zeros(int(24000 * pausa_s), dtype=np.float32))

            if len(wav_list) == 1:
                wav_arr = wav_list[0]
            else:
                wav_arr = np.concatenate(wav_list, axis=0)

            # Dinámica de energía acústica: modulación de amplitud según perfil emocional
            if abs(volumen_gain - 1.0) > 0.01:
                wav_arr = np.clip(wav_arr * volumen_gain, -1.0, 1.0)

            buf = io.BytesIO()
            sf.write(buf, wav_arr, 24000, format="WAV")
            audio_bytes = buf.getvalue()

        _programar_aparcado_xtts()
        return audio_bytes, elegida["id"]
    except Exception:
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp_path = tmp.name

        try:
            with _xtts_lock:
                _asegurar_xtts_en_cuda()
                idioma_global = detectar_idioma(texto_procesado)
                xtts.tts_to_file(
                    text=texto_procesado,
                    speaker_wav=ref_audio,
                    language=idioma_global,
                    file_path=tmp_path,
                    speed=factor_speed,
                    split_sentences=True,
                    temperature=temperatura,
                    repetition_penalty=3.0,
                )
                import torch
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()

            with open(tmp_path, "rb") as f:
                audio_bytes = f.read()
        finally:
            try:
                Path(tmp_path).unlink(missing_ok=True)
            except Exception:
                pass
            _programar_aparcado_xtts()

        return audio_bytes, elegida["id"]


_chatterbox_en_cuda: bool = False


def _mover_chatterbox(model: Any, device: str) -> None:
    """Mueve los submódulos de Chatterbox (t3, s3gen, ve, conds) entre CUDA y RAM."""
    for attr in ("t3", "s3gen", "ve"):
        sub = getattr(model, attr, None)
        if sub is not None and hasattr(sub, "to"):
            sub.to(device)
    conds = getattr(model, "conds", None)
    if conds is not None and hasattr(conds, "to"):
        conds.to(device)
    if hasattr(model, "device"):
        model.device = device


def _aparcar_chatterbox_en_ram() -> None:
    """Mueve Chatterbox a RAM (0 MB VRAM) al terminar de hablar para no ahogar juegos ni llama-server."""
    global _chatterbox_en_cuda
    if _chatterbox_model is None:
        _chatterbox_en_cuda = False
        return
    try:
        import torch

        if torch.cuda.is_available() and _chatterbox_en_cuda:
            _mover_chatterbox(_chatterbox_model, "cpu")
            _chatterbox_en_cuda = False
            torch.cuda.empty_cache()
    except Exception:
        pass


def liberar_vram() -> None:
    """Libera de inmediato toda la VRAM retenida por TTS (XTTS + Chatterbox) moviéndolos a RAM."""
    _aparcar_xtts_en_ram()
    with _chatterbox_lock:
        _aparcar_chatterbox_en_ram()


def _asegurar_chatterbox_en_cuda() -> str:
    """Debe llamarse bajo _chatterbox_lock; sube Chatterbox a CUDA solo mientras sintetiza."""
    global _chatterbox_en_cuda
    try:
        import torch

        if torch.cuda.is_available() and _chatterbox_model is not None:
            if not _chatterbox_en_cuda:
                _mover_chatterbox(_chatterbox_model, "cuda")
                _chatterbox_en_cuda = True
            return "cuda"
    except Exception:
        pass
    return "cpu"


def _obtener_modelo_chatterbox() -> Any:
    """Obtiene el singleton de ChatterboxMultilingualTTS (español/bilingüe) acelerado por GPU CUDA."""
    global _chatterbox_model, _chatterbox_en_cuda
    with _chatterbox_lock:
        if _chatterbox_model is None:
            _aplicar_parche_soundfile()
            import torch

            disp = "cuda" if torch.cuda.is_available() else "cpu"
            try:
                from chatterbox.mtl_tts import ChatterboxMultilingualTTS

                _chatterbox_model = ChatterboxMultilingualTTS.from_pretrained(device=disp)
            except Exception:
                from chatterbox.tts import ChatterboxTTS

                _chatterbox_model = ChatterboxTTS.from_pretrained(disp)
            _chatterbox_en_cuda = disp == "cuda"
        return _chatterbox_model


_MAPA_CFG_EMOCION: dict[str, float] = {
    "triste": 0.85,
    "tierna": 0.80,
    "pensativa": 0.78,
    "serena": 0.72,
    "orgullosa": 0.68,
    "curiosa": 0.64,
    "enojada": 0.58,
    "alegre": 0.56,
    "sorpresa": 0.54,
    "nerviosa": 0.52,
}


def _pausa_oracion_segundos(oracion: str, pausa_base: float, factor_velocidad: float = 1.0) -> float:
    """Calcula la pausa respiratoria real (en segundos) tras una oración según emoción y puntuación."""
    t = (oracion or "").strip()
    extra = 0.0
    if t.endswith("...") or t.endswith("…"):
        extra = 0.18
    elif t.endswith("?"):
        extra = 0.08
    elif t.endswith("!"):
        extra = 0.04
    vel = max(0.70, min(1.35, float(factor_velocidad or 1.0)))
    return round(max(0.10, min(0.90, (float(pausa_base) + extra) / vel)), 3)


def _parametros_velocidad_chatterbox(
    velocidad: int, exag_base: float = 0.50, emocion: str = "serena"
) -> tuple[float, float]:
    """Mapea ``tts_velocidad`` (-5..+5) y emoción a ``(cfg_weight, exaggeration)`` para Chatterbox.

    En Chatterbox, ``cfg_weight`` alto ralentiza y vuelve más pausado el ritmo,
    mientras que ``cfg_weight`` bajo lo acelera.
    """
    v = max(-5, min(5, int(velocidad)))
    cfg_base = _MAPA_CFG_EMOCION.get((emocion or "serena").lower(), 0.74)
    paso_cfg = 0.04 if v < 0 else 0.07
    cfg_weight = round(max(0.25, min(0.95, cfg_base - (v * paso_cfg))), 2)
    exaggeration = round(max(0.25, min(0.88, float(exag_base) + (v * 0.02))), 2)
    return cfg_weight, exaggeration


def _ajustar_ritmo_audio(wav_np: Any, sr: int, rate: float) -> Any:
    """Devuelve el audio limpio en float32 sin phase-vocoder (evita eco/tono metálico en voz)."""
    import numpy as np

    return np.asarray(wav_np, dtype=np.float32).reshape(-1)


def _suavizar_bordes_audio(arr: Any, sr: int, ms: float = 6.0) -> Any:
    """Aplica fade-in/out de unos milisegundos para evitar clics al unir oraciones con pausas."""
    import numpy as np

    n = int(sr * (ms / 1000.0))
    if n <= 1 or arr.size <= (2 * n):
        return arr
    out = arr.copy()
    rampa = np.linspace(0.0, 1.0, n, dtype=np.float32)
    out[:n] *= rampa
    out[-n:] *= rampa[::-1]
    return out


def _sintetizar_chatterbox(
    texto: str, voz_solicitada: str = "", velocidad: int = 0, emocion: str | None = None
) -> tuple[bytes, str]:
    """Sintetiza audio con Chatterbox Multilingual (es/en) con clonación de voz, pausas emocionales y control de ritmo."""
    vcs = voces_clonadas()
    if not vcs:
        raise ErrorTTS("No hay audios de referencia en app/voz/voces_personalizadas")

    elegida = vcs[0]
    for vc in vcs:
        if vc["id"].lower() == voz_solicitada.lower() or vc["nombre"].lower() == voz_solicitada.lower():
            elegida = vc
            break
    else:
        if voz_solicitada.lower() in ("atenea2.0", "atenea 2.0", "atenea2", "atenea 2"):
            for vc in vcs:
                if vc["id"].lower() in ("atenea2.0", "voicelab-atenea-voz2"):
                    elegida = vc
                    break
        else:
            for vc in sorted(vcs, key=lambda x: len(x["id"]), reverse=True):
                if vc["id"].lower() in voz_solicitada.lower() or vc["nombre"].lower() in voz_solicitada.lower():
                    elegida = vc
                    break

    ref_audio = elegida["archivo_wav"]
    perfil = obtener_perfil_emocional(emocion or texto)
    emo = perfil["emocion"]
    texto_expresivo = preprocesar_prosodia_expresiva(texto, backend="chatterbox", emocion=emocion)
    if not texto_expresivo:
        texto_expresivo = texto

    model = _obtener_modelo_chatterbox()
    mapa_exag = {
        "sorpresa": 0.80,
        "alegre": 0.78,
        "enojada": 0.76,
        "orgullosa": 0.72,
        "curiosa": 0.68,
        "nerviosa": 0.68,
        "tierna": 0.60,
        "serena": 0.50,
        "pensativa": 0.44,
        "triste": 0.38,
    }
    exag_base = mapa_exag.get(emo, float(perfil.get("energia", 0.48)))
    cfg_weight, exaggeration = _parametros_velocidad_chatterbox(velocidad, exag_base, emocion=emo)
    temperatura = float(perfil.get("temperatura", 0.70))
    vel_factor = max(0.75, min(1.25, _calcular_speed_factor(velocidad) * float(perfil.get("velocidad", 0.92))))
    pausa_base = float(perfil.get("pausa_sec", 0.28))
    volumen_gain = float(perfil.get("volumen_gain", 1.0))

    oraciones = dividir_en_oraciones(texto_expresivo, max_chars=200)
    if not oraciones:
        oraciones = [texto_expresivo]

    with _chatterbox_lock:
        import inspect
        import io
        import numpy as np
        import soundfile as sf
        import torch

        try:
            _asegurar_chatterbox_en_cuda()
            sig = inspect.signature(model.generate)
            sr = int(getattr(model, "sr", 24000) or 24000)
            segmentos: list[np.ndarray] = []

            def _sintetizar_una_clausula(texto_cl: str, kw: dict[str, Any]) -> np.ndarray:
                w = model.generate(texto_cl, **kw)
                w_np = w.squeeze().cpu().numpy() if hasattr(w, "squeeze") else w
                s = _ajustar_ritmo_audio(w_np, sr, vel_factor)
                return _suavizar_bordes_audio(s, sr, ms=6.0)

            for idx_or, oracion in enumerate(oraciones):
                idioma_or = detectar_idioma(oracion)
                lang_id = "en" if idioma_or == "en" else "es"
                kwargs_gen: dict[str, Any] = {
                    "audio_prompt_path": ref_audio,
                    "exaggeration": exaggeration,
                    "temperature": temperatura,
                    "repetition_penalty": 1.6,
                }
                if "language_id" in sig.parameters:
                    kwargs_gen["language_id"] = lang_id
                if "cfg_weight" in sig.parameters:
                    kwargs_gen["cfg_weight"] = cfg_weight

                seg = _sintetizar_una_clausula(oracion, kwargs_gen)

                # Guardia contra corte prematuro (early EOS) de Chatterbox:
                # AlignmentStreamAnalyzer fuerza EOS si detecta 2x repetición de un token de audio,
                # cortando frases a la mitad. Si la duración es anormalmente corta para los caracteres
                # de la oración, reintentamos con sampling ajustado y/o dividimos por pausas (, ;).
                chars_utiles = sum(1 for c in oracion if c.isalnum())
                dur_min_esperada = max(0.9, chars_utiles * 0.042) if chars_utiles >= 18 else 0.0
                if dur_min_esperada > 0.0 and (len(seg) / float(sr)) < dur_min_esperada:
                    mejor_seg = seg
                    kw_retry = dict(kwargs_gen)
                    kw_retry["repetition_penalty"] = 1.85
                    kw_retry["temperature"] = min(0.92, temperatura + 0.06)
                    try:
                        seg_r1 = _sintetizar_una_clausula(oracion, kw_retry)
                        if len(seg_r1) > len(mejor_seg):
                            mejor_seg = seg_r1
                    except Exception:
                        pass

                    if (len(mejor_seg) / float(sr)) < dur_min_esperada:
                        sub_partes = [
                            p.strip() for p in re.split(r"(?<=[,;:])\s+", oracion) if p.strip()
                        ]
                        if len(sub_partes) > 1:
                            try:
                                trozos: list[np.ndarray] = []
                                for idx_sp, sp in enumerate(sub_partes):
                                    trozos.append(_sintetizar_una_clausula(sp, kw_retry))
                                    if idx_sp < len(sub_partes) - 1:
                                        trozos.append(np.zeros(int(sr * 0.14), dtype=np.float32))
                                seg_split = np.concatenate(trozos, axis=0)
                                if len(seg_split) > len(mejor_seg):
                                    mejor_seg = seg_split
                            except Exception:
                                pass
                    seg = mejor_seg

                segmentos.append(seg)

                if idx_or < len(oraciones) - 1:
                    pausa_s = _pausa_oracion_segundos(oracion, pausa_base, vel_factor)
                    segmentos.append(np.zeros(int(sr * pausa_s), dtype=np.float32))

            wav_final = segmentos[0] if len(segmentos) == 1 else np.concatenate(segmentos, axis=0)
            if abs(volumen_gain - 1.0) > 0.01:
                wav_final = np.clip(wav_final * volumen_gain, -1.0, 1.0)

            buf = io.BytesIO()
            sf.write(buf, wav_final, sr, format="WAV")
            audio_bytes = buf.getvalue()
        finally:
            # Aparcar Chatterbox en RAM inmediatamente tras hablar para liberar ~2.5 GB VRAM
            # y que llama-server (Qwen4) nunca caiga a 5 t/s por falta de VRAM.
            _aparcar_chatterbox_en_ram()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

    return audio_bytes, elegida["id"]


def _sintetizar_clonada(
    texto: str, voz_solicitada: str = "", velocidad: int = 0, emocion: str | None = None
) -> tuple[bytes, str]:
    """Sintetiza voz clonada: prioriza Chatterbox Multilingual (es) fuera de Modo Juego, con respaldo XTTS-v2/F5."""
    en_juego = False
    try:
        from core import perfiles_qwen

        en_juego = bool(perfiles_qwen.es_modo_juego())
    except Exception:
        en_juego = False

    # 1. Priorizar Chatterbox Multilingual (mucho más expresivo y soporta [laugh]/[chuckle]/[sigh])
    # salvo en Modo Juego (donde XTTS-v2 usa menos VRAM) a menos que pidan 'chatterbox' explícito.
    if (not en_juego) or ("chatterbox" in (voz_solicitada or "").lower()):
        try:
            return _sintetizar_chatterbox(texto, voz_solicitada, velocidad=velocidad, emocion=emocion)
        except Exception:
            pass

    # 2. Respaldo XTTS-v2 nativo bilingüe
    try:
        return _sintetizar_xtts(texto, voz_solicitada, velocidad=velocidad, emocion=emocion)
    except Exception as exc_xtts:
        # 3. Fallback a F5-TTS si XTTS no está disponible
        try:
            return _sintetizar_f5_tts_cpu(texto, voz_solicitada, velocidad=velocidad, emocion=emocion)
        except Exception as exc_f5:
            raise ErrorTTS(f"Error sintetizando voz clonada (XTTS: {exc_xtts}, F5: {exc_f5})") from exc_xtts


def _obtener_modelo_f5() -> Any:
    """Obtiene el singleton de F5TTS instanciado con aceleración GPU (o CPU de respaldo)."""
    global _f5_model
    with _f5_lock:
        if _f5_model is None:
            _aplicar_parche_soundfile()
            import torch
            from f5_tts.api import F5TTS

            disp = "cuda" if torch.cuda.is_available() else "cpu"
            _f5_model = F5TTS(device=disp)
        return _f5_model


def _sintetizar_f5_tts_cpu(
    texto: str, voz_solicitada: str = "", velocidad: int = 0, emocion: str | None = None
) -> tuple[bytes, str]:
    """Sintetiza audio con F5-TTS ultra-rápido en GPU CUDA (~2s) o CPU modulando velocidad según perfil emocional."""
    vcs = voces_clonadas()
    if not vcs:
        raise ErrorTTS("No hay audios de referencia en app/voz/voces_personalizadas")

    elegida = vcs[0]
    # 1. Coincidencia exacta primero (ej: "VoiceLab-Atenea-Voz2")
    for vc in vcs:
        if vc["id"].lower() == voz_solicitada.lower() or vc["nombre"].lower() == voz_solicitada.lower():
            elegida = vc
            break
    else:
        # 2. Coincidencia por subcadena ordenada de más específica/larga a más corta
        for vc in sorted(vcs, key=lambda x: len(x["id"]), reverse=True):
            if vc["id"].lower() in voz_solicitada.lower() or vc["nombre"].lower() in voz_solicitada.lower():
                elegida = vc
                break

    ref_audio = elegida["archivo_wav"]
    ref_text = elegida.get("ref_text") or "Bienvenido a VoiceLab. Escribe cualquier texto aquí y conviértelo en voz natural y realista."
    perfil = obtener_perfil_emocional(emocion or texto)
    factor_speed = _calcular_speed_factor(velocidad) * perfil.get("velocidad", 1.0)

    try:
        f5 = _obtener_modelo_f5()
    except Exception as exc:
        raise ErrorTTS(f"No se pudo cargar el modelo F5-TTS: {exc}") from exc

    import torch

    es_cuda = torch.cuda.is_available() and getattr(f5, "device", "cpu") == "cuda"
    pasos = 10 if es_cuda else 8

    with _f5_lock:
        wav, sr, _ = f5.infer(
            ref_file=ref_audio,
            ref_text=ref_text,
            gen_text=texto,
            nfe_step=pasos,
            speed=factor_speed,
        )
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    import soundfile as sf

    buf = io.BytesIO()
    sf.write(buf, wav, sr, format="WAV")
    return buf.getvalue(), elegida["id"]


def _ps_command(texto: str, voz_nombre: str, velocidad: int) -> str:
    def lit(valor: str) -> str:
        return "'" + valor.replace("'", "''") + "'"

    vel = max(-10, min(10, int(velocidad)))
    vol = int(round(factor_volumen_voz() * 100))
    elegir = ""
    if voz_nombre.strip():
        elegir = f"$s.SelectVoice({lit(voz_nombre.strip())}); "
    return (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.Rate = {vel}; "
        f"$s.Volume = {vol}; "
        f"{elegir}"
        f"$s.Speak({lit(texto)});"
    )


def disponible() -> bool:
    if _tiene("edge_tts"):
        return True
    if sys.platform != "win32":
        return False
    try:
        cp = subprocess.run(  # nosec B603 B607
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", "Add-Type -AssemblyName System.Speech; 'ok'"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return cp.returncode == 0 and "ok" in (cp.stdout or "")
    except Exception:
        return False


def voces() -> list[str]:
    resultado: list[str] = []
    # 1. Voces clonadas locales (100% CPU / RAM)
    try:
        for vc in voces_clonadas():
            resultado.append(vc["nombre"])
    except Exception:
        pass
    # 2. Voces neuronales Edge-TTS
    resultado.extend([v["nombre"] for v in VOCES_NEURALES])
    # 3. Voces SAPI Windows
    if sys.platform == "win32":
        try:
            script = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                "$s.GetInstalledVoices() | ForEach-Object { $_.VoiceInfo.Name }"
            )
            cp = subprocess.run(  # nosec B603 B607
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if cp.returncode == 0:
                sapi_voces = [linea.strip() + " (SAPI Windows)" for linea in (cp.stdout or "").splitlines() if linea.strip()]
                resultado.extend(sapi_voces)
        except Exception:
            pass
    return resultado


_ULTIMOS_WORD_BOUNDARIES: list[tuple[float, float, str]] = []


async def _sintetizar_edge_tts_async(
    texto: str,
    voz_id: str,
    rate_str: str = "+0%",
    pitch_str: str = "+0Hz",
    volume_str: str = "+0%",
) -> bytes:
    global _ULTIMOS_WORD_BOUNDARIES
    import edge_tts

    try:
        communicate = edge_tts.Communicate(
            texto,
            voz_id,
            rate=rate_str,
            pitch=pitch_str,
            volume=volume_str,
            boundary="WordBoundary",
        )
    except TypeError:
        communicate = edge_tts.Communicate(
            texto,
            voz_id,
            rate=rate_str,
            pitch=pitch_str,
            volume=volume_str,
        )
    chunks: list[bytes] = []
    boundaries: list[tuple[float, float, str]] = []
    async for chunk in communicate.stream():
        ctype = chunk.get("type")
        if ctype == "audio":
            chunks.append(chunk["data"])
        elif ctype == "WordBoundary":
            off_s = float(chunk.get("offset", 0)) / 10_000_000.0
            dur_s = float(chunk.get("duration", 0)) / 10_000_000.0
            wtxt = str(chunk.get("text") or "").strip()
            if wtxt and dur_s > 0.0:
                boundaries.append((off_s, dur_s, wtxt))
    _ULTIMOS_WORD_BOUNDARIES = boundaries
    return b"".join(chunks)


def _sintetizar_edge_tts(
    texto: str,
    voz_id: str,
    velocidad: int = 0,
    emocion: str | None = None,
) -> bytes:
    perfil = obtener_perfil_emocional(emocion or texto)
    vel_int = max(-10, min(10, int(velocidad)))
    vel_factor = float(perfil.get("velocidad", 1.0))
    rate_pct = int((vel_factor - 1.0) * 100) + (vel_int * 8)
    rate_str = f"{rate_pct:+d}%"

    pitch_str = str(perfil.get("pitch_hz", "+0Hz"))
    energia = float(perfil.get("energia", 0.55))
    vol_pct = int((energia - 0.55) * 40)
    volume_str = f"{vol_pct:+d}%"

    texto_procesado = preprocesar_prosodia_expresiva(texto, backend="edge_tts", emocion=emocion)
    if not texto_procesado:
        texto_procesado = texto

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(
                lambda: asyncio.run(
                    _sintetizar_edge_tts_async(
                        texto_procesado,
                        voz_id,
                        rate_str=rate_str,
                        pitch_str=pitch_str,
                        volume_str=volume_str,
                    )
                )
            ).result(timeout=20)
    return asyncio.run(
        _sintetizar_edge_tts_async(
            texto_procesado,
            voz_id,
            rate_str=rate_str,
            pitch_str=pitch_str,
            volume_str=volume_str,
        )
    )


_cola_audio_local: queue.Queue[bytes | None] = queue.Queue()
_hilo_reproductor_local: threading.Thread | None = None
_lock_reproductor = threading.Lock()
_evento_detener_audio = threading.Event()
_reproduciendo_ahora = threading.Event()


def esta_reproduciendo() -> bool:
    """Indica si actualmente hay audio reproduciéndose localmente o en cola."""
    return _reproduciendo_ahora.is_set() or not _cola_audio_local.empty()


def factor_volumen_voz(voz: dict[str, Any] | None = None) -> float:
    """Factor 0.0-1.0 de ``[voz].tts_volumen`` (única fuente de verdad)."""
    try:
        cfg = dict(voz) if voz is not None else {}
        if "tts_volumen" not in cfg:
            from core import config_panel

            cfg.update(config_panel.leer_voz())
        pct = int(cfg.get("tts_volumen", 100))
    except Exception:
        return 1.0
    return max(0.0, min(1.0, pct / 100.0))


def atenuar_wav(datos: bytes, factor: float) -> bytes:
    """Devuelve el WAV atenuado; si no se puede leer, devuelve el original."""
    if not datos or factor >= 0.999:
        return datos
    try:
        import soundfile as sf

        muestra, sr = sf.read(io.BytesIO(datos))
        muestra = (muestra * factor).astype(muestra.dtype)
        buf = io.BytesIO()
        sf.write(buf, muestra, sr, format="WAV")
        return buf.getvalue()
    except Exception:
        return datos


def aplicar_volumen_wav(audio_b64: str, voz: dict[str, Any] | None = None) -> str:
    """Atenúa la copia que la API entrega al overlay, al chat y al panel.

    Escalar aquí, en el único punto de síntesis, evita que cada reproductor
    tenga que leer la configuración por su cuenta (y que unos bajen y otros no).
    """
    if not audio_b64:
        return audio_b64
    factor = factor_volumen_voz(voz)
    if factor >= 0.999:
        return audio_b64
    try:
        wav = atenuar_wav(base64.b64decode(audio_b64), factor)
        return base64.b64encode(wav).decode("ascii")
    except Exception:
        return audio_b64


_volumen_vivo_pct: int | None = None
_volumen_vivo_mtime: int = 0
_volumen_vivo_ultimo_check: float = 0.0
_playback_gen: int = 0
_playback_lock = threading.Lock()


def _ruta_volumen_vivo() -> Path:
    import os

    base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Atenea"
    return base / "voz_volumen_vivo.txt"


def fijar_volumen_vivo(vol_pct: int) -> int:
    """Actualiza el volumen de voz en vivo (0..100) en memoria y entre procesos (<50 ms)."""
    global _volumen_vivo_pct, _volumen_vivo_mtime
    val = max(0, min(100, int(vol_pct)))
    _volumen_vivo_pct = val
    try:
        ruta = _ruta_volumen_vivo()
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(str(val), encoding="utf-8")
        _volumen_vivo_mtime = ruta.stat().st_mtime_ns
    except Exception:
        pass
    return val


def obtener_factor_volumen_vivo() -> float:
    """Devuelve el factor 0.0..1.0 en vivo (sincronizado entre overlay, chat y servidor)."""
    global _volumen_vivo_pct, _volumen_vivo_mtime, _volumen_vivo_ultimo_check
    ahora = time.monotonic()
    if ahora - _volumen_vivo_ultimo_check >= 0.04:
        _volumen_vivo_ultimo_check = ahora
        try:
            ruta = _ruta_volumen_vivo()
            if ruta.is_file():
                mt = ruta.stat().st_mtime_ns
                if mt != _volumen_vivo_mtime:
                    _volumen_vivo_mtime = mt
                    txt = ruta.read_text(encoding="utf-8").strip()
                    if txt:
                        _volumen_vivo_pct = max(0, min(100, int(txt)))
        except Exception:
            pass
    if _volumen_vivo_pct is not None:
        return max(0.0, min(1.0, _volumen_vivo_pct / 100.0))
    return factor_volumen_voz()


def reproducir_pcm_en_vivo(
    data: Any,
    sr: int,
    *,
    device: Any = None,
    evento_detener: threading.Event | None = None,
    factor_preaplicado: float = 1.0,
    bloqueante: bool = True,
) -> bool:
    """Reproduce audio PCM con callback PortAudio aplicando el volumen de Atenea EN VIVO sin clics."""
    global _playback_gen
    import numpy as np
    import sounddevice as sd

    arr = np.asarray(data, dtype=np.float32)
    if arr.ndim == 1:
        arr = arr[:, None]
    elif arr.ndim > 2:
        arr = arr.reshape(-1, 1)
    canales = int(arr.shape[1]) if arr.size else 1
    total = int(arr.shape[0])
    if total == 0:
        return True

    with _playback_lock:
        _playback_gen += 1
        mi_gen = _playback_gen

    base = max(0.05, float(factor_preaplicado or 1.0))

    def _reproducir_en_dispositivo(dev_objetivo: Any) -> bool:
        pos = [0]
        gain_prev = [min(4.0, obtener_factor_volumen_vivo() / base)]
        terminado = threading.Event()

        def _cb(outdata: Any, frames: int, _time_info: Any, _status: Any) -> None:
            if _playback_gen != mi_gen or (evento_detener is not None and evento_detener.is_set()):
                outdata.fill(0)
                terminado.set()
                raise sd.CallbackStop()
            inicio = pos[0]
            restantes = total - inicio
            if restantes <= 0:
                outdata.fill(0)
                terminado.set()
                raise sd.CallbackStop()
            n = min(frames, restantes)
            trozo = arr[inicio : inicio + n]
            gain_obj = min(4.0, obtener_factor_volumen_vivo() / base)
            gp = gain_prev[0]
            if abs(gain_obj - gp) > 0.002:
                rampa = np.linspace(gp, gain_obj, n, dtype=np.float32)[:, None]
                procesado = np.clip(trozo * rampa, -1.0, 1.0)
            elif abs(gain_obj - 1.0) > 0.002:
                procesado = np.clip(trozo * gain_obj, -1.0, 1.0)
            else:
                procesado = trozo
            gain_prev[0] = gain_obj
            outdata[:n] = procesado
            if n < frames:
                outdata[n:].fill(0)
                pos[0] = total
                terminado.set()
                raise sd.CallbackStop()
            pos[0] = inicio + n

        with sd.OutputStream(
            samplerate=int(sr),
            channels=canales,
            dtype="float32",
            device=dev_objetivo,
            callback=_cb,
        ):
            while not terminado.is_set():
                if _playback_gen != mi_gen or (evento_detener is not None and evento_detener.is_set()):
                    break
                terminado.wait(timeout=0.05)
        return True

    def _correr() -> bool:
        candidatos = [device, None] if device is not None else [None]
        for dev in candidatos:
            try:
                if _reproducir_en_dispositivo(dev):
                    return True
            except Exception:
                continue
        # Respaldo final con sd.play para nunca quedarse sin sonido
        try:
            gain = min(4.0, obtener_factor_volumen_vivo() / base)
            sd.play(np.clip(arr * gain, -1.0, 1.0), int(sr), device=None)
            return True
        except Exception:
            return False

    if bloqueante:
        return _correr()
    threading.Thread(target=_correr, daemon=True, name="atenea-audio-vivo").start()
    return True


def _reproducir_un_buffer(datos: bytes) -> bool:
    if not datos or _evento_detener_audio.is_set():
        return False

    # Definido fuera del try: los respaldos pygame/winsound también lo necesitan
    # aunque falle sounddevice o la lectura de la configuración.
    factor_vol = obtener_factor_volumen_vivo()

    # 1. Prioridad: sounddevice en streaming de 25 ms con volumen EN VIVO
    try:
        import soundfile as sf

        from app.desktop_app import resolver_dispositivo_audio
        from core import config_panel

        voz = config_panel.leer_voz()
        dev_out = str(voz.get("dispositivo_salida", "") or "").strip()
        dev_idx = resolver_dispositivo_audio(dev_out, es_entrada=False) if dev_out else None

        data, sr = sf.read(io.BytesIO(datos))
        if reproducir_pcm_en_vivo(
            data,
            sr,
            device=dev_idx,
            evento_detener=_evento_detener_audio,
            factor_preaplicado=1.0,
            bloqueante=True,
        ):
            return True
    except Exception:
        pass

    # 2. Respaldo nativo de Windows para WAV (winsound)
    if sys.platform == "win32" and datos.startswith(b"RIFF"):
        try:
            import winsound

            if _evento_detener_audio.is_set():
                return False
            winsound.PlaySound(
                atenuar_wav(datos, factor_vol),
                winsound.SND_MEMORY | winsound.SND_NODEFAULT,
            )
            return True
        except Exception:
            pass

    # 3. Respaldo pygame mixer
    try:
        import pygame

        if _evento_detener_audio.is_set():
            return False
        if not pygame.mixer.get_init():
            pygame.mixer.init()
        try:
            pygame.mixer.music.set_volume(max(0.0, min(1.0, factor_vol)))
        except Exception:
            pass
        pygame.mixer.music.load(io.BytesIO(datos))
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy():
            if _evento_detener_audio.is_set():
                pygame.mixer.music.stop()
                return True
            time.sleep(0.04)
        return True
    except Exception:
        return False


_LIPSYNC_LOCK = threading.Lock()
_LIPSYNC_INICIO: float = 0.0
_LIPSYNC_ENVELOPE: list[float] = []
_LIPSYNC_VISEMES: list[str] = []
_LIPSYNC_FPS: float = 30.0

_MAPA_VOCAL_VISEMA: dict[str, str] = {
    "a": "aa", "á": "aa", "à": "aa", "ä": "aa",
    "e": "ee", "é": "ee", "è": "ee", "ë": "ee",
    "i": "ih", "í": "ih", "ì": "ih", "ï": "ih", "y": "ih",
    "o": "oh", "ó": "oh", "ò": "oh", "ö": "oh",
    "u": "ou", "ú": "ou", "ù": "ou", "ü": "ou",
}


def _texto_a_visemas(texto: str) -> list[tuple[str, float]]:
    """Convierte texto en español a secuencia de ``(visema, peso_duracion)``.

    Usa vocales reales (``aa``, ``ee``, ``ih``, ``oh``, ``ou``), cierres labiales
    en ``m/p/b`` (``cl`` -> mouthClose 0.8), fricativas ``f/v`` (``fv`` -> mouthSmall 0.4),
    consonantes suaves (``cons``) y pausas reales en espacios y puntuación (``sil``).
    """
    t = re.sub(r"\[[^\]]*\]", " ", str(texto or "")).lower().strip()
    if not t:
        return []
    seq: list[tuple[str, float]] = []
    for ch in t:
        if ch in _MAPA_VOCAL_VISEMA:
            seq.append((_MAPA_VOCAL_VISEMA[ch], 2.2))
        elif ch in ("m", "p", "b"):
            seq.append(("cl", 0.75))
        elif ch in ("f", "v"):
            seq.append(("fv", 0.75))
        elif ch in (".", "!", "?", ";", "\n"):
            seq.append(("sil", 3.6))
        elif ch in (",", ":", "—", "-"):
            seq.append(("sil", 2.0))
        elif ch == " ":
            if seq and seq[-1][0] != "sil":
                seq.append(("sil", 0.55))
        elif ch.isalpha():
            seq.append(("cons", 0.45))
    return seq


def _expandir_visemas(seq: list[tuple[str, float]], n_frames: int) -> list[str]:
    """Expande una secuencia ponderada de visemas exactamente a ``n_frames`` cuadros."""
    if n_frames <= 0:
        return []
    if not seq:
        ciclo = ("aa", "ee", "oh", "ih", "ou")
        return [ciclo[(i // 4) % len(ciclo)] for i in range(n_frames)]
    total = sum(w for _, w in seq) or 1.0
    out: list[str] = []
    acc = 0.0
    idx = 0
    for f in range(n_frames):
        pos = (f + 0.5) / n_frames * total
        while idx < len(seq) - 1 and acc + seq[idx][1] < pos:
            acc += seq[idx][1]
            idx += 1
        out.append(seq[idx][0])
    return out


def _registrar_envolvente_boca(
    datos: bytes,
    texto: str = "",
    retardo_s: float = 0.0,
    word_boundaries: list[tuple[float, float, str]] | None = None,
) -> None:
    """Extrae envolvente RMS + visemas reales en español a 30 FPS sincronizados palabra por palabra."""
    global _LIPSYNC_INICIO, _LIPSYNC_ENVELOPE, _LIPSYNC_VISEMES
    if not datos or len(datos) < 64:
        return
    try:
        import io
        import math
        import wave
        import numpy as np

        vis_seq = _texto_a_visemas(texto)

        if datos[:4] != b"RIFF":
            # MP3 (Edge-TTS): usar tiempos exactos WordBoundary si están disponibles!
            wb = word_boundaries if word_boundaries is not None else list(_ULTIMOS_WORD_BOUNDARIES)
            if wb:
                dur = max(0.65, max(off + d for off, d, _ in wb) + 0.15)
                n_frames = max(12, int(dur * _LIPSYNC_FPS))
                env = [0.0] * n_frames
                vis = ["sil"] * n_frames
                for off_s, dur_s, wtxt in wb:
                    f0 = max(0, int(off_s * _LIPSYNC_FPS))
                    f1 = min(n_frames, max(f0 + 1, int((off_s + dur_s) * _LIPSYNC_FPS)))
                    w_vis = _texto_a_visemas(wtxt)
                    w_exp = _expandir_visemas(w_vis, f1 - f0)
                    for k, fi in enumerate(range(f0, f1)):
                        v = w_exp[k]
                        vis[fi] = v
                        # Envolvente natural de sílaba dentro de la palabra exacta
                        prog = (k + 0.5) / max(1, (f1 - f0))
                        arch = math.sin(prog * math.pi) ** 0.45
                        if v == "sil":
                            env[fi] = 0.0
                        elif v == "cl":
                            env[fi] = 0.08
                        elif v == "fv":
                            env[fi] = round(0.45 * arch, 3)
                        else:
                            base = {"aa": 0.92, "oh": 0.82, "ee": 0.74, "ou": 0.68, "ih": 0.62}.get(v, 0.52)
                            env[fi] = round(max(0.0, min(1.0, base * arch)), 3)
                with _LIPSYNC_LOCK:
                    _LIPSYNC_ENVELOPE = env
                    _LIPSYNC_VISEMES = vis
                    _LIPSYNC_INICIO = time.monotonic() + max(0.0, float(retardo_s))
                return

            # Fallback MP3 sin WordBoundary: duración estimada + visemas del texto
            dur = max(0.65, min(45.0, len(datos) / 6000.0))
            n_frames = max(10, int(dur * _LIPSYNC_FPS))
            vis = _expandir_visemas(vis_seq, n_frames)
            env = []
            for i in range(n_frames):
                t = i / _LIPSYNC_FPS
                v = vis[i]
                fade = min(1.0, (n_frames - i) / 4.0)
                if v == "sil":
                    env.append(0.0)
                elif v == "cl":
                    env.append(0.06)
                else:
                    base = {"aa": 0.86, "oh": 0.78, "ee": 0.68, "ou": 0.64, "ih": 0.56}.get(v, 0.7)
                    mod = 0.82 + 0.18 * math.sin(t * 16.0 + i * 0.15)
                    env.append(round(max(0.0, min(1.0, base * mod * fade)), 3))
            with _LIPSYNC_LOCK:
                _LIPSYNC_ENVELOPE = env
                _LIPSYNC_VISEMES = vis
                _LIPSYNC_INICIO = time.monotonic() + max(0.0, float(retardo_s))
            return

        with wave.open(io.BytesIO(datos), "rb") as wf:
            nch = wf.getnchannels() or 1
            sw = wf.getsampwidth()
            sr = wf.getframerate() or 24000
            raw = wf.readframes(wf.getnframes())
        if sw == 2:
            arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        elif sw == 4:
            arr = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
        else:
            return
        if nch > 1:
            arr = arr.reshape(-1, nch).mean(axis=1)
        paso = max(1, int(sr / _LIPSYNC_FPS))
        n_frames = len(arr) // paso
        if n_frames <= 0:
            return
        bloques = arr[: n_frames * paso].reshape(n_frames, paso)
        rms = np.sqrt(np.mean(bloques * bloques, axis=1))
        # Tasa de cruces por cero (ZCR) para detectar fricativas reales (s, f, ch) en el audio
        zcr = np.mean(np.abs(np.diff(np.signbit(bloques), axis=1)), axis=1)
        pico = float(np.percentile(rms, 95)) if len(rms) > 4 else float(np.max(rms))
        escala = max(0.03, pico)
        umbral_sil = max(0.015, pico * 0.09)
        norm = np.where(rms < umbral_sil, 0.0, np.clip((rms / escala) ** 0.68, 0.0, 1.0))
        env = [round(float(v), 3) for v in norm]

        # Alinear visemas hablados sobre los frames activos del WAV + refinar fricativas/cierres reales
        vis_activos = [(v, w) for v, w in vis_seq if v != "sil"]
        indices_activos = [i for i, amp in enumerate(env) if amp > 0.03]
        vis = ["sil"] * n_frames
        if indices_activos:
            vis_mapeados = _expandir_visemas(vis_activos, len(indices_activos))
            for k, frame_i in enumerate(indices_activos):
                v_code = vis_mapeados[k]
                # Si el audio tiene fricativa aguda real (ZCR alto con energía moderada), marcar 'fv'
                if zcr[frame_i] > 0.19 and env[frame_i] < 0.55 and v_code not in ("aa", "oh"):
                    v_code = "fv"
                vis[frame_i] = v_code
                if v_code == "cl":
                    env[frame_i] = round(env[frame_i] * 0.16, 3)

        with _LIPSYNC_LOCK:
            _LIPSYNC_ENVELOPE = env
            _LIPSYNC_VISEMES = vis
            _LIPSYNC_INICIO = time.monotonic() + max(0.0, float(retardo_s))
    except Exception:
        pass


def _limpiar_envolvente_boca() -> None:
    global _LIPSYNC_INICIO, _LIPSYNC_ENVELOPE, _LIPSYNC_VISEMES
    with _LIPSYNC_LOCK:
        _LIPSYNC_ENVELOPE = []
        _LIPSYNC_VISEMES = []
        _LIPSYNC_INICIO = 0.0


def obtener_estado_boca_actual() -> tuple[float, bool, str]:
    """Devuelve ``(nivel_boca 0..1, hablando_ahora, visema)`` sincronizado al audio TTS actual."""
    with _LIPSYNC_LOCK:
        env = _LIPSYNC_ENVELOPE
        vis = _LIPSYNC_VISEMES
        ini = _LIPSYNC_INICIO
    if not env or ini <= 0.0:
        return 0.0, bool(_reproduciendo_ahora.is_set()), "sil"
    ahora = time.monotonic()
    if ahora < ini:
        return 0.0, True, "sil"
    idx = int((ahora - ini) * _LIPSYNC_FPS)
    if 0 <= idx < len(env):
        v = vis[idx] if idx < len(vis) else "aa"
        return float(env[idx]), True, v
    if idx >= len(env):
        _limpiar_envolvente_boca()
    return 0.0, bool(_reproduciendo_ahora.is_set()), "sil"


def obtener_nivel_boca_actual() -> tuple[float, bool]:
    """Devuelve ``(nivel_boca 0..1, hablando_ahora)`` sincronizado al audio TTS actual."""
    nivel, hablando, _ = obtener_estado_boca_actual()
    return nivel, hablando


def _bucle_reproductor_local() -> None:
    while True:
        try:
            item = _cola_audio_local.get()
            if item is None:
                _cola_audio_local.task_done()
                break
            if _evento_detener_audio.is_set():
                _cola_audio_local.task_done()
                continue
            if isinstance(item, tuple):
                datos_audio, texto_audio = item[0], str(item[1] or "")
            else:
                datos_audio, texto_audio = item, ""
            _reproduciendo_ahora.set()
            _registrar_envolvente_boca(datos_audio, texto=texto_audio)
            try:
                _reproducir_un_buffer(datos_audio)
            finally:
                _limpiar_envolvente_boca()
                _reproduciendo_ahora.clear()
                _cola_audio_local.task_done()
        except Exception:
            _limpiar_envolvente_boca()
            _reproduciendo_ahora.clear()


def _asegurar_worker_reproduccion() -> None:
    global _hilo_reproductor_local
    with _lock_reproductor:
        if _hilo_reproductor_local is None or not _hilo_reproductor_local.is_alive():
            _hilo_reproductor_local = threading.Thread(
                target=_bucle_reproductor_local,
                daemon=True,
                name="atenea-audio-local-worker",
            )
            _hilo_reproductor_local.start()


def reproducir_audio_local(datos: bytes, texto: str = "") -> bool:
    """Reproduce bytes de audio (WAV o MP3) localmente de forma secuencial y sin latencia."""
    if not datos:
        return False
    _asegurar_worker_reproduccion()
    _evento_detener_audio.clear()
    _cola_audio_local.put((datos, texto))
    return True


def detener_audio() -> None:
    """Detiene cualquier reproducción de audio local en curso y vacía la cola."""
    global _playback_gen
    with _playback_lock:
        _playback_gen += 1
    _evento_detener_audio.set()
    _limpiar_envolvente_boca()
    _reproduciendo_ahora.clear()
    try:
        while not _cola_audio_local.empty():
            try:
                _cola_audio_local.get_nowait()
                _cola_audio_local.task_done()
            except Exception:
                break
    except Exception:
        pass

    try:
        import sounddevice as sd

        sd.stop()
    except Exception:
        pass

    if sys.platform == "win32":
        try:
            import winsound

            winsound.PlaySound(None, 0)
        except Exception:
            pass

    try:
        import pygame

        if pygame.mixer.get_init():
            pygame.mixer.stop()
            pygame.mixer.music.stop()
    except Exception:
        pass


def _hablar_sapi(texto: str, voz_nombre: str = "", velocidad: int = 0) -> dict[str, Any]:
    if sys.platform != "win32":
        raise ErrorTTS("TTS SAPI requiere Windows")
    nombre_limpio = voz_nombre.replace("(SAPI Windows)", "").strip()
    comando = _ps_command(texto, nombre_limpio, velocidad)
    encoded = base64.b64encode(comando.encode("utf-16-le")).decode("ascii")
    try:
        cp = subprocess.run(  # nosec B603 B607
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-EncodedCommand",
                encoded,
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    except Exception as exc:
        raise ErrorTTS(f"no se pudo ejecutar TTS local: {exc}") from exc
    if cp.returncode != 0:
        detalle = (cp.stderr or cp.stdout or "").strip()[:300]
        raise ErrorTTS(detalle or "fallo en síntesis de voz local")
    return {"backend": "sapi", "caracteres": len(texto)}


def hablar(
    texto: str,
    voz_nombre: str = "",
    velocidad: int = 0,
    reproducir_local: bool = False,
    emocion: str | None = None,
) -> dict[str, Any]:
    """Sintetiza texto a voz modulando prosodia, tono, velocidad y energía según el perfil emocional.

    Soporta:
    1. Voces clonadas en local (100% CPU / RAM o GPU) con XTTS-v2 / Chatterbox / F5-TTS.
    2. Voces neuronales naturales vía edge-tts (es-MX-DaliaNeural, etc.).
    3. Fallback a voces locales SAPI de Windows.
    """
    if not isinstance(texto, str) or not texto.strip():
        raise ErrorTTS("texto vacio")
    # Limpieza fonética profunda: remueve emojis y normaliza iniciales/risas para que el TTS nunca distorsione
    # Tope alto; en streaming se sintetiza por oración: 2000 caracteres recortaban
    # respuestas completas de voz. El panel divide en oraciones antes de llegar aquí.
    limpio = limpiar_texto_para_tts(texto)[:4000]
    if not limpio:
        return {"ok": True, "caracteres": 0, "mensaje": "texto vacio tras limpieza"}

    # Resolver emoción y perfil de prosodia
    perfil = obtener_perfil_emocional(emocion or texto)
    emo_nombre = perfil["emocion"]

    # Resolver voz a usar
    voz_solicitada = (voz_nombre or "").strip()

    # 1. Caso: Voz personalizada atenea2.0 o VoiceLab local con XTTS-v2 nativo bilingüe (o fallback F5-TTS)
    es_clonada = (
        voz_solicitada.lower() in ("atenea2.0", "atenea 2.0", "atenea2", "atenea 2", "voicelab-atenea-2.0")
        or "atenea2" in voz_solicitada.lower()
        or "atenea 2" in voz_solicitada.lower()
        or voz_solicitada.startswith("VoiceLab-")
        or "VoiceLab" in voz_solicitada
        or "voicelab" in voz_solicitada.lower()
        or voz_solicitada.startswith("Clonada-")
        or "Clonada" in voz_solicitada
        or "clonada" in voz_solicitada.lower()
    )
    if es_clonada:
        try:
            try:
                audio_bytes, voz_id = _sintetizar_clonada(limpio, voz_solicitada, velocidad=velocidad, emocion=emocion)
            except TypeError:
                audio_bytes, voz_id = _sintetizar_clonada(limpio, voz_solicitada)
            audio_b64 = base64.b64encode(audio_bytes).decode("ascii")

            if reproducir_local:
                reproducir_audio_local(audio_bytes, texto=limpio)
            else:
                _registrar_envolvente_boca(audio_bytes, texto=limpio, retardo_s=0.08)

            backend_usado = "chatterbox_turbo" if "chatterbox" in voz_solicitada.lower() else "xtts_v2"
            return {
                "ok": True,
                "backend": backend_usado,
                "voz": voz_id,
                "caracteres": len(limpio),
                "audio_b64": audio_b64,
                "formato": "wav",
                "emocion": emo_nombre,
                "prosodia": {
                    "velocidad": perfil.get("velocidad", 1.0),
                    "pitch": perfil.get("pitch", 0),
                    "energia": perfil.get("energia", 0.55),
                },
            }
        except Exception as exc:
            # Si no hay edge-tts disponible, fallar con error descriptivo
            if not _tiene("edge_tts"):
                raise ErrorTTS(f"Error sintetizando voz clonada: {exc}") from exc
            # Fallback a voz neuronal si ocurre algún error imprevisto

    # 2. Caso: Edge-TTS neuronal o SAPI
    es_sapi_explicito = "SAPI" in voz_solicitada or (
        voz_solicitada and not any(voz_solicitada.startswith(v["id"]) for v in VOCES_NEURALES) and not voz_solicitada.startswith("es-")
    )

    if not es_sapi_explicito and _tiene("edge_tts"):
        voz_id = VOZ_PREDETERMINADA
        encontrada = False
        for v in VOCES_NEURALES:
            if v["id"] in voz_solicitada or voz_solicitada.startswith(v["id"]):
                voz_id = v["id"]
                encontrada = True
                break
        if not encontrada and voz_solicitada.startswith("es-"):
            voz_id = voz_solicitada.split()[0]

        try:
            audio_bytes = _sintetizar_edge_tts(limpio, voz_id, velocidad=velocidad, emocion=emocion)
            audio_b64 = base64.b64encode(audio_bytes).decode("ascii")

            if reproducir_local:
                reproducir_audio_local(audio_bytes, texto=limpio)
            else:
                _registrar_envolvente_boca(audio_bytes, texto=limpio, retardo_s=0.08)

            return {
                "ok": True,
                "backend": "edge_tts",
                "voz": voz_id,
                "caracteres": len(limpio),
                "audio_b64": audio_b64,
                "formato": "mp3",
                "emocion": emo_nombre,
                "prosodia": {
                    "velocidad": perfil.get("velocidad", 1.0),
                    "pitch": perfil.get("pitch", 0),
                    "energia": perfil.get("energia", 0.55),
                },
            }
        except Exception:
            # Fallback transparente a SAPI si edge-tts no tiene red
            pass

    # SAPI no entiende los tags de Chatterbox: convertirlos a palabras antes de enviarlos.
    texto_sapi = preprocesar_prosodia_expresiva(limpio, backend="sapi", emocion=emo_nombre) or limpio
    res_sapi = _hablar_sapi(texto_sapi, voz_solicitada, velocidad)
    res_sapi["emocion"] = emo_nombre
    res_sapi["prosodia"] = {
        "velocidad": perfil.get("velocidad", 1.0),
        "pitch": perfil.get("pitch", 0),
        "energia": perfil.get("energia", 0.55),
    }
    return res_sapi
