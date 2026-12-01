"""Regresiones del enrutamiento agéntico desde /chat.

Antes Qwen recibía el catalogo dinamico solo en `/agente/ejecutar`, endpoint que
ninguna UI llamaba. Estas pruebas fijan que los diagnósticos y las peticiones
operativas que el clasificador no reconoce llegan al catálogo vivo, sin
convertir conversación normal en una acción.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from api.local_server import crear_app
from core import intencion_agente
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos
from core.schemas import Propuesta

TEXTO_DIAGNOSTICO = (
    "Analiza a qwen3.6 si la culpa de que se autolimite este en lo mas interior "
    "de su modelo porque se supone que ya se puede autoreparar y nada mas no lo "
    "hace y luego le pasa asi con unas skills checa super a profundidad"
)


class CerebroSinHerramientas:
    """Imita al fallo real: contesta prosa, nunca emite JSON de accion."""

    nombre = "sin_herramientas"

    def interpretar(self, texto: str) -> Propuesta:
        return Propuesta(
            accion="conversacion", parametros={"texto": texto}, confianza=0.9
        )

    def decidir_paso_agente(self, texto: str, **kwargs: Any) -> dict[str, Any]:
        return {
            "tipo": "respuesta",
            "razonamiento": "Sin herramientas visibles.",
            "respuesta": "Pásame el código y te digo en qué línea está.",
        }


@pytest.fixture
def cliente_agente(tmp_path: Path):
    settings = tmp_path / "settings.toml"
    settings.write_text(
        '[auth]\ntoken = "tok-123"\n\n[voz]\ntts_habilitado = false\ntts_volumen = 100\n',
        encoding="utf-8",
    )
    orch = Orquestador(
        permisos=Permisos(Config(modo_estricto=False, internet_habilitado=True)),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        cerebro=CerebroSinHerramientas(),
        ejecutor=lambda accion, parametros, permisos: "Simulado.",
        origen="api",
    )
    app = crear_app(orquestador=orch, token="tok-123", dir_config=tmp_path)
    return TestClient(app), tmp_path, orch


def test_detector_no_se_secuestra_de_charla_ni_multimedia():
    assert intencion_agente.requiere_agente(TEXTO_DIAGNOSTICO) is True
    assert intencion_agente.requiere_agente("Hola Atenea, ¿cómo estás?") is False
    assert intencion_agente.requiere_agente("Baja el volumen al 20%") is False
    assert intencion_agente.requiere_agente(
        TEXTO_DIAGNOSTICO, es_chat_seguidores=True
    ) is False
    assert intencion_agente.requiere_agente(
        TEXTO_DIAGNOSTICO, es_consulta_pantalla=True
    ) is False
    assert intencion_agente.ruta_sugerida(TEXTO_DIAGNOSTICO) in {
        "brain/qwen.py",
        "core/autoreparacion.py",
        "api/local_server.py",
    }


def test_cli_para_visual_studio_se_enruta_al_agente():
    texto = "Haz un CLI para Visual Studio"

    assert intencion_agente.es_consulta_programacion(texto)
    assert intencion_agente.requiere_agente(texto)
    assert intencion_agente.es_confirmacion_de_agente(
        "Va hazlo", "Voy a crear un CLI para Visual Studio."
    )


def test_detector_operativo_solo_deriva_peticiones_de_herramienta():
    assert intencion_agente.requiere_agente_operativo(
        "Por favor, abre Chrome en mi computadora"
    )
    assert intencion_agente.requiere_agente_operativo(
        "Usa la skill para convertir este archivo"
    )
    assert not intencion_agente.requiere_agente_operativo(
        "¿Qué skills tienes?"
    )
    assert not intencion_agente.requiere_agente_operativo(
        "Hola Atenea, ¿cómo estás?"
    )
    assert not intencion_agente.requiere_agente_operativo(
        "¿Tienes acceso a mi computadora para abrir Chrome?"
    )
    assert not intencion_agente.requiere_agente_operativo(
        "Por favor, abre Chrome en mi computadora",
        es_chat_seguidores=True,
    )
    assert not intencion_agente.requiere_agente_operativo(
        "¿Puedes ver mi pantalla?",
        es_consulta_pantalla=True,
    )


def test_orquestador_fuerza_lectura_si_modelo_respondio_prosa(tmp_path: Path):
    orch = Orquestador(
        permisos=Permisos(Config(modo_estricto=False, internet_habilitado=True)),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        cerebro=CerebroSinHerramientas(),
        ejecutor=lambda accion, parametros, permisos: "Simulado.",
        origen="api",
    )
    res = orch.ejecutar_agente(TEXTO_DIAGNOSTICO, max_pasos=2)
    assert res["pasos"], "El agente debe registrar al menos un paso."
    assert res["pasos"][0]["accion"] == "leer_codigo_app"
    assert "Pásame el código" not in str(res.get("respuesta") or "")


def test_chat_no_paga_clasificacion_extra_en_diagnostico(cliente_agente, monkeypatch):
    """El agente ya trae el catálogo vivo: no se clasifica dos veces."""
    client, _tmp, orch = cliente_agente
    vistos: dict[str, int] = {"clasificaciones": 0}

    def falsa_clasificacion(texto: str):
        vistos["clasificaciones"] += 1
        return Propuesta(accion="conversacion", parametros={}), None, 0

    monkeypatch.setattr(orch, "preparar_texto", falsa_clasificacion)
    monkeypatch.setattr(
        orch,
        "ejecutar_agente",
        lambda texto, **kw: {
            "ok": True,
            "estado": "completado",
            "respuesta": "Listo, ya leí el código.",
            "pasos": [],
        },
    )
    r = client.post(
        "/chat",
        json={"texto": TEXTO_DIAGNOSTICO},
        headers={"X-Atenea-Token": "tok-123"},
    )
    assert r.status_code == 200
    assert vistos["clasificaciones"] == 0


def test_chat_desvia_diagnostico_al_agente(cliente_agente, monkeypatch):
    client, _tmp, orch = cliente_agente
    vistos: dict[str, Any] = {}

    def falso_agente(texto: str, **kwargs: Any) -> dict[str, Any]:
        vistos["texto"] = texto
        vistos["kwargs"] = kwargs
        callback_progreso = kwargs.get("en_progreso")
        assert callable(callback_progreso)
        callback_progreso("Analizando paso 1…", "en_curso", "")
        callback_progreso("Analizando paso 1…", "listo", "")
        from core import progreso

        progreso.registrar_actividad(
            "archivo_leido",
            "Leyó código de Atenea",
            recurso="api/local_server.py",
        )
        return {
            "ok": True,
            "estado": "completado",
            "respuesta": "Ya revisé el código: el fallo está en el enrutamiento de /chat.",
            "razonamiento": "Leí el código relevante.",
            "pasos": [{"accion": "leer_codigo_app", "ok": True}],
        }

    monkeypatch.setattr(orch, "ejecutar_agente", falso_agente)
    r = client.post(
        "/chat",
        json={"texto": TEXTO_DIAGNOSTICO},
        headers={"X-Atenea-Token": "tok-123"},
    )
    assert r.status_code == 200
    cuerpo = r.json()
    assert "Ya revisé el código" in cuerpo["mensaje"]
    assert cuerpo["agente"]["estado"] == "completado"
    assert cuerpo["agente"]["pasos"] == ["leer_codigo_app"]
    assert vistos["texto"] == TEXTO_DIAGNOSTICO
    etapa = next(
        paso
        for paso in cuerpo["pasos"]
        if paso.get("texto") == "Analizando paso 1…"
    )
    assert etapa["estado"] == "listo"


def test_chat_desvia_cli_visual_studio_al_agente(cliente_agente, monkeypatch):
    client, _tmp, orch = cliente_agente
    vistos: list[str] = []

    def falso_agente(texto: str, **_kwargs: Any) -> dict[str, Any]:
        vistos.append(texto)
        return {
            "ok": True,
            "estado": "completado",
            "respuesta": "¿En qué carpeta quieres que cree el proyecto?",
            "pasos": [],
        }

    monkeypatch.setattr(orch, "ejecutar_agente", falso_agente)
    texto = "Haz un CLI para Visual Studio"
    respuesta = client.post(
        "/chat",
        json={"texto": texto},
        headers={"X-Atenea-Token": "tok-123"},
    ).json()

    assert vistos == [texto]
    assert "carpeta" in respuesta["mensaje"]


@pytest.mark.parametrize(
    "afirmacion",
    [
        "Empiezo generando el código base para el CLI.",
        "Ya leí el código relevante.",
        "Ya creé el script para Visual Studio.",
        "Ya ejecuté el comando de compilación.",
    ],
)
def test_chat_no_afirma_trabajo_sin_actividad_de_herramienta(
    cliente_agente, monkeypatch, afirmacion
):
    client, _tmp, orch = cliente_agente
    monkeypatch.setattr(
        orch,
        "ejecutar_agente",
        lambda *_a, **_kw: {
            "ok": True,
            "estado": "completado",
            "respuesta": afirmacion,
            "pasos": [],
        },
    )

    respuesta = client.post(
        "/chat",
        json={"texto": TEXTO_DIAGNOSTICO},
        headers={"X-Atenea-Token": "tok-123"},
    ).json()

    assert "No inicié esa acción" in respuesta["mensaje"]


def test_confirmacion_no_elige_un_plan_de_autorreparacion_ajeno(
    cliente_agente, monkeypatch
):
    from core import autoreparacion

    client, _tmp, _orch = cliente_agente
    chat_id = client.post(
        "/chats",
        json={"titulo": "Confirmación segura"},
        headers={"X-Atenea-Token": "tok-123"},
    ).json()["chat"]["id"]
    client.post(
        "/chat/mensaje_asistente",
        json={
            "chat_id": chat_id,
            "mensaje": "Preparé un plan de autorreparación. Responde sí para aplicarlo.",
        },
        headers={"X-Atenea-Token": "tok-123"},
    )
    ejecuciones: list[str] = []
    monkeypatch.setattr(
        autoreparacion,
        "listar_planes",
        lambda **_kw: [{"plan_id": "plan-ajeno", "estado": "pendiente_permiso"}],
    )
    monkeypatch.setattr(
        autoreparacion,
        "ejecutar_plan",
        lambda plan_id, **_kw: ejecuciones.append(plan_id),
    )

    respuesta = client.post(
        "/chat",
        json={"chat_id": chat_id, "texto": "Va hazlo"},
        headers={"X-Atenea-Token": "tok-123"},
    ).json()

    assert respuesta["decision"] == "sin_confirmacion_pendiente"
    assert ejecuciones == []


def test_chat_reintenta_pedido_operativo_no_clasificado_con_catalogo_vivo(
    cliente_agente, monkeypatch
):
    client, _tmp, orch = cliente_agente
    vistos: dict[str, Any] = {}

    def clasificacion_conversacional(texto: str, contexto: Any = None):
        return Propuesta(accion="conversacion", parametros={"texto": texto}), None, 0

    def agente_pendiente(texto: str, **kwargs: Any) -> dict[str, Any]:
        vistos["texto"] = texto
        vistos["kwargs"] = kwargs
        return {
            "ok": False,
            "estado": "pendiente_confirmacion",
            "respuesta": "",
            "pasos": [{"accion": "abrir_aplicacion", "ok": False}],
            "propuesta": Propuesta(
                accion="abrir_aplicacion",
                parametros={"app": "Chrome"},
            ),
        }

    monkeypatch.setattr(orch, "preparar_texto", clasificacion_conversacional)
    monkeypatch.setattr(orch, "ejecutar_agente", agente_pendiente)
    texto = "Por favor, abre Chrome en mi computadora"
    r = client.post(
        "/chat",
        json={"texto": texto},
        headers={"X-Atenea-Token": "tok-123"},
    )

    assert r.status_code == 200
    cuerpo = r.json()
    assert "permiso explícito" in cuerpo["mensaje"]
    assert cuerpo["agente"]["pasos"] == ["abrir_aplicacion"]
    assert vistos["texto"] == texto


def test_chat_muestra_y_recuerda_la_propuesta_terminal_pendiente(
    cliente_agente, monkeypatch
):
    client, _tmp, orch = cliente_agente
    comando = "python -m pytest tests/test_terminal_y_confirmacion.py -q"
    ejecuciones: list[tuple[Any, ...]] = []

    def clasificacion_conversacional(texto: str, contexto: Any = None):
        return Propuesta(accion="conversacion", parametros={"texto": texto}), None, 0

    def agente_pendiente(texto: str, **kwargs: Any) -> dict[str, Any]:
        return {
            "ok": False,
            "estado": "pendiente_confirmacion",
            "respuesta": "",
            "pasos": [],
            "propuesta": Propuesta(
                accion="ejecutar_terminal",
                parametros={"comando": comando, "cwd": "", "timeout": 45},
            ),
        }

    monkeypatch.setattr(orch, "preparar_texto", clasificacion_conversacional)
    monkeypatch.setattr(orch, "ejecutar_agente", agente_pendiente)
    monkeypatch.setattr(
        orch,
        "responder_conversacion_compacta",
        lambda *args, **kwargs: ("No hay una propuesta pendiente.", ""),
    )
    monkeypatch.setattr(
        orch,
        "ejecutar_propuesta",
        lambda *args, **kwargs: ejecuciones.append(args),
    )

    primera = client.post(
        "/chat",
        json={"texto": "Ejecuta un comando en terminal"},
        headers={"X-Atenea-Token": "tok-123"},
    ).json()

    assert primera["decision"] == "pendiente_confirmacion"
    assert comando in primera["mensaje"]
    assert "No ejecuté nada todavía" in primera["mensaje"]
    propuesta_paso = next(
        paso
        for paso in primera["pasos"]
        if paso.get("categoria") == "terminal_propuesta"
    )
    assert comando in propuesta_paso["detalle"]

    consulta = client.post(
        "/chat",
        json={
            "chat_id": primera["chat_id"],
            "texto": "Pero cuál es la propuesta?",
        },
        headers={"X-Atenea-Token": "tok-123"},
    ).json()

    assert consulta["decision"] == "informacion_propuesta"
    assert comando in consulta["mensaje"]
    assert ejecuciones == []
    mensajes = client.get(
        f"/chats/{primera['chat_id']}", headers={"X-Atenea-Token": "tok-123"}
    ).json()["mensajes"]
    ultima_respuesta = next(m for m in reversed(mensajes) if m["rol"] == "assistant")
    assert ultima_respuesta["meta"]["confirmacion_pendiente"]["id"] == primera["id"]
