"""Pruebas del desbloqueo de contexto, pasos y filtrado en modo Razonamiento Máximo."""
from __future__ import annotations

from core import perfiles_qwen, tool_registry
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos


def test_detector_razonamiento_maximo_y_filtro_herramientas():
    prev = perfiles_qwen.estado()["perfil_nombre"]
    try:
        perfiles_qwen.sincronizar("Razonamiento Máximo", motivo="test")
        assert perfiles_qwen.es_razonamiento_maximo() is True

        perfiles_qwen.sincronizar("RAM 64GB + Juegos", motivo="test")
        assert perfiles_qwen.es_razonamiento_maximo() is False
    finally:
        perfiles_qwen.sincronizar(prev, motivo="restore")

    catalogo_codigo = tool_registry.generar_catalogo_texto(solo_codigo=True)
    assert "leer_codigo_app" in catalogo_codigo
    assert "proponer_autorreparacion" in catalogo_codigo
    assert "spotify_reproducir" not in catalogo_codigo
    assert "obs_cambiar_escena" not in catalogo_codigo
    assert "esp32_comando" not in catalogo_codigo


def test_razonamiento_maximo_no_recorta_codigo_a_600_chars(tmp_path, monkeypatch):
    monkeypatch.setattr(perfiles_qwen, "es_razonamiento_maximo", lambda: True)

    codigo_largo = "x = 1\n" * 400  # 2,400 chars (> 600 chars)
    observaciones_recibidas: list[list[dict]] = []

    def ejecutor_falso(accion, parametros, permisos):
        return {
            "status": "ok",
            "ruta_relativa": "app/ui/chat_view.py",
            "inicio": 1,
            "fin": 400,
            "total_lineas": 400,
            "contenido": codigo_largo,
        }

    class CerebroMultilectura:
        def __init__(self):
            self.paso = 0

        def decidir_paso_agente(self, texto, *, historial=None, observaciones=None, **_kw):
            self.paso += 1
            observaciones_recibidas.append(list(observaciones or []))
            if self.paso == 1:
                return {
                    "tipo": "accion",
                    "razonamiento": "Leo el primer archivo.",
                    "plan": ["Leer archivo 1", "Leer archivo 2", "Responder"],
                    "accion": "leer_codigo_app",
                    "parametros": {"ruta_relativa": "app/ui/chat_view.py", "inicio": 1, "fin": 200},
                }
            if self.paso == 2:
                # En Razonamiento Máximo, forzar_plan NO secuestró el paso 2 y llegó el código completo
                return {
                    "tipo": "accion",
                    "razonamiento": "Leo el segundo bloque.",
                    "plan": ["Leer archivo 2", "Responder"],
                    "accion": "leer_codigo_app",
                    "parametros": {"ruta_relativa": "app/ui/chat_view.py", "inicio": 201, "fin": 400},
                }
            return {
                "tipo": "respuesta",
                "razonamiento": "Ya revisé ambos bloques.",
                "respuesta": "Analicé ambos bloques de chat_view.py correctamente.",
            }

    orch = Orquestador(
        cerebro=CerebroMultilectura(),
        permisos=Permisos(Config()),
        auditoria=RegistroAuditoria(tmp_path / "audit.jsonl"),
        ejecutor=ejecutor_falso,
    )
    res = orch.ejecutar_agente("Quita el botón duplicado de tu app en chat_view.py", max_pasos=8)
    assert res["estado"] == "completado"
    assert len(res["pasos"]) == 2  # Pudo hacer 2 lecturas sin ser secuestrado por forzar_plan
    contenido_visto = observaciones_recibidas[1][0]["datos"]["contenido"]
    assert len(contenido_visto) == len(codigo_largo)
