"""Pruebas de la organización intuitiva en 7 categorías, eliminación de ESP32,
control_avatar y la skill XR Animator (ButzYung/SystemAnimatorOnline).
"""
from __future__ import annotations

from core import estado_avatar, schemas, skill_router, tool_registry
from skills import REGISTRO
from skills.avatar_control import control_avatar
from skills.dynamic_runner import ejecutar_skill
from skills.installer import listar_skills_instaladas, obtener_resumen_skills_para_prompt


CATEGORIAS_ESPERADAS = {
    "programacion_diseno",
    "ingenieria_inversa",
    "control_apps",
    "control_esfera_avatar",
    "socializar",
    "sistema_dispositivos",
    "autoreparacion",
}


def test_esp32_eliminado_por_completo():
    assert "esp32_comando" not in schemas.ACCIONES
    assert "esp32_comando" not in schemas.MODELOS
    assert "esp32_comando" not in REGISTRO
    nombres = {h["nombre"] for h in tool_registry.listar_herramientas_disponibles(incluir_skills_dinamicas=False)}
    assert "esp32_comando" not in nombres


def test_siete_categorias_cubren_todas_las_herramientas():
    assert set(tool_registry.CATEGORIAS_SKILLS.keys()) == CATEGORIAS_ESPERADAS
    herramientas = tool_registry.listar_herramientas_disponibles(incluir_skills_dinamicas=True)
    assert len(herramientas) >= 70
    for h in herramientas:
        assert h["categoria"] in CATEGORIAS_ESPERADAS, f"Herramienta sin categoría válida: {h['nombre']}"
        assert h["categoria_nombre"]

    # Verificar ubicación clave solicitada por el usuario
    assert tool_registry.obtener_categoria_de_herramienta("escanear_seguridad") == "ingenieria_inversa"
    assert tool_registry.obtener_categoria_de_herramienta("analizar_ingenieria_inversa") == "ingenieria_inversa"
    assert tool_registry.obtener_categoria_de_herramienta("buscar_internet") == "control_apps"
    assert tool_registry.obtener_categoria_de_herramienta("analizar_video") == "control_apps"
    assert tool_registry.obtener_categoria_de_herramienta("gmail_buscar") == "control_apps"
    assert tool_registry.obtener_categoria_de_herramienta("control_orbe") == "control_esfera_avatar"
    assert tool_registry.obtener_categoria_de_herramienta("control_avatar") == "control_esfera_avatar"
    assert tool_registry.obtener_categoria_de_herramienta("recordar") == "socializar"
    assert tool_registry.obtener_categoria_de_herramienta("consultar_recursos") == "sistema_dispositivos"
    assert tool_registry.obtener_categoria_de_herramienta("dispositivos_control") == "sistema_dispositivos"
    assert tool_registry.obtener_categoria_de_herramienta("proponer_autorreparacion") == "autoreparacion"
    assert tool_registry.obtener_categoria_de_herramienta("mcp_listar_herramientas") == "autoreparacion"


def test_enrutamiento_intuitivo_por_categoria():
    assert "programacion_diseno" in tool_registry.detectar_dominios_texto("arregla este bug en python y corre pytest")
    assert "ingenieria_inversa" in tool_registry.detectar_dominios_texto("haz ingeniería inversa a este binario .exe y escanea virus")
    assert "control_apps" in tool_registry.detectar_dominios_texto("pon música en spotify y busca este video en youtube")
    assert "control_esfera_avatar" in tool_registry.detectar_dominios_texto("cámbiate de ropa en el armario del avatar y usa xr animator")
    assert "socializar" in tool_registry.detectar_dominios_texto("recuerda que mañana es mi junta y dime qué hora es")
    assert "sistema_dispositivos" in tool_registry.detectar_dominios_texto("revisa cuánta ram y cpu estoy usando y conecta desklink")
    assert "autoreparacion" in tool_registry.detectar_dominios_texto("inspecciona tu código de atenea para autorreparación y lista mcp")

    cat_txt = tool_registry.generar_catalogo_texto(texto="pon tu esfera en azul y cambia el outfit del avatar")
    assert "[Control de esfera y avatar]" in cat_txt
    assert "control_orbe" in cat_txt
    assert "control_avatar" in cat_txt


def test_control_avatar_armario_y_expresion():
    estado_avatar.reiniciar_armario()
    res_list = control_avatar({"accion": "listar_ropa"})
    assert res_list["status"] == "ok"
    assert res_list["total"] >= 50

    res_wear = control_avatar({"accion": "cambiar_ropa", "prenda": "sukajan"})
    assert res_wear["status"] == "ok"
    assert res_wear["wardrobe"]["conjuntos"] == "conj_sukajan"

    res_emo = control_avatar({"accion": "expresion", "emocion": "alegre"})
    assert res_emo["status"] == "ok"
    assert res_emo["comando"]["emocion"] == "alegre"

    res_reset = control_avatar({"accion": "reset_ropa"})
    assert res_reset["wardrobe"]["conjuntos"] == "base_conjunto"


def test_xr_animator_instalada_enrutada_y_ejecutable():
    listado = listar_skills_instaladas()
    nombres = {s["nombre"]: s for s in listado["skills"]}
    assert "xr_animator" in nombres
    assert nombres["xr_animator"]["categoria"] == "control_esfera_avatar"
    assert "ButzYung/SystemAnimatorOnline" in nombres["xr_animator"]["repo_url"]
    assert nombres["triposr"]["categoria"] == "programacion_diseno"
    assert set(listado["categorias"].keys()) == CATEGORIAS_ESPERADAS

    resumen = obtener_resumen_skills_para_prompt()
    assert "[Control de esfera y avatar] xr_animator" in resumen

    prop = skill_router.enrutar_intencion_skill("usa xr animator para sacar una animacion vrma")
    assert prop is not None
    assert prop.accion == "ejecutar_skill"
    assert prop.parametros["skill"] == "xr_animator"

    res = ejecutar_skill({"skill": "xr_animator", "entrada": "", "parametros": {"accion": "estado"}})
    assert res["status"] == "ok"
    assert "SystemAnimatorOnline" in res["repo_url"]


def test_biblioteca_animaciones_y_control_avatar_animacion():
    res_anim = control_avatar({"accion": "animacion"})
    assert res_anim["status"] == "ok"
    ids = {a["id"] for a in res_anim["animaciones"]}
    assert {"idle_relaxed", "sit_idle", "sit_crossed_legs", "lie_prone_idle", "stand_to_sit", "sit_to_stand", "wave_hi"} <= ids

    res_play = control_avatar({"accion": "animacion", "animacion": "sit_crossed_legs"})
    assert res_play["status"] == "ok"
    assert res_play["comando"]["animacion"] == "sit_crossed_legs"


def test_conversor_bvh_a_vrma_antijitter_y_loop(tmp_path):
    import json
    import struct
    from skills.instaladas.xr_animator import vrma_converter

    bvh_txt = """HIERARCHY
ROOT Hips
{
  OFFSET 0.00 90.00 0.00
  CHANNELS 6 Xposition Yposition Zposition Zrotation Xrotation Yrotation
  JOINT Spine
  {
    OFFSET 0.00 10.00 0.00
    CHANNELS 3 Zrotation Xrotation Yrotation
    JOINT RightUpperArm
    {
      OFFSET -15.00 20.00 0.00
      CHANNELS 3 Zrotation Xrotation Yrotation
      End Site
      {
        OFFSET -25.00 0.00 0.00
      }
    }
  }
}
MOTION
Frames: 12
Frame Time: 0.033333
"""
    for i in range(12):
        jitter = 4.0 if i % 2 == 0 else -4.0
        bvh_txt += f"0.0 90.0 0.0 0.0 0.0 0.0  0.0 {2.0 + jitter} 0.0  {-20.0 + i * 2.0 + jitter} 0.0 0.0\n"

    src_bvh = tmp_path / "test_wave.bvh"
    src_bvh.write_text(bvh_txt, encoding="utf-8")
    dst_vrma = tmp_path / "test_wave.vrma"

    res = vrma_converter.convertir_bvh_a_vrma(src_bvh, dst_vrma, smooth_sigma=1.3, loop=True)
    assert res["status"] == "ok"
    assert dst_vrma.is_file()
    assert res["frames"] == 12
    assert {"hips", "spine", "rightUpperArm"} <= set(res["huesos_mapeados"])

    raw = dst_vrma.read_bytes()
    magic, version, total = struct.unpack_from("<III", raw, 0)
    assert magic == 0x46546C67 and version == 2 and total == len(raw)
    jlen = struct.unpack_from("<I", raw, 12)[0]
    g = json.loads(raw[20 : 20 + jlen].decode("utf-8"))
    assert "VRMC_vrm_animation" in g["extensionsUsed"]
    assert g["extensions"]["VRMC_vrm_animation"]["specVersion"] == "1.0"

    res_sm = vrma_converter.suavizar_vrma_existente(dst_vrma, smooth_sigma=1.0, loop=True)
    assert res_sm["status"] == "ok"
    assert res_sm["tracks_suavizados"] >= 3
