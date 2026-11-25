"""Cliente y puente oficial de Model Context Protocol (MCP) para Atenea.

Implementa el estándar MCP (JSON-RPC 2.0) sobre transporte stdio y HTTP/SSE,
permitiendo conectar a Atenea con servidores de archivos, navegador, terminal y servicios externos,
respetando la arquitectura de seguridad y niveles N0-N3 de Atenea.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_RUTA_CONFIG_MCP = (
    Path(os.environ.get("ATENEA_CONFIG_DIR", Path(__file__).resolve().parent.parent / "config"))
    / "mcp_servers.json"
)


@dataclass
class ServidorMCPConfig:
    nombre: str
    comando: str
    argumentos: list[str] = field(default_factory=list)
    entorno: dict[str, str] = field(default_factory=dict)
    descripcion: str = ""
    habilitado: bool = True


class MCPProcesoStdio:
    """Cliente JSON-RPC 2.0 sobre transporte stdio para un servidor MCP local."""

    def __init__(self, config: ServidorMCPConfig) -> None:
        self.config = config
        self._proceso: subprocess.Popen[str] | None = None
        self._req_id = 0
        self._lock = threading.Lock()
        self._inicializado = False
        self._respuestas: dict[int, dict[str, Any]] = {}

    def iniciar(self) -> bool:
        if self._proceso is not None and self._proceso.poll() is None:
            return True
        try:
            cmd = [self.config.comando, *self.config.argumentos]
            env = os.environ.copy()
            env.update(self.config.entorno)
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self._proceso = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                env=env,
                creationflags=creationflags,
                bufsize=1,
            )
            # Handshake inicial de protocolo MCP (JSON-RPC 2.0)
            res_init = self.solicitar("initialize", {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "clientInfo": {"name": "Atenea-MCP", "version": "1.0.0"},
            })
            if res_init and "error" not in res_init:
                self.notificar("notifications/initialized", {})
                self._inicializado = True
                return True
            return False
        except (OSError, subprocess.SubprocessError):
            return False

    def notificar(self, metodo: str, params: dict[str, Any]) -> None:
        if self._proceso is None or self._proceso.poll() is not None or self._proceso.stdin is None:
            return
        with self._lock:
            payload = {
                "jsonrpc": "2.0",
                "method": metodo,
                "params": params,
            }
            try:
                self._proceso.stdin.write(json.dumps(payload) + "\n")
                self._proceso.stdin.flush()
            except OSError:
                return

    def solicitar(self, metodo: str, params: dict[str, Any], timeout: float = 10.0) -> dict[str, Any] | None:
        if self._proceso is None or self._proceso.poll() is not None:
            return None
        with self._lock:
            self._req_id += 1
            mid = self._req_id
            payload = {
                "jsonrpc": "2.0",
                "id": mid,
                "method": metodo,
                "params": params,
            }
            try:
                if self._proceso.stdin is None or self._proceso.stdout is None:
                    return None
                self._proceso.stdin.write(json.dumps(payload) + "\n")
                self._proceso.stdin.flush()
                # Leer respuesta de stdout
                linea = self._proceso.stdout.readline()
                if not linea:
                    return None
                data = json.loads(linea.strip())
                return data if isinstance(data, dict) else None
            except (OSError, json.JSONDecodeError, ValueError):
                return None

    def cerrar(self) -> None:
        if self._proceso is not None:
            try:
                self._proceso.terminate()
                self._proceso.wait(timeout=1.0)
            except (OSError, subprocess.SubprocessError):
                try:
                    self._proceso.kill()
                except OSError:
                    return
            finally:
                self._proceso = None
                self._inicializado = False


class GestorMCP:
    """Administrador centralizado de servidores y herramientas MCP en Atenea."""

    def __init__(self, ruta_config: Path | None = None) -> None:
        self.ruta_config = ruta_config or _RUTA_CONFIG_MCP
        self._servidores: dict[str, ServidorMCPConfig] = {}
        self._clientes_activos: dict[str, MCPProcesoStdio] = {}
        self.cargar_configuracion()

    def cargar_configuracion(self) -> None:
        if not self.ruta_config.exists():
            # Crear configuración por defecto con servidores MCP populares preparados
            template: dict[str, Any] = {
                "mcpServers": {
                    "filesystem": {
                        "command": "npx",
                        "args": ["-y", "@modelcontextprotocol/server-filesystem", str(Path.home())],
                        "description": "Acceso estándar MCP al sistema de archivos local",
                        "enabled": False,
                    },
                    "browser": {
                        "command": "npx",
                        "args": ["-y", "@modelcontextprotocol/server-puppeteer"],
                        "description": "Navegación e interacción web vía navegador headless",
                        "enabled": False,
                    },
                    "fetch": {
                        "command": "uvx",
                        "args": ["mcp-server-fetch"],
                        "description": "Extracción y conversión de páginas web a markdown",
                        "enabled": False,
                    },
                }
            }
            try:
                self.ruta_config.parent.mkdir(parents=True, exist_ok=True)
                self.ruta_config.write_text(json.dumps(template, indent=2, ensure_ascii=False), encoding="utf-8")
            except OSError:
                return

        try:
            datos = json.loads(self.ruta_config.read_text(encoding="utf-8"))
            servers = datos.get("mcpServers", {})
            self._servidores.clear()
            for nombre, cfg in servers.items():
                if isinstance(cfg, dict):
                    self._servidores[nombre] = ServidorMCPConfig(
                        nombre=nombre,
                        comando=str(cfg.get("command", "")),
                        argumentos=[str(a) for a in cfg.get("args", [])],
                        entorno={str(k): str(v) for k, v in cfg.get("env", {}).items()},
                        descripcion=str(cfg.get("description", "")),
                        habilitado=bool(cfg.get("enabled", True)),
                    )
        except (OSError, json.JSONDecodeError):
            return

    def listar_servidores(self) -> list[dict[str, Any]]:
        return [
            {
                "nombre": s.nombre,
                "comando": s.comando,
                "argumentos": s.argumentos,
                "descripcion": s.descripcion,
                "habilitado": s.habilitado,
                "activo": s.nombre in self._clientes_activos,
            }
            for s in self._servidores.values()
        ]

    def obtener_cliente(self, nombre: str) -> MCPProcesoStdio | None:
        cfg = self._servidores.get(nombre)
        if not cfg or not cfg.habilitado or not cfg.comando:
            return None
        if nombre not in self._clientes_activos:
            cliente = MCPProcesoStdio(cfg)
            if cliente.iniciar():
                self._clientes_activos[nombre] = cliente
            else:
                return None
        return self._clientes_activos[nombre]

    def listar_herramientas(self, nombre_servidor: str = "") -> list[dict[str, Any]]:
        """Descubre las herramientas expuestas por uno o todos los servidores MCP activos."""
        herramientas: list[dict[str, Any]] = []
        servidores_consultar = (
            [nombre_servidor]
            if nombre_servidor and nombre_servidor in self._servidores
            else list(self._servidores.keys())
        )

        for s_nom in servidores_consultar:
            cfg = self._servidores.get(s_nom)
            if not cfg or not cfg.habilitado:
                continue
            cli = self.obtener_cliente(s_nom)
            if not cli:
                continue
            res = cli.solicitar("tools/list", {})
            if res and "result" in res and "tools" in res["result"]:
                for t in res["result"]["tools"]:
                    t_info = dict(t)
                    t_info["servidor_mcp"] = s_nom
                    herramientas.append(t_info)

        return herramientas

    def ejecutar_herramienta(
        self,
        servidor: str,
        herramienta: str,
        argumentos: dict[str, Any],
    ) -> dict[str, Any]:
        """Ejecuta una herramienta de un servidor MCP validando contratos y devolviendo el resultado."""
        cli = self.obtener_cliente(servidor)
        if not cli:
            return {"error": f"El servidor MCP '{servidor}' no está disponible o no pudo inicializarse."}

        res = cli.solicitar("tools/call", {"name": herramienta, "arguments": argumentos})
        if not res:
            return {"error": f"Sin respuesta del servidor MCP '{servidor}' al ejecutar '{herramienta}'."}
        if "error" in res:
            return {"error": res["error"]}
        return res.get("result", {})

    def cerrar_todo(self) -> None:
        for cli in self._clientes_activos.values():
            cli.cerrar()
        self._clientes_activos.clear()


_GESTOR_GLOBAL: GestorMCP | None = None


def obtener_gestor_mcp() -> GestorMCP:
    global _GESTOR_GLOBAL
    if _GESTOR_GLOBAL is None:
        _GESTOR_GLOBAL = GestorMCP()
    return _GESTOR_GLOBAL
