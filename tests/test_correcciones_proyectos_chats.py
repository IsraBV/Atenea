"""Correcciones de Atenea: chats aislados por proyecto y carpeta detectada."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.local_server import crear_app
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos
from core.schemas import Propuesta

TOKEN = "token-de-prueba"
CABECERA = {"X-Atenea-Token": TOKEN}


class _CerebroConversacion:
    def interpretar(self, texto: str) -> Propuesta:
        return Propuesta(accion="conversacion", parametros={"texto": texto})


def _cliente(tmp_path: Path):
    orquestador = Orquestador(
        permisos=Permisos(Config()),
        auditoria=RegistroAuditoria(tmp_path / "auditoria.jsonl"),
        cerebro=_CerebroConversacion(),
        ejecutor=lambda *_: "hecho",
        origen="api",
    )
    cliente = TestClient(
        crear_app(orquestador=orquestador, token=TOKEN, dir_config=tmp_path)
    )
    return cliente, orquestador


def _crear_proyecto(cliente: TestClient, nombre: str, carpeta: str = "") -> str:
    r = cliente.post(
        "/proyectos",
        headers=CABECERA,
        json={"nombre": nombre, "carpeta": carpeta},
    )
    assert r.status_code == 200
    return str(r.json()["proyecto"]["id"])


def test_listar_proyectos_devuelve_sus_chats_agrupados(tmp_path: Path) -> None:
    cliente, _ = _cliente(tmp_path)
    pid_a = _crear_proyecto(cliente, "Proyecto A")
    pid_b = _crear_proyecto(cliente, "Proyecto B")
    cliente.post(
        "/chats", headers=CABECERA, json={"proyecto_id": pid_a, "titulo": "Solo A"}
    )
    cliente.post(
        "/chats", headers=CABECERA, json={"proyecto_id": pid_b, "titulo": "Solo B"}
    )

    proyectos = cliente.get("/proyectos", headers=CABECERA).json()["proyectos"]
    por_id = {p["id"]: p for p in proyectos}
    assert [c["titulo"] for c in por_id[pid_a]["chats"]] == ["Solo A"]
    assert [c["titulo"] for c in por_id[pid_b]["chats"]] == ["Solo B"]

    chats_a = cliente.get(
        f"/chats?proyecto_id={pid_a}", headers=CABECERA
    ).json()["chats"]
    assert [c["titulo"] for c in chats_a] == ["Solo A"]


def test_listado_general_contiene_solo_chats_libres(tmp_path: Path) -> None:
    cliente, _ = _cliente(tmp_path)
    pid = _crear_proyecto(cliente, "Proyecto")
    cliente.post("/chats", headers=CABECERA, json={"titulo": "Libre"})
    cliente.post(
        "/chats",
        headers=CABECERA,
        json={"proyecto_id": pid, "titulo": "Del proyecto"},
    )

    chats_libres = cliente.get("/chats", headers=CABECERA).json()["chats"]

    assert [chat["titulo"] for chat in chats_libres] == ["Libre"]


def test_crear_chat_guarda_la_carpeta_del_proyecto(tmp_path: Path) -> None:
    cliente, _ = _cliente(tmp_path)
    pid = _crear_proyecto(cliente, "GTA 6")
    cliente.post(
        "/chats",
        headers=CABECERA,
        json={"proyecto_id": pid, "titulo": "Analisis", "carpeta": str(tmp_path)},
    )
    proyectos = cliente.get("/proyectos", headers=CABECERA).json()["proyectos"]
    assert proyectos[0]["carpeta"] == str(tmp_path.resolve())


def test_carpeta_se_detecta_del_primer_mensaje(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cliente, orquestador = _cliente(tmp_path)
    monkeypatch.setattr(
        orquestador,
        "responder_conversacion_detalle",
        lambda *_args, **_kwargs: ("Listo.", ""),
    )
    pid = _crear_proyecto(cliente, "GTA 6")
    r = cliente.post(
        "/chat",
        headers=CABECERA,
        json={
            "texto": f"analiza la carpeta {tmp_path}",
            "proyecto_id": pid,
        },
    )
    assert r.status_code == 200
    proyectos = cliente.get("/proyectos", headers=CABECERA).json()["proyectos"]
    assert proyectos[0]["carpeta"] == str(tmp_path.resolve())


def test_endpoint_auditoria_expone_las_acciones(tmp_path: Path) -> None:
    cliente, orquestador = _cliente(tmp_path)
    orquestador.auditoria.registrar(
        origen="prueba",
        accion="analizar_ingenieria_inversa",
        parametros={"accion": "analizar_binario"},
        nivel=2,
        decision="aceptada",
        resultado="ok",
    )
    registros = cliente.get("/auditoria", headers=CABECERA).json()["registros"]
    assert registros[0]["accion"] == "analizar_ingenieria_inversa"
    assert registros[0]["parametros"]["accion"] == "analizar_binario"


def test_carpeta_fuera_de_allowlist_no_se_guarda_como_ruta_relativa(
    tmp_path: Path,
) -> None:
    cliente, _ = _cliente(tmp_path)
    pid = _crear_proyecto(cliente, "Sin carpeta", "")
    cliente.post(
        "/chats",
        headers=CABECERA,
        json={"proyecto_id": pid, "carpeta": "ruta/que/no/existe"},
    )
    proyectos = cliente.get("/proyectos", headers=CABECERA).json()["proyectos"]
    assert proyectos[0]["carpeta"] == ""
