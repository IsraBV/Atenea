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


def test_endpoint_chat_archivos_extraer_y_analizar_binario(
    monkeypatch,
) -> None:
    from fastapi.testclient import TestClient

    from api.local_server import crear_app
    from skills import ingenieria_inversa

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

    # Archivos de texto mayores que el límite del extractor de documentos
    # siguen permitidos mientras no excedan el límite del chat.
    grande = b"Texto largo de prueba..." * 100000
    r2 = client.post(
        "/chat/archivos/extraer",
        files={"file": ("grande.log", grande, "text/plain")},
        headers={"X-Atenea-Token": token},
    )
    assert r2.status_code == 200
    assert r2.json()["tamano"] == len(grande)

    muestra = b"MZ\x90\x00This program cannot run in DOS mode."
    observaciones: dict[str, object] = {}

    def analizar(ruta, *, escanear_defender):
        archivo = Path(ruta)
        observaciones["contenido"] = archivo.read_bytes()
        observaciones["escanear_defender"] = escanear_defender
        return {
            "exito": True,
            "nombre": archivo.name,
            "resumen": "Atenea · análisis estático: muestra.exe",
            "pe": {
                "es_pe": True,
                "arquitectura": "x64",
                "plataforma": "Windows",
                "entrypoint_rva": 4096,
                "secciones": [{"nombre": ".text"}],
                "imports": {"kernel32.dll": ["CreateFileW"]},
                "imports_sensibles": {},
                "firmado": False,
                "tls_callbacks_presentes": False,
                "debug": {"pdb": ""},
            },
            "indicadores": {},
        }

    def desensamblar(ruta, *, max_instrucciones):
        observaciones["limite_instrucciones"] = max_instrucciones
        return {
            "exito": True,
            "rva_inicio": 4096,
            "cantidad_instrucciones": 1,
            "instrucciones": [{
                "direccion": "0x140001000",
                "bytes": "90",
                "mnemonico": "nop",
                "operandos": "",
            }],
        }

    monkeypatch.setattr(ingenieria_inversa, "analizar_binario", analizar)
    monkeypatch.setattr(ingenieria_inversa, "desensamblar_pe", desensamblar)
    r3 = client.post(
        "/chat/archivos/extraer",
        files={
            "archivo": (
                "game_scarlett_master.exe",
                muestra,
                "application/octet-stream",
            )
        },
        headers={"X-Atenea-Token": token},
    )
    assert r3.status_code == 200
    resultado = r3.json()
    assert resultado["analisis_estatico"] is True
    assert "game_scarlett_master.exe" in resultado["texto"]
    assert "Desensamblado estático" in resultado["texto"]
    assert "nop" in resultado["texto"]
    assert "no se ejecutó" in resultado["texto"].lower()
    assert "MZ\x90" not in resultado["texto"]
    assert "This program cannot run in DOS mode" not in resultado["texto"]
    assert observaciones == {
        "contenido": muestra,
        "escanear_defender": False,
        "limite_instrucciones": 32,
    }


def test_endpoint_chat_archivo_rechaza_tamano_sobre_limite(monkeypatch) -> None:
    from fastapi.testclient import TestClient

    from api import local_server

    limite_prueba = 1024 * 1024
    monkeypatch.setattr(local_server, "MAX_ADJUNTO_CHAT_BYTES", limite_prueba)
    cliente = TestClient(local_server.crear_app(token="token-limite"))

    respuesta = cliente.post(
        "/chat/archivos/extraer",
        files={
            "archivo": (
                "muestra.exe",
                b"0" * (limite_prueba + 1),
                "application/octet-stream",
            )
        },
        headers={"X-Atenea-Token": "token-limite"},
    )

    assert respuesta.status_code == 413
    assert "supera el límite" in respuesta.json()["detail"]
