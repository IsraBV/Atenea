"""Pruebas de las capacidades agénticas avanzadas (native tools, paralelo, grep, compactación, anti-bucle)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.ui.config_panel import PERFILES_CEREBRO
from brain.qwen import CerebroQwen
from core import perfiles_qwen, schemas, tool_registry
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos
from skills.files import buscar_archivos, buscar_en_archivos, leer_archivo


def test_perfiles_contexto_y_modo_juego():
    assert PERFILES_CEREBRO["Razonamiento Máximo"]["ctx_size"] == 32768
    assert PERFILES_CEREBRO["RAM 64GB + Juegos"]["ctx_size"] == 8192
    assert PERFILES_CEREBRO["Ultra Mínima VRAM"]["ctx_size"] == 8192

    prev = perfiles_qwen.estado()["perfil_nombre"]
    try:
        perfiles_qwen.sincronizar("RAM 64GB + Juegos", motivo="test")
        assert perfiles_qwen.es_modo_juego() is True
        assert perfiles_qwen.es_razonamiento_maximo() is False

        perfiles_qwen.sincronizar("Razonamiento Máximo", motivo="test")
        assert perfiles_qwen.es_modo_juego() is False
        assert perfiles_qwen.es_razonamiento_maximo() is True
    finally:
        perfiles_qwen.sincronizar(prev, motivo="restore")


def test_leer_archivo_por_lineas_y_grep_glob(tmp_path: Path):
    archivo = tmp_path / "demo.py"
    archivo.write_text("\n".join(f"linea_{i} = {i}" for i in range(1, 21)), encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "otro.txt").write_text("hola mundo\nlinea_15 encontrada\n", encoding="utf-8")

    permisos = Permisos(Config(carpetas=(tmp_path,)))

    # Lectura acotada por líneas
    p_leer = schemas.ParamLeerArchivo(ruta=str(archivo), inicio_linea=5, fin_linea=8)
    res_leer = leer_archivo(p_leer, permisos)
    assert "Líneas 5-8 de 20" in res_leer
    assert "L5: linea_5 = 5" in res_leer
    assert "L8: linea_8 = 8" in res_leer
    assert "L9:" not in res_leer

    # Grep en carpeta
    p_grep = schemas.ParamBuscarEnArchivos(carpeta=str(tmp_path), patron="linea_15")
    res_grep = buscar_en_archivos(p_grep, permisos)
    assert "demo.py" in res_grep
    assert "otro.txt" in res_grep

    # Glob de archivos
    p_glob = schemas.ParamBuscarArchivos(carpeta=str(tmp_path), patron="*.py")
    res_glob = buscar_archivos(p_glob, permisos)
    assert "demo.py" in res_glob
    assert "otro.txt" not in res_glob


def test_generar_tools_openai_sin_duplicados_y_filtrado():
    tools_cod = tool_registry.generar_tools_openai(solo_codigo=True)
    nombres = [t["function"]["name"] for t in tools_cod]
    assert len(nombres) == len(set(nombres))
    assert "leer_archivo" in nombres
    assert "buscar_en_archivos" in nombres
    assert "buscar_archivos" in nombres
    assert "spotify_reproducir" not in nombres


def test_native_tool_calls_paralelos_y_compactacion(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setattr(perfiles_qwen, "es_razonamiento_maximo", lambda: True)
    monkeypatch.setattr(perfiles_qwen, "es_modo_juego", lambda: False)

    llamadas_llm: list[dict[str, Any]] = []

    class ClienteNativoFalso:
        def responder_agente(self, mensajes, *, tools=None, temperatura=None, presence_penalty=None, **_kw):
            llamadas_llm.append({
                "mensajes": mensajes,
                "tools": tools,
                "temperatura": temperatura,
                "presence_penalty": presence_penalty,
            })
            return {
                "content": "",
                "reasoning": "Leo ambos archivos en paralelo.",
                "tool_calls": [
                    {"name": "leer_archivo", "arguments": {"ruta": str(tmp_path / "a.py"), "inicio_linea": 1, "fin_linea": 10}},
                    {"name": "leer_archivo", "arguments": {"ruta": str(tmp_path / "b.py"), "inicio_linea": 1, "fin_linea": 10}},
                ],
            }

        def responder(self, mensajes):
            return '{"tipo": "respuesta", "respuesta": "fallback"}'

    cerebro = CerebroQwen(cliente=ClienteNativoFalso())
    obs_muchas = [
        {"paso": i, "accion": "buscar_archivos", "ok": True, "mensaje": f"res_{i}"}
        for i in range(1, 8)
    ]
    decision = cerebro.decidir_paso_agente("Revisa mi código en a.py y b.py", observaciones=obs_muchas)

    assert decision["tipo"] == "acciones"
    assert len(decision["acciones"]) == 2
    assert llamadas_llm[0]["presence_penalty"] == 0.0
    assert llamadas_llm[0]["temperatura"] == 0.20
    # Compactación activa al haber > 5 observaciones
    contenido_msgs = "\n".join(str(m.get("content", "")) for m in llamadas_llm[0]["mensajes"])
    assert "[Resumen de pasos anteriores]" in contenido_msgs


def test_orquestador_ejecuta_acciones_en_paralelo_y_detiene_bucles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(perfiles_qwen, "es_razonamiento_maximo", lambda: True)
    monkeypatch.setattr(perfiles_qwen, "es_modo_juego", lambda: False)

    (tmp_path / "a.py").write_text("print('A')\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("print('B')\n", encoding="utf-8")

    ejecutadas: list[str] = []

    def ejecutor_paralelo(accion, parametros, permisos):
        ejecutadas.append(f"{accion}:{getattr(parametros, 'ruta', '')}")
        return f"contenido de {getattr(parametros, 'ruta', '')}"

    class CerebroParalelo:
        def __init__(self):
            self.n = 0

        def decidir_paso_agente(self, texto, **_kw):
            self.n += 1
            if self.n == 1:
                return {
                    "tipo": "acciones",
                    "razonamiento": "Leo a.py y b.py juntos",
                    "acciones": [
                        {"accion": "leer_archivo", "parametros": {"ruta": str(tmp_path / "a.py")}},
                        {"accion": "leer_archivo", "parametros": {"ruta": str(tmp_path / "b.py")}},
                    ],
                }
            return {"tipo": "respuesta", "razonamiento": "Listo", "respuesta": "Leí ambos archivos."}

    orch = Orquestador(
        cerebro=CerebroParalelo(),
        permisos=Permisos(Config(carpetas=(tmp_path,), modo_estricto=False)),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        ejecutor=ejecutor_paralelo,
    )
    res = orch.ejecutar_agente("Lee a.py y b.py", max_pasos=6)
    assert res["estado"] == "completado"
    assert len(ejecutadas) == 2

    # Prueba de detector anti-bucle (3 fallos idénticos detienen el ciclo)
    def ejecutor_fallo(accion, parametros, permisos):
        raise RuntimeError("fallo repetido")

    class CerebroTerco:
        def decidir_paso_agente(self, texto, **_kw):
            return {
                "tipo": "accion",
                "razonamiento": "Insisto",
                "accion": "consultar_hora",
                "parametros": {},
            }

    orch_bucle = Orquestador(
        cerebro=CerebroTerco(),
        permisos=Permisos(Config(carpetas=(tmp_path,), modo_estricto=False)),
        auditoria=RegistroAuditoria(tmp_path / "audit2.jsonl"),
        ejecutor=ejecutor_fallo,
    )
    res_bucle = orch_bucle.ejecutar_agente("Dime la hora", max_pasos=10)
    assert res_bucle["estado"] == "bucle_detenido"
    assert len(res_bucle["pasos"]) == 3


def test_parches_quirurgicos_y_guia_en_project_workspace(tmp_path: Path):
    from core import project_workspace

    (tmp_path / "ATENEA.md").write_text("# Guía del Proyecto\nUsar pytest -q para pruebas.\n", encoding="utf-8")
    codigo = tmp_path / "app.py"
    codigo.write_text("def saludar():\n    return 'hola'\n\ndef despedir():\n    return 'adios'\n", encoding="utf-8")

    indice = project_workspace.indexar_proyecto(tmp_path, forzar=True)
    assert indice["guia_proyecto"]["archivo"] == "ATENEA.md"
    assert "pytest -q" in indice["guia_proyecto"]["resumen"]

    cambios = [{
        "ruta_relativa": "app.py",
        "ediciones": [
            {"buscar": "return 'hola'", "reemplazar": "return 'hola mundo'"},
        ],
    }]
    diff_txt, preconds = project_workspace.preparar_revision(tmp_path, cambios)
    assert "-    return 'hola'" in diff_txt
    assert "+    return 'hola mundo'" in diff_txt
    assert preconds[0]["existe_esperado"] is True

    res = project_workspace.aplicar_cambios(tmp_path, cambios)
    assert res["status"] == "aplicado"
    assert "return 'hola mundo'" in codigo.read_text(encoding="utf-8")
    assert "return 'adios'" in codigo.read_text(encoding="utf-8")

    # Rollback limpio
    rev = project_workspace.revertir_cambios(tmp_path, res["transaction_id"])
    assert rev["status"] == "revertido"
    assert "return 'hola'\n" in codigo.read_text(encoding="utf-8")


def test_dev_tools_git_linter_y_explorador(tmp_path: Path):
    from skills.dev_tools import explorar_repositorio, git_inspeccionar, verificar_codigo_proyecto

    (tmp_path / "ATENEA.md").write_text("# Reglas\nNo romper nada.\n", encoding="utf-8")
    (tmp_path / "calc.py").write_text("def sumar(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")
    permisos = Permisos(Config(carpetas=(tmp_path,)))

    # Verificador de código (py_compile siempre disponible en cualquier Python)
    res_ver = verificar_codigo_proyecto(
        schemas.ParamVerificarCodigoProyecto(carpeta=str(tmp_path), herramienta="py_compile"),
        permisos,
    )
    assert res_ver["sin_errores"] is True

    # Explorador aislado
    res_exp = explorar_repositorio(
        schemas.ParamExplorarRepositorio(carpeta=str(tmp_path), objetivo="funcion sumar"),
        permisos,
    )
    assert res_exp["status"] == "ok"
    assert res_exp["guia_proyecto"]["archivo"] == "ATENEA.md"
    assert any(a["ruta"] == "calc.py" for a in res_exp["archivos_relevantes"])

    # Git status (en carpeta sin .git devuelve error limpio sin lanzar excepción)
    res_git = git_inspeccionar(
        schemas.ParamGitInspeccionar(carpeta=str(tmp_path), accion="status"),
        permisos,
    )
    assert res_git["status"] in {"ok", "error"}


def test_protocolo_nativo_role_tool_en_qwen(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(perfiles_qwen, "es_razonamiento_maximo", lambda: True)
    monkeypatch.setattr(perfiles_qwen, "es_modo_juego", lambda: False)

    recibidos: list[list[dict[str, Any]]] = []

    class ClienteToolRole:
        def responder_agente(self, mensajes, **_kw):
            recibidos.append(mensajes)
            return {"content": "Todo listo.", "tool_calls": [], "reasoning": ""}

        def responder(self, mensajes):
            return '{"tipo": "respuesta", "respuesta": "fallback"}'

    cerebro = CerebroQwen(cliente=ClienteToolRole())
    obs = [{
        "paso": 1,
        "accion": "git_inspeccionar",
        "parametros": {"carpeta": "C:/repo", "accion": "status"},
        "ok": True,
        "mensaje": "## main",
    }]
    res = cerebro.decidir_paso_agente("Revisa git status", observaciones=obs)
    assert res["tipo"] == "respuesta"
    roles = [m.get("role") for m in recibidos[0]]
    assert "tool" in roles
    msg_asist = next(m for m in recibidos[0] if m.get("role") == "assistant" and m.get("tool_calls"))
    msg_tool = next(m for m in recibidos[0] if m.get("role") == "tool")
    assert msg_asist["tool_calls"][0]["id"] == msg_tool["tool_call_id"]
    assert msg_tool["name"] == "git_inspeccionar"


def test_procesos_en_segundo_plano(tmp_path: Path):
    import sys
    from skills.terminal import detener_proceso_fondo, iniciar_proceso_fondo, ver_proceso_fondo

    permisos = Permisos(Config(carpetas=(tmp_path,), terminal_habilitada=True))
    cmd = f'"{sys.executable}" -c "import time; print(\'LISTO_BG\', flush=True); time.sleep(10)"'
    res_ini = iniciar_proceso_fondo(
        schemas.ParamIniciarProcesoFondo(comando=cmd, cwd=str(tmp_path)),
        permisos,
    )
    assert res_ini["status"] == "ok"
    id_proc = res_ini["id_proceso"]
    try:
        res_ver = ver_proceso_fondo(schemas.ParamVerProcesoFondo(id_proceso=id_proc), permisos)
        assert res_ver["status"] == "ok"
        assert "LISTO_BG" in res_ver["salida"]

        res_lista = ver_proceso_fondo(schemas.ParamVerProcesoFondo(), permisos)
        assert any(p["id_proceso"] == id_proc for p in res_lista["procesos"])
    finally:
        res_det = detener_proceso_fondo(schemas.ParamDetenerProcesoFondo(id_proceso=id_proc), permisos)
        assert res_det["status"] == "ok"
