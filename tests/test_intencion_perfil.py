"""Compuerta local de voz: intención real sí, mención suelta de 'juego' no."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from api.local_server import crear_app
from core import intencion_perfil as ip
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos
from core.schemas import Propuesta

TOKEN = "token-de-prueba"
CABECERA = {"X-Atenea-Token": TOKEN}


class _CerebroConversacion:
    def interpretar(self, texto: str) -> Propuesta:
        return Propuesta(accion="conversacion", parametros={"texto": texto})


def _cliente(tmp_path, monkeypatch: pytest.MonkeyPatch, respuesta: str):
    orquestador = Orquestador(
        permisos=Permisos(Config()),
        auditoria=RegistroAuditoria(tmp_path / "auditoria.jsonl"),
        cerebro=_CerebroConversacion(),
        ejecutor=lambda *_: "hecho",
        origen="api",
    )
    monkeypatch.setattr(
        orquestador,
        "responder_conversacion_detalle",
        lambda *_args, **_kwargs: (respuesta, ""),
    )
    aplicados: list[str] = []

    def falso_aplicar(perfil: str, **_kwargs: object) -> bool:
        aplicados.append(perfil)
        return True

    monkeypatch.setattr("core.perfiles_qwen.aplicar", falso_aplicar)
    cliente = TestClient(
        crear_app(orquestador=orquestador, token=TOKEN, dir_config=tmp_path)
    )
    return cliente, aplicados


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("activa modo juego", "juego"),
        ("Activa el modo juego", "juego"),
        ("game mode", "juego"),
        ("pon game mode porfa", "juego"),
        ("me voy a jugar un rato", "juego"),
        ("voy a jugar valorant", "juego"),
        ("necesito mas vram para la partida", "juego"),
        ("ya sabes lo del juego", "juego"),
        ("cambiale al perfil gamer", "juego"),
        ("modo trabajo", "trabajo"),
        ("sal del modo juego", "trabajo"),
        ("ya termine de jugar, volvemos", "trabajo"),
        ("cambia a modo trabajo", "trabajo"),
        ("necesito el código otra vez", "trabajo"),
    ],
)
def test_intenciones_naturales(texto: str, esperado: str) -> None:
    assert ip.detectar_intencion(texto) == esperado


@pytest.mark.parametrize(
    "texto",
    [
        "¿qué juego estás viendo?",
        "hablamos del juego de ayer",
        "el juego se ve increíble",
        "me gustó el juego",
        "vi el juego en youtube",
        "juego de palabras",
        "¿qué partida viste?",
        "luego hablamos",
        "",
    ],
)
def test_menciones_no_disparan(texto: str) -> None:
    assert ip.detectar_intencion(texto) is None


def test_marca_invisible_se_extrae_y_se_limpia() -> None:
    respuesta = "Listo, te lo acomodo. [[PERFIL:juego]]"
    assert ip.extraer_marcador(respuesta) == "juego"
    assert ip.limpiar_marcadores(respuesta) == "Listo, te lo acomodo."
    assert "PERFIL" not in ip.limpiar_marcadores(respuesta)


def test_marca_desconocida_no_autoriza() -> None:
    respuesta = "Va [[PERFIL:otro]]"
    assert ip.extraer_marcador(respuesta) is None
    assert ip.limpiar_marcadores(respuesta) == "Va"


def test_chat_por_voz_cambia_perfil_con_frase_natural(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cliente, aplicados = _cliente(
        tmp_path, monkeypatch, "Va, me acomodo. [[PERFIL:juego]]"
    )
    r = cliente.post(
        "/chat",
        headers=CABECERA,
        json={"texto": "me voy a jugar un rato", "origen_voz": True},
    )
    assert r.status_code == 200
    datos = r.json()
    assert datos["perfil_qwen"] == "juego"
    assert "PERFIL" not in datos["mensaje"]
    for _ in range(100):
        if aplicados:
            break
        time.sleep(0.02)
    assert aplicados == ["juego"]


def test_chat_por_voz_no_cambia_con_mencion_suelta(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cliente, aplicados = _cliente(tmp_path, monkeypatch, "Sí, se ve buenísimo.")
    r = cliente.post(
        "/chat",
        headers=CABECERA,
        json={"texto": "¿qué juego estás viendo?", "origen_voz": True},
    )
    assert r.status_code == 200
    assert r.json()["perfil_qwen"] == ""
    assert not aplicados


def test_marca_sola_no_autoriza_sin_intencion(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cliente, aplicados = _cliente(tmp_path, monkeypatch, "Va [[PERFIL:juego]]")
    r = cliente.post(
        "/chat",
        headers=CABECERA,
        json={"texto": "hablamos del juego de ayer", "origen_voz": True},
    )
    assert r.status_code == 200
    assert r.json()["perfil_qwen"] == ""
    assert not aplicados
