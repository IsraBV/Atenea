"""Skills de memoria (N1): recordar, consultar y olvidar (AT-11).

La memoria solo cambia con una orden explicita del usuario. Las skills no
deciden por su cuenta: reciben parametros ya validados por el orquestador.
"""
from __future__ import annotations

from typing import Any

from memory.sqlite_store import Memoria

_memoria: Memoria | None = None


def configurar_memoria(memoria: Memoria | None) -> None:
    """Permite inyectar una memoria temporal en pruebas o en otra interfaz."""
    global _memoria
    _memoria = memoria


def memoria_actual() -> Memoria:
    global _memoria
    if _memoria is None:
        _memoria = Memoria()
    return _memoria


def recordar(parametros: Any, permisos: Any = None) -> str:
    if parametros.valor is None:
        raise ValueError("falta el valor que se debe recordar")
    memoria_actual().recordar(parametros.clave, parametros.valor)
    return f"Recordado: {parametros.clave}"


def consultar_memoria_usuario(parametros: Any, permisos: Any = None) -> str:
    clave = str(parametros.clave or "").strip()
    if not clave:
        recuerdos = memoria_actual().listar()
        if not recuerdos:
            return "No recuerdo nada todavia."
        lineas = [f"- {r['clave']}: {r['valor']}" for r in recuerdos]
        return "Recuerdos:\n" + "\n".join(lineas)
    valor = memoria_actual().consultar(clave)
    if valor is None:
        return f"No recuerdo nada sobre: {clave}"
    return f"{clave}: {valor}"


def olvidar(parametros: Any, permisos: Any = None) -> str:
    if memoria_actual().olvidar(parametros.clave):
        return f"Olvidado: {parametros.clave}"
    return f"No habia nada que olvidar sobre: {parametros.clave}"
