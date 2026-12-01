"""La ventana principal es nativa (PySide6) y no arranca Edge WebView2."""
from __future__ import annotations

import json
import os
from pathlib import Path

from PySide6.QtCore import QTimer

from app import native_ui
from app.ui import chat_view, main_window, orb_widget

RAIZ = Path(__file__).resolve().parents[1]


class _Respuesta:
    def __init__(self, datos: dict[str, object]) -> None:
        self._datos = datos

    def __enter__(self) -> _Respuesta:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read(self) -> bytes:
        return json.dumps(self._datos).encode("utf-8")


def test_la_gui_no_arranca_webview2() -> None:
    codigo = (RAIZ / "app" / "desktop_app.py").read_text(encoding="utf-8")

    assert "pywebview" not in codigo
    assert "webview.create_window" not in codigo
    assert "webview.start" not in codigo
    assert "VentanaAtenea(" in codigo
    assert "ventana.mainloop()" in codigo

    ui_code = (RAIZ / "app" / "ui" / "main_window.py").read_text(encoding="utf-8")
    assert "QWebEngineView" not in ui_code
    assert "pywebview" not in ui_code


def test_el_cliente_nativo_usa_la_cabecera_y_la_ruta_correctas(monkeypatch) -> None:
    visto: list[dict[str, object]] = []

    def urlopen_falso(peticion, timeout=None):  # type: ignore[no-untyped-def]
        visto.append({
            "url": peticion.full_url,
            "metodo": peticion.get_method(),
            "cabeceras": {k.lower(): v for k, v in peticion.header_items()},
            "cuerpo": json.loads(peticion.data.decode("utf-8")) if peticion.data else None,
        })
        return _Respuesta({"ok": True, "chat_id": "c1", "chat": {"id": "c2"}})

    monkeypatch.setattr(native_ui, "urlopen", urlopen_falso)
    api = native_ui.ApiLocal("token-local")

    assert api.enviar(
        "hola\n\nContenido extraído",
        "c1",
        texto_usuario="hola",
    )["ok"] is True
    assert visto[0]["url"] == "http://127.0.0.1:8765/chat"
    assert visto[0]["metodo"] == "POST"
    assert visto[0]["cabeceras"]["x-atenea-token"] == "token-local"  # type: ignore[index]
    cuerpo = visto[0]["cuerpo"]
    assert cuerpo["texto"] == "hola\n\nContenido extraído" and cuerpo["chat_id"] == "c1"
    assert cuerpo["texto_usuario"] == "hola"
    assert cuerpo["imagenes"] == [] and cuerpo["archivos_info"] == []
    assert cuerpo["origen_voz"] is False and cuerpo["progreso_id"]

    api.crear_chat("Prueba", proyecto_id="p9")
    assert visto[1]["url"] == "http://127.0.0.1:8765/chats"
    assert visto[1]["cuerpo"] == {"titulo": "Prueba", "proyecto_id": "p9"}


def test_la_ui_muestra_el_texto_original_del_chat() -> None:
    codigo = (RAIZ / "app" / "ui" / "chat_view.py").read_text(encoding="utf-8")

    # El backend ya normaliza para TTS; la UI no debe reescribir el mensaje.
    assert 'mensaje.get("texto")' in codigo
    assert "sanitizar" not in codigo
    assert "normalizar" not in codigo


def test_el_cliente_cubre_todas_las_rutas_que_usaba_el_panel() -> None:
    codigo = (RAIZ / "app" / "ui" / "api_client.py").read_text(encoding="utf-8")
    rutas = (
        "/app/estado_carga", "/chats", "/chats/activo", "/chat", "/chat/progreso/",
        "/chat/archivos/extraer", "/confirmar", "/progreso/cancelar",
        "/proyectos", "/orbe/estado", "/estado/modelo", "/perfil-qwen/cambiar",
        "/configuracion", "/configuracion/{seccion}", "/voz/actividad",
        "/voz/transcribir", "/voz/hablar", "/voz/detener", "/voz/voces",
        "/voz/overlay", "/audio/dispositivos", "/spotify/", "/spotify/reproducir",
        "/obs/", "/ejecutar", "/servidor/salir",
    )
    for ruta in rutas:
        assert ruta in codigo, f"falta la ruta {ruta} en el cliente nativo"


def test_la_vista_chat_tiene_editar_borrar_adjuntos_dragdrop_y_microfono() -> None:
    codigo = (RAIZ / "app" / "ui" / "chat_view.py").read_text(encoding="utf-8")
    for nombre in (
        "_editar_mensaje", "_borrar_mensaje", "_adjuntar_imagen",
        "_adjuntar_documento", "_pegar_imagen_portapapeles", "dropEvent",
        "alternar_microfono", "_sondear_progreso", "detener", "_encolar_audio",
    ):
        assert f"def {nombre}" in codigo, f"falta {nombre} en la vista de chat"
    assert "setAcceptDrops(True)" in codigo


def test_splash_esfera_atajos_y_markdown_estan_en_la_nativa() -> None:
    cod_mw = main_window.__file__
    mw_txt = Path(cod_mw).read_text(encoding="utf-8")
    orb_txt = Path(orb_widget.__file__).read_text(encoding="utf-8")
    chat_txt = Path(chat_view.__file__).read_text(encoding="utf-8")

    for nombre in ("_mostrar_splash", "_sondear_carga", "_alternar_esfera", "_enlazar_atajo_mic"):
        assert f"def {nombre}" in mw_txt, f"falta {nombre}"
    assert "ModoEsferaDialog" in orb_txt and "SplashAtenea" in orb_txt
    assert "set_modo_juego" in orb_txt
    assert "ShiftModifier" in chat_txt
    assert "CodeBlockCard" in chat_txt and "PasoReasoningAccordion" in chat_txt


def test_splash_esfera_buscador_modo_juego_y_markdown_funcionan(monkeypatch) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setattr(
        native_ui.ApiLocal, "estado_carga",
        lambda self: {"ok": True, "listo": True, "porcentaje": 100, "mensaje": "Listo"},
    )
    monkeypatch.setattr(
        native_ui.ApiLocal, "listar_chats",
        lambda self, proyecto_id=None: [
            {"id": "c1", "titulo": "Alfa Stream", "creado": ""},
            {"id": "c2", "titulo": "Beta Codigo", "creado": ""},
        ],
    )
    monkeypatch.setattr(
        native_ui.ApiLocal, "obtener_chat",
        lambda self, cid: {"chat": {"id": cid, "titulo": "Alfa Stream"}, "mensajes": []},
    )
    monkeypatch.setattr(
        native_ui.ApiLocal, "marcar_chat_activo", lambda self, cid: {"ok": True}
    )
    monkeypatch.setattr(
        native_ui.ApiLocal, "orbe_estado",
        lambda self: {"emocion": "curiosa", "etiqueta": "Curiosa", "color": "#34d399", "duracion": 0, "version": 1},
    )
    monkeypatch.setattr(
        native_ui.ApiLocal, "estado_modelo",
        lambda self: {"servidor_ok": True, "perfil": "juego", "modo_juego": True},
    )
    monkeypatch.setattr(
        native_ui.ApiLocal, "configuracion",
        lambda self: {"voz": {"push_to_talk_tecla": "ctrl+space"}},
    )

    ventana = native_ui.VentanaAtenea("token-local")
    estado: dict[str, object] = {}
    contenido = "```py\nprint(1)\n```\n- uno"

    def comprobar() -> None:
        try:
            ventana._aplicar_estado(
                {"emocion": "curiosa", "etiqueta": "Curiosa", "color": "#34d399", "version": 1},
                {"servidor_ok": True, "perfil": "juego", "modo_juego": True},
                {"push_to_talk_tecla": "ctrl+space"},
            )
            estado["atajo"] = ventana._atajo_mic_actual
            estado["modo_juego"] = ventana._modo_juego_activo
            estado["orbe_activo"] = ventana.orbe_top._timer.isActive()

            ventana.vista_chat.inp_buscar.setText("Beta")
            estado["busqueda_count"] = ventana.vista_chat.lista.count()
            estado["busqueda_item"] = ventana.vista_chat.lista.item(0).text()

            ventana.vista_chat.aplicar_mensajes([
                {"rol": "assistant", "texto": contenido, "id": "m1", "creado": "", "meta": {"tps": 32.1}}
            ])
            # Cada burbuja va dentro de un contenedor alineado a izquierda/derecha.
            burbujas = ventana.vista_chat._cont_msgs.findChildren(chat_view.MessageBubbleWidget)
            b = burbujas[0] if burbujas else None
            estado["texto_original"] = b.texto_original if b else ""

            ventana._alternar_esfera()
            estado["esfera"] = ventana._esfera is not None
            if ventana._esfera is not None:
                ventana._esfera.close()
        except BaseException as exc:
            estado["error"] = repr(exc)
        finally:
            ventana._cerrando_forzado = True
            ventana.root.close()
            ventana.app.quit()

    QTimer.singleShot(350, comprobar)
    ventana.mainloop()

    assert "error" not in estado, estado.get("error")
    assert estado["atajo"] == "ctrl+space"
    assert estado["modo_juego"] is True
    assert estado["orbe_activo"] is True
    assert estado["busqueda_count"] == 1
    assert "Beta Codigo" in str(estado["busqueda_item"])
    assert estado["texto_original"] == contenido
    assert estado["esfera"] is True


def test_servidor_local_registra_app_para_single_instance(monkeypatch):
    from fastapi import FastAPI

    from app import desktop_app

    app_falsa = FastAPI()
    srv = desktop_app.ServidorLocal()
    monkeypatch.setattr(desktop_app, "_puerto_libre", lambda *_a: True)
    monkeypatch.setattr(desktop_app, "_esperar_api", lambda *_a, **_kw: True)
    monkeypatch.setattr(desktop_app, "crear_app", lambda token=None: app_falsa)

    class _DummyUvicornServer:
        def __init__(self, _cfg):
            self.should_exit = False

        def run(self):
            return None

    monkeypatch.setattr(desktop_app.uvicorn, "Server", _DummyUvicornServer)
    assert srv.iniciar("tok") is True
    assert srv.app is app_falsa


def test_topbar_sin_esfera_ni_config_y_seleccion_multiple_chats(monkeypatch) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QPushButton

    from app.ui.widgets import ConfirmModal

    borrados: list[str] = []
    monkeypatch.setattr(native_ui.ApiLocal, "estado_carga", lambda self: {"ok": True, "listo": True, "porcentaje": 100})
    monkeypatch.setattr(
        native_ui.ApiLocal,
        "listar_chats",
        lambda self, proyecto_id=None: [
            {"id": "c1", "titulo": "Uno", "creado": ""},
            {"id": "c2", "titulo": "Dos", "creado": ""},
        ],
    )
    monkeypatch.setattr(
        native_ui.ApiLocal,
        "obtener_chat",
        lambda self, cid: {"chat": {"id": cid, "titulo": "Uno"}, "mensajes": []},
    )
    monkeypatch.setattr(native_ui.ApiLocal, "marcar_chat_activo", lambda self, cid: {"ok": True})
    monkeypatch.setattr(native_ui.ApiLocal, "borrar_chat", lambda self, cid: borrados.append(cid) or {"ok": True})
    monkeypatch.setattr(ConfirmModal, "preguntar", staticmethod(lambda *a, **kw: True))

    ventana = native_ui.VentanaAtenea("token-local", mostrar_splash=False)
    estado: dict[str, object] = {}

    def comprobar() -> None:
        try:
            from PySide6.QtWidgets import QWidget

            tb = ventana.root.findChild(QWidget, "TopbarRoot")
            textos_tb = [b.text() for b in tb.findChildren(QPushButton)] if tb else []
            estado["textos_tb"] = textos_tb
            from PySide6.QtWidgets import QLabel
            labels_tb = [lbl.text() for lbl in tb.findChildren(QLabel)] if tb else []
            estado["labels_tb"] = labels_tb
            estado["tiene_card_modelo"] = hasattr(ventana, "card_modelo")
            estado["tiene_pill_modelo"] = hasattr(ventana, "pill_modelo")
            estado["tiene_pill_voz"] = hasattr(ventana, "pill_voz")

            vc = ventana.vista_chat
            vc._iniciar_seleccion_con("c1")
            estado["del_1"] = vc.btn_del_sel.text()
            vc._toggle_seleccion_id("c2")
            estado["del_2"] = vc.btn_del_sel.text()
            estado["btn_todos_all"] = vc.btn_sel_todos.text()

            vc._alternar_seleccionar_todos()
            estado["del_0"] = vc.btn_del_sel.text()
            estado["btn_todos_none"] = vc.btn_sel_todos.text()

            vc._alternar_seleccionar_todos()
            estado["del_reall"] = vc.btn_del_sel.text()
            vc._eliminar_seleccion()
        except BaseException as exc:
            estado["error"] = repr(exc)
        finally:
            QTimer.singleShot(80, lambda: (setattr(ventana, "_cerrando_forzado", True), ventana.root.close(), ventana.app.quit()))

    QTimer.singleShot(180, comprobar)
    ventana.mainloop()

    assert "error" not in estado, estado.get("error")
    assert "Esfera" not in estado["textos_tb"]
    assert "Config" not in estado["textos_tb"]
    assert "Salir" in estado["textos_tb"]
    assert estado["tiene_card_modelo"] is False
    assert estado["tiene_pill_modelo"] is False
    assert estado["tiene_pill_voz"] is False
    assert not any("Modelo" in str(txt) for txt in estado.get("labels_tb", []))
    assert not any("STT" in str(txt) for txt in estado.get("labels_tb", []))
    assert estado["del_1"] == "Eliminar (1)"
    assert estado["del_2"] == "Eliminar (2)"
    assert estado["btn_todos_all"] == "Deseleccionar todos"
    assert estado["del_0"] == "Eliminar (0)"
    assert estado["btn_todos_none"] == "Seleccionar todos"
    assert estado["del_reall"] == "Eliminar (2)"
    assert set(borrados) == {"c1", "c2"}
