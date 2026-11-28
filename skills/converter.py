"""Skill de Conversión Local de Documentos por Lotes para Atenea.
Inspirado en el principio de privacidad local de VERT (https://github.com/VERT-sh/VERT).

Capacidades:
1. Conversión de DOCX y DOC a PDF usando automatización headless nativa de Microsoft Word.
2. Conversión de Markdown (.md) y Texto Plano (.txt) a PDF estructurado y estilizado usando PySide6.
3. Conversión por lotes (procesa carpetas enteras convirtiendo múltiples documentos a PDF).
4. Ejecución 100% local sin subir archivos a la nube ni servidores externos.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from PySide6.QtGui import QFont, QPageSize, QPdfWriter, QTextDocument
from PySide6.QtWidgets import QApplication


def convertir_docx_a_pdf_word(origen: Path, destino: Path) -> tuple[bool, str]:
    """Convierte un archivo .docx o .doc a .pdf usando Microsoft Word en modo headless."""
    # Script PowerShell seguro que abre Word invisiblemente, guarda como PDF (formato 17) y cierra
    ps_script = f"""
$ErrorActionPreference = 'Stop'
$word = $null
try {{
    $word = New-Object -ComObject Word.Application
    $word.Visible = $false
    $word.DisplayAlerts = 'wdAlertsNone'
    $doc = $word.Documents.Open('{str(origen)}')
    $doc.SaveAs([ref] '{str(destino)}', [ref] 17)
    $doc.Close()
    Write-Output "OK"
}} catch {{
    Write-Error $_.Exception.Message
    exit 1
}} finally {{
    if ($word -ne $null) {{
        $word.Quit()
        [System.Runtime.Interopservices.Marshal]::ReleaseComObject($word) | Out-Null
    }}
}}
"""
    try:
        res = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode == 0 and destino.exists():
            return (True, f"Documento convertido exitosamente a PDF: {destino.name}")
        return (False, f"Fallo al convertir con Word COM: {res.stderr or res.stdout}")
    except subprocess.TimeoutExpired:
        return (False, "Tiempo de espera agotado al invocar Word para la conversión.")
    except Exception as e:
        return (False, f"Error al ejecutar automatización de Word: {e}")


def convertir_texto_a_pdf(origen: Path, destino: Path) -> tuple[bool, str]:
    """Convierte archivos Markdown o texto plano a PDF maquetado con PySide6."""
    try:
        app = QApplication.instance() or QApplication(sys.argv)
        contenido = origen.read_text(encoding="utf-8", errors="ignore")
        doc = QTextDocument()
        doc.setDefaultFont(QFont("Segoe UI", 10))

        if origen.suffix.lower() == ".md":
            doc.setMarkdown(contenido)
        else:
            doc.setPlainText(contenido)

        writer = QPdfWriter(str(destino))
        writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        doc.print_(writer)

        if destino.exists():
            return (True, f"Archivo de texto/markdown convertido exitosamente a PDF: {destino.name}")
        return (False, "No se generó el archivo de destino.")
    except Exception as e:
        return (False, f"Error al generar PDF desde texto: {e}")


def convertir_archivo(ruta_origen_str: str, ruta_destino_str: str = "") -> dict[str, Any]:
    """Convierte un archivo individual a PDF u otro formato según su tipo."""
    origen = Path(ruta_origen_str).resolve()
    if not origen.is_file():
        return {
            "exito": False,
            "error": f"El archivo de origen no existe: {origen}",
        }

    destino = (
        Path(ruta_destino_str).resolve()
        if ruta_destino_str
        else origen.with_suffix(".pdf")
    )

    sufijo = origen.suffix.lower()
    if sufijo in (".docx", ".doc"):
        exito, msg = convertir_docx_a_pdf_word(origen, destino)
    elif sufijo in (".txt", ".md", ".log"):
        exito, msg = convertir_texto_a_pdf(origen, destino)
    else:
        return {
            "exito": False,
            "error": f"Formato no soportado para conversión directa: '{sufijo}'. Formatos soportados: .docx, .doc, .md, .txt.",
        }

    return {
        "exito": exito,
        "origen": str(origen),
        "destino": str(destino) if exito else "",
        "mensaje": msg,
    }


def convertir_lote(carpeta_str: str, extension_filtro: str = "docx") -> dict[str, Any]:
    """Convierte todos los documentos de una carpeta con la extensión dada a PDF."""
    carpeta = Path(carpeta_str).resolve()
    if not carpeta.is_dir():
        return {
            "exito": False,
            "error": f"La carpeta especificada no existe: {carpeta}",
        }

    ext = extension_filtro.lower().lstrip(".")
    archivos = list(carpeta.glob(f"*.{ext}"))
    if not archivos:
        return {
            "exito": False,
            "error": f"No se encontraron archivos .{ext} en {carpeta.name}.",
        }

    convertidos: list[str] = []
    fallos: list[dict[str, str]] = []

    for archivo in archivos:
        salida_pdf = archivo.with_suffix(".pdf")
        res = convertir_archivo(str(archivo), str(salida_pdf))
        if res["exito"]:
            convertidos.append(archivo.name)
        else:
            fallos.append({"archivo": archivo.name, "error": res.get("mensaje", "")})

    return {
        "exito": len(convertidos) > 0,
        "carpeta": str(carpeta),
        "total_encontrados": len(archivos),
        "total_convertidos": len(convertidos),
        "convertidos": convertidos,
        "fallos": fallos,
        "resumen": (
            f"Conversión por lotes completada en {carpeta.name}: {len(convertidos)} de {len(archivos)} archivos convertidos a PDF."
        ),
    }


def convertir_documentos(parametros: Any, permisos: Any) -> str:
    """Punto de entrada de la skill de conversión de documentos para Atenea."""
    del permisos
    accion = getattr(parametros, "accion", "archivo")
    origen = getattr(parametros, "origen", "")
    destino = getattr(parametros, "destino", "")
    extension = getattr(parametros, "extension", "docx")

    if accion == "lote":
        res = convertir_lote(origen, extension)
        if res["exito"]:
            return str(res["resumen"])
        return str(res.get("error") or res.get("resumen"))
    else:
        res = convertir_archivo(origen, destino)
        if res["exito"]:
            return f"Listo Israel: {res['mensaje']} (Guardado en: {res['destino']})"
        return f"No se pudo completar la conversión: {res.get('error') or res.get('mensaje')}"
