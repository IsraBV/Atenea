"""Adaptador operativo de Atenea para XR Animator (ButzYung/SystemAnimatorOnline).

Categoría: control_esfera_avatar.
Permite consultar estado, clonar el repositorio localmente, abrir XR Animator para
captura de movimiento (webcam/video -> VRMA/BVH/VMD) e importar animaciones a Atenea.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess  # nosec B404
import sys
import unicodedata
import webbrowser
from pathlib import Path
from typing import Any

_ATENEA_ROOT = Path(__file__).resolve().parents[3]
if str(_ATENEA_ROOT) not in sys.path:
    sys.path.insert(0, str(_ATENEA_ROOT))

from core import estado_avatar
from skills.instaladas.xr_animator import vrma_converter

REPO_URL = "https://github.com/ButzYung/SystemAnimatorOnline.git"
WEB_APP_URL = "https://butzyung.github.io/SystemAnimatorOnline/XR_Animator.html"
LOCAL_HTTP_URL = "http://127.0.0.1:8765/xr-animator/XR_Animator.html"
DIR_SKILL = Path(__file__).resolve().parent
DIR_REPO = DIR_SKILL / "repo"
EXTS_ANIM = {".vrma", ".bvh", ".vmd"}
MANIFEST_ANIM = estado_avatar.ANIMATIONS_DIR / "animations_manifest.json"


def _clonar_repo() -> dict[str, Any]:
    if (DIR_REPO / ".git").exists():
        return {
            "status": "ok",
            "ya_existia": True,
            "ruta_repo": str(DIR_REPO),
            "mensaje": f"XR Animator ya está clonado en {DIR_REPO}.",
        }
    DIR_REPO.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        ["git", "clone", "--depth", "1", REPO_URL, str(DIR_REPO)],
        capture_output=True,
        text=True,
        timeout=180,
        shell=False,
    )  # nosec B603 B607
    if proc.returncode != 0:
        return {
            "status": "error",
            "mensaje": f"No se pudo clonar XR Animator: {(proc.stderr or proc.stdout).strip()[:400]}",
        }
    return {
        "status": "ok",
        "ya_existia": False,
        "ruta_repo": str(DIR_REPO),
        "mensaje": f"Repositorio XR Animator clonado correctamente en {DIR_REPO}.",
    }


def _registrar_en_manifest(
    clip_id: str,
    archivo_vrma: str,
    *,
    capa: str = "base_posture",
    postura: str = "",
    loop: bool = True,
    tags: list[str] | None = None,
) -> None:
    estado_avatar.ANIMATIONS_DIR.mkdir(parents=True, exist_ok=True)
    if MANIFEST_ANIM.is_file():
        try:
            man = json.loads(MANIFEST_ANIM.read_text(encoding="utf-8"))
        except Exception:
            man = {"version": 1, "defaultFade": 0.48, "postureCooldownSec": 1.6, "clips": {}}
    else:
        man = {"version": 1, "defaultFade": 0.48, "postureCooldownSec": 1.6, "clips": {}}
    clips = man.setdefault("clips", {})
    prev = clips.get(clip_id) or {}
    clips[clip_id] = {
        **prev,
        "file": archivo_vrma,
        "layer": capa or prev.get("layer") or "base_posture",
        "posture": postura or prev.get("posture") or ("custom" if capa == "base_posture" else ""),
        "loop": bool(loop),
        "fade": prev.get("fade", 0.48),
        "tags": sorted(set((prev.get("tags") or []) + (tags or [clip_id.replace("_", " ")]))),
    }
    man["version"] = int(man.get("version", 1)) + 1
    MANIFEST_ANIM.write_text(json.dumps(man, indent=2, ensure_ascii=False), encoding="utf-8")


def _importar_animacion(
    ruta_origen: str,
    *,
    clip_id: str = "",
    capa: str = "base_posture",
    postura: str = "",
    loop: bool = True,
    smooth_sigma: float = 1.25,
    tags: list[str] | None = None,
    reproducir: bool = False,
) -> dict[str, Any]:
    src = Path(ruta_origen).expanduser()
    if not src.is_file():
        return {"status": "error", "mensaje": f"No existe el archivo de animación: {src}"}
    ext = src.suffix.lower()
    if ext not in EXTS_ANIM:
        return {
            "status": "error",
            "mensaje": f"Formato no soportado ({src.suffix}). Usa archivos .vrma, .bvh o .vmd exportados de XR Animator.",
        }
    estado_avatar.ANIMATIONS_DIR.mkdir(parents=True, exist_ok=True)
    cid = (clip_id or src.stem).strip().lower().replace(" ", "_")

    info_conv: dict[str, Any] = {}
    if ext == ".bvh":
        dst = estado_avatar.ANIMATIONS_DIR / f"{cid}.vrma"
        info_conv = vrma_converter.convertir_bvh_a_vrma(
            src,
            dst,
            smooth_sigma=smooth_sigma,
            loop=loop,
            nombre_clip=cid,
        )
    elif ext == ".vrma":
        dst = estado_avatar.ANIMATIONS_DIR / f"{cid}.vrma"
        shutil.copy2(src, dst)
        if smooth_sigma > 0.05 or loop:
            info_conv = vrma_converter.suavizar_vrma_existente(
                dst, smooth_sigma=smooth_sigma, loop=loop
            )
    else:
        dst = estado_avatar.ANIMATIONS_DIR / src.name
        shutil.copy2(src, dst)

    if dst.suffix.lower() == ".vrma":
        _registrar_en_manifest(
            cid,
            dst.name,
            capa=capa,
            postura=postura,
            loop=loop,
            tags=tags,
        )

    cmd = None
    if reproducir:
        cmd = estado_avatar.fijar_comando_avatar(animacion=cid if dst.suffix.lower() == ".vrma" else dst.name)
    return {
        "status": "ok",
        "clip_id": cid,
        "archivo": dst.name,
        "ruta_destino": str(dst),
        "conversion": info_conv,
        "comando": cmd,
        "mensaje": f"Animación '{cid}' ({dst.name}) importada, suavizada (sigma={smooth_sigma}) y registrada en animations_manifest.json.",
    }


def ejecutar(
    entrada: str = "",
    parametros: dict[str, Any] | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Punto de entrada estándar invocado por dynamic_runner de Atenea."""
    params = dict(parametros or {})
    accion = str(params.get("accion") or "").strip().lower()
    entrada_str = str(entrada or "").strip()

    # Inferencia intuitiva de acción si no se pasó explícitamente
    entrada_norm = "".join(
        c for c in unicodedata.normalize("NFKD", entrada_str.lower()) if not unicodedata.combining(c)
    )
    if not accion:
        if entrada_str and Path(entrada_str).suffix.lower() in EXTS_ANIM:
            accion = "importar_animacion"
        elif any(k in entrada_norm for k in ("clona", "descarga", "instala")):
            accion = "clonar"
        elif any(k in entrada_norm for k in ("abre", "abrir", "open", "lanza", "launch", "inicia", "start", "ejecuta", "web")):
            accion = "abrir"
        elif any(k in entrada_norm for k in ("lista", "animaciones", "clips")):
            accion = "listar_animaciones"
        else:
            accion = "estado"

    if accion == "clonar":
        return _clonar_repo()

    if accion == "abrir":
        local_html = DIR_REPO / "XR_Animator.html"
        objetivo = LOCAL_HTTP_URL if local_html.is_file() else WEB_APP_URL
        if bool(params.get("abrir_navegador", True)):
            try:
                webbrowser.open(objetivo)
            except Exception:
                pass
        return {
            "status": "ok",
            "url": objetivo,
            "local": local_html.is_file(),
            "mensaje": f"XR Animator abierto en {objetivo}.",
        }

    if accion == "importar_animacion":
        ruta = str(params.get("ruta") or entrada_str).strip()
        return _importar_animacion(
            ruta,
            clip_id=str(params.get("clip_id") or "").strip(),
            capa=str(params.get("capa") or "base_posture").strip(),
            postura=str(params.get("postura") or "").strip(),
            loop=bool(params.get("loop", True)),
            smooth_sigma=float(params.get("smooth_sigma", 1.25)),
            tags=list(params.get("tags") or []) if isinstance(params.get("tags"), list) else None,
            reproducir=bool(params.get("reproducir", False)),
        )

    if accion == "suavizar_vrma":
        ruta = str(params.get("ruta") or entrada_str).strip()
        cand = Path(ruta)
        if not cand.is_file():
            cand = estado_avatar.ANIMATIONS_DIR / ruta
        if not cand.is_file():
            return {"status": "error", "mensaje": f"No se encontró el .vrma: {ruta}"}
        return vrma_converter.suavizar_vrma_existente(
            cand,
            smooth_sigma=float(params.get("smooth_sigma", 1.25)),
            loop=bool(params.get("loop", False)),
        )

    if accion == "reproducir_animacion":
        nombre = str(params.get("animacion") or entrada_str).strip()
        if not nombre:
            return {
                "status": "error",
                "mensaje": "Indica el nombre del archivo .vrma/.bvh/.vmd a reproducir.",
                "animaciones": estado_avatar.listar_animaciones_disponibles(),
            }
        cmd = estado_avatar.fijar_comando_avatar(animacion=nombre)
        return {
            "status": "ok",
            "comando": cmd,
            "mensaje": f"Animación '{nombre}' enviada al avatar.",
        }

    if accion == "listar_animaciones":
        clips = estado_avatar.listar_animaciones_disponibles()
        return {
            "status": "ok",
            "total": len(clips),
            "animaciones": clips,
        }

    clips = estado_avatar.listar_animaciones_disponibles()
    return {
        "status": "ok",
        "repo_url": REPO_URL,
        "web_url": WEB_APP_URL,
        "clonado_localmente": (DIR_REPO / ".git").exists(),
        "ruta_repo": str(DIR_REPO),
        "ruta_animaciones": str(estado_avatar.ANIMATIONS_DIR),
        "animaciones_importadas": clips,
        "mensaje": (
            f"Skill XR Animator activa (categoría: control_esfera_avatar). "
            f"Repo local: {'sí' if (DIR_REPO / '.git').exists() else 'no (puedes usar accion=clonar o accion=abrir)'}; "
            f"animaciones importadas: {len(clips)}."
        ),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Adaptador XR Animator para Atenea")
    parser.add_argument("--entrada", default="", help="Ruta de animación o instrucción")
    parser.add_argument("--params", default="{}", help="JSON con parámetros")
    args = parser.parse_args()
    try:
        p_dict = json.loads(args.params)
    except Exception:
        p_dict = {}
    print(json.dumps(ejecutar(entrada=args.entrada, parametros=p_dict), ensure_ascii=False))
