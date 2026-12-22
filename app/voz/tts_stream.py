"""Síntesis de voz en segundo plano mientras Qwen sigue escribiendo.

La síntesis con Chatterbox tarda varios segundos por oración, mucho más que lo
que suena la frase. Si esperamos a que el modelo termine toda la respuesta para
empezar a hablar, aparecen pausas largas entre frases. Este módulo recibe los
tokens del stream de Qwen y, en cuanto una oración queda completa, la sintetiza
con la voz configurada y emite el audio al chat/overlay.

El backend (síntesis + volumen + entrega de audio) lo registra ``local_server``
para no duplicar la lógica de Discord ni la atenuación de volumen.
"""
from __future__ import annotations

import queue
import re
import threading
from typing import Any, Callable

from core import progreso

_FIN = re.compile(r"(?<=[.!?…\n])\s+")
_TERMINA = re.compile(r"[.!?…\n]\s*$")
_ABREVS: dict[str, str] = {
    "Sr.": "Sr@@@", "Sra.": "Sra@@@", "Dr.": "Dr@@@", "Dra.": "Dra@@@",
    "ej.": "ej@@@", "vs.": "vs@@@", "etc.": "etc@@@", "EE.UU.": "EE@@@UU@@@",
    "U.S.": "U@@@S@@@", "No.": "No@@@",
}

_bloqueo = threading.Lock()
_registro: dict[str, "_Worker"] = {}

_sintetizar: Callable[[str, bool, str | None], tuple[str, str]] | None = None
_emitir_audio: Callable[[str, str, str], None] | None = None
_respaldo: Callable[[str, str], None] | None = None


def registrar_backend(
    sintetizar: Callable[[str, bool, str | None], tuple[str, str]],
    emitir_audio: Callable[[str, str, str], None],
    respaldo: Callable[[str, str], None] | None = None,
) -> None:
    """Registra las funciones de síntesis/entrega definidas en ``local_server``."""
    global _sintetizar, _emitir_audio, _respaldo
    _sintetizar = sintetizar
    _emitir_audio = emitir_audio
    _respaldo = respaldo


def _oraciones_completas(texto: str) -> tuple[list[str], str]:
    """Separa oraciones terminadas del resto aún incompleto del buffer."""
    mod = texto
    for abreviatura, marca in _ABREVS.items():
        mod = mod.replace(abreviatura, marca)
    bloques = [b.strip() for b in _FIN.split(mod) if b.strip()]
    for abreviatura, marca in _ABREVS.items():
        bloques = [b.replace(marca, abreviatura) for b in bloques]
    if not bloques:
        return [], ""
    if _TERMINA.search(mod):
        return bloques, ""
    return bloques[:-1], bloques[-1]


class _Worker:
    def __init__(self, pid: str, reproducir_local: bool, emocion: str | None) -> None:
        self.pid = pid
        self.reproducir_local = bool(reproducir_local)
        self.emocion = emocion
        self.cola: queue.Queue[str | None] = queue.Queue()
        self.bloqueo = threading.Lock()
        self.buffer = ""
        self.todo_texto = ""
        self.texto_final = ""
        self.emitidas = 0
        self.cerrado = False
        self.hilo = threading.Thread(
            target=self._bucle, daemon=True, name=f"atenea-tts-stream-{pid[:8]}"
        )
        self.hilo.start()

    def alimentar(self, delta: str) -> None:
        if delta and not self.cerrado:
            self.cola.put(str(delta))

    def cerrar(self, texto_final: str = "", esperar: bool = False) -> None:
        self.texto_final = texto_final or ""
        self.cerrado = True
        self.cola.put(None)
        if esperar:
            self.hilo.join(timeout=180)

    def _sintetizar_oracion(self, oracion: str) -> None:
        if not oracion or _sintetizar is None or _emitir_audio is None:
            return
        if progreso.cancelado(self.pid):
            return
        # Mismo corte que la ruta anterior: así no cambia dónde cae la entonación
        # ni se corre el riesgo de una frase larga con EOS prematuro.
        try:
            from app.voz import tts_local

            partes = tts_local.dividir_en_oraciones(oracion, max_chars=220) or [oracion]
        except Exception:
            partes = [oracion]
        for parte in partes:
            if progreso.cancelado(self.pid):
                return
            try:
                b64, fmt = _sintetizar(parte, self.reproducir_local, self.emocion)
                if b64:
                    _emitir_audio(b64, fmt, self.pid)
                    self.emitidas += 1
                    progreso.marcar_tts_stream(self.pid, True)
            except Exception:
                # Un fallo de una oración no debe tumbar el resto de la respuesta.
                pass

    def _bucle(self) -> None:
        progreso.usar(self.pid)
        streaming_iniciado = False
        try:
            from app.voz import tts_local

            tts_local.iniciar_respuesta_streaming()
            streaming_iniciado = True
            while True:
                try:
                    delta = self.cola.get(timeout=0.25)
                except queue.Empty:
                    if self.cerrado:
                        break
                    continue
                if delta is None:
                    break
                with self.bloqueo:
                    self.todo_texto += delta
                    completas, resto = _oraciones_completas(self.buffer + delta)
                    self.buffer = resto
                for oracion in completas:
                    self._sintetizar_oracion(oracion)
            with self.bloqueo:
                resto = self.buffer.strip()
                self.buffer = ""
            if resto:
                self._sintetizar_oracion(resto)
        except Exception:
            pass
        finally:
            if streaming_iniciado:
                try:
                    from app.voz import tts_local

                    tts_local.finalizar_respuesta_streaming()
                except Exception:
                    pass
            # Si el streaming no entregó audio (Qwen rechazó la ruta SSE) o la
            # respuesta final cambió, se habla con la ruta diferida normal.
            if self.texto_final and _respaldo is not None:
                try:
                    ya = self.todo_texto.strip()
                    final = self.texto_final.strip()
                    resto = ""
                    if not self.emitidas:
                        resto = final
                    elif len(final) > len(ya) + 40:
                        resto = final[len(ya):].strip()
                    if resto:
                        _respaldo(self.pid, resto)
                except Exception:
                    pass


def iniciar(pid: str | None, reproducir_local: bool = False, emocion: str | None = None) -> bool:
    """Crea el worker de voz para esta petición (si el backend está registrado)."""
    if not pid or _sintetizar is None or _emitir_audio is None:
        return False
    with _bloqueo:
        if pid in _registro:
            return True
        _registro[pid] = _Worker(pid, reproducir_local, emocion)
        return True


def alimentar(pid: str | None, delta: str) -> None:
    """Entrega un chunk de texto del stream de Qwen al worker de voz."""
    if not pid or not delta:
        return
    with _bloqueo:
        worker = _registro.get(pid)
    if worker is not None:
        worker.alimentar(delta)


def activo(pid: str | None) -> bool:
    """Indica si el worker de voz en streaming sigue registrado."""
    if not pid:
        return False
    with _bloqueo:
        return pid in _registro


def cerrar(
    pid: str | None, texto_final: str = "", *, esperar: bool = False
) -> dict[str, Any]:
    """Señala el fin del stream sin bloquear la respuesta HTTP.

    El worker aplica él mismo la ruta de respaldo si no entregó audio o si el
    texto final de Qwen difiere del texto que vio en el stream.
    """
    if not pid:
        return {"emitidas": 0, "texto_stream": ""}
    with _bloqueo:
        worker = _registro.pop(pid, None)
    if worker is None:
        return {"emitidas": 0, "texto_stream": ""}
    worker.cerrar(texto_final=texto_final, esperar=esperar)
    return {"emitidas": worker.emitidas, "texto_stream": worker.todo_texto}
