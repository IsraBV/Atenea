"""Regresiones de la segunda fase del desbloqueo: catálogo vivo y prompts.

El catálogo escrito en `brain.qwen._SISTEMA` nunca recibía `_CATALOGO` (no
tenía el placeholder) y no mencionaba las herramientas nuevas. Además el
prompt de voz decía «no toques archivos internos» mientras la REGLA DE ORO
decía «tienes herramientas». Estas pruebas fijan el arreglo **y** que el coste
de prefill no se paga en charla normal ni en el perfil juego.
"""
from __future__ import annotations

from typing import Any

from brain import qwen
from brain.conversacion.llm_local import SISTEMA
from core import prompt_rapido

TEXTO_DIAGNOSTICO = (
    "Analiza a qwen3.6 si la culpa de que se autolimite este en lo mas interior "
    "de su modelo porque se supone que ya se puede autoreparar y nada mas no lo "
    "hace y luego le pasa asi con unas skills checa super a profundidad"
)


class _ClienteFalso:
    """Captura el system prompt sin llamar al servidor local."""

    class _Config:
        habilitado = True
        modelo = "qwen-falso"

    config = _Config()

    def __init__(self) -> None:
        self.sistema = ""

    def _peticion(self, ruta: str, cuerpo: dict[str, Any]) -> dict[str, Any]:
        self.sistema = str(cuerpo["messages"][0]["content"])
        return {
            "choices": [
                {"message": {"content": '{"accion":"conversacion","parametros":{}}'}}
            ]
        }


class _ClienteAgenteFalso:
    class _Config:
        habilitado = True
        modelo = "qwen-falso"

    config = _Config()

    def __init__(self) -> None:
        self.sistema = ""

    def responder(self, mensajes: list[dict[str, Any]]) -> str:
        self.sistema = str(mensajes[0]["content"])
        return '{"tipo":"respuesta","respuesta":"ok"}'


def test_catalogo_vivo_solo_se_inyecta_en_diagnostico():
    qwen._CACHE_CATALOGO_VIVO = None
    assert qwen.catalogo_adicional("Hola Atenea, ¿cómo estás?") == ""
    assert qwen.catalogo_adicional("Baja el volumen al 20%") == ""

    bloque = qwen.catalogo_adicional(TEXTO_DIAGNOSTICO)
    assert "HERRAMIENTAS ADICIONALES DEL CATÁLOGO VIVO" in bloque
    for nombre in (
        "leer_codigo_app",
        "proponer_autorreparacion",
        "consultar_capacidades_app",
        "inspeccionar_skill",
        "ejecutar_skill",
    ):
        assert nombre in bloque
    # Ya descritas en _SISTEMA: no se duplican ni se paga por ellas.
    assert "abrir_aplicacion" not in bloque
    assert "No toques archivos internos" not in bloque


def test_catalogo_vivo_esta_cacheado():
    qwen._CACHE_CATALOGO_VIVO = None
    primero = qwen.catalogo_adicional(TEXTO_DIAGNOSTICO)
    segundo = qwen.catalogo_adicional(TEXTO_DIAGNOSTICO)
    assert primero == segundo
    assert qwen._CACHE_CATALOGO_VIVO is not None


def test_clasificacion_recibe_el_catalogo_vivo_solo_cuando_hace_falta():
    qwen._CACHE_CATALOGO_VIVO = None
    cliente = _ClienteFalso()
    cerebro = qwen.CerebroQwen(cliente=cliente)  # type: ignore[arg-type]

    cerebro._pedir("Hola Atenea, ¿cómo estás?")
    assert "HERRAMIENTAS ADICIONALES DEL CATÁLOGO VIVO" not in cliente.sistema

    cerebro._pedir(TEXTO_DIAGNOSTICO)
    assert "HERRAMIENTAS ADICIONALES DEL CATÁLOGO VIVO" in cliente.sistema
    assert "leer_codigo_app" in cliente.sistema


def test_prompt_de_voz_ya_no_se_contradice():
    assert "DIAGNÓSTICO DE ATENEA" in SISTEMA
    assert "leer_codigo_app" in SISTEMA
    assert "proponer_autorreparacion" in SISTEMA
    assert "No toques archivos internos" not in SISTEMA
    assert "No leas ni modifiques tokens" in SISTEMA


def test_prompt_compacto_no_crece_en_charla_normal():
    base = prompt_rapido.sistema_conversacion_compacta(origen_voz=False)
    charla = prompt_rapido.sistema_conversacion_compacta(
        origen_voz=False, pregunta_usuario="Hola Atenea, ¿cómo estás?"
    )
    diagnostico = prompt_rapido.sistema_conversacion_compacta(
        origen_voz=False, pregunta_usuario=TEXTO_DIAGNOSTICO
    )
    assert "DIAGNÓSTICO DE ATENEA" not in base
    assert charla == base
    assert "DIAGNÓSTICO DE ATENEA" in diagnostico
    assert len(diagnostico) < 3000


def test_agente_incluye_flujos_bugfix_y_sdd_nativos():
    cliente = _ClienteAgenteFalso()
    cerebro = qwen.CerebroQwen(cliente=cliente)  # type: ignore[arg-type]

    resultado = cerebro.decidir_paso_agente("Quiero entender un fallo de proyecto")

    assert resultado["respuesta"] == "ok"
    assert "causa confirmada e hipótesis" in cliente.sistema
    assert "Si Israel solo pregunta qué pasó" in cliente.sistema
    assert "specs/<slug>/spec.md" in cliente.sistema
    assert "confirmación N3" in cliente.sistema
    assert "no instales `specify-cli`" in cliente.sistema
