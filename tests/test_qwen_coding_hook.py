"""Pruebas unitarias de Fase 4: hook minimo de codigo/aprendizajes en brain/qwen.py."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from brain.qwen import CerebroQwen
from core import perfiles_qwen
from core.code_guardrails import contexto_codigo_para_agente


class _ClienteFalso:
    def __init__(self, respuesta: dict[str, Any] | None = None) -> None:
        self.config = SimpleNamespace(habilitado=True, modelo="qwen4-35b-a3b")
        self.capturas: list[list[dict[str, Any]]] = []
        self._respuesta = respuesta or {
            "content": "Listo.",
            "reasoning": "",
            "tool_calls": [],
        }

    def responder_agente(self, mensajes: list[dict[str, Any]], **_kwargs: Any) -> dict[str, Any]:
        self.capturas.append(mensajes)
        return dict(self._respuesta)


def test_contexto_codigo_inyecta_aprendizajes_y_reglas_solo_para_stack_relevante() -> None:
    ctx_dart = contexto_codigo_para_agente(
        "Corrige el bug de descarga en mobile/lib/desklink_api.dart",
        max_chars=2400,
    )
    assert "DISCIPLINA DE CODIGO Y CONTRATOS" in ctx_dart
    assert "ediciones: [{buscar, reemplazar}]" in ctx_dart
    assert "sessionId" in ctx_dart
    assert "APRENDIZAJES RELEVANTES (dart)" in ctx_dart
    assert len(ctx_dart) <= 2400

    ctx_py = contexto_codigo_para_agente(
        "Arregla el bug en el script Python de calculo con pytest",
        max_chars=2400,
    )
    assert "DISCIPLINA DE CODIGO Y CONTRATOS" in ctx_py
    # Un turno puramente Python no debe contaminarse con aprendizajes de Flutter/DeskLink
    assert "APRENDIZAJES RELEVANTES" not in ctx_py
    assert "rejectRingingCall" not in ctx_py


def test_brain_qwen_inyecta_hook_en_turnos_codigo_y_prioriza_error_compacto(monkeypatch) -> None:
    monkeypatch.setattr(perfiles_qwen, "es_modo_juego", lambda: False)
    monkeypatch.setattr(perfiles_qwen, "es_razonamiento_maximo", lambda: False)
    cliente = _ClienteFalso()
    cerebro = CerebroQwen(cliente=cliente)  # type: ignore[arg-type]

    cerebro.decidir_paso_agente(
        "Revisa el bug de codigo en el proyecto mobile/lib/desklink_api.dart",
        observaciones=[
            {
                "paso": 1,
                "accion": "ejecutar_pruebas_proyecto",
                "ok": False,
                "parametros": {"runner": "flutter_analyze"},
                "datos": {
                    "status": "fallo",
                    "runner": "flutter_analyze",
                    "codigo_salida": 1,
                    "salida": "X" * 5000,
                    "error_compacto": "error: lib/desklink_api.dart:42: Undefined name 'sessionId'",
                },
            }
        ],
    )

    assert len(cliente.capturas) == 1
    mensajes = cliente.capturas[0]
    sistema = mensajes[0]["content"]
    assert "DISCIPLINA DE CODIGO Y CONTRATOS" in sistema
    assert "APRENDIZAJES RELEVANTES" in sistema

    # La observacion de la herramienta prioriza el error literal compacto en vez de la salida gigante
    tool_msgs = [m for m in mensajes if m.get("role") == "tool"]
    assert len(tool_msgs) == 1
    assert "ERROR LITERAL:" in tool_msgs[0]["content"]
    assert "Undefined name 'sessionId'" in tool_msgs[0]["content"]


def test_brain_qwen_no_inyecta_hook_en_charla_ni_en_modo_juego(monkeypatch) -> None:
    cliente = _ClienteFalso()
    cerebro = CerebroQwen(cliente=cliente)  # type: ignore[arg-type]

    monkeypatch.setattr(perfiles_qwen, "es_modo_juego", lambda: False)
    monkeypatch.setattr(perfiles_qwen, "es_razonamiento_maximo", lambda: False)
    cerebro.decidir_paso_agente("Abre Spotify y pon musica relajada")
    assert "DISCIPLINA DE CODIGO Y CONTRATOS" not in cliente.capturas[-1][0]["content"]

    monkeypatch.setattr(perfiles_qwen, "es_modo_juego", lambda: True)
    cerebro.decidir_paso_agente("Arregla el codigo Python de mi proyecto")
    assert "DISCIPLINA DE CODIGO Y CONTRATOS" not in cliente.capturas[-1][0]["content"]
