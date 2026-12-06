"""Eval Harness para medir capacidades reales del agente Atenea (offline y contra Qwen 3.6 en vivo).

Uso:
  python tools/eval_agente.py --offline   # Evalúa tool routing, schemas y skills en sandbox (<1s)
  python tools/eval_agente.py --live      # Evalúa Qwen 3.6 local en 127.0.0.1:1234 con tareas reales
"""
from __future__ import annotations

import argparse
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from core import project_workspace, schemas, tool_registry
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos
from core.scheduler import PlanificadorLocal
from memory.fts_search import buscar_fts5
from skills.dev_tools import (
    actualizar_plan,
    explorar_repositorio,
    git_inspeccionar,
    git_operar,
    verificar_codigo_proyecto,
)
from skills.files import buscar_archivos, buscar_en_archivos, leer_archivo


@dataclass
class ResultadoEval:
    nombre: str
    ok: bool
    ms: float
    detalle: str


def _correr_prueba(nombre: str, fn: Any) -> ResultadoEval:
    t0 = time.perf_counter()
    try:
        detalle = str(fn())
        return ResultadoEval(nombre, True, (time.perf_counter() - t0) * 1000, detalle)
    except Exception as exc:
        return ResultadoEval(nombre, False, (time.perf_counter() - t0) * 1000, f"ERROR: {exc}")


def evaluar_offline() -> list[ResultadoEval]:
    resultados: list[ResultadoEval] = []
    total_tools = len(tool_registry.generar_tools_openai())

    def _test_routing() -> str:
        cod = tool_registry.generar_tools_openai(texto="arregla el bug en app.py y corre pytest")
        mem = tool_registry.generar_tools_openai(texto="recuérdame en 15 minutos revisar el correo")
        sec = tool_registry.generar_tools_openai(texto="escanea este .exe para ver si tiene malware")
        assert len(cod) < total_tools and any(t["function"]["name"] == "aplicar_cambios_proyecto" for t in cod)
        assert len(mem) < total_tools and any(t["function"]["name"] == "programar_tarea" for t in mem)
        assert len(sec) < total_tools and any(t["function"]["name"] == "escanear_seguridad" for t in sec)
        ahorro = round(100 * (1 - len(cod) / max(1, total_tools)), 1)
        return f"total={total_tools}, codigo={len(cod)} (-{ahorro}%), agenda={len(mem)}, sec={len(sec)}"

    resultados.append(_correr_prueba("Tool Routing por dominio", _test_routing))

    with tempfile.TemporaryDirectory(prefix="atenea-eval-") as td:
        repo = Path(td)
        (repo / "ATENEA.md").write_text("# Eval Repo\nUsar pytest -q.\n", encoding="utf-8")
        (repo / "calc.py").write_text(
            "def sumar(a: int, b: int) -> int:\n    return a - b  # BUG\n",
            encoding="utf-8",
        )
        permisos = Permisos(Config(carpetas=(repo,), modo_estricto=False))

        def _test_grep_glob_lineas() -> str:
            g = buscar_en_archivos(schemas.ParamBuscarEnArchivos(carpeta=str(repo), patron="BUG"), permisos)
            assert "calc.py" in g
            f = buscar_archivos(schemas.ParamBuscarArchivos(carpeta=str(repo), patron="*.py"), permisos)
            assert "calc.py" in f
            l = leer_archivo(schemas.ParamLeerArchivo(ruta=str(repo / "calc.py"), inicio_linea=1, fin_linea=2), permisos)
            assert "L2:     return a - b" in l
            return "grep + glob + lectura numerada OK"

        resultados.append(_correr_prueba("Grep, Glob y lectura por líneas", _test_grep_glob_lineas))

        def _test_parche_y_guia() -> str:
            idx = project_workspace.indexar_proyecto(repo, forzar=True)
            assert idx["guia_proyecto"]["archivo"] == "ATENEA.md"
            cambios = [{"ruta_relativa": "calc.py", "ediciones": [{"buscar": "return a - b  # BUG", "reemplazar": "return a + b"}]}]
            res = project_workspace.aplicar_cambios(repo, cambios)
            assert res["status"] == "aplicado"
            assert "return a + b" in (repo / "calc.py").read_text(encoding="utf-8")
            return f"guía detectada + parche aplicado (tx={res['transaction_id'][:8]})"

        resultados.append(_correr_prueba("Guía ATENEA.md + parche quirúrgico", _test_parche_y_guia))

        def _test_linter_y_explorador() -> str:
            v = verificar_codigo_proyecto(schemas.ParamVerificarCodigoProyecto(carpeta=str(repo), herramienta="py_compile"), permisos)
            assert v["sin_errores"] is True
            e = explorar_repositorio(schemas.ParamExplorarRepositorio(carpeta=str(repo), objetivo="funcion sumar"), permisos)
            assert e["status"] == "ok" and any(a["ruta"] == "calc.py" for a in e["archivos_relevantes"])
            return f"linter={v['herramienta']} OK + explorador ({len(e['archivos_relevantes'])} relevantes)"

        resultados.append(_correr_prueba("Linter solo lectura + explorador aislado", _test_linter_y_explorador))

        def _test_git() -> str:
            if shutil.which("git") is None:
                return "omitido (sin git)"
            subprocess.run(["git", "init"], cwd=str(repo), capture_output=True, check=True)
            subprocess.run(["git", "config", "user.email", "eval@atenea.local"], cwd=str(repo), check=True)
            subprocess.run(["git", "config", "user.name", "Atenea Eval"], cwd=str(repo), check=True)
            c = git_operar(
                schemas.ParamGitOperar(carpeta=str(repo), accion="commit", mensaje="fix: corregir sumar", archivos=["calc.py"]),
                permisos,
            )
            assert c["status"] == "ok"
            st = git_inspeccionar(schemas.ParamGitInspeccionar(carpeta=str(repo), accion="log", limite=1), permisos)
            assert "corregir sumar" in st["salida"]
            return "git commit + git log OK"

        resultados.append(_correr_prueba("Git inspeccionar + git_operar", _test_git))

        def _test_fts5_y_scheduler() -> str:
            db = repo / "mem.db"
            conn = sqlite3.connect(str(db))
            conn.execute("CREATE TABLE recuerdos (clave TEXT, valor TEXT)")
            conn.execute("INSERT INTO recuerdos VALUES ('ingles', 'Exposición de Causatives U12')")
            conn.commit()
            conn.close()
            hits = buscar_fts5("exposicion causatives", rutas_db=[(db, "mem")], carpetas_notas=[])
            assert len(hits) == 1
            plan = PlanificadorLocal(repo / "sched.db")
            t = plan.programar(titulo="Eval", instruccion="Probar", en_minutos=5)
            assert plan.cancelar(t["id"]) is True
            res_p = actualizar_plan(schemas.ParamActualizarPlan(pasos=[schemas.ParamPasoPlan(titulo="Paso 1", estado="listo")]))
            assert res_p["status"] == "ok"
            return "FTS5 + scheduler SQLite + actualizar_plan OK"

        resultados.append(_correr_prueba("Memoria FTS5 + Scheduler + Plan vivo", _test_fts5_y_scheduler))

    return resultados


def evaluar_live() -> list[ResultadoEval]:
    """Corre tareas reales de selección de herramientas contra Qwen 3.6 local (127.0.0.1:1234)."""
    from brain.qwen import crear_cerebro_qwen

    cerebro = crear_cerebro_qwen()
    resultados: list[ResultadoEval] = []

    with tempfile.TemporaryDirectory(prefix="atenea-live-") as td:
        repo = Path(td)
        (repo / "demo.py").write_text("SECRET_TOKEN = 'demo'\ndef hola():\n    return 42\n", encoding="utf-8")
        permisos = Permisos(Config(carpetas=(repo,), modo_estricto=False))
        orch = Orquestador(cerebro=cerebro, permisos=permisos, auditoria=RegistroAuditoria(repo / "audit.jsonl"))

        casos = [
            (
                "Live: buscar y leer función",
                f"Busca dónde está definida la función hola en {repo} y dime qué número devuelve.",
                lambda r: r.get("ok") and "42" in str(r.get("respuesta") or ""),
            ),
            (
                "Live: explorar repositorio",
                f"Usa explorar_repositorio en {repo} para ver qué archivos tiene.",
                lambda r: r.get("ok") and any(p.get("accion") in {"explorar_repositorio", "listar_archivos", "buscar_archivos"} for p in r.get("pasos") or []),
            ),
        ]

        for nombre, prompt, verificador in casos:
            def _run(p: str = prompt, v: Any = verificador) -> str:
                res = orch.ejecutar_agente(p, max_pasos=6)
                pasos = len(res.get("pasos") or [])
                assert v(res), f"respuesta={str(res.get('respuesta'))[:120]} pasos={pasos}"
                return f"estado={res.get('estado')}, pasos={pasos}"

            resultados.append(_correr_prueba(nombre, _run))

    return resultados


def main() -> int:
    parser = argparse.ArgumentParser(description="Eval Harness del agente Atenea")
    parser.add_argument("--live", action="store_true", help="Ejecutar también pruebas contra Qwen local en 127.0.0.1:1234")
    parser.add_argument("--offline", action="store_true", help="Solo pruebas offline deterministas (defecto)")
    args = parser.parse_args()

    resultados = evaluar_offline()
    if args.live:
        resultados.extend(evaluar_live())

    ok_n = sum(1 for r in resultados if r.ok)
    print(f"\n=== ATENEA EVAL HARNESS ({ok_n}/{len(resultados)} OK) ===")
    for r in resultados:
        marca = "PASS" if r.ok else "FAIL"
        print(f"  [{marca}] {r.nombre:<42s} ({r.ms:6.1f} ms)  {r.detalle}")
    return 0 if ok_n == len(resultados) else 1


if __name__ == "__main__":
    raise SystemExit(main())
