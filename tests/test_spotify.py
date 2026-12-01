"""Pruebas del modulo Spotify opt-in, sin red real ni secretos en el repo."""
import json
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from api.local_server import crear_app
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos, PermissionDenied, cargar_config
from skills import spotify

pytestmark = pytest.mark.interfaz

TOKEN = "token-de-prueba"
CLIENTE = "cliente-de-prueba"
REDIRECT = "http://127.0.0.1:8765/spotify/callback"
URI_PLAYLIST = "spotify:playlist:" + "A" * 22


@pytest.fixture(autouse=True)
def archivos_aislados(tmp_path, monkeypatch):
    monkeypatch.setenv("ATENEA_SPOTIFY_TOKEN_PATH", str(tmp_path / "spotify_token.json"))


def test_cliente_esta_apagado_por_defecto():
    config = Config()

    assert config.spotify_habilitado is False
    assert config.internet_habilitado is False
    assert config.spotify_client_id == ""
    assert config.spotify_redirect_uri == REDIRECT


def test_los_flags_y_el_client_id_pueden_venir_del_entorno(tmp_path, monkeypatch):
    (tmp_path / "settings.toml").write_text(
        "[seguridad]\ninternet_habilitado = false\n"
        "[spotify]\nhabilitado = false\nclient_id = ''\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("ATENEA_INTERNET_HABILITADO", "1")
    monkeypatch.setenv("ATENEA_SPOTIFY_HABILITADO", "true")
    monkeypatch.setenv("ATENEA_SPOTIFY_CLIENT_ID", "id-desde-entorno")

    config = cargar_config(tmp_path)

    assert config.internet_habilitado is True
    assert config.spotify_habilitado is True
    assert config.spotify_client_id == "id-desde-entorno"


@pytest.mark.parametrize(
    "config",
    [
        Config(),
        Config(spotify_habilitado=True),
        Config(spotify_habilitado=True, internet_habilitado=True),
    ],
)
def test_permisos_deniegan_spotify_hasta_configurarlo_todo(config):
    with pytest.raises(PermissionDenied):
        Permisos(config).comprobar("spotify_reproducir", type("P", (), {"playlist": "Mis favoritas"})())


def test_permisos_aceptan_spotify_con_los_tres_flags():
    config = Config(
        spotify_habilitado=True,
        internet_habilitado=True,
        spotify_client_id=CLIENTE,
    )

    Permisos(config).comprobar("spotify_reproducir", type("P", (), {"playlist": "Mis favoritas"})())


def test_url_de_autorizacion_usa_pkce_y_guarda_el_estado_fuera_del_repo(tmp_path):
    url = spotify.url_autorizacion(CLIENTE, REDIRECT)
    consulta = parse_qs(urlparse(url).query)

    assert url.startswith("https://accounts.spotify.com/authorize?")
    assert consulta["response_type"] == ["code"]
    assert consulta["client_id"] == [CLIENTE]
    assert consulta["code_challenge_method"] == ["S256"]
    assert consulta["code_challenge"]
    assert consulta["state"]
    pendiente = json.loads((tmp_path / "spotify_pending.json").read_text())
    assert pendiente["estado"] == consulta["state"][0]
    assert pendiente["verificador"]
    assert "access_token" not in pendiente


def test_el_canje_rechaza_un_estado_que_no_corresponde():
    spotify.url_autorizacion(CLIENTE, REDIRECT)

    with pytest.raises(spotify.ErrorSpotify, match="no corresponde"):
        spotify.intercambiar_codigo("codigo", "estado-falso", CLIENTE, REDIRECT)


def test_el_canje_guarda_el_token_fuera_del_repo(monkeypatch, tmp_path):
    spotify.url_autorizacion(CLIENTE, REDIRECT)
    pendiente = json.loads((tmp_path / "spotify_pending.json").read_text())
    llamadas = []

    def falso_http(url, **kwargs):
        llamadas.append(url)
        return {
            "access_token": "token-secreto",
            "refresh_token": "refresco-secreto",
            "expires_in": 3600,
        }

    monkeypatch.setattr(spotify, "_http_json", falso_http)

    mensaje = spotify.intercambiar_codigo(
        "codigo-valido", pendiente["estado"], CLIENTE, REDIRECT
    )

    assert "autorizado" in mensaje.lower()
    assert llamadas == ["https://accounts.spotify.com/api/token"]
    tokens = json.loads((tmp_path / "spotify_token.json").read_text())
    assert tokens["access_token"] == "token-secreto"
    assert tokens["refresh_token"] == "refresco-secreto"
    assert not (tmp_path / "spotify_pending.json").exists()


def test_guardar_tokens_no_crea_respaldo_en_el_repositorio(monkeypatch, tmp_path):
    principal = tmp_path / "local" / "spotify_token.json"
    respaldo_legacy = tmp_path / "repo" / "data" / "spotify_token.json"
    monkeypatch.setattr(spotify, "_ruta_respaldo_tokens", lambda: respaldo_legacy)

    spotify._escribir(principal, {"access_token": "token-secreto"})

    assert principal.exists()
    assert not respaldo_legacy.exists()


def test_fallo_al_guardar_estado_de_spotify_se_reporta(monkeypatch, tmp_path):
    def falla_escritura(*_args, **_kwargs):
        raise OSError("disco lleno")

    monkeypatch.setattr(spotify.Path, "write_text", falla_escritura)

    with pytest.raises(spotify.ErrorSpotify, match="no se pudo guardar"):
        spotify._escribir(tmp_path / "spotify_token.json", {"access_token": "token"})


def test_listar_y_reproducir_playlist_de_la_biblioteca(monkeypatch):
    monkeypatch.setattr(
        spotify,
        "_http_json",
        lambda url, **kwargs: {
            "items": [{"name": "Mi Mezcla", "uri": URI_PLAYLIST}]
        }
        if "/me/playlists" in url
        else {},
    )
    monkeypatch.setattr(
        spotify,
        "_token",
        lambda cliente: "token-valido",
    )

    assert spotify.listar_playlists(CLIENTE) == [
        {"nombre": "Mi Mezcla", "uri": URI_PLAYLIST}
    ]
    mensaje = spotify.reproducir_playlist("Mi Mezcla", CLIENTE)

    assert "Mi Mezcla" in mensaje


def test_reproducir_rechaza_nombres_y_uris_invalidos(monkeypatch):
    monkeypatch.setattr(spotify, "_token", lambda cliente: "token-valido")
    monkeypatch.setattr(
        spotify,
        "_http_json",
        lambda url, **kwargs: {
            "items": [{"name": "Rara", "uri": "file:///tmp/cualquiera"}]
        },
    )

    with pytest.raises(spotify.ErrorSpotify, match="no valido"):
        spotify.reproducir_playlist("Borrar todo; rm -rf", CLIENTE)
    with pytest.raises(spotify.ErrorSpotify, match="no valida"):
        spotify.reproducir_playlist("Rara", CLIENTE)


def test_endpoint_autorizar_exige_modulo_activo(tmp_path):
    orquestador = Orquestador(
        permisos=Permisos(Config()),
        auditoria=RegistroAuditoria(tmp_path / "auditoria.jsonl"),
        origen="api",
    )
    cliente = TestClient(
        crear_app(orquestador=orquestador, token=TOKEN, dir_config=tmp_path)
    )

    respuesta = cliente.post("/spotify/autorizar", headers={"X-Atenea-Token": TOKEN})

    assert respuesta.status_code == 423


def test_endpoint_autorizar_genera_url_y_abre_navegador(tmp_path, monkeypatch):
    abiertos = []
    monkeypatch.setattr("api.local_server.webbrowser.open", lambda u: abiertos.append(u) or True)
    (tmp_path / "settings.toml").write_text(
        f"[seguridad]\ninternet_habilitado = true\n"
        f"[spotify]\nhabilitado = true\nclient_id = '{CLIENTE}'\n",
        encoding="utf-8",
    )
    orquestador = Orquestador(
        permisos=Permisos(cargar_config(tmp_path)),
        auditoria=RegistroAuditoria(tmp_path / "auditoria.jsonl"),
        origen="api",
    )
    cliente = TestClient(
        crear_app(orquestador=orquestador, token=TOKEN, dir_config=tmp_path)
    )

    respuesta = cliente.post("/spotify/autorizar", headers={"X-Atenea-Token": TOKEN})

    assert respuesta.status_code == 200
    datos = respuesta.json()
    assert "url" in datos
    assert datos["url"].startswith("https://accounts.spotify.com/authorize?")
    assert len(abiertos) == 1
    assert abiertos[0] == datos["url"]


def test_pagina_de_retorno_escapa_el_codigo(tmp_path):
    orquestador = Orquestador(
        permisos=Permisos(Config()),
        auditoria=RegistroAuditoria(tmp_path / "auditoria.jsonl"),
        origen="api",
    )
    cliente = TestClient(
        crear_app(orquestador=orquestador, token=TOKEN, dir_config=tmp_path)
    )

    respuesta = cliente.get("/spotify/callback?code=%3Cscript%3Ealert(1)%3C/script%3E&state=abc")

    assert respuesta.status_code == 200
    assert "<script>alert" not in respuesta.text
    assert "Spotify" in respuesta.text


def test_reproducir_cancion_y_agregar_a_cola(monkeypatch):
    llamadas = []

    def mock_http(url, metodo="GET", datos=None, cabeceras=None, **kwargs):
        llamadas.append((url, metodo, datos, kwargs))
        if "/search" in url:
            return {
                "tracks": {
                    "items": [
                        {
                            "uri": "spotify:track:1234567890abcdefghij",
                            "name": "Rompe",
                            "artists": [{"name": "Daddy Yankee"}],
                        }
                    ]
                }
            }
        return {}

    monkeypatch.setattr(spotify, "_http_json", mock_http)
    monkeypatch.setattr(spotify, "_token", lambda c: "token-valido")

    # 1. Reproducir canción
    msg_rep = spotify.reproducir_cancion("rompe", "daddy yankee", CLIENTE)
    assert "Rompe" in msg_rep
    assert "Daddy Yankee" in msg_rep

    # 2. Agregar a la cola
    msg_cola = spotify.agregar_cola("rompe", "daddy yankee", CLIENTE)
    assert "cola" in msg_cola
    assert "Rompe" in msg_cola
    assert any(
        "/me/player/queue" in url and opciones.get("permitir_vacio") is True
        for url, _, _, opciones in llamadas
    )

    # 3. Función general reproducir()
    p_cola = type(
        "P",
        (),
        {"cola": True, "cancion": "rompe", "artista": "daddy yankee", "playlist": ""},
    )()
    permisos = type("Perm", (), {"config": type("C", (), {"spotify_client_id": CLIENTE})()})()
    msg_gen = spotify.reproducir(p_cola, permisos)
    assert "cola" in msg_gen


def test_respuesta_vacia_del_endpoint_de_cola_es_un_exito(monkeypatch):
    class RespuestaVacia:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return b""

    monkeypatch.setattr(spotify, "urlopen", lambda *_args, **_kwargs: RespuestaVacia())

    url_cola = "https://api.spotify.com/v1/me/player/queue"
    assert spotify._http_json(url_cola, permitir_vacio=True) == {}
    with pytest.raises(spotify.ErrorSpotify, match="no pude leer"):
        spotify._http_json(url_cola)


def test_fallo_de_cola_no_se_convierte_en_busqueda_abierta(monkeypatch):
    abiertas = []
    monkeypatch.setattr(spotify, "_abrir_uri_local", lambda uri, **_kwargs: abiertas.append(uri))

    def falla_cola(*_args, **_kwargs):
        raise spotify.ErrorSpotify("Spotify devolvio 404")

    monkeypatch.setattr(spotify, "agregar_cola", falla_cola)
    parametros = type(
        "P",
        (),
        {"cola": True, "solo_abrir": False, "cancion": "rompe", "artista": "", "playlist": ""},
    )()
    permisos = type("Perm", (), {"config": type("C", (), {"spotify_client_id": CLIENTE})()})()

    with pytest.raises(spotify.ErrorSpotify, match="No pude agregar.*404"):
        spotify.reproducir(parametros, permisos)

    assert abiertas == []


def test_busqueda_spotify_no_incluye_en_spotify_ni_signos_mas(monkeypatch):
    uris: list[str] = []
    monkeypatch.setattr(spotify, "_abrir_uri_local", uris.append)

    def _falla(*_args, **_kwargs):
        raise spotify.ErrorSpotify("sin API")

    monkeypatch.setattr(spotify, "reproducir_cancion", _falla)
    parametros = type(
        "P",
        (),
        {
            "cola": False,
            "solo_abrir": False,
            "cancion": "Quiuboles Que",
            "artista": "C-Kan y Dharius en Spotify",
            "playlist": "",
        },
    )()
    permisos = type("Perm", (), {"config": type("C", (), {"spotify_client_id": ""})()})()

    mensaje = spotify.reproducir(parametros, permisos)

    assert uris == ["spotify:search:Quiuboles%20Que%20C-Kan%20y%20Dharius"]
    assert "+" not in uris[0]
    assert "en spotify" not in mensaje.lower()
    assert "C-Kan y Dharius" in mensaje


def test_reproducir_playlist_con_solo_abrir(monkeypatch):
    uris_abiertos = []
    monkeypatch.setattr(
        spotify,
        "_abrir_uri_local",
        lambda uri, reproducir_auto=False, track="": uris_abiertos.append((uri, reproducir_auto)),
    )
    monkeypatch.setattr(
        spotify, "listar_playlists", lambda c: [{"nombre": "Gym", "uri": URI_PLAYLIST}]
    )

    msg = spotify.reproducir_playlist("Gym", CLIENTE, solo_abrir=True)
    assert "Abrí la playlist Gym" in msg
    assert uris_abiertos == [(URI_PLAYLIST, False)]
