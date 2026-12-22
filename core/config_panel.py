"""Cambios de configuracion que aprueba Israel desde el panel.

Atenea nunca llama a estas funciones: solo el endpoint del panel, previa
confirmacion explicita del usuario y con el token de la API. Todo se valida,
se comprueba reparsando el TOML y se escribe de forma atomica (R2/D7).
"""
from __future__ import annotations

import json
import os
import re
import secrets
import sys
import time
import tomllib
from pathlib import Path
from typing import Any

from core.permissions import DIR_CONFIG, RAIZ

ID_APP = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
SIMPLE_EXE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.exe$", re.IGNORECASE)

# Propuestas en RAM: el chat solo sugiere, nunca concede permisos.
_propuestas: dict[str, str] = {}

_EJECUTABLES_SUGERIDOS = {
    "spotify": "spotify.exe",
    "discord": "Discord.exe",
    "obs": "obs64.exe",
    "chrome": "chrome.exe",
    "firefox": "firefox.exe",
}

RUTA_DATOS_LOCAL = Path(
    os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")
) / "Atenea"


def ruta_token_local() -> Path:
    """Token compartido por el servidor y el lanzador del escritorio.

    Vive fuera del repositorio. ``ATENEA_TOKEN_PATH`` permite aislarlo en
    pruebas o en una instalación distinta.
    """
    return Path(
        os.environ.get("ATENEA_TOKEN_PATH", RUTA_DATOS_LOCAL / "token.txt")
    ).expanduser()


def leer_token_local() -> str:
    """Devuelve el token guardado, o ``''`` si todavía no existe."""
    ruta = ruta_token_local()
    if not ruta.is_file():
        return ""
    return ruta.read_text(encoding="utf-8").strip()


def crear_token_local() -> str:
    """Crea el token una sola vez; nunca sobrescribe uno existente."""
    actual = leer_token_local()
    if actual:
        return actual
    token = secrets.token_urlsafe(32)
    ruta = ruta_token_local()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(token + "\n", encoding="utf-8", newline="\n")
    return token


class ConfigInvalida(ValueError):
    """El cambio pedido no cumple las reglas de la lista blanca."""


def validar_app(app: str, ejecutable: str) -> tuple[str, str]:
    """Devuelve el id y el ejecutable normalizados o lanza ConfigInvalida."""
    id_app = str(app).strip().lower()
    if not ID_APP.fullmatch(id_app):
        raise ConfigInvalida("el id debe usar letras minusculas, numeros o guion bajo")
    valor = str(ejecutable).strip().strip("'\"")
    if not valor or any(caracter in valor for caracter in "\r\n\t"):
        raise ConfigInvalida("el ejecutable no puede estar vacio ni tener saltos de linea")
    if valor.lower().startswith("shell:appsfolder\\"):
        if len(valor) <= len("shell:AppsFolder\\") or any(c in valor for c in ["\"", "'", ";", "&", "|", "`"]):
            raise ConfigInvalida("AppID de AppsFolder invalido")
        return id_app, valor
        raise ConfigInvalida("el ejecutable no puede estar vacio ni tener saltos de linea")
    if "/" in valor or "\\" in valor:
        ruta = Path(valor)
        if not ruta.is_absolute():
            raise ConfigInvalida("la ruta del ejecutable debe ser absoluta")
        if ruta.suffix.lower() != ".exe":
            raise ConfigInvalida("la ruta debe apuntar a un .exe")
        resuelta = ruta.resolve()
        if resuelta == RAIZ or resuelta.is_relative_to(RAIZ):
            raise ConfigInvalida("no se puede ejecutar codigo del propio proyecto")
        return id_app, str(resuelta)
    if not SIMPLE_EXE.fullmatch(valor):
        raise ConfigInvalida("el nombre simple debe terminar en .exe")
    return id_app, valor


def leer_apps(dir_config: Path | None = None) -> dict[str, str]:
    base = Path(dir_config) if dir_config is not None else DIR_CONFIG
    ruta = base / "allowed_apps.toml"
    if not ruta.exists():
        return {}
    with ruta.open("rb") as fh:
        datos = tomllib.load(fh)
    crudos = datos.get("apps", {})
    return {str(k).strip().lower(): str(v) for k, v in crudos.items()}


def _escribir_atomico(ruta: Path, contenido: str) -> None:
    """Escribe el TOML validado con un reemplazo atomico y tolerancia a bloqueos en Windows."""
    temporal = ruta.with_name(ruta.name + ".tmp")
    temporal.write_text(contenido, encoding="utf-8", newline="\n")
    for intento in range(5):
        try:
            os.replace(temporal, ruta)
            return
        except OSError:
            if intento == 4:
                ruta.write_text(contenido, encoding="utf-8", newline="\n")
                try:
                    temporal.unlink(missing_ok=True)
                except Exception:
                    pass
                return
            time.sleep(0.05 * (intento + 1))


def guardar_apps(apps: dict[str, str], dir_config: Path | None = None) -> dict[str, str]:
    """Reemplaza la lista blanca por un diccionario ya validado."""
    base = Path(dir_config) if dir_config is not None else DIR_CONFIG
    base.mkdir(parents=True, exist_ok=True)
    normalizadas: dict[str, str] = {}
    for app, ejecutable in apps.items():
        id_app, valor = validar_app(str(app), str(ejecutable))
        normalizadas[id_app] = valor
    lineas = [
        "# Lista blanca de aplicaciones. id = ejecutable",
        "# Editada por Israel desde el panel; Atenea no la modifica.",
        "[apps]",
    ]
    lineas.extend(f"{clave} = {json.dumps(valor)}" for clave, valor in sorted(normalizadas.items()))
    contenido = "\n".join(lineas) + "\n"
    tomllib.loads(contenido)  # nunca escribir un TOML que no se pueda leer
    _escribir_atomico(base / "allowed_apps.toml", contenido)
    return normalizadas


def leer_lista_negra(dir_config: Path | None = None) -> dict[str, str]:
    base = Path(dir_config) if dir_config is not None else DIR_CONFIG
    ruta = base / "blocked_apps.toml"
    if not ruta.exists():
        return {}
    with ruta.open("rb") as fh:
        datos = tomllib.load(fh)
    crudos = datos.get("bloqueadas", datos.get("apps", {}))
    return {str(k).strip().lower(): str(v) for k, v in crudos.items()}


def guardar_lista_negra(bloqueadas: dict[str, str], dir_config: Path | None = None) -> dict[str, str]:
    """Guarda la lista negra de aplicaciones bloqueadas."""
    base = Path(dir_config) if dir_config is not None else DIR_CONFIG
    base.mkdir(parents=True, exist_ok=True)
    normalizadas: dict[str, str] = {}
    for app, ejecutable in bloqueadas.items():
        id_app, valor = validar_app(str(app), str(ejecutable))
        normalizadas[id_app] = valor
    lineas = [
        "# Lista negra de aplicaciones prohibidas (bloqueadas).",
        "# Atenea tiene estrictamente prohibido abrir o manipular estas apps.",
        "[bloqueadas]",
    ]
    lineas.extend(f"{clave} = {json.dumps(valor)}" for clave, valor in sorted(normalizadas.items()))
    contenido = "\n".join(lineas) + "\n"
    tomllib.loads(contenido)
    _escribir_atomico(base / "blocked_apps.toml", contenido)
    return normalizadas


def _actualizar_literal(
    seccion: str,
    clave: str,
    literal: str,
    esperado: Any,
    dir_config: Path | None = None,
) -> None:
    base = Path(dir_config) if dir_config is not None else DIR_CONFIG
    ruta = base / "settings.toml"
    if not ruta.exists():
        raise ConfigInvalida("no existe settings.toml")
    if not re.fullmatch(r"[a-z0-9_]+", seccion) or not re.fullmatch(r"[a-z0-9_]+", clave):
        raise ConfigInvalida("nombre de seccion o clave invalido")

    lineas = ruta.read_text(encoding="utf-8").splitlines()
    cabecera = f"[{seccion}]"
    inicio = next((i for i, linea in enumerate(lineas) if linea.strip() == cabecera), None)
    if inicio is None:
        if lineas and lineas[-1].strip():
            lineas.append("")
        lineas.extend([cabecera, f"{clave} = {literal}"])
    else:
        fin = next(
            (i for i in range(inicio + 1, len(lineas)) if lineas[i].lstrip().startswith("[")),
            len(lineas),
        )
        destino = next(
            (
                i
                for i in range(inicio + 1, fin)
                if re.match(rf"^\s*{re.escape(clave)}\s*=", lineas[i])
            ),
            None,
        )
        nueva = f"{clave} = {literal}"
        if destino is None:
            lineas.insert(inicio + 1, nueva)
        else:
            lineas[destino] = nueva

    contenido = "\n".join(lineas) + "\n"
    datos = tomllib.loads(contenido)
    obtenido = datos.get(seccion, {}).get(clave)
    if isinstance(esperado, bool):
        ok = obtenido is esperado
    elif isinstance(esperado, int) and not isinstance(esperado, bool):
        ok = isinstance(obtenido, int) and not isinstance(obtenido, bool) and obtenido == esperado
    elif isinstance(esperado, float):
        ok = isinstance(obtenido, (int, float)) and float(obtenido) == float(esperado)
    else:
        ok = obtenido == esperado
    if not ok:
        raise ConfigInvalida("no se pudo aplicar el cambio")
    _escribir_atomico(ruta, contenido)


def actualizar_bool(
    seccion: str,
    clave: str,
    valor: bool,
    dir_config: Path | None = None,
) -> None:
    """Cambia un booleano de settings.toml sin tocar ninguna otra clave."""
    _actualizar_literal(seccion, clave, str(bool(valor)).lower(), bool(valor), dir_config)


def actualizar_int(
    seccion: str,
    clave: str,
    valor: int,
    dir_config: Path | None = None,
) -> None:
    """Cambia un entero de settings.toml sin tocar ninguna otra clave."""
    if isinstance(valor, bool) or not isinstance(valor, int):
        raise ConfigInvalida("valor entero invalido")
    _actualizar_literal(seccion, clave, str(int(valor)), int(valor), dir_config)


def actualizar_str(
    seccion: str,
    clave: str,
    valor: str,
    dir_config: Path | None = None,
) -> None:
    """Cambia un string de settings.toml sin tocar ninguna otra clave."""
    if not isinstance(valor, str):
        raise ConfigInvalida("valor de texto invalido")
    _actualizar_literal(seccion, clave, json.dumps(valor), valor, dir_config)


def actualizar_float(
    seccion: str,
    clave: str,
    valor: float,
    dir_config: Path | None = None,
) -> None:
    """Cambia un numero flotante de settings.toml sin tocar ninguna otra clave."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        raise ConfigInvalida("valor numerico invalido")
    _actualizar_literal(seccion, clave, str(float(valor)), float(valor), dir_config)


_VOZ_DEFAULTS: dict[str, Any] = {
    "n1_sin_confirmacion": True,
    "stt_habilitado": False,
    "stt_idioma": "es",
    "stt_modelo": "large-v3-turbo",
    "tts_habilitado": False,
    "chat_reproducir_audio": True,
    "overlay_habilitado": False,
    "curiosidad_proactiva": True,
    "intervalo_curiosidad_minutos": 12,
    "iniciativa_confianza_minima": 0.75,
    "iniciativa_cooldown_minutos": 30,
    "iniciativa_no_interrumpir_juego": True,
    # Comentarios espontáneos sobre la pantalla compartida durante el directo.
    "comentario_pantalla_habilitado": True,
    "comentario_pantalla_intervalo_segundos": 4,
    "comentario_pantalla_cooldown_segundos": 90,
    "comentario_pantalla_cambio_minimo": 0.08,
    "comentario_pantalla_silencio_usuario_segundos": 12,
    "comentario_pantalla_max_por_hora": 30,
    "ocr_habilitado": False,
    "ocr_fps_habilitado": False,
    "ocr_chat_habilitado": False,
    "push_to_talk": True,
    "push_to_talk_modo": "hold",
    "push_to_talk_tecla": "ctrl+space",
    "push_to_talk_sonido": True,
    "push_to_talk_indicador": True,
    "push_to_talk_silenciar_audio": False,
    "tts_voz": "VoiceLab-atenea_natural (Atenea Natural - VoiceStudio / Local)",
    "tts_velocidad": 0,
    "tts_volumen": 100,
    "dispositivo_entrada": "",
    "dispositivo_salida": "",
    "ocr_intervalo_ms": 1000,
    "ocr_idioma": "spa+eng",
    "overlay_siempre_visible": True,
    "overlay_opacidad": 0.92,
    "overlay_ancho": 420,
    "overlay_alto": 180,
    "overlay_x": 24,
    "overlay_y": 24,
    "overlay_posicion": "top-center",
    "overlay_sensibilidad": 10,
    "overlay_bloquear_juegos": True,
    # Dock/accesos rapidos
    "overlay_dock_habilitado": False,
    "overlay_dock_auto_ocultar": True,
    "overlay_dock_alto": 72,
    "overlay_dock_opacidad": 0.96,
    # Vision de pantalla (opt-in, local): captura como dato (R4), no instruccion.
    "vision_pantalla_habilitada": False,
    "vision_pantalla_completa": True,
    "vision_region_x": 0,
    "vision_region_y": 0,
    "vision_region_ancho": 1280,
    "vision_region_alto": 720,
}


def leer_voz(dir_config: Path | None = None) -> dict[str, Any]:
    """Lee [voz] de settings.toml con valores seguros por defecto (opt-in)."""
    base = Path(dir_config) if dir_config is not None else DIR_CONFIG
    ruta = base / "settings.toml"
    if not ruta.exists():
        return dict(_VOZ_DEFAULTS)
    with ruta.open("rb") as fh:
        datos = tomllib.load(fh)
    voz = datos.get("voz", {})
    if not isinstance(voz, dict):
        return dict(_VOZ_DEFAULTS)
    resultado = dict(_VOZ_DEFAULTS)
    for clave, defecto in _VOZ_DEFAULTS.items():
        valor = voz.get(clave, defecto)
        if isinstance(defecto, bool):
            resultado[clave] = valor if type(valor) is bool else defecto
        elif isinstance(defecto, int) and not isinstance(defecto, bool):
            resultado[clave] = int(valor) if type(valor) in {int} and not isinstance(valor, bool) else defecto
        elif isinstance(defecto, float):
            resultado[clave] = (
                float(valor) if type(valor) in {int, float} and not isinstance(valor, bool) else defecto
            )
        elif isinstance(defecto, str):
            resultado[clave] = str(valor) if isinstance(valor, str) else defecto
    return resultado


def registrar_propuesta(app: str, ejecutable: str | None = None) -> str:
    """Guarda en RAM una sugerencia para el panel; nunca ejecuta ni concede permisos."""
    id_app = str(app).strip().lower()
    if not ID_APP.fullmatch(id_app):
        id_app = re.sub(r"[^a-z0-9_]+", "_", id_app).strip("_")[:64]
    if not ID_APP.fullmatch(id_app):
        raise ConfigInvalida("id de app invalido")
    exe = str(ejecutable or "").strip().strip('"')
    if not exe:
        try:
            from core.app_resolver import resolver_app
            hallada = resolver_app(id_app)
            if hallada and hallada.get("ejecutable"):
                exe = str(hallada["ejecutable"])
        except Exception:
            pass
    if not exe:
        exe = _EJECUTABLES_SUGERIDOS.get(id_app, f"{id_app}.exe")
    _propuestas[id_app] = exe
    return (
        f"Encontré '{id_app}' como posible app ({id_app} = '{exe}'). "
        "La dejé como propuesta en el panel (Configuración > Apps); confírmala ahí si quieres agregarla."
    )


def propuestas_pendientes() -> dict[str, str]:
    return dict(_propuestas)


def descartar_propuesta(app: str) -> None:
    _propuestas.pop(str(app).strip().lower(), None)


def guardar_voz(valores: dict[str, Any], dir_config: Path | None = None) -> dict[str, Any]:
    """Guarda [voz] en settings.toml. Solo claves conocidas; validacion estricta."""
    base = Path(dir_config) if dir_config is not None else DIR_CONFIG
    actual = leer_voz(base)
    for clave, defecto in _VOZ_DEFAULTS.items():
        if clave not in valores:
            continue
        v = valores[clave]
        if isinstance(defecto, bool):
            if isinstance(v, str):
                actual[clave] = v.strip().lower() in ("true", "1", "yes", "si", "on")
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                actual[clave] = bool(v)
            elif isinstance(v, bool):
                actual[clave] = v
            else:
                actual[clave] = defecto
        elif isinstance(defecto, int) and not isinstance(defecto, bool):
            if isinstance(v, bool):
                actual[clave] = int(v)
            else:
                try:
                    actual[clave] = int(v)
                except (ValueError, TypeError):
                    actual[clave] = defecto
        elif isinstance(defecto, float):
            if isinstance(v, bool):
                actual[clave] = float(v)
            else:
                try:
                    actual[clave] = float(v)
                except (ValueError, TypeError):
                    actual[clave] = defecto
        elif isinstance(defecto, str):
            if v is None:
                actual[clave] = ""
            elif not isinstance(v, str):
                actual[clave] = str(v)[:200]
            else:
                actual[clave] = v[:200]
    # Rangos seguros con proteccion de tipo
    try:
        actual["tts_velocidad"] = max(-10, min(10, int(actual.get("tts_velocidad", 0))))
    except Exception:
        actual["tts_velocidad"] = 0
    try:
        actual["ocr_intervalo_ms"] = max(200, min(10000, int(actual.get("ocr_intervalo_ms", 1000))))
    except Exception:
        actual["ocr_intervalo_ms"] = 1000
    try:
        actual["overlay_opacidad"] = max(0.2, min(1.0, float(actual.get("overlay_opacidad", 0.92))))
    except Exception:
        actual["overlay_opacidad"] = 0.92
    try:
        actual["overlay_dock_opacidad"] = max(0.2, min(1.0, float(actual.get("overlay_dock_opacidad", 0.96))))
    except Exception:
        actual["overlay_dock_opacidad"] = 0.96
    try:
        actual["overlay_ancho"] = max(200, min(1200, int(actual.get("overlay_ancho", 420))))
    except Exception:
        actual["overlay_ancho"] = 420
    try:
        actual["overlay_alto"] = max(80, min(800, int(actual.get("overlay_alto", 180))))
    except Exception:
        actual["overlay_alto"] = 180
    try:
        actual["overlay_dock_alto"] = max(40, min(160, int(actual.get("overlay_dock_alto", 72))))
    except Exception:
        actual["overlay_dock_alto"] = 72
    for k in ("overlay_x", "overlay_y", "vision_region_x", "vision_region_y"):
        try:
            actual[k] = max(0, min(10000, int(actual.get(k, 0))))
        except Exception:
            actual[k] = 0
    for k in ("vision_region_ancho", "vision_region_alto"):
        try:
            actual[k] = max(64, min(7680, int(actual.get(k, 1280))))
        except Exception:
            actual[k] = 1280
    try:
        actual["comentario_pantalla_intervalo_segundos"] = max(
            3, min(5, int(actual.get("comentario_pantalla_intervalo_segundos", 4)))
        )
    except Exception:
        actual["comentario_pantalla_intervalo_segundos"] = 4
    try:
        actual["comentario_pantalla_cooldown_segundos"] = max(
            45, min(600, int(actual.get("comentario_pantalla_cooldown_segundos", 90)))
        )
    except Exception:
        actual["comentario_pantalla_cooldown_segundos"] = 90
    try:
        actual["comentario_pantalla_cambio_minimo"] = max(
            0.01, min(0.50, float(actual.get("comentario_pantalla_cambio_minimo", 0.08)))
        )
    except Exception:
        actual["comentario_pantalla_cambio_minimo"] = 0.08
    try:
        actual["comentario_pantalla_silencio_usuario_segundos"] = max(
            5,
            min(
                120,
                int(
                    actual.get(
                        "comentario_pantalla_silencio_usuario_segundos", 12
                    )
                ),
            ),
        )
    except Exception:
        actual["comentario_pantalla_silencio_usuario_segundos"] = 12
    try:
        actual["comentario_pantalla_max_por_hora"] = max(
            1, min(120, int(actual.get("comentario_pantalla_max_por_hora", 30)))
        )
    except Exception:
        actual["comentario_pantalla_max_por_hora"] = 30

    ruta = base / "settings.toml"
    contenido = ruta.read_text(encoding="utf-8") if ruta.exists() else ""
    # Reemplazar o agregar bloque [voz]
    bloque = "[voz]\n"
    for k in _VOZ_DEFAULTS:
        v = actual[k]
        if isinstance(v, bool):
            bloque += f"{k} = {str(v).lower()}\n"
        elif isinstance(v, int) and not isinstance(v, bool):
            bloque += f"{k} = {int(v)}\n"
        elif isinstance(v, float):
            bloque += f"{k} = {v}\n"
        else:
            sv = str(v).replace(chr(92), chr(92)*2).replace('"', chr(92)+'"')
            bloque += f'{k} = "{sv}"\n'
    import re
    patron = re.compile(r"(?ms)^\[voz\]\n.*?(?=^\[[^\]]+\]|\Z)")
    if patron.search(contenido):
        contenido = patron.sub(bloque + "\n", contenido)
    else:
        contenido = contenido.rstrip() + "\n\n" + bloque
    _escribir_atomico(ruta, contenido)
    return leer_voz(base)


def consultar_inicio_windows() -> bool:
    """Verifica si Atenea está configurada para iniciar con Windows en el registro HKCU."""
    if sys.platform != "win32":
        return False
    try:
        import winreg

        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, "Atenea")
            return bool(val)
    except FileNotFoundError:
        return False
    except Exception:
        return False


def configurar_inicio_windows(activar: bool) -> bool:
    """Configura o elimina el inicio automático de Atenea al encender Windows."""
    if sys.platform != "win32":
        return False
    import winreg

    key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    if activar:
        raiz = RAIZ
        lanzador_vbs = raiz / "scripts" / "iniciar_atenea.vbs"
        if lanzador_vbs.exists():
            comando = f'wscript.exe //B "{lanzador_vbs}"'
        else:
            pythonw = raiz / ".venv" / "Scripts" / "pythonw.exe"
            if not pythonw.exists():
                pythonw = Path(sys.executable).parent / "pythonw.exe"
            if not pythonw.exists():
                pythonw = Path(sys.executable)
            script = raiz / "app" / "desktop_app.py"
            comando = f'"{pythonw}" "{script}"'
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "Atenea", 0, winreg.REG_SZ, comando)
        # Asegurar que no quedó marcada como deshabilitada en StartupApproved
        try:
            approved_path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, approved_path, 0, winreg.KEY_SET_VALUE) as akey:
                winreg.DeleteValue(akey, "Atenea")
        except FileNotFoundError:
            pass
        except Exception:
            pass
        return True
    else:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, "Atenea")
        except FileNotFoundError:
            pass
        return False


def leer_sistema(_dir_config: Path | None = None) -> dict[str, Any]:
    """Devuelve la configuración del sistema (inicio con Windows, minimizar al cerrar, etc.)."""
    base = _dir_config or (RAIZ / "config")
    ruta = base / "settings.toml"
    minimizar = True
    if ruta.exists():
        try:
            with open(ruta, "rb") as fh:
                datos = tomllib.load(fh)
                minimizar = bool(datos.get("sistema", {}).get("minimizar_al_cerrar", True))
        except Exception:
            pass
    return {
        "iniciar_con_windows": consultar_inicio_windows(),
        "minimizar_al_cerrar": minimizar,
    }


def guardar_sistema(valores: dict[str, Any], dir_config: Path | None = None) -> dict[str, Any]:
    """Actualiza la configuración del sistema."""
    if "iniciar_con_windows" in valores:
        activar = bool(valores["iniciar_con_windows"])
        configurar_inicio_windows(activar)
    if "minimizar_al_cerrar" in valores:
        actualizar_bool("sistema", "minimizar_al_cerrar", bool(valores["minimizar_al_cerrar"]), dir_config)
    return leer_sistema(dir_config)


_LLM_DEFAULTS: dict[str, Any] = {
    "habilitado": True,
    "url": "http://127.0.0.1:1234/v1",
    "modelo": "qwen4-35b-a3b",
    # Alias que anuncia llama-server; debe coincidir con --alias del motor.
    "alias": "qwen4-35b-a3b",
    # Nombre del perfil elegido en el panel (Normal / Modo Juego / Razonamiento Máximo).
    "perfil": "Normal",
    # GGUF del cerebro. Los perfiles solo cambian el Tamano de la cache MoE.
    "ruta_modelo": r"C:\Users\ifgom\Atenea\models\Qwen4\Qwen4-35B-A3B-Q4_K_M-00001-of-00003.gguf",
    "ruta_mmproj": r"C:\Users\ifgom\Atenea\models\Qwen4\mmproj-Qwen4-35B-A3B-Q8_0.gguf",
    # Vacío = autodetección (llama.cpp-qwen4 primero, luego el build anterior).
    "ruta_llama_server": "",
    "image_min_tokens": 1024,
    "reasoning_preserve": False,
    # Muestreo y personalidad en tiempo real
    "temperatura": 0.70,
    "top_p": 0.80,
    "top_k": 20,
    "min_p": 0.0,
    "typical_p": 1.0,
    "presence_penalty": 1.5,
    "frequency_penalty": 0.0,
    "repeat_penalty": 1.0,
    "repeat_last_n": 64,
    "dynatemp_range": 0.0,
    "dry_multiplier": 0.0,
    "seed": -1,
    # Razonamiento, extension y memoria conversacional
    "thinking_habilitado": False,
    "thinking_en_voz": False,
    "reasoning_budget": 0,
    "max_tokens": 3500,
    "max_tokens_voz": 512,
    "max_historial": 12,
    "timeout_segundos": 120.0,
    # Hardware RAM (64 GB) vs VRAM (RTX 3080) y motor llama-server
    "cpu_moe": True,
    "n_cpu_moe": 0,
    "moe_cache_mib": 0,
    "ngl": 99,
    "mmproj_offload": False,
    "kv_offload": True,
    "fit_habilitado": False,
    "fit_target": 4096,
    "ctx_size": 8192,
    "batch_size": 512,
    "ubatch_size": 128,
    "flash_attn": True,
    "cache_type_k": "q8_0",
    "cache_type_v": "q8_0",
    "threads": 8,
    "threads_batch": 16,
    "parallel": 1,
    "load_mode": "auto",
}

_CACHE_TYPES_VALIDOS = frozenset({"q4_0", "q8_0", "f16"})
_LOAD_MODES_VALIDOS = frozenset({"auto", "none", "mmap", "mlock", "mmap+mlock", "dio"})


def _normalizar_valor_llm(clave: str, valor: Any, defecto: Any) -> Any:
    """Valida y acota los parametros de Qwen y llama-server antes de guardarlos."""
    if isinstance(defecto, bool):
        return bool(valor)
    if isinstance(defecto, int) and not isinstance(defecto, bool):
        n = int(valor)
        rangos_int: dict[str, tuple[int, int]] = {
            "top_k": (0, 200),
            "repeat_last_n": (0, 2048),
            "seed": (-1, 2_147_483_647),
            "reasoning_budget": (-1, 16384),
            "max_tokens": (128, 16384),
            "max_tokens_voz": (32, 2048),
            "max_historial": (1, 32),
            "n_cpu_moe": (0, 64),
            "moe_cache_mib": (0, 8192),
            "ngl": (0, 99),
            "fit_target": (512, 8192),
            "ctx_size": (2048, 65536),
            "batch_size": (128, 4096),
            "ubatch_size": (64, 2048),
            "threads": (1, 32),
            "threads_batch": (1, 64),
            "parallel": (1, 8),
        }
        lo, hi = rangos_int.get(clave, (-1_000_000, 1_000_000))
        return max(lo, min(hi, n))
    if isinstance(defecto, float):
        x = float(valor)
        rangos_float: dict[str, tuple[float, float]] = {
            "temperatura": (0.0, 2.0),
            "top_p": (0.05, 1.0),
            "min_p": (0.0, 1.0),
            "typical_p": (0.05, 1.0),
            "presence_penalty": (0.0, 2.0),
            "frequency_penalty": (0.0, 2.0),
            "repeat_penalty": (0.8, 2.0),
            "dynatemp_range": (0.0, 1.5),
            "dry_multiplier": (0.0, 2.0),
            "timeout_segundos": (10.0, 600.0),
        }
        lo_f, hi_f = rangos_float.get(clave, (0.0, 10_000.0))
        return round(max(lo_f, min(hi_f, x)), 4)
    texto = str(valor).strip()
    if clave == "perfil":
        try:
            from core import perfiles_qwen

            canon = perfiles_qwen.canonizar_nombre_visible(texto)
            if canon:
                return canon
        except Exception:  # noqa: BLE001 - defensa ante importes circulares
            pass
        return str(defecto)
    if clave == "ruta_modelo":
        candidato = Path(texto).expanduser()
        if candidato.is_absolute() and candidato.suffix.lower() == ".gguf" and len(texto) <= 256:
            return str(candidato)
        return str(defecto)
    if clave in {"cache_type_k", "cache_type_v"}:
        return texto if texto in _CACHE_TYPES_VALIDOS else str(defecto)
    if clave == "load_mode":
        return texto if texto in _LOAD_MODES_VALIDOS else str(defecto)
    return texto[:256]


def leer_llm(dir_config: Path | None = None) -> dict[str, Any]:
    """Lee [llm_local] y aplica los ajustes privados de qwen.local.toml."""
    base = Path(dir_config) if dir_config is not None else DIR_CONFIG
    ruta = base / "settings.toml"
    resultado = dict(_LLM_DEFAULTS)
    if ruta.exists():
        try:
            with ruta.open("rb") as fh:
                datos = tomllib.load(fh)
            llm = datos.get("llm_local", {})
            if isinstance(llm, dict):
                for k, defecto in _LLM_DEFAULTS.items():
                    if k in llm:
                        val = llm[k]
                        if isinstance(defecto, bool):
                            resultado[k] = bool(val)
                        elif isinstance(defecto, int) and not isinstance(defecto, bool):
                            resultado[k] = int(val)
                        elif isinstance(defecto, float):
                            resultado[k] = float(val)
                        elif isinstance(defecto, str):
                            resultado[k] = str(val)
        except (OSError, tomllib.TOMLDecodeError, TypeError, ValueError):
            pass
    resultado.update(leer_overrides_llm(base))
    return resultado


def leer_overrides_llm(dir_config: Path | None = None) -> dict[str, Any]:
    """Lee y valida los ajustes locales de Qwen, separados del TOML versionado."""
    base = Path(dir_config) if dir_config is not None else DIR_CONFIG
    ruta = base / "qwen.local.toml"
    if not ruta.exists():
        return {}
    try:
        with ruta.open("rb") as fh:
            datos = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigInvalida(
            f"no se pudo leer la configuración local de Qwen: {exc}"
        ) from exc

    llm = datos.get("llm_local", {})
    if not isinstance(llm, dict):
        raise ConfigInvalida(
            "la configuración local de Qwen debe tener una tabla [llm_local]"
        )

    valores: dict[str, Any] = {}
    for clave, valor in llm.items():
        defecto = _LLM_DEFAULTS.get(clave)
        if defecto is None:
            continue
        try:
            valores[clave] = _normalizar_valor_llm(clave, valor, defecto)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ConfigInvalida(
                f"valor inválido para llm_local.{clave} en qwen.local.toml"
            ) from exc
    return valores


def _literal_toml_llm(valor: Any) -> str:
    if isinstance(valor, bool):
        return str(valor).lower()
    if isinstance(valor, (int, float)):
        return str(valor)
    return json.dumps(str(valor), ensure_ascii=False)


PERFILES_CEREBRO_BASE: dict[str, dict[str, Any]] = {
    "Normal": {
        "temperatura": 0.70, "top_p": 0.80, "top_k": 20, "presence_penalty": 1.5,
        "cpu_moe": True, "n_cpu_moe": 0, "ngl": 99, "ctx_size": 16384, "batch_size": 1024,
        "ubatch_size": 512, "cache_type_k": "q8_0", "cache_type_v": "q8_0",
        "flash_attn": True, "thinking_habilitado": False, "reasoning_budget": 0,
        "max_tokens": 3500, "kv_offload": True, "mmproj_offload": True,
        "moe_cache_mib": 1024, "threads_batch": 16,
    },
    "Modo Juego": {
        "temperatura": 0.75, "top_p": 0.85, "top_k": 40, "presence_penalty": 0.2,
        "cpu_moe": True, "n_cpu_moe": 0, "ngl": 99, "ctx_size": 8192, "batch_size": 512,
        "ubatch_size": 128, "cache_type_k": "q8_0", "cache_type_v": "q8_0",
        "flash_attn": True, "thinking_habilitado": False, "reasoning_budget": 0,
        "max_tokens": 384, "kv_offload": True, "mmproj_offload": False,
        "moe_cache_mib": 0, "threads_batch": 8,
    },
    "Razonamiento Máximo": {
        "temperatura": 0.60, "top_p": 0.95, "top_k": 40, "presence_penalty": 0.0,
        "cpu_moe": True, "n_cpu_moe": 0, "ngl": 99, "ctx_size": 16384, "batch_size": 2048,
        "ubatch_size": 2048, "cache_type_k": "q8_0", "cache_type_v": "q8_0",
        "flash_attn": True, "thinking_habilitado": True, "reasoning_budget": 4096,
        "max_tokens": 6000, "kv_offload": True, "mmproj_offload": True,
        "moe_cache_mib": 2048, "threads_batch": 8,
    },
}

_CLAVES_EDITABLES_PERFIL: frozenset[str] = frozenset({
    "temperatura", "top_p", "top_k", "min_p", "typical_p",
    "presence_penalty", "frequency_penalty", "repeat_penalty", "repeat_last_n",
    "dynatemp_range", "dry_multiplier", "seed",
    "thinking_habilitado", "thinking_en_voz", "reasoning_budget",
    "max_tokens", "max_tokens_voz", "max_historial", "timeout_segundos",
    "cpu_moe", "n_cpu_moe", "moe_cache_mib", "ngl", "mmproj_offload",
    "kv_offload", "fit_habilitado", "fit_target", "ctx_size",
    "cache_type_k", "cache_type_v", "batch_size", "ubatch_size",
    "flash_attn", "threads", "threads_batch", "parallel", "load_mode",
})


def leer_overrides_perfil_cerebro(
    nombre: str,
    dir_config: Path | None = None,
) -> dict[str, Any]:
    """Devuelve solo los ajustes guardados en disco para un modo, o {} si aún no fue editado."""
    base = Path(dir_config) if dir_config is not None else DIR_CONFIG
    canon = _normalizar_valor_llm("perfil", nombre, "")
    if canon not in PERFILES_CEREBRO_BASE:
        return {}
    ruta = base / "perfiles_cerebro.local.toml"
    if not ruta.exists():
        return {}
    try:
        with ruta.open("rb") as fh:
            datos = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    perfiles_raw = datos.get("perfiles", {})
    if not isinstance(perfiles_raw, dict):
        return {}
    vals_raw = perfiles_raw.get(canon)
    if not isinstance(vals_raw, dict):
        return {}
    limpio: dict[str, Any] = {}
    for k, v in vals_raw.items():
        if k not in _CLAVES_EDITABLES_PERFIL:
            continue
        defecto = _LLM_DEFAULTS.get(k)
        if defecto is None:
            continue
        try:
            limpio[k] = _normalizar_valor_llm(k, v, defecto)
        except (TypeError, ValueError, OverflowError):
            continue
    return limpio


def leer_perfiles_cerebro(dir_config: Path | None = None) -> dict[str, dict[str, Any]]:
    """Devuelve los 3 modos oficiales con las modificaciones guardadas por el usuario."""
    base = Path(dir_config) if dir_config is not None else DIR_CONFIG
    resultado: dict[str, dict[str, Any]] = {
        nombre: dict(vals) for nombre, vals in PERFILES_CEREBRO_BASE.items()
    }
    ruta = base / "perfiles_cerebro.local.toml"
    if not ruta.exists():
        return resultado
    try:
        with ruta.open("rb") as fh:
            datos = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return resultado
    perfiles_raw = datos.get("perfiles", {})
    if not isinstance(perfiles_raw, dict):
        return resultado
    for nombre_raw, vals_raw in perfiles_raw.items():
        if not isinstance(vals_raw, dict):
            continue
        nombre = _normalizar_valor_llm("perfil", nombre_raw, "")
        if nombre not in resultado:
            continue
        for k, v in vals_raw.items():
            if k not in _CLAVES_EDITABLES_PERFIL:
                continue
            defecto = _LLM_DEFAULTS.get(k)
            if defecto is None:
                continue
            try:
                resultado[nombre][k] = _normalizar_valor_llm(k, v, defecto)
            except (TypeError, ValueError, OverflowError):
                continue
    return resultado


def guardar_perfil_cerebro(
    nombre: str,
    valores: dict[str, Any],
    dir_config: Path | None = None,
) -> dict[str, dict[str, Any]]:
    """Persiste los ajustes personalizados del usuario para uno de los 3 modos."""
    base = Path(dir_config) if dir_config is not None else DIR_CONFIG
    canon = _normalizar_valor_llm("perfil", nombre, "")
    if canon not in PERFILES_CEREBRO_BASE:
        return leer_perfiles_cerebro(base)
    todos = leer_perfiles_cerebro(base)
    actual = dict(todos[canon])
    for k, v in valores.items():
        if k not in _CLAVES_EDITABLES_PERFIL:
            continue
        defecto = _LLM_DEFAULTS.get(k)
        if defecto is None:
            continue
        try:
            actual[k] = _normalizar_valor_llm(k, v, defecto)
        except (TypeError, ValueError, OverflowError):
            continue
    todos[canon] = actual

    base.mkdir(parents=True, exist_ok=True)
    lineas: list[str] = [
        "# Ajustes personalizados por modo (Normal, Modo Juego, Razonamiento Máximo).",
        "# Se conservan exactamente como los dejó el usuario hasta que vuelva a cambiarlos.",
    ]
    for modo_nombre in PERFILES_CEREBRO_BASE:
        lineas.append(f"\n[perfiles.{json.dumps(modo_nombre, ensure_ascii=False)}]")
        for clave in _LLM_DEFAULTS:
            if clave in _CLAVES_EDITABLES_PERFIL and clave in todos[modo_nombre]:
                lineas.append(f"{clave} = {_literal_toml_llm(todos[modo_nombre][clave])}")
    contenido = "\n".join(lineas).lstrip("\n") + "\n"
    tomllib.loads(contenido)
    _escribir_atomico(base / "perfiles_cerebro.local.toml", contenido)
    return todos


def guardar_llm(valores: dict[str, Any], dir_config: Path | None = None) -> dict[str, Any]:
    """Guarda los ajustes editables de Qwen en qwen.local.toml y los recuerda por modo."""
    base = Path(dir_config) if dir_config is not None else DIR_CONFIG
    local = leer_overrides_llm(base)
    for k, defecto in _LLM_DEFAULTS.items():
        if k not in valores:
            continue
        try:
            local[k] = _normalizar_valor_llm(k, valores[k], defecto)
        except (TypeError, ValueError, OverflowError):
            continue
    if local:
        base.mkdir(parents=True, exist_ok=True)
        lineas = ["[llm_local]"]
        lineas.extend(
            f"{clave} = {_literal_toml_llm(local[clave])}"
            for clave in _LLM_DEFAULTS
            if clave in local
        )
        contenido = "\n".join(lineas) + "\n"
        tomllib.loads(contenido)
        _escribir_atomico(base / "qwen.local.toml", contenido)
        # Guardar también los parámetros modificados dentro del modo activo para que no se pierdan al cambiar de modo
        perfil_activo = str(local.get("perfil") or _LLM_DEFAULTS["perfil"])
        claves_editadas = {k: v for k, v in local.items() if k in _CLAVES_EDITABLES_PERFIL}
        if perfil_activo in PERFILES_CEREBRO_BASE and claves_editadas:
            guardar_perfil_cerebro(perfil_activo, claves_editadas, base)
    return leer_llm(base)
