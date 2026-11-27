"""Las vistas complementarias son nativas (PySide6) y usan la API local."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from app import native_views
from app.ui import views_panel

RAIZ = Path(__file__).resolve().parents[1]


class _ApiFalsa:
    def obs_estado(self) -> dict[str, Any]:
        return {
            "ok": True,
            "conectado": True,
            "grabando": False,
            "transmitiendo": True,
            "escena_actual": "Juego / Pantalla",
            "escenas": ["Charla / Cámara", "Juego / Pantalla", "Pausa / BRB"],
        }

    def obs(self, accion: str, datos: dict[str, Any] | None = None) -> dict[str, Any]:
        return {"ok": True, "mensaje": f"OBS: {accion}"}

    def overlay_estado(self) -> dict[str, Any]:
        return {"activo": True}

    def overlay(self, accion: str) -> dict[str, Any]:
        return {"ok": True}

    def obs_chat_mensajes(self, limite: int = 20) -> dict[str, Any]:
        return {"mensajes": [{"usuario": "Luis", "texto": "hola Atenea"}]}

    def obs_chat_conectar(self, canal: str) -> dict[str, Any]:
        return {"ok": True, "mensaje": f"#{canal}"}

    def obs_chat_mensaje(self, usuario: str, texto: str) -> dict[str, Any]:
        return {"ok": True}

    def capturar_pantalla(self) -> dict[str, Any]:
        return {"ok": True, "mensaje": "Captura guardada"}

    def configuracion(self) -> dict[str, Any]:
        return {"spotify": {"conectado": True}}


def test_las_vistas_incluyen_rutinas_recordatorios_y_browser_source() -> None:
    codigo = (RAIZ / "app" / "ui" / "views_panel.py").read_text(encoding="utf-8")
    for nombre in ("Overlays/OBS", "Rutinas", "Notas", "Recordatorios", "Integraciones"):
        assert f'"{nombre}"' in codigo
    for frase in ("empezamos directo", "Modo stream", "Pausa de 5 minutos", "Terminamos directo"):
        assert frase in codigo
    assert "http://127.0.0.1:8765/overlay" in codigo
    assert "Hidratación" in codigo and "Descanso visual" in codigo
    assert "webbrowser" not in codigo and "pywebview" not in codigo


def test_las_vistas_se_construyen_y_guardan_notas_en_local(tmp_path, monkeypatch) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setattr(views_panel, "RUTA_NOTAS", tmp_path / "notas.json")
    app = QApplication.instance() or QApplication(["Atenea"])

    avisos: list[str] = []
    config_abierta: list[str] = []
    panel = native_views.PanelVistas(
        None,
        _ApiFalsa(),
        avisar=avisos.append,
        enviar_chat=lambda _texto: None,
        abrir_config=config_abierta.append,
    )
    estado: dict[str, Any] = {}

    def comprobar() -> None:
        try:
            estado["tabs"] = panel.stack.count()
            estado["obs"] = panel.vista_obs.badge_obs.text()
            estado["escenas"] = sum(
                1 for i in range(panel.vista_obs._lay_escenas.count())
                if panel.vista_obs._lay_escenas.itemAt(i).widget() is not None
            )
            estado["chat"] = panel.vista_obs.lista_chat.item(0).text() if panel.vista_obs.lista_chat.count() else ""
            estado["rutinas"] = len(views_panel.RUTINAS)
            panel.vista_notas.texto_nota.setPlainText("Nota de prueba local")
            panel.vista_notas._guardar_nota()
            estado["notas"] = panel.vista_notas.lista_notas.count()
            estado["archivo"] = (tmp_path / "notas.json").read_text(encoding="utf-8")
            panel.vista_notas._borrar_nota()
            estado["notas_tras_borrar"] = panel.vista_notas.lista_notas.count()
        except BaseException as exc:
            estado["error"] = repr(exc)
        finally:
            panel.close()
            app.quit()

    QTimer.singleShot(300, comprobar)
    app.exec()

    assert "error" not in estado, estado.get("error")
    assert estado["tabs"] == 5
    assert "conectado" in estado["obs"] and "Juego / Pantalla" in estado["obs"]
    assert estado["escenas"] == 3
    assert estado["chat"] == "Luis: hola Atenea"
    assert estado["rutinas"] == len(views_panel.RUTINAS)
    assert estado["notas"] == 1 and "Nota de prueba local" in estado["archivo"]
    assert estado["notas_tras_borrar"] == 0
