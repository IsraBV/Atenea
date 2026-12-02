from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api.local_server import crear_app
from core import progreso, project_workspace
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import (
    Config,
    Permisos,
    PermissionDenied,
    autorizar_proyecto_temporalmente,
    proyecto_autorizado_actual,
)
from core.schemas import ACCIONES, Nivel, Propuesta, validar
from memory import programming_knowledge
from skills import REGISTRO
from skills.project_workbench import (
    analizar_proyecto,
    aplicar_cambios_proyecto,
    ejecutar_pruebas_proyecto,
    revertir_cambios_proyecto,
)


def _permisos(root: Path, *, terminal: bool = True) -> Permisos:
    return Permisos(
        Config(
            modo_estricto=False,
            carpetas=[root],
            terminal_habilitada=terminal,
        )
    )


def _usar_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(project_workspace, "RUTA_INDICE", tmp_path / "workspace.db")
    monkeypatch.setattr(project_workspace, "DIR_RESPALDOS", tmp_path / "backups")
    monkeypatch.setattr(
        programming_knowledge, "RUTA_CONOCIMIENTO", tmp_path / "knowledge.db"
    )


def _cliente_agente_proyecto(tmp_path: Path, project: Path):
    class CerebroProyecto:
        def interpretar(self, texto, **_kwargs):
            return Propuesta(accion="conversacion", parametros={"texto": texto})

        def decidir_paso_agente(self, _texto, **_kwargs):
            return {
                "tipo": "accion",
                "accion": "aplicar_cambios_proyecto",
                "parametros": {
                    "carpeta": str(project),
                    "cambios": [{
                        "ruta_relativa": "main.py",
                        "contenido": "valor = 2\n",
                    }],
                },
                "razonamiento": "Prueba de propuesta",
                "plan": ["Aplicar el cambio revisado"],
            }

    permisos = _permisos(project)
    orquestador = Orquestador(
        permisos=permisos,
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        cerebro=CerebroProyecto(),
        origen="api",
    )
    return TestClient(crear_app(
        orquestador=orquestador,
        token="project-test",
        dir_config=tmp_path / "api-config",
    ))


def test_index_incremental_y_busqueda_preselecciona_simbolos(tmp_path, monkeypatch):
    _usar_db(tmp_path, monkeypatch)
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "src" / "orders.py").write_text(
        "class OrderService:\n    def calculate_total(self):\n        return 2\n",
        encoding="utf-8",
    )
    (root / "src" / "users.py").write_text(
        "class UserService:\n    pass\n", encoding="utf-8"
    )
    (root / "pyproject.toml").write_text("[tool.pytest.ini_options]\n", encoding="utf-8")

    pid = progreso.iniciar("p-project-index")
    try:
        first = project_workspace.indexar_proyecto(root)
        second = project_workspace.indexar_proyecto(root)
        activities = [
            p for p in progreso.obtener_pasos(pid)
            if p.get("categoria") == "archivos_leidos"
        ]
    finally:
        progreso.finalizar(pid)

    assert first["indexados_o_actualizados"] == 3
    assert first["runners_pruebas"] == ["pytest"]
    assert second["indexados_o_actualizados"] == 0
    assert second["reutilizados"] == 3
    assert activities
    assert "src/orders.py" in activities[0]["detalle"]
    assert "class OrderService" not in activities[0]["detalle"]
    assert project_workspace.buscar_candidatos(root, "OrderService") == ["src/orders.py"]

    result = analizar_proyecto({"carpeta": str(root)}, _permisos(root))
    assert result["status"] == "ok"
    assert result["archivos"] == 3


def test_aplicacion_multiarchivo_y_rollback_condicional(tmp_path, monkeypatch):
    _usar_db(tmp_path, monkeypatch)
    root = tmp_path / "repo"
    root.mkdir()
    original = root / "main.py"
    original.write_text("valor = 1\n", encoding="utf-8")
    permisos = _permisos(root)

    pid = progreso.iniciar("p-project-apply")
    try:
        result = aplicar_cambios_proyecto(
            {
                "carpeta": str(root),
                "cambios": [
                    {"ruta_relativa": "main.py", "contenido": "valor = 2\n"},
                    {"ruta_relativa": "src/new.py", "contenido": "nuevo = True\n"},
                ],
            },
            permisos,
        )
        activities = [
            p for p in progreso.obtener_pasos(pid)
            if p.get("categoria") in {"archivo_creado", "archivo_editado"}
        ]
    finally:
        progreso.finalizar(pid)
    assert result["status"] == "aplicado"
    assert original.read_text(encoding="utf-8") == "valor = 2\n"
    assert (root / "src" / "new.py").is_file()
    assert Path(result["respaldo"]).is_dir()
    assert {p["recurso"] for p in activities} == {
        str(root / "main.py"),
        str(root / "src" / "new.py"),
    }

    (root / "main.py").write_text("edición externa\n", encoding="utf-8")
    reverted = revertir_cambios_proyecto(
        {"carpeta": str(root), "transaction_id": result["transaction_id"]},
        permisos,
    )
    assert reverted["status"] == "conflicto"
    assert original.read_text(encoding="utf-8") == "edición externa\n"
    assert not (root / "src" / "new.py").exists()


def test_rechaza_rutas_fuera_de_proyecto_y_campos_de_ruta_absoluta():
    with pytest.raises(ValueError):
        validar(
            "aplicar_cambios_proyecto",
            {"cambios": [{"ruta_relativa": "..\\fuera.py", "contenido": "x"}]},
        )
    assert ACCIONES["aplicar_cambios_proyecto"] == Nivel.N3
    assert ACCIONES["ejecutar_pruebas_proyecto"] == Nivel.N3


def test_autorizacion_temporal_limita_rutas_y_se_limpia_al_salir(tmp_path):
    root = tmp_path / "solicitado"
    root.mkdir()
    otra = tmp_path / "otra"
    otra.mkdir()
    permisos = _permisos(tmp_path / "preautorizado")
    (tmp_path / "preautorizado").mkdir()

    with autorizar_proyecto_temporalmente(root):
        assert proyecto_autorizado_actual() == root.resolve()
        assert permisos.validar_ruta("src/main.py") == (root / "src" / "main.py").resolve()
        with pytest.raises(PermissionDenied, match="sale de la carpeta"):
            permisos.validar_ruta(otra / "secret.py")

    assert proyecto_autorizado_actual() is None
    with pytest.raises(PermissionDenied):
        project_workspace.resolver_proyecto(permisos, str(root))


def test_analisis_detecta_toolchain_rust_faltante_y_propone_paquetes(
    tmp_path, monkeypatch
):
    root = tmp_path / "rust"
    root.mkdir()
    (root / "Cargo.toml").write_text("[package]\nname='demo'\n", encoding="utf-8")
    monkeypatch.setattr(
        project_workspace.shutil,
        "which",
        lambda nombre: "winget.exe" if nombre == "winget" else None,
    )
    monkeypatch.setattr(project_workspace, "_msvc_instalado", lambda: False)

    resultado = project_workspace.diagnosticar_herramientas(root)

    assert resultado["faltantes"] == [
        "Rust / Cargo",
        "Rust compiler",
        "MSVC build tools",
    ]
    assert resultado["planes_instalacion"] == [
        {
            "accion": "instalar_software",
            "id_winget": "Rustlang.Rustup",
            "alcance": "usuario",
        },
        {
            "accion": "instalar_software",
            "id_winget": "Microsoft.VisualStudio.2022.BuildTools",
            "alcance": "sistema",
            "componente": "vc_tools",
        },
    ]


def test_diagnostico_cpp_propone_build_tools_con_workload_y_uac(
    tmp_path, monkeypatch
):
    root = tmp_path / "cpp"
    root.mkdir()
    (root / "main.cpp").write_text("int main() { return 0; }\n", encoding="utf-8")
    (root / "CMakeLists.txt").write_text("project(demo)\n", encoding="utf-8")
    monkeypatch.setattr(
        project_workspace.shutil,
        "which",
        lambda nombre: "winget.exe" if nombre == "winget" else None,
    )
    monkeypatch.setattr(project_workspace, "_msvc_instalado", lambda: False)

    resultado = project_workspace.diagnosticar_herramientas(root)

    assert resultado["faltantes"] == ["CMake", "Compilador C/C++"]
    assert resultado["planes_instalacion"] == [
        {
            "accion": "instalar_software",
            "id_winget": "CMake.CMake",
            "alcance": "usuario",
        },
        {
            "accion": "instalar_software",
            "id_winget": "Microsoft.VisualStudio.2022.BuildTools",
            "alcance": "sistema",
            "componente": "vc_tools",
        },
    ]


def test_chat_solicita_acceso_temporal_y_denegacion_no_ejecuta_agente(
    tmp_path, monkeypatch
):
    from core import permissions

    proyecto = tmp_path / "proyecto-uno"
    proyecto.mkdir()
    denegado = tmp_path / "proyecto-dos"
    denegado.mkdir()
    autorizado = tmp_path / "preautorizado"
    autorizado.mkdir()
    permisos = _permisos(autorizado)
    orquestador = Orquestador(
        permisos=permisos,
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        cerebro=SimpleNamespace(),
        origen="api",
    )
    client = TestClient(crear_app(
        orquestador=orquestador,
        token="project-permission-test",
        dir_config=tmp_path / "api-config",
    ))
    llamadas = []

    def agente(texto, **_kwargs):
        llamadas.append((texto, permissions.proyecto_autorizado_actual()))
        assert permissions.proyecto_autorizado_actual() == proyecto.resolve()
        assert permisos.validar_ruta(proyecto / "main.py") == (
            proyecto / "main.py"
        ).resolve()
        with pytest.raises(PermissionDenied):
            permisos.validar_ruta(denegado / "secret.py")
        progreso.registrar_actividad(
            "archivo_leido",
            "Leyó archivos del proyecto",
            recurso=str(proyecto / "main.py"),
        )
        return {
            "ok": True,
            "estado": "completado",
            "respuesta": "Revisé el proyecto.",
            "pasos": [],
        }

    monkeypatch.setattr(orquestador, "ejecutar_agente", agente)
    headers = {"X-Atenea-Token": "project-permission-test"}
    inicio = client.post(
        "/chat",
        json={"texto": f"Analiza el código del proyecto en {proyecto}"},
        headers=headers,
    ).json()
    assert inicio["decision"] == "pendiente_autorizacion_carpeta"
    assert llamadas == []

    aprobado = client.post(
        "/chat",
        json={"texto": "sí", "chat_id": inicio["chat_id"]},
        headers=headers,
    ).json()
    assert aprobado["mensaje"] == "Revisé el proyecto."
    assert len(llamadas) == 1
    assert proyecto_autorizado_actual() is None
    assert permisos.config.carpetas == [autorizado]

    segundo = client.post(
        "/chat",
        json={"texto": f"Analiza el código del proyecto en {denegado}"},
        headers=headers,
    ).json()
    assert segundo["decision"] == "pendiente_autorizacion_carpeta"
    rechazo = client.post(
        "/chat",
        json={"texto": "no", "chat_id": segundo["chat_id"]},
        headers=headers,
    ).json()
    assert rechazo["decision"] == "denegada"
    assert len(llamadas) == 1
    assert proyecto_autorizado_actual() is None


def test_instalacion_aprobada_reanuda_tarea_con_alcance_temporal(
    tmp_path, monkeypatch
):
    from core import permissions
    from skills import screen_capture

    proyecto = tmp_path / "proyecto"
    proyecto.mkdir()
    autorizado = tmp_path / "preautorizado"
    autorizado.mkdir()
    permisos = _permisos(autorizado, terminal=False)
    orquestador = Orquestador(
        permisos=permisos,
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        cerebro=SimpleNamespace(),
        origen="api",
    )
    client = TestClient(crear_app(
        orquestador=orquestador,
        token="project-install-test",
        dir_config=tmp_path / "api-config",
    ))
    llamadas = []

    def agente(texto, **_kwargs):
        llamadas.append((texto, permissions.proyecto_autorizado_actual()))
        if len(llamadas) == 1:
            return {
                "ok": False,
                "estado": "pendiente_confirmacion",
                "propuesta": Propuesta(
                    accion="instalar_software",
                    parametros={
                        "id_winget": "Git.Git",
                        "alcance": "sistema",
                    },
                ),
                "nivel": 3,
                "pasos": [],
                "plan": [
                    "Instalar Git con alcance de sistema",
                    "Continuar con el análisis del proyecto",
                ],
            }
        assert permissions.proyecto_autorizado_actual() == proyecto.resolve()
        progreso.registrar_actividad(
            "archivo_leido",
            "Verificó el proyecto después de instalar",
            recurso=str(proyecto / "main.py"),
        )
        return {
            "ok": True,
            "estado": "completado",
            "respuesta": "La herramienta quedó instalada y continué con el proyecto.",
            "pasos": [],
        }

    monkeypatch.setattr(orquestador, "ejecutar_agente", agente)
    monkeypatch.setattr(screen_capture.shutil, "which", lambda _nombre: "winget.exe")
    ejecutar_instalador = SimpleNamespace(returncode=0, stdout="", stderr="")
    llamadas_instalador = []

    def run_instalador(argv, **kwargs):
        llamadas_instalador.append((argv, kwargs))
        return ejecutar_instalador

    monkeypatch.setattr(screen_capture.subprocess, "run", run_instalador)
    headers = {"X-Atenea-Token": "project-install-test"}
    inicio = client.post(
        "/chat",
        json={"texto": f"Analiza y ejecuta el proyecto en {proyecto}"},
        headers=headers,
    ).json()
    assert inicio["decision"] == "pendiente_autorizacion_carpeta"

    plan = client.post(
        "/chat",
        json={"texto": "sí", "chat_id": inicio["chat_id"]},
        headers=headers,
    ).json()
    assert plan["decision"] == "pendiente_confirmacion"
    assert "Git.Git" in plan["mensaje"]
    assert "alcance sistema" in plan["mensaje"]
    assert "Pasos previstos:" in plan["mensaje"]
    assert "Instalar Git con alcance de sistema" in plan["mensaje"]
    assert "Continuar con el análisis del proyecto" in plan["mensaje"]
    assert llamadas_instalador == []

    resultado = client.post(
        "/chat",
        json={"texto": "sí", "chat_id": inicio["chat_id"]},
        headers=headers,
    ).json()
    assert "continué con el proyecto" in resultado["mensaje"]
    assert len(llamadas) == 2
    assert all(alcance == proyecto.resolve() for _, alcance in llamadas)
    assert llamadas_instalador[0][0][-2:] == ["--scope", "machine"]
    assert proyecto_autorizado_actual() is None


def test_ejecucion_de_pruebas_es_sin_shell_y_con_terminal_habilitado(
    tmp_path, monkeypatch
):
    _usar_db(tmp_path, monkeypatch)
    root = tmp_path / "repo"
    (root / "tests").mkdir(parents=True)
    (root / "pyproject.toml").write_text("[tool.pytest]\n", encoding="utf-8")
    llamadas = []

    def run(comando, **kwargs):
        llamadas.append((comando, kwargs))
        return SimpleNamespace(returncode=0, stdout="2 passed", stderr="")

    monkeypatch.setattr(project_workspace.subprocess, "run", run)
    permisos = _permisos(root)
    result = ejecutar_pruebas_proyecto(
        {"carpeta": str(root), "runner": "pytest", "timeout": 30}, permisos
    )
    assert result["status"] == "ok"
    assert result["duracion_ms"] >= 0
    assert llamadas[0][1]["shell"] is False
    assert llamadas[0][1]["cwd"] == str(root)
    assert project_workspace.prueba_exitosa(result["run_id"], root)

    sin_terminal = ejecutar_pruebas_proyecto(
        {"carpeta": str(root), "runner": "pytest"}, _permisos(root, terminal=False)
    )
    assert sin_terminal["status"] == "error"
    assert len(llamadas) == 1
    with autorizar_proyecto_temporalmente(root):
        temporal = ejecutar_pruebas_proyecto(
            {"carpeta": str(root), "runner": "pytest"},
            _permisos(root, terminal=False),
        )
    assert temporal["status"] == "ok"
    assert len(llamadas) == 2


def test_aprendizaje_se_reutiliza_solo_tras_dos_fuentes_y_prueba_exitosa(
    tmp_path, monkeypatch
):
    _usar_db(tmp_path, monkeypatch)
    root = tmp_path / "repo"
    (root / "tests").mkdir(parents=True)
    (root / "pyproject.toml").write_text("[tool.pytest]\n", encoding="utf-8")
    permisos = _permisos(root)
    sources = [
        "https://docs.python.org/3/library/pathlib.html",
        "https://peps.python.org/pep-0008/",
    ]
    param = validar(
        "guardar_aprendizaje_programacion",
        {
            "tema": "Python pathlib",
            "conocimiento": "Usar Path para componer rutas y validar el tipo de destino.",
            "fuentes": sources,
            "proyecto": str(root),
        },
    )
    saved = REGISTRO["guardar_aprendizaje_programacion"](param, permisos)
    assert saved["status"] == "borrador"
    assert programming_knowledge.consultar("pathlib")["aprendizajes"] == []

    monkeypatch.setattr(
        project_workspace.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stdout="1 passed", stderr=""),
    )
    test_result = ejecutar_pruebas_proyecto(
        {"carpeta": str(root), "runner": "pytest"}, permisos
    )
    verified = programming_knowledge.verificar(
        saved["aprendizaje_id"], test_result["run_id"]
    )
    assert verified["status"] == "verified"
    result = programming_knowledge.consultar("pathlib")
    assert result["aprendizajes"][0]["id"] == saved["aprendizaje_id"]
    assert "pathlib" in programming_knowledge.contexto_para_prompt("pathlib").lower()


def test_no_guarda_fuentes_sin_https_o_duplicadas():
    with pytest.raises(ValueError):
        validar(
            "guardar_aprendizaje_programacion",
            {
                "tema": "Python",
                "conocimiento": "Contenido técnico suficientemente largo.",
                "fuentes": [
                    "https://docs.python.org/3",
                    "https://docs.python.org/3",
                ],
            },
        )


def test_chat_del_agente_aplica_solo_tras_confirmacion_del_diff(
    tmp_path, monkeypatch
):
    _usar_db(tmp_path, monkeypatch)
    project = tmp_path / "repo"
    project.mkdir()
    fuente = project / "main.py"
    fuente.write_text("valor = 1\n", encoding="utf-8")
    client = _cliente_agente_proyecto(tmp_path, project)

    propuesta = client.post(
        "/chat",
        json={"texto": f"Cambia el proyecto en {project}"},
        headers={"X-Atenea-Token": "project-test"},
    ).json()

    assert propuesta["decision"] == "pendiente_confirmacion"
    assert "-valor = 1" in propuesta["mensaje"]
    assert "+valor = 2" in propuesta["mensaje"]
    assert fuente.read_text(encoding="utf-8") == "valor = 1\n"

    confirmada = client.post(
        "/chat",
        json={"texto": "sí", "chat_id": propuesta["chat_id"]},
        headers={"X-Atenea-Token": "project-test"},
    ).json()

    assert confirmada["decision"] == "aceptada"
    assert fuente.read_text(encoding="utf-8") == "valor = 2\n"


def test_chat_del_agente_cancela_cambio_si_el_usuario_dice_no(tmp_path, monkeypatch):
    _usar_db(tmp_path, monkeypatch)
    project = tmp_path / "repo"
    project.mkdir()
    fuente = project / "main.py"
    fuente.write_text("valor = 1\n", encoding="utf-8")
    client = _cliente_agente_proyecto(tmp_path, project)

    propuesta = client.post(
        "/chat",
        json={"texto": f"Cambia el proyecto en {project}"},
        headers={"X-Atenea-Token": "project-test"},
    ).json()
    cancelada = client.post(
        "/chat",
        json={"texto": "no", "chat_id": propuesta["chat_id"]},
        headers={"X-Atenea-Token": "project-test"},
    ).json()

    assert cancelada["decision"] == "cancelada"
    assert fuente.read_text(encoding="utf-8") == "valor = 1\n"


def test_chat_no_aplica_diff_si_el_archivo_cambio_tras_la_aprobacion(
    tmp_path, monkeypatch
):
    _usar_db(tmp_path, monkeypatch)
    project = tmp_path / "repo"
    project.mkdir()
    fuente = project / "main.py"
    fuente.write_text("valor = 1\n", encoding="utf-8")
    client = _cliente_agente_proyecto(tmp_path, project)

    propuesta = client.post(
        "/chat",
        json={"texto": f"Cambia el proyecto en {project}"},
        headers={"X-Atenea-Token": "project-test"},
    ).json()
    fuente.write_text("edición concurrente\n", encoding="utf-8")
    resultado = client.post(
        "/chat",
        json={"texto": "sí", "chat_id": propuesta["chat_id"]},
        headers={"X-Atenea-Token": "project-test"},
    ).json()

    assert "cambió desde que se mostró el diff" in resultado["mensaje"]
    assert fuente.read_text(encoding="utf-8") == "edición concurrente\n"


def test_endpoint_agente_revisa_diff_y_rechaza_cambio_concurrente(
    tmp_path, monkeypatch
):
    _usar_db(tmp_path, monkeypatch)
    project = tmp_path / "repo"
    project.mkdir()
    fuente = project / "main.py"
    fuente.write_text("valor = 1\n", encoding="utf-8")
    client = _cliente_agente_proyecto(tmp_path, project)

    def agente_pendiente(_self, _texto, **_kwargs):
        return {
            "estado": "pendiente_confirmacion",
            "propuesta": Propuesta(
                accion="aplicar_cambios_proyecto",
                parametros={
                    "carpeta": str(project),
                    "cambios": [
                        {"ruta_relativa": "main.py", "contenido": "valor = 2\n"}
                    ],
                },
            ),
            "nivel": Nivel.N3,
            "pasos": [],
        }

    monkeypatch.setattr(Orquestador, "ejecutar_agente", agente_pendiente)
    pendiente = client.post(
        "/agente/ejecutar",
        json={"texto": "cambia main.py"},
        headers={"X-Atenea-Token": "project-test"},
    ).json()

    assert pendiente["estado"] == "pendiente_confirmacion"
    assert "-valor = 1" in pendiente["mensaje"]
    assert "+valor = 2" in pendiente["mensaje"]
    fuente.write_text("edición concurrente\n", encoding="utf-8")

    resultado = client.post(
        "/confirmar",
        json={"id": pendiente["id"], "respuesta": "sí"},
        headers={"X-Atenea-Token": "project-test"},
    ).json()

    while resultado.get("decision") == "pendiente_confirmacion":
        resultado = client.post(
            "/confirmar",
            json={"id": pendiente["id"], "respuesta": "sí"},
            headers={"X-Atenea-Token": "project-test"},
        ).json()
    assert "cambió desde que se mostró el diff" in resultado["mensaje"]
    assert fuente.read_text(encoding="utf-8") == "edición concurrente\n"

