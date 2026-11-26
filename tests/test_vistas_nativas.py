"""Las vistas complementarias son nativas y usan la API local."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from app import native_views

RAIZ = Path(__file__).resolve().parents[1]


class _ApiFalsa:
    def obs_estado(self) -> dict[str, Any]:
        return {
            "ok": True, "conectado": True, "grabando": False, "transmitiendo": True,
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


def test_las_vistas_incluyen_rutinas_recordatorios_y_browser_source() -> None:
    codigo = (RAIZ / "app" / "native_views.py").read_text(encoding="utf-8")
    for nombre in ("Overlays/OBS", "Rutinas", "Notas", "Recordatorios", "Integraciones"):
        assert f'"{nombre}"' in codigo
    for frase in ("empezamos directo", "Modo stream", "Pausa de 5 minutos", "Terminamos directo"):
        assert frase in codigo
    assert "http://127.0.0.1:8765/overlay" in codigo
    assert "Hidratación" in codigo and "Descanso visual" in codigo
    assert "webbrowser" not in codigo and "pywebview" not in codigo


def test_las_vistas_se_construyen_y_guardan_notas_en_local(tmp_path, monkeypatch) -> None:
    import tkinter as tk

    monkeypatch.setattr(native_views, "RUTA_NOTAS", tmp_path / "notas.json")
    root = tk.Tk()
    root.withdraw()
    avisos: list[str] = []
    config_abierta: list[str] = []
    panel = native_views.PanelVistas(
        root,
        _ApiFalsa(),
        avisar=avisos.append,
        enviar_chat=lambda _texto: None,
        abrir_config=config_abierta.append,
    )
    panel.pack(fill="both", expand=True)
    estado: dict[str, Any] = {}

    def comprobar() -> None:
        try:
            estado["tabs"] = len(panel.notebook.tabs())
            estado["obs"] = str(panel.etiqueta_obs.cget("text"))
            estado["escenas"] = len(panel.marco_escenas.winfo_children())
            estado["chat"] = panel.lista_chat.get(0)
            estado["rutinas"] = sum(
                len(w.winfo_children()) >= 3
                and str(w.winfo_children()[-1].cget("text")) == "Ejecutar por voz"
                for w in panel._vistas["Rutinas"].winfo_children()
            )
            tarjetas = [
                w for w in panel._vistas["Recordatorios"].winfo_children()
                if len(w.winfo_children()) >= 2
            ]
            def texto_de(widget) -> str:
                try:
                    return str(widget.cget("text"))
                except Exception:
                    return ""

            def descendientes(widget):
                for hijo in widget.winfo_children():
                    yield hijo
                    yield from descendientes(hijo)

            estado["recordatorios"] = " ".join(
                texto_de(hijo)
                for tarjeta in tarjetas
                for hijo in [tarjeta, *descendientes(tarjeta)]
            )
            panel.texto_nota.insert("1.0", "Nota de prueba local")
            panel._guardar_nota()
            estado["notas"] = panel.lista_notas.size()
            estado["archivo"] = (tmp_path / "notas.json").read_text(encoding="utf-8")
            panel._borrar_nota()
            estado["notas_tras_borrar"] = panel.lista_notas.size()
        except BaseException as exc:
            estado["error"] = repr(exc)
        finally:
            root.destroy()

    root.after(400, comprobar)
    root.mainloop()

    assert "error" not in estado, estado.get("error")
    assert estado["tabs"] == 5
    assert "🟢 conectado" in estado["obs"] and "Juego / Pantalla" in estado["obs"]
    assert estado["escenas"] == 3
    assert estado["chat"] == "Luis: hola Atenea"
    assert estado["rutinas"] == 4
    assert "Hidratación" in estado["recordatorios"]
    assert estado["notas"] == 1 and "Nota de prueba local" in estado["archivo"]
    assert estado["notas_tras_borrar"] == 0
