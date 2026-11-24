"""Skill de control de OBS Studio (escenas, directo, grabacion).

Solo loopback autorizado (127.0.0.1) mediante obs-websocket v5.
"""
from __future__ import annotations

import difflib
import logging
import unicodedata
from typing import Any

from skills.screen_capture import _obs_solicitar

_LOGGER = logging.getLogger("atenea.skills.obs")


def _normalizar(texto: str) -> str:
    base = unicodedata.normalize("NFKD", texto or "")
    sin_ac = "".join(c for c in base if not unicodedata.combining(c))
    return " ".join(sin_ac.lower().strip().split())


def _buscar_mejor_escena(objetivo: str, nombres_escenas: list[str]) -> str | None:
    if not nombres_escenas:
        return None
    obj_norm = _normalizar(objetivo)
    # Limpiar palabras comunes ("escena", "de", "la", "el", "a")
    for palabra in ["escena", "la", "el", "a", "de", "cambiar", "pon"]:
        if obj_norm.startswith(palabra + " "):
            obj_norm = obj_norm[len(palabra) + 1 :].strip()
        elif obj_norm.endswith(" " + palabra):
            obj_norm = obj_norm[: -len(palabra) - 1].strip()

    # 1. Coincidencia exacta insensible a mayúsculas
    for sc in nombres_escenas:
        if _normalizar(sc) == obj_norm:
            return sc

    # 2. Subcadena contenida
    for sc in nombres_escenas:
        sc_norm = _normalizar(sc)
        if obj_norm in sc_norm or sc_norm in obj_norm:
            return sc

    # 3. Fuzzy match con difflib
    coincidencias = difflib.get_close_matches(obj_norm, [_normalizar(s) for s in nombres_escenas], n=1, cutoff=0.45)
    if coincidencias:
        for sc in nombres_escenas:
            if _normalizar(sc) == coincidencias[0]:
                return sc

    return None


def cambiar_escena(parametros: Any, permisos: Any) -> str:
    """Cambia la escena activa del programa en OBS Studio mediante obs-websocket v5."""
    cfg = permisos.config
    host = str(cfg.obs_host)
    puerto = int(cfg.obs_puerto)
    pwd_env = str(cfg.obs_password_env)
    timeout = float(cfg.obs_timeout)

    escena_solicitada = str(getattr(parametros, "escena", "") or "").strip()
    if not escena_solicitada:
        return "No indicaste a qué escena de OBS deseas cambiar."

    try:
        data_scenes = _obs_solicitar(host, puerto, pwd_env, timeout, "GetSceneList")
        raw_scenes = data_scenes.get("scenes") or []
        nombres_escenas: list[str] = []
        for s in raw_scenes:
            if isinstance(s, dict) and s.get("sceneName"):
                nombres_escenas.append(str(s["sceneName"]))
            elif isinstance(s, str):
                nombres_escenas.append(s)

        escena_destino = _buscar_mejor_escena(escena_solicitada, nombres_escenas)
        if not escena_destino:
            escena_destino = escena_solicitada

        _obs_solicitar(
            host,
            puerto,
            pwd_env,
            timeout,
            "SetCurrentProgramScene",
            datos_peticion={"sceneName": escena_destino},
        )
        return f"Listo, cambié la escena de OBS a '{escena_destino}'."
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning("Error al cambiar escena en OBS: %s", exc)
        return (
            f"No se pudo cambiar la escena en OBS Studio ({exc}). "
            f"Asegúrate de tener OBS abierto y con el WebSocket activado en el puerto {puerto}."
        )


def control_obs(parametros: Any, permisos: Any) -> str:
    """Controla acciones generales de OBS (directo, grabación o escena)."""
    cfg = permisos.config
    host = str(cfg.obs_host)
    puerto = int(cfg.obs_puerto)
    pwd_env = str(cfg.obs_password_env)
    timeout = float(cfg.obs_timeout)

    accion = str(getattr(parametros, "accion", "") or "").strip().lower()
    if accion == "cambiar_escena":
        return cambiar_escena(parametros, permisos)

    try:
        if accion == "iniciar_directo":
            _obs_solicitar(host, puerto, pwd_env, timeout, "StartStream")
            return "Inicié la transmisión en vivo en OBS Studio."
        elif accion == "detener_directo":
            _obs_solicitar(host, puerto, pwd_env, timeout, "StopStream")
            return "Detuve la transmisión en vivo en OBS Studio."
        elif accion == "toggle_directo":
            res = _obs_solicitar(host, puerto, pwd_env, timeout, "ToggleStream")
            activo = bool(res.get("outputActive", False))
            return "Transmisión en directo activada." if activo else "Transmisión en directo detenida."
        elif accion == "iniciar_grabacion":
            _obs_solicitar(host, puerto, pwd_env, timeout, "StartRecord")
            return "Inicié la grabación en OBS Studio."
        elif accion == "detener_grabacion":
            _obs_solicitar(host, puerto, pwd_env, timeout, "StopRecord")
            return "Detuve la grabación en OBS Studio."
        elif accion == "toggle_grabacion":
            res = _obs_solicitar(host, puerto, pwd_env, timeout, "ToggleRecord")
            activo = bool(res.get("outputActive", False))
            return "Grabación en OBS activada." if activo else "Grabación en OBS detenida."
        else:
            return f"Acción de OBS '{accion}' no reconocida."
    except Exception as exc:  # noqa: BLE001
        _LOGGER.warning("Error al controlar OBS (%s): %s", accion, exc)
        return (
            f"No se pudo controlar OBS ({exc}). "
            f"Verifica que OBS Studio esté ejecutándose con WebSocket en el puerto {puerto}."
        )
