"""El panel de configuración nativo usa la API local y confirmación explícita."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from app import native_config

RAIZ = Path(__file__).resolve().parents[1]


class _ApiFalsa:
    def configuracion(self) -> dict[str, Any]:
        return {
            "multimedia_sin_confirmacion": False,
            "voz": {
                "voz": {
                    "tts_habilitado": True,
                    "tts_voz": "es_ES-PruebaNeural",
                    "push_to_talk_tecla": "ctrl+space",
                    "dispositivo_entrada": "Mic local",
                }
            },
            "sistema": {"iniciar_con_windows": False, "minimizar_al_cerrar": True},
            "cerebro": {"temperatura": 0.7, "ctx_size": 8192},
            "lista_negra": {"Spotify": {"ejecutable": "spotify.exe"}},
            "spotify": {"conectado": True},
            "gmail": {"configurado": True, "autorizado": False},
        }

    def audio_dispositivos(self) -> dict[str, Any]:
        return {
            "entradas": [{"nombre": "Mic local"}, {"nombre": "Otro mic"}],
            "salidas": [{"nombre": "Altavoces"}],
        }

    def voces(self) -> list[str]:
        return ["es_ES-PruebaNeural"]

    def spotify_playlists(self) -> dict[str, Any]:
        return {"playlists": [{"nombre": "Favoritas", "uri": "spotify:playlist:1"}]}

    def guardar_configuracion(self, seccion: str, datos: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "seccion": seccion}

    def hablar(self, texto: str, **_kwargs: Any) -> dict[str, Any]:
        return {"ok": True}

    def spotify(self, accion: str, datos: dict[str, Any] | None = None) -> dict[str, Any]:
        return {"ok": True}

    def ejecutar(self, accion: str, datos: dict[str, Any] | None = None) -> dict[str, Any]:
        return {"ok": True}


def test_el_panel_config_no_escribe_archivos_ni_necesita_keyboard() -> None:
    codigo = (RAIZ / "app" / "ui" / "config_panel.py").read_text(encoding="utf-8")
    assert "import keyboard" not in codigo
    assert "config_panel.guardar_" not in codigo
    assert "webbrowser" not in codigo
    for pestana in (
        "Permisos", "Apps", "Spotify", "Voz y Audio", "Modo juego", "Cerebro", "Inicio"
    ):
        assert f'"{pestana}"' in codigo
    assert codigo.count('"confirmar": True') >= 2
    assert 'datos["confirmar"] = True' in codigo


def test_el_panel_config_se_construye_con_la_api_falsa() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication(["Atenea"])
    avisos: list[str] = []
    panel = native_config.PanelConfiguracion(
        None,
        _ApiFalsa(),
        confirmar=lambda *_args: True,
        avisar=avisos.append,
        enviar_chat=lambda _texto: None,
        salir_app=lambda: None,
    )
    estado: dict[str, Any] = {}

    def comprobar() -> None:
        try:
            estado["tabs"] = panel.stack.count()
            estado["apps"] = panel.lista_apps.count()
            estado["playlist"] = panel.lista_playlists.item(0).text() if panel.lista_playlists.count() else ""
            estado["voz"] = panel._controles["tts_voz"].currentText()
            cmb_in = panel._controles["dispositivo_entrada"]
            estado["entradas"] = tuple(cmb_in.itemText(i) for i in range(cmb_in.count()))
            estado["temperatura"] = float(panel._cerebro_controles["temperatura"].value())
        finally:
            panel.close()
            app.quit()

    QTimer.singleShot(300, comprobar)
    app.exec()

    assert estado["tabs"] == 8
    assert estado["apps"] == 1
    assert estado["playlist"] == "Favoritas"
    assert estado["voz"] == "es_ES-PruebaNeural"
    assert estado["entradas"] == ("Mic local", "Otro mic")
    assert estado["temperatura"] == 0.7


def test_guardar_voz_convierte_sensibilidad_y_soporta_strings(tmp_path: Path) -> None:
    from core import config_panel as cp

    # Simular settings.toml en directorio temporal
    base = tmp_path
    actual = cp.guardar_voz({"overlay_sensibilidad": "10"}, dir_config=base)
    assert actual["overlay_sensibilidad"] == 10
    actual2 = cp.guardar_voz({"overlay_sensibilidad": 16}, dir_config=base)
    assert actual2["overlay_sensibilidad"] == 16
