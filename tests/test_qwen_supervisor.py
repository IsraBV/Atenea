"""Pruebas unitarias para core.qwen_supervisor y CLI scripts/qwen_code_ticket.py."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from core.code_guardrails import ErrorGuardrail, ResultadoGate
from core.qwen_supervisor import (
    RespuestaLLM,
    TicketCodigo,
    _normalizar_gates,
    ejecutar_ticket,
    llamar_qwen_local,
)


def _gate_ok(nombre: str, cmd: list[str], cwd: str, timeout: int) -> ResultadoGate:
    return ResultadoGate(
        nombre=nombre,
        comando=cmd,
        cwd=cwd,
        ok=True,
        codigo_salida=0,
        duracion_ms=12.0,
        salida_completa="OK",
        error_compacto="",
    )


def test_supervisor_parche_verde_en_primer_intento(tmp_path: Path) -> None:
    archivo = tmp_path / "calc.py"
    archivo.write_text("def doble(x: int) -> int:\n    return x * 1\n", encoding="utf-8")

    def fake_llm(mensajes, ticket):
        return RespuestaLLM(
            contenido=(
                "<<<<<<< SEARCH\n"
                "    return x * 1\n"
                "=======\n"
                "    return x * 2\n"
                ">>>>>>> REPLACE\n"
            ),
            tokens=25,
            tokens_por_segundo=50.0,
            duracion_ms=500.0,
        )

    ticket = TicketCodigo(
        objetivo="Corregir doble(x) para multiplicar por 2.",
        archivo="calc.py",
        raiz_proyecto=str(tmp_path),
        gates=[{"nombre": "check", "comando": ["echo", "ok"]}],
        dir_bitacora=str(tmp_path / "logs"),
    )
    res = ejecutar_ticket(ticket, invocar_llm=fake_llm, ejecutar_gate_fn=_gate_ok)
    assert res.ok is True
    assert res.estado == "verde"
    assert res.intentos_usados == 1
    assert res.rollback_aplicado is False
    assert "return x * 2" in archivo.read_text(encoding="utf-8")
    assert (Path(res.dir_reporte) / "reporte.json").is_file()
    assert (Path(res.dir_reporte) / "backup_original").is_file()


def test_supervisor_autocorrige_alucinacion_detectada_por_guardrail(tmp_path: Path) -> None:
    archivo = tmp_path / "desklink_api.dart"
    orig = "String url(String id, String token) {\n  return '/api/viejo/$id';\n}\n"
    archivo.write_text(orig, encoding="utf-8")

    llamadas_gate = 0
    prompts_recibidos: list[list[dict[str, str]]] = []

    def fake_llm(mensajes, ticket):
        prompts_recibidos.append(mensajes)
        if len(prompts_recibidos) == 1:
            return RespuestaLLM(
                contenido=(
                    "<<<<<<< SEARCH\n"
                    "  return '/api/viejo/$id';\n"
                    "=======\n"
                    "  return '/api/archivos/descargar/$id?sessionId=$token';\n"
                    ">>>>>>> REPLACE\n"
                )
            )
        return RespuestaLLM(
            contenido=(
                "<<<<<<< SEARCH\n"
                "  return '/api/viejo/$id';\n"
                "=======\n"
                "  return '/api/descargar/$id?token=$token';\n"
                ">>>>>>> REPLACE\n"
            )
        )

    def fake_gate(nombre, cmd, cwd, timeout):
        nonlocal llamadas_gate
        llamadas_gate += 1
        return _gate_ok(nombre, cmd, cwd, timeout)

    ticket = TicketCodigo(
        objetivo="Usar la ruta real /api/descargar/{id}?token=.",
        archivo="desklink_api.dart",
        raiz_proyecto=str(tmp_path),
        etiquetas_contrato=["desklink"],
        gates=[{"nombre": "flutter_analyze", "comando": ["flutter", "analyze"]}],
        max_intentos=3,
        dir_bitacora=str(tmp_path / "logs"),
    )
    res = ejecutar_ticket(ticket, invocar_llm=fake_llm, ejecutar_gate_fn=fake_gate)
    assert res.ok is True
    assert res.estado == "verde"
    assert res.intentos_usados == 2
    # El intento 1 fue bloqueado pre-escritura: el gate solo corrio en intento 2
    assert llamadas_gate == 1
    assert "sessionId" in prompts_recibidos[1][-1]["content"]
    assert res.aprendizaje_sugerido != ""
    assert "/api/descargar/$id?token=$token" in archivo.read_text(encoding="utf-8")


def test_supervisor_reintenta_con_error_literal_de_gate_y_revierte_entre_intentos(
    tmp_path: Path,
) -> None:
    archivo = tmp_path / "mod.py"
    orig = "def valor() -> int:\n    return 1\n"
    archivo.write_text(orig, encoding="utf-8")

    intento_llm = 0
    estado_disco_al_pedir_intento_2 = ""
    prompt_intento_2 = ""

    def fake_llm(mensajes, ticket):
        nonlocal intento_llm, estado_disco_al_pedir_intento_2, prompt_intento_2
        intento_llm += 1
        if intento_llm == 1:
            return RespuestaLLM(
                contenido=(
                    "<<<<<<< SEARCH\n"
                    "    return 1\n"
                    "=======\n"
                    "    return 99\n"
                    ">>>>>>> REPLACE\n"
                )
            )
        estado_disco_al_pedir_intento_2 = archivo.read_text(encoding="utf-8")
        prompt_intento_2 = mensajes[-1]["content"]
        return RespuestaLLM(
            contenido=(
                "<<<<<<< SEARCH\n"
                "    return 1\n"
                "=======\n"
                "    return 42\n"
                ">>>>>>> REPLACE\n"
            )
        )

    def fake_gate(nombre, cmd, cwd, timeout):
        texto = archivo.read_text(encoding="utf-8")
        if "return 42" in texto:
            return _gate_ok(nombre, cmd, cwd, timeout)
        return ResultadoGate(
            nombre=nombre,
            comando=cmd,
            cwd=cwd,
            ok=False,
            codigo_salida=1,
            duracion_ms=20.0,
            salida_completa="FAILED test_valor: AssertionError: assert 99 == 42",
            error_compacto="FAILED test_valor: AssertionError: assert 99 == 42",
        )

    ticket = TicketCodigo(
        objetivo="Hacer que valor() devuelva 42.",
        archivo="mod.py",
        raiz_proyecto=str(tmp_path),
        gates=[{"nombre": "pytest", "comando": ["pytest"]}],
        max_intentos=3,
        dir_bitacora=str(tmp_path / "logs"),
    )
    res = ejecutar_ticket(ticket, invocar_llm=fake_llm, ejecutar_gate_fn=fake_gate)
    assert res.ok is True
    assert res.estado == "verde"
    assert res.intentos_usados == 2
    assert estado_disco_al_pedir_intento_2 == orig
    assert "assert 99 == 42" in prompt_intento_2
    assert "return 42" in archivo.read_text(encoding="utf-8")


def test_supervisor_bloqueado_garantiza_rollback_byte_a_byte(tmp_path: Path) -> None:
    archivo = tmp_path / "seguro.py"
    orig_bytes = b"VALOR = 10\r\n"
    archivo.write_bytes(orig_bytes)

    def fake_llm(mensajes, ticket):
        return RespuestaLLM(
            contenido=(
                "<<<<<<< SEARCH\n"
                "VALOR = 10\n"
                "=======\n"
                "VALOR = 20\n"
                ">>>>>>> REPLACE\n"
            )
        )

    def gate_siempre_rojo(nombre, cmd, cwd, timeout):
        return ResultadoGate(
            nombre=nombre,
            comando=cmd,
            cwd=cwd,
            ok=False,
            codigo_salida=1,
            duracion_ms=10.0,
            salida_completa="FAILED: valor incorrecto",
            error_compacto="FAILED: valor incorrecto",
        )

    ticket = TicketCodigo(
        objetivo="Cambiar VALOR.",
        archivo="seguro.py",
        raiz_proyecto=str(tmp_path),
        gates=[{"nombre": "pytest", "comando": ["pytest"]}],
        max_intentos=2,
        dir_bitacora=str(tmp_path / "logs"),
    )
    res = ejecutar_ticket(ticket, invocar_llm=fake_llm, ejecutar_gate_fn=gate_siempre_rojo)
    assert res.ok is False
    assert res.estado == "bloqueado"
    assert res.rollback_aplicado is True
    assert res.intentos_usados == 2
    assert archivo.read_bytes() == orig_bytes


def test_supervisor_modo_crear_elimina_archivo_si_falla_gate(tmp_path: Path) -> None:
    destino = tmp_path / "nuevo.py"

    def fake_llm(mensajes, ticket):
        return RespuestaLLM(contenido="def hola() -> str:\n    return 'mal'\n")

    def gate_rojo(nombre, cmd, cwd, timeout):
        return ResultadoGate(
            nombre=nombre,
            comando=cmd,
            cwd=cwd,
            ok=False,
            codigo_salida=1,
            duracion_ms=5.0,
            salida_completa="AssertionError: expected 'hola'",
            error_compacto="AssertionError: expected 'hola'",
        )

    ticket = TicketCodigo(
        objetivo="Crear nuevo.py",
        archivo="nuevo.py",
        raiz_proyecto=str(tmp_path),
        modo="crear",
        gates=[{"nombre": "pytest", "comando": ["pytest"]}],
        max_intentos=2,
        dir_bitacora=str(tmp_path / "logs"),
    )
    res = ejecutar_ticket(ticket, invocar_llm=fake_llm, ejecutar_gate_fn=gate_rojo)
    assert res.ok is False
    assert res.estado == "bloqueado"
    assert not destino.exists()


def test_supervisor_dry_run_no_modifica_disco(tmp_path: Path) -> None:
    archivo = tmp_path / "app.py"
    orig = "X = 1\n"
    archivo.write_text(orig, encoding="utf-8")

    def fake_llm(mensajes, ticket):
        return RespuestaLLM(
            contenido="<<<<<<< SEARCH\nX = 1\n=======\nX = 2\n>>>>>>> REPLACE\n"
        )

    ticket = TicketCodigo(
        objetivo="Subir X a 2.",
        archivo="app.py",
        raiz_proyecto=str(tmp_path),
        dry_run=True,
        dir_bitacora=str(tmp_path / "logs"),
    )
    res = ejecutar_ticket(ticket, invocar_llm=fake_llm)
    assert res.ok is True
    assert res.estado == "dry_run_ok"
    assert archivo.read_text(encoding="utf-8") == orig


def test_llamar_qwen_local_rechaza_host_remoto() -> None:
    ticket = TicketCodigo(
        objetivo="x",
        archivo="a.py",
        raiz_proyecto=".",
        url_llm="https://api.externo.test/v1/chat/completions",
    )
    with pytest.raises(ValueError, match="loopback"):
        llamar_qwen_local([{"role": "user", "content": "hola"}], ticket)


def test_cli_help_y_error_config_sin_argumentos() -> None:
    script = Path(__file__).resolve().parent.parent / "scripts" / "qwen_code_ticket.py"
    proc_help = subprocess.run(
        [sys.executable, str(script), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_help.returncode == 0
    assert "--ticket" in proc_help.stdout
    assert "--no-think" in proc_help.stdout

    proc_err = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_err.returncode == 2
    assert "ERROR_CONFIG" in proc_err.stderr


def test_modo_reemplazar_bloqueado_sin_desbloqueo_explicito(tmp_path: Path) -> None:
    archivo = tmp_path / "mod.py"
    archivo.write_text("X = 1\n", encoding="utf-8")

    ticket_bloqueado = TicketCodigo(
        objetivo="Reescribir todo.",
        archivo="mod.py",
        raiz_proyecto=str(tmp_path),
        modo="reemplazar",
        gates=[{"nombre": "ok", "comando": ["echo", "ok"]}],
        dir_bitacora=str(tmp_path / "logs"),
    )
    with pytest.raises(ErrorGuardrail, match="permitir_reemplazo_completo"):
        ejecutar_ticket(
            ticket_bloqueado,
            invocar_llm=lambda m, t: RespuestaLLM(contenido="X = 2\n"),
            ejecutar_gate_fn=_gate_ok,
        )

    ticket_desbloqueado = TicketCodigo(
        objetivo="Reescribir con permiso explicito.",
        archivo="mod.py",
        raiz_proyecto=str(tmp_path),
        modo="reemplazar",
        permitir_reemplazo_completo=True,
        gates=[{"nombre": "ok", "comando": ["echo", "ok"]}],
        dir_bitacora=str(tmp_path / "logs"),
    )
    res = ejecutar_ticket(
        ticket_desbloqueado,
        invocar_llm=lambda m, t: RespuestaLLM(contenido="X = 2\n"),
        ejecutar_gate_fn=_gate_ok,
    )
    assert res.ok is True
    assert res.estado == "verde"


def test_normalizar_gates_acepta_lista_json_sin_fragilidad_de_comillas(tmp_path: Path) -> None:
    ticket = TicketCodigo(
        objetivo="x",
        archivo="a.py",
        raiz_proyecto=str(tmp_path),
        gates=[json.dumps(["python", "-c", "import sys; print('hola'); sys.exit(1)"])],
    )
    gates = _normalizar_gates(ticket, tmp_path, "a.py", "python")
    assert len(gates) == 1
    assert gates[0]["comando"] == ["python", "-c", "import sys; print('hola'); sys.exit(1)"]


def test_cli_json_out_crea_directorios_padre(tmp_path: Path, monkeypatch) -> None:
    import scripts.qwen_code_ticket as cli

    archivo = tmp_path / "a.py"
    archivo.write_text("X = 1\n", encoding="utf-8")
    salida_json = tmp_path / "subcarpeta" / "anidada" / "resultado.json"

    def fake_ejecutar(ticket):
        return ejecutar_ticket(
            ticket,
            invocar_llm=lambda m, t: RespuestaLLM(
                contenido="<<<<<<< SEARCH\nX = 1\n=======\nX = 2\n>>>>>>> REPLACE\n"
            ),
            ejecutar_gate_fn=_gate_ok,
        )

    monkeypatch.setattr(cli, "ejecutar_ticket", fake_ejecutar)
    rc = cli.main([
        "--raiz",
        str(tmp_path),
        "--archivo",
        "a.py",
        "--objetivo",
        "Subir X",
        "--dry-run",
        "--dir-bitacora",
        str(tmp_path / "logs"),
        "--json-out",
        str(salida_json),
    ])
    assert rc == 0
    assert salida_json.is_file()
    data = json.loads(salida_json.read_text(encoding="utf-8"))
    assert data["estado"] == "dry_run_ok"
