import base64
import json
from email import policy
from email.parser import BytesParser
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from api.local_server import crear_app
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos, cargar_config
from core.schemas import Nivel, validar
from skills import gmail


@pytest.fixture
def gmail_local(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("ATENEA_GMAIL_CLIENT_ID", "client-id-test")
    monkeypatch.setenv(
        "ATENEA_GMAIL_TOKEN_PATH", str(tmp_path / "local" / "gmail_token.json")
    )
    return tmp_path


def test_oauth_genera_pkce_y_guarda_el_estado_local(gmail_local):
    url = gmail.url_autorizacion()
    query = parse_qs(urlparse(url).query)

    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert query["client_id"] == ["client-id-test"]
    assert query["code_challenge_method"] == ["S256"]
    assert query["state"]
    assert set(query["scope"][0].split()) == set(gmail._SCOPES)
    assert query["include_granted_scopes"] == ["false"]

    pending = gmail_local / "local" / "Atenea" / "gmail_pending.json"
    saved = json.loads(pending.read_text(encoding="utf-8"))
    assert saved["state"] == query["state"][0]
    assert saved["verifier"]
    assert "access_token" not in saved


def test_oauth_rechaza_estado_incorrecto(gmail_local):
    gmail.url_autorizacion()

    with pytest.raises(gmail.ErrorGmail, match="no corresponde"):
        gmail.intercambiar_codigo("code", "wrong-state")


def test_oauth_guarda_tokens_fuera_del_repositorio(gmail_local, monkeypatch):
    gmail.url_autorizacion()
    pending_path = gmail_local / "local" / "Atenea" / "gmail_pending.json"
    pending = json.loads(pending_path.read_text(encoding="utf-8"))
    monkeypatch.setattr(
        gmail,
        "_post_form",
        lambda *_args, **_kwargs: {
            "access_token": "access-token-test",
            "refresh_token": "refresh-token-test",
            "expires_in": 3600,
            "scope": " ".join(gmail._SCOPES),
        },
    )

    message = gmail.intercambiar_codigo("code", pending["state"])

    token_file = gmail_local / "local" / "gmail_token.json"
    saved = json.loads(token_file.read_text(encoding="utf-8"))
    assert "conectado" in message.lower()
    assert saved["access_token"] == "access-token-test"
    assert saved["refresh_token"] == "refresh-token-test"
    assert not pending_path.exists()


def test_token_expirado_se_renueva_y_persiste(gmail_local, monkeypatch):
    gmail._escribir_json(
        gmail._ruta_tokens(),
        {
            "access_token": "expired-token",
            "refresh_token": "refresh-token",
            "expires_at": 0,
        },
    )
    llamada = {}

    def fake_post(url, values):
        llamada.update({"url": url, "values": values})
        return {"access_token": "new-access-token", "expires_in": 3600}

    monkeypatch.setattr(gmail, "_post_form", fake_post)

    assert gmail._access_token() == "new-access-token"
    saved = json.loads(gmail._ruta_tokens().read_text(encoding="utf-8"))
    assert llamada["values"]["refresh_token"] == "refresh-token"
    assert saved["access_token"] == "new-access-token"
    assert saved["refresh_token"] == "refresh-token"


def test_estado_reporta_token_local_corrupto(gmail_local):
    token_file = gmail._ruta_tokens()
    token_file.parent.mkdir(parents=True)
    token_file.write_text("{", encoding="utf-8")

    estado = gmail.estado()

    assert estado["configurado"] is True
    assert estado["autorizado"] is False
    assert "no se puede leer" in estado["error"]


def test_busqueda_devuelve_metadatos_y_fragmento_sin_superar_limite(monkeypatch):
    calls = []

    def fake_api(path, **_kwargs):
        calls.append(path)
        if path.startswith("messages?"):
            return {
                "messages": [
                    {"id": "message_1", "threadId": "thread_1"},
                    {"id": "message_2", "threadId": "thread_2"},
                ],
                "resultSizeEstimate": 2,
            }
        return {
            "payload": {
                "headers": [
                    {"name": "From", "value": "sender@example.com"},
                    {"name": "Subject", "value": "Hola"},
                    {"name": "Date", "value": "Mon, 1 Jan 2024 12:00:00 +0000"},
                ]
            },
            "snippet": "Fragmento del correo",
        }

    monkeypatch.setattr(gmail, "_api_json", fake_api)
    resultado = gmail.buscar_correos(
        type("Parametros", (), {"consulta": "from:example.com", "max_resultados": 20})()
    )

    assert len(resultado["resultados"]) == 2
    assert resultado["resultados"][0]["de"] == "sender@example.com"
    assert resultado["resultados"][0]["asunto"] == "Hola"
    assert resultado["resultados"][0]["fragmento"] == "Fragmento del correo"
    assert len(calls) == 3


def test_leer_correo_extrae_texto_plano_y_no_adjuntos(monkeypatch):
    def encoded(text):
        return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")

    monkeypatch.setattr(
        gmail,
        "_api_json",
        lambda *_args, **_kwargs: {
            "payload": {
                "headers": [{"name": "Subject", "value": "Tema"}],
                "parts": [
                    {
                        "mimeType": "text/plain",
                        "body": {"data": encoded("Contenido legible")},
                    },
                    {
                        "mimeType": "text/plain",
                        "filename": "archivo.txt",
                        "body": {"data": encoded("No incluir")},
                    },
                ],
            }
        },
    )

    resultado = gmail.leer_correo(type("Parametros", (), {"mensaje_id": "id_123"})())

    assert resultado["correo"]["asunto"] == "Tema"
    assert resultado["correo"]["cuerpo"] == "Contenido legible"
    assert "No incluir" not in resultado["correo"]["cuerpo"]


def test_enviar_construye_correo_exactamente_y_reporta_id(monkeypatch):
    contenido = {}

    def fake_api(path, *, method, payload):
        contenido["path"] = path
        contenido["method"] = method
        raw = payload["raw"]
        contenido["mensaje"] = BytesParser(policy=policy.default).parsebytes(
            base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
        )
        return {"id": "sent_message_id"}

    monkeypatch.setattr(gmail, "_api_json", fake_api)
    parametros = validar(
        "gmail_enviar",
        {
            "destinatario": "persona@example.com",
            "asunto": "Asunto exacto",
            "cuerpo": "Primera línea\nSegunda línea",
        },
    )

    resultado = gmail.enviar_correo(parametros)

    assert contenido["path"] == "messages/send"
    assert contenido["method"] == "POST"
    assert contenido["mensaje"]["To"] == "persona@example.com"
    assert contenido["mensaje"]["Subject"] == "Asunto exacto"
    assert contenido["mensaje"].get_content() == "Primera línea\nSegunda línea\n"
    assert resultado["mensaje_id"] == "sent_message_id"


def test_auditoria_redacta_buscadores_y_contenido_de_correo(tmp_path):
    auditoria = RegistroAuditoria(tmp_path / "audit.jsonl")
    orquestador = Orquestador(
        permisos=Permisos(Config(internet_habilitado=True)),
        auditoria=auditoria,
        origen="test",
    )

    orquestador.auditar(
        accion="gmail_buscar",
        parametros={"consulta": "from:persona@example.com", "max_resultados": 5},
        nivel=1,
        decision="aceptada",
        resultado="resultados",
    )
    orquestador.auditar(
        accion="gmail_enviar",
        parametros={
            "destinatario": "persona@example.com",
            "asunto": "Confidencial",
            "cuerpo": "Contenido confidencial",
        },
        nivel=3,
        decision="pendiente_confirmacion",
        resultado="preview",
    )
    serialized = (tmp_path / "audit.jsonl").read_text(encoding="utf-8")

    assert "from:persona@example.com" not in serialized
    assert "Confidencial" not in serialized
    assert "Contenido confidencial" not in serialized
    assert "persona@example.com" not in serialized
    assert "longitud_cuerpo" in serialized


def test_enviar_siempre_exige_confirmacion_incluso_en_modo_desarrollador(
    monkeypatch, tmp_path
):
    monkeypatch.setattr("core.permissions._modo_desarrollador_activo", lambda: True)
    calls = []
    orquestador = Orquestador(
        permisos=Permisos(Config(internet_habilitado=True, modo_estricto=False)),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        ejecutor=lambda *args: calls.append(args)
        or {
            "enviado": True,
            "mensaje_id": "sent-id",
            "destinatario": "persona@example.com",
            "asunto": "Hola",
        },
    )
    propuesta = {
        "accion": "gmail_enviar",
        "parametros": {
            "destinatario": "persona@example.com",
            "asunto": "Hola",
            "cuerpo": "Mensaje",
        },
    }

    resultado = orquestador.ejecutar_propuesta(propuesta)

    assert resultado.decision == "sin_confirmacion"
    assert calls == []
    assert Permisos(Config()).exige_confirmacion(Nivel.N3, "gmail_enviar") is True
    aprobado = orquestador.ejecutar_propuesta(
        propuesta,
        confirmador=lambda *_args: "sí",
    )
    assert aprobado.decision == "aceptada"
    assert [llamada[0] for llamada in calls] == ["gmail_enviar"]


def test_validadores_rechazan_asunto_con_salto_de_linea():
    with pytest.raises(ValueError):
        validar(
            "gmail_enviar",
            {
                "destinatario": "persona@example.com",
                "asunto": "asunto\r\nBcc: otro@example.com",
                "cuerpo": "Hola",
            },
        )


def test_api_gmail_autorizar_y_callback_sin_exponer_codigo(tmp_path, monkeypatch):
    settings = tmp_path / "settings.toml"
    settings.write_text(
        "[seguridad]\ninternet_habilitado = true\n",
        encoding="utf-8",
    )
    orquestador = Orquestador(
        permisos=Permisos(cargar_config(tmp_path)),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        origen="api",
    )
    client = TestClient(
        crear_app(orquestador=orquestador, token="test-token", dir_config=tmp_path)
    )
    opened = []
    monkeypatch.setattr(gmail, "url_autorizacion", lambda: "https://accounts.google.test/auth")
    monkeypatch.setattr(
        "api.local_server.webbrowser.open",
        lambda url: opened.append(url) or True,
    )

    response = client.post(
        "/gmail/autorizar",
        headers={"X-Atenea-Token": "test-token"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "url": "https://accounts.google.test/auth",
        "abierto": True,
    }
    assert opened == ["https://accounts.google.test/auth"]

    envio = client.post(
        "/ejecutar",
        headers={"X-Atenea-Token": "test-token"},
        json={
            "accion": "gmail_enviar",
            "parametros": {
                "destinatario": "persona@example.com",
                "asunto": "Asunto visible",
                "cuerpo": "Cuerpo visible",
            },
        },
    )
    assert envio.status_code == 200
    assert envio.json()["decision"] == "pendiente_confirmacion"
    assert "persona@example.com" in envio.json()["mensaje"]
    assert "Asunto visible" in envio.json()["mensaje"]
    assert "Cuerpo visible" in envio.json()["mensaje"]

    monkeypatch.setattr(
        gmail,
        "intercambiar_codigo",
        lambda code, state: "Gmail conectado" if (code, state) == ("secret-code", "state") else "",
    )
    callback = client.get("/gmail/callback?code=secret-code&state=state")

    assert callback.status_code == 200
    assert "Gmail conectado" in callback.text
    assert "secret-code" not in callback.text
