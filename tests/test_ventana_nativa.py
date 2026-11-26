"""La ventana principal es nativa (Tkinter) y no arranca Edge WebView2."""
from __future__ import annotations

import json
from pathlib import Path

from app import native_ui

RAIZ = Path(__file__).resolve().parents[1]


class _Respuesta:
    def __init__(self, datos: dict[str, object]) -> None:
        self._datos = datos

    def __enter__(self) -> "_Respuesta":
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


def test_el_cliente_nativo_usa_la_cabecera_y_la_ruta_correctas(monkeypatch) -> None:
    visto: dict[str, object] = {}

    def urlopen_falso(peticion, timeout=None):  # type: ignore[no-untyped-def]
        visto["url"] = peticion.full_url
        visto["metodo"] = peticion.get_method()
        visto["cabeceras"] = {k.lower(): v for k, v in peticion.header_items()}
        visto["cuerpo"] = json.loads(peticion.data.decode("utf-8")) if peticion.data else None
        return _Respuesta({"ok": True, "chat_id": "c1"})

    monkeypatch.setattr(native_ui, "urlopen", urlopen_falso)
    api = native_ui.ApiLocal("token-local")

    assert api.enviar("hola", "c1")["ok"] is True
    assert visto["url"] == "http://127.0.0.1:8765/chat"
    assert visto["metodo"] == "POST"
    assert visto["cabeceras"]["x-atenea-token"] == "token-local"  # type: ignore[index]
    cuerpo = visto["cuerpo"]
    assert cuerpo["texto"] == "hola" and cuerpo["chat_id"] == "c1"
    assert cuerpo["imagenes"] == [] and cuerpo["archivos_info"] == []
    assert cuerpo["origen_voz"] is False and cuerpo["progreso_id"]


def test_la_ui_muestra_el_texto_original_del_chat() -> None:
    codigo = (RAIZ / "app" / "native_ui.py").read_text(encoding="utf-8")

    # El backend ya normaliza para TTS; la UI no debe reescribir el mensaje.
    assert 'mensaje.get("texto")' in codigo
    assert "sanitizar" not in codigo
    assert "normalizar" not in codigo


def test_el_cliente_cubre_todas_las_rutas_que_usaba_el_panel() -> None:
    codigo = (RAIZ / "app" / "native_ui.py").read_text(encoding="utf-8")
    rutas = (
        "/app/estado_carga", "/chats", "/chat", "/chat/progreso/",
        "/chat/archivos/extraer", "/confirmar", "/progreso/cancelar",
        "/proyectos", "/orbe/estado", "/estado/modelo", "/configuracion",
        "/configuracion/{seccion}", "/voz/actividad",
        "/voz/transcribir", "/voz/hablar", "/voz/detener", "/voz/voces",
        "/voz/overlay", "/audio/dispositivos", "/spotify/", "/obs/",
        "/ejecutar", "/servidor/salir",
    )
    for ruta in rutas:
        assert ruta in codigo, f"falta la ruta {ruta} en el cliente nativo"


def test_la_vista_chat_tiene_editar_borrar_adjuntos_y_microfono() -> None:
    codigo = (RAIZ / "app" / "native_ui.py").read_text(encoding="utf-8")
    for nombre in (
        "_menu_mensaje", "_retroceder", "_borrar_mensaje", "_adjuntar_imagen",
        "_adjuntar_documento", "_pegar_imagen", "_al_soltar_archivos",
        "_alternar_microfono", "_sondear_progreso", "detener",
    ):
        assert f"def {nombre}" in codigo, f"falta {nombre} en la vista de chat"


def test_splash_esfera_atajos_y_markdown_estan_en_la_nativa() -> None:
    codigo = (RAIZ / "app" / "native_ui.py").read_text(encoding="utf-8")
    for nombre in (
        "_mostrar_splash", "_sondear_carga", "_cerrar_splash", "_alternar_esfera",
        "_animar_esfera", "_enlazar_atajo_mic", "_al_enter", "_tooltip",
        "_insertar_contenido", "_copiar_codigo", "_escape",
    ):
        assert f"def {nombre}" in codigo, f"falta {nombre}"
    assert "/app/estado_carga" in codigo
    assert "push_to_talk_tecla" in codigo
    assert "Shift-Return" not in codigo  # se detecta por evento.state & 0x1
    assert "evento" in codigo and "& 0x1" in codigo
    assert "tag_configure(\"codigo\"" in codigo and "tag_configure(\"lista\"" in codigo


def test_splash_y_esfera_funcionan_y_el_markdown_no_altera_el_texto(monkeypatch) -> None:
    monkeypatch.setattr(
        native_ui.ApiLocal, "estado_carga",
        lambda self: {"ok": True, "listo": True, "porcentaje": 100, "mensaje": "Listo"},
    )
    monkeypatch.setattr(
        native_ui.ApiLocal, "listar_chats", lambda self, proyecto_id=None: []
    )
    monkeypatch.setattr(
        native_ui.ApiLocal, "orbe_estado",
        lambda self: {"etiqueta": "Serena", "color": "#00e5ff", "duracion": 0, "version": 1},
    )
    monkeypatch.setattr(
        native_ui.ApiLocal, "estado_modelo",
        lambda self: {"servidor_ok": True, "perfil": "trabajo"},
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
                {"etiqueta": "Serena", "color": "#00e5ff", "version": 1},
                {"servidor_ok": True, "perfil": "trabajo"},
                {"push_to_talk_tecla": "ctrl+space"},
            )
            estado["splash_cerrado"] = ventana._splash is None
            estado["visible"] = bool(ventana.root.winfo_viewable())
            estado["atajo"] = str(ventana._atajo_mic_actual)
            ventana._alternar_esfera()
            estado["esfera"] = ventana._esfera is not None
            ventana._cerrar_esfera()
            ventana._aplicar_mensajes([
                {"rol": "assistant", "texto": contenido, "id": "m1", "creado": ""}
            ])
            estado["texto"] = ventana.texto.get("1.0", "end-1c")
        except BaseException as exc:
            estado["error"] = repr(exc)
        finally:
            ventana.root.destroy()

    ventana.root.after(500, comprobar)
    ventana.root.mainloop()

    assert "error" not in estado, estado.get("error")
    assert estado["splash_cerrado"] is True and estado["visible"] is True
    assert estado["atajo"] == "ctrl+space"
    assert estado["esfera"] is True
    assert contenido in estado["texto"]
