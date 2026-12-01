from __future__ import annotations

from pathlib import Path

from brain.rules import CerebroReglas
from core.permissions import Config, Permisos
from core.schemas import ParamCrearDocumento
from skills.files import crear_documento


def test_desambiguacion_formato_documentos() -> None:
    cerebro = CerebroReglas()

    # 1. Petición sin especificar formato: debe desambiguar
    p1 = cerebro.interpretar("ocupo que me hagas 2 documentos sobre la tarea")
    assert p1.accion == "desambiguar"
    assert "Word (.docx) o en LaTeX" in p1.parametros.get("pregunta", "")

    # 2. Respuesta eligiendo Word: genera acción crear_documento con 2 docs
    p2 = cerebro.interpretar("en word")
    assert p2.accion == "crear_documento"
    assert p2.parametros.get("tipo") == "word"
    assert len(p2.parametros.get("documentos", [])) == 2


def test_creacion_directa_especificando_formato() -> None:
    cerebro = CerebroReglas()

    # Directo Word
    p_word = cerebro.interpretar("hazme un documento en word sobre historia")
    assert p_word.accion == "crear_documento"
    assert p_word.parametros.get("tipo") == "word"

    # Directo PDF
    p_pdf = cerebro.interpretar("crea un documento en pdf sobre reporte")
    assert p_pdf.accion == "crear_documento"
    assert p_pdf.parametros.get("tipo") == "pdf"


def test_crear_multiples_documentos_fisicos(tmp_path: Path) -> None:
    permisos = Permisos(Config(carpeta_salida=tmp_path, carpetas=[tmp_path]))
    p_multi = ParamCrearDocumento(
        tipo="word",
        titulo="Tarea",
        documentos=[
            {"tipo": "word", "titulo": "Doc1", "contenido": "Texto 1"},
            {"tipo": "word", "titulo": "Doc2", "contenido": "Texto 2"},
        ],
    )
    res = crear_documento(p_multi, permisos)
    assert "Doc1.docx" in res
    assert "Doc2.docx" in res
    assert (tmp_path / "Doc1.docx").is_file()
    assert (tmp_path / "Doc2.docx").is_file()


def test_endpoint_chat_archivos_extraer_sin_limites(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient
    from api.local_server import crear_app

    token = "token-test"
    app = crear_app(token=token)
    client = TestClient(app)

    # Archivo de código o texto
    r1 = client.post(
        "/chat/archivos/extraer",
        files={"archivo": ("script.py", b"def suma(a, b):\n    return a + b\n", "text/plain")},
        headers={"X-Atenea-Token": token},
    )
    assert r1.status_code == 200
    assert r1.json()["nombre"] == "script.py"
    assert "def suma" in r1.json()["texto"]

    # Archivo de gran tamaño (> 2 MB) sin rechazo por 413
    grande = b"Texto largo de prueba..." * 100000
    r2 = client.post(
        "/chat/archivos/extraer",
        files={"file": ("grande.log", grande, "text/plain")},
        headers={"X-Atenea-Token": token},
    )
    assert r2.status_code == 200
    assert r2.json()["tamano"] == len(grande)

    # El análisis recibe el contenido; la UI debe mantenerlo fuera de la burbuja.
    r3 = client.post(
        "/chat/archivos/extraer",
        files={
            "archivo": (
                "game_scarlett_master.exe",
                b"MZ\x90\x00This program cannot run in DOS mode.",
                "application/octet-stream",
            )
        },
        headers={"X-Atenea-Token": token},
    )
    assert r3.status_code == 200
    assert r3.json()["texto"].startswith("MZ")
