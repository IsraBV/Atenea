"""Regresiones del control total del Orbe: paleta ampliada y color por voz/chat.

Israel pidió que Atenea maneje ella misma el color de su esfera, que la paleta
no se quede en pensativa/serena, y que cuando cambie el color diga cuánto dura.
 Todo se resuelve en memoria y 100 % local: ni procesos, ni GPU, ni red.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from brain.rules import CerebroReglas
from core import estado_orbe
from core.permissions import Config, Permisos
from core.schemas import validar
from skills.orbe import control_orbe

pytestmark = pytest.mark.interfaz


@pytest.fixture(autouse=True)
def _orbe_limpio():
    estado_orbe.limpiar()
    yield
    estado_orbe.limpiar()


# --------------------------------------------------------------------------
# Paleta y alias
# --------------------------------------------------------------------------

def test_paleta_ampliada_diez_estados_con_color():
    esperados = {
        "serena": "#00e5ff",
        "pensativa": "#ec4899",
        "alegre": "#fbbf24",
        "triste": "#60a5fa",
        "enojada": "#ff1744",
        "sorpresa": "#22d3ee",
        "curiosa": "#34d399",
        "orgullosa": "#a78bfa",
        "tierna": "#fb7185",
        "nerviosa": "#fb923c",
    }
    assert set(estado_orbe.PALETA_ORBE) == set(esperados)
    for clave, color in esperados.items():
        assert estado_orbe.PALETA_ORBE[clave]["color"] == color
        assert estado_orbe.PALETA_ORBE[clave]["etiqueta"]
        assert estado_orbe.PALETA_ORBE[clave]["descripcion"]


def test_resolver_emocion_alias_y_compuestos():
    assert estado_orbe.resolver_emocion("rojo") == "enojada"
    assert estado_orbe.resolver_emocion("Firme") == "enojada"
    assert estado_orbe.resolver_emocion("azul marino") == "triste"
    assert estado_orbe.resolver_emocion("oro") == "alegre"
    assert estado_orbe.resolver_emocion("morado") == "pensativa"
    assert estado_orbe.resolver_emocion("cian") == "serena"
    assert estado_orbe.resolver_emocion("cian eléctrico") == "sorpresa"
    assert estado_orbe.resolver_emocion("verde esmeralda") == "curiosa"
    assert estado_orbe.resolver_emocion("violeta") == "orgullosa"
    assert estado_orbe.resolver_emocion("rosa") == "tierna"
    assert estado_orbe.resolver_emocion("naranja") == "nerviosa"
    assert estado_orbe.resolver_emocion("automático") == "automatico"
    # Nunca adivina: una palabra sin color conocido no activa nada.
    assert estado_orbe.resolver_emocion("música") == ""


def test_emocion_en_texto_prefiere_compuesto_sobre_simple():
    assert estado_orbe.emocion_en_texto("pon tu esfera en cian eléctrico") == "sorpresa"
    assert estado_orbe.emocion_en_texto("esfera verde esmeralda") == "curiosa"
    assert estado_orbe.emocion_en_texto("esfera en rojo 45 segundos") == "enojada"


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("45 segundos", 45),
        ("durante 2 minutos", 120),
        ("por 90 s", 90),
        ("fija el color 99999 segundos", 600),  # tope de seguridad
        ("sin duración", 0),
    ],
)
def test_duracion_en_texto(texto, esperado):
    assert estado_orbe.duracion_en_texto(texto) == esperado


# --------------------------------------------------------------------------
# Cerebro y esquema (voice / chat)
# --------------------------------------------------------------------------

def test_reglas_capturan_color_y_duracion():
    cerebro = CerebroReglas()
    prop = cerebro.interpretar("pon tu esfera en rojo 45 segundos")
    assert prop is not None
    assert prop.accion == "control_orbe"
    assert prop.parametros == {"emocion": "enojada", "duracion": 45}

    prop = cerebro.interpretar("cambia el color de tu orbe a verde 2 minutos")
    assert prop is not None
    assert prop.parametros["emocion"] == "curiosa"
    assert prop.parametros["duracion"] == 120


def test_reglas_devuelven_modo_automatico():
    prop = CerebroReglas().interpretar("deja tu orbe en automático")
    assert prop is not None
    assert prop.accion == "control_orbe"
    assert prop.parametros == {"emocion": "automatico", "duracion": 0}


def test_reglas_no_capturan_preguntas_ni_platica():
    cerebro = CerebroReglas()
    for texto in (
        "¿por qué tu orbe está rojo?",
        "cómo va tu esfera",
        "me gustó el color rojo de tu esfera",
        "pon tu esfera en un color que no conozco",
    ):
        prop = cerebro.interpretar(texto)
        assert prop is None or prop.accion != "control_orbe"


def test_esquema_valida_color_y_duracion():
    params = validar("control_orbe", {"emocion": "cian eléctrico", "duracion": "45 segundos"})
    assert params.emocion == "sorpresa"
    assert params.duracion == 45
    automatico = validar("control_orbe", {"emocion": "automático", "duracion": 0})
    assert automatico.emocion == "automatico"
    with pytest.raises(Exception):
        validar("control_orbe", {"emocion": "color inexistente"})


# --------------------------------------------------------------------------
# Skill + estado compartido
# --------------------------------------------------------------------------

def test_skill_fija_color_y_dice_duracion():
    permisos = Permisos(Config())
    params = validar("control_orbe", {"emocion": "rojo", "duracion": 45})
    mensaje = control_orbe(params, permisos)
    assert "45 segundos" in mensaje
    assert "rojo" in mensaje.lower()
    vigente = estado_orbe.estado_vigente()
    assert vigente is not None
    assert vigente["emocion"] == "enojada"
    assert vigente["color"] == "#ff1744"
    assert 44 <= vigente["segundos"] <= 45


def test_skill_modo_automatico_limpia_estado():
    estado_orbe.fijar("verde", 30)
    assert estado_orbe.estado_vigente() is not None
    mensaje = control_orbe(
        validar("control_orbe", {"emocion": "automatico", "duracion": 0}),
        Permisos(Config()),
    )
    assert "automático" in mensaje.lower()
    assert estado_orbe.estado_vigente() is None


def test_estado_expira_y_vuelve_al_modo_automatico(monkeypatch):
    reloj = [1000.0]
    monkeypatch.setattr(estado_orbe.time, "time", lambda: reloj[0])
    estado_orbe.fijar("tierna", 12)
    assert estado_orbe.estado_vigente()["segundos"] == 12
    reloj[0] += 13
    assert estado_orbe.estado_vigente() is None


def test_color_fijado_manda_sobre_la_emocion_automatica():
    estado_orbe.fijar("naranja", 30)
    emocion, segundos = estado_orbe.resolver_respuesta("qué bien que todo salió perfecto 🎉")
    assert emocion == "nerviosa"
    assert 1 <= segundos <= 30
    estado_orbe.limpiar()
    emocion, segundos = estado_orbe.resolver_respuesta("qué bien que todo salió perfecto 🎉")
    assert emocion == "alegre"
    # Sin orden, la emocion es reactiva: no fija el orbe ni bloquea "Escuchando".
    assert segundos == 0


# --------------------------------------------------------------------------
# Backend y TTS usan la misma paleta
# --------------------------------------------------------------------------

def detectar_emocion_texto():
    from api.local_server import detectar_emocion_texto as detectar

    return detectar


def test_detectar_emociones_nuevas_y_etiquetas():
    detectar = detectar_emocion_texto()
    assert detectar("¡Wow, qué asombro! 😱") == "sorpresa"
    assert detectar("Estoy explorando con interés, bien curiosa.") == "curiosa"
    assert detectar("Bien hecho, qué orgullosa estoy de ese logro.") == "orgullosa"
    assert detectar("Te mando un abrazo con cariño, tierna.") == "tierna"
    assert detectar("Ando nerviosa y ansiosa por el resultado.") == "nerviosa"
    assert detectar("[emocion: orgullosa] Ya terminamos.") == "orgullosa"


def test_etiqueta_se_captura_antes_de_sanitizar():
    from api.local_server import emocion_y_duracion_respuesta
    from skills.apps import sanitizar_texto_salida

    original = "[emocion: tierna] Te mando un abrazo."
    emocion, duracion = emocion_y_duracion_respuesta(original)
    assert emocion == "tierna"
    assert duracion == 0  # reactiva, no fijada por orden
    assert "[emocion:" not in sanitizar_texto_salida(original)


def test_perfiles_de_voz_cubren_toda_la_paleta():
    from app.voz.tts_local import PERFILES_EMOCIONALES, obtener_perfil_emocional

    assert set(PERFILES_EMOCIONALES) == set(estado_orbe.PALETA_ORBE)
    for clave in estado_orbe.PALETA_ORBE:
        perfil = obtener_perfil_emocional(clave)
        assert perfil["emocion"] == clave

    for clave in ("sorpresa", "curiosa", "orgullosa", "tierna", "nerviosa"):
        perfil = obtener_perfil_emocional(f"[emocion: {clave}] Hola.")
        assert perfil["emocion"] == clave


# --------------------------------------------------------------------------
# Panel: CSS, configuración y contador
# --------------------------------------------------------------------------

def test_panel_incluye_paleta_y_duracion_visible():
    html = (Path(__file__).resolve().parents[1] / "api" / "panel" / "index.html").read_text(encoding="utf-8")
    for clave in ("sorpresa", "curiosa", "orgullosa", "tierna", "nerviosa"):
        assert f".jarvis-orb.{clave}" in html
        assert f".emocion-badge.{clave}" in html
    assert "orbe-duracion" in html
    assert "duracion_emocion" in html
    assert "respetarFijado" in html
    assert "actualizarBotonParada(true, false)" in html
