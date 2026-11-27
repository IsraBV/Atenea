"""El historial se comprime antes de rebasar el contexto de llama-server."""
from __future__ import annotations

from pathlib import Path

from api import local_server
from brain.conversacion import compresion_chat as cc

RAIZ = Path(__file__).resolve().parents[1]


def _historial(cantidad: int = 16) -> list[dict[str, str]]:
    mensajes: list[dict[str, str]] = []
    for i in range(cantidad):
        rol = "user" if i % 2 == 0 else "assistant"
        texto = f"Mensaje {i}: " + ("detalle de la conversación anterior. " * 40)
        if i == 1:
            texto += " Me llamo Israel y vivo en Madrid."
        mensajes.append({"role": rol, "content": texto})
    return mensajes


def test_estimacion_y_presupuesto_son_conservadores() -> None:
    assert cc.estimar_tokens("") == 1
    assert cc.estimar_tokens("a" * 400) == 100
    # No se comprime antes de tiempo: se reserva como maximo 1024 para la salida,
    # no los 3500 completos de max_tokens.
    historial = [{"role": "user", "content": "Hola " * 120}]
    _, comprimido = cc.comprimir_historial(
        historial, system_text="s", texto="hola", ctx_size=8192, max_tokens=3500
    )
    assert comprimido is False


def test_historial_corto_no_se_comprime() -> None:
    historial = [{"role": "user", "content": "Hola"}]
    resultado, comprimido = cc.comprimir_historial(
        historial, system_text="sistema", texto="¿qué tal?", ctx_size=8192, max_tokens=512
    )
    assert resultado == historial
    assert comprimido is False


def test_historial_largo_se_resume_y_conserva_recientes() -> None:
    historial = _historial()
    resultado, comprimido = cc.comprimir_historial(
        historial,
        system_text="sistema " * 200,
        texto="pregunta actual",
        ctx_size=4096,
        max_tokens=512,
    )
    assert comprimido is True
    assert resultado[0]["content"].startswith("[RESUMEN DE LA CONVERSACIÓN ANTERIOR]")
    assert "Me llamo Israel" in resultado[0]["content"]
    assert resultado[-1] == historial[-1]
    assert resultado[-2] == historial[-2]
    fijos = cc.estimar_tokens("sistema " * 200) + cc.estimar_tokens("pregunta actual") + 8
    presupuesto = 4096 - 512 - cc.MARGEN_TOKENS - fijos
    assert cc.tokens_de(resultado) <= presupuesto


def test_resumen_agresivo_descarta_todos_los_mensajes() -> None:
    resultado, comprimido = cc.comprimir_historial(
        _historial(), texto="hola", ctx_size=4096, max_tokens=512, agresivo=True
    )
    assert comprimido is True
    assert len(resultado) == 1
    assert resultado[0]["content"].startswith("[RESUMEN DE LA CONVERSACIÓN ANTERIOR]")


def test_api_usa_la_compresion_con_la_configuracion_del_modelo(monkeypatch) -> None:
    monkeypatch.setattr(
        local_server.config_panel,
        "leer_llm",
        lambda _dir: {"ctx_size": 2048, "max_tokens": 3500, "max_tokens_voz": 512},
    )
    resultado, comprimido = local_server.historial_dentro_del_contexto(
        _historial(),
        texto="pregunta",
        dir_config=RAIZ / "config",
        origen_voz=True,
    )
    assert comprimido is True
    assert resultado[0]["content"].startswith("[RESUMEN DE LA CONVERSACIÓN ANTERIOR]")


def test_el_chat_comprime_antes_de_inferir_y_tiene_red_de_seguridad() -> None:
    codigo = (RAIZ / "api" / "local_server.py").read_text(encoding="utf-8")
    indice_compresion = codigo.index("hist_para_modelo, _hubo_compresion =")
    indice_llamada = codigo.index("orch.responder_conversacion_detalle(")
    indice_reintento = codigo.index("agresivo=True")
    assert indice_compresion < indice_llamada < indice_reintento
    assert "historial=hist_para_modelo" in codigo
