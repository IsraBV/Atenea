"""Promocion automatica de errores repetidos a reglas del guardarrail (Fase 5).

Convierte fallos literales repetidos de compilador/analizador/tests en reglas
regex deterministas persistidas localmente en ``reglas_promovidas.json`` para
que ``core/code_guardrails.py`` los bloquee ANTES de tocar disco en futuros
tickets o ediciones.

Seguridad y anti-falsos-positivos:
- Solo extrae simbolos/imports/metodos concretos desde mensajes de error conocidos.
- Rechaza nombres genericos (stop-list), simbolos muy cortos y secretos.
- Requiere alcanzar ``umbral_promocion`` ocurrencias (por defecto 2) antes de
  promover automaticamente.
- Toda regla promovida es auditable y desactivable por ID sin tocar codigo.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_ENV_DIR_PROMOCION = "ATENEA_GUARDRAIL_PROMOTION_DIR"
_ENV_REGLAS_PROMOVIDAS = "ATENEA_REGLAS_PROMOVIDAS_PATH"

_SECRETO_RE = re.compile(
    r"(?i)\b(?:api[_-]?key|password|passwd|secret|private[_-]?key)\b\s*[:=]"
)

# Nombres demasiado comunes que nunca deben promoverse automaticamente como prohibidos.
_STOPLIST_SIMBOLOS = frozenset({
    "args",
    "base",
    "body",
    "build",
    "call",
    "class",
    "client",
    "code",
    "config",
    "context",
    "count",
    "data",
    "date",
    "default",
    "dict",
    "error",
    "event",
    "false",
    "file",
    "func",
    "index",
    "info",
    "init",
    "input",
    "item",
    "items",
    "json",
    "kwargs",
    "line",
    "list",
    "main",
    "message",
    "meta",
    "mode",
    "model",
    "name",
    "node",
    "none",
    "null",
    "output",
    "params",
    "path",
    "port",
    "print",
    "query",
    "request",
    "response",
    "result",
    "results",
    "root",
    "self",
    "server",
    "size",
    "state",
    "status",
    "super",
    "temp",
    "test",
    "text",
    "this",
    "time",
    "title",
    "token",
    "true",
    "type",
    "user",
    "value",
    "values",
})


@dataclass(frozen=True)
class IncidenciaExtraida:
    """Patron concreto extraido de un error literal de compilador o test."""

    firma: str
    tipo: str
    simbolo: str
    patron: str
    solo_codigo: bool
    resumen_error: str


@dataclass(frozen=True)
class ResultadoPromocion:
    """Resultado de registrar una incidencia y evaluar su promocion."""

    registrada: bool
    promovida: bool
    ocurrencias: int
    firma: str = ""
    regla_id: str = ""
    patron: str = ""
    mensaje: str = ""
    motivo_omision: str = ""

    def a_dict(self) -> dict[str, Any]:
        return asdict(self)


def dir_promocion_defecto() -> Path:
    env_dir = os.environ.get(_ENV_DIR_PROMOCION, "").strip()
    if env_dir:
        return Path(env_dir)
    base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / ".atenea"))
    return base / "Atenea" / "guardrail_rules"


def ruta_reglas_promovidas_defecto(dir_base: str | Path | None = None) -> Path:
    if dir_base is not None:
        return Path(dir_base) / "reglas_promovidas.json"
    env_file = os.environ.get(_ENV_REGLAS_PROMOVIDAS, "").strip()
    if env_file:
        return Path(env_file)
    return dir_promocion_defecto() / "reglas_promovidas.json"


def ruta_incidencias_defecto(dir_base: str | Path | None = None) -> Path:
    base = Path(dir_base) if dir_base is not None else dir_promocion_defecto()
    return base / "incidencias.json"


def _escribir_json_atomico(ruta: Path, payload: dict[str, Any]) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ""
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            delete=False,
            dir=str(ruta.parent),
            prefix=f".{ruta.name}.tmp-",
        ) as tmp:
            temporal = tmp.name
            json.dump(payload, tmp, ensure_ascii=False, indent=2)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(temporal, ruta)
    finally:
        if temporal and os.path.exists(temporal):
            try:
                os.unlink(temporal)
            except OSError:
                pass


def _leer_json_seguro(ruta: Path, defecto: dict[str, Any]) -> dict[str, Any]:
    if not ruta.is_file():
        return dict(defecto)
    try:
        raw = json.loads(ruta.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else dict(defecto)
    except (OSError, ValueError):
        return dict(defecto)


def _simbolo_es_promovible(simbolo: str, *, es_uri_o_modulo: bool = False) -> bool:
    s = simbolo.strip()
    if not s or _SECRETO_RE.search(s):
        return False
    if es_uri_o_modulo:
        return len(s) >= 3 and len(s) <= 120
    if len(s) < 4 or len(s) > 80:
        return False
    if s.lower() in _STOPLIST_SIMBOLOS:
        return False
    return bool(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", s))


def _normalizar_id(texto: str) -> str:
    limpio = re.sub(r"[^a-z0-9]+", "_", texto.lower()).strip("_")
    return limpio[:70] or "regla"


def extraer_incidencia_de_error(error_literal: str, stack: str) -> IncidenciaExtraida | None:
    """Extrae una incidencia estructurada y segura desde un error literal de compilacion/test."""
    texto = str(error_literal or "").strip()
    if not texto or _SECRETO_RE.search(texto):
        return None
    stack_low = str(stack or "generico").strip().lower()

    # 1) Dart / Flutter analyzer
    if stack_low in {"dart", "pubspec"}:
        m = re.search(r"Undefined name '([A-Za-z_][A-Za-z0-9_]*)'", texto)
        if m and _simbolo_es_promovible(m.group(1)):
            sym = m.group(1)
            return IncidenciaExtraida(
                firma=f"dart:undefined_name:{sym}",
                tipo="undefined_name",
                simbolo=sym,
                patron=rf"\b{re.escape(sym)}\b",
                solo_codigo=True,
                resumen_error=f"Undefined name '{sym}'",
            )
        m = re.search(r"The method '([A-Za-z_][A-Za-z0-9_]*)' isn't defined", texto)
        if m and _simbolo_es_promovible(m.group(1)):
            sym = m.group(1)
            return IncidenciaExtraida(
                firma=f"dart:undefined_method:{sym}",
                tipo="undefined_method",
                simbolo=sym,
                patron=rf"\.{re.escape(sym)}\s*\(",
                solo_codigo=True,
                resumen_error=f"The method '{sym}' isn't defined",
            )
        m = re.search(r"The getter '([A-Za-z_][A-Za-z0-9_]*)' isn't defined", texto)
        if m and _simbolo_es_promovible(m.group(1)):
            sym = m.group(1)
            return IncidenciaExtraida(
                firma=f"dart:undefined_getter:{sym}",
                tipo="undefined_getter",
                simbolo=sym,
                patron=rf"\.{re.escape(sym)}\b",
                solo_codigo=True,
                resumen_error=f"The getter '{sym}' isn't defined",
            )
        m = re.search(r"Target of URI doesn't exist:\s*'([^'\r\n]+)'", texto)
        if m and _simbolo_es_promovible(m.group(1), es_uri_o_modulo=True):
            uri = m.group(1).strip()
            return IncidenciaExtraida(
                firma=f"dart:missing_uri:{uri}",
                tipo="missing_uri",
                simbolo=uri,
                patron=re.escape(uri),
                solo_codigo=False,
                resumen_error=f"Target of URI doesn't exist: '{uri}'",
            )

    # 2) Kotlin / Android Gradle
    if stack_low == "kotlin":
        m = re.search(r"Unresolved reference(?:\s*:\s*|\s+')([A-Za-z_][A-Za-z0-9_]*)", texto)
        if m and _simbolo_es_promovible(m.group(1)):
            sym = m.group(1)
            return IncidenciaExtraida(
                firma=f"kotlin:unresolved_reference:{sym}",
                tipo="unresolved_reference",
                simbolo=sym,
                patron=rf"\b{re.escape(sym)}\b",
                solo_codigo=True,
                resumen_error=f"Unresolved reference: {sym}",
            )

    # 3) Python (pytest / py_compile / ruff)
    if stack_low == "python":
        m = re.search(r"ModuleNotFoundError:\s*No module named '([A-Za-z0-9_.]+)'", texto)
        if m and _simbolo_es_promovible(m.group(1), es_uri_o_modulo=True):
            mod = m.group(1).strip()
            return IncidenciaExtraida(
                firma=f"python:missing_module:{mod}",
                tipo="missing_module",
                simbolo=mod,
                patron=rf"\b(?:import|from)\s+{re.escape(mod)}\b",
                solo_codigo=True,
                resumen_error=f"No module named '{mod}'",
            )
        m = re.search(
            r"ImportError:\s*cannot import name '([A-Za-z_][A-Za-z0-9_]*)' from '([A-Za-z0-9_.]+)'",
            texto,
        )
        if m and _simbolo_es_promovible(m.group(1)):
            sym = m.group(1)
            mod = m.group(2)
            return IncidenciaExtraida(
                firma=f"python:bad_import:{mod}:{sym}",
                tipo="bad_import",
                simbolo=sym,
                patron=rf"\bfrom\s+{re.escape(mod)}\s+import\b[^\n]*\b{re.escape(sym)}\b",
                solo_codigo=True,
                resumen_error=f"cannot import name '{sym}' from '{mod}'",
            )
        m = re.search(r"AttributeError:[^\n]*has no attribute '([A-Za-z_][A-Za-z0-9_]*)'", texto)
        if m and _simbolo_es_promovible(m.group(1)):
            sym = m.group(1)
            return IncidenciaExtraida(
                firma=f"python:missing_attr:{sym}",
                tipo="missing_attr",
                simbolo=sym,
                patron=rf"\.{re.escape(sym)}\b",
                solo_codigo=True,
                resumen_error=f"has no attribute '{sym}'",
            )

    return None


def registrar_error_y_promover(
    *,
    error_literal: str,
    stack: str,
    ruta_relativa: str = "",
    etiquetas: tuple[str, ...] | list[str] = (),
    umbral_promocion: int = 2,
    dir_base: str | Path | None = None,
    patrones_existentes: set[str] | None = None,
) -> ResultadoPromocion:
    """Registra una incidencia extraida de un error literal y la promueve al cruzar el umbral."""
    incidencia = extraer_incidencia_de_error(error_literal, stack)
    if incidencia is None:
        return ResultadoPromocion(
            registrada=False,
            promovida=False,
            ocurrencias=0,
            motivo_omision="sin simbolo concreto y seguro para promocion automatica",
        )

    ahora = datetime.now(UTC).isoformat()
    ruta_inc = ruta_incidencias_defecto(dir_base)
    ruta_reglas = ruta_reglas_promovidas_defecto(dir_base)

    datos_inc = _leer_json_seguro(ruta_inc, {"version": 1, "incidencias": {}})
    mapa = datos_inc.get("incidencias")
    if not isinstance(mapa, dict):
        mapa = {}
        datos_inc["incidencias"] = mapa

    etiquetas_norm = sorted({str(e).strip().lower() for e in etiquetas if str(e).strip()})
    entrada = mapa.get(incidencia.firma)
    if not isinstance(entrada, dict):
        entrada = {
            "firma": incidencia.firma,
            "tipo": incidencia.tipo,
            "simbolo": incidencia.simbolo,
            "patron": incidencia.patron,
            "solo_codigo": incidencia.solo_codigo,
            "stack": stack.lower(),
            "etiquetas": etiquetas_norm,
            "ocurrencias": 0,
            "archivos": [],
            "ejemplos": [],
            "primera_vez": ahora,
            "ultima_vez": ahora,
            "estado": "observado",
            "regla_id": "",
        }
        mapa[incidencia.firma] = entrada

    entrada["ocurrencias"] = int(entrada.get("ocurrencias") or 0) + 1
    entrada["ultima_vez"] = ahora
    if ruta_relativa:
        archivos = list(entrada.get("archivos") or [])
        if ruta_relativa not in archivos:
            archivos.append(ruta_relativa)
        entrada["archivos"] = archivos[-10:]
    ejemplos = list(entrada.get("ejemplos") or [])
    ejemplos.append(incidencia.resumen_error[:200])
    entrada["ejemplos"] = ejemplos[-5:]

    # Si fue descartada manualmente, no volver a promover automaticamente
    if entrada.get("estado") == "descartada":
        _escribir_json_atomico(ruta_inc, datos_inc)
        return ResultadoPromocion(
            registrada=True,
            promovida=False,
            ocurrencias=int(entrada["ocurrencias"]),
            firma=incidencia.firma,
            motivo_omision="incidencia marcada manualmente como descartada",
        )

    umbral = max(1, int(umbral_promocion))
    ocurrencias = int(entrada["ocurrencias"])
    if ocurrencias < umbral:
        _escribir_json_atomico(ruta_inc, datos_inc)
        return ResultadoPromocion(
            registrada=True,
            promovida=False,
            ocurrencias=ocurrencias,
            firma=incidencia.firma,
            motivo_omision=f"ocurrencias {ocurrencias}/{umbral} (aun bajo umbral)",
        )

    # Revisar si el patron ya existe en reglas base o ya promovidas
    datos_reglas = _leer_json_seguro(ruta_reglas, {"version": 1, "reglas": []})
    reglas = datos_reglas.get("reglas")
    if not isinstance(reglas, list):
        reglas = []
        datos_reglas["reglas"] = reglas

    if patrones_existentes and incidencia.patron in patrones_existentes:
        entrada["estado"] = "ya_cubierta"
        _escribir_json_atomico(ruta_inc, datos_inc)
        return ResultadoPromocion(
            registrada=True,
            promovida=False,
            ocurrencias=ocurrencias,
            firma=incidencia.firma,
            motivo_omision="patron ya cubierto por reglas base",
        )

    regla_id = f"promovida_{_normalizar_id(incidencia.firma)}"
    existente = next(
        (r for r in reglas if isinstance(r, dict) and r.get("id") == regla_id),
        None,
    )
    mensaje = (
        f"PROHIBIDO `{incidencia.simbolo}` (promovida tras {ocurrencias} fallos repetidos en "
        f"{stack.lower()}): {incidencia.resumen_error}."
    )
    if existente is not None:
        existente["ocurrencias"] = ocurrencias
        existente["actualizada_en"] = ahora
        existente["mensaje"] = mensaje
        entrada["estado"] = "promovida"
        entrada["regla_id"] = regla_id
        _escribir_json_atomico(ruta_reglas, datos_reglas)
        _escribir_json_atomico(ruta_inc, datos_inc)
        return ResultadoPromocion(
            registrada=True,
            promovida=False,
            ocurrencias=ocurrencias,
            firma=incidencia.firma,
            regla_id=regla_id,
            patron=incidencia.patron,
            mensaje=mensaje,
            motivo_omision="regla ya promovida previamente (contador actualizado)",
        )

    nueva_regla = {
        "id": regla_id,
        "patron": incidencia.patron,
        "mensaje": mensaje,
        "stacks": [stack.lower()] if stack.lower() != "generico" else [],
        "etiquetas": etiquetas_norm,
        "solo_codigo": incidencia.solo_codigo,
        "firma": incidencia.firma,
        "ocurrencias": ocurrencias,
        "promovida_en": ahora,
    }
    reglas.append(nueva_regla)
    entrada["estado"] = "promovida"
    entrada["regla_id"] = regla_id

    _escribir_json_atomico(ruta_reglas, datos_reglas)
    _escribir_json_atomico(ruta_inc, datos_inc)
    return ResultadoPromocion(
        registrada=True,
        promovida=True,
        ocurrencias=ocurrencias,
        firma=incidencia.firma,
        regla_id=regla_id,
        patron=incidencia.patron,
        mensaje=mensaje,
    )


def promover_regla_manual(
    *,
    regla_id: str,
    patron: str,
    mensaje: str,
    stacks: tuple[str, ...] | list[str] = (),
    etiquetas: tuple[str, ...] | list[str] = (),
    solo_codigo: bool = True,
    dir_base: str | Path | None = None,
) -> dict[str, Any]:
    """Permite promover manualmente una regla regex auditada al catalogo local."""
    rid = _normalizar_id(regla_id)
    re.compile(patron)  # valida regex antes de persistir
    ruta_reglas = ruta_reglas_promovidas_defecto(dir_base)
    datos = _leer_json_seguro(ruta_reglas, {"version": 1, "reglas": []})
    reglas = datos.get("reglas")
    if not isinstance(reglas, list):
        reglas = []
        datos["reglas"] = reglas

    reglas[:] = [r for r in reglas if not (isinstance(r, dict) and r.get("id") == rid)]
    nueva = {
        "id": rid,
        "patron": patron,
        "mensaje": mensaje.strip() or f"Patron prohibido: {patron}",
        "stacks": [str(s).strip().lower() for s in stacks if str(s).strip()],
        "etiquetas": [str(e).strip().lower() for e in etiquetas if str(e).strip()],
        "solo_codigo": bool(solo_codigo),
        "origen": "manual",
        "promovida_en": datetime.now(UTC).isoformat(),
    }
    reglas.append(nueva)
    _escribir_json_atomico(ruta_reglas, datos)
    return nueva


def desactivar_regla_promovida(
    regla_id: str,
    *,
    dir_base: str | Path | None = None,
) -> bool:
    """Elimina una regla promovida y marca su incidencia como descartada."""
    ruta_reglas = ruta_reglas_promovidas_defecto(dir_base)
    ruta_inc = ruta_incidencias_defecto(dir_base)
    datos = _leer_json_seguro(ruta_reglas, {"version": 1, "reglas": []})
    reglas = datos.get("reglas")
    if not isinstance(reglas, list):
        return False
    antes = len(reglas)
    firma_asociada = ""
    restantes: list[Any] = []
    for r in reglas:
        if isinstance(r, dict) and r.get("id") == regla_id:
            firma_asociada = str(r.get("firma") or "")
            continue
        restantes.append(r)
    if len(restantes) == antes:
        return False
    datos["reglas"] = restantes
    _escribir_json_atomico(ruta_reglas, datos)

    if firma_asociada and ruta_inc.is_file():
        datos_inc = _leer_json_seguro(ruta_inc, {"version": 1, "incidencias": {}})
        mapa = datos_inc.get("incidencias")
        if isinstance(mapa, dict) and isinstance(mapa.get(firma_asociada), dict):
            mapa[firma_asociada]["estado"] = "descartada"
            _escribir_json_atomico(ruta_inc, datos_inc)
    return True


def listar_reglas_promovidas(*, dir_base: str | Path | None = None) -> list[dict[str, Any]]:
    ruta_reglas = ruta_reglas_promovidas_defecto(dir_base)
    datos = _leer_json_seguro(ruta_reglas, {"version": 1, "reglas": []})
    reglas = datos.get("reglas")
    return [r for r in reglas if isinstance(r, dict)] if isinstance(reglas, list) else []


def listar_incidencias(*, dir_base: str | Path | None = None) -> list[dict[str, Any]]:
    ruta_inc = ruta_incidencias_defecto(dir_base)
    datos = _leer_json_seguro(ruta_inc, {"version": 1, "incidencias": {}})
    mapa = datos.get("incidencias")
    if not isinstance(mapa, dict):
        return []
    items = [v for v in mapa.values() if isinstance(v, dict)]
    items.sort(key=lambda item: (-int(item.get("ocurrencias") or 0), str(item.get("firma") or "")))
    return items
