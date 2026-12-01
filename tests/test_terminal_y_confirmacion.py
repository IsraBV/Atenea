"""Cobertura de las decisiones de Israel del 2026-11-25.

Terminal con shell completo, instalación de paquetes, modo de confirmación
conmutable desde el chat y edición real de archivos fuera del repo de Atenea.
"""
from __future__ import annotations

import subprocess
import sys
import types
from pathlib import Path

import pytest

from core import modo_confirmacion, progreso
from core.permissions import RAIZ, Config, Permisos, PermissionDenied
from core.schemas import Nivel, validar
from memory.chat_store import ChatStore
from skills.files import editar_archivo
from skills.seguridad import configurar_confirmacion
from skills.terminal import ejecutar_terminal, instalar_paquete

pytestmark = pytest.mark.at


def _permisos(tmp_path: Path, **extra: object) -> Permisos:
    base: dict[str, object] = {
        "modo_estricto": True,
        "carpetas": [tmp_path],
        "carpeta_salida": tmp_path,
        "terminal_habilitada": True,
        "instalar_software_habilitado": True,
    }
    base.update(extra)
    return Permisos(Config(**base))  # type: ignore[arg-type]


@pytest.fixture(autouse=True)
def _modo_seguro():
    modo_confirmacion.restablecer()
    yield
    modo_confirmacion.restablecer()


def test_terminal_shell_ejecuta_y_captura_salida(tmp_path):
    comando = subprocess.list2cmdline([sys.executable, "-c", "print('hola-terminal')"])
    parametros = validar("ejecutar_terminal", {"comando": comando})

    resultado = ejecutar_terminal(parametros, _permisos(tmp_path))

    assert "hola-terminal" in resultado
    assert "codigo 0" in resultado


def test_comando_aparece_en_el_thought_del_chat(tmp_path, monkeypatch):
    """El paso publicado se guarda con el comando y su codigo de salida."""
    comando = "echo hola-thought"
    monkeypatch.setattr(
        "skills.terminal.subprocess.run",
        lambda *_a, **_k: types.SimpleNamespace(stdout="hola-thought", stderr="", returncode=0),
    )
    pid = progreso.iniciar("test-thought-terminal")
    try:
        parametros = validar("ejecutar_terminal", {"comando": comando})
        ejecutar_terminal(parametros, _permisos(tmp_path))

        pasos = [p for p in progreso.obtener_pasos(pid) if p["texto"].startswith("Terminal:")]
        assert pasos
        assert comando in pasos[0]["texto"]
        assert f"$ {comando}" in pasos[0]["detalle"]
        assert "codigo 0" in pasos[0]["detalle"]
        assert pasos[0]["estado"] == "listo"
        actividades = [
            p for p in progreso.obtener_pasos(pid)
            if p.get("tipo") == "actividad" and p.get("categoria") == "terminal"
        ]
        assert [p["estado"] for p in actividades] == ["en_curso", "listo"]
        assert f"$ {comando}" in actividades[-1]["detalle"]
    finally:
        progreso.finalizar(pid)


def test_comando_fallido_sigue_visible_en_el_thought(tmp_path, monkeypatch):
    comando = "echo fallara"

    def falso_run(*_a, **_k):
        raise subprocess.TimeoutExpired(comando, 1)

    monkeypatch.setattr("skills.terminal.subprocess.run", falso_run)
    pid = progreso.iniciar("test-thought-terminal-error")
    try:
        parametros = validar("ejecutar_terminal", {"comando": comando})
        with pytest.raises(PermissionDenied):
            ejecutar_terminal(parametros, _permisos(tmp_path))

        pasos = [p for p in progreso.obtener_pasos(pid) if p["texto"].startswith("Terminal:")]
        assert pasos
        assert f"$ {comando}" in pasos[0]["detalle"]
        assert "timeout" in pasos[0]["detalle"]
        assert pasos[0]["estado"] == "error"
        actividades = [
            p for p in progreso.obtener_pasos(pid)
            if p.get("tipo") == "actividad" and p.get("categoria") == "terminal"
        ]
        assert actividades[-1]["estado"] == "error"
        assert "timeout" in actividades[-1]["detalle"]
    finally:
        progreso.finalizar(pid)


@pytest.mark.parametrize(
    "confirmacion",
    ["si", "Vas hazlo", "Deberías poder hacerlo tú"],
)
def test_chat_guarda_comando_confirmado_en_el_historial(
    tmp_path, monkeypatch, confirmacion
):
    from fastapi.testclient import TestClient

    from api.local_server import crear_app
    from core.audit_log import RegistroAuditoria
    from core.orchestrator import Orquestador
    from core.schemas import Propuesta
    from memory import chat_store
    from skills.terminal import ejecutar_terminal as ejecutar

    monkeypatch.setattr(chat_store, "RUTA_POR_DEFECTO", tmp_path / "chats.db")
    comando = subprocess.list2cmdline(
        [sys.executable, "-c", "print('visible-en-historial')"]
    )

    class CerebroTerminal:
        def interpretar(self, _texto):
            return Propuesta(
                accion="ejecutar_terminal", parametros={"comando": comando}
            )

    permisos = _permisos(tmp_path)
    ejecuciones: list[tuple[str, dict, object]] = []

    def ejecutar_contando(accion, parametros, perms):
        ejecuciones.append((accion, parametros, perms))
        return ejecutar(parametros, perms)

    orquestador = Orquestador(
        permisos=permisos,
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        cerebro=CerebroTerminal(),
        ejecutor=ejecutar_contando,
        origen="api",
    )
    cliente = TestClient(
        crear_app(orquestador, token="activity-test", dir_config=tmp_path)
    )
    headers = {"X-Atenea-Token": "activity-test"}
    chat_id = cliente.post(
        "/chats", json={"titulo": "Terminal"}, headers=headers
    ).json()["chat"]["id"]

    pendiente = cliente.post(
        "/chat",
        json={"chat_id": chat_id, "texto": "ejecuta la tarea"},
        headers=headers,
    ).json()
    assert pendiente["decision"] == "pendiente_confirmacion"
    assert comando in pendiente["mensaje"]
    assert "No ejecuté nada todavía" in pendiente["mensaje"]
    mensaje_confirmacion = cliente.get(
        f"/chats/{chat_id}", headers=headers
    ).json()["mensajes"][-1]
    paso_propuesta = next(
        paso
        for paso in mensaje_confirmacion["meta"]["pasos"]
        if paso.get("categoria") == "terminal_propuesta"
    )
    assert paso_propuesta["estado"] == "ack"
    assert f"$ {comando}" in paso_propuesta["detalle"]
    assert ejecuciones == []
    assert mensaje_confirmacion["meta"]["confirmacion_pendiente"]["id"] == pendiente["id"]

    consulta = cliente.post(
        "/chat",
        json={"chat_id": chat_id, "texto": "¿Cuál es la propuesta?"},
        headers=headers,
    ).json()
    assert consulta["decision"] == "informacion_propuesta"
    assert comando in consulta["mensaje"]
    assert ejecuciones == []

    mensajes = cliente.get(f"/chats/{chat_id}", headers=headers).json()["mensajes"]
    ultima_respuesta = next(m for m in reversed(mensajes) if m["rol"] == "assistant")
    assert ultima_respuesta["meta"]["confirmacion_pendiente"]["id"] == pendiente["id"]

    respuesta = cliente.post(
        "/chat",
        json={"chat_id": chat_id, "texto": confirmacion},
        headers=headers,
    ).json()

    assert respuesta["ok"] is True
    assert len(ejecuciones) == 1
    actividades = [
        paso
        for paso in respuesta["pasos"]
        if paso.get("tipo") == "actividad" and paso.get("categoria") == "terminal"
    ]
    assert actividades[-1]["estado"] == "listo"
    assert f"$ {comando}" in actividades[-1]["detalle"]
    historial = cliente.get(f"/chats/{chat_id}", headers=headers).json()["mensajes"]
    assert historial[-1]["meta"]["pasos"][-1]["categoria"] == "terminal"


def test_confirmar_publica_progreso_y_guarda_resultado_en_chat(
    tmp_path, monkeypatch
):
    from fastapi.testclient import TestClient

    from api.local_server import crear_app
    from core.audit_log import RegistroAuditoria
    from core.orchestrator import Orquestador
    from core.schemas import Propuesta
    from memory import chat_store
    from skills.terminal import ejecutar_terminal as ejecutar

    monkeypatch.setattr(chat_store, "RUTA_POR_DEFECTO", tmp_path / "confirmar.db")
    monkeypatch.setattr(
        "skills.terminal.subprocess.run",
        lambda *_args, **_kwargs: types.SimpleNamespace(
            stdout="comando terminado", stderr="", returncode=0
        ),
    )
    comando = "echo comando-confirmado"

    class CerebroTerminal:
        def interpretar(self, _texto):
            return Propuesta(
                accion="ejecutar_terminal", parametros={"comando": comando}
            )

    permisos = _permisos(tmp_path)
    orquestador = Orquestador(
        permisos=permisos,
        auditoria=RegistroAuditoria(tmp_path / "confirmar-audit.jsonl"),
        cerebro=CerebroTerminal(),
        ejecutor=lambda _accion, parametros, perms: ejecutar(parametros, perms),
        origen="api",
    )
    cliente = TestClient(
        crear_app(orquestador, token="confirm-progress", dir_config=tmp_path)
    )
    headers = {"X-Atenea-Token": "confirm-progress"}
    chat_id = cliente.post(
        "/chats", json={"titulo": "Confirmación"}, headers=headers
    ).json()["chat"]["id"]
    pendiente = cliente.post(
        "/chat",
        json={"chat_id": chat_id, "texto": "ejecuta el comando"},
        headers=headers,
    ).json()
    assert pendiente["decision"] == "pendiente_confirmacion"

    respuesta = cliente.post(
        "/confirmar",
        json={
            "id": pendiente["id"],
            "respuesta": "si",
            "progreso_id": "confirmacion-live",
        },
        headers=headers,
    ).json()
    while respuesta.get("decision") == "pendiente_confirmacion":
        respuesta = cliente.post(
            "/confirmar",
            json={
                "id": pendiente["id"],
                "respuesta": "si",
                "progreso_id": "confirmacion-live",
            },
            headers=headers,
        ).json()

    assert respuesta["ok"] is True
    assert respuesta["chat_id"] == chat_id
    etapas = [
        evento
        for evento in cliente.get(
            "/chat/progreso/confirmacion-live", headers=headers
        ).json()["eventos"]
        if evento.get("tipo") == "etapa"
        and evento.get("texto") == "Ejecutando ejecutar_terminal"
    ]
    assert [evento["estado"] for evento in etapas] == ["en_curso", "listo"]
    terminal = [
        paso
        for paso in respuesta["pasos"]
        if paso.get("tipo") == "actividad"
        and paso.get("categoria") == "terminal"
    ]
    assert [paso["estado"] for paso in terminal] == ["en_curso", "listo"]
    historial = cliente.get(f"/chats/{chat_id}", headers=headers).json()["mensajes"]
    assert historial[-1]["texto"] == respuesta["mensaje"]
    assert historial[-1]["meta"]["pasos"] == respuesta["pasos"]


def test_detalle_terminal_redacta_credenciales():
    detalle = progreso.redactar_detalle(
        'cmd --token secreto --api-key=clave --password "dos palabras" '
        "-secret='valor privado' API_KEY=\"llave con espacios\" "
        "Authorization: Bearer abc123"
    )

    for secreto in (
        "secreto", "clave", "dos palabras", "valor privado",
        "llave con espacios", "abc123",
    ):
        assert secreto not in detalle


def test_terminal_rechaza_comandos_sobre_el_codigo_de_atenea(tmp_path):
    comando = f"{sys.executable} -c \"print('hola')\" && dir {RAIZ}"
    parametros = validar("ejecutar_terminal", {"comando": comando})

    with pytest.raises(PermissionDenied):
        ejecutar_terminal(parametros, _permisos(tmp_path))


def test_instalar_paquete_valida_nombre_contra_inyeccion(tmp_path):
    with pytest.raises(PermissionDenied):
        _permisos(tmp_path).validar_paquete("requests; echo roto", "pip")


def test_instalar_paquete_construye_comando_del_gestor(tmp_path, monkeypatch):
    vistos: list[str] = []

    def falso_run(comando, **_kwargs):
        vistos.append(comando)
        return types.SimpleNamespace(stdout="ok", stderr="", returncode=0)

    monkeypatch.setattr("skills.terminal.subprocess.run", falso_run)
    parametros = validar(
        "instalar_paquete", {"paquete": "requests", "gestor": "pip"}
    )

    resultado = instalar_paquete(parametros, _permisos(tmp_path))

    assert "pip" in vistos[0] and "install" in vistos[0] and "requests" in vistos[0]
    assert "codigo 0" in resultado


def test_modo_desarrollador_suspende_confirmacion_y_caduca(tmp_path):
    permisos = _permisos(tmp_path)
    assert permisos.exige_confirmacion(Nivel.N3, "ejecutar_terminal") is True

    modo_confirmacion.activar("desarrollador", 1)
    assert permisos.exige_confirmacion(Nivel.N3, "ejecutar_terminal") is False

    modo_confirmacion.restablecer()
    assert permisos.exige_confirmacion(Nivel.N3, "ejecutar_terminal") is True


def test_configurar_confirmacion_se_cambia_desde_el_chat(tmp_path):
    permisos = _permisos(tmp_path)
    activar = validar(
        "configurar_confirmacion", {"modo": "desarrollador", "duracion_minutos": 5}
    )

    mensaje = configurar_confirmacion(activar, permisos)

    assert "desarrollador" in mensaje
    assert modo_confirmacion.esta_activo() is True
    for accion in (
        "instalar_skill",
        "ejecutar_skill",
        "instalar_paquete",
        "aplicar_cambios_proyecto",
        "ejecutar_pruebas_proyecto",
        "guardar_aprendizaje_programacion",
        "verificar_aprendizaje_programacion",
    ):
        assert permisos.exige_confirmacion(Nivel.N3, accion) is True

    volver = validar("configurar_confirmacion", {"modo": "por_comando"})
    configurar_confirmacion(volver, permisos)

    assert modo_confirmacion.esta_activo() is False
    for accion in (
        "instalar_skill",
        "ejecutar_skill",
        "instalar_paquete",
        "aplicar_cambios_proyecto",
        "ejecutar_pruebas_proyecto",
        "guardar_aprendizaje_programacion",
        "verificar_aprendizaje_programacion",
    ):
        assert permisos.exige_confirmacion(Nivel.N3, accion) is True


def test_editar_archivo_reemplaza_y_sustituye_bloques(tmp_path):
    permisos = _permisos(tmp_path)
    objetivo = tmp_path / "codigo.py"
    objetivo.write_text("linea uno\nlinea dos\n", encoding="utf-8")

    reemplazo = validar(
        "editar_archivo",
        {"ruta": str(objetivo), "cambios": "version final\n", "modo": "reemplazar"},
    )
    editar_archivo(reemplazo, permisos)
    assert objetivo.read_text(encoding="utf-8") == "version final\n"

    bloque = validar(
        "editar_archivo",
        {
            "ruta": str(objetivo),
            "modo": "buscar",
            "buscar": "final",
            "reemplazar": "definitiva",
            "todo": False,
        },
    )
    editar_archivo(bloque, permisos)
    assert objetivo.read_text(encoding="utf-8") == "version definitiva\n"


def test_chat_store_devuelve_los_ultimos_mensajes_en_orden(tmp_path):
    store = ChatStore(tmp_path / "chats.db")
    try:
        cid = store.crear_chat(titulo="Historial")["id"]
        for i in range(20):
            store.agregar_mensaje(cid, "user", f"mensaje-{i}")

        recientes = store.listar_mensajes(cid, limite=3)

        assert [m["texto"] for m in recientes] == [
            "mensaje-17",
            "mensaje-18",
            "mensaje-19",
        ]
    finally:
        store.cerrar()
