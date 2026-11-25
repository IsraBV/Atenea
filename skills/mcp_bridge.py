"""Skill mcp_bridge: conexión entre el orquestador de Atenea y herramientas del estándar MCP.

Soporta listar herramientas de servidores MCP y ejecutarlas con validación de seguridad.
"""
from __future__ import annotations

import json
from typing import Any

from core.mcp_client import obtener_gestor_mcp
from core.permissions import Permisos


def mcp_listar_herramientas(parametros: Any, permisos: Permisos) -> str:
    """Descubre y formatea las herramientas disponibles en los servidores MCP configurados."""
    _ = permisos
    servidor = str(getattr(parametros, "servidor", "") or "").strip()
    gestor = obtener_gestor_mcp()
    herramientas = gestor.listar_herramientas(servidor)

    if not herramientas:
        servidores = gestor.listar_servidores()
        if not servidores:
            return "No hay servidores MCP configurados en 'config/mcp_servers.json'."
        nombres = [s["nombre"] + (" (habilitado)" if s["habilitado"] else " (deshabilitado)") for s in servidores]
        return (
            f"Servidores MCP configurados: {', '.join(nombres)}.\n"
            "Ninguno tiene herramientas disponibles actualmente. Asegúrate de habilitarlos en 'config/mcp_servers.json'."
        )

    lineas = [f"Herramientas MCP disponibles ({len(herramientas)}):"]
    for t in herramientas:
        nombre = t.get("name", "sin_nombre")
        serv = t.get("servidor_mcp", "")
        desc = t.get("description", "Sin descripción")
        lineas.append(f"- [{serv}] {nombre}: {desc}")

    return "\n".join(lineas)


def mcp_ejecutar_herramienta(parametros: Any, permisos: Permisos) -> str:
    """Ejecuta una herramienta en un servidor MCP tras pasar por la validación de nivel y permisos de Atenea."""
    _ = permisos
    servidor = str(getattr(parametros, "servidor", "") or "").strip()
    herramienta = str(getattr(parametros, "herramienta", "") or "").strip()
    argumentos = getattr(parametros, "argumentos", {}) or {}
    if not isinstance(argumentos, dict):
        argumentos = {}

    gestor = obtener_gestor_mcp()

    # Si no especificó servidor, buscar qué servidor tiene esa herramienta
    if not servidor:
        todas = gestor.listar_herramientas()
        for t in todas:
            if t.get("name") == herramienta:
                servidor = str(t.get("servidor_mcp", ""))
                break

    if not servidor:
        return f"No se encontró ningún servidor MCP activo para la herramienta '{herramienta}'."

    resultado = gestor.ejecutar_herramienta(servidor, herramienta, argumentos)
    if "error" in resultado:
        return f"Error ejecutando '{herramienta}' en MCP [{servidor}]: {resultado['error']}"

    # Extraer contenido de respuesta estándar MCP
    content = resultado.get("content", [])
    textos: list[str] = []
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                textos.append(str(item.get("text", "")))
            elif isinstance(item, str):
                textos.append(item)

    if textos:
        return "\n".join(textos)
    return json.dumps(resultado, indent=2, ensure_ascii=False)
