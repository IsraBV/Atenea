"""Regresiones de la vista nativa: burbujas a izquierda/derecha, placeholder y Mayús+Enter."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from app.ui import chat_view
from app.ui.chat_view import ComposerTextEdit, MessageBubbleWidget, VistaChat


@pytest.fixture(scope="module")
def app_qt():
    app = QApplication.instance() or QApplication([])
    yield app


def test_placeholder_solo_dice_escribe_a_atenea(app_qt) -> None:
    editor = ComposerTextEdit()

    assert editor.placeholderText() == "Escribe a Atenea"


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
