"""Motor de Autorreparación Profunda en Modo Seguro para Atenea.

Permite a Atenea diagnosticar fallos reales en su propia aplicación, proponer
cambios concretos en su código fuente y ejecutarlos en Modo Seguro con:
1. Alcance estricto: SOLO archivos dentro de la aplicación Atenea (nunca
   secretos, `.env`, `.git`, `.venv` ni archivos fuera de la app).
2. Informe completo previo: qué falló, qué hará (archivos y diff), cómo lo
   hará paso a paso, y solicitud explícita de permiso.
3. Permiso obligatorio no eludible (ni por Modo Desarrollador ni por voz).
4. Modo Seguro transaccional persistente en disco:
   - Respaldo físico antes de tocar cualquier archivo (sobrevive reinicios).
   - Validación automática post-edición (AST/compilación, imports y pytest).
   - Rollback automático inmediato si cualquier validación falla.
   - Recuperación al arranque si una transacción quedó interrumpida.
   - Actualización del manifiesto de integridad solo tras validar con éxito.
"""
from __future__ import annotations

import ast
from dataclasses import asdict, dataclass, field
import difflib
import hashlib
import json
import logging
import os
from pathlib import Path
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from typing import Any

from core import descubrimiento, integrity
from core.code_guardrails import (
    ErrorGuardrail,
    ParcheBloque,
    aplicar_parches_texto,
    compactar_error_literal,
    evaluar_guardarrailes,
    resolver_python,
)

logger = logging.getLogger("atenea.autoreparacion")

RAIZ_APP = Path(__file__).resolve().parent.parent
_MIN_LINEAS_EXIGIR_PARCHE = 20

# Rutas o patrones que JAMÁS puede leer/modificar la autorreparación
_SEGMENTOS_PROHIBIDOS = frozenset({
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "node_modules",
    "checkpoints",
})
_NOMBRES_PROHIBIDOS = frozenset({
    ".env",
    ".env.local",
    ".env.production",
    "memoria.db",
    "auditoria.jsonl",
})
_EXTENSIONES_PERMITIDAS = frozenset({
    ".py",
    ".md",
    ".json",
    ".toml",
    ".txt",
    ".html",
    ".css",
    ".js",
    ".yaml",
    ".yml",
    ".qss",
    ".ini",
    ".cfg",
    ".ps1",
    ".bat",
    ".cmd",
    ".ts",
    ".tsx",
    ".jsx",
    ".glsl",
    ".svg",
})


def _dir_estado() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / ".atenea"))
    ruta = base / "Atenea" / "autoreparacion"
    ruta.mkdir(parents=True, exist_ok=True)
    return ruta


def _dir_planes() -> Path:
    p = _dir_estado() / "planes"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _dir_transacciones() -> Path:
    p = _dir_estado() / "transacciones"
    p.mkdir(parents=True, exist_ok=True)
    return p


class ErrorAutorreparacion(Exception):
    """Error controlado del motor de autorreparación."""


def validar_ruta_app(ruta: str | Path, *, raiz: Path | None = None) -> Path:
    """Valida que la ruta pertenezca exclusivamente al código de la app Atenea."""
    base = (raiz or RAIZ_APP).resolve()
    candidata = Path(ruta)
    if not candidata.is_absolute():
        candidata = base / candidata
    resuelta = candidata.resolve()

    try:
        rel = resuelta.relative_to(base)
    except ValueError as exc:
        raise ErrorAutorreparacion(
            f"Ruta fuera de la app de Atenea (bloqueada por Modo Seguro): {ruta}"
        ) from exc

    partes = rel.parts
    if not partes:
        raise ErrorAutorreparacion("No se puede operar directamente sobre la raíz de la app.")

    for parte in partes:
        low = parte.lower()
        if low in _SEGMENTOS_PROHIBIDOS or low in _NOMBRES_PROHIBIDOS:
            raise ErrorAutorreparacion(
                f"Ruta protegida no modificable por autorreparación: {rel.as_posix()}"
            )
        if low.startswith(".env") or "token" in low or "secret" in low or "password" in low:
            raise ErrorAutorreparacion(
                f"Archivo sensible bloqueado por Modo Seguro: {rel.as_posix()}"
            )

    if resuelta.suffix.lower() not in _EXTENSIONES_PERMITIDAS:
        raise ErrorAutorreparacion(
            f"Extensión no permitida para autorreparación: {resuelta.suffix or '(sin extensión)'}"
        )

    return resuelta


def _hash_archivo(ruta: Path) -> str:
    if not ruta.is_file():
        return "AUSENTE"
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


@contextmanager
def _entorno_validacion_aislado():
    """Entorno limpio para los subprocesos de validación (imports y pytest).

    Si un subproceso hereda el ``LOCALAPPDATA`` real, al importar la app puede
    ejecutar ``verificar_recuperacion_arranque()``, ver nuestra transacción en
    estado ``aplicando`` y revertir el archivo JUSTO antes de que la validación
    termine. El plan quedaría marcado como "completado" sin ningún cambio.
    """
    entorno = os.environ.copy()
    with tempfile.TemporaryDirectory(prefix="atenea_validacion_") as temporal:
        entorno["LOCALAPPDATA"] = temporal
        entorno["ATENEA_BITACORA_PATH"] = str(Path(temporal) / "bitacora.jsonl")
        yield entorno


def leer_codigo_app(
    ruta_relativa: str,
    *,
    inicio: int = 1,
    fin: int = 200,
    buscar: str = "",
    raiz: Path | None = None,
) -> dict[str, Any]:
    """Lee de forma segura un fragmento de código dentro de la app Atenea.

    Con ``buscar`` localiza el literal exacto y devuelve un tramo centrado en él.
    ``contenido`` es texto CRUDO (sin números de línea) para poder copiarlo
    literalmente como ``buscar`` de un cambio; ``contenido_numerado`` es solo
    referencia visual para el modelo.
    """
    ruta = validar_ruta_app(ruta_relativa, raiz=raiz)
    if not ruta.is_file():
        raise ErrorAutorreparacion(f"Archivo no encontrado en la app: {ruta_relativa}")
    lineas = ruta.read_text(encoding="utf-8", errors="replace").splitlines()
    total = len(lineas)
    rel = ruta.relative_to((raiz or RAIZ_APP).resolve()).as_posix()
    from core import progreso

    progreso.registrar_actividad(
        "archivo_leido",
        "Leyó código de Atenea",
        recurso=rel,
        detalle=f"líneas 1-{total}",
    )
    consulta = str(buscar or "").strip()
    coincidencias: list[int] = []
    if consulta:
        for numero, linea in enumerate(lineas, 1):
            if consulta.lower() in linea.lower():
                coincidencias.append(numero)
        if not coincidencias:
            return {
                "ruta_relativa": rel,
                "total_lineas": total,
                "inicio": 0,
                "fin": 0,
                "buscar": consulta,
                "coincidencias": [],
                "contenido": "",
                "contenido_numerado": "",
                "mensaje": f"No se encontró '{consulta}' en {rel}.",
            }
        ini = max(1, coincidencias[0] - 8)
        hasta = min(total, max(coincidencias[-1] + 8, ini))
    else:
        ini = max(1, int(inicio))
        hasta = min(total, max(ini, int(fin)))
    crudo = "\n".join(lineas[ini - 1:hasta])
    numerado = "\n".join(f"{i}: {lineas[i - 1]}" for i in range(ini, hasta + 1))
    return {
        "ruta_relativa": rel,
        "total_lineas": total,
        "inicio": ini,
        "fin": hasta,
        "buscar": consulta,
        "coincidencias": coincidencias,
        "contenido": crudo,
        "contenido_numerado": numerado,
    }


def _puntaje_coincidencia(linea: str, termino: str, rel: str) -> int:
    """Mismo ranking que para proyectos; se mantiene por compatibilidad interna."""
    return descubrimiento.puntaje_coincidencia(linea, termino, rel)


def buscar_en_codigo_app(
    consulta: str,
    *,
    raiz: Path | None = None,
    max_resultados: int = 20,
) -> dict[str, Any]:
    """Descubre en qué archivos de Atenea vive un literal, sin conocer la ruta.

    Solo lectura y solo dentro de la app: aplica ``validar_ruta_app`` a cada
    archivo y usa el mismo ranking que la exploración de proyectos del usuario.
    """
    base = (raiz or RAIZ_APP).resolve()

    def permitida(ruta: Path) -> bool:
        try:
            validar_ruta_app(ruta, raiz=base)
        except ErrorAutorreparacion:
            return False
        return True

    try:
        datos = descubrimiento.buscar(
            consulta,
            raiz=base,
            extensiones=set(_EXTENSIONES_PERMITIDAS),
            max_resultados=max_resultados,
            validar=permitida,
        )
    except ValueError as exc:
        raise ErrorAutorreparacion(str(exc)) from exc
    datos["mensaje"] = datos["mensaje"].replace("bajo", "en la app Atenea")
    rutas = [
        str(archivo.get("ruta_relativa") or "")
        for archivo in datos.get("archivos", [])
        if isinstance(archivo, dict) and archivo.get("ruta_relativa")
    ]
    from core import progreso

    progreso.registrar_actividad(
        "busqueda_codigo",
        f"Buscó código de Atenea: {str(consulta)[:100]}",
        recurso="Atenea",
        detalle=", ".join(rutas[:30])
        + (f", y {len(rutas) - 30} archivo(s) más" if len(rutas) > 30 else ""),
    )
    return datos


@dataclass
class CambioArchivo:
    """Describe un cambio concreto sobre un archivo de la app Atenea."""

    ruta_relativa: str
    operacion: str  # "editar" | "crear" | "reemplazar" | "eliminar"
    descripcion: str
    buscar: str = ""
    reemplazo: str = ""
    contenido_nuevo: str = ""
    permitir_reemplazo_completo: bool = False
    firmas_protegidas: list[str] = field(default_factory=list)
    prohibidos: list[str] = field(default_factory=list)
    etiquetas_contrato: list[str] = field(default_factory=list)
    max_lineas_cambiadas: int | None = None

    def a_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def desde_dict(cls, data: dict[str, Any]) -> "CambioArchivo":
        max_lin = data.get("max_lineas_cambiadas")
        return cls(
            ruta_relativa=str(data.get("ruta_relativa", "")).strip(),
            operacion=str(data.get("operacion", "editar")).strip().lower(),
            descripcion=str(data.get("descripcion", "")).strip(),
            buscar=str(data.get("buscar", "")),
            reemplazo=str(data.get("reemplazo", "")),
            contenido_nuevo=str(data.get("contenido_nuevo", "")),
            permitir_reemplazo_completo=bool(data.get("permitir_reemplazo_completo", False)),
            firmas_protegidas=[str(x) for x in (data.get("firmas_protegidas") or ()) if str(x)],
            prohibidos=[str(x) for x in (data.get("prohibidos") or ()) if str(x)],
            etiquetas_contrato=[str(x) for x in (data.get("etiquetas_contrato") or ()) if str(x)],
            max_lineas_cambiadas=int(max_lin) if max_lin is not None else None,
        )


@dataclass
class PlanAutorreparacion:
    """Plan completo de autorreparación o mejora interna en Modo Seguro."""

    plan_id: str
    tipo: str  # "reparacion" | "mejora_app"
    titulo: str
    que_fallo: str
    que_hara: str
    como_lo_hara: list[str]
    cambios: list[CambioArchivo]
    pruebas_validar: list[str] = field(default_factory=list)
    modo_seguro: bool = True
    estado: str = "pendiente_permiso"
    creado_en: float = field(default_factory=time.time)
    hashes_base: dict[str, str] = field(default_factory=dict)
    diffs_previos: dict[str, str] = field(default_factory=dict)
    resultado_ejecucion: dict[str, Any] = field(default_factory=dict)

    def a_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["cambios"] = [c.a_dict() for c in self.cambios]
        return data

    @classmethod
    def desde_dict(cls, data: dict[str, Any]) -> "PlanAutorreparacion":
        return cls(
            plan_id=str(data["plan_id"]),
            tipo=str(data.get("tipo", "reparacion")),
            titulo=str(data.get("titulo", "Autorreparación de Atenea")),
            que_fallo=str(data.get("que_fallo", "")),
            que_hara=str(data.get("que_hara", "")),
            como_lo_hara=list(data.get("como_lo_hara", [])),
            cambios=[CambioArchivo.desde_dict(c) for c in data.get("cambios", [])],
            pruebas_validar=list(data.get("pruebas_validar", [])),
            modo_seguro=bool(data.get("modo_seguro", True)),
            estado=str(data.get("estado", "pendiente_permiso")),
            creado_en=float(data.get("creado_en", time.time())),
            hashes_base=dict(data.get("hashes_base", {})),
            diffs_previos=dict(data.get("diffs_previos", {})),
            resultado_ejecucion=dict(data.get("resultado_ejecucion", {})),
        )


def _simular_cambio(cambio: CambioArchivo, *, raiz: Path) -> tuple[str, str]:
    """Valida el cambio sin escribir en disco y devuelve (contenido_actual, contenido_final)."""
    ruta = validar_ruta_app(cambio.ruta_relativa, raiz=raiz)
    op = cambio.operacion
    if op not in {"editar", "crear", "reemplazar", "eliminar"}:
        raise ErrorAutorreparacion(f"Operación no soportada: {op}")

    if ruta.is_file():
        try:
            actual = ruta.read_bytes().decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ErrorAutorreparacion(
                f"El archivo no es texto UTF-8 válido: {cambio.ruta_relativa}"
            ) from exc
    else:
        actual = ""

    modo_guard = "parche"
    if op == "crear":
        if ruta.is_file():
            raise ErrorAutorreparacion(
                f"El archivo ya existe ({cambio.ruta_relativa}); usa 'editar' o 'reemplazar'."
            )
        final = cambio.contenido_nuevo
        modo_guard = "crear"
    elif op == "reemplazar":
        # Si el modelo escribió "reemplazar" pensando en search-and-replace de un bloque
        # (pasando `buscar` y sin `contenido_nuevo`), tratarlo de forma segura como "editar".
        if cambio.buscar and not cambio.contenido_nuevo:
            if not ruta.is_file():
                raise ErrorAutorreparacion(f"No existe el archivo a editar: {cambio.ruta_relativa}")
            try:
                final = aplicar_parches_texto(
                    actual,
                    [ParcheBloque(buscar=cambio.buscar, reemplazar=cambio.reemplazo)],
                )
            except ErrorGuardrail as exc:
                raise ErrorAutorreparacion(f"{cambio.ruta_relativa}: {exc}") from exc
            modo_guard = "parche"
        else:
            if not cambio.contenido_nuevo.strip() and actual.strip():
                raise ErrorAutorreparacion(
                    f"Bloqueado por Modo Seguro: 'reemplazar' con contenido vacío borraría todo "
                    f"{cambio.ruta_relativa}. Usa operacion='editar' con 'buscar' y 'reemplazo'."
                )
            if (
                ruta.is_file()
                and not cambio.permitir_reemplazo_completo
                and (
                    ruta.name.lower() == "pubspec.yaml"
                    or len(actual.splitlines()) >= _MIN_LINEAS_EXIGIR_PARCHE
                )
            ):
                raise ErrorAutorreparacion(
                    f"Bloqueado por Modo Seguro: reescritura completa rechazada para archivo "
                    f"existente '{cambio.ruta_relativa}'. Usa operacion='editar' con 'buscar' y "
                    "'reemplazo' (o habilita permitir_reemplazo_completo=True)."
                )
            final = cambio.contenido_nuevo
            modo_guard = "reemplazar" if cambio.permitir_reemplazo_completo else "parche"
    elif op == "eliminar":
        if not ruta.is_file():
            raise ErrorAutorreparacion(f"No existe el archivo a eliminar: {cambio.ruta_relativa}")
        final = ""
    else:  # editar
        if not ruta.is_file():
            raise ErrorAutorreparacion(f"No existe el archivo a editar: {cambio.ruta_relativa}")
        if not cambio.buscar:
            raise ErrorAutorreparacion(
                f"El cambio 'editar' en {cambio.ruta_relativa} requiere texto 'buscar'."
            )
        try:
            final = aplicar_parches_texto(
                actual,
                [ParcheBloque(buscar=cambio.buscar, reemplazar=cambio.reemplazo)],
            )
        except ErrorGuardrail as exc:
            raise ErrorAutorreparacion(f"{cambio.ruta_relativa}: {exc}") from exc
        modo_guard = "parche"

    # Guardarrailes deterministicos compartidos (diff, firmas, prohibidos + promovidas, sintaxis)
    if op != "eliminar":
        rel_posix = ruta.relative_to(raiz.resolve()).as_posix()
        res_guard = evaluar_guardarrailes(
            contenido_original=actual,
            contenido_final=final,
            ruta_relativa=rel_posix,
            modo=modo_guard,
            etiquetas_contrato=cambio.etiquetas_contrato,
            prohibidos_extra=cambio.prohibidos,
            firmas_protegidas=cambio.firmas_protegidas,
            max_lineas_cambiadas=cambio.max_lineas_cambiadas,
            max_ratio_cambio=0.55 if modo_guard == "parche" else None,
        )
        if not res_guard.ok:
            detalle = "; ".join(
                f"[{h.codigo}]" + (f" L{h.linea}" if h.linea else "") + f": {h.mensaje}"
                for h in res_guard.hallazgos
                if h.severidad == "error"
            )
            raise ErrorAutorreparacion(
                f"Cambio rechazado por guardarrailes en {cambio.ruta_relativa}: {detalle}"
            )

    return actual, final


def _generar_diff(ruta_relativa: str, actual: str, final: str, max_lineas: int = 45) -> str:
    lineas = list(
        difflib.unified_diff(
            actual.splitlines(),
            final.splitlines(),
            fromfile=f"a/{ruta_relativa}",
            tofile=f"b/{ruta_relativa}",
            lineterm="",
            n=2,
        )
    )
    if len(lineas) > max_lineas:
        lineas = lineas[:max_lineas] + [f"... ({len(lineas) - max_lineas} líneas más)"]
    return "\n".join(lineas)


def _guardar_plan(plan: PlanAutorreparacion) -> Path:
    ruta = _dir_planes() / f"{plan.plan_id}.json"
    ruta.write_text(json.dumps(plan.a_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return ruta


def cargar_plan(plan_id: str) -> PlanAutorreparacion | None:
    ruta = _dir_planes() / f"{plan_id}.json"
    if not ruta.is_file():
        return None
    try:
        return PlanAutorreparacion.desde_dict(json.loads(ruta.read_text(encoding="utf-8")))
    except Exception as exc:
        logger.warning("No se pudo cargar plan %s: %s", plan_id, exc)
        return None


def listar_planes(limite: int = 20) -> list[dict[str, Any]]:
    archivos = sorted(
        _dir_planes().glob("*.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )[:limite]
    salida: list[dict[str, Any]] = []
    for a in archivos:
        try:
            data = json.loads(a.read_text(encoding="utf-8"))
            salida.append({
                "plan_id": data.get("plan_id"),
                "tipo": data.get("tipo"),
                "titulo": data.get("titulo"),
                "estado": data.get("estado"),
                "creado_en": data.get("creado_en"),
                "archivos": [c.get("ruta_relativa") for c in data.get("cambios", [])],
            })
        except Exception:
            continue
    return salida


def proponer_plan(
    *,
    titulo: str,
    que_fallo: str,
    que_hara: str,
    cambios: list[CambioArchivo | dict[str, Any]],
    como_lo_hara: list[str] | None = None,
    pruebas_validar: list[str] | None = None,
    tipo: str = "reparacion",
    raiz: Path | None = None,
) -> PlanAutorreparacion:
    """Crea, pre-valida y guarda un plan de autorreparación en estado 'pendiente_permiso'.

    No modifica ningún archivo de la app hasta que el usuario otorgue permiso explícito.
    """
    base = (raiz or RAIZ_APP).resolve()
    if not cambios:
        raise ErrorAutorreparacion("El plan debe incluir al menos un cambio concreto en la app.")

    cambios_norm = [
        c if isinstance(c, CambioArchivo) else CambioArchivo.desde_dict(c) for c in cambios
    ]

    hashes_base: dict[str, str] = {}
    diffs_previos: dict[str, str] = {}
    for cambio in cambios_norm:
        ruta = validar_ruta_app(cambio.ruta_relativa, raiz=base)
        rel = ruta.relative_to(base).as_posix()
        cambio.ruta_relativa = rel
        actual, final = _simular_cambio(cambio, raiz=base)
        hashes_base[rel] = _hash_archivo(ruta)
        diffs_previos[rel] = _generar_diff(rel, actual, final)

    pasos = list(como_lo_hara) if como_lo_hara else [
        "Crear respaldo persistente en disco de todos los archivos afectados (Modo Seguro).",
        f"Aplicar {len(cambios_norm)} cambio(s) únicamente dentro de la app de Atenea.",
        "Validar sintaxis Python (AST/py_compile) e importación limpia de módulos modificados.",
        "Ejecutar pruebas de verificación (pytest) si aplican.",
        "Si alguna verificación falla, revertir automáticamente todos los archivos al respaldo.",
        "Actualizar el manifiesto de integridad solo si todas las validaciones pasan.",
    ]

    plan_id = f"rep_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    plan = PlanAutorreparacion(
        plan_id=plan_id,
        tipo=tipo if tipo in {"reparacion", "mejora_app"} else "reparacion",
        titulo=titulo.strip() or "Autorreparación de Atenea",
        que_fallo=que_fallo.strip(),
        que_hara=que_hara.strip(),
        como_lo_hara=pasos,
        cambios=cambios_norm,
        pruebas_validar=list(pruebas_validar or []),
        modo_seguro=True,
        estado="pendiente_permiso",
        hashes_base=hashes_base,
        diffs_previos=diffs_previos,
    )
    _guardar_plan(plan)
    return plan


def generar_informe_legible(plan: PlanAutorreparacion) -> str:
    """Genera el informe completo en español que se presenta al usuario para pedir permiso."""
    etiqueta = "Mejora interna de la app Atenea" if plan.tipo == "mejora_app" else "Autorreparación de Atenea"
    lineas = [
        f"### 🛡️ Informe de {etiqueta} (Modo Seguro)",
        f"**ID del plan:** `{plan.plan_id}`",
        f"**Título:** {plan.titulo}",
        "",
        "#### 1. Qué falló / Diagnóstico",
        plan.que_fallo or "Se detectó un fallo interno o capacidad faltante en la aplicación.",
        "",
        "#### 2. Qué haré",
        plan.que_hara,
        "",
        "**Archivos de la app afectados:**",
    ]
    for cambio in plan.cambios:
        lineas.append(f"- `{cambio.ruta_relativa}` (`{cambio.operacion}`): {cambio.descripcion}")

    lineas.append("")
    lineas.append("#### 3. Cómo lo haré (Modo Seguro)")
    for idx, paso in enumerate(plan.como_lo_hara, 1):
        lineas.append(f"{idx}. {paso}")

    if plan.pruebas_validar:
        lineas.append("")
        lineas.append(f"**Validaciones automáticas:** `{', '.join(plan.pruebas_validar)}`")

    if plan.diffs_previos:
        lineas.append("")
        lineas.append("#### 4. Vista previa de cambios")
        for rel, diff in plan.diffs_previos.items():
            if diff:
                lineas.append(f"```diff\n{diff}\n```")

    lineas.append("")
    lineas.append(
        "**¿Me das permiso para aplicar este plan en Modo Seguro?** "
        "(Responde **sí** para autorizar o **no** para cancelar; si algo falla durante la validación, "
        "revertiré todo automáticamente.)"
    )
    return "\n".join(lineas)


def _crear_respaldo_transaccion(plan: PlanAutorreparacion, *, raiz: Path) -> Path:
    """Guarda copia física persistente en disco antes de modificar cualquier archivo."""
    tx_dir = _dir_transacciones() / plan.plan_id
    backup_dir = tx_dir / "backup"
    backup_dir.mkdir(parents=True, exist_ok=True)

    registro_archivos: list[dict[str, Any]] = []
    for rel in sorted({c.ruta_relativa for c in plan.cambios}):
        ruta_real = validar_ruta_app(rel, raiz=raiz)
        existia = ruta_real.is_file()
        backup_rel = ""
        if existia:
            destino = backup_dir / rel
            destino.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ruta_real, destino)
            backup_rel = rel
        registro_archivos.append({
            "ruta_relativa": rel,
            "ruta_absoluta": str(ruta_real),
            "existia": existia,
            "backup_rel": backup_rel,
        })

    estado = {
        "plan_id": plan.plan_id,
        "raiz": str(raiz),
        "estado": "aplicando",
        "iniciado_en": time.time(),
        "archivos": registro_archivos,
    }
    (tx_dir / "estado.json").write_text(
        json.dumps(estado, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return tx_dir


def revertir_transaccion(plan_id: str) -> dict[str, Any]:
    """Revierte una transacción a su estado exacto anterior desde el respaldo en disco."""
    tx_dir = _dir_transacciones() / plan_id
    estado_path = tx_dir / "estado.json"
    if not estado_path.is_file():
        return {"ok": False, "error": f"No existe transacción persistida para {plan_id}."}

    estado = json.loads(estado_path.read_text(encoding="utf-8"))
    backup_dir = tx_dir / "backup"
    restaurados: list[str] = []
    eliminados: list[str] = []
    errores: list[str] = []

    for item in estado.get("archivos", []):
        ruta_abs = Path(item["ruta_absoluta"])
        rel = item["ruta_relativa"]
        try:
            if item.get("existia"):
                origen = backup_dir / item["backup_rel"]
                ruta_abs.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(origen, ruta_abs)
                restaurados.append(rel)
            else:
                if ruta_abs.is_file():
                    ruta_abs.unlink()
                    eliminados.append(rel)
        except Exception as exc:
            errores.append(f"{rel}: {exc}")

    estado["estado"] = "revertido" if not errores else "error_rollback"
    estado["revertido_en"] = time.time()
    estado_path.write_text(json.dumps(estado, ensure_ascii=False, indent=2), encoding="utf-8")

    plan = cargar_plan(plan_id)
    if plan is not None:
        plan.estado = "revertido"
        _guardar_plan(plan)

    return {
        "ok": not errores,
        "plan_id": plan_id,
        "restaurados": restaurados,
        "eliminados": eliminados,
        "errores": errores,
    }


def _validar_post_cambios(
    plan: PlanAutorreparacion,
    *,
    raiz: Path,
    ejecutar_pytest: bool = True,
) -> tuple[bool, list[str]]:
    """Ejecuta validaciones estrictas de Modo Seguro sobre los archivos tocados."""
    errores: list[str] = []
    modulos_py: list[str] = []
    rutas_py_tocadas: list[Path] = []

    for cambio in plan.cambios:
        if cambio.operacion == "eliminar":
            continue
        ruta = validar_ruta_app(cambio.ruta_relativa, raiz=raiz)
        if ruta.suffix.lower() != ".py":
            continue
        # 1. Validación AST + py_compile
        try:
            codigo = ruta.read_text(encoding="utf-8")
            ast.parse(codigo, filename=str(ruta))
            py_compile.compile(str(ruta), doraise=True)
        except Exception as exc:
            errores.append(f"Error de sintaxis/compilación en {cambio.ruta_relativa}: {exc}")
            continue
        rutas_py_tocadas.append(ruta)

        # Calcular nombre de módulo para smoke-test de importación
        rel_sin_ext = cambio.ruta_relativa[:-3]
        if not rel_sin_ext.startswith("tests/") and not rel_sin_ext.endswith("__init__"):
            mod = rel_sin_ext.replace("/", ".")
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", mod):
                modulos_py.append(mod)

    if errores:
        return False, errores

    # Gate opcional de errores fatales Python (E9/F: sintaxis, nombres indefinidos, imports rotos)
    if rutas_py_tocadas:
        py_exe = Path(resolver_python(raiz))
        ruff_venv = py_exe.parent / ("ruff.exe" if os.name == "nt" else "ruff")
        ruff_exe = str(ruff_venv) if ruff_venv.is_file() else (shutil.which("ruff") or "")
        if ruff_exe:
            try:
                proc_ruff = subprocess.run(
                    [ruff_exe, "check", "--select", "E9,F", *[str(p) for p in rutas_py_tocadas]],
                    cwd=str(raiz),
                    capture_output=True,
                    text=True,
                    timeout=30,
                    shell=False,
                    check=False,
                )
                if proc_ruff.returncode != 0:
                    salida_ruff = compactar_error_literal(
                        (proc_ruff.stdout or "") + "\n" + (proc_ruff.stderr or ""),
                        max_chars=1200,
                    )
                    errores.append(f"Ruff (E9,F) detectó errores en archivos tocados:\n{salida_ruff}")
            except Exception as exc:
                logger.warning("Gate opcional ruff omitido por error: %s", exc)

    if errores:
        return False, errores

    # Los subprocesos NO deben compartir el estado persistente de la app: si lo
    # heredan, una recuperación al arranque puede revert nuestra transacción.
    with _entorno_validacion_aislado() as entorno_validacion:
        # 2. Import smoke-test en subproceso limpio (solo para archivos dentro de RAIZ_APP real)
        if modulos_py and raiz.resolve() == RAIZ_APP.resolve():
            for mod in dict.fromkeys(modulos_py):
                try:
                    proc = subprocess.run(
                        [sys.executable, "-c", f"import {mod}"],
                        cwd=str(raiz),
                        env=entorno_validacion,
                        capture_output=True,
                        text=True,
                        timeout=20,
                        check=False,
                    )
                    if proc.returncode != 0:
                        stderr = compactar_error_literal(
                            (proc.stderr or proc.stdout or "").strip(),
                            max_chars=800,
                        )
                        errores.append(f"Fallo al importar {mod}: {stderr}")
                except Exception as exc:
                    errores.append(f"Error validando importación de {mod}: {exc}")

        if errores:
            return False, errores

        # 3. Ejecutar pruebas pytest declaradas en el plan. Los planes generados
        # por el modelo pueden traer descripciones en lenguaje natural en lugar
        # de rutas: se normalizan y se ignoran las que no sean objetivos reales.
        if ejecutar_pytest and plan.pruebas_validar:
            argumentos: list[str] = []
            for prueba in plan.pruebas_validar:
                destino = str(prueba).strip()
                prefijo = re.match(r"(?:python\s+-m\s+)?pytest\s+(.+)", destino, re.IGNORECASE)
                if prefijo:
                    destino = prefijo.group(1).strip()
                if not destino or any(c.isspace() for c in destino) or destino.startswith("-"):
                    continue
                if not (raiz / destino).exists():
                    continue
                argumentos.append(destino)
            if argumentos:
                cmd = [sys.executable, "-m", "pytest", "-q", *argumentos]
                try:
                    proc = subprocess.run(
                        cmd,
                        cwd=str(raiz),
                        env=entorno_validacion,
                        capture_output=True,
                        text=True,
                        timeout=90,
                        check=False,
                    )
                    if proc.returncode != 0:
                        salida = compactar_error_literal(
                            (proc.stdout or "") + "\n" + (proc.stderr or ""),
                            max_chars=1200,
                        )
                        errores.append(f"Pruebas fallidas ({', '.join(argumentos)}): {salida}")
                except Exception as exc:
                    errores.append(f"Error ejecutando pytest: {exc}")

    return (len(errores) == 0), errores


def ejecutar_plan(
    plan_id: str,
    *,
    permiso_explicito: bool = False,
    raiz: Path | None = None,
    ejecutar_pytest: bool = True,
    actualizar_integridad: bool = True,
) -> dict[str, Any]:
    """Ejecuta un plan aprobado en Modo Seguro con validación y rollback automático.

    Exige `permiso_explicito=True`: ni Modo Desarrollador ni voz pueden saltarse esto.
    """
    if not permiso_explicito:
        raise ErrorAutorreparacion(
            "Se requiere permiso explícito del usuario para ejecutar la autorreparación."
        )

    plan = cargar_plan(plan_id)
    if plan is None:
        raise ErrorAutorreparacion(f"No se encontró el plan de autorreparación '{plan_id}'.")
    if plan.estado != "pendiente_permiso":
        raise ErrorAutorreparacion(
            f"El plan '{plan_id}' no está pendiente de permiso (estado actual: {plan.estado})."
        )

    base = (raiz or RAIZ_APP).resolve()

    # Verificar que los archivos no hayan cambiado desde que se generó el informe
    for rel, hash_esperado in plan.hashes_base.items():
        ruta = validar_ruta_app(rel, raiz=base)
        actual = _hash_archivo(ruta)
        if actual != hash_esperado:
            raise ErrorAutorreparacion(
                f"El archivo '{rel}' cambió desde que se generó el plan. "
                "Regenera el informe antes de aplicar cambios."
            )

    # 1. Crear respaldo persistente (falla duro si no se puede respaldar)
    tx_dir = _crear_respaldo_transaccion(plan, raiz=base)
    plan.estado = "aplicando"
    _guardar_plan(plan)

    # 2. Aplicar cambios
    hashes_aplicados: dict[str, str] = {}
    try:
        for cambio in plan.cambios:
            ruta = validar_ruta_app(cambio.ruta_relativa, raiz=base)
            _, final = _simular_cambio(cambio, raiz=base)
            if cambio.operacion == "eliminar":
                ruta.unlink()
            else:
                ruta.parent.mkdir(parents=True, exist_ok=True)
                ruta.write_text(final, encoding="utf-8", newline="")
            hashes_aplicados[cambio.ruta_relativa] = _hash_archivo(ruta)
    except Exception as exc:
        rb = revertir_transaccion(plan.plan_id)
        resultado = {
            "ok": False,
            "plan_id": plan.plan_id,
            "estado": "revertido",
            "error": f"Fallo al aplicar parches: {exc}",
            "rollback": rb,
        }
        plan.estado = "revertido"
        plan.resultado_ejecucion = resultado
        _guardar_plan(plan)
        return resultado

    # 3. Validar en Modo Seguro (sintaxis, imports, pytest)
    ok_validacion, errores_val = _validar_post_cambios(
        plan, raiz=base, ejecutar_pytest=ejecutar_pytest
    )
    if not ok_validacion:
        rb = revertir_transaccion(plan.plan_id)
        resultado = {
            "ok": False,
            "plan_id": plan.plan_id,
            "estado": "revertido",
            "error": "La validación en Modo Seguro falló; se revirtieron todos los cambios automáticamente.",
            "errores_validacion": errores_val,
            "error_compacto": compactar_error_literal("\n".join(errores_val), max_chars=1800),
            "rollback": rb,
        }
        plan.estado = "revertido"
        plan.resultado_ejecucion = resultado
        _guardar_plan(plan)
        return resultado

    # 4. Comprobar que nadie (ni un subproceso de validación) tocó los archivos
    # ni la transacción mientras se validaba. Sin esto un rollback externo puede
    # terminar reportado falsamente como "completado".
    estado_path = tx_dir / "estado.json"
    estado_tx = json.loads(estado_path.read_text(encoding="utf-8"))
    for rel, hash_aplicado in hashes_aplicados.items():
        ruta_actual = validar_ruta_app(rel, raiz=base)
        if _hash_archivo(ruta_actual) != hash_aplicado:
            rb = revertir_transaccion(plan.plan_id)
            resultado = {
                "ok": False,
                "plan_id": plan.plan_id,
                "estado": "revertido",
                "error": (
                    f"El archivo '{rel}' cambió durante la validación en Modo Seguro; "
                    "se revirtieron todos los cambios automáticamente."
                ),
                "rollback": rb,
            }
            plan.estado = "revertido"
            plan.resultado_ejecucion = resultado
            _guardar_plan(plan)
            return resultado
    if estado_tx.get("estado") != "aplicando":
        rb = revertir_transaccion(plan.plan_id)
        resultado = {
            "ok": False,
            "plan_id": plan.plan_id,
            "estado": "revertido",
            "error": (
                f"La transacción cambió de estado durante la validación "
                f"({estado_tx.get('estado')}); se revirtieron los cambios."
            ),
            "rollback": rb,
        }
        plan.estado = "revertido"
        plan.resultado_ejecucion = resultado
        _guardar_plan(plan)
        return resultado

    # 5. Marcar transacción completada y actualizar manifiesto de integridad
    from core import progreso

    for cambio in plan.cambios:
        creado = cambio.operacion == "crear"
        progreso.registrar_actividad(
            "archivo_creado" if creado else "archivo_editado",
            "Creó archivo de Atenea" if creado else "Editó archivo de Atenea",
            recurso=cambio.ruta_relativa,
        )
    estado_tx["estado"] = "completado"
    estado_tx["completado_en"] = time.time()
    estado_path.write_text(json.dumps(estado_tx, ensure_ascii=False, indent=2), encoding="utf-8")

    if actualizar_integridad and base == RAIZ_APP.resolve():
        try:
            integrity.guardar_manifiesto(base=base)
        except Exception as exc:
            logger.warning("No se pudo actualizar config/integridad.json: %s", exc)
        # El mapa de componentes se deriva del código: si un plan crea o cambia
        # un módulo, debe reflejarse en el próximo diagnóstico del agente.
        try:
            from core import mapa_app

            mapa_app.generar_mapa(base=base, destino=base / "config" / "mapa_app.json")
        except Exception as exc:
            logger.warning("No se pudo actualizar config/mapa_app.json: %s", exc)

    resultado = {
        "ok": True,
        "plan_id": plan.plan_id,
        "estado": "completado",
        "archivos_modificados": [c.ruta_relativa for c in plan.cambios],
        "respaldo_en": str(tx_dir),
        "mensaje": (
            f"Autorreparación `{plan.plan_id}` aplicada y validada en Modo Seguro. "
            f"Se conservó respaldo en disco por si deseas revertirla."
        ),
    }
    plan.estado = "completado"
    plan.resultado_ejecucion = resultado
    _guardar_plan(plan)
    return resultado


def rechazar_plan(plan_id: str, motivo: str = "Rechazado por el usuario") -> dict[str, Any]:
    plan = cargar_plan(plan_id)
    if plan is None:
        return {"ok": False, "error": f"Plan no encontrado: {plan_id}"}
    plan.estado = "rechazado"
    plan.resultado_ejecucion = {"ok": False, "estado": "rechazado", "motivo": motivo}
    _guardar_plan(plan)
    return {"ok": True, "plan_id": plan_id, "estado": "rechazado", "motivo": motivo}


def verificar_recuperacion_arranque() -> list[dict[str, Any]]:
    """Detecta transacciones interrumpidas ('aplicando') al arrancar y las revierte."""
    recuperadas: list[dict[str, Any]] = []
    for estado_path in _dir_transacciones().glob("*/estado.json"):
        try:
            data = json.loads(estado_path.read_text(encoding="utf-8"))
            if data.get("estado") == "aplicando":
                pid = str(data.get("plan_id") or estado_path.parent.name)
                logger.warning("Detectada autorreparación interrumpida (%s); revirtiendo...", pid)
                recuperadas.append(revertir_transaccion(pid))
        except Exception as exc:
            logger.warning("No se pudo inspeccionar transacción %s: %s", estado_path, exc)
    return recuperadas


def diagnosticar_con_logs(accion: str = "", error: str = "") -> dict[str, Any]:
    """Recopila contexto diagnóstico de logs locales y últimos informes de autoverificación."""
    from core import autoverificacion

    evidencia: list[str] = []
    if error:
        evidencia.append(f"Error reportado: {error}")

    try:
        ultimos = autoverificacion.ultimos_informes(5)
        fallidos = [inf for inf in ultimos if not inf.get("ok")]
        for inf in fallidos[-3:]:
            evidencia.append(
                f"Acción '{inf.get('accion')}': {inf.get('diagnostico') or inf.get('hallazgos')}"
            )
    except Exception:
        pass

    log_err = Path(os.environ.get("LOCALAPPDATA") or "") / "Atenea" / "servidor.err.log"
    ultimas_lineas = ""
    if log_err.is_file():
        try:
            lineas = log_err.read_text(encoding="utf-8", errors="replace").splitlines()
            ultimas_lineas = "\n".join(lineas[-30:])
        except Exception:
            pass

    return {
        "accion": accion,
        "error": error,
        "evidencia": evidencia,
        "log_reciente": ultimas_lineas,
    }
