"""Regresiones de la vista nativa: burbujas a izquierda/derecha, placeholder y Mayús+Enter."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QTimer, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from app.ui import chat_view
from app.ui.chat_view import (
    ComposerTextEdit,
    MessageBubbleWidget,
    PasoReasoningAccordion,
    VistaChat,
)


@pytest.fixture(scope="module")
def app_qt():
    app = QApplication.instance() or QApplication([])
    yield app


def test_placeholder_solo_dice_escribe_a_atenea(app_qt) -> None:
    editor = ComposerTextEdit()

    assert editor.placeholderText() == "Escribe a Atenea"


def test_acordeon_muestra_archivo_y_comando_registrados(app_qt) -> None:
    acordeon = PasoReasoningAccordion(
        "Proceso · 1 paso",
        [
            {
                "tipo": "actividad",
                "categoria": "terminal",
                "texto": "Ejecutó comando de terminal",
                "estado": "listo",
                "recurso": "C:/proyecto",
                "detalle": "$ python -m pytest\ncwd: C:/proyecto\ncodigo 0",
            }
        ],
        abierto=True,
    )
    texto = "\n".join(etiqueta.text() for etiqueta in acordeon.findChildren(QLabel))

    assert "Ejecutó comando de terminal" in texto
    assert "$ python -m pytest" in texto
    assert "C:/proyecto" in texto


def test_acordeon_muestra_comando_pendiente_sin_marcarlo_ejecutado(app_qt) -> None:
    acordeon = PasoReasoningAccordion(
        "Proceso · 1 paso",
        [
            {
                "tipo": "actividad",
                "categoria": "terminal_propuesta",
                "texto": "Comando propuesto; esperando permiso",
                "estado": "ack",
                "recurso": "C:/proyecto",
                "detalle": "$ python -m pytest\nNo ejecutado; permiso pendiente.",
            }
        ],
        abierto=True,
    )
    texto = "\n".join(etiqueta.text() for etiqueta in acordeon.findChildren(QLabel))

    assert "Comando propuesto; esperando permiso" in texto
    assert "$ python -m pytest" in texto
    assert "No ejecutado; permiso pendiente." in texto


def test_acordeon_muestra_el_estado_de_la_accion(app_qt) -> None:
    acordeon = PasoReasoningAccordion(
        "En proceso",
        [
            {
                "tipo": "actividad",
                "categoria": "archivo_leido",
                "texto": "Leyendo archivo",
                "estado": "en_curso",
                "recurso": "src/main.py",
            }
        ],
        abierto=True,
    )
    texto = "\n".join(etiqueta.text() for etiqueta in acordeon.findChildren(QLabel))

    assert "En curso" in texto
    assert "src/main.py" in texto


def test_chat_no_presenta_etapas_genericas_como_trabajo_real(app_qt) -> None:
    vista = _vista_prueba()
    try:
        vista._insertar_burbuja(
            {
                "rol": "assistant",
                "texto": "Respuesta normal.",
                "meta": {
                    "pasos": [
                        {"texto": "Analyzed user prompt (10 chars)", "estado": "listo"},
                        {"texto": "Thinking conversational response", "estado": "listo"},
                        {"texto": "Compact conversational reply", "estado": "listo"},
                    ]
                },
            }
        )

        assert not vista._cont_msgs.findChildren(PasoReasoningAccordion)
    finally:
        _cerrar(vista)


def test_codigo_shell_sin_evidencia_se_marca_como_no_ejecutado(app_qt) -> None:
    codigo = "cd ~/Desktop/emuladol && ls -la"
    burbuja = MessageBubbleWidget(
        {
            "rol": "assistant",
            "texto": f"```bash\n{codigo}\n```",
            "meta": {"pasos": []},
        },
        al_copiar=lambda *_: None,
        al_editar=lambda *_: None,
        al_borrar=lambda *_: None,
    )
    try:
        etiquetas = "\n".join(label.text() for label in burbuja.findChildren(QLabel))
        assert "No ejecutado" in etiquetas
    finally:
        burbuja.close()


def test_codigo_shell_se_marca_ejecutado_solo_con_evidencia(app_qt) -> None:
    codigo = "python -m pytest"
    burbuja = MessageBubbleWidget(
        {
            "rol": "assistant",
            "texto": f"```bash\n{codigo}\n```",
            "meta": {
                "pasos": [
                    {
                        "tipo": "actividad",
                        "categoria": "terminal",
                        "estado": "listo",
                        "detalle": f"$ {codigo}\ncodigo 0",
                    }
                ]
            },
        },
        al_copiar=lambda *_: None,
        al_editar=lambda *_: None,
        al_borrar=lambda *_: None,
    )
    try:
        etiquetas = "\n".join(label.text() for label in burbuja.findChildren(QLabel))
        assert "No ejecutado" not in etiquetas
    finally:
        burbuja.close()


def test_burbuja_de_usuario_muestra_nombre_sin_contenido_binario(app_qt) -> None:
    prompt = "Analiza este exe."
    texto_con_binario = (
        f"{prompt}\n\n### Archivo 1: game_scarlett_master.exe\n"
        "MZ\x90\x00This program cannot run in DOS mode."
    )
    burbuja = MessageBubbleWidget(
        {
            "rol": "user",
            "texto": texto_con_binario,
            "meta": {
                "texto_usuario": texto_con_binario,
                "archivos_info": [
                    {"nombre": "game_scarlett_master.exe", "formato": "exe", "tamano": 1024}
                ],
            },
        },
        al_copiar=lambda *_: None,
        al_editar=lambda *_: None,
        al_borrar=lambda *_: None,
    )
    try:
        etiquetas = "\n".join(label.text() for label in burbuja.findChildren(QLabel))

        assert burbuja.texto_original == prompt
        assert "game_scarlett_master.exe" in etiquetas
        assert "MZ" not in etiquetas
    finally:
        burbuja.close()


def test_adjuntar_exe_pasa_contenido_al_analisis_sin_mostrarlo(app_qt, tmp_path) -> None:
    class _Api(_ApiBasica):
        def __init__(self) -> None:
            self.extraidos: list[tuple[str, bytes]] = []

        def extraer_archivo(self, nombre, datos):
            self.extraidos.append((nombre, datos))
            return {
                "nombre": nombre,
                "texto": "Informe de análisis estático: PE x64",
                "analisis_estatico": True,
            }

    vista = _vista_prueba()
    api = _Api()
    vista.api = api
    vista._en_hilo = lambda tarea, *_args, **_kwargs: tarea()
    archivo = tmp_path / "game_scarlett_master.exe"
    archivo.write_bytes(b"MZ\x90\x00This program cannot run in DOS mode.")
    try:
        vista._procesar_documento(str(archivo))

        assert api.extraidos == [(archivo.name, archivo.read_bytes())]
        assert vista._adjuntos[0]["nombre"] == archivo.name
        assert vista._adjuntos[0]["texto"].startswith("Informe de análisis estático")
        assert vista._adjuntos[0]["analisis_estatico"] is True
    finally:
        _cerrar(vista)


def test_sondeo_sigue_activo_si_llega_antes_de_abrir_el_canal(app_qt, monkeypatch) -> None:
    vista = _vista_prueba()
    programados: list[tuple[int, object]] = []
    monkeypatch.setattr(
        chat_view.QTimer,
        "singleShot",
        lambda espera, funcion: programados.append((espera, funcion)),
    )
    try:
        vista._enviando = True
        vista._pid_actual = "pid-race"

        vista._aplicar_progreso(
            "pid-race",
            {"eventos": [], "siguiente": 0, "fin": True},
        )

        assert programados
        assert programados[0][0] == 220
    finally:
        _cerrar(vista)


def test_mayus_enter_duplica_la_caja_y_enter_la_restaura(app_qt) -> None:
    editor = ComposerTextEdit()
    base = editor.height()

    shift_enter = QKeyEvent(
        QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier
    )
    editor.keyPressEvent(shift_enter)

    assert editor.height() >= base * 2 - 2
    assert editor.toPlainText().endswith("\n")

    enter = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
    editor.keyPressEvent(enter)

    assert editor.height() < base * 2


def test_burbujas_de_usuario_derecha_y_atenea_izquierda(app_qt) -> None:
    class _Api:
        def listar_chats(self, *_a, **_kw):
            return []

        def listar_proyectos(self, *_a, **_kw):
            return []

        def obtener_chat(self, *_a, **_kw):
            return {}

    class _Puente:
        def publicar(self, fn, *args, **kwargs):
            return None

    vista = VistaChat(_Api(), _Puente(), avisar=lambda *_a: None)
    vista._timer_sync_chat.stop()
    try:
        vista.aplicar_mensajes(
            [
                {"rol": "user", "texto": "hola", "id": "u1", "creado": ""},
                {"rol": "assistant", "texto": "qué tal", "id": "a1", "creado": ""},
            ]
        )
        burbujas = vista._cont_msgs.findChildren(MessageBubbleWidget)
        assert len(burbujas) == 2

        usuario = next(b for b in burbujas if b.rol == "user")
        atenea = next(b for b in burbujas if b.rol == "assistant")

        fila_usuario = usuario.parent().layout()
        fila_atenea = atenea.parent().layout()
        assert fila_usuario.itemAt(0) is not None and fila_usuario.itemAt(0).widget() is None
        assert fila_usuario.itemAt(1).widget() is usuario
        assert fila_atenea.itemAt(0).widget() is atenea
        assert fila_atenea.itemAt(1) is not None and fila_atenea.itemAt(1).widget() is None
    finally:
        vista._timer_sync_chat.stop()
        vista._mic_meter_timer.stop()
        vista.close()
        QApplication.processEvents()


def test_burbujas_se_ajustan_al_ancho_del_chat_redimensionado(app_qt) -> None:
    vista = _vista_prueba()
    vista.resize(1100, 720)
    vista.show()
    try:
        vista.aplicar_mensajes(
            [
                {
                    "rol": "assistant",
                    "texto": "Respuesta larga para validar el ajuste. " * 500,
                    "id": "a1",
                }
            ]
        )
        QTest.qWait(80)
        burbuja = vista._cont_msgs.findChild(MessageBubbleWidget)
        assert burbuja is not None
        assert vista.scroll.verticalScrollBar().maximum() > 0

        vista.resize(480, 600)
        QTest.qWait(80)

        ancho_viewport = vista.scroll.viewport().width()
        assert burbuja.maximumWidth() <= int(ancho_viewport * 0.9)
        assert burbuja.width() <= ancho_viewport
        assert vista.scroll.verticalScrollBar().maximum() > 0
    finally:
        _cerrar(vista)


def test_historial_se_desplaza_al_final_al_mostrarse_tarde(app_qt) -> None:
    vista = _vista_prueba()
    vista.resize(1100, 760)
    mensajes = [
        {"rol": "user", "texto": f"mensaje {i}\n" + ("detalle\n" * 5), "id": f"u{i}"}
        for i in range(30)
    ]
    try:
        vista.aplicar_mensajes(mensajes)
        QTest.qWait(80)

        vista.show()
        QTest.qWait(180)

        barra = vista.scroll.verticalScrollBar()
        assert barra.maximum() > 0
        assert barra.value() == barra.maximum()
    finally:
        _cerrar(vista)


def test_historial_se_desplaza_al_final_al_reabrir_vista_oculta(app_qt) -> None:
    vista = _vista_prueba()
    vista.resize(1100, 760)
    mensajes = [
        {"rol": "user", "texto": f"mensaje {i}\n" + ("detalle\n" * 5), "id": f"u{i}"}
        for i in range(30)
    ]
    try:
        vista.show()
        vista.aplicar_mensajes(mensajes)
        QTest.qWait(180)
        assert vista.scroll.verticalScrollBar().maximum() > 0

        vista.hide()
        vista.scroll.verticalScrollBar().setValue(0)
        vista.aplicar_mensajes(
            [
                {
                    "rol": "user",
                    "texto": f"mensaje actualizado {i}\n" + ("detalle\n" * 5),
                    "id": f"v{i}",
                }
                for i in range(30)
            ]
        )
        QTest.qWait(100)

        vista.show()
        QTest.qWait(180)

        barra = vista.scroll.verticalScrollBar()
        assert barra.value() == barra.maximum()
    finally:
        _cerrar(vista)


def test_scroll_pendiente_se_aplica_al_mostrarse_el_area_de_chat(app_qt) -> None:
    vista = _vista_prueba()
    vista.resize(1100, 760)
    vista.show()
    vista.scroll.hide()
    mensajes = [
        {"rol": "user", "texto": f"mensaje {i}\n" + ("detalle\n" * 5), "id": f"u{i}"}
        for i in range(30)
    ]
    try:
        vista.aplicar_mensajes(mensajes)
        QTest.qWait(100)

        vista.scroll.show()
        QTest.qWait(180)

        barra = vista.scroll.verticalScrollBar()
        assert barra.maximum() > 0
        assert barra.value() == barra.maximum()
    finally:
        _cerrar(vista)


def test_scroll_llega_al_final_si_el_contenido_crece_tarde(app_qt) -> None:
    vista = _vista_prueba()
    vista.resize(1100, 760)
    vista.show()
    try:
        vista.aplicar_mensajes(
            [{"rol": "user", "texto": "mensaje corto", "id": "u1"}]
        )
        QTimer.singleShot(
            350,
            lambda: vista._insertar_burbuja(
                {
                    "rol": "assistant",
                    "texto": "respuesta tardía\n" + ("contenido adicional\n" * 50),
                    "id": "a1",
                }
            ),
        )

        QTest.qWait(1200)

        barra = vista.scroll.verticalScrollBar()
        assert barra.maximum() > 0
        assert barra.value() == barra.maximum()
    finally:
        _cerrar(vista)


def test_titulo_superior_del_chat_no_se_muestra(app_qt) -> None:
    class _Api:
        def listar_chats(self, *_a, **_kw):
            return []

        def listar_proyectos(self, *_a, **_kw):
            return []

    class _Puente:
        def publicar(self, fn, *args, **kwargs):
            return None

    vista = VistaChat(_Api(), _Puente(), avisar=lambda *_a: None)
    vista._timer_sync_chat.stop()
    try:
        assert vista.lbl_titulo_chat.isVisible() is False
    finally:
        vista._timer_sync_chat.stop()
        vista._mic_meter_timer.stop()
        vista.close()
        QApplication.processEvents()


class _ApiBasica:
    def listar_chats(self, *_a, **_kw):
        return []

    def listar_proyectos(self, *_a, **_kw):
        return []


class _PuenteInmediato:
    def publicar(self, fn, *args, **kwargs):
        fn(*args, **kwargs)


def _vista_prueba():
    vista = VistaChat(_ApiBasica(), _PuenteInmediato(), avisar=lambda *_a: None)
    vista._timer_sync_chat.stop()
    return vista


def _textos(vista):
    return [
        b.texto_original
        for b in vista._cont_msgs.findChildren(MessageBubbleWidget)
    ]


def _cerrar(vista) -> None:
    vista._timer_sync_chat.stop()
    vista._mic_meter_timer.stop()
    vista.close()
    QApplication.processEvents()
    # Destruir mientras la QApplication sigue viva evita fallos al cerrar Python.
    from shiboken6 import delete

    delete(vista)


def test_proyecto_se_expande_en_su_pestana_y_muestra_sus_chats(app_qt) -> None:
    vista = _vista_prueba()
    try:
        vista._tab_lista = "proyectos"
        vista._proyectos_cache = [
            {
                "id": "p1",
                "nombre": "Proyecto uno",
                "carpeta": "C:/proyecto",
                "chats": [{"id": "c1", "titulo": "Chat del proyecto"}],
            }
        ]
        vista._filtrar_lista()

        vista._al_clic_item(vista.lista.item(0))

        assert vista._tab_lista == "proyectos"
        assert vista.lista.count() == 3
        assert vista.lista.item(1).data(Qt.ItemDataRole.UserRole + 2) == "nuevo_chat_proyecto"
        chat_item = vista.lista.item(2)
        assert chat_item.data(Qt.ItemDataRole.UserRole + 2) == "chat_proyecto"
        assert chat_item.data(Qt.ItemDataRole.UserRole) == "c1"

        abiertos: list[str] = []
        vista.abrir_chat = lambda chat_id: abiertos.append(chat_id)
        vista._al_clic_item(chat_item)
        assert abiertos == ["c1"]
        assert vista._tab_lista == "proyectos"
    finally:
        _cerrar(vista)


def test_pestana_chats_filtra_conversaciones_de_proyectos(app_qt) -> None:
    vista = _vista_prueba()
    try:
        vista._tab_lista = "chats"
        vista._chats_cache = [
            {"id": "libre", "titulo": "Chat libre"},
            {"id": "proyecto", "titulo": "Chat de proyecto", "proyecto_id": "p1"},
        ]

        vista._filtrar_lista()

        assert vista.lista.count() == 1
        assert vista.lista.item(0).data(Qt.ItemDataRole.UserRole) == "libre"
    finally:
        _cerrar(vista)


def test_papelera_de_chat_de_proyecto_permite_eliminar_uno_o_todos(app_qt) -> None:
    vista = _vista_prueba()
    try:
        vista._tab_lista = "proyectos"
        vista._proyectos_cache = [
            {
                "id": "p1",
                "nombre": "Proyecto uno",
                "carpeta": "C:/proyecto",
                "chats": [
                    {"id": "c1", "titulo": "Chat uno"},
                    {"id": "c2", "titulo": "Chat dos"},
                ],
            }
        ]
        vista._filtrar_lista()
        vista._al_clic_item(vista.lista.item(0))

        chat_item = vista.lista.item(2)
        fila_chat = vista.lista.itemWidget(chat_item)
        papelera = fila_chat.findChild(QPushButton)
        assert papelera is not None

        papelera.click()

        assert vista._seleccionados == {"c1"}
        assert vista._ids_visibles() == ["c1", "c2"]
        vista._alternar_seleccionar_todos()
        assert vista._seleccionados == {"c1", "c2"}

        eliminacion: list[tuple[list[str], bool]] = []
        vista._borrar_items = lambda ids, *, es_proyecto: eliminacion.append(
            (ids, es_proyecto)
        )
        vista._eliminar_seleccion()
        assert eliminacion == [(["c1", "c2"], False)]
    finally:
        _cerrar(vista)


def test_papelera_de_proyecto_sigue_seleccionando_carpetas(app_qt) -> None:
    vista = _vista_prueba()
    try:
        vista._tab_lista = "proyectos"
        vista._proyectos_cache = [
            {"id": "p1", "nombre": "Proyecto uno", "carpeta": "", "chats": []}
        ]
        vista._filtrar_lista()

        fila_proyecto = vista.lista.itemWidget(vista.lista.item(0))
        papelera = fila_proyecto.findChild(QPushButton)
        assert papelera is not None
        papelera.click()

        assert vista._seleccion_es_proyecto is True
        assert vista._seleccionados == {"p1"}
        assert vista._ids_visibles() == ["p1"]
    finally:
        _cerrar(vista)


def test_recarga_tardia_no_sobrescribe_el_mensaje_editado(app_qt) -> None:
    vista = _vista_prueba()
    try:
        vista._chat_actual = "c1"
        vista._gen_recarga = 1
        vista.aplicar_mensajes(
            [{"rol": "user", "texto": "texto editado", "id": "u1", "creado": ""}]
        )
        # Llega tarde la recarga que disparo "editar y retroceder".
        vista._aplicar_mensajes_si_actual(
            0, [{"rol": "user", "texto": "texto anterior", "id": "u0", "creado": ""}]
        )
        assert "texto editado" in _textos(vista)
        assert "texto anterior" not in _textos(vista)
    finally:
        _cerrar(vista)


def test_respuesta_pendiente_tambien_recarga_el_chat(app_qt, monkeypatch) -> None:
    monkeypatch.setattr(
        chat_view.ConfirmModal, "preguntar", staticmethod(lambda *_a, **_kw: False)
    )
    vista = _vista_prueba()
    vistos: list[str] = []
    vista.abrir_chat = lambda cid: vistos.append(cid)
    try:
        vista._respuesta_lista(
            {
                "chat_id": "c1",
                "decision": "pendiente_confirmacion",
                "mensaje": "¿Confirmas?",
                "nivel": 1,
            }
        )
        assert vistos == ["c1"]
    finally:
        _cerrar(vista)


def test_progreso_vivo_muestra_solo_actividad_real_y_actualiza_su_estado(
    app_qt,
) -> None:
    vista = _vista_prueba()
    vista._pid_actual = "actividad-real"
    evento_inicio = {
        "tipo": "actividad",
        "categoria": "archivo_leido",
        "texto": "Leyó archivo",
        "estado": "en_curso",
        "recurso": "src/main.py",
        "detalle": "",
    }
    try:
        vista._aplicar_progreso(
            "actividad-real",
            {
                "siguiente": 3,
                "eventos": [
                    {
                        "tipo": "etapa",
                        "texto": "Analyzed user prompt (10 chars)",
                        "estado": "search",
                    },
                    {
                        "tipo": "etapa",
                        "texto": "Thinking conversational response",
                        "estado": "think",
                    },
                    evento_inicio,
                ],
            },
        )

        assert vista._acordeon_vivo._btn_toggle.text() == "En proceso"
        assert len(vista._pasos_vivos) == 1
        fila_inicio = "\n".join(
            label.text()
            for label in vista._acordeon_vivo.findChildren(QLabel)
        )
        assert "Leyó archivo" in fila_inicio
        assert "src/main.py" in fila_inicio
        assert "En curso" in fila_inicio
        assert "Thinking conversational response" not in fila_inicio

        evento_fin = {**evento_inicio, "estado": "listo"}
        vista._aplicar_progreso(
            "actividad-real",
            {"siguiente": 4, "eventos": [evento_fin]},
        )
        assert len(vista._pasos_vivos) == 1
        assert vista._pasos_vivos[0]["estado"] == "listo"
        fila_fin = "\n".join(
            label.text()
            for label in vista._acordeon_vivo.findChildren(QLabel)
        )
        assert "Completado" in fila_fin
    finally:
        _cerrar(vista)


def test_confirmar_accion_muestra_progreso_y_conserva_detener(
    app_qt, monkeypatch
) -> None:
    monkeypatch.setattr(
        chat_view.ConfirmModal, "preguntar", staticmethod(lambda *_a, **_kw: True)
    )
    vista = _vista_prueba()
    tareas: list[tuple[object, str]] = []
    llamadas: list[tuple[str, str, str | None]] = []
    vista._en_hilo = lambda tarea, nombre="", **_kwargs: tareas.append(
        (tarea, nombre)
    )
    vista.abrir_chat = lambda _chat_id: None
    vista.api.confirmar = lambda confirm_id, respuesta, progreso_id=None: (
        llamadas.append((confirm_id, respuesta, progreso_id)) or {"ok": True}
    )
    try:
        vista._respuesta_lista(
            {
                "chat_id": "c1",
                "decision": "pendiente_confirmacion",
                "id": "confirmar-1",
                "mensaje": "¿Ejecutar?",
                "nivel": 2,
            }
        )

        assert vista._enviando is True
        assert vista._pid_actual
        progreso_id = vista._pid_actual
        assert vista.btn_enviar.isEnabled() is False
        assert vista.btn_detener.isHidden() is False
        tarea_confirmar = next(
            tarea for tarea, nombre in tareas if nombre == "atenea-confirmar"
        )
        assert any(nombre == "atenea-progreso" for _, nombre in tareas)
        tarea_confirmar()
        assert llamadas == [("confirmar-1", "si", progreso_id)]
    finally:
        _cerrar(vista)


def test_respuesta_error_tambien_recarga_el_chat(app_qt) -> None:
    vista = _vista_prueba()
    vistos: list[str] = []
    vista.abrir_chat = lambda cid: vistos.append(cid)
    try:
        vista._chat_actual = "c1"
        vista._respuesta_error("fallo local")
        assert vistos == ["c1"]
    finally:
        _cerrar(vista)


def test_sincronizacion_reemplaza_burbuja_optimista_sin_duplicar(app_qt) -> None:
    vista = _vista_prueba()
    tareas: list[object] = []
    vista._en_hilo = lambda tarea, *_args, **_kwargs: tareas.append(tarea)
    vista._chat_actual = "c1"
    historial = [
        {"rol": "user", "texto": "mensaje anterior", "id": "u1", "meta": {}}
    ]
    try:
        vista.aplicar_mensajes(historial)
        vista.entrada.setPlainText("mi mensaje nuevo")
        vista.enviar()

        assert any(str(m.get("id", "")).startswith("temp_") for m in vista._mensajes_cache)

        vista._enviando = False
        sincronizados = historial + [
            {"rol": "user", "texto": "mi mensaje nuevo", "id": "u2", "meta": {}}
        ]
        vista._aplicar_sincronizacion_chat("c1", sincronizados, {}, {}, [])
        QTest.qWait(20)

        assert _textos(vista).count("mi mensaje nuevo") == 1
        assert vista._mensajes_cache[-1]["id"] == "u2"
    finally:
        _cerrar(vista)


def test_editar_mensaje_quita_la_rama_anterior_antes_del_envio(app_qt) -> None:
    vista = _vista_prueba()
    vista._en_hilo = lambda *_args, **_kwargs: None
    historial = [
        {"rol": "user", "texto": "texto original", "id": "u1", "meta": {}},
        {"rol": "assistant", "texto": "respuesta anterior", "id": "a1", "meta": {}},
        {"rol": "user", "texto": "siguiente mensaje", "id": "u2", "meta": {}},
    ]
    try:
        vista._chat_actual = "c1"
        vista.aplicar_mensajes(historial)
        vista._editar_mensaje(historial[0])
        assert vista._mensaje_en_edicion_id == "u1"
        vista.entrada.setPlainText("texto corregido")
        vista.enviar()
        QTest.qWait(20)

        assert _textos(vista) == ["texto corregido"]
        assert len(vista._mensajes_cache) == 1
        assert vista._mensajes_cache[0]["id"].startswith("temp_")
    finally:
        _cerrar(vista)


def test_respuesta_de_envio_cancelado_no_cambia_el_envio_actual(app_qt) -> None:
    vista = _vista_prueba()
    try:
        vista._chat_actual = "c1"
        vista._pid_actual = "envio-actual"
        vista._enviando = True

        vista._respuesta_lista({"chat_id": "c1"}, "envio-anterior")
        vista._respuesta_error("error antiguo", "envio-anterior")

        assert vista._pid_actual == "envio-actual"
        assert vista._enviando is True
    finally:
        _cerrar(vista)


def test_edicion_fallida_no_envia_un_mensaje_duplicado(app_qt) -> None:
    class _Api:
        def __init__(self) -> None:
            self.envios = 0

        def retroceder(self, *_args):
            return {"ok": False}

        def enviar(self, *_args):
            self.envios += 1
            return {"ok": True}

    vista = _vista_prueba()
    api = _Api()
    errores: list[str] = []
    vista.api = api
    vista._en_hilo = lambda tarea, *_args, **_kwargs: tarea()
    vista._respuesta_error = lambda error, *_args: errores.append(error)
    vista._sondear_progreso = lambda *_args: None
    try:
        vista._chat_actual = "c1"
        vista._mensajes_cache = [
            {"rol": "user", "texto": "texto original", "id": "u1", "meta": {}}
        ]
        vista._mensaje_en_edicion_id = "u1"
        vista.entrada.setPlainText("texto editado")

        vista.enviar()

        assert api.envios == 0
        assert errores and "No se pudo editar" in errores[0]
    finally:
        _cerrar(vista)
