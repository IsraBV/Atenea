#!/usr/bin/env python3
"""Monitor de salud de Atenea para streams largos (2-3 h).

Solo hace lecturas (GET). No envía mensajes al chat ni dispara acciones.
Genera un reporte Markdown + JSON con latencias, errores y oportunidades.

Uso:
  python scripts/monitor_stream.py
  python scripts/monitor_stream.py --duracion-min 180 --intervalo 15
  python scripts/monitor_stream.py --token TU_TOKEN --puerto 8765
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import Counter, deque
from datetime import datetime
from pathlib import Path
from typing import Any

try:
    import psutil  # type: ignore
except Exception:  # pragma: no cover
    psutil = None  # type: ignore


def _ahora_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _ts() -> str:
    return datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _leer_token(arg_token: str) -> str:
    tok = (arg_token or "").strip()
    if tok:
        return tok
    env = os.environ.get("ATENEA_TOKEN", "").strip()
    if env:
        return env
    base = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
    ruta = Path(os.environ.get("ATENEA_TOKEN_PATH", str(base / "Atenea" / "token.txt")))
    try:
        if ruta.is_file():
            return ruta.read_text(encoding="utf-8").strip()
    except Exception:
        pass
    return ""


def _pct(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    k = (len(s) - 1) * (p / 100.0)
    f = int(k)
    c = min(f + 1, len(s) - 1)
    if f == c:
        return round(s[f], 1)
    return round(s[f] + (s[c] - s[f]) * (k - f), 1)


def _stats(vals: list[float]) -> dict[str, float | None]:
    if not vals:
        return {"min_ms": None, "avg_ms": None, "p95_ms": None, "max_ms": None}
    return {
        "min_ms": round(min(vals), 1),
        "avg_ms": round(sum(vals) / len(vals), 1),
        "p95_ms": _pct(vals, 95),
        "max_ms": round(max(vals), 1),
    }


def http_json(url: str, token: str = "", timeout: float = 5.0) -> dict[str, Any]:
    headers = {"Accept": "application/json"}
    if token:
        headers["X-Atenea-Token"] = token
    req = urllib.request.Request(url, headers=headers, method="GET")
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310
            raw = resp.read()
            ms = (time.perf_counter() - t0) * 1000
            ctype = (resp.headers.get("Content-Type") or "").lower()
            data: Any = None
            if "json" in ctype or raw[:1] in (b"{", b"["):
                try:
                    data = json.loads(raw.decode("utf-8", errors="replace"))
                except Exception:
                    data = None
            return {"ok": 200 <= resp.status < 300, "status": resp.status, "ms": ms, "data": data, "error": ""}
    except urllib.error.HTTPError as e:
        ms = (time.perf_counter() - t0) * 1000
        body = ""
        try:
            body = e.read(300).decode("utf-8", errors="replace")
        except Exception:
            pass
        return {"ok": False, "status": e.code, "ms": ms, "data": None, "error": f"HTTP {e.code}: {body[:120]}"}
    except Exception as e:
        ms = (time.perf_counter() - t0) * 1000
        return {"ok": False, "status": 0, "ms": ms, "data": None, "error": str(e)[:200]}


def gpu_stats() -> dict[str, Any]:
    # Mismo enfoque que monitoring/resource_guard.py (nvidia-smi fallback).
    cmd = [
        "nvidia-smi",
        "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu,name",
        "--format=csv,noheader,nounits",
    ]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=3, check=False)  # nosec B603 B607
        if r.returncode != 0 or not r.stdout.strip():
            return {"disponible": False}
        parts = [p.strip() for p in r.stdout.strip().splitlines()[0].split(",")]
        if len(parts) < 4:
            return {"disponible": False}
        uso = float(parts[0])
        usada = float(parts[1])
        total = float(parts[2])
        temp = float(parts[3]) if parts[3] not in ("[N/A]", "") else None
        nombre = parts[4] if len(parts) > 4 else ""
        return {
            "disponible": True,
            "nombre": nombre,
            "gpu_pct": round(uso, 1),
            "vram_usada_mb": round(usada, 1),
            "vram_total_mb": round(total, 1),
            "vram_pct": round((usada / total * 100), 1) if total > 0 else None,
            "temp_c": temp,
        }
    except Exception:
        return {"disponible": False}


def proc_stats(nombre_objetivo: str = "python") -> dict[str, Any]:
    if psutil is None:
        return {"disponible": False, "motivo": "psutil no instalado"}
    total_cpu = 0.0
    total_rss = 0.0
    n = 0
    server_rss = 0.0
    server_cpu = 0.0
    for p in psutil.process_iter(["name", "cmdline", "cpu_percent", "memory_info"]):
        try:
            name = (p.info.get("name") or "").lower()
            if nombre_objetivo not in name:
                continue
            cmd = " ".join(p.info.get("cmdline") or []).lower()
            # solo procesos relacionados a atenea/este repo
            if "atenea" not in cmd and "local_server" not in cmd and "monitor_stream" not in cmd:
                # igual contarlos si son del venv de este proyecto? mantener conservador
                if "desktop\\atenea" not in cmd:
                    continue
            cpu = float(p.info.get("cpu_percent") or 0.0)
            rss = float(getattr(p.info.get("memory_info"), "rss", 0) or 0.0)
            total_cpu += cpu
            total_rss += rss
            n += 1
            if "local_server" in cmd or "api.local_server" in cmd:
                server_cpu += cpu
                server_rss += rss
        except Exception:
            continue
    return {
        "disponible": True,
        "procesos_atenea": n,
        "cpu_pct_total": round(total_cpu, 1),
        "ram_mb_total": round(total_rss / (1024 * 1024), 1),
        "server_cpu_pct": round(server_cpu, 1),
        "server_ram_mb": round(server_rss / (1024 * 1024), 1),
    }


def _fmt_ms(v):
    return "-" if v is None else f"{v:.0f} ms"


def _pendiente(vals):
    # pendiente lineal simple (y = a*x + b) en unidades de y por hora; x en segundos
    if len(vals) < 3:
        return None
    n = len(vals)
    x0 = vals[0][0]
    xs = [v[0] - x0 for v in vals]
    ys = [v[1] for v in vals]
    mx = sum(xs) / n
    my = sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return None
    slope_per_sec = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den
    return slope_per_sec * 3600.0


def evaluar_muestra(m, umbrales):
    hallazgos = []
    for ep in ("salud", "estado", "estado_modelo", "stream_overlay", "voz"):
        r = m.get("endpoints", {}).get(ep, {})
        if not r.get("ok"):
            err = r.get("error") or f"status {r.get('status')}"
            hallazgos.append(f"endpoint/{ep}: fallo ({err})")
        elif float(r.get("ms") or 0) > umbrales["latencia_ms"]:
            hallazgos.append(f"endpoint/{ep}: latencia alta ({r.get('ms'):.0f} ms)")
    em = m.get("endpoints", {}).get("estado_modelo", {}).get("data") or {}
    if isinstance(em, dict) and m.get("endpoints", {}).get("estado_modelo", {}).get("ok"):
        if not em.get("servidor_ok", True):
            hallazgos.append("modelo: servidor LLM no responde")
        cargados = em.get("cargados") or []
        if em.get("servidor_ok") and not cargados:
            hallazgos.append("modelo: servidor OK pero sin modelos cargados")
    so = m.get("endpoints", {}).get("stream_overlay", {}).get("data") or {}
    if isinstance(so, dict) and m.get("endpoints", {}).get("stream_overlay", {}).get("ok"):
        estados = so.get("chat_estados") or {}
        for plat, est in estados.items():
            e = str(est or "").lower()
            if e in {"error", "desconectado", "auth_failed"}:
                hallazgos.append(f"stream/{plat}: estado {e}")
    proc = m.get("proceso") or {}
    if proc.get("disponible"):
        ram = float(proc.get("server_ram_mb") or 0)
        if ram > umbrales["server_ram_mb"]:
            hallazgos.append(f"proceso: RAM servidor alta ({ram:.0f} MB)")
    gpu = m.get("gpu") or {}
    if gpu.get("disponible"):
        if float(gpu.get("vram_pct") or 0) > umbrales["vram_pct"]:
            hallazgos.append(f"gpu: VRAM alta ({gpu.get('vram_pct'):.0f}%)")
        temp = gpu.get("temp_c")
        if temp is not None and float(temp) > umbrales["gpu_temp_c"]:
            hallazgos.append(f"gpu: temperatura alta ({temp:.0f} C)")
    sysm = m.get("sistema") or {}
    if sysm.get("disponible"):
        if float(sysm.get("ram_pct") or 0) > umbrales["ram_pct"]:
            hallazgos.append(f"sistema: RAM alta ({sysm.get('ram_pct'):.0f}%)")
    return hallazgos


def sistema_stats():
    if psutil is None:
        return {"disponible": False}
    try:
        vm = psutil.virtual_memory()
        return {
            "disponible": True,
            "cpu_pct": round(float(psutil.cpu_percent(interval=None)), 1),
            "ram_pct": round(float(vm.percent), 1),
            "ram_usada_mb": round(float(vm.used) / (1024 * 1024), 1),
            "ram_total_mb": round(float(vm.total) / (1024 * 1024), 1),
        }
    except Exception:
        return {"disponible": False}


def construir_reporte(muestras, meta, hallazgos_counter, incidentes):
    endpoints = ["salud", "estado", "estado_modelo", "stream_overlay", "voz"]
    latencias = {e: [] for e in endpoints}
    errores = {e: 0 for e in endpoints}
    for m in muestras:
        for e in endpoints:
            r = m.get("endpoints", {}).get(e, {})
            if r.get("ok"):
                latencias[e].append(float(r.get("ms") or 0))
            else:
                errores[e] += 1
    t0 = muestras[0]["t_epoch"] if muestras else time.time()
    ram_srv = [(m["t_epoch"] - t0, float((m.get("proceso") or {}).get("server_ram_mb") or 0))
              for m in muestras if (m.get("proceso") or {}).get("disponible")]
    vram = [(m["t_epoch"] - t0, float((m.get("gpu") or {}).get("vram_usada_mb") or 0))
            for m in muestras if (m.get("gpu") or {}).get("disponible")]
    ram_slope = _pendiente(ram_srv)
    vram_slope = _pendiente(vram)

    recomendaciones = []
    for e in endpoints:
        st = _stats(latencias[e])
        p95 = st.get("p95_ms")
        if errores[e] > 0:
            recomendaciones.append(f"[{e}] Tuvo {errores[e]} fallos. Revisa logs y disponibilidad del endpoint.")
        if p95 is not None and p95 > 1500:
            recomendaciones.append(f"[{e}] p95 de latencia alto ({p95:.0f} ms). Hay margen de optimización (carga/bloqueos/I-O).")
    if ram_slope is not None and ram_slope > 30:
        recomendaciones.append(f"RAM del servidor subiendo (~{ram_slope:.0f} MB/h). Posible fuga/crecimiento de estado en sesión larga.")
    if vram_slope is not None and vram_slope > 100:
        recomendaciones.append(f"VRAM subiendo (~{vram_slope:.0f} MB/h). Revisar cargas/descargas de modelo o contexto.")
    stream_problemas = [k for k in hallazgos_counter if k.startswith("stream/")]
    if stream_problemas:
        recomendaciones.append("El chat de stream tuvo desconexiones/errores. Revisar reconexión/backoff por plataforma.")
    modelo_fallos = [k for k in hallazgos_counter if k.startswith("modelo:")]
    if modelo_fallos:
        recomendaciones.append("El modelo local reportó problemas. Confirmar que llama-server siga arriba y con modelo cargado.")
    if not recomendaciones:
        recomendaciones.append("Sin señales críticas en las métricas muestreadas. Usar este reporte como baseline del stream.")

    ultimo_stream = {}
    ultimo_modelo = {}
    for m in reversed(muestras):
        d = (m.get("endpoints", {}).get("stream_overlay", {}).get("data") or {})
        if isinstance(d, dict) and d and not ultimo_stream:
            ultimo_stream = d
        dm = (m.get("endpoints", {}).get("estado_modelo", {}).get("data") or {})
        if isinstance(dm, dict) and dm and not ultimo_modelo:
            ultimo_modelo = dm
        if ultimo_stream and ultimo_modelo:
            break

    return {
        "meta": meta,
        "resumen": {
            "muestras": len(muestras),
            "duracion_real_min": round(meta.get("duracion_real_s", 0) / 60, 1),
            "endpoints": {e: {**_stats(latencias[e]), "ok": len(latencias[e]), "errores": errores[e]} for e in endpoints},
            "tendencia_ram_servidor_mb_h": None if ram_slope is None else round(ram_slope, 1),
            "tendencia_vram_mb_h": None if vram_slope is None else round(vram_slope, 1),
            "hallazgos_top": hallazgos_counter.most_common(15),
            "stream_ultimo_estado": ultimo_stream,
            "modelo_ultimo_estado": {k: ultimo_modelo.get(k) for k in ("servidor_ok", "modelo", "cargados", "perfil")},
        },
        "recomendaciones": recomendaciones,
        "incidentes": incidentes[-200:],
        "muestras": muestras,
    }


def render_markdown(rep):
    meta = rep["meta"]
    res = rep["resumen"]
    lines = []
    lines.append("# Monitor de stream Atenea")
    lines.append("")
    lines.append(f"- Inicio: {meta.get('inicio')}")
    lines.append(f"- Fin: {meta.get('fin')}")
    lines.append(f"- Duración objetivo: {meta.get('duracion_min')} min")
    lines.append(f"- Duración real: {res.get('duracion_real_min')} min")
    lines.append(f"- Muestras: {res.get('muestras')}")
    lines.append(f"- Base URL: {meta.get('base_url')}")
    lines.append("")
    lines.append("## Latencia por endpoint")
    lines.append("")
    lines.append("| Endpoint | OK | Errores | min | avg | p95 | max |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    for ep, st in res.get("endpoints", {}).items():
        lines.append(f"| `{ep}` | {st.get('ok',0)} | {st.get('errores',0)} | {_fmt_ms(st.get('min_ms'))} | {_fmt_ms(st.get('avg_ms'))} | {_fmt_ms(st.get('p95_ms'))} | {_fmt_ms(st.get('max_ms'))} |")
    lines.append("")
    lines.append("## Tendencias de recursos")
    lines.append("")
    lines.append(f"- Tendencia RAM servidor: {res.get('tendencia_ram_servidor_mb_h')} MB/h")
    lines.append(f"- Tendencia VRAM: {res.get('tendencia_vram_mb_h')} MB/h")
    lines.append("")
    lines.append("## Hallazgos frecuentes")
    lines.append("")
    top = res.get("hallazgos_top") or []
    if top:
        for nombre, n in top:
            lines.append(f"- {nombre} ({n})")
    else:
        lines.append("- Ninguno.")
    lines.append("")
    lines.append("## Recomendaciones / oportunidades")
    lines.append("")
    for rec in rep.get("recomendaciones", []):
        lines.append(f"- {rec}")
    lines.append("")
    se = res.get("stream_ultimo_estado") or {}
    lines.append("## Estado de stream (última muestra)")
    lines.append("")
    if se:
        lines.append(f"- esfera_activa: {se.get('esfera_activa')}")
        lines.append(f"- chat_activo: {se.get('chat_activo')}")
        lines.append(f"- chat_canales: {json.dumps(se.get('chat_canales'), ensure_ascii=False)}")
        lines.append(f"- chat_estados: {json.dumps(se.get('chat_estados'), ensure_ascii=False)}")
    else:
        lines.append("- Sin datos (endpoint no respondió).")
    lines.append("")
    me = res.get("modelo_ultimo_estado") or {}
    lines.append("## Estado del modelo (última muestra)")
    lines.append("")
    lines.append(f"- servidor_ok: {me.get('servidor_ok')}")
    lines.append(f"- modelo: {me.get('modelo')}")
    lines.append(f"- cargados: {json.dumps(me.get('cargados'), ensure_ascii=False)}")
    lines.append("")
    lines.append("## Incidentes (muestra)")
    lines.append("")
    incs = rep.get("incidentes") or []
    if incs:
        for inc in incs[-30:]:
            lines.append(f"- `{inc.get('ts')}` {inc.get('tipo')}: {inc.get('detalle')}")
    else:
        lines.append("- Sin incidentes.")
    lines.append("")
    lines.append("> Nota: el monitor es solo lectura (GET). No envía mensajes ni ejecuta acciones.")
    return "\n".join(lines) + "\n"


def recolectar_muestra(base_url, token, timeout_s):
    endpoints = {
        "salud": (f"{base_url}/salud", ""),
        "estado": (f"{base_url}/estado", token),
        "estado_modelo": (f"{base_url}/estado/modelo", token),
        "stream_overlay": (f"{base_url}/obs/stream_overlay/estado", token),
        "voz": (f"{base_url}/voz/estado", token),
    }
    resultados = {}
    for nombre, (url, tok) in endpoints.items():
        resultados[nombre] = http_json(url, token=tok, timeout=timeout_s)

    # stats de sistema/proceso/gpu (no dependen de la API)
    sysm = sistema_stats()
    gpu = gpu_stats()
    proc = proc_stats("python")

    return {
        "ts": _ahora_iso(),
        "t_epoch": time.time(),
        "endpoints": resultados,
        "sistema": sysm,
        "gpu": gpu,
        "proceso": proc,
    }


def linea_estado(m):
    ep = m.get("endpoints", {})
    def mark(name):
        r = ep.get(name, {})
        return "OK" if r.get("ok") else "ERR"
    lat = ep.get("estado", {}).get("ms")
    lat_s = "-" if lat is None else f"{lat:.0f}ms"
    gpu = m.get("gpu") or {}
    proc = m.get("proceso") or {}
    vram = f"{gpu.get('vram_usada_mb',0):.0f}/{gpu.get('vram_total_mb',0):.0f}MB" if gpu.get("disponible") else "-"
    ram_srv = f"{proc.get('server_ram_mb',0):.0f}MB" if proc.get("disponible") else "-"
    temp = f"{gpu.get('temp_c')}C" if gpu.get("disponible") and gpu.get("temp_c") is not None else "-"
    so = (ep.get("stream_overlay", {}).get("data") or {}) if isinstance(ep.get("stream_overlay", {}).get("data"), dict) else {}
    chat = so.get("chat_estados") or {}
    chat_s = ",".join(f"{k}:{v}" for k,v in chat.items()) if chat else "-"
    modelo = (ep.get("estado_modelo", {}).get("data") or {}) if isinstance(ep.get("estado_modelo", {}).get("data"), dict) else {}
    modelo_s = "ok" if modelo.get("servidor_ok") else "no"
    return (f"[{_ts()}] api={mark('salud')}/{mark('estado')} lat={lat_s} "
            f"modelo={modelo_s} stream={mark('stream_overlay')} chat[{chat_s}] "
            f"ram_srv={ram_srv} vram={vram} temp={temp}")


def guardar_reportes(rep, out_dir: Path, prefijo: str):
    out_dir.mkdir(parents=True, exist_ok=True)
    base = f"{prefijo}_{datetime.now().astimezone().strftime('%Y%m%d_%H%M%S')}"
    json_path = out_dir / f"{base}.json"
    md_path = out_dir / f"{base}.md"
    json_path.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown(rep), encoding="utf-8")
    return md_path, json_path


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Monitor de salud de Atenea para streams largos (solo lectura).")
    p.add_argument("--duracion-min", type=float, default=180.0, help="Duración del monitoreo en minutos (default: 180 = 3h).")
    p.add_argument("--intervalo", type=float, default=15.0, help="Segundos entre muestras (default: 15).")
    p.add_argument("--host", default="127.0.0.1", help="Host de la API (default: 127.0.0.1).")
    p.add_argument("--puerto", type=int, default=8765, help="Puerto de la API (default: 8765).")
    p.add_argument("--token", default="", help="Token API (si se omite, lee ATENEA_TOKEN o el token local).")
    p.add_argument("--timeout", type=float, default=5.0, help="Timeout por request en segundos (default: 5).")
    p.add_argument("--salida", default="", help="Carpeta de salida para reportes (default: monitoring/reports).")
    p.add_argument("--prefijo", default="stream_monitor", help="Prefijo de nombre de reporte.")
    p.add_argument("--umbral-latencia-ms", type=float, default=1500.0, help="Latencia p95/instantánea considerada alta (ms).")
    p.add_argument("--umbral-ram-servidor-mb", type=float, default=2500.0, help="RAM del servidor considerada alta (MB).")
    p.add_argument("--umbral-vram-pct", type=float, default=95.0, help="VRAM considerada alta (%%).")
    p.add_argument("--umbral-temp-gpu", type=float, default=85.0, help="Temperatura GPU considerada alta (C).")
    p.add_argument("--umbral-ram-pct", type=float, default=92.0, help="RAM sistema considerada alta (%%).")
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    token = _leer_token(args.token)
    base_url = f"http://{args.host}:{int(args.puerto)}"
    duracion_s = max(10.0, float(args.duracion_min) * 60.0)
    intervalo = max(5.0, float(args.intervalo))
    timeout_s = max(1.0, float(args.timeout))
    out_dir = Path(args.salida) if str(args.salida).strip() else (Path(__file__).resolve().parents[1] / "monitoring" / "reports")

    umbrales = {
        "latencia_ms": float(args.umbral_latencia_ms),
        "server_ram_mb": float(args.umbral_ram_servidor_mb),
        "vram_pct": float(args.umbral_vram_pct),
        "gpu_temp_c": float(args.umbral_temp_gpu),
        "ram_pct": float(args.umbral_ram_pct),
    }

    meta = {
        "inicio": _ahora_iso(),
        "fin": None,
        "duracion_min": float(args.duracion_min),
        "duracion_real_s": 0.0,
        "intervalo_s": intervalo,
        "base_url": base_url,
        "token_presente": bool(token),
        "host": args.host,
        "puerto": int(args.puerto),
        "umbrales": umbrales,
        "nota": "Monitor solo-lectura (GET). No envía mensajes ni ejecuta acciones.",
    }

    print("=== Atenea stream monitor (solo lectura) ===")
    print(f"Base URL: {base_url}")
    print(f"Duración: {args.duracion_min} min | intervalo: {intervalo}s | timeout: {timeout_s}s")
    print(f"Token: {'detectado' if token else 'NO detectado (endpoints protegidos van a fallar con 401)'}")
    print(f"Salida: {out_dir}")
    print("Ctrl+C para detener antes y generar reporte igualmente.\n")

    # priming cpu_percent
    if psutil is not None:
        try:
            psutil.cpu_percent(interval=None)
        except Exception:
            pass

    muestras = []
    hallazgos_counter = Counter()
    incidentes = []
    stop = {"flag": False}

    def _handle_stop(signum, frame):
        stop["flag"] = True
    try:
        signal.signal(signal.SIGINT, _handle_stop)
        signal.signal(signal.SIGTERM, _handle_stop)
    except Exception:
        pass

    t_inicio = time.time()
    proxima = t_inicio
    n = 0
    while not stop["flag"]:
        ahora = time.time()
        if ahora - t_inicio >= duracion_s:
            break
        if ahora < proxima:
            time.sleep(min(1.0, proxima - ahora))
            continue
        n += 1
        try:
            m = recolectar_muestra(base_url, token, timeout_s)
        except Exception as e:
            incidentes.append({"ts": _ahora_iso(), "tipo": "monitor_error", "detalle": str(e)[:300]})
            proxima = time.time() + intervalo
            continue

        muestras.append(m)
        hallazgos = evaluar_muestra(m, umbrales)
        for h in hallazgos:
            hallazgos_counter[h] += 1
            # registrar incidentes "nuevos" o importantes (evitar spam)
            if h.startswith("endpoint/") or h.startswith("modelo:") or h.startswith("stream/"):
                incidentes.append({"ts": m["ts"], "tipo": "hallazgo", "detalle": h})

        print(linea_estado(m))
        if hallazgos:
            # mostrar solo los hallazgos de esta muestra (resumen corto)
            resumen = "; ".join(hallazgos[:4])
            if len(hallazgos) > 4:
                resumen += f" (+{len(hallazgos)-4})"
            print(f"  ! {resumen}")

        # guardado incremental liviano cada 20 muestras
        if n % 20 == 0:
            meta["fin"] = _ahora_iso()
            meta["duracion_real_s"] = round(time.time() - t_inicio, 1)
            rep_parcial = construir_reporte(muestras, meta, hallazgos_counter, incidentes)
            try:
                guardar_reportes(rep_parcial, out_dir, args.prefijo + "_parcial")
            except Exception:
                pass

        proxima = proxima + intervalo
        # si nos retrasamos mucho (PC suspendida), reenganchar
        if proxima < time.time() - intervalo:
            proxima = time.time() + intervalo

    meta["fin"] = _ahora_iso()
    meta["duracion_real_s"] = round(time.time() - t_inicio, 1)
    rep = construir_reporte(muestras, meta, hallazgos_counter, incidentes)
    try:
        md_path, json_path = guardar_reportes(rep, out_dir, args.prefijo)
        print("\n=== Reporte guardado ===")
        print(f"Markdown: {md_path}")
        print(f"JSON:     {json_path}")
    except Exception as e:
        print(f"\nNo se pudo guardar el reporte: {e}")
        print(json.dumps(rep.get("resumen", {}), ensure_ascii=False, indent=2))

    # resumen final corto
    res = rep.get("resumen", {})
    print("\n=== Resumen ===")
    print(f"Muestras: {res.get('muestras')} | Duración real: {res.get('duracion_real_min')} min")
    print(f"Tendencia RAM servidor: {res.get('tendencia_ram_servidor_mb_h')} MB/h | Tendencia VRAM: {res.get('tendencia_vram_mb_h')} MB/h")
    tops = res.get("hallazgos_top") or []
    if tops:
        print("Hallazgos top:")
        for nombre, cant in tops[:5]:
            print(f" - {nombre} ({cant})")
    else:
        print("Sin hallazgos.")

    # código de salida: 2 si hubo fallos de endpoint/modelo/stream, 0 si limpio
    graves = [k for k,_ in tops if k.startswith("endpoint/") or k.startswith("modelo:") or k.startswith("stream/")]
    return 2 if graves else 0


if __name__ == "__main__":
    raise SystemExit(main())
