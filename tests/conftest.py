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


@pytest.fixture
def carpeta_autorizada(tmp_path):
    carpeta = tmp_path / "autorizada"
    carpeta.mkdir()
    return carpeta
