"""Interfaz abstracta del cerebro (seccion 5.3 del Documento Maestro V5.0).

El cerebro solo PROPONE. Nunca ejecuta, ni toca archivos, ni accede a la red.
Cambiar de cerebro (reglas -> clasificador -> Transformer) no debe tocar el
orquestador ni los permisos.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from core.schemas import Propuesta


class Brain(ABC):
    """Contrato comun de cualquier cerebro de Atenea."""

    nombre: str = "base"

    @abstractmethod
    def interpretar(self, texto: str, contexto: dict[str, Any] | None = None) -> Propuesta:
        """Convierte texto libre en una propuesta de accion.

        ``contexto`` puede traer la carpeta del proyecto activo para resolver
        rutas relativas. Los cerebros que no lo usan pueden ignorarlo.

        Debe devolver siempre una Propuesta valida. Si no entiende el texto,
        devuelve ``Propuesta(accion="desconocido")`` en lugar de inventar.
        """
        raise NotImplementedError
