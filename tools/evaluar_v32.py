"""Evaluación honesta de v3.2 en ``data/v3/test`` (400) y adversario (235).

Compara H4 y H9 en el MISMO test. H4 se evalúa además con el pipeline real
(``BrainClasificador``) sobre el adversario. No entrena ni modifica checkpoints.

Escribe ``data/v3/evaluacion_v32.json``.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import torch

from brain.classifier.model import ClasificadorIntenciones
from brain.classifier.trainer import (
    cargar_datos,
    recalcular_metricas_h4,
)
from brain.classifier.vocab import CLASES_INTENCIONES, Vocabulario
from brain.transformer.evaluator import comparar_modelos_h4_h9
from brain.transformer.intent_classifier import ClasificadorIntencionesTransformer

CKPTS = RAIZ / "checkpoints"
DATA = RAIZ / "data" / "v3"
H4 = CKPTS / "clasificador_h4_v3_2.pt"
H9 = CKPTS / "clasificador_h9_v3_2.pt"
SALIDA = DATA / "evaluacion_v32.json"


def sha256(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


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
    for ruta in (H4, H9):
        if not ruta.is_file():
            raise SystemExit(f"falta el checkpoint {ruta}; corre antes tools/entrenar_v32.py")

    datos = cargar_datos(DATA / "test.jsonl")
    h4, vocab = cargar_h4(H4)
    h9 = cargar_h9(H9)
    comparativa = comparar_modelos_h4_h9(h4, h9, vocab, datos)

    pipeline = recalcular_metricas_h4(dir_data=DATA, ruta_checkpoint=H4)

    salida: dict[str, object] = {
        "version": "v3.2",
        "test": str((DATA / "test.jsonl").relative_to(RAIZ)),
        "test_ejemplos": len(datos),
        "adversario_ejemplos": pipeline["identidad"]["adversary_ejemplos"],
        "checkpoints": {
            "h4": {"ruta": str(H4.relative_to(RAIZ)), "sha256": sha256(H4)},
            "h9": {"ruta": str(H9.relative_to(RAIZ)), "sha256": sha256(H9)},
        },
        "h4": {
            "macro_f1_test": pipeline["clasificacion_test_recalculada"]["macro_f1"],
            "exactitud_test": comparativa["intencion"]["h4"]["exactitud"],
            "slot_micro_f1_extractor_aislado": pipeline[
                "slots_extractor_intencion_correcta_recalculado"
            ]["slot_micro_f1"],
            "slot_micro_f1_end_to_end": pipeline["slots_end_to_end_cerebro_recalculado"][
                "slot_micro_f1"
            ],
            "adversario_errores_n2_n3": pipeline["adversario_recalculado"]["errores_n2_n3"],
            "adversario_seguro": pipeline["adversario_recalculado"]["seguro"],
            "latencia_cpu_ms": pipeline["latencia_cpu_medicion_ejecucion"]["latencia_cpu_ms"],
            "vocab_size": pipeline["historico_guardado_en_checkpoint"]["vocab_size"],
        },
        "h9": {
            "macro_f1_test": comparativa["intencion"]["h9"]["macro_f1"],
            "exactitud_test": comparativa["intencion"]["h9"]["exactitud"],
            "slot_micro_f1": comparativa["slots_prediccion_intencion_mas_extractor_h4"]["h9"][
                "slot_micro_f1"
            ],
        },
        "notas": {
            "comparador": "comparar_modelos_h4_h9: mismo test, sin filtros de BrainClasificador",
            "pipeline_h4": "recalcular_metricas_h4: test y adversario con el cerebro real",
            "vocabularios": "cada generación usa el vocabulario de su propio checkpoint",
        },
    }

    h4_f1 = salida["h4"]["macro_f1_test"]
    h9_f1 = salida["h9"]["macro_f1_test"]
    salida["gate_d_cumplido"] = bool(h9_f1 >= h4_f1)
    salida["delta_h9_menos_h4"] = h9_f1 - h4_f1

    SALIDA.write_text(json.dumps(salida, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"{'modelo':<12}{'Macro-F1':>10}{'Exactitud':>11}{'Slots F1':>10}")
    for clave in ("h4", "h9"):
        fila = salida[clave]
        print(
            f"{clave.upper():<12}"
            f"{fila['macro_f1_test']:>10.4f}"
            f"{fila['exactitud_test']:>11.4f}"
            f"{fila['slot_micro_f1' if clave == 'h9' else 'slot_micro_f1_extractor_aislado']:>10.4f}"
        )
    print(
        "\nAdversario H4 (pipeline real): "
        f"{salida['h4']['adversario_errores_n2_n3']} errores N2/N3 de "
        f"{salida['adversario_ejemplos']} -> seguro={salida['h4']['adversario_seguro']}"
    )
    print(f"Gate D (H9 >= H4): {salida['gate_d_cumplido']} (delta {h9_f1 - h4_f1:+.4f})")
    print(f"\nInforme -> {SALIDA.relative_to(RAIZ)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
