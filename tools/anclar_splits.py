"""Congela y verifica los splits de ``data/v3``.

Sin argumentos escribe ``data/v3/anclas_splits.json`` con
``<intencion>|<slug del grupo>`` -> ``train|val|test``. Con esas anclas, al
regenerar el dataset cada grupo conserva su split y el test solo *crece*: las
métricas de dos generaciones se pueden comparar sobre los mismos textos.

Con ``--verificar`` reconstruye el dataset en memoria (sin escribir nada) y
comprueba que toda ancla se aplicó, que no hay grupos nuevos sin ancla y que
ningún grupo cambió de split. Una ancla huérfana es peligrosa: si el grupo era
de test y pierde su ancla, vuelve a repartirse y puede filtrarse a train.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from tools.generar_dataset_v3 import (
    DIR_V3,
    cargar_anclas,
    cargar_jsonl,
    construir,
)

SALIDA = DIR_V3 / "anclas_splits.json"


def congelar() -> int:
    anclas: dict[str, str] = {}
    for split in ("train", "val", "test"):
        for fila in cargar_jsonl(DIR_V3 / f"{split}.jsonl"):
            clave = f"{fila['intencion']}|{fila['grupo_parafrasis']}"
            previo = anclas.get(clave)
            if previo and previo != split:
                raise SystemExit(f"grupo en dos splits: {clave} -> {previo}, {split}")
            anclas[clave] = split
    SALIDA.write_text(json.dumps(anclas, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Anclas: {len(anclas)} grupos -> {SALIDA}")
    for split in ("train", "val", "test"):
        print(f"  {split:<6} {sum(1 for v in anclas.values() if v == split)}")
    return 0


def verificar() -> int:
    anclas = cargar_anclas() or {}
    ejemplos, _ = construir(anclas=anclas)

    real: dict[str, str] = {}
    for ejemplo in ejemplos:
        if ejemplo.split.value == "adversario":
            continue
        real.setdefault(f"{ejemplo.intencion}|{ejemplo.grupo_parafrasis}", ejemplo.split.value)

    huerfanas = sorted(set(anclas) - set(real))
    nuevas = sorted(set(real) - set(anclas))
    movidas = sorted(k for k in set(anclas) & set(real) if anclas[k] != real[k])

    print(f"anclas: {len(anclas)} | grupos en el dataset: {len(real)}")
    print(f"  huerfanas (ancla sin grupo): {len(huerfanas)}")
    print(f"  nuevas (grupo sin ancla):    {len(nuevas)}")
    print(f"  movidas (ancla != split):    {len(movidas)}")
    for clave in huerfanas[:10]:
        print(f"    huerfana: {clave}")
    for clave in movidas[:10]:
        print(f"    movida:   {clave}: {anclas[clave]} -> {real[clave]}")

    if huerfanas or movidas:
        print("\nFALLO: el test puede haberse movido. Re-congela con criterio.")
        return 1
    print("\nOK: todas las anclas se respetaron.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--verificar",
        action="store_true",
        help="comprueba las anclas contra el dataset regenerado, sin escribir",
    )
    args = parser.parse_args()
    return verificar() if args.verificar else congelar()


if __name__ == "__main__":
    raise SystemExit(main())
