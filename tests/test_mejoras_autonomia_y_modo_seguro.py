"""Pruebas integrales de las 3 mejoras principales de Atenea:
1. Autorreparación profunda en Modo Seguro (alcance app, informe, permiso, rollback).
2. Deducción autónoma de herramientas, catálogo dinámico y bucle agéntico ReAct.
3. Inspección/adaptación previa de skills, detección proactiva de brechas y visor 3D.
"""
from __future__ import annotations

import json
from pathlib import Path
import urllib.request

import pytest

from app.ui.visor_3d import _ServidorAssets3D, _generar_html_visor
from brain.qwen import es_claramente_conversacion
from core import autoreparacion, capabilities, modo_confirmacion, tool_registry
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos
from core.schemas import Nivel
from skills import installer


# ---------------------------------------------------------------------------
# 1. Visor 3D (ES module + servidor HTTP local sin límite de 2 MB)
# ---------------------------------------------------------------------------
def test_visor_3d_usa_script_type_module_y_servidor_local(tmp_path):
    dummy_glb = tmp_path / "figura.glb"
    dummy_glb.write_bytes(b"glTF" + b"\x00" * 256)

    html = _generar_html_visor(dummy_glb)
    assert '<script type="module">' in html or '<script type="module" ' in html
    assert "ATENEA_3D_LOADED" in html

    srv = _ServidorAssets3D()
    try:
        url = srv.preparar_modelo(dummy_glb, auto_rotar=True)
        assert url.startswith("http://127.0.0.1:")
        with urllib.request.urlopen(url, timeout=3) as resp:
            cuerpo = resp.read().decode("utf-8")
            assert resp.status == 200
            assert '<script type="module" src="/assets/model-viewer.min.js"></script>' in cuerpo
            assert 'src="/model.glb?t=' in cuerpo

        puerto = srv.asegurar_iniciado()
        with urllib.request.urlopen(f"http://127.0.0.1:{puerto}/model.glb", timeout=3) as resp_glb:
            assert resp_glb.status == 200
            assert resp_glb.read() == dummy_glb.read_bytes()
    finally:
        srv.detener()


# ---------------------------------------------------------------------------
# 2. Autorreparación en Modo Seguro (alcance app, permiso obligatorio, rollback)
# ---------------------------------------------------------------------------
def test_autoreparacion_bloquea_rutas_fuera_de_app_y_secretos(tmp_path):
    app_dir = tmp_path / "Atenea"
    app_dir.mkdir()
    (app_dir / ".env").write_text("SECRET=123", encoding="utf-8")
    fuera = tmp_path / "sistema.py"
    fuera.write_text("x = 1", encoding="utf-8")

    with pytest.raises(autoreparacion.ErrorAutorreparacion):
        autoreparacion.validar_ruta_app(fuera, raiz=app_dir)

    with pytest.raises(autoreparacion.ErrorAutorreparacion):
        autoreparacion.validar_ruta_app(".env", raiz=app_dir)


def test_autoreparacion_informe_permiso_y_rollback_automatico(tmp_path, monkeypatch):
    # Aislar almacenamiento de estado de autorreparación en tmp_path
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localdata"))

    app_dir = tmp_path / "AteneaApp"
    (app_dir / "mod").mkdir(parents=True)
    archivo = app_dir / "mod" / "calc.py"
    archivo.write_text("def sumar(a, b):\n    return a + b\n", encoding="utf-8")
    test_file = app_dir / "test_calc.py"
    test_file.write_text(
        "from mod.calc import sumar\n\ndef test_sumar():\n    assert sumar(2, 3) == 5\n",
        encoding="utf-8",
    )

    # Plan que introduce un bug lógico (hará fallar pytest -> debe hacer rollback automático!)
    plan = autoreparacion.proponer_plan(
        titulo="Ajustar función sumar",
        que_fallo="Prueba de rollback en Modo Seguro.",
        que_hara="Modificar retorno de sumar.",
        cambios=[
            {
                "ruta_relativa": "mod/calc.py",
                "operacion": "editar",
                "descripcion": "Cambiar suma por resta (debe fallar test)",
                "buscar": "return a + b",
                "reemplazo": "return a - b",
            }
        ],
        pruebas_validar=["test_calc.py"],
        raiz=app_dir,
    )

    informe = autoreparacion.generar_informe_legible(plan)
    assert "1. Qué falló / Diagnóstico" in informe
    assert "2. Qué haré" in informe
    assert "3. Cómo lo haré (Modo Seguro)" in informe
    assert "¿Me das permiso" in informe
    assert "```diff" in informe

    # Sin permiso explícito -> bloqueado
    with pytest.raises(autoreparacion.ErrorAutorreparacion):
        autoreparacion.ejecutar_plan(plan.plan_id, permiso_explicito=False, raiz=app_dir)

    # Con permiso explícito -> falla pytest -> rollback automático al contenido original
    res = autoreparacion.ejecutar_plan(
        plan.plan_id,
        permiso_explicito=True,
        raiz=app_dir,
        ejecutar_pytest=True,
        actualizar_integridad=False,
    )
    assert res["ok"] is False
    assert res["estado"] == "revertido"
    assert archivo.read_text(encoding="utf-8") == "def sumar(a, b):\n    return a + b\n"


def test_autoreparacion_permiso_no_eludible_en_modo_desarrollador_ni_voz():
    permisos = Permisos(Config())
    try:
        modo_confirmacion.activar("desarrollador", duracion_minutos=5)
        assert permisos.exige_confirmacion(Nivel.N3, "ejecutar_autorreparacion", origen_voz=False) is True
        assert permisos.exige_confirmacion(Nivel.N3, "ejecutar_autorreparacion", origen_voz=True) is True
    finally:
        modo_confirmacion.restablecer()


def test_skills_y_dependencias_exigen_confirmacion_en_voz_y_modo_desarrollador():
    permisos = Permisos(Config())
    try:
        modo_confirmacion.activar("desarrollador", duracion_minutos=5)
        for accion, nivel in (
            ("instalar_skill", Nivel.N2),
            ("ejecutar_skill", Nivel.N2),
            ("instalar_paquete", Nivel.N3),
        ):
            assert permisos.exige_confirmacion(
                nivel, accion, origen_voz=True
            ) is True
            assert permisos.exige_confirmacion(
                nivel, accion, origen_voz=False
            ) is True
    finally:
        modo_confirmacion.restablecer()


def test_fallo_de_skill_entrega_evidencia_al_agente_de_diagnostico(tmp_path, monkeypatch):
    class AgenteDiagnostico:
        def decidir_paso_agente(self, _texto, *, observaciones=None, **_kwargs):
            assert observaciones
            assert observaciones[0]["accion"] == "ejecutar_skill"
            assert observaciones[0]["ok"] is False
            return {
                "tipo": "respuesta",
                "respuesta": "El adaptador falló; no se ejecutó otra vez.",
            }

    orch = Orquestador(
        permisos=Permisos(Config(modo_estricto=True)),
        auditoria=RegistroAuditoria(tmp_path / "auditoria.jsonl"),
        ejecutor=lambda *_args: {
            "status": "error",
            "skill": "demo",
            "mensaje": "El adaptador devolvió una excepción.",
        },
    )
    monkeypatch.setattr(orch, "_obtener_cerebro", lambda: AgenteDiagnostico())

    resultado = orch.ejecutar_propuesta(
        {
            "accion": "ejecutar_skill",
            "parametros": {
                "skill": "demo",
                "entrada": "",
                "parametros": {},
                "abrir_resultado": False,
            },
        },
        confirmador=lambda *_args: "sí",
    )

    assert resultado.ok is False
    assert "Diagnóstico automático" in resultado.mensaje
    assert "no se ejecutó otra vez" in resultado.mensaje


def test_agente_en_modo_diagnostico_bloquea_repetir_skill(tmp_path, monkeypatch):
    class AgenteNoSeguro:
        def decidir_paso_agente(self, *_args, **_kwargs):
            return {
                "tipo": "accion",
                "accion": "ejecutar_skill",
                "parametros": {"skill": "demo"},
            }

    ejecuciones = []
    orch = Orquestador(
        permisos=Permisos(Config(modo_estricto=True)),
        auditoria=RegistroAuditoria(tmp_path / "auditoria.jsonl"),
        ejecutor=lambda *args: ejecuciones.append(args),
    )
    monkeypatch.setattr(orch, "_obtener_cerebro", lambda: AgenteNoSeguro())

    resultado = orch.ejecutar_agente(
        "Diagnostica el fallo de la skill demo.",
        observaciones_iniciales=[
            {"accion": "ejecutar_skill", "ok": False, "mensaje": "Falló."}
        ],
        solo_diagnostico=True,
    )

    assert resultado["estado"] == "diagnostico_incompleto"
    assert ejecuciones == []


def test_recuperacion_arranque_revierte_transaccion_interrumpida(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localdata"))
    app_dir = tmp_path / "AteneaApp"
    app_dir.mkdir()
    archivo = app_dir / "modulo.py"
    archivo.write_text("VALOR = 1\n", encoding="utf-8")

    plan = autoreparacion.proponer_plan(
        titulo="Cambio interrumpido",
        que_fallo="Simulación de caída a mitad de parche.",
        que_hara="Cambiar VALOR a 2.",
        cambios=[
            {
                "ruta_relativa": "modulo.py",
                "operacion": "editar",
                "descripcion": "Actualizar constante",
                "buscar": "VALOR = 1",
                "reemplazo": "VALOR = 2",
            }
        ],
        raiz=app_dir,
    )
    # Simular que quedó en estado 'aplicando' tras sobreescribir el archivo
    autoreparacion._crear_respaldo_transaccion(plan, raiz=app_dir)
    archivo.write_text("VALOR = 999_CORRUPTO\n", encoding="utf-8")

    recuperadas = autoreparacion.verificar_recuperacion_arranque()
    assert len(recuperadas) == 1
    assert recuperadas[0]["ok"] is True
    assert archivo.read_text(encoding="utf-8") == "VALOR = 1\n"


# ---------------------------------------------------------------------------
# 3. Inspección previa de skills, copia de subpaquetes y detección de brechas UI
# ---------------------------------------------------------------------------
def test_inspeccionar_e_instalar_skill_detecta_brecha_visor_y_copia_subpaquete(tmp_path, monkeypatch):
    # Crear un repo local simulado que genera archivos .mp4 (sin visor_video.py en la app)
    repo_mock = tmp_path / "video_maker_skill"
    (repo_mock / "videolib").mkdir(parents=True)
    (repo_mock / "videolib" / "__init__.py").write_text("VERSION = '1.0'\n", encoding="utf-8")
    (repo_mock / "README.md").write_text(
        "# Video Maker\nGenera videos cortos en formato .mp4 desde texto.\n",
        encoding="utf-8",
    )
    (repo_mock / "run.py").write_text(
        "import argparse\n"
        "parser = argparse.ArgumentParser()\n"
        "parser.add_argument('--output', default='salida.mp4')\n",
        encoding="utf-8",
    )

    # Redirigir carpeta de skills instaladas a tmp_path
    dir_inst = tmp_path / "instaladas"
    monkeypatch.setattr(installer, "DIR_SKILLS_INSTALADAS", dir_inst)
    monkeypatch.setattr(installer, "MANIFESTO_SKILLS", dir_inst / "manifest.json")

    insp = installer.inspeccionar_skill({"repo_url": str(repo_mock)})
    assert insp["status"] == "inspeccionada"
    assert ".mp4" in insp["analisis"]["extensiones_salida"]
    assert "--output" in insp["analisis"]["flags_cli"]
    assert "videolib" in insp["analisis"]["subpaquetes"]
    assert any(b["capacidad_id"] == "visor_video" for b in insp["brechas_capacidad"])
    assert "mejore la app de Atenea" in insp["propuesta_mejora_app"]

    inst = installer.instalar_skill({"repo_url": str(repo_mock)})
    assert inst["status"] == "instalada"
    assert (dir_inst / "video_maker_skill" / "scripts" / "videolib" / "__init__.py").is_file()
    assert "mejore la app de Atenea" in inst["resumen_atenea"]


# ---------------------------------------------------------------------------
# 4. Catálogo dinámico, razonamiento mejorado y bucle agéntico ReAct
# ---------------------------------------------------------------------------
def test_catalogo_dinamico_y_filtro_conversacion():
    catalogo = tool_registry.generar_catalogo_texto()
    assert "proponer_autorreparacion" in catalogo
    assert "inspeccionar_skill" in catalogo
    assert "consultar_capacidades_app" in catalogo
    assert "ESTADO DE LA APP ATENEA:" in catalogo

    # Frases largas con intención real de herramienta ya NO se tragan como charla pura
    assert not es_claramente_conversacion(
        "Oye Atenea quiero que revises por favor por qué falla el visor 3D y lo arregles en modo seguro"
    )
    assert not es_claramente_conversacion(
        "Por favor inspecciona esta skill de github.com/ejemplo/repo antes de instalarla para ver si falta algo"
    )


def test_bucle_agentico_encadena_pasos_y_respeta_seguridad(tmp_path):
    class CerebroAgenteFalso:
        def __init__(self):
            self.llamadas = 0

        def decidir_paso_agente(self, texto, *, historial=None, observaciones=None, imagenes=None, archivos=None):
            self.llamadas += 1
            if self.llamadas == 1:
                return {
                    "tipo": "accion",
                    "razonamiento": "Primero consulto qué visores tiene activos la app.",
                    "plan": ["Consultar capacidades", "Responder al usuario"],
                    "accion": "consultar_capacidades_app",
                    "parametros": {},
                }
            # En el paso 2 ya recibió la observación del paso 1
            assert observaciones and observaciones[0]["accion"] == "consultar_capacidades_app"
            return {
                "tipo": "respuesta",
                "razonamiento": "Ya tengo las capacidades reales de la app.",
                "respuesta": "Listo, revisé mis capacidades activas.",
            }

    orch = Orquestador(
        cerebro=CerebroAgenteFalso(),
        permisos=Permisos(Config()),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
    )
    res = orch.ejecutar_agente("¿Qué visores tienes disponibles en tu app?")
    assert res["ok"] is True
    assert res["estado"] == "completado"
    assert len(res["pasos"]) == 1
    assert res["pasos"][0]["accion"] == "consultar_capacidades_app"
    assert "revisé mis capacidades" in res["respuesta"]
