"""Herramientas de ingeniería de solo lectura (N1): Git, linters/typecheckers y explorador aislado.

Todas las funciones validan la carpeta con ``Permisos.validar_ruta``, no usan
``shell=True``, no modifican archivos y devuelven salidas acotadas y limpias.
"""
from __future__ import annotations

import re
import shutil
import subprocess  # nosec B404
import sys
from pathlib import Path
from typing import Any

from skills.files import _IGNORAR_BUSQUEDA, _bloquear_codigo

_LIMITE_SALIDA = 12_000


def _recortar(texto: str, limite: int = _LIMITE_SALIDA) -> str:
    limpio = (texto or "").strip()
    if len(limpio) <= limite:
        return limpio
    mitad = limite // 2
    return f"{limpio[:mitad]}\n...[salida recortada]...\n{limpio[-mitad:]}"


def _get(params: Any, key: str, default: Any = None) -> Any:
    if isinstance(params, dict):
        return params.get(key, default)
    return getattr(params, key, default)


def git_inspeccionar(parametros: Any, permisos: Any) -> dict[str, Any]:
    """Inspecciona el estado de Git en solo lectura: status, diff, log o branches."""
    from core import progreso

    carpeta = permisos.validar_ruta(str(_get(parametros, "carpeta", "") or ""))
    _bloquear_codigo(carpeta, accion="inspeccionar git en")
    if not carpeta.is_dir():
        return {"status": "error", "error": f"No existe la carpeta: {carpeta}"}

    git_bin = shutil.which("git")
    if git_bin is None:
        return {"status": "error", "error": "git no está instalado en el sistema."}

    accion = str(_get(parametros, "accion", "status") or "status").strip().lower()
    archivo = str(_get(parametros, "archivo", "") or "").strip()
    limite = max(1, min(50, int(_get(parametros, "limite", 15) or 15)))

    if archivo and (".." in Path(archivo).parts or Path(archivo).is_absolute()):
        return {"status": "error", "error": "archivo debe ser una ruta relativa dentro del repo."}

    if accion == "status":
        cmd = [git_bin, "status", "--short", "--branch"]
    elif accion == "diff":
        cmd = [git_bin, "diff", "--stat" if not archivo else "--unified=3"]
        if archivo:
            cmd.extend(["--", archivo])
    elif accion == "diff_completo":
        cmd = [git_bin, "diff", "--unified=3"]
        if archivo:
            cmd.extend(["--", archivo])
    elif accion == "log":
        cmd = [git_bin, "log", f"-n{limite}", "--oneline", "--decorate"]
        if archivo:
            cmd.extend(["--", archivo])
    elif accion == "branches":
        cmd = [git_bin, "branch", "-vv"]
    else:
        return {"status": "error", "error": f"acción git no soportada: {accion}"}

    with progreso.Etapa(f"Git {accion}", detalle=str(carpeta.name or carpeta)):
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(carpeta),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                stdin=subprocess.DEVNULL,
                timeout=15,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return {"status": "error", "error": f"git {accion} superó el tiempo de espera."}

    salida = _recortar((proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else ""))
    ok = proc.returncode == 0
    progreso.registrar_actividad(
        "git_inspeccion",
        f"git {accion} ({'ok' if ok else 'error'})",
        recurso=str(carpeta),
    )
    return {
        "status": "ok" if ok else "error",
        "accion": accion,
        "exit_code": proc.returncode,
        "salida": salida or "(sin cambios ni salida)",
        "mensaje": salida or "(sin cambios ni salida)",
    }


def _elegir_herramienta_verificacion(carpeta: Path, solicitada: str) -> tuple[str, list[str]] | None:
    """Resuelve el binario de solo lectura más apropiado para el proyecto."""
    sol = solicitada.strip().lower()

    def _candidato(nombre: str) -> tuple[str, list[str]] | None:
        if nombre == "ruff":
            exe = shutil.which("ruff")
            if exe:
                return ("ruff", [exe, "check", "."])
            # Fallback al ruff del venv actual si existe
            venv_ruff = Path(sys.executable).parent / ("ruff.exe" if sys.platform == "win32" else "ruff")
            if venv_ruff.is_file():
                return ("ruff", [str(venv_ruff), "check", "."])
        elif nombre == "mypy":
            exe = shutil.which("mypy")
            if exe:
                return ("mypy", [exe, "."])
            venv_mypy = Path(sys.executable).parent / ("mypy.exe" if sys.platform == "win32" else "mypy")
            if venv_mypy.is_file():
                return ("mypy", [str(venv_mypy), "."])
        elif nombre == "pyright":
            exe = shutil.which("pyright")
            if exe:
                return ("pyright", [exe])
        elif nombre == "tsc":
            exe = shutil.which("tsc")
            if exe and (carpeta / "tsconfig.json").is_file():
                return ("tsc", [exe, "--noEmit"])
        elif nombre == "eslint":
            exe = shutil.which("eslint")
            if exe:
                return ("eslint", [exe, "."])
        elif nombre == "cargo_check":
            exe = shutil.which("cargo")
            if exe and (carpeta / "Cargo.toml").is_file():
                return ("cargo_check", [exe, "check", "--quiet"])
        elif nombre == "py_compile":
            return ("py_compile", [sys.executable, "-m", "compileall", "-q", "."])
        return None

    if sol != "auto":
        return _candidato(sol)

    # Detección automática según archivos del proyecto
    orden: list[str] = []
    if (carpeta / "Cargo.toml").is_file():
        orden.append("cargo_check")
    if (carpeta / "tsconfig.json").is_file():
        orden.append("tsc")
    if (carpeta / "package.json").is_file():
        orden.append("eslint")
    if any((carpeta / f).is_file() for f in ("pyproject.toml", "requirements.txt", "setup.py")) or any(carpeta.glob("*.py")):
        orden.extend(["ruff", "mypy", "py_compile"])

    for cand in orden:
        res = _candidato(cand)
        if res is not None:
            return res
    return _candidato("py_compile")


def verificar_codigo_proyecto(parametros: Any, permisos: Any) -> dict[str, Any]:
    """Ejecuta un linter o typechecker de solo lectura (ruff, mypy, pyright, tsc, eslint, cargo check, py_compile)."""
    from core import progreso

    carpeta = permisos.validar_ruta(str(_get(parametros, "carpeta", "") or ""))
    _bloquear_codigo(carpeta, accion="verificar código en")
    if not carpeta.is_dir():
        return {"status": "error", "error": f"No existe la carpeta: {carpeta}"}

    solicitada = str(_get(parametros, "herramienta", "auto") or "auto")
    elegida = _elegir_herramienta_verificacion(carpeta, solicitada)
    if elegida is None:
        return {
            "status": "error",
            "error": f"No se encontró la herramienta '{solicitada}' instalada para verificar {carpeta}.",
        }
    nombre_tool, cmd = elegida

    with progreso.Etapa(f"Verificando código ({nombre_tool})", detalle=str(carpeta.name or carpeta)):
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(carpeta),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                stdin=subprocess.DEVNULL,
                timeout=60,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return {"status": "error", "herramienta": nombre_tool, "error": f"{nombre_tool} superó 60s."}

    combinada = _recortar(
        ((proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")).strip()
    )
    ok = proc.returncode == 0
    progreso.registrar_actividad(
        "verificacion_codigo",
        f"{nombre_tool}: {'sin errores' if ok else 'hallazgos'}",
        recurso=str(carpeta),
    )
    return {
        "status": "ok" if ok else "con_errores",
        "herramienta": nombre_tool,
        "exit_code": proc.returncode,
        "sin_errores": ok,
        "salida": combinada or f"{nombre_tool}: sin errores detectados.",
        "mensaje": combinada or f"{nombre_tool}: sin errores detectados.",
    }


_GUIAS_PROYECTO = ("ATENEA.md", "AGENTS.md", "CLAUDE.md", "README.md")


def leer_guia_proyecto(carpeta: Path, max_chars: int = 2500) -> dict[str, str]:
    """Lee ATENEA.md / AGENTS.md / CLAUDE.md / README.md si existe en la raíz del proyecto."""
    for nombre in _GUIAS_PROYECTO:
        cand = carpeta / nombre
        if cand.is_file():
            try:
                texto = cand.read_text(encoding="utf-8", errors="replace").strip()
                if texto:
                    return {
                        "archivo": nombre,
                        "resumen": texto[:max_chars],
                    }
            except OSError:
                continue
    return {}


def explorar_repositorio(parametros: Any, permisos: Any) -> dict[str, Any]:
    """Explorador aislado de solo lectura: devuelve mapa compacto, guía y fragmentos relevantes sin inflar el contexto."""
    from core import progreso

    carpeta = permisos.validar_ruta(str(_get(parametros, "carpeta", "") or ""))
    _bloquear_codigo(carpeta, accion="explorar repositorio en")
    if not carpeta.is_dir():
        return {"status": "error", "error": f"No existe la carpeta: {carpeta}"}

    objetivo = str(_get(parametros, "objetivo", "") or "").strip()
    max_archivos = max(1, min(15, int(_get(parametros, "max_archivos", 8) or 8)))

    with progreso.Etapa("Explorando repositorio", detalle=str(carpeta.name or carpeta)):
        guia = leer_guia_proyecto(carpeta, max_chars=1800)

        # Extraer términos significativos del objetivo
        palabras = [
            p.lower()
            for p in re.findall(r"[A-Za-z0-9_.-]{3,}", objetivo)
            if p.lower() not in {"para", "como", "donde", "esta", "este", "con", "los", "las", "del", "que", "por"}
        ]
        terminos = list(dict.fromkeys(palabras))[:8]

        archivos_repo: list[Path] = []
        extensiones: dict[str, int] = {}
        for ruta in carpeta.rglob("*"):
            try:
                rel = ruta.relative_to(carpeta)
                if any(p in _IGNORAR_BUSQUEDA for p in rel.parts):
                    continue
                if ruta.is_file():
                    archivos_repo.append(ruta)
                    ext = ruta.suffix.lower() or "(sin_ext)"
                    extensiones[ext] = extensiones.get(ext, 0) + 1
                    if len(archivos_repo) >= 2000:
                        break
            except OSError:
                continue

        # Puntuar archivos por nombre y coincidencias de contenido
        puntuados: list[tuple[int, str, list[str]]] = []
        for ruta in archivos_repo:
            rel_str = ruta.relative_to(carpeta).as_posix()
            score = sum(3 for t in terminos if t in rel_str.lower())
            hits: list[str] = []
            if terminos and ruta.stat().st_size <= 250_000 and ruta.suffix.lower() in {
                ".py", ".ts", ".tsx", ".js", ".jsx", ".rs", ".go", ".cs", ".cpp", ".c", ".h",
                ".java", ".toml", ".json", ".yaml", ".yml", ".md", ".sql", ".html", ".css",
            }:
                try:
                    texto = ruta.read_text(encoding="utf-8", errors="ignore")
                    low = texto.lower()
                    for t in terminos:
                        if t in low:
                            score += 2
                    if score > 0:
                        for num, lin in enumerate(texto.splitlines(), 1):
                            ll = lin.lower()
                            if any(t in ll for t in terminos):
                                hits.append(f"L{num}: {lin.strip()[:120]}")
                                if len(hits) >= 3:
                                    break
                except OSError:
                    pass
            if score > 0:
                puntuados.append((score, rel_str, hits))

        puntuados.sort(key=lambda x: (-x[0], x[1]))
        top_archivos = [
            {"ruta": rel, "score": sc, "coincidencias": hts}
            for sc, rel, hts in puntuados[:max_archivos]
        ]

        top_exts = sorted(extensiones.items(), key=lambda x: -x[1])[:8]
        lineas_resumen = [
            f"Repositorio: {carpeta.name} ({len(archivos_repo)} archivos escaneados)",
            "Extensiones principales: " + ", ".join(f"{e}({n})" for e, n in top_exts),
        ]
        if guia:
            lineas_resumen.append(f"Guía detectada ({guia['archivo']}):\n{guia['resumen'][:900]}")
        if top_archivos:
            lineas_resumen.append("Archivos más relevantes:")
            for item in top_archivos:
                lineas_resumen.append(f"- {item['ruta']}")
                for h in item["coincidencias"]:
                    lineas_resumen.append(f"    {h}")
        else:
            muestra = [r.relative_to(carpeta).as_posix() for r in archivos_repo[:20]]
            lineas_resumen.append("Estructura inicial: " + ", ".join(muestra))

        digest = "\n".join(lineas_resumen)[:3500]
        progreso.registrar_actividad(
            "exploracion_repo",
            f"Exploró {len(archivos_repo)} archivos; {len(top_archivos)} relevantes",
            recurso=str(carpeta),
        )
        return {
            "status": "ok",
            "raiz": str(carpeta),
            "total_archivos": len(archivos_repo),
            "guia_proyecto": guia,
            "archivos_relevantes": top_archivos,
            "resumen": digest,
            "mensaje": digest,
        }
