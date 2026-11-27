r"""Temporal Consistency Checker: frena recuerdos inventados antes del TTS.

Revisa fechas, "cuando nos conocimos", "la última vez", "me dijiste",
"ya hicimos" y "llevamos X tiempo". Si la afirmacion no esta en memoria
confirmada ni en la conversacion actual, la reformula:

- fecha sin respaldo -> "No tengo registrada esa fecha."
- recuerdo ambiguo   -> "¿Te refieres a ...?"
- recuerdo directo   -> "Creo que ..."

Las correcciones con `priority="high"` ganan siempre. El texto que ya venia
hedgeado ("Creo que...", "No tengo registrada...") se respeta tal cual.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from memory.grounding import memoria_grounding

if TYPE_CHECKING:  # pragma: no cover - solo para tipado
    from memory.grounding import GroundingMemoria

_MESES = (
    r"enero|febrero|marzo|abril|mayo|junio|julio|agosto|"
    r"septiembre|octubre|noviembre|diciembre"
)
_FECHA = re.compile(
    r"\b(?:\d{1,2}\s+de\s+(?:" + _MESES + r")(?:\s+de\s+\d{4})?"
    r"|\d{1,2}\s+de\s+[a-záéíóúñ]+\s+de\s+\d{4}"
    r"|(?:hasta|desde|en|el|para)\s+(?:" + _MESES + r")"
    r"|(?:en|el)\s+\d{4}"
    r"|pr[oó]ximo\s+(?:partido|juego|evento)"
    r"|hace\s+(?:un|una|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|\d+)\s+"
    r"(?:año|años|mes|meses|semana|semanas|día|días)"
    r"|el año pasado|la semana pasada|el mes pasado|ayer|anteayer)\b",
    re.IGNORECASE,
)

_MEMORIA = re.compile(
    r"\b(?:cuando nos conocimos|desde que nos conocemos|nos conocimos|te conocí"
    r"|la última vez que|la ultima vez que|la última vez|la ultima vez"
    r"|me dijiste que|me dijiste|ya hicimos|lo que hicimos"
    r"|llevamos\s+\S+\s+(?:tiempo|años|meses|semanas|días))\b",
    re.IGNORECASE,
)

_YA_HEDGEADO = re.compile(
    r"^\s*(?:creo|creo que|quizá|quizas|tal vez|probablemente|no tengo registrada"
    r"|no recuerdo|no sé|no se|según recuerdo|si mal no recuerdo|¿?te refieres)\b",
    re.IGNORECASE,
)

_AMBIGUO = re.compile(
    r"conocimos|conocí|última vez|ultima vez|ya hicimos|lo que hicimos|llevamos",
    re.IGNORECASE,
)


@dataclass(slots=True)
class ResultadoValidacion:
    """Texto ya seguro para mostrar y hablar, con el detalle de los cambios."""

    texto: str
    cambios: tuple[str, ...] = ()
    razones: tuple[str, ...] = ()

    @property
    def modificado(self) -> bool:
        return bool(self.cambios)


def _terminar(texto: str) -> str:
    texto = texto.strip()
    if not texto:
        return texto
    if texto[-1] not in ".!?":
        return texto + "."
    return texto


def validar_respuesta(
    texto: str,
    *,
    ahora: date | None = None,
    conversacion_actual: str = "",
    pregunta: str = "",
    memoria: GroundingMemoria | None = None,
) -> ResultadoValidacion:
    """Reescribe las afirmaciones temporales que no tienen respaldo real."""
    original = str(texto or "")
    if not original.strip():
        return ResultadoValidacion(original)

    mem = memoria or memoria_grounding()
    contexto = " ".join(
        parte for parte in (str(conversacion_actual or ""), str(pregunta or "")) if parte
    )[:2000]
    cambios: list[str] = []
    razones: list[str] = []
    salida: list[str] = []

    for oracion in re.split(r"(?<=[.!?])\s+", original):
        if not oracion.strip():
            continue
        if _YA_HEDGEADO.search(oracion):
            salida.append(oracion)
            continue
        es_fecha = bool(_FECHA.search(oracion))
        es_memoria = bool(_MEMORIA.search(oracion))
        if not es_fecha and not es_memoria:
            salida.append(oracion)
            continue

        correccion = mem.correccion_para(oracion)
        if correccion:
            nuevo = _terminar(correccion)
            razones.append("correccion prioritaria")
        elif mem.soportar(oracion, ahora=ahora, conversacion_actual=contexto):
            salida.append(oracion)
            continue
        elif es_fecha:
            nuevo = "No tengo registrada esa fecha."
            razones.append("fecha sin confirmar")
        else:
            hallazgo = _MEMORIA.search(oracion)
            fragmento = hallazgo.group(0).strip() if hallazgo else "eso"
            if _AMBIGUO.search(fragmento):
                nuevo = _terminar(f"¿Te refieres a {fragmento}")
            else:
                nuevo = _terminar("Creo que " + oracion[:1].lower() + oracion[1:])
            razones.append("recuerdo sin confirmar")

        if nuevo != oracion:
            cambios.append(f"{oracion.strip()} -> {nuevo}")
        salida.append(nuevo)

    resultado = " ".join(salida).strip()
    return ResultadoValidacion(resultado, tuple(cambios), tuple(razones))


__all__ = ["ResultadoValidacion", "validar_respuesta"]
