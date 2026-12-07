"""Skill para el Modo Stream de Atenea (N1).

Permite programar, consultar y ejecutar el modo stream.
En ejecución abre las aplicaciones requeridas por Israel:
- OBS Studio (obs/obs64)
- Spotify
- NohBoard (ubicado en C:\\Users\\ifgom\\Desktop\\kick\\NohBoard-ReWrite-v1.3.0\\NohBoard.exe)
Permite además configurar apps adicionales o cambiar escenas de OBS.
"""
from __future__ import annotations

import json
import os
import subprocess  # nosec B404
from pathlib import Path
from typing import Any

from core.schemas import ParamAbrirAplicacion

CONFIG_DIR = Path(os.environ.get("LOCALAPPDATA", "")) / "Atenea"
CONFIG_FILE = CONFIG_DIR / "stream_mode.json"

DEFAULT_NOHBOARD_DIR = Path(r"C:\Users\ifgom\Desktop\kick\NohBoard-ReWrite-v1.3.0")
DEFAULT_NOHBOARD_EXE = DEFAULT_NOHBOARD_DIR / "NohBoard.exe"

DEFAULT_CONFIG: dict[str, Any] = {
    "apps": ["obs", "spotify", "nohboard"],
    "escena": "",
    "nohboard_path": str(DEFAULT_NOHBOARD_EXE),
}


def cargar_config_stream() -> dict[str, Any]:
    if CONFIG_FILE.is_file():
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    cfg = dict(DEFAULT_CONFIG)
                    cfg.update(data)
                    return cfg
        except Exception:
            pass
    return dict(DEFAULT_CONFIG)


def guardar_config_stream(cfg: dict[str, Any]) -> None:
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


def lanzar_nohboard(ruta_exe: str | Path | None = None) -> bool:
    target = Path(ruta_exe) if ruta_exe else DEFAULT_NOHBOARD_EXE
    if not target.is_file():
        target = DEFAULT_NOHBOARD_EXE
    if target.is_file():
        cwd = str(target.parent)
        try:
            subprocess.Popen([str(target)], cwd=cwd, shell=False)  # nosec B603
            return True
        except Exception:
            return False
    return False


def modo_stream(parametros: Any, permisos: Any) -> str:
    accion = str(getattr(parametros, "accion", "ejecutar") or "ejecutar").strip().lower()
    apps_solicitadas = getattr(parametros, "apps", None)
    detalles = str(getattr(parametros, "detalles", "") or "").strip()

    cfg = cargar_config_stream()

    if accion in {"programar", "configurar"}:
        if detalles or (apps_solicitadas and len(apps_solicitadas) > 0):
            if apps_solicitadas:
                cfg["apps"] = list(apps_solicitadas)
            guardar_config_stream(cfg)
            return (
                "¡Listo, Israel! Ya dejé programado tu modo stream con OBS Studio, Spotify y NohBoard. "
                "Cuando quieras empezar tu directo sólo dime «activa modo stream» o «iniciar directo» y te lo dejo todo listo."
            )
        return (
            "¡Claro! En el modo stream tengo configurado abrir OBS Studio, Spotify y tu NohBoard desde tu carpeta de kick. "
            "¿Qué se hará o qué aplicaciones y escena de OBS te gustaría ajustar para tu directo hoy?"
        )

    if accion in {"consultar", "estado"}:
        apps_str = ", ".join(cfg.get("apps", ["obs", "spotify", "nohboard"]))
        return f"El modo stream está programado para abrir: {apps_str}."

    if accion in {"detener", "desactivar", "apagar", "salir"}:
        try:
            from core import estado_orbe

            estado_orbe.fijar_stream_overlay(False)
        except Exception:
            pass
        try:
            from skills.stream_chat import desconectar_multiplataforma

            desconectar_multiplataforma()
        except Exception:
            pass
        return "Modo stream desactivado: oculté la esfera del overlay de OBS y desconecté el chat multiplataforma."

    # Activar el overlay de la esfera en OBS y el chat multiplataforma al entrar en Stream Mode
    try:
        from core import estado_orbe

        estado_orbe.fijar_stream_overlay(True)
    except Exception:
        pass
    try:
        from skills.stream_chat import conectar_guardados

        conectar_guardados()
    except Exception:
        pass

    # Ejecutar modo stream
    from skills.apps import abrir_aplicacion

    abiertas: list[str] = []
    fallidas: list[str] = []

    apps_a_lanzar = apps_solicitadas or cfg.get("apps", ["obs", "spotify", "nohboard"])

    for app in apps_a_lanzar:
        app_id = str(app).strip().lower()
        if app_id in {"nohboard", "noh board", "noh-board"}:
            nh_path = cfg.get("nohboard_path") or DEFAULT_NOHBOARD_EXE
            if lanzar_nohboard(nh_path):
                abiertas.append("NohBoard")
            else:
                fallidas.append("NohBoard")
        elif app_id in {"obs", "obs studio", "obs64"}:
            abierto = False
            for target_obs in ("obs", "obs64"):
                try:
                    abrir_aplicacion(ParamAbrirAplicacion(app=target_obs), permisos)
                    abiertas.append("OBS Studio")
                    abierto = True
                    break
                except Exception:
                    continue
            if not abierto:
                fallidas.append("OBS")
        elif app_id == "spotify":
            try:
                abrir_aplicacion(ParamAbrirAplicacion(app="spotify"), permisos)
                abiertas.append("Spotify")
            except Exception:
                fallidas.append("Spotify")
        else:
            try:
                abrir_aplicacion(ParamAbrirAplicacion(app=app_id), permisos)
                abiertas.append(app_id.capitalize())
            except Exception:
                fallidas.append(app_id)

    # Si hay escena configurada en OBS, cambiarla
    escena = getattr(parametros, "escena", "") or cfg.get("escena", "")
    if escena:
        try:
            from skills.obs import cambiar_escena
            from core.schemas import ParamObsCambiarEscena

            cambiar_escena(ParamObsCambiarEscena(escena=escena), permisos)
        except Exception:
            pass

    resumen_apps = ", ".join(abiertas)
    if fallidas:
        return f"Modo stream activado: abrí {resumen_apps}. (No pude abrir: {', '.join(fallidas)})."
    return f"¡Modo stream activado! Ya abrí {resumen_apps}. ¡Todo listo para tu directo, a romperla!"
