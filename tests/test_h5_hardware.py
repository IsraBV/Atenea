import json
from types import SimpleNamespace

import pytest

from core.permissions import (
    Config,
    DispositivoHardware,
    Permisos,
    PermissionDenied,
    cargar_config,
)
from skills import REGISTRO, hardware


@pytest.fixture
def dispositivos():
    return {
        "cuarto": DispositivoHardware(
            host="192.168.1.20",
            relay_id=1,
            comandos={"ventilador_on": {"type": "relay", "id": 2, "state": True}},
        )
    }


def test_h5_registra_todas_las_skills():
    assert {"control_luz", "wol", "esp32_comando", "apagar", "suspender"} <= set(REGISTRO)


def test_control_luz_usa_lista_blanca_token_tls_y_frame(monkeypatch, dispositivos):
    permisos = Permisos(Config(dispositivos=dispositivos))
    mensajes = []
    conexiones = []
    monkeypatch.setenv("ATENEA_ESP32_TOKEN", "secreto-de-prueba")

    class Conexion:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def send(self, mensaje):
            mensajes.append(json.loads(mensaje))

    def conectar(uri, token, timeout, contexto_tls):
        conexiones.append((uri, token, timeout, contexto_tls.check_hostname))
        return Conexion()

    monkeypatch.setattr(hardware, "_conectar_websocket", conectar)
    resultado = hardware.control_luz(
        SimpleNamespace(dispositivo="cuarto", estado="on"), permisos
    )

    assert mensajes == [{"type": "relay", "id": 1, "state": True}]
    assert conexiones[0][:3] == ("wss://192.168.1.20:8766", "secreto-de-prueba", 3.0)
    assert conexiones[0][3] is True
    assert "no esta confirmado" in resultado


def test_cliente_wss_envia_token_como_bearer_y_usa_tls(monkeypatch):
    llamadas = []
    conexion_falsa = object()

    def conectar(uri, **opciones):
        llamadas.append((uri, opciones))
        return conexion_falsa

    monkeypatch.setattr(hardware, "connect", conectar)
    contexto = hardware.ssl.create_default_context()

    conexion = hardware._conectar_websocket(
        "wss://192.168.1.20:8766", "secreto", 2.5, contexto
    )

    assert conexion is conexion_falsa
    assert llamadas == [
        (
            "wss://192.168.1.20:8766",
            {
                "additional_headers": {"Authorization": "Bearer secreto"},
                "open_timeout": 2.5,
                "close_timeout": 2.5,
                "ssl": contexto,
            },
        )
    ]


def test_control_luz_rechaza_dispositivo_no_autorizado():
    with pytest.raises(PermissionDenied, match="no permitido"):
        Permisos(Config()).comprobar(
            "control_luz", SimpleNamespace(dispositivo="desconocido")
        )


@pytest.mark.parametrize(
    "dispositivo",
    [
        DispositivoHardware(host="8.8.8.8", relay_id=1),
        DispositivoHardware(host="192.168.1.20", puerto=8765, relay_id=1),
    ],
)
def test_control_luz_rechaza_destino_publico_o_puerto_api(dispositivo):
    permisos = Permisos(Config(dispositivos={"cuarto": dispositivo}))
    with pytest.raises(PermissionDenied):
        permisos.comprobar("control_luz", SimpleNamespace(dispositivo="cuarto"))


def test_esp32_solo_envia_comandos_de_lista_blanca(monkeypatch, dispositivos):
    permisos = Permisos(Config(dispositivos=dispositivos))
    mensajes = []
    monkeypatch.setenv("ATENEA_ESP32_TOKEN", "token")

    class Conexion:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def send(self, mensaje):
            mensajes.append(json.loads(mensaje))

    monkeypatch.setattr(
        hardware,
        "_conectar_websocket",
        lambda *_args: Conexion(),
    )

    hardware.esp32_comando(
        SimpleNamespace(dispositivo="cuarto", comando="ventilador_on"), permisos
    )
    assert mensajes == [{"type": "relay", "id": 2, "state": True}]

    with pytest.raises(PermissionDenied, match="no permitido"):
        permisos.comprobar(
            "esp32_comando",
            SimpleNamespace(dispositivo="cuarto", comando="abrir"),
        )


def test_falta_de_token_no_abre_conexion(monkeypatch, dispositivos):
    permisos = Permisos(Config(dispositivos=dispositivos))
    monkeypatch.delenv("ATENEA_ESP32_TOKEN", raising=False)
    monkeypatch.setattr(
        hardware,
        "_conectar_websocket",
        lambda *_args: pytest.fail("no debe abrirse la conexion"),
    )

    with pytest.raises(PermissionDenied, match="falta el token"):
        hardware.control_luz(
            SimpleNamespace(dispositivo="cuarto", estado="off"), permisos
        )


def test_desconexion_informa_estado_desconocido(monkeypatch, dispositivos):
    permisos = Permisos(Config(dispositivos=dispositivos))
    monkeypatch.setenv("ATENEA_ESP32_TOKEN", "token")

    class ConexionDesconectada:
        def __enter__(self):
            raise OSError("conexion perdida")

        def __exit__(self, *_):
            return None

    def desconectado(*_args):
        return ConexionDesconectada()

    monkeypatch.setattr(hardware, "_conectar_websocket", desconectado)
    with pytest.raises(ConnectionError, match="estado del actuador.*desconocido"):
        hardware.control_luz(SimpleNamespace(dispositivo="cuarto", estado="on"), permisos)


def test_wol_envia_paquete_magico_al_broadcast_configurado(monkeypatch):
    envios = []

    class SocketFalso:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def setsockopt(self, nivel, opcion, valor):
            assert (nivel, opcion, valor) == (
                hardware.socket.SOL_SOCKET,
                hardware.socket.SO_BROADCAST,
                1,
            )

        def sendto(self, paquete, destino):
            envios.append((paquete, destino))

    monkeypatch.setattr(hardware.socket, "socket", lambda *_args: SocketFalso())
    permisos = Permisos(
        Config(wol_mac="02:23:45:67:89:ab")
    )

    hardware.wol(None, permisos)

    paquete, destino = envios[0]
    assert len(paquete) == 102
    assert paquete[:6] == b"\xff" * 6
    assert paquete[6:] == bytes.fromhex("0223456789ab") * 16
    assert destino == ("255.255.255.255", 9)


def test_wol_rechaza_mac_invalido_y_broadcast_unicast():
    with pytest.raises(PermissionDenied, match="MAC unicast"):
        Permisos(Config(wol_mac="01:23:45:67:89:ab")).comprobar(
            "wol", SimpleNamespace()
        )
    with pytest.raises(PermissionDenied, match="broadcast"):
        Permisos(
            Config(wol_mac="02:23:45:67:89:ab", wol_broadcast="192.168.1.20")
        ).comprobar("wol", SimpleNamespace())


def test_config_hardware_usa_simulacion_y_puerto_seguros_por_defecto(tmp_path):
    (tmp_path / "settings.toml").write_text("[hardware]\nsimular = true\n")
    (tmp_path / "allowed_devices.toml").write_text(
        '[devices.cuarto]\nhost = "192.168.1.20"\nrelay_id = 1\n'
    )

    config = cargar_config(tmp_path)

    assert config.simular_hardware is True
    assert config.dispositivos["cuarto"].puerto == 8766
    assert config.dispositivos["cuarto"].token_env == "ATENEA_ESP32_TOKEN"


@pytest.mark.parametrize(
    ("accion", "ejecutor", "resultado"),
    [
        ("apagar", "_apagar_windows", "apagado programado"),
        ("suspender", "_suspender_windows", "suspension"),
    ],
)
def test_energia_simula_por_defecto_y_desacopla_ejecucion(
    monkeypatch, accion, ejecutor, resultado
):
    permisos = Permisos(Config())
    monkeypatch.setattr(
        hardware,
        ejecutor,
        lambda: pytest.fail("la simulacion no debe llamar a Windows"),
    )
    assert resultado.lower() in getattr(hardware, accion)(None, permisos).lower()

    permisos.config.simular_hardware = False
    llamadas = []
    monkeypatch.setattr(hardware, ejecutor, lambda: llamadas.append(accion))
    getattr(hardware, accion)(None, permisos)
    assert llamadas == [accion]
