"""Entrena H4 y H9 sobre ``data/v3`` (con refuerzo) en checkpoints nuevos."""

from __future__ import annotations

import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from brain.classifier.trainer import entrenar
from brain.transformer.trainer import ConfigEntrenamientoH9, entrenar_h9

DATA = RAIZ / "data" / "v3"
CKPTS = RAIZ / "checkpoints"


def main() -> int:
    print("=== H4 v3.1 ===", flush=True)
    r4 = entrenar(
        dir_data=DATA,
        dir_checkpoints=CKPTS,
        nombre_checkpoint="clasificador_h4_v3_1.pt",
    )
    print(json.dumps(r4, indent=2, ensure_ascii=False), flush=True)

    print("\n=== H9 v3.1 ===", flush=True)
    r9 = entrenar_h9(
        ConfigEntrenamientoH9(
            dir_data=DATA,
            ruta_checkpoint_h4=CKPTS / "clasificador_h4_v3_1.pt",
            ruta_checkpoint_h9=CKPTS / "clasificador_h9_v3_1.pt",
        )
    )
    print(
        json.dumps(
            {k: r9[k] for k in ("mejor", "checkpoint_h9", "checkpoint_h4_intacto")},
            indent=2,
            ensure_ascii=False,
        ),
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
