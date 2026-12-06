"""Capturas antiguas no se pueden afirmar como estado visual en vivo."""
from core import visual_grounding as vg


def test_detecta_correccion_explicita_de_juego():
    assert vg.detectar_correccion_visual("nunca abri valorant") == "valorant"
    assert vg.detectar_correccion_visual("no estaba jugando Rocket League todo el dia") == "Rocket League"
    assert vg.detectar_correccion_visual("jamás tuve abierto Valorant") == "Valorant"


def test_no_confunde_frases_negativas_normales():
    assert vg.detectar_correccion_visual("no era capaz de manejar Spotify") is None
    assert vg.detectar_correccion_visual("no pude controlar Spotify sin afectar otros reproductores") is None


def test_seguimiento_corto_sin_captura_apunta_a_descripcion_antigua():
    assert vg.es_seguimiento_sin_captura(
        "¿Qué es lo que?", "Te vi en el menú de Valorant con la opción Doubles."
    )
    assert not vg.es_seguimiento_sin_captura("¿Qué hora es?", "Te vi en el menú de Valorant.")
    assert not vg.es_seguimiento_sin_captura("¿Qué es lo que?", "Va, ya puse la playlist.")


def test_historial_sin_reclamo_quita_solo_la_afirmacion_corregida():
    historial = [
        {"role": "user", "content": "¿Qué ves?"},
        {"role": "assistant", "content": "Veo que tienes abierto Valorant."},
        {"role": "assistant", "content": "Puse la canción en Spotify."},
    ]

    filtrado = vg.historial_sin_reclamo(historial, "valorant")

    assert len(filtrado) == 2
    assert all("Valorant" not in str(h["content"]) for h in filtrado)


def test_marcar_historial_visual_antiguo_no_toca_otras_respuestas():
    historial = [
        {"role": "assistant", "content": "Veo que tienes abierto Valorant."},
        {"role": "assistant", "content": "Abrí la búsqueda en Spotify."},
    ]

    marcado = vg.marcar_historial_visual_antiguo(historial)

    assert marcado[0]["content"].startswith("[CAPTURA ANTERIOR")
    assert marcado[1]["content"] == "Abrí la búsqueda en Spotify."


def test_respuestas_no_afirman_estado_actual():
    correccion = vg.respuesta_correccion_visual("valorant")
    seguimiento = vg.respuesta_seguimiento_sin_captura()

    assert "perdón" in correccion.lower()
    assert "captura anterior" in correccion.lower()
    assert "ahora" not in correccion.lower()
    assert "captura nueva" in seguimiento.lower()


def test_desde_captura_acepta_base64_crudo_de_vision_local(monkeypatch):
    from core import evidencia_visual

    monkeypatch.setattr(evidencia_visual, "_monitores_visibles", lambda: (1,))
    ev = evidencia_visual.desde_captura("/9j/4AAQSkZJRgABAQAAAQABAAD==")
    assert ev.estado_actual_autorizado is True
    assert ev.fresca_y_autorizada is True
    assert ev.b64 is not None and ev.b64.startswith("data:image/jpeg;base64,")
    assert ev.monitores_autorizados == (1,)


def test_ttl_captura_soporta_analisis_vision_largo(monkeypatch):
    import time
    from core import evidencia_visual

    monkeypatch.setattr(evidencia_visual, "_monitores_visibles", lambda: (1,))
    ev = evidencia_visual.EvidenciaVisual(
        b64="data:image/jpeg;base64,/9j/test",
        timestamp=time.time() - 18.0,
        monitores_autorizados=(1,),
        origen="captura",
    )
    assert ev.estado_actual_autorizado is True
    assert ev.fresca_y_autorizada is True


def test_detector_eventos_en_vivo_jugadas_y_delta():
    from app.voz import vision_local

    assert vision_local.clasificar_evento_ocr("TEAM VICTORY! MVP Israel") == ("buena_jugada", "VICTORY")
    assert vision_local.clasificar_evento_ocr("PENTAKILL en mid") == ("buena_jugada", "PENTAKILL")
    assert vision_local.clasificar_evento_ocr("YOU DIED") == ("derrota", "YOU DIED")
    assert vision_local.clasificar_evento_ocr("Menú principal de opciones") is None

    a = bytes([10] * 576)
    b = bytes([10] * 576)
    c = bytes([210] * 576)
    assert vision_local.calcular_diferencia_visual(a, b) == 0.0
    assert vision_local.calcular_diferencia_visual(a, c) > 0.7
