"""Motor de ejecución autónoma de skills instaladas (Dynamic Skill Runner).

Permite a Atenea razonar sobre una skill instalada, seleccionar el script o pipeline
adecuado, ejecutarlo en el entorno de Python real con sus argumentos y entradas
(imágenes, archivos, parámetros), capturar la salida física y evitar alucinaciones.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from core import capabilities
from core.schemas import ParamEjecutarSkill

logger = logging.getLogger("atenea.skills.dynamic_runner")

DIR_SKILLS_INSTALADAS = Path(__file__).resolve().parent / "instaladas"
DIR_DESCARGAS = Path(os.path.expanduser("~/Downloads")).resolve()


def _enriquecer_con_brecha_visor(res: dict[str, Any], nombre_skill: str) -> dict[str, Any]:
    """Si la skill generó un artefacto sin visor en Atenea, deduce y propone mejorar la app."""
    if not isinstance(res, dict):
        return res
    for clave in ("ruta_archivo", "archivo", "ruta_salida", "output_path", "ruta"):
        valor = res.get(clave)
        if isinstance(valor, str) and valor.strip():
            brecha = capabilities.verificar_artefacto_mostrable(
                valor, nombre_contexto=f"la skill '{nombre_skill}'"
            )
            if brecha is not None:
                res["brecha_capacidad"] = brecha.a_dict()
                res["propuesta_mejora_app"] = brecha.propuesta_usuario
                msg = str(res.get("mensaje") or "").strip()
                if brecha.propuesta_usuario not in msg:
                    res["mensaje"] = f"{msg}\n\n💡 {brecha.propuesta_usuario}".strip()
            break
    return res


def _cargar_manifiesto() -> dict[str, Any]:
    from skills.installer import _cargar_manifiesto as _cargar
    return _cargar()


def ejecutar_skill(
    parametros: ParamEjecutarSkill | dict[str, Any] | Any = None,
    permisos: Any = None,
) -> dict[str, Any]:
    """Ejecuta de forma real y física una skill instalada sobre la entrada del usuario."""
    if isinstance(parametros, dict):
        nombre_skill = str(parametros.get("skill", "")).strip().lower()
        entrada = str(parametros.get("entrada", "")).strip()
        params = parametros.get("parametros", {}) or {}
        abrir_resultado = bool(parametros.get("abrir_resultado", True))
    else:
        nombre_skill = str(getattr(parametros, "skill", "")).strip().lower()
        entrada = str(getattr(parametros, "entrada", "")).strip()
        params = getattr(parametros, "parametros", {}) or {}
        abrir_resultado = bool(getattr(parametros, "abrir_resultado", True))

    nombre_skill = nombre_skill.removeprefix("skill_")
    manifiesto = _cargar_manifiesto()
    info_skill = manifiesto.get("skills", {}).get(nombre_skill)

    # 1. Caso especial: TripoSR o generación 3D
    if nombre_skill in ("triposr", "3d", "modelo_3d") or "3d" in nombre_skill:
        from skills.modelo_3d import generar_modelo_3d
        res_3d = generar_modelo_3d({
            "imagen": entrada,
            "nombre": params.get("nombre", "output"),
            "formato": params.get("formato", "glb"),
            "abrir_visor": abrir_resultado,
        })
        return res_3d

    # 2. Búsqueda de la carpeta de la skill instalada
    dir_skill = DIR_SKILLS_INSTALADAS / nombre_skill
    if not dir_skill.is_dir():
        # Buscar por coincidencia parcial si el usuario dijo un nombre similar
        coincidencias = [d for d in DIR_SKILLS_INSTALADAS.iterdir() if d.is_dir() and nombre_skill in d.name.lower()]
        if coincidencias:
            dir_skill = coincidencias[0]
            nombre_skill = dir_skill.name
        else:
            return {
                "status": "error",
                "mensaje": f"La skill '{nombre_skill}' no se encuentra instalada en el sistema. Puedes pedírmela pasando el enlace de su repositorio.",
            }

    # 2.5. Si existe adapter.py generado, ejecutarlo prioritariamente
    ruta_adaptador = dir_skill / "adapter.py"
    if ruta_adaptador.is_file():
        args_cmd = [
            sys.executable,
            str(ruta_adaptador),
            "--entrada",
            str(entrada),
            "--params",
            json.dumps(params, ensure_ascii=False),
        ]
        try:
            proc = subprocess.run(
                args_cmd,
                cwd=str(dir_skill),
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            salida_raw = proc.stdout.strip()
            if proc.returncode == 0 and salida_raw:
                try:
                    res_json = json.loads(salida_raw)
                    if isinstance(res_json, dict) and "status" in res_json:
                        return _enriquecer_con_brecha_visor(res_json, nombre_skill)
                except Exception:
                    pass
                return _enriquecer_con_brecha_visor(
                    {
                        "status": "completado",
                        "skill": nombre_skill,
                        "salida": salida_raw,
                        "mensaje": f"Skill '{nombre_skill}' ejecutada con éxito mediante su adaptador.",
                    },
                    nombre_skill,
                )
            elif proc.returncode != 0:
                err = proc.stderr.strip() or salida_raw
                return {
                    "status": "error",
                    "skill": nombre_skill,
                    "error": err[:400],
                    "mensaje": f"Error al ejecutar la skill '{nombre_skill}' con su adaptador: {err[:300]}",
                }
        except Exception as exc:
            logger.warning(f"Error invocando adapter.py para {nombre_skill}: {exc}")

    # 3. Identificar script ejecutable
    scripts_dir = dir_skill / "scripts"
    candidatos_py = []
    if scripts_dir.is_dir():
        candidatos_py.extend([p for p in scripts_dir.glob("*.py") if p.is_file()])
    candidatos_py.extend([p for p in dir_skill.glob("*.py") if p.is_file()])

    if not candidatos_py:
        # Si la skill es de guía metodológica o arquitectónica (como UI/UX o OWASP)
        ruta_guia = dir_skill / "SKILL.md"
        if ruta_guia.is_file():
            contenido = ruta_guia.read_text(encoding="utf-8", errors="replace")[:1200]
            return {
                "status": "completado",
                "tipo": "guia_operativa",
                "skill": nombre_skill,
                "mensaje": f"Skill '{nombre_skill}' activa. He analizado sus directrices operativas:\n{contenido}",
            }
        return {
            "status": "error",
            "mensaje": f"La skill '{nombre_skill}' no contiene scripts ejecutables ni archivo SKILL.md válido.",
        }

    # Priorizar scripts principales
    script_ejecutable = candidatos_py[0]
    for sp in candidatos_py:
        if sp.name in ("run.py", "main.py", "cli.py", "execute.py"):
            script_ejecutable = sp
            break

    # 4. Construir y ejecutar el comando con el Python de Atenea
    args_cmd = [sys.executable, str(script_ejecutable)]
    if entrada:
        args_cmd.append(entrada)

    # Añadir carpeta de salida hacia Descargas si el script lo soporta
    DIR_DESCARGAS.mkdir(parents=True, exist_ok=True)
    if "run.py" in script_ejecutable.name:
        args_cmd.extend(["--output-dir", str(DIR_DESCARGAS)])

    for k, v in params.items():
        args_cmd.extend([f"--{k}", str(v)])

    logger.info(f"Ejecutando script de skill '{nombre_skill}': {' '.join(args_cmd)}")
    try:
        proc = subprocess.run(
            args_cmd,
            cwd=str(dir_skill),
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    except Exception as exc:
        return {
            "status": "error",
            "skill": nombre_skill,
            "mensaje": f"Fallo al invocar el script '{script_ejecutable.name}': {exc}",
        }

    stdout_limpio = proc.stdout.strip()[:600]
    stderr_limpio = proc.stderr.strip()[:600]

    # Verificar si faltan módulos o librerías
    if proc.returncode != 0 and "ModuleNotFoundError" in stderr_limpio:
        import re
        m = re.search(r"No module named '([^']+)'", stderr_limpio)
        mod_faltante = m.group(1) if m else "desconocido"
        return {
            "status": "dependencia_faltante",
            "skill": nombre_skill,
            "modulo": mod_faltante,
            "mensaje": f"La skill '{nombre_skill}' requiere la librería '{mod_faltante}' para operar. Puedes pedirme: 'instala {mod_faltante} con pip' para configurarla.",
        }

    if proc.returncode == 0:
        return {
            "status": "completado",
            "skill": nombre_skill,
            "script": script_ejecutable.name,
            "salida": stdout_limpio or "Ejecución exitosa sin errores.",
            "mensaje": f"Skill '{nombre_skill}' ejecutada físicamente con éxito con el script '{script_ejecutable.name}'.",
        }
    else:
        return {
            "status": "error",
            "skill": nombre_skill,
            "script": script_ejecutable.name,
            "codigo_salida": proc.returncode,
            "error": stderr_limpio or stdout_limpio,
            "mensaje": f"El script de '{nombre_skill}' devolvió un código de error ({proc.returncode}): {stderr_limpio[:200]}",
        }
