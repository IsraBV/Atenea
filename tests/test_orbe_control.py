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


# --------------------------------------------------------------------------
# Atenea decide su color sola y el panel lo ve aunque hable por el overlay
# --------------------------------------------------------------------------

def test_atenea_puede_fijar_su_color_con_marca_invisible():
    marca = "[orbe: tierna, 25] ¿Ves? Me puse rosa porque me dio ternura."
    fijado = estado_orbe.aplicar_marca_orbe(marca)
    assert fijado is not None
    assert fijado["emocion"] == "tierna"
    assert fijado["segundos"] == 25
    vigente = estado_orbe.estado_vigente()
    assert vigente is not None
    assert vigente["color"] == "#fb7185"
    assert 24 <= vigente["segundos"] <= 25

    estado_orbe.limpiar()
    por_defecto = estado_orbe.aplicar_marca_orbe("[orbe: orgullosa]")
    assert por_defecto["segundos"] == estado_orbe.duracion_por_defecto("orgullosa")


def test_marca_invisible_nunca_adivina_un_color():
    assert estado_orbe.aplicar_marca_orbe("sin marca") is None
    assert estado_orbe.aplicar_marca_orbe("[orbe: inexistente, 20]") is None
    assert estado_orbe.aplicar_marca_orbe("[orbe: automático, 20]") is None
    assert estado_orbe.estado_vigente() is None


def test_atenea_puede_decir_su_color_en_texto_natural():
    fijado = estado_orbe.aplicar_declaracion_orbe(
        "¡A la orden! Me entró un momento de nostalgia, así que me puse azul marino por 30 segundos."
    )
    assert fijado is not None
    assert fijado["emocion"] == "triste"
    assert fijado["color"] == "#60a5fa"
    assert fijado["segundos"] == 30

    estado_orbe.limpiar()
    sin_duracion = estado_orbe.aplicar_declaracion_orbe("Me pongo verde esmeralda.")
    assert sin_duracion is not None
    assert sin_duracion["emocion"] == "curiosa"
    assert sin_duracion["segundos"] == estado_orbe.duracion_por_defecto("curiosa")


def test_declaracion_natural_no_confunde_platica_ni_negacion():
    for texto in (
        "Me gustó el color rojo de tu esfera.",
        "¿Por qué tu orbe está rojo?",
        "No me puse rojo, fue un malentendido.",
        "Me puse a revisar el archivo y vi que está en rojo.",
    ):
        estado_orbe.limpiar()
        assert estado_orbe.aplicar_declaracion_orbe(texto) is None
        assert estado_orbe.estado_vigente() is None


def test_marca_invisible_no_se_muestra_ni_se_lee_en_voz():
    from api.local_server import asegurar_duracion_dicha
    from app.voz.tts_local import limpiar_texto_para_tts
    from skills.apps import sanitizar_texto_salida

    original = "[orbe: curiosa, 30] Me entró curiosidad."
    assert "[orbe:" not in sanitizar_texto_salida(original)
    assert "[orbe:" not in limpiar_texto_para_tts(original)
    assert "30 segundos" in asegurar_duracion_dicha("Me entró curiosidad.", 30)
    assert asegurar_duracion_dicha("Me quedo 30 segundos así.", 30) == "Me quedo 30 segundos así."


def test_respuesta_con_marca_devuelve_emocion_y_duracion():
    from api.local_server import emocion_y_duracion_respuesta

    emocion, duracion = emocion_y_duracion_respuesta(
        "[orbe: sorpresa, 15] ¡Vaya, me sorprendió!"
    )
    assert emocion == "sorpresa"
    assert 14 <= duracion <= 15


def test_reaccion_automatica_tambien_se_publica_para_el_panel(monkeypatch):
    reloj = [2000.0]
    monkeypatch.setattr(estado_orbe.time, "time", lambda: reloj[0])
    estado_orbe.resolver_respuesta("qué bien que todo salió perfecto 🎉")
    estado = estado_orbe.estado_para_panel()
    assert estado["emocion"] == "alegre"
    assert estado["fijado"] is False
    assert estado["duracion"] == 0
    version = estado["version"]

    reloj[0] += 9
    estado = estado_orbe.estado_para_panel()
    assert estado["emocion"] == "serena"
    assert estado["version"] > version


def test_endpoint_estado_orbe_refleja_color_fijado():
    from fastapi.testclient import TestClient

    from api.local_server import crear_app

    cliente = TestClient(crear_app(token="prueba-orbe"))
    headers = {"X-Atenea-Token": "prueba-orbe"}
    assert cliente.get("/orbe/estado").status_code == 401
    estado_orbe.fijar("violeta", 40)
    r = cliente.get("/orbe/estado", headers=headers)
    assert r.status_code == 200
    assert r.json()["emocion"] == "orgullosa"
    assert r.json()["color"] == "#a78bfa"
    assert r.json()["fijado"] is True
    assert 39 <= r.json()["duracion"] <= 40
    estado_orbe.limpiar()
    r = cliente.get("/orbe/estado", headers=headers)
    assert r.json()["fijado"] is False
    assert r.json()["emocion"] == "serena"


def test_panel_y_prompt_autorizan_el_control_autonomo():
    html = (Path(__file__).resolve().parents[1] / "api" / "panel" / "index.html").read_text(encoding="utf-8")
    assert "/orbe/estado" in html
    assert "_versionOrbeServidor" in html
    from brain.qwen import _SISTEMA, _SISTEMA_CONVERSA

    assert "[orbe: <emocion>, <segundos>]" in _SISTEMA_CONVERSA
    assert "[orbe: <emocion>, <segundos>]" in _SISTEMA


def test_control_esfera_mover_tamano_y_marcas():
    estado_orbe.reiniciar_esfera()
    cerebro = CerebroReglas()

    p1 = cerebro.interpretar("mueve tu esfera arriba a la derecha")
    assert p1 is not None
    assert p1.accion == "control_orbe"
    assert p1.parametros["posicion"] == "arriba_derecha"
    assert p1.parametros["flotante"] is True

    p2 = cerebro.interpretar("pon tu esfera verde y muévela al centro en tamaño grande")
    assert p2 is not None
    assert p2.parametros["emocion"] == "curiosa"
    assert p2.parametros["posicion"] == "centro"
    assert p2.parametros["tamano"] == 210

    p3 = cerebro.interpretar("oculta tu esfera flotante")
    assert p3 is not None
    assert p3.parametros["flotante"] is False

    # Validación y ejecución vía skill
    permisos = Permisos(Config())
    params = validar("control_orbe", p2.parametros)
    msg = control_orbe(params, permisos)
    assert "verde" in msg.lower()
    assert "centro" in msg.lower()
    st = estado_orbe.estado_para_panel()
    assert st["flotante"] is True
    assert st["posicion"] == "centro"
    assert st["tamano"] == 210

    # Marca invisible autónoma de Atenea
    estado_orbe.reiniciar_esfera()
    from app.voz.tts_local import limpiar_texto_para_tts
    from skills.apps import sanitizar_texto_salida

    txt = "[orbe_pos: arriba_izquierda][orbe_tamano: gigante][orbe_deriva: detener] Aquí me ves mejor."
    esf = estado_orbe.aplicar_marcas_esfera(txt)
    assert esf is not None
    assert esf["posicion"] == "arriba_izquierda"
    assert esf["tamano"] == 280
    assert esf["flotante"] is True
    assert esf["deriva"] is False
    assert "[orbe_" not in sanitizar_texto_salida(txt)
    assert "[orbe_" not in limpiar_texto_para_tts(txt)

    # Endpoint POST /orbe/estado
    from fastapi.testclient import TestClient

    from api.local_server import crear_app

    cliente = TestClient(crear_app(token="prueba-orbe"))
    headers = {"X-Atenea-Token": "prueba-orbe"}
    r = cliente.post(
        "/orbe/estado",
        headers=headers,
        json={"emocion": "tierna", "duracion": 25, "posicion": "abajo_izquierda", "tamano": "grande", "flotante": True},
    )
    assert r.status_code == 200
    datos = r.json()
    assert datos["emocion"] == "tierna"
    assert datos["posicion"] == "abajo_izquierda"
    assert datos["tamano"] == 210
    assert datos["flotante"] is True
    estado_orbe.reiniciar_esfera()


def test_marcas_controlan_deriva_y_sanitizan_su_etiqueta():
    from app.voz.tts_local import limpiar_texto_para_tts
    from skills.apps import sanitizar_texto_salida

    activar = estado_orbe.aplicar_marcas_esfera(
        "[orbe_deriva: activar] Voy a dar una vuelta."
    )
    assert activar is not None
    assert activar["deriva"] is True
    assert activar["flotante"] is True
    detener = estado_orbe.aplicar_marcas_esfera(
        "[orbe_deriva: detener] Ya me quedo aquí."
    )
    assert detener is not None
    assert detener["deriva"] is False

    texto = "[orbe_deriva: activar] Voy a dar una vuelta."
    assert "[orbe_deriva:" not in sanitizar_texto_salida(texto)
    assert "[orbe_deriva:" not in limpiar_texto_para_tts(texto)


def test_mover_esfera_libremente_y_sin_emocion(monkeypatch):
    estado_orbe.reiniciar_esfera()

    # 1. Respuesta conversacional real de Atenea en pasado ("¡Ya la saqué! La puse flotando arriba a la derecha...")
    esf = estado_orbe.aplicar_marcas_esfera(
        "¡Ya la saqué! La puse flotando arriba a la derecha para no estorbarte."
    )
    assert esf is not None
    assert esf["posicion"] == "arriba_derecha"
    assert esf["flotante"] is True

    # 2. Falsos positivos: frases cotidianas o solo de color NO deben mover la esfera
    estado_orbe.reiniciar_esfera()
    assert estado_orbe.aplicar_marcas_esfera("Me puse a revisar el archivo.") is None
    assert estado_orbe.aplicar_marcas_esfera("Me puse azul marino por 30 segundos.") is None
    assert estado_orbe.aplicar_marcas_esfera("No la puse arriba a la izquierda.") is None

    # 3. Invitaciones abiertas ("a donde quieras" / "como quieras") NO son capturadas como comando rígido
    cerebro = CerebroReglas()
    for frase in (
        "mueve la esfera a donde quieras",
        "Bien, puedes intentar mover tu esfera que está en el escritorio.",
        "cambia el color como quieras",
    ):
        prop = cerebro.interpretar(frase)
        assert prop is None or prop.accion != "control_orbe"

    # 4. Coordenadas libres autónomas [orbe_pos: x, y] y marcas combinadas
    from api.local_server import aplicar_marca_orbe_respuesta
    from app.voz.tts_local import limpiar_texto_para_tts
    from skills.apps import sanitizar_texto_salida

    estado_orbe.reiniciar_esfera()
    raw_coords = "[orbe: curiosa, 45][orbe_pos: 0.25, 0.72] Me acomodé por acá."
    aplicar_marca_orbe_respuesta(raw_coords)
    st = estado_orbe.estado_para_panel()
    assert st["emocion"] == "curiosa"
    assert st["posicion"] == "libre"
    assert abs(float(st["x_rel"]) - 0.25) < 1e-6
    assert abs(float(st["y_rel"]) - 0.72) < 1e-6
    assert st["flotante"] is True
    assert "[orbe" not in sanitizar_texto_salida(raw_coords)
    assert "[orbe" not in limpiar_texto_para_tts(raw_coords)

    # 5. CerebroQwen._pedir acepta control_orbe explícito con posicion/flotante SIN emocion
    from brain.conversacion.llm_local import ConfigLLM
    from brain.qwen import CerebroQwen

    class _ClienteFalso:
        def __init__(self):
            self.config = ConfigLLM(habilitado=True, modelo="fake")

        def _peticion(self, _ruta, _cuerpo):
            return {
                "choices": [
                    {
                        "message": {
                            "content": '{"accion":"control_orbe","parametros":{"posicion":"arriba_izquierda","flotante":true}}'
                        }
                    }
                ]
            }

    qwen = CerebroQwen(cliente=_ClienteFalso())
    prop_q = qwen._pedir("pon tu esfera arriba a la izquierda")
    assert prop_q is not None
    assert prop_q.accion == "control_orbe"
    assert prop_q.parametros == {"posicion": "arriba_izquierda", "flotante": True}
    estado_orbe.reiniciar_esfera()


def test_overlay_obs_unicamente_esferita_y_sincronizacion_color(tmp_path: Path):
    """El endpoint /overlay para OBS muestra únicamente la esferita y sincroniza el color con todos los orbes."""
    from fastapi.testclient import TestClient

    from api.local_server import crear_app

    app = crear_app(token="tok-obs-test", dir_config=tmp_path)
    client = TestClient(app)

    # 1. GET /overlay sirve el HTML transparente con únicamente el canvas de la esferita
    r_html = client.get("/overlay")
    assert r_html.status_code == 200
    assert '<canvas id="atenea-obs-orb"></canvas>' in r_html.text
    assert "background: transparent !important" in r_html.text
    assert "/overlay/orbe" in r_html.text
    assert "stream_activo" in r_html.text

    # Por defecto el overlay de OBS está inactivo hasta que se diga "stream mode"
    assert client.get("/overlay/orbe").json()["stream_activo"] is False

    # Al decir "stream mode" se activa modo_stream y enciende stream_activo para el overlay de OBS
    prop_stream = CerebroReglas().interpretar("stream mode")
    assert prop_stream is not None and prop_stream.accion == "modo_stream"
    estado_orbe.fijar_stream_overlay(True)
    assert client.get("/overlay/orbe").json()["stream_activo"] is True

    # 2. Cambiar color por voz ("pon la esferita en rojo") o POST /orbe/estado sincroniza /overlay/orbe y /orbe/estado
    prop = CerebroReglas().interpretar("pon la esferita en rojo 45 segundos")
    assert prop is not None and prop.accion == "control_orbe"
    assert prop.parametros["emocion"] == "enojada"

    r_post = client.post(
        "/orbe/estado",
        json={"emocion": "curiosa", "duracion": 30},
        headers={"X-Atenea-Token": "tok-obs-test"},
    )
    assert r_post.status_code == 200

    est_obs = client.get("/overlay/orbe").json()
    est_chat = client.get("/orbe/estado", headers={"X-Atenea-Token": "tok-obs-test"}).json()
    assert est_obs["emocion"] == "curiosa"
    assert est_obs["color"] == "#34d399"
    assert est_chat["emocion"] == "curiosa"
    assert est_chat["color"] == "#34d399"
    assert est_obs["version"] == est_chat["version"]


def test_movimiento_cursor_deltas_y_coordenadas():
    """La esfera se desplaza con deltas relativos dx/dy tipo cursor libre sin afectar el ratón."""
    estado_orbe.reiniciar_esfera()
    # Posición inicial por defecto es abajo a la derecha (1.0, 1.0)
    assert estado_orbe.obtener_coords_actuales() == (1.0, 1.0)

    # Centrar primero
    estado_orbe.mover_esfera("centro")
    assert estado_orbe.obtener_coords_actuales() == (0.5, 0.5)

    # Derecha (+0.15), izquierda (-0.20), abajo (+0.10) y arriba (-0.10)
    res = estado_orbe.mover_esfera_delta(0.15, 0.0)
    assert res["x_rel"] == 0.65
    assert res["y_rel"] == 0.5
    assert res["posicion"] == "libre"
    assert res["flotante"] is True

    res_izq = estado_orbe.mover_esfera_delta(-0.20, 0.0)
    assert res_izq["x_rel"] == 0.45
    assert res_izq["y_rel"] == 0.5

    res_abajo = estado_orbe.mover_esfera_delta(0.0, 0.10)
    assert res_abajo["x_rel"] == 0.45
    assert res_abajo["y_rel"] == 0.6

    res2 = estado_orbe.mover_esfera_delta(0.0, -0.10)
    assert res2["x_rel"] == 0.45
    assert res2["y_rel"] == 0.5

    # Diagonal tipo puntero: arriba-izquierda
    res_diag = estado_orbe.mover_esfera_delta(-0.07, -0.07)
    assert res_diag["x_rel"] == 0.38
    assert res_diag["y_rel"] == 0.43

    # Coordenada libre absoluta (no solo esquinas ni direcciones)
    res_coord = estado_orbe.mover_esfera(x_rel=0.22, y_rel=0.87)
    assert res_coord["posicion"] == "libre"
    assert res_coord["x_rel"] == 0.22
    assert res_coord["y_rel"] == 0.87

    # Clamping a los bordes de la pantalla (0.0 a 1.0)
    res_borde = estado_orbe.mover_esfera_delta(1.0, 1.0)
    assert res_borde["x_rel"] == 1.0
    assert res_borde["y_rel"] == 1.0


def test_parsear_comando_movimiento_esfera():
    """Interpreta lenguaje natural para movimiento de la esfera y cursor continuo."""
    estado_orbe.reiniciar_esfera()
    estado_orbe.mover_esfera("centro")

    # Mover a la derecha
    cmd1 = estado_orbe.parsear_comando_movimiento_esfera("mueve tu esfera a la derecha")
    assert cmd1 is not None
    assert cmd1["ok"] is True
    assert cmd1["tipo"] == "delta"
    assert cmd1["dx"] > 0
    assert "a la derecha" in cmd1["mensaje"]

    # Sube un poco
    cmd2 = estado_orbe.parsear_comando_movimiento_esfera("sube un poco")
    assert cmd2 is not None
    assert cmd2["tipo"] == "delta"
    assert cmd2["dy"] < 0
    assert "hacia arriba" in cmd2["mensaje"]

    # Izquierda, abajo y diagonales: no solo a la derecha
    cmd_izq = estado_orbe.parsear_comando_movimiento_esfera("mueve tu esfera a la izquierda")
    assert cmd_izq is not None
    assert cmd_izq["tipo"] == "delta"
    assert cmd_izq["dx"] < 0
    cmd_abajo = estado_orbe.parsear_comando_movimiento_esfera("baja tu orbe")
    assert cmd_abajo is not None and cmd_abajo["dy"] > 0
    cmd_diag = estado_orbe.parsear_comando_movimiento_esfera("mueve tu esfera arriba a la izquierda un poco")
    assert cmd_diag is not None and cmd_diag["dx"] < 0 and cmd_diag["dy"] < 0

    # Al centro
    cmd3 = estado_orbe.parsear_comando_movimiento_esfera("muévete al centro")
    assert cmd3 is not None
    assert cmd3["tipo"] == "posicion"
    assert "centro" in cmd3["mensaje"]

    # Visibilidad
    cmd_saca = estado_orbe.parsear_comando_movimiento_esfera("saca tu esfera")
    assert cmd_saca is not None
    assert cmd_saca["tipo"] == "visibilidad"

    cmd_guarda = estado_orbe.parsear_comando_movimiento_esfera("guarda tu esfera")
    assert cmd_guarda is not None
    assert cmd_guarda["tipo"] == "visibilidad"
    assert cmd_guarda["estado"]["flotante"] is False

    # Evita falsos positivos con audio/volumen/sistema
    assert estado_orbe.parsear_comando_movimiento_esfera("sube el volumen") is None
    assert estado_orbe.parsear_comando_movimiento_esfera("baja la música") is None


def test_cerebro_y_skill_movimiento_cursor():
    """CerebroReglas interpreta movimiento de cursor y skill/orbe lo ejecuta."""
    cerebro = CerebroReglas()
    prop = cerebro.interpretar("mueve tu esfera a la derecha")
    assert prop is not None
    assert prop.accion == "control_orbe"
    assert "dx" in prop.parametros
    assert prop.parametros["dx"] > 0

    # Ejecución por la skill
    estado_orbe.mover_esfera("centro")
    msg_res = control_orbe(prop.parametros, Permisos(Config()))
    assert "Listo" in msg_res
    cx, cy = estado_orbe.obtener_coords_actuales()
    assert cx > 0.5


def test_chat_intercepta_movimiento_de_esfera_sin_clasificar(tmp_path: Path):
    """«mueve tu esfera a la izquierda» se ejecuta antes de cualquier clasificación LLM."""
    from typing import Any

    from fastapi.testclient import TestClient

    from api.local_server import crear_app
    from core.audit_log import RegistroAuditoria
    from core.orchestrator import Orquestador

    class Cerebro:
        def interpretar(self, _texto: str) -> Any:
            raise AssertionError("el movimiento de la esfera no debe pasar por el clasificador")

    orquestador = Orquestador(
        permisos=Permisos(Config(modo_estricto=False, internet_habilitado=False)),
        auditoria=RegistroAuditoria(tmp_path / "auditoria-orbe.jsonl"),
        cerebro=Cerebro(),
        ejecutor=lambda *_args, **_kwargs: "",
        origen="api",
    )
    cliente = TestClient(crear_app(orquestador=orquestador, token="orbe-test", dir_config=tmp_path))
    cab = {"X-Atenea-Token": "orbe-test"}
    estado_orbe.reiniciar_esfera()
    estado_orbe.mover_esfera("centro")

    r = cliente.post(
        "/chat",
        json={"texto": "mueve tu esfera a la izquierda", "origen_voz": True},
        headers=cab,
    )
    assert r.status_code == 200
    datos = r.json()
    assert datos["accion"] == "control_orbe"
    assert datos["decision"] == "aceptada"
    assert datos["datos"]["dx"] < 0
    assert estado_orbe.obtener_coords_actuales()[0] < 0.5


def test_deriva_libre_no_salta_a_puntos_fijos():
    """La deriva integra velocidad: nunca teletransporta al centro ni a una esquina."""
    estado_orbe.reiniciar_esfera()
    estado_orbe.mover_esfera("centro")
    estado_orbe.activar_deriva_orbe(True)
    estado_orbe._esfera.update(
        {
            "x_rel": 0.5,
            "y_rel": 0.5,
            "posicion": "libre",
            "vel_x": 0.02,
            "vel_y": -0.015,
            "ultima_interaccion": 0.0,
            "ultimo_tick_deriva": 1000.0,
            "proximo_cambio_vel": 9999.0,
        }
    )
    version_inicial = int(estado_orbe._esfera["version_pos"])
    puntos_fijos = {
        (float(p["x"]), float(p["y"])) for p in estado_orbe.POSICIONES_ORBE.values()
    }

    ahora = 1000.0
    for _ in range(20):
        ahora += 0.4
        res = estado_orbe.avanzar_deriva_orbe(now=ahora)
        assert res["posicion"] == "libre"
        assert res["x_rel"] is not None and res["y_rel"] is not None
        assert (res["x_rel"], res["y_rel"]) not in puntos_fijos

    assert estado_orbe._esfera["version_pos"] > version_inicial
    x, y = estado_orbe.obtener_coords_actuales()
    assert x > 0.5 and y < 0.5


def test_deriva_espera_inactividad_y_rebota_en_bordes():
    """Mientras el usuario interactúa no pelea con él; al vagar rebota antes del borde."""
    estado_orbe.reiniciar_esfera()
    estado_orbe.mover_esfera("centro")
    estado_orbe.activar_deriva_orbe(True)
    estado_orbe._esfera.update(
        {
            "x_rel": 0.07,
            "y_rel": 0.5,
            "vel_x": -0.05,
            "vel_y": 0.0,
            "ultima_interaccion": 0.0,
            "ultimo_tick_deriva": 1000.0,
            "proximo_cambio_vel": 9999.0,
        }
    )
    estado_orbe.avanzar_deriva_orbe(now=1001.0)
    version_tras_paso = int(estado_orbe._esfera["version_pos"])

    # Usuario moviendo la esfera: se congela la deriva temporalmente.
    estado_orbe._esfera["ultima_interaccion"] = 1001.0
    estado_orbe.avanzar_deriva_orbe(now=1002.0)
    assert estado_orbe._esfera["version_pos"] == version_tras_paso

    # Vuelve la inactividad y el borde izquierdo rebota hacia la derecha.
    estado_orbe._esfera["ultima_interaccion"] = 0.0
    res = estado_orbe.avanzar_deriva_orbe(now=1012.0)
    assert res["x_rel"] > estado_orbe._DERIVA_MARGEN
    assert res["x_rel"] <= estado_orbe._DERIVA_MARGEN + 0.02
    assert estado_orbe._esfera["vel_x"] > 0


def test_get_estado_avanza_deriva_activa():
    from time import time

    from fastapi.testclient import TestClient

    from api.local_server import crear_app

    cliente = TestClient(crear_app(token="orbe-deriva-test"))
    estado_orbe.reiniciar_esfera()
    estado_orbe.mover_esfera("centro")
    estado_orbe.activar_deriva_orbe(True)
    estado_orbe._esfera.update(
        {
            "x_rel": 0.5,
            "y_rel": 0.5,
            "vel_x": 0.1,
            "vel_y": 0.0,
            "ultima_interaccion": 0.0,
            "ultimo_tick_deriva": time() - 0.25,
            "proximo_cambio_vel": time() + 60.0,
        }
    )

    r = cliente.get("/orbe/estado", headers={"X-Atenea-Token": "orbe-deriva-test"})

    assert r.status_code == 200
    datos = r.json()
    assert datos["deriva"] is True
    assert datos["x_rel"] > 0.5


@pytest.mark.parametrize(
    "frase",
    [
        "muévete libremente",
        "mueve tu esfera como un puntero",
        "cuando te aburras",
        "cuando esté aburrida",
        "cuanto quiera",
        "sin parar",
        "por todo el escritorio",
    ],
)
def test_frases_activan_deriva_libre(frase: str):
    cmd = estado_orbe.parsear_comando_movimiento_esfera(frase, aplicar=False)
    assert cmd is not None
    assert cmd["tipo"] == "libre"
    assert cmd["deriva"] is True
    assert "libremente" in cmd["mensaje"]


def test_se_puede_detener_la_deriva_libre():
    cmd = estado_orbe.parsear_comando_movimiento_esfera(
        "para de moverte libremente", aplicar=False
    )
    assert cmd is not None
    assert cmd["tipo"] == "libre"
    assert cmd["deriva"] is False


def test_orden_vaga_no_elige_posicion_fija():
    """«mueve tu esfera» sin dirección se desplaza libremente tipo puntero sin vagar sola."""
    cmd = estado_orbe.parsear_comando_movimiento_esfera("mueve tu esfera", aplicar=False)
    assert cmd is not None
    assert cmd["tipo"] == "delta"
    assert cmd["dx"] != 0.0 or cmd["dy"] != 0.0

    cerebro = CerebroReglas()
    prop = cerebro.interpretar("mueve tu esfera")
    assert prop is not None
    assert prop.accion == "control_orbe"
    assert "dx" in prop.parametros or "dy" in prop.parametros

    estado_orbe.reiniciar_esfera()
    estado_orbe.mover_esfera("centro")
    mensaje = control_orbe(validar("control_orbe", prop.parametros), Permisos(Config()))
    assert "Listo" in mensaje
    assert estado_orbe._esfera["deriva"] is False
    assert estado_orbe._esfera["posicion"] == "libre"


def test_endpoint_publica_y_guarda_la_deriva(tmp_path: Path):
    from fastapi.testclient import TestClient

    from api.local_server import crear_app

    cliente = TestClient(crear_app(token="deriva-test", dir_config=tmp_path))
    cab = {"X-Atenea-Token": "deriva-test"}
    estado_orbe.reiniciar_esfera()

    r = cliente.post(
        "/orbe/estado",
        json={"flotante": True, "deriva": True},
        headers=cab,
    )
    assert r.status_code == 200
    datos = r.json()
    assert datos["deriva"] is True
    assert datos["posicion"] == "libre"
    assert datos["flotante"] is True

    r = cliente.post("/orbe/estado", json={"deriva": False}, headers=cab)
    assert r.json()["deriva"] is False


def test_deriva_arranca_sola_cuando_esta_aburrida():
    """Sin orden explícita, tras 8 s quieto la esfera empieza a vagar libre."""
    estado_orbe.reiniciar_esfera()
    estado_orbe.mover_esfera("centro")
    estado_orbe._esfera.update(
        {
            "deriva": False,
            "deriva_automatica": True,
            "ultima_interaccion": 0.0,
            "ultimo_tick_deriva": 1000.0,
        }
    )

    res = estado_orbe.avanzar_deriva_orbe(now=1000.5)
    assert res["deriva"] is True
    assert res["posicion"] == "libre"
    assert res["x_rel"] is not None and res["y_rel"] is not None

    estado_orbe.avanzar_deriva_orbe(now=1001.0)
    assert estado_orbe.obtener_coords_actuales() != (0.5, 0.5)


def test_version_pos_no_se_pierde_con_sondeos_concurrentes():
    """Panel, OBS y overlay consultan a la vez: ningún incremento debe perderse."""
    import threading

    estado_orbe.reiniciar_esfera()
    estado_orbe.mover_esfera("centro")
    inicial = int(estado_orbe._esfera["version_pos"])
    barrera = threading.Barrier(8)

    def _mover(i: int) -> None:
        barrera.wait()
        estado_orbe.mover_esfera("", x_rel=0.2 + i * 0.01, y_rel=0.4)

    hilos = [threading.Thread(target=_mover, args=(i,)) for i in range(8)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()

    assert int(estado_orbe._esfera["version_pos"]) == inicial + 8


def test_parar_la_deriva_no_se_reactiva_sola():
    estado_orbe.reiniciar_esfera()
    estado_orbe.mover_esfera("centro")
    estado_orbe.activar_deriva_orbe(False)
    estado_orbe._esfera.update(
        {"ultima_interaccion": 0.0, "ultimo_tick_deriva": 1000.0}
    )
    version = int(estado_orbe._esfera["version_pos"])

    res = estado_orbe.avanzar_deriva_orbe(now=2000.0)
    assert res["deriva"] is False
    assert res["deriva_automatica"] is False
    assert estado_orbe._esfera["version_pos"] == version
