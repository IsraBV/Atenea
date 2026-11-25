"""Pruebas del Orbe Emocional estilo Jarvis y Faster-Whisper Large-V3-Turbo (Atenea 2.0)."""
from __future__ import annotations

import re
from pathlib import Path
from app.voz import stt_local
from core import config_panel


def test_whisper_turbo_normalizacion_modelo() -> None:
    """Verifica que las variantes de nombre de modelo se normalicen a large-v3-turbo."""
    assert stt_local._normalizar_nombre_modelo("faster-whisper-large-v3-turbo") == "large-v3-turbo"
    assert stt_local._normalizar_nombre_modelo("large-v3-turbo") == "large-v3-turbo"
    assert stt_local._normalizar_nombre_modelo("turbo") == "large-v3-turbo"
    assert stt_local._normalizar_nombre_modelo("whisper-turbo") == "large-v3-turbo"
    assert stt_local._normalizar_nombre_modelo("") == "large-v3-turbo"
    assert stt_local._normalizar_nombre_modelo(None) == "large-v3-turbo"


def test_config_voz_incluye_stt_modelo_large_v3_turbo() -> None:
    """Verifica que el modelo por defecto en la configuración sea large-v3-turbo."""
    voz = config_panel.leer_voz()
    assert "stt_modelo" in voz
    assert voz["stt_modelo"] == "large-v3-turbo"


def test_stt_obtener_modelo_instancia_turbo() -> None:
    """Verifica que _obtener_modelo_faster_whisper cargue correctamente large-v3-turbo."""
    modelo = stt_local._obtener_modelo_faster_whisper("large-v3-turbo")
    assert modelo is not None
    assert stt_local._NOMBRE_MODELO_WHISPER == "large-v3-turbo"


def test_detectar_emociones_orbe() -> None:
    """Verifica la clasificación de los 5 estados emocionales de Atenea."""
    from api.local_server import detectar_emocion_texto

    # 🔴 Enojada / Firme
    msg_rojo_1 = "Alerta de seguridad: comando prohibido y bloqueado por peligro inaceptable."
    msg_rojo_2 = "Alto, no puedo permitir esa acción bajo ninguna circunstancia."

    # 🔵 Triste / Melancólica
    msg_azul_1 = "Lo siento mucho, lamentablemente ocurrió una pena y fallo en la conexión."
    msg_azul_2 = "Qué lástima, me da mucha pena no haber podido concretar la tarea."

    # 🟡 Alegre / Entusiasta
    msg_amarillo_1 = "¡Excelente! Victoria y éxito total en la partida, qué genial 🎉"
    msg_amarillo_2 = "¡Claro que sí! Con mucho gusto, quedó súper perfecto y maravilloso."

    # 🟣 Pensativa / Duda
    msg_morado_1 = "Hmm... déjame revisar y analizar las opciones con cuidado 🤔"
    msg_morado_2 = "Veamos, evaluando y contemplando cuál es la mejor alternativa."

    # 🟢 Serena / Lista
    msg_verde_1 = "Atenea lista para tus órdenes en el escritorio."
    msg_verde_2 = "El archivo se ha sincronizado correctamente en el almacenamiento local."

    assert detectar_emocion_texto(msg_rojo_1) == "enojada"
    assert detectar_emocion_texto(msg_rojo_2) == "enojada"
    assert detectar_emocion_texto(msg_azul_1) == "triste"
    assert detectar_emocion_texto(msg_azul_2) == "triste"
    assert detectar_emocion_texto(msg_amarillo_1) == "alegre"
    assert detectar_emocion_texto(msg_amarillo_2) == "alegre"
    assert detectar_emocion_texto(msg_morado_1) == "pensativa"
    assert detectar_emocion_texto(msg_morado_2) == "pensativa"
    assert detectar_emocion_texto(msg_verde_1) == "serena"
    assert detectar_emocion_texto(msg_verde_2) == "serena"

    # Verificación de etiquetas explícitas [emocion: <estado>] emitidas por Atenea
    assert detectar_emocion_texto("[emocion: alegre] ¡Qué onda Israel! Todo salió perfecto.") == "alegre"
    assert detectar_emocion_texto("[emocion: firme] Alto ahí, no podemos hacer eso.") == "enojada"
    assert detectar_emocion_texto("[emocion: triste] Qué lástima, me dio mucha pena.") == "triste"
    assert detectar_emocion_texto("[emocion: pensativa] Analizando los datos del sistema...") == "pensativa"
    assert detectar_emocion_texto("[emocion: serena] Atenea en línea y lista.") == "serena"


def test_sanitizacion_etiquetas_emocion() -> None:
    """Verifica que las etiquetas [emocion: ...] se limpien tanto para la pantalla como para el motor de voz TTS."""
    from skills.apps import sanitizar_texto_salida
    from app.voz.tts_local import limpiar_texto_para_tts

    texto_origen = "[emocion: alegre] ¡Hola Israel! Todo quedó listo."
    limpio_pantalla = sanitizar_texto_salida(texto_origen)
    limpio_voz = limpiar_texto_para_tts(texto_origen)

    assert "[emocion:" not in limpio_pantalla
    assert "¡Hola Israel! Todo quedó listo." in limpio_pantalla
    assert "[emocion:" not in limpio_voz
    assert "Hola Israel! Todo quedó listo." in limpio_voz or "¡Hola Israel! Todo quedó listo." in limpio_voz


def test_orbe_html_y_css_estilo_jarvis() -> None:
    """Verifica que el panel web incluya la arquitectura completa del Orbe Emocional estilo Jarvis y el Modo Esfera."""
    html_path = Path(__file__).resolve().parents[1] / "api" / "panel" / "index.html"
    assert html_path.exists()
    contenido = html_path.read_text(encoding="utf-8")

    # 1. Esfera más grande (52px en topbar, núcleo de 24px, 70px de altura en stage-topbar)
    assert ".jarvis-orb" in contenido
    assert "width: 52px;" in contenido
    assert "height: 52px;" in contenido
    assert "width: 24px;" in contenido # Núcleo ampliado
    assert "height: 70px;" in contenido # stage-topbar

    # 2. Clases y estados emocionales
    assert ".jarvis-orb.serena" in contenido
    assert ".jarvis-orb.pensando" in contenido
    assert ".jarvis-orb.alegre" in contenido
    assert ".jarvis-orb.triste" in contenido
    assert ".jarvis-orb.enojada" in contenido

    # 3. Anillos orbitales y cortes afilados para modo enojada
    assert ".orb-ring.ring-1" in contenido
    assert ".orb-ring.ring-2" in contenido
    assert ".orb-ring.ring-3" in contenido
    assert ".orb-ring.ring-afilado" in contenido
    assert "orbSpinAfilado" in contenido

    # 4. Paleta exacta solicitada
    # 🔴 Carmesí / rubí neón
    assert "#ff0055" in contenido or "#e11d48" in contenido
    # 🔵 Azul marino profundo / violeta apagado
    assert "#1e3a8a" in contenido
    # 🟡 Oro brillante / ámbar solar
    assert "#fbbf24" in contenido or "#f59e0b" in contenido
    # 🟣 Tonos magenta y cian ondulante
    assert "#d946ef" in contenido or "#ff00aa" in contenido
    # 🟢 Cian y púrpura armónico habitual
    assert "#00e5ff" in contenido and "#7c5cff" in contenido

    # 5. Modo Esfera inmersivo (reemplazo del modal de pruebas: pantalla limpia centrada en la esfera)
    assert 'id="modo-esfera-overlay"' in contenido
    assert 'id="orbe-modo-esfera"' in contenido
    assert 'id="btn-cerrar-modo-esfera"' in contenido
    assert 'id="modo-esfera-badge"' in contenido
    assert 'id="modo-esfera-subtitulo"' in contenido
    assert 'id="input-modo-esfera"' in contenido
    assert 'id="orbe-emocion-badge"' in contenido
    assert "faster-whisper-large-v3-turbo" in contenido

    # 6. Reacciones sutiles al hablar
    assert "orbHablandoSutil" in contenido
    assert "orbAuraRespiroSutil" in contenido
    assert ".jarvis-orb.orbe-inmersivo" in contenido
