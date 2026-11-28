"""Pruebas del panel web local servido por la FastAPI existente."""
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
    """Propuesta fija: el panel se prueba sin depender del clasificador H4."""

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


def test_el_panel_se_sirve_y_es_instalable(tmp_path):
    cliente, _, _ = _cliente(tmp_path)

    pagina = cliente.get("/panel")

    assert pagina.status_code == 200
    assert 'rel="manifest"' in pagina.text
    assert "/panel/manifest.webmanifest" in pagina.text
    assert "serviceWorker.register" in pagina.text
    assert "Instalar en el escritorio" in pagina.text
    # La clave permanece entre visitas y la preferencia de cierre también.
    assert "localStorage" in pagina.text
    assert "sessionStorage" not in pagina.text
    assert 'id="cerrar-atenea"' in pagina.text
    assert "/servidor/salir" in pagina.text
    # La ventana se llama Atenea, no «panel local».
    assert "panel local" not in pagina.text.lower()
    assert "<title>Atenea</title>" in pagina.text


def test_el_titulo_del_chat_no_aparece_arriba_solo_en_lateral(tmp_path):
    cliente, _, _ = _cliente(tmp_path)

    pagina = cliente.get("/panel").text

    assert "ocultar-titulo-chat" in pagina
    assert "#stage-main-title" in pagina
    assert "display: none !important" in pagina
    assert 'class="stage-topbar ocultar-titulo-chat"' in pagina
    assert 'id="lista-chats-atenea"' in pagina
    # El titulo superior existe en el DOM solo por compatibilidad y se oculta.
    assert 'class="chat-activo-lateral"' not in pagina


def test_la_configuracion_muestra_apps_y_permiso_multimedia(tmp_path):
    cliente, _, _ = _cliente(tmp_path)

    pagina = cliente.get("/panel")

    assert '<button id="tab-config">Configuración</button>' in pagina.text
    assert "<h2>Permisos</h2>" in pagina.text
    assert "Apps configuradas" in pagina.text
    assert 'id="cantidad-apps-config"' in pagina.text
    assert "Agregar otra app" in pagina.text
    assert "sin-confirmacion" in pagina.text
    assert "Controlar multimedia sin pedir confirmación" in pagina.text
    assert "Propuestas de Atenea" in pagina.text
    assert "Al cerrar la ventana" in pagina.text
    assert 'value="fondo" checked' in pagina.text
    assert "Cerrar Atenea definitivamente" in pagina.text
    assert "Mantener Atenea en segundo plano" in pagina.text


def test_la_configuracion_esta_separada_en_vistas(tmp_path):
    cliente, _, _ = _cliente(tmp_path)

    pagina = cliente.get("/panel")

    assert 'id="vista-chat"' in pagina.text
    assert 'id="vista-config" class="oculto"' in pagina.text
    assert 'id="tab-config"' in pagina.text
    assert 'id="olvidar-clave"' in pagina.text
    assert 'id="volver-chat"' in pagina.text
    # La configuración ya tiene su propio botón: no se repite en la vista de chat.
    assert "Cerrar sesión" not in pagina.text
    assert "Abrir configuración" not in pagina.text
    for id_huerfano in ("abrir-config", "cerrar-config", "salir", "cantidad-apps"):
        assert f'id="{id_huerfano}"' not in pagina.text
        assert f'$("{id_huerfano}")' not in pagina.text
    for vista in ("permisos", "apps", "spotify", "arranque"):
        assert f'data-vista="{vista}"' in pagina.text
        assert f'id="sub-{vista}"' in pagina.text
    assert 'class="subvista oculto" id="sub-apps"' in pagina.text
    assert 'class="subvista oculto" id="sub-spotify"' in pagina.text
    assert 'class="subvista oculto" id="sub-arranque"' in pagina.text
    assert "mostrarVista" in pagina.text
    assert "mostrarSubVista" in pagina.text


def test_el_chat_crece_y_encoge_con_la_ventana(tmp_path):
    cliente, _, _ = _cliente(tmp_path)

    pagina = cliente.get("/panel").text

    assert "#vista-chat {" in pagina
    assert "flex: 1 1 auto" in pagina
    assert "#chat {" in pagina
    assert "min-height: 180px" in pagina
    assert "max-height: none" in pagina
    assert "height: 340px" not in pagina


def test_los_recursos_pwa_tienen_el_tipo_correcto(tmp_path):
    cliente, _, _ = _cliente(tmp_path)

    manifest = cliente.get("/panel/manifest.webmanifest")
    datos = manifest.json()

    assert manifest.headers["content-type"].startswith("application/manifest+json")
    assert datos["name"] == "Atenea"
    assert "panel local" not in datos["description"].lower()
    assert datos["display"] == "standalone"
    assert datos["start_url"] == "/panel"
    assert datos["scope"] == "/panel/"
    assert [i["sizes"] for i in datos["icons"]] == ["192x192", "512x512"]

    sw = cliente.get("/panel/sw.js")
    assert sw.status_code == 200
    assert sw.headers["content-type"].startswith("application/javascript")
    assert 'url.pathname.indexOf("/panel")' in sw.text
    assert 'peticion.method !== "GET"' in sw.text
    assert "atenea-panel-v" in sw.text

    icono = cliente.get("/panel/icon-192.png")
    assert icono.status_code == 200
    assert icono.headers["content-type"] == "image/png"
    assert icono.content[:8] == b"\x89PNG\r\n\x1a\n"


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


def test_chat_n1_queda_pendiente_y_se_confirma(tmp_path):
    propuesta = Propuesta(
        accion="abrir_aplicacion", parametros={"app": "calculadora"}
    )
    cliente, _, ejecutadas = _cliente(
        tmp_path, propuesta, Config(apps={"calculadora": "calc.exe"})
    )

    pendiente = cliente.post("/chat", json={"texto": "abrela"}, headers=CABECERA).json()

    assert pendiente["decision"] == "pendiente_confirmacion"
    assert pendiente["nivel"] == 1
    assert pendiente["confirmaciones_requeridas"] == 1
    assert ejecutadas == []

    confirmada = cliente.post(
        "/confirmar", json={"id": pendiente["id"], "respuesta": "s"}, headers=CABECERA
    ).json()

    assert confirmada["ok"] is True
    assert ejecutadas == ["abrir_aplicacion"]


def test_chat_n1_guarda_la_confirmacion_que_atenea_habla(tmp_path):
    """Regresión: Atenea hablaba la confirmación pero no aparecía en el chat."""
    propuesta = Propuesta(
        accion="abrir_aplicacion", parametros={"app": "calculadora"}
    )
    cliente, _, _ = _cliente(
        tmp_path, propuesta, Config(apps={"calculadora": "calc.exe"})
    )

    pendiente = cliente.post("/chat", json={"texto": "abrela"}, headers=CABECERA).json()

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


def test_chat_confirmar_con_no_no_ejecuta(tmp_path):
    propuesta = Propuesta(
        accion="abrir_aplicacion", parametros={"app": "calculadora"}
    )
    cliente, _, ejecutadas = _cliente(
        tmp_path, propuesta, Config(apps={"calculadora": "calc.exe"})
    )
    pendiente = cliente.post("/chat", json={"texto": "abrela"}, headers=CABECERA).json()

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


def test_el_icono_abre_atenea_como_aplicacion():
    lanzador = (RAIZ / "scripts" / "iniciar_atenea.ps1").read_text(encoding="utf-8")

    assert "--app=" in lanzador
    assert "msedge.exe" in lanzador
    assert "chrome.exe" in lanzador
    assert "--window-size=" in lanzador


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
        "Start-Process -FilePath $navegador"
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


def test_seleccion_multiple_y_modal_eliminar_chats(tmp_path):
    cliente, _, _ = _cliente(tmp_path)
    pagina = cliente.get("/panel").text

    assert 'id="chat-batch-bar"' in pagina
    assert 'id="chk-chats-todos"' in pagina
    assert 'id="btn-batch-eliminar"' in pagina
    assert 'id="btn-batch-cancelar"' in pagina
    assert 'id="modal-confirmar-eliminar"' in pagina
    assert 'id="modal-eliminar-titulo"' in pagina
    assert 'id="btn-modal-cancelar"' in pagina
    assert 'id="btn-modal-confirmar"' in pagina
    assert "modoSeleccionChats" in pagina
    assert "actualizarBarraSeleccionChats" in pagina
    assert 'confirm("¿Eliminar este chat?")' not in pagina
    assert 'id="columna-subpanel"' in pagina
    assert 'colSub.classList.toggle("oculto", !esChat)' in pagina


def test_modales_atenea_y_toasts_en_panel(tmp_path):
    cliente, _, _ = _cliente(tmp_path)
    pagina = cliente.get("/panel").text

    assert 'id="modal-confirmacion-accion"' in pagina
    assert 'id="modal-nuevo-proyecto"' in pagina
    assert 'id="btn-examinar-carpeta-proyecto"' in pagina
    assert 'id="toast-container"' in pagina
    assert "confirmarAccion" in pagina
    assert "mostrarAlerta" in pagina
    assert 'id="bloque-push-to-talk-opciones"' in pagina
    assert 'id="select-ptt-modo"' in pagina
    assert 'id="caja-captura-tecla"' in pagina
    assert 'id="input-ptt-tecla"' in pagina
    assert 'id="btn-capturar-tecla"' in pagina
    assert 'id="btn-desvincular-spotify"' in pagina
    # Verificar que no hay botón duplicado de crear proyecto dentro de la lista
    assert 'btnCrearP.textContent = "📁 + Crear nuevo proyecto"' not in pagina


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

    # Configuración de sistema: inicio con Windows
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

