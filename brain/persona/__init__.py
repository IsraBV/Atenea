"""Capa de persona/conversación.

Las plantillas de conversación fueron eliminadas: la voz conversacional debe
venir del modelo local (Gemma/LLM). Conversador conserva soporte para una voz
inyectada (tests/D24), pero no tiene respuestas guionizadas.
"""
from __future__ import annotations

from brain.persona.tono import ConfianzaSesion, EstadoTono


class Conversador:
    """Conversación sin plantillas; opcionalmente usa una voz inyectada."""

    def __init__(self, sesion: ConfianzaSesion | None = None, *, voz=None) -> None:
        self.sesion = sesion or ConfianzaSesion()
        self.ultimo_tema = ""
        self.ultima_respuesta = ""
        self.ultimo_texto = ""
        self.ultima_app = ""
        self._voz = voz

    def registrar_app(self, app: str) -> None:
        self.ultima_app = (app or "").strip()

    def responder(self, texto: str, *, app: str = "") -> str:
        texto = texto or ""
        tipo = "tecnico" if any(k in texto.lower() for k in ("error", "bug", "python", "código", "codigo")) else "charla"
        self.sesion.registrar_turno(tipo)
        if self._voz is not None:
            try:
                r = self._voz.responder(texto, tono=self.sesion.estado.value, app=app or self.ultima_app)
            except Exception:
                r = None
            if isinstance(r, str) and r.strip():
                self.ultimo_texto = r.strip()
                self.ultima_respuesta = "charla"
                return self.ultimo_texto
        return ""

    @property
    def voz_pausada(self) -> bool:
        return bool(getattr(self._voz, "pausada_por_gaming", False))

    def reiniciar(self) -> None:
        self.sesion.reiniciar()
        self.ultimo_tema = ""
        self.ultima_respuesta = ""
        self.ultimo_texto = ""
        self.ultima_app = ""
        limpiar = getattr(self._voz, "limpiar", None)
        if limpiar is not None:
            limpiar()


__all__ = ["ConfianzaSesion", "Conversador", "EstadoTono"]
