"""Regresiones del auto-ocultado del overlay y del modo lectura de pantalla.

Reporte de Israel: al activar la visión el dock se quedaba arriba y, al
ocultarse, dejaba una franja de 6 px (la «barrita»). Debe salir por completo
y volver solo cuando el puntero entra en la zona de activación.
"""
from __future__ import annotations

from typing import Any

from app.voz import overlay_local


class _DockFalso:
    def __init__(self) -> None:
        self.geometria = ""

    def geometry(self, valor: str) -> None:
        self.geometria = valor


def test_y_oculto_esta_fuera_de_pantalla() -> None:
    assert overlay_local._y_oculto("top-center", 54, 1080) == -58
    for pos in ("bottom-right", "bottom-center", "bottom-left"):
        assert overlay_local._y_oculto(pos, 54, 1080) == 1084


def test_geometria_dock_respeta_origen_de_monitores_secundarios() -> None:
    assert overlay_local._geometria_dock(
        (-1920, 0, 1920, 1080), "top-center", 300, 54
    ) == (-1110, 8, 300, 54)
    assert overlay_local._geometria_dock(
        (0, 1080, 1920, 1080), "top-center", 300, 54
    ) == (810, 1088, 300, 54)


def test_ocr_contextual_elige_region_con_menos_texto() -> None:
    def extraer_texto(*, bbox: tuple[int, int, int, int], max_lineas: int) -> list[str]:
        assert max_lineas == 18
        return ["texto"] * (2 if bbox[1] < 500 else 5)

    assert overlay_local._elegir_ancla_ocr(
        (0, 0, 1920, 1080), "top-center", 900, 168, extraer_texto
    ) == "top-center"

    def sin_texto(*, bbox: tuple[int, int, int, int], max_lineas: int) -> list[str]:
        return []

    assert overlay_local._elegir_ancla_ocr(
        (0, 0, 1920, 1080), "top-center", 900, 168, sin_texto
    ) is None


def test_ocr_contextual_no_consulta_pantalla_sin_opt_in(monkeypatch: Any) -> None:
    ov = overlay_local.OverlayLocal({"vision_pantalla_habilitada": False})

    def no_debe_consultar() -> tuple[int, int]:
        raise AssertionError("El OCR no debe iniciar sin opt-in")

    monkeypatch.setattr(overlay_local, "_obtener_cursor_ui", no_debe_consultar)
    ov._iniciar_adaptacion_ocr()
    assert ov._ocr_layout_en_vuelo is False


def test_posicionar_dock_oculto_no_deja_franja(monkeypatch: Any) -> None:
    monkeypatch.setattr(
        overlay_local, "_obtener_dimensiones_pantalla", lambda root=None: (1920, 1080)
    )
    ov = overlay_local.OverlayLocal({"overlay_posicion": "top-center"})
    ov._root = object()
    dock = _DockFalso()

    _, y_oculto, _, h = ov._posicionar_dock(dock, oculto=True)
    assert y_oculto <= -h  # ni un pixel del dock dentro de la pantalla
    assert "+-58" in dock.geometria

    _, y_visible, _, _ = ov._posicionar_dock(dock, oculto=False)
    assert y_visible == 8


def test_lectura_pantalla_oculta_inmediatamente(monkeypatch: Any) -> None:
    ov = overlay_local.OverlayLocal()
    ov._ultimo_tiempo_dentro = 123.0
    ocultados: list[bool] = []
    monkeypatch.setattr(ov, "_ocultar_dock", lambda: ocultados.append(True))

    ov._activar_lectura_pantalla()

    assert ov._vision_lectura_oculta is True
    assert ov._ultimo_tiempo_dentro == 0.0  # se aparta en el próximo tick
    assert ocultados == [True]


def test_toggle_vision_auto_vs_usuario(monkeypatch: Any) -> None:
    ov = overlay_local.OverlayLocal()
    ocultados: list[bool] = []
    monkeypatch.setattr(ov, "_ocultar_dock", lambda: ocultados.append(True))

    # Atenea activó la visión por voz: se oculta y no espera gracia de 2.5 s.
    ov._toggle_vision(auto=True)
    assert ov._vision_expandido is True
    assert ov._vision_lectura_oculta is True
    assert ocultados == [True]

    # El usuario toca el botón 👁️: recupera el modo normal y ve el panel.
    ov._toggle_vision()
    assert ov._vision_expandido is False
    assert ov._vision_lectura_oculta is False
    assert ocultados == [True]


def test_dock_overlay_qt_estados_y_auto_pausa() -> None:
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from app.ui.overlay_dock import DockOverlayQt
    from app.ui.theme import construir_qss

    app = QApplication.instance() or QApplication(["AteneaOverlayTest"])
    app.setStyle("Fusion")
    app.setStyleSheet(construir_qss())

    expansion: list[bool] = []
    dock = DockOverlayQt(
        volumen_inicial=80,
        texto_perfil="Trabajo",
        en_juego=False,
        al_abrir_app=lambda: None,
        al_parar=lambda: None,
        al_toggle_obs=lambda: None,
        al_toggle_vision=lambda: None,
        al_cambiar_volumen=lambda _d: None,
        al_accion_obs=lambda _t, _p: None,
        al_actualizar_obs=lambda: None,
        al_comentar_partida=lambda: None,
        al_toggle_modo_stream=lambda: None,
        al_chat_lg=lambda: None,
        al_actualizar_monitores=lambda: None,
        al_ver_todos=lambda: None,
        al_ocultar_todos=lambda: None,
        al_toggle_monitor=lambda _i: None,
        al_toggle_expandir=lambda: expansion.append(True),
    )
    dock.set_compacto(True)
    assert dock.lbl_perfil.isHidden()
    assert dock.btn_stop.isHidden()
    dock.btn_expandir.click()
    assert expansion == [True]
    dock.set_compacto(False)
    assert not dock.lbl_perfil.isHidden()
    dock.geometry("820x54+100+8")
    assert dock.winfo_width() == 820
    assert dock.winfo_height() == 54

    dock.actualizar_monitores(
        [{"nombre": "Principal"}, {"nombre": "LG"}], {0}
    )
    dock.actualizar_boton_vision(1, 2, True)
    assert dock.btn_vision.text() == "Visión: 1/2"

    dock.actualizar_escenas_obs(["Charla", "Juego"], "Juego", True)
    dock.show()
    dock.mostrar_subpanel(vision=False, obs=True)
    assert dock.panel_obs.isVisible() is True
    assert dock.panel_vision.isVisible() is False

    dock.set_emocion_orbe("curiosa", "#34d399")
    dock.set_perfil("Juego", True)
    assert not dock.onda._timer.isActive()
    dock.close()


def test_animacion_mostrar_overlay_qt_llega_a_visible(monkeypatch: Any) -> None:
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from app.ui.overlay_dock import RootQtAdapter
    from app.ui.theme import construir_qss
    from app.voz import overlay_local

    monkeypatch.setattr(
        overlay_local, "_obtener_dimensiones_pantalla", lambda root=None: (1920, 1080)
    )
    app = QApplication.instance() or QApplication(["AteneaOverlayAnim"])
    app.setStyle("Fusion")
    app.setStyleSheet(construir_qss())

    ov = overlay_local.OverlayLocal({"overlay_posicion": "top-center"})
    ov._root = RootQtAdapter(app)
    ov._dock = ov._construir_dock_qt()
    ov._mostrar_dock()

    estado: dict[str, Any] = {}

    def comprobar() -> None:
        estado["visible"] = ov._dock_visible
        estado["alpha"] = float(ov._dock.attributes("-alpha") or 0.0)
        estado["y"] = int(ov._dock.y())
        ov._dock.close()
        app.quit()

    QTimer.singleShot(350, comprobar)
    app.exec()

    assert estado["visible"] is True
    assert estado["alpha"] > 0.8
    assert estado["y"] == 8


def test_colapsar_vision_y_obs_encoge_altura_de_inmediato(monkeypatch: Any) -> None:
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from app.ui.overlay_dock import RootQtAdapter
    from app.ui.theme import construir_qss
    from app.voz import overlay_local

    monkeypatch.setattr(
        overlay_local, "_obtener_dimensiones_pantalla", lambda root=None: (1920, 1080)
    )
    app = QApplication.instance() or QApplication(["AteneaOverlayShrink"])
    app.setStyle("Fusion")
    app.setStyleSheet(construir_qss())

    ov = overlay_local.OverlayLocal({"overlay_posicion": "top-center"})
    ov._root = RootQtAdapter(app)
    ov._dock = ov._construir_dock_qt()
    ov._dock_visible = True
    ov._dock.deiconify()
    ov._posicionar_dock(ov._dock, oculto=False)
    assert ov._dock.winfo_height() == 54

    ov._toggle_vision()
    app.processEvents()
    assert ov._vision_expandido is True
    assert ov._dock.winfo_height() == 162

    ov._toggle_vision()
    app.processEvents()
    assert ov._vision_expandido is False
    assert ov._dock.winfo_height() == 54

    ov._toggle_obs_panel()
    app.processEvents()
    assert ov._obs_expandido is True
    assert ov._dock.winfo_height() == 168

    ov._toggle_obs_panel()
    app.processEvents()
    assert ov._obs_expandido is False
    assert ov._dock.winfo_height() == 54
    ov._dock.close()
    if ov._esfera_flotante is not None:
        ov._esfera_flotante.close()


def test_esfera_flotante_y_efecto_habla_preservan_color(monkeypatch: Any) -> None:
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    from app.ui.overlay_dock import EsferaFlotanteQt
    from app.ui.theme import construir_qss
    from app.voz import overlay_local

    app = QApplication.instance() or QApplication(["AteneaEsferaTest"])
    app.setStyle("Fusion")
    app.setStyleSheet(construir_qss())

    esf = EsferaFlotanteQt(tamano_inicial=120)
    esf.set_emocion("enojada", "#ff1744", "Firme", 30)
    esf.set_hablando(True)
    assert esf.orbe._emocion == "enojada"
    assert esf.orbe._hablando is True

    esf.set_tamano_px(210)
    assert esf.orbe.width() == 210
    esf.mover_a_posicion("arriba_izquierda", animar=False)
    pos_izq = esf.pos()
    esf.mover_a_posicion("abajo_derecha", animar=False)
    pos_der = esf.pos()
    assert pos_der.x() >= pos_izq.x()
    assert pos_der.y() >= pos_izq.y()

    # Arrastre libre tipo puntero: también a la izquierda y hacia arriba.
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent

    esf.move(400, 300)
    g0 = QPointF(450.0, 330.0)
    esf.mousePressEvent(
        QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(50.0, 30.0),
            g0,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    esf.mouseMoveEvent(
        QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(30.0, 0.0),
            QPointF(380.0, 300.0),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    assert esf.x() == 330 and esf.y() == 270
    esf.mouseReleaseEvent(
        QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            QPointF(30.0, 0.0),
            QPointF(380.0, 300.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    esf.close()

    # _abrir_ventana_principal nunca debe abrir el navegador.
    llamado: list[str] = []
    monkeypatch.setattr(overlay_local, "_api_post", lambda *a, **kw: {"ok": False})
    ov = overlay_local.OverlayLocal({})
    ov._token = "tok"
    ov._abrir_ventana_principal()
    assert not hasattr(overlay_local, "webbrowser")
    assert llamado == []


def test_desacoplar_y_acoplar_esfera_con_dock() -> None:
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from app.ui.overlay_dock import DockOverlayQt, EsferaFlotanteQt
    from app.ui.widgets import generar_wav_suave, reproducir_tono_suave

    # 1. Probar que los tonos suaves se generan y son válidos RIFF PCM
    wav = generar_wav_suave([(523.25, 0.05), (783.99, 0.05)])
    assert wav.startswith(b"RIFF")
    reproducir_tono_suave("hablar_inicio")
    reproducir_tono_suave("hablar_fin")
    reproducir_tono_suave("orbe_desacoplar")
    reproducir_tono_suave("orbe_acoplar")

    _app = QApplication.instance() or QApplication(["AteneaDockDockingTest"])
    dock = DockOverlayQt(
        volumen_inicial=80,
        texto_perfil="Trabajo",
        en_juego=False,
        al_abrir_app=lambda: None,
        al_parar=lambda: None,
        al_toggle_obs=lambda: None,
        al_toggle_vision=lambda: None,
        al_cambiar_volumen=lambda _d: None,
        al_accion_obs=lambda _t, _p: None,
        al_actualizar_obs=lambda: None,
        al_comentar_partida=lambda: None,
        al_toggle_modo_stream=lambda: None,
        al_chat_lg=lambda: None,
        al_actualizar_monitores=lambda: None,
        al_ver_todos=lambda: None,
        al_ocultar_todos=lambda: None,
        al_toggle_monitor=lambda _i: None,
    )
    esf = EsferaFlotanteQt(tamano_inicial=120)
    dock.vincular_esfera_flotante(esf)

    dock.show()
    assert dock._orbe_acoplado is True
    assert dock.orbe.isVisible() is True

    # Comprobar los 2 micrófonos del overlay (Mic Atenea / Libre y Canal Discord)
    assert dock.btn_mic_usuario.text() == "Mic: PTT"
    assert dock.btn_mic_canal.text() == "Discord: OFF"

    # El botón de Discord solo consulta estado: NUNCA conecta al bot.
    consultas: list[bool] = []
    dock._al_toggle_canal_discord = lambda activo: consultas.append(activo)
    dock._al_toggle_canal_discord_click()
    assert consultas == [False]
    assert dock._canal_discord_activo is False
    assert dock.btn_mic_canal.text() == "Discord: OFF"

    dock.set_mic_usuario_liberado(True)
    assert dock.btn_mic_usuario.text() == "Mic: Libre"
    assert dock._mic_liberado is True

    dock.set_canal_discord_activo(True)
    assert dock.btn_mic_canal.text() == "Discord: ON"
    assert dock._canal_discord_activo is True

    dock.set_mic_usuario_liberado(False)
    assert dock.btn_mic_usuario.text() == "Mic: PTT"

    dock.set_canal_discord_activo(False)
    assert dock.btn_mic_canal.text() == "Discord: OFF"

    # Desacoplar: el orbe desaparece del dock y aparece la esfera flotante
    status_x_acoplado = dock.status_label.x()
    dock.animar_desacople_esfera()
    _app.processEvents()
    assert dock._orbe_acoplado is False
    assert dock.orbe.isVisible() is False
    assert dock.brand_btn.isVisible() is False
    assert dock.status_label.x() < status_x_acoplado
    assert esf.isVisible() is True

    # Acoplar: la esfera se oculta y el orbe reaparece en el dock
    dock.marcar_orbe_acoplado(True)
    esf.ocultar_esfera()
    dock.show()
    assert dock._orbe_acoplado is True
    assert dock.orbe.isVisible() is True
    assert dock.brand_btn.isVisible() is True
    assert esf.isVisible() is False

    dock.close()
    esf.close()


def test_sondeo_orbe_no_acumula_hilos(monkeypatch: Any) -> None:
    """El tick rápido de deriva no debe lanzar un GET nuevo si el anterior sigue vivo."""
    import threading
    import time

    ov = overlay_local.OverlayLocal()
    ov._base = "http://127.0.0.1:0"
    ov._root = object()
    puerta = threading.Event()
    llamadas: list[int] = []

    def _api_get_lento(base: str, ruta: str, token: str) -> dict[str, Any] | None:
        llamadas.append(1)
        puerta.wait(2.0)
        return None

    monkeypatch.setattr(overlay_local, "_api_get", _api_get_lento)
    ov._sondear_orbe("token")
    ov._sondear_orbe("token")
    assert llamadas == [1]
    assert ov._orbe_fetch_activo is True

    puerta.set()
    limite = time.monotonic() + 2.0
    while ov._orbe_fetch_activo and time.monotonic() < limite:
        time.sleep(0.01)
    assert ov._orbe_fetch_activo is False


def test_aplicar_estado_orbe_no_repinta_emocion_igual() -> None:
    ov = overlay_local.OverlayLocal()

    class _DockFalso:
        def __init__(self) -> None:
            self.emociones: list[tuple[str, str]] = []
            self.voz: list[tuple[bool, bool]] = []

        def set_emocion_orbe(self, emo: str, color: str) -> None:
            self.emociones.append((emo, color))

        def set_voz_activa(self, habla: bool, grab: bool) -> None:
            self.voz.append((habla, grab))

    dock = _DockFalso()
    ov._qt_dock = dock
    estado: dict[str, Any] = {
        "emocion": "serena",
        "color": "#00e5ff",
        "etiqueta": "Serena",
        "duracion": 0,
        "version_pos": 5,
        "deriva": True,
        "flotante": True,
    }
    ov._aplicar_estado_orbe(estado)
    ov._aplicar_estado_orbe(dict(estado, version_pos=6))
    assert dock.emociones == [("serena", "#00e5ff")]
    assert len(dock.voz) == 2


def test_deriva_no_corta_animacion_de_acople() -> None:
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from app.ui.overlay_dock import EsferaFlotanteQt

    _app = QApplication.instance() or QApplication(["AteneaDerivaAcopleTest"])
    esf = EsferaFlotanteQt(tamano_inicial=120)
    esf.show()
    esf.move(300, 200)
    antes = esf.pos()
    esf._dockeando = True
    esf._anim_kind = "acople"

    # Un sondeo de deriva llega justo cuando la esfera se está acoplando.
    esf.mover_a_posicion("centro", x_rel=0.5, y_rel=0.5, animar=False)
    assert esf.pos() == antes
    esf._dockeando = False
    esf._anim_kind = ""
    esf.close()
