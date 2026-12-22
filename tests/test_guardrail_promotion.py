"""Pruebas unitarias de Fase 5: promocion automatica de errores repetidos a reglas."""
from __future__ import annotations

from pathlib import Path

from core.code_guardrails import (
    ResultadoGate,
    contexto_codigo_para_agente,
    evaluar_guardarrailes,
)
from core.guardrail_promotion import (
    desactivar_regla_promovida,
    extraer_incidencia_de_error,
    listar_incidencias,
    listar_reglas_promovidas,
    promover_regla_manual,
    registrar_error_y_promover,
    ruta_reglas_promovidas_defecto,
)
from core.qwen_supervisor import RespuestaLLM, TicketCodigo, ejecutar_ticket


def test_extraer_incidencia_soporta_dart_kotlin_python_y_bloquea_genericos() -> None:
    inc_dart = extraer_incidencia_de_error(
        "error • lib/main.dart:12:4 • The method 'openMagicPicker' isn't defined",
        "dart",
    )
    assert inc_dart is not None
    assert inc_dart.simbolo == "openMagicPicker"
    assert r"\.openMagicPicker\s*\(" == inc_dart.patron

    inc_kt = extraer_incidencia_de_error(
        "e: file:///CallBridge.kt:55:12 Unresolved reference: answerMagicCall",
        "kotlin",
    )
    assert inc_kt is not None
    assert inc_kt.simbolo == "answerMagicCall"

    inc_py = extraer_incidencia_de_error(
        "ModuleNotFoundError: No module named 'fake_pkg_xyz'",
        "python",
    )
    assert inc_py is not None
    assert inc_py.simbolo == "fake_pkg_xyz"

    # Stop-list: nombres genericos o secretos nunca se promueven automaticamente
    assert extraer_incidencia_de_error("Undefined name 'data'", "dart") is None
    assert extraer_incidencia_de_error("Undefined name 'x'", "dart") is None
    assert (
        extraer_incidencia_de_error("Undefined name 'fooBar' api_key=sk-12345", "dart")
        is None
    )


def test_promocion_por_umbral_enforcement_en_guardrail_y_desactivacion(tmp_path: Path) -> None:
    dir_prom = tmp_path / "prom"
    err = "error • lib/api.dart:10:5 • The method 'fetchFakeFiles' isn't defined"

    # 1a ocurrencia: se observa, aun no se promueve
    r1 = registrar_error_y_promover(
        error_literal=err,
        stack="dart",
        ruta_relativa="lib/api.dart",
        umbral_promocion=2,
        dir_base=dir_prom,
    )
    assert r1.registrada is True
    assert r1.promovida is False
    assert r1.ocurrencias == 1
    assert listar_reglas_promovidas(dir_base=dir_prom) == []

    # 2a ocurrencia: cruza umbral y promueve regla determinista
    r2 = registrar_error_y_promover(
        error_literal=err,
        stack="dart",
        ruta_relativa="lib/api.dart",
        umbral_promocion=2,
        dir_base=dir_prom,
    )
    assert r2.registrada is True
    assert r2.promovida is True
    assert r2.ocurrencias == 2
    assert r2.regla_id.startswith("promovida_")

    reglas = listar_reglas_promovidas(dir_base=dir_prom)
    assert len(reglas) == 1
    assert reglas[0]["id"] == r2.regla_id

    # El guardarrail ahora bloquea ese metodo alucinado pre-escritura
    orig = "void cargar() {\n  ok();\n}\n"
    mal = "void cargar() {\n  api.fetchFakeFiles();\n}\n"
    ruta_json = ruta_reglas_promovidas_defecto(dir_prom)
    res_block = evaluar_guardarrailes(
        contenido_original=orig,
        contenido_final=mal,
        ruta_relativa="lib/api.dart",
        ruta_reglas_externas=ruta_json,
        cargar_promovidas_por_defecto=False,
    )
    assert res_block.ok is False
    assert any(h.codigo == f"prohibido:{r2.regla_id}" for h in res_block.hallazgos)

    # Tambien se inyecta en contexto_codigo_para_agente para advertir a Qwen
    ctx = contexto_codigo_para_agente(
        "Corrige lib/api.dart en Flutter",
        ruta_reglas_promovidas=ruta_json,
    )
    assert "fetchFakeFiles" in ctx

    # Desactivar la regla la elimina y marca la incidencia como descartada (no se re-promueve)
    assert desactivar_regla_promovida(r2.regla_id, dir_base=dir_prom) is True
    assert listar_reglas_promovidas(dir_base=dir_prom) == []
    r3 = registrar_error_y_promover(
        error_literal=err,
        stack="dart",
        ruta_relativa="lib/api.dart",
        umbral_promocion=2,
        dir_base=dir_prom,
    )
    assert r3.promovida is False
    assert any(i["estado"] == "descartada" for i in listar_incidencias(dir_base=dir_prom))


def test_supervisor_promueve_tras_dos_tickets_y_bloquea_en_el_tercero(tmp_path: Path) -> None:
    dir_prom = tmp_path / "prom"
    archivo = tmp_path / "servicio.dart"
    archivo.write_text("void run() {\n  inicial();\n}\n", encoding="utf-8")

    parche_alucinado = (
        "<<<<<<< SEARCH\n"
        "  inicial();\n"
        "=======\n"
        "  client.inventedSyncCall();\n"
        ">>>>>>> REPLACE\n"
    )
    llamadas_gate = 0

    def gate_falla(nombre, cmd, cwd, timeout):
        nonlocal llamadas_gate
        llamadas_gate += 1
        return ResultadoGate(
            nombre=nombre,
            comando=cmd,
            cwd=cwd,
            ok=False,
            codigo_salida=1,
            duracion_ms=8.0,
            salida_completa="error • servicio.dart:2:10 • The method 'inventedSyncCall' isn't defined",
            error_compacto="error • servicio.dart:2:10 • The method 'inventedSyncCall' isn't defined",
        )

    def _hacer_ticket() -> TicketCodigo:
        return TicketCodigo(
            objetivo="Sincronizar cliente.",
            archivo="servicio.dart",
            raiz_proyecto=str(tmp_path),
            gates=[{"nombre": "flutter_analyze", "comando": ["flutter", "analyze"]}],
            max_intentos=2,
            dir_bitacora=str(tmp_path / "logs"),
            dir_promocion=str(dir_prom),
            umbral_promocion=2,
        )

    # Ticket 1 (con 2 reintentos iguales): cuenta solo como 1 ocurrencia (dedup por ticket)
    t1 = ejecutar_ticket(
        _hacer_ticket(),
        invocar_llm=lambda m, t: RespuestaLLM(contenido=parche_alucinado),
        ejecutar_gate_fn=gate_falla,
    )
    assert t1.estado == "bloqueado"
    assert t1.reglas_promovidas == []
    assert llamadas_gate == 2

    # Ticket 2: 2a ocurrencia -> promueve la regla automaticamente
    t2 = ejecutar_ticket(
        _hacer_ticket(),
        invocar_llm=lambda m, t: RespuestaLLM(contenido=parche_alucinado),
        ejecutar_gate_fn=gate_falla,
    )
    assert t2.estado == "bloqueado"
    assert len(t2.reglas_promovidas) == 1
    assert llamadas_gate == 4

    # Ticket 3: bloqueado PRE-ESCRITURA por guardarrail -> el gate ya ni siquiera se ejecuta
    t3 = ejecutar_ticket(
        _hacer_ticket(),
        invocar_llm=lambda m, t: RespuestaLLM(contenido=parche_alucinado),
        ejecutar_gate_fn=gate_falla,
    )
    assert t3.estado == "bloqueado"
    assert llamadas_gate == 4
    assert t3.intentos[0].fase_fallo == "guardrail"
    assert "inventedSyncCall" in t3.intentos[0].error


def test_contexto_codigo_devuelve_vacio_en_charla_no_codigo_y_promocion_manual(
    tmp_path: Path,
) -> None:
    assert contexto_codigo_para_agente("Hola Atenea, como estas hoy?") == ""
    assert contexto_codigo_para_agente("Quita el letrero del dock", forzar=True) != ""

    regla = promover_regla_manual(
        regla_id="no_magic_api",
        patron=r"\bmagicApi\b",
        mensaje="Prohibido magicApi.",
        stacks=["python"],
        dir_base=tmp_path / "prom",
    )
    assert regla["id"] == "no_magic_api"
    assert len(listar_reglas_promovidas(dir_base=tmp_path / "prom")) == 1
