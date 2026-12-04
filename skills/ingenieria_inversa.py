"""Ingeniería inversa defensiva y auditoría de portabilidad para Atenea.

Este módulo implementa en Python, sin Node ni ejecutar el objetivo, las
evidencias estáticas que Atenea necesita para revisar binarios y paquetes
sospechosos antes de autorizar cualquier extracción:

1. Identificación de formato por firma (PE/ELF/Mach-O/ZIP/7z/RAR/torrent/...).
2. Análisis PE profundo: cabeceras, secciones, permisos R/W/X, entropía,
   imports y exports (con ordinales), delay-loads, tabla de certificados
   Authenticode (presencia, sin validar), depurador/PDB, TLS callbacks,
   overlays y marcadores de plataforma (Xbox GDK / .NET / Windows).
3. Indicadores (IOCs) acotados: URLs, dominios, IPs públicas, rutas, claves de
   registro y cadenas de técnicas conocidas (MITRE ATT&CK).
4. Inventario de torrents `.torrent` (bencode) sin descargar nada: trackers,
   tamaño total, extensión y archivos ejecutables, info-hash.
5. Inventario de archivos comprimidos (ZIP) sin descomprimir: rutas con
   traversal, cifrado, bombas de compresión.
6. Cuarentena verificada: copia con SHA-256 comprobado, análisis propio y
   Windows Defender, manifiesto JSON y veredicto separado de
   "apto para extraer" frente a "apto para ejecutar".
7. Puente opcional con la CLI oficial de REA: ejecuta solo comandos de
   inspección de la allowlist, nunca `extract-artifact` ni ejecución.
8. Auditoría acotada de proyectos fuente autorizados: inventario recursivo,
   detección de motores/build files y señales de dependencias de plataforma.
9. Desensamblado estático acotado de PE x86/x64 con Capstone; emite
   instrucciones desde el punto de entrada o un RVA, sin reconstruir fuentes.

Reglas de seguridad (alineadas con `skills/security/*.md`):
- El objetivo NUNCA se ejecuta ni se carga en memoria como código.
- No se descargan torrentes ni se resuelven sus enlaces.
- No se escribe nada dentro del código de Atenea: la cuarentena vive en
  ``%LOCALAPPDATA%\\Atenea\\cuarentena`` por defecto.
- Todo resultado es evidencia explicable; la ausencia de hallazgos no es una
  garantía absoluta, solo ausencia de indicadores conocidos.
- La auditoría de portabilidad solo lee código fuente/configuración autorizado;
  no extrae, descifra ni modifica recursos. El desensamblado solo decodifica
  tramos PE limitados y no reconstruye ni parchea el ejecutable.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import mmap
import os
import re
import shutil
import socket
import sqlite3
import stat
import struct
import subprocess
import time
import urllib.error
import urllib.request
import zipfile
from collections import Counter
from collections.abc import Iterator
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Self
from urllib.parse import quote, urlsplit

from skills.antivirus import (
    calcular_entropia_shannon,
    ejecutar_analisis_profundo_atenea,
    ejecutar_defender_cli,
)

# --------------------------------------------------------------------------- #
# Límites defensivos: la ingeniería inversa no debe agotar la máquina.
# --------------------------------------------------------------------------- #
_MAX_MUESTRA_ENTROPIA = 4 * 1024 * 1024
_MAX_CADENAS_BYTES = 64 * 1024 * 1024
_MAX_CADENAS_SALIDA = 400
_MAX_IMPORTS_POR_DLL = 400
_MAX_EXPORTS = 400
_MAX_DESENSAMBLE_BYTES = 64 * 1024
_MAX_DESENSAMBLE_INSTRUCCIONES = 500
_MAX_PROYECTO_ARCHIVOS = 200_000
_MAX_PROYECTO_FUENTE_BYTES = 256 * 1024 * 1024
_MAX_PROYECTO_FUENTE_ARCHIVO = 2 * 1024 * 1024
_REA_TIMEOUT_S = 180
_REA_SALIDA_MAX = 4 * 1024 * 1024

_EXTENSIONES_FUENTE = {
    ".c", ".cc", ".cpp", ".cs", ".gd", ".go", ".h", ".hpp", ".java", ".js",
    ".jsx", ".kt", ".lua", ".m", ".mm", ".py", ".rs", ".shader", ".sh",
    ".swift", ".ts", ".tsx", ".xml", ".yaml", ".yml", ".json", ".toml",
    ".ini", ".cmake", ".godot", ".uproject", ".vcxproj", ".txt",
}
_DIRECTORIOS_GENERADOS = {
    ".git", ".hg", ".svn", ".venv", "binaries", "build", "cache", "caches",
    "deriveddatacache", "dist", "intermediate", "library", "node_modules",
    "obj", "saved", "temp", "vendor",
}
_MARCADORES_PLATAFORMA: dict[str, tuple[bytes, ...]] = {
    "Windows/Win32": (b"windows.h", b"win32", b"_win32"),
    "DirectX/D3D": (b"d3d11", b"d3d12", b"dxgi", b"directx"),
    "Xbox/GDK": (b"xbox", b"gaming.xbox", b"xg_x"),
    "POSIX/Linux": (b"__linux__", b"unistd.h", b"posix"),
}

# Comandos de REA permitidos: solo lectura/inventario. Nunca extracción ni
# ejecución del objetivo, ni setup, ni uninstall.
_COMANDOS_REA_PERMITIDOS = frozenset(
    {
        "inspect-pe-imports",
        "inspect-pe-certificates",
        "inspect-artifact",
        "inspect-managed-artifact",
        "inspect-managed-members",
        "inspect-go-binary",
        "inspect-rust-binary",
        "inspect-elf-notes",
        "inspect-elf-dependencies",
        "inspect-elf-debug-link",
        "inspect-elf-unwind-ranges",
        "inspect-dwarf-units",
        "inspect-windows-shortcut",
        "inspect-python-pyc",
        "inspect-kernel-module",
        "inspect-model-artifact",
        "inspect-il2cpp-metadata",
        "inspect-sqlite-database",
        "inspect-yara-matches",
        "inspect-analysis-view",
        "inspect-macho",
        "inspect-managed-native-boundaries",
        "inspect-native-initializers",
        "inspect-kernel-build-config",
        "inspect-electron-fuses",
        "inspect-with-objdump",
        "analyze-javascript-application",
        "analyze",
        "providers",
        "capabilities",
        "doctor",
    }
)

_MAGIC_FORMATOS: list[tuple[bytes, str]] = [
    (b"MZ", "PE (Windows)"),
    (b"\x7fELF", "ELF (Linux/Unix)"),
    (b"\xfe\xed\xfa\xce", "Mach-O 32 big-endian"),
    (b"\xce\xfa\xed\xfe", "Mach-O 32 little-endian"),
    (b"\xfe\xed\xfa\xcf", "Mach-O 64 big-endian"),
    (b"\xcf\xfa\xed\xfe", "Mach-O 64 little-endian"),
    (b"\xca\xfe\xba\xbe", "Mach-O universal / Java class"),
    (b"GGUF", "Modelo IA GGUF"),
    (b"SQLite format 3\x00", "Base de datos SQLite 3"),
    (b"PK\x03\x04", "ZIP (o DOCX/XLSX/APK/JAR)"),
    (b"7z\xbc\xaf\x27\x1c", "7-Zip"),
    (b"Rar!\x1a\x07", "RAR"),
    (b"\x1f\x8b", "GZip"),
    (b"BZh", "BZip2"),
    (b"\xfd7zXZ\x00", "XZ"),
    (b"%PDF", "PDF"),
    (b"{\\rtf", "RTF"),
    (b"d8:announce", "Torrent (bencode)"),
    (b"dex\n", "Dalvik DEX (Android)"),
    (b"!<arch>\n", "Debian/ar"),
    (b"\x00asm", "WebAssembly"),
    (b"MSCF", "Microsoft Cabinet (CAB)"),
    (b"ITSF", "CHM (ayuda HTML compilada)"),
]

_EXT_EJECUTABLES = {
    ".exe", ".dll", ".scr", ".sys", ".com", ".bat", ".cmd", ".ps1", ".psm1",
    ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta", ".msi", ".msp",
    ".lnk", ".jar", ".apk", ".sh", ".py", ".pyw", ".cpl", ".ocx", ".pif",
}

_PATRONES_CADENAS: dict[str, re.Pattern[bytes]] = {
    "url": re.compile(rb"(?i)\b(?:https?|ftp)://[\x21-\x7e]{4,200}"),
    "dominio": re.compile(
        rb"(?i)\b(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
        rb"(?:com|net|org|ru|cn|xyz|top|io|info|biz|su|cc|tk|online|site|club|"
        rb"shop|live|pro|app|dev|me|co|tv|link|click|zip|mov)\b"
    ),
    "ipv4": re.compile(rb"\b(?:\d{1,3}\.){3}\d{1,3}\b"),
    "pdb": re.compile(rb"(?i)\b[a-z]:\\[\x21-\x7e]{3,200}\.pdb"),
    "registro": re.compile(rb"(?i)\b(?:HKLM|HKCU|HKCR|HKU|HKCC)\\[A-Za-z0-9 _\\.\\-]{3,200}"),
    "ruta_windows": re.compile(
        rb"(?i)\b[a-z]:\\(?:[a-z0-9 _.()\-]{1,80}\\){1,6}[a-z0-9 _.()\-]{1,80}"
    ),
    "correo": re.compile(rb"(?i)\b[a-z0-9._%+-]{2,64}@[a-z0-9.-]{2,190}\.[a-z]{2,12}\b"),
    "wallet_btc": re.compile(rb"\b(?:bc1[a-z0-9]{25,62}|[13][a-km-zA-HJ-NP-Z1-9]{25,34})\b"),
}

# Cadenas que suelen aparecer en droppers, persistencia y evasión. Se buscan
# como bytes en minúsculas para no depender de mayúsculas.
_TOKENS_SOSPECHOSOS: dict[str, bytes] = {
    "powershell con base64": b"-encodedcommand",
    "powerShell con -enc": b"powershell -enc",
    "bypass de política de ejecución": b"-executionpolicy bypass",
    "invoke-expression": b"invoke-expression",
    "descarga certutil": b"certutil -urlcache",
    "bitsadmin transfer": b"bitsadmin /transfer",
    "borrado de instantáneas": b"vssadmin delete shadows",
    "persistencia Run": b"\\currentversion\\run",
    "tarea programada oculta": b"schtasks /create",
    "cuenta de servicio": b"net user " ,
    "desactivar Defender": b"set-mppreference -disable",
    "inyección remota": b"createremotethread",
    "keylogger": b"getasynckeystate",
    "cifrado de archivos": b"cryptencrypt",
    "nota de rescate": b"your files have been encrypted",
    "minero XMRig": b"xmrig",
    "botnet Discord webhook": b"discord.com/api/webhooks",
    "telegram bot": b"api.telegram.org/bot",
}

_NOMBRES_MAQUINA = {
    0x014C: "x86 (i386)",
    0x8664: "x64 (AMD64)",
    0x01C0: "ARM",
    0x01C4: "ARMv7 (Thumb-2)",
    0xAA64: "ARM64",
    0x0200: "IA64",
    0x0166: "MIPS",
    0x01F0: "PowerPC",
    0x5032: "RISC-V 32",
    0x5064: "RISC-V 64",
}

_SUBSISTEMAS = {
    1: "Native",
    2: "Windows GUI",
    3: "Windows Console",
    5: "OS/2 Console",
    7: "POSIX Console",
    9: "Windows CE GUI",
    10: "EFI Application",
    11: "EFI Boot Service",
    12: "EFI Runtime",
    13: "Xbox",
    14: "Windows Boot Application",
}

_PACKERS = {
    "upx0", "upx1", "upx2", ".vmp", ".vmp0", ".vmp1", "themida", ".themida",
    ".aspack", ".mpress", "pec1", "pec2", ".pogo", ".petite", ".enigma",
}

_IMPORTS_PELIGROSAS: dict[str, tuple[str, ...]] = {
    "inyeccion_memoria": (
        "VirtualAllocEx", "WriteProcessMemory", "CreateRemoteThread",
        "NtMapViewOfSection", "QueueUserAPC", "SetWindowsHookEx",
        "RtlCreateUserThread", "NtCreateThreadEx",
    ),
    "robo_credenciales": (
        "CryptUnprotectData", "VaultGetItem", "GetClipboardData",
        "GetAsyncKeyState", "CredReadW", "LsaEnumerateLogonSessions",
    ),
    "anti_analisis": (
        "IsDebuggerPresent", "CheckRemoteDebuggerPresent",
        "NtQueryInformationProcess", "OutputDebugStringA",
        "NtSetInformationThread",
    ),
    "persistencia_c2": (
        "RegSetValueExW", "RegSetValueExA", "CreateServiceW", "CreateServiceA",
        "URLDownloadToFileW", "URLDownloadToFileA", "WinHttpOpen",
        "InternetOpenW", "InternetOpenA", "ShellExecuteW", "ShellExecuteA",
    ),
    "ransomware": ("CryptEncrypt", "CryptGenKey", "BCryptEncrypt"),
}


# --------------------------------------------------------------------------- #
# Utilidades básicas
# --------------------------------------------------------------------------- #
def _ahora() -> str:
    return datetime.now(UTC).isoformat()


def _a_texto(valor: Any) -> str:
    """Convierte bytes de bencode a texto sin el prefijo ``b'...'``."""
    if isinstance(valor, bytes):
        return valor.decode("latin-1", "replace")
    return str(valor)


def _sha256_archivo(ruta: Path) -> str:
    h = hashlib.sha256()
    with ruta.open("rb") as fh:
        while bloque := fh.read(1024 * 1024):
            h.update(bloque)
    return h.hexdigest()


def _leer_bytes(ruta: Path, maximo: int | None = None) -> bytes:
    with ruta.open("rb") as fh:
        return fh.read(maximo) if maximo is not None else fh.read()


def detectar_formato(ruta: Path) -> dict[str, Any]:
    """Identifica el formato por firma, sin confiar en la extensión."""
    try:
        with ruta.open("rb") as fh:
            cabecera = fh.read(512)
    except OSError as exc:
        return {"formato": "desconocido", "error": str(exc)}

    for firma, nombre in _MAGIC_FORMATOS:
        if cabecera.startswith(firma):
            return {"formato": nombre, "firma": firma[:8].hex(), "extension": ruta.suffix.lower()}

    if cabecera[:1] == b"d" and b"announce" in cabecera:
        return {"formato": "Torrent (bencode)", "extension": ruta.suffix.lower()}

    if ruta.suffix.lower() == ".asar" and len(cabecera) >= 16:
        data_sz, hdr_sz, _pay_sz, str_len = struct.unpack_from("<IIII", cabecera, 0)
        if data_sz == 4 and hdr_sz >= 8 and 2 <= str_len <= 16 * 1024 * 1024:
            return {"formato": "Paquete Electron ASAR", "extension": ".asar"}

    if ruta.suffix.lower() == ".safetensors" and len(cabecera) >= 10:
        hdr_len = struct.unpack_from("<Q", cabecera, 0)[0]
        if 2 <= hdr_len <= 16 * 1024 * 1024 and cabecera[8:9] == b"{":
            return {"formato": "Modelo IA Safetensors", "extension": ".safetensors"}

    # Texto/script: heurística conservadora.
    if cabecera[:1] in (b"#", b"<", b"{", b"[") or b"\n" in cabecera[:200]:
        try:
            muestra = cabecera.decode("utf-8")
        except UnicodeDecodeError:
            muestra = ""
        if muestra.startswith("#!"):
            return {"formato": "Script con shebang", "extension": ruta.suffix.lower()}
        if "<html" in muestra.lower() or "<!doctype" in muestra.lower():
            return {"formato": "HTML", "extension": ruta.suffix.lower()}
        if cabecera[:2] == b"#!":
            return {"formato": "Script", "extension": ruta.suffix.lower()}

    return {"formato": "desconocido", "extension": ruta.suffix.lower()}


# --------------------------------------------------------------------------- #
# Analizador PE
# --------------------------------------------------------------------------- #
class _VistaArchivo:
    """Acceso mmap de solo lectura, para no cargar binarios gigantes en RAM."""

    def __init__(self, ruta: Path) -> None:
        self.ruta = ruta
        self._fh = ruta.open("rb")
        self.tamano = os.fstat(self._fh.fileno()).st_size
        self.datos = (
            mmap.mmap(self._fh.fileno(), 0, access=mmap.ACCESS_READ)
            if self.tamano > 0
            else b""
        )

    def cerrar(self) -> None:
        if isinstance(self.datos, mmap.mmap):
            self.datos.close()
        self._fh.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.cerrar()


def _u16(datos: Any, off: int) -> int:
    return struct.unpack_from("<H", datos, off)[0]


def _u32(datos: Any, off: int) -> int:
    return struct.unpack_from("<I", datos, off)[0]


def _u64(datos: Any, off: int) -> int:
    return struct.unpack_from("<Q", datos, off)[0]


def _cstring(datos: Any, inicio: int, limite: int = 512) -> str:
    if inicio < 0 or inicio >= len(datos):
        return ""
    fin = min(len(datos), inicio + limite)
    cero = datos.find(b"\x00", inicio, fin)
    if cero < 0:
        cero = fin
    return bytes(datos[inicio:cero]).decode("latin-1", errors="replace")


def _rva_a_offset(rva: int, secciones: list[dict[str, int]]) -> int | None:
    for sec in secciones:
        inicio = sec["va"]
        fin = inicio + max(sec["vs"], sec["rs"])
        if inicio <= rva < fin:
            return sec["rp"] + (rva - inicio)
    return None


def _entropia_muestra(datos: Any, inicio: int, tamano: int) -> float:
    if tamano <= 0:
        return 0.0
    return calcular_entropia_shannon(bytes(datos[inicio : inicio + min(tamano, _MAX_MUESTRA_ENTROPIA)]))


def _parsear_imports(
    datos: Any, dir_import: tuple[int, int], secciones: list[dict[str, int]], es_pe32_mas: bool
) -> dict[str, list[str]]:
    rva, tamano = dir_import
    imports: dict[str, list[str]] = {}
    if not rva or not tamano:
        return imports

    paso = 8 if es_pe32_mas else 4
    fmt = "<Q" if es_pe32_mas else "<I"
    bandera_ordinal = 1 << (paso * 8 - 1)
    offset = _rva_a_offset(rva, secciones)
    if offset is None:
        return imports

    for _ in range(512):  # máximo de DLLs
        if offset + 20 > len(datos):
            break
        oft, _ts, _fc, nombre_rva, ft = struct.unpack_from("<IIIII", datos, offset)
        if not (oft or ft or nombre_rva):
            break
        off_nombre = _rva_a_offset(nombre_rva, secciones)
        if off_nombre is None:
            break
        dll = _cstring(datos, off_nombre, 260)
        funciones: list[str] = []
        off_thunk = _rva_a_offset(oft or ft, secciones)
        if off_thunk is not None:
            for _ in range(_MAX_IMPORTS_POR_DLL):
                if off_thunk + paso > len(datos):
                    break
                valor = struct.unpack_from(fmt, datos, off_thunk)[0]
                if valor == 0:
                    break
                if valor & bandera_ordinal:
                    funciones.append(f"#{valor & 0xFFFF}")
                else:
                    off_imp = _rva_a_offset(valor & 0x7FFFFFFF, secciones)
                    if off_imp is not None and off_imp + 2 <= len(datos):
                        funciones.append(_cstring(datos, off_imp + 2, 200))
                off_thunk += paso
        imports[dll] = funciones
        offset += 20
    return imports


def _parsear_exports(
    datos: Any, dir_export: tuple[int, int], secciones: list[dict[str, int]]
) -> dict[str, Any]:
    rva, tamano = dir_export
    if not rva or not tamano:
        return {"presente": False, "funciones": []}
    offset = _rva_a_offset(rva, secciones)
    if offset is None or offset + 40 > len(datos):
        return {"presente": True, "error": "cabecera de exportaciones fuera del archivo"}

    (
        _carac, _ts, _mayor, _menor, nombre_rva, base, num_func, num_nombres,
        _dir_funciones, dir_nombres, _dir_ordinales,
    ) = struct.unpack_from("<IIHHIIIIIII", datos, offset)

    nombres: list[str] = []
    off_nombres = _rva_a_offset(dir_nombres, secciones)
    if off_nombres is not None:
        for i in range(min(num_nombres, _MAX_EXPORTS)):
            if off_nombres + 4 * i + 4 > len(datos):
                break
            off = _rva_a_offset(_u32(datos, off_nombres + 4 * i), secciones)
            if off is not None:
                nombre = _cstring(datos, off, 200)
                if nombre:
                    nombres.append(nombre)

    return {
        "presente": True,
        "dll_name": _cstring(datos, _rva_a_offset(nombre_rva, secciones) or -1, 200),
        "base_ordinal": base,
        "total_funciones": num_func,
        "total_nombres": num_nombres,
        "funciones": nombres,
        "truncado": num_nombres > _MAX_EXPORTS,
    }


def _parsear_certificados(datos: Any, dir_seguridad: tuple[int, int]) -> dict[str, Any]:
    offset, tamano = dir_seguridad
    if not offset or not tamano:
        return {"presente": False, "entradas": 0, "nota": "sin tabla Authenticode"}
    if offset >= len(datos):
        return {"presente": False, "error": "offset de certificados fuera del archivo"}

    entradas: list[dict[str, Any]] = []
    cursor = offset
    limite = min(len(datos), offset + tamano)
    while cursor + 8 <= limite and len(entradas) < 16:
        largo, revision, tipo = struct.unpack_from("<IHH", datos, cursor)
        if largo < 8:
            break
        entradas.append({"largo": largo, "revision": revision, "tipo_certificado": tipo})
        cursor += (largo + 7) & ~7
    if not entradas:
        return {"presente": False, "entradas": 0}
    return {
        "presente": True,
        "entradas": len(entradas),
        "detalle": entradas,
        "nota": "presencia y tamaño; la firma NO se valida en este análisis",
    }


def _parsear_debug(
    datos: Any, dir_debug: tuple[int, int], secciones: list[dict[str, int]]
) -> dict[str, Any]:
    rva, tamano = dir_debug
    if not rva or not tamano:
        return {"presente": False}
    offset = _rva_a_offset(rva, secciones)
    if offset is None:
        return {"presente": True, "error": "debug fuera del archivo"}

    resultado: dict[str, Any] = {"presente": True, "pdb": "", "tipo": 0}
    if offset + 28 <= len(datos):
        (_carac, _ts, _mayor, _menor, tipo, _size_data, _addr, ptr_raw) = struct.unpack_from(
            "<IIHHIIII", datos, offset
        )
        resultado["tipo"] = tipo
        if tipo == 2 and ptr_raw and ptr_raw + 24 <= len(datos):
            firma = bytes(datos[ptr_raw : ptr_raw + 4])
            if firma == b"RSDS":
                resultado["pdb"] = _cstring(datos, ptr_raw + 24, 300)
    return resultado


def _callbacks_tls(
    datos: Any, dir_tls: tuple[int, int], secciones: list[dict[str, int]], es_pe32_mas: bool
) -> int:
    rva, tamano = dir_tls
    if not rva or not tamano:
        return 0
    offset = _rva_a_offset(rva, secciones)
    if offset is None:
        return 0
    campo = 24 if es_pe32_mas else 12
    if offset + campo + 8 > len(datos):
        return 0
    va_callbacks = _u64(datos, offset + campo) if es_pe32_mas else _u32(datos, offset + campo)
    # Las direcciones de callbacks son VA: convertir con ImageBase no siempre es
    # posible sin cabecera; se informa presencia si el puntero es razonable.
    return 1 if va_callbacks else 0


def analizar_pe(ruta: Path) -> dict[str, Any]:
    """Análisis PE estático completo (no ejecuta ni carga el binario)."""
    with _VistaArchivo(ruta) as vista:
        datos = vista.datos
        if len(datos) < 64 or bytes(datos[:2]) != b"MZ":
            return {"es_pe": False, "error": "sin firma DOS MZ válida"}

        e_lfanew = _u32(datos, 0x3C)
        if e_lfanew + 24 > len(datos) or bytes(datos[e_lfanew : e_lfanew + 4]) != b"PE\x00\x00":
            return {"es_pe": False, "motivo": "firma PE inválida o archivo truncado"}

        machine, num_secciones, timestamp = struct.unpack_from("<HHxxxxI", datos, e_lfanew + 4)
        caracteristicas = _u16(datos, e_lfanew + 22)
        size_opt = _u16(datos, e_lfanew + 20)
        opt = e_lfanew + 24
        magic = _u16(datos, opt)
        es_pe32_mas = magic == 0x20B
        es_pe32 = magic == 0x10B
        if not (es_pe32_mas or es_pe32):
            return {"es_pe": False, "motivo": f"optional header mágico desconocido: {hex(magic)}"}

        entry = _u32(datos, opt + 16)
        image_base = _u64(datos, opt + 24) if es_pe32_mas else _u32(datos, opt + 28)
        section_alignment = _u32(datos, opt + 32)
        file_alignment = _u32(datos, opt + 36)
        size_image = _u32(datos, opt + 56)
        checksum = _u32(datos, opt + 64)
        subsystem = _u16(datos, opt + 68)
        dll_characteristics = _u16(datos, opt + 70)
        num_dirs = _u32(datos, opt + (108 if es_pe32_mas else 92))
        dirs_base = opt + (112 if es_pe32_mas else 96)

        nombres_dirs = [
            "export", "import", "resource", "exception", "security", "reloc",
            "debug", "arch", "globalptr", "tls", "loadconfig", "boundimport",
            "iat", "delayimport", "clr", "reserved",
        ]
        dirs: dict[str, tuple[int, int]] = {}
        for i, nombre in enumerate(nombres_dirs[: min(num_dirs, 16)]):
            try:
                dirs[nombre] = struct.unpack_from("<II", datos, dirs_base + i * 8)
            except struct.error:
                break

        # Tabla de secciones
        tabla = opt + size_opt
        secciones: list[dict[str, Any]] = []
        secciones_wx: list[str] = []
        packers: list[str] = []
        for i in range(num_secciones):
            off = tabla + i * 40
            if off + 40 > len(datos):
                break
            nombre = _cstring(datos, off, 8).strip()
            vsize, vaddr, raw_size, raw_ptr = struct.unpack_from("<IIII", datos, off + 8)
            flags = _u32(datos, off + 36)
            ejecutable = bool(flags & 0x20000000)
            escribible = bool(flags & 0x80000000)
            legible = bool(flags & 0x40000000)
            entropia = (
                _entropia_muestra(datos, raw_ptr, raw_size) if raw_ptr < len(datos) else 0.0
            )
            if ejecutable and escribible:
                secciones_wx.append(nombre)
            if nombre.lower() in _PACKERS:
                packers.append(nombre)
            secciones.append(
                {
                    "nombre": nombre,
                    "va": vaddr,
                    "vs": vsize,
                    "rp": raw_ptr,
                    "rs": raw_size,
                    "permisos": ("R" if legible else "-")
                    + ("W" if escribible else "-")
                    + ("X" if ejecutable else "-"),
                    "entropia": entropia,
                }
            )

        imports = _parsear_imports(
            datos, dirs.get("import", (0, 0)), secciones, es_pe32_mas
        )
        exports = _parsear_exports(datos, dirs.get("export", (0, 0)), secciones)
        certificados = _parsear_certificados(datos, dirs.get("security", (0, 0)))
        debug = _parsear_debug(datos, dirs.get("debug", (0, 0)), secciones)

        # Clasificar imports sensibles
        todas = [f for lista in imports.values() for f in lista]
        por_categoria: dict[str, list[str]] = {}
        for categoria, lista_api in _IMPORTS_PELIGROSAS.items():
            encontradas = sorted({f for f in todas if f in lista_api})
            if encontradas:
                por_categoria[categoria] = encontradas

        # Marcadores de plataforma
        dlls = {d.lower() for d in imports}
        es_xbox = bool(
            {".xbld"} & {s["nombre"].lower() for s in secciones}
            or dlls
            & {
                "xmem.dll", "d3d12_xs.dll", "xg_xs.dll", "acphal.dll",
                "xapU.dll".lower(), "xboxbvhbuilder.dll", "chad.dll",
                "libhttpclient.gdk.dll",
            }
        )
        plataforma = "Xbox GDK (consola)" if es_xbox else "Windows"
        if "clr" in dirs and dirs["clr"][0]:
            plataforma += " / .NET CLR"

        # Overlay (datos anexados tras la última sección)
        fin_secciones = max((s["rp"] + s["rs"] for s in secciones), default=0)
        overlay = max(0, len(datos) - fin_secciones)

        return {
            "es_pe": True,
            "arquitectura": _NOMBRES_MAQUINA.get(machine, f"0x{machine:04X}"),
            "formato": "PE32+" if es_pe32_mas else "PE32",
            "timestamp": timestamp,
            "dll": bool(caracteristicas & 0x2000),
            "entrypoint_rva": entry,
            "image_base": image_base,
            "tamano_imagen": size_image,
            "checksum": checksum,
            "subsistema": _SUBSISTEMAS.get(subsystem, str(subsystem)),
            "mitigaciones": {
                "ASLR": bool(dll_characteristics & 0x0040),
                "DEP/NX": bool(dll_characteristics & 0x0100),
                "CFG": bool(dll_characteristics & 0x4000),
                "HighEntropyVA": bool(dll_characteristics & 0x0020),
            },
            "alineacion": {"secciones": section_alignment, "archivo": file_alignment},
            "secciones": [
                {
                    "nombre": s["nombre"],
                    "tamano_virtual": s["vs"],
                    "tamano_raw": s["rs"],
                    "permisos": s["permisos"],
                    "entropia": s["entropia"],
                }
                for s in secciones
            ],
            "secciones_wx": secciones_wx,
            "packers": packers,
            "imports": imports,
            "total_dlls": len(imports),
            "total_funciones_importadas": len(todas),
            "imports_sensibles": por_categoria,
            "exports": exports,
            "certificados": certificados,
            "firmado": bool(certificados.get("presente")),
            "debug": debug,
            "tls_callbacks_presentes": bool(_callbacks_tls(datos, dirs.get("tls", (0, 0)), secciones, es_pe32_mas)),
            "overlay_bytes": overlay,
            "formato_overlay": bytes(datos[fin_secciones : fin_secciones + 16]).hex() if overlay else "",
            "plataforma": plataforma,
            "apto_windows": not es_xbox,
            "es_dotnet": bool(dirs.get("clr", (0, 0))[0]),
        }


def desensamblar_pe(
    ruta: Path,
    *,
    rva_inicio: int | None = None,
    max_instrucciones: int = 100,
) -> dict[str, Any]:
    """Desensambla un tramo pequeño de código PE x86/x64, sin cargarlo ni ejecutarlo."""
    try:
        from capstone import CS_ARCH_X86, CS_MODE_32, CS_MODE_64, Cs
    except ImportError:
        return {
            "exito": False,
            "error": "Falta Capstone; instala las dependencias del proyecto para desensamblar PE.",
        }

    limite = min(max(int(max_instrucciones), 1), _MAX_DESENSAMBLE_INSTRUCCIONES)
    try:
        with _VistaArchivo(ruta) as vista:
            datos = vista.datos
            if len(datos) < 64 or bytes(datos[:2]) != b"MZ":
                return {"exito": False, "error": "El archivo no tiene una cabecera MZ válida."}

            pe_off = _u32(datos, 0x3C)
            if pe_off + 24 > len(datos) or bytes(datos[pe_off : pe_off + 4]) != b"PE\x00\x00":
                return {"exito": False, "error": "Cabecera PE inválida o archivo truncado."}

            machine = _u16(datos, pe_off + 4)
            numero_secciones = _u16(datos, pe_off + 6)
            size_opt = _u16(datos, pe_off + 20)
            opt = pe_off + 24
            if opt + size_opt > len(datos):
                return {"exito": False, "error": "Cabecera PE opcional truncada."}
            magic = _u16(datos, opt)
            if magic == 0x20B and machine == 0x8664:
                modo = CS_MODE_64
                arquitectura = "x86-64"
                image_base = _u64(datos, opt + 24)
            elif magic == 0x10B and machine == 0x14C:
                modo = CS_MODE_32
                arquitectura = "x86"
                image_base = _u32(datos, opt + 28)
            else:
                return {
                    "exito": False,
                    "error": "El desensamblador admite PE32/PE32+ para x86 y x86-64.",
                }

            entrypoint = _u32(datos, opt + 16)
            inicio = entrypoint if rva_inicio is None else int(rva_inicio)
            tabla_secciones = opt + size_opt
            seccion_elegida: dict[str, Any] | None = None
            for indice in range(numero_secciones):
                off = tabla_secciones + indice * 40
                if off + 40 > len(datos):
                    break
                nombre = _cstring(datos, off, 8).strip()
                virtual_size, va, raw_size, raw_ptr = struct.unpack_from(
                    "<IIII", datos, off + 8
                )
                flags = _u32(datos, off + 36)
                desplazamiento = inicio - va
                if (
                    flags & 0x20000000
                    and 0 <= desplazamiento < raw_size
                    and desplazamiento < max(virtual_size, raw_size)
                ):
                    seccion_elegida = {
                        "nombre": nombre,
                        "raw_ptr": raw_ptr,
                        "raw_size": raw_size,
                        "desplazamiento": desplazamiento,
                    }
                    break

            if seccion_elegida is None:
                return {
                    "exito": False,
                    "error": (
                        f"El RVA 0x{inicio:X} no pertenece a una sección ejecutable "
                        "con bytes presentes en el archivo."
                    ),
                }

            offset = seccion_elegida["raw_ptr"] + seccion_elegida["desplazamiento"]
            bytes_disponibles = min(
                seccion_elegida["raw_size"] - seccion_elegida["desplazamiento"],
                max(0, len(datos) - offset),
                _MAX_DESENSAMBLE_BYTES,
            )
            if bytes_disponibles <= 0:
                return {"exito": False, "error": "La sección no contiene bytes desensamblables."}

            codigo = bytes(datos[offset : offset + bytes_disponibles])
            direccion = image_base + inicio
            motor = Cs(CS_ARCH_X86, modo)
            instrucciones = list(motor.disasm(codigo, direccion, count=limite))
            if not instrucciones:
                return {
                    "exito": False,
                    "error": "Capstone no encontró instrucciones válidas en el tramo indicado.",
                }

            filas = [
                {
                    "direccion": f"0x{ins.address:X}",
                    "bytes": ins.bytes.hex(" "),
                    "mnemonico": ins.mnemonic,
                    "operandos": ins.op_str,
                }
                for ins in instrucciones
            ]
            consumidos = instrucciones[-1].address + instrucciones[-1].size - direccion
            return {
                "exito": True,
                "arquitectura": arquitectura,
                "seccion": seccion_elegida["nombre"],
                "rva_inicio": inicio,
                "direccion_virtual": f"0x{direccion:X}",
                "instrucciones": filas,
                "cantidad_instrucciones": len(filas),
                "bytes_desensamblados": consumidos,
                "truncado": consumidos < bytes_disponibles or len(filas) == limite,
                "nota": "Desensamblado estático; no ejecuta ni modifica el archivo.",
            }
    except (OSError, struct.error, ValueError) as exc:
        return {"exito": False, "error": f"No se pudo desensamblar el PE: {exc}"}


# --------------------------------------------------------------------------- #
# ELF / Mach-O / scripts
# --------------------------------------------------------------------------- #
def analizar_elf(ruta: Path) -> dict[str, Any]:
    datos = _leer_bytes(ruta, 64 * 1024)
    if len(datos) < 20 or not datos.startswith(b"\x7fELF"):
        return {"es_elf": False}
    clase = {1: "32-bit", 2: "64-bit"}.get(datos[4], "?")
    endian = {1: "little", 2: "big"}.get(datos[5], "?")
    tipo = {1: "relocatable", 2: "executable", 3: "shared", 4: "core"}.get(
        _u16(datos, 16) if endian == "little" else struct.unpack_from(">H", datos, 16)[0], "?"
    )
    machine = _u16(datos, 18) if endian == "little" else struct.unpack_from(">H", datos, 18)[0]
    return {
        "es_elf": True,
        "clase": clase,
        "endianness": endian,
        "tipo": tipo,
        "maquina": f"0x{machine:04X}",
        "entry": _u64(datos, 24) if clase == "64-bit" and endian == "little" else "?",
    }


def analizar_macho(ruta: Path) -> dict[str, Any]:
    datos = _leer_bytes(ruta, 4096)
    if len(datos) < 16:
        return {"es_macho": False}
    magic = datos[:4]
    if magic in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"):
        cputype, _sub, filetype, ncmds = struct.unpack_from("<IIII", datos, 4)
        return {"es_macho": True, "bits": 64 if magic[0] == 0xCF else 32, "cputype": cputype, "filetype": filetype, "comandos": ncmds}
    if magic in (b"\xfe\xed\xfa\xcf", b"\xfe\xed\xfa\xce"):
        cputype, _sub, filetype, ncmds = struct.unpack_from(">IIII", datos, 4)
        return {"es_macho": True, "bits": 64 if magic[0] == 0xFE else 32, "cputype": cputype, "filetype": filetype, "comandos": ncmds}
    return {"es_macho": False}


def analizar_script(ruta: Path) -> dict[str, Any]:
    """Revisa scripts de texto con las heurísticas de la skill antivirus."""
    from skills.antivirus import analizar_heuristicas

    try:
        texto = ruta.read_text(encoding="utf-8", errors="ignore")[:2 * 1024 * 1024]
    except OSError as exc:
        return {"es_script": False, "error": str(exc)}
    if not texto:
        return {"es_script": False}
    alertas = analizar_heuristicas(ruta)
    tokens = [nombre for nombre, aguja in _TOKENS_SOSPECHOSOS.items() if aguja in texto.lower().encode("utf-8", "ignore")]
    return {
        "es_script": True,
        "lineas": texto.count("\n") + 1,
        "alertas_heuristicas": alertas,
        "tokens_sospechosos": tokens,
        "interprete": texto.splitlines()[0][:80] if texto.startswith("#!") else "",
    }


# --------------------------------------------------------------------------- #
# Extracción de cadenas / IOCs
# --------------------------------------------------------------------------- #
def _iterar_cadenas_chunks(ruta: Path, maximo: int) -> Iterator[bytes]:
    """Recorre el archivo en bloques con solape para no partir cadenas."""
    leido = 0
    with ruta.open("rb") as fh:
        resto = b""
        while leido < maximo:
            bloque = fh.read(min(8 * 1024 * 1024, maximo - leido))
            if not bloque:
                break
            leido += len(bloque)
            yield resto + bloque
            resto = bloque[-512:]
        if resto:
            yield resto


def extraer_indicadores(ruta: Path) -> dict[str, Any]:
    """Extrae IOCs acotados (no vuelca el binario completo)."""
    hallazgos: dict[str, set[str]] = {clave: set() for clave in _PATRONES_CADENAS}
    tokens: set[str] = set()
    total = 0

    for bloque in _iterar_cadenas_chunks(ruta, _MAX_CADENAS_BYTES):
        bajo = bloque.lower()
        for nombre, aguja in _TOKENS_SOSPECHOSOS.items():
            if aguja in bajo:
                tokens.add(nombre)
        for nombre, patron in _PATRONES_CADENAS.items():
            for m in patron.finditer(bloque):
                if len(hallazgos[nombre]) >= _MAX_CADENAS_SALIDA:
                    break
                valor = m.group().decode("latin-1", errors="replace")
                hallazgos[nombre].add(valor)
        total += len(bloque)

    # Filtrar IPs privadas/loopback y dominios de documentación obvios.
    ips_publicas = []
    for ip in hallazgos.get("ipv4", set()):
        octetos = ip.split(".")
        if len(octetos) != 4:
            continue
        try:
            a, b = int(octetos[0]), int(octetos[1])
        except ValueError:
            continue
        if a in (0, 10, 127) or (a == 192 and b == 168) or (a == 172 and 16 <= b <= 31):
            continue
        if a == 169 and b == 254:
            continue
        ips_publicas.append(ip)
    hallazgos["ipv4"] = set(ips_publicas)

    dominios = {
        d for d in hallazgos.get("dominio", set())
        if not d.lower().endswith(
            ("w3.org", "adobe.com", "example.com", "microsoft.com", "windows.com",
             "schemas.openxmlformats.org", "xmlsoap.org")
        )
    }

    return {
        "bytes_inspeccionados": total,
        "urls": sorted(hallazgos.get("url", set()))[:40],
        "dominios_inusuales": sorted(dominios)[:60],
        "ips_publicas": sorted(hallazgos.get("ipv4", set()))[:40],
        "rutas_pdb": sorted(hallazgos.get("pdb", set()))[:20],
        "claves_registro": sorted(hallazgos.get("registro", set()))[:40],
        "rutas_windows": sorted(hallazgos.get("ruta_windows", set()))[:40],
        "correos": sorted(hallazgos.get("correo", set()))[:20],
        "tokens_tecnicas_sospechosas": sorted(tokens),
        "nota": "IOCs observados en el archivo; no implican por sí solos malicia.",
    }


# --------------------------------------------------------------------------- #
# Inventario de torrents (bencode) sin descargar
# --------------------------------------------------------------------------- #
def _bdecode(datos: bytes, i: int) -> tuple[Any, int]:
    if i >= len(datos):
        raise ValueError("bencode truncado")
    c = datos[i : i + 1]
    if c == b"i":
        fin = datos.index(b"e", i)
        return int(datos[i + 1 : fin]), fin + 1
    if c == b"l":
        i += 1
        lista: list[Any] = []
        while datos[i : i + 1] != b"e":
            valor, i = _bdecode(datos, i)
            lista.append(valor)
        return lista, i + 1
    if c == b"d":
        i += 1
        dicc: dict[str, Any] = {}
        while datos[i : i + 1] != b"e":
            clave, i = _bdecode(datos, i)
            valor, i = _bdecode(datos, i)
            if isinstance(clave, bytes):
                clave = clave.decode("latin-1", "replace")
            dicc[str(clave)] = valor
        return dicc, i + 1
    if c.isdigit():
        dos = datos.index(b":", i)
        largo = int(datos[i:dos])
        inicio = dos + 1
        return datos[inicio : inicio + largo], inicio + largo
    raise ValueError(f"bencode inválido en offset {i}")


def inventariar_torrent(ruta: Path) -> dict[str, Any]:
    """Lee un .torrent y describe su contenido sin descargar ni conectar."""
    try:
        datos = _leer_bytes(ruta, 32 * 1024 * 1024)
    except OSError as exc:
        return {"exito": False, "error": str(exc)}

    if datos[:1] != b"d":
        return {"exito": False, "error": "no es un diccionario bencode"}

    meta: dict[str, Any] = {}
    info_bytes = b""
    try:
        i = 1
        while datos[i : i + 1] != b"e":
            clave, i = _bdecode(datos, i)
            inicio = i
            valor, i = _bdecode(datos, i)
            if clave in (b"info", "info"):
                info_bytes = datos[inicio:i]
            meta[clave.decode("latin-1", "replace") if isinstance(clave, bytes) else str(clave)] = valor
    except (ValueError, IndexError) as exc:
        return {"exito": False, "error": f"bencode inválido: {exc}"}

    info = meta.get("info") or {}
    if not isinstance(info, dict):
        return {"exito": False, "error": "falta el diccionario info"}

    archivos: list[dict[str, Any]] = []
    if "files" in info and isinstance(info["files"], list):
        for f in info["files"]:
            if not isinstance(f, dict):
                continue
            ruta_partes = f.get("path") or []
            if isinstance(ruta_partes, list):
                nombre = "/".join(_a_texto(p) for p in ruta_partes)
            else:
                nombre = _a_texto(ruta_partes)
            archivos.append({"ruta": nombre, "bytes": int(f.get("length", 0))})
    elif "length" in info:
        archivos.append({"ruta": _a_texto(info.get("name", ruta.name)), "bytes": int(info["length"])})

    total = sum(a["bytes"] for a in archivos)
    extensiones: dict[str, int] = {}
    for a in archivos:
        ext = Path(a["ruta"]).suffix.lower() or "(sin extensión)"
        extensiones[ext] = extensiones.get(ext, 0) + 1

    ejecutables = [
        a for a in archivos
        if Path(a["ruta"]).suffix.lower() in _EXT_EJECUTABLES
    ]
    ejecutables.sort(key=lambda x: x["bytes"], reverse=True)
    mayores = sorted(archivos, key=lambda x: x["bytes"], reverse=True)[:12]

    trackers: list[str] = []
    anuncio = meta.get("announce")
    if isinstance(anuncio, bytes):
        trackers.append(anuncio.decode("latin-1", "replace"))
    for nivel in meta.get("announce-list") or []:
        if isinstance(nivel, list):
            for t in nivel:
                if isinstance(t, bytes):
                    texto = t.decode("latin-1", "replace")
                    if texto not in trackers:
                        trackers.append(texto)

    creado = meta.get("creation date")
    fecha = ""
    if isinstance(creado, int):
        try:
            fecha = datetime.fromtimestamp(creado, tz=UTC).isoformat()
        except (OverflowError, OSError, ValueError):
            fecha = str(creado)

    try:
        info_hash = hashlib.sha1(info_bytes).hexdigest() if info_bytes else ""
    except (ValueError, TypeError):
        info_hash = ""

    return {
        "exito": True,
        "nombre": _a_texto(info.get("name", "")),
        "info_hash_sha1": info_hash,
        "creado": fecha,
        "creado_por": _a_texto(meta.get("created by", "")),
        "comentario": _a_texto(meta.get("comment", ""))[:500],
        "trackers": trackers[:40],
        "total_trackers": len(trackers),
        "piece_length": info.get("piece length"),
        "total_piezas": len(info.get("pieces", b"")) // 20 if isinstance(info.get("pieces"), bytes) else None,
        "total_archivos": len(archivos),
        "tamano_total_bytes": total,
        "tamano_total_gib": round(total / (1024**3), 2),
        "extensiones": dict(sorted(extensiones.items(), key=lambda kv: -kv[1])[:15]),
        "archivos_ejecutables": ejecutables[:40],
        "archivos_mayores": mayores,
        "nota": "Inventario leído localmente; Atenea no descarga ni conecta a los trackers.",
    }


# --------------------------------------------------------------------------- #
# Inventario de ZIP sin extraer
# --------------------------------------------------------------------------- #
def inventariar_zip(ruta: Path) -> dict[str, Any]:
    """Lista el contenido de un ZIP/Office/JAR sin descomprimir ni ejecutar."""
    try:
        with zipfile.ZipFile(ruta) as z:
            infos = z.infolist()
    except (zipfile.BadZipFile, OSError) as exc:
        return {"exito": False, "error": str(exc)}

    total_comprimido = sum(i.compress_size for i in infos)
    total_crudo = sum(i.file_size for i in infos)
    traversal = [
        i.filename for i in infos
        if i.filename.startswith(("/", "\\")) or ".." in Path(i.filename).parts
    ]
    cifrados = [i.filename for i in infos if i.flag_bits & 0x1]
    ejecutables = [
        {"ruta": i.filename, "bytes": i.file_size}
        for i in infos
        if Path(i.filename).suffix.lower() in _EXT_EJECUTABLES
    ]
    ejecutables.sort(key=lambda x: x["bytes"], reverse=True)
    ratio = (total_crudo / total_comprimido) if total_comprimido else 0.0
    bomba = ratio > 100 and total_crudo > 100 * 1024 * 1024

    return {
        "exito": True,
        "total_entradas": len(infos),
        "tamano_comprimido_bytes": total_comprimido,
        "tamano_crudo_bytes": total_crudo,
        "ratio_compresion": round(ratio, 1),
        "posible_bomba_zip": bomba,
        "rutas_peligrosas": traversal[:40],
        "entradas_cifradas": cifrados[:40],
        "archivos_ejecutables": ejecutables[:40],
        "nota": "Inventario sin extraer. Atenea no descomprime este archivo.",
    }


# --------------------------------------------------------------------------- #
# Inspectores nativos portados de REA (solo lectura, sin Node ni ejecución)
# --------------------------------------------------------------------------- #
_GGUF_SCALAR_FMT: dict[int, tuple[str, int]] = {
    0: ("<B", 1),
    1: ("<b", 1),
    2: ("<H", 2),
    3: ("<h", 2),
    4: ("<I", 4),
    5: ("<i", 4),
    6: ("<f", 4),
    7: ("<?", 1),
    10: ("<Q", 8),
    11: ("<q", 8),
    12: ("<d", 8),
}
_MAX_HEADER_BYTES = 16 * 1024 * 1024


def _leer_exacto(fh: Any, n: int) -> bytes:
    buf = fh.read(n)
    if len(buf) != n:
        raise EOFError("Cabecera truncada")
    return buf


def _leer_gguf_string(fh: Any, *, max_bytes: int = 1024 * 1024) -> str:
    largo = struct.unpack("<Q", _leer_exacto(fh, 8))[0]
    if largo > max_bytes:
        fh.seek(largo, os.SEEK_CUR)
        return f"<cadena de {largo} bytes omitida>"
    return _leer_exacto(fh, largo).decode("utf-8", errors="replace")


def _saltar_o_leer_gguf_valor(fh: Any, tipo: int, *, profundidad: int = 0) -> Any:
    if profundidad > 4:
        raise ValueError("Anidamiento excesivo en metadatos GGUF")
    if tipo in _GGUF_SCALAR_FMT:
        fmt, tam = _GGUF_SCALAR_FMT[tipo]
        return struct.unpack(fmt, _leer_exacto(fh, tam))[0]
    if tipo == 8:
        return _leer_gguf_string(fh)
    if tipo == 9:
        elem_tipo, cantidad = struct.unpack("<IQ", _leer_exacto(fh, 12))
        if elem_tipo in _GGUF_SCALAR_FMT:
            _, tam = _GGUF_SCALAR_FMT[elem_tipo]
            fh.seek(cantidad * tam, os.SEEK_CUR)
            return f"<array[{cantidad}]>"
        if elem_tipo == 8:
            if cantidad > 500_000:
                raise ValueError("Array de cadenas demasiado grande")
            for _ in range(cantidad):
                largo = struct.unpack("<Q", _leer_exacto(fh, 8))[0]
                fh.seek(largo, os.SEEK_CUR)
            return f"<array_str[{cantidad}]>"
        if cantidad > 10_000:
            raise ValueError("Array compuesto demasiado grande")
        for _ in range(cantidad):
            _saltar_o_leer_gguf_valor(fh, elem_tipo, profundidad=profundidad + 1)
        return f"<array[{cantidad}]>"
    raise ValueError(f"Tipo GGUF desconocido: {tipo}")


def inspeccionar_modelo_ia(ruta: Path) -> dict[str, Any]:
    """Inspecciona cabeceras de modelos IA locales (GGUF v2/v3 o Safetensors) sin cargar pesos."""
    ruta = Path(ruta).expanduser()
    if not ruta.is_file():
        return {"exito": False, "error": f"El archivo no existe: {ruta}"}

    tamano = ruta.stat().st_size
    try:
        with ruta.open("rb") as fh:
            cab = fh.read(16)
            if cab.startswith(b"GGUF"):
                if len(cab) < 16:
                    return {"exito": False, "error": "Cabecera GGUF incompleta."}
                fh.seek(4)
                version, num_tensores, num_kv = struct.unpack("<IQQ", _leer_exacto(fh, 20))
                if version not in (2, 3):
                    return {
                        "exito": False,
                        "error": f"Versión GGUF no soportada: {version}",
                    }
                metadatos: dict[str, Any] = {}
                tiene_chat_template = False
                limite_kv = min(num_kv, 512)
                for _ in range(limite_kv):
                    try:
                        clave = _leer_gguf_string(fh, max_bytes=4096)
                        tipo = struct.unpack("<I", _leer_exacto(fh, 4))[0]
                        valor = _saltar_o_leer_gguf_valor(fh, tipo)
                    except (EOFError, ValueError, OSError):
                        break
                    if clave == "tokenizer.chat_template":
                        tiene_chat_template = True
                        continue
                    if (
                        clave.startswith("general.")
                        or clave.endswith(
                            (
                                ".context_length",
                                ".embedding_length",
                                ".block_count",
                                ".attention.head_count",
                                ".attention.head_count_kv",
                                ".expert_count",
                                ".expert_used_count",
                            )
                        )
                        or clave in {"tokenizer.ggml.model", "tokenizer.ggml.pre"}
                    ):
                        if isinstance(valor, str) and len(valor) > 200:
                            valor = valor[:200] + "…"
                        metadatos[clave] = valor

                return {
                    "exito": True,
                    "formato": f"GGUF v{version}",
                    "nombre_archivo": ruta.name,
                    "tamano_bytes": tamano,
                    "tamano_gib": round(tamano / (1024 ** 3), 3),
                    "version": version,
                    "num_tensores": num_tensores,
                    "num_metadatos_kv": num_kv,
                    "arquitectura": metadatos.get("general.architecture", "desconocida"),
                    "nombre_modelo": metadatos.get("general.name", ""),
                    "tipo_archivo": metadatos.get("general.file_type"),
                    "tiene_chat_template": tiene_chat_template,
                    "metadatos": metadatos,
                    "nota": "Solo se leyó la cabecera GGUF; no se cargaron pesos en RAM.",
                }

            # Safetensors: 8 bytes longitud LE + cabecera JSON UTF-8.
            if len(cab) >= 9:
                hdr_len = struct.unpack("<Q", cab[:8])[0]
                if 2 <= hdr_len <= _MAX_HEADER_BYTES and 8 + hdr_len <= tamano and cab[8:9] == b"{":
                    fh.seek(8)
                    hdr_json = json.loads(_leer_exacto(fh, hdr_len).decode("utf-8"))
                    if not isinstance(hdr_json, dict):
                        return {"exito": False, "error": "Cabecera Safetensors inválida."}
                    meta = hdr_json.get("__metadata__")
                    dtypes: dict[str, int] = {}
                    total_bytes_tensores = 0
                    num_tensores = 0
                    for k, v in hdr_json.items():
                        if k == "__metadata__" or not isinstance(v, dict):
                            continue
                        num_tensores += 1
                        dt = str(v.get("dtype") or "?")
                        dtypes[dt] = dtypes.get(dt, 0) + 1
                        offs = v.get("data_offsets")
                        if isinstance(offs, list) and len(offs) == 2:
                            try:
                                total_bytes_tensores += max(0, int(offs[1]) - int(offs[0]))
                            except (TypeError, ValueError):
                                pass
                    meta_segura = (
                        {str(k): str(v)[:200] for k, v in list(meta.items())[:30]}
                        if isinstance(meta, dict)
                        else {}
                    )
                    return {
                        "exito": True,
                        "formato": "Safetensors",
                        "nombre_archivo": ruta.name,
                        "tamano_bytes": tamano,
                        "tamano_gib": round(tamano / (1024 ** 3), 3),
                        "num_tensores": num_tensores,
                        "dtypes": dtypes,
                        "bytes_tensores": total_bytes_tensores,
                        "metadatos": meta_segura,
                        "nota": "Solo se leyó la cabecera JSON de Safetensors; no se cargaron pesos.",
                    }
    except (OSError, json.JSONDecodeError, UnicodeDecodeError, struct.error, EOFError) as exc:
        return {"exito": False, "error": f"No se pudo leer el modelo: {exc}"}

    return {"exito": False, "error": "El archivo no corresponde a un modelo GGUF ni Safetensors."}


def inspeccionar_sqlite(ruta: Path) -> dict[str, Any]:
    """Inventaria el esquema de una base SQLite en modo estrictamente solo lectura e inmutable."""
    ruta = Path(ruta).expanduser()
    if not ruta.is_file():
        return {"exito": False, "error": f"El archivo no existe: {ruta}"}

    try:
        with ruta.open("rb") as fh:
            firma = fh.read(16)
    except OSError as exc:
        return {"exito": False, "error": str(exc)}

    if firma != b"SQLite format 3\x00":
        return {"exito": False, "error": "El archivo no tiene firma válida de SQLite 3."}

    ruta_abs = str(ruta.resolve()).replace("\\", "/")
    uri = f"file:{quote(ruta_abs, safe='/:')}?mode=ro&immutable=1"
    try:
        con = sqlite3.connect(uri, uri=True, timeout=5.0)
    except sqlite3.Error as exc:
        return {"exito": False, "error": f"No se pudo abrir SQLite en solo lectura: {exc}"}

    try:
        cur = con.cursor()
        objetos = cur.execute(
            "SELECT type, name, tbl_name, sql FROM sqlite_master "
            "WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name LIMIT 300"
        ).fetchall()

        tablas: list[dict[str, Any]] = []
        vistas: list[str] = []
        indices: list[str] = []
        triggers: list[dict[str, str]] = []

        for tipo, nombre, tbl_name, sql_txt in objetos:
            if tipo == "table" and len(tablas) < 100:
                ident = '"' + str(nombre).replace('"', '""') + '"'
                cols = cur.execute(f"PRAGMA table_info({ident})").fetchall()
                try:
                    filas = int(cur.execute(f"SELECT COUNT(*) FROM {ident}").fetchone()[0])
                except sqlite3.Error:
                    filas = -1
                tablas.append(
                    {
                        "nombre": str(nombre),
                        "filas": filas,
                        "columnas": [
                            {"nombre": str(c[1]), "tipo": str(c[2] or "")}
                            for c in cols[:60]
                        ],
                    }
                )
            elif tipo == "view":
                vistas.append(str(nombre))
            elif tipo == "index":
                indices.append(str(nombre))
            elif tipo == "trigger":
                triggers.append(
                    {
                        "nombre": str(nombre),
                        "tabla": str(tbl_name or ""),
                        "sql": str(sql_txt or "")[:300],
                    }
                )

        return {
            "exito": True,
            "nombre_archivo": ruta.name,
            "tamano_bytes": ruta.stat().st_size,
            "total_tablas": len(tablas),
            "tablas": tablas,
            "vistas": vistas[:50],
            "indices": indices[:80],
            "triggers": triggers[:30],
            "nota": "Inspección SQLite en modo solo lectura e inmutable (sin modificar WAL/datos).",
        }
    except sqlite3.Error as exc:
        return {"exito": False, "error": f"Error leyendo esquema SQLite: {exc}"}
    finally:
        con.close()


def inspeccionar_asar(ruta: Path) -> dict[str, Any]:
    """Inventaria un paquete Electron `.asar` sin extraer ni ejecutar ningún archivo."""
    ruta = Path(ruta).expanduser()
    if not ruta.is_file():
        return {"exito": False, "error": f"El archivo no existe: {ruta}"}

    tamano = ruta.stat().st_size
    try:
        with ruta.open("rb") as fh:
            cab = _leer_exacto(fh, 16)
            data_sz, hdr_sz, _pay_sz, str_len = struct.unpack("<IIII", cab)
            if data_sz != 4 or hdr_sz < 8 or not (2 <= str_len <= _MAX_HEADER_BYTES):
                return {"exito": False, "error": "Cabecera ASAR inválida o fuera de límites."}
            if 16 + str_len > tamano:
                return {"exito": False, "error": "Cabecera ASAR truncada."}
            arbol = json.loads(_leer_exacto(fh, str_len).decode("utf-8"))
            if not isinstance(arbol, dict) or not isinstance(arbol.get("files"), dict):
                return {"exito": False, "error": "Estructura JSON ASAR inválida."}

            offset_base_datos = 8 + hdr_sz
            total_archivos = 0
            total_dirs = 0
            tamano_desempaquetado = 0
            modulos_nativos: list[str] = []
            unpacked: list[str] = []
            scripts_clave: list[str] = []
            pkg_entry: dict[str, Any] | None = None

            pila: list[tuple[str, dict[str, Any]]] = [("", arbol["files"])]
            visitados = 0
            while pila and visitados < 100_000:
                prefijo, nodo = pila.pop()
                for nombre, meta in nodo.items():
                    visitados += 1
                    if visitados > 100_000:
                        break
                    ruta_rel = f"{prefijo}/{nombre}" if prefijo else str(nombre)
                    if isinstance(meta, dict) and isinstance(meta.get("files"), dict):
                        total_dirs += 1
                        pila.append((ruta_rel, meta["files"]))
                    elif isinstance(meta, dict):
                        total_archivos += 1
                        sz = int(meta.get("size") or 0)
                        tamano_desempaquetado += max(0, sz)
                        bajo = ruta_rel.lower()
                        if meta.get("unpacked"):
                            if len(unpacked) < 40:
                                unpacked.append(ruta_rel)
                        if bajo.endswith((".node", ".dll", ".so", ".dylib", ".exe")):
                            if len(modulos_nativos) < 40:
                                modulos_nativos.append(ruta_rel)
                        if bajo == "package.json":
                            pkg_entry = meta
                        if (
                            bajo == "package.json"
                            or "preload" in bajo
                            or bajo in {"main.js", "index.js", "dist/main.js", "build/main.js"}
                        ):
                            if len(scripts_clave) < 40:
                                scripts_clave.append(ruta_rel)

            package_info: dict[str, Any] = {}
            if pkg_entry and not pkg_entry.get("unpacked"):
                sz_pkg = int(pkg_entry.get("size") or 0)
                off_pkg = int(pkg_entry.get("offset") or 0)
                if 2 <= sz_pkg <= 65_536 and offset_base_datos + off_pkg + sz_pkg <= tamano:
                    fh.seek(offset_base_datos + off_pkg)
                    try:
                        pkg_json = json.loads(_leer_exacto(fh, sz_pkg).decode("utf-8", errors="replace"))
                        if isinstance(pkg_json, dict):
                            deps = pkg_json.get("dependencies")
                            package_info = {
                                "name": str(pkg_json.get("name") or ""),
                                "version": str(pkg_json.get("version") or ""),
                                "main": str(pkg_json.get("main") or ""),
                                "num_dependencies": len(deps) if isinstance(deps, dict) else 0,
                            }
                    except json.JSONDecodeError:
                        pass

            return {
                "exito": True,
                "nombre_archivo": ruta.name,
                "tamano_bytes": tamano,
                "total_archivos": total_archivos,
                "total_directorios": total_dirs,
                "tamano_desempaquetado_bytes": tamano_desempaquetado,
                "package_json": package_info,
                "modulos_nativos": modulos_nativos,
                "archivos_unpacked": unpacked,
                "scripts_clave": scripts_clave,
                "nota": "Inventario estático de ASAR sin extraer ni ejecutar código.",
            }
    except (OSError, json.JSONDecodeError, UnicodeDecodeError, struct.error, EOFError, ValueError) as exc:
        return {"exito": False, "error": f"No se pudo leer el paquete ASAR: {exc}"}


# --------------------------------------------------------------------------- #
# Utilidades inspiradas en Craft Anything (clean-room web, APK/JAR y masking)
# --------------------------------------------------------------------------- #
_PATRONES_SECRETOS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{20,}\b"), "[REDACTADO_GITHUB_TOKEN]"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}\b"), "[REDACTADO_API_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{30,}\b"), "[REDACTADO_GOOGLE_KEY]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTADO_AWS_KEY]"),
    (re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9\-._~+/]+=*"), r"\1[REDACTADO_TOKEN]"),
    (re.compile(r"(https?://[^:\s/@]+:)([^@\s/]+)(@)"), r"\1[REDACTADO]\3"),
    (
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
        "[REDACTADO_PRIVATE_KEY]",
    ),
]
_RE_RUTA_USUARIO_WIN = re.compile(r"(?i)([A-Z]:\\Users\\)([^\\/\s\"']+)")
_RE_RUTA_USUARIO_UNIX = re.compile(r"(/(?:home|Users)/)([^/\s\"']+)")


def enmascarar_secretos(texto: str, *, ocultar_rutas_usuario: bool = True) -> str:
    """Enmascara tokens, claves API y rutas personales antes de exportar informes."""
    res = str(texto or "")
    for patron, reemplazo in _PATRONES_SECRETOS:
        res = patron.sub(reemplazo, res)
    if ocultar_rutas_usuario:
        res = _RE_RUTA_USUARIO_WIN.sub(r"\1<USER>", res)
        res = _RE_RUTA_USUARIO_UNIX.sub(r"\1<USER>", res)
    return res


def inspeccionar_apk_jar(ruta: Path) -> dict[str, Any]:
    """Inspecciona paquetes Android `.apk` o Java `.jar` sin extraerlos a disco."""
    ruta = Path(ruta).expanduser()
    if not ruta.is_file():
        return {"exito": False, "error": f"El archivo no existe: {ruta}"}
    if not zipfile.is_zipfile(ruta):
        return {"exito": False, "error": "El archivo no es un contenedor ZIP/APK/JAR válido."}

    try:
        with zipfile.ZipFile(ruta, "r") as zf:
            nombres = zf.namelist()
            es_apk = "AndroidManifest.xml" in nombres or ruta.suffix.lower() == ".apk"
            es_jar = "META-INF/MANIFEST.MF" in nombres or ruta.suffix.lower() == ".jar"

            dex_files = [n for n in nombres if re.fullmatch(r"classes\d*\.dex", n)]
            abis = sorted(
                {
                    n.split("/")[1]
                    for n in nombres
                    if n.startswith("lib/") and len(n.split("/")) >= 3
                }
            )
            libs_nativas = [
                n for n in nombres if n.lower().endswith((".so", ".dll", ".dylib", ".jnilib"))
            ]
            firmas = [
                n
                for n in nombres
                if n.startswith("META-INF/") and n.upper().endswith((".RSA", ".DSA", ".EC", ".SF"))
            ]
            clases = [n for n in nombres if n.endswith(".class")]
            jars_anidados = [n for n in nombres if n.lower().endswith(".jar")]

            permisos_android: list[str] = []
            if "AndroidManifest.xml" in nombres:
                try:
                    raw_man = zf.read("AndroidManifest.xml")[:2 * 1024 * 1024]
                    ascii_perms = re.findall(
                        rb"android\.permission\.[A-Z0-9_]{3,64}", raw_man
                    )
                    utf16_perms = re.findall(
                        rb"(?:a\x00n\x00d\x00r\x00o\x00i\x00d\x00\.\x00p\x00e\x00r\x00m\x00i\x00s\x00s\x00i\x00o\x00n\x00\.\x00(?:[A-Z0-9_]\x00){3,64})",
                        raw_man,
                    )
                    encontrados = {p.decode("ascii", errors="ignore") for p in ascii_perms}
                    encontrados.update(
                        p.decode("utf-16-le", errors="ignore") for p in utf16_perms
                    )
                    permisos_android = sorted(encontrados)[:60]
                except (KeyError, zipfile.BadZipFile, RuntimeError):
                    pass

            manifest_jar: dict[str, str] = {}
            if "META-INF/MANIFEST.MF" in nombres:
                try:
                    txt = zf.read("META-INF/MANIFEST.MF")[:65_536].decode("utf-8", errors="replace")
                    for linea in txt.splitlines():
                        if ":" in linea and not linea.startswith(" "):
                            k, v = linea.split(":", 1)
                            if k.strip() in {
                                "Manifest-Version",
                                "Main-Class",
                                "Implementation-Title",
                                "Implementation-Version",
                                "Created-By",
                                "Automatic-Module-Name",
                                "Build-Jdk",
                            }:
                                manifest_jar[k.strip()] = v.strip()[:200]
                except (KeyError, zipfile.BadZipFile, RuntimeError):
                    pass

            paquetes_top = sorted(
                {".".join(c.split("/")[:2]) for c in clases if "/" in c}
            )[:30]

            return {
                "exito": True,
                "tipo": "APK (Android)" if es_apk else ("JAR (Java)" if es_jar else "Contenedor ZIP"),
                "nombre_archivo": ruta.name,
                "total_entradas": len(nombres),
                "archivos_dex": dex_files[:20],
                "abis_nativas": abis,
                "librerias_nativas": libs_nativas[:30],
                "firmado_meta_inf": bool(firmas),
                "archivos_firma": firmas[:10],
                "permisos_android": permisos_android,
                "manifest_jar": manifest_jar,
                "total_clases_java": len(clases),
                "paquetes_java": paquetes_top,
                "jars_anidados": jars_anidados[:20],
                "nota": "Inspección estática de APK/JAR sin extraer ni ejecutar código.",
            }
    except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
        return {"exito": False, "error": f"No se pudo inspeccionar el paquete: {exc}"}


class _ParserWebCleanRoom(HTMLParser):
    """Extractor clean-room de estructura DOM, metadatos y tokens de diseño."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.titulo = ""
        self._en_title = False
        self._en_style = False
        self._heading_actual = ""
        self._heading_buf: list[str] = []
        self.meta: dict[str, str] = {}
        self.headings: list[dict[str, str]] = []
        self.landmarks: Counter[str] = Counter()
        self.scripts: list[str] = []
        self.stylesheets: list[str] = []
        self.google_fonts: list[str] = []
        self.styles_inline: list[str] = []
        self.forms = 0
        self.buttons = 0
        self.links = 0
        self.clases_muestra: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        mapa = {k.lower(): (v or "") for k, v in attrs}
        if t == "title":
            self._en_title = True
        elif t == "style":
            self._en_style = True
        elif t in {"h1", "h2", "h3"} and len(self.headings) < 25:
            self._heading_actual = t
            self._heading_buf = []
        elif t in {"header", "nav", "main", "section", "article", "aside", "footer"}:
            self.landmarks[t] += 1
        elif t == "form":
            self.forms += 1
        elif t == "button":
            self.buttons += 1
        elif t == "a":
            self.links += 1
        elif t == "meta":
            clave = (mapa.get("name") or mapa.get("property") or "").strip().lower()
            contenido = mapa.get("content", "").strip()
            if clave and contenido and clave in {
                "description", "viewport", "generator", "theme-color",
                "og:title", "og:description", "og:type",
            }:
                self.meta[clave] = contenido[:240]
        elif t == "script":
            src = mapa.get("src", "").strip()
            if src and len(self.scripts) < 40:
                self.scripts.append(src[:240])
        elif t == "link":
            rel = mapa.get("rel", "").lower()
            href = mapa.get("href", "").strip()
            if href and "stylesheet" in rel:
                if "fonts.googleapis.com" in href:
                    self.google_fonts.append(href[:240])
                elif len(self.stylesheets) < 30:
                    self.stylesheets.append(href[:240])

        cls = mapa.get("class", "").strip()
        if cls and len(self.clases_muestra) < 120:
            self.clases_muestra.extend(cls.split()[:4])

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "title":
            self._en_title = False
        elif t == "style":
            self._en_style = False
        elif t == self._heading_actual and self._heading_actual:
            txt = " ".join("".join(self._heading_buf).split())[:120]
            if txt:
                self.headings.append({"nivel": self._heading_actual, "texto": txt})
            self._heading_actual = ""
            self._heading_buf = []

    def handle_data(self, data: str) -> None:
        if self._en_title and len(self.titulo) < 200:
            self.titulo += data
        elif self._en_style and len(self.styles_inline) < 30:
            self.styles_inline.append(data[:8000])
        elif self._heading_actual:
            self._heading_buf.append(data)


def _es_url_publica_segura(url: str) -> tuple[bool, str]:
    partes = urlsplit(url.strip())
    if partes.scheme not in {"http", "https"} or not partes.hostname:
        return False, "Solo se permiten URLs públicas http/https."
    host = partes.hostname.lower()
    if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local"):
        return False, "Se bloqueó el acceso a direcciones locales por seguridad."
    try:
        infos = socket.getaddrinfo(host, partes.port or (443 if partes.scheme == "https" else 80))
    except OSError as exc:
        return False, f"No se pudo resolver el dominio '{host}': {exc}"
    for info in infos:
        ip_str = info[4][0]
        try:
            ip = ipaddress.ip_address(ip_str)
        except ValueError:
            continue
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
        ):
            return False, f"IP privada o local bloqueada por seguridad ({ip_str})."
    return True, ""


def inspeccionar_web_cleanroom(url: str, *, html_directo: str = "") -> dict[str, Any]:
    """Estudia estructura DOM, stack y tokens de diseño (colores/fuentes) en modo clean-room."""
    html_texto = html_directo
    url_limpia = (url or "").strip()
    if not html_texto:
        ok, err = _es_url_publica_segura(url_limpia)
        if not ok:
            return {"exito": False, "error": err}
        req = urllib.request.Request(
            url_limpia,
            headers={"User-Agent": "Atenea-CleanRoomInspector/1.0 (+local)"},
        )
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:  # nosec B310 - URL validada arriba
                crudo = resp.read(2 * 1024 * 1024)
                html_texto = crudo.decode("utf-8", errors="replace")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return {"exito": False, "error": f"No se pudo descargar la página: {exc}"}

    parser = _ParserWebCleanRoom()
    parser.feed(html_texto)

    css_blob = "\n".join(parser.styles_inline)
    colores = Counter(
        c.lower()
        for c in re.findall(r"#[0-9a-fA-F]{3,8}\b", css_blob)
        if len(c) in {4, 7, 9}
    )
    vars_css = dict(
        re.findall(r"(--[a-zA-Z0-9\-_]{2,40})\s*:\s*([^;}{]{1,60})", css_blob)[:30]
    )
    fuentes = sorted(
        {
            f.strip(" \"'")
            for bloque in re.findall(r"font-family\s*:\s*([^;}{]{2,120})", css_blob, re.IGNORECASE)
            for f in bloque.split(",")[:2]
            if f.strip(" \"'")
        }
    )[:15]

    huella_txt = (
        html_texto[:200_000].lower()
        + " "
        + " ".join(parser.scripts).lower()
        + " "
        + " ".join(parser.clases_muestra).lower()
    )
    stack: list[str] = []
    for nombre_tech, pistas in (
        ("Next.js", ("__next", "/_next/")),
        ("React", ("react-dom", "data-reactroot", "react.")),
        ("Vue", ("__vue", "data-v-", "vue.runtime")),
        ("Nuxt", ("__nuxt", "/_nuxt/")),
        ("Svelte", ("svelte-", "__svelte")),
        ("Astro", ("astro-island", "generator\" content=\"astro")),
        ("Tailwind CSS", ("tw-", "flex items-center", "grid-cols-", "bg-slate-", "text-zinc-")),
        ("Bootstrap", ("bootstrap.min", "btn-primary", "container-fluid")),
        ("Vite", ("/@vite/", "vite/client")),
        ("Three.js", ("three.min.js", "three.module")),
    ):
        if any(p in huella_txt for p in pistas):
            stack.append(nombre_tech)

    return {
        "exito": True,
        "url": enmascarar_secretos(url_limpia, ocultar_rutas_usuario=False),
        "titulo": " ".join(parser.titulo.split())[:200],
        "meta": parser.meta,
        "stack_detectado": stack,
        "landmarks": dict(parser.landmarks),
        "headings": parser.headings[:15],
        "conteos": {
            "formularios": parser.forms,
            "botones": parser.buttons,
            "enlaces": parser.links,
            "scripts_externos": len(parser.scripts),
            "hojas_estilo": len(parser.stylesheets),
        },
        "design_tokens": {
            "colores_principales": [c for c, _ in colores.most_common(12)],
            "variables_css": vars_css,
            "fuentes": fuentes,
            "google_fonts": parser.google_fonts[:8],
        },
        "nota": "Estudio clean-room estático (solo HTML/CSS público; no ejecuta JavaScript).",
    }


# --------------------------------------------------------------------------- #
# Motor de veredicto
# --------------------------------------------------------------------------- #
def _evaluar_riesgo(
    formato: dict[str, Any],
    pe: dict[str, Any],
    indicadores: dict[str, Any],
) -> dict[str, Any]:
    score = 0
    factores: list[str] = []

    if pe.get("es_pe"):
        if pe.get("secciones_wx"):
            score += 25
            factores.append(f"Secciones W+X: {', '.join(pe['secciones_wx'])}")
        if pe.get("packers"):
            score += 20
            factores.append(f"Empaquetador: {', '.join(pe['packers'])}")
        sensibles = pe.get("imports_sensibles") or {}
        if "inyeccion_memoria" in sensibles:
            score += 25
            factores.append("APIs de inyección de procesos.")
        if "robo_credenciales" in sensibles:
            score += 30
            factores.append("APIs de robo de credenciales.")
        if "ransomware" in sensibles:
            score += 30
            factores.append("APIs de cifrado hostil.")
        if "anti_analisis" in sensibles:
            score += 10
            factores.append("APIs de anti-análisis.")
        if "persistencia_c2" in sensibles:
            score += 10
            factores.append("APIs de persistencia/red.")
        if not pe.get("firmado"):
            score += 10
            factores.append("Binario sin tabla Authenticode (sin firma).")
        if pe.get("overlay_bytes", 0) > 4096:
            score += 10
            factores.append(f"Overlay anexado de {pe['overlay_bytes']} bytes.")
        entropias = [s.get("entropia", 0) for s in pe.get("secciones", [])]
        maxima = max(entropias) if entropias else 0
        if maxima >= 7.3:
            score += 10
            factores.append(f"Entropía de sección muy alta ({maxima}/8.0).")

    tokens = indicadores.get("tokens_tecnicas_sospechosas") or []
    if tokens:
        score += min(25, 5 * len(tokens))
        factores.append(f"Cadenas de técnicas sospechosas: {', '.join(tokens[:5])}.")

    if indicadores.get("rutas_pdb"):
        factores.append("Incluye rutas PDB (normal en builds de desarrollo).")

    score = min(100, score)
    if score == 0:
        nivel = "SIN INDICADORES"
        veredicto = "No se observan indicadores técnicos de riesgo en el análisis estático."
    elif score <= 25:
        nivel = "BAJO"
        veredicto = "Indicadores menores; trátalo como no confiable hasta verificarlo."
    elif score <= 55:
        nivel = "MEDIO"
        veredicto = "Combinación de indicadores que exige sandbox antes de confiar."
    elif score <= 80:
        nivel = "ALTO"
        veredicto = "Varios indicadores compatibles con malware; no lo ejecutes en tu PC."
    else:
        nivel = "CRÍTICO"
        veredicto = "Indicadores claros de malware; no lo ejecutes ni lo extraigas en el equipo."

    return {"score": score, "nivel": nivel, "factores": factores, "veredicto": veredicto}


def analizar_binario(ruta_str: str, *, escanear_defender: bool = False) -> dict[str, Any]:
    """Punto central: identifica, analiza y dictamina un archivo local."""
    ruta = Path(ruta_str).expanduser()
    if not ruta.is_file():
        return {"exito": False, "error": f"El archivo no existe o no es accesible: {ruta}"}

    tamano = ruta.stat().st_size
    formato = detectar_formato(ruta)
    analisis: dict[str, Any] = {
        "exito": True,
        "ruta": str(ruta.resolve()),
        "nombre": ruta.name,
        "tamano_bytes": tamano,
        "sha256": _sha256_archivo(ruta),
        "formato": formato,
        "fecha_analisis": _ahora(),
    }

    pe: dict[str, Any] = {}
    if formato["formato"].startswith("PE"):
        pe = analizar_pe(ruta)
        analisis["pe"] = pe
    elif formato["formato"].startswith("ELF"):
        analisis["elf"] = analizar_elf(ruta)
    elif formato["formato"].startswith("Mach-O"):
        analisis["macho"] = analizar_macho(ruta)
    elif ruta.suffix.lower() in _EXT_EJECUTABLES:
        analisis["script"] = analizar_script(ruta)

    indicadores = extraer_indicadores(ruta)
    analisis["indicadores"] = indicadores

    riesgo = _evaluar_riesgo(formato, pe, indicadores)

    # Complemento: motor antivirus propio de Atenea + Defender opcional.
    try:
        anti = ejecutar_analisis_profundo_atenea(ruta)
        analisis["motor_atenea"] = {
            "score": anti.get("score_amenaza"),
            "nivel": anti.get("nivel_riesgo"),
            "factores": anti.get("factores_riesgo"),
        }
        riesgo["score"] = max(riesgo["score"], int(anti.get("score_amenaza") or 0))
    except Exception as exc:  # noqa: BLE001 - el triaje no debe caerse por un binario raro
        analisis["motor_atenea"] = {"error": str(exc)}

    if escanear_defender:
        codigo, salida = ejecutar_defender_cli(ruta)
        amenaza = codigo == 2 or "Threat" in (salida or "") or "Infected" in (salida or "")
        analisis["defender"] = {
            "codigo": codigo,
            "amenaza": amenaza,
            "salida": (salida or "").strip()[:1200],
        }
        if amenaza:
            riesgo["score"] = 100
            riesgo["nivel"] = "CRÍTICO"
            riesgo["factores"].append("Windows Defender confirmó una amenaza por firma.")
            riesgo["veredicto"] = "Windows Defender detectó malware; no lo ejecutes ni lo extraigas."

    # Decisión operativa separada de la extracción y de la ejecución.
    es_archivo_comprimido = formato["formato"].startswith(("ZIP", "7-Zip", "RAR", "GZip", "BZip2", "XZ"))
    es_torrent = formato["formato"].startswith("Torrent")
    apto_ejecutar = bool(
        pe.get("es_pe")
        and pe.get("apto_windows")
        and riesgo["nivel"] in {"SIN INDICADORES", "BAJO"}
    )
    apto_extraer: bool | str
    if es_torrent:
        apto_extraer = "no_aplica: primero decide si descargas el contenido"
    elif es_archivo_comprimido:
        apto_extraer = riesgo["nivel"] in {"SIN INDICADORES", "BAJO"}
    else:
        apto_extraer = "no_aplica: no es un archivo comprimido"

    analisis["riesgo"] = {
        **riesgo,
        "apto_para_ejecutar_en_windows": apto_ejecutar,
        "apto_para_extraer": apto_extraer,
        "requiere_sandbox": riesgo["nivel"] not in {"SIN INDICADORES", "BAJO"},
    }
    analisis["resumen"] = _resumen_texto(analisis)
    return analisis


def _resumen_texto(analisis: dict[str, Any]) -> str:
    pe = analisis.get("pe") or {}
    riesgo = analisis.get("riesgo") or {}
    lineas = [
        f"Atenea · ingeniería inversa defensiva: {analisis.get('nombre')}",
        f"• SHA-256: {str(analisis.get('sha256'))[:16]}…",
        f"• Formato: {(analisis.get('formato') or {}).get('formato')} · {analisis.get('tamano_bytes', 0)} bytes",
        f"• Riesgo: {riesgo.get('nivel')} ({riesgo.get('score')}/100) — {riesgo.get('veredicto')}",
    ]
    if pe.get("es_pe"):
        lineas.append(
            f"• PE: {pe.get('arquitectura')} {pe.get('formato')} · {pe.get('subsistema')} · "
            f"plataforma {pe.get('plataforma')} · {pe.get('total_dlls')} DLLs / "
            f"{pe.get('total_funciones_importadas')} funciones"
        )
        lineas.append(f"• Firma Authenticode: {'presente' if pe.get('firmado') else 'AUSENTE'}")
        mitig = pe.get("mitigaciones") or {}
        activas = [k for k, v in mitig.items() if v]
        lineas.append(f"• Mitigaciones: {', '.join(activas) if activas else 'ninguna'}")
        if pe.get("pdb"):
            lineas.append(f"• PDB: {pe['pdb']}")
    factores = riesgo.get("factores") or []
    if factores:
        lineas.append("• Factores: " + "; ".join(str(f) for f in factores[:6]))
    lineas.append(
        f"• Ejecutable en Windows: {'sí (sandbox recomendado)' if riesgo.get('apto_para_ejecutar_en_windows') else 'NO'} · "
        f"Extraer: {riesgo.get('apto_para_extraer')}"
    )
    return "\n".join(lineas)


def auditar_proyecto_portabilidad(
    ruta_str: str,
    *,
    autorizacion_confirmada: bool,
    max_archivos: int = _MAX_PROYECTO_ARCHIVOS,
) -> dict[str, Any]:
    """Audita un proyecto fuente local sin analizar binarios ni extraer recursos."""
    if not autorizacion_confirmada:
        return {
            "exito": False,
            "error": (
                "La auditoría requiere confirmar que tienes autorización para "
                "analizar este proyecto."
            ),
        }
    if max_archivos < 1:
        return {"exito": False, "error": "max_archivos debe ser mayor que cero."}

    raiz = Path(ruta_str).expanduser()
    if not raiz.is_dir():
        return {"exito": False, "error": f"La carpeta de proyecto no existe: {raiz}"}
    try:
        raiz = raiz.resolve(strict=True)
    except OSError as exc:
        return {"exito": False, "error": f"No se pudo resolver la carpeta: {exc}"}

    inicio = time.perf_counter()
    pendientes = [raiz]
    cantidad_archivos = 0
    bytes_totales = 0
    cantidad_fuentes = 0
    bytes_fuente_leidos = 0
    fuentes_no_leidas_por_limite = 0
    errores_lectura = 0
    truncado = False
    extensiones: dict[str, int] = {}
    archivos_build: list[str] = []
    rutas_vistas: list[str] = []
    carpetas_omitidas: set[str] = set()
    indicadores: dict[str, dict[str, Any]] = {
        nombre: {"archivos": 0, "muestras": []}
        for nombre in _MARCADORES_PLATAFORMA
    }

    nombres_build = {
        "cargo.toml", "cmakelists.txt", "makefile", "package.json",
        "project.godot", "pyproject.toml", "requirements.txt",
        "manifest.json", "projectversion.txt",
    }

    while pendientes and not truncado:
        directorio = pendientes.pop()
        try:
            with os.scandir(directorio) as entradas:
                for entrada in entradas:
                    try:
                        info = entrada.stat(follow_symlinks=False)
                        reparse_point = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
                        if entrada.is_symlink():
                            continue
                        if getattr(info, "st_file_attributes", 0) & reparse_point:
                            continue
                        if entrada.is_dir(follow_symlinks=False):
                            if entrada.name.casefold() in _DIRECTORIOS_GENERADOS:
                                carpetas_omitidas.add(entrada.name)
                            else:
                                pendientes.append(Path(entrada.path))
                            continue
                        if not entrada.is_file(follow_symlinks=False):
                            continue
                        if cantidad_archivos >= max_archivos:
                            truncado = True
                            break
                    except OSError:
                        errores_lectura += 1
                        continue

                    ruta = Path(entrada.path)
                    relativa = ruta.relative_to(raiz).as_posix()
                    cantidad_archivos += 1
                    bytes_totales += info.st_size
                    extension = ruta.suffix.lower() or "(sin extensión)"
                    extensiones[extension] = extensiones.get(extension, 0) + 1

                    nombre = entrada.name.casefold()
                    if (
                        nombre in nombres_build
                        or extension in {".sln", ".csproj", ".vcxproj", ".uproject"}
                    ) and len(archivos_build) < 60:
                        archivos_build.append(relativa)

                    if extension not in _EXTENSIONES_FUENTE:
                        continue
                    cantidad_fuentes += 1
                    if info.st_size > _MAX_PROYECTO_FUENTE_ARCHIVO or (
                        bytes_fuente_leidos >= _MAX_PROYECTO_FUENTE_BYTES
                    ):
                        fuentes_no_leidas_por_limite += 1
                        continue

                    restante = _MAX_PROYECTO_FUENTE_BYTES - bytes_fuente_leidos
                    try:
                        with ruta.open("rb") as archivo:
                            contenido = archivo.read(
                                min(_MAX_PROYECTO_FUENTE_ARCHIVO, restante)
                            ).lower()
                    except OSError:
                        errores_lectura += 1
                        continue
                    bytes_fuente_leidos += len(contenido)
                    rutas_vistas.append(relativa)

                    for marcador, patrones in _MARCADORES_PLATAFORMA.items():
                        if any(patron in contenido for patron in patrones):
                            indicador = indicadores[marcador]
                            indicador["archivos"] += 1
                            if len(indicador["muestras"]) < 5:
                                indicador["muestras"].append(relativa)
        except OSError:
            errores_lectura += 1

    rutas_normalizadas = [ruta.casefold() for ruta in rutas_vistas]
    motores: set[str] = set()
    if any(ruta.endswith(".uproject") for ruta in rutas_normalizadas):
        motores.add("Unreal Engine")
    if any(ruta.endswith("/project.godot") or ruta == "project.godot" for ruta in rutas_normalizadas):
        motores.add("Godot")
    if (
        any("/projectsettings/projectversion.txt" in f"/{ruta}" for ruta in rutas_normalizadas)
        and any("/packages/manifest.json" in f"/{ruta}" for ruta in rutas_normalizadas)
    ):
        motores.add("Unity")

    duracion = time.perf_counter() - inicio
    resultado = {
        "exito": True,
        "raiz": str(raiz),
        "autorizacion_confirmada": True,
        "motores_detectados": sorted(motores),
        "archivos_inventariados": cantidad_archivos,
        "bytes_inventariados": bytes_totales,
        "archivos_fuente": cantidad_fuentes,
        "archivos_fuente_leidos": len(rutas_vistas),
        "bytes_fuente_leidos": bytes_fuente_leidos,
        "fuentes_no_leidas_por_limite": fuentes_no_leidas_por_limite,
        "extensiones": dict(sorted(extensiones.items(), key=lambda item: (-item[1], item[0]))[:40]),
        "archivos_build": archivos_build,
        "referencias_plataforma": {
            nombre: datos
            for nombre, datos in indicadores.items()
            if datos["archivos"]
        },
        "carpetas_generadas_omitidas": sorted(carpetas_omitidas)[:30],
        "errores_lectura": errores_lectura,
        "inventario_truncado": truncado,
        "duracion_segundos": round(duracion, 4),
        "limites": {
            "max_archivos": max_archivos,
            "max_bytes_fuente": _MAX_PROYECTO_FUENTE_BYTES,
            "max_bytes_por_fuente": _MAX_PROYECTO_FUENTE_ARCHIVO,
        },
        "nota": (
            "Solo se leyó código/configuración de texto dentro de los límites indicados. "
            "Los binarios y recursos se trataron como opacos: no se desensamblaron, "
            "extrajeron, descifraron ni modificaron."
        ),
    }
    resumen_motores = ", ".join(sorted(motores)) if motores else "motor no identificado"
    resultado["resumen"] = (
        f"Auditoría de portabilidad: {cantidad_archivos} archivos inventariados "
        f"({cantidad_fuentes} de fuente), {bytes_totales} bytes totales; "
        f"{resumen_motores}. "
        f"Lectura de fuentes: {bytes_fuente_leidos} bytes en {duracion:.4f}s"
        + ("; inventario truncado por el límite." if truncado else ".")
    )
    return resultado


# --------------------------------------------------------------------------- #
# Cuarentena verificada
# --------------------------------------------------------------------------- #
def carpeta_cuarentena() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Atenea" / "cuarentena"
    base.mkdir(parents=True, exist_ok=True)
    return base


def preparar_cuarentena(
    ruta_str: str,
    destino: str = "",
    *,
    escanear_defender: bool = True,
) -> dict[str, Any]:
    """Copia el archivo a cuarentena verificada y emite veredicto.

    No ejecuta el objetivo ni lo extrae. La copia solo se considera lista para
    su revisión si el hash coincide y ningún motor detecta amenaza.
    """
    origen = Path(ruta_str).expanduser()
    if not origen.is_file():
        return {"exito": False, "error": f"El archivo no existe: {origen}"}

    base = Path(destino).expanduser() if destino else carpeta_cuarentena()
    base.mkdir(parents=True, exist_ok=True)

    analisis = analizar_binario(str(origen), escanear_defender=False)
    sha = analisis.get("sha256") or _sha256_archivo(origen)
    carpeta_item = base / f"{sha[:16]}_{origen.stem[:40]}"
    carpeta_item.mkdir(parents=True, exist_ok=True)
    copia = carpeta_item / origen.name

    if not copia.exists() or copia.stat().st_size != origen.stat().st_size:
        shutil.copy2(origen, copia)

    sha_copia = _sha256_archivo(copia)
    integridad_ok = sha_copia == sha

    amenaza = False
    defender_ejecutado = False
    if escanear_defender:
        defender_ejecutado = True
        codigo, salida = ejecutar_defender_cli(copia)
        amenaza = codigo == 2 or "Threat" in (salida or "") or "Infected" in (salida or "")

    riesgo = analisis.get("riesgo") or {}
    sin_malware_conocido = integridad_ok and not amenaza
    apto_para_extraer = sin_malware_conocido and riesgo.get("nivel") in {
        "SIN INDICADORES",
        "BAJO",
    }

    manifiesto = {
        "fecha": _ahora(),
        "origen": str(origen.resolve()),
        "copia": str(copia.resolve()),
        "sha256_origen": sha,
        "sha256_copia": sha_copia,
        "integridad_ok": integridad_ok,
        "defender_amenaza": amenaza,
        "defender_ejecutado": defender_ejecutado,
        "sin_malware_conocido": sin_malware_conocido,
        "apto_para_extraer": apto_para_extraer,
        "riesgo": riesgo,
        "veredicto": analisis.get("resumen"),
        "politica": (
            "La cuarentena nunca ejecuta el objetivo. 'sin_malware_conocido' solo "
            "significa hash íntegro y ninguna firma de Defender; no es una garantía. "
            "'apto_para_extraer' exige además riesgo SIN INDICADORES o BAJO."
        ),
    }
    ruta_manifiesto = carpeta_item / "manifiesto.json"
    ruta_manifiesto.write_text(
        json.dumps(manifiesto, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    return {
        "exito": True,
        "limpio": sin_malware_conocido,
        "apto_para_extraer": apto_para_extraer,
        "integridad_ok": integridad_ok,
        "amenaza_defender": amenaza,
        "defender_ejecutado": defender_ejecutado,
        "carpeta": str(carpeta_item),
        "copia": str(copia),
        "manifiesto": str(ruta_manifiesto),
        "analisis": analisis,
        "resumen": (
            f"{'Cuarentena verificada' if sin_malware_conocido else 'CUARENTENA CON PROBLEMAS'}: "
            f"{origen.name} → {copia.name} · SHA-256 {'coincide' if integridad_ok else 'NO coincide'} · "
            f"riesgo {riesgo.get('nivel')} ({riesgo.get('score')}/100) · "
            f"Defender {'detectó amenaza' if amenaza else ('sin firmas' if defender_ejecutado else 'no ejecutado')} · "
            f"extracción {'permitida' if apto_para_extraer else 'no autorizada'}."
        ),
    }


# --------------------------------------------------------------------------- #
# Puente opcional con la CLI oficial de REA
# --------------------------------------------------------------------------- #
def estado_motor_rea() -> dict[str, Any]:
    """Comprueba si REA (Node/npm) está disponible y cómo habilitarlo."""
    rea = shutil.which("rea") or shutil.which("rea.cmd")
    node = shutil.which("node") or shutil.which("node.exe")
    npx = shutil.which("npx") or shutil.which("npx.cmd")
    version = ""
    if rea:
        try:
            salida = subprocess.run(
                [rea, "--version"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            version = (salida.stdout or salida.stderr or "").strip().splitlines()[0][:120]
        except (OSError, subprocess.SubprocessError, IndexError):
            version = ""

    disponible = bool(rea or (node and npx))
    instrucciones = [
        "REA es opcional: el port nativo de Atenea ya cubre PE, IOCs, torrent y ZIP.",
        "Para habilitar REA: instala Node.js LTS (https://nodejs.org) y ejecuta en una carpeta de confianza:",
        "  npx -y rea-agents@latest setup",
        "Después descomenta el servidor 'rea' en config/mcp_servers.json o deja que Atenea use la CLI.",
        "REA solo aporta evidencias locales; Atenea no le da permiso para ejecutar el objetivo.",
    ]
    return {
        "disponible": disponible,
        "comando_rea": rea or "",
        "node": node or "",
        "npx": npx or "",
        "version": version,
        "instrucciones": instrucciones,
    }


def ejecutar_rea(comando: str, objetivo: str = "") -> dict[str, Any]:
    """Ejecuta un comando de inspección permitido de REA y devuelve su JSON.

    Nunca usa shell y nunca permite extracción ni ejecución del objetivo.
    """
    comando = (comando or "").strip()
    if comando not in _COMANDOS_REA_PERMITIDOS:
        return {
            "exito": False,
            "error": (
                f"Comando REA no permitido: '{comando}'. Solo se aceptan inspecciones "
                "de solo lectura de la allowlist de Atenea."
            ),
        }
    if comando in {"inspect-artifact", "analyze-javascript-application", "analyze"} and not objetivo:
        return {"exito": False, "error": "Este comando REA requiere una ruta objetivo."}
    if objetivo:
        ruta = Path(objetivo).expanduser()
        if not ruta.exists():
            return {"exito": False, "error": f"La ruta no existe: {ruta}"}
        objetivo = str(ruta.resolve())

    motor = estado_motor_rea()
    if not motor["disponible"]:
        return {"exito": False, "error": "REA no está instalado (falta Node/npm).", "motor": motor}

    if motor["comando_rea"]:
        base = [motor["comando_rea"]]
    else:
        base = [motor["npx"], "-y", "rea-agents@latest"]

    argv = [*base, comando]
    if objetivo:
        argv.append(objetivo)
    argv.append("--json")

    try:
        res = subprocess.run(
            argv,
            capture_output=True,
            timeout=_REA_TIMEOUT_S,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        return {"exito": False, "error": f"REA excedió {_REA_TIMEOUT_S}s de análisis."}
    except OSError as exc:
        return {"exito": False, "error": f"No se pudo lanzar REA: {exc}"}

    crudo = (res.stdout or b"")[:_REA_SALIDA_MAX]
    try:
        salida = json.loads(crudo.decode("utf-8", errors="replace"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        salida = crudo.decode("utf-8", errors="replace")[:4000]

    return {
        "exito": res.returncode == 0,
        "comando": comando,
        "objetivo": objetivo,
        "codigo_salida": res.returncode,
        "resultado": salida,
        "stderr": (res.stderr or b"").decode("utf-8", errors="replace")[:2000],
    }


# --------------------------------------------------------------------------- #
# Entrada de skill
# --------------------------------------------------------------------------- #
def analizar_ingenieria_inversa(parametros: Any, permisos: Any) -> str:
    """Punto de entrada para el orquestador de Atenea."""
    del permisos
    accion = str(getattr(parametros, "accion", "analizar_binario") or "analizar_binario")
    objetivo = str(getattr(parametros, "objetivo", "") or "").strip()
    destino = str(getattr(parametros, "destino", "") or "").strip()
    comando = str(getattr(parametros, "comando_rea", "") or "").strip()
    defender = bool(getattr(parametros, "escanear_defender", True))
    autorizacion = bool(getattr(parametros, "autorizacion_confirmada", False))

    try:
        if accion == "estado_motor":
            motor = estado_motor_rea()
            estado = "disponible" if motor["disponible"] else "no disponible"
            return (
                f"Motor REA: {estado}"
                + (f" · {motor['version']}" if motor["version"] else "")
                + ".\n" + "\n".join(motor["instrucciones"])
            )

        if accion == "auditar_proyecto_portabilidad":
            res = auditar_proyecto_portabilidad(
                objetivo,
                autorizacion_confirmada=autorizacion,
            )
            if not res.get("exito"):
                return str(res.get("error"))
            lineas = [
                str(res["resumen"]),
                f"• Motores: {', '.join(res['motores_detectados']) or 'no identificados'}",
                f"• Lenguajes/extensiones: {res['extensiones']}",
                f"• Build files: {', '.join(res['archivos_build'][:10]) or 'ninguno detectado'}",
            ]
            for marcador, datos in res["referencias_plataforma"].items():
                lineas.append(
                    f"• {marcador}: {datos['archivos']} archivos "
                    f"({', '.join(datos['muestras'])})"
                )
            lineas.append(str(res["nota"]))
            return "\n".join(lineas)

        if accion == "rea_cli":
            res = ejecutar_rea(comando, objetivo)
            if not res.get("exito"):
                return f"REA: {res.get('error')}"
            return json.dumps(res.get("resultado"), ensure_ascii=False, indent=2)[:6000]

        if not objetivo:
            return f"Falta la ruta del archivo para '{accion}'."

        if accion == "analizar_binario":
            res = analizar_binario(objetivo, escanear_defender=defender)
            return str(res.get("resumen") or res.get("error"))

        if accion == "desensamblar_binario":
            res = desensamblar_pe(
                Path(objetivo).expanduser(),
                rva_inicio=getattr(parametros, "rva_inicio", None),
                max_instrucciones=getattr(parametros, "max_instrucciones", 100),
            )
            if not res.get("exito"):
                return f"Desensamblado: {res.get('error')}"
            lineas = [
                (
                    f"Desensamblado estático {res['arquitectura']} · "
                    f"{res['seccion']} · RVA 0x{res['rva_inicio']:X} "
                    f"({res['direccion_virtual']})"
                ),
            ]
            lineas.extend(
                f"{ins['direccion']}: {ins['bytes']:<24} "
                f"{ins['mnemonico']} {ins['operandos']}".rstrip()
                for ins in res["instrucciones"]
            )
            lineas.append(
                f"{res['cantidad_instrucciones']} instrucciones; "
                f"{'salida truncada por límite' if res['truncado'] else 'fin del tramo'}."
            )
            lineas.append(res["nota"])
            return "\n".join(lineas)

        if accion == "indicadores":
            info = extraer_indicadores(Path(objetivo).expanduser())
            lineas = ["Indicadores (IOCs) observados:"]
            for clave in ("urls", "dominios_inusuales", "ips_publicas", "rutas_pdb",
                          "claves_registro", "tokens_tecnicas_sospechosas"):
                valores = info.get(clave) or []
                if valores:
                    lineas.append(f"• {clave}: " + ", ".join(str(v) for v in valores[:8]))
            if len(lineas) == 1:
                lineas.append("• Sin IOCs relevantes en la muestra inspeccionada.")
            return "\n".join(lineas)

        if accion == "inventariar_torrent":
            res = inventariar_torrent(Path(objetivo).expanduser())
            if not res.get("exito"):
                return str(res.get("error"))
            ejec = res.get("archivos_ejecutables") or []
            return (
                f"Torrent '{res['nombre']}': {res['total_archivos']} archivos, "
                f"{res['tamano_total_gib']} GiB, info-hash {res['info_hash_sha1'][:16]}…\n"
                f"• Trackers: {res['total_trackers']} · Piezas: {res['total_piezas']} · Creado: {res['creado']}\n"
                f"• Extensiones: {res['extensiones']}\n"
                f"• Ejecutables dentro: {len(ejec)}"
                + (f" (p. ej. {', '.join(a['ruta'] for a in ejec[:5])})" if ejec else "")
                + "\n• Atenea no descarga ni conecta a trackers."
            )

        if accion == "inventariar_zip":
            res = inventariar_zip(Path(objetivo).expanduser())
            if not res.get("exito"):
                return str(res.get("error"))
            return (
                f"ZIP: {res['total_entradas']} entradas, {res['tamano_crudo_bytes']} bytes crudos, "
                f"ratio {res['ratio_compresion']}x"
                f"{' · POSIBLE BOMBA ZIP' if res['posible_bomba_zip'] else ''}\n"
                f"• Rutas peligrosas: {len(res['rutas_peligrosas'])} · Cifradas: {len(res['entradas_cifradas'])} · "
                f"Ejecutables: {len(res['archivos_ejecutables'])}"
            )

        if accion == "inspeccionar_modelo":
            res = inspeccionar_modelo_ia(Path(objetivo).expanduser())
            if not res.get("exito"):
                return str(res.get("error"))
            if res["formato"].startswith("GGUF"):
                return (
                    f"Modelo {res['formato']} '{res['nombre_archivo']}' ({res['tamano_gib']} GiB)\n"
                    f"• Arquitectura: {res['arquitectura']} · Nombre: {res['nombre_modelo'] or 'sin nombre'}\n"
                    f"• Tensores: {res['num_tensores']} · Metadatos KV: {res['num_metadatos_kv']} · "
                    f"Chat template: {'sí' if res['tiene_chat_template'] else 'no'}\n"
                    f"• Claves destacadas: {json.dumps(res['metadatos'], ensure_ascii=False)[:900]}"
                )
            return (
                f"Modelo {res['formato']} '{res['nombre_archivo']}' ({res['tamano_gib']} GiB)\n"
                f"• Tensores: {res['num_tensores']} · Dtypes: {res['dtypes']}\n"
                f"• Metadatos: {json.dumps(res['metadatos'], ensure_ascii=False)[:800]}"
            )

        if accion == "inspeccionar_sqlite":
            res = inspeccionar_sqlite(Path(objetivo).expanduser())
            if not res.get("exito"):
                return str(res.get("error"))
            lineas = [
                f"SQLite '{res['nombre_archivo']}' ({res['tamano_bytes']} bytes): "
                f"{res['total_tablas']} tablas, {len(res['vistas'])} vistas, "
                f"{len(res['indices'])} índices, {len(res['triggers'])} triggers."
            ]
            for tbl in res["tablas"][:15]:
                cols = ", ".join(c["nombre"] for c in tbl["columnas"][:8])
                lineas.append(f"• {tbl['nombre']} ({tbl['filas']} filas): {cols}")
            if res["triggers"]:
                lineas.append(
                    "• Triggers: " + ", ".join(t["nombre"] for t in res["triggers"][:10])
                )
            lineas.append(str(res["nota"]))
            return "\n".join(lineas)

        if accion == "inspeccionar_asar":
            res = inspeccionar_asar(Path(objetivo).expanduser())
            if not res.get("exito"):
                return str(res.get("error"))
            pkg = res.get("package_json") or {}
            lineas = [
                f"Electron ASAR '{res['nombre_archivo']}': {res['total_archivos']} archivos, "
                f"{res['total_directorios']} directorios, {res['tamano_desempaquetado_bytes']} bytes."
            ]
            if pkg:
                lineas.append(
                    f"• package.json: {pkg.get('name')} v{pkg.get('version')} · "
                    f"main={pkg.get('main')} · deps={pkg.get('num_dependencies')}"
                )
            if res["modulos_nativos"]:
                lineas.append("• Módulos nativos: " + ", ".join(res["modulos_nativos"][:10]))
            if res["scripts_clave"]:
                lineas.append("• Scripts clave: " + ", ".join(res["scripts_clave"][:10]))
            lineas.append(str(res["nota"]))
            return "\n".join(lineas)

        if accion == "inspeccionar_apk_jar":
            res = inspeccionar_apk_jar(Path(objetivo).expanduser())
            if not res.get("exito"):
                return str(res.get("error"))
            lineas = [
                f"{res['tipo']} '{res['nombre_archivo']}': {res['total_entradas']} entradas, "
                f"firmado={'sí' if res['firmado_meta_inf'] else 'no'}."
            ]
            if res["archivos_dex"]:
                lineas.append(f"• DEX: {', '.join(res['archivos_dex'])} · ABIs: {', '.join(res['abis_nativas']) or 'ninguna'}")
            if res["permisos_android"]:
                lineas.append("• Permisos Android: " + ", ".join(res["permisos_android"][:12]))
            if res["manifest_jar"]:
                lineas.append("• MANIFEST.MF: " + json.dumps(res["manifest_jar"], ensure_ascii=False))
            if res["total_clases_java"]:
                lineas.append(f"• Clases Java: {res['total_clases_java']} · Paquetes: {', '.join(res['paquetes_java'][:10])}")
            lineas.append(str(res["nota"]))
            return "\n".join(lineas)

        if accion == "inspeccionar_web":
            res = inspeccionar_web_cleanroom(objetivo)
            if not res.get("exito"):
                return str(res.get("error"))
            tokens = res["design_tokens"]
            lineas = [
                f"Estudio clean-room web: {res['titulo'] or res['url']}",
                f"• Stack detectado: {', '.join(res['stack_detectado']) or 'HTML/CSS estándar'}",
                f"• Estructura (landmarks): {res['landmarks']} · Conteos: {res['conteos']}",
                f"• Colores principales: {', '.join(tokens['colores_principales'][:8]) or 'sin hex inline'}",
                f"• Fuentes: {', '.join(tokens['fuentes'][:6]) or 'no declaradas inline'}",
            ]
            if res["headings"]:
                titulares = "; ".join(f"{h['nivel']}: {h['texto']}" for h in res["headings"][:6])
                lineas.append(f"• Encabezados: {titulares}")
            lineas.append(str(res["nota"]))
            return "\n".join(lineas)

        if accion == "cuarentena":
            res = preparar_cuarentena(objetivo, destino, escanear_defender=defender)
            if not res.get("exito"):
                return str(res.get("error"))
            return (
                f"{res['resumen']}\n• Carpeta: {res['carpeta']}\n"
                f"• Manifiesto: {res['manifiesto']}\n"
                f"• Malware conocido: {'no' if res['limpio'] else 'revisar'}"
                f" · Extracción: {'permitida' if res['apto_para_extraer'] else 'no autorizada'}"
            )

        return f"Acción de ingeniería inversa desconocida: {accion}"
    except Exception as exc:  # noqa: BLE001 - nunca tumbar el orquestador
        return f"Error en ingeniería inversa ({accion}): {exc}"
