"""Aprendizaje local a partir del uso real (opt-in, sin auto-modificar c?digo).

Lee la bit?cora local (redactada) y genera un resumen DETERMINISTA de patrones
relevantes: qu? usa m?s el usuario, d?nde hubo fricci?n, y qu? conviene recordar.
Guarda el reporte fuera del repo.

Dise?o anti-saturaci?n / anti-olvido:
- No modifica c?digo, skills, configuraci?n ni memoria autom?ticamente.
- Solo observa y resume (read-only sobre el comportamiento); no reemplaza habilidades.
- Limita volumen (m?x. registros/d?as/ejemplos) y prioriza lo m?s relevante:
  fricciones (errores/no_entendido/rechazos) + acciones frecuentes + temas repetidos.
- Diversifica ejemplos para no sobreajustar a un solo caso.
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from core.permissions import PermissionDenied, Permisos
from memory.bitacora import ruta_bitacora

_MAX_REGS = 400          # tope duro para no saturar
_MAX_EJEMPLOS = 8
_MAX_TEXTO_EJEMPLO = 140
_STOPWORDS = {
    "para","por","con","que","una","unos","unas","del","los","las","como","pero","esto","esta",
    "este","eso","muy","mas","hay","tiene","hacer","puedes","puedo","quiero","dame","abre","pon",
    "hola","atenea","porfa","favor","otra","otro","tambien","solo","cuando","donde","cual","cuales",
    "desde","hasta","todo","toda","nada","algo","aqui","alla","ser","soy","eres","estan","estoy",
    "the","and","you","for","sin","sobre","entre","porque","tus","mis","les","nos","una","uno",
    "fue","sea","tengo","tienes","tiene","quieres","quiero","haz","hazme","dime","diga","dice",
}
_FRICCIONES = {"error", "rechazada", "denegada", "no_entendido", "sin_confirmacion", "detenida"}


def _ruta_reportes() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
    return base / "Atenea" / "aprendizaje"


def _parse_dt(valor: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(valor or "").replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt
    except Exception:
        return None


def _cargar_registros(dias: int) -> list[dict[str, Any]]:
    ruta = ruta_bitacora()
    if not ruta.is_file():
        return []
    corte = datetime.now(UTC) - timedelta(days=max(1, dias))
    regs: list[dict[str, Any]] = []
    # Leer l?neas y quedarse con las m?s recientes (la bit?cora es append-only).
    try:
        lineas = ruta.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception:
        return []
    for linea in lineas[-2000:]:  # cap de lectura
        linea = linea.strip()
        if not linea:
            continue
        try:
            dato = json.loads(linea)
        except Exception:
            continue
        if not isinstance(dato, dict):
            continue
        dt = _parse_dt(str(dato.get("t") or ""))
        if dt is not None and dt < corte:
            continue
        dato["_dt"] = dt
        regs.append(dato)
    # m?s recientes primero, y cap total
    regs.sort(key=lambda r: r.get("_dt") or datetime.min.replace(tzinfo=UTC), reverse=True)
    return regs[:_MAX_REGS]


def _palabras_clave(textos: list[str], limite: int = 10) -> list[tuple[str, int]]:
    c: Counter[str] = Counter()
    for t in textos:
        for w in re.findall(r"[A-Za-z??????????????0-9_#\+\-]{3,}", str(t or "").lower()):
            if w in _STOPWORDS or w.isdigit():
                continue
            c[w] += 1
    # filtra ruido de una sola aparici?n cuando hay suficiente se?al
    items = c.most_common(limite * 2)
    if len(items) > limite:
        items = [(k, v) for k, v in items if v >= 2] or items
    return items[:limite]


def _relevancia(reg: dict[str, Any], frec_accion: Counter[str]) -> int:
    """Puntaje simple: prioriza fricciones y patrones repetidos, no volumen bruto."""
    score = 0
    decision = str(reg.get("decision") or "")
    accion = str(reg.get("accion") or "")
    if decision in _FRICCIONES:
        score += 5
    if decision == "aceptada":
        score += 1
    # acciones repetidas = h?bito real del usuario
    score += min(3, max(0, frec_accion.get(accion, 0) - 1))
    # se?ales de intenci?n ?til
    texto = str(reg.get("texto") or "").lower()
    if any(k in texto for k in ("no funcion", "error", "fall", "no pude", "otra vez")):
        score += 2
    return score


def _ejemplos_diversos(regs: list[dict[str, Any]], limite: int) -> list[str]:
    vistos: set[str] = set()
    por_accion: Counter[str] = Counter()
    ejemplos: list[str] = []
    for r in regs:
        accion = str(r.get("accion") or "")
        # diversificar: no m?s de 2 ejemplos por acci?n
        if por_accion[accion] >= 2:
            continue
        t = " ".join(str(r.get("texto") or "").split()).strip()
        if not t:
            continue
        clave = t.lower()
        if clave in vistos:
            continue
        vistos.add(clave)
        por_accion[accion] += 1
        if len(t) > _MAX_TEXTO_EJEMPLO:
            t = t[: _MAX_TEXTO_EJEMPLO - 3] + "..."
        ejemplos.append(f"- [{r.get('decision','')}] {accion}: {t}")
        if len(ejemplos) >= limite:
            break
    return ejemplos


def generar_resumen_aprendizaje(parametros: Any, permisos: Permisos) -> dict[str, Any]:
    """Resume patrones de uso recientes de la bit?cora local (opt-in, acotado)."""
    if not permisos.config.bitacora_habilitada:
        raise PermissionDenied(
            "el aprendizaje por uso est? desactivado (activa [aprendizaje].bitacora_habilitada y la bit?cora en config)"
        )

    dias = max(1, min(30, int(getattr(parametros, "dias", 1) or 1)))
    guardar = bool(getattr(parametros, "guardar", True))
    max_ejemplos = max(3, min(12, int(getattr(parametros, "max_ejemplos", _MAX_EJEMPLOS) or _MAX_EJEMPLOS)))

    regs = _cargar_registros(dias)
    if not regs:
        return {
            "status": "ok",
            "mensaje": (
                f"No encontr? registros de bit?cora en los ?ltimos {dias} d?a(s). "
                "Aseg?rate de que la bit?cora est? habilitada y de haber usado Atenea."
            ),
            "total": 0,
            "dias": dias,
        }

    acciones = Counter(str(r.get("accion") or "") for r in regs)
    decisiones = Counter(str(r.get("decision") or "") for r in regs)
    textos = [str(r.get("texto") or "") for r in regs if str(r.get("texto") or "").strip()]
    keywords = _palabras_clave(textos, limite=8)

    # seleccionar lo m?s relevante (fricciones + h?bitos), no todo
    regs_ranked = sorted(regs, key=lambda r: (_relevancia(r, acciones), r.get("_dt") or datetime.min.replace(tzinfo=UTC)), reverse=True)
    relevantes = regs_ranked[: max(20, max_ejemplos * 3)]
    ejemplos = _ejemplos_diversos(relevantes, max_ejemplos)

    fallos = [(k, v) for k, v in decisiones.most_common() if k in _FRICCIONES]
    top_acciones = acciones.most_common(6)
    ahora = datetime.now().astimezone()

    resumen = {
        "generado_en": ahora.isoformat(timespec="seconds"),
        "dias": dias,
        "total_interacciones": len(regs),
        "muestra_analizada": len(regs),
        "acciones_mas_usadas": top_acciones,
        "decisiones": decisiones.most_common(),
        "temas_frecuentes": keywords,
        "fricciones": fallos,
        "ejemplos_relevantes_redactados": ejemplos,
        "nota_privacidad": "Resumen local desde bit?cora redactada; no se envi? a internet.",
        "nota_seguridad": "Solo observa y resume. No modifica c?digo, skills, config ni memoria autom?ticamente.",
    }

    ruta_guardada = None
    if guardar:
        dir_out = _ruta_reportes()
        dir_out.mkdir(parents=True, exist_ok=True)
        stamp = ahora.strftime("%Y%m%d_%H%M%S")
        ruta = dir_out / f"resumen_uso_{stamp}.json"
        ruta.write_text(json.dumps(resumen, ensure_ascii=False, indent=2), encoding="utf-8")
        md = dir_out / f"resumen_uso_{stamp}.md"
        lineas = [
            f"# Resumen de uso de Atenea ({dias} d?a/s)",
            f"Generado: {ahora.strftime('%Y-%m-%d %H:%M:%S')}",
            "",
            f"- Interacciones analizadas: {len(regs)} (cap { _MAX_REGS })",
            f"- Decisiones: {', '.join(f'{k}={v}' for k,v in decisiones.most_common()) or 'n/a'}",
            "",
            "## Qu? usas m?s (h?bitos)",
            *([f"- {k}: {v}" for k, v in top_acciones] or ["- (sin datos)"]),
            "",
            "## Temas frecuentes",
            *([f"- {k}: {v}" for k, v in keywords] or ["- (sin datos)"]),
            "",
            "## Fricciones a mejorar (prioridad)",
            *([f"- {k}: {v}" for k, v in fallos] or ["- Ninguna detectada."]),
            "",
            "## Ejemplos relevantes (redactados, diversos)",
            *(ejemplos or ["- (sin ejemplos)"]),
            "",
            "> Resumen local determinista y acotado. Solo observa; no modifica c?digo, skills ni configuraci?n.",
        ]
        md.write_text("\n".join(lineas), encoding="utf-8")
        ruta_guardada = str(md)

    top_acc = ", ".join(f"{k} ({v})" for k, v in top_acciones[:5]) or "sin datos"
    top_temas = ", ".join(k for k, _ in keywords[:6]) or "sin datos"
    fric = ", ".join(f"{k} ({v})" for k, v in fallos) or "ninguna"
    msg = (
        f"Aprend? de tu uso (?ltimos {dias} d?a/s, analic? {len(regs)} interacciones, priorizando lo m?s relevante). "
        f"H?bitos: {top_acc}. Temas: {top_temas}. Fricciones: {fric}. "
        "No cambi? c?digo ni configuraci?n (solo observ? y resum?)."
    )
    if ruta_guardada:
        msg += f" Reporte: {ruta_guardada}"

    return {
        "status": "ok",
        "mensaje": msg,
        "resumen": resumen,
        "archivo": ruta_guardada,
    }
