"""Pruebas unitarias para nombres reales de hardware en monitores,
flujo de planeación previa en tareas y guiones, y escenas de OBS Studio.
"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.voz.vision_local import obtener_contexto_pantallas
from brain.qwen import CerebroQwen, _PATRONES_CONVERSACION_NARRATIVA
from core.orchestrator import Orquestador
from core.schemas import Propuesta, ParamConversacion


def test_patrones_conversacion_narrativa_incluyen_confirmaciones():
    """Verifica que frases de confirmación o continuación mantengan el contexto conversacional."""
    frases_positivas = [
        "A ver, pues ásmelo",
        "hazmelo porfa",
        "házmelo",
        "hazlo ya",
        "adelante con el plan",
        "dale, procede",
        "continúa con el guion",
        "está bien, ármalo",
    ]
    for f in frases_positivas:
        assert bool(_PATRONES_CONVERSACION_NARRATIVA.search(f)), f"Fallo al reconocer '{f}'"


def test_qwen_aumenta_tokens_para_tareas_y_guiones():
    """Verifica que solicitudes de tareas, guiones o presentaciones reciban presupuesto de tokens alto."""
    cerebro = CerebroQwen()
    cliente = MagicMock()
    cliente.config.habilitado = True
    cliente.config.max_tokens = 1500
    cliente.config.temperatura = 0.7
    cerebro._cliente_activo = MagicMock(return_value=cliente)
    cerebro._texto_respuesta_detalle = MagicMock(return_value={"texto": "Guion completo..."})

    # Tarea / Guion
    cerebro.conversar_detalle(
        "Hazme un guion en inglés para speaking de causativos de 2 minutos",
        historial=[],
    )
    # Debe haber llamado a _texto_respuesta_detalle con max_tokens >= 500 y hasta 2048
    args = cerebro._texto_respuesta_detalle.call_args[0]
    tokens_usados = args[3]
    assert tokens_usados >= 1000, f"Se esperaban >= 1000 tokens para tarea/guion, se obtuvo {tokens_usados}"

    # Saludo corto casual
    cerebro.conversar_detalle(
        "hola cómo estás",
        historial=[],
    )
    args_corto = cerebro._texto_respuesta_detalle.call_args[0]
    tokens_corto = args_corto[3]
    assert tokens_corto <= 450, f"Se esperaban <= 450 tokens para saludo casual, se obtuvo {tokens_corto}"

    # Una pregunta normal (no un saludo) no debe cortarse a 450 tokens:
    # era el motivo por el que las respuestas parecían limitadas.
    cerebro.conversar_detalle(
        "¿Podrías investigarme los partidos de hoy?",
        historial=[],
    )
    args_pregunta = cerebro._texto_respuesta_detalle.call_args[0]
    tokens_pregunta = args_pregunta[3]
    assert tokens_pregunta >= 1000, f"Se esperaba presupuesto completo, se obtuvo {tokens_pregunta}"


def test_orquestador_mantiene_historial_en_confirmacion():
    """Verifica que el orquestador no deseche el historial cuando hay continuación conversacional."""
    orq = Orquestador()
    orq._responder_conversacion = MagicMock(return_value="Aquí tienes el guion completo de causativos...")

    propuesta = Propuesta(
        accion="conversacion",
        parametros={"texto": "A ver, pues ásmelo"},
        confianza=0.9,
    )

    historial_previo = [
        {"role": "user", "content": "Necesito un guion de 2 minutos sobre causativos"},
        {"role": "assistant", "content": "Tengo este plan: 1. Intro, 2. Ejemplos, 3. Cierre. ¿Te late?"},
    ]

    resultado = orq.ejecutar_propuesta(
        propuesta,
        origen_voz=False,
        historial=historial_previo,
    )

    assert orq._responder_conversacion.called
    llamada_historial = orq._responder_conversacion.call_args[1].get("historial")
    assert llamada_historial == historial_previo
    assert "guion completo" in getattr(resultado, "mensaje", "")


def test_obtener_contexto_pantallas_incluye_nombres_hardware(monkeypatch):
    """Verifica que las etiquetas de monitores incluyan el nombre de hardware de EDID."""
    monitores_falsos = [
        {"nombre": "LG TV", "left": -1366, "top": 149, "right": 0, "bottom": 917, "ancho": 1366, "alto": 768},
        {"nombre": "MSI MAG 244F", "left": 0, "top": 0, "right": 1920, "bottom": 1080, "ancho": 1920, "alto": 1080},
        {"nombre": "IBM L171", "left": 1920, "top": 56, "right": 3200, "bottom": 1080, "ancho": 1280, "alto": 1024},
    ]

    monkeypatch.setattr(
        "app.voz.vision_local.obtener_telemetria",
        lambda: {
            "monitores": monitores_falsos,
            "activa": "",
            "ventanas_por_monitor": {},
        },
    )
    monkeypatch.setattr("app.voz.vision_local.cargar_monitores_visibles", lambda: {0, 1, 2})

    ctx = obtener_contexto_pantallas()
    assert "LG TV (Izquierdo)" in ctx
    assert "MSI MAG 244F (Centro / Principal)" in ctx
    assert "IBM L171 (Derecho)" in ctx


def test_reemplazar_urls_por_nombre_natural():
    """Verifica que las URLs técnicas se transformen en nombres comunes y se limpien frases de la URL."""
    from skills.apps import reemplazar_urls_por_nombre_natural
    texto_con_url = "La pestaña activa es de YouTube y la URL dice claramente `youtube.com/watch?v=2t8qQdFSH`."
    limpio = reemplazar_urls_por_nombre_natural(texto_con_url)
    assert "youtube.com" not in limpio
    assert "watch?v=" not in limpio
    assert "YouTube" in limpio

    texto_https = "Abriendo https://www.twitch.tv/streamer y https://discord.com"
    limpio_https = reemplazar_urls_por_nombre_natural(texto_https)
    assert "https://" not in limpio_https
    assert "Twitch" in limpio_https
    assert "Discord" in limpio_https


def test_acuse_abrir_app_dice_solo_nombre():
    """Verifica que al abrir una web o app, el acuse devuelva directamente el nombre limpio (ej. 'YouTube', 'Discord')."""
    from core.ack import acuse_para
    assert acuse_para("abrir_aplicacion", {"app": "chrome", "argumento": "https://youtube.com"}) == "YouTube"
    assert acuse_para("abrir_aplicacion", {"app": "spotify"}) == "Spotify"
    assert acuse_para("abrir_aplicacion", {"app": "discord"}) == "Discord"


def test_qwen_aumenta_tokens_para_consultas_visuales():
    """Verifica que consultas de visión ('qué ves', imágenes) reciban presupuesto de tokens alto."""
    cerebro = CerebroQwen()
    cliente = MagicMock()
    cliente.config.habilitado = True
    cliente.config.max_tokens = 1500
    cliente.config.temperatura = 0.7
    cerebro._cliente_activo = MagicMock(return_value=cliente)
    cerebro._texto_respuesta_detalle = MagicMock(return_value={"texto": "En YouTube tienes puesto un video..."})

    cerebro.conversar_detalle(
        "Me puedes decir que es lo que ves ahorita.",
        historial=[],
    )
    args = cerebro._texto_respuesta_detalle.call_args[0]
    tokens_usados = args[3]
    assert tokens_usados >= 1000, f"Se esperaban >= 1000 tokens para consulta visual, se obtuvo {tokens_usados}"

