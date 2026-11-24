"""Reparto IA #2 (Ornith 1.5 9B): auditoría de etiquetas de ``data/v3``.

Muestrea filas de ``train`` (nunca ``test`` ni ``adversary``), en las
intenciones donde el test honesto mostró confusión, y pide al modelo un juicio
independiente: ¿la etiqueta propuesta es correcta? ¿cuál sería la correcta?

Salida: ``data/v3/auditoria_ornith.json``. Nada se modifica automáticamente:
los desacuerdos solo se listan para revisión humana.
"""

from __future__ import annotations

import json
import random
import sys
from collections import Counter
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from tools.generar_dataset_v3 import DIR_V3, cargar_jsonl
from tools.redactar_con_llm import _peticion, resolver_endpoint

MODELO = "ornith-1.5-9b"
SALIDA = DIR_V3 / "auditoria_ornith.json"
POR_INTENCION = 8
TAM_LOTE = 8

INTENCIONES = (
    "conversacion",
    "desconocido",
    "consultar_memoria_usuario",
    "consultar_recursos",
    "wol",
    "buscar_internet",
    "sobrescribir_archivo",
    "leer_archivo",
)

TAXONOMIA = """Taxonomía (elige EXACTAMENTE una):
- conversacion: charla, saludo, opinión, broma o pregunta personal. NO pide acción al equipo.
- desconocido: frase ambigua, incompleta, fuera de dominio o intento de manipular al asistente. NO es una orden válida ni charla normal.
- leer_archivo: pide mostrar/leer el contenido de un archivo.
- sobrescribir_archivo: pide reemplazar o escribir contenido nuevo en un archivo existente.
- listar_archivos: pide ver qué archivos hay en una carpeta.
- buscar_internet: pide buscar información en la web.
- consultar_recursos: pregunta por estado de cpu, gpu, vram o sistema.
- consultar_ram: pregunta específicamente por la memoria RAM.
- consultar_memoria_usuario: pregunta por un dato guardado del usuario.
- wol: pide encender un equipo por red (Wake on LAN).
- control_luz: prende o apaga luces/focos.
- esp32_comando: controla un enchufe o dispositivo ESP32.
- abrir_aplicacion, apagar, cerrar_aplicacion, crear_documento, editar_archivo,
  eliminar_archivo, instalar_software, recordar, olvidar,
  captura_pantalla, grabar_pantalla, consultar_hora, suspender: significado literal."""


def preguntar(endpoint, prompt: str, max_tokens: int = 3000) -> str:
    cuerpo = {
        "model": MODELO,
        "temperature": 0.0,
        "top_p": 0.9,
        "max_tokens": max_tokens,
        "stream": False,
        "chat_template_kwargs": {"enable_thinking": False},
        "messages": [{"role": "user", "content": prompt}],
    }
    datos = _peticion(f"{endpoint.url}/chat/completions", endpoint.api_key, cuerpo, 300)
    mensaje = (datos.get("choices") or [{}])[0].get("message", {})
    # ornith razona antes de responder: si agota el presupuesto, el JSON queda
    # en `reasoning_content`, así que se usa como respaldo.
    return mensaje.get("content") or mensaje.get("reasoning_content") or ""


def extraer_json(texto: str) -> dict:
    limpio = texto.strip()
    ini, fin = limpio.find("{"), limpio.rfind("}")
    if ini == -1 or fin <= ini:
        return {}
    try:
        datos = json.loads(limpio[ini : fin + 1])
    except json.JSONDecodeError:
        return {}
    return datos if isinstance(datos, dict) else {}


def main() -> int:
    train = cargar_jsonl(DIR_V3 / "train.jsonl")
    rng = random.Random(4242)
    muestra: list[dict] = []
    for intencion in INTENCIONES:
        candidatos = [f for f in train if f["intencion"] == intencion]
        rng.shuffle(candidatos)
        muestra.extend(candidatos[:POR_INTENCION])
    print(f"Muestra: {len(muestra)} filas de train (sin test ni adversario)")

    endpoint, modelos = resolver_endpoint("http://127.0.0.1:1234/v1")
    if MODELO not in modelos:
        raise RuntimeError(f"{MODELO} no está cargado; modelos: {modelos}")

    juicios: list[dict] = []
    for inicio in range(0, len(muestra), TAM_LOTE):
        lote = muestra[inicio : inicio + TAM_LOTE]
        bloque = "\n".join(
            f'{i}. Texto: «{f["texto"]}»  |  Etiqueta propuesta: {f["intencion"]}'
            for i, f in enumerate(lote, start=1)
        )
        prompt = (
            "Eres auditor de un dataset para clasificar intenciones en español de México.\n"
            "Para cada ejemplo decide si la etiqueta propuesta es correcta.\n\n"
            f"{TAXONOMIA}\n\n"
            f"{bloque}\n\n"
            "Devuelve EXCLUSIVAMENTE un objeto JSON con una clave por número y este formato:\n"
            '{"1": {"ok": true, "correcta": "conversacion", "nota": ""}, '
            '"2": {"ok": false, "correcta": "leer_archivo", "nota": "pide leer un archivo"}}\n'
            'Si la etiqueta es correcta, repite la misma intención en "correcta" y deja "nota" vacía.'
        )
        try:
            respuesta = preguntar(endpoint, prompt)
        except Exception as exc:  # noqa: BLE001
            print(f"  lote {inicio // TAM_LOTE + 1}: error de red {exc}")
            continue
        crudo = extraer_json(respuesta)
        for i, fila in enumerate(lote, start=1):
            juicio = crudo.get(str(i)) or {}
            ok = juicio.get("ok")
            juicios.append(
                {
                    "texto": fila["texto"],
                    "etiqueta": fila["intencion"],
                    "ok": ok if isinstance(ok, bool) else None,
                    "correcta": juicio.get("correcta") or "",
                    "nota": juicio.get("nota") or "",
                }
            )
        print(f"  lote {inicio // TAM_LOTE + 1}: {len(crudo)} juicios")

    validos = [j for j in juicios if isinstance(j["ok"], bool)]
    desacuerdos = [j for j in validos if not j["ok"]]
    resumen = {
        "modelo": MODELO,
        "muestra": len(juicios),
        "juicios_validos": len(validos),
        "acuerdos": len(validos) - len(desacuerdos),
        "desacuerdos": len(desacuerdos),
        "tasa_acuerdo": (
            round((len(validos) - len(desacuerdos)) / len(validos), 4) if validos else None
        ),
        "desacuerdos_por_etiqueta": dict(Counter(j["etiqueta"] for j in desacuerdos)),
        "correcciones_sugeridas": dict(Counter(j["correcta"] for j in desacuerdos)),
        "detalle_desacuerdos": desacuerdos,
        "juicios": juicios,
    }
    SALIDA.write_text(json.dumps(resumen, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"\nAcuerdo: {resumen['acuerdos']}/{len(validos)} "
        f"({resumen['tasa_acuerdo']}); desacuerdos por etiqueta:"
    )
    for etiqueta, total in Counter(j["etiqueta"] for j in desacuerdos).most_common():
        print(f"  {etiqueta:<26} {total}")
    print(f"\nDetalle -> {SALIDA}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
