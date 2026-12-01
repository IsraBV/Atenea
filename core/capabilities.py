"""Registro de Capacidades de la App Atenea y Detector Proactivo de Brechas.

Permite a Atenea saber qué visores UI, runtimes y capacidades tiene realmente
implementados en la aplicación, y deducir proactivamente cuando una skill o
resultado necesita una capacidad/visor que todavía no existe o está fallando.

Ejemplo: si una skill genera modelos 3D (`.glb`), audio (`.wav`), gráficos
interactivos (`.html`) o video (`.mp4`), Atenea comprueba si tiene un visor
funcional en la app y, si no lo tiene, propone al usuario mejorar la app de
Atenea en Modo Seguro.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import importlib.util
from pathlib import Path
import shutil
import sys
from typing import Any

RAIZ_APP = Path(__file__).resolve().parent.parent


@dataclass
class CapacidadApp:
    """Describe una capacidad concreta de la app Atenea."""

    id: str
    categoria: str  # "visor_ui" | "runtime" | "hardware"
    nombre: str
    disponible: bool
    extensiones: list[str] = field(default_factory=list)
    componente: str = ""
    detalle: str = ""

    def a_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class BrechaCapacidad:
    """Brecha detectada entre lo que necesita una skill/tarea y lo que tiene Atenea."""

    tipo: str  # "visor_faltante" | "runtime_faltante" | "hardware_faltante" | "dependencia_faltante"
    capacidad_id: str
    nombre: str
    motivo: str
    extensiones_afectadas: list[str] = field(default_factory=list)
    puede_mejorar_app: bool = False
    propuesta_usuario: str = ""

    def a_dict(self) -> dict[str, Any]:
        return asdict(self)


# Mapa declarativo de extensiones de artefactos -> visor UI esperado en Atenea
_CATALOGO_VISORES: list[dict[str, Any]] = [
    {
        "id": "visor_3d",
        "nombre": "Visor 3D interactivo",
        "extensiones": [".glb", ".gltf", ".obj", ".stl", ".ply"],
        "componente": "app/ui/visor_3d.py",
    },
    {
        "id": "visor_imagen",
        "nombre": "Visor de imágenes en chat",
        "extensiones": [".png", ".jpg", ".jpeg", ".webp", ".gif"],
        "componente": "app/ui/chat_view.py",
    },
    {
        "id": "visor_markdown",
        "nombre": "Renderizador de texto/Markdown",
        "extensiones": [".md", ".txt", ".json"],
        "componente": "app/ui/chat_view.py",
    },
    {
        "id": "visor_pdf",
        "nombre": "Visor integrado de PDF",
        "extensiones": [".pdf"],
        "componente": "app/ui/visor_pdf.py",
    },
    {
        "id": "reproductor_audio",
        "nombre": "Reproductor integrado de audio",
        "extensiones": [".wav", ".mp3", ".ogg", ".flac"],
        "componente": "app/ui/visor_audio.py",
    },
    {
        "id": "visor_video",
        "nombre": "Reproductor integrado de video",
        "extensiones": [".mp4", ".webm", ".mkv", ".mov"],
        "componente": "app/ui/visor_video.py",
    },
    {
        "id": "visor_html",
        "nombre": "Visor interactivo HTML/SVG/Gráficos",
        "extensiones": [".html", ".svg"],
        "componente": "app/ui/visor_html.py",
    },
    {
        "id": "visor_tabla",
        "nombre": "Visor de tablas y datos (CSV/Excel)",
        "extensiones": [".csv", ".xlsx"],
        "componente": "app/ui/visor_tabla.py",
    },
]


def _tiene_modulo(nombre: str) -> bool:
    try:
        return importlib.util.find_spec(nombre) is not None
    except Exception:
        return False


def _tiene_cuda() -> tuple[bool, str]:
    if not _tiene_modulo("torch"):
        return False, "PyTorch no instalado"
    try:
        import torch  # type: ignore

        if torch.cuda.is_available():
            return True, f"CUDA disponible ({torch.cuda.get_device_name(0)})"
        return False, "PyTorch instalado solo con soporte CPU"
    except Exception as exc:
        return False, f"No se pudo comprobar CUDA: {exc}"


def obtener_capacidades_app(*, raiz: Path | None = None) -> dict[str, CapacidadApp]:
    """Inspecciona en tiempo real qué visores UI y runtimes tiene disponibles Atenea."""
    base = (raiz or RAIZ_APP).resolve()
    capacidades: dict[str, CapacidadApp] = {}

    for item in _CATALOGO_VISORES:
        comp_path = base / item["componente"]
        disponible = comp_path.is_file()
        detalle = "Componente implementado en la app" if disponible else "Aún no existe en la app"
        if item["id"] == "visor_3d" and disponible:
            # Verificar además que el visor 3D use carga ES-module correcta
            try:
                contenido = comp_path.read_text(encoding="utf-8", errors="ignore")
                if 'type="module"' not in contenido:
                    disponible = False
                    detalle = "Visor 3D presente pero con script ES-module roto"
            except Exception:
                pass
        capacidades[item["id"]] = CapacidadApp(
            id=item["id"],
            categoria="visor_ui",
            nombre=item["nombre"],
            disponible=disponible,
            extensiones=list(item["extensiones"]),
            componente=item["componente"],
            detalle=detalle,
        )

    # Runtimes del sistema
    for rt_id, binario, nombre in (
        ("runtime_python", sys.executable, f"Python {sys.version_info.major}.{sys.version_info.minor}"),
        ("runtime_git", "git", "Git CLI"),
        ("runtime_node", "node", "Node.js"),
        ("runtime_ffmpeg", "ffmpeg", "FFmpeg"),
        ("runtime_docker", "docker", "Docker"),
    ):
        encontrado = True if rt_id == "runtime_python" else bool(shutil.which(binario))
        capacidades[rt_id] = CapacidadApp(
            id=rt_id,
            categoria="runtime",
            nombre=nombre,
            disponible=encontrado,
            detalle="Disponible" if encontrado else f"Binario '{binario}' no encontrado en PATH",
        )

    cuda_ok, cuda_det = _tiene_cuda()
    capacidades["hardware_cuda"] = CapacidadApp(
        id="hardware_cuda",
        categoria="hardware",
        nombre="Aceleración GPU (CUDA)",
        disponible=cuda_ok,
        detalle=cuda_det,
    )

    return capacidades


def deducir_visor_para_extension(extension: str) -> dict[str, Any] | None:
    ext = extension.lower().strip()
    if ext and not ext.startswith("."):
        ext = f".{ext}"
    for item in _CATALOGO_VISORES:
        if ext in item["extensiones"]:
            return item
    return None


def analizar_brechas_capacidad(
    *,
    extensiones_salida: list[str] | None = None,
    runtimes_requeridos: list[str] | None = None,
    requiere_cuda: bool = False,
    nombre_contexto: str = "esta función",
    raiz: Path | None = None,
) -> list[BrechaCapacidad]:
    """Compara lo que requiere una skill/artefacto con las capacidades reales de Atenea."""
    caps = obtener_capacidades_app(raiz=raiz)
    brechas: list[BrechaCapacidad] = []
    visores_vistos: set[str] = set()

    for ext in extensiones_salida or []:
        meta = deducir_visor_para_extension(ext)
        if not meta:
            continue
        vid = meta["id"]
        if vid in visores_vistos:
            continue
        visores_vistos.add(vid)
        cap = caps.get(vid)
        if cap is None or not cap.disponible:
            exts_str = ", ".join(meta["extensiones"][:3])
            propuesta = (
                f"Oye, me gustaría mostrarte el resultado de {nombre_contexto} ({exts_str}), "
                f"pero no puedo mostrártelo porque aún no tengo un {meta['nombre'].lower()} "
                f"funcional en la app. ¿Quieres que mejore la app de Atenea en Modo Seguro para "
                f"implementar un {meta['nombre'].lower()} y mostrar esos archivos ahí?"
            )
            brechas.append(
                BrechaCapacidad(
                    tipo="visor_faltante",
                    capacidad_id=vid,
                    nombre=meta["nombre"],
                    motivo=cap.detalle if cap else f"No existe {meta['componente']} en la app.",
                    extensiones_afectadas=list(meta["extensiones"]),
                    puede_mejorar_app=True,
                    propuesta_usuario=propuesta,
                )
            )

    for rt in runtimes_requeridos or []:
        rt_key = f"runtime_{rt.lower().strip()}"
        cap = caps.get(rt_key)
        if cap is not None and not cap.disponible:
            brechas.append(
                BrechaCapacidad(
                    tipo="runtime_faltante",
                    capacidad_id=rt_key,
                    nombre=cap.nombre,
                    motivo=cap.detalle,
                    puede_mejorar_app=False,
                    propuesta_usuario=(
                        f"{nombre_contexto} requiere {cap.nombre}, pero no está instalado en tu sistema."
                    ),
                )
            )

    if requiere_cuda:
        cap_cuda = caps.get("hardware_cuda")
        if cap_cuda and not cap_cuda.disponible:
            brechas.append(
                BrechaCapacidad(
                    tipo="hardware_faltante",
                    capacidad_id="hardware_cuda",
                    nombre="GPU con CUDA",
                    motivo=cap_cuda.detalle,
                    puede_mejorar_app=False,
                    propuesta_usuario=(
                        f"{nombre_contexto} funciona mejor con GPU CUDA ({cap_cuda.detalle}). "
                        "Puedo adaptarla para ejecutar una alternativa ligera en CPU."
                    ),
                )
            )

    return brechas


def verificar_artefacto_mostrable(
    ruta_archivo: str | Path,
    *,
    nombre_contexto: str = "el resultado",
    raiz: Path | None = None,
) -> BrechaCapacidad | None:
    """Comprueba en tiempo de ejecución si Atenea tiene cómo mostrar un archivo generado."""
    ext = Path(ruta_archivo).suffix.lower()
    if not ext:
        return None
    brechas = analizar_brechas_capacidad(
        extensiones_salida=[ext],
        nombre_contexto=nombre_contexto,
        raiz=raiz,
    )
    return brechas[0] if brechas else None


def resumen_capacidades_texto(*, raiz: Path | None = None) -> str:
    """Devuelve un resumen corto de capacidades para inyectar en el contexto del cerebro."""
    caps = obtener_capacidades_app(raiz=raiz)
    disponibles = [c.nombre for c in caps.values() if c.categoria == "visor_ui" and c.disponible]
    faltantes = [c.nombre for c in caps.values() if c.categoria == "visor_ui" and not c.disponible]
    texto = (
        f"Visores UI activos en Atenea: {', '.join(disponibles) or 'solo texto'}. "
        f"Visores aún no implementados: {', '.join(faltantes) or 'ninguno'}."
    )
    # Mapa derivado del AST, no escrito a mano: el cerebro sabe dónde buscar
    # aunque aparezca un módulo nuevo. Si hay raíz temporal (tests), se calcula
    # en memoria y no se escribe nada.
    try:
        from core import mapa_app

        base = Path(raiz).resolve() if raiz else mapa_app.RAIZ
        destino = (
            base / "config" / "mapa_app.json"
            if raiz else mapa_app.MAPA_POR_DEFECTO
        )
        texto += " " + mapa_app.resumen_mapa_app_texto(
            base=base, destino=destino, max_items=10
        )
    except Exception:  # el resumen de capacidades nunca debe tumbar el prompt
        pass
    return texto
