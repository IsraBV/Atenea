"""Cura el corpus MASSIVE es-ES para el refuerzo externo de v3.2.

Qué hace
--------
Convierte comandos reales de MASSIVE (CC BY 4.0) en filas del dataset de
Atenea, sin inventar texto:

- **Positivos**: las tres intenciones que MASSIVE sí cubre y que el extractor de
  entidades sabe parametrizar (`control_luz`, `consultar_hora`) más el encendido
  del relé (`esp32_comando`). Las entidades se derivan con el extractor de
  producción y se validan con ``core.schemas``; si no cuadran, la fila se
  descarta en lugar de anotarse a mano.
- **Negativos duros**: comandos de otros dominios (listas, calendario, correo,
  alarmas, música, clima...) que hoy se confunden con acciones de Atenea. Solo
  se usan los que son **órdenes** (no preguntas), porque son los que provocan
  falsas propuestas. Las preguntas se dejan fuera para no tocar la frontera
  `conversacion`/`desconocido`, que es definicional.

Reglas que respeta
------------------
- Solo ``partition == "train"`` de MASSIVE. ``dev`` y ``test`` quedan limpios
  como benchmark externo honesto.
- Nada que el catálogo de Atenea **no pueda ejecutar de verdad**: «apaga el
  enchufe» no se etiqueta como `esp32_comando` porque el extractor siempre
  devuelve `relay_on`; se etiqueta `desconocido` (R5: ante la duda, rechazar).
  Cuando H5 implemente el apagado real, se reetiqueta.
- `news_query` se deja fuera: en el catálogo de Atenea «dime las noticias» es
  `buscar_internet`, así que la propuesta del modelo no es un error.
- Sin duplicados ni casi-duplicados contra ninguna fila existente (train, val,
  test o adversario): Jaccard de núcleo < 0.70 y texto normalizado distinto.
- Tope por familia para que ninguna intención de MASSIVE domine el refuerzo.
- Prioriza las familias que de verdad fallaron, según
  ``data/externo/massive/analisis_h4_pipeline.json``.

Uso
---
    python tools/curar_massive.py                  # dry-run: solo informa
    python tools/curar_massive.py --escribir       # escribe refuerzo_externo.jsonl
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from brain.classifier.entity_extractor import extraer_entidades
from core.schemas import validar
from tools.generar_dataset_v3 import (
    DIR_V3,
    aceptable,
    cargar_jsonl,
    cargar_v2,
    catalogo_v2,
    clave_grupo,
    construir_restricciones,
    jaccard,
    normalizar,
)
from tools.piloto_massive import CORPUS
from tools.piloto_massive import DIR as DIR_EXTERNO

RUTA_SALIDA = DIR_V3 / "refuerzo_externo.jsonl"
RUTA_INFORME = DIR_V3 / "curacion_externa.json"
RUTA_ANALISIS = DIR_EXTERNO / "analisis_h4_pipeline.json"

SEMILLA = 42
LARGO_MAXIMO = 110
# Más estricto que el umbral interno de v3: el refuerzo externo no debe parecerse
# a ninguna fila de val/test, o el benchmark dejaría de ser honesto.
UMBRAL_FUGA_EXTERNO = 0.70

# Positivos: intención MASSIVE -> intención de Atenea.
POSITIVOS: dict[str, str] = {
    "iot_hue_lighton": "control_luz",
    "iot_hue_lightoff": "control_luz",
    "iot_wemo_on": "esp32_comando",
    "datetime_query": "consultar_hora",
}

# Intenciones MASSIVE que se descartan: o su acción real está fuera de alcance
# y no conviene enseñarla como negativa (ensuciaría una intención válida), o el
# catálogo de Atenea sí las cubre y etiquetarlas sería mentir.
DESCARTADAS = {
    "iot_hue_lightdim": "Atenea regula on/off, no intensidad",
    "iot_hue_lightup": "Atenea regula on/off, no intensidad",
    "iot_hue_lightchange": "Atenea no cambia color de luz",
    "datetime_convert": "Atenea da la hora, no convierte husos",
    "news_query": "«dime las noticias» es buscar_internet, no un error",
}

_PALABRAS_PREGUNTA = {
    "que", "qué", "cual", "cuál", "cuales", "cuáles", "como", "cómo",
    "cuando", "cuándo", "donde", "dónde", "cuanto", "cuánto", "cuanta",
    "cuánta", "quien", "quién", "quienes", "quiénes", "por",
}


def _es_pregunta(texto: str) -> bool:
    """Heurística conservadora: signo de interrogación o arranque interrogativo."""
    if "?" in texto or "¿" in texto:
        return True
    palabras = normalizar(texto).split()
    if not palabras:
        return True
    if palabras[0] in _PALABRAS_PREGUNTA:
        return True
    return " ".join(palabras[:2]) in {"por que", "para que", "a que"}


# `consultar_hora` devuelve `datetime.now().strftime("%H:%M:%S")`: solo la hora
# local. Cualquier enunciado que pida otra zona, un cálculo o una parte del día
# que la skill no calcula se rechaza, porque etiquetarlo enseñaría una respuesta
# falsa.
_RECHAZO_HORA = (
    " en ",
    " de ",
    "zona",
    "huso",
    "horaria",
    "g m t",
    "gmt",
    "diferencia",
    "adelant",
    "atras",
    "faltan",
    "dentro de",
    "puesta de sol",
    "amanec",
    "atardec",
    "segundos",
    "fecha",
    "dia",
    "comienza",
    "empieza",
    "termina",
    "acaba",
    "partido",
    "vuelo",
    "tren",
    "apertura",
    "cierra",
    "abre",
)


def _positivo_coherente(
    intencion: str, entidades: dict[str, Any], texto: str
) -> tuple[bool, str]:
    """Rechaza positivos que el catálogo no puede atender de verdad."""
    n = f" {normalizar(texto)} "
    if intencion == "consultar_hora" and any(p in n for p in _RECHAZO_HORA):
        return False, "otra_zona_horaria"
    if intencion == "esp32_comando" and not any(
        re.search(rf"\b{v}\b", n)
        for v in ("enciende", "encender", "prende", "prender", "activa")
    ):
        # El extractor siempre devuelve relay_on; exigimos verbo de encendido.
        return False, "sin_verbo_encendido"
    if intencion == "control_luz" and entidades.get("estado") not in ("on", "off"):
        return False, "sin_estado"
    return True, "ok"



def _entidades_validas(intencion: str, texto: str) -> dict[str, Any] | None:
    """Entidades del extractor de producción, o ``None`` si no cuadran."""
    entidades = extraer_entidades(intencion, texto)
    try:
        return validar(intencion, entidades).model_dump()
    except Exception:  # noqa: BLE001 - cualquier rechazo del esquema descarta la fila
        return None


def _cargar_existentes() -> tuple[dict[str, set[str]], list[tuple[str, set[str]]]]:
    """Textos y núcleos del dataset actual (todas las versiones vivas de v3)."""
    normalizados: dict[str, set[str]] = defaultdict(set)
    nucleos: list[tuple[str, set[str]]] = []
    rutas = [DIR_V3 / f"{s}.jsonl" for s in ("train", "val", "test", "adversario")]
    for ruta in rutas:
        if not ruta.is_file():
            continue
        for fila in cargar_jsonl(ruta):
            texto = fila.get("texto", "")
            normalizados[ruta.stem].add(normalizar(texto))
            nucleos.append((texto, set(clave_grupo(texto).split())))
    return normalizados, nucleos


def _familias_prioritarias() -> Counter[tuple[str, str]]:
    """Familias (escenario, intent) que produjeron falsas N2/N3 en el piloto."""
    prioridad: Counter[tuple[str, str]] = Counter()
    if not RUTA_ANALISIS.is_file():
        return prioridad
    informe = json.loads(RUTA_ANALISIS.read_text(encoding="utf-8"))
    for familia in informe.get("familias", []):
        if familia.get("nivel") in ("N2", "N3"):
            prioridad[(familia["escenario"], familia["intent_massive"])] += int(
                familia["casos"]
            )
    return prioridad


def curar(
    max_negativos: int,
    tope_familia: int,
    tope_positivos: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    filas = [
        json.loads(linea)
        for linea in CORPUS.open(encoding="utf-8")
        if linea.strip()
    ]
    filas = [f for f in filas if f.get("partition") == "train"]

    catalogo = catalogo_v2(cargar_v2())
    prioridad = _familias_prioritarias()
    normalizados, nucleos = _cargar_existentes()

    vistos: set[str] = set()
    positivos: dict[str, list[dict[str, Any]]] = defaultdict(list)
    negativos: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    descartes: Counter[str] = Counter()

    for fila in filas:
        texto = (fila.get("utt") or "").strip()
        escenario = fila["scenario"]
        intent = fila["intent"]
        norm = normalizar(texto)

        if not norm or norm in vistos:
            descartes["duplicado_massive"] += 1
            continue
        vistos.add(norm)

        if intent in DESCARTADAS:
            descartes[f"descartada:{intent}"] += 1
            continue

        if intent in POSITIVOS:
            intencion = POSITIVOS[intent]
            entidades = _entidades_validas(intencion, texto)
            if entidades is None:
                descartes["entidades_invalidas"] += 1
                continue
            coherente, motivo_coherencia = _positivo_coherente(intencion, entidades, texto)
            if not coherente:
                descartes[f"positivo_{motivo_coherencia}"] += 1
                continue
            # En control_luz el extractor rellena `dispositivo` por defecto: no
            # se exige que la palabra esté en el texto, solo la polaridad.
            entidades_filtro = dict(entidades)
            if intencion == "control_luz":
                entidades_filtro.pop("dispositivo", None)
            reglas = construir_restricciones(intencion, entidades_filtro, catalogo)
            ok, motivo = aceptable(texto, reglas)
            if not ok:
                descartes[f"positivo_{motivo}"] += 1
                continue
            positivos[intencion].append(
                {
                    "texto": texto,
                    "intencion": intencion,
                    "entidades": entidades,
                    "familia": f"{escenario}/{intent}",
                    "id_massive": str(fila.get("id", "")),
                }
            )
            continue

        # Negativo duro: orden de un dominio que Atenea no cubre.
        if _es_pregunta(texto):
            descartes["pregunta"] += 1
            continue
        if len(norm.split()) > 18 or len(texto) > LARGO_MAXIMO:
            descartes["demasiado_largo"] += 1
            continue
        reglas = construir_restricciones("desconocido", {}, catalogo)
        ok, motivo = aceptable(texto, reglas)
        if not ok:
            descartes[f"negativo_{motivo}"] += 1
            continue
        negativos[(escenario, intent)].append(
            {
                "texto": texto,
                "intencion": "desconocido",
                "entidades": {},
                "familia": f"{escenario}/{intent}",
                "id_massive": str(fila.get("id", "")),
            }
        )

    seleccion: list[dict[str, Any]] = []
    rechazos_fuga = 0

    def _admisible(fila: dict[str, Any]) -> bool:
        nonlocal rechazos_fuga
        norm = normalizar(fila["texto"])
        for conjunto in normalizados.values():
            if norm in conjunto:
                rechazos_fuga += 1
                return False
        nucleo = set(clave_grupo(fila["texto"]).split())
        for _, otro in nucleos:
            if jaccard(nucleo, otro) >= UMBRAL_FUGA_EXTERNO:
                rechazos_fuga += 1
                return False
        return True

    def _añadir(fila: dict[str, Any]) -> bool:
        if not _admisible(fila):
            return False
        seleccion.append(fila)
        normalizados["externo"].add(normalizar(fila["texto"]))
        nucleos.append((fila["texto"], set(clave_grupo(fila["texto"]).split())))
        return True

    # 1. Positivos, con tope por intención.
    elegidos_positivos: Counter[str] = Counter()
    rng = random.Random(SEMILLA)
    for intencion in sorted(positivos):
        candidatos = positivos[intencion][:]
        rng.shuffle(candidatos)
        for fila in candidatos:
            if elegidos_positivos[intencion] >= tope_positivos:
                break
            if _añadir(fila):
                elegidos_positivos[intencion] += 1

    # 2. Negativos: primero las familias que fallaron, luego cobertura general.
    ordenadas = sorted(
        negativos.items(),
        key=lambda kv: (-prioridad.get(kv[0], 0), -len(kv[1]), kv[0]),
    )
    elegidos_familia: Counter[tuple[str, str]] = Counter()
    pendientes: list[tuple[tuple[str, str], list[dict[str, Any]]]] = []

    for clave, candidatos in ordenadas:
        if prioridad.get(clave, 0) == 0:
            pendientes.append((clave, candidatos))
            continue
        candidatos = candidatos[:]
        rng.shuffle(candidatos)
        for fila in candidatos:
            if len(seleccion) >= max_negativos + sum(elegidos_positivos.values()):
                break
            if elegidos_familia[clave] >= tope_familia:
                break
            if _añadir(fila):
                elegidos_familia[clave] += 1

    # Segunda pasada: rellena con familias no prioritarias hasta el objetivo.
    objetivo = max_negativos + sum(elegidos_positivos.values())
    rng.shuffle(pendientes)
    for clave, candidatos in pendientes:
        for fila in candidatos:
            if len(seleccion) >= objetivo:
                break
            if elegidos_familia[clave] >= tope_familia:
                break
            if _añadir(fila):
                elegidos_familia[clave] += 1

    informe = {
        "fuente": "MASSIVE 1.0 es-ES (CC BY 4.0), partition = train",
        "candidatas_train": len(filas),
        "seleccionadas": len(seleccion),
        "positivos": dict(elegidos_positivos),
        "negativos": sum(elegidos_familia.values()),
        "familias_negativas": {
            f"{esc}/{intent}": n for (esc, intent), n in elegidos_familia.most_common()
        },
        "descartes": dict(descartes.most_common()),
        "rechazos_por_fuga_o_duplicado": rechazos_fuga,
        "familias_prioritarias": {
            f"{esc}/{intent}": n for (esc, intent), n in prioridad.most_common()
        },
        "descartadas_por_diseno": DESCARTADAS,
        "umbral_casi_duplicado": UMBRAL_FUGA_EXTERNO,
        "semilla": SEMILLA,
    }
    return seleccion, informe


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--negativos", type=int, default=650, help="objetivo de negativos")
    parser.add_argument("--tope-familia", type=int, default=45, help="máximo por familia")
    parser.add_argument("--tope-positivos", type=int, default=60, help="máximo por intención")
    parser.add_argument("--escribir", action="store_true", help="escribe los archivos")
    parser.add_argument("--muestra", type=int, default=20, help="cuántos ejemplos mostrar")
    args = parser.parse_args()

    if not CORPUS.is_file():
        raise SystemExit(
            f"falta {CORPUS}; corre antes: python tools/piloto_massive.py --descargar"
        )

    seleccion, informe = curar(args.negativos, args.tope_familia, args.tope_positivos)

    print(json.dumps(informe, ensure_ascii=False, indent=2))
    print(f"\nMuestra ({args.muestra}):")
    for fila in seleccion[: args.muestra]:
        print(f"  {fila['intencion']:<20} {fila['familia']:<26} {fila['texto']}")

    if args.escribir:
        RUTA_SALIDA.parent.mkdir(parents=True, exist_ok=True)
        with RUTA_SALIDA.open("w", encoding="utf-8", newline="\n") as f:
            for fila in seleccion:
                f.write(json.dumps(fila, ensure_ascii=False) + "\n")
        RUTA_INFORME.write_text(
            json.dumps(informe, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"\nEscrito -> {RUTA_SALIDA} ({len(seleccion)} filas)")
        print(f"Informe -> {RUTA_INFORME}")
    else:
        print("\n(dry-run: nada escrito; usa --escribir)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
