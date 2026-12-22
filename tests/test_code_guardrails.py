"""Pruebas unitarias para core.code_guardrails (Fase 1)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.code_guardrails import (
    ErrorGuardrail,
    ParcheBloque,
    aplicar_parches_texto,
    cargar_aprendizajes_filtrados,
    compactar_error_literal,
    evaluar_guardarrailes,
    extraer_parches,
    validar_alcance_archivo,
)


def test_validar_alcance_rechaza_traversal_y_sensibles(tmp_path: Path) -> None:
    (tmp_path / "lib").mkdir()
    ok_file = tmp_path / "lib" / "api.dart"
    ok_file.write_text("void main() {}\n", encoding="utf-8")

    resuelta, rel = validar_alcance_archivo("lib/api.dart", tmp_path, archivos_permitidos=["lib/api.dart"])
    assert resuelta == ok_file.resolve()
    assert rel == "lib/api.dart"

    with pytest.raises(ErrorGuardrail):
        validar_alcance_archivo("../fuera.py", tmp_path)

    with pytest.raises(ErrorGuardrail):
        validar_alcance_archivo(".env", tmp_path)

    with pytest.raises(ErrorGuardrail):
        validar_alcance_archivo("lib/api_token.dart", tmp_path)

    with pytest.raises(ErrorGuardrail):
        validar_alcance_archivo("lib/otro.dart", tmp_path, archivos_permitidos=["lib/api.dart"])


def test_extraer_parches_search_replace_y_think() -> None:
    salida = (
        "<think>Voy a cambiar solo la ruta.</think>\n"
        "<<<<<<< SEARCH\n"
        "final url = '/api/viejo';\n"
        "=======\n"
        "final url = '/api/descargar/1?token=abc';\n"
        ">>>>>>> REPLACE\n"
    )
    parches = extraer_parches(salida)
    assert len(parches) == 1
    assert parches[0].buscar == "final url = '/api/viejo';"
    assert parches[0].reemplazar == "final url = '/api/descargar/1?token=abc';"


def test_extraer_parches_json_fallback() -> None:
    salida = json.dumps({
        "parches": [
            {"buscar": "a = 1", "reemplazar": "a = 2"},
        ]
    })
    parches = extraer_parches(salida)
    assert parches == [ParcheBloque(buscar="a = 1", reemplazar="a = 2")]


def test_aplicar_parches_exige_unicidad_y_conserva_crlf() -> None:
    orig = "linea1\r\nrepetida\r\nrepetida\r\nfin\r\n"
    with pytest.raises(ErrorGuardrail, match="ambiguo"):
        aplicar_parches_texto(orig, [ParcheBloque(buscar="repetida", reemplazar="nueva")])

    with pytest.raises(ErrorGuardrail, match="no existe literalmente"):
        aplicar_parches_texto(orig, [ParcheBloque(buscar="inexistente", reemplazar="x")])

    res = aplicar_parches_texto(
        orig,
        [ParcheBloque(buscar="linea1\nrepetida", reemplazar="linea1\ncambiada")],
    )
    assert res == "linea1\r\ncambiada\r\nrepetida\r\nfin\r\n"


def test_guardrail_pubspec_permite_quitar_una_linea_pero_bloquea_reescritura() -> None:
    pubspec_orig = (
        "name: atenea_desklink\n"
        'description: "App DeskLink"\n'
        "publish_to: 'none'\n"
        "version: 1.0.0+1\n"
        "# comentario 1\n"
        "# comentario 2\n"
        "# comentario 3\n"
        "# comentario 4\n"
        "# comentario 5\n"
        "# comentario 6\n"
        "environment:\n"
        "  sdk: ^3.14.3\n"
        "dependencies:\n"
        "  http: ^1.7.0\n"
        "  permission_handler: ^13.1.1\n"
    )
    # Quitar solo 1 dependencia -> OK
    pubspec_ok = pubspec_orig.replace("  permission_handler: ^13.1.1\n", "")
    res_ok = evaluar_guardarrailes(
        contenido_original=pubspec_orig,
        contenido_final=pubspec_ok,
        ruta_relativa="pubspec.yaml",
        max_lineas_cambiadas=5,
    )
    assert res_ok.ok, res_ok.hallazgos
    assert res_ok.lineas_eliminadas == 1

    # Reescribir name/sdk y borrar comentarios -> BLOQUEADO
    pubspec_roto = (
        "name: atenea\n"
        "version: 1.0.0+1\n"
        "environment:\n"
        "  sdk: ^3.7.2\n"
        "dependencies:\n"
        "  http: ^1.7.0\n"
    )
    res_mal = evaluar_guardarrailes(
        contenido_original=pubspec_orig,
        contenido_final=pubspec_roto,
        ruta_relativa="pubspec.yaml",
        max_lineas_cambiadas=5,
    )
    assert not res_mal.ok
    codigos = {h.codigo for h in res_mal.hallazgos}
    assert "pubspec_clave_protegida" in codigos
    assert "pubspec_comentarios_borrados" in codigos
    assert "diff_excede_lineas" in codigos


def test_guardrail_dart_detecta_alucinaciones_y_permite_acentos_en_strings() -> None:
    orig = (
        "class Api {\n"
        "  // Comentario viejo con sessionId que no debe causar falso positivo\n"
        "  Future<void> cargar() async {\n"
        "    final titulo = 'Inicio';\n"
        "  }\n"
        "}\n"
    )
    # Caso valido: acento SOLO dentro de string UI
    final_ok = orig.replace("final titulo = 'Inicio';", "final titulo = 'Conexión lista';")
    res_ok = evaluar_guardarrailes(
        contenido_original=orig,
        contenido_final=final_ok,
        ruta_relativa="lib/desklink_api.dart",
        etiquetas_contrato=["desklink"],
    )
    assert res_ok.ok, res_ok.hallazgos

    # Caso invalido: identificador con acento + FilePicker.platform + sessionId + return en finally
    final_mal = orig.replace(
        "    final titulo = 'Inicio';",
        "    final _puenteAcción = FilePicker.platform.pickFiles();\n"
        "    final s = json['archivos'] ?? sessionId;\n"
        "    try {} finally { return; }",
    )
    res_mal = evaluar_guardarrailes(
        contenido_original=orig,
        contenido_final=final_mal,
        ruta_relativa="lib/desklink_api.dart",
        etiquetas_contrato=["desklink"],
    )
    assert not res_mal.ok
    codigos = {h.codigo for h in res_mal.hallazgos}
    assert "dart_identificador_no_ascii" in codigos
    assert "prohibido:dart_file_picker_platform" in codigos
    assert "prohibido:desklink_session_id" in codigos
    assert "prohibido:desklink_json_archivos" in codigos
    assert "dart_return_en_finally" in codigos


def test_guardrail_kotlin_detecta_apis_alucinadas_y_firma_protegida() -> None:
    orig = (
        "class CallBridgePlugin {\n"
        "  companion object {\n"
        "    fun register(activity: Activity, engine: FlutterEngine) {}\n"
        "  }\n"
        "  fun colgar() {\n"
        "    telecom.endCall()\n"
        "  }\n"
        "}\n"
    )
    final_mal = (
        "class CallBridgePlugin : FlutterPlugin {\n"
        "  fun colgar() {\n"
        "    telecom.rejectRingingCall()\n"
        "    val m = mapOf(\"estado\" -> Call.STATE_IDLE)\n"
        "    val v = R.layout.layout_call_dock\n"
        "  }\n"
        "}\n"
    )
    res = evaluar_guardarrailes(
        contenido_original=orig,
        contenido_final=final_mal,
        ruta_relativa="android/app/src/main/kotlin/com/atenea/CallBridge.kt",
        etiquetas_contrato=["desklink"],
        firmas_protegidas=["fun register(activity: Activity, engine: FlutterEngine)"],
    )
    assert not res.ok
    codigos = {h.codigo for h in res.hallazgos}
    assert "firma_protegida_rota" in codigos
    assert "prohibido:kotlin_reject_ringing_call" in codigos
    assert "prohibido:kotlin_mapof_arrow_syntax" in codigos
    assert "prohibido:kotlin_telecom_call_state" in codigos
    assert "prohibido:kotlin_r_resources_invented" in codigos


def test_guardrail_python_sintaxis_y_reglas_externas(tmp_path: Path) -> None:
    reglas_file = tmp_path / "reglas.json"
    reglas_file.write_text(
        json.dumps([
            {
                "id": "no_eval",
                "patron": r"\beval\s*\(",
                "mensaje": "Prohibido eval().",
                "stacks": ["python"],
            }
        ]),
        encoding="utf-8",
    )
    orig = "def suma(a: int, b: int) -> int:\n    return a + b\n"
    mal_eval = "def suma(a: int, b: int) -> int:\n    return eval('a + b')\n"
    res_eval = evaluar_guardarrailes(
        contenido_original=orig,
        contenido_final=mal_eval,
        ruta_relativa="calc.py",
        ruta_reglas_externas=reglas_file,
    )
    assert not res_eval.ok
    assert any(h.codigo == "prohibido:no_eval" for h in res_eval.hallazgos)

    mal_syn = "def suma(a: int, b: int) -> int:\n    return (a + b\n"
    res_syn = evaluar_guardarrailes(
        contenido_original=orig,
        contenido_final=mal_syn,
        ruta_relativa="calc.py",
    )
    assert not res_syn.ok
    assert any(h.codigo == "python_syntax_error" for h in res_syn.hallazgos)


def test_cargar_aprendizajes_filtrados_y_compactar_error() -> None:
    doc = Path(__file__).resolve().parent.parent / "docs" / "FLUTTER_APP_APRENDIZAJES.md"
    if doc.is_file():
        filtrado = cargar_aprendizajes_filtrados(
            [doc],
            stack="kotlin",
            ruta_relativa="CallBridge.kt",
            max_chars=1800,
        )
        assert filtrado
        assert len(filtrado) <= 1850
        assert "endCall" in filtrado or "CallBridgePlugin" in filtrado

    ruido = "\n".join([f"Downloading artifact {i}..." for i in range(120)])
    ruido += "\n\x1b[31merror: lib/main.dart:12:5 • Undefined name 'foo'.\x1b[0m\n"
    compacto = compactar_error_literal(ruido, max_chars=400)
    assert "Undefined name 'foo'" in compacto
    assert "\x1b[" not in compacto
    assert len(compacto) <= 450
