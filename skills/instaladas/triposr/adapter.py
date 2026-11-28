"""Adaptador operativo estándar generado por Atenea para 'triposr'.

Proporciona el puente unificado entre el orquestador y la generación física 3D.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger("atenea.skill.triposr.adapter")

DIR_SKILL = Path(__file__).resolve().parent
DIR_SCRIPTS = DIR_SKILL / "scripts"
DIR_DESCARGAS = Path(os.path.expanduser("~/Downloads")).resolve()


def ejecutar(
    entrada: str = "",
    parametros: dict[str, Any] | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Punto de entrada estándar invocado por Atenea para la skill de TripoSR/3D."""
    params = parametros or {}
    nombre = str(params.get("nombre", "output")).strip() or "output"
    formato = str(params.get("formato", "glb")).strip().lower()
    abrir_visor = bool(params.get("abrir_visor", True))

    from skills.modelo_3d import generar_modelo_3d
    return generar_modelo_3d({
        "imagen": entrada,
        "nombre": nombre,
        "formato": formato,
        "abrir_visor": abrir_visor,
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Adaptador TripoSR para Atenea")
    parser.add_argument("--entrada", default="", help="Ruta o base64 de la imagen")
    parser.add_argument("--params", default="{}", help="JSON con parámetros")
    args = parser.parse_args()

    try:
        p_dict = json.loads(args.params)
    except Exception:
        p_dict = {}

    res = ejecutar(entrada=args.entrada, parametros=p_dict)
    print(json.dumps(res, ensure_ascii=False))
