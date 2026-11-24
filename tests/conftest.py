import pytest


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
