"""Carga .env local del repo sin dependencias externas.

Solo rellena variables que no esten ya definidas en el entorno.
"""
from __future__ import annotations

import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


def cargar_env(ruta: Path | None = None) -> Path:
    env_path = Path(ruta) if ruta is not None else RAIZ / ".env"
    if not env_path.exists():
        return env_path
    try:
        for linea in env_path.read_text(encoding="utf-8").splitlines():
            linea = linea.strip()
            if not linea or linea.startswith("#") or "=" not in linea:
                continue
            k, v = linea.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v
    except Exception:
        pass

    # Cargar variables de configuración de Spotify fuera del repo si existen en %LOCALAPPDATA%\Atenea\spotify.env
    try:
        localappdata = os.environ.get("LOCALAPPDATA", "")
        if localappdata:
            archivo_spotify = Path(localappdata) / "Atenea" / "spotify.env"
            if archivo_spotify.exists():
                for linea in archivo_spotify.read_text(encoding="utf-8").splitlines():
                    linea = linea.strip()
                    if not linea or linea.startswith("#") or "=" not in linea:
                        continue
                    separador = linea.find("=")
                    if separador <= 0:
                        continue
                    k = linea[:separador].strip()
                    v = linea[separador + 1:].strip().strip('"').strip("'")
                    if k in ("ATENEA_SPOTIFY_CLIENT_ID", "ATENEA_SPOTIFY_HABILITADO", "ATENEA_INTERNET_HABILITADO"):
                        if k not in os.environ:
                            os.environ[k] = v
    except Exception:
        pass

    # Auto-detectar contraseña de OBS WebSocket si existe en la configuración local de OBS
    if "ATENEA_OBS_PASSWORD" not in os.environ:
        try:
            import json
            obs_cfg = Path(os.environ.get("APPDATA", "")) / "obs-studio" / "plugin_config" / "obs-websocket" / "config.json"
            if obs_cfg.exists():
                d_cfg = json.loads(obs_cfg.read_text(encoding="utf-8"))
                pwd = d_cfg.get("server_password", "")
                if pwd:
                    os.environ["ATENEA_OBS_PASSWORD"] = str(pwd)
        except Exception:
            pass

    return env_path
