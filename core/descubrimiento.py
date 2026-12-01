"""Descubrimiento de código por evidencia, sin que nadie diga la ruta.

Es SOLO LECTURA. Lo usa tanto la autorreparación (dentro de Atenea) como la
exploración de proyectos del usuario (dentro de carpetas autorizadas). El
ranking prefiere literales de código reales (widgets, asignaciones, llamadas)
por encima de comentarios o docstrings, que suelen contener el mismo nombre.
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
import re
from typing import Any

EXTENSIONES_CODIGO = frozenset({
    ".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".go", ".rs",
    ".cpp", ".cc", ".c", ".h", ".hpp", ".cs", ".rb", ".php",
    ".html", ".css", ".json", ".toml", ".yaml", ".yml", ".md",
})

_IGNORAR_DIRS = frozenset({
    ".git", ".svn", ".hg", ".venv", "venv", "env", "__pycache__",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", "node_modules",
    "site-packages", "dist", "build", "checkpoints", "vendor",
})

_NOMBRES_SENSIBLES = (
    ".env", "token", "secret", "password", "credential", "private_key",
)

_MARCADORES_CODIGO = (
    "qlabel(", "tk.label(", "qlineedit(", "text=", "label=", "settext(",
    "settooltip(", "textfield(", "println(", "console.log(", "print(",
    "def ", "class ",
)


def puntaje_coincidencia(linea: str, termino: str, rel: str) -> int:
    """Puntúa una línea: código visible > texto suelto > comentario."""
    bajo = linea.lower()
    antes = bajo.split(termino.lower(), 1)[0]
    comentario = (
        "#" in antes
        or antes.strip().startswith(('"""', "'''", "*", "//"))
    )
    puntaje = -4 if comentario else 1
    if f'"{termino}"' in linea or f"'{termino}'" in linea:
        puntaje += 4
    if any(marca in bajo for marca in _MARCADORES_CODIGO):
        puntaje += 3
    if re.match(r"\s*(?:self\.)?[A-Za-z_]\w*\s*=", linea):
        puntaje += 2
    if termino.lower() in rel.lower():
        puntaje += 2
    return puntaje


def _es_seguro(rel: Path) -> bool:
    for parte in rel.parts:
        baja = parte.lower()
        if baja in _IGNORAR_DIRS:
            return False
        if any(marca in baja for marca in _NOMBRES_SENSIBLES):
            return False
    return True


def buscar(
    consulta: str,
    *,
    raiz: str | Path,
    extensiones: frozenset[str] | set[str] = EXTENSIONES_CODIGO,
    max_resultados: int = 20,
    validar: Callable[[Path], bool] | None = None,
    rutas_candidatas: list[str] | None = None,
) -> dict[str, Any]:
    """Busca términos (separados por ``,``, ``;`` o ``|``) bajo ``raiz``."""
    texto = str(consulta or "").strip()
    if not texto:
        raise ValueError("La búsqueda necesita al menos un término.")
    terminos = [t.strip() for t in re.split(r"[,;|]", texto) if t.strip()]
    if not terminos or any(len(t) > 200 for t in terminos):
        raise ValueError("Términos de búsqueda inválidos.")
    base = Path(raiz).resolve()
    if not base.is_dir():
        raise ValueError(f"La carpeta no existe o no es un directorio: {base}")
    limite = max(1, min(int(max_resultados or 20), 100))
    extensiones = {e.lower() for e in extensiones}

    por_archivo: dict[str, dict[str, Any]] = {}
    total = 0
    rutas: list[Path] = []
    if rutas_candidatas:
        for relativa in rutas_candidatas:
            candidato = Path(relativa)
            if candidato.is_absolute() or ".." in candidato.parts:
                continue
            ruta = (base / candidato).resolve()
            if ruta.is_relative_to(base) and ruta.is_file():
                rutas.append(ruta)
    else:
        for extension in sorted(extensiones):
            rutas.extend(base.rglob(f"*{extension}"))

    for ruta in sorted(set(rutas)):
        rel = ruta.relative_to(base)
        if not _es_seguro(rel):
            continue
        if validar is not None:
            try:
                if not validar(ruta):
                    continue
            except Exception:
                continue
        try:
            if ruta.is_symlink() or ruta.stat().st_size > 2_000_000:
                continue
            lineas = ruta.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue

        relativa = rel.as_posix()
        datos: dict[str, Any] = {
            "ruta_relativa": relativa,
            "coincidencias": [],
            "coincidencias_codigo": 0,
            "puntaje": 0,
            "mejor_linea": 0,
            "fragmento": "",
        }
        mejor = -10_000
        for numero, linea in enumerate(lineas, 1):
            aplicables = [t for t in terminos if t.lower() in linea.lower()]
            if not aplicables:
                continue
            total += 1
            datos["coincidencias"].append(numero)
            puntos = max(puntaje_coincidencia(linea, t, relativa) for t in aplicables)
            datos["puntaje"] += puntos
            if puntos >= 5:
                datos["coincidencias_codigo"] += 1
            if puntos > mejor:
                mejor = puntos
                datos["mejor_linea"] = numero
                datos["fragmento"] = linea.strip()[:300]
        if datos["coincidencias"]:
            datos["coincidencias"] = datos["coincidencias"][:50]
            por_archivo[relativa] = datos

    archivos = sorted(
        por_archivo.values(),
        key=lambda d: (-int(d["coincidencias_codigo"]), -int(d["puntaje"]), d["ruta_relativa"]),
    )[:limite]
    return {
        "consulta": texto,
        "terminos": terminos,
        "raiz": str(base),
        "total_coincidencias": total,
        "archivos": archivos,
        "rutas_sugeridas": [d["ruta_relativa"] for d in archivos],
        "mensaje": (
            f"{total} coincidencia(s) en {len(archivos)} archivo(s) bajo {base}."
            if archivos
            else f"No se encontró ninguno de los términos bajo {base}."
        ),
    }
