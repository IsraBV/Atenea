"""El sondeo de la API nunca debe tocar widgets Tk/Qt desde su propio hilo.

Israel reportó que el overlay se congelaba. El proceso vivo era el de Tkinter
(«Atenea Desktop Overlay»): `activar_voz()` se llamaba desde el hilo de sondeo
cada vez que la API reportaba voz activa y hacía `_status_dot.config()` fuera
del hilo de la UI. Tkinter no es thread-safe y se quedaba esperando.
"""
from __future__ import annotations

import threading
from typing import Any

from app.voz import overlay_local


class _WidgetEnHiloAjeno:
    """Falla si se toca desde otro hilo, como hace Tkinter en la práctica."""

    def __init__(self, hilo_ui: threading.Thread) -> None:
        self._hilo_ui = hilo_ui
        self.cambios: list[Any] = []

    def config(self, **kwargs: Any) -> None:
        assert threading.current_thread() is self._hilo_ui, "widget tocado fuera de la UI"
        self.cambios.append(kwargs)


class _RootFalso:
    """Ejecuta en el acto los callbacks encolados, simulando el event loop."""

    def __init__(self, hilo_ui: threading.Thread) -> None:
        self._hilo_ui = hilo_ui
        self._tareas: list[Any] = []

    def after(self, _ms: int, callback: Any, *args: Any) -> None:
        self._tareas.append((callback, args))

    def drenar(self) -> None:
        tareas, self._tareas = self._tareas, []
        for callback, args in tareas:
            callback(*args)


def test_activar_voz_desde_hilo_de_sondeo_no_toca_el_widget() -> None:
    hilo_ui = threading.current_thread()
    ov = overlay_local.OverlayLocal({})
    ov._ui_thread = hilo_ui
    ov._root = _RootFalso(hilo_ui)
    ov._status_dot = _WidgetEnHiloAjeno(hilo_ui)

    def _sondeo() -> None:
        ov.activar_voz(True, duracion=3.5)

    hilo = threading.Thread(target=_sondeo, name="atenea-overlay-poll-test")
    hilo.start()
    hilo.join(timeout=2)

    assert not hilo.is_alive()
    assert ov._voz_activa is True
    assert ov._status_dot.cambios == []
    assert len(ov._root._tareas) == 1  # encolado, no ejecutado en el sondeo
    ov._root.drenar()  # el event loop lo ejecuta en el hilo de la UI
    assert ov._status_dot.cambios == [{"fg": "#35D07F"}]


def test_activar_voz_en_el_hilo_ui_sigue_siendo_inmediato() -> None:
    hilo_ui = threading.current_thread()
    ov = overlay_local.OverlayLocal({})
    ov._ui_thread = hilo_ui
    ov._root = _RootFalso(hilo_ui)
    ov._status_dot = _WidgetEnHiloAjeno(hilo_ui)

    ov.activar_voz(False)
    assert ov._status_dot.cambios == [{"fg": overlay_local.PURPLE}]
    assert ov._root._tareas == []


def test_activar_voz_encola_desde_un_hilo_real() -> None:
    hilo_ui = threading.current_thread()
    ov = overlay_local.OverlayLocal({})
    ov._ui_thread = hilo_ui
    ov._root = _RootFalso(hilo_ui)
    ov._status_dot = _WidgetEnHiloAjeno(hilo_ui)
    errores: list[BaseException] = []

    def _sondeo() -> None:
        try:
            ov.activar_voz(True, duracion=3.5)
        except BaseException as exc:  # pragma: no cover - solo si regresa el bug
            errores.append(exc)

    hilo = threading.Thread(target=_sondeo, name="atenea-overlay-poll-test")
    hilo.start()
    hilo.join(timeout=2)

    assert not hilo.is_alive()
    assert errores == []
    assert ov._status_dot.cambios == []
    ov._root.drenar()
    assert ov._status_dot.cambios == [{"fg": "#35D07F"}]
