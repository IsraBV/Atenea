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
    finally:
        progreso.finalizar(pid)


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
    assert permisos.exige_confirmacion(Nivel.N3, "instalar_paquete") is False

    volver = validar("configurar_confirmacion", {"modo": "por_comando"})
    configurar_confirmacion(volver, permisos)

    assert modo_confirmacion.esta_activo() is False
    assert permisos.exige_confirmacion(Nivel.N3, "instalar_paquete") is True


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
