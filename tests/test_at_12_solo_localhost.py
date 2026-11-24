import pytest

from api import local_server
from core.permissions import Config, Permisos, PermissionDenied, cargar_config

pytestmark = pytest.mark.at


def test_at_12_solo_localhost(monkeypatch):
    """AT-12. La API solo escucha en 127.0.0.1 y sin internet por defecto."""
    config = Config()
    assert config.host == "127.0.0.1"
    assert config.internet_habilitado is False
    assert cargar_config().host == "127.0.0.1"
    assert local_server.HOST == "127.0.0.1"
    assert local_server.PUERTO == 8765

    with pytest.raises(PermissionDenied):
        Permisos(Config()).comprobar("buscar_internet", object())

    capturado = {}

    class ServidorFalso:
        """Sustituye a Uvicorn: AT-12 comprueba la configuración, no el socket."""

        def __init__(self, config):
            capturado.update(config=config, servidor=self)
            self.should_exit = False

        def run(self):
            capturado["ejecutado"] = True

    monkeypatch.setattr("uvicorn.Server", ServidorFalso)
    monkeypatch.setenv("ATENEA_TOKEN", "token-de-prueba")

    local_server.ejecutar_servidor()

    assert capturado["config"].host == "127.0.0.1"
    assert capturado["config"].port == 8765
    assert capturado["config"].app is not None
    assert capturado["ejecutado"] is True
