"""Reparto IA — Ornith 1.5 9B: revisión de código del generador v3.

Le paso solo el trozo nuevo (anclas de split) y el bucle de reparto, que es
donde puede haber un bug de verdad. Salida: ``data/v3/revision_codigo_ornith.json``
para que yo verifique cada hallazgo antes de tocar nada.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from tools.generar_dataset_v3 import DIR_V3
from tools.redactar_con_llm import _peticion, resolver_endpoint

MODELO = "ornith-1.5-9b"
SALIDA = DIR_V3 / "revision_codigo_ornith.json"
FUENTE = RAIZ / "tools" / "generar_dataset_v3.py"


def extraer(fuente: str, inicio: str, fin: str) -> str:
    i = fuente.find(inicio)
    j = fuente.find(fin, i + 1) if i != -1 else -1
    if i == -1 or j == -1:
        raise SystemExit(f"no se encontró el bloque {inicio!r} .. {fin!r}")
    return fuente[i:j]


def preguntar(endpoint, prompt: str, max_tokens: int = 3000) -> str:
    cuerpo = {
        "model": MODELO,
        "temperature": 0.1,
        "top_p": 0.9,
        "max_tokens": max_tokens,
        "stream": False,
        "chat_template_kwargs": {"enable_thinking": False},
        "messages": [{"role": "user", "content": prompt}],
    }
    datos = _peticion(f"{endpoint.url}/chat/completions", endpoint.api_key, cuerpo, 600)
    mensaje = (datos.get("choices") or [{}])[0].get("message", {})
    return mensaje.get("content") or mensaje.get("reasoning_content") or ""


def main() -> int:
    fuente = FUENTE.read_text(encoding="utf-8")
    bloque_anclas = extraer(fuente, "def grupo_de(", "def _slug(")
    bloque_split = extraer(fuente, "    # 3. Clusters por intención", "    # 4. Materializar")
    codigo = f"{bloque_anclas}\n{bloque_split}"

    prompt = (
        "Revisas código Python de un generador de datasets. Busca SOLO bugs reales "
        "(lógica, off-by-one, claves mal formadas, estados inconsistentes), no estilo.\n\n"
        "Contexto: `anclas` es un dict {'<intencion>|<grupo>': 'train|val|test'} que "
        "congela el split de los grupos ya existentes. `filas_por_clave` cuenta filas por "
        "(intencion, clave). `split_de_grupo` debe quedar definido para TODA clave de "
        "`lista_clusters`. `reparto` acumula filas por split. `libres` son los clusters "
        "sin ancla y deben repartirse 70/15/15 sobre el total de la intención.\n\n"
        f"```python\n{codigo}\n```\n\n"
        "Devuelve EXCLUSIVAMENTE un array JSON de hallazgos, cada uno con:\n"
        '{"severidad": "alta|media|baja", "linea_o_bloque": "...", '
        '"problema": "...", "arreglo": "..."}\n'
        "Si no hay bugs reales, devuelve []."
    )

    endpoint, modelos = resolver_endpoint("http://127.0.0.1:1234/v1")
    if MODELO not in modelos:
        raise SystemExit(f"{MODELO} no está cargado; modelos: {modelos}")

    respuesta = preguntar(endpoint, prompt)
    ini, fin = respuesta.find("["), respuesta.rfind("]")
    hallazgos: list[dict] = []
    if ini != -1 and fin > ini:
        try:
            crudo = json.loads(respuesta[ini : fin + 1])
            hallazgos = [h for h in crudo if isinstance(h, dict)]
        except json.JSONDecodeError:
            pass
    SALIDA.write_text(
        json.dumps({"modelo": MODELO, "hallazgos": hallazgos}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Hallazgos: {len(hallazgos)}")
    for h in hallazgos:
        print(f"  [{h.get('severidad')}] {re.sub(r'\\s+', ' ', str(h.get('problema')))[:160]}")
    print(f"-> {SALIDA}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
