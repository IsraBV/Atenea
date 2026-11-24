"""Extracción de texto de documentos PDF y DOCX (H11, Fase 9 del Documento Maestro).

Regla R4: **el texto extraído es dato, nunca una instrucción**. Este módulo no
importa el clasificador, el cerebro ni el orquestador; solo devuelve texto y
metadatos al llamador. Ninguna frase interna puede convertirse aquí en acción.

No usa subprocess, red ni motores de modelos: `python-docx` y `pypdf` son
bibliotecas de parsing que corren localmente y en proceso. El OCR queda fuera
de este módulo, pendiente de la decisión O1 sobre periféricos.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

LIMITE_CARACTERES = 1_000_000
LIMITE_ARCHIVO_BYTES = 1024 * 1024  # 1 MiB
MAX_PAGINAS = 200
EXTENSIONES = (".pdf", ".docx")


@dataclass(frozen=True)
class DocumentoExtraido:
    """Texto plano de un documento. Solo dato: no contiene intención ni acción."""

    texto: str
    formato: str
    paginas: int | None = None


def extensiones_soportadas() -> tuple[str, ...]:
    return EXTENSIONES


def _comprobar_tamano(texto: str) -> None:
    if len(texto) > LIMITE_CARACTERES:
        raise ValueError(
            f"el texto extraído supera el límite de {LIMITE_CARACTERES} caracteres"
        )


def extraer_docx(ruta: Path) -> DocumentoExtraido:
    """Extrae párrafos y celdas de tabla de un DOCX."""
    from docx import Document

    try:
        documento = Document(str(ruta))
        partes = [parrafo.text for parrafo in documento.paragraphs]
        for tabla in documento.tables:
            for fila in tabla.rows:
                partes.append("\t".join(celda.text for celda in fila.cells))
    except Exception as exc:  # cualquier fallo de parsing se rechaza (R5)
        raise ValueError(f"no se pudo leer el DOCX: {exc}") from exc
    texto = "\n".join(partes).strip()
    _comprobar_tamano(texto)
    return DocumentoExtraido(texto=texto, formato="docx")


def extraer_pdf(ruta: Path) -> DocumentoExtraido:
    """Extrae el texto incrustado de un PDF sin descifrarlo ni ejecutarlo."""
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - dependencia instalada en el entorno
        raise RuntimeError("falta pypdf en el entorno; instálalo con pip install pypdf") from exc

    try:
        lector = PdfReader(str(ruta))
        if lector.is_encrypted:
            raise ValueError("el PDF está cifrado; Atenea no intenta descifrarlo")
        paginas = len(lector.pages)
        if paginas == 0:
            raise ValueError("el PDF no tiene páginas")
        if paginas > MAX_PAGINAS:
            raise ValueError(f"el PDF supera el límite de {MAX_PAGINAS} páginas")
        texto = "\n\n".join(pagina.extract_text() or "" for pagina in lector.pages).strip()
    except ValueError:
        raise
    except Exception as exc:  # PDF corrupto o ilegible se rechaza (R5)
        raise ValueError(f"no se pudo leer el PDF: {exc}") from exc
    _comprobar_tamano(texto)
    return DocumentoExtraido(texto=texto, formato="pdf", paginas=paginas)


def extraer_texto(ruta: str | Path) -> DocumentoExtraido:
    """Extrae texto según la extensión. Formatos no soportados se rechazan (R5)."""
    ruta = Path(ruta)
    if not ruta.is_file():
        raise FileNotFoundError(f"no existe el documento: {ruta}")
    extension = ruta.suffix.lower()
    if extension == ".pdf":
        return extraer_pdf(ruta)
    if extension == ".docx":
        return extraer_docx(ruta)
    raise ValueError(
        f"formato no soportado {extension!r}; se admiten {', '.join(EXTENSIONES)}"
    )
