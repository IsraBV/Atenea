from pathlib import Path
import pytest
from pydantic import ValidationError

from brain.rules import CerebroReglas
from core.schemas import ParamConvertirDocumentos, validar
from skills.converter import (
    convertir_archivo,
    convertir_documentos,
    convertir_lote,
    convertir_texto_a_pdf,
)


def test_schema_convertir_documentos():
    param = validar(
        "convertir_documentos",
        {"accion": "archivo", "origen": "C:\\docs\\ensayo.docx"},
    )
    assert isinstance(param, ParamConvertirDocumentos)
    assert param.accion == "archivo"
    assert param.origen == "C:\\docs\\ensayo.docx"
    assert param.extension == "docx"

    # Rechazo de campos no autorizados
    with pytest.raises(ValidationError):
        validar("convertir_documentos", {"origen": "test.docx", "campo_invalido": True})


def test_convertir_markdown_a_pdf(tmp_path: Path):
    md_file = tmp_path / "apuntes.md"
    md_file.write_text(
        "# Apuntes de IA\n\nEste es un documento de prueba **formateado** con listas:\n- Punto 1\n- Punto 2\n",
        encoding="utf-8",
    )
    pdf_salida = tmp_path / "apuntes.pdf"

    exito, msg = convertir_texto_a_pdf(md_file, pdf_salida)
    assert exito is True
    assert pdf_salida.exists()
    assert pdf_salida.stat().st_size > 0
    # Comprobar cabecera mágica de PDF
    assert pdf_salida.read_bytes().startswith(b"%PDF-")


def test_convertir_texto_plano_a_pdf(tmp_path: Path):
    txt_file = tmp_path / "notas.txt"
    txt_file.write_text("Línea 1 de texto simple.\nLínea 2 con caracteres especiales: áéíóú ñ.\n", encoding="utf-8")
    pdf_salida = tmp_path / "notas.pdf"

    exito, msg = convertir_texto_a_pdf(txt_file, pdf_salida)
    assert exito is True
    assert pdf_salida.exists()
    assert pdf_salida.read_bytes().startswith(b"%PDF-")


def test_convertir_lote_documentos(tmp_path: Path):
    carpeta = tmp_path / "mis_documentos"
    carpeta.mkdir()
    (carpeta / "doc1.md").write_text("# Doc 1", encoding="utf-8")
    (carpeta / "doc2.md").write_text("# Doc 2", encoding="utf-8")

    res = convertir_lote(str(carpeta), extension_filtro="md")
    assert res["exito"] is True
    assert res["total_convertidos"] == 2
    assert (carpeta / "doc1.pdf").exists()
    assert (carpeta / "doc2.pdf").exists()


def test_convertir_archivo_inexistente(tmp_path: Path):
    res = convertir_archivo(str(tmp_path / "fantasma.docx"))
    assert res["exito"] is False
    assert "no existe" in res["error"]


def test_rules_interpreta_conversion_documentos():
    cerebro = CerebroReglas()

    # Conversión individual
    p1 = cerebro.interpretar("convierte este documento a pdf 'C:\\docs\\tarea.docx'")
    assert p1.accion == "convertir_documentos"
    assert p1.parametros["accion"] == "archivo"
    assert "tarea.docx" in p1.parametros["origen"]

    # Conversión por lotes
    p2 = cerebro.interpretar("convierte varios archivos de docs a pdf en C:\\Users\\ifgom\\Documents")
    assert p2.accion == "convertir_documentos"
    assert p2.parametros["accion"] == "lote"
    assert "Documents" in p2.parametros["origen"]


def test_rules_interpreta_consulta_skills_atenea():
    cerebro = CerebroReglas()
    p1 = cerebro.interpretar("Atenea que sabes hacer?")
    assert p1.accion == "conversacion"
    assert "respuesta_directa" in p1.parametros
    resp = p1.parametros["respuesta_directa"]
    assert "Antivirus" in resp or "antivirus" in resp
    assert "Conversión de Documentos" in resp or "PDF" in resp
    assert "Presencia Física" in resp or "esfera" in resp

    p2 = cerebro.interpretar("cuales son tus skills?")
    assert p2.accion == "conversacion"
    assert "respuesta_directa" in p2.parametros


def test_skill_convertir_documentos_entrypoint(tmp_path: Path):
    doc_md = tmp_path / "resumen.md"
    doc_md.write_text("# Resumen de Estudio", encoding="utf-8")

    param = ParamConvertirDocumentos(accion="archivo", origen=str(doc_md))
    salida = convertir_documentos(param, None)
    assert "Listo Israel" in salida
    assert (tmp_path / "resumen.pdf").exists()
