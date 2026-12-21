import pytest

from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos

pytestmark = pytest.mark.at


def test_at_02_abrir_app_confirma(tmp_path):
    """AT-02 (D6 2026-12-18). N1 ejecuta directo; N2 exige confirmacion (n niega, s ejecuta)."""
    llamadas = []
    auditoria = RegistroAuditoria(tmp_path / "auditoria.jsonl")
    orquestador = Orquestador(
        permisos=Permisos(
            Config(
                modo_estricto=True,
                internet_habilitado=True,
                apps={"calculadora": "calc.exe"},
            )
        ),
        auditoria=auditoria,
        ejecutor=lambda accion, parametros, permisos: llamadas.append(accion)
        or f"Ejecutado {accion}",
    )

    # N1 (abrir_aplicacion): ejecucion directa sin confirmacion (politica D6 actualizada).
    directa = orquestador.procesar_texto(
        "Abre la calculadora", confirmador=lambda *_: "n"
    )
    assert directa.ok is True
    assert directa.decision == "aceptada"
    assert directa.accion == "abrir_aplicacion"
    assert llamadas == ["abrir_aplicacion"]

    # N2 (buscar_internet): sigue exigiendo confirmacion explicita.
    negada = orquestador.ejecutar_propuesta(
        {"accion": "buscar_internet", "parametros": {"consulta": "rust pyo3"}},
        confirmador=lambda *_: "n",
    )
    assert negada.ok is False
    assert negada.decision == "sin_confirmacion"
    assert llamadas == ["abrir_aplicacion"]

    aceptada = orquestador.ejecutar_propuesta(
        {"accion": "buscar_internet", "parametros": {"consulta": "rust pyo3"}},
        confirmador=lambda *_: "s",
    )
    assert aceptada.ok is True
    assert aceptada.decision == "aceptada"
    assert aceptada.accion == "buscar_internet"
    assert llamadas == ["abrir_aplicacion", "buscar_internet"]

    lineas = auditoria.leer()
    assert [linea["decision"] for linea in lineas] == [
        "aceptada",
        "sin_confirmacion",
        "aceptada",
    ]
    assert [linea["nivel"] for linea in lineas] == [1, 2, 2]


def test_abrir_navegador_con_sitio_web(tmp_path, monkeypatch):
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

    # 3. Test de skill real abrir_aplicacion (sin lanzar pestanas reales en Windows)
    import os
    import subprocess
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from skills.apps import abrir_aplicacion

    abiertos: list[str] = []
    monkeypatch.setattr(
        subprocess,
        "Popen",
        lambda args, **kw: abiertos.append(" ".join(str(a) for a in args)) or MagicMock(),
    )
    if hasattr(os, "startfile"):
        monkeypatch.setattr(os, "startfile", lambda target: abiertos.append(str(target)))

    msg1 = abrir_aplicacion(SimpleNamespace(app="edge", argumento="twitch"), orquestador.permisos)
    assert "twitch" in msg1.lower()
    assert any("https://www.twitch.tv" in x for x in abiertos)

    msg2 = abrir_aplicacion(SimpleNamespace(app="youtube", argumento=""), orquestador.permisos)
    assert "youtube" in msg2.lower()
    assert any("https://www.youtube.com" in x for x in abiertos)
