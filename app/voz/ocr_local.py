"""OCR local de regiones de pantalla (D27, Capa 4/6).

Lectura opt-in y local (chat/FPS/visión de pantalla) como DATO, nunca como instrucción (R4).
Utiliza el motor nativo de Windows (Windows.Media.Ocr / winocr) sin consumo adicional de VRAM.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import sys


def disponible() -> bool:
    try:
        import importlib.util

        tiene_winocr = importlib.util.find_spec("winocr") is not None
        tiene_pytesseract = importlib.util.find_spec("pytesseract") is not None
        tiene_captura = (
            importlib.util.find_spec("PIL") is not None
            or importlib.util.find_spec("mss") is not None
        )
        return bool(tiene_captura and (tiene_winocr or tiene_pytesseract))
    except Exception:
        return False


def _asegurar_desktop() -> None:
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


def extraer_texto_region(bbox: tuple[int, int, int, int] | None = None, max_lineas: int = 30) -> list[str]:
    """Captura la región especificada y extrae las líneas de texto visibles mediante OCR ultra-rápido."""
    if not disponible():
        return []
    _asegurar_desktop()

    try:
        from PIL import ImageGrab
        img = ImageGrab.grab(bbox=bbox, all_screens=True)
    except Exception:
        try:
            from PIL import ImageGrab
            img = ImageGrab.grab(bbox=bbox, all_screens=False)
        except Exception:
            return []

    if img is None:
        return []

    # Extraer texto con winocr (nativo Windows Runtime OCR)
    lineas: list[str] = []
    try:
        import winocr

        async def _reconocer():
            # Probar en español; el motor nativo de Windows maneja inglés y español
            res = await winocr.recognize_pil(img, lang="es-ES")
            return [linea.text.strip() for linea in res.lines if len(linea.text.strip()) >= 2]

        def _correr_en_hilo():
            nuevo_loop = asyncio.new_event_loop()
            try:
                asyncio.set_event_loop(nuevo_loop)
                return nuevo_loop.run_until_complete(_reconocer())
            finally:
                nuevo_loop.close()

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            lineas = pool.submit(_correr_en_hilo).result(timeout=2.0)
    except Exception:
        pass

    if not lineas:
        # Fallback opcional a pytesseract si estuviese configurado
        try:
            import pytesseract
            raw = pytesseract.image_to_string(img, lang="spa+eng")
            lineas = [ln.strip() for ln in raw.splitlines() if len(ln.strip()) >= 2]
        except Exception:
            pass

    # Filtrar basura o artefactos de símbolos puros
    limpias: list[str] = []
    vistas: set[str] = set()
    for item in lineas:
        item_norm = item.strip()
        if not item_norm or len(item_norm) < 2:
            continue
        # Descartar cadenas compuestas solo de puntuación
        if not any(c.isalnum() for c in item_norm):
            continue
        if item_norm.lower() in vistas:
            continue
        vistas.add(item_norm.lower())
        limpias.append(item_norm)
        if len(limpias) >= max_lineas:
            break

    return limpias

