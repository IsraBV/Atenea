"""Mapa de componentes de Atenea generado desde el propio código.

No es una lista escrita a mano: se deriva del AST y de los literales de cada
archivo `.py`, junto con las palabras de su ruta. Se regenera después de cada
autorreparación exitosa (al igual que ``config/integridad.json``) y se inyecta
en el prompt del agente para que sepa dónde buscar sin que el usuario tenga que
decirle archivos ni rutas.
"""
from __future__ import annotations

import ast
from datetime import UTC, datetime
import json
from pathlib import Path
import re
from typing import Any

RAIZ = Path(__file__).resolve().parent.parent
MAPA_POR_DEFECTO = RAIZ / "config" / "mapa_app.json"

_IGNORAR = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "node_modules",
    "checkpoints",
    "tests",
    "test",
    "docs",
}
_GENERICAS = {
    "app", "core", "brain", "skills", "api", "memory", "config", "src", "py",
    "ui", "voz", "utils", "main", "init", "module", "archivo", "codigo",
}


def _palabras_de(ruta_relativa: str, simbolos: list[str]) -> list[str]:
    crudas: list[str] = []
    crudas.extend(re.split(r"[_\-./]", ruta_relativa.lower()))
    for simbolo in simbolos:
        crudas.extend(re.findall(r"[a-z]+", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", simbolo).lower()))
    vistas: list[str] = []
    for palabra in crudas:
        if len(palabra) < 4 or palabra in _GENERICAS or palabra in vistas:
            continue
        vistas.append(palabra)
    return vistas[:16]


def _describir(ruta_relativa: str, simbolos: list[str]) -> str:
    carpeta = "/".join(ruta_relativa.split("/")[:-1]) or "raíz"
    return f"{carpeta}: {', '.join(simbolos[:3]) or 'módulo'}"


def generar_mapa(
    base: str | Path = RAIZ,
    destino: str | Path | None = MAPA_POR_DEFECTO,
    *,
    guardar: bool = True,
) -> dict[str, Any]:
    """Analiza el árbol de código y devuelve (y opcionalmente guarda) el mapa."""
    raiz = Path(base).resolve()
    componentes: list[dict[str, Any]] = []
    for ruta in sorted(raiz.rglob("*.py")):
        relativa = ruta.relative_to(raiz)
        if any(parte in _IGNORAR for parte in relativa.parts) or ruta.is_symlink():
            continue
        try:
            arbol = ast.parse(ruta.read_text(encoding="utf-8", errors="replace"))
        except (OSError, SyntaxError, ValueError):
            continue
        simbolos: list[str] = []
        literales: list[str] = []
        for nodo in arbol.body:
            if isinstance(nodo, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                if len(simbolos) < 12:
                    simbolos.append(nodo.name)
            for hijo in ast.walk(nodo):
                if not isinstance(hijo, ast.Constant) or not isinstance(hijo.value, str):
                    continue
                valor = hijo.value.strip()
                if 3 <= len(valor) <= 60 and valor not in literales and len(literales) < 12:
                    literales.append(valor)
        rel = relativa.as_posix()
        componentes.append({
            "ruta": rel,
            "simbolos": simbolos,
            "literales": literales,
            "palabras": _palabras_de(rel, simbolos),
            "descripcion": _describir(rel, simbolos),
        })

    indice: dict[str, list[str]] = {}
    for componente in componentes:
        for palabra in dict.fromkeys(componente["palabras"] + componente["simbolos"]):
            indicadas = indice.setdefault(palabra.lower(), [])
            if componente["ruta"] not in indicadas and len(indicadas) < 6:
                indicadas.append(componente["ruta"])

    mapa: dict[str, Any] = {
        "version": 1,
        "generado": datetime.now(UTC).isoformat(),
        "total_archivos": len(componentes),
        "componentes": componentes,
        "indice": dict(sorted(indice.items())),
    }
    if guardar and destino is not None:
        ruta_destino = Path(destino)
        ruta_destino.parent.mkdir(parents=True, exist_ok=True)
        ruta_destino.write_text(
            json.dumps(mapa, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    return mapa


def cargar_mapa(destino: str | Path = MAPA_POR_DEFECTO) -> dict[str, Any] | None:
    """Lee el mapa guardado; devuelve None si no existe o está corrupto."""
    try:
        datos = json.loads(Path(destino).read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return None
    if not isinstance(datos, dict) or not isinstance(datos.get("indice"), dict):
        return None
    return datos


def obtener_mapa(
    base: str | Path = RAIZ,
    destino: str | Path = MAPA_POR_DEFECTO,
) -> dict[str, Any]:
    """Usa el mapa guardado o lo calcula en memoria sin escribir nada."""
    guardado = cargar_mapa(destino)
    return guardado if guardado is not None else generar_mapa(base, destino, guardar=False)


def resumen_mapa_app_texto(
    *,
    base: str | Path = RAIZ,
    destino: str | Path = MAPA_POR_DEFECTO,
    max_items: int = 12,
) -> str:
    """Resumen compacto para el prompt: palabra clave => archivos candidatos."""
    indice = obtener_mapa(base, destino).get("indice", {})
    candidatos = [
        (palabra, rutas)
        for palabra, rutas in indice.items()
        if len(palabra) >= 4 and rutas
    ]
    # Primero palabras específicas (1-3 archivos), que son las que desambiguan.
    candidatos.sort(key=lambda par: (0 if 1 <= len(par[1]) <= 3 else 1, par[0]))
    lineas = [
        f"{palabra} => {', '.join(rutas[:2])}"
        for palabra, rutas in candidatos[:max(1, max_items)]
    ]
    return "MAPA DE COMPONENTES (palabra => dónde buscar): " + ("; ".join(lineas) or "sin datos")
