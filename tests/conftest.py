import pytest


@pytest.fixture(scope="session", autouse=True)
def qt_limpio_al_cerrar_sesion():
    """Cierra ventanas y timers de Qt antes de que Python libere la QApplication.

    PySide6 puede fallar en Windows si algun widget/top-level queda vivo cuando
    el interprete se destruye; la suite de UI crea ventanas reales.
    """
    yield
    try:
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
        if app is None:
            return
        for widget in list(app.topLevelWidgets()):
            try:
                widget.close()
                widget.deleteLater()
            except Exception:
                pass
        app.processEvents()
    except Exception:
        pass


@pytest.fixture(autouse=True)
def bitacora_aislada(tmp_path, monkeypatch):
    """Ninguna prueba debe escribir en la bitácora real del usuario."""
    monkeypatch.setenv("ATENEA_BITACORA_PATH", str(tmp_path / "bitacora_pruebas.jsonl"))
    monkeypatch.delenv("ATENEA_SPOTIFY_HABILITADO", raising=False)
    monkeypatch.delenv("ATENEA_SPOTIFY_CLIENT_ID", raising=False)


@pytest.fixture(autouse=True)
def datos_locales_aislados(tmp_path, monkeypatch):
    """Aísla chats y memoria aunque los módulos ya calcularon sus rutas al importarse.

    ``ChatStore.RUTA_POR_DEFECTO`` se resuelve en tiempo de importación, así que
    cambiar ``LOCALAPPDATA`` en una prueba no basta: sin este parche los tests de
    la API escriben en ``chats.db`` real y contaminan las conversaciones.
    """
    from memory import chat_store, sqlite_store

    base = tmp_path / "localappdata" / "Atenea"
    base.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(chat_store, "DIR_DATOS", base)
    monkeypatch.setattr(chat_store, "RUTA_POR_DEFECTO", base / "chats.db")
    monkeypatch.setattr(sqlite_store, "RUTA_POR_DEFECTO", base / "memoria.db")


@pytest.fixture(autouse=True)
def propuestas_panel_aisladas(monkeypatch):
    """El chat solo propone apps en RAM; esa RAM no debe filtrarse entre pruebas.

    ``registrar_propuesta`` guarda en un dict de modulo. Sin este parche, el
    banco de skills deja ``calculadora`` pendiente y el test del panel que
    espera un panel limpio falla aunque se ejecute solo.
    """
    from core import config_panel

    monkeypatch.setattr(config_panel, "_propuestas", {})


@pytest.fixture
def carpeta_autorizada(tmp_path):
    carpeta = tmp_path / "autorizada"
    carpeta.mkdir()
    return carpeta
