import pytest

from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos

pytestmark = pytest.mark.at


def test_at_02_abrir_app_confirma(tmp_path):
    """AT-02. Abrir calculadora: pide confirmacion; con n no ejecuta, con s si."""
    llamadas = []
    auditoria = RegistroAuditoria(tmp_path / "auditoria.jsonl")
    orquestador = Orquestador(
        permisos=Permisos(
            Config(modo_estricto=True, apps={"calculadora": "calc.exe"})
        ),
        auditoria=auditoria,
        ejecutor=lambda accion, parametros, permisos: llamadas.append(accion)
        or "Abriendo calc.exe",
    )

    # El ejecutor es falso: la prueba nunca lanza calc.exe.
    negada = orquestador.procesar_texto(
        "Abre la calculadora", confirmador=lambda *_: "n"
    )
    assert negada.ok is False
    assert negada.decision == "sin_confirmacion"
    assert llamadas == []

    aceptada = orquestador.procesar_texto(
        "Abre la calculadora", confirmador=lambda *_: "s"
    )
    assert aceptada.ok is True
    assert aceptada.decision == "aceptada"
    assert aceptada.accion == "abrir_aplicacion"
    assert llamadas == ["abrir_aplicacion"]

    lineas = auditoria.leer()
    assert [linea["decision"] for linea in lineas] == ["sin_confirmacion", "aceptada"]
    assert all(linea["nivel"] == 1 for linea in lineas)
    assert all(linea["accion"] == "abrir_aplicacion" for linea in lineas)


def test_abrir_navegador_con_sitio_web(tmp_path):
    llamadas = []
    auditoria = RegistroAuditoria(tmp_path / "auditoria.jsonl")
    orquestador = Orquestador(
        permisos=Permisos(
            Config(modo_estricto=False, apps={"edge": "msedge.exe"})
        ),
        auditoria=auditoria,
        ejecutor=lambda accion, parametros, permisos: llamadas.append((accion, parametros.app, getattr(parametros, "argumento", "")))
        or "Abriendo twitch en edge",
    )

    # 1. "Abre edge y abre twitch"
    r1 = orquestador.procesar_texto("Abre edge y abre twitch")
    assert r1.ok is True
    assert llamadas[-1] in [
        ("abrir_aplicacion", "edge", "twitch"),
        ("abrir_aplicacion", "edge", "https://www.twitch.tv"),
        ("abrir_aplicacion", "twitch", ""),
    ]

    # 2. "Abre youtube"
    r2 = orquestador.procesar_texto("Abre youtube")
    assert r2.ok is True
    assert llamadas[-1] in [
        ("abrir_aplicacion", "edge", "youtube"),
        ("abrir_aplicacion", "youtube", ""),
        ("abrir_aplicacion", "youtube.com", ""),
    ]

    # 2b. "Abre mi YouTube en el navegador" y "En el navegador YouTube"
    r2b = orquestador.procesar_texto("Abre mi YouTube en el navegador")
    assert r2b.ok is True
    r2c = orquestador.procesar_texto("En el navegador YouTube")
    assert r2c.ok is True

    # 3. Test de skill real abrir_aplicacion
    from types import SimpleNamespace
    import subprocess
    from unittest.mock import MagicMock
    from skills.apps import abrir_aplicacion
    popen_args = []
    orig_p = subprocess.Popen
    subprocess.Popen = lambda args, **kw: popen_args.append(args) or MagicMock()
    try:
        msg1 = abrir_aplicacion(SimpleNamespace(app="edge", argumento="twitch"), orquestador.permisos)
        assert "twitch" in msg1.lower()
        assert "https://www.twitch.tv" in popen_args[-1]

        msg2 = abrir_aplicacion(SimpleNamespace(app="youtube", argumento=""), orquestador.permisos)
        assert "youtube" in msg2.lower()
        assert "https://www.youtube.com" in popen_args[-1]
    finally:
        subprocess.Popen = orig_p
