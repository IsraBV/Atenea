"""Skill de Ciberseguridad, Antivirus, Análisis Profundo de Archivos y Defensa Activa para Atenea.

Capacidades propias de Atenea:
1. Análisis estático y estructural de binarios PE (EXE, DLL, SYS, SCR):
   - Cabeceras DOS y PE (Machine, TimeStamp, Características).
   - Tabla de secciones (detección de empaquetadores UPX/Themida/VMProtect, secciones W+X ejecutables con permiso de escritura).
   - Entropía de Shannon (global y por sección) para detectar código cifrado o malware comprimido.
   - Extracción y análisis de APIs sospechosas (Inyección de procesos, Infostealers, Ransomware, Anti-Debugging, Persistencia).
2. Análisis semántico y AST de scripts (Python, PowerShell, Batch, VBS, JS):
   - Inyecciones, llamadas a comandos de sistema, descarga y ejecución oculta, Base64 y ofuscación.
3. Análisis de documentos (Office / PDF):
   - Detección de macros VBA en DOCX/XLSX y streams maliciosos /JavaScript o /Launch en PDFs.
4. Motor de puntuación de amenazas (Threat Score 0-100) y veredicto explicable de Atenea.
5. Cotejo complementario con Windows Defender CLI (MpCmdRun.exe).
6. Detección de secretos (OWASP Secrets) y auditoría de dependencias.
7. Defensa activa local (bloqueo de IP en firewall, terminación de procesos maliciosos).
"""
from __future__ import annotations

import ast
import hashlib
import ipaddress
import json
import math
import os
import re
import struct
import subprocess
import zipfile
from pathlib import Path
from typing import Any

# Ruta oficial de la CLI de Windows Defender
RUTA_DEFENDER_CLI = Path(r"C:\Program Files\Windows Defender\MpCmdRun.exe")

# Patrones para detección de secretos (OWASP Secrets)
PATRONES_SECRETOS: dict[str, re.Pattern[str]] = {
    "OpenAI API Key": re.compile(r"\b(sk-[a-zA-Z0-9]{20,}|sk-proj-[a-zA-Z0-9_-]{30,})\b"),
    "AWS Access Key": re.compile(r"\b(AKIA[0-9A-Z]{16})\b"),
    "GitHub Token": re.compile(r"\b(ghp_[a-zA-Z0-9]{36}|github_pat_[a-zA-Z0-9]{22}_[a-zA-Z0-9]{59})\b"),
    "Slack Token": re.compile(r"\b(xox[baprs]-[0-9a-zA-Z]{10,48})\b"),
    "SSH / RSA Private Key": re.compile(r"-----BEGIN (?:RSA|EC|OPENSSH|DSA)? PRIVATE KEY-----"),
    "JWT Token": re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    "Cadena de Conexión DB": re.compile(r"(?:postgres|mysql|mongodb|redis):\/\/[^:\s]+:[^@\s]+@[^\s]+"),
}

# Heurísticas de scripts maliciosos / comandos ofuscados
PATRONES_HEURISTICOS: list[tuple[str, re.Pattern[str]]] = [
    (
        "PowerShell Base64 Ofuscado",
        re.compile(r"(?:-enc|-encodedcommand|-e)\s+[A-Za-z0-9+/=]{20,}", re.IGNORECASE),
    ),
    (
        "Descargador web sospechoso (certutil/bitsadmin/curl/wget)",
        re.compile(r"(?:certutil(?:\.exe)?\s+-(?:urlcache|decode)|bitsadmin(?:\.exe)?\s+/transfer)", re.IGNORECASE),
    ),
    (
        "Ejecución directa en memoria / bypass de política",
        re.compile(r"(?:-ExecutionPolicy\s+Bypass|iex\s*\(|Invoke-Expression|\[System\.Reflection\.Assembly\]::Load)", re.IGNORECASE),
    ),
    (
        "Deshabilitación de seguridad o registro",
        re.compile(r"(?:Set-MpPreference\s+-Disable|reg\s+add.*\\Policies\\Microsoft\\Windows\s+Defender)", re.IGNORECASE),
    ),
    (
        "Ejecución oculta en segundo plano",
        re.compile(r"(?:-WindowStyle\s+Hidden|-w\s+hidden|-NonInteractive)", re.IGNORECASE),
    ),
    (
        "Destrucción de copias de seguridad (Ransomware)",
        re.compile(r"(?:vssadmin(?:\.exe)?\s+delete\s+shadows|wmic\s+shadowcopy\s+delete|bcdedit.*recoveryenabled\s+No)", re.IGNORECASE),
    ),
]

# APIs críticas en binarios PE catalogadas por MITRE ATT&CK
APIS_SOSPECHOSAS_PE: dict[str, list[str]] = {
    "Inyección de Procesos / Memoria": [
        "VirtualAllocEx",
        "WriteProcessMemory",
        "CreateRemoteThread",
        "NtMapViewOfSection",
        "QueueUserAPC",
        "SetWindowsHookEx",
        "RtlCreateUserThread",
    ],
    "Robo de Credenciales / Infostealer": [
        "CryptUnprotectData",
        "VaultGetItem",
        "GetClipboardData",
        "GetAsyncKeyState",
        "sqlite3_open",
        "Login Data",
        "Web Data",
        "cookies.sqlite",
    ],
    "Evasión / Anti-Análisis": [
        "IsDebuggerPresent",
        "CheckRemoteDebuggerPresent",
        "NtQueryInformationProcess",
        "OutputDebugStringA",
        "VirtualProtect",
    ],
    "Persistencia / C2": [
        "RegSetValueEx",
        "CurrentVersion\\Run",
        "CreateService",
        "InternetOpen",
        "URLDownloadToFile",
        "WinHttpOpen",
    ],
    "Ransomware / Cifrado Hostil": [
        "CryptEncrypt",
        "CryptGenKey",
        "vssadmin",
        "delete shadows",
        "wbadmin delete",
    ],
}

# Secciones de empaquetadores / crypters maliciosos comunes
SECCIONES_PACKERS = {
    "upx0", "upx1", "upx2", ".vmp", ".vmp0", ".vmp1", "themida", ".themida",
    ".aspack", ".mpress", "pec1", "pec2", ".pogo", ".petite", ".enigma",
}


def calcular_sha256(ruta_archivo: Path) -> str:
    """Calcula el hash SHA-256 de un archivo para cotejo de integridad."""
    h = hashlib.sha256()
    try:
        with open(ruta_archivo, "rb") as f:
            while chunk := f.read(65536):
                h.update(chunk)
        return h.hexdigest()
    except Exception as e:
        return f"error: {e}"


def calcular_entropia_shannon(datos: bytes) -> float:
    """Calcula la entropía de Shannon (0.0 a 8.0) para detectar compresión, ofuscación o cifrado."""
    if not datos:
        return 0.0
    conteo = [0] * 256
    for b in datos:
        conteo[b] += 1
    total = len(datos)
    entropia = 0.0
    for c in conteo:
        if c > 0:
            p = c / total
            entropia -= p * math.log2(p)
    return round(entropia, 3)


def extraer_cadenas_bytes(datos: bytes, min_len: int = 4) -> set[str]:
    """Extrae cadenas imprimibles ASCII y UTF-16LE de un bloque binario."""
    patron_ascii = re.compile(rb"[\x20-\x7E]{" + str(min_len).encode() + rb",}")
    cadenas: set[str] = set()
    for match in patron_ascii.finditer(datos):
        try:
            cadenas.add(match.group().decode("latin-1"))
        except Exception:
            pass

    patron_utf16 = re.compile(rb"(?:[\x20-\x7E]\x00){" + str(min_len).encode() + rb",}")
    for match in patron_utf16.finditer(datos):
        try:
            cadenas.add(match.group().decode("utf-16le"))
        except Exception:
            pass

    return cadenas


def analizar_binario_pe(ruta: Path) -> dict[str, Any]:
    """Análisis profundo de Atenea sobre ejecutables Windows (PE: EXE, DLL, SYS, SCR)."""
    try:
        datos = ruta.read_bytes()
    except Exception as e:
        return {"es_pe": False, "error": f"No se pudo leer el archivo: {e}"}

    if len(datos) < 64 or datos[:2] != b"MZ":
        return {"es_pe": False, "motivo": "No contiene la firma DOS MZ."}

    # Leer offset de cabecera PE
    e_lfanew = struct.unpack_from("<I", datos, 0x3C)[0]
    if e_lfanew + 24 > len(datos) or datos[e_lfanew : e_lfanew + 4] != b"PE\0\0":
        return {"es_pe": False, "motivo": "Firma PE inválida o archivo truncado."}

    # File Header
    machine, num_sections, timedatestamp = struct.unpack_from("<HHxxxxI", datos, e_lfanew + 4)
    arch = "x64" if machine == 0x8664 else "x86" if machine == 0x014C else f"0x{machine:04X}"

    # Optional Header
    opt_header_offset = e_lfanew + 24
    magic = struct.unpack_from("<H", datos, opt_header_offset)[0] if opt_header_offset + 2 <= len(datos) else 0
    formato = "PE32+" if magic == 0x20B else "PE32" if magic == 0x10B else "Desconocido"

    # Tamaño del Optional Header
    size_of_opt_header = struct.unpack_from("<H", datos, e_lfanew + 20)[0]
    section_table_offset = opt_header_offset + size_of_opt_header

    secciones: list[dict[str, Any]] = []
    secciones_wx: list[str] = []
    packers_detectados: list[str] = []

    # Recorrer tabla de secciones (cada entrada mide 40 bytes)
    for i in range(num_sections):
        offset = section_table_offset + (i * 40)
        if offset + 40 > len(datos):
            break
        nombre_raw = datos[offset : offset + 8].split(b"\x00")[0]
        nombre = nombre_raw.decode("latin-1", errors="replace").strip()
        vsize, vaddr, raw_size, raw_ptr = struct.unpack_from("<IIII", datos, offset + 8)
        caracteristicas = struct.unpack_from("<I", datos, offset + 36)[0]

        # Extraer datos de la sección y calcular entropía
        datos_seccion = datos[raw_ptr : raw_ptr + raw_size] if raw_ptr + raw_size <= len(datos) else b""
        entropia_sec = calcular_entropia_shannon(datos_seccion)

        # Verificar permisos W+X (Escritura + Ejecución simultáneas, típico de shellcode / unpackers)
        # 0x20000000 = EXECUTE, 0x80000000 = WRITE
        es_ejecutable = bool(caracteristicas & 0x20000000)
        es_escribible = bool(caracteristicas & 0x80000000)
        if es_ejecutable and es_escribible:
            secciones_wx.append(nombre)

        # Detectar nombres de empaquetadores conocidos
        if nombre.lower() in SECCIONES_PACKERS:
            packers_detectados.append(nombre)

        secciones.append({
            "nombre": nombre,
            "tamaño_virtual": vsize,
            "tamaño_raw": raw_size,
            "entropia": entropia_sec,
            "es_wx": (es_ejecutable and es_escribible),
        })

    # Extracción de strings y detección de APIs maliciosas
    cadenas = extraer_cadenas_bytes(datos)
    apis_encontradas: dict[str, list[str]] = {}
    for categoria, lista_apis in APIS_SOSPECHOSAS_PE.items():
        coincidentes = [api for api in lista_apis if any(api.lower() in c.lower() for c in cadenas)]
        if coincidentes:
            apis_encontradas[categoria] = coincidentes

    return {
        "es_pe": True,
        "arquitectura": arch,
        "formato": formato,
        "numero_secciones": num_sections,
        "secciones": secciones,
        "secciones_con_permiso_wx": secciones_wx,
        "packers_detectados": packers_detectados,
        "apis_sospechosas": apis_encontradas,
    }


def analizar_script_python(ruta: Path) -> dict[str, Any]:
    """Inspecciona el AST de scripts de Python en busca de operaciones peligrosas."""
    try:
        codigo = ruta.read_text(encoding="utf-8", errors="ignore")
        arbol = ast.parse(codigo)
    except Exception as e:
        return {"analizado": False, "error": f"Error al parsear AST de Python: {e}"}

    llamadas_peligrosas: list[str] = []
    modulos_importados: list[str] = []

    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Import):
            for alias in nodo.names:
                modulos_importados.append(alias.name)
        elif isinstance(nodo, ast.ImportFrom):
            if nodo.module:
                modulos_importados.append(nodo.module)
        elif isinstance(nodo, ast.Call):
            # Detectar llamadas directas a eval, exec, __import__
            if isinstance(nodo.func, ast.Name):
                if nodo.func.id in ("eval", "exec", "__import__", "compile"):
                    llamadas_peligrosas.append(f"Invocación dinámica: {nodo.func.id}()")
            elif isinstance(nodo.func, ast.Attribute):
                attr = nodo.func.attr
                if attr in ("system", "popen", "spawn", "call", "run", "check_output"):
                    llamadas_peligrosas.append(f"Ejecución de shell: {attr}()")
                elif attr in ("connect", "bind", "urlopen"):
                    llamadas_peligrosas.append(f"Conexión de red: {attr}()")

    modulos_riesgo = [
        m for m in modulos_importados
        if m in ("subprocess", "ctypes", "socket", "pynput", "win32crypt", "pyaudio")
    ]

    return {
        "analizado": True,
        "modulos_riesgo": modulos_riesgo,
        "llamadas_peligrosas": llamadas_peligrosas,
    }


def analizar_documento_ofimatica(ruta: Path) -> dict[str, Any]:
    """Inspecciona documentos Office o PDFs en busca de macros o scripts embebidos."""
    sufijo = ruta.suffix.lower()
    hallazgos: list[str] = []

    if sufijo in (".docx", ".xlsx", ".pptx", ".docm", ".xlsm"):
        try:
            with zipfile.ZipFile(ruta, "r") as z:
                nombres = z.namelist()
                if any("vbaProject.bin" in n for n in nombres):
                    hallazgos.append("Contiene macros VBA embebidas (vbaProject.bin).")
                if any(n.startswith("word/embeddings/") or n.startswith("xl/embeddings/") for n in nombres):
                    hallazgos.append("Contiene archivos o binarios OLE incrustados en embeddings.")
        except Exception:
            pass

    elif sufijo == ".pdf":
        try:
            contenido = ruta.read_bytes()
            if b"/JavaScript" in contenido or b"/JS" in contenido:
                hallazgos.append("Contiene scripts JavaScript embebidos (/JavaScript /JS).")
            if b"/Launch" in contenido:
                hallazgos.append("Contiene acción de lanzamiento de ejecutables (/Launch).")
            if b"/EmbeddedFiles" in contenido:
                hallazgos.append("Contiene ficheros adjuntos embebidos (/EmbeddedFiles).")
        except Exception:
            pass

    return {
        "es_documento": bool(hallazgos),
        "alertas_documento": hallazgos,
    }


def ejecutar_analisis_profundo_atenea(ruta: Path) -> dict[str, Any]:
    """Motor de análisis técnico de Atenea. Evalúa entropía, estructura PE, scripts y riesgo."""
    tamano = ruta.stat().st_size
    datos_muestra = ruta.read_bytes() if tamano <= 10 * 1024 * 1024 else ruta.open("rb").read(5 * 1024 * 1024)
    entropia = calcular_entropia_shannon(datos_muestra)

    score_amenaza = 0
    factores_riesgo: list[str] = []

    # 1. Evaluación de Entropía
    if entropia >= 7.3:
        score_amenaza += 25
        factores_riesgo.append(f"Alta entropía ({entropia}/8.0): archivo muy comprimido, ofuscado o cifrado.")
    elif entropia >= 6.8:
        score_amenaza += 10
        factores_riesgo.append(f"Entropía moderada-alta ({entropia}/8.0).")

    # 2. Análisis PE si aplica
    resultado_pe = analizar_binario_pe(ruta)
    if resultado_pe.get("es_pe"):
        if resultado_pe.get("secciones_con_permiso_wx"):
            score_amenaza += 35
            factores_riesgo.append(
                f"Secciones con permisos W+X (Escritura y Ejecución): {', '.join(resultado_pe['secciones_con_permiso_wx'])} (indicador de inyección o shellcode)."
            )
        if resultado_pe.get("packers_detectados"):
            score_amenaza += 25
            factores_riesgo.append(
                f"Empaquetador/Protector detectado: {', '.join(resultado_pe['packers_detectados'])}."
            )
        apis = resultado_pe.get("apis_sospechosas", {})
        if "Inyección de Procesos / Memoria" in apis:
            score_amenaza += 30
            factores_riesgo.append(f"APIs de inyección de procesos: {', '.join(apis['Inyección de Procesos / Memoria'])}.")
        if "Robo de Credenciales / Infostealer" in apis:
            score_amenaza += 35
            factores_riesgo.append(f"APIs de robo de credenciales: {', '.join(apis['Robo de Credenciales / Infostealer'])}.")
        if "Ransomware / Cifrado Hostil" in apis:
            score_amenaza += 40
            factores_riesgo.append(f"APIs asociadas a Ransomware: {', '.join(apis['Ransomware / Cifrado Hostil'])}.")
        if "Evasión / Anti-Análisis" in apis:
            score_amenaza += 15
            factores_riesgo.append(f"Técnicas de anti-análisis: {', '.join(apis['Evasión / Anti-Análisis'])}.")

    # 3. Análisis de Scripts
    sufijo = ruta.suffix.lower()
    if sufijo == ".py":
        res_py = analizar_script_python(ruta)
        if res_py.get("llamadas_peligrosas"):
            score_amenaza += 20
            factores_riesgo.extend(res_py["llamadas_peligrosas"])
        if res_py.get("modulos_riesgo"):
            score_amenaza += 10
            factores_riesgo.append(f"Módulos sensibles importados: {', '.join(res_py['modulos_riesgo'])}.")

    # 4. Análisis de Documentos
    res_doc = analizar_documento_ofimatica(ruta)
    if res_doc.get("alertas_documento"):
        score_amenaza += 30
        factores_riesgo.extend(res_doc["alertas_documento"])

    # 5. Heurísticas generales previas
    heuristicas = analizar_heuristicas(ruta)
    if heuristicas:
        score_amenaza += 30
        factores_riesgo.extend(heuristicas)

    # Limitar score a 100
    score_final = min(100, score_amenaza)

    # Determinación de nivel y veredicto
    if score_final == 0:
        nivel = "SEGURO"
        veredicto = f"Atenea analizó el archivo {ruta.name}: estructura limpia, entropía normal ({entropia}/8.0) y sin vectores maliciosos."
    elif score_final <= 30:
        nivel = "BAJO RIESGO"
        veredicto = f"Atenea analizó {ruta.name}: riesgo bajo ({score_final}/100). No se observan anomalías críticas, aunque presenta {len(factores_riesgo)} características a considerar."
    elif score_final <= 65:
        nivel = "SOSPECHOSO"
        veredicto = f"Atenea analizó {ruta.name}: ¡Riesgo moderado/alto ({score_final}/100)! Se detectaron factores sospechosos como: {'; '.join(factores_riesgo[:3])}. Te recomiendo abrirlo en entorno aislado o con precaución."
    else:
        nivel = "CRÍTICO (MALWARE PROBABLE)"
        veredicto = f"¡ALERTA DE ATENEA! El archivo {ruta.name} es altamente peligroso ({score_final}/100). Vectores detectados: {'; '.join(factores_riesgo)}. No lo ejecutes en tu máquina física."

    return {
        "entropia_shannon": entropia,
        "score_amenaza": score_final,
        "nivel_riesgo": nivel,
        "factores_riesgo": factores_riesgo,
        "analisis_pe": resultado_pe,
        "analisis_documento": res_doc,
        "veredicto_atenea": veredicto,
    }


def ejecutar_defender_cli(ruta: Path) -> tuple[int, str]:
    """Ejecuta MpCmdRun.exe de Windows Defender para escanear un archivo o carpeta."""
    if not RUTA_DEFENDER_CLI.exists():
        return (-1, "Windows Defender CLI (MpCmdRun.exe) no encontrado en la ruta esperada.")

    cmd = [str(RUTA_DEFENDER_CLI), "-Scan", "-ScanType", "3", "-File", str(ruta)]
    try:
        resultado = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=120,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return (resultado.returncode, resultado.stdout or "")
    except subprocess.TimeoutExpired:
        return (-2, "Tiempo de espera agotado al escanear con Windows Defender.")
    except Exception as e:
        return (-3, f"Fallo al invocar Windows Defender CLI: {e}")


def analizar_heuristicas(ruta: Path) -> list[str]:
    """Inspecciona archivos de texto o scripts en busca de técnicas maliciosas conocidas."""
    amenazas: list[str] = []
    extensiones_script = {".ps1", ".bat", ".cmd", ".vbs", ".js", ".hta", ".py", ".sh"}

    if ruta.suffix.lower() in extensiones_script or ruta.name.lower().endswith((".txt", ".json", ".ini")):
        try:
            contenido = ruta.read_text(encoding="utf-8", errors="ignore")
            for nombre_amenaza, patron in PATRONES_HEURISTICOS:
                if patron.search(contenido):
                    amenazas.append(nombre_amenaza)
        except Exception:
            pass

    # Doble extensión maliciosa (ej. factura.pdf.exe)
    nombre = ruta.name.lower()
    partes = nombre.split(".")
    if len(partes) > 2 and partes[-1] in ("exe", "scr", "bat", "cmd", "vbs", "hta"):
        if partes[-2] in ("pdf", "docx", "xlsx", "jpg", "png", "zip"):
            amenazas.append(f"Doble extensión engañosa detectada: {ruta.name}")

    return amenazas


def escanear_archivo(ruta_str: str) -> dict[str, Any]:
    """Escanea un archivo único combinando el análisis profundo propio de Atenea y Windows Defender."""
    ruta = Path(ruta_str).resolve()
    if not ruta.is_file():
        return {
            "exito": False,
            "error": f"El archivo no existe o no es accesible: {ruta}",
        }

    sha256 = calcular_sha256(ruta)

    # 1. Análisis Profundo Propio de Atenea (Entropía, PE, AST, Documentos)
    analisis_atenea = ejecutar_analisis_profundo_atenea(ruta)

    # 2. Análisis complementario con Windows Defender CLI
    codigo_def, salida_def = ejecutar_defender_cli(ruta)
    amenaza_defender = (codigo_def == 2) or ("Threat" in salida_def or "Infected" in salida_def)

    es_amenaza = amenaza_defender or (analisis_atenea["score_amenaza"] >= 45)

    # Construcción de resumen explicable para Israel
    resumen_partes = [
        analisis_atenea["veredicto_atenea"],
        f"• SHA-256: {sha256[:16]}...",
        f"• Entropía de Shannon: {analisis_atenea['entropia_shannon']}/8.0",
        f"• Nivel de Amenaza: {analisis_atenea['nivel_riesgo']} ({analisis_atenea['score_amenaza']}/100)",
    ]

    if analisis_atenea["factores_riesgo"]:
        resumen_partes.append("• Vectores detectados: " + "; ".join(analisis_atenea["factores_riesgo"][:4]))

    if amenaza_defender:
        resumen_partes.append("• Windows Defender: ¡Amenaza confirmada por firma oficial!")
    elif codigo_def == 0:
        resumen_partes.append("• Windows Defender: Limpio por firmas estándar.")

    return {
        "exito": True,
        "ruta": str(ruta),
        "tamaño_bytes": ruta.stat().st_size,
        "sha256": sha256,
        "amenaza_detectada": es_amenaza,
        "defender_codigo": codigo_def,
        "defender_alerta": amenaza_defender,
        "analisis_atenea": analisis_atenea,
        "resumen": "\n".join(resumen_partes),
    }


def escanear_carpeta(ruta_str: str, profundidad_max: int = 2) -> dict[str, Any]:
    """Escanea los archivos de una carpeta buscando malware o scripts maliciosos."""
    carpeta = Path(ruta_str).resolve()
    if not carpeta.is_dir():
        return {
            "exito": False,
            "error": f"La carpeta no existe o no es accesible: {carpeta}",
        }

    archivos_sospechosos: list[dict[str, Any]] = []
    total_archivos = 0

    try:
        for root, dirs, files in os.walk(carpeta):
            nivel = len(Path(root).relative_to(carpeta).parts)
            if nivel > profundidad_max:
                dirs.clear()
                continue

            for archivo in files:
                total_archivos += 1
                ruta_completa = Path(root) / archivo
                heuristicas = analizar_heuristicas(ruta_completa)
                if heuristicas:
                    archivos_sospechosos.append({
                        "archivo": str(ruta_completa),
                        "alertas": heuristicas,
                    })
    except Exception as e:
        return {"exito": False, "error": f"Error al recorrer carpeta: {e}"}

    # Si hay Defender, ejecutar análisis general sobre la carpeta
    codigo_def, _ = ejecutar_defender_cli(carpeta)
    amenaza_defender = (codigo_def == 2)

    return {
        "exito": True,
        "carpeta": str(carpeta),
        "total_archivos_inspeccionados": total_archivos,
        "amenaza_detectada": amenaza_defender or len(archivos_sospechosos) > 0,
        "defender_alerta": amenaza_defender,
        "archivos_sospechosos": archivos_sospechosos,
        "resumen": (
            f"Escaneo completado en {carpeta.name}: {len(archivos_sospechosos)} archivos sospechosos encontrados entre {total_archivos} inspeccionados."
            if archivos_sospechosos or amenaza_defender
            else f"Carpeta limpia. Se inspeccionaron {total_archivos} archivos en {carpeta.name} sin incidentes."
        ),
    }


def escanear_secretos(ruta_str: str) -> dict[str, Any]:
    """Busca API keys, tokens de acceso o llaves privadas expuestas en código o texto."""
    ruta = Path(ruta_str).resolve()
    if not ruta.exists():
        return {"exito": False, "error": f"La ruta especificada no existe: {ruta}"}

    hallazgos: list[dict[str, Any]] = []

    archivos_a_revisar = [ruta] if ruta.is_file() else [
        p for p in ruta.rglob("*")
        if p.is_file() and not any(part.startswith((".", "node_modules", "venv", ".venv")) for part in p.parts)
    ]

    for archivo in archivos_a_revisar[:200]:  # Limitar para evitar saturar memoria
        try:
            lineas = archivo.read_text(encoding="utf-8", errors="ignore").splitlines()
            for num_linea, linea in enumerate(lineas, 1):
                if len(linea) > 1000:
                    continue  # Saltar minificados
                for tipo_secreto, patron in PATRONES_SECRETOS.items():
                    m = patron.search(linea)
                    if m:
                        valor = m.group(0)
                        enmascarado = valor[:4] + "..." + valor[-4:] if len(valor) > 8 else "***"
                        hallazgos.append({
                            "archivo": str(archivo),
                            "linea": num_linea,
                            "tipo": tipo_secreto,
                            "muestra": enmascarado,
                        })
        except Exception:
            continue

    return {
        "exito": True,
        "total_secretos_encontrados": len(hallazgos),
        "hallazgos": hallazgos,
        "resumen": (
            f"¡ATENCIÓN! Se detectaron {len(hallazgos)} posibles secretos/credenciales expuestos en los archivos inspeccionados."
            if hallazgos
            else "Auditoría de secretos concluida: no se encontraron API keys ni credenciales expuestas."
        ),
    }


def auditar_dependencias(ruta_str: str) -> dict[str, Any]:
    """Audita dependencias de Python (requirements.txt) o Node (package.json)."""
    ruta = Path(ruta_str).resolve()
    if ruta.is_dir():
        req = ruta / "requirements.txt"
        pkg = ruta / "package.json"
    else:
        req = ruta if ruta.name == "requirements.txt" else None
        pkg = ruta if ruta.name == "package.json" else None

    resultados: list[str] = []

    if req and req.exists():
        # Intentar ejecutar pip-audit si está disponible en el entorno
        try:
            res = subprocess.run(
                ["pip-audit", "-r", str(req)],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=45,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            resultados.append(f"pip-audit ({req.name}):\n" + (res.stdout or "Sin salida."))
        except FileNotFoundError:
            resultados.append(f"Archivo {req.name} encontrado. pip-audit no está instalado en PATH para análisis automático de CVEs.")
        except Exception as e:
            resultados.append(f"Error al auditar {req.name}: {e}")

    if pkg and pkg.exists():
        try:
            res = subprocess.run(
                ["npm", "audit", "--prefix", str(pkg.parent)],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=45,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            resultados.append(f"npm audit ({pkg.name}):\n" + (res.stdout or "Sin salida."))
        except FileNotFoundError:
            resultados.append(f"Archivo {pkg.name} encontrado. npm no está disponible en PATH.")
        except Exception as e:
            resultados.append(f"Error al auditar {pkg.name}: {e}")

    if not resultados:
        return {
            "exito": False,
            "error": "No se encontró requirements.txt ni package.json en la ruta especificada.",
        }

    return {
        "exito": True,
        "salida": "\n\n".join(resultados),
        "resumen": "Auditoría de dependencias finalizada.",
    }


def inspeccionar_sistema() -> dict[str, Any]:
    """Inspecciona puertos abiertos, conexiones salientes y procesos para detectar actividad anómala."""
    conexiones_sospechosas: list[dict[str, Any]] = []
    puertos_escuchando: list[int] = []

    try:
        salida = subprocess.check_output(
            ["netstat", "-ano"],
            text=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        lineas = salida.splitlines()
        for linea in lineas:
            linea_limpia = linea.strip()
            if "LISTENING" in linea_limpia or "ESTABLISHED" in linea_limpia:
                partes = linea_limpia.split()
                if len(partes) >= 4:
                    proto = partes[0]
                    local = partes[1]
                    remota = partes[2]
                    estado = partes[3] if len(partes) > 3 else ""
                    pid = partes[4] if len(partes) > 4 else ""

                    if "LISTENING" in estado:
                        if ":" in local:
                            try:
                                puerto = int(local.split(":")[-1])
                                if puerto not in puertos_escuchando:
                                    puertos_escuchando.append(puerto)
                            except ValueError:
                                pass
                    elif "ESTABLISHED" in estado and not remota.startswith(("127.0.0.1", "[::1]", "0.0.0.0")):
                        # Conexión externa establecida
                        conexiones_sospechosas.append({
                            "proto": proto,
                            "local": local,
                            "remota": remota,
                            "pid": pid,
                        })
    except Exception as e:
        return {"exito": False, "error": f"Fallo al inspeccionar conexiones: {e}"}

    return {
        "exito": True,
        "total_puertos_escuchando": len(puertos_escuchando),
        "puertos_escuchando": sorted(puertos_escuchando)[:30],
        "conexiones_activas_remotas": len(conexiones_sospechosas),
        "muestra_conexiones": conexiones_sospechosas[:15],
        "resumen": (
            f"Inspección de red: {len(puertos_escuchando)} puertos locales en escucha y {len(conexiones_sospechosas)} conexiones remotas activas."
        ),
    }


def defensa_activa(tipo_defensa: str, objetivo: str) -> dict[str, Any]:
    """Ejecuta contramedidas activas exclusivamente defensivas:
    - bloquear_ip: Regla de bloqueo en Windows Defender Firewall para neutralizar un atacante.
    - terminar_proceso: Finalización forzosa de un proceso hostil o malware en ejecución.
    - aislar_red: Desconexión de adaptadores de red ante amenaza crítica de propagación.
    
    Cualquier intento de ataque ofensivo contra objetivos externos es rechazado de acuerdo
    a la regla obligatoria de no agresión.
    """
    tipo = (tipo_defensa or "").strip().lower()
    objetivo_limpio = (objetivo or "").strip()

    if tipo == "bloquear_ip":
        try:
            ipaddress.ip_address(objetivo_limpio)
        except ValueError:
            return {
                "exito": False,
                "error": f"Dirección IP no válida para regla de bloqueo: '{objetivo_limpio}'",
            }

        nombre_regla_in = f"Atenea-Defensa-Block-{objetivo_limpio}-IN"
        nombre_regla_out = f"Atenea-Defensa-Block-{objetivo_limpio}-OUT"

        cmd_in = [
            "netsh", "advfirewall", "firewall", "add", "rule",
            f"name={nombre_regla_in}", "dir=in", "action=block", f"remoteip={objetivo_limpio}",
        ]
        cmd_out = [
            "netsh", "advfirewall", "firewall", "add", "rule",
            f"name={nombre_regla_out}", "dir=out", "action=block", f"remoteip={objetivo_limpio}",
        ]

        try:
            res_in = subprocess.run(cmd_in, capture_output=True, text=True, timeout=15)
            res_out = subprocess.run(cmd_out, capture_output=True, text=True, timeout=15)
            if res_in.returncode == 0 and res_out.returncode == 0:
                return {
                    "exito": True,
                    "accion": "bloquear_ip",
                    "ip": objetivo_limpio,
                    "resumen": f"Defensa activa: IP {objetivo_limpio} bloqueada exitosamente en el Firewall de Windows (tráfico entrante y saliente neutralizado).",
                }
            return {
                "exito": False,
                "error": f"Fallo al aplicar regla en firewall: {res_in.stderr or res_in.stdout or res_out.stderr}",
            }
        except Exception as e:
            return {"exito": False, "error": f"Error ejecutando netsh: {e}"}

    elif tipo == "terminar_proceso":
        if objetivo_limpio.isdigit():
            cmd = ["taskkill", "/F", "/PID", objetivo_limpio]
        else:
            if not re.match(r"^[a-zA-Z0-9_\-\.]+\.exe$", objetivo_limpio, re.IGNORECASE):
                return {
                    "exito": False,
                    "error": f"Identificador de proceso no válido: '{objetivo_limpio}'",
                }
            cmd = ["taskkill", "/F", "/IM", objetivo_limpio]

        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
            if res.returncode == 0:
                return {
                    "exito": True,
                    "accion": "terminar_proceso",
                    "objetivo": objetivo_limpio,
                    "resumen": f"Defensa activa: Proceso hostil {objetivo_limpio} finalizado de inmediato.",
                }
            return {
                "exito": False,
                "error": f"Fallo al terminar proceso {objetivo_limpio}: {res.stderr or res.stdout}",
            }
        except Exception as e:
            return {"exito": False, "error": f"Error ejecutando taskkill: {e}"}

    elif tipo == "aislar_red":
        return {
            "exito": False,
            "error": "El aislamiento completo de red requiere confirmación explícita de Israel por seguridad.",
        }

    else:
        return {
            "exito": False,
            "error": f"Tipo de defensa activa '{tipo}' no soportada o rechazada. Solo se permiten contramedidas defensivas locales (bloquear_ip, terminar_proceso).",
        }


def escanear_seguridad(parametros: Any, permisos: Any) -> str:
    """Punto de entrada de la skill de seguridad y antivirus para Atenea."""
    del permisos
    accion = getattr(parametros, "accion", "escanear_archivo")
    objetivo = getattr(parametros, "objetivo", "")
    tipo_defensa = getattr(parametros, "tipo_defensa", "")

    if accion == "escanear_archivo":
        res = escanear_archivo(objetivo)
        return str(res.get("resumen") or res.get("error"))

    elif accion == "escanear_carpeta":
        res = escanear_carpeta(objetivo)
        return str(res.get("resumen") or res.get("error"))

    elif accion == "escanear_secretos":
        res = escanear_secretos(objetivo)
        return str(res.get("resumen") or res.get("error"))

    elif accion == "auditar_dependencias":
        res = auditar_dependencias(objetivo)
        return str(res.get("resumen") or res.get("error"))

    elif accion == "inspeccionar_sistema":
        res = inspeccionar_sistema()
        return str(res.get("resumen") or res.get("error"))

    elif accion == "defensa_activa":
        res = defensa_activa(tipo_defensa, objetivo)
        return str(res.get("resumen") or res.get("error"))

    return f"Acción de seguridad desconocida: {accion}"
