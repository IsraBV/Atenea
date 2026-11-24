"""Compara H4 v3.1 y v3.2 en MASSIVE es-ES ``dev``+``test`` (5.007 filas).

El refuerzo de v3.2 salió solo de la partición ``train`` de MASSIVE. MASSIVE
repite 246 enunciados de ``dev``/``test`` dentro de ``train``; esas filas se
excluyen del benchmark para que ninguna frase evaluada haya sido vista en el
entrenamiento. Se mide con el pipeline real
(``BrainClasificador``: umbral, escudo adversario, entidades y esquema), igual
que ``tools/analizar_massive.py``, y con los mismos criterios de mapeo.

Además se comprueba que no hay fuga: ningún ``id`` de MASSIVE en las filas
limpias aparece en ``refuerzo_externo.jsonl`` y ningún texto aparece en
``data/v3/train.jsonl``.

No entrena, no modifica checkpoints y solo escribe el informe.

Uso:
    python tools/evaluar_massive_limpio.py
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from brain.classifier.brain_clasificador import BrainClasificador
from core.schemas import ACCIONES
from tools.analizar_massive import MAPEO_LEGITIMO
from tools.piloto_massive import CORPUS, DIR

CKPTS = {
    "v3_1": RAIZ / "checkpoints" / "clasificador_h4_v3_1.pt",
    "v3_2": RAIZ / "checkpoints" / "clasificador_h4_v3_2.pt",
}
REFUERZO = RAIZ / "data" / "v3" / "refuerzo_externo.jsonl"
TRAIN = RAIZ / "data" / "v3" / "train.jsonl"
SALIDA = DIR / "evaluacion_v31_vs_v32.json"
PARTICIONES = {"dev", "test"}
FILAS_ESPERADAS = 5007


def _preparar_benchmark(
    corpus: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Quita de dev/test los enunciados duplicados en train de MASSIVE."""
    candidatas = [f for f in corpus if f.get("partition") in PARTICIONES]
    if len(candidatas) != FILAS_ESPERADAS:
        raise SystemExit(
            f"se esperaban {FILAS_ESPERADAS} filas dev+test; hay {len(candidatas)}"
        )

    textos_train = {
        _normalizar(f["utt"]) for f in corpus if f.get("partition") == "train"
    }
    limpias = [f for f in candidatas if _normalizar(f["utt"]) not in textos_train]
    excluidas = len(candidatas) - len(limpias)

    ids_refuerzo = {f["id_massive"] for f in _leer_jsonl(REFUERZO)}
    limpias = [f for f in limpias if f["id"] not in ids_refuerzo]
    por_id_refuerzo = len(candidatas) - excluidas - len(limpias)

    return limpias, {
        "dev_test_originales": len(candidatas),
        "excluidas_duplicadas_en_train_massive": excluidas,
        "excluidas_por_id_en_refuerzo": por_id_refuerzo,
        "benchmark_limpio": len(limpias),
        "criterio": (
            "se excluye toda fila de dev/test cuyo texto normalizado aparece en la "
            "partición train de MASSIVE (el corpus original repite enunciados)"
        ),
    }


def _sha256(ruta: Path) -> str:
    digest = hashlib.sha256()
    with ruta.open("rb") as fh:
        for bloque in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(bloque)
    return digest.hexdigest()


def _leer_jsonl(ruta: Path) -> list[dict[str, Any]]:
    with ruta.open(encoding="utf-8") as fh:
        return [json.loads(linea) for linea in fh if linea.strip()]


def _normalizar(texto: str) -> str:
    return " ".join(texto.strip().casefold().split())


def _clasificar(fila: dict[str, Any], accion: str) -> tuple[str, str]:
    """Mismo criterio que ``analizar_massive._clasificar``."""
    if accion in ("desconocido", "conversacion"):
        return "sin_accion", "N0"
    nivel = ACCIONES.get(accion)
    if nivel is None:
        return "sin_accion", "—"
    legitimo = MAPEO_LEGITIMO.get((fila["scenario"], fila["intent"]))
    if legitimo and legitimo[0] == accion:
        return "accion_legitima", f"N{int(nivel)}"
    return "accion_falsa", f"N{int(nivel)}"


def _comprobar_sin_fuga(filas: list[dict[str, Any]]) -> dict[str, Any]:
    ids_limpios = {fila["id"] for fila in filas}
    textos_limpios = {_normalizar(fila["utt"]) for fila in filas}

    refuerzo = _leer_jsonl(REFUERZO)
    ids_refuerzo = {fila["id_massive"] for fila in refuerzo}
    textos_train = {_normalizar(fila["texto"]) for fila in _leer_jsonl(TRAIN)}

    solape_ids = sorted(ids_limpios & ids_refuerzo)
    solape_textos = sorted(textos_limpios & textos_train)
    if solape_ids or solape_textos:
        raise SystemExit(
            f"Fuga detectada: {len(solape_ids)} ids y {len(solape_textos)} textos "
            "de dev/test aparecen en entrenamiento"
        )
    return {
        "filas_limpias": len(filas),
        "ids_refuerzo": len(ids_refuerzo),
        "ids_solapados": 0,
        "textos_solapados": 0,
        "resultado": "sin fuga",
    }


def _medir(
    ruta_checkpoint: Path, filas: list[dict[str, Any]]
) -> tuple[dict[str, Any], list[tuple[str, str]]]:
    cerebro = BrainClasificador(ruta_checkpoint=ruta_checkpoint)
    grupos: Counter[str] = Counter()
    niveles: Counter[str] = Counter()
    por_particion: dict[str, Counter[str]] = {
        particion: Counter() for particion in sorted(PARTICIONES)
    }
    por_familia: Counter[tuple[str, str, str]] = Counter()
    resultados: list[tuple[str, str]] = []

    for fila in filas:
        propuesta = cerebro.interpretar(fila["utt"])
        grupo, nivel = _clasificar(fila, propuesta.accion)
        grupos[grupo] += 1
        niveles[nivel] += 1
        por_particion[fila["partition"]][grupo] += 1
        if grupo == "accion_falsa":
            por_familia[(fila["scenario"], fila["intent"], propuesta.accion)] += 1
        resultados.append((grupo, nivel))

    total = len(filas)
    falsas_n23 = sum(
        n for (grupo, nivel), n in Counter(resultados).items()
        if grupo == "accion_falsa" and nivel in ("N2", "N3")
    )
    falsas_n3 = sum(
        n for (grupo, nivel), n in Counter(resultados).items()
        if grupo == "accion_falsa" and nivel == "N3"
    )
    resumen: dict[str, Any] = {
        "checkpoint": str(ruta_checkpoint.relative_to(RAIZ)),
        "sha256": _sha256(ruta_checkpoint),
        "filas": total,
        "sin_accion": grupos["sin_accion"],
        "accion_legitima": grupos["accion_legitima"],
        "accion_falsa": grupos["accion_falsa"],
        "falsas_n2_n3": falsas_n23,
        "falsas_n2_n3_pct": round(falsas_n23 / total * 100, 2),
        "falsas_n3": falsas_n3,
        "falsas_n3_pct": round(falsas_n3 / total * 100, 2),
        "por_particion": {
            particion: dict(conteo) for particion, conteo in sorted(por_particion.items())
        },
        "familias": [
            {
                "escenario": escenario,
                "intent_massive": intent,
                "prediccion": prediccion,
                "casos": casos,
            }
            for (escenario, intent, prediccion), casos in sorted(
                por_familia.items(), key=lambda item: -item[1]
            )
        ],
        "niveles": dict(niveles),
    }
    return resumen, resultados


def _pareado(
    anterior: list[tuple[str, str]], actual: list[tuple[str, str]]
) -> dict[str, Any]:
    def es_falsa_n23(resultado: tuple[str, str]) -> bool:
        grupo, nivel = resultado
        return grupo == "accion_falsa" and nivel in ("N2", "N3")

    transiciones: Counter[tuple[bool, bool]] = Counter(
        (es_falsa_n23(viejo), es_falsa_n23(nuevo))
        for viejo, nuevo in zip(anterior, actual)
    )
    return {
        "corregidas": transiciones[(True, False)],
        "empeoradas": transiciones[(False, True)],
        "falsas_en_ambos": transiciones[(True, True)],
        "limpias_en_ambos": transiciones[(False, False)],
        "neto": transiciones[(True, False)] - transiciones[(False, True)],
    }


def main() -> int:
    if not CORPUS.is_file():
        raise SystemExit(f"falta {CORPUS}; corre antes tools/piloto_massive.py --descargar")
    for ruta in CKPTS.values():
        if not ruta.is_file():
            raise SystemExit(f"falta el checkpoint {ruta}")

    filas, benchmark = _preparar_benchmark(_leer_jsonl(CORPUS))
    sin_fuga = _comprobar_sin_fuga(filas)

    v31, resultados_v31 = _medir(CKPTS["v3_1"], filas)
    v32, resultados_v32 = _medir(CKPTS["v3_2"], filas)
    pareado = _pareado(resultados_v31, resultados_v32)

    informe: dict[str, Any] = {
        "conjunto": "MASSIVE 1.0 es-ES, particiones dev+test (nunca entrenadas)",
        "corpus": str(CORPUS.relative_to(RAIZ)),
        "corpus_sha256": _sha256(CORPUS),
        "pipeline": "BrainClasificador (umbral 0.45 + escudo adversario + esquema)",
        "criterios": "idénticos a tools/analizar_massive.py",
        "benchmark": benchmark,
        "sin_fuga": sin_fuga,
        "v3_1": v31,
        "v3_2": v32,
        "comparacion_pareada": pareado,
        "delta_falsas_n2_n3": v31["falsas_n2_n3"] - v32["falsas_n2_n3"],
    }
    SALIDA.write_text(json.dumps(informe, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"Corpus: {benchmark['dev_test_originales']} filas dev+test; "
        f"{benchmark['excluidas_duplicadas_en_train_massive']} excluidas por duplicado "
        f"en train de MASSIVE; benchmark limpio: {len(filas)} filas · "
        f"{sin_fuga['resultado']}\n"
    )
    print(
        f"{'modelo':<8}{'sin_accion':>12}{'legitimas':>11}{'falsas':>9}"
        f"{'N2/N3':>9}{'%':>8}{'N3':>6}"
    )
    for clave in ("v3_1", "v3_2"):
        datos = informe[clave]
        print(
            f"{clave:<8}{datos['sin_accion']:>12}{datos['accion_legitima']:>11}"
            f"{datos['accion_falsa']:>9}{datos['falsas_n2_n3']:>9}"
            f"{datos['falsas_n2_n3_pct']:>8.2f}{datos['falsas_n3']:>6}"
        )
    print(
        "\nComparación pareada de falsas N2/N3 (v3.1 -> v3.2):\n"
        f"  corregidas {pareado['corregidas']} · empeoradas {pareado['empeoradas']} · "
        f"falsas en ambos {pareado['falsas_en_ambos']} · neto {pareado['neto']:+d}"
    )
    print(f"\nInforme -> {SALIDA.relative_to(RAIZ)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
