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
    assert PERFILES_CEREBRO["Razonamiento Máximo"]["ctx_size"] == 16384
    assert PERFILES_CEREBRO["RAM 64GB + Juegos"]["ctx_size"] == 16384
    assert PERFILES_CEREBRO["Ultra Mínima VRAM"]["ctx_size"] == 16384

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


def test_actualizar_plan_emite_eventos_progreso():
    from core import progreso
    from skills.dev_tools import actualizar_plan

    pid = progreso.iniciar("test-plan-live")
    try:
        res = actualizar_plan(
            schemas.ParamActualizarPlan(
                pasos=[
                    schemas.ParamPasoPlan(titulo="Leer código", estado="listo"),
                    schemas.ParamPasoPlan(titulo="Aplicar parche", estado="en_curso"),
                    schemas.ParamPasoPlan(titulo="Correr tests", estado="pendiente"),
                ]
            )
        )
        assert res["status"] == "ok"
        assert len(res["pasos"]) == 3
        assert "✅ Leer código" in res["mensaje"]
        assert "🔄 Aplicar parche" in res["mensaje"]
        ev = progreso.leer(pid)
        tipos = [e["tipo"] for e in ev["eventos"]]
        assert "plan" in tipos
        assert "plan_paso" in tipos
    finally:
        progreso.usar(None)


def test_git_operar_commit_y_ramas(tmp_path: Path):
    import shutil
    import subprocess
    from skills.dev_tools import git_operar

    if shutil.which("git") is None:
        pytest.skip("git no instalado")

    subprocess.run(["git", "init"], cwd=str(tmp_path), capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "test@atenea.local"], cwd=str(tmp_path), check=True)
    subprocess.run(["git", "config", "user.name", "Atenea Test"], cwd=str(tmp_path), check=True)
    (tmp_path / "hola.txt").write_text("v1\n", encoding="utf-8")

    permisos = Permisos(Config(carpetas=(tmp_path,)))
    res_commit = git_operar(
        schemas.ParamGitOperar(
            carpeta=str(tmp_path),
            accion="commit",
            mensaje="feat: archivo inicial",
            archivos=["hola.txt"],
        ),
        permisos,
    )
    assert res_commit["status"] == "ok"

    res_rama = git_operar(
        schemas.ParamGitOperar(carpeta=str(tmp_path), accion="crear_rama", rama="feat/prueba"),
        permisos,
    )
    assert res_rama["status"] == "ok"


def test_fts5_busqueda_memoria_profunda(tmp_path: Path):
    import sqlite3
    from memory.fts_search import buscar_fts5

    db_mem = tmp_path / "memoria.db"
    conn = sqlite3.connect(str(db_mem))
    conn.execute("CREATE TABLE recuerdos (clave TEXT, valor TEXT)")
    conn.execute(
        "INSERT INTO recuerdos VALUES (?, ?)",
        ("exposicion_ingles", "Guion de Causatives U12 sobre Makeover Plan para clase de inglés"),
    )
    conn.commit()
    conn.close()

    notas = tmp_path / "notas"
    notas.mkdir()
    (notas / "proyecto_darner.md").write_text(
        "Darner usa Vulkan/D3D12 con Shader Model 6.6 y DLSS Frame Generation.", encoding="utf-8"
    )

    hits1 = buscar_fts5("guion ingles causatives", rutas_db=[(db_mem, "memoria")], carpetas_notas=[notas])
    assert len(hits1) == 1
    assert "exposicion_ingles" in hits1[0]["titulo"]

    hits2 = buscar_fts5("shader model dlss", rutas_db=[(db_mem, "memoria")], carpetas_notas=[notas])
    assert len(hits2) == 1
    assert hits2[0]["titulo"] == "proyecto_darner.md"


def test_scheduler_persistente_y_skills(tmp_path: Path):
    from datetime import datetime, timedelta
    from core.scheduler import PlanificadorLocal, configurar_planificador
    from skills.scheduler_skill import (
        cancelar_tarea_programada,
        listar_tareas_programadas,
        programar_tarea,
    )

    disparadas: list[dict[str, Any]] = []
    plan = PlanificadorLocal(tmp_path / "scheduler.db", on_disparo=lambda t: disparadas.append(t))
    configurar_planificador(plan)
    try:
        res_prog = programar_tarea(
            schemas.ParamProgramarTarea(
                titulo="Revisar build",
                instruccion="Avisar a Israel que revise el build",
                en_minutos=10,
            )
        )
        assert res_prog["status"] == "ok"
        tid = res_prog["tarea"]["id"]

        res_list = listar_tareas_programadas()
        assert any(t["id"] == tid for t in res_list["tareas"])

        # Simular avance de 15 minutos -> debe disparar y desactivar la tarea única
        futuro = datetime.now() + timedelta(minutes=15)
        ejec = plan.tick(ahora=futuro)
        assert len(ejec) == 1
        assert len(disparadas) == 1
        assert listar_tareas_programadas()["tareas"] == []

        # Programar una diaria y cancelarla
        res_d = programar_tarea(
            schemas.ParamProgramarTarea(
                titulo="Resumen Gmail",
                instruccion="Resumir correos urgentes",
                hora_diaria="09:00",
            )
        )
        assert res_d["status"] == "ok"
        assert cancelar_tarea_programada(schemas.ParamCancelarTarea(id_tarea=res_d["tarea"]["id"]))["status"] == "ok"
    finally:
        configurar_planificador(None)


def test_portapapeles_win32_y_delegar_subtarea(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import sys
    from brain.conversacion import llm_local
    from skills.clipboard import copiar_portapapeles, leer_portapapeles
    from skills.dev_tools import delegar_subtarea

    if sys.platform == "win32":
        prev = leer_portapapeles().get("texto", "")
        try:
            marca = "ATENEA_CLIPBOARD_TEST_OK_2026"
            assert copiar_portapapeles(schemas.ParamCopiarPortapapeles(texto=marca))["status"] == "ok"
            leido = leer_portapapeles()
            assert leido["status"] == "ok"
            assert leido["texto"] == marca
        finally:
            if prev:
                copiar_portapapeles(schemas.ParamCopiarPortapapeles(texto=prev))

    # Evitar llamada real al servidor local durante pytest
    monkeypatch.setattr(
        llm_local,
        "config_desde_entorno",
        lambda: type("_Cfg", (), {"habilitado": False})(),
    )
    (tmp_path / "main.py").write_text("def autenticar(token):\n    return token == 'ok'\n", encoding="utf-8")
    permisos = Permisos(Config(carpetas=(tmp_path,)))
    res_sub = delegar_subtarea(
        schemas.ParamDelegarSubtarea(objetivo="revisar autenticar", carpeta=str(tmp_path)),
        permisos,
    )
    assert res_sub["status"] == "ok"
    assert "main.py" in res_sub["dictamen"]
    assert "return token == 'ok'" in res_sub["dictamen"]


def test_abrir_en_vscode_con_linea_y_columna(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from skills import dev_tools

    archivo = tmp_path / "modulo.py"
    archivo.write_text("x = 1\ny = 2\n", encoding="utf-8")
    lanzados: list[list[str]] = []

    monkeypatch.setattr(dev_tools, "_localizar_vscode", lambda: "C:/VSCode/bin/code.cmd")

    class _ProcFalso:
        pass

    def _falso_popen(cmd, **_kw):
        lanzados.append(list(cmd))
        return _ProcFalso()

    monkeypatch.setattr(dev_tools.subprocess, "Popen", _falso_popen)
    permisos = Permisos(Config(carpetas=(tmp_path,)))
    res = dev_tools.abrir_en_vscode(
        schemas.ParamAbrirEnVscode(ruta=str(archivo), linea=2, columna=5),
        permisos,
    )
    assert res["status"] == "ok"
    assert lanzados[0][0] == "C:/VSCode/bin/code.cmd"
    assert "-g" in lanzados[0]
    assert lanzados[0][-1].endswith("modulo.py:2:5")


def test_construir_xml_toast_escapa_caracteres():
    from core.scheduler import construir_xml_toast

    xml = construir_xml_toast("Build <test> & deploy", "Revisar 'logs' > 0")
    assert "&lt;test&gt;" in xml
    assert "&amp;" in xml
    assert "<toast>" in xml
    assert "Atenea — Build" in xml


def test_sanitizar_filtra_etiquetas_voz_en_chat_y_las_conserva_para_tts():
    from skills.apps import sanitizar_texto_salida

    bruto = "[emocion: alegre] [laugh] ¡Qué buena jugada! [chuckle] Estuvo brutal [sigh]."
    para_chat = sanitizar_texto_salida(bruto)
    para_tts = sanitizar_texto_salida(bruto, conservar_eventos_voz=True)

    assert "[emocion" not in para_chat
    assert "[laugh]" not in para_chat
    assert "[chuckle]" not in para_chat
    assert "[sigh]" not in para_chat
    assert "¡Qué buena jugada!" in para_chat
    assert "Estuvo brutal." in para_chat

    assert "[emocion" not in para_tts
    assert "[laugh]" in para_tts
    assert "[chuckle]" in para_tts
    assert "[sigh]" in para_tts


def test_sintetizar_clonada_prioriza_chatterbox_fuera_de_modo_juego(monkeypatch: pytest.MonkeyPatch):
    from app.voz import tts_local

    llamadas: list[str] = []
    monkeypatch.setattr(tts_local, "_sintetizar_chatterbox", lambda *a, **k: (llamadas.append("chatterbox") or b"WAV", "atenea2.0"))
    monkeypatch.setattr(tts_local, "_sintetizar_xtts", lambda *a, **k: (llamadas.append("xtts") or b"WAV", "atenea2.0"))

    monkeypatch.setattr(perfiles_qwen, "es_modo_juego", lambda: False)
    tts_local._sintetizar_clonada("¡Qué buena jugada!", "atenea2.0", emocion="alegre")
    assert llamadas == ["chatterbox"]

    llamadas.clear()
    monkeypatch.setattr(perfiles_qwen, "es_modo_juego", lambda: True)
    tts_local._sintetizar_clonada("¡Qué buena jugada!", "atenea2.0", emocion="alegre")
    assert llamadas == ["xtts"]


def test_parametros_velocidad_chatterbox():
    import numpy as np
    from app.voz.tts_local import (
        _ajustar_ritmo_audio,
        _parametros_velocidad_chatterbox,
        _pausa_oracion_segundos,
    )

    cfg_serena, exag_0 = _parametros_velocidad_chatterbox(0, 0.46, emocion="serena")
    cfg_triste, _ = _parametros_velocidad_chatterbox(0, 0.40, emocion="triste")
    cfg_alegre, _ = _parametros_velocidad_chatterbox(0, 0.66, emocion="alegre")
    assert cfg_triste > cfg_serena > cfg_alegre
    assert exag_0 == 0.46

    cfg_lento, exag_lento = _parametros_velocidad_chatterbox(-5, 0.46, emocion="serena")
    cfg_rapido, exag_rapido = _parametros_velocidad_chatterbox(5, 0.46, emocion="serena")
    assert cfg_lento > cfg_serena > cfg_rapido
    assert exag_lento < exag_0 < exag_rapido

    # Pausas emocionales y puntuación
    p_triste = _pausa_oracion_segundos("Qué pena...", 0.48, 0.84)
    p_alegre = _pausa_oracion_segundos("¡Qué buena!", 0.20, 1.0)
    assert p_triste > p_alegre

    # El audio se conserva limpio sin phase-vocoder (sin eco ni artefactos metálicos)
    sr = 24000
    t = np.linspace(0, 0.5, sr // 2, dtype=np.float32)
    onda = np.sin(2 * np.pi * 220.0 * t).astype(np.float32)
    limpia = _ajustar_ritmo_audio(onda, sr, 0.88)
    assert limpia.size == onda.size


def test_voz_no_secuestra_chat_de_proyecto_y_nuevo_chat_queda_activo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from fastapi.testclient import TestClient
    from api import local_server
    from memory import chat_store

    db_path = tmp_path / "chats_test.db"
    monkeypatch.setattr(chat_store, "RUTA_POR_DEFECTO", db_path)

    store_prev = chat_store.ChatStore(db_path)
    proy = store_prev.crear_proyecto("Atenea", str(tmp_path))
    chat_proy = store_prev.crear_chat(proyecto_id=proy["id"], titulo="Autoreparacion vieja")
    store_prev.agregar_mensaje(chat_proy["id"], "user", "Arregla el texto que se corta")
    store_prev.agregar_mensaje(chat_proy["id"], "assistant", "Claro, reviso el texto.")

    class _CerebroHola:
        def interpretar(self, _texto: str) -> Any:
            return schemas.Propuesta(accion="conversacion", parametros={"respuesta_directa": "Hola Israel."}, confianza=1.0)

        def conversar(self, _texto: str, **_kwargs: Any) -> str:
            return "Hola Israel."

    orch = Orquestador(
        cerebro=_CerebroHola(),
        permisos=Permisos(Config(carpetas=(tmp_path,))),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        origen="api",
    )
    app = local_server.crear_app(
        orquestador=orch,
        token="tok-test",
        dir_config=tmp_path,
    )
    client = TestClient(app)
    hdrs = {"X-Atenea-Token": "tok-test"}

    # 1. Voz sin chat_id cuando solo existe un chat de proyecto -> NO debe caer en chat_proy
    r1 = client.post("/chat", json={"texto": "Hola.", "origen_voz": True}, headers=hdrs)
    assert r1.status_code == 200
    cid_voz = r1.json().get("chat_id")
    assert cid_voz and cid_voz != chat_proy["id"]

    # 2. Crear un nuevo chat -> debe quedar inmediatamente activo para la siguiente voz sin chat_id
    r_new = client.post("/chats", json={"titulo": "Nuevo chat"}, headers=hdrs)
    assert r_new.status_code == 200
    cid_nuevo = r_new.json()["chat"]["id"]

    r2 = client.post("/chat", json={"texto": "Hola de nuevo.", "origen_voz": True}, headers=hdrs)
    assert r2.status_code == 200
    assert r2.json().get("chat_id") == cid_nuevo


def test_limpiar_muletillas_sirviente_y_deteccion_repeticion_multiturno():
    from brain.qwen import _es_respuesta_repetida, _limpiar_muletillas_sirviente

    limpio = _limpiar_muletillas_sirviente(
        "Entonces, si no quieres que la cambie, déjala así. ¿Hay algo más en lo que te pueda ayudar?"
    )
    assert limpio == "Entonces, si no quieres que la cambie, déjala así."

    # Si solo es texto normal sin muletilla, no lo toca
    assert _limpiar_muletillas_sirviente("Qué buena estuvo esa partida.") == "Qué buena estuvo esa partida."

    previas = [
        "Jajaja, qué buen momento en el laberinto.",
        "¡Qué bueno que te lo pasaste bien! A veces esos errores técnicos son lo más memorable de una partida.",
    ]
    assert _es_respuesta_repetida(
        "¡Qué bueno que te lo pasaste bien! A veces esos errores técnicos son lo más memorable de una partida.",
        previas,
    )
    assert not _es_respuesta_repetida("Va, aquí andamos cuando quieras seguir.", previas)


def test_reglas_stream_mode_y_game_mode_con_puntuacion_whisper():
    from brain.rules import CerebroReglas

    reglas = CerebroReglas()
    for frase in ("Stream mode.", "Atenea, modo stream.", "Oye, stream mode!", "modo stream por favor."):
        p = reglas.interpretar(frase)
        assert p.accion == "modo_stream", f"Falló en {frase!r}: {p.accion}"
        assert p.parametros.get("accion") == "ejecutar"

    for frase in ("Game Mode.", "Modo juego.", "Atenea, modo juego.", "Oye, game mode!"):
        p = reglas.interpretar(frase)
        assert p.accion == "modo_juego", f"Falló en {frase!r}: {p.accion}"
        assert p.parametros.get("accion") == "activar"


def test_desklink_hub_emparejamiento_archivos_y_skills(tmp_path: Path):
    from fastapi.testclient import TestClient
    from core.dispositivos_hub import HubDispositivos
    from skills.dispositivos import dispositivos_control, dispositivos_estado

    hub = HubDispositivos(puerto=18766)
    app_lan = hub._construir_app_lan()
    client = TestClient(app_lan)

    # 1. PIN incorrecto -> 403
    r_bad = client.post("/api/emparejar", json={"pin": "000000", "nombre": "Test"})
    assert r_bad.status_code == 403

    # 2. PIN correcto -> entrega token de sesión
    r_ok = client.post("/api/emparejar", json={"pin": hub.pin, "nombre": "iPhone Test", "plataforma": "iPhone"})
    assert r_ok.status_code == 200
    tok = r_ok.json()["token"]
    assert tok

    # 3. Compartir archivo desde PC y descargarlo desde el dispositivo
    archivo = tmp_path / "demo.txt"
    archivo.write_text("hola desklink", encoding="utf-8")
    info = hub.compartir_archivo_pc(str(archivo))
    r_dl = client.get(f"/api/descargar/{info['id']}?token={tok}")
    assert r_dl.status_code == 200
    assert r_dl.text == "hola desklink"

    # 4. Alerta de llamada entrante desde dispositivo
    r_call = client.post(
        "/api/notificacion",
        headers={"X-Desk-Token": tok},
        json={"tipo": "llamada", "titulo": "Mamá", "cuerpo": "Llamando..."},
    )
    assert r_call.status_code == 200
    assert hub.estado()["llamada_activa"]["titulo"] == "Mamá"

    # 5. Skills registradas
    est = dispositivos_estado()
    assert est["status"] == "ok"
    res_off = dispositivos_control(schemas.ParamDispositivosControl(accion="control_remoto_off"))
    assert res_off["status"] == "ok"
