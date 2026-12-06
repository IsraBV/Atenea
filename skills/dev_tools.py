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
                        lineas_arch = texto.splitlines()
                        for num, lin in enumerate(lineas_arch, 1):
                            ll = lin.lower()
                            if any(t in ll for t in terminos):
                                frag = " | ".join(
                                    x.strip() for x in lineas_arch[num - 1 : num + 2] if x.strip()
                                )[:180]
                                hits.append(f"L{num}: {frag}")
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


def actualizar_plan(parametros: Any, permisos: Any = None) -> dict[str, Any]:
    """Publica y actualiza un checklist vivo de pasos en el bus de progreso del chat (N0)."""
    from core import progreso

    pasos_raw = _get(parametros, "pasos", []) or []
    iconos = {
        "pendiente": "⏳",
        "en_curso": "🔄",
        "listo": "✅",
        "error": "❌",
        "omitido": "⏭️",
    }
    normalizados: list[dict[str, str]] = []
    lineas: list[str] = []
    for p in pasos_raw[:12]:
        titulo = str(_get(p, "titulo", "") or "").strip()
        estado = str(_get(p, "estado", "pendiente") or "pendiente").strip().lower()
        if estado not in iconos:
            estado = "pendiente"
        if not titulo:
            continue
        normalizados.append({"titulo": titulo, "estado": estado})
        lineas.append(f"{iconos[estado]} {titulo}")
        progreso.emitir("plan_paso", titulo, estado=estado)

    resumen = "Plan actualizado:\n" + "\n".join(lineas) if lineas else "Plan vacío."
    progreso.emitir("plan", resumen, estado="en_curso", pasos=normalizados)
    return {
        "status": "ok",
        "pasos": normalizados,
        "mensaje": resumen,
    }


def git_operar(parametros: Any, permisos: Any) -> dict[str, Any]:
    """Operaciones Git estructuradas con confirmación (N2): commit, crear_rama, cambiar_rama, stash, stash_pop.

    Nunca ejecuta shell arbitrario ni force-push ni reset --hard.
    """
    from core import progreso

    carpeta = permisos.validar_ruta(str(_get(parametros, "carpeta", "") or ""), escritura=True)
    _bloquear_codigo(carpeta, accion="modificar git en")
    if not carpeta.is_dir():
        return {"status": "error", "error": f"No existe la carpeta: {carpeta}"}

    git_bin = shutil.which("git")
    if git_bin is None:
        return {"status": "error", "error": "git no está instalado en el sistema."}

    accion = str(_get(parametros, "accion", "") or "").strip().lower()
    mensaje = str(_get(parametros, "mensaje", "") or "").strip()
    rama = str(_get(parametros, "rama", "") or "").strip()
    archivos = list(_get(parametros, "archivos", []) or [])

    def _correr_git(args: list[str], timeout: int = 20) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [git_bin, *args],
            cwd=str(carpeta),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )

    with progreso.Etapa(f"Git {accion}", detalle=str(carpeta.name or carpeta)):
        if accion == "commit":
            if not mensaje:
                return {"status": "error", "error": "Se requiere un mensaje de commit."}
            if archivos:
                rutas_limpias: list[str] = []
                for a in archivos[:40]:
                    s = str(a).strip()
                    if not s or ".." in Path(s).parts or Path(s).is_absolute():
                        return {"status": "error", "error": f"Ruta inválida para git add: {s}"}
                    rutas_limpias.append(s)
                add_proc = _correr_git(["add", "--", *rutas_limpias])
            else:
                add_proc = _correr_git(["add", "-u"])
            if add_proc.returncode != 0:
                err = _recortar((add_proc.stderr or add_proc.stdout or "").strip())
                return {"status": "error", "error": f"git add falló: {err}"}
            proc = _correr_git(["commit", "-m", mensaje])
        elif accion == "crear_rama":
            if not rama or not re.fullmatch(r"[A-Za-z0-9._/-]{1,80}", rama):
                return {"status": "error", "error": "Nombre de rama inválido."}
            proc = _correr_git(["checkout", "-b", rama])
        elif accion == "cambiar_rama":
            if not rama or not re.fullmatch(r"[A-Za-z0-9._/-]{1,80}", rama):
                return {"status": "error", "error": "Nombre de rama inválido."}
            proc = _correr_git(["checkout", rama])
        elif accion == "stash":
            args_st = ["stash", "push"]
            if mensaje:
                args_st.extend(["-m", mensaje])
            proc = _correr_git(args_st)
        elif accion == "stash_pop":
            proc = _correr_git(["stash", "pop"])
        else:
            return {"status": "error", "error": f"Acción git no permitida: {accion}"}

    salida = _recortar(((proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")).strip())
    ok = proc.returncode == 0
    progreso.registrar_actividad(
        "git_operacion",
        f"git {accion} ({'ok' if ok else 'error'})",
        recurso=str(carpeta),
    )
    return {
        "status": "ok" if ok else "error",
        "accion": accion,
        "exit_code": proc.returncode,
        "salida": salida,
        "mensaje": salida or f"git {accion} completado.",
    }


def delegar_subtarea(parametros: Any, permisos: Any) -> dict[str, Any]:
    """Ejecuta un subagente aislado de solo lectura (sin contaminar el contexto principal).

    Si se proporciona ``carpeta``, realiza una exploración focalizada y, si hay LLM
    local disponible, sintetiza un dictamen compacto (<2,500 chars) en una ventana limpia.
    Nunca modifica archivos ni ejecuta comandos N2/N3.
    """
    from core import progreso

    objetivo = str(_get(parametros, "objetivo", "") or "").strip()
    carpeta_str = str(_get(parametros, "carpeta", "") or "").strip()
    max_archivos = max(1, min(12, int(_get(parametros, "max_archivos", 8) or 8)))

    if not objetivo:
        return {"status": "error", "error": "Se requiere un objetivo claro para la subtarea."}

    evidencia = ""
    if carpeta_str:
        exp = explorar_repositorio(
            {"carpeta": carpeta_str, "objetivo": objetivo, "max_archivos": max_archivos},
            permisos,
        )
        if exp.get("status") != "ok":
            return exp
        evidencia = str(exp.get("resumen") or "")

    with progreso.Etapa("Subagente aislado", detalle=objetivo[:80]):
        resumen_llm = ""
        try:
            from brain.conversacion.llm_local import ClienteLLMLocal, config_desde_entorno

            cfg = config_desde_entorno()
            if cfg.habilitado:
                cliente = ClienteLLMLocal(cfg)
                mensajes_sub = [
                    {
                        "role": "system",
                        "content": (
                            "Eres un subagente de análisis técnico en ventana aislada. "
                            "Responde SOLO con un dictamen compacto, preciso y accionable "
                            "(máximo 12 líneas) basado en la evidencia entregada. Sin relleno."
                        ),
                    },
                    {
                        "role": "user",
                        "content": f"Objetivo: {objetivo}\n\nEvidencia recopilada:\n{evidencia[:6000]}",
                    },
                ]
                res_sub = cliente.responder_agente(
                    mensajes_sub, temperatura=0.15, presence_penalty=0.0, max_tokens=900
                )
                resumen_llm = str(res_sub.get("content") or "").strip()[:2500]
        except Exception:
            resumen_llm = ""

    dictamen = resumen_llm or evidencia[:2500] or f"Subtarea '{objetivo}' revisada sin hallazgos adicionales."
    progreso.registrar_actividad("subagente", f"Dictamen generado ({len(dictamen)} chars)")
    return {
        "status": "ok",
        "objetivo": objetivo,
        "usado_llm": bool(resumen_llm),
        "dictamen": dictamen,
        "mensaje": dictamen,
    }


def _localizar_vscode() -> str | None:
    """Encuentra el ejecutable CLI de VS Code en PATH o rutas estándar de Windows."""
    import os

    for nombre in ("code.cmd", "code", "code.exe"):
        encontrado = shutil.which(nombre)
        if encontrado:
            return encontrado
    candidatos = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code" / "bin" / "code.cmd",
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Microsoft VS Code" / "bin" / "code.cmd",
    ]
    for cand in candidatos:
        if cand.is_file():
            return str(cand)
    return None


def abrir_en_vscode(parametros: Any, permisos: Any) -> dict[str, Any]:
    """Abre un archivo (en una línea/columna exacta) o carpeta en VS Code usando `code -g`."""
    from core import progreso

    ruta_raw = str(_get(parametros, "ruta", "") or "").strip()
    linea = _get(parametros, "linea", None)
    columna = _get(parametros, "columna", None)

    ruta = permisos.validar_ruta(ruta_raw)
    if not ruta.exists():
        return {"status": "error", "error": f"No existe la ruta: {ruta}", "mensaje": f"No existe la ruta: {ruta}"}

    vscode_bin = _localizar_vscode()
    if vscode_bin is None:
        return {
            "status": "error",
            "error": "No se encontró VS Code (`code`) en el PATH ni en las rutas estándar.",
            "mensaje": "No encontré VS Code instalado (`code`).",
        }

    objetivo = str(ruta)
    if ruta.is_file() and linea is not None and int(linea) >= 1:
        objetivo = f"{objetivo}:{int(linea)}"
        if columna is not None and int(columna) >= 1:
            objetivo = f"{objetivo}:{int(columna)}"
        cmd = [vscode_bin, "--reuse-window", "-g", objetivo]
    else:
        cmd = [vscode_bin, "--reuse-window", objetivo]

    with progreso.Etapa("Abriendo en VS Code", detalle=ruta.name):
        try:
            subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
            )
        except OSError as exc:
            return {"status": "error", "error": str(exc), "mensaje": f"No se pudo abrir VS Code: {exc}"}

    progreso.registrar_actividad("vscode", f"Abrió {ruta.name} en VS Code", recurso=objetivo)
    return {
        "status": "ok",
        "ruta": str(ruta),
        "objetivo": objetivo,
        "mensaje": f"Abierto en VS Code: {objetivo}",
    }
