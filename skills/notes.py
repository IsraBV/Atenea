"""Skill para guardar notas y apuntes locales (N1)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from skills.memory import memoria_actual


def _slug(texto: str) -> str:
    limpio = re.sub(r"[^\w\s-]", "", texto.lower().strip())
    return re.sub(r"[-\s]+", "_", limpio)[:50] or "nota"


def guardar_nota(parametros: Any, permisos: Any = None) -> str:
    titulo = str(getattr(parametros, "titulo", "") or "").strip()
    contenido = str(getattr(parametros, "contenido", "") or "").strip()

    if not titulo:
        titulo = "Nota rápida"
    if not contenido:
        raise ValueError("falta el contenido de la nota")

    # 1. Guardar en SQLite de memoria para que aparezca en el panel de notas
    mem = memoria_actual()
    clave = f"nota:{titulo}" if not titulo.lower().startswith("nota:") else titulo
    mem.recordar(clave, contenido)

    # 2. Guardar archivo markdown persistente en data/notas/
    try:
        raiz = Path(__file__).resolve().parent.parent
        dir_notas = raiz / "data" / "notas"
        dir_notas.mkdir(parents=True, exist_ok=True)
        archivo_nota = dir_notas / f"{_slug(titulo)}.md"
        cuerpo = f"# {titulo}\n\n{contenido}\n"
        archivo_nota.write_text(cuerpo, encoding="utf-8")
    except Exception:
        pass

    return f"Guardé tu nota '{titulo}' en tus notas y memoria local."
