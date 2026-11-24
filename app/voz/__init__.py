"""Periféricos de voz y modo juego (D27): TTS/STT/overlay/OCR locales.

Todo es opt-in, local y sin nube. La voz es un canal de entrada/salida de
texto: Gemma propone (D28) y el orquestador valida/confirma/ejecuta (D5/R4).
"""
from __future__ import annotations

from typing import Any


def estado_perifericos(voz: dict[str, Any]) -> dict[str, Any]:
    from app.voz import stt_local, tts_local

    tts = tts_local.disponible()
    stt = stt_local.disponible()
    # Overlay/OCR: disponibilidad de backend se reporta por sus módulos si existen.
    overlay_ok = False
    ocr_ok = False
    try:
        import tkinter  # noqa: F401

        overlay_ok = True
    except Exception:
        overlay_ok = False
    try:
        from app.voz import ocr_local

        ocr_ok = bool(ocr_local.disponible())
    except Exception:
        ocr_ok = False
    try:
        from app.voz import vision_local

        vision_ok = bool(vision_local.disponible())
    except Exception:
        vision_ok = False
    return {
        "voz": voz,
        "disponible": {
            "tts": tts,
            "stt": stt,
            "overlay": overlay_ok,
            "ocr": ocr_ok,
            "vision": vision_ok,
        },
    }
