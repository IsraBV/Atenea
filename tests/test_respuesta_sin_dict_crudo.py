"""Regresión: Atenea nunca debe responder con el dict crudo de una herramienta."""
from __future__ import annotations

from core import autoverificacion
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos


def test_mensaje_de_lectura_de_codigo_no_es_dict_crudo():
    datos = {
        "status": "ok",
        "ruta_relativa": "app/ui/chat_view.py",
        "total_lineas": 3015,
        "inicio": 1545,
        "fin": 1560,
        "buscar": "",
        "coincidencias": [],
        "contenido": "def aplicar_mensajes(self, mensajes): ...",
    }
    informe = autoverificacion.verificar("leer_codigo_app", {}, datos)
    msg = autoverificacion.mensaje_para_usuario(datos, informe)
    assert not msg.lstrip().startswith("{")
    assert "'status'" not in msg
    assert "app/ui/chat_view.py" in msg
    assert "1545" in msg


def test_limite_de_pasos_sintetiza_respuesta_natural(tmp_path):
    class CerebroTerco:
        def decidir_paso_agente(self, texto, **_kw):
            return {
                "tipo": "accion",
                "razonamiento": "Sigo leyendo.",
                "plan": [],
                "accion": "consultar_capacidades_app",
                "parametros": {},
            }

        def sintetizar_respuesta_agente(self, texto, *, historial=None, observaciones=None):
            assert observaciones
            return "Revisé mis capacidades y el visor 3D está activo."

    orch = Orquestador(
        cerebro=CerebroTerco(),
        permisos=Permisos(Config()),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
    )
    res = orch.ejecutar_agente("¿qué visores tienes?", max_pasos=2)
    assert res["estado"] == "limite_pasos"
    assert res["respuesta"] == "Revisé mis capacidades y el visor 3D está activo."
