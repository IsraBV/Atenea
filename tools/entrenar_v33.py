"""Entrena H4 v3.3 con la bitácora curada, sin tocar el benchmark ni H4 v3.2.

Antes de entrenar comprueba que ``data/v33/test.jsonl`` y ``adversary.jsonl``
sean byte-idénticos a los de ``data/v3``. El checkpoint nuevo es distinto del
operativo: ``RUTA_CHECKPOINT_DEFAULT`` no se cambia hasta que Israel apruebe
las métricas. H9 no se entrena (Gate D incumplido en v3.2).
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from brain.classifier.trainer import entrenar

RAIZ = Path(__file__).resolve().parent.parent

DATA = RAIZ / "data" / "v33"
DATA_V3 = RAIZ / "data" / "v3"
CKPTS = RAIZ / "checkpoints"
H4 = CKPTS / "clasificador_h4_v3_3.pt"
INFORME = DATA / "entrenamiento_v33.json"
CURADOS = DATA_V3 / "bitacora_curada.jsonl"
ARCHIVOS_CONGELADOS = ("test.jsonl", "adversary.jsonl", "anclas_splits.json")


def sha256(ruta: Path) -> str:
    digest = hashlib.sha256()
    with ruta.open("rb") as fh:
        for bloque in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(bloque)
    return digest.hexdigest()


def verificar_benchmark() -> dict[str, str]:
    """Falla si el benchmark externo dejó de ser idéntico al congelado."""
    hashes: dict[str, str] = {}
    for nombre in ARCHIVOS_CONGELADOS:
        actual = sha256(DATA / nombre)
        esperado = sha256(DATA_V3 / nombre)
        if actual != esperado:
            raise RuntimeError(f"el archivo congelado {nombre} cambió; no se entrena")
        hashes[nombre] = actual
    return hashes


def main() -> int:
    if H4.exists():
        print(f"No se entrena: ya existe {H4.relative_to(RAIZ)}")
        return 1
    if not CURADOS.is_file() or not CURADOS.read_text(encoding="utf-8").strip():
        print("No hay bitácora curada. Ejecuta tools/curar_bitacora.py primero.")
        return 1
    try:
        congelados = verificar_benchmark()
    except (OSError, RuntimeError) as exc:
        print(f"Verificación del benchmark fallida: {exc}")
        return 1

    entradas = {
        nombre: sha256(DATA / nombre)
        for nombre in ("train.jsonl", "val.jsonl", "test.jsonl", "adversary.jsonl")
    }
    entradas["bitacora_curada"] = sha256(CURADOS)

    print("=== H4 v3.3 (bitácora curada) ===", flush=True)
    resultados = entrenar(
        dir_data=DATA,
        dir_checkpoints=CKPTS,
        nombre_checkpoint=H4.name,
    )
    print(json.dumps(resultados, indent=2, ensure_ascii=False), flush=True)

    informe = {
        "version": "v3.3",
        "dir_data": str(DATA.relative_to(RAIZ)),
        "checkpoint": str(H4.relative_to(RAIZ)),
        "checkpoint_sha256": sha256(H4),
        "entradas_sha256": entradas,
        "benchmark_congelado_sha256": congelados,
        "promovido": False,
        "nota": "Requiere aprobación explícita antes de cambiar RUTA_CHECKPOINT_DEFAULT",
        "h4": resultados,
    }
    INFORME.write_text(
        json.dumps(informe, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"\nInforme -> {INFORME.relative_to(RAIZ)}")
    print("Checkpoint NO promovido: sigue operativo H4 v3.2.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
