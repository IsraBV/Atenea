"""Sistema de snapshots y rollback de archivos modificados por Atenea.

Permite que cuando el usuario retroceda o edite un mensaje, se puedan
restaurar los archivos al estado anterior al turno o deshacer los cambios,
al igual que en Antigravity.
"""
from __future__ import annotations

import os
import shutil
import subprocess  # nosec B404
import time
from pathlib import Path
from typing import Any

DIR_SNAPSHOTS = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Atenea" / "snapshots"

# Registro en memoria por id de mensaje o turno: {mensaje_id: [{"ruta": str, "backup_path": Path|None, "existia": bool}]}
_REGISTRO: dict[str, list[dict[str, Any]]] = {}
_MENSAJE_ACTUAL: str | None = None


def fijar_mensaje_activo(mensaje_id: str | None) -> None:
    global _MENSAJE_ACTUAL
    _MENSAJE_ACTUAL = str(mensaje_id).strip() if mensaje_id else None


def mensaje_activo() -> str | None:
    return _MENSAJE_ACTUAL


def guardar_snapshot_archivo(ruta: str | Path, mensaje_id: str | None = None) -> None:
    """Guarda una copia de seguridad del archivo antes de ser modificado, sobrescrito o eliminado."""
    try:
        p = Path(ruta).resolve()
        mid = mensaje_id or _MENSAJE_ACTUAL or "global"
        DIR_SNAPSHOTS.mkdir(parents=True, exist_ok=True)
        registro_mid = _REGISTRO.setdefault(mid, [])

        # Si ya guardamos un snapshot para este archivo en este mensaje, mantener el estado inicial original
        if any(item["ruta"] == str(p) for item in registro_mid):
            return

        existia = p.is_file()
        backup_path = None
        if existia:
            t = int(time.time() * 1000)
            backup_path = DIR_SNAPSHOTS / f"{mid}_{t}_{p.name}"
            shutil.copy2(p, backup_path)

        registro_mid.append({
            "ruta": str(p),
            "backup_path": str(backup_path) if backup_path else None,
            "existia": existia,
            "tiempo": time.time(),
        })
    except Exception:
        # No bloquear la skill si el snapshot falla
        pass


def obtener_archivos_modificados(mensaje_id: str) -> list[str]:
    """Retorna lista de rutas de archivos afectados por este mensaje."""
    items = _REGISTRO.get(mensaje_id, [])
    return [it["ruta"] for it in items]


def revertir_mensaje(mensaje_id: str) -> list[str]:
    """Restaura los archivos afectados por el mensaje a su estado previo."""
    items = _REGISTRO.pop(mensaje_id, [])
    revertidos: list[str] = []
    for it in reversed(items):
        try:
            p = Path(it["ruta"])
            if it["existia"] and it["backup_path"]:
                bp = Path(it["backup_path"])
                if bp.is_file():
                    p.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(bp, p)
                    revertidos.append(str(p))
                    try:
                        bp.unlink()
                    except Exception:
                        pass
            elif not it["existia"]:
                # El archivo fue creado por este mensaje, al revertir se elimina
                if p.is_file():
                    p.unlink()
                    revertidos.append(str(p))
        except Exception:
            pass
    return revertidos


def revertir_mensajes(mensaje_ids: list[str]) -> list[str]:
    """Restaura los archivos para una lista de mensajes retrocedidos."""
    revertidos: list[str] = []
    for mid in reversed(mensaje_ids):
        rev = revertir_mensaje(mid)
        revertidos.extend(rev)
    return list(dict.fromkeys(revertidos))


def revertir_git_si_aplica(directorio: str | Path) -> list[str]:
    """Si el directorio es un repositorio Git, restaura archivos modificados sin confirmación."""
    try:
        d = Path(directorio).resolve()
        if not (d / ".git").is_dir():
            return []
        res = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(d),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        lineas = [L.strip() for L in (res.stdout or "").splitlines() if L.strip()]
        if not lineas:
            return []
        # Descartar cambios sin commitear en el árbol de trabajo
        subprocess.run(
            ["git", "restore", "."],
            cwd=str(d),
            capture_output=True,
            timeout=5,
            check=False,
        )
        return [L.split(None, 1)[-1] for L in lineas]
    except Exception:
        return []
