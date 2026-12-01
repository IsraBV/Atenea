"""Pruebas unitarias para el instalador autónomo de skills desde repositorios."""
from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

import pytest

from brain.rules import CerebroReglas
from core.schemas import ACCIONES, Nivel, ParamInstalarSkill, ParamListarSkillsInstaladas, validar
from skills import REGISTRO
from skills import installer
from skills.installer import (
    DIR_SKILLS_INSTALADAS,
    MANIFESTO_SKILLS,
    instalar_skill,
    listar_skills_instaladas,
    obtener_resumen_skills_para_prompt,
)


def test_esquemas_y_niveles_seguridad():
    """Valida los esquemas Pydantic y niveles de seguridad N0/N2."""
    assert ACCIONES["instalar_skill"] == Nivel.N2
    assert ACCIONES["listar_skills_instaladas"] == Nivel.N0

    param_instalar = validar(
        "instalar_skill",
        {"repo_url": "https://github.com/user/demo-skill", "nombre": "demo_skill", "categoria": "ia"},
    )
    assert isinstance(param_instalar, ParamInstalarSkill)
    assert param_instalar.repo_url == "https://github.com/user/demo-skill"
    assert param_instalar.nombre == "demo_skill"

    param_listar = validar("listar_skills_instaladas", {"filtro": "demo"})
    assert isinstance(param_listar, ParamListarSkillsInstaladas)
    assert param_listar.filtro == "demo"


def test_registro_en_skills():
    """Verifica que las funciones de instalación estén registradas en skills.REGISTRO."""
    assert "instalar_skill" in REGISTRO
    assert "listar_skills_instaladas" in REGISTRO


def test_instalacion_skill_local(monkeypatch, tmp_path):
    """Prueba la instalación completa simulando un repositorio con SKILL.md y script."""
    # Redirigir directorio de instalación a una carpeta temporal
    test_instaladas_dir = tmp_path / "skills_instaladas"
    test_manifest_path = test_instaladas_dir / "manifest.json"

    monkeypatch.setattr("skills.installer.DIR_SKILLS_INSTALADAS", test_instaladas_dir)
    monkeypatch.setattr("skills.installer.MANIFESTO_SKILLS", test_manifest_path)

    # Crear repositorio mock
    mock_repo = tmp_path / "repo_origen"
    mock_repo.mkdir()
    (mock_repo / "SKILL.md").write_text(
        "# Awesome Agent Skill\n\nGuía de automatización avanzada.\n\n- Capacidad 1: Análisis inteligente\n- Capacidad 2: Optimización de prompts\n",
        encoding="utf-8",
    )
    (mock_repo / "README.md").write_text(
        "# Awesome Agent Skill\n\nEste repositorio contiene herramientas clave para agentes.",
        encoding="utf-8",
    )
    (mock_repo / "tool_helper.py").write_text(
        "def ejecutar_analisis():\n    return {'status': 'ok'}\n",
        encoding="utf-8",
    )

    # Ejecutar instalación
    resultado = instalar_skill({
        "repo_url": str(mock_repo),
        "nombre": "awesome_skill",
        "categoria": "testing",
    })

    assert resultado["status"] == "instalada"
    assert resultado["nombre"] == "awesome_skill"
    assert "Análisis inteligente" in resultado["capacidades"][0]

    # Verificar archivos físicos creados
    dir_creado = test_instaladas_dir / "awesome_skill"
    assert dir_creado.is_dir()
    assert (dir_creado / "SKILL.md").exists()
    assert (dir_creado / "scripts" / "tool_helper.py").exists()
    assert (dir_creado / "adapter.py").exists()
    assert len(resultado.get("puntos_de_integracion_editados", [])) >= 3

    # Verificar manifest.json
    assert test_manifest_path.exists()
    with test_manifest_path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    assert "awesome_skill" in data["skills"]
    assert data["skills"]["awesome_skill"]["categoria"] == "testing"
    assert "triggers" in data["skills"]["awesome_skill"]
    assert "tipo_entrada" in data["skills"]["awesome_skill"]

    # Listar skills instaladas
    listado = listar_skills_instaladas()
    assert listado["total"] == 1
    assert listado["skills"][0]["nombre"] == "awesome_skill"

    # Listar con filtro que coincide
    listado_filtrado = listar_skills_instaladas({"filtro": "awesome"})
    assert listado_filtrado["total"] == 1

    # Listar con filtro que no coincide
    listado_vacio = listar_skills_instaladas({"filtro": "inexistente"})
    assert listado_vacio["total"] == 0

    # Resumen para prompt
    resumen = obtener_resumen_skills_para_prompt()
    assert "awesome_skill" in resumen


def test_reglas_cerebro_interpretan_instalacion():
    """Valida que el cerebro por reglas reconozca URLs y órdenes de instalar repositorios."""
    cerebro = CerebroReglas()

    # Petición 1: URL simple con orden de instalar
    p1 = cerebro.interpretar("instala la skill de https://github.com/mutonby/agentring")
    assert p1.accion == "instalar_skill"
    assert p1.parametros["repo_url"] == "https://github.com/mutonby/agentring"

    # Petición 2: Enlace para extraer e instalar skill
    p2 = cerebro.interpretar("analiza este repositorio https://github.com/vert-sh/vert e instala la skill")
    assert p2.accion == "instalar_skill"
    assert "vert-sh/vert" in p2.parametros["repo_url"]

    # Petición 3: Aprender repo con nombre sugerido
    p3 = cerebro.interpretar("aprende este repo https://github.com/google/elephant-goldfish-model llamada autocorreccion")
    assert p3.accion == "instalar_skill"
    assert p3.parametros["nombre"] == "autocorreccion"

    # Petición 4: Listar skills instaladas
    p4 = cerebro.interpretar("Atenea, qué skills tienes instaladas?")
    assert p4.accion == "listar_skills_instaladas"

    p5 = cerebro.interpretar("muestra las skills instaladas")
    assert p5.accion == "listar_skills_instaladas"


def test_un_enlace_de_repo_solo_inicia_inspeccion():
    propuesta = CerebroReglas().interpretar(
        "https://github.com/example/blender-skill"
    )

    assert propuesta.accion == "inspeccionar_skill"
    assert propuesta.parametros == {
        "repo_url": "https://github.com/example/blender-skill",
        "nombre": "",
    }


def test_importar_skill_no_instala_dependencias_implicitamente(tmp_path, monkeypatch):
    requirements = tmp_path / "requirements.txt"
    requirements.write_text(
        "atenea_skill_test_dependency_94731==1.0\n", encoding="utf-8"
    )
    llamadas = []

    def run(*args, **kwargs):
        llamadas.append((args, kwargs))
        raise AssertionError("La importación no debe invocar pip.")

    monkeypatch.setattr(installer.subprocess, "run", run)

    resultado = installer._instalar_dependencias_skill(tmp_path)

    assert resultado["instalacion_automatica"] is False
    assert resultado["instalados"] == []
    assert resultado["faltantes_pendientes"] == [
        "atenea_skill_test_dependency_94731==1.0"
    ]
    assert llamadas == []
