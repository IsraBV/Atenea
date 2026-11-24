"""Skills de informacion del sistema (N0). Solo leen, no modifican nada."""
from __future__ import annotations

import ctypes
import os
import shutil
from datetime import datetime
from typing import Any


def consultar_hora(parametros: Any, permisos: Any = None) -> str:
    return datetime.now().strftime("%H:%M:%S")


def _ram_total_bytes() -> int | None:
    if os.name == "nt":
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        estado = MEMORYSTATUSEX()
        estado.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(estado)):
            return int(estado.ullTotalPhys)
        return None

    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")  # type: ignore[attr-defined]
    except (ValueError, OSError, AttributeError):
        return None


def _gb(valor: int | None) -> str:
    if valor is None:
        return "desconocido"
    return f"{valor / (1024 ** 3):.1f} GB"


def consultar_ram(parametros: Any, permisos: Any = None) -> str:
    total = _ram_total_bytes()
    return f"RAM total: {_gb(total)}"


def consultar_recursos(parametros: Any, permisos: Any = None) -> str:
    recurso = parametros.recurso
    if recurso == "ram":
        return consultar_ram(parametros, permisos)
    if recurso == "cpu":
        return f"CPU: {os.cpu_count()} nucleos logicos"
    if recurso in {"gpu", "vram"}:
        # La lectura real con NVML llega con el Resource Guard (H1 completo).
        return f"{recurso.upper()}: sensor no disponible en este hito"
    libre = shutil.disk_usage(os.path.abspath(os.sep)).free
    return f"Disco libre: {_gb(libre)}"
