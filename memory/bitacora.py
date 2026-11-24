"""Bitácora local opt-in del uso real de Atenea (sección 9, etapa F).

Qué guarda
----------
Solo lo que el usuario escribió y lo que el orquestador decidió: texto, acción
propuesta, decisión y nivel. Nunca parámetros, contenido de documentos ni
resultados de skills (R4: los datos no son instrucciones).

Dónde guarda
------------
Fuera del repositorio, en ``%LOCALAPPDATA%\\Atenea\\bitacora.jsonl`` por defecto.
El destino se puede cambiar con ``ATENEA_BITACORA_PATH``, pero nunca dentro del
árbol de Atenea: este módulo se niega a escribir en su propio código (R2/D7).

Cómo se activa
--------------
Únicamente con ``[aprendizaje] bitacora_habilitada = true`` en settings.toml.
El flag es del desarrollador; ninguna skill, cerebro ni comando de usuario puede
cambiarlo. El archivo es append-only y se cura a mano antes de entrenar.
"""
from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.permissions import RAIZ

VARIABLE_RUTA = "ATENEA_BITACORA_PATH"

_CREDENCIAL = re.compile(
    r"(?i)\b(api[_-]?key|apikey|token|password|passwd|contrase[añ]a|clave|secret|secreto)"
    r"\b\s*[:=]\s*[^\s,;]+"
)
_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]+")
_CLAVE_API = re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}\b")
_RUTA_WIN = re.compile(r"(?:[A-Za-z]:\\[^\s\"']+|\\\\[^\s\"']+)")
_RUTA_UNIX = re.compile(r"(?<![\w])/(?:Users|home|tmp)[^\s\"']*", re.IGNORECASE)
_EMAIL = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")


def redactar(texto: str) -> str:
    """Sustituye secretos, rutas absolutas y correos antes de persistir."""
    limpio = _CREDENCIAL.sub(r"\1=[REDACTADO]", texto)
    limpio = _BEARER.sub("Bearer [REDACTADO]", limpio)
    limpio = _CLAVE_API.sub("[REDACTADO]", limpio)
    limpio = _RUTA_WIN.sub("[RUTA]", limpio)
    limpio = _RUTA_UNIX.sub("[RUTA]", limpio)
    return _EMAIL.sub("[CORREO]", limpio)


def ruta_bitacora() -> Path:
    """Devuelve la ruta configurada y comprueba que quede fuera del repositorio."""
    override = os.environ.get(VARIABLE_RUTA, "").strip()
    if override:
        destino = Path(override).expanduser()
    else:
        localappdata = os.environ.get("LOCALAPPDATA", "")
        base = Path(localappdata) if localappdata else Path.home() / "AppData" / "Local"
        destino = base / "Atenea" / "bitacora.jsonl"
    resuelta = destino.resolve()
    if resuelta == RAIZ.resolve() or RAIZ.resolve() in resuelta.parents:
        raise ValueError("la bitácora no puede escribirse dentro del repositorio de Atenea")
    return resuelta


class Bitacora:
    """Registro append-only de interacciones, sin contenido sensible."""

    def __init__(self, ruta: Path | None = None) -> None:
        self.ruta = Path(ruta) if ruta is not None else ruta_bitacora()

    def registrar(
        self,
        *,
        texto: str,
        accion: str,
        decision: str,
        nivel: int | None,
        momento: datetime | None = None,
    ) -> dict[str, Any]:
        """Añade una línea y devuelve el registro efectivamente escrito."""
        if not isinstance(texto, str) or not texto.strip():
            raise ValueError("la bitácora exige texto no vacío")
        limpio = redactar(texto).strip()
        if not limpio:
            raise ValueError("el texto quedó vacío después de redactar")
        registro: dict[str, Any] = {
            "t": (momento or datetime.now(UTC)).isoformat(),
            "texto": limpio,
            "accion": str(accion),
            "decision": str(decision),
            "nivel": nivel,
        }
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        self.ruta.touch(exist_ok=True)
        try:
            self.ruta.chmod(0o600)
        except OSError:  # Windows no soporta todos los bits POSIX
            pass
        with self.ruta.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(registro, ensure_ascii=False) + "\n")
        return registro

    def leer(self) -> list[dict[str, Any]]:
        """Lee las líneas válidas; una línea corrupta no tira la curación."""
        if not self.ruta.is_file():
            return []
        registros: list[dict[str, Any]] = []
        for linea in self.ruta.read_text(encoding="utf-8").splitlines():
            if not linea.strip():
                continue
            try:
                dato = json.loads(linea)
            except json.JSONDecodeError:
                continue
            if isinstance(dato, dict):
                registros.append(dato)
        return registros
