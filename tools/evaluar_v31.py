"""Compara v3 vs v3.1 sobre el MISMO test de ``data/v3`` (400 filas).

Escribe ``data/v3/comparativa_v3_v31.json``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import torch

from brain.classifier.model import ClasificadorIntenciones
from brain.classifier.trainer import cargar_datos
from brain.classifier.vocab import CLASES_INTENCIONES, Vocabulario
from brain.transformer.evaluator import comparar_modelos_h4_h9
from brain.transformer.intent_classifier import ClasificadorIntencionesTransformer

CKPTS = RAIZ / "checkpoints"
TEST = RAIZ / "data" / "v3" / "test.jsonl"
SALIDA = RAIZ / "data" / "v3" / "comparativa_v3_v31.json"


def cargar_h4(ruta: Path) -> tuple[ClasificadorIntenciones, Vocabulario]:
    ckpt = torch.load(ruta, map_location="cpu", weights_only=False)
    vocab = Vocabulario.deserializar(ckpt["vocab"])
    modelo = ClasificadorIntenciones(
        vocab_size=len(vocab), num_clases=len(CLASES_INTENCIONES), pad_idx=vocab.pad_idx
    )
    modelo.load_state_dict(ckpt["model_state_dict"])
    modelo.eval()
    return modelo, vocab


def cargar_h9(ruta: Path) -> ClasificadorIntencionesTransformer:
    ckpt = torch.load(ruta, map_location="cpu", weights_only=False)
    arch = ckpt["arquitectura"]
    modelo = ClasificadorIntencionesTransformer(
        vocab_size=arch["vocab_size"],
        num_clases=arch["num_clases"],
        pad_idx=arch["pad_idx"],
        d_model=arch["d_model"],
        num_cabezas=arch["num_cabezas"],
        num_capas=arch["num_capas"],
        d_ff=arch["d_ff"],
        max_longitud=arch["max_longitud"],
        dropout=arch["dropout"],
    )
    modelo.load_state_dict(ckpt["model_state_dict"])
    modelo.eval()
    return modelo


def main() -> int:
    datos = cargar_datos(TEST)
    h4_v3, vocab_v3 = cargar_h4(CKPTS / "clasificador_h4_v3.pt")
    h4_v31, vocab_v31 = cargar_h4(CKPTS / "clasificador_h4_v3_1.pt")
    h9_v3 = cargar_h9(CKPTS / "clasificador_h9_v3.pt")
    h9_v31 = cargar_h9(CKPTS / "clasificador_h9_v3_1.pt")

    salida: dict[str, object] = {"test": str(TEST), "ejemplos": len(datos)}
    for nombre, (m4, m9, vocab) in {
        "v3": (h4_v3, h9_v3, vocab_v3),
        "v3.1": (h4_v31, h9_v31, vocab_v31),
    }.items():
        r = comparar_modelos_h4_h9(m4, m9, vocab, datos)
        salida[nombre] = {
            "h4_macro_f1": r["intencion"]["h4"]["macro_f1"],
            "h4_exactitud": r["intencion"]["h4"]["exactitud"],
            "h9_macro_f1": r["intencion"]["h9"]["macro_f1"],
            "h9_exactitud": r["intencion"]["h9"]["exactitud"],
            "slots_h4_micro_f1": r["slots_prediccion_intencion_mas_extractor_h4"]["h4"][
                "slot_micro_f1"
            ],
            "slots_h9_micro_f1": r["slots_prediccion_intencion_mas_extractor_h4"]["h9"][
                "slot_micro_f1"
            ],
        }

    SALIDA.write_text(json.dumps(salida, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{'modelo':<20}{'Macro-F1':>10}{'Exactitud':>11}{'Slots F1':>10}")
    for version in ("v3", "v3.1"):
        fila = salida[version]
        for red in ("h4", "h9"):
            print(
                f"{version + ' ' + red.upper():<20}"
                f"{fila[f'{red}_macro_f1']:>10.4f}"
                f"{fila[f'{red}_exactitud']:>11.4f}"
                f"{fila[f'slots_{red}_micro_f1']:>10.4f}"
            )
    print(f"\n-> {SALIDA}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
