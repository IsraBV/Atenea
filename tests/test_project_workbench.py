from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api.local_server import crear_app
from core import progreso, project_workspace
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos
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

