"""Pruebas de los endpoints locales usados por Atenea."""
import json

import pytest
from fastapi.testclient import TestClient

from api.local_server import crear_app
from core import config_panel
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import RAIZ, Config, Permisos
from core.schemas import Propuesta

pytestmark = pytest.mark.interfaz

TOKEN = "token-de-prueba"
CABECERA = {"X-Atenea-Token": TOKEN}


class CerebroFalso:
    """Propuesta fija para probar la API sin depender del clasificador H4."""

    def __init__(self, propuesta: Propuesta) -> None:
        self.propuesta = propuesta
        self.veces = 0

    def interpretar(self, texto: str) -> Propuesta:
        self.veces += 1
        return self.propuesta


def _cliente(tmp_path, propuesta: Propuesta | None = None, config=None):
    ejecutadas = []
    orquestador = Orquestador(
        permisos=Permisos(config or Config()),
        auditoria=RegistroAuditoria(tmp_path / "auditoria.jsonl"),
        cerebro=CerebroFalso(propuesta or Propuesta(accion="conversacion", parametros={"texto": "hola"})),
        ejecutor=lambda accion, parametros, permisos: ejecutadas.append(accion) or "hecho",
        origen="api",
    )
    cliente = TestClient(
        crear_app(orquestador=orquestador, token=TOKEN, dir_config=tmp_path)
    )
    return cliente, orquestador, ejecutadas


def test_la_interfaz_web_y_sus_recursos_no_se_publican(tmp_path):
    cliente, _, _ = _cliente(tmp_path)

    assert cliente.get("/panel").status_code == 404
    assert cliente.get("/panel/manifest.webmanifest").status_code == 404
    assert cliente.get("/panel/sw.js").status_code == 404


def test_toda_llamada_de_datos_exige_token(tmp_path):
    cliente, _, _ = _cliente(tmp_path)

    for metodo, ruta in (
        ("get", "/configuracion"),
        ("post", "/chat"),
        ("post", "/spotify/autorizar"),
    ):
        if metodo == "post":
            respuesta = cliente.post(ruta, json={})
        else:
            respuesta = cliente.get(ruta)
        assert respuesta.status_code == 401, ruta


def test_chat_n0_responde_sin_confirmacion(tmp_path):
    cliente, _, ejecutadas = _cliente(tmp_path)

    respuesta = cliente.post(
        "/chat", json={"texto": "hola"}, headers=CABECERA
    ).json()

    assert respuesta["ok"] is True
    assert respuesta["decision"] == "aceptada"
    assert "id" not in respuesta
    assert ejecutadas == []


def test_chat_n2_queda_pendiente_y_se_confirma(tmp_path):
    """N2 queda pendiente (politica 2026-12-18: N2 exige 1 confirmacion)."""
    propuesta = Propuesta(
        accion="grabar_pantalla", parametros={"accion": "iniciar", "motor": "ffmpeg"}
    )
    cliente, _, ejecutadas = _cliente(tmp_path, propuesta)

    pendiente = cliente.post("/chat", json={"texto": "graba la pantalla"}, headers=CABECERA).json()

    assert pendiente["decision"] == "pendiente_confirmacion"
    assert pendiente["nivel"] == 2
    assert pendiente["confirmaciones_requeridas"] == 1
    assert ejecutadas == []

    confirmada = cliente.post(
        "/confirmar", json={"id": pendiente["id"], "respuesta": "s"}, headers=CABECERA
    ).json()

    assert confirmada["ok"] is True
    assert ejecutadas == ["grabar_pantalla"]


def test_confirmacion_en_otro_chat_no_consume_la_pendiente(tmp_path):
    propuesta = Propuesta(
        accion="grabar_pantalla", parametros={"accion": "iniciar", "motor": "ffmpeg"}
    )
    cliente, _, ejecutadas = _cliente(tmp_path, propuesta)
    chat_a = cliente.post(
        "/chats", json={"titulo": "A"}, headers=CABECERA
    ).json()["chat"]["id"]
    chat_b = cliente.post(
        "/chats", json={"titulo": "B"}, headers=CABECERA
    ).json()["chat"]["id"]

    pendiente_a = cliente.post(
        "/chat",
        json={"chat_id": chat_a, "texto": "graba la pantalla"},
        headers=CABECERA,
    ).json()
    respuesta_b = cliente.post(
        "/chat",
        json={"chat_id": chat_b, "texto": "s"},
        headers=CABECERA,
    ).json()

    assert pendiente_a["decision"] == "pendiente_confirmacion"
    assert respuesta_b["decision"] == "pendiente_confirmacion"
    assert ejecutadas == []
    confirmada_a = cliente.post(
        "/confirmar",
        json={"id": pendiente_a["id"], "respuesta": "s"},
        headers=CABECERA,
    ).json()
    assert confirmada_a["ok"] is True
    assert ejecutadas == ["grabar_pantalla"]


def test_chat_n2_guarda_la_confirmacion_que_atenea_habla(tmp_path):
    """Regresion: Atenea hablaba la confirmacion pero no aparecia en el chat."""
    propuesta = Propuesta(
        accion="grabar_pantalla", parametros={"accion": "iniciar", "motor": "ffmpeg"}
    )
    cliente, _, _ = _cliente(tmp_path, propuesta)

    pendiente = cliente.post("/chat", json={"texto": "graba la pantalla"}, headers=CABECERA).json()

    assert pendiente["decision"] == "pendiente_confirmacion"
    assert pendiente.get("chat_id")
    assert pendiente.get("mensaje_id")
    chats = cliente.get("/chats", headers=CABECERA).json()["chats"]
    assert chats
    datos = cliente.get(f"/chats/{chats[0]['id']}", headers=CABECERA).json()
    assert any(
        m.get("rol") == "assistant" and m.get("texto") == pendiente["mensaje"]
        for m in datos["mensajes"]
    )


def test_confirmacion_de_cambios_de_proyecto_muestra_diff(tmp_path):
    proyecto = tmp_path / "repo"
    proyecto.mkdir()
    (proyecto / "main.py").write_text("valor = 1\n", encoding="utf-8")
    propuesta = Propuesta(
        accion="aplicar_cambios_proyecto",
        parametros={
            "carpeta": str(proyecto),
            "cambios": [{"ruta_relativa": "main.py", "contenido": "valor = 2\n"}],
        },
    )
    config = Config(modo_estricto=False, carpetas=[proyecto])
    cliente, _, ejecutadas = _cliente(tmp_path, propuesta, config)

    pendiente = cliente.post(
        "/chat", json={"texto": "cambia valor"}, headers=CABECERA
    ).json()

    assert pendiente["decision"] == "pendiente_confirmacion"
    assert "-valor = 1" in pendiente["mensaje"]
    assert "+valor = 2" in pendiente["mensaje"]
    assert ejecutadas == []


def test_chat_confirmar_con_no_no_ejecuta(tmp_path):
    propuesta = Propuesta(
        accion="grabar_pantalla", parametros={"accion": "iniciar", "motor": "ffmpeg"}
    )
    cliente, _, ejecutadas = _cliente(tmp_path, propuesta)
    pendiente = cliente.post("/chat", json={"texto": "graba la pantalla"}, headers=CABECERA).json()

    respuesta = cliente.post(
        "/confirmar", json={"id": pendiente["id"], "respuesta": "n"}, headers=CABECERA
    ).json()

    assert respuesta["decision"] == "sin_confirmacion"
    assert ejecutadas == []


def test_el_alta_de_apps_solo_existe_con_confirmacion_humana(tmp_path):
    cliente, orquestador, _ = _cliente(tmp_path)

    sin_confirmar = cliente.post(
        "/configuracion/apps",
        json={"app": "spotify", "ejecutable": "spotify.exe"},
        headers=CABECERA,
    )
    assert sin_confirmar.status_code == 400

    aceptada = cliente.post(
        "/configuracion/apps",
        json={"app": "spotify", "ejecutable": "spotify.exe", "confirmar": True},
        headers=CABECERA,
    )
    assert aceptada.status_code == 200
    assert aceptada.json()["apps"]["spotify"] == "spotify.exe"
    assert orquestador.permisos.config.apps["spotify"] == "spotify.exe"
    auditadas = [linea["accion"] for linea in RegistroAuditoria(tmp_path / "auditoria.jsonl").leer()]
    assert "_configuracion_apps" in auditadas


def test_la_baja_de_apps_tambien_exige_confirmacion(tmp_path):
    cliente, _, _ = _cliente(tmp_path)
    cliente.post(
        "/configuracion/apps",
        json={"app": "spotify", "ejecutable": "spotify.exe", "confirmar": True},
        headers=CABECERA,
    )

    baja = cliente.post(
        "/configuracion/apps",
        json={"app": "spotify", "quitar": True, "confirmar": True},
        headers=CABECERA,
    )

    assert baja.status_code == 200
    assert "spotify" not in baja.json()["apps"]


def test_el_toggle_multimedia_se_guarda_y_relaja_solo_n1(tmp_path):
    (tmp_path / "settings.toml").write_text(
        "[seguridad]\nmodo_estricto = true\n"
        "[multimedia]\nsin_confirmacion = false\n",
        encoding="utf-8",
    )
    propuesta = Propuesta(
        accion="control_multimedia", parametros={"accion": "bajar_volumen"}
    )
    cliente, orquestador, ejecutadas = _cliente(tmp_path, propuesta)

    sin_confirmar = cliente.post(
        "/configuracion/multimedia",
        json={"sin_confirmacion": True},
        headers=CABECERA,
    )
    assert sin_confirmar.status_code == 400

    guardado = cliente.post(
        "/configuracion/multimedia",
        json={"sin_confirmacion": True, "confirmar": True},
        headers=CABECERA,
    )
    assert guardado.status_code == 200
    assert orquestador.permisos.config.multimedia_sin_confirmacion is True
    assert "sin_confirmacion = true" in (tmp_path / "settings.toml").read_text()

    respuesta = cliente.post(
        "/chat", json={"texto": "baja el volumen"}, headers=CABECERA
    ).json()
    assert respuesta["ok"] is True
    assert "id" not in respuesta
    assert ejecutadas == ["control_multimedia"]


def test_la_configuracion_expone_estado_sin_secretos(tmp_path):
    cliente, _, _ = _cliente(tmp_path)

    datos = cliente.get("/configuracion", headers=CABECERA).json()

    assert datos["apps"] == {}
    assert datos["propuestas"] == {}
    assert datos["multimedia_sin_confirmacion"] is False
    assert datos["spotify"]["habilitado"] is False
    assert "client_id" not in datos["spotify"]
    assert "access_token" not in json.dumps(datos)


def test_el_token_local_se_crea_una_sola_vez(tmp_path, monkeypatch):
    ruta = tmp_path / "token.txt"
    monkeypatch.setenv("ATENEA_TOKEN_PATH", str(ruta))

    primero = config_panel.crear_token_local()
    segundo = config_panel.crear_token_local()

    assert config_panel.ruta_token_local() == ruta
    assert primero
    assert primero == segundo == config_panel.leer_token_local()
    assert ruta.read_text(encoding="utf-8").strip() == primero


def test_el_icono_inicia_solo_la_app_nativa():
    lanzador = (RAIZ / "scripts" / "iniciar_atenea.ps1").read_text(encoding="utf-8")

    assert 'Start-Process -FilePath $pythonw -ArgumentList "-m", "app.desktop_app"' in lanzador
    assert "127.0.0.1:8765/panel" not in lanzador
    assert "--app=" not in lanzador
    assert "msedge.exe" not in lanzador
    assert "chrome.exe" not in lanzador
    assert (RAIZ / "app" / "assets" / "icon-atenea.ico").is_file()
    assert (RAIZ / "app" / "assets" / "icon.ico").is_file()


def test_el_icono_enfoca_la_ventana_existente_sin_duplicarla():
    lanzador = (RAIZ / "scripts" / "iniciar_atenea.ps1").read_text(encoding="utf-8")
    modulo = (RAIZ / "scripts" / "identidad_barra.ps1").read_text(encoding="utf-8")

    assert "MainWindowHandle" in lanzador
    assert "MainWindowTitle" in lanzador
    assert '"Atenea"' in lanzador
    assert "SetForegroundWindow" in modulo
    assert "ShowWindow" in modulo
    assert "AppActivate" in lanzador
    assert lanzador.index("MainWindowTitle") < lanzador.index(
        'Start-Process -FilePath $pythonw -ArgumentList "-m", "app.desktop_app"'
    )


def test_el_lanzador_comprueba_instancia_antes_de_arrancar_nada():
    lanzador = (RAIZ / "scripts" / "iniciar_atenea.ps1").read_text(encoding="utf-8")

    assert "function Test-AteneaYaArrancada" in lanzador
    assert r"^(python|pythonw)\.exe$" in lanzador
    comprobacion = lanzador.index("function Test-AteneaYaArrancada")
    arranque_api = lanzador.index("Start-Process -FilePath $python ")
    arranque_gui = lanzador.index('Start-Process -FilePath $pythonw -ArgumentList "-m", "app.desktop_app"')

    assert comprobacion < arranque_api < arranque_gui

    rama_ya_arrancada = lanzador[
        lanzador.index("if (Test-AteneaYaArrancada)") : lanzador.index("if (-not (Test-AteneaActiva))")
    ]
    assert "Start-Process" not in rama_ya_arrancada
    assert "return" in rama_ya_arrancada


def test_todos_los_accesos_pasan_por_el_lanzador_con_comprobacion():
    vbs = (RAIZ / "scripts" / "iniciar_atenea.vbs").read_text(encoding="utf-8")
    configurador = (RAIZ / "scripts" / "configurar_atenea.ps1").read_text(encoding="utf-8")

    assert "iniciar_atenea.ps1" in vbs
    assert "-m app.desktop_app" not in vbs
    assert '-File `"$lanzador`"' in configurador
    assert "-m app.desktop_app" not in configurador


def test_la_barra_de_tareas_usa_una_sola_identidad_para_atenea():
    modulo = (RAIZ / "scripts" / "identidad_barra.ps1").read_text(encoding="utf-8")
    lanzador = (RAIZ / "scripts" / "iniciar_atenea.ps1").read_text(encoding="utf-8")
    configurador = (RAIZ / "scripts" / "configurar_atenea.ps1").read_text(encoding="utf-8")

    assert "Atenea.App.1" in modulo
    assert "9F4C2855-9F79-4B39-A8D0-E5D1DE82D259" in modulo
    assert "SHGetPropertyStoreForWindow" in modulo
    assert "SHGetPropertyStoreFromParsingName" in modulo
    assert "SHChangeNotify" in modulo
    assert "Set-AteneaAumidEnFijados" in modulo
    assert "identidad_barra.ps1" in lanzador
    assert "Set-AteneaAumidEnAtajo" in lanzador
    assert "Set-AteneaAumidEnVentana" in lanzador
    assert "Set-AteneaAumidEnFijados" in lanzador
    assert "identidad_barra.ps1" in configurador
    assert "Set-AteneaAumidEnAtajo" in configurador
    assert "Set-AteneaAumidEnFijados" in configurador


def test_cerrar_servidor_exige_token_y_no_apaga_bajo_testclient(tmp_path):
    cliente, _, _ = _cliente(tmp_path)

    assert cliente.post("/servidor/salir").status_code == 401
    respuesta = cliente.post("/servidor/salir", headers=CABECERA)

    assert respuesta.status_code == 200
    assert "segundo plano" in respuesta.json()["mensaje"]


def test_api_proyectos_crear_y_borrar(tmp_path):
    cliente, _, _ = _cliente(tmp_path)
    crear = cliente.post(
        "/proyectos",
        headers=CABECERA,
        json={"nombre": "Stream Alpha", "carpeta": "C:\\Streams\\Alpha"}
    )
    assert crear.status_code == 200
    pid = crear.json()["proyecto"]["id"]

    # Listar proyectos
    lista = cliente.get("/proyectos", headers=CABECERA)
    assert lista.status_code == 200
    ids = [p["id"] for p in lista.json()["proyectos"]]
    assert pid in ids

    # Borrar proyecto
    borrar = cliente.delete(f"/proyectos/{pid}", headers=CABECERA)
    assert borrar.status_code == 200
    assert borrar.json()["ok"] is True

    # Comprobar que ya no existe
    lista2 = cliente.get("/proyectos", headers=CABECERA)
    ids2 = [p["id"] for p in lista2.json()["proyectos"]]
    assert pid not in ids2


def test_overlay_chat_expone_entradas_tiktok_y_colores(tmp_path):
    """El overlay OBS recibe el tipo de evento y el color por usuario."""
    from skills.stream_chat import _BUFFER_CHAT, registrar_mensaje_chat

    _BUFFER_CHAT.clear()
    try:
        registrar_mensaje_chat("ana", "hola", plataforma="tiktok")
        registrar_mensaje_chat(
            "luis", "se unió al directo", plataforma="tiktok", tipo="entrada"
        )
        cliente, _, _ = _cliente(tmp_path)

        html = cliente.get("/overlay/chat").text
        assert "color_usuario" in html
        assert ".msg.entrada" in html
        assert "join-text" in html
        assert "tipo === \"entrada\"" in html

        datos = cliente.get("/overlay/chat/mensajes").json()
        ultimo = datos["mensajes"][-1]
        assert ultimo["tipo"] == "entrada"
        assert ultimo["usuario"] == "luis"
        assert ultimo["color_usuario"].startswith("hsl(")
    finally:
        _BUFFER_CHAT.clear()


def test_api_overlay_y_config_voz(tmp_path):
    cliente, _, _ = _cliente(tmp_path)

    # Configuración de voz con Push-to-talk capturado (ej: ctrl+p) y sensibilidad de overlay
    resp_voz = cliente.post(
        "/configuracion/voz",
        headers=CABECERA,
        json={
            "push_to_talk": True,
            "push_to_talk_modo": "hold",
            "push_to_talk_tecla": "ctrl+p",
            "overlay_posicion": "top-center",
            "overlay_sensibilidad": 16,
            "confirmar": True,
        }
    )
    assert resp_voz.status_code == 200

    cfg = cliente.get("/configuracion", headers=CABECERA).json()
    voz = cfg["voz"].get("voz", cfg["voz"])
    assert voz["push_to_talk_modo"] == "hold"
    assert voz["push_to_talk_tecla"] == "ctrl+p"
    assert voz["overlay_posicion"] == "top-center"
    assert voz["overlay_sensibilidad"] == 16

    # Control de overlay
    cerrar = cliente.post("/voz/overlay/cerrar", headers=CABECERA)
    assert cerrar.status_code == 200
    assert cerrar.json()["ok"] is True

    # Desvincular Spotify
    desv = cliente.post("/spotify/desvincular", headers=CABECERA)
    assert desv.status_code == 200
    assert desv.json()["ok"] is True

    # Estado de OBS sin OBS abierto (fallback seguro)
    obs = cliente.get("/obs/estado", headers=CABECERA).json()
    assert "conectado" in obs
    assert "escenas" in obs

    # Configuración de sistema: inicio con Windows (aislado para no tocar el registro real)
    from core import config_panel as _cp_sis

    estado_falso = {"win": False}
    orig_consultar = _cp_sis.consultar_inicio_windows
    orig_configurar = _cp_sis.configurar_inicio_windows
    _cp_sis.consultar_inicio_windows = lambda: estado_falso["win"]
    _cp_sis.configurar_inicio_windows = lambda act: (estado_falso.__setitem__("win", bool(act)) or bool(act))
    try:
        r_sis = cliente.get("/configuracion/sistema", headers=CABECERA)
        assert r_sis.status_code == 200
        assert "sistema" in r_sis.json()
        assert "iniciar_con_windows" in r_sis.json()["sistema"]

        # Modificar inicio con Windows
        r_post_sis = cliente.post(
            "/configuracion/sistema",
            headers=CABECERA,
            json={"confirmar": True, "iniciar_con_windows": False},
        )
        assert r_post_sis.status_code == 200
        assert r_post_sis.json()["ok"] is True
        assert r_post_sis.json()["sistema"]["iniciar_con_windows"] is False
    finally:
        _cp_sis.consultar_inicio_windows = orig_consultar
        _cp_sis.configurar_inicio_windows = orig_configurar


def test_un_chat_de_seguidor_no_roba_el_chat_activo_de_la_voz(tmp_path):
    from memory.chat_store import ChatStore

    cliente, _, _ = _cliente(tmp_path)
    primero = cliente.post(
        "/chat", json={"texto": "hola Israel"}, headers=CABECERA
    ).json()
    activo = primero["chat_id"]
    assert activo

    otro = ChatStore().crear_chat(titulo="TIKTOK · Fernando")
    seguidor = cliente.post(
        "/chat",
        headers=CABECERA,
        json={
            "texto": "[TIKTOK] Fernando dijo hola",
            "chat_id": otro["id"],
            "es_chat_seguidores": True,
            "no_fijar_chat_activo": True,
        },
    ).json()
    assert seguidor["chat_id"] == otro["id"]

    voz = cliente.post(
        "/chat",
        headers=CABECERA,
        json={"texto": "sigo aquí", "origen_voz": True},
    ).json()
    assert voz["chat_id"] == activo


def test_abrir_un_chat_de_seguidor_no_lo_convierte_en_chat_de_israel(tmp_path):
    from memory.chat_store import ChatStore

    cliente, _, _ = _cliente(tmp_path)
    propio = cliente.post(
        "/chat", json={"texto": "hola Israel"}, headers=CABECERA
    ).json()["chat_id"]
    seguidor = ChatStore().crear_chat(titulo="KICK · Mauricio")

    abierto = cliente.get(f"/chats/{seguidor['id']}", headers=CABECERA)
    assert abierto.status_code == 200

    activo = cliente.post(
        "/chats/activo", headers=CABECERA, json={"chat_id": seguidor["id"]}
    ).json()
    assert activo["fijado"] is False

    voz = cliente.post(
        "/chat",
        headers=CABECERA,
        json={"texto": "sigo aquí", "origen_voz": True},
    ).json()
    assert voz["chat_id"] == propio

    # Aunque el panel envíe el id del seguidor, la conversación de Israel
    # debe abrirse en un chat suyo, no mezclarse con la del seguidor.
    normal = cliente.post(
        "/chat",
        headers=CABECERA,
        json={"texto": "esto es mío", "chat_id": seguidor["id"]},
    ).json()
    assert normal["chat_id"] != seguidor["id"]

