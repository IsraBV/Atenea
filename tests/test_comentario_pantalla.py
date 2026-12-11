"""Comentarios espontáneos de pantalla: cadencia, cooldown y voz única."""

from __future__ import annotations

import time

from app.voz.overlay_local import OverlayLocal
from core.comentario_pantalla import MotorComentarioPantalla

AHORA = 1_000_000.0


def _decidir(**kwargs: object):
    base: dict[str, object] = {
        "ahora": AHORA,
        "ultimo_comentario": AHORA - 200,
        "ultima_interaccion": AHORA - 60,
        "cambio_visual": 0.20,
        "hay_pantalla": True,
        "ocupado": False,
        "comentarios_recientes": (),
    }
    base.update(kwargs)
    return MotorComentarioPantalla().decidir(**base)  # type: ignore[arg-type]


def test_no_comenta_sin_monitor_compartido() -> None:
    d = _decidir(hay_pantalla=False)
    assert d.hablar is False
    assert "pantalla" in d.motivo


def test_no_comenta_si_hay_voz_o_trabajo() -> None:
    d = _decidir(ocupado=True)
    assert d.hablar is False
    assert "voz" in d.motivo or "trabajo" in d.motivo


def test_no_interrumpe_al_usuario() -> None:
    d = _decidir(ultima_interaccion=AHORA - 5)
    assert d.hablar is False
    assert "interactuando" in d.motivo


def test_respeta_cooldown_entre_comentarios() -> None:
    d = _decidir(ultimo_comentario=AHORA - 20)
    assert d.hablar is False
    assert "cooldown" in d.motivo


def test_comenta_cuando_la_escena_cambia() -> None:
    d = _decidir()
    assert d.hablar is True
    assert d.motivo == "cambio visual"


def test_pantalla_estable_espera_antes_de_hablar() -> None:
    d = _decidir(cambio_visual=0.0, ultimo_comentario=AHORA - 100)
    assert d.hablar is False
    assert "cambio" in d.motivo


def test_pantalla_estable_habla_de_vez_en_cuando() -> None:
    d = _decidir(cambio_visual=0.0, ultimo_comentario=AHORA - 300)
    assert d.hablar is True
    assert "estable" in d.motivo


def test_limite_por_hora() -> None:
    recientes = tuple(AHORA - i * 60 for i in range(30))
    d = _decidir(comentarios_recientes=recientes)
    assert d.hablar is False
    assert "límite" in d.motivo


class _HiloSincrono:
    def __init__(self, target: object, **_kwargs: object) -> None:
        self._target = target

    def start(self) -> None:
        self._target()  # type: ignore[operator]


class _ThreadingSincrono:
    """Delega todo a ``threading`` salvo ``Thread``, que corre en línea."""

    Thread = _HiloSincrono

    def __getattr__(self, nombre: str) -> object:
        import threading as _threading

        return getattr(_threading, nombre)


def _voz(**kwargs: object) -> dict[str, object]:
    base: dict[str, object] = {
        "comentario_pantalla_habilitado": True,
        "comentario_pantalla_intervalo_segundos": 4,
        "comentario_pantalla_cooldown_segundos": 90,
        "comentario_pantalla_cambio_minimo": 0.08,
        "comentario_pantalla_silencio_usuario_segundos": 12,
        "comentario_pantalla_max_por_hora": 30,
        "tts_habilitado": False,
    }
    base.update(kwargs)
    return base


def _preparar_overlay(monkeypatch, **voz_kwargs: object):
    import app.voz.overlay_local as modulo
    from app.voz import vision_local

    monkeypatch.setattr(modulo, "threading", _ThreadingSincrono())
    monkeypatch.setattr(
        "core.config_panel.leer_voz", lambda *a, **k: _voz(**voz_kwargs)
    )
    monkeypatch.setattr(
        vision_local,
        "obtener_ultimo_stream_keyframe",
        lambda **_kwargs: {"b64": "foto", "thumb": b"thumb"},
    )
    overlay = OverlayLocal()
    overlay._token = "token"
    overlay._ultimo_comentario_pantalla = 0.0
    overlay._ultimo_evento_usuario = time.time() - 120
    overlay._thumb_comentario_pantalla = b"thumb"
    posts: list[dict[str, object]] = []
    monkeypatch.setattr(
        modulo,
        "_api_post",
        lambda *args, **kwargs: posts.append({"args": args, "kwargs": kwargs})
        or {"ok": True},
    )
    return overlay, modulo, posts


def test_no_comenta_si_esta_desactivado(monkeypatch) -> None:
    overlay, _modulo, posts = _preparar_overlay(
        monkeypatch, comentario_pantalla_habilitado=False
    )
    assert overlay._quizas_comentar_pantalla() is False
    assert posts == []


def test_no_comenta_si_esta_ocupado(monkeypatch) -> None:
    overlay, _modulo, posts = _preparar_overlay(monkeypatch)
    overlay._procesando_voz = True
    assert overlay._quizas_comentar_pantalla() is False
    assert posts == []


def test_no_comenta_si_ya_hablo_hace_poco(monkeypatch) -> None:
    overlay, _modulo, posts = _preparar_overlay(monkeypatch)
    overlay._ultimo_comentario_pantalla = time.time()
    assert overlay._quizas_comentar_pantalla() is False
    assert posts == []


def test_comentario_hablado_una_sola_vez(monkeypatch) -> None:
    overlay, _modulo, posts = _preparar_overlay(monkeypatch)
    monkeypatch.setattr(
        overlay,
        "_generar_comentario_pantalla",
        lambda _b64, _actividad: "¡Esa jugada se vio increíble, Israel!",
    )

    assert overlay._quizas_comentar_pantalla() is True
    assert overlay._comentario_pantalla_en_curso is False
    assert len(posts) == 1
    payload = posts[0]["args"][3]  # type: ignore[index]
    assert payload["mensaje"] == "¡Esa jugada se vio increíble, Israel!"  # type: ignore[index]
    # Un segundo intento inmediato respeta el cooldown y no vuelve a hablar.
    assert overlay._quizas_comentar_pantalla() is False
    assert len(posts) == 1


def test_frase_vacia_no_habla(monkeypatch) -> None:
    overlay, _modulo, posts = _preparar_overlay(monkeypatch)
    monkeypatch.setattr(overlay, "_generar_comentario_pantalla", lambda *_a: "")
    assert overlay._quizas_comentar_pantalla() is True
    assert posts == []
    assert overlay._comentario_pantalla_en_curso is False
