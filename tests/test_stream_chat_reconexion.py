"""La escucha del chat debe mantenerse viva sin duplicar conexiones."""
from __future__ import annotations

from skills import stream_chat


def _detener() -> None:
    stream_chat.desconectar_multiplataforma()


def test_conectar_dos_veces_no_duplica_el_hilo():
    try:
        assert stream_chat.conectar_chat("isra_210") is True
        primero = stream_chat._HILOS["twitch"]
        assert primero is not None and primero.is_alive()

        assert stream_chat.conectar_chat("isra_210") is True
        segundo = stream_chat._HILOS["twitch"]

        assert segundo is primero
    finally:
        _detener()


def test_el_supervisor_relanza_la_escucha_si_el_hilo_muere():
    try:
        stream_chat.conectar_chat("isra_210")
        viejo = stream_chat._HILOS["twitch"]
        assert viejo is not None
        stream_chat._EVENTOS["twitch"].set()
        viejo.join(timeout=2.0)
        assert not viejo.is_alive()

        stream_chat._PROXIMO_REINICIO["twitch"] = 0.0
        stream_chat._revisar_conexiones()

        nuevo = stream_chat._HILOS["twitch"]
        assert nuevo is not None
        assert nuevo is not viejo
        assert nuevo.is_alive()
    finally:
        _detener()


def test_el_supervisor_no_reconecta_si_el_usuario_desconecto():
    stream_chat.conectar_chat("isra_210")
    _detener()
    assert stream_chat._HILOS["twitch"] is None

    stream_chat._revisar_conexiones()

    assert stream_chat._HILOS["twitch"] is None


def test_los_canales_quedan_aislados_entre_pruebas():
    """El fixture de pruebas no debe tocar config/stream_chat.json."""
    assert stream_chat._CANALES == {"twitch": "", "kick": "", "tiktok": ""}


def test_estado_no_confunde_fallo_de_consulta_con_offline():
    assert stream_chat._estado_por_vivo(True) == "en vivo"
    assert stream_chat._estado_por_vivo(False) == "offline"
    assert stream_chat._estado_por_vivo(None) == "conectado"


def test_twitch_sin_servicio_de_consulta_no_marca_offline(monkeypatch):
    import urllib.request

    def _sin_red(*_args, **_kwargs):
        raise OSError("sin red")

    monkeypatch.setattr(urllib.request, "urlopen", _sin_red)

    assert stream_chat._twitch_esta_en_vivo("isra_210") is None


def test_el_estado_no_pisa_la_conexion_cuando_no_se_puede_verificar(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(stream_chat, "_estado_vivo", lambda plat, canal: None)
    stream_chat._ESTADOS["twitch"] = "conectado"
    monkeypatch.setattr(
        stream_chat, "_HILOS", {"twitch": SimpleNamespace(is_alive=lambda: True)}
    )

    stream_chat._actualizar_estado_vivo("twitch", "isra_210")

    assert stream_chat._ESTADOS["twitch"] == "conectado"


def test_el_vigilante_si_actualiza_cuando_conoce_el_estado(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(stream_chat, "_estado_vivo", lambda plat, canal: False)
    stream_chat._ESTADOS["kick"] = "conectado"
    monkeypatch.setattr(
        stream_chat, "_HILOS", {"kick": SimpleNamespace(is_alive=lambda: True)}
    )

    stream_chat._actualizar_estado_vivo("kick", "isra-210")

    assert stream_chat._ESTADOS["kick"] == "offline"


def test_twitch_gql_detecta_en_vivo_y_offline(monkeypatch):
    import io
    import json
    import urllib.request

    class _Resp:
        def __init__(self, payload: dict):
            self._buf = io.BytesIO(json.dumps(payload).encode("utf-8"))

        def read(self):
            return self._buf.read()

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *_a, **_kw: _Resp(
            {"data": {"user": {"stream": {"id": "12345", "type": "live"}}}}
        ),
    )
    assert stream_chat._twitch_esta_en_vivo("isra_210") is True

    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *_a, **_kw: _Resp({"data": {"user": {"stream": None}}}),
    )
    assert stream_chat._twitch_esta_en_vivo("isra_210") is False


def test_alertas_twitch_bits_subs_y_follow():
    stream_chat._BUFFER_CHAT.clear()
    stream_chat._BUFFER_ALERTAS.clear()

    # Bits / Cheer
    assert stream_chat._procesar_linea_twitch(
        "@bits=500;display-name=Carlos :carlos!carlos@carlos.tmi.twitch.tv PRIVMSG #isra_210 :Cheer500 buen gol!"
    )
    # Resub
    assert stream_chat._procesar_linea_twitch(
        "@display-name=Sofi;msg-id=resub;msg-param-cumulative-months=4;msg-param-sub-plan=1000 :tmi.twitch.tv USERNOTICE #isra_210 :aguante el stream"
    )
    # Gift sub
    assert stream_chat._procesar_linea_twitch(
        "@display-name=Luis;msg-id=subgift;msg-param-recipient-display-name=Ana;msg-param-sub-plan=1000 :tmi.twitch.tv USERNOTICE #isra_210"
    )
    # Follow anunciado por bot
    assert stream_chat._procesar_linea_twitch(
        "@display-name=StreamElements :streamelements!se@se.tmi.twitch.tv PRIVMSG #isra_210 :@Marco just followed!"
    )

    alertas = stream_chat.obtener_alertas_recientes(limite=10)
    assert len(alertas) == 4
    assert alertas[0]["tipo"] == "donacion"
    assert alertas[0]["usuario"] == "Carlos"
    assert "500 Bits" in alertas[0]["texto"]
    assert alertas[0]["meta"]["valor"] == "500 Bits"

    assert alertas[1]["tipo"] == "donacion"
    assert alertas[1]["usuario"] == "Sofi"
    assert "4 meses" in alertas[1]["texto"]

    assert alertas[2]["tipo"] == "donacion"
    assert alertas[2]["usuario"] == "Luis"
    assert "Ana" in alertas[2]["texto"]

    assert alertas[3]["tipo"] == "seguidor"
    assert alertas[3]["usuario"] == "Marco"


def test_alertas_kick_kicks_subs_y_follow():
    stream_chat._BUFFER_CHAT.clear()
    stream_chat._BUFFER_ALERTAS.clear()

    # Kicks gifted
    stream_chat._procesar_push_kick({
        "push": {
            "pub": {
                "data": {
                    "event": "KicksGifted",
                    "data": {
                        "sender": {"username": "Mateo"},
                        "gift": {"name": "Cohete", "amount": 250},
                        "message": "para las skins",
                    },
                }
            }
        }
    })
    # Gifted subs
    stream_chat._procesar_push_kick({
        "push": {
            "pub": {
                "data": {
                    "event": "App\\Events\\GiftedSubscriptionsEvent",
                    "data": {
                        "gifter_username": "Valeria",
                        "gifted_usernames": ["Uno", "Dos", "Tres"],
                    },
                }
            }
        }
    })
    # Follow
    stream_chat._procesar_push_kick({
        "push": {
            "pub": {
                "data": {
                    "event": "App\\Events\\FollowersUpdated",
                    "data": {"username": "Diego"},
                }
            }
        }
    })

    alertas = stream_chat.obtener_alertas_recientes(limite=10)
    assert len(alertas) == 3
    assert alertas[0]["plataforma"] == "kick"
    assert alertas[0]["tipo"] == "donacion"
    assert alertas[0]["usuario"] == "Mateo"
    assert "Cohete" in alertas[0]["texto"] and "250 Kicks" in alertas[0]["texto"]
    assert alertas[1]["usuario"] == "Valeria" and "3 suscripciones" in alertas[1]["texto"]
    assert alertas[2]["tipo"] == "seguidor" and alertas[2]["usuario"] == "Diego"
