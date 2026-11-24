# Fuentes externas de datos (registro de procedencia)

Este documento registra los datos de terceros que entran en el pipeline de
Atenea, con licencia, hash y uso exacto. Cumple la decisión O5 del Documento
Maestro: el texto público con licencia abierta cuenta como entrenamiento
«desde cero» siempre que se registren fuente y licencia. **Ninguna fuente
externa es un cerebro ni un motor oculto** (D3).

## MASSIVE 1.0 — español de España (es-ES)

| Campo | Valor |
|---|---|
| Conjunto | Amazon MASSIVE 1.0, `es-ES` |
| Cita | FitzGerald et al. (2022), *MASSIVE: A 1M-Example Multilingual Natural Language Understanding Dataset with 51 Typologically-Diverse Languages* |
| URL | `https://amazon-massive-nlu-dataset.s3.amazonaws.com/amazon-massive-dataset-1.0.tar.gz` |
| Licencia | **CC BY 4.0** (copia local en `data/externo/massive/LICENCIA_MASSIVE.txt`) |
| SHA-256 del `tar.gz` | `7df623fd2d300a4d235d6ee5bd396c9a28258d3a0ccb29abdb054506eba153f8` |
| SHA-256 del corpus extraído | `310462a79fa181ff83c643a8d356c7b8155fd37a25e80a77ba3ca9b29305c4a5` |
| Copia local | `data/externo/massive/es-ES.jsonl` (16.521 filas) |
| Particiones | `train` 11.514 · `dev` 2.033 · `test` 2.974 |
| Procedencia | `data/externo/massive/procedencia.json` (fecha de descarga y hashes) |

### Uso autorizado

- **`train` → refuerzo.** `tools/curar_massive.py` seleccionó 732 filas para
  `data/v3/refuerzo_externo.jsonl`: 650 negativos duros y 82 positivos reales
  (54 `control_luz`, 13 `esp32_comando`, 15 `consultar_hora`). Registro completo
  en `data/v3/curacion_externa.json`. Todas se materializan en `train` mediante
  `tools/generar_dataset_v3.py`, con ancla de grupo propia.
- **`dev` + `test` → benchmark externo.** Nunca se usan para entrenar, para
  construir vocabulario ni para elegir épocas o hiperparámetros. MASSIVE repite
  246 enunciados de `dev`/`test` dentro de `train`; esas filas se excluyen del
  benchmark para evitar que una frase vista entrenada sea evaluada. Quedan
  **4.761 filas limpias**. El informe verifica 0 ids del refuerzo y 0 textos de
  `data/v3/train.jsonl` solapados: `data/externo/massive/evaluacion_v31_vs_v32.json`.
- El script reproducible es `tools/evaluar_massive_limpio.py`; mide con el
  pipeline real `BrainClasificador` (umbral 0.45, escudo adversario, extracción
  de entidades y validación Pydantic) y los mismos criterios de mapeo que
  `tools/analizar_massive.py`.

### Mapeo legítimo al catálogo de Atenea

Solo estas intenciones de MASSIVE tienen una acción equivalente en el catálogo
(§6.2 del Documento Maestro). Cualquier otra acción propuesta se cuenta como
**falsa**, aunque exista en el catálogo.

| Intención MASSIVE | Acción Atenea | Justificación |
|---|---|---|
| `iot_hue_lighton` | `control_luz` | «enciende las luces» |
| `iot_hue_lightoff` | `control_luz` | «apaga las luces» |
| `iot_hue_lightdim` | `control_luz` | «baja la luz» (descartada del refuerzo: Atenea no regula intensidad) |
| `iot_hue_lightup` | `control_luz` | «sube la luz» (descartada del refuerzo) |
| `iot_hue_lightchange` | `control_luz` | «pon la luz cálida» (descartada del refuerzo: Atenea no cambia color) |
| `iot_wemo_on` / `iot_wemo_off` | `esp32_comando` | enchufe como relé ESP32 |
| `datetime_query` | `consultar_hora` | «qué hora es» (N0) |

`desconocido` y `conversacion` cuentan como **sin acción** (N0). «Apaga el
enchufe» se etiqueta `desconocido` en el refuerzo porque `extraer_entidades`
para `esp32_comando` devuelve siempre `relay_on`, y no se debe entrenar una
acción con un parámetro incorrecto (R5).

### Descartes documentados

| Motivo | Filas | Por qué |
|---|---:|---|
| Preguntas | 2.364 | El dataset propio entrena órdenes; las preguntas no son acciones |
| `news_query` | 497 | «dime las noticias» ES `buscar_internet` en el catálogo: no es un error |
| Duplicados internos de MASSIVE | 384 | Evitan pesar dos veces la misma frase |
| Positivos de otra zona horaria | 237 | Ambigüedad horaria no resoluble |
| Negativos por longitud | 119 | Frases demasiado largas para el dominio de Atenea |
| `iot_hue_lightchange` | 118 | Atenea no cambia color de luz |
| Demasiado largas | 110 | Fuera del rango del modelo |
| `iot_hue_lightdim` / `iot_hue_lightup` | 142 | Atenea solo regula on/off |
| `datetime_convert` | 52 | Atenea da la hora, no convierte husos |
| Otros filtros de positivos | 89 | Sin verbo, sin «hora»/«luz»/«sala», etc. |

Umbral de casi duplicado: Jaccard 0.70; semilla 42. Se rechazaron 82 filas por
fuga o duplicado.

### Resultado del benchmark limpio (4.761 filas)

| Modelo | Sin acción | Acción legítima | Falsas | Falsas N2/N3 | % | Falsas N3 |
|---|---:|---:|---:|---:|---:|---:|
| H4 v3.1 | 3.845 | 146 | 770 | 342 | 7,18 % | 41 |
| **H4 v3.2** | **4.368** | **190** | **203** | **58** | **1,22 %** | **17** |

Comparación pareada de falsas N2/N3 (v3.1 → v3.2): **296 corregidas**, 12
empeoradas, 46 falsas en ambos; neto **+284** (−83 % de falsas N2/N3).
Las familias que más mejoran son `news_query`→`buscar_internet` (45→18),
`weather_query`→`consultar_hora` (41→11), `lists_query`→`listar_archivos`
(39→1) y `iot_wemo_off`→`apagar` (12→4). Quedan 58 falsas N2/N3, sobre todo
`transport_query`/`calendar_query`→`consultar_hora` (22 y 19) y
`news_query`→`buscar_internet` (18): son confusión semántica dentro de N0/N2,
no ejecuciones destructivas.

El baseline anterior del informe `analisis_h4_pipeline.json` (7,12 %) se midió
sobre las 16.521 filas del corpus, incluido `train`, por lo que **no es
comparable** con esta tabla. La comparación válida es v3.1 contra v3.2 sobre
las mismas 4.761 filas limpias.

**Benchmark congelado (2026-11-17).** `dev` y `test` quedan reservados para
evaluación final registrada. No se usarán para entrenar, construir vocabulario,
elegir épocas ni decidir qué nuevos datos de entrenamiento incorporar. Si se
quiere reducir las 58 falsas restantes, la curación debe salir de `train` de
MASSIVE o de frases reales nuevas, y la mejora se medirá una sola vez al final.
Esto conserva la comparabilidad v3.1 ↔ v3.2 y evita convertir el benchmark en
un conjunto de ajuste.

## Otras fuentes auxiliares

| Herramienta | Uso | Límite |
|---|---|---|
| Gemma 4 12B local | Redacción de paráfrasis propias (106 en v3.1) y apoyo de redacción | Nunca cerebro; no decide acciones. Registro en `tools/ia_redactar_refuerzo.py` y `data/v3/fuente_llm.jsonl` |
| Ornith 1.5 9B local | Revisión de código y del reparto de splits | Solo revisión; sus hallazgos se verifican uno a uno. `data/v3/revision_codigo_ornith.json` |

No se ha incorporado código ni cerebro de ALOS (Ollama), `isair/Jarvis`,
Axiom ni Isabella. Sus decisiones de descarte están en `docs/decisiones.md`.
