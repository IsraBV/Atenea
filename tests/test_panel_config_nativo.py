"""El panel de configuración nativo usa la API local y confirmación explícita."""
from __future__ import annotations

from pathlib import Path
from typing import Any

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
    codigo = (RAIZ / "app" / "native_config.py").read_text(encoding="utf-8")
    assert "import keyboard" not in codigo
    assert "config_panel.guardar_" not in codigo
    assert "webbrowser" not in codigo
    for pestana in (
        "Permisos", "Apps", "Spotify", "Voz y Audio", "Modo juego", "Cerebro", "Inicio"
    ):
        assert f'"{pestana}"' in codigo
    # Toda escritura debe llevar la confirmación que exige el backend.
    assert codigo.count('datos["confirmar"] = True') >= 2
    assert '"confirmar": True' in codigo


def test_el_panel_config_se_construye_con_la_api_falsa() -> None:
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()
    avisos: list[str] = []
    panel = native_config.PanelConfiguracion(
        root,
        _ApiFalsa(),
        confirmar=lambda *_args: True,
        avisar=avisos.append,
        enviar_chat=lambda _texto: None,
        salir_app=lambda: None,
    )
    panel.pack(fill="both", expand=True)
    estado: dict[str, Any] = {}

    def comprobar() -> None:
        estado["tabs"] = len(panel.notebook.tabs())
        estado["apps"] = panel.lista_apps.size()
        estado["playlist"] = panel.lista_playlists.get(0)
        estado["voz"] = str(panel._vars["tts_voz"].get())
        estado["entradas"] = tuple(panel._vars["dispositivo_entrada"]["values"])
        estado["temperatura"] = float(panel._cerebro_vars["temperatura"].get())
        root.destroy()

    # Los resultados llegan en hilos y se aplican con after(): hace falta mainloop.
    root.after(400, comprobar)
    root.mainloop()

    assert estado["tabs"] == 7
    assert estado["apps"] == 1
    assert estado["playlist"] == "Favoritas"
    assert estado["voz"] == "es_ES-PruebaNeural"
    assert estado["entradas"] == ("Mic local", "Otro mic")
    assert estado["temperatura"] == 0.7
