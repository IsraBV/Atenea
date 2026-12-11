"""Decide cuándo Atenea comenta sola lo que ve en pantalla durante el directo.

La decisión es pura (sin E/S ni modelo) para poder probar cadencia, cooldown y
límites. El texto final siempre lo genera Qwen local a partir de una captura
nueva; aquí solo se decide si vale la pena hablar.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

# Límites seguros: ni un bucle loco de capturas ni un silencio eterno.
INTERVALO_MIN_SEGUNDOS = 3.0
INTERVALO_MAX_SEGUNDOS = 5.0
COOLDOWN_MIN_SEGUNDOS = 45.0
COOLDOWN_MAX_SEGUNDOS = 600.0
SILENCIO_USUARIO_MIN_SEGUNDOS = 5.0
SILENCIO_USUARIO_MAX_SEGUNDOS = 120.0
CAMBIO_MINIMO = 0.01
CAMBIO_MAXIMO = 0.50
MAX_POR_HORA_MIN = 1
MAX_POR_HORA_MAX = 120


def _clamp(valor: float, minimo: float, maximo: float) -> float:
    return max(minimo, min(maximo, float(valor)))


@dataclass(slots=True)
class DecisionComentario:
    """Resultado de ``MotorComentarioPantalla.decidir``."""

    hablar: bool
    motivo: str


class MotorComentarioPantalla:
    """Decide si un cambio de pantalla merece un comentario espontáneo."""

    def __init__(
        self,
        *,
        cooldown_segundos: float = 90.0,
        cambio_minimo: float = 0.08,
        silencio_usuario_segundos: float = 12.0,
        max_por_hora: int = 30,
        intervalo_estable_segundos: float = 240.0,
    ) -> None:
        self.cooldown_segundos = _clamp(
            cooldown_segundos, COOLDOWN_MIN_SEGUNDOS, COOLDOWN_MAX_SEGUNDOS
        )
        self.cambio_minimo = _clamp(cambio_minimo, CAMBIO_MINIMO, CAMBIO_MAXIMO)
        self.silencio_usuario_segundos = _clamp(
            silencio_usuario_segundos,
            SILENCIO_USUARIO_MIN_SEGUNDOS,
            SILENCIO_USUARIO_MAX_SEGUNDOS,
        )
        self.max_por_hora = max(MAX_POR_HORA_MIN, min(MAX_POR_HORA_MAX, int(max_por_hora)))
        self.intervalo_estable_segundos = max(
            self.cooldown_segundos, float(intervalo_estable_segundos)
        )

    def decidir(
        self,
        *,
        ahora: float | None = None,
        ultimo_comentario: float = 0.0,
        ultima_interaccion: float = 0.0,
        cambio_visual: float = 0.0,
        hay_pantalla: bool = True,
        ocupado: bool = False,
        comentarios_recientes: tuple[float, ...] = (),
    ) -> DecisionComentario:
        ahora = time.time() if ahora is None else float(ahora)

        if not hay_pantalla:
            return DecisionComentario(False, "sin pantalla compartida")
        if ocupado:
            return DecisionComentario(False, "voz o trabajo en curso")
        if ahora - float(ultima_interaccion) < self.silencio_usuario_segundos:
            return DecisionComentario(False, "Israel está interactuando")
        if ahora - float(ultimo_comentario) < self.cooldown_segundos:
            return DecisionComentario(False, "cooldown activo")

        recientes = [t for t in comentarios_recientes if ahora - float(t) < 3600.0]
        if len(recientes) >= self.max_por_hora:
            return DecisionComentario(False, "límite por hora alcanzado")

        cambio = max(0.0, float(cambio_visual))
        if (
            cambio < self.cambio_minimo
            and float(ultimo_comentario or 0.0) > 0.0
            and ahora - float(ultimo_comentario) < self.intervalo_estable_segundos
        ):
            return DecisionComentario(False, "sin cambio suficiente")

        if cambio >= self.cambio_minimo:
            return DecisionComentario(True, "cambio visual")
        return DecisionComentario(True, "pantalla estable: comentario de acompañamiento")


__all__ = [
    "CAMBIO_MAXIMO",
    "CAMBIO_MINIMO",
    "COOLDOWN_MAX_SEGUNDOS",
    "COOLDOWN_MIN_SEGUNDOS",
    "INTERVALO_MAX_SEGUNDOS",
    "INTERVALO_MIN_SEGUNDOS",
    "SILENCIO_USUARIO_MAX_SEGUNDOS",
    "SILENCIO_USUARIO_MIN_SEGUNDOS",
    "DecisionComentario",
    "MotorComentarioPantalla",
]
