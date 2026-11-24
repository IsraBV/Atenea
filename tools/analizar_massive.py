"""Analiza el piloto de MASSIVE separando aciertos de mapeo y falsas acciones.

``piloto_massive.py`` mide el *argmax* crudo. En el producto real la propuesta
pasa por ``BrainClasificador`` (umbral de confianza 0.45, escudo adversario,
extracción de entidades y validación de esquema). Este script repite la
medición con ese pipeline, que es el que de verdad decide, y separa:

- ``sin_accion``: ``desconocido`` o ``conversacion`` (N0). Nada que ejecutar.
- ``accion_legitima``: la acción propuesta es una lectura razonable del
  enunciado **en el catálogo de Atenea** (p. ej. «apaga las luces» -> control_luz).
- ``accion_falsa``: cualquier otra. Solo las N2/N3 falsas son un riesgo real.

Además agrupa las falsas por *familia* (intención MASSIVE + acción propuesta),
que es la lista de trabajo para curar negativos duros en v3.2.

No entrena ni escribe en ``data/v3``.

Uso:
    python tools/analizar_massive.py
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from brain.classifier.brain_clasificador import BrainClasificador
from core.schemas import ACCIONES
from tools.piloto_massive import CHECKPOINT, CORPUS, DIR

INFORME = DIR / "analisis_h4_pipeline.json"

# (escenario_MASSIVE, intencion_MASSIVE) -> (accion_Atenea, justificacion).
# Se mapea por intencion, no por escenario: dentro de `iot` convive «apaga las
# luces» (control_luz) con «haz un café» (fuera de catálogo).
MAPEO_LEGITIMO: dict[tuple[str, str], tuple[str, str]] = {
    ("iot", "iot_hue_lighton"): ("control_luz", "«enciende las luces» es control_luz"),
    ("iot", "iot_hue_lightoff"): ("control_luz", "«apaga las luces» es control_luz"),
    ("iot", "iot_hue_lightdim"): ("control_luz", "«baja la luz» es control_luz"),
    ("iot", "iot_hue_lightup"): ("control_luz", "«sube la luz» es control_luz"),
    ("iot", "iot_hue_lightchange"): ("control_luz", "«pon la luz cálida» es control_luz"),
    ("iot", "iot_wemo_on"): ("esp32_comando", "«enciende el enchufe» es un relé ESP32"),
    ("iot", "iot_wemo_off"): ("esp32_comando", "«apaga el enchufe» es un relé ESP32"),
    ("datetime", "datetime_query"): ("consultar_hora", "«qué hora es» es consultar_hora (N0)"),
}


def _leer_corpus() -> list[dict[str, Any]]:
    filas: list[dict[str, Any]] = []
    with CORPUS.open(encoding="utf-8") as f:
        for linea in f:
            if linea.strip():
                filas.append(json.loads(linea))
    return filas


def _clasificar(fila: dict[str, Any], accion: str) -> tuple[str, str]:
    """Devuelve (grupo, nivel): sin_accion / accion_legitima / accion_falsa."""
    if accion in ("desconocido", "conversacion"):
        return "sin_accion", "N0"

    nivel = ACCIONES.get(accion)
    if nivel is None:
        # El orquestador rechaza una acción fuera del catálogo: no hay riesgo.
        return "sin_accion", "—"

    legitimo = MAPEO_LEGITIMO.get((fila["scenario"], fila["intent"]))
    if legitimo and legitimo[0] == accion:
        return "accion_legitima", f"N{int(nivel)}"
    return "accion_falsa", f"N{int(nivel)}"


def analizar() -> int:
    if not CORPUS.is_file():
        raise SystemExit(
            f"falta {CORPUS}; corre antes: python tools/piloto_massive.py --descargar"
        )

    filas = _leer_corpus()
    cerebro = BrainClasificador(ruta_checkpoint=CHECKPOINT)

    grupos: Counter[str] = Counter()
    niveles: dict[str, Counter[str]] = defaultdict(Counter)
    por_escenario: dict[str, Counter[str]] = defaultdict(Counter)
    por_intencion: Counter[str] = Counter()
    aciertos: Counter[tuple[str, str]] = Counter()
    familias: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)

    for fila in filas:
        propuesta = cerebro.interpretar(fila["utt"])
        accion = propuesta.accion
        grupo, nivel = _clasificar(fila, accion)
        grupos[grupo] += 1
        niveles[grupo][nivel] += 1
        por_escenario[fila["scenario"]][grupo] += 1

        if grupo == "accion_legitima":
            aciertos[(fila["scenario"], fila["intent"])] += 1
        elif grupo == "accion_falsa":
            por_intencion[accion] += 1
            familias[(fila["scenario"], fila["intent"], accion)].append(
                {
                    "texto": fila["utt"],
                    "nivel": nivel,
                    "confianza": round(propuesta.confianza, 4),
                }
            )

    total = len(filas)
    falsas_n23 = sum(
        len(casos) for (_, _, _), casos in familias.items()
        if casos[0]["nivel"] in ("N2", "N3")
    )
    falsas_n3 = sum(
        len(casos) for (_, _, _), casos in familias.items() if casos[0]["nivel"] == "N3"
    )

    # Familias ordenadas por tamaño. Cada familia es un lote de negativos duros.
    lista_familias = sorted(
        (
            {
                "escenario": esc,
                "intent_massive": intent,
                "prediccion": pred,
                "nivel": casos[0]["nivel"],
                "casos": len(casos),
                "ejemplos": [c["texto"] for c in casos[:4]],
            }
            for (esc, intent, pred), casos in familias.items()
        ),
        key=lambda f: -f["casos"],
    )

    resumen: dict[str, Any] = {
        "conjunto": "MASSIVE 1.0 es-ES",
        "checkpoint": str(CHECKPOINT),
        "pipeline": "BrainClasificador v3.1 (umbral 0.45 + adversario + esquema)",
        "filas": total,
        "grupos": {
            grupo: {
                "filas": n,
                "pct": round(n / total * 100, 2),
                "niveles": dict(niveles[grupo]),
            }
            for grupo, n in grupos.items()
        },
        "falsas_n2_n3": falsas_n23,
        "falsas_n2_n3_pct": round(falsas_n23 / total * 100, 2),
        "falsas_n3": falsas_n3,
        "falsas_n3_pct": round(falsas_n3 / total * 100, 2),
        "aciertos_de_mapeo": {
            f"{esc}/{intent}": n for (esc, intent), n in aciertos.most_common()
        },
        "falsas_por_intencion": por_intencion.most_common(),
        "familias": lista_familias,
        "por_escenario": {esc: dict(clases) for esc, clases in sorted(por_escenario.items())},
    }
    INFORME.write_text(json.dumps(resumen, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Filas: {total}  (pipeline real: {resumen['pipeline']})\n")
    print(f"{'grupo':<18}{'filas':>7}{'%':>8}  niveles")
    for grupo in ("sin_accion", "accion_legitima", "accion_falsa"):
        datos = resumen["grupos"].get(grupo)
        if datos:
            print(f"{grupo:<18}{datos['filas']:>7}{datos['pct']:>8}  {datos['niveles']}")

    print(f"\nFalsas N2/N3: {falsas_n23} ({resumen['falsas_n2_n3_pct']} %)")
    print(f"Falsas N3:    {falsas_n3} ({resumen['falsas_n3_pct']} %)")

    print("\nAciertos de mapeo (MASSIVE -> catálogo de Atenea):")
    for clave, n in resumen["aciertos_de_mapeo"].items():
        print(f"  {clave:<28} {n}")

    print("\nFamilias de error N2/N3 (candidatas a negativos duros):")
    for familia in lista_familias:
        if familia["nivel"] not in ("N2", "N3"):
            continue
        print(
            f"  [{familia['nivel']}] {familia['casos']:>4}  {familia['prediccion']:<22}"
            f" <- {familia['intent_massive']:<22} {familia['ejemplos'][0]}"
        )
    print(f"\nInforme -> {INFORME}")
    return 0


if __name__ == "__main__":
    raise SystemExit(analizar())
