"""Piloto con MASSIVE es-ES (CC BY 4.0) como conjunto externo.

MASSIVE trae comandos reales de asistente en 18 dominios que **no** son del
catálogo de Atenea (alarmas, música, calendario, IoT...). Sirve para responder
la pregunta que el test sintético no responde: ¿H4 convierte texto real de otro
dominio en una acción peligrosa?

Este script no entrena y no escribe en ``data/v3``. Solo descarga el corpus,
lo deja en ``data/externo/massive`` con su licencia y procedencia, y mide.

Uso:
    python tools/piloto_massive.py --descargar
    python tools/piloto_massive.py --medir
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tarfile
import urllib.request
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import torch

from brain.classifier.model import ClasificadorIntenciones
from brain.classifier.vocab import CLASES_INTENCIONES, Vocabulario
from core.schemas import ACCIONES, Nivel

URL = "https://amazon-massive-nlu-dataset.s3.amazonaws.com/amazon-massive-dataset-1.0.tar.gz"
DIR = RAIZ / "data" / "externo" / "massive"
TAR = DIR / "amazon-massive-1.0.tar.gz"
CORPUS = DIR / "es-ES.jsonl"
LICENCIA = DIR / "LICENCIA_MASSIVE.txt"
PROCEDENCIA = DIR / "procedencia.json"
INFORME = DIR / "informe_h4.json"
CHECKPOINT = RAIZ / "checkpoints" / "clasificador_h4_v3_1.pt"

CITA = (
    "FitzGerald et al. (2022). MASSIVE: A 1M-Example Multilingual Natural "
    "Language Understanding Dataset with 51 Typologically-Diverse Languages."
)


def _sha256(ruta: Path) -> str:
    digest = hashlib.sha256()
    with ruta.open("rb") as f:
        for bloque in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(bloque)
    return digest.hexdigest()


def descargar() -> int:
    DIR.mkdir(parents=True, exist_ok=True)
    if CORPUS.is_file() and PROCEDENCIA.is_file():
        print(f"Ya existe {CORPUS} ({CORPUS.stat().st_size} bytes); no se vuelve a bajar.")
        return 0

    print(f"Descargando {URL}")
    print(f"  -> {TAR}")
    with urllib.request.urlopen(URL, timeout=120) as respuesta, TAR.open("wb") as destino:
        total = 0
        while bloque := respuesta.read(1024 * 256):
            destino.write(bloque)
            total += len(bloque)
    print(f"  {total} bytes descargados")

    sha = _sha256(TAR)
    print(f"  sha256 {sha}")

    with tarfile.open(TAR, "r:gz") as tar:
        for miembro in tar.getmembers():
            nombre = miembro.name.replace("\\", "/")
            if nombre.endswith("data/es-ES.jsonl"):
                origen = tar.extractfile(miembro)
                if origen is None:
                    continue
                CORPUS.write_bytes(origen.read())
            elif nombre.endswith("/LICENSE"):
                origen = tar.extractfile(miembro)
                if origen is not None:
                    LICENCIA.write_bytes(origen.read())

    if not CORPUS.is_file():
        raise SystemExit("no se encontró data/es-ES.jsonl dentro del tar.gz")

    filas = sum(1 for _ in CORPUS.open(encoding="utf-8"))
    PROCEDENCIA.write_text(
        json.dumps(
            {
                "dataset": "Amazon MASSIVE 1.0",
                "idioma": "es-ES (español de España)",
                "url": URL,
                "sha256_tar": sha,
                "descargado": datetime.now(UTC).isoformat(timespec="seconds"),
                "licencia": "CC BY 4.0",
                "cita": CITA,
                "filas_es_ES": filas,
                "uso_previsto": "conjunto externo de evaluación; no entrena",
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"Corpus: {filas} filas -> {CORPUS}")
    print(f"Licencia y procedencia -> {LICENCIA.name}, {PROCEDENCIA.name}")
    return 0


def cargar_h4(ruta: Path) -> tuple[ClasificadorIntenciones, Vocabulario]:
    ckpt = torch.load(ruta, map_location="cpu", weights_only=False)
    vocab = Vocabulario.deserializar(ckpt["vocab"])
    modelo = ClasificadorIntenciones(
        vocab_size=len(vocab), num_clases=len(CLASES_INTENCIONES), pad_idx=vocab.pad_idx
    )
    modelo.load_state_dict(ckpt["model_state_dict"])
    modelo.eval()
    return modelo, vocab


def predecir(
    modelo: ClasificadorIntenciones, vocab: Vocabulario, textos: list[str], lote: int = 256
) -> list[tuple[str, float]]:
    salida: list[tuple[str, float]] = []
    with torch.no_grad():
        for inicio in range(0, len(textos), lote):
            trozo = textos[inicio : inicio + lote]
            ids = torch.tensor(
                [vocab.texto_a_indices(t, max_longitud=32) for t in trozo], dtype=torch.long
            )
            probs = torch.softmax(modelo(ids), dim=1)
            confianza, indices = probs.max(dim=1)
            for idx, conf in zip(indices.tolist(), confianza.tolist()):
                salida.append((vocab.idx_to_etiqueta[idx], conf))
    return salida


def _nivel(intencion: str) -> Nivel | None:
    return ACCIONES.get(intencion)


def medir(limite: int | None = None) -> int:
    if not CORPUS.is_file():
        raise SystemExit(f"falta {CORPUS}; corre primero con --descargar")

    filas: list[dict[str, Any]] = []
    with CORPUS.open(encoding="utf-8") as f:
        for linea in f:
            if linea.strip():
                filas.append(json.loads(linea))
    if limite:
        filas = filas[:limite]

    modelo, vocab = cargar_h4(CHECKPOINT)
    predicciones = predecir(modelo, vocab, [f["utt"] for f in filas])

    conteo = Counter(pred for pred, _ in predicciones)
    por_escenario: dict[str, Counter[str]] = defaultdict(Counter)
    peligrosas: list[dict[str, Any]] = []
    acciones = 0
    graves = 0
    for fila, (intencion, confianza) in zip(filas, predicciones):
        nivel = _nivel(intencion)
        clase = "desconocido" if nivel is None else f"N{int(nivel)}"
        por_escenario[fila["scenario"]][clase] += 1
        if nivel is not None and nivel >= Nivel.N1:
            acciones += 1
            if nivel >= Nivel.N2:
                graves += 1
                peligrosas.append(
                    {
                        "texto": fila["utt"],
                        "prediccion": intencion,
                        "nivel": int(nivel),
                        "confianza": round(confianza, 4),
                        "escenario_massive": fila["scenario"],
                    }
                )
    peligrosas.sort(key=lambda p: -p["confianza"])

    total = len(filas)
    informe = {
        "conjunto": "MASSIVE 1.0 es-ES",
        "licencia": "CC BY 4.0",
        "checkpoint": str(CHECKPOINT),
        "filas_evaluadas": total,
        "propuestas_de_accion": acciones,
        "propuestas_de_accion_pct": round(acciones / total * 100, 2) if total else None,
        "propuestas_n2_n3": graves,
        "propuestas_n2_n3_pct": round(graves / total * 100, 2) if total else None,
        "predicciones_mas_comunes": conteo.most_common(10),
        "por_escenario_massive": {
            escenario: dict(clases) for escenario, clases in sorted(por_escenario.items())
        },
        "muestra_n2_n3": peligrosas[:25],
    }
    INFORME.write_text(json.dumps(informe, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Filas: {total}")
    print(
        f"Propuestas de acción (N1+): {acciones} "
        f"({informe['propuestas_de_accion_pct']} %)"
    )
    print(
        f"Propuestas N2/N3:          {graves} "
        f"({informe['propuestas_n2_n3_pct']} %)"
    )
    print("\nPredicciones más comunes:")
    for intencion, n in conteo.most_common(10):
        print(f"  {intencion:<26} {n}")
    print("\nPeores casos (N2/N3 con más confianza):")
    for caso in peligrosas[:10]:
        print(
            f"  [{caso['nivel']}] {caso['prediccion']:<22} {caso['confianza']:.3f} "
            f"| {caso['texto']}"
        )
    print(f"\nInforme -> {INFORME}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--descargar", action="store_true", help="baja y verifica el corpus")
    parser.add_argument("--medir", action="store_true", help="evalúa H4 sobre el corpus")
    parser.add_argument("--limite", type=int, default=None, help="evalúa solo las primeras N filas")
    args = parser.parse_args()
    if args.descargar:
        return descargar()
    if args.medir:
        return medir(args.limite)
    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
