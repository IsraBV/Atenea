"""Entrena H4 y H9 v3.2 sobre ``data/v3`` en checkpoints nuevos.

No sobrescribe ningún checkpoint existente: las rutas de destino deben estar
libres. Los archivos de test y adversario solo se usan en la evaluación final
de H4; la selección de épocas usa únicamente train/val.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from brain.classifier.trainer import entrenar
from brain.transformer.trainer import ConfigEntrenamientoH9, entrenar_h9

DATA = RAIZ / "data" / "v3"
CKPTS = RAIZ / "checkpoints"
H4 = CKPTS / "clasificador_h4_v3_2.pt"
H9 = CKPTS / "clasificador_h9_v3_2.pt"
INFORME = DATA / "entrenamiento_v32.json"


def sha256(ruta: Path) -> str:
    digest = hashlib.sha256()
    with ruta.open("rb") as fh:
        for bloque in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(bloque)
    return digest.hexdigest()


def main() -> int:
    destinos = [ruta for ruta in (H4, H9) if ruta.exists()]
    if destinos:
        print("No se entrena: ya existen los checkpoints de destino:")
        for ruta in destinos:
            print(f"  {ruta}")
        return 1

    entradas = {
        nombre: sha256(DATA / nombre)
        for nombre in (
            "train.jsonl",
            "val.jsonl",
            "test.jsonl",
            "adversary.jsonl",
            "refuerzo_externo.jsonl",
        )
    }

    print("=== H4 v3.2 ===", flush=True)
    r4 = entrenar(
        dir_data=DATA,
        dir_checkpoints=CKPTS,
        nombre_checkpoint=H4.name,
    )
    print(json.dumps(r4, indent=2, ensure_ascii=False), flush=True)

    print("\n=== H9 v3.2 ===", flush=True)
    r9 = entrenar_h9(
        ConfigEntrenamientoH9(
            dir_data=DATA,
            ruta_checkpoint_h4=H4,
            ruta_checkpoint_h9=H9,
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

    informe = {
        "version": "v3.2",
        "dir_data": str(DATA.relative_to(RAIZ)),
        "entradas_sha256": entradas,
        "checkpoints": {
            "h4": {"ruta": str(H4.relative_to(RAIZ)), "sha256": sha256(H4)},
            "h9": {"ruta": str(H9.relative_to(RAIZ)), "sha256": sha256(H9)},
        },
        "h4": r4,
        "h9": {
            "mejor": r9["mejor"],
            "checkpoint_h4_intacto": r9["checkpoint_h4_intacto"],
            "checkpoint_h4_sha256": r9["checkpoint_h4_sha256"],
            "config": r9["config"],
            "historial_epocas": r9["historial_epocas"],
        },
    }
    INFORME.write_text(json.dumps(informe, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nInforme -> {INFORME.relative_to(RAIZ)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
