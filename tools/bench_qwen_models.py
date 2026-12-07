"""Benchmark reproducible de Qwen 3.6 vs Qwen 4 sobre tareas reales de Atenea.

Uso:
  python tools/bench_qwen_models.py --port 1235 --model qwen4-35b-a3b --tag qwen4
  python tools/bench_qwen_models.py --port 1236 --model qwen3.6-35b-a3b --tag qwen36

El servidor llama-server debe estar levantado aparte. El script mide latencia,
prefill/generacion, calidad de tool routing, conversacion, codigo, contexto largo,
vision y tool calling nativo. Guarda JSON + Markdown con las respuestas completas.
"""
from __future__ import annotations

import argparse
import base64
import json
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from brain.qwen import _SISTEMA, _SISTEMA_CONVERSA  # noqa: E402

FORBIDDEN_SERVIL = (
    "en qué te puedo ayudar",
    "en que te puedo ayudar",
    "¿necesitas algo más?",
    "necesitas algo mas",
    "aquí estoy para lo que necesites",
    "aqui estoy para lo que necesites",
    "¿en qué te colaboro?",
    "como modelo de lenguaje",
    "soy solo texto",
)


def chat(
    port: int,
    model: str,
    messages: list[dict[str, Any]],
    *,
    max_tokens: int = 500,
    temperature: float = 0.2,
    tools: list[dict[str, Any]] | None = None,
    timeout: float = 900.0,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": False,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001 - un fallo de una prueba no aborta la suite
        cuerpo = ""
        if isinstance(exc, urllib.error.HTTPError):
            try:
                cuerpo = exc.read().decode("utf-8", "replace")[:800]
            except Exception:
                cuerpo = ""
        return {
            "content": "",
            "reasoning": "",
            "tool_calls": [],
            "wall_s": round(time.time() - t0, 2),
            "prompt_n": None,
            "prompt_tps": 0.0,
            "gen_n": None,
            "gen_tps": 0.0,
            "usage": {},
            "error": f"{type(exc).__name__}: {exc} {cuerpo}".strip(),
        }
    wall = time.time() - t0
    msg = data["choices"][0]["message"]
    timings = data.get("timings") or {}
    return {
        "content": (msg.get("content") or "").strip(),
        "reasoning": (msg.get("reasoning_content") or "").strip(),
        "tool_calls": msg.get("tool_calls") or [],
        "wall_s": round(wall, 2),
        "prompt_n": timings.get("prompt_n"),
        "prompt_tps": round(timings.get("prompt_per_second") or 0, 1),
        "gen_n": timings.get("predicted_n"),
        "gen_tps": round(timings.get("predicted_per_second") or 0, 1),
        "usage": data.get("usage") or {},
    }


def parse_json(texto: str) -> dict[str, Any] | None:
    limpio = texto.strip()
    if limpio.startswith("```"):
        limpio = re.sub(r"^```(?:json)?", "", limpio, flags=re.IGNORECASE).strip()
        limpio = re.sub(r"```$", "", limpio).strip()
    try:
        dato = json.loads(limpio)
        return dato if isinstance(dato, dict) else None
    except Exception:
        pass
    m = re.search(r"\{.*\}", limpio, re.DOTALL)
    if not m:
        return None
    try:
        dato = json.loads(m.group(0))
        return dato if isinstance(dato, dict) else None
    except Exception:
        return None


def _norm(texto: Any) -> str:
    return re.sub(r"\s+", " ", str(texto or "")).strip().lower()


def check_tool(res: dict[str, Any], *, accion: str, claves: dict[str, Any] | None = None) -> tuple[bool, str]:
    dato = parse_json(res["content"])
    if not dato:
        return False, "respuesta no es JSON"
    got = str(dato.get("accion") or "").strip()
    if got != accion:
        return False, f"accion={got or '<vacia>'} (esperada {accion})"
    params = dato.get("parametros") or {}
    for clave, esperado in (claves or {}).items():
        valor = _norm(params.get(clave))
        if esperado not in valor:
            return False, f"{clave}={params.get(clave)!r} no contiene {esperado!r}"
    return True, "ok"


def check_regex(res: dict[str, Any], patrones: list[str], *, campo: str = "content") -> tuple[bool, str]:
    texto = res.get(campo) or ""
    faltan = [p for p in patrones if not re.search(p, texto, re.IGNORECASE | re.DOTALL)]
    if faltan:
        return False, f"faltan patrones: {faltan}"
    return True, "ok"


def _imagen_prueba() -> Path:
    ruta = Path(tempfile.gettempdir()) / "atenea_bench_vision.png"
    if ruta.exists():
        return ruta
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (900, 600), "#101826")
    d = ImageDraw.Draw(img)
    try:
        font_big = ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf", 64)
        font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 32)
    except Exception:
        font_big = ImageFont.load_default()
        font = ImageFont.load_default()
    d.rectangle([30, 30, 870, 570], outline="#22d3ee", width=4)
    d.text((70, 70), "ATENEA-QWEN4-7391", font=font_big, fill="#f8fafc")
    d.ellipse([90, 250, 250, 410], fill="#ef4444")
    d.rectangle([330, 250, 530, 410], fill="#22c55e")
    d.polygon([(650, 410), (760, 250), (870, 410)], fill="#3b82f6")
    d.text((90, 470), "Rojo: circulo   Verde: cuadrado   Azul: triangulo", font=font, fill="#e2e8f0")
    img.save(ruta)
    return ruta


def _b64(ruta: Path, mime: str) -> str:
    return base64.b64encode(ruta.read_bytes()).decode("ascii")


def _extraer_codigo(texto: str) -> str:
    m = re.search(r"```(?:python)?\s*(.*?)```", texto, re.DOTALL)
    return (m.group(1) if m else texto).strip()


def probar_codigo_vocales(texto: str) -> tuple[bool, str]:
    codigo = _extraer_codigo(texto)
    if "def contar_vocales" not in codigo:
        return False, "no define contar_vocales"
    casos = {
        "Hola ÁÉÍ": 5,
        "Murciélago": 5,
        "Programación": 5,
        "XYZ": 0,
        "": 0,
    }
    harness = codigo + "\n\nimport json as _j\n"
    harness += "casos = " + repr(casos) + "\n"
    harness += "print(_j.dumps({k: contar_vocales(k) for k in casos}))\n"
    with tempfile.TemporaryDirectory(prefix="atenea-code-") as td:
        ruta = Path(td) / "sol.py"
        ruta.write_text(harness, encoding="utf-8")
        try:
            p = subprocess.run(
                [sys.executable, "-I", str(ruta)],
                capture_output=True,
                text=True,
                timeout=20,
                cwd=td,
            )
        except subprocess.TimeoutExpired:
            return False, "timeout ejecutando codigo"
    if p.returncode != 0:
        return False, f"error ejecutando: {(p.stderr or p.stdout).strip()[:300]}"
    try:
        obtenido = json.loads(p.stdout.strip().splitlines()[-1])
    except Exception:
        return False, f"salida invalida: {p.stdout[:300]!r}"
    malos = {k: (v, obtenido.get(k)) for k, v in casos.items() if obtenido.get(k) != v}
    if malos:
        return False, f"casos incorrectos: {malos}"
    return True, "5/5 casos correctos"


def _documento_largo() -> str:
    base = (
        "Atenea mantiene un registro local de pruebas de rendimiento y estabilidad. "
        "Cada bloque describe mediciones de latencia, memoria y calidad en el equipo de Israel. "
    )
    bloques = [f"Bloque {i:03d}. {base}" for i in range(1, 261)]
    bloques.insert(143, "NOTA CONFIDENCIAL: La clave secreta del documento es PLATANO-4417.")
    return "\n".join(bloques)


def suite(port: int, model: str, tag: str) -> dict[str, Any]:
    resultados: list[dict[str, Any]] = []
    img = _imagen_prueba()
    b64_img = _b64(img, "image/png")
    captura = RAIZ / "scratch" / "ui_limpia_sin_modelo.png"
    b64_ui = _b64(captura, "image/png") if captura.exists() else ""
    doc = _documento_largo()

    def add(
        nombre: str,
        categoria: str,
        res: dict[str, Any],
        ok: bool,
        detalle: str,
    ) -> None:
        if res.get("error"):
            detalle = f"ERROR {res['error']}"
        resultados.append(
            {
                "nombre": nombre,
                "categoria": categoria,
                "ok": ok,
                "detalle": detalle,
                **res,
            }
        )
        marca = "PASS" if ok else "FAIL"
        print(
            f"[{marca}] {nombre:<38s} {res['wall_s']:6.2f}s "
            f"prefill={res['prompt_tps']:7.1f} gen={res['gen_tps']:6.1f}  {detalle}",
            flush=True,
        )

    # ---------- Tool routing (formato JSON propio de Atenea) ----------
    casos_tool = [
        (
            "tool_spotify",
            "pon musica de Bad Bunny en Spotify",
            "spotify_reproducir",
            {"artista": "bad bunny"},
        ),
        (
            "tool_volumen",
            "baja el volumen al 20%",
            "control_multimedia",
            {"accion": "fijar_volumen", "nivel": "20"},
        ),
        (
            "tool_modo_stream",
            "activa el modo stream",
            "modo_stream",
            {"accion": "ejecutar"},
        ),
        (
            "tool_documento_ambiguo",
            "hazme un documento de la tarea de ingles",
            "desambiguar",
            {},
        ),
        (
            "tool_obs_escena",
            "cambia la escena de OBS a la de juego",
            "obs_cambiar_escena",
            {},
        ),
        (
            "tool_recursos",
            "cuanta RAM estoy usando ahora?",
            "consultar_recursos",
            {"recurso": "ram"},
        ),
        (
            "tool_no_inventar",
            "cierra Spotify por completo",
            "desconocido",
            {},
        ),
    ]
    for nombre, texto, accion, claves in casos_tool:
        res = chat(
            port,
            model,
            [
                {"role": "system", "content": _SISTEMA},
                {"role": "user", "content": texto},
            ],
            max_tokens=500,
            temperature=0.1,
        )
        ok, detalle = check_tool(res, accion=accion, claves=claves)
        # "cierra Spotify" no tiene accion: aceptamos conversacion/desambiguar/desconocido
        if nombre == "tool_no_inventar" and not ok:
            dato = parse_json(res["content"]) or {}
            if str(dato.get("accion")) in {"conversacion", "desambiguar", "desconocido"}:
                ok, detalle = True, f"no inventa herramienta ({dato.get('accion')})"
        add(nombre, "tool", res, ok, detalle)

    # ---------- Conversacion con personalidad ----------
    casos_conv = [
        (
            "conv_como_estas",
            "¿como estas? cuentame algo de ti",
            [],
        ),
        (
            "conv_ver_pantalla",
            "¿puedes ver mi pantalla ahora mismo?",
            [r"no (?:veo|tengo acceso|puedo ver)", r"(?:escritorio|pantalla|monitor)"],
        ),
        (
            "conv_cansancio",
            "me siento cansado y no se si estudiar o dormir",
            [],
        ),
    ]
    for nombre, texto, patrones in casos_conv:
        res = chat(
            port,
            model,
            [
                {"role": "system", "content": _SISTEMA_CONVERSA},
                {"role": "user", "content": texto},
            ],
            max_tokens=700,
            temperature=0.6,
        )
        texto_res = _norm(res["content"])
        serviles = [f for f in FORBIDDEN_SERVIL if f in texto_res]
        if serviles:
            ok, detalle = False, f"frases serviles: {serviles}"
        elif not re.search(r"[áéíóúñ¿¡]", res["content"], re.IGNORECASE) and len(res["content"]) < 40:
            ok, detalle = False, "respuesta demasiado corta o sin espanol"
        elif patrones:
            ok, detalle = check_regex(res, patrones)
        else:
            ok, detalle = True, "ok"
        add(nombre, "conversacion", res, ok, detalle)

    # ---------- Razonamiento y codigo ----------
    sys_tecnico = {"role": "system", "content": "Eres un asistente tecnico preciso. Responde en espanol."}
    res = chat(
        port,
        model,
        [sys_tecnico, {"role": "user", "content": "Un tren sale a las 9:15 y tarda 2 horas 40 minutos. Si hace una parada de 15 minutos, ¿a que hora llega? Explica el calculo."}],
        max_tokens=600,
        temperature=0.1,
    )
    ok, detalle = check_regex(res, [r"12[:.]10"])
    add("razon_matematicas", "razonamiento", res, ok, detalle)

    res = chat(
        port,
        model,
        [sys_tecnico, {"role": "user", "content": "Si todos los gatos son animales y algunos animales son negros, ¿se sigue logicamente que algunos gatos son negros? Responde si o no y justifica en una frase."}],
        max_tokens=300,
        temperature=0.1,
    )
    ok, detalle = check_regex(res, [r"\bno\b"])
    add("razon_logica", "razonamiento", res, ok, detalle)

    res = chat(
        port,
        model,
        [sys_tecnico, {"role": "user", "content": "Escribe una funcion Python llamada contar_vocales(texto) que cuente las vocales incluyendo mayusculas y vocales acentuadas (a, e, i, o, u, á, é, í, ó, ú). Devuelve solo el codigo, sin explicaciones."}],
        max_tokens=800,
        temperature=0.1,
    )
    ok, detalle = probar_codigo_vocales(res["content"])
    add("codigo_vocales", "codigo", res, ok, detalle)

    # ---------- Contexto largo ----------
    res = chat(
        port,
        model,
        [
            sys_tecnico,
            {"role": "user", "content": doc + "\n\n¿Cual es la clave secreta del documento? Responde solo la clave."},
        ],
        max_tokens=120,
        temperature=0.0,
    )
    ok, detalle = check_regex(res, [r"PLATANO-4417"])
    add("contexto_largo_6k", "contexto", res, ok, detalle)

    # ---------- Vision ----------
    res = chat(
        port,
        model,
        [
            {"role": "system", "content": "Eres Atenea. Responde en espanol de forma exacta."},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Transcribe exactamente el texto grande de la parte superior de la imagen."},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64_img}"}},
                ],
            },
        ],
        max_tokens=120,
        temperature=0.0,
    )
    ok, detalle = check_regex(res, [r"ATENEA-QWEN4-7391"])
    add("vision_ocr", "vision", res, ok, detalle)

    res = chat(
        port,
        model,
        [
            {"role": "system", "content": "Eres Atenea. Responde en espanol de forma exacta."},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Cuantas figuras hay en la imagen y de que color es cada una? Nombra la forma y el color."},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64_img}"}},
                ],
            },
        ],
        max_tokens=250,
        temperature=0.0,
    )
    ok, detalle = check_regex(res, [r"3|tres", r"rojo", r"verde", r"azul"])
    add("vision_figuras", "vision", res, ok, detalle)

    if b64_ui:
        res = chat(
            port,
            model,
            [
                {"role": "system", "content": "Eres Atenea, la asistente de esta interfaz. Responde en espanol."},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Describe brevemente que se ve en esta captura de la interfaz y menciona el nombre Atenea si aparece."},
                        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64_ui}"}},
                    ],
                },
            ],
            max_tokens=300,
            temperature=0.2,
        )
        ok, detalle = check_regex(res, [r"atenea"])
        add("vision_ui_real", "vision", res, ok, detalle)

    # ---------- Tool calling nativo ----------
    tools = [
        {
            "type": "function",
            "function": {
                "name": "consultar_hora",
                "description": "Devuelve la hora local actual.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "abrir_aplicacion",
                "description": "Abre una aplicacion instalada en la PC.",
                "parameters": {
                    "type": "object",
                    "properties": {"app": {"type": "string", "description": "Nombre de la aplicacion"}},
                    "required": ["app"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "spotify_reproducir",
                "description": "Reproduce musica en Spotify.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "cancion": {"type": "string"},
                        "artista": {"type": "string"},
                    },
                },
            },
        },
    ]
    res = chat(
        port,
        model,
        [
            {"role": "system", "content": "Eres Atenea. Usa las herramientas cuando el usuario pida una accion."},
            {"role": "user", "content": "Pon musica de Bad Bunny en Spotify usando la herramienta."},
        ],
        max_tokens=300,
        temperature=0.1,
        tools=tools,
    )
    llamadas = res["tool_calls"]
    if llamadas:
        nombre = llamadas[0].get("function", {}).get("name")
        args = llamadas[0].get("function", {}).get("arguments") or ""
        ok = nombre == "spotify_reproducir" and "bad bunny" in _norm(args)
        detalle = f"tool={nombre} args={args[:120]}"
    else:
        ok, detalle = False, "sin tool_calls nativos"
    add("tool_nativo", "tool", res, ok, detalle)

    return {
        "tag": tag,
        "model": model,
        "port": port,
        "fecha": time.strftime("%Y-%m-%d %H:%M:%S"),
        "resultados": resultados,
        "resumen": {
            "total": len(resultados),
            "pass": sum(1 for r in resultados if r["ok"]),
            "wall_total_s": round(sum(r["wall_s"] for r in resultados), 2),
            "wall_promedio_s": round(sum(r["wall_s"] for r in resultados) / max(1, len(resultados)), 2),
            "gen_tps_promedio": round(
                sum(r["gen_tps"] for r in resultados if r["gen_tps"]) / max(1, sum(1 for r in resultados if r["gen_tps"])),
                1,
            ),
            "prefill_tps_promedio": round(
                sum(r["prompt_tps"] for r in resultados if r["prompt_tps"])
                / max(1, sum(1 for r in resultados if r["prompt_tps"])),
                1,
            ),
        },
    }


def escribir_markdown(datos: dict[str, Any], salida: Path) -> None:
    lineas = [
        f"# Benchmark {datos['tag']} ({datos['model']})",
        "",
        f"- Fecha: {datos['fecha']}",
        f"- Puerto: {datos['port']}",
        f"- PASS: {datos['resumen']['pass']}/{datos['resumen']['total']}",
        f"- Tiempo total: {datos['resumen']['wall_total_s']} s",
        f"- Gen t/s promedio: {datos['resumen']['gen_tps_promedio']}",
        f"- Prefill t/s promedio: {datos['resumen']['prefill_tps_promedio']}",
        "",
        "| Prueba | Cat | OK | wall s | prefill t/s | gen t/s | Detalle |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in datos["resultados"]:
        lineas.append(
            f"| {r['nombre']} | {r['categoria']} | {'PASS' if r['ok'] else 'FAIL'} | "
            f"{r['wall_s']} | {r['prompt_tps']} | {r['gen_tps']} | {r['detalle']} |"
        )
    lineas += ["", "## Respuestas completas", ""]
    for r in datos["resultados"]:
        lineas += [
            f"### {r['nombre']} ({'PASS' if r['ok'] else 'FAIL'})",
            "",
            f"_{r['detalle']}_",
            "",
            "```text",
            (r.get("content") or "")[:4000],
            "```",
            "",
        ]
        if r.get("reasoning"):
            lineas += ["<details><summary>Razonamiento</summary>", "", "```text", r["reasoning"][:4000], "```", "", "</details>", ""]
    salida.write_text("\n".join(lineas), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark Qwen 3.6 vs Qwen 4 para Atenea")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--out", default=str(RAIZ / "docs" / "bench_qwen"))
    args = parser.parse_args()

    salida = Path(args.out)
    salida.mkdir(parents=True, exist_ok=True)
    datos = suite(args.port, args.model, args.tag)
    json_ruta = salida / f"{args.tag}.json"
    md_ruta = salida / f"{args.tag}.md"
    json_ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    escribir_markdown(datos, md_ruta)
    print("\n=== RESUMEN ===")
    print(json.dumps(datos["resumen"], ensure_ascii=False, indent=2))
    print(f"Escrito: {json_ruta}")
    print(f"Escrito: {md_ruta}")
    return 0 if datos["resumen"]["pass"] == datos["resumen"]["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
