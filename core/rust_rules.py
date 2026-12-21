"""Puente opcional y seguro hacia el crate PyO3 `atenea_rules`.

Si el modulo nativo no esta compilado o si `ATENEA_DISABLE_RUST=1` esta activo,
todas las llamadas hacen fallback transparente a Python puro sin romper nada.
`core/schemas.py` sigue siendo la fuente unica de verdad (D30).
"""
from __future__ import annotations

import json
import os
import types
from typing import Any, Literal, Union, get_args, get_origin

from pydantic import BaseModel, ValidationError
from pydantic_core import PydanticCustomError, PydanticUndefined

_MODULO_CACHE: Any = False  # False = aun no intentado; None = no disponible
_REGISTRO_CACHE: tuple[tuple[int, int, int], Any, dict[str, dict[str, type[BaseModel]]]] | None = None

# Acciones de schema con ganancia neta medida sobre pydantic-core (1.40x en benchmark).
# El resto de schemas ya corren en Rust via pydantic-core sin doble salto de frontera.
ACCIONES_SCHEMA_RUST: frozenset[str] = frozenset({"control_orbe"})


def rust_deshabilitado() -> bool:
    return os.environ.get("ATENEA_DISABLE_RUST", "").strip().lower() in {
        "1",
        "true",
        "si",
        "sí",
        "yes",
    }


def modo_schemas_rust() -> str:
    """Modo de enrutado para schemas: 'hibrido' (defecto), 'all' o 'off'."""
    val = os.environ.get("ATENEA_RUST_SCHEMAS", "hibrido").strip().lower()
    if val in {"all", "todo", "todos", "1", "true"}:
        return "all"
    if val in {"off", "none", "0", "false"}:
        return "off"
    return "hibrido"


def debe_usar_rust_en_schema(accion: str) -> bool:
    if not rust_activo():
        return False
    modo = modo_schemas_rust()
    if modo == "all":
        return True
    if modo == "off":
        return False
    return accion in ACCIONES_SCHEMA_RUST


def debe_usar_rust_en_propuesta() -> bool:
    return rust_activo() and modo_schemas_rust() == "all"


def cargar_modulo() -> Any | None:
    """Devuelve el modulo nativo `atenea_rules` o None si no esta activo."""
    global _MODULO_CACHE
    if rust_deshabilitado():
        return None
    if _MODULO_CACHE is False:
        try:
            import atenea_rules  # type: ignore[import-not-found]

            _MODULO_CACHE = atenea_rules
        except Exception:
            _MODULO_CACHE = None
    return _MODULO_CACHE


def rust_activo() -> bool:
    return cargar_modulo() is not None


# ---------------------------------------------------------------------------
# Introspeccion de modelos Pydantic (D30: core/schemas.py = fuente unica)
# ---------------------------------------------------------------------------


def _es_submodelo(tp: Any) -> bool:
    return isinstance(tp, type) and issubclass(tp, BaseModel)


def _clasificar_tipo(
    annotation: Any,
) -> tuple[str, list[str] | None, type[BaseModel] | None]:
    origin = get_origin(annotation)
    args = get_args(annotation)

    if origin is Literal:
        return "literal", [str(a) for a in args], None

    if origin in (Union, types.UnionType):
        sin_none = [a for a in args if a is not type(None)]
        tiene_none = len(sin_none) < len(args)
        if tiene_none and len(sin_none) == 1:
            inner = sin_none[0]
            inner_origin = get_origin(inner)
            inner_args = get_args(inner)
            if inner is str:
                return "opt_str", None, None
            if inner is int:
                return "opt_int", None, None
            if inner is float:
                return "opt_float", None, None
            if inner is bool:
                return "opt_bool", None, None
            if inner_origin is list and inner_args:
                elem = inner_args[0]
                if get_origin(elem) is dict:
                    return "opt_list_dict_any", None, None
                if _es_submodelo(elem):
                    return "opt_list_model", None, elem
        if not tiene_none and len(sin_none) == 2:
            if set(sin_none) == {int, str}:
                return "int_or_str", None, None
            if str in sin_none:
                otro = sin_none[1] if sin_none[0] is str else sin_none[0]
                if get_origin(otro) is list and get_args(otro) == (str,):
                    return "str_or_list_str", None, None

    if annotation is str:
        return "str", None, None
    if annotation is int:
        return "int", None, None
    if annotation is float:
        return "float", None, None
    if annotation is bool:
        return "bool", None, None

    if origin is dict:
        return "dict_any", None, None

    if origin is list and args:
        elem = args[0]
        if elem is str:
            return "list_str", None, None
        if get_origin(elem) is dict:
            return "list_dict_any", None, None
        if _es_submodelo(elem):
            return "list_model", None, elem

    raise TypeError(f"Tipo de campo no soportado por el bridge Rust: {annotation!r}")


def _extraer_spec_modelo(
    modelo: type[BaseModel],
    visitados: dict[str, dict[str, Any]],
    submodelos_por_modelo: dict[str, dict[str, type[BaseModel]]],
) -> None:
    nombre = modelo.__name__
    if nombre in visitados:
        return
    visitados[nombre] = {}  # placeholder para evitar ciclos
    nested_map: dict[str, type[BaseModel]] = {}
    fields_spec: dict[str, Any] = {}

    for fname, finfo in modelo.model_fields.items():
        kind, literals, item_model_cls = _clasificar_tipo(finfo.annotation)
        if item_model_cls is not None:
            nested_map[fname] = item_model_cls
            _extraer_spec_modelo(item_model_cls, visitados, submodelos_por_modelo)

        min_length = None
        max_length = None
        ge = None
        le = None
        pattern = None
        for md in finfo.metadata:
            if hasattr(md, "min_length") and getattr(md, "min_length") is not None:
                min_length = int(getattr(md, "min_length"))
            if hasattr(md, "max_length") and getattr(md, "max_length") is not None:
                max_length = int(getattr(md, "max_length"))
            if hasattr(md, "ge") and getattr(md, "ge") is not None:
                ge = float(getattr(md, "ge"))
            if hasattr(md, "le") and getattr(md, "le") is not None:
                le = float(getattr(md, "le"))
            if hasattr(md, "pattern") and getattr(md, "pattern") is not None:
                pattern = str(getattr(md, "pattern"))

        required = finfo.is_required()
        default_val: Any = None
        default_factory: str | None = None
        if not required:
            if finfo.default_factory is list:
                default_factory = "list"
            elif finfo.default_factory is dict:
                default_factory = "dict"
            elif finfo.default is not PydanticUndefined:
                default_val = finfo.default

        fields_spec[fname] = {
            "kind": kind,
            "required": required,
            "default": default_val,
            "default_factory": default_factory,
            "min_length": min_length,
            "max_length": max_length,
            "ge": ge,
            "le": le,
            "pattern": pattern,
            "literals": literals,
            "item_model": item_model_cls.__name__ if item_model_cls is not None else None,
        }

    extra_cfg = str(modelo.model_config.get("extra", "ignore"))
    visitados[nombre] = {
        "extra": extra_cfg,
        "custom": nombre,
        "fields": fields_spec,
    }
    if nested_map:
        submodelos_por_modelo[nombre] = nested_map


def obtener_registro_schemas(
    acciones: dict[str, Any],
    modelos: dict[str, type[BaseModel]],
) -> tuple[Any, dict[str, dict[str, type[BaseModel]]]] | None:
    """Devuelve `(SchemaRegistry, submodelos_por_modelo)` cacheado o None."""
    global _REGISTRO_CACHE
    mod = cargar_modulo()
    if mod is None:
        return None
    clave = (id(acciones), len(acciones), len(modelos))
    if _REGISTRO_CACHE is not None and _REGISTRO_CACHE[0] == clave:
        return _REGISTRO_CACHE[1], _REGISTRO_CACHE[2]

    modelos_spec: dict[str, dict[str, Any]] = {}
    submodelos_por_modelo: dict[str, dict[str, type[BaseModel]]] = {}
    accion_modelo: dict[str, str] = {}
    for acc, mcls in modelos.items():
        accion_modelo[acc] = mcls.__name__
        _extraer_spec_modelo(mcls, modelos_spec, submodelos_por_modelo)

    doc = {
        "acciones": {k: int(v) for k, v in acciones.items()},
        "modelos": modelos_spec,
        "accion_modelo": accion_modelo,
    }
    registro = mod.SchemaRegistry.from_json(json.dumps(doc))
    _REGISTRO_CACHE = (clave, registro, submodelos_por_modelo)
    return registro, submodelos_por_modelo


def _a_validation_error(exc: Exception) -> ValidationError:
    if len(exc.args) == 2:
        title, raw_issues = exc.args
    elif exc.args and isinstance(exc.args[0], tuple) and len(exc.args[0]) == 2:
        title, raw_issues = exc.args[0]
    else:
        title, raw_issues = ("Schema", [])
    line_errors = []
    for loc_list, msg, kind in raw_issues:
        loc_tuple = tuple(int(p) if p.isdigit() else p for p in loc_list)
        line_errors.append(
            {
                "type": PydanticCustomError(kind, "{msg}", {"msg": msg}),
                "loc": loc_tuple,
                "input": None,
            }
        )
    return ValidationError.from_exception_data(str(title), line_errors)


def _reconstruir_modelo(
    modelo_cls: type[BaseModel],
    datos: dict[str, Any],
    submodelos_por_modelo: dict[str, dict[str, type[BaseModel]]],
) -> Any:
    nested = submodelos_por_modelo.get(modelo_cls.__name__)
    if nested:
        reconstruidos = dict(datos)
        for campo, sub_cls in nested.items():
            val = reconstruidos.get(campo)
            if isinstance(val, list):
                reconstruidos[campo] = [
                    _reconstruir_modelo(sub_cls, item, submodelos_por_modelo)
                    if isinstance(item, dict)
                    else item
                    for item in val
                ]
        return modelo_cls.model_construct(**reconstruidos)
    return modelo_cls.model_construct(**datos)


def nivel_de_rust(
    acciones: dict[str, Any],
    modelos: dict[str, type[BaseModel]],
    accion: str,
    skills_dinamicas: list[str] | None = None,
) -> int | None:
    """Devuelve nivel entero usando Rust o None si Rust no esta activo."""
    res = obtener_registro_schemas(acciones, modelos)
    if res is None:
        return None
    registro, _ = res
    return int(registro.nivel_de(accion, skills_dinamicas))


def validar_rust(
    acciones: dict[str, Any],
    modelos: dict[str, type[BaseModel]],
    modelo_dinamico: type[BaseModel],
    accion: str,
    parametros: dict[str, Any] | None = None,
    skills_dinamicas: list[str] | None = None,
) -> tuple[bool, Any]:
    """Valida parametros en Rust. Devuelve `(True, instancia)` o `(False, None)` si fallback."""
    mod = cargar_modulo()
    if mod is None:
        return False, None
    res = obtener_registro_schemas(acciones, modelos)
    if res is None:
        return False, None
    registro, submodelos = res
    params_dict = parametros if parametros is not None else {}
    if not isinstance(params_dict, dict):
        # Dejar que Pydantic maneje entradas no-dict (p. ej. None o tipos raros)
        return False, None
    try:
        validado = registro.validar(accion, params_dict, skills_dinamicas)
    except mod.SchemaValidationError as exc:
        raise _a_validation_error(exc) from None
    modelo_cls = modelos.get(accion)
    if modelo_cls is None:
        return True, modelo_dinamico.model_construct(**validado)
    return True, _reconstruir_modelo(modelo_cls, validado, submodelos)


def validar_propuesta_rust(
    acciones: dict[str, Any],
    modelos: dict[str, type[BaseModel]],
    datos: dict[str, Any],
) -> tuple[str, dict[str, Any], float] | None:
    """Valida la envolvente Propuesta en Rust o devuelve None si Rust no esta activo."""
    mod = cargar_modulo()
    if mod is None:
        return None
    res = obtener_registro_schemas(acciones, modelos)
    if res is None:
        return None
    registro, _ = res
    try:
        return registro.validar_propuesta(datos)
    except mod.SchemaValidationError as exc:
        raise _a_validation_error(exc) from None
