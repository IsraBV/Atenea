"""Pruebas de altas de apps: Atenea propone, Israel aprueba en el panel."""
import tomllib

import pytest

from brain.rules import interpretar_medios as interpretar
from core import config_panel
from core.audit_log import RegistroAuditoria
from core.config_panel import ConfigInvalida
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos
from skills.configuracion import proponer_app

pytestmark = pytest.mark.interfaz

TOKEN = "token-de-prueba"


@pytest.fixture(autouse=True)
def propuestas_limpias():
    config_panel._propuestas.clear()
    yield
    config_panel._propuestas.clear()


def test_la_propuesta_no_escribe_la_configuracion(tmp_path):
    (tmp_path / "allowed_apps.toml").write_text("[apps]\ncalculadora = 'calc.exe'\n")
    antes = (tmp_path / "allowed_apps.toml").read_text()

    mensaje = proponer_app(type("P", (), {"app": "spotify"})(), Permisos(Config()))

    assert "spotify = " in mensaje
    assert "panel" in mensaje.lower()
    assert (tmp_path / "allowed_apps.toml").read_text() == antes
    assert "spotify" in config_panel.propuestas_pendientes()
    assert "spotify" in config_panel.propuestas_pendientes()["spotify"].lower()


def test_el_matcher_propiona_app_con_id_validado():
    propuesta = interpretar("agrega spotify como app")

    assert propuesta is not None
    assert propuesta.accion == "proponer_app"
    assert propuesta.parametros == {"app": "spotify"}


def test_el_orquestador_ejecuta_la_propuesta_sin_confirmacion(tmp_path):
    auditoria = RegistroAuditoria(tmp_path / "auditoria.jsonl")
    orquestador = Orquestador(
        permisos=Permisos(Config()), auditoria=auditoria, origen="api"
    )

    resultado = orquestador.procesar_texto("agrega discord como app")

    assert resultado.ok is True
    assert resultado.accion == "proponer_app"
    assert "discord" in resultado.mensaje
    assert auditoria.leer()[0]["accion"] == "proponer_app"


@pytest.mark.parametrize(
    ("app", "ejecutable"),
    [
        ("", "spotify.exe"),
        ("mi app", "spotify.exe"),
        ("../atenea", "calc.exe"),
        ("spotify", "spotify.bat"),
        ("spotify", "../../evil.exe"),
        ("spotify", "C:\\Users\\ifgom\\Desktop\\Atenea\\Atenea\\core\\evil.exe"),
    ],
)
def test_validar_app_rechaza_ids_y_rutas_peligrosas(app, ejecutable):
    with pytest.raises(ConfigInvalida):
        config_panel.validar_app(app, ejecutable)


def test_guardar_apps_escribe_un_toml_valido_y_ordenado(tmp_path):
    guardadas = config_panel.guardar_apps(
        {"spotify": "spotify.exe", "calc": "calc.exe"}, tmp_path
    )

    assert guardadas == {"calc": "calc.exe", "spotify": "spotify.exe"}
    with (tmp_path / "allowed_apps.toml").open("rb") as fh:
        datos = tomllib.load(fh)
    assert datos["apps"]["spotify"] == "spotify.exe"
    assert (tmp_path / "allowed_apps.toml.tmp").exists() is False


def test_actualizar_bool_cambia_solo_la_clave_pedida(tmp_path):
    ruta = tmp_path / "settings.toml"
    ruta.write_text(
        "[seguridad]\nmodo_estricto = true\n"
        "[multimedia]\nsin_confirmacion = false\n"
        "# comentario que debe sobrevivir\n"
        "otra_clave = 7\n",
        encoding="utf-8",
    )

    config_panel.actualizar_bool("multimedia", "sin_confirmacion", True, tmp_path)

    contenido = ruta.read_text(encoding="utf-8")
    assert "sin_confirmacion = true" in contenido
    assert "modo_estricto = true" in contenido
    assert "# comentario que debe sobrevivir" in contenido
    assert "otra_clave = 7" in contenido
