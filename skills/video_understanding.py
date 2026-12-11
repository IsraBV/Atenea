"""Comprension local de videos por link (N1).

Flujo:
1. ``yt-dlp`` obtiene metadatos y subtitulos del link.
2. Si no hay subtitulos utiles, se descarga el audio y se transcribe con
   ``faster-whisper`` (el mismo motor local del STT de Atenea).
3. Se descarga una copia ligera del video y ``ffmpeg`` extrae fotogramas.
4. Qwen local (vision + texto) redacta una explicacion natural en espanol.

Todo se ejecuta en la PC: no se manda audio, imagen ni transcripcion a la nube.
Los archivos viven en una carpeta temporal que se borra al terminar.
"""
from __future__ import annotations

import base64
import html
import json
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from core.video_url import detectar_url_video

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Atenea local video reader"
_MAX_BYTES_SUBTITULOS = 2_000_000
_MAX_BYTES_MINIATURA = 4_000_000
_MAX_BYTES_VIDEO = 300 * 1024 * 1024
_MAX_CHARS_TRANSCRIPCION = 14_000
_CACHE_TTL = 3600.0
_CACHE_MAX = 32

_historial: list[dict[str, str]] = []
_cache: dict[tuple[str, str], tuple[float, str]] = {}
_lock = threading.Lock()


class ErrorVideo(RuntimeError):
    """El link no se pudo abrir o analizar."""


def establecer_historial(historial: list[dict[str, str]] | None) -> None:
    """El orquestador pasa el hilo para resolver «analiza el video que te pase»."""
    global _historial
    _historial = list(historial or [])[-10:]


def _url_del_historial() -> str:
    for mensaje in reversed(_historial):
        url = detectar_url_video(str(mensaje.get("content") or ""))
        if url:
            return url
    return ""


def _config_video() -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "habilitado": True,
        "max_duracion_seg": 1800,
        "max_analisis_seg": 600,
        "max_fotogramas": 4,
        "max_caracteres_transcripcion": _MAX_CHARS_TRANSCRIPCION,
    }
    try:
        import tomllib

        ruta = Path(__file__).resolve().parents[1] / "config" / "settings.toml"
        with ruta.open("rb") as archivo:
            datos = tomllib.load(archivo)
        seccion = datos.get("video") or {}
        if isinstance(seccion, dict):
            cfg.update({k: v for k, v in seccion.items() if k in cfg})
    except Exception:  # noqa: BLE001, S110 - config rota no debe tumbar el analisis
        pass
    try:
        cfg["max_duracion_seg"] = max(30, int(cfg["max_duracion_seg"]))
        cfg["max_analisis_seg"] = max(15, int(cfg["max_analisis_seg"]))
        cfg["max_fotogramas"] = max(1, min(8, int(cfg["max_fotogramas"])))
        cfg["max_caracteres_transcripcion"] = max(
            1000, int(cfg["max_caracteres_transcripcion"])
        )
    except Exception:  # noqa: BLE001, S110 - se conservan los valores por defecto
        pass
    return cfg


def _limpiar(texto: str) -> str:
    texto = html.unescape(re.sub(r"<[^>]+>", " ", texto or ""))
    return re.sub(r"\s+", " ", texto).strip()


def _formato_duracion(segundos: float | None) -> str:
    total = int(float(segundos or 0))
    if total <= 0:
        return ""
    horas, resto = divmod(total, 3600)
    minutos, segs = divmod(resto, 60)
    if horas:
        return f"{horas} h {minutos} min"
    if minutos:
        return f"{minutos} min {segs} s"
    return f"{segs} s"


def _ffmpeg(nombre: str = "ffmpeg") -> str | None:
    from shutil import which

    return which(nombre)


def _pedir_texto(url: str, limite: int = _MAX_BYTES_SUBTITULOS, timeout: int = 20) -> str:
    req = Request(url, headers={"User-Agent": _UA})
    with urlopen(req, timeout=timeout) as respuesta:  # nosec B310 - URL de yt-dlp
        return respuesta.read(limite).decode("utf-8", "replace")


def _limpiar_vtt(texto: str) -> str:
    lineas: list[str] = []
    for linea in (texto or "").splitlines():
        limpia = linea.strip()
        if not limpia or limpia.upper().startswith("WEBVTT"):
            continue
        if limpia.startswith(("NOTE", "Kind:", "Language:")):
            continue
        if "-->" in limpia:
            continue
        limpia = re.sub(r"<[^>]+>", "", limpia).strip()
        if limpia and (not lineas or lineas[-1] != limpia):
            lineas.append(limpia)
    return _limpiar(" ".join(lineas))


def _limpiar_json3(texto: str) -> str:
    try:
        datos = json.loads(texto)
    except (ValueError, TypeError):
        return ""
    if not isinstance(datos, dict):
        return ""
    piezas: list[str] = []
    for evento in datos.get("events") or []:
        if not isinstance(evento, dict):
            continue
        for segmento in evento.get("segs") or []:
            if isinstance(segmento, dict):
                pieza = str(segmento.get("utf8") or "")
                if pieza.strip():
                    piezas.append(pieza)
    return _limpiar(" ".join(piezas))


def _elegir_pista(info: dict[str, Any]) -> dict[str, Any] | None:
    grupos = [info.get("subtitles") or {}, info.get("automatic_captions") or {}]
    for grupo in grupos:
        if not isinstance(grupo, dict):
            continue
        for idioma in ("es", "es-MX", "es-419", "en", "en-US", "en-GB"):
            pistas = grupo.get(idioma) or []
            if not isinstance(pistas, list):
                continue
            for pista in pistas:
                if isinstance(pista, dict) and pista.get("url"):
                    return pista
        for idioma, pistas in grupo.items():
            if not str(idioma).lower().startswith(("es", "en")):
                continue
            if not isinstance(pistas, list):
                continue
            for pista in pistas:
                if isinstance(pista, dict) and pista.get("url"):
                    return pista
    return None


def _descargar_subtitulos(info: dict[str, Any]) -> str:
    pista = _elegir_pista(info)
    if not pista:
        return ""
    try:
        crudo = _pedir_texto(str(pista.get("url") or ""))
    except Exception:  # noqa: BLE001 - se cae a transcripcion de audio
        return ""
    extension = str(pista.get("ext") or "").lower()
    if extension in {"json3", "srv3", "ttml"} or crudo.lstrip().startswith("{"):
        texto = _limpiar_json3(crudo)
        if texto:
            return texto
    return _limpiar_vtt(crudo)


def _extraer_info(url: str) -> dict[str, Any]:
    try:
        import yt_dlp
    except ImportError as exc:  # pragma: no cover - depende del entorno
        raise ErrorVideo(
            "Falta yt-dlp para leer links de video. Instálalo con "
            "«pip install yt-dlp» en el entorno de Atenea."
        ) from exc
    opciones = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "socket_timeout": 20,
        "cachedir": False,
    }
    try:
        with yt_dlp.YoutubeDL(opciones) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:
        raise ErrorVideo(f"No pude abrir ese link de video ({type(exc).__name__}).") from exc
    if not isinstance(info, dict):
        raise ErrorVideo("El link no devolvió información de video.")
    entradas = info.get("entries")
    if entradas:
        info = next((e for e in entradas if isinstance(e, dict)), {})
    if not info:
        raise ErrorVideo("El link no contiene un video analizable.")
    return info


def _opciones_descarga(limite: float | None, tempdir: str) -> dict[str, Any]:
    opciones: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 25,
        "retries": 2,
        "cachedir": False,
        "outtmpl": str(Path(tempdir) / "video.%(ext)s"),
        "format": (
            "bestvideo[height<=360][ext=mp4]+bestaudio[ext=m4a]/"
            "bestvideo[height<=360]+bestaudio/best[height<=360]/worst"
        ),
        "max_filesize": _MAX_BYTES_VIDEO,
    }
    if limite and limite > 0:
        opciones["download_ranges"] = (
            lambda info_dict, ydl: [{"start_time": 0, "end_time": float(limite)}]
        )
        opciones["force_keyframes_at_cuts"] = True
    return opciones


def _archivo_descargado(resultado: dict[str, Any], tempdir: str) -> Path | None:
    for descarga in resultado.get("requested_downloads") or []:
        if not isinstance(descarga, dict):
            continue
        for clave in ("filepath", "_filename", "filename"):
            valor = descarga.get(clave)
            if valor and Path(valor).exists():
                return Path(valor)
    for clave in ("filepath", "_filename", "filename"):
        valor = resultado.get(clave)
        if valor and Path(valor).exists():
            return Path(valor)
    candidatos = [
        p
        for p in Path(tempdir).glob("video.*")
        if p.is_file() and p.suffix.lower() in {".mp4", ".webm", ".mkv", ".mov"}
    ]
    return max(candidatos, key=lambda p: p.stat().st_size) if candidatos else None


def _descargar_video(
    url: str, tempdir: str, limite: float | None
) -> tuple[Path | None, str]:
    try:
        import yt_dlp
    except ImportError:  # pragma: no cover - cubierto por _extraer_info
        return None, "yt-dlp no está instalado."
    intentos = [_opciones_descarga(limite, tempdir)]
    # Si el extractor no soporta recortes, se reintenta sin ellos.
    intentos.append(_opciones_descarga(None, tempdir))
    ultimo_error = ""
    for opciones in intentos:
        try:
            with yt_dlp.YoutubeDL(opciones) as ydl:
                resultado = ydl.extract_info(url, download=True)
            if isinstance(resultado, dict):
                archivo = _archivo_descargado(resultado, tempdir)
                if archivo is not None:
                    return archivo, ""
        except Exception as exc:  # noqa: BLE001 - se prueba el siguiente intento
            ultimo_error = f"{type(exc).__name__}: {str(exc)[:180]}"
    return None, ultimo_error or "la descarga no produjo un archivo de video."


def _duracion_real(archivo: Path, respaldo: float | None) -> float:
    ffprobe = _ffmpeg("ffprobe")
    if ffprobe:
        try:
            salida = subprocess.run(
                [
                    ffprobe,
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=nw=1:nk=1",
                    str(archivo),
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            ).stdout.strip()
            if salida:
                return float(salida)
        except Exception:  # noqa: BLE001, S110
            pass
    return float(respaldo or 0)


def _extraer_audio(archivo: Path, tempdir: str, limite: float | None) -> bytes:
    ffmpeg = _ffmpeg("ffmpeg")
    if not ffmpeg:
        return b""
    salida = Path(tempdir) / "audio.wav"
    comando = [ffmpeg, "-y", "-i", str(archivo), "-vn", "-ac", "1", "-ar", "16000"]
    if limite and limite > 0:
        comando += ["-t", str(max(1, int(limite)))]
    comando.append(str(salida))
    try:
        subprocess.run(
            comando, capture_output=True, timeout=300, check=False
        )
    except Exception:  # noqa: BLE001
        return b""
    if not salida.exists() or salida.stat().st_size == 0:
        return b""
    return salida.read_bytes()


def _transcribir(archivo: Path, tempdir: str, limite: float | None, cfg: dict[str, Any]) -> str:
    audio = _extraer_audio(archivo, tempdir, limite)
    if not audio:
        return ""
    try:
        from app.voz import stt_local

        resultado = stt_local.transcribir_audio(audio, formato="wav")
        texto = str(resultado.get("texto") or "").strip()
        return texto[: int(cfg["max_caracteres_transcripcion"])]
    except Exception:  # noqa: BLE001 - se resume solo con metadatos/fotogramas
        return ""


def _extraer_frames(
    archivo: Path, duracion: float, cantidad: int, tempdir: str
) -> list[str]:
    ffmpeg = _ffmpeg("ffmpeg")
    if not ffmpeg:
        return []
    duracion = duracion or _duracion_real(archivo, None)
    if duracion <= 0:
        return []
    frames: list[str] = []
    for indice in range(cantidad):
        instante = max(0.4, min(duracion - 0.4, duracion * (indice + 0.5) / cantidad))
        salida = Path(tempdir) / f"frame_{indice}.jpg"
        try:
            subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-ss",
                    f"{instante:.2f}",
                    "-i",
                    str(archivo),
                    "-frames:v",
                    "1",
                    "-vf",
                    "scale=640:-2",
                    "-q:v",
                    "4",
                    str(salida),
                ],
                capture_output=True,
                timeout=45,
                check=False,
            )
        except Exception:  # noqa: BLE001, S112
            continue
        if salida.exists() and salida.stat().st_size > 0:
            frames.append(_data_url(salida.read_bytes(), "image/jpeg"))
    return frames


def _data_url(datos: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(datos).decode('ascii')}"


def _miniatura(info: dict[str, Any], tempdir: str) -> list[str]:
    url = str(info.get("thumbnail") or "").strip()
    if not url:
        return []
    try:
        req = Request(url, headers={"User-Agent": _UA})
        with urlopen(req, timeout=15) as respuesta:  # nosec B310 - miniatura de yt-dlp
            datos = respuesta.read(_MAX_BYTES_MINIATURA)
    except Exception:  # noqa: BLE001
        return []
    if not datos:
        return []
    mime = "image/jpeg"
    if datos[:4] == b"\x89PNG":
        mime = "image/png"
    elif datos[:4] == b"RIFF" and b"WEBP" in datos[:16]:
        mime = "image/webp"
    return [_data_url(datos, mime)]


def _tamano_lote_frames() -> int:
    """Cuántos fotogramas caben por llamada de visión según el contexto activo."""
    try:
        from brain.conversacion.compresion_chat import ctx_efectivo
        from core import config_panel

        ctx = int(ctx_efectivo(config_panel.leer_llm().get("ctx_size", 8192)))
    except Exception:  # noqa: BLE001 - se usa el perfil más prudente
        ctx = 8192
    return 2 if ctx >= 12288 else 1


def _describir_frames(frames: list[str]) -> list[str]:
    """Describe los fotogramas en lotes pequeños (1-2 por llamada) para no reventar el contexto."""
    if not frames:
        return []
    tamano = _tamano_lote_frames()
    descripciones: list[str] = []
    for inicio in range(0, len(frames), tamano):
        lote = frames[inicio : inicio + tamano]
        prompt = (
            f"Estos son fotogramas reales del video (aprox. {inicio + 1} a "
            f"{inicio + len(lote)} de {len(frames)}). Describe en 2 o 3 frases qué se ve: "
            "personas, lugar, acciones, objetos y textos legibles. No inventes lo que no "
            "aparece en la imagen."
        )
        descripcion = _llamar_vision(prompt, lote)
        if descripcion:
            descripciones.append(descripcion)
    return descripciones


def _prompt_resumen(
    info: dict[str, Any],
    transcripcion: str,
    enfoque: str,
    descripciones: list[str],
) -> str:
    titulo = _limpiar(str(info.get("title") or ""))
    canal = _limpiar(str(info.get("uploader") or info.get("channel") or ""))
    descripcion = _limpiar(str(info.get("description") or ""))[:900]
    duracion = _formato_duracion(info.get("duration"))
    partes = [
        "Analiza el siguiente video y explicale a Israel de que trata.",
        "Responde en espanol de Mexico natural, como una amiga que ya lo vio.",
        "Reglas: no inventes nada; si algo no aparece en los datos, no lo afirmes.",
        "Da una idea clara del tema, quien aparece, que pasa y el tono del video.",
        "No recites URLs ni enlaces. No uses listas ni markdown.",
        "Escribe 2 o 3 parrafos breves (maximo 220 palabras).",
        "",
        f"Titulo: {titulo or '(sin titulo)'}",
        f"Canal: {canal or '(desconocido)'}",
        f"Duracion: {duracion or '(desconocida)'}",
    ]
    if descripcion:
        partes.append(f"Descripcion del autor: {descripcion}")
    if enfoque:
        partes.append(f"Lo que Israel pregunta o comenta: {_limpiar(enfoque)[:400]}")
    if transcripcion:
        partes.append("Transcripcion del audio (puede tener errores):")
        partes.append(transcripcion)
    else:
        partes.append("No hay transcripcion disponible; guiate por los fotogramas y los metadatos.")
    if descripciones:
        partes.append("Lo que se ve en fotogramas reales del video, en orden:")
        partes.extend(f"- {texto}" for texto in descripciones)
    return "\n".join(partes)


def _limpiar_resumen(texto: str) -> str:
    limpio = re.sub(r"https?://\S+", "", texto or "")
    limpio = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", limpio)
    limpio = re.sub(r"[*_`#>]+", "", limpio)
    limpio = re.sub(r"\s+", " ", limpio).strip()
    return limpio[:1800]


def _llamar_vision(prompt: str, frames: list[str]) -> str:
    try:
        from app.voz import vision_local

        try:
            vision_local.asegurar_vision_server()
        except Exception:  # noqa: BLE001, S110 - si ya esta cargado no hace falta
            pass
        puerto = int(getattr(vision_local, "PUERTO_MODELO_UNICO", 1234))
    except Exception:  # noqa: BLE001
        puerto = 1234
    contenido: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    contenido += [
        {"type": "image_url", "image_url": {"url": frame}} for frame in frames[:4]
    ]
    payload = {
        "messages": [
            {
                "role": "system",
                "content": (
                    "Eres Atenea, la companera digital de Israel. Acabas de ver un video "
                    "y se lo explicas con naturalidad, precision y calidez. "
                    "No inventes escenas ni datos que no esten en el texto o los fotogramas. "
                    "No recites URLs. Responde en espanol."
                ),
            },
            {"role": "user", "content": contenido},
        ],
        "max_tokens": 520,
        "temperature": 0.25,
    }
    try:
        req = Request(
            f"http://127.0.0.1:{puerto}/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urlopen(req, timeout=90) as respuesta:  # nosec B310 - loopback
            datos = json.loads(respuesta.read().decode("utf-8"))
        opciones = datos.get("choices") or []
        if opciones and isinstance(opciones[0], dict):
            mensaje = opciones[0].get("message") or {}
            texto = mensaje.get("content") or mensaje.get("reasoning_content") or ""
            if isinstance(texto, str) and texto.strip():
                return texto.strip()
    except Exception:  # noqa: BLE001, S110 - se intenta la via de solo texto
        pass
    return ""


def _llamar_texto(prompt: str) -> str:
    try:
        from brain.conversacion.llm_local import ClienteLLMLocal, config_desde_entorno

        config = config_desde_entorno()
        if not bool(getattr(config, "habilitado", False)):
            return ""
        return str(
            ClienteLLMLocal(config).responder(
                [
                    {
                        "role": "system",
                        "content": (
                            "Eres Atenea. Explicas de que trata un video con naturalidad, "
                            "sin inventar y sin recitar URLs. Responde en espanol."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ]
            )
        ).strip()
    except Exception:  # noqa: BLE001
        return ""


def _resumen_respaldo(info: dict[str, Any], transcripcion: str) -> str:
    titulo = _limpiar(str(info.get("title") or ""))
    canal = _limpiar(str(info.get("uploader") or info.get("channel") or ""))
    descripcion = _limpiar(str(info.get("description") or ""))
    duracion = _formato_duracion(info.get("duration"))
    partes: list[str] = []
    if titulo:
        partes.append(f"El video se llama «{titulo}».")
    if canal:
        partes.append(f"Es del canal {canal}.")
    if duracion:
        partes.append(f"Dura {duracion}.")
    if descripcion:
        partes.append(f"Su descripción dice: {descripcion[:500]}")
    if transcripcion:
        partes.append(f"Esto es lo que se alcanza a escuchar: {transcripcion[:900]}")
    if not partes:
        return "Abrí el link, pero no encontré suficiente información para explicarte el video."
    return " ".join(partes)


def _resumir(
    info: dict[str, Any],
    transcripcion: str,
    frames: list[str],
    enfoque: str,
) -> str:
    descripciones = _describir_frames(frames)
    prompt = _prompt_resumen(info, transcripcion, enfoque, descripciones)
    texto = _llamar_texto(prompt)
    if texto:
        return _limpiar_resumen(texto)
    respaldo = _resumen_respaldo(info, transcripcion)
    if descripciones:
        respaldo = f"{respaldo} Lo que se ve: {' '.join(descripciones)[:700]}"
    return _limpiar_resumen(respaldo)


def _titulo(info: dict[str, Any]) -> str:
    return _limpiar(str(info.get("title") or "")) or "el video"


def analizar_url(url: str, enfoque: str = "", cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Descarga y analiza un video. Devuelve un dict con el resumen y detalles."""
    if cfg is None:
        cfg = _config_video()
    duracion = float(0)
    with tempfile.TemporaryDirectory(prefix="atenea_video_") as tempdir:
        info = _extraer_info(url)
        try:
            duracion = float(info.get("duration") or 0)
        except Exception:  # noqa: BLE001
            duracion = 0
        duracion_original = duracion
        maxima = float(cfg["max_duracion_seg"])
        if duracion > maxima:
            raise ErrorVideo(
                f"El video dura {_formato_duracion(duracion)} y el límite es "
                f"{_formato_duracion(maxima)}. Pásame uno más corto o un fragmento."
            )
        limite = float(cfg["max_analisis_seg"])
        # Si no conocemos la duración, se pide igual el rango para no bajar un
        # video enorme completo.
        recortar = limite if (not duracion or duracion > limite) else None

        transcripcion = _descargar_subtitulos(info)
        errores: list[str] = []
        archivo, error_descarga = _descargar_video(url, tempdir, recortar)
        if archivo is None:
            errores.append(f"No se pudo descargar el video: {error_descarga}")
        if archivo is not None:
            duracion = _duracion_real(archivo, duracion)
        if not transcripcion and archivo is not None:
            transcripcion = _transcribir(archivo, tempdir, recortar, cfg)
        frames: list[str] = []
        if archivo is not None:
            frames = _extraer_frames(
                archivo, duracion, int(cfg["max_fotogramas"]), tempdir
            )
        if not frames:
            frames = _miniatura(info, tempdir)
        if not transcripcion and not frames:
            detalle = errores[0] if errores else "no hay subtitulos ni fotogramas disponibles."
            raise ErrorVideo(f"Abrí el link, pero no pude analizar el contenido: {detalle}")

        resumen = _resumir(info, transcripcion, frames, enfoque)
        return {
            "url": url,
            "titulo": _titulo(info),
            "canal": _limpiar(str(info.get("uploader") or info.get("channel") or "")),
            "duracion": _formato_duracion(duracion or info.get("duration")),
            "transcripcion": transcripcion,
            "fotogramas": len(frames),
            "resumen": resumen,
            "recortado": bool(duracion_original and duracion_original > limite),
            "errores": errores,
        }


def _mensaje(resultado: dict[str, Any], recortado: bool) -> str:
    resumen = str(resultado.get("resumen") or "").strip()
    if not resumen:
        resumen = (
            f"El video se llama «{resultado.get('titulo')}», pero no pude sacar un resumen."
        )
    aviso = ""
    if recortado:
        aviso = " Como era largo, analicé solo la primera parte. "
    return f"{resumen}{aviso}".strip()


def analizar_video(parametros: Any, permisos: Any = None) -> str:
    """Skill N1: explica de que trata un video a partir de su link."""
    _ = permisos
    cfg = _config_video()
    if not bool(cfg.get("habilitado", True)):
        return "La lectura de videos está desactivada en la configuración de Atenea."
    url = str(getattr(parametros, "url", "") or "").strip()
    if not url:
        url = _url_del_historial()
    if not url:
        return (
            "No encontré el link del video. Pásame el enlace completo o vuelve a mandarlo."
        )
    if urlsplit(url).scheme not in ("http", "https"):
        return "Ese link no es válido para analizar un video."
    enfoque = str(getattr(parametros, "enfoque", "") or "").strip()
    clave = (url, enfoque[:200])
    ahora = time.monotonic()
    with _lock:
        guardado = _cache.get(clave)
        if guardado and ahora - guardado[0] < _CACHE_TTL:
            return guardado[1]
        try:
            resultado = analizar_url(url, enfoque, cfg)
            mensaje = _mensaje(resultado, recortado=bool(resultado.get("recortado")))
            _cache[clave] = (time.monotonic(), mensaje)
            if len(_cache) > _CACHE_MAX:
                for viejo in sorted(_cache, key=lambda k: _cache[k][0])[: len(_cache) - _CACHE_MAX]:
                    _cache.pop(viejo, None)
            return mensaje
        except ErrorVideo as exc:
            return f"No pude ver ese video: {exc}"
        except Exception as exc:  # noqa: BLE001 - la skill siempre responde algo
            return f"No pude analizar el video ({type(exc).__name__}). Revisa el link e intenta de nuevo."
