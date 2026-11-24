"""Quita del refuerzo los textos casi idénticos a otro grupo ya existente.

La auditoría del generador marca `similitud_alta_entre_splits` (Jaccard >= 0.80
entre train y val); esas filas inflan la validación y no aportan nada nuevo.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from tools.generar_dataset_v3 import (
    DIR_V3,
    cargar_jsonl,
    clave_grupo,
    jaccard,
)

UMBRAL = 0.80
RUTA = DIR_V3 / "refuerzo_gemma.jsonl"


def main() -> int:
    ref = cargar_jsonl(RUTA)
    dataset = []
    for split in ("train", "val", "test"):
        dataset.extend(cargar_jsonl(DIR_V3 / f"{split}.jsonl"))
    tokens_ds = [(r["texto"], frozenset(clave_grupo(r["texto"]).split())) for r in dataset]

    limpias = []
    fuera = []
    for fila in ref:
        tokens = frozenset(clave_grupo(fila["texto"]).split())
        peor, contra = 0.0, ""
        for texto, otros in tokens_ds:
            sim = jaccard(tokens, otros)
            if sim > peor:
                peor, contra = sim, texto
        if peor >= UMBRAL:
            fuera.append((round(peor, 3), fila["texto"], contra))
        else:
            limpias.append(fila)

    for sim, texto, contra in fuera:
        print(f"  fuera ({sim}): {texto!r}  ~  {contra!r}")
    RUTA.write_text(
        "\n".join(json.dumps(f, ensure_ascii=False) for f in limpias) + "\n",
        encoding="utf-8",
    )
    print(f"\nQuedan {len(limpias)} de {len(ref)} (fuera {len(fuera)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
