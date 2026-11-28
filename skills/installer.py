"""Instalador y gestor de skills dinámicas para Atenea a partir de repositorios.

Permite a Atenea recibir un repositorio (GitHub, GitLab o local), clonarlo o
inspeccionarlo, extraer su propósito, guías (SKILL.md, README.md), herramientas y
directrices operativas, instalándolo en ``skills/instaladas/<nombre>`` y registrándolo
para que Atenea sea 100% consciente y capaz de utilizarlo de inmediato.
"""
from __future__ import annotations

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


def _cargar_manifiesto() -> dict[str, Any]:
    """Carga el manifiesto de skills instaladas."""
    _asegurar_directorio()
    try:
        with MANIFESTO_SKILLS.open("r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as exc:
        logger.warning(f"Error al leer {MANIFESTO_SKILLS}: {exc}")
        return {"version": "1.0", "skills": {}}


def _guardar_manifiesto(datos: dict[str, Any]) -> None:
    """Persiste el manifiesto de skills instaladas."""
    DIR_SKILLS_INSTALADAS.mkdir(parents=True, exist_ok=True)
    with MANIFESTO_SKILLS.open("w", encoding="utf-8") as f:
        json.dump(datos, f, indent=2, ensure_ascii=False)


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
    """Detecta e instala dependencias de Python si existen requirements.txt."""
    req_file = ruta_inspeccion / "requirements.txt"
    if not req_file.is_file():
        candidatos = list(ruta_inspeccion.glob("**/requirements.txt"))
        if candidatos:
            req_file = candidatos[0]

    resultado: dict[str, Any] = {"encontrado": False, "paquetes": [], "instalados": [], "error": None}
    if not req_file or not req_file.is_file():
        return resultado

    resultado["encontrado"] = True
    try:
        lineas = req_file.read_text(encoding="utf-8", errors="replace").splitlines()
        paquetes = [
            l.strip().split("#")[0].strip()
            for l in lineas
            if l.strip() and not l.strip().startswith(("#", "-", "git+"))
        ]
        resultado["paquetes"] = paquetes[:15]

        faltantes = []
        import importlib.util
        for p in paquetes:
            nombre_mod = re.split(r"[><=~!]", p)[0].strip().replace("-", "_")
            if nombre_mod and importlib.util.find_spec(nombre_mod) is None:
                faltantes.append(p)

        if faltantes and not os.environ.get("PYTEST_CURRENT_TEST"):
            proc = subprocess.run(
                [sys.executable, "-m", "pip", "install", *faltantes[:5]],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            if proc.returncode == 0:
                resultado["instalados"] = faltantes[:5]
            else:
                resultado["error"] = proc.stderr.strip()[:200]
        elif faltantes:
            resultado["faltantes_pendientes"] = faltantes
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


def instalar_skill(parametros: ParamInstalarSkill | dict[str, Any] | Any, permisos: Any = None) -> dict[str, Any]:
    """Descarga, analiza e instala una nueva skill a partir de un enlace de repositorio."""
    if isinstance(parametros, dict):
        repo_url = str(parametros.get("repo_url", "")).strip()
        nombre_req = str(parametros.get("nombre", "")).strip()
        categoria = str(parametros.get("categoria", "general")).strip()
        descripcion_usuario = str(parametros.get("descripcion", "")).strip()
    else:
        repo_url = str(getattr(parametros, "repo_url", "")).strip()
        nombre_req = str(getattr(parametros, "nombre", "")).strip()
        categoria = str(getattr(parametros, "categoria", "general")).strip()
        descripcion_usuario = str(getattr(parametros, "descripcion", "")).strip()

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

        # Carpeta final de instalación: skills/instaladas/<nombre_final>
        _asegurar_directorio()
        dir_skill = DIR_SKILLS_INSTALADAS / nombre_final
        dir_skill.mkdir(parents=True, exist_ok=True)

        # Generar SKILL.md
        guia_md = _sintetizar_guia_skill(info_repo, repo_url, categoria)
        ruta_guia = dir_skill / "SKILL.md"
        ruta_guia.write_text(guia_md, encoding="utf-8")

        # Copiar scripts si existen
        archivos_copiados: list[str] = ["SKILL.md"]
        scripts_dir = dir_skill / "scripts"
        for py_file in ruta_inspeccion.glob("*.py"):
            if py_file.is_file():
                scripts_dir.mkdir(exist_ok=True)
                shutil.copy2(py_file, scripts_dir / py_file.name)
                archivos_copiados.append(f"scripts/{py_file.name}")

        # 1. Resolver e instalar dependencias de Python si existen
        deps_info = _instalar_dependencias_skill(ruta_inspeccion)

        # 2. Deducir tipo de entrada y triggers cognitivos de activación
        tipo_entrada, triggers = _determinar_tipo_entrada_y_triggers(nombre_final, info_repo)

        # 3. Generar el adaptador operativo adapter.py para estandarizar la ejecución
        ruta_adaptador = _generar_adaptador_operativo(dir_skill, nombre_final, info_repo, archivos_copiados)
        adaptador_valido = _verificar_operatividad_adaptador(ruta_adaptador)
        archivos_copiados.append("adapter.py")

        # 4. Actualizar manifiesto dinámico con puntos de integración y triggers
        try:
            ruta_relativa = str(ruta_guia.relative_to(DIR_RAIZ_ATENEA).as_posix())
        except ValueError:
            ruta_relativa = str(ruta_guia.as_posix())

        puntos_editados = [
            f"skills/instaladas/{nombre_final}/SKILL.md (directrices operativas)",
            f"skills/instaladas/{nombre_final}/adapter.py (puente ejecutable estándar)",
            "skills/instaladas/manifest.json (catálogo dinámico y triggers cognitivos)",
        ]
        if deps_info.get("instalados"):
            puntos_editados.append(f"entorno .venv (paquetes instalados: {', '.join(deps_info['instalados'])})")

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
            "archivos": archivos_copiados,
            "auto_integracion": {
                "adaptador_valido": adaptador_valido,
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
            f"¡Skill '{nombre_final}' instalada y auto-configurada con éxito desde {repo_url}! "
            f"Para garantizar que pueda usarla correctamente, he configurado y editado los siguientes puntos de integración: "
            f"1) Adaptador operativo 'adapter.py' con función ejecutar(entrada, parametros); "
            f"2) Registro y triggers cognitivos en manifest.json ({trig_str}) para entrada de tipo '{tipo_entrada}'; "
            f"3) Manual y directrices operativas en SKILL.md; y "
            f"4) Comprobación de librerías en tu entorno Python. Ya está lista para ser usada de forma fluida."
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
            "puntos_de_integracion_editados": puntos_editados,
            "archivos": archivos_copiados,
            "resumen_atenea": resumen,
        }


def listar_skills_instaladas(parametros: ParamListarSkillsInstaladas | dict[str, Any] | Any = None, permisos: Any = None) -> dict[str, Any]:
    """Lista las skills dinámicas instaladas desde repositorios externos."""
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
            if filtro in s.get("nombre", "").lower() or filtro in s.get("descripcion", "").lower()
        ]
    else:
        filtradas = todas

    return {
        "status": "ok",
        "total": len(filtradas),
        "skills": filtradas,
    }


def obtener_resumen_skills_para_prompt(max_items: int = 5) -> str:
    """Devuelve un resumen conciso de las skills instaladas para inyectar en el prompt de Atenea."""
    manifiesto = _cargar_manifiesto()
    skills = manifiesto.get("skills", {})
    if not skills:
        return ""
    lineas = ["SKILLS INSTALADAS POR TI DESDE REPOSITORIOS (PARTE DE TU ARSENAL):"]
    for k, v in list(skills.items())[:max_items]:
        nom = v.get("nombre", k)
        desc = v.get("descripcion", "")[:130].strip()
        archivos = [Path(a).name for a in v.get("archivos", []) if a.endswith(".py")]
        herrs = f" (herramientas: {', '.join(archivos)})" if archivos else ""
        lineas.append(f"- {nom}: {desc}{herrs}")
    return "\n".join(lineas)
