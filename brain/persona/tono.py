"""Estados de tono y confianza de sesion (seccion 10 del Documento Maestro V5.0).

La personalidad es una capa separada que solo cambia el texto de la respuesta.
Nunca modifica acciones, niveles de riesgo, permisos ni confirmaciones.

La transicion entre tonos es gradual y se controla con una variable de
confianza de sesion (turnos y contexto de proyecto), no con un prompt.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class EstadoTono(str, Enum):
    """Los tres estados de tono de la seccion 10."""

    ALTIVA = "altiva"
    TECNICA = "tecnica"
    CALIDA = "calida"


_UMBRAL_TECNICA = 0.4
_UMBRAL_CALIDA = 0.6
_INCREMENTO_TECNICO = 0.06
_INCREMENTO_CHARLA = 0.12
_INCREMENTO_BASICO = 0.02


@dataclass(slots=True)
class ConfianzaSesion:
    """Confianza acumulada de la sesion, sin modelos ni llamadas externas.

    ``contexto_proyecto`` sube al trabajar en codigo y decae con la charla;
    ``confianza`` sube con los turnos hasta un maximo de 1.0.
    """

    confianza: float = 0.0
    contexto_proyecto: float = 0.0

    def registrar_turno(self, tipo: str) -> None:
        """Actualiza la confianza. ``tipo``: tecnico, charla o basico."""
        if tipo == "tecnico":
            self.confianza = min(1.0, self.confianza + _INCREMENTO_TECNICO)
            self.contexto_proyecto = min(1.0, self.contexto_proyecto + 0.5)
        elif tipo == "charla":
            self.confianza = min(1.0, self.confianza + _INCREMENTO_CHARLA)
            self.contexto_proyecto *= 0.8
        else:
            self.confianza = min(1.0, self.confianza + _INCREMENTO_BASICO)
            self.contexto_proyecto *= 0.9

    @property
    def estado(self) -> EstadoTono:
        """Tono vigente segun el trabajo tecnico y la confianza acumulada."""
        if self.contexto_proyecto >= _UMBRAL_TECNICA:
            return EstadoTono.TECNICA
        if self.confianza >= _UMBRAL_CALIDA:
            return EstadoTono.CALIDA
        return EstadoTono.ALTIVA

    def reiniciar(self) -> None:
        """Vuelve al estado inicial de una sesion nueva."""
        self.confianza = 0.0
        self.contexto_proyecto = 0.0
