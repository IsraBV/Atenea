"""Indice incremental y operaciones transaccionales para proyectos autorizados."""
from __future__ import annotations

import ast
import difflib
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.code_guardrails import (
    ErrorGuardrail,
    ParcheBloque,
    aplicar_parches_texto,
    compactar_error_literal,
    evaluar_guardarrailes,
    resolver_flutter,
    resolver_python,
)
from core.descubrimiento import EXTENSIONES_CODIGO
from core.permissions import RAIZ as RAIZ_ATENEA
from core.permissions import PermissionDenied, proyecto_autorizado_actual

_BASE_DATOS = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Atenea"
RUTA_INDICE = _BASE_DATOS / "project_workspace.db"
DIR_RESPALDOS = _BASE_DATOS / "project_backups"
MAX_ARCHIVOS = 40000
MAX_TAMANO_ARCHIVO = 2_000_000
MAX_TAMANO_CAMBIOS = 5_000_000
MAX_ARCHIVOS_CAMBIO = 10

_IGNORAR_DIRS = frozenset({
    ".git", ".svn", ".hg", ".venv", "venv", "env", "__pycache__",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", "node_modules",
    "site-packages", "dist", "build", "vendor", ".next", "coverage",
    ".dart_tool", ".gradle", ".kotlin",
})
_SENSIBLE = ("secret", "token", "password", "credential", "private_key", ".env")
_DECLARACIONES = re.compile(
    r"^\s*(?:export\s+)?(?:async\s+)?(?:function|class|interface|type|"
    r"enum|struct|trait|fn|func|def)\s+([A-Za-z_$][\w$]*)",
    re.MULTILINE,
)
_RUNNERS: dict[str, tuple[str, ...]] = {
    "pytest": ("python", "-m", "pytest", "-q"),
    "ruff": ("python", "-m", "ruff", "check", "."),
    "npm_test": ("npm", "test", "--", "--run"),
    "npm_lint": ("npm", "run", "lint"),
    "npm_build": ("npm", "run", "build"),
    "cargo_test": ("cargo", "test"),
    "go_test": ("go", "test", "./..."),
    "dotnet_test": ("dotnet", "test", "--nologo"),
    "flutter_analyze": ("flutter", "analyze"),
    "flutter_test": ("flutter", "test"),
    "flutter_build_apk": ("flutter", "build", "apk", "--debug"),
    "gradle_compile_kotlin": ("gradlew", ":app:compileDebugKotlin"),
}
_MIN_LINEAS_EXIGIR_PARCHE = 20
_REDACTAR = re.compile(
    r"(?i)\b(api[_-]?key|token|password|secret|authorization)\b"
    r"(\s*[:=]\s*|\s+)([^\s,;]+)"
)


def _conectar() -> sqlite3.Connection:
    RUTA_INDICE.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(RUTA_INDICE), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS project_files (
            root TEXT NOT NULL,
            relpath TEXT NOT NULL,
            size INTEGER NOT NULL,
            mtime_ns INTEGER NOT NULL,
            language TEXT NOT NULL,
            symbols TEXT NOT NULL,
            PRIMARY KEY(root, relpath)
        );
        CREATE TABLE IF NOT EXISTS project_meta (
            root TEXT PRIMARY KEY,
            updated_at TEXT NOT NULL,
            file_count INTEGER NOT NULL,
            total_bytes INTEGER NOT NULL,
            languages TEXT NOT NULL,
            runners TEXT NOT NULL,
            truncated INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS project_transactions (
            id TEXT PRIMARY KEY,
            root TEXT NOT NULL,
            status TEXT NOT NULL,
            entries TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS project_test_runs (
            id TEXT PRIMARY KEY,
            root TEXT NOT NULL,
            runner TEXT NOT NULL,
            passed INTEGER NOT NULL,
            exit_code INTEGER,
            output TEXT NOT NULL,
            created_at TEXT NOT NULL,
            duration_ms INTEGER NOT NULL DEFAULT 0
        );
        """
    )
    columnas_pruebas = {
        fila["name"] for fila in conn.execute("PRAGMA table_info(project_test_runs)")
    }
    if "duration_ms" not in columnas_pruebas:
        conn.execute(
            "ALTER TABLE project_test_runs "
            "ADD COLUMN duration_ms INTEGER NOT NULL DEFAULT 0"
        )
    try:
        RUTA_INDICE.chmod(0o600)
    except OSError:
        pass
    return conn


def _dentro_de(ruta: Path, raiz: Path) -> bool:
    try:
        ruta.resolve().relative_to(raiz.resolve())
        return True
    except (OSError, ValueError):
        return False


def resolver_raiz_solicitada(ruta: str | Path) -> Path:
    """Canonicaliza una carpeta local solicitada sin concederle acceso."""
    texto = str(ruta or "").strip()
    if not texto or texto.startswith(("\\\\", "//")):
        raise PermissionDenied("indica una ruta local absoluta del proyecto")
    candidata = Path(texto).expanduser()
    if not candidata.is_absolute() or ".." in candidata.parts:
        raise PermissionDenied("la carpeta del proyecto debe ser una ruta absoluta local")
    if candidata.is_symlink():
        raise PermissionDenied("no se autorizan enlaces simbólicos como carpeta de proyecto")
    destino = candidata.resolve()
    if not destino.exists():
        raise PermissionDenied(f"la ruta del proyecto no existe: {destino}")
    raiz = destino if destino.is_dir() else destino.parent
    if not raiz.is_dir():
        raise PermissionDenied(f"la carpeta del proyecto no existe: {raiz}")

    estado = Path(
        os.environ.get(
            "LOCALAPPDATA",
            str(Path.home() / "AppData" / "Local"),
        )
    ) / "Atenea"
    if (
        _dentro_de(raiz, RAIZ_ATENEA)
        or _dentro_de(RAIZ_ATENEA, raiz)
        or _dentro_de(raiz, estado)
        or _dentro_de(estado, raiz)
    ):
        raise PermissionDenied(
            "el código y estado de Atenea solo se modifican mediante Modo Seguro"
        )
    return raiz.resolve()


def resolver_proyecto(
    permisos: Any,
    ruta: str | Path = "",
    *,
    escritura: bool = False,
) -> Path:
    """Resuelve un proyecto bajo una de las carpetas autorizadas."""
    if permisos is None:
        raise PermissionDenied("se requieren permisos para acceder al proyecto")
    alcance_temporal = proyecto_autorizado_actual()
    autorizadas = (
        [alcance_temporal]
        if alcance_temporal is not None
        else [
            Path(permisos.validar_ruta(c)).resolve()
            for c in (getattr(permisos.config, "carpetas", []) or [])
        ]
    )
    if not autorizadas:
        raise PermissionDenied("no hay carpetas autorizadas")
    destino = (
        Path(permisos.validar_ruta(ruta, escritura=escritura)).resolve()
        if str(ruta or "").strip()
        else alcance_temporal or autorizadas[0]
    )
    raiz = destino if destino.is_dir() else destino.parent
    if not raiz.is_dir():
        raise PermissionDenied(f"la carpeta del proyecto no existe: {raiz}")
    if not any(_dentro_de(raiz, base) for base in autorizadas):
        raise PermissionDenied(f"proyecto fuera de las carpetas autorizadas: {raiz}")
    return raiz.resolve()


def _ruta_segura(root: Path, relpath: str, *, escritura: bool) -> Path:
    texto = str(relpath or "").strip()
    relativa = Path(texto)
    if (
        not texto
        or relativa.is_absolute()
        or ".." in relativa.parts
        or any(p.lower() in _IGNORAR_DIRS for p in relativa.parts)
        or any(any(s in p.lower() for s in _SENSIBLE) for p in relativa.parts)
    ):
        raise PermissionDenied(f"ruta de proyecto no permitida: {texto!r}")
    destino = (root / relativa).resolve()
    if not _dentro_de(destino, root):
        raise PermissionDenied("la ruta sale de la carpeta del proyecto")
    actual = root / relativa
    for parte in [actual, *actual.parents]:
        if parte == root.parent:
            break
        if parte.is_symlink():
            raise PermissionDenied("no se permiten enlaces simbólicos en cambios de proyecto")
        if parte == root:
            break
    if escritura and actual.exists() and not actual.is_file():
        raise PermissionDenied("el destino debe ser un archivo regular")
    return actual


def precondicion_cambio(root: str | Path, relpath: str) -> dict[str, Any]:
    """Captura si un archivo existe y su hash para invalidar una aprobación obsoleta."""
    base = Path(root).resolve()
    destino = _ruta_segura(base, relpath, escritura=True)
    if not destino.exists():
        return {"existe_esperado": False, "sha256_esperado": ""}
    if not destino.is_file() or destino.stat().st_size > MAX_TAMANO_ARCHIVO:
        raise ValueError(f"no se puede previsualizar el archivo: {relpath}")
    return {
        "existe_esperado": True,
        "sha256_esperado": hashlib.sha256(destino.read_bytes()).hexdigest(),
    }


def _es_indexable(rel: Path, ruta: Path) -> bool:
    if ruta.is_symlink() or ruta.suffix.lower() not in EXTENSIONES_CODIGO:
        return False
    if any(p.lower() in _IGNORAR_DIRS for p in rel.parts):
        return False
    if any(any(s in p.lower() for s in _SENSIBLE) for p in rel.parts):
        return False
    try:
        return ruta.stat().st_size <= MAX_TAMANO_ARCHIVO
    except OSError:
        return False


def _extraer_simbolos(ruta: Path, texto: str) -> list[str]:
    simbolos: list[str] = []
    if ruta.suffix.lower() == ".py":
        try:
            arbol = ast.parse(texto)
            for nodo in ast.walk(arbol):
                if isinstance(nodo, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    simbolos.append(nodo.name)
                elif isinstance(nodo, (ast.Import, ast.ImportFrom)):
                    simbolos.extend(
                        alias.asname or alias.name.split(".", 1)[0]
                        for alias in nodo.names
                    )
                elif isinstance(nodo, (ast.Assign, ast.AnnAssign)):
                    objetivos = nodo.targets if isinstance(nodo, ast.Assign) else [nodo.target]
                    for objetivo in objetivos:
                        if isinstance(objetivo, ast.Name):
                            simbolos.append(objetivo.id)
        except SyntaxError:
            pass
    else:
        simbolos.extend(_DECLARACIONES.findall(texto))
        simbolos.extend(
            match.group(1)
            for match in re.finditer(r"^\s*(?:const|let|var)\s+([A-Za-z_$][\w$]*)", texto, re.M)
        )
    return list(dict.fromkeys(s for s in simbolos if s))[:200]


def _detectar_runners(root: Path) -> list[str]:
    runners: list[str] = []
    pyproject = root / "pyproject.toml"
    if pyproject.is_file() or (root / "pytest.ini").is_file() or (root / "tests").is_dir():
        runners.append("pytest")
    tiene_ruff_cfg = (root / "ruff.toml").is_file() or (root / ".ruff.toml").is_file()
    if not tiene_ruff_cfg and pyproject.is_file():
        try:
            tiene_ruff_cfg = "[tool.ruff" in pyproject.read_text(encoding="utf-8", errors="replace")
        except OSError:
            tiene_ruff_cfg = False
    if tiene_ruff_cfg:
        runners.append("ruff")
    package = root / "package.json"
    if package.is_file():
        try:
            scripts = json.loads(package.read_text(encoding="utf-8")).get("scripts", {})
            if isinstance(scripts, dict):
                if scripts.get("test"):
                    runners.append("npm_test")
                if scripts.get("lint"):
                    runners.append("npm_lint")
                if scripts.get("build"):
                    runners.append("npm_build")
        except (OSError, ValueError, AttributeError):
            pass
    if (root / "Cargo.toml").is_file():
        runners.append("cargo_test")
    if (root / "go.mod").is_file():
        runners.append("go_test")
    if any(root.glob("*.sln")) or any(root.glob("*.csproj")):
        runners.append("dotnet_test")
    if (root / "pubspec.yaml").is_file():
        runners.append("flutter_analyze")
        if (root / "test").is_dir():
            runners.append("flutter_test")
        if (root / "android").is_dir():
            runners.append("flutter_build_apk")
    if (root / "android" / "gradlew.bat").is_file() or (root / "android" / "gradlew").is_file():
        runners.append("gradle_compile_kotlin")
    return runners


def _msvc_instalado() -> bool:
    if shutil.which("cl"):
        return True
    if os.name != "nt":
        return False
    vswhere = (
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Microsoft Visual Studio"
        / "Installer"
        / "vswhere.exe"
    )
    if not vswhere.is_file():
        return False
    resultado = subprocess.run(
        [
            str(vswhere),
            "-latest",
            "-products",
            "*",
            "-requires",
            "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
            "-property",
            "installationPath",
        ],
        capture_output=True,
        text=True,
        timeout=10,
        shell=False,
        check=False,
    )
    return resultado.returncode == 0 and bool(resultado.stdout.strip())


def diagnosticar_herramientas(root: str | Path) -> dict[str, Any]:
    """Compara los manifiestos del proyecto con las herramientas del sistema."""
    base = Path(root).resolve()
    if not base.is_dir():
        raise ValueError(f"no existe el directorio del proyecto: {base}")

    herramientas: list[dict[str, Any]] = []
    winget_disponible = shutil.which("winget") is not None
    extensiones: set[str] = set()
    nombres_archivo: set[str] = set()
    for actual, directorios, nombres in os.walk(base, followlinks=False):
        directorios[:] = [
            d for d in directorios
            if d.lower() not in _IGNORAR_DIRS and not (Path(actual) / d).is_symlink()
        ]
        for nombre in nombres:
            nombres_archivo.add(nombre.lower())
            extensiones.add(Path(nombre).suffix.lower())

    def comprobar(
        nombre: str,
        comando: str,
        instalador: str = "",
        alcance: str = "usuario",
        componente: str = "",
    ) -> None:
        disponible = shutil.which(comando) is not None
        if nombre == "Python":
            disponible = Path(sys.executable).is_file()
        item: dict[str, Any] = {
            "nombre": nombre,
            "comando": comando,
            "disponible": disponible,
        }
        if not disponible:
            if instalador and winget_disponible:
                item["plan_instalacion"] = {
                    "accion": "instalar_software",
                    "id_winget": instalador,
                    "alcance": alcance,
                    **({"componente": componente} if componente else {}),
                }
            else:
                item["plan_instalacion"] = {
                    "accion": "manual",
                    "motivo": (
                        "winget no está disponible"
                        if instalador
                        else "sin instalador seguro configurado"
                    ),
                }
        herramientas.append(item)

    runners_detectados = _detectar_runners(base)

    if ".py" in extensiones or {"pyproject.toml", "requirements.txt"} & nombres_archivo:
        comprobar("Python", "python")
    if "ruff" in runners_detectados:
        py_exe = Path(resolver_python(base))
        ruff_venv = py_exe.parent / ("ruff.exe" if os.name == "nt" else "ruff")
        ruff_ruta = str(ruff_venv) if ruff_venv.is_file() else (shutil.which("ruff") or "")
        item_ruff: dict[str, Any] = {
            "nombre": "Ruff",
            "comando": "ruff",
            "disponible": bool(ruff_ruta),
            "ruta": ruff_ruta,
        }
        if not ruff_ruta:
            item_ruff["plan_instalacion"] = {
                "accion": "manual",
                "motivo": "instala ruff en el entorno Python (pip install ruff)",
            }
        herramientas.append(item_ruff)
    if "cargo.toml" in nombres_archivo:
        comprobar("Rust / Cargo", "cargo", "Rustlang.Rustup")
        comprobar("Rust compiler", "rustc", "Rustlang.Rustup")
        if os.name == "nt":
            tiene_msvc = _msvc_instalado()
            herramienta_msvc: dict[str, Any] = {
                "nombre": "MSVC build tools",
                "comando": "link.exe / cl.exe",
                "disponible": tiene_msvc,
            }
            if not tiene_msvc:
                herramienta_msvc["plan_instalacion"] = (
                    {
                        "accion": "instalar_software",
                        "id_winget": "Microsoft.VisualStudio.2022.BuildTools",
                        "alcance": "sistema",
                        "componente": "vc_tools",
                    }
                    if winget_disponible
                    else {
                        "accion": "manual",
                        "motivo": "winget no está disponible",
                    }
                )
            herramientas.append(herramienta_msvc)
    if "package.json" in nombres_archivo:
        comprobar("Node.js", "node", "OpenJS.NodeJS.LTS")
        comprobar("npm", "npm", "OpenJS.NodeJS.LTS")
    if "pubspec.yaml" in nombres_archivo:
        flutter_exe = resolver_flutter()
        item_flutter: dict[str, Any] = {
            "nombre": "Flutter SDK",
            "comando": "flutter",
            "disponible": flutter_exe is not None,
            "ruta": flutter_exe or "",
        }
        if flutter_exe is None:
            item_flutter["plan_instalacion"] = {
                "accion": "manual",
                "motivo": "instala Flutter SDK y agregalo al PATH o a ~/flutter/bin",
            }
        herramientas.append(item_flutter)
    if (
        "gradle_compile_kotlin" in runners_detectados
        or "build.gradle.kts" in nombres_archivo
        or "build.gradle" in nombres_archivo
    ):
        gradlew_nombre = "gradlew.bat" if os.name == "nt" else "gradlew"
        gradlew_path = base / "android" / gradlew_nombre
        gradle_ruta = (
            str(gradlew_path)
            if gradlew_path.is_file()
            else (shutil.which("gradle") or "")
        )
        item_gradle: dict[str, Any] = {
            "nombre": "Gradle (Android)",
            "comando": gradlew_nombre,
            "disponible": bool(gradle_ruta),
            "ruta": gradle_ruta,
        }
        if not gradle_ruta:
            item_gradle["plan_instalacion"] = {
                "accion": "manual",
                "motivo": "falta android/gradlew o Gradle instalado en PATH",
            }
        herramientas.append(item_gradle)
    if "go.mod" in nombres_archivo:
        comprobar("Go", "go", "GoLang.Go", "sistema")
    if any(nombre.endswith((".sln", ".csproj")) for nombre in nombres_archivo):
        comprobar(".NET SDK", "dotnet", "Microsoft.DotNet.SDK.8")
    if "cmakelists.txt" in nombres_archivo:
        comprobar("CMake", "cmake", "CMake.CMake")
    extensiones_cpp = {".c", ".cc", ".cpp", ".cxx", ".vcxproj"}
    tiene_cpp = bool(extensiones & extensiones_cpp)
    if tiene_cpp:
        compilador = any(
            shutil.which(nombre) for nombre in ("cl", "gcc", "clang")
        ) or _msvc_instalado()
        item = {
            "nombre": "Compilador C/C++",
            "comando": "cl / gcc / clang",
            "disponible": compilador,
        }
        if not compilador:
            item["plan_instalacion"] = {
                "accion": "instalar_software",
                "id_winget": "Microsoft.VisualStudio.2022.BuildTools",
                "alcance": "sistema",
                "componente": "vc_tools",
            }
        herramientas.append(item)

    planes: list[dict[str, Any]] = []
    planes_vistos: set[tuple[str, str, str]] = set()
    for herramienta in herramientas:
        plan = herramienta.get("plan_instalacion")
        if not isinstance(plan, dict) or plan.get("accion") != "instalar_software":
            continue
        clave = (
            str(plan.get("id_winget") or ""),
            str(plan.get("alcance") or ""),
            str(plan.get("componente") or ""),
        )
        if clave not in planes_vistos:
            planes_vistos.add(clave)
            planes.append(plan)

    return {
        "requeridas": herramientas,
        "faltantes": [h["nombre"] for h in herramientas if not h["disponible"]],
        "planes_instalacion": planes,
        "winget_disponible": winget_disponible,
        "runners_pruebas": runners_detectados,
    }


def indexar_proyecto(root: str | Path, *, forzar: bool = False) -> dict[str, Any]:
    """Indexa símbolos y metadatos; solo vuelve a analizar archivos nuevos/cambiados."""
    base = Path(root).resolve()
    if not base.is_dir():
        raise ValueError(f"no existe el directorio del proyecto: {base}")
    conn = _conectar()
    inicio = time.perf_counter()
    vistos: set[str] = set()
    lenguajes: dict[str, int] = {}
    total_bytes = 0
    indexados = 0
    reutilizados = 0
    archivos_leidos: list[str] = []
    limite_alcanzado = False
    try:
        existentes = {
            fila["relpath"]: (int(fila["size"]), int(fila["mtime_ns"]))
            for fila in conn.execute(
                "SELECT relpath,size,mtime_ns FROM project_files WHERE root=?", (str(base),)
            )
        }
        with conn:
            for actual, dirs, nombres in os.walk(base, followlinks=False):
                dirs[:] = sorted(
                    [
                    d for d in dirs
                    if d.lower() not in _IGNORAR_DIRS
                    and not (Path(actual) / d).is_symlink()
                    ]
                )
                for nombre in sorted(nombres):
                    ruta = Path(actual) / nombre
                    rel = ruta.relative_to(base)
                    if not _es_indexable(rel, ruta):
                        continue
                    if len(vistos) >= MAX_ARCHIVOS:
                        limite_alcanzado = True
                        dirs.clear()
                        break
                    relativo = rel.as_posix()
                    try:
                        stat = ruta.stat()
                    except OSError:
                        continue
                    vistos.add(relativo)
                    total_bytes += stat.st_size
                    lang = ruta.suffix.lower().lstrip(".")
                    lenguajes[lang] = lenguajes.get(lang, 0) + 1
                    marca = (int(stat.st_size), int(stat.st_mtime_ns))
                    if not forzar and existentes.get(relativo) == marca:
                        reutilizados += 1
                        continue
                    try:
                        texto = ruta.read_text(encoding="utf-8", errors="replace")
                    except OSError:
                        continue
                    simbolos = _extraer_simbolos(ruta, texto)
                    conn.execute(
                        "INSERT INTO project_files(root,relpath,size,mtime_ns,language,symbols) "
                        "VALUES(?,?,?,?,?,?) ON CONFLICT(root,relpath) DO UPDATE SET "
                        "size=excluded.size,mtime_ns=excluded.mtime_ns,"
                        "language=excluded.language,symbols=excluded.symbols",
                        (str(base), relativo, *marca, lang, json.dumps(simbolos, ensure_ascii=False)),
                    )
                    indexados += 1
                    if len(archivos_leidos) < 30:
                        archivos_leidos.append(relativo)
                if limite_alcanzado:
                    break
            filas_actuales = conn.execute(
                "SELECT relpath FROM project_files WHERE root=?", (str(base),)
            ).fetchall()
            obsoletos = (
                []
                if limite_alcanzado
                else [f["relpath"] for f in filas_actuales if f["relpath"] not in vistos]
            )
            conn.executemany(
                "DELETE FROM project_files WHERE root=? AND relpath=?",
                [(str(base), rel) for rel in obsoletos],
            )
            runners = _detectar_runners(base)
            conn.execute(
                "INSERT INTO project_meta(root,updated_at,file_count,total_bytes,languages,runners,truncated) "
                "VALUES(?,?,?,?,?,?,?) ON CONFLICT(root) DO UPDATE SET "
                "updated_at=excluded.updated_at,file_count=excluded.file_count,"
                "total_bytes=excluded.total_bytes,languages=excluded.languages,"
                "runners=excluded.runners,truncated=excluded.truncated",
                (
                    str(base), datetime.now(UTC).isoformat(), len(vistos), total_bytes,
                    json.dumps(lenguajes, ensure_ascii=False),
                    json.dumps(runners), int(limite_alcanzado),
                ),
            )
        if indexados:
            from core import progreso

            detalle_archivos = ", ".join(archivos_leidos)
            omitidos = indexados - len(archivos_leidos)
            if omitidos:
                detalle_archivos += f", y {omitidos} archivo(s) más"
            progreso.registrar_actividad(
                "archivos_leidos",
                f"Indexó {indexados} archivo(s) cambiado(s)",
                recurso=str(base),
                detalle=detalle_archivos,
            )
        from skills.dev_tools import leer_guia_proyecto

        return {
            "raiz": str(base),
            "archivos": len(vistos),
            "bytes": total_bytes,
            "lenguajes": dict(sorted(lenguajes.items(), key=lambda p: (-p[1], p[0]))),
            "runners_pruebas": runners,
            "diagnostico_herramientas": diagnosticar_herramientas(base),
            "guia_proyecto": leer_guia_proyecto(base),
            "indexados_o_actualizados": indexados,
            "reutilizados": reutilizados,
            "eliminados_del_indice": len(obsoletos),
            "limite_alcanzado": limite_alcanzado,
            "duracion_ms": round((time.perf_counter() - inicio) * 1000, 1),
            "actualizado": datetime.now(UTC).isoformat(),
        }
    finally:
        conn.close()


def buscar_candidatos(root: str | Path, consulta: str, *, max_resultados: int = 100) -> list[str]:
    """Devuelve rutas cuyo nombre o símbolos indexados coinciden con la consulta."""
    base = Path(root).resolve()
    terminos = [t.lower() for t in re.split(r"[,;|\s]+", str(consulta or "")) if len(t) >= 2]
    if not terminos:
        return []
    conn = _conectar()
    try:
        filas = conn.execute(
            "SELECT relpath,symbols FROM project_files WHERE root=?", (str(base),)
        ).fetchall()
    finally:
        conn.close()
    resultados: list[tuple[int, str]] = []
    for fila in filas:
        rel = str(fila["relpath"])
        nombres = [rel.lower()]
        try:
            nombres.extend(str(s).lower() for s in json.loads(fila["symbols"]))
        except (TypeError, ValueError):
            pass
        puntuacion = sum(1 for termino in terminos if any(termino in nombre for nombre in nombres))
        if puntuacion:
            resultados.append((puntuacion, rel))
    resultados.sort(key=lambda item: (-item[0], item[1]))
    return [rel for _, rel in resultados[:max(1, min(int(max_resultados), 500))]]


def _resolver_contenido_cambio(destino: Path, relativo: str, cambio: dict[str, Any]) -> str:
    """Resuelve el texto final de un cambio, exigiendo parches unicos en archivos existentes."""
    ediciones = cambio.get("ediciones")
    if isinstance(ediciones, list) and ediciones:
        if not destino.is_file():
            raise ValueError(f"no se pueden aplicar ediciones parciales a un archivo inexistente: {relativo}")
        try:
            texto = destino.read_bytes().decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(f"el archivo no es texto UTF-8: {relativo}") from exc
        parches: list[ParcheBloque] = []
        for idx, ed in enumerate(ediciones, 1):
            if not isinstance(ed, dict):
                raise ValueError(f"edición #{idx} inválida en {relativo}")
            buscar = str(ed.get("buscar") or "")
            reemplazar = str(ed.get("reemplazar") or "")
            if not buscar:
                raise ValueError(f"edición #{idx} sin texto 'buscar' en {relativo}")
            parches.append(ParcheBloque(buscar=buscar, reemplazar=reemplazar))
        try:
            return aplicar_parches_texto(texto, parches)
        except ErrorGuardrail as exc:
            raise ValueError(f"{relativo}: {exc}") from exc

    permitir_reemplazo = bool(cambio.get("permitir_reemplazo_completo", False))
    if destino.is_file() and not permitir_reemplazo:
        try:
            actual = destino.read_bytes().decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(f"el archivo no es texto UTF-8: {relativo}") from exc
        es_pubspec = destino.name.lower() == "pubspec.yaml"
        if es_pubspec or len(actual.splitlines()) >= _MIN_LINEAS_EXIGIR_PARCHE:
            raise ValueError(
                f"reescritura completa bloqueada para archivo existente '{relativo}': "
                "usa 'ediciones' [{buscar, reemplazar}] para cambios acotados "
                "(o habilita explicitamente permitir_reemplazo_completo=True)."
            )
    return str(cambio.get("contenido") or "")


def _validar_guardarrailes_cambio(
    base: Path,
    destino: Path,
    relativo: str,
    contenido_final: str,
    cambio: dict[str, Any],
) -> None:
    """Aplica el motor comun de guardarrailes antes de previsualizar o escribir."""
    existe = destino.is_file()
    if existe:
        try:
            contenido_original = destino.read_bytes().decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(f"el archivo no es texto UTF-8: {relativo}") from exc
    else:
        contenido_original = ""

    ediciones = cambio.get("ediciones")
    permitir_reemplazo = bool(cambio.get("permitir_reemplazo_completo", False))
    if not existe:
        modo = "crear"
    elif isinstance(ediciones, list) and ediciones:
        modo = "parche"
    elif permitir_reemplazo:
        modo = "reemplazar"
    else:
        modo = "parche"

    etiquetas = [
        str(e).strip().lower()
        for e in (cambio.get("etiquetas_contrato") or ())
        if str(e).strip()
    ]
    ref = f"{base} {relativo}".lower()
    if "desklink" in ref and "desklink" not in etiquetas:
        etiquetas.append("desklink")

    max_lineas = cambio.get("max_lineas_cambiadas")
    max_ratio = cambio.get("max_ratio_cambio")
    if modo == "parche" and max_ratio is None:
        max_ratio = 0.55

    resultado = evaluar_guardarrailes(
        contenido_original=contenido_original,
        contenido_final=contenido_final,
        ruta_relativa=Path(relativo).as_posix(),
        modo=modo,
        etiquetas_contrato=etiquetas,
        prohibidos_extra=cambio.get("prohibidos") or (),
        firmas_protegidas=cambio.get("firmas_protegidas") or (),
        claves_pubspec_permitidas=cambio.get("claves_pubspec_permitidas") or (),
        max_lineas_cambiadas=int(max_lineas) if max_lineas is not None else None,
        max_ratio_cambio=float(max_ratio) if max_ratio is not None else None,
    )
    if not resultado.ok:
        detalle = "; ".join(
            f"[{h.codigo}]" + (f" L{h.linea}" if h.linea else "") + f": {h.mensaje}"
            for h in resultado.hallazgos
            if h.severidad == "error"
        )
        raise ValueError(f"cambio rechazado por guardarrailes en {relativo}: {detalle}")


def aplicar_cambios(
    root: str | Path,
    cambios: list[dict[str, Any]],
) -> dict[str, Any]:
    """Guarda respaldo externo y aplica reemplazos (completos o por parches) con rollback."""
    base = Path(root).resolve()
    if not cambios or len(cambios) > MAX_ARCHIVOS_CAMBIO:
        raise ValueError(f"se requieren entre 1 y {MAX_ARCHIVOS_CAMBIO} cambios")
    normalizados: list[tuple[str, Path, str, bool | None, str]] = []
    vistos: set[str] = set()
    bytes_total = 0
    for cambio in cambios:
        relativo = str(cambio.get("ruta_relativa") or "").strip()
        destino = _ruta_segura(base, relativo, escritura=True)
        existe_esperado = cambio.get("existe_esperado")
        sha256_esperado = str(cambio.get("sha256_esperado") or "")
        if existe_esperado is not None:
            if bool(existe_esperado) != destino.is_file():
                raise ValueError(f"el archivo cambió desde que se mostró el diff: {relativo}")
            if existe_esperado and (
                not sha256_esperado
                or hashlib.sha256(destino.read_bytes()).hexdigest() != sha256_esperado
            ):
                raise ValueError(f"el archivo cambió desde que se mostró el diff: {relativo}")
        contenido = _resolver_contenido_cambio(destino, relativo, cambio)
        _validar_guardarrailes_cambio(base, destino, relativo, contenido, cambio)
        clave = Path(relativo).as_posix().lower()
        if clave in vistos:
            raise ValueError(f"cambio duplicado para {relativo}")
        vistos.add(clave)
        if destino.exists() and destino.stat().st_size > MAX_TAMANO_ARCHIVO:
            raise ValueError(f"el archivo excede el límite permitido: {relativo}")
        bytes_total += len(contenido.encode("utf-8"))
        normalizados.append((
            Path(relativo).as_posix(),
            destino,
            contenido,
            existe_esperado,
            sha256_esperado,
        ))
    if bytes_total > MAX_TAMANO_CAMBIOS:
        raise ValueError("el conjunto de cambios excede 5 MB")

    txid = uuid.uuid4().hex
    dir_respaldo = DIR_RESPALDOS / txid
    dir_respaldo.mkdir(parents=True, exist_ok=False)
    try:
        dir_respaldo.chmod(0o700)
    except OSError:
        pass
    entradas: list[dict[str, Any]] = []
    for relativo, destino, _, _, _ in normalizados:
        existia = destino.exists()
        copia = ""
        if existia:
            try:
                anterior = destino.read_bytes()
                anterior.decode("utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                shutil.rmtree(dir_respaldo, ignore_errors=True)
                raise ValueError(f"no se pudo respaldar como texto UTF-8: {relativo}") from exc
            copia = str(dir_respaldo / Path(relativo))
            Path(copia).parent.mkdir(parents=True, exist_ok=True)
            Path(copia).write_bytes(anterior)
        entradas.append({
            "ruta_relativa": relativo,
            "existia": existia,
            "respaldo": copia,
            "sha256_aplicado": "",
        })

    conn = _conectar()
    try:
        with conn:
            conn.execute(
                "INSERT INTO project_transactions(id,root,status,entries,created_at) VALUES(?,?,?,?,?)",
                (txid, str(base), "preparando", json.dumps(entradas), datetime.now(UTC).isoformat()),
            )
        from core import progreso

        for entrada, (_, destino, contenido, _, _) in zip(entradas, normalizados):
            with progreso.Etapa(
                "Escribiendo archivo de proyecto",
                detalle=entrada["ruta_relativa"],
            ):
                destino.parent.mkdir(parents=True, exist_ok=True)
                temporal = ""
                try:
                    with tempfile.NamedTemporaryFile(
                        mode="w", encoding="utf-8", newline="", delete=False,
                        dir=str(destino.parent), prefix=f".{destino.name}.atenea-",
                    ) as tmp:
                        temporal = tmp.name
                        tmp.write(contenido)
                        tmp.flush()
                        os.fsync(tmp.fileno())
                    os.replace(temporal, destino)
                finally:
                    if temporal and os.path.exists(temporal):
                        os.unlink(temporal)
            entrada["sha256_aplicado"] = hashlib.sha256(destino.read_bytes()).hexdigest()
            with conn:
                conn.execute(
                    "UPDATE project_transactions SET entries=? WHERE id=?",
                    (json.dumps(entradas), txid),
                )
        with conn:
            conn.execute(
                "UPDATE project_transactions SET status='aplicado',entries=? WHERE id=?",
                (json.dumps(entradas), txid),
            )
        for entrada in entradas:
            creado = not bool(entrada["existia"])
            progreso.registrar_actividad(
                "archivo_creado" if creado else "archivo_editado",
                "Creó archivo de proyecto" if creado else "Editó archivo de proyecto",
                recurso=str(base / entrada["ruta_relativa"]),
            )
        return {
            "status": "aplicado",
            "transaction_id": txid,
            "raiz": str(base),
            "archivos": [e["ruta_relativa"] for e in entradas],
            "respaldo": str(dir_respaldo),
            "mensaje": f"Cambios aplicados en {len(entradas)} archivo(s); respaldo disponible para revertir.",
        }
    except Exception:
        _restaurar_transaccion(conn, txid, base, entradas, comprobar_hash=False)
        raise
    finally:
        conn.close()


def preparar_revision(
    root: str | Path, cambios: list[dict[str, Any]]
) -> tuple[str, list[dict[str, Any]]]:
    """Genera el diff y sus hashes desde la misma lectura del estado actual."""
    base = Path(root).resolve()
    if not cambios or len(cambios) > MAX_ARCHIVOS_CAMBIO:
        raise ValueError(f"se requieren entre 1 y {MAX_ARCHIVOS_CAMBIO} cambios")
    partes: list[str] = []
    precondiciones: list[dict[str, Any]] = []
    vistos: set[str] = set()
    bytes_total = 0
    diff_truncado = False
    for cambio in cambios:
        relativo = str(cambio.get("ruta_relativa") or "").strip()
        clave = Path(relativo).as_posix().lower()
        if clave in vistos:
            raise ValueError(f"cambio duplicado para {relativo}")
        vistos.add(clave)
        destino = _ruta_segura(base, relativo, escritura=True)
        nuevo_texto = _resolver_contenido_cambio(destino, relativo, cambio)
        _validar_guardarrailes_cambio(base, destino, relativo, nuevo_texto, cambio)
        bytes_total += len(nuevo_texto.encode("utf-8"))
        if bytes_total > MAX_TAMANO_CAMBIOS:
            raise ValueError("el conjunto de cambios excede 5 MB")
        existe = destino.is_file()
        contenido_anterior = destino.read_bytes() if existe else b""
        if len(contenido_anterior) > MAX_TAMANO_ARCHIVO:
            raise ValueError(f"el archivo excede el límite permitido: {relativo}")
        try:
            anterior = contenido_anterior.decode("utf-8").splitlines(keepends=True)
        except UnicodeDecodeError as exc:
            raise ValueError(f"el archivo no es texto UTF-8: {relativo}") from exc
        nuevo = nuevo_texto.splitlines(keepends=True)
        precondiciones.append({
            "existe_esperado": existe,
            "sha256_esperado": (
                hashlib.sha256(contenido_anterior).hexdigest() if existe else ""
            ),
        })
        if not diff_truncado:
            partes.extend(
                difflib.unified_diff(
                    anterior,
                    nuevo,
                    fromfile=f"a/{Path(relativo).as_posix()}",
                    tofile=f"b/{Path(relativo).as_posix()}",
                    n=2,
                )
            )
        if not diff_truncado and sum(len(p) for p in partes) > 5000:
            partes.append("\n[Diff truncado; se mostrarán solo los primeros 5 KB.]\n")
            diff_truncado = True
    return "".join(partes) or "(sin diferencias)", precondiciones


def previsualizar_cambios(root: str | Path, cambios: list[dict[str, Any]]) -> str:
    """Genera un diff acotado y valida las mismas rutas que la acción de escritura."""
    return preparar_revision(root, cambios)[0]


def _restaurar_transaccion(
    conn: sqlite3.Connection,
    txid: str,
    root: Path,
    entradas: list[dict[str, Any]],
    *,
    comprobar_hash: bool,
) -> list[str]:
    conflictos: list[str] = []
    for entrada in reversed(entradas):
        destino = _ruta_segura(root, str(entrada["ruta_relativa"]), escritura=True)
        if comprobar_hash and entrada.get("sha256_aplicado"):
            if not destino.is_file() or hashlib.sha256(destino.read_bytes()).hexdigest() != entrada["sha256_aplicado"]:
                conflictos.append(str(entrada["ruta_relativa"]))
                continue
        if entrada.get("existia"):
            respaldo = Path(str(entrada.get("respaldo") or ""))
            if not respaldo.is_file():
                conflictos.append(str(entrada["ruta_relativa"]))
                continue
            destino.parent.mkdir(parents=True, exist_ok=True)
            os.replace(respaldo, destino)
        elif destino.exists():
            destino.unlink()
    with conn:
        conn.execute(
            "UPDATE project_transactions SET status=? WHERE id=?",
            ("conflicto" if conflictos else "revertido", txid),
        )
    return conflictos


def revertir_cambios(root: str | Path, transaction_id: str) -> dict[str, Any]:
    base = Path(root).resolve()
    conn = _conectar()
    try:
        fila = conn.execute(
            "SELECT root,status,entries FROM project_transactions WHERE id=?",
            (str(transaction_id),),
        ).fetchone()
        if fila is None or str(fila["root"]) != str(base):
            raise ValueError("no existe esa transacción para el proyecto")
        if fila["status"] != "aplicado":
            raise ValueError(f"la transacción no se puede revertir (estado: {fila['status']})")
        entradas = json.loads(fila["entries"])
        conflictos = _restaurar_transaccion(
            conn, str(transaction_id), base, entradas, comprobar_hash=True
        )
        from core import progreso

        conflictos_set = set(conflictos)
        for entrada in entradas:
            if entrada["ruta_relativa"] not in conflictos_set:
                progreso.registrar_actividad(
                    "archivo_revertido",
                    "Revirtió cambio del proyecto",
                    recurso=str(base / entrada["ruta_relativa"]),
                )
        return {
            "status": "conflicto" if conflictos else "revertido",
            "archivos_en_conflicto": conflictos,
            "transaction_id": str(transaction_id),
            "mensaje": (
                "No sobreescribí archivos editados desde la transacción: "
                + ", ".join(conflictos)
                if conflictos else "Se restauraron los respaldos del proyecto."
            ),
        }
    finally:
        conn.close()


def ejecutar_pruebas(
    root: str | Path,
    runner: str,
    *,
    timeout: int = 600,
) -> dict[str, Any]:
    """Ejecuta solo runners reconocidos, sin shell, y registra el resultado observado."""
    base = Path(root).resolve()
    if runner not in _RUNNERS:
        raise ValueError("runner de pruebas no permitido")
    disponibles = _detectar_runners(base)
    if runner not in disponibles:
        raise ValueError(f"el proyecto no declara el runner {runner}")
    comando = list(_RUNNERS[runner])
    cwd_ejecucion = base
    if runner in {"pytest", "ruff"}:
        comando[0] = resolver_python(base)
    elif runner in {"flutter_analyze", "flutter_test", "flutter_build_apk"}:
        flutter_exe = resolver_flutter()
        if not flutter_exe:
            raise ValueError("no se encontró el ejecutable 'flutter' en PATH ni en rutas locales")
        comando[0] = flutter_exe
    elif runner == "gradle_compile_kotlin":
        gradlew = base / "android" / ("gradlew.bat" if os.name == "nt" else "gradlew")
        if not gradlew.is_file():
            raise ValueError("no se encontró android/gradlew para compilar Kotlin")
        comando[0] = str(gradlew)
        cwd_ejecucion = base / "android"
    inicio = datetime.now(UTC).isoformat()
    inicio_monotono = time.perf_counter()
    try:
        proc = subprocess.run(
            comando,
            cwd=str(cwd_ejecucion),
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=max(1, min(int(timeout), 600)),
            shell=False,
            check=False,
        )
        codigo = proc.returncode
        salida = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
    except subprocess.TimeoutExpired as exc:
        codigo = -1
        salida = (
            (exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else str(exc.stdout or ""))
            + "\nSe agotó el tiempo máximo de ejecución."
        )
    except OSError as exc:
        codigo = -2
        salida = f"No se pudo iniciar {runner}: {exc}"
    duracion_ms = round((time.perf_counter() - inicio_monotono) * 1000, 1)
    salida = _REDACTAR.sub(r"\1\2[REDACTADO]", salida)[-12000:]
    run_id = uuid.uuid4().hex
    pasado = codigo == 0
    conn = _conectar()
    try:
        with conn:
            conn.execute(
                "INSERT INTO project_test_runs("
                "id,root,runner,passed,exit_code,output,created_at,duration_ms"
                ") VALUES(?,?,?,?,?,?,?,?)",
                (
                    run_id, str(base), runner, int(pasado), codigo, salida,
                    inicio, duracion_ms,
                ),
            )
    finally:
        conn.close()
    from core import progreso

    comando_visible = progreso.redactar_detalle(subprocess.list2cmdline(comando))
    progreso.registrar_actividad(
        "pruebas",
        f"Ejecutó pruebas ({runner})",
        recurso=str(base),
        detalle=(
            f"$ {comando_visible}\ncódigo de salida: {codigo}\n"
            f"duración: {duracion_ms} ms"
        ),
        estado="listo" if pasado else "error",
    )
    return {
        "status": "ok" if pasado else "fallo",
        "run_id": run_id,
        "runner": runner,
        "comando": comando,
        "codigo_salida": codigo,
        "duracion_ms": duracion_ms,
        "salida": salida,
        "error_compacto": "" if pasado else compactar_error_literal(salida),
        "mensaje": "Las pruebas terminaron correctamente." if pasado else "Las pruebas fallaron; revisa la salida antes de decidir si revertir.",
    }


def prueba_exitosa(run_id: str, root: str | Path) -> bool:
    conn = _conectar()
    try:
        fila = conn.execute(
            "SELECT passed,root FROM project_test_runs WHERE id=?", (str(run_id),)
        ).fetchone()
        return bool(fila and fila["passed"] and fila["root"] == str(Path(root).resolve()))
    finally:
        conn.close()
