"""Tok/s reales del modelo local, visibles en la respuesta del chat."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, ClassVar

from brain.conversacion.llm_local import (
    SERVIDOR_LLAMA_CPP,
    ClienteLLMLocal,
    ConfigLLM,
)
from brain.qwen import _metricas_llm
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos


def test_metricas_de_llama_cpp_se_normalizan():
    datos = {
        "timings": {
            "predicted_n": 8,
            "predicted_ms": 160.4,
            "predicted_per_second": 43.641986,
        },
        "usage": {"completion_tokens": 8},
    }

    assert _metricas_llm(datos) == {
        "tokens_por_segundo": 43.6,
        "tokens": 8,
        "ms": 160.4,
    }


def test_metricas_ausentes_no_rompen_la_respuesta():
    assert _metricas_llm({"choices": []}) == {}
    assert _metricas_llm(None) == {}


def test_stream_pide_usage_y_captura_timings(monkeypatch):
    class RespuestaFalsa:
        status = 200

        def __init__(self) -> None:
            self._lineas = iter(
                [
                    b'data: {"choices":[{"delta":{"content":"hola"}}]}\n\n',
                    (
                        b'data: {"choices":[],"usage":{"completion_tokens":1},'
                        b'"timings":{"predicted_n":1,"predicted_ms":20.0,'
                        b'"predicted_per_second":50.0}}\n\n'
                    ),
                    b"data: [DONE]\n\n",
                    b"",
                ]
            )

        def readline(self) -> bytes:
            return next(self._lineas, b"")

    class ConexionFalsa:
        cuerpo: ClassVar[dict[str, Any]] = {}

        def __init__(self, *_a: Any, **_k: Any) -> None:
            pass

        def request(self, _metodo: str, _url: str, body: bytes, headers: Any = None) -> None:
            ConexionFalsa.cuerpo = json.loads(body)

        def getresponse(self) -> RespuestaFalsa:
            return RespuestaFalsa()

        def close(self) -> None:
            pass

    monkeypatch.setattr(
        "brain.conversacion.llm_local.HTTPConnection", ConexionFalsa
    )
    cliente = ClienteLLMLocal(ConfigLLM(servidor=SERVIDOR_LLAMA_CPP))

    resultado = cliente._peticion_stream(
        "/chat/completions", {"model": "qwen", "messages": [], "max_tokens": 8}
    )

    assert resultado["texto"] == "hola"
    assert ConexionFalsa.cuerpo["stream_options"] == {"include_usage": True}
    assert resultado["metricas"]["predicted_per_second"] == 50.0
    assert resultado["metricas"]["usage"]["completion_tokens"] == 1


def test_orquestador_expone_las_metricas_de_ese_llamado(tmp_path: Path):
    class CerebroFalso:
        def conversar_detalle(self, _texto: str, **_kwargs: Any) -> dict[str, Any]:
            return {
                "texto": "Hola, Israel.",
                "pensamiento": "",
                "metricas": {"tokens_por_segundo": 37.2},
            }

    orch = Orquestador(
        cerebro=CerebroFalso(),
        permisos=Permisos(Config()),
        auditoria=RegistroAuditoria(tmp_path / "auditoria.jsonl"),
        ejecutor=lambda *_a: "",
    )

    texto, _ = orch.responder_conversacion_detalle("hola")

    assert texto == "Hola, Israel."
    assert orch.metricas_llm_actuales()["tokens_por_segundo"] == 37.2
