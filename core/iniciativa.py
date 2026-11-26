"""Atenea Curiosity Engine: motor de iniciativa contextual, 100 % local.

No es un temporizador que saluda. Decide si vale la pena hablar usando
silencio real, actividad observada, confianza, cooldown y repetición. El texto
final lo genera Qwen en local a partir de un evento, no de una frase fija.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

TIPOS_PERMITIDOS = ("curiosidad", "seguimiento", "ayuda")


@dataclass(slots=True)
class EstadoIniciativa:
    """Estado que alimenta la decisión (Dexter's shape, en local)."""

    last_interaction: float
    current_activity: str = ""
    recent_topics: tuple[str, ...] = ()
    pending_questions: tuple[str, ...] = ()
    last_initiative: str = ""
    last_initiative_at: float = 0.0
    initiative_cooldown: float = 1800.0
    user_is_busy: bool = False
    historial: tuple[str, ...] = ()


@dataclass(slots=True)
class DecisionIniciativa:
    """Resultado de ``MotorIniciativa.decidir``."""

    should_speak: bool
    reason: str
    initiative: str
    message: str
    confidence: float
    priority: str


class MotorIniciativa:
    """Decide si Atenea debe tomar la iniciativa. Sin E/S, sin modelos."""

    def __init__(
        self,
        *,
        silencio_minutos: float = 12.0,
        cooldown_minutos: float = 30.0,
        confianza_minima: float = 0.75,
        permitir_en_juego: bool = False,
        tipos: tuple[str, ...] = TIPOS_PERMITIDOS,
        max_repeticion: int = 3,
    ) -> None:
        if confianza_minima < 0.0 or confianza_minima > 1.0:
            raise ValueError("confianza_minima debe estar entre 0 y 1")
        if silencio_minutos < 0 or cooldown_minutos < 0:
            raise ValueError("los minutos no pueden ser negativos")
        self.silencio_segundos = float(silencio_minutos) * 60.0
        self.cooldown_segundos = float(cooldown_minutos) * 60.0
        self.confianza_minima = float(confianza_minima)
        self.permitir_en_juego = bool(permitir_en_juego)
        self.tipos = tuple(tipos) or TIPOS_PERMITIDOS
        self.max_repeticion = max(1, int(max_repeticion))

    def decidir(
        self,
        estado: EstadoIniciativa,
        *,
        ahora: float | None = None,
        confianza: float = 0.0,
        en_juego: bool = False,
    ) -> DecisionIniciativa:
        ahora = time.time() if ahora is None else float(ahora)
        confianza = float(confianza)

        def no(reason: str) -> DecisionIniciativa:
            return DecisionIniciativa(False, reason, "", "", confianza, "low")

        if estado.user_is_busy:
            return no("usuario ocupado")
        if en_juego and not self.permitir_en_juego:
            return no("modo juego: no se interrumpe")
        if ahora - float(estado.last_interaction) < self.silencio_segundos:
            return no("silencio insuficiente")
        cooldown = float(estado.initiative_cooldown or self.cooldown_segundos)
        if ahora - float(estado.last_initiative_at) < cooldown:
            return no("cooldown activo")
        if confianza < self.confianza_minima:
            return no("confianza baja")

        recientes = tuple(estado.historial)[-self.max_repeticion :]
        tipo = self._elegir_tipo(estado)
        if not tipo:
            if all(t in recientes for t in self.tipos):
                return no("iniciativa repetida")
            return no("sin señal real de pantalla o actividad")
        if tipo in recientes:
            return no("iniciativa repetida")

        return DecisionIniciativa(
            should_speak=True,
            reason=f"contexto: {estado.current_activity or 'sin actividad'}",
            initiative=tipo,
            message=construir_evento(estado, tipo),
            confidence=confianza,
            priority="low",
        )

    def _elegir_tipo(self, estado: EstadoIniciativa) -> str:
        actividad = str(estado.current_activity or "").lower()
        candidatos: list[str] = []
        # Solo hay iniciativa si existe una señal real: pregunta pendiente, tema
        # real del chat, o actividad observada en pantalla. Nunca un reloj ni un
        # "contexto compartido" inventado para rellenar el silencio.
        if estado.pending_questions or estado.recent_topics:
            candidatos.append("seguimiento")
        if any(k in actividad for k in ("code", "visual studio", "terminal", "powershell", "python", "git")):
            candidatos.append("ayuda")
        if any(k in actividad for k in ("youtube", "video", "netflix", "twitch", "kick")):
            candidatos.append("curiosidad")
        recientes = tuple(estado.historial)[-self.max_repeticion :]
        for tipo in candidatos:
            if tipo in self.tipos and tipo not in recientes:
                return tipo
        return ""


def construir_evento(estado: EstadoIniciativa, tipo: str) -> str:
    """Evento contextual para Qwen: qué pasó y qué expresar, sin guion fijo."""
    actividad = str(estado.current_activity or "").strip()
    if tipo == "seguimiento":
        pendiente = "; ".join(str(p) for p in estado.pending_questions[:2])
        if not pendiente and estado.recent_topics:
            pendiente = "; ".join(str(p) for p in estado.recent_topics[:2])
        pendiente = pendiente or "un tema pendiente"
        return f"Quedó pendiente {pendiente}. Retoma el hilo con interés genuino."
    observado = actividad or "actividad observada en pantalla"
    if tipo == "ayuda":
        return (
            f"Se observa {observado}. "
            "Ofrece ayuda concreta solo si de verdad aporta, sin insistir."
        )
    return (
        f"Se observa {observado}. "
        "Expresa curiosidad genuina por lo que está viendo, sin sonar a notificación."
    )


__all__ = [
    "TIPOS_PERMITIDOS",
    "DecisionIniciativa",
    "EstadoIniciativa",
    "MotorIniciativa",
    "construir_evento",
]
