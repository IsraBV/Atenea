"""Skills de hardware y energia con destinos limitados por lista blanca."""
from __future__ import annotations

import ctypes
import json
import os
import socket
import ssl
import subprocess  # nosec B404
import sys
from pathlib import Path
from typing import Any

from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

from core.permissions import (
    DispositivoHardware,
    PermissionDenied,
    validar_config_wol,
    validar_mac_wol,
)

PUERTO_ESP32_POR_DEFECTO = 8766
DEMORA_APAGADO_SEGUNDOS = 60
_TIPOS_MENSAJE = {"display", "relay", "led", "ping"}


def _conectar_websocket(
    uri: str, token: str, timeout: float, contexto_tls: ssl.SSLContext
) -> Any:
    return connect(
        uri,
        additional_headers={"Authorization": f"Bearer {token}"},
        open_timeout=timeout,
        close_timeout=timeout,
        ssl=contexto_tls,
    )


def _validar_mensaje(mensaje: dict[str, Any]) -> None:
    tipo = mensaje.get("type")
    if tipo not in _TIPOS_MENSAJE:
        raise PermissionDenied("tipo de mensaje ESP32 no permitido")
    if tipo == "relay":
        if (
            set(mensaje) != {"type", "id", "state"}
            or type(mensaje["id"]) is not int
            or not 0 <= mensaje["id"] <= 255
            or type(mensaje["state"]) is not bool
        ):
            raise PermissionDenied("mensaje de rele ESP32 invalido")
    elif tipo == "display":
        if (
            set(mensaje) - {"type", "text", "color"}
            or not isinstance(mensaje.get("text"), str)
            or len(mensaje["text"]) > 256
            or (
                "color" in mensaje
                and (
                    not isinstance(mensaje["color"], str)
                    or len(mensaje["color"]) > 32
                )
            )
        ):
            raise PermissionDenied("mensaje display ESP32 invalido")
    elif tipo == "led":
        if (
            set(mensaje) != {"type", "r", "g", "b"}
            or any(
                type(mensaje.get(c)) is not int or not 0 <= mensaje[c] <= 255
                for c in "rgb"
            )
        ):
            raise PermissionDenied("mensaje LED ESP32 invalido")
    elif set(mensaje) != {"type"}:
        raise PermissionDenied("mensaje ping ESP32 invalido")


def _enviar_mensaje(
    nombre: str, dispositivo: DispositivoHardware, mensaje: dict[str, Any], permisos: Any
) -> str:
    _validar_mensaje(mensaje)
    token = os.environ.get(dispositivo.token_env, "")
    if not token.strip():
        raise PermissionDenied(
            f"falta el token del dispositivo en la variable {dispositivo.token_env}"
        )

    contexto_tls = ssl.create_default_context(cafile=dispositivo.ca_file)
    uri = f"wss://{dispositivo.host}:{dispositivo.puerto}"
    timeout = permisos.config.timeout_hardware
    if timeout <= 0:
        raise PermissionDenied("el timeout de hardware debe ser mayor que cero")
    try:
        with _conectar_websocket(uri, token, timeout, contexto_tls) as conexion:
            conexion.send(json.dumps(mensaje, separators=(",", ":"), ensure_ascii=True))
    except (OSError, TimeoutError, ssl.SSLError, WebSocketException) as exc:
        raise ConnectionError(
            f"conexion ESP32 fallida ({exc}); estado del actuador {nombre} desconocido"
        ) from exc
    return f"Comando enviado a {nombre}; el estado fisico no esta confirmado."


def control_luz(parametros: Any, permisos: Any) -> str:
    nombre = str(parametros.dispositivo or "").strip().lower()
    dispositivo = permisos.dispositivo_de(nombre)
    if dispositivo.relay_id is None:
        raise PermissionDenied("el dispositivo no tiene un rele de luz configurado")
    mensaje = {
        "type": "relay",
        "id": dispositivo.relay_id,
        "state": parametros.estado == "on",
    }
    return _enviar_mensaje(nombre, dispositivo, mensaje, permisos)


def esp32_comando(parametros: Any, permisos: Any) -> str:
    nombre = str(parametros.dispositivo).strip().lower()
    dispositivo = permisos.dispositivo_de(nombre)
    mensaje = dispositivo.comandos.get(parametros.comando)
    if mensaje is None:
        raise PermissionDenied(f"comando no permitido para el dispositivo: {parametros.comando}")
    return _enviar_mensaje(nombre, dispositivo, mensaje, permisos)


def wol(parametros: Any, permisos: Any) -> str:
    """Envia el paquete magico solo al destino Wake-on-LAN configurado."""
    del parametros
    config = permisos.config
    mac = validar_mac_wol(config.wol_mac)
    validar_config_wol(config.wol_broadcast, config.wol_puerto)
    bytes_mac = bytes.fromhex(mac.replace(":", ""))
    paquete = b"\xff" * 6 + bytes_mac * 16
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(paquete, (config.wol_broadcast, config.wol_puerto))
    return f"Paquete Wake-on-LAN enviado al destino configurado ({mac})."


def _apagar_windows() -> None:
    if sys.platform != "win32":
        raise OSError("apagar esta disponible solo en Windows")
    system_root = os.environ.get("SystemRoot")
    if not system_root:
        raise OSError("no se pudo localizar el directorio de Windows")
    ejecutable = Path(system_root) / "System32" / "shutdown.exe"
    if not ejecutable.is_absolute():
        raise OSError("ruta de shutdown.exe invalida")
    subprocess.run(
        [str(ejecutable), "/s", "/t", str(DEMORA_APAGADO_SEGUNDOS)],
        check=True,
        timeout=10,
        shell=False,
    )  # nosec B603


def _suspender_windows() -> None:
    if sys.platform != "win32":
        raise OSError("suspender esta disponible solo en Windows")
    api = ctypes.WinDLL("powrprof.dll").SetSuspendState
    api.argtypes = [ctypes.c_bool, ctypes.c_bool, ctypes.c_bool]
    api.restype = ctypes.c_bool
    if not api(False, False, False):
        raise OSError(ctypes.get_last_error(), "Windows no pudo suspender el equipo")


def apagar(parametros: Any, permisos: Any) -> str:
    del parametros
    if permisos.config.simular_hardware:
        return "Simulacion: apagado programado para 60 segundos; no se modifico el sistema."
    _apagar_windows()
    return (
        f"Apagado programado para {DEMORA_APAGADO_SEGUNDOS} segundos; "
        "puede cancelarse con shutdown /a."
    )


def suspender(parametros: Any, permisos: Any) -> str:
    del parametros
    if permisos.config.simular_hardware:
        return "Simulacion: el equipo entraria en suspension; no se modifico el sistema."
    _suspender_windows()
    return "Windows inicio la suspension."
