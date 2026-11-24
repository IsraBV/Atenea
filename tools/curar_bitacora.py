"""Revisión humana de la bitácora local antes de entrenar v3.3.

La revisión es obligatoria: o se atiende el prompt entrada por entrada, o se
entrega un archivo ``--correcciones`` escrito por el usuario. Nada de esto
modifica la bitácora cruda (append-only) ni los splits congelados.

Uso
---
    .\\.venv\\Scripts\\python.exe -m tools.curar_bitacora
    .\\.venv\\Scripts\\python.exe -m tools.curar_bitacora --correcciones mi_revision.jsonl
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from brain.datasets.bitacora import (
    DIR_V3,
    curar,
    escribir_curados,
    escribir_informe,
    normalizar,
)
from brain.datasets.schema import INTENCIONES_VALIDAS
from memory.bitacora import Bitacora, ruta_bitacora

RAIZ = Path(__file__).resolve().parent.parent


def cargar_correcciones(ruta: Path) -> dict[str, str]:
    """Lee ``{"texto": ..., "intencion": ...}`` por línea, revisado por el usuario."""
    correcciones: dict[str, str] = {}
    for numero, linea in enumerate(
        ruta.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not linea.strip():
            continue
        fila = json.loads(linea)
        if not isinstance(fila, dict):
            raise TypeError(f"corrección {numero} no es un objeto JSON")
        texto = str(fila.get("texto") or "").strip()
        intencion = str(fila.get("intencion") or "").strip()
        if not texto or intencion not in INTENCIONES_VALIDAS:
            raise ValueError(f"corrección {numero} inválida")
        correcciones[normalizar(texto)] = intencion
    return correcciones


def revisar(
    registros: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Pregunta por cada entrada; devuelve las aceptadas y sus correcciones."""
    seleccionados: list[dict[str, Any]] = []
    correcciones: dict[str, str] = {}
    for i, registro in enumerate(registros, start=1):
        texto = str(registro.get("texto") or "").strip()
        print(f"\n[{i}/{len(registros)}] {texto}")
        print(
            f"    propuesta={registro.get('accion', '')} "
            f"decision={registro.get('decision', '')}"
        )
        while True:
            try:
                respuesta = input(
                    "  Enter=aceptar | r=rechazar | escribir la intención correcta: "
                ).strip()
            except (EOFError, KeyboardInterrupt) as exc:
                raise RuntimeError("revisión cancelada; no se escribió nada") from exc
            if respuesta == "":
                seleccionados.append(registro)
                break
            if respuesta.lower() in {"r", "n", "no", "rechazar"}:
                break
            if respuesta in INTENCIONES_VALIDAS:
                correcciones[normalizar(texto)] = respuesta
                seleccionados.append(registro)
                break
            print(f"    '{respuesta}' no está en el catálogo; intenta de nuevo.")
    return seleccionados, correcciones


def main() -> int:
    parser = argparse.ArgumentParser(description="Cura la bitácora local (opt-in)")
    parser.add_argument("--entrada", help="JSONL crudo (por defecto, el de la bitácora)")
    parser.add_argument("--salida", help="JSONL curado para train")
    parser.add_argument("--informe", help="JSON con el informe de curación")
    parser.add_argument(
        "--correcciones",
        help="JSONL escrito por el usuario con texto e intencion correcta",
    )
    args = parser.parse_args()

    entrada = Path(args.entrada) if args.entrada else ruta_bitacora()
    salida = Path(args.salida) if args.salida else DIR_V3 / "bitacora_curada.jsonl"
    informe_ruta = (
        Path(args.informe) if args.informe else DIR_V3 / "curacion_bitacora.json"
    )

    registros = Bitacora(ruta=entrada).leer()
    if not registros:
        print(f"No hay entradas válidas en {entrada}.")
        return 1

    correcciones: dict[str, str] = {}
    if args.correcciones:
        try:
            correcciones = cargar_correcciones(Path(args.correcciones))
        except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
            print(f"Correcciones inválidas: {exc}")
            return 1
        seleccionados = registros
    else:
        try:
            seleccionados, correcciones = revisar(registros)
        except RuntimeError as exc:
            print(exc)
            return 1

    filas, informe = curar(seleccionados, correcciones=correcciones)
    escribir_curados(filas, salida)
    escribir_informe(informe, informe_ruta)
    print(json.dumps(informe, indent=2, ensure_ascii=False))
    print(f"\nCurados -> {salida.relative_to(RAIZ) if salida.is_relative_to(RAIZ) else salida}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
