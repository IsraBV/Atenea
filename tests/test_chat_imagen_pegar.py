"""Regresiones Qt del pegado de imágenes en el chat nativo."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QMimeData
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QLabel

from app.ui.chat_view import (
    ComposerTextEdit,
    MessageBubbleWidget,
    _codificar_imagen,
    _mime_a_imagen,
)


@pytest.fixture(scope="module")
def app_qt():
    app = QApplication.instance() or QApplication([])
    yield app
    # No cerramos la app: pytest puede reutilizarla en otros módulos Qt.


def _imagen_roja() -> QImage:
    imagen = QImage(80, 60, QImage.Format.Format_RGB32)
    imagen.fill(QColor("red"))
    return imagen


def test_mime_con_qimage_se_codifica_como_data_url(app_qt) -> None:
    mime = QMimeData()
    mime.setImageData(_imagen_roja())

    dato, nombre = _mime_a_imagen(mime)

    assert dato.startswith("data:image/jpeg;base64,")
    assert nombre == "imagen_portapapeles.jpg"


def test_composer_emite_imagen_al_pegar_mime(app_qt) -> None:
    """Ctrl+V, botón derecho de pegado y drop comparten insertFromMimeData."""
    editor = ComposerTextEdit()
    vistos: list[tuple[str, str]] = []
    editor.imagen_pegada.connect(lambda dato, nombre: vistos.append((dato, nombre)))

    mime = QMimeData()
    mime.setImageData(_imagen_roja())
    editor.insertFromMimeData(mime)

    assert len(vistos) == 1
    assert vistos[0][0].startswith("data:image/jpeg;base64,")


def test_burbuja_nativa_pinta_imagen_guardada_en_meta(app_qt) -> None:
    dato, _ = _codificar_imagen(_imagen_roja(), "captura.png")
    mensaje = {
        "rol": "user",
        "texto": "[imagen]",
        "meta": {"imagenes": [dato]},
    }

    burbuja = MessageBubbleWidget(
        mensaje,
        al_copiar=lambda _texto: None,
        al_editar=lambda _mensaje: None,
        al_borrar=lambda _mensaje: None,
    )

    miniaturas = [
        lbl for lbl in burbuja.findChildren(QLabel)
        if lbl.pixmap() is not None and not lbl.pixmap().isNull()
    ]
    assert any(lbl.toolTip() == "Imagen adjunta" for lbl in miniaturas)
