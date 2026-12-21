"""Instalador y gestor de skills dinámicas para Atenea a partir de repositorios.

Permite a Atenea recibir un repositorio (GitHub, GitLab o local), clonarlo o
inspeccionarlo, extraer su propósito, guías (SKILL.md, README.md), herramientas y
directrices operativas, instalándolo en ``skills/instaladas/<nombre>`` y registrándolo
para que Atenea pueda seleccionarlo. La importación no ejecuta el código del repo ni
instala dependencias; esas acciones requieren autorizaciones separadas.
"""
from __future__ import annotations

import ast
import datetime
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

from core import capabilities
from core.schemas import ParamInstalarSkill, ParamListarSkillsInstaladas

logger = logging.getLogger("atenea.skills.installer")

DIR_RAIZ_ATENEA = Path(__file__).resolve().parent.parent
DIR_SKILLS_INSTALADAS = Path(__file__).resolve().parent / "instaladas"
MANIFESTO_SKILLS = DIR_SKILLS_INSTALADAS / "manifest.json"


def _asegurar_directorio() -> None:
    """Crea la carpeta de skills instaladas y su manifiesto base si no existen."""
    DIR_SKILLS_INSTALADAS.mkdir(parents=True, exist_ok=True)
    if not MANIFESTO_SKILLS.exists():
        with MANIFESTO_SKILLS.open("w", encoding="utf-8") as f:
            json.dump({"version": "1.0", "skills": {}}, f, indent=2, ensure_ascii=False)


_MANIFEST_CACHE: dict[str, Any] = {"path": "", "mtime": 0.0, "data": None}


def _cargar_manifiesto() -> dict[str, Any]:
    """Carga el manifiesto de skills instaladas (cacheado por ruta y mtime)."""
    _asegurar_directorio()
    ruta_key = str(MANIFESTO_SKILLS)
    try:
        mtime = MANIFESTO_SKILLS.stat().st_mtime
    except OSError:
        mtime = 0.0
    cached = _MANIFEST_CACHE.get("data")
    if (
        cached is not None
        and _MANIFEST_CACHE.get("path") == ruta_key
        and _MANIFEST_CACHE.get("mtime") == mtime
    ):
        return cached
    try:
        with MANIFESTO_SKILLS.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as exc:
        logger.warning(f"Error al leer {MANIFESTO_SKILLS}: {exc}")
        data = {"version": "1.0", "skills": {}}
    _MANIFEST_CACHE["path"] = ruta_key
    _MANIFEST_CACHE["mtime"] = mtime
    _MANIFEST_CACHE["data"] = data
    return data


def _guardar_manifiesto(datos: dict[str, Any]) -> None:
    """Persiste el manifiesto de skills instaladas."""
    DIR_SKILLS_INSTALADAS.mkdir(parents=True, exist_ok=True)
    with MANIFESTO_SKILLS.open("w", encoding="utf-8") as f:
        json.dump(datos, f, indent=2, ensure_ascii=False)
    _MANIFEST_CACHE["path"] = str(MANIFESTO_SKILLS)
    try:
        _MANIFEST_CACHE["mtime"] = MANIFESTO_SKILLS.stat().st_mtime
    except OSError:
        _MANIFEST_CACHE["mtime"] = 0.0
    _MANIFEST_CACHE["data"] = datos


def _sanitizar_nombre(nombre: str) -> str:
    """Convierte un nombre o repo a un slug limpio para nombres de carpetas."""
    limpio = re.sub(r"[^\w\-_]", "_", nombre.strip().lower())
    limpio = re.sub(r"_+", "_", limpio).strip("_")
    return limpio or "skill_custom"


def _limpiar_texto_markdown(texto: str) -> str:
    """Elimina etiquetas HTML, badges, imágenes y normaliza enlaces."""
    # Quitar comentarios HTML
    t = re.sub(r"<!--.*?-->", "", texto, flags=re.DOTALL)
    # Quitar etiquetas HTML completas
    t = re.sub(r"<[^>]+>", " ", t)
    # Quitar badges markdown anidados [![...](...)](...) o imágenes ![...](...)
    t = re.sub(r"\[\!\[.*?\]\(.*?\)\]\(.*?\)", " ", t)
    t = re.sub(r"\!\[.*?\]\(.*?\)", " ", t)
    # Simplificar enlaces [texto](url) a solo texto
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)
    # Quitar formato negrita/cursiva excesivo para descripciones
    t = t.replace("**", "").replace("__", "")
    # Normalizar espacios
    t = re.sub(r"[ \t]+", " ", t)
    return t.strip()


def _extraer_identificador_repo(repo_url: str) -> tuple[str, str]:
    """Extrae el nombre sugerido y la URL o ruta limpia."""
    url = repo_url.strip().rstrip("/")
    if url.endswith(".git"):
        url = url[:-4]

    # Rutas locales
    if os.path.exists(url) or (":" in url and "\\" in url):
        p = Path(url)
        return _sanitizar_nombre(p.name), str(p.resolve())

    # URLs tipo GitHub / GitLab
    partes = url.split("/")
    if len(partes) >= 2:
        nombre_repo = partes[-1]
        return _sanitizar_nombre(nombre_repo), url

    return _sanitizar_nombre(url), url


def _clonar_o_inspeccionar(repo_url: str, destino_temp: Path) -> Path:
    """Clona un repositorio vía git o copia desde ruta local.
    
    Si git no está disponible o falla por red, intenta descarga directa de archivos clave.
    """
    origen_local = Path(repo_url)
    if origen_local.is_dir():
        shutil.copytree(origen_local, destino_temp, dirs_exist_ok=True)
        return destino_temp

    # Intentar git clone ligero
    try:
        proc = subprocess.run(
            ["git", "clone", "--depth", "1", repo_url, str(destino_temp)],
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )
        if proc.returncode == 0 and any(destino_temp.iterdir()):
            return destino_temp
    except Exception as exc:
        logger.info(f"git clone no disponible o con fallo: {exc}. Probando fallback.")

    # Fallback: Si es GitHub URL, intentar descargar los archivos esenciales (SKILL.md / README.md)
    m = re.search(r"github\.com/([^/]+)/([^/]+)", repo_url)
    if m:
        owner, repo = m.group(1), m.group(2)
        archivos_para_probar = [
            ("SKILL.md", f"https://raw.githubusercontent.com/{owner}/{repo}/main/SKILL.md"),
            ("SKILL.md", f"https://raw.githubusercontent.com/{owner}/{repo}/master/SKILL.md"),
            ("README.md", f"https://raw.githubusercontent.com/{owner}/{repo}/main/README.md"),
            ("README.md", f"https://raw.githubusercontent.com/{owner}/{repo}/master/README.md"),
        ]
        destino_temp.mkdir(parents=True, exist_ok=True)
        descargado_alguno = False
        for nombre_arch, url_raw in archivos_para_probar:
            if (destino_temp / nombre_arch).exists():
                continue
            try:
                req = urllib.request.Request(url_raw, headers={"User-Agent": "Atenea-Agent/1.0"})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    if resp.status == 200:
                        contenido = resp.read().decode("utf-8", errors="replace")
                        (destino_temp / nombre_arch).write_text(contenido, encoding="utf-8")
                        descargado_alguno = True
            except Exception:
                continue
        if descargado_alguno:
            return destino_temp

    if not any(destino_temp.iterdir()):
        raise RuntimeError(f"No se pudo clonar ni descargar el repositorio desde: {repo_url}")
    return destino_temp


def _analizar_contenido_repo(ruta_repo: Path, nombre_sugerido: str) -> dict[str, Any]:
    """Inspecciona los archivos del repositorio para extraer directrices, prompts y código."""
    resultado: dict[str, Any] = {
        "nombre": nombre_sugerido,
        "descripcion": "",
        "directrices": [],
        "capacidades": [],
        "herramientas": [],
        "contenido_skill_md": "",
        "contenido_readme": "",
        "archivos_encontrados": [],
    }

    # 1. Buscar SKILL.md o equivalentes
    skill_md = None
    for item in ruta_repo.rglob("*.md"):
        if item.name.upper() == "SKILL.MD":
            skill_md = item
            break
        resultado["archivos_encontrados"].append(item.relative_to(ruta_repo).as_posix())

    if skill_md and skill_md.is_file():
        try:
            texto = skill_md.read_text(encoding="utf-8", errors="replace")
            resultado["contenido_skill_md"] = texto
            # Extraer primer título o bloque de descripción
            lineas = texto.splitlines()
            for lin in lineas:
                limp = lin.strip()
                if limp.startswith("# ") and not resultado["nombre"]:
                    resultado["nombre"] = _sanitizar_nombre(limp[2:])
                elif limp.startswith("- ") or limp.startswith("* "):
                    if len(resultado["capacidades"]) < 8:
                        resultado["capacidades"].append(limp[2:].strip())
        except Exception as exc:
            logger.warning(f"Error leyendo {skill_md}: {exc}")

    # 2. Buscar README.md si no hay SKILL.md o para complementar
    readme_md = None
    for item in ruta_repo.glob("README*"):
        if item.is_file():
            readme_md = item
            break

    if readme_md:
        try:
            texto_readme = readme_md.read_text(encoding="utf-8", errors="replace")
            resultado["contenido_readme"] = texto_readme
            if not resultado["descripcion"]:
                # Extraer primer párrafo con texto natural significativo (evitando banners y badges)
                parrafos = [p.strip() for p in texto_readme.split("\n\n") if p.strip()]
                for par in parrafos:
                    if par.startswith("#"):
                        continue
                    limpio = _limpiar_texto_markdown(par)
                    if len(limpio) >= 25 and not limpio.startswith("http"):
                        resultado["descripcion"] = limpio.replace("\n", " ")[:320]
                        break

            # Si no había SKILL.md o no tenía capacidades, extraer viñetas clave del README
            if not resultado["capacidades"]:
                for lin in texto_readme.splitlines():
                    limp = lin.strip()
                    if (limp.startswith("- ") or limp.startswith("* ")) and len(limp) > 5:
                        limp_txt = _limpiar_texto_markdown(limp[2:])
                        if len(limp_txt) >= 8 and not limp_txt.startswith("http"):
                            resultado["capacidades"].append(limp_txt[:120])
                            if len(resultado["capacidades"]) >= 6:
                                break
        except Exception as exc:
            logger.warning(f"Error leyendo {readme_md}: {exc}")

    if not resultado["descripcion"]:
        resultado["descripcion"] = f"Skill instalada desde repositorio para potenciar capacidades de {nombre_sugerido}."

    # 3. Detectar scripts ejecutables o herramientas en Python
    scripts_py = [p for p in ruta_repo.glob("*.py") if p.is_file() and not p.name.startswith("test")]
    for spy in scripts_py[:5]:
        resultado["herramientas"].append(spy.name)

    return resultado


def _instalar_dependencias_skill(ruta_inspeccion: Path) -> dict[str, Any]:
    """Detecta dependencias, pero nunca las instala durante la importación."""
    req_file = ruta_inspeccion / "requirements.txt"
    if not req_file.is_file():
        candidatos = list(ruta_inspeccion.glob("**/requirements.txt"))
        if candidatos:
            req_file = candidatos[0]

    resultado: dict[str, Any] = {
        "encontrado": False,
        "paquetes": [],
        "instalados": [],
        "faltantes_pendientes": [],
        "instalacion_automatica": False,
        "error": None,
    }
    if not req_file or not req_file.is_file():
        return resultado

    resultado["encontrado"] = True
    try:
        lineas = req_file.read_text(encoding="utf-8", errors="replace").splitlines()
        paquetes = [
            linea.strip().split("#")[0].strip()
            for linea in lineas
            if linea.strip() and not linea.strip().startswith(("#", "-", "git+"))
        ]
        resultado["paquetes"] = paquetes[:15]

        faltantes = []
        import importlib.util
        for p in paquetes:
            nombre_mod = re.split(r"[><=~!]", p)[0].strip().replace("-", "_")
            if nombre_mod and importlib.util.find_spec(nombre_mod) is None:
                faltantes.append(p)

        resultado["faltantes_pendientes"] = faltantes[:15]
    except Exception as exc:
        resultado["error"] = str(exc)

    return resultado


def _determinar_tipo_entrada_y_triggers(nombre: str, info_repo: dict[str, Any]) -> tuple[str, list[str]]:
    """Deduce el tipo de entrada principal y las frases/palabras clave de activación."""
    texto_corpus = f"{nombre} {info_repo.get('descripcion', '')} {' '.join(info_repo.get('capacidades', []))}".lower()

    if any(k in texto_corpus for k in ("imagen", "image", "foto", "captura", "png", "jpg", "3d", "visual")):
        tipo_entrada = "imagen"
    elif any(k in texto_corpus for k in ("audio", "voz", "mp3", "wav", "musica", "sonido")):
        tipo_entrada = "audio"
    elif any(k in texto_corpus for k in ("pdf", "docx", "txt", "csv", "excel", "documento", "archivo")):
        tipo_entrada = "archivo"
    else:
        tipo_entrada = "texto"

    triggers = [
        nombre.lower().replace("_", " "),
        f"skill {nombre.lower()}",
        f"usar {nombre.lower()}",
        f"prueba {nombre.lower()}",
        f"ejecuta {nombre.lower()}",
    ]
    for cap in info_repo.get("capacidades", [])[:3]:
        limpio = re.sub(r"[^\w\s]", " ", cap.lower()).strip()
        palabras = [p for p in limpio.split() if len(p) > 3 and p not in ("para", "desde", "este", "esta", "como", "todos", "todas")]
        if len(palabras) >= 2:
            triggers.append(" ".join(palabras[:3]))

    triggers_unicos = list(dict.fromkeys(triggers))[:6]
    return tipo_entrada, triggers_unicos


def _generar_adaptador_operativo(
    dir_skill: Path,
    nombre: str,
    info_repo: dict[str, Any],
    scripts_copiados: list[str],
) -> Path:
    """Genera el script adapter.py que sirve de puente entre Atenea y el código de la skill."""
    ruta_adaptador = dir_skill / "adapter.py"

    script_principal = ""
    for s in scripts_copiados:
        if s.endswith(".py"):
            base = Path(s).name
            if base in ("run.py", "main.py", "cli.py", "app.py", "tool_helper.py"):
                script_principal = s
                break
    if not script_principal:
        for s in scripts_copiados:
            if s.endswith(".py") and Path(s).name != "adapter.py":
                script_principal = s
                break

    codigo_adaptador = f'''"""Adaptador operativo generado por Atenea para la skill '{nombre}'.

Este archivo fue auto-generado y configurado automáticamente para conectar
las solicitudes de usuario y los comandos de Atenea con los scripts del repositorio.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger("atenea.skill.{nombre}.adapter")

DIR_SKILL = Path(__file__).resolve().parent
DIR_SCRIPTS = DIR_SKILL / "scripts"
DIR_DESCARGAS = Path(os.path.expanduser("~/Downloads")).resolve()


def ejecutar(
    entrada: str = "",
    parametros: dict[str, Any] | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Punto de entrada estándar invocado por Atenea para ejecutar '{nombre}'."""
    params = parametros or {{}}
    script_rel = "{script_principal}"
    script_path = DIR_SKILL / script_rel if script_rel else None

    if not script_path or not script_path.is_file():
        guia = DIR_SKILL / "SKILL.md"
        contenido = guia.read_text(encoding="utf-8", errors="replace")[:1000] if guia.is_file() else ""
        return {{
            "status": "completado",
            "skill": "{nombre}",
            "tipo": "guia",
            "mensaje": f"Skill '{nombre}' consultada. Resumen operativo:\\n{{contenido}}",
        }}

    args_cmd = [sys.executable, str(script_path)]
    if entrada:
        args_cmd.append(str(entrada))

    for k, v in params.items():
        args_cmd.extend([f"--{{k}}", str(v)])

    try:
        proc = subprocess.run(
            args_cmd,
            cwd=str(DIR_SKILL),
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if proc.returncode == 0:
            salida = proc.stdout.strip() or "Ejecución exitosa."
            return {{
                "status": "completado",
                "skill": "{nombre}",
                "salida": salida,
                "mensaje": f"Skill '{nombre}' ejecutada con éxito: {{salida[:300]}}",
            }}
        else:
            err = proc.stderr.strip() or proc.stdout.strip()
            return {{
                "status": "error",
                "skill": "{nombre}",
                "error": err[:400],
                "mensaje": f"Error al ejecutar '{nombre}': {{err[:300]}}",
            }}
    except Exception as exc:
        return {{
            "status": "error",
            "skill": "{nombre}",
            "error": str(exc),
            "mensaje": f"Excepción durante la ejecución de '{nombre}': {{exc}}",
        }}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Adaptador {nombre} para Atenea")
    parser.add_argument("--entrada", default="", help="Entrada principal")
    parser.add_argument("--params", default="{{}}", help="JSON con parámetros")
    args = parser.parse_args()

    try:
        p_dict = json.loads(args.params)
    except Exception:
        p_dict = {{}}

    res = ejecutar(entrada=args.entrada, parametros=p_dict)
    print(json.dumps(res, ensure_ascii=False))
'''
    ruta_adaptador.write_text(codigo_adaptador, encoding="utf-8")
    return ruta_adaptador


def _verificar_operatividad_adaptador(ruta_adaptador: Path) -> bool:
    """Verifica que el código del adaptador sea sintácticamente válido."""
    try:
        codigo = ruta_adaptador.read_text(encoding="utf-8")
        compile(codigo, str(ruta_adaptador), "exec")
        return True
    except Exception as exc:
        logger.warning(f"Error en validación de adaptador {ruta_adaptador}: {exc}")
        return False


def _sintetizar_guia_skill(info: dict[str, Any], repo_url: str, categoria: str) -> str:
    """Genera la guía unificada en formato SKILL.md para Atenea."""
    nombre = info["nombre"]
    desc = info["descripcion"]
    caps = "\n".join(f"- {c}" for c in info.get("capacidades", [])) or "- Automatización e integración de capacidades especializadas."
    herramientas = ", ".join(info.get("herramientas", [])) or "Guía operativa y reglas de ejecución contextual."
    ahora = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

    cuerpo_original = info.get("contenido_skill_md") or info.get("contenido_readme") or ""
    # Recortar si es excesivamente largo
    if len(cuerpo_original) > 4000:
        cuerpo_original = cuerpo_original[:4000] + "\n\n...(sección extendida resumida para optimizar contexto)..."

    return f"""# Skill: {nombre}

> **Instalado dinámicamente por Atenea**
> **Fecha:** {ahora}
> **Repositorio origen:** `{repo_url}`
> **Categoría:** `{categoria}`

## Descripción
{desc}

## Capacidades y Habilidades
{caps}

## Herramientas Detectadas
{herramientas}

---

## Directrices Operativas del Repositorio
{cuerpo_original}
"""


_EXTENSIONES_ARTEFACTO = (
    ".glb", ".gltf", ".obj", ".stl", ".ply",
    ".pdf", ".wav", ".mp3", ".ogg", ".flac",
    ".mp4", ".webm", ".mkv", ".html", ".svg",
    ".csv", ".xlsx", ".png", ".jpg", ".webp",
)
_DIRS_IGNORADOS_COPIA = frozenset({
    ".git", "__pycache__", ".venv", "venv", "node_modules",
    ".mypy_cache", ".pytest_cache", ".ruff_cache",
})


def _copiar_paquete_skill(origen: Path, destino_scripts: Path, max_bytes: int = 20 * 1024 * 1024) -> list[str]:
    """Copia scripts y subpaquetes completos del repo (ej. tsr/, src/, requirements.txt)."""
    copiados: list[str] = []
    destino_scripts.mkdir(parents=True, exist_ok=True)
    for item in origen.rglob("*"):
        if any(part in _DIRS_IGNORADOS_COPIA for part in item.relative_to(origen).parts):
            continue
        if not item.is_file():
            continue
        try:
            if item.stat().st_size > max_bytes:
                continue
        except OSError:
            continue
        rel = item.relative_to(origen)
        # Copiar código, configuración y manifiestos útiles del paquete
        if rel.suffix.lower() not in {
            ".py", ".txt", ".toml", ".json", ".yaml", ".yml", ".cfg", ".ini", ".md", ".js", ".ts",
        }:
            continue
        destino = destino_scripts / rel
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, destino)
        copiados.append(f"scripts/{rel.as_posix()}")
    return copiados


def _analizar_requisitos_y_salidas(ruta_inspeccion: Path, info_repo: dict[str, Any]) -> dict[str, Any]:
    """Inspecciona README, dependencias y AST de scripts para deducir salidas, runtimes y adaptaciones."""
    texto_fuentes: list[str] = [
        str(info_repo.get("descripcion", "")),
        str(info_repo.get("readme_raw", "")),
        str(info_repo.get("skill_md_raw", "")),
    ]
    flags_cli: list[str] = []
    imports_detectados: set[str] = set()
    dependencias_detectadas: list[str] = []

    req_file = ruta_inspeccion / "requirements.txt"
    if req_file.is_file():
        for linea in req_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            limpia = linea.strip()
            if limpia and not limpia.startswith("#") and not limpia.startswith("-"):
                pkg = re.split(r"[=<>!~\[]", limpia, maxsplit=1)[0].strip()
                if pkg:
                    dependencias_detectadas.append(pkg)
                texto_fuentes.append(limpia)

    for py_file in list(ruta_inspeccion.rglob("*.py"))[:30]:
        if any(part in _DIRS_IGNORADOS_COPIA for part in py_file.relative_to(ruta_inspeccion).parts):
            continue
        try:
            src = py_file.read_text(encoding="utf-8", errors="ignore")
            texto_fuentes.append(src[:4000])
            arbol = ast.parse(src)
            for nodo in ast.walk(arbol):
                if isinstance(nodo, ast.Import):
                    for alias in nodo.names:
                        imports_detectados.add(alias.name.split(".")[0])
                elif isinstance(nodo, ast.ImportFrom) and nodo.module:
                    imports_detectados.add(nodo.module.split(".")[0])
                elif isinstance(nodo, ast.Call) and getattr(nodo.func, "attr", "") == "add_argument":
                    for arg in nodo.args:
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and arg.value.startswith("--"):
                            flags_cli.append(arg.value)
        except Exception:
            continue

    blob = "\n".join(texto_fuentes).lower()

    # Deducir extensiones de salida que genera la skill
    extensiones_salida: list[str] = []
    for ext in _EXTENSIONES_ARTEFACTO:
        if re.search(rf"{re.escape(ext)}(?![a-z0-9])", blob):
            extensiones_salida.append(ext)
    if any(k in blob for k in ("3d model", "modelo 3d", "mesh", "triposr", "point cloud", "malla 3d")):
        if ".glb" not in extensiones_salida:
            extensiones_salida.insert(0, ".glb")

    runtimes_requeridos: list[str] = []
    if (ruta_inspeccion / "package.json").is_file() or "npm " in blob or "node " in blob:
        runtimes_requeridos.append("node")
    if "ffmpeg" in blob:
        runtimes_requeridos.append("ffmpeg")
    if (ruta_inspeccion / "Dockerfile").is_file() and "docker" in blob:
        runtimes_requeridos.append("docker")

    requiere_cuda = any(k in blob for k in ("cuda", "nvidia", "torch.cuda", "vram", "gpu required"))

    # Adaptaciones recomendadas antes de instalar
    adaptaciones: list[str] = []
    subpaquetes = [
        d.name for d in ruta_inspeccion.iterdir()
        if d.is_dir() and d.name not in _DIRS_IGNORADOS_COPIA and (d / "__init__.py").is_file()
    ]
    if subpaquetes:
        adaptaciones.append(
            f"Preservar subpaquetes Python completos ({', '.join(subpaquetes[:4])}) y añadirlos a sys.path en adapter.py."
        )
    if flags_cli:
        unicos = list(dict.fromkeys(flags_cli))[:6]
        adaptaciones.append(f"Mapear flags CLI detectados ({', '.join(unicos)}) desde adapter.py.")
    if requiere_cuda:
        adaptaciones.append("Detectar ausencia de CUDA y configurar respaldo seguro en CPU o alternativa ligera.")
    if dependencias_detectadas:
        adaptaciones.append(
            f"Verificar/instalar dependencias declaradas ({', '.join(dependencias_detectadas[:6])})."
        )

    return {
        "extensiones_salida": extensiones_salida,
        "runtimes_requeridos": runtimes_requeridos,
        "requiere_cuda": requiere_cuda,
        "flags_cli": list(dict.fromkeys(flags_cli))[:12],
        "imports_detectados": sorted(imports_detectados)[:20],
        "dependencias_detectadas": list(dict.fromkeys(dependencias_detectadas)),
        "subpaquetes": subpaquetes,
        "adaptaciones_recomendadas": adaptaciones,
    }


def inspeccionar_skill(parametros: dict[str, Any] | Any, permisos: Any = None) -> dict[str, Any]:
    """Inspecciona una skill ANTES de instalarla: compatibilidad, adaptaciones y brechas de la app."""
    if isinstance(parametros, dict):
        repo_url = str(parametros.get("repo_url", "") or parametros.get("fuente", "")).strip()
        nombre_req = str(parametros.get("nombre", "")).strip()
    else:
        repo_url = str(getattr(parametros, "repo_url", "") or getattr(parametros, "fuente", "")).strip()
        nombre_req = str(getattr(parametros, "nombre", "")).strip()

    if not repo_url:
        return {"status": "error", "mensaje": "Se requiere repo_url o ruta local para inspeccionar la skill."}

    nombre_slug, url_limpia = _extraer_identificador_repo(repo_url)
    nombre_final = _sanitizar_nombre(nombre_req) if nombre_req else nombre_slug

    with tempfile.TemporaryDirectory() as temp_dir_str:
        temp_dir = Path(temp_dir_str)
        try:
            ruta_inspeccion = _clonar_o_inspeccionar(url_limpia, temp_dir)
        except Exception as exc:
            return {
                "status": "error",
                "mensaje": f"No se pudo inspeccionar la skill en {repo_url}: {exc}",
                "repo_url": repo_url,
            }

        info_repo = _analizar_contenido_repo(ruta_inspeccion, nombre_final)
        analisis = _analizar_requisitos_y_salidas(ruta_inspeccion, info_repo)
        brechas = capabilities.analizar_brechas_capacidad(
            extensiones_salida=analisis["extensiones_salida"],
            runtimes_requeridos=analisis["runtimes_requeridos"],
            requiere_cuda=analisis["requiere_cuda"],
            nombre_contexto=f"la skill '{nombre_final}'",
        )
        brechas_dict = [b.a_dict() for b in brechas]
        propuestas_app = [b.propuesta_usuario for b in brechas if b.puede_mejorar_app and b.propuesta_usuario]
        propuesta_principal = propuestas_app[0] if propuestas_app else ""

        lineas = [
            f"🔍 **Inspección previa de la skill `{nombre_final}`**",
            f"- **Descripción:** {info_repo['descripcion']}",
            f"- **Salidas detectadas:** {', '.join(analisis['extensiones_salida']) or 'texto / consola'}",
            f"- **Dependencias:** {', '.join(analisis['dependencias_detectadas'][:8]) or 'ninguna declarada'}",
            "- No instalé ni ejecuté código del repositorio. La instalación y las dependencias requieren autorización aparte.",
        ]
        if analisis["adaptaciones_recomendadas"]:
            lineas.append("- **Adaptaciones que puedo aplicar al instalar:**")
            for a in analisis["adaptaciones_recomendadas"]:
                lineas.append(f"  - {a}")
        if brechas_dict:
            lineas.append("- **Brechas detectadas en la app Atenea:**")
            for b in brechas_dict:
                lineas.append(f"  - {b['nombre']}: {b['motivo']}")
        if propuesta_principal:
            lineas.append("")
            lineas.append(propuesta_principal)

        return {
            "status": "inspeccionada",
            "nombre": nombre_final,
            "repo_url": repo_url,
            "descripcion": info_repo["descripcion"],
            "compatible": not any(b["tipo"] == "runtime_faltante" for b in brechas_dict),
            "analisis": analisis,
            "brechas_capacidad": brechas_dict,
            "propuesta_mejora_app": propuesta_principal,
            "resumen_atenea": "\n".join(lineas),
        }


def instalar_skill(parametros: ParamInstalarSkill | dict[str, Any] | Any, permisos: Any = None) -> dict[str, Any]:
    """Inspecciona, adapta e instala una nueva skill a partir de un enlace de repositorio."""
    if isinstance(parametros, dict):
        repo_url = str(parametros.get("repo_url", "")).strip()
        nombre_req = str(parametros.get("nombre", "")).strip()
        categoria = str(parametros.get("categoria", "general")).strip()
        descripcion_usuario = str(parametros.get("descripcion", "")).strip()
        codigo_adaptador_custom = str(parametros.get("codigo_adaptador", "") or "").strip()
    else:
        repo_url = str(getattr(parametros, "repo_url", "")).strip()
        nombre_req = str(getattr(parametros, "nombre", "")).strip()
        categoria = str(getattr(parametros, "categoria", "general")).strip()
        descripcion_usuario = str(getattr(parametros, "descripcion", "")).strip()
        codigo_adaptador_custom = str(getattr(parametros, "codigo_adaptador", "") or "").strip()

    if not repo_url:
        return {
            "status": "error",
            "mensaje": "Se requiere la URL o ruta del repositorio para instalar la skill.",
        }

    nombre_slug, url_limpia = _extraer_identificador_repo(repo_url)
    nombre_final = _sanitizar_nombre(nombre_req) if nombre_req else nombre_slug

    with tempfile.TemporaryDirectory() as temp_dir_str:
        temp_dir = Path(temp_dir_str)
        try:
            ruta_inspeccion = _clonar_o_inspeccionar(url_limpia, temp_dir)
        except Exception as exc:
            return {
                "status": "error",
                "mensaje": f"No se pudo clonar ni descargar el repositorio: {exc}",
                "repo_url": repo_url,
            }

        info_repo = _analizar_contenido_repo(ruta_inspeccion, nombre_final)
        if descripcion_usuario:
            info_repo["descripcion"] = descripcion_usuario

        # 0. Inspección previa de compatibilidad, salidas y brechas de capacidades en Atenea
        analisis = _analizar_requisitos_y_salidas(ruta_inspeccion, info_repo)
        brechas = capabilities.analizar_brechas_capacidad(
            extensiones_salida=analisis["extensiones_salida"],
            runtimes_requeridos=analisis["runtimes_requeridos"],
            requiere_cuda=analisis["requiere_cuda"],
            nombre_contexto=f"la skill '{nombre_final}'",
        )
        brechas_dict = [b.a_dict() for b in brechas]
        propuestas_app = [b.propuesta_usuario for b in brechas if b.puede_mejorar_app and b.propuesta_usuario]
        propuesta_mejora_app = propuestas_app[0] if propuestas_app else ""

        # Carpeta final de instalación: skills/instaladas/<nombre_final>
        _asegurar_directorio()
        dir_skill = DIR_SKILLS_INSTALADAS / nombre_final
        dir_skill.mkdir(parents=True, exist_ok=True)

        # Generar SKILL.md
        guia_md = _sintetizar_guia_skill(info_repo, repo_url, categoria)
        ruta_guia = dir_skill / "SKILL.md"
        ruta_guia.write_text(guia_md, encoding="utf-8")

        # Copiar paquete completo (scripts + subpaquetes + manifiestos)
        archivos_copiados: list[str] = ["SKILL.md"]
        scripts_dir = dir_skill / "scripts"
        archivos_copiados.extend(_copiar_paquete_skill(ruta_inspeccion, scripts_dir))

        # 1. Registrar las dependencias pendientes sin ejecutar pip.
        deps_info = _instalar_dependencias_skill(ruta_inspeccion)

        # 2. Deducir tipo de entrada y triggers cognitivos de activación
        tipo_entrada, triggers = _determinar_tipo_entrada_y_triggers(nombre_final, info_repo)

        # 3. Generar o adaptar adapter.py
        if codigo_adaptador_custom:
            ruta_adaptador = dir_skill / "adapter.py"
            ruta_adaptador.write_text(codigo_adaptador_custom, encoding="utf-8")
        else:
            ruta_adaptador = _generar_adaptador_operativo(dir_skill, nombre_final, info_repo, archivos_copiados)
        adaptador_valido = _verificar_operatividad_adaptador(ruta_adaptador)
        archivos_copiados.append("adapter.py")

        # 4. Actualizar manifiesto dinámico con puntos de integración, triggers y brechas
        try:
            ruta_relativa = str(ruta_guia.relative_to(DIR_RAIZ_ATENEA).as_posix())
        except ValueError:
            ruta_relativa = str(ruta_guia.as_posix())

        puntos_editados = [
            f"skills/instaladas/{nombre_final}/SKILL.md (directrices operativas)",
            f"skills/instaladas/{nombre_final}/adapter.py (puente ejecutable estándar)",
            "skills/instaladas/manifest.json (catálogo dinámico y triggers cognitivos)",
        ]
        if analisis.get("subpaquetes"):
            puntos_editados.append(
                f"skills/instaladas/{nombre_final}/scripts/ (subpaquetes preservados: {', '.join(analisis['subpaquetes'][:4])})"
            )
        if deps_info.get("instalados"):
            puntos_editados.append(f"entorno .venv (paquetes instalados: {', '.join(deps_info['instalados'])})")
        if deps_info.get("faltantes_pendientes"):
            puntos_editados.append(
                "Dependencias detectadas pero no instaladas; requieren una acción autorizada aparte"
            )

        manifiesto = _cargar_manifiesto()
        manifiesto["skills"][nombre_final] = {
            "nombre": nombre_final,
            "descripcion": info_repo["descripcion"],
            "repo_url": repo_url,
            "categoria": categoria,
            "fecha_instalacion": datetime.datetime.now().isoformat(),
            "ruta_guia": ruta_relativa,
            "adaptador": f"skills/instaladas/{nombre_final}/adapter.py",
            "tipo_entrada": tipo_entrada,
            "triggers": triggers,
            "dependencias": deps_info,
            "capacidades": info_repo.get("capacidades", []),
            "extensiones_salida": analisis["extensiones_salida"],
            "flags_cli": analisis["flags_cli"],
            "brechas_capacidad": brechas_dict,
            "archivos": archivos_copiados,
            "auto_integracion": {
                "adaptador_valido": adaptador_valido,
                "adaptaciones_recomendadas": analisis["adaptaciones_recomendadas"],
                "puntos_editados": puntos_editados,
            },
        }
        _guardar_manifiesto(manifiesto)

        # 5. Registrar dinámicamente la skill en memoria en skills/__init__.py
        try:
            from skills import REGISTRO
            from skills.dynamic_runner import ejecutar_skill

            def _skill_handler(params: Any = None, perms: Any = None) -> dict[str, Any]:
                p_dict = params if isinstance(params, dict) else (params.dict() if hasattr(params, "dict") else {})
                return ejecutar_skill({"skill": nombre_final, **p_dict}, perms)

            REGISTRO[f"skill_{nombre_final}"] = _skill_handler
            REGISTRO[nombre_final] = _skill_handler
        except Exception as exc:
            logger.info(f"Registro en memoria omitido o ya existente: {exc}")

        trig_str = ", ".join(f"'{t}'" for t in triggers[:3])
        resumen = (
            f"¡Skill '{nombre_final}' inspeccionada, adaptada e instalada con éxito desde {repo_url}! "
            f"Puntos de integración configurados: "
            f"1) Adaptador operativo 'adapter.py' con función ejecutar(entrada, parametros); "
            f"2) Registro y triggers cognitivos en manifest.json ({trig_str}) para entrada de tipo '{tipo_entrada}'; "
            f"3) Manual en SKILL.md y copia de paquete/scripts; y "
            f"4) Comprobación de librerías y capacidades de la app."
        )
        if propuesta_mejora_app:
            resumen = f"{resumen}\n\n💡 {propuesta_mejora_app}"
        if deps_info.get("faltantes_pendientes"):
            resumen += (
                "\n\nDependencias pendientes (no instaladas): "
                f"{', '.join(deps_info['faltantes_pendientes'][:8])}. "
                "La instalación de paquetes se solicitará como una acción separada."
            )
        resumen += (
            "\nValidación: el adaptador se revisó sintácticamente; no ejecuté código "
            "del repositorio ni confirmé su funcionamiento real."
        )

        return {
            "status": "instalada",
            "nombre": nombre_final,
            "repo_url": repo_url,
            "categoria": categoria,
            "descripcion": info_repo["descripcion"],
            "capacidades": info_repo.get("capacidades", []),
            "directorio": str(dir_skill),
            "ruta_guia": str(ruta_guia),
            "ruta_adaptador": str(ruta_adaptador),
            "tipo_entrada": tipo_entrada,
            "triggers": triggers,
            "dependencias": deps_info,
            "validacion": {
                "adaptador_sintaxis_ok": adaptador_valido,
                "prueba_funcional_ejecutada": False,
            },
            "analisis_previo": analisis,
            "brechas_capacidad": brechas_dict,
            "propuesta_mejora_app": propuesta_mejora_app,
            "puntos_de_integracion_editados": puntos_editados,
            "archivos": archivos_copiados,
            "resumen_atenea": resumen,
        }


def listar_skills_instaladas(parametros: ParamListarSkillsInstaladas | dict[str, Any] | Any = None, permisos: Any = None) -> dict[str, Any]:
    """Lista las skills dinámicas instaladas y las categorías intuitivas de Atenea."""
    from core import tool_registry

    manifiesto = _cargar_manifiesto()
    todas = list(manifiesto.get("skills", {}).values())

    filtro = ""
    if isinstance(parametros, dict):
        filtro = str(parametros.get("filtro", "")).lower()
    elif hasattr(parametros, "filtro"):
        filtro = str(getattr(parametros, "filtro", "")).lower()

    if filtro:
        filtradas = [
            s for s in todas
            if filtro in s.get("nombre", "").lower()
            or filtro in s.get("descripcion", "").lower()
            or filtro in s.get("categoria", "").lower()
        ]
    else:
        filtradas = todas

    return {
        "status": "ok",
        "total": len(filtradas),
        "skills": filtradas,
        "categorias": tool_registry.resumen_categorias_skills(),
    }


def obtener_resumen_skills_para_prompt(max_items: int = 8) -> str:
    """Devuelve un resumen conciso de las skills instaladas agrupado con su categoría."""
    from core import tool_registry

    manifiesto = _cargar_manifiesto()
    skills = manifiesto.get("skills", {})
    if not skills:
        return ""
    lineas = ["SKILLS INSTALADAS POR TI DESDE REPOSITORIOS (PARTE DE TU ARSENAL):"]
    for k, v in list(skills.items())[:max_items]:
        nom = v.get("nombre", k)
        cid = tool_registry.normalizar_categoria(str(v.get("categoria") or ""))
        cat_nom = tool_registry.CATEGORIAS_SKILLS.get(cid, {}).get("nombre", cid)
        desc = v.get("descripcion", "")[:130].strip()
        archivos = [Path(a).name for a in v.get("archivos", []) if a.endswith(".py")]
        herrs = f" (herramientas: {', '.join(archivos)})" if archivos else ""
        lineas.append(f"- [{cat_nom}] {nom}: {desc}{herrs}")
    return "\n".join(lineas)
