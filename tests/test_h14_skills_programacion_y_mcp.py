"""Pruebas para habilidades avanzadas de programación (GSAP, GameDev, Frontend Wizard, Reality Checker)
y estándar Model Context Protocol (MCP) en Atenea.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from brain.programacion import (
    auditar_codigo,
    obtener_contexto_programacion,
)
from brain.rules import CerebroReglas
from core.mcp_client import GestorMCP
from core.schemas import nivel_de, validar
from skills.mcp_bridge import mcp_ejecutar_herramienta, mcp_listar_herramientas


def test_habilidades_programacion_contexto_inteligente():
    """Valida la inyección contextual de Frontend, GSAP, GameDev y Reality Checker."""
    # 1. Petición de frontend y diseño
    ctx_fe = obtener_contexto_programacion("Ayúdame a diseñar una landing page con Tailwind y Glassmorphism")
    assert "FRONTEND WIZARD" in ctx_fe
    assert "REALITY CHECKER" in ctx_fe
    assert "Glassmorphism" in ctx_fe

    # 2. Petición de animación con GSAP
    ctx_gsap = obtener_contexto_programacion("Quiero hacer una animación con timeline de GSAP y ScrollTrigger")
    assert "GSAP" in ctx_gsap
    assert "autoAlpha" in ctx_gsap
    assert "REALITY CHECKER" in ctx_gsap

    # 3. Petición de GameDev
    ctx_game = obtener_contexto_programacion("Cómo hago el salto con coyote time y screen shake en Godot 4")
    assert "GAMEDEV" in ctx_game
    assert "Godot" in ctx_game
    assert "Coyote Time" in ctx_game
    assert "Screen Shake" in ctx_game

    # 4. Mensaje puramente casual no inyecta nada para no contaminar contexto
    ctx_casual = obtener_contexto_programacion("Hola Atenea qué onda cómo estás hoy")
    assert ctx_casual == ""


def test_reality_checker_auditoria_codigo():
    """Valida que el Reality Checker detecte placeholders y funciones vacías."""
    codigo_malo = """
    function calcularTotal(items) {
        // TODO: implementar aquí la lógica
        return 0;
    }
    function vacia() {}
    """
    advs = auditar_codigo(codigo_malo)
    assert len(advs) >= 2
    assert any("TODO" in a for a in advs)
    assert any("vacía" in a for a in advs)

    codigo_limpio = """
    export function sumar(a: number, b: number): number {
        return a + b;
    }
    """
    assert auditar_codigo(codigo_limpio) == []


def test_mcp_schemas_y_niveles():
    """Valida los contratos de esquemas y niveles N0 / N2 para MCP."""
    assert nivel_de("mcp_listar_herramientas") == 0
    assert nivel_de("mcp_ejecutar_herramienta") == 2

    p_list = validar("mcp_listar_herramientas", {"servidor": "filesystem"})
    assert p_list.servidor == "filesystem"

    p_call = validar("mcp_ejecutar_herramienta", {
        "herramienta": "read_file",
        "servidor": "filesystem",
        "argumentos": {"path": "/tmp/test.txt"},
    })
    assert p_call.herramienta == "read_file"
    assert p_call.argumentos["path"] == "/tmp/test.txt"


def test_reglas_clasifican_mcp():
    """Valida que los comandos identifiquen intenciones de MCP."""
    cerebro = CerebroReglas()

    p1 = cerebro.interpretar("Atenea lista las herramientas MCP")
    assert p1.accion == "mcp_listar_herramientas"

    p2 = cerebro.interpretar("muestra los servidores mcp")
    assert p2.accion == "mcp_listar_herramientas"

    p3 = cerebro.interpretar("ejecuta la herramienta mcp read_file")
    assert p3.accion == "mcp_ejecutar_herramienta"
    assert p3.parametros["herramienta"] == "read_file"


def test_gestor_mcp_configuracion_y_fallback(tmp_path):
    """Prueba la carga, creación de plantilla y aislamiento del GestorMCP."""
    cfg_file = tmp_path / "mcp_servers.json"
    gestor = GestorMCP(ruta_config=cfg_file)

    assert cfg_file.exists()
    servidores = gestor.listar_servidores()
    assert len(servidores) >= 2
    nombres = [s["nombre"] for s in servidores]
    assert "filesystem" in nombres
    assert "browser" in nombres


def test_skills_mcp_listar_y_ejecutar():
    """Valida el puente de skills para MCP con mocks de proceso JSON-RPC."""
    permisos = SimpleNamespace(config=SimpleNamespace())

    with patch("skills.mcp_bridge.obtener_gestor_mcp") as mock_gestor_fn:
        mock_gestor = MagicMock()
        mock_gestor_fn.return_value = mock_gestor

        mock_gestor.listar_herramientas.return_value = [
            {"name": "fetch_url", "description": "Descarga contenido web", "servidor_mcp": "fetch"}
        ]
        mock_gestor.ejecutar_herramienta.return_value = {
            "content": [{"type": "text", "text": "Contenido extraído exitosamente de la página"}]
        }

        # Prueba listar
        p_list = SimpleNamespace(servidor="")
        res_list = mcp_listar_herramientas(p_list, permisos)
        assert "fetch_url" in res_list
        assert "Descarga contenido web" in res_list

        # Prueba ejecutar
        p_exec = SimpleNamespace(herramienta="fetch_url", servidor="fetch", argumentos={"url": "https://example.com"})
        res_exec = mcp_ejecutar_herramienta(p_exec, permisos)
        assert "Contenido extraído exitosamente" in res_exec
