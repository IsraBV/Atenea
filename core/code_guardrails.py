"""Motor determinista de guardarrailes, parches y puertas de verificacion.

Pensado como capa comun reutilizable por:
- ``core/qwen_supervisor.py`` y ``scripts/qwen_code_ticket.py`` (Fase 1)
- ``core/project_workspace.py`` (Fase 2)
- ``core/autoreparacion.py`` (Fase 3)

Principio de diseno (respetando C1/D13/D30):
Qwen solo propone parches; este modulo valida alcance, formato, unicidad,
limites de diff, zonas/firmas protegidas, simbolos prohibidos sobre el diff
nuevo y puertas de verificacion reales antes de aceptar cualquier cambio.
"""
from __future__ import annotations

import ast
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from core.guardrail_promotion import ruta_reglas_promovidas_defecto

_SEGMENTOS_PROHIBIDOS = frozenset({
    ".git",
    ".svn",
    ".hg",
    ".venv",
    "venv",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "node_modules",
    "checkpoints",
    ".dart_tool",
})

_NOMBRES_PROHIBIDOS = frozenset({
    ".env",
    ".env.local",
    ".env.production",
    "memoria.db",
    "auditoria.jsonl",
    "chats.db",
})

_SUBCADENAS_SENSIBLES = (".env", "secret", "token", "password", "credential", "private_key")

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_FENCE_START_RE = re.compile(r"^```[A-Za-z0-9_+-]*\s*\n")
_FENCE_END_RE = re.compile(r"\n```\s*$")

_SEARCH_REPLACE_RE = re.compile(
    r"<{4,}\s*SEARCH[ \t]*\n(.*?)\n={4,}[ \t]*\n(.*?)\n>{4,}\s*REPLACE[ \t]*(?:\n|$)",
    re.DOTALL,
)

# Claves de pubspec.yaml protegidas salvo desbloqueo explicito en el ticket.
_CLAVES_PUBSPEC_PROTEGIDAS = (
    "name",
    "description",
    "publish_to",
    "version",
    "environment",
    "sdk",
)


@dataclass(frozen=True)
class ReglaProhibida:
    """Regla regex determinista que rechaza simbolos/APIs alucinados en lineas nuevas."""

    id: str
    patron: str
    mensaje: str
    stacks: tuple[str, ...] = ()
    etiquetas: tuple[str, ...] = ()
    solo_codigo: bool = True


@dataclass(frozen=True)
class ParcheBloque:
    """Un reemplazo exacto buscar -> reemplazar."""

    buscar: str
    reemplazar: str


@dataclass(frozen=True)
class HallazgoGuardrail:
    """Incumplimiento detectado antes de aplicar o aprobar un cambio."""

    codigo: str
    severidad: str  # "error" | "aviso"
    mensaje: str
    linea: int | None = None
    muestra: str = ""

    def a_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ResultadoGuardrail:
    """Resultado completo de la evaluacion pre-escritura de un candidato."""

    ok: bool
    contenido_final: str
    diff_unificado: str
    lineas_agregadas: int
    lineas_eliminadas: int
    lineas_cambiadas: int
    ratio_cambio: float
    hallazgos: list[HallazgoGuardrail] = field(default_factory=list)

    def a_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "lineas_agregadas": self.lineas_agregadas,
            "lineas_eliminadas": self.lineas_eliminadas,
            "lineas_cambiadas": self.lineas_cambiadas,
            "ratio_cambio": round(self.ratio_cambio, 4),
            "hallazgos": [h.a_dict() for h in self.hallazgos],
            "diff_unificado": self.diff_unificado,
        }


@dataclass
class ResultadoGate:
    """Resultado de una puerta de verificacion (analyze, test, build, ruff, pytest)."""

    nombre: str
    comando: list[str]
    cwd: str
    ok: bool
    codigo_salida: int
    duracion_ms: float
    salida_completa: str
    error_compacto: str

    def a_dict(self) -> dict[str, Any]:
        return {
            "nombre": self.nombre,
            "comando": self.comando,
            "cwd": self.cwd,
            "ok": self.ok,
            "codigo_salida": self.codigo_salida,
            "duracion_ms": round(self.duracion_ms, 1),
            "error_compacto": self.error_compacto,
        }


# Reglas base derivadas directamente de errores reales documentados en
# Atenea/docs/FLUTTER_APP_APRENDIZAJES.md.
REGLAS_PROHIBIDAS_BASE: tuple[ReglaProhibida, ...] = (
    # --- Dart / Flutter ---
    ReglaProhibida(
        id="dart_file_picker_platform",
        patron=r"\bFilePicker\.platform\b",
        mensaje=(
            "PROHIBIDO `FilePicker.platform`: en file_picker 13.6.3 la API real es "
            "estatica `FilePicker.pickFiles(...)`."
        ),
        stacks=("dart",),
    ),
    ReglaProhibida(
        id="dart_default_tab_controller_length",
        patron=r"\bDefaultTabController\.length\s*\(",
        mensaje=(
            "PROHIBIDO `DefaultTabController.length(...)`: es un widget constructor "
            "`DefaultTabController(length: ..., child: ...)`."
        ),
        stacks=("dart",),
    ),
    # --- Kotlin / Android ---
    ReglaProhibida(
        id="kotlin_reject_ringing_call",
        patron=r"\brejectRingingCall\s*\(",
        mensaje=(
            "PROHIBIDO `rejectRingingCall()`: no existe en android.jar SDK 36; "
            "usa `TelecomManager.endCall()`."
        ),
        stacks=("kotlin",),
    ),
    ReglaProhibida(
        id="kotlin_telecom_call_state",
        patron=r"\bCall\.STATE_[A-Z0-9_]+\b",
        mensaje=(
            "PROHIBIDO `Call.STATE_*`: las llamadas entrantes se observan con "
            "`TelephonyManager.ACTION_PHONE_STATE_CHANGED`, no con `android.telecom.Call`."
        ),
        stacks=("kotlin",),
    ),
    ReglaProhibida(
        id="kotlin_role_manager_has_role",
        patron=r"\bRoleManager\.hasRole\b|\b\.roleManager\b",
        mensaje=(
            "PROHIBIDO `RoleManager.hasRole` / `activity.roleManager`: usa "
            "`getSystemService(RoleManager::class.java)` y `defaultDialerPackage`."
        ),
        stacks=("kotlin",),
    ),
    ReglaProhibida(
        id="kotlin_flag_system_ui_layout",
        patron=r"\bFLAG_SYSTEM_UI_LAYOUT\b",
        mensaje=(
            "PROHIBIDO `FLAG_SYSTEM_UI_LAYOUT`: no existe; usa `FLAG_NOT_FOCUSABLE` "
            "con `TYPE_APPLICATION_OVERLAY`."
        ),
        stacks=("kotlin",),
    ),
    ReglaProhibida(
        id="kotlin_r_resources_invented",
        patron=r"\bR\.(?:layout|id|string)\.[A-Za-z0-9_]+\b",
        mensaje=(
            "PROHIBIDO `R.layout.*` / `R.id.*` / `R.string.*`: el dock y textos se "
            "construyen por codigo (`LinearLayout`/`Button`/`TextView` y strings literales)."
        ),
        stacks=("kotlin",),
        etiquetas=("desklink",),
    ),
    ReglaProhibida(
        id="kotlin_mapof_arrow_syntax",
        patron=r"\b(?:mutableMapOf|mapOf)\s*\([^)]*->",
        mensaje="PROHIBIDO `->` dentro de `mapOf(...)` en Kotlin: usa `\"clave\" to valor`.",
        stacks=("kotlin",),
    ),
    ReglaProhibida(
        id="kotlin_dialer_packages",
        patron=r"\bdialerPackages\b",
        mensaje="PROHIBIDO `dialerPackages` (no existe en TelephonyManager): usa `defaultDialerPackage`.",
        stacks=("kotlin",),
    ),
    ReglaProhibida(
        id="kotlin_on_call_state_changed",
        patron=r"""["']onCallStateChanged["']""",
        mensaje="PROHIBIDO evento `onCallStateChanged`: los eventos reales son `onLlamada` y `onError`.",
        stacks=("kotlin", "dart"),
        etiquetas=("desklink",),
        solo_codigo=False,
    ),
    # --- Contrato DeskLink Hub ---
    ReglaProhibida(
        id="desklink_session_id",
        patron=r"\bsessionId\b",
        mensaje="PROHIBIDO `sessionId`: el contrato real del hub DeskLink usa `token`.",
        stacks=("dart", "kotlin", "python", "web"),
        etiquetas=("desklink",),
        solo_codigo=False,
    ),
    ReglaProhibida(
        id="desklink_ruta_archivos_descargar",
        patron=r"/api/archivos/descargar",
        mensaje="PROHIBIDO `/api/archivos/descargar`: la ruta real es `/api/descargar/{id}?token=`.",
        stacks=("dart", "kotlin", "python", "web"),
        etiquetas=("desklink",),
        solo_codigo=False,
    ),
    ReglaProhibida(
        id="desklink_json_archivos",
        patron=r"""\[\s*['"]archivos['"]\s*\]""",
        mensaje="PROHIBIDO `json['archivos']`: el hub DeskLink devuelve `json['compartidos']`.",
        stacks=("dart", "kotlin", "python", "web"),
        etiquetas=("desklink",),
        solo_codigo=False,
    ),
)


class ErrorGuardrail(ValueError):
    """Error determinista de alcance, formato o validacion de parche."""


def detectar_stack(ruta: str | Path) -> str:
    """Infiere el stack tecnologico principal segun el archivo objetivo."""
    p = Path(ruta)
    nombre = p.name.lower()
    sufijo = p.suffix.lower()
    if nombre == "pubspec.yaml":
        return "pubspec"
    if sufijo == ".py":
        return "python"
    if sufijo == ".dart":
        return "dart"
    if sufijo in {".kt", ".kts", ".java"} or nombre == "androidmanifest.xml":
        return "kotlin"
    if sufijo in {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}:
        return "web"
    return "generico"


def validar_alcance_archivo(
    ruta_objetivo: str | Path,
    raiz_proyecto: str | Path,
    *,
    archivos_permitidos: list[str] | tuple[str, ...] | None = None,
) -> tuple[Path, str]:
    """Valida que el archivo viva dentro de la raiz permitida y no sea sensible."""
    base = Path(raiz_proyecto).resolve()
    if not base.is_dir():
        raise ErrorGuardrail(f"La raiz del proyecto no existe: {base}")

    candidata = Path(ruta_objetivo)
    if not candidata.is_absolute():
        candidata = base / candidata

    if ".." in Path(ruta_objetivo).parts:
        raise ErrorGuardrail(f"Ruta con traversal prohibido ('..'): {ruta_objetivo}")

    resuelta = candidata.resolve()
    try:
        rel = resuelta.relative_to(base)
    except ValueError as exc:
        raise ErrorGuardrail(
            f"Archivo fuera del alcance del proyecto ({base}): {ruta_objetivo}"
        ) from exc

    if not rel.parts:
        raise ErrorGuardrail("El archivo objetivo no puede ser la raiz del proyecto.")

    # Evitar symlinks en cualquier tramo dentro de la raiz
    actual = base
    for parte in rel.parts:
        actual = actual / parte
        if actual.is_symlink():
            raise ErrorGuardrail(f"No se permiten enlaces simbolicos: {rel.as_posix()}")

    for parte in rel.parts:
        low = parte.lower()
        if low in _SEGMENTOS_PROHIBIDOS or low in _NOMBRES_PROHIBIDOS:
            raise ErrorGuardrail(f"Ruta protegida no editable: {rel.as_posix()}")
        if any(s in low for s in _SUBCADENAS_SENSIBLES):
            raise ErrorGuardrail(f"Archivo sensible bloqueado: {rel.as_posix()}")

    rel_posix = rel.as_posix()
    if archivos_permitidos:
        permitidos_norm = {Path(a).as_posix().lstrip("./").lower() for a in archivos_permitidos}
        if rel_posix.lower() not in permitidos_norm:
            raise ErrorGuardrail(
                f"Archivo fuera del alcance del ticket ({rel_posix}); "
                f"permitidos: {sorted(permitidos_norm)}"
            )

    return resuelta, rel_posix


def limpiar_salida_codigo(texto: str) -> str:
    """Elimina bloques <think> y fences markdown envolventes de una salida de codigo."""
    limpio = _THINK_RE.sub("", str(texto or "")).strip()
    limpio = _FENCE_START_RE.sub("", limpio)
    limpio = _FENCE_END_RE.sub("", limpio)
    return limpio.rstrip() + "\n" if limpio else ""


def extraer_parches(texto_llm: str) -> list[ParcheBloque]:
    """Extrae parches SEARCH/REPLACE (preferido) o JSON estructurado desde la salida del LLM."""
    limpio = _THINK_RE.sub("", str(texto_llm or "")).replace("\r\n", "\n").strip()
    if not limpio:
        raise ErrorGuardrail("La respuesta del modelo esta vacia; no contiene parches.")

    # 1) Formato principal sin escapes: bloques <<<<<<< SEARCH / ======= / >>>>>>> REPLACE
    bloques = _SEARCH_REPLACE_RE.findall(limpio)
    if bloques:
        parches: list[ParcheBloque] = []
        for buscar, reemplazar in bloques:
            if not buscar:
                raise ErrorGuardrail("Bloque SEARCH vacio; debe incluir lineas literales exactas.")
            parches.append(ParcheBloque(buscar=buscar, reemplazar=reemplazar))
        return parches

    # 2) Formato secundario: JSON estructurado (por compatibilidad con tool calls / prompts JSON)
    candidato_json = limpio
    if candidato_json.startswith("```"):
        candidato_json = _FENCE_START_RE.sub("", candidato_json)
        candidato_json = _FENCE_END_RE.sub("", candidato_json).strip()

    datos: Any = None
    try:
        datos = json.loads(candidato_json)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", candidato_json, flags=re.DOTALL)
        if match:
            try:
                datos = json.loads(match.group(0))
            except json.JSONDecodeError:
                datos = None

    items: list[Any] = []
    if isinstance(datos, dict):
        if isinstance(datos.get("parches"), list):
            items = datos["parches"]
        elif isinstance(datos.get("ediciones"), list):
            items = datos["ediciones"]
        elif isinstance(datos.get("patches"), list):
            items = datos["patches"]
        elif any(k in datos for k in ("buscar", "oldString", "search")):
            items = [datos]
    elif isinstance(datos, list):
        items = datos

    if items:
        parches_json: list[ParcheBloque] = []
        for idx, item in enumerate(items, 1):
            if not isinstance(item, dict):
                raise ErrorGuardrail(f"Parche JSON #{idx} invalido (se esperaba objeto).")
            buscar = item.get("buscar")
            if buscar is None:
                buscar = item.get("oldString")
            if buscar is None:
                buscar = item.get("search")
            reemplazar = item.get("reemplazar")
            if reemplazar is None:
                reemplazar = item.get("newString")
            if reemplazar is None:
                reemplazar = item.get("replace")
            if not isinstance(buscar, str) or not buscar:
                raise ErrorGuardrail(f"Parche JSON #{idx} sin campo 'buscar' no vacio.")
            if not isinstance(reemplazar, str):
                raise ErrorGuardrail(f"Parche JSON #{idx} sin campo 'reemplazar' tipo string.")
            parches_json.append(ParcheBloque(buscar=buscar, reemplazar=reemplazar))
        return parches_json

    raise ErrorGuardrail(
        "No se encontraron bloques validos `<<<<<<< SEARCH ... ======= ... >>>>>>> REPLACE` "
        "ni JSON de parches en la respuesta del modelo."
    )


def aplicar_parches_texto(contenido_original: str, parches: list[ParcheBloque]) -> str:
    """Aplica parches exactos exigiendo coincidencia unica (count == 1) para cada bloque."""
    if not parches:
        raise ErrorGuardrail("Lista de parches vacia.")

    usa_crlf = "\r\n" in contenido_original
    texto = contenido_original.replace("\r\n", "\n")

    for idx, parche in enumerate(parches, 1):
        buscar = parche.buscar.replace("\r\n", "\n")
        reemplazar = parche.reemplazar.replace("\r\n", "\n")
        if buscar == reemplazar:
            raise ErrorGuardrail(f"Parche #{idx} sin cambios reales (buscar == reemplazar).")
        coincidencias = texto.count(buscar)
        if coincidencias == 0:
            muestra = buscar.splitlines()[0][:100] if buscar.splitlines() else buscar[:100]
            raise ErrorGuardrail(
                f"Parche #{idx}: el bloque `SEARCH` no existe literalmente en el archivo "
                f"(inicio: {muestra!r}). Copia el fragmento exacto sin resumir."
            )
        if coincidencias > 1:
            raise ErrorGuardrail(
                f"Parche #{idx}: el bloque `SEARCH` es ambiguo (aparece {coincidencias} veces). "
                "Incluye 2-3 lineas adicionales de contexto para que sea unico."
            )
        texto = texto.replace(buscar, reemplazar, 1)

    if usa_crlf:
        texto = texto.replace("\n", "\r\n")
    return texto


def calcular_diff(
    contenido_original: str,
    contenido_final: str,
    etiqueta_archivo: str = "archivo",
) -> tuple[str, int, int, int, float]:
    """Devuelve (diff_unificado, agregadas, eliminadas, cambiadas, ratio_cambio)."""
    orig_lineas = contenido_original.replace("\r\n", "\n").splitlines(keepends=True)
    final_lineas = contenido_final.replace("\r\n", "\n").splitlines(keepends=True)

    diff = "".join(
        difflib.unified_diff(
            orig_lineas,
            final_lineas,
            fromfile=f"a/{etiqueta_archivo}",
            tofile=f"b/{etiqueta_archivo}",
            n=3,
        )
    )

    sm = difflib.SequenceMatcher(None, orig_lineas, final_lineas)
    agregadas = 0
    eliminadas = 0
    cambiadas = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "insert":
            agregadas += j2 - j1
            cambiadas += j2 - j1
        elif tag == "delete":
            eliminadas += i2 - i1
            cambiadas += i2 - i1
        elif tag == "replace":
            eliminadas += i2 - i1
            agregadas += j2 - j1
            cambiadas += max(i2 - i1, j2 - j1)

    base = max(1, len(orig_lineas))
    ratio = cambiadas / base if orig_lineas else (1.0 if final_lineas else 0.0)
    return diff, agregadas, eliminadas, cambiadas, ratio


def _lineas_nuevas_diff(contenido_original: str, contenido_final: str) -> list[tuple[int, str]]:
    """Extrae solo las lineas anadidas o modificadas (1-indexed) en el texto final."""
    orig = contenido_original.replace("\r\n", "\n").splitlines()
    final = contenido_final.replace("\r\n", "\n").splitlines()
    sm = difflib.SequenceMatcher(None, orig, final)
    nuevas: list[tuple[int, str]] = []
    for tag, _i1, _i2, j1, j2 in sm.get_opcodes():
        if tag in {"insert", "replace"}:
            for idx in range(j1, j2):
                nuevas.append((idx + 1, final[idx]))
    return nuevas


def _quitar_strings_y_comentarios_linea(linea: str, stack: str) -> str:
    """Elimina comentarios y literales entre comillas simples/dobles en una linea."""
    s = linea
    if stack in {"python", "pubspec"}:
        # Quitar strings primero para no cortar '#' dentro de string
        s = re.sub(r'r?"""[^"]*"""|r?\'\'\'[^\']*\'\'\'', " ", s)
        s = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', " ", s)
        s = re.sub(r"#.*$", "", s)
    else:
        s = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', " ", s)
        s = re.sub(r"//.*$", "", s)
        s = re.sub(r"/\*.*?\*/", " ", s)
    return s


def _verificar_identificadores_ascii_dart(
    lineas_nuevas: list[tuple[int, str]],
) -> list[HallazgoGuardrail]:
    """Detecta identificadores con acentos/no-ASCII en codigo Dart (no en strings UI)."""
    hallazgos: list[HallazgoGuardrail] = []
    for num_linea, linea in lineas_nuevas:
        stripped = linea.strip()
        if stripped.startswith(("//", "/*", "*")):
            continue
        codigo = _quitar_strings_y_comentarios_linea(linea, "dart")
        match = re.search(r"[^\x00-\x7F]", codigo)
        if match:
            hallazgos.append(
                HallazgoGuardrail(
                    codigo="dart_identificador_no_ascii",
                    severidad="error",
                    mensaje=(
                        f"Caracter no-ASCII ({match.group(0)!r}) en codigo Dart. "
                        "Los identificadores deben ser SOLO ASCII (acentos solo en strings UI)."
                    ),
                    linea=num_linea,
                    muestra=stripped[:120],
                )
            )
    return hallazgos


def _verificar_return_en_finally_dart(
    contenido_final: str,
    lineas_nuevas_nums: set[int],
) -> list[HallazgoGuardrail]:
    """Detecta `return` dentro de bloques `finally { ... }` en Dart tocados por el diff."""
    lineas = contenido_final.replace("\r\n", "\n").splitlines()
    hallazgos: list[HallazgoGuardrail] = []
    en_finally = False
    profundidad = 0
    for idx, linea in enumerate(lineas, 1):
        codigo = _quitar_strings_y_comentarios_linea(linea, "dart")
        if not en_finally and re.search(r"\bfinally\s*\{", codigo):
            en_finally = True
            profundidad = codigo.count("{") - codigo.count("}")
            if "return" in codigo and idx in lineas_nuevas_nums and re.search(r"\breturn\b", codigo):
                hallazgos.append(
                    HallazgoGuardrail(
                        codigo="dart_return_en_finally",
                        severidad="error",
                        mensaje="PROHIBIDO `return` dentro de `finally` en Dart.",
                        linea=idx,
                        muestra=linea.strip()[:120],
                    )
                )
            if profundidad <= 0:
                en_finally = False
            continue
        if en_finally:
            if idx in lineas_nuevas_nums and re.search(r"\breturn\b", codigo):
                hallazgos.append(
                    HallazgoGuardrail(
                        codigo="dart_return_en_finally",
                        severidad="error",
                        mensaje="PROHIBIDO `return` dentro de `finally` en Dart.",
                        linea=idx,
                        muestra=linea.strip()[:120],
                    )
                )
            profundidad += codigo.count("{") - codigo.count("}")
            if profundidad <= 0:
                en_finally = False
    return hallazgos


def _verificar_zonas_pubspec(
    contenido_original: str,
    contenido_final: str,
    claves_permitidas: set[str],
) -> list[HallazgoGuardrail]:
    """Impide que un parche chico reescriba metadatos o borre comentarios de pubspec.yaml."""
    hallazgos: list[HallazgoGuardrail] = []

    def extraer_claves(texto: str) -> dict[str, str]:
        mapa: dict[str, str] = {}
        for linea in texto.replace("\r\n", "\n").splitlines():
            m = re.match(r"^(\s*)(name|description|publish_to|version|environment|sdk)\s*:(.*)$", linea)
            if m:
                clave = m.group(2)
                mapa[clave] = linea.strip()
        return mapa

    orig_claves = extraer_claves(contenido_original)
    final_claves = extraer_claves(contenido_final)
    for clave in _CLAVES_PUBSPEC_PROTEGIDAS:
        if clave in claves_permitidas:
            continue
        if clave in orig_claves and orig_claves.get(clave) != final_claves.get(clave):
            hallazgos.append(
                HallazgoGuardrail(
                    codigo="pubspec_clave_protegida",
                    severidad="error",
                    mensaje=(
                        f"Clave protegida `{clave}` modificada en pubspec.yaml sin permiso "
                        f"(era: {orig_claves[clave]!r}, quedo: {final_claves.get(clave)!r})."
                    ),
                    muestra=str(final_claves.get(clave) or "(eliminada)"),
                )
            )

    comentarios_orig = sum(
        1 for ln in contenido_original.splitlines() if ln.strip().startswith("#")
    )
    comentarios_final = sum(
        1 for ln in contenido_final.splitlines() if ln.strip().startswith("#")
    )
    if comentarios_orig >= 6 and comentarios_final < int(comentarios_orig * 0.5):
        hallazgos.append(
            HallazgoGuardrail(
                codigo="pubspec_comentarios_borrados",
                severidad="error",
                mensaje=(
                    f"Se eliminaron demasiados comentarios de pubspec.yaml "
                    f"({comentarios_orig} -> {comentarios_final}); parece reescritura completa."
                ),
            )
        )
    return hallazgos


def cargar_reglas_externas(ruta_json: str | Path | None) -> list[ReglaProhibida]:
    """Carga reglas promovidas desde un JSON externo (puente para Fase 5)."""
    if not ruta_json:
        return []
    p = Path(ruta_json)
    if not p.is_file():
        return []
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = raw if isinstance(raw, list) else raw.get("reglas", []) if isinstance(raw, dict) else []
    reglas: list[ReglaProhibida] = []
    for idx, item in enumerate(items, 1):
        if not isinstance(item, dict) or not item.get("patron"):
            continue
        reglas.append(
            ReglaProhibida(
                id=str(item.get("id") or f"externa_{idx}"),
                patron=str(item["patron"]),
                mensaje=str(item.get("mensaje") or f"Patron prohibido: {item['patron']}"),
                stacks=tuple(str(s).lower() for s in (item.get("stacks") or ())),
                etiquetas=tuple(str(e).lower() for e in (item.get("etiquetas") or ())),
                solo_codigo=bool(item.get("solo_codigo", True)),
            )
        )
    return reglas


def evaluar_guardarrailes(
    *,
    contenido_original: str,
    contenido_final: str,
    ruta_relativa: str,
    modo: str = "parche",
    stack: str = "auto",
    etiquetas_contrato: tuple[str, ...] | list[str] = (),
    prohibidos_extra: tuple[str, ...] | list[str] = (),
    firmas_protegidas: tuple[str, ...] | list[str] = (),
    claves_pubspec_permitidas: tuple[str, ...] | list[str] = (),
    max_lineas_cambiadas: int | None = None,
    max_ratio_cambio: float | None = None,
    ruta_reglas_externas: str | Path | None = None,
    cargar_promovidas_por_defecto: bool = True,
) -> ResultadoGuardrail:
    """Evalua todos los guardarrailes deterministicos antes de escribir en disco."""
    stack_eff = detectar_stack(ruta_relativa) if stack in {"", "auto"} else stack.lower()
    etiquetas_set = {e.strip().lower() for e in etiquetas_contrato if str(e).strip()}

    diff, agregadas, eliminadas, cambiadas, ratio = calcular_diff(
        contenido_original, contenido_final, ruta_relativa
    )
    hallazgos: list[HallazgoGuardrail] = []

    if modo != "crear" and contenido_original == contenido_final:
        hallazgos.append(
            HallazgoGuardrail(
                codigo="sin_cambios",
                severidad="error",
                mensaje="El parche no produjo ningun cambio sobre el archivo original.",
            )
        )

    if not contenido_final.strip() and contenido_original.strip():
        hallazgos.append(
            HallazgoGuardrail(
                codigo="archivo_vaciado",
                severidad="error",
                mensaje="El cambio vaciaria completamente un archivo no vacio.",
            )
        )

    # 1) Limites de diff en modo parche
    if modo == "parche":
        if max_lineas_cambiadas is not None and cambiadas > max_lineas_cambiadas:
            hallazgos.append(
                HallazgoGuardrail(
                    codigo="diff_excede_lineas",
                    severidad="error",
                    mensaje=(
                        f"El cambio toca {cambiadas} lineas (limite del ticket: "
                        f"{max_lineas_cambiadas}). Haz un parche acotado, sin reescribir el archivo."
                    ),
                )
            )
        orig_n = len(contenido_original.splitlines())
        if max_ratio_cambio is not None and orig_n >= 20 and ratio > max_ratio_cambio:
            hallazgos.append(
                HallazgoGuardrail(
                    codigo="diff_excede_ratio",
                    severidad="error",
                    mensaje=(
                        f"El cambio modifica {ratio:.0%} del archivo ({cambiadas}/{orig_n} lineas; "
                        f"limite: {max_ratio_cambio:.0%}). Rechazado por reescritura masiva."
                    ),
                )
            )

    # 2) Zonas protegidas de pubspec.yaml
    if stack_eff == "pubspec" and modo != "crear":
        hallazgos.extend(
            _verificar_zonas_pubspec(
                contenido_original,
                contenido_final,
                {c.strip().lower() for c in claves_pubspec_permitidas},
            )
        )

    # 3) Firmas / anclas protegidas que existian antes y deben sobrevivir
    for firma in firmas_protegidas:
        firma_txt = str(firma or "")
        if not firma_txt:
            continue
        if firma_txt in contenido_original and firma_txt not in contenido_final:
            hallazgos.append(
                HallazgoGuardrail(
                    codigo="firma_protegida_rota",
                    severidad="error",
                    mensaje=(
                        f"Se altero o elimino la firma/ancla protegida: {firma_txt!r}. "
                        "Debe conservarse intacta."
                    ),
                    muestra=firma_txt[:120],
                )
            )

    # 4) Scanner de simbolos prohibidos SOLO sobre lineas anadidas/modificadas
    lineas_nuevas = _lineas_nuevas_diff(contenido_original, contenido_final)
    lineas_nuevas_nums = {n for n, _ in lineas_nuevas}

    reglas: list[ReglaProhibida] = list(REGLAS_PROHIBIDAS_BASE)
    if cargar_promovidas_por_defecto:
        reglas.extend(cargar_reglas_externas(ruta_reglas_promovidas_defecto()))
    if ruta_reglas_externas:
        reglas.extend(cargar_reglas_externas(ruta_reglas_externas))
    for idx, patron_extra in enumerate(prohibidos_extra, 1):
        txt = str(patron_extra or "").strip()
        if not txt:
            continue
        # Si parece literal simple (sin metacaracteres regex avanzados), envolver en escape si no compila
        try:
            re.compile(txt)
            patron = txt
        except re.error:
            patron = re.escape(txt)
        reglas.append(
            ReglaProhibida(
                id=f"ticket_prohibido_{idx}",
                patron=patron,
                mensaje=f"Patron prohibido por el ticket detectado: {txt!r}.",
                stacks=(),
                etiquetas=(),
                solo_codigo=False,
            )
        )

    for regla in reglas:
        if regla.stacks and stack_eff not in regla.stacks:
            continue
        if regla.etiquetas and not (etiquetas_set & set(regla.etiquetas)):
            continue
        compilado = re.compile(regla.patron)
        for num_linea, linea in lineas_nuevas:
            objetivo = (
                _quitar_strings_y_comentarios_linea(linea, stack_eff)
                if regla.solo_codigo
                else linea
            )
            if regla.solo_codigo and linea.strip().startswith(("//", "#", "/*", "*")):
                continue
            if compilado.search(objetivo):
                hallazgos.append(
                    HallazgoGuardrail(
                        codigo=f"prohibido:{regla.id}",
                        severidad="error",
                        mensaje=regla.mensaje,
                        linea=num_linea,
                        muestra=linea.strip()[:120],
                    )
                )

    # 5) Reglas estructurales especificas por lenguaje
    if stack_eff == "dart":
        hallazgos.extend(_verificar_identificadores_ascii_dart(lineas_nuevas))
        hallazgos.extend(_verificar_return_en_finally_dart(contenido_final, lineas_nuevas_nums))

    if stack_eff == "python":
        try:
            ast.parse(contenido_final, filename=ruta_relativa)
        except SyntaxError as exc:
            hallazgos.append(
                HallazgoGuardrail(
                    codigo="python_syntax_error",
                    severidad="error",
                    mensaje=f"Error de sintaxis Python en linea {exc.lineno}: {exc.msg}",
                    linea=exc.lineno,
                    muestra=(exc.text or "").strip()[:120],
                )
            )

    ok = not any(h.severidad == "error" for h in hallazgos)
    return ResultadoGuardrail(
        ok=ok,
        contenido_final=contenido_final,
        diff_unificado=diff,
        lineas_agregadas=agregadas,
        lineas_eliminadas=eliminadas,
        lineas_cambiadas=cambiadas,
        ratio_cambio=ratio,
        hallazgos=hallazgos,
    )


def cargar_aprendizajes_filtrados(
    rutas_aprendizajes: list[str | Path],
    *,
    stack: str,
    ruta_relativa: str = "",
    etiquetas_contrato: tuple[str, ...] | list[str] = (),
    max_chars: int = 3500,
) -> str:
    """Carga y filtra reglas de aprendizajes relevantes al stack respetando presupuesto."""
    if not rutas_aprendizajes:
        return ""

    stack_low = stack.lower()
    nombre_archivo = Path(ruta_relativa).name.lower() if ruta_relativa else ""
    palabras_stack: dict[str, tuple[str, ...]] = {
        "dart": ("dart", "flutter", "material_ui", "filepicker", "file_picker", "tabcontroller",
                 "finally", "ascii", "desklink", "descargar", "widget", "platformexception"),
        "kotlin": ("kotlin", "android", "callbridge", "telecom", "telephony", "rolemanager",
                   "endcall", "rejectringingcall", "mapof", "pixelformat", "r.layout", "r.id",
                   "r.string", "methodchannel", "onllamada", "dock"),
        "pubspec": ("pubspec", "dependencia", "permission_handler", "compilesdk", "sdk", "lint"),
        "python": ("python", "pytest", "ruff", "orquestador", "d30", "c1", "d13", "api"),
        "web": ("npm", "typescript", "javascript", "react", "vite", "lint"),
    }
    claves = set(palabras_stack.get(stack_low, ()))
    claves.update(e.strip().lower() for e in etiquetas_contrato if str(e).strip())
    if nombre_archivo:
        claves.add(nombre_archivo)
        claves.add(Path(nombre_archivo).stem)

    bloques: list[tuple[int, str]] = []
    for ruta_raw in rutas_aprendizajes:
        ruta = Path(ruta_raw)
        if not ruta.is_file():
            continue
        texto = ruta.read_text(encoding="utf-8", errors="replace")
        # Agrupar cada item de lista numerada o con guion (soporta continuaciones indentadas)
        actual: list[str] = []
        seccion = ""
        for linea in texto.splitlines():
            if linea.startswith("#"):
                if actual:
                    item_txt = "\n".join(actual).strip()
                    bloques.append((_puntuar_aprendizaje(item_txt, seccion, claves), item_txt))
                    actual = []
                seccion = linea.strip("# ").lower()
                continue
            if re.match(r"^\s*(?:[-*]|\d+\.)\s+", linea):
                if actual:
                    item_txt = "\n".join(actual).strip()
                    bloques.append((_puntuar_aprendizaje(item_txt, seccion, claves), item_txt))
                actual = [linea.rstrip()]
            elif actual and linea.startswith(("  ", "\t")):
                actual.append(linea.rstrip())
            elif actual and not linea.strip():
                item_txt = "\n".join(actual).strip()
                bloques.append((_puntuar_aprendizaje(item_txt, seccion, claves), item_txt))
                actual = []
        if actual:
            item_txt = "\n".join(actual).strip()
            bloques.append((_puntuar_aprendizaje(item_txt, seccion, claves), item_txt))

    if not bloques:
        return ""

    # Ordenar por relevancia (reglas duraderas y matches del stack primero)
    seleccionados = [b for b in bloques if b[0] > 0]
    if not seleccionados:
        seleccionados = bloques[:6]
    seleccionados.sort(key=lambda par: -par[0])

    salida: list[str] = []
    usado = 0
    for _score, item in seleccionados:
        tam = len(item) + 1
        if usado + tam > max_chars and salida:
            break
        salida.append(item)
        usado += tam
    return "\n".join(salida)


def _puntuar_aprendizaje(item: str, seccion: str, claves: set[str]) -> int:
    low = item.lower()
    puntos = 0
    if "duradera" in seccion:
        puntos += 3
    for clave in claves:
        if clave and clave in low:
            puntos += 2
    if "prohibid" in low or "nunca" in low or "exactamente" in low:
        puntos += 1
    return puntos


def resolver_python(raiz_proyecto: Path) -> str:
    """Encuentra el interprete Python del venv del proyecto (o de Atenea) antes del global."""
    candidatos = [
        raiz_proyecto / ".venv" / "Scripts" / "python.exe",
        raiz_proyecto / "Atenea" / ".venv" / "Scripts" / "python.exe",
        Path(__file__).resolve().parent.parent / ".venv" / "Scripts" / "python.exe",
        raiz_proyecto / ".venv" / "bin" / "python",
    ]
    for cand in candidatos:
        if cand.is_file():
            return str(cand)
    return sys.executable


def resolver_flutter() -> str | None:
    """Localiza el ejecutable de Flutter incluso si no esta en PATH de la shell actual."""
    en_path = shutil.which("flutter")
    if en_path:
        return en_path
    candidatos: list[Path] = []
    flutter_root = os.environ.get("FLUTTER_ROOT")
    if flutter_root:
        candidatos.append(Path(flutter_root) / "bin" / "flutter.bat")
        candidatos.append(Path(flutter_root) / "bin" / "flutter")
    home = Path.home()
    local_app = Path(os.environ.get("LOCALAPPDATA") or home)
    candidatos.extend([
        home / "flutter" / "bin" / "flutter.bat",
        Path("C:/flutter/bin/flutter.bat"),
        Path("C:/src/flutter/bin/flutter.bat"),
        local_app / "flutter" / "bin" / "flutter.bat",
        home / "fvm" / "default" / "bin" / "flutter.bat",
    ])
    for cand in candidatos:
        if cand.is_file():
            return str(cand)
    return None


def resolver_gates_automaticos(
    raiz_proyecto: str | Path,
    ruta_relativa: str,
    *,
    stack: str = "auto",
) -> list[dict[str, Any]]:
    """Devuelve puertas de verificacion proporcionales al archivo tocado."""
    base = Path(raiz_proyecto).resolve()
    stack_eff = detectar_stack(ruta_relativa) if stack in {"", "auto"} else stack.lower()
    rel = Path(ruta_relativa)
    gates: list[dict[str, Any]] = []

    if stack_eff == "python":
        py = resolver_python(base)
        gates.append({
            "nombre": "py_compile",
            "comando": [py, "-m", "py_compile", str(base / rel)],
            "cwd": str(base),
            "timeout": 60,
        })
        # Ruff si existe en el entorno
        ruff_exe = Path(py).parent / ("ruff.exe" if os.name == "nt" else "ruff")
        if ruff_exe.is_file():
            gates.append({
                "nombre": "ruff",
                "comando": [str(ruff_exe), "check", str(base / rel)],
                "cwd": str(base),
                "timeout": 60,
            })
        elif shutil.which("ruff"):
            gates.append({
                "nombre": "ruff",
                "comando": [str(shutil.which("ruff")), "check", str(base / rel)],
                "cwd": str(base),
                "timeout": 60,
            })
        # Pytest dirigido si el archivo es test o tiene test homologo
        if rel.name.startswith("test_") and rel.suffix == ".py":
            gates.append({
                "nombre": "pytest",
                "comando": [py, "-m", "pytest", "-q", str(base / rel)],
                "cwd": str(base),
                "timeout": 180,
            })
        else:
            test_homologo = base / "tests" / f"test_{rel.stem}.py"
            if test_homologo.is_file():
                gates.append({
                    "nombre": "pytest",
                    "comando": [py, "-m", "pytest", "-q", str(test_homologo)],
                    "cwd": str(base),
                    "timeout": 180,
                })

    elif stack_eff == "dart":
        flutter = resolver_flutter()
        if flutter:
            gates.append({
                "nombre": "flutter_analyze",
                "comando": [flutter, "analyze", rel.as_posix()],
                "cwd": str(base),
                "timeout": 180,
            })
            if rel.parts and rel.parts[0] == "test":
                gates.append({
                    "nombre": "flutter_test",
                    "comando": [flutter, "test", rel.as_posix()],
                    "cwd": str(base),
                    "timeout": 240,
                })
            elif (base / "test").is_dir():
                gates.append({
                    "nombre": "flutter_test",
                    "comando": [flutter, "test"],
                    "cwd": str(base),
                    "timeout": 240,
                })

    elif stack_eff == "pubspec":
        flutter = resolver_flutter()
        if flutter:
            gates.append({
                "nombre": "flutter_pub_get",
                "comando": [flutter, "pub", "get"],
                "cwd": str(base),
                "timeout": 180,
            })
            gates.append({
                "nombre": "flutter_analyze",
                "comando": [flutter, "analyze"],
                "cwd": str(base),
                "timeout": 180,
            })

    elif stack_eff == "kotlin":
        gradlew = base / "android" / ("gradlew.bat" if os.name == "nt" else "gradlew")
        if gradlew.is_file():
            gates.append({
                "nombre": "gradle_compile_kotlin",
                "comando": [str(gradlew), ":app:compileDebugKotlin"],
                "cwd": str(base / "android"),
                "timeout": 360,
            })
        else:
            flutter = resolver_flutter()
            if flutter:
                gates.append({
                    "nombre": "flutter_build_apk_debug",
                    "comando": [flutter, "build", "apk", "--debug"],
                    "cwd": str(base),
                    "timeout": 420,
                })

    elif stack_eff == "web":
        pkg = base / "package.json"
        npm = shutil.which("npm")
        if pkg.is_file() and npm:
            try:
                scripts = json.loads(pkg.read_text(encoding="utf-8")).get("scripts", {})
            except (OSError, ValueError):
                scripts = {}
            if isinstance(scripts, dict):
                for script_name in ("lint", "test", "build"):
                    if scripts.get(script_name):
                        cmd = [npm, "run", script_name]
                        if script_name == "test":
                            cmd = [npm, "test", "--", "--run"]
                        gates.append({
                            "nombre": f"npm_{script_name}",
                            "comando": cmd,
                            "cwd": str(base),
                            "timeout": 240,
                        })

    return gates


def compactar_error_literal(salida: str, *, max_chars: int = 2400) -> str:
    """Extrae las lineas de error literal mas utiles sin ruido de progreso ni ANSI."""
    limpio = _ANSI_RE.sub("", str(salida or "")).replace("\r\n", "\n").strip()
    if not limpio:
        return ""
    if len(limpio) <= max_chars:
        return limpio

    lineas = limpio.splitlines()
    relevantes_idx: set[int] = set()
    patron_error = re.compile(
        r"(?i)\b(?:error|failed|failure|exception|traceback|syntaxerror|assertionerror|"
        r"unresolved reference|undefined|illegal character|warning\s*[•-]|e:\s*file://)\b"
    )
    for idx, ln in enumerate(lineas):
        if patron_error.search(ln):
            for k in range(max(0, idx - 1), min(len(lineas), idx + 3)):
                relevantes_idx.add(k)

    if relevantes_idx:
        seleccion = [lineas[i] for i in sorted(relevantes_idx)]
        texto = "\n".join(seleccion)
        if len(texto) <= max_chars:
            return texto
        return texto[: max_chars - 40] + "\n...[salida truncada]..."

    # Fallback: cabeza + cola
    mitad = (max_chars - 40) // 2
    return limpio[:mitad] + "\n...[salida truncada]...\n" + limpio[-mitad:]


def ejecutar_gate(
    nombre: str,
    comando: list[str],
    *,
    cwd: str | Path,
    timeout: int = 240,
) -> ResultadoGate:
    """Ejecuta una puerta de verificacion real (shell=False) y compacta errores."""
    inicio = time.perf_counter()
    try:
        proc = subprocess.run(
            comando,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            shell=False,
            check=False,
        )
        salida = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        ok = proc.returncode == 0
        codigo = int(proc.returncode)
    except FileNotFoundError as exc:
        salida = f"Ejecutable no encontrado para gate '{nombre}': {comando[0]} ({exc})"
        ok = False
        codigo = 127
    except subprocess.TimeoutExpired as exc:
        parcial = f"{exc.stdout or ''}\n{exc.stderr or ''}".strip()
        salida = f"Timeout ({timeout}s) en gate '{nombre}'.\n{parcial}".strip()
        ok = False
        codigo = 124

    duracion_ms = (time.perf_counter() - inicio) * 1000.0
    return ResultadoGate(
        nombre=nombre,
        comando=list(comando),
        cwd=str(cwd),
        ok=ok,
        codigo_salida=codigo,
        duracion_ms=duracion_ms,
        salida_completa=salida,
        error_compacto="" if ok else compactar_error_literal(salida),
    )


def _inferir_stack_y_etiquetas_desde_texto(
    texto: str,
    observaciones: list[dict[str, Any]] | None = None,
) -> tuple[str, list[str], str]:
    """Infiere stack, etiquetas de contrato y archivo pista desde texto/observaciones."""
    fragmentos: list[str] = [str(texto or "")]
    archivo_pista = ""
    for obs in observaciones or ():
        if not isinstance(obs, dict):
            continue
        datos = obs.get("datos")
        if isinstance(datos, dict):
            ruta = str(datos.get("ruta_relativa") or datos.get("ruta") or "").strip()
            if ruta:
                archivo_pista = ruta
                fragmentos.append(ruta)
        params = obs.get("parametros")
        if isinstance(params, dict):
            for k in ("ruta_relativa", "ruta", "carpeta", "archivo"):
                v = str(params.get(k) or "").strip()
                if v:
                    if not archivo_pista and "." in Path(v).name:
                        archivo_pista = v
                    fragmentos.append(v)

    ref = " ".join(fragmentos).lower()
    etiquetas: list[str] = []
    if any(k in ref for k in ("desklink", "atenea_desklink", "callbridge", "mobile/", "mobile\\")):
        etiquetas.append("desklink")

    stack = detectar_stack(archivo_pista) if archivo_pista else "generico"
    if stack == "generico":
        if "pubspec.yaml" in ref or "pubspec" in ref:
            stack = "pubspec"
        elif any(k in ref for k in (".kt", "kotlin", "callbridge", "gradle", "androidmanifest")):
            stack = "kotlin"
        elif any(k in ref for k in (".dart", "flutter", "widget_test", "desklink_api")):
            stack = "dart"
        elif any(k in ref for k in (".tsx", ".ts", ".jsx", "package.json", "vite", "react", "npm")):
            stack = "web"
        elif any(k in ref for k in (".py", "python", "pytest", "ruff", "pyside6", "fastapi")):
            stack = "python"

    return stack, etiquetas, archivo_pista


_SENAL_CODIGO_RE = re.compile(
    r"(?i)(?:\b(?:c[oó]digo|bug|error|fallo|parche|diff|refactor|compila(?:r)?|"
    r"test|tests|pytest|ruff|flutter|dart|kotlin|gradle|pubspec|npm|vite|react|"
    r"python|script|funci[oó]n|clase|endpoint|api|repo|repositorio|proyecto|"
    r"archivo|autorrepara(?:r|ci[oó]n)|overlay|desklink)\b|\.(?:py|dart|kt|kts|yaml|json|ts|tsx|js)\b)"
)


def contexto_codigo_para_agente(
    texto: str,
    *,
    observaciones: list[dict[str, Any]] | None = None,
    raiz_docs: str | Path | None = None,
    max_chars: int = 2400,
    forzar: bool = False,
    ruta_reglas_promovidas: str | Path | None = None,
) -> str:
    """Genera un bloque compacto de disciplina de parche, prohibidos y aprendizajes.

    Pensado para inyectarse en ``brain/qwen.py`` (Fase 4) solo en turnos de codigo
    (``solo_codigo=True``), respetando ``ctx_size=16384`` y sin tocar C1/D13/D30.
    Si se invoca fuera de ese filtro con ``forzar=False`` y no hay senales de codigo,
    devuelve cadena vacia para evitar contaminar prompts conversacionales.
    """
    stack, etiquetas, archivo_pista = _inferir_stack_y_etiquetas_desde_texto(
        texto, observaciones=observaciones
    )
    if (
        not forzar
        and stack == "generico"
        and not etiquetas
        and not archivo_pista
        and not _SENAL_CODIGO_RE.search(str(texto or ""))
    ):
        return ""

    disciplina = (
        "DISCIPLINA DE CODIGO Y CONTRATOS (OBLIGATORIO):\n"
        "- Ediciones quirurgicas por defecto: en archivos existentes usa SIEMPRE parches "
        "`ediciones: [{buscar, reemplazar}]` en `aplicar_cambios_proyecto` (o `operacion='editar'` "
        "en `proponer_autorreparacion`) copiando bloques literales exactos y unicos de "
        "`leer_archivo`/`leer_codigo_app`. PROHIBIDO reescribir archivos completos o `pubspec.yaml` "
        "salvo al crear un archivo nuevo.\n"
        "- Cero invencion: PROHIBIDO inventar rutas, nombres de campos, clases, metodos o "
        "dependencias que no hayas leido en el codigo o contrato real.\n"
        "- Verificacion real: tras editar un proyecto, ejecuta el runner apropiado con "
        "`ejecutar_pruebas_proyecto` (`pytest`, `ruff`, `flutter_analyze`, `flutter_test`, "
        "`gradle_compile_kotlin`, `npm_test`/`npm_lint`/`npm_build`). Si falla, corrige usando "
        "el ERROR LITERAL (`error_compacto`); nunca afirmes 'listo' sin verificacion en verde."
    )
    bloques: list[str] = [disciplina]

    # Recordatorios compactos de simbolos prohibidos relevantes al stack/etiquetas
    etiquetas_set = set(etiquetas)
    reglas_totales: list[ReglaProhibida] = list(REGLAS_PROHIBIDAS_BASE)
    ruta_prom = (
        Path(ruta_reglas_promovidas)
        if ruta_reglas_promovidas is not None
        else ruta_reglas_promovidas_defecto()
    )
    reglas_totales.extend(cargar_reglas_externas(ruta_prom))

    prohibidos_stack: list[str] = []
    for regla in reglas_totales:
        if regla.stacks and stack not in regla.stacks:
            continue
        if regla.etiquetas and not (etiquetas_set & set(regla.etiquetas)):
            continue
        prohibidos_stack.append(f"- {regla.mensaje}")
    if prohibidos_stack:
        bloques.append("REGLAS ANTI-ALUCINACION DEL STACK:\n" + "\n".join(prohibidos_stack[:8]))

    # Inyectar aprendizajes markdown solo cuando correspondan al stack/contexto
    docs_dir = (
        Path(raiz_docs)
        if raiz_docs is not None
        else Path(__file__).resolve().parent.parent / "docs"
    )
    es_flutter_ctx = stack in {"dart", "kotlin", "pubspec"} or "desklink" in etiquetas_set
    rutas_aprend: list[str | Path] = (
        sorted(docs_dir.glob("*APRENDIZAJES*.md"))
        if docs_dir.is_dir() and es_flutter_ctx
        else []
    )

    usado = sum(len(b) + 2 for b in bloques)
    disponible = max_chars - usado - 60
    if rutas_aprend and disponible >= 250:
        aprend = cargar_aprendizajes_filtrados(
            rutas_aprend,
            stack=stack,
            ruta_relativa=archivo_pista,
            etiquetas_contrato=etiquetas,
            max_chars=disponible,
        )
        if aprend:
            bloques.append(f"APRENDIZAJES RELEVANTES ({stack}):\n{aprend}")

    salida = "\n\n".join(bloques).strip()
    if len(salida) > max_chars:
        salida = salida[: max_chars - 30].rstrip() + "\n...[contexto acotado]..."
    return salida
