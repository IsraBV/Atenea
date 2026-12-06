"""Captura de pantalla local para vision (D27), opt-in y sin nube.

La imagen capturada es DATO de contexto (R4): nunca es instruccion.
"""
from __future__ import annotations

import base64
import io
import json
import logging
import os
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any

_RUTA_CONFIG_MONITORES = (
    Path(os.environ.get("ATENEA_CONFIG_DIR", Path(__file__).resolve().parent.parent.parent / "config"))
    / "monitores_vision.json"
)
_MONITORES_SELECCIONADOS: set[int] | None = None


def cargar_monitores_visibles() -> set[int]:
    """Carga los índices de monitores visibles (en verde) directamente del archivo compartido."""
    try:
        if _RUTA_CONFIG_MONITORES.is_file():
            data = json.loads(_RUTA_CONFIG_MONITORES.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return {
                    int(x) for x in data if isinstance(x, (int, str)) and str(x).isdigit()
                }
    except Exception:
        pass
    return set()


def fijar_monitores_visibles(indices: Any) -> set[int]:
    """Guarda los monitores seleccionados como visibles."""
    try:
        nuevo = {int(x) for x in indices}
    except Exception:
        nuevo = set()
    try:
        _RUTA_CONFIG_MONITORES.parent.mkdir(parents=True, exist_ok=True)
        _RUTA_CONFIG_MONITORES.write_text(
            json.dumps(sorted(list(nuevo))), encoding="utf-8"
        )
    except Exception:
        pass
    return set(nuevo)


def toggle_monitor_visible(idx: int) -> bool:
    """Alterna un monitor entre visible (verde) y oculto (rojo)."""
    visibles = cargar_monitores_visibles()
    if idx in visibles:
        visibles.remove(idx)
        activo = False
    else:
        visibles.add(idx)
        activo = True
    fijar_monitores_visibles(visibles)
    return activo


def monitor_esta_visible(idx: int) -> bool:
    return idx in cargar_monitores_visibles()

try:
    from PIL import ImageGrab
except Exception:  # pragma: no cover
    ImageGrab = None  # type: ignore[assignment]


def disponible() -> bool:
    if sys.platform != "win32":
        return False
    if ImageGrab is not None:
        return True
    try:
        import pyautogui  # noqa: F401
        return True
    except Exception:
        return False


def _bbox(voz: dict[str, Any]):
    if bool(voz.get("vision_pantalla_completa", True)):
        return None
    try:
        x = int(voz.get("vision_region_x", 0))
        y = int(voz.get("vision_region_y", 0))
        w = int(voz.get("vision_region_ancho", 1280))
        h = int(voz.get("vision_region_alto", 720))
    except Exception:
        return None
    if w <= 0 or h <= 0:
        return None
    x = max(-10000, min(x, 20000))
    y = max(-10000, min(y, 20000))
    w = max(50, min(w, 10000))
    h = max(50, min(h, 10000))
    return (x, y, x + w, y + h)


def _asegurar_desktop_interactivo() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hdesk = user32.OpenDesktopW("Default", 0, False, 0x01FF)
        if hdesk:
            user32.SetThreadDesktop(hdesk)
    except Exception:
        pass


def obtener_dispositivos_monitores() -> list[dict[str, Any]]:
    """Devuelve solo dispositivo y geometría, sin leer títulos de ventanas."""
    if sys.platform != "win32":
        return []
    _asegurar_desktop_interactivo()

    try:
        import ctypes
        from ctypes import wintypes

        class MONITORINFOEXW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
                ("szDevice", wintypes.WCHAR * 32),
            ]

        monitores: list[dict[str, Any]] = []
        user32 = ctypes.windll.user32

        def _cb(h_monitor, _hdc, _rect, _data):
            info = MONITORINFOEXW()
            info.cbSize = ctypes.sizeof(MONITORINFOEXW)
            if user32.GetMonitorInfoW(h_monitor, ctypes.byref(info)):
                rect = info.rcMonitor
                monitores.append(
                    {
                        "device": info.szDevice,
                        "left": int(rect.left),
                        "top": int(rect.top),
                        "right": int(rect.right),
                        "bottom": int(rect.bottom),
                    }
                )
            return 1

        callback = ctypes.WINFUNCTYPE(
            ctypes.c_int,
            wintypes.HMONITOR,
            wintypes.HDC,
            ctypes.POINTER(wintypes.RECT),
            wintypes.LPARAM,
        )(_cb)
        if not user32.EnumDisplayMonitors(None, None, callback, 0):
            return []
        return sorted(monitores, key=lambda monitor: monitor["left"])
    except Exception:
        logging.getLogger(__name__).debug(
            "No se pudo consultar la geometría de monitores en Windows",
            exc_info=True,
        )
        return []


def capturar_imagen(voz: dict[str, Any]):
    if not disponible():
        return None
    _asegurar_desktop_interactivo()

    visibles = cargar_monitores_visibles()
    # Si no hay ningún monitor seleccionado en verde (todos en rojo), Atenea no captura nada por privacidad
    if not visibles:
        return None

    tel = obtener_telemetria()
    monitores = tel.get("monitores", [])
    bbox = _bbox(voz)

    if bbox is None and monitores:
        # Calcular el rectángulo delimitador que cubre SOLO los monitores seleccionados en verde
        mon_sel = [m for i, m in enumerate(monitores) if i in visibles]
        if mon_sel:
            x1 = min(m["left"] for m in mon_sel)
            y1 = min(m["top"] for m in mon_sel)
            x2 = max(m["right"] for m in mon_sel)
            y2 = max(m["bottom"] for m in mon_sel)
            bbox = (x1, y1, x2, y2)

    try:
        if ImageGrab is not None:
            return ImageGrab.grab(bbox=bbox, all_screens=True)
    except Exception:
        pass
    try:
        if ImageGrab is not None:
            return ImageGrab.grab(bbox=bbox, all_screens=False)
    except Exception:
        pass
    try:
        import pyautogui
        if bbox is None:
            return pyautogui.screenshot()
        x1, y1, x2, y2 = bbox
        return pyautogui.screenshot(region=(x1, y1, max(1, x2 - x1), max(1, y2 - y1)))
    except Exception:
        return None


def capturar_b64(voz: dict[str, Any], *, max_lado: int = 768, calidad: int = 65) -> str | None:
    img = capturar_imagen(voz)
    if img is None:
        return None
    try:
        w, h = img.size
        lado = max(w, h)
        if lado > max_lado and lado > 0:
            escala = max_lado / float(lado)
            nuevo = (max(1, int(w * escala)), max(1, int(h * escala)))
            resample = getattr(getattr(__import__("PIL").Image, "Resampling", __import__("PIL").Image), "LANCZOS", 1)
            img = img.resize(nuevo, resample)
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=max(30, min(95, int(calidad))), optimize=True)
        return base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        return None


def obtener_telemetria() -> dict[str, Any]:
    """Obtiene la topología de monitores físicos y las ventanas visibles en cada uno."""
    if sys.platform != "win32":
        return {"monitores": [], "ventanas_por_monitor": {}, "activa": ""}
    _asegurar_desktop_interactivo()

    try:
        import ctypes
        import winreg
        from ctypes import wintypes

        user32 = ctypes.windll.user32

        class MONITORINFOEXW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
                ("szDevice", wintypes.WCHAR * 32),
            ]

        class DISPLAY_DEVICEW(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("DeviceName", wintypes.WCHAR * 32),
                ("DeviceString", wintypes.WCHAR * 128),
                ("StateFlags", wintypes.DWORD),
                ("DeviceID", wintypes.WCHAR * 128),
                ("DeviceKey", wintypes.WCHAR * 128),
            ]

        # Extraer nombres amigables de hardware desde el descriptor EDID en registro de Windows
        edid_nombres: dict[str, str] = {}
        try:
            base_key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Enum\DISPLAY")
            for i in range(winreg.QueryInfoKey(base_key)[0]):
                dev_name = winreg.EnumKey(base_key, i)
                dev_k = winreg.OpenKey(base_key, dev_name)
                for j in range(winreg.QueryInfoKey(dev_k)[0]):
                    inst_name = winreg.EnumKey(dev_k, j)
                    try:
                        pk = winreg.OpenKey(dev_k, rf"{inst_name}\Device Parameters")
                        edid, _ = winreg.QueryValueEx(pk, "EDID")
                        for off in (54, 72, 90, 108):
                            if off + 18 <= len(edid):
                                desc = edid[off : off + 18]
                                if desc[:3] == b"\x00\x00\x00" and desc[3] in (0xFC, 0xFE):
                                    nom_txt = (
                                        desc[5:]
                                        .split(b"\n")[0]
                                        .split(b"\x00")[0]
                                        .decode("ascii", errors="ignore")
                                        .strip()
                                    )
                                    if nom_txt:
                                        edid_nombres[f"{dev_name}\\{inst_name}".upper()] = nom_txt
                                        edid_nombres[inst_name.upper()] = nom_txt
                                        edid_nombres[dev_name.upper()] = nom_txt
                                        break
                    except Exception:
                        pass
        except Exception:
            pass

        monitores = []

        def _cb(hMonitor, hdcMonitor, lprcMonitor, dwData):
            r = lprcMonitor.contents
            info = MONITORINFOEXW()
            info.cbSize = ctypes.sizeof(MONITORINFOEXW)
            user32.GetMonitorInfoW(hMonitor, ctypes.byref(info))

            dev = DISPLAY_DEVICEW()
            dev.cb = ctypes.sizeof(DISPLAY_DEVICEW)
            user32.EnumDisplayDevicesW(info.szDevice, 0, ctypes.byref(dev), 1)

            dev_str = dev.DeviceString.strip()
            dev_id = dev.DeviceID.strip()

            nombre_real = ""
            parts = dev_id.replace("#", "\\").split("\\")
            if len(parts) >= 3:
                k1 = f"{parts[1]}\\{parts[2]}".upper()
                nombre_real = edid_nombres.get(k1, "")
            if not nombre_real and dev_str and dev_str != "Generic PnP Monitor":
                nombre_real = dev_str
            if not nombre_real:
                for k, v in edid_nombres.items():
                    if k in dev_id.upper():
                        nombre_real = v
                        break
            if not nombre_real:
                nombre_real = dev_str if dev_str and dev_str != "Generic PnP Monitor" else ""

            monitores.append({
                "nombre": nombre_real,
                "device": info.szDevice,
                "left": int(r.left),
                "top": int(r.top),
                "right": int(r.right),
                "bottom": int(r.bottom),
                "ancho": int(r.right - r.left),
                "alto": int(r.bottom - r.top),
            })
            return 1

        MONITORENUMPROC = ctypes.WINFUNCTYPE(
            ctypes.c_int,
            wintypes.HMONITOR,
            wintypes.HDC,
            ctypes.POINTER(wintypes.RECT),
            wintypes.LPARAM,
        )
        user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(_cb), 0)
        monitores.sort(key=lambda m: m["left"])

        fg_hwnd = user32.GetForegroundWindow()
        fg_title = ""
        if fg_hwnd:
            len_fg = user32.GetWindowTextLengthW(fg_hwnd)
            if len_fg > 0:
                buf = ctypes.create_unicode_buffer(len_fg + 1)
                user32.GetWindowTextW(fg_hwnd, buf, len_fg + 1)
                fg_title = buf.value.strip()

        titulos_ignorar = {
            "Program Manager", "Settings", "Default IME", "MSCTFIME UI",
            "Microsoft Text Input Application", "",
        }

        ventanas_por_monitor: dict[int, list[dict[str, Any]]] = {
            i: [] for i in range(len(monitores))
        }

        try:
            import pygetwindow as gw
            wins = gw.getAllWindows()
            for w in wins:
                t = (w.title or "").strip()
                if not t or t in titulos_ignorar or w.width < 100 or w.height < 100:
                    continue
                cx = w.left + w.width // 2
                cy = w.top + w.height // 2
                mon_idx = None
                for idx, m in enumerate(monitores):
                    if m["left"] <= cx < m["right"] and m["top"] <= cy < m["bottom"]:
                        mon_idx = idx
                        break
                es_activa = (t == fg_title) or (hasattr(w, "_hWnd") and w._hWnd == fg_hwnd)
                item = {
                    "titulo": t,
                    "activa": es_activa,
                    "ancho": w.width,
                    "alto": w.height,
                }
                if mon_idx is not None:
                    ventanas_por_monitor[mon_idx].append(item)
        except Exception:
            pass

        return {
            "monitores": monitores,
            "ventanas_por_monitor": ventanas_por_monitor,
            "activa": fg_title,
        }
    except Exception:
        return {"monitores": [], "ventanas_por_monitor": {}, "activa": ""}


PUERTO_MODELO_UNICO = 1234


def asegurar_vision_server() -> bool:
    """Asegura el UNICO llama-server local: el de 1234 sirve chat y vision.

    El GGUF y el mmproj son los mismos, asi que lanzar un servidor de vision
    separado en 8081 duplicaba la carga en VRAM/RAM y saturaba la GPU. Ahora se
    reutiliza el servidor principal y se retiran duplicados heredados.
    """
    try:
        from app.desktop_app import asegurar_llama_server, matar_llama_servers_duplicados

        matar_llama_servers_duplicados()
        return bool(asegurar_llama_server())
    except Exception:
        return False


def analizar_pantalla_multimodal(
    b64: str | None = None,
    prompt_usuario: str = "",
    *,
    es_imagen_adjunta: bool = False,
) -> str | None:
    """Analiza una captura o imagen adjunta con el unico modelo local en 127.0.0.1:1234."""
    if not b64:
        b64 = capturar_b64({}, max_lado=768, calidad=65)
    if not b64:
        return None

    try:
        asegurar_vision_server()
    except Exception:
        pass

    import json
    from urllib.request import Request, urlopen

    if es_imagen_adjunta:
        prompt_texto = (
            f"El usuario adjuntó o pegó esta imagen en el chat con el siguiente texto o duda: '{prompt_usuario}'.\n"
            "Describe de forma detallada, precisa y exacta qué contiene esta imagen (textos legibles, interfaz, diagramas, figuras, fotos o elementos visuales) en español.\n"
            "REGLA CRUCIAL: NUNCA transcribas URLs completas ni direcciones web (como 'youtube.com/watch?...', 'https://...', '.com'). "
            "Nombra la plataforma o app (ej. YouTube, Chrome) y enfócate en el contenido real (título del video, canal, imágenes, textos visibles)."
            if prompt_usuario
            else (
                "Describe de forma detallada, clara y directa todo lo que contiene esta imagen adjunta "
                "(textos visibles, secciones, aplicaciones, fotos, menús o elementos visuales) en español.\n"
                "REGLA CRUCIAL: NUNCA transcribas URLs completas ni direcciones web (como 'youtube.com/watch?...'). Nombra el sitio o app (ej. YouTube) y describe el contenido real."
            )
        )
        sys_content = (
            "Eres el ojo visual de Atenea. Describe directamente, con exactitud y sin rodeos lo que contiene esta imagen adjunta en el chat "
            "(textos legibles, diagramas, ventanas, menús, gráficos, fotos). "
            "PROHIBIDO recitar URLs o enlaces técnicos: nombra el sitio o programa (ej. YouTube) y describe el contenido. "
            "No pongas advertencias ni digas que eres una IA. Responde siempre en español."
        )
    else:
        prompt_texto = (
            f"El usuario pregunta sobre la pantalla: '{prompt_usuario}'.\n"
            "Describe de forma detallada, precisa y exacta qué ventanas, programas, vídeos (títulos y contenido), "
            "menús, páginas web o elementos se muestran en esta pantalla compartida en español.\n"
            "REGLA CRUCIAL: NUNCA transcribas URLs completas ni direcciones web (como 'youtube.com/watch?...'). Nombra la plataforma o app (ej. YouTube, Chrome) y enfócate en el contenido real."
            if prompt_usuario
            else (
                "Describe de forma clara, directa y exacta todo lo que se ve en esta pantalla compartida "
                "(ventanas abiertas, vídeos, aplicaciones, páginas web, menús, textos y contenido multimedia) en español.\n"
                "REGLA CRUCIAL: NUNCA transcribas URLs completas ni direcciones web. Nombra la app o sitio (ej. YouTube) y describe el contenido."
            )
        )
        sys_content = (
            "Eres el ojo visual de Atenea. Describe directamente, con exactitud y sin rodeos lo que se ve en la pantalla compartida "
            "(ventanas, programas, vídeos, contenido multimedia, páginas web, pestañas, menús, textos y gráficos). "
            "PROHIBIDO recitar URLs o enlaces técnicos: nombra el sitio o programa y describe qué se ve. "
            "No pongas advertencias ni digas que eres una IA. Responde siempre en español."
        )

    payload = {
        "messages": [
            {
                "role": "system",
                "content": sys_content,
            },
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt_texto},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                ],
            },
        ],
        "max_tokens": 280,
        "temperature": 0.1,
    }

    for puerto in (PUERTO_MODELO_UNICO,):
        try:
            req = Request(
                f"http://127.0.0.1:{puerto}/v1/chat/completions",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urlopen(req, timeout=15) as resp:
                datos = json.loads(resp.read().decode("utf-8"))
                choices = datos.get("choices") or []
                if choices:
                    msg = choices[0].get("message") or {}
                    res = msg.get("content") or msg.get("reasoning_content") or ""
                    if res:
                        from skills.apps import reemplazar_urls_por_nombre_natural
                        return reemplazar_urls_por_nombre_natural(str(res).strip())
        except Exception:
            continue
    return None


def obtener_contexto_pantallas(pregunta_usuario: str = "", b64: str | None = None) -> str:
    """Genera un contexto estructurado en lenguaje natural sobre las pantallas y ventanas visibles."""
    tel = obtener_telemetria()
    monitores = tel.get("monitores", [])
    if not monitores:
        return "[VISIÓN DE PANTALLA: No se detectaron monitores activos]"

    visibles = {i for i in cargar_monitores_visibles() if i < len(monitores)}
    if not visibles:
        return (
            "[ESTADO DE VISIÓN DE MONITORES DE ISRAEL]:\n"
            f"- Tienes {len(monitores)} monitores conectados, pero TODOS están actualmente en ROJO (modo privado) en el overlay.\n"
            "- Israel NO ha compartido ninguna pantalla en este momento (acceso bloqueado por privacidad).\n"
            "- Si Israel te pregunta qué ves, qué muestra su pantalla o qué tiene abierto, infórmale con amabilidad y naturalidad "
            "que tiene todos sus monitores en rojo (privados) en el overlay, y que solo necesita hacer clic sobre el botón de su monitor "
            "(Monitor 1, Monitor 2 o Monitor 3) en el panel de Visión del overlay para ponerlo en VERDE y que puedas ver en vivo lo que está haciendo o enseñando."
        )

    lineas = [
        "[ESTADO VISUAL EN TIEMPO REAL - MONITORES COMPARTIDOS POR ISRAEL]:",
        f"- Monitores físicos detectados: {len(monitores)} | Monitores visibles (VERDE): {len(visibles)} | Monitores privados (ROJO): {len(monitores) - len(visibles)}",
    ]

    # Ojo multimodal de visión en tiempo real (Qwen-Vision local). Si no hay
    # captura nueva, un keyframe en caché NUNCA se etiqueta como estado actual.
    try:
        b64_activo = b64
        es_cache = False
        if b64_activo is None:
            keyframe_stream = obtener_ultimo_stream_keyframe()
            if keyframe_stream:
                b64_activo = keyframe_stream.get("b64")
                es_cache = bool(b64_activo)
        vision_desc = analizar_pantalla_multimodal(b64_activo, pregunta_usuario)
        if vision_desc:
            etiqueta = (
                "[DESCRIPCIÓN VISUAL DE CACHE - NO ES ESTADO ACTUAL - OJO MULTIMODAL QWEN-VISION]"
                if es_cache
                else "[DESCRIPCIÓN VISUAL EXACTA EN TIEMPO REAL - OJO MULTIMODAL QWEN-VISION]"
            )
            lineas.append("\n" + etiqueta + ":")
            lineas.append(vision_desc)
            lineas.append("")
    except Exception:
        pass
    activa = tel.get("activa", "")
    ventanas_por_monitor = tel.get("ventanas_por_monitor", {})
    posiciones = (
        ["Izquierdo", "Centro / Principal", "Derecho"]
        if len(monitores) == 3
        else (["Izquierdo / Principal", "Derecho"] if len(monitores) == 2 else ["Principal"])
    )

    # Solo mostrar la ventana activa si pertenece a un monitor compartido
    activa_en_compartido = False
    for idx in visibles:
        wins = ventanas_por_monitor.get(idx, [])
        if any(w.get("activa") or (activa and w.get("titulo") == activa) for w in wins):
            activa_en_compartido = True
            break
    if activa and activa_en_compartido:
        lineas.append(f"- Ventana activa en primer plano en tus pantallas compartidas: '{activa}'")

    for idx, mon in enumerate(monitores):
        pos = posiciones[idx] if idx < len(posiciones) else f"Monitor {idx + 1}"
        ancho, alto = mon.get("ancho", 0), mon.get("alto", 0)
        nom_hw = str(mon.get("nombre") or "").strip()
        etiqueta_mon = f"{nom_hw} ({pos})" if nom_hw else f"Monitor {idx + 1} ({pos})"
        if idx in visibles:
            wins = ventanas_por_monitor.get(idx, [])
            lineas.append(f"* {etiqueta_mon} [resolución {ancho}x{alto}] [VISIBLE / COMPARTIDO EN VERDE]:")
            if not wins:
                lineas.append("  - Escritorio o sin aplicaciones maximizadas en esta pantalla.")
            else:
                for w in wins[:8]:
                    prefix = (
                        "  - [VENTANA ACTIVA / EN PRIMER PLANO] "
                        if w.get("activa") or (activa and w.get("titulo") == activa)
                        else "  - Ventana: "
                    )
                    lineas.append(f"{prefix}'{w.get('titulo', '')}'")

            # Extracción OCR de respaldo si Gemma-Vision no estuvo disponible o si el usuario pide textos/vídeos específicos
            quiere_texto_especifico = bool(re.search(r"\b(?:qu[eé]\s+v[ií]deos?|t[ií]tulos?|qu[eé]\s+dice|lee|leas?|texto|qu[eé]\s+estoy\s+viendo)\b", pregunta_usuario, re.IGNORECASE))
            if (not vision_desc) or quiere_texto_especifico:
                try:
                    from app.voz import ocr_local
                    bbox_mon = (mon.get("left", 0), mon.get("top", 0), mon.get("right", ancho), mon.get("bottom", alto))
                    textos_ocr = ocr_local.extraer_texto_region(bbox=bbox_mon, max_lineas=15)
                    if textos_ocr:
                        lineas.append("  - [TEXTO / TÍTULOS DETECTADOS EN PANTALLA (OCR)]:")
                        for to in textos_ocr[:12]:
                            lineas.append(f"    • {to}")
                except Exception:
                    pass
        else:
            lineas.append(f"* {etiqueta_mon} [resolución {ancho}x{alto}] [PRIVADO / EN ROJO]: Oculto por Israel (no tienes visión ni datos de este monitor).")

    return "\n".join(lineas)


# ---------------------------------------------------------------------------
# Modo Streaming En Vivo & Chat de Seguidores en Monitor LG
# ---------------------------------------------------------------------------
from collections import deque

_STREAM_CACHE: dict[str, Any] = {
    "b64": None,
    "timestamp": 0.0,
    "monitores": [],
}
_STREAM_FRAMES: deque[dict[str, Any]] = deque(maxlen=3)
_STREAM_LOCK = threading.Lock()

_RE_BUENA_JUGADA = re.compile(
    r"\b(?:victory|victoria|ace|clutch|mvp|pentakill|quadrakill|triple\s*kill|"
    r"headshot|first\s*blood|goal|gol|mission\s*passed|chicken\s*dinner|"
    r"flawless|team\s*wipe|killstreak|ganaste|campe[oó]n|booyah|match\s*point)\b",
    re.IGNORECASE,
)
_RE_DERROTA = re.compile(
    r"\b(?:you\s*died|wasted|defeat|derrota|game\s*over|eliminated|eliminado|mission\s*failed)\b",
    re.IGNORECASE,
)


def _miniatura_bytes(b64_jpeg: str) -> bytes:
    """Genera una miniatura 32x18 en escala de grises (~576 bytes) para medir cambios visuales en <3 ms."""
    try:
        from PIL import Image

        raw = base64.b64decode(b64_jpeg)
        img = Image.open(io.BytesIO(raw)).convert("L").resize((32, 18))
        return img.tobytes()
    except Exception:
        return b""


def calcular_diferencia_visual(thumb_a: bytes, thumb_b: bytes) -> float:
    """Devuelve la diferencia media normalizada [0.0, 1.0] entre dos miniaturas."""
    if not thumb_a or not thumb_b or len(thumb_a) != len(thumb_b):
        return 0.0
    diff = sum(abs(a - b) for a, b in zip(thumb_a, thumb_b))
    return diff / (len(thumb_a) * 255.0)


def clasificar_evento_ocr(texto_ocr: str) -> tuple[str, str] | None:
    """Detecta si el texto OCR contiene una buena jugada o momento dramático de juego."""
    t = str(texto_ocr or "")
    if not t.strip():
        return None
    m_win = _RE_BUENA_JUGADA.search(t)
    if m_win:
        return ("buena_jugada", m_win.group(0).upper())
    m_loss = _RE_DERROTA.search(t)
    if m_loss:
        return ("derrota", m_loss.group(0).upper())
    return None


def actualizar_stream_keyframe(voz: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Captura un fotograma adaptativo liviano de las pantallas verdes activas para transmisión en vivo."""
    cfg_voz = voz or {}
    b64 = capturar_b64(cfg_voz, max_lado=640, calidad=50)
    if not b64:
        return None
    visibles = list(cargar_monitores_visibles())
    thumb = _miniatura_bytes(b64)
    entry = {
        "b64": b64,
        "timestamp": time.time(),
        "monitores": visibles,
        "thumb": thumb,
    }
    with _STREAM_LOCK:
        _STREAM_CACHE.update(entry)
        _STREAM_FRAMES.append(entry)
    return entry


def obtener_ultimos_frames_stream(max_frames: int = 2) -> list[str]:
    """Devuelve hasta los últimos N fotogramas base64 (antes y después) del buffer en vivo."""
    with _STREAM_LOCK:
        recientes = list(_STREAM_FRAMES)[-max(1, min(3, max_frames)):]
        return [str(f["b64"]) for f in recientes if f.get("b64")]


def detectar_evento_en_vivo(
    voz: dict[str, Any] | None = None,
    *,
    revisar_ocr: bool = True,
) -> dict[str, Any] | None:
    """Vigilancia ligera en CPU (0% GPU): detecta buenas jugadas, derrotas o cambios fuertes de escena."""
    with _STREAM_LOCK:
        prev = _STREAM_FRAMES[-1] if _STREAM_FRAMES else None

    actual = actualizar_stream_keyframe(voz)
    if not actual:
        return None

    delta = 0.0
    b64_anterior = ""
    if prev is not None:
        delta = calcular_diferencia_visual(prev.get("thumb", b""), actual.get("thumb", b""))
        b64_anterior = str(prev.get("b64") or "")

    # 1. Revisión OCR rápida solo si hubo movimiento relevante o toca muestreo periódico
    if revisar_ocr and (delta >= 0.08 or prev is None):
        try:
            from app.voz import ocr_local

            if ocr_local.disponible():
                img_ocr = capturar_imagen(voz or {})
                if img_ocr is not None:
                    txt_ocr = ocr_local.extraer_texto(img_ocr)
                    ev_ocr = clasificar_evento_ocr(txt_ocr)
                    if ev_ocr is not None:
                        tipo_ev, etiqueta = ev_ocr
                        return {
                            "tipo": tipo_ev,
                            "etiqueta": etiqueta,
                            "delta": round(delta, 3),
                            "b64": actual["b64"],
                            "b64_anterior": b64_anterior,
                        }
        except Exception:
            pass

    # 2. Cambio fuerte de escena (nueva partida, pantalla de resultados, momento intenso)
    if delta >= 0.32:
        return {
            "tipo": "cambio_escena",
            "etiqueta": "CAMBIO_ESCENA",
            "delta": round(delta, 3),
            "b64": actual["b64"],
            "b64_anterior": b64_anterior,
        }
    return None


def obtener_ultimo_stream_keyframe(max_antiguedad_seg: float = 12.0) -> dict[str, Any] | None:
    """Obtiene el último fotograma transmitido en vivo si no ha expirado."""
    with _STREAM_LOCK:
        ts = float(_STREAM_CACHE.get("timestamp") or 0.0)
        b64 = _STREAM_CACHE.get("b64")
        if b64 and (time.time() - ts) <= max_antiguedad_seg:
            return dict(_STREAM_CACHE)
    return None


def capturar_chat_pantalla_lg(pregunta_chat: str = "Lee los comentarios visibles del chat") -> dict[str, Any]:
    """Captura específicamente la pantalla LG (donde Israel ubica el chat de seguidores) y extrae sus mensajes."""
    if not disponible():
        return {"encontrado": False, "motivo": "visión no disponible", "lineas_ocr": [], "b64": None}
    _asegurar_desktop_interactivo()

    tel = obtener_telemetria()
    monitores = tel.get("monitores", [])
    if not monitores:
        return {"encontrado": False, "motivo": "sin monitores detectados", "lineas_ocr": [], "b64": None}

    # Localizar el monitor LG
    mon_lg = None
    for m in monitores:
        nombre = str(m.get("nombre") or "").upper()
        device = str(m.get("device") or "").upper()
        if "LG" in nombre or "LG" in device:
            mon_lg = m
            break
    if mon_lg is None:
        # Fallback al primer monitor (en el setup de Israel es LG TV a la izquierda)
        mon_lg = monitores[0]

    bbox = (mon_lg.get("left", 0), mon_lg.get("top", 0), mon_lg.get("right", 1920), mon_lg.get("bottom", 1080))
    lineas_ocr: list[str] = []
    try:
        from app.voz import ocr_local
        lineas_ocr = ocr_local.extraer_texto_region(bbox=bbox, max_lineas=25)
    except Exception:
        lineas_ocr = []

    # Captura b64 de la pantalla LG
    b64_lg = None
    try:
        if ImageGrab is not None:
            img = ImageGrab.grab(bbox=bbox, all_screens=True)
            if img is not None:
                w, h = img.size
                lado = max(w, h)
                if lado > 768:
                    escala = 768 / float(lado)
                    nuevo = (max(1, int(w * escala)), max(1, int(h * escala)))
                    resample = getattr(getattr(__import__("PIL").Image, "Resampling", __import__("PIL").Image), "LANCZOS", 1)
                    img = img.resize(nuevo, resample)
                if img.mode not in ("RGB", "L"):
                    img = img.convert("RGB")
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=65, optimize=True)
                b64_lg = base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        pass

    return {
        "encontrado": True,
        "monitor": mon_lg.get("nombre", "LG"),
        "bbox": bbox,
        "lineas_ocr": lineas_ocr,
        "b64": b64_lg,
    }


