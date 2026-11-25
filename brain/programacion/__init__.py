"""Paquete de Habilidades de Programación de Atenea:
Frontend Wizard, Reality Checker, GSAP Skills y GameDev Skills.
"""
from __future__ import annotations

import re

from brain.programacion.frontend_wizard import INSTRUCCIONES_FRONTEND_WIZARD
from brain.programacion.gamedev_skills import INSTRUCCIONES_GAMEDEV
from brain.programacion.gsap_skills import INSTRUCCIONES_GSAP
from brain.programacion.reality_checker import INSTRUCCIONES_REALITY_CHECKER, auditar_codigo

_PATRON_FRONTEND = re.compile(
    r"\b(?:html|css|tailwind|react|vue|svelte|frontend|interfaz|ui|ux|diseño|layout|web|flexbox|grid|glassmorphism|landing|formulario|bot[oó]n|modal)\b",
    re.IGNORECASE,
)
_PATRON_ANIMACION = re.compile(
    r"\b(?:gsap|animaci[oó]n|animaciones|timeline|scrolltrigger|tween|transici[oó]n|efecto|orbe|jarvis|resplandor|pulso)\b",
    re.IGNORECASE,
)
_PATRON_GAMEDEV = re.compile(
    r"\b(?:godot|gdscript|unity|c#|pygame|videojuego|juego|gamedev|gameplay|personaje|f[ií]sicas|hitbox|shake|coyote|salto|enemigo|sprite)\b",
    re.IGNORECASE,
)
_PATRON_CODIGO_GENERAL = re.compile(
    r"\b(?:c[oó]digo|programar|programa|funci[oó]n|script|desarrolla|backend|python|javascript|typescript|api|bug|error|refactor|algoritmo)\b",
    re.IGNORECASE,
)


def obtener_contexto_programacion(texto: str, historial: list[dict[str, str]] | None = None) -> str:
    """Detecta de forma inteligente si la consulta o el hilo involucran desarrollo o diseño,

    e inyecta los bloques de habilidades especializados pertinentes.
    """
    texto_evaluar = (texto or "").lower()
    if historial:
        # Tomar los últimos 3 mensajes para mantener contexto si dice "continúa" o "hazlo"
        for h in historial[-3:]:
            texto_evaluar += " " + str(h.get("content") or h.get("texto") or "").lower()

    es_frontend = bool(_PATRON_FRONTEND.search(texto_evaluar))
    es_animacion = bool(_PATRON_ANIMACION.search(texto_evaluar))
    es_gamedev = bool(_PATRON_GAMEDEV.search(texto_evaluar))
    es_codigo = bool(_PATRON_CODIGO_GENERAL.search(texto_evaluar)) or es_frontend or es_animacion or es_gamedev

    if not es_codigo:
        return ""

    secciones: list[str] = [
        "==================================================================",
        "[MODO DE PROGRAMACIÓN AVANZADA DE ATENEA - ESTÁNDARES DE ÉLITE]:",
        "Estás en modo de desarrollo técnico de alto nivel. Sé directa, técnica, precisa y sin rodeos.",
    ]

    # Reality Checker se inyecta siempre que haya código para garantizar calidad
    secciones.append(INSTRUCCIONES_REALITY_CHECKER.strip())

    if es_frontend or es_animacion:
        secciones.append(INSTRUCCIONES_FRONTEND_WIZARD.strip())

    if es_animacion or "anim" in texto_evaluar or "gsap" in texto_evaluar:
        secciones.append(INSTRUCCIONES_GSAP.strip())

    if es_gamedev:
        secciones.append(INSTRUCCIONES_GAMEDEV.strip())

    secciones.append("==================================================================")
    return "\n\n".join(secciones)


__all__ = [
    "INSTRUCCIONES_FRONTEND_WIZARD",
    "INSTRUCCIONES_GAMEDEV",
    "INSTRUCCIONES_GSAP",
    "INSTRUCCIONES_REALITY_CHECKER",
    "auditar_codigo",
    "obtener_contexto_programacion",
]
