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
