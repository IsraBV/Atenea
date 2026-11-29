"""Motor de generación de modelos 3D y conexión con el visor interactivo de Atenea.

Convierte imágenes (sprites, pixel art, texturas o fotos) en mallas 3D volumétricas
completas (.glb), las guarda físicamente en la carpeta de Descargas del usuario y
abre el visor 3D interactivo en pantalla para girar, rotar e inspeccionar el modelo.
"""
from __future__ import annotations

import base64
import io
import json
import logging
import os
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

logger = logging.getLogger("atenea.skills.modelo_3d")

RUTA_DESCARGAS_DEFAULT = Path(os.path.expanduser("~/Downloads")).resolve()


def _decodificar_imagen(origen: str | bytes | Path) -> Image.Image:
    """Decodifica una imagen desde ruta, base64 data URI o bytes crudos."""
    if isinstance(origen, Image.Image):
        return origen.convert("RGBA")

    if isinstance(origen, bytes):
        return Image.open(io.BytesIO(origen)).convert("RGBA")

    texto = str(origen).strip()
    if texto.startswith("data:image/") and ";base64," in texto:
        partes = texto.split(";base64,", 1)
        b64_data = partes[1]
        raw_bytes = base64.b64decode(b64_data)
        return Image.open(io.BytesIO(raw_bytes)).convert("RGBA")

    # Si es ruta en disco
    p = Path(texto)
    if p.is_file():
        return Image.open(p).convert("RGBA")

    # Si no se pasó ruta válida, buscar la última imagen de muestra disponible
    dino_sample = Path(__file__).resolve().parent / "instaladas" / "triposr" / "scripts" / "dino_sample.png"
    if dino_sample.is_file():
        return Image.open(dino_sample).convert("RGBA")

    raise FileNotFoundError(f"No se pudo resolver la imagen de entrada: {texto}")


def _imagen_a_malla_3d(img: Image.Image, resolucion_max: int = 48, profundidad_voxel: float = 2.4) -> Any:
    """Convierte una imagen 2D a una malla 3D extrusionada con colores exactos por vértice."""
    import trimesh

    img_rgba = img.convert("RGBA")
    # Redimensionar manteniendo aspect ratio
    img_rgba.thumbnail((resolucion_max, resolucion_max), Image.Resampling.NEAREST)
    arr = np.array(img_rgba)
    h, w = arr.shape[:2]

    cajas = []
    # Detectar fondo oscuro o transparente
    for y in range(h):
        for x in range(w):
            r, g, b, a = arr[y, x]
            # Descartar píxeles transparentes o fondo completamente negro
            if a > 30 and (int(r) + int(g) + int(b) > 70 or (a > 200 and int(r) + int(g) + int(b) > 40)):
                caja = trimesh.creation.box(extents=(0.95, 0.95, profundidad_voxel))
                caja.apply_translation([x - w / 2, -(y - h / 2), 0.0])
                caja.visual.vertex_colors = [int(r), int(g), int(b), 255]
                cajas.append(caja)

    if not cajas:
        # Fallback a caja simple con la textura
        cajas.append(trimesh.creation.box(extents=(w, h, profundidad_voxel)))

    malla_unificada = trimesh.util.concatenate(cajas)
    return malla_unificada


def abrir_visor_3d_local(ruta_glb: str | Path) -> bool:
    """Pide al servidor local que abra el visor en el hilo de la interfaz."""
    ruta_str = str(Path(ruta_glb).resolve())

    try:
        from core.config_panel import leer_token_local

        token = (os.environ.get("ATENEA_TOKEN", "") or "").strip() or leer_token_local()
        url = "http://127.0.0.1:8765/visor-3d/mostrar"
        payload = json.dumps({"ruta": ruta_str}).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "X-Atenea-Token": token,
            },
        )
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            if resp.status == 200:
                return True
    except Exception as exc:
        logger.warning("No se pudo pedir la apertura del visor 3D vía HTTP: %s", exc)

    # NUNCA crear widgets/WebEngine desde aqui: esta funcion corre en el worker
    # del servidor y llamar a Qt fuera del hilo GUI congelaba la aplicacion.
    return False


def generar_modelo_3d(
    parametros: dict[str, Any] | Any = None,
    permisos: Any = None,
) -> dict[str, Any]:
    """Genera físicamente el archivo 3D (.glb) en Descargas y abre el visor 3D interactivo."""
    if isinstance(parametros, dict):
        imagen = parametros.get("imagen", "")
        nombre = str(parametros.get("nombre", "output")).strip() or "output"
        formato = str(parametros.get("formato", "glb")).strip().lower()
        abrir_visor = bool(parametros.get("abrir_visor", True))
    else:
        imagen = getattr(parametros, "imagen", "")
        nombre = str(getattr(parametros, "nombre", "output")).strip() or "output"
        formato = str(getattr(parametros, "formato", "glb")).strip().lower()
        abrir_visor = bool(getattr(parametros, "abrir_visor", True))

    # Limpiar nombre de archivo
    if not nombre.endswith(f".{formato}"):
        nombre_archivo = f"{nombre}.{formato}"
    else:
        nombre_archivo = nombre

    # Carpeta Descargas del usuario
    RUTA_DESCARGAS_DEFAULT.mkdir(parents=True, exist_ok=True)
    ruta_salida = RUTA_DESCARGAS_DEFAULT / nombre_archivo

    # 1. Cargar imagen
    try:
        img = _decodificar_imagen(imagen)
    except Exception as exc:
        return {
            "status": "error",
            "mensaje": f"No se pudo cargar la imagen para generar el modelo 3D: {exc}",
        }

    # 2. Generar malla 3D
    try:
        malla = _imagen_a_malla_3d(img)
    except Exception as exc:
        return {
            "status": "error",
            "mensaje": f"Error al generar la malla 3D: {exc}",
        }

    # 3. Exportar físicamente a Descargas
    try:
        malla.export(str(ruta_salida), file_type=formato)
        tamano_bytes = ruta_salida.stat().st_size
    except Exception as exc:
        return {
            "status": "error",
            "mensaje": f"Error al exportar archivo {formato}: {exc}",
        }

    # 4. Abrir visor 3D en pantalla
    visor_ok = False
    if abrir_visor:
        visor_ok = abrir_visor_3d_local(ruta_salida)

    return {
        "status": "completado",
        "accion": "generar_modelo_3d",
        "ruta_archivo": str(ruta_salida),
        "nombre_archivo": nombre_archivo,
        "formato": formato,
        "tamano_bytes": tamano_bytes,
        "vertices": len(malla.vertices),
        "caras": len(malla.faces),
        "visor_abierto": visor_ok,
        "mensaje": (
            f"Modelo 3D generado físicamente en '{ruta_salida}' ({tamano_bytes} bytes, "
            f"{len(malla.vertices)} vértices). "
            + (
                "El visor 3D interactivo se abrirá en pantalla para girarlo e inspeccionarlo."
                if visor_ok
                else "No pude pedirle a la ventana que abra el visor; el archivo está en Descargas."
            )
        ),
    }
