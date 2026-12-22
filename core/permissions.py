"""Motor de permisos de Atenea (secciones 6.1, 7.2 y 7.3 del Documento Maestro V5.0).

Todo lo que el cerebro propone pasa por aqui antes de tocar el sistema.
Si hay duda, se rechaza (R5): rutas raras, apps fuera de lista blanca,
capacidades apagadas en configuracion y confirmaciones faltantes.
"""
from __future__ import annotations

import ipaddress
import os
import re
import tomllib
import unicodedata
from contextlib import contextmanager
from contextvars import Context, ContextVar, copy_context
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from core import rust_rules
from core.modo_confirmacion import esta_activo as _modo_desarrollador_activo
from core.schemas import Nivel

try:
    from core.env_local import cargar_env
    cargar_env()
except Exception:
    pass

RAIZ = Path(__file__).resolve().parents[1]
DIR_CONFIG = RAIZ / "config"
_PROYECTO_AUTORIZADO_TEMPORAL: ContextVar[Path | None] = ContextVar(
    "atenea_proyecto_autorizado_temporal", default=None
)
_PERMISOS_CHAT: ContextVar[dict[str, bool] | None] = ContextVar(
    "atenea_permisos_chat", default=None
)

# Claves que el usuario puede ajustar por conversación desde la barra del chat.
PERMISOS_CHAT_CLAVES = (
    "leer_archivos",
    "editar_archivos",
    "ejecutar_comandos",
    "investigar_web",
)


def proyecto_autorizado_actual() -> Path | None:
    """Devuelve el alcance de carpeta aprobado solo para la tarea actual."""
    return _PROYECTO_AUTORIZADO_TEMPORAL.get()


def permisos_chat_actual() -> dict[str, bool] | None:
    """Overrides de permisos de la conversación que atiende este turno."""
    return _PERMISOS_CHAT.get()


@contextmanager
def alcance_permisos_chat(permisos: dict[str, bool] | None) -> Iterator[None]:
    """Aplica los permisos de un chat solo durante esta petición.

    El chat de Israel y el de cada seguidor guardan su propia copia. Al salir
    del contexto se restaura el valor anterior, así que dos conversaciones que
    se atienden en paralelo (o una después de otra en el mismo hilo) nunca
    comparten permisos.
    """
    limpios: dict[str, bool] | None = None
    if permisos is not None:
        limpios = {
            clave: bool(permisos.get(clave, True))
            for clave in PERMISOS_CHAT_CLAVES
        }
    token = _PERMISOS_CHAT.set(limpios)
    try:
        yield
    finally:
        _PERMISOS_CHAT.reset(token)


def copiar_contexto_permisos() -> Context:
    """Copia el contexto actual para ejecutar trabajo en otro hilo.

    Los ``ContextVar`` no se heredan a los hilos nuevos; al enviar acciones a
    un ``ThreadPoolExecutor`` hay que entrar en esta copia para que los
    permisos del chat sigan aplicando dentro del hilo trabajador.
    """
    return copy_context()


def _ruta_dentro_de(ruta: Path, raiz: Path) -> bool:
    try:
        ruta.resolve().relative_to(raiz.resolve())
        return True
    except (OSError, ValueError):
        return False


@contextmanager
def autorizar_proyecto_temporalmente(ruta: str | Path) -> Iterator[Path]:
    """Limita una tarea a una carpeta aprobada sin guardarla en configuración."""
    candidata = Path(ruta).expanduser()
    if not candidata.is_absolute() or ".." in candidata.parts or candidata.is_symlink():
        raise PermissionDenied("la carpeta autorizada debe ser una ruta local absoluta")
    raiz = candidata.resolve()
    if not raiz.is_dir():
        raise PermissionDenied(f"la carpeta autorizada no existe: {raiz}")
    estado = Path(
        os.environ.get(
            "LOCALAPPDATA",
            str(Path.home() / "AppData" / "Local"),
        )
    ) / "Atenea"
    if (
        _ruta_dentro_de(raiz, RAIZ)
        or _ruta_dentro_de(RAIZ, raiz)
        or _ruta_dentro_de(raiz, estado)
        or _ruta_dentro_de(estado, raiz)
    ):
        raise PermissionDenied("el código y estado de Atenea no admiten acceso de proyecto")
    token = _PROYECTO_AUTORIZADO_TEMPORAL.set(raiz)
    try:
        yield raiz
    finally:
        _PROYECTO_AUTORIZADO_TEMPORAL.reset(token)


def _leer_spotify_client_id_guardado() -> str:
    try:
        import json
        candidatos = [
            Path(os.environ.get("LOCALAPPDATA", "")) / "Atenea" / "spotify_token.json",
            RAIZ / "data" / "spotify_token.json",
        ]
        for c in candidatos:
            if c.exists():
                d = json.loads(c.read_text(encoding="utf-8"))
                if isinstance(d, dict) and d.get("client_id"):
                    return str(d["client_id"]).strip()
    except Exception:
        pass

    try:
        sp_env = Path(os.environ.get("LOCALAPPDATA", "")) / "Atenea" / "spotify.env"
        if sp_env.exists():
            for linea in sp_env.read_text(encoding="utf-8").splitlines():
                if linea.startswith("ATENEA_SPOTIFY_CLIENT_ID="):
                    return linea.split("=", 1)[1].strip().strip('"').strip("'")
    except Exception:
        pass
    return ""


def _flag_env(nombre: str, valor: bool) -> bool:
    """Lee un booleano del entorno sin escribir la configuración del repo.

    Sirve para activar módulos opt-in durante una prueba; si la variable no
    existe o no es reconocida, respeta lo que diga ``settings.toml``.
    """
    crudo = os.environ.get(nombre, "").strip().lower()
    if crudo in {"1", "true", "si", "sí", "s"}:
        return True
    if crudo in {"0", "false", "no", "n"}:
        return False
    return valor


_SEGMENTOS_SENSIBLES_CODIGO = frozenset({
    ".git",
    ".venv",
    "venv",
    "checkpoints",
})
_NOMBRES_SENSIBLES_CODIGO = frozenset({"memoria.db", "auditoria.jsonl", "spotify_token.json"})


def _es_sensible_en_codigo(candidato: Path) -> bool:
    """Dentro del código de Atenea, solo secretos/estado siguen protegidos."""
    mod = rust_rules.cargar_modulo()
    if mod is not None:
        return bool(mod.es_sensible_en_codigo(str(candidato), str(RAIZ)))
    try:
        partes = candidato.resolve().relative_to(RAIZ.resolve()).parts
    except ValueError:
        return False
    if not partes:
        return True  # nunca operar sobre la raíz completa
    for parte in partes:
        low = parte.lower()
        if low in _SEGMENTOS_SENSIBLES_CODIGO or low in _NOMBRES_SENSIBLES_CODIGO:
            return True
        if low.startswith(".env") or "token" in low or "secret" in low or "password" in low:
            return True
    if candidato.suffix.lower() in {".db", ".sqlite", ".sqlite3", ".pem", ".key"}:
        return True
    return False


class PermissionDenied(Exception):
    """La accion no esta permitida. Se registra y no se ejecuta."""


@dataclass(slots=True, frozen=True)
class DispositivoHardware:
    """Configuracion de un dispositivo de luz/hardware autorizado; los secretos viven fuera del TOML."""

    host: str
    puerto: int = 8766
    token_env: str = "ATENEA_ESP32_TOKEN"
    relay_id: int | None = None
    ca_file: str | None = None
    comandos: dict[str, dict[str, Any]] = field(default_factory=dict)


@dataclass(slots=True)
class Config:
    modo_estricto: bool = True
    host: str = "127.0.0.1"
    internet_habilitado: bool = False
    multimedia_sin_confirmacion: bool = False
    voz_n1_sin_confirmacion: bool = False
    spotify_habilitado: bool = False
    spotify_client_id: str = ""
    spotify_redirect_uri: str = "http://127.0.0.1:8765/spotify/callback"
    terminal_habilitada: bool = False
    laguna_chat_habilitado: bool = False
    instalar_software_habilitado: bool = False
    eliminar_habilitado: bool = False
    sobrescribir_habilitado: bool = False
    # Decisión de Israel 2026-12-16: Atenea puede ver y editar TODO su código
    # (con confirmación, snapshot y auditoría). Secretos, .git/.venv y su
    # estado/memoria siguen protegidos. False por defecto (opt-in en settings).
    autoedicion_codigo: bool = False
    bitacora_habilitada: bool = False
    resumen_diario_habilitado: bool = False
    hora_resumen_aprendizaje: str = "21:00"
    max_acciones_n2_n3_por_minuto: int = 10
    apps: dict[str, str] = field(default_factory=dict)
    apps_bloqueadas: dict[str, str] = field(default_factory=dict)
    lista_negra: set[str] = field(default_factory=set)
    carpetas: list[Path] = field(default_factory=list)
    carpeta_salida: Path | None = None
    simular_hardware: bool = True
    timeout_hardware: float = 3.0
    dispositivos: dict[str, DispositivoHardware] = field(default_factory=dict)
    wol_mac: str | None = None
    wol_broadcast: str = "255.255.255.255"
    wol_puerto: int = 9
    obs_host: str = "127.0.0.1"
    obs_puerto: int = 4455
    obs_password_env: str = "ATENEA_OBS_PASSWORD"
    obs_timeout: float = 3.0


def _leer_toml(ruta: Path) -> dict[str, Any]:
    if not ruta.exists():
        return {}
    with ruta.open("rb") as fh:
        return tomllib.load(fh)


def cargar_config(dir_config: Path | None = None) -> Config:
    """Carga los settings, listas blancas y destinos de hardware."""
    base = Path(dir_config) if dir_config is not None else DIR_CONFIG
    settings = _leer_toml(base / "settings.toml")
    seguridad = settings.get("seguridad", {})
    chat_laguna = settings.get("chat_laguna", {})
    hardware = settings.get("hardware", {})
    multimedia = settings.get("multimedia", {})
    spotify = settings.get("spotify", {})
    obs = settings.get("obs", {})
    if not isinstance(obs, dict):
        raise TypeError("obs debe ser una tabla")
    obs_timeout = obs.get("timeout_segundos", 3.0)
    if type(obs_timeout) not in {int, float} or obs_timeout <= 0:
        raise ValueError("obs.timeout_segundos debe ser mayor que cero")
    if not isinstance(chat_laguna, dict):
        raise TypeError("chat_laguna debe ser una tabla")
    chat_laguna_habilitado = chat_laguna.get("habilitado", False)
    if type(chat_laguna_habilitado) is not bool:
        raise TypeError("chat_laguna.habilitado debe ser booleano")
    if not isinstance(multimedia, dict):
        raise TypeError("multimedia debe ser una tabla")
    if not isinstance(spotify, dict):
        raise TypeError("spotify debe ser una tabla")
    voz = settings.get("voz", {})
    if not isinstance(voz, dict):
        raise TypeError("voz debe ser una tabla")
    multimedia_sin_confirmacion = multimedia.get("sin_confirmacion", False)
    voz_n1_sin_confirmacion = voz.get("n1_sin_confirmacion", False)
    spotify_habilitado = spotify.get("habilitado", False)
    if type(multimedia_sin_confirmacion) is not bool:
        raise TypeError("multimedia.sin_confirmacion debe ser booleano")
    if type(voz_n1_sin_confirmacion) is not bool:
        raise TypeError("voz.n1_sin_confirmacion debe ser booleano")
    if type(spotify_habilitado) is not bool:
        raise TypeError("spotify.habilitado debe ser booleano")
    spotify_redirect_uri = str(
        spotify.get("redirect_uri", "http://127.0.0.1:8765/spotify/callback")
    ).strip()
    if not spotify_redirect_uri.startswith("http://127.0.0.1:8765/"):
        raise ValueError("spotify.redirect_uri debe apuntar a 127.0.0.1:8765")
    aprendizaje = settings.get("aprendizaje", {})
    if not isinstance(aprendizaje, dict):
        raise TypeError("aprendizaje debe ser una tabla")
    bitacora_habilitada = aprendizaje.get("bitacora_habilitada", False)
    if type(bitacora_habilitada) is not bool:
        raise TypeError("aprendizaje.bitacora_habilitada debe ser booleano")
    resumen_diario_habilitado = aprendizaje.get("resumen_diario_habilitado", False)
    if type(resumen_diario_habilitado) is not bool:
        raise TypeError("aprendizaje.resumen_diario_habilitado debe ser booleano")
    hora_resumen_aprendizaje = str(aprendizaje.get("hora_resumen", "21:00") or "21:00").strip()
    if not __import__('re').fullmatch(r"[0-2]\d:[0-5]\d", hora_resumen_aprendizaje):
        hora_resumen_aprendizaje = "21:00"
    apps_doc = _leer_toml(base / "allowed_apps.toml")
    blocked_doc = _leer_toml(base / "blocked_apps.toml")
    carpetas_doc = _leer_toml(base / "allowed_folders.toml")
    dispositivos_doc = _leer_toml(base / "allowed_devices.toml")

    apps = {str(k).strip().lower(): str(v) for k, v in apps_doc.get("apps", {}).items()}
    apps_bloqueadas = {
        str(k).strip().lower(): str(v)
        for k, v in blocked_doc.get("bloqueadas", blocked_doc.get("apps", {})).items()
    }
    lista_negra = set(apps_bloqueadas.keys()) | {v.lower() for v in apps_bloqueadas.values()}
    for v in list(lista_negra):
        stem = Path(v).stem.lower()
        lista_negra.add(stem)
    carpetas = [Path(str(p)).expanduser() for p in carpetas_doc.get("carpetas", [])]
    salida = carpetas_doc.get("carpeta_salida") or None
    simulacion = hardware.get("simular", True)
    timeout_hardware = hardware.get("timeout_segundos", 3.0)
    if type(simulacion) is not bool:
        raise TypeError("hardware.simular debe ser booleano")
    if type(timeout_hardware) not in {int, float} or timeout_hardware <= 0:
        raise ValueError("hardware.timeout_segundos debe ser mayor que cero")
    wol = dispositivos_doc.get("wol", {})
    dispositivos: dict[str, DispositivoHardware] = {}
    for nombre, datos in dispositivos_doc.get("devices", {}).items():
        if not isinstance(datos, dict):
            raise TypeError(f"configuracion invalida para el dispositivo {nombre}")
        comandos = datos.get("commands", {})
        if not isinstance(comandos, dict) or any(
            not isinstance(comando, dict) for comando in comandos.values()
        ):
            raise ValueError(f"comandos invalidos para el dispositivo {nombre}")
        dispositivos[str(nombre).strip().lower()] = DispositivoHardware(
            host=str(datos.get("host", "")),
            puerto=int(datos.get("port", 8766)),
            token_env=str(datos.get("token_env", "ATENEA_ESP32_TOKEN")),
            relay_id=int(datos["relay_id"]) if "relay_id" in datos else None,
            ca_file=str(datos["ca_file"]) if datos.get("ca_file") else None,
            comandos={str(k): dict(v) for k, v in comandos.items()},
        )

    return Config(
        modo_estricto=bool(seguridad.get("modo_estricto", True)),
        host=str(seguridad.get("host", "127.0.0.1")),
        internet_habilitado=_flag_env(
            "ATENEA_INTERNET_HABILITADO", bool(seguridad.get("internet_habilitado", False))
        ),
        multimedia_sin_confirmacion=multimedia_sin_confirmacion,
        voz_n1_sin_confirmacion=voz_n1_sin_confirmacion,
        spotify_habilitado=_flag_env("ATENEA_SPOTIFY_HABILITADO", spotify_habilitado),
        spotify_client_id=(
            os.environ.get("ATENEA_SPOTIFY_CLIENT_ID", "").strip()
            or str(spotify.get("client_id", "")).strip()
            or _leer_spotify_client_id_guardado()
        ),
        spotify_redirect_uri=spotify_redirect_uri,
        terminal_habilitada=bool(seguridad.get("terminal_habilitada", False)),
        laguna_chat_habilitado=chat_laguna_habilitado,
        bitacora_habilitada=bitacora_habilitada,
        resumen_diario_habilitado=resumen_diario_habilitado,
        hora_resumen_aprendizaje=hora_resumen_aprendizaje,
        instalar_software_habilitado=bool(seguridad.get("instalar_software_habilitado", False)),
        eliminar_habilitado=bool(seguridad.get("eliminar_habilitado", False)),
        sobrescribir_habilitado=bool(seguridad.get("sobrescribir_habilitado", False)),
        autoedicion_codigo=_flag_env(
            "ATENEA_AUTOEDICION_CODIGO", bool(seguridad.get("autoedicion_codigo", False))
        ),
        max_acciones_n2_n3_por_minuto=int(
            seguridad.get("max_acciones_n2_n3_por_minuto", 10)
        ),
        apps=apps,
        apps_bloqueadas=apps_bloqueadas,
        lista_negra=lista_negra,
        carpetas=carpetas,
        carpeta_salida=Path(str(salida)).expanduser() if salida else None,
        simular_hardware=simulacion,
        timeout_hardware=float(timeout_hardware),
        dispositivos=dispositivos,
        wol_mac=str(wol.get("mac", "")).strip() or None,
        wol_broadcast=str(wol.get("broadcast", "255.255.255.255")),
        wol_puerto=int(wol.get("port", 9)),
        obs_host=str(obs.get("host", "127.0.0.1")).strip(),
        obs_puerto=int(obs.get("puerto", 4455)),
        obs_password_env=str(obs.get("password_env", "ATENEA_OBS_PASSWORD")).strip(),
        obs_timeout=float(obs_timeout),
    )


class Permisos:
    """Decide si una accion puede ejecutarse y si necesita confirmacion."""

    def __init__(self, config: Config | None = None) -> None:
        self.config = config or cargar_config()
        self._carpetas: list[Path] = [c.resolve() for c in self.config.carpetas]

    # ------------------------------------------------------------------ rutas
    def validar_ruta(self, ruta: str | Path, *, escritura: bool = False) -> Path:
        """Canoniza y valida una ruta local (decisión de Israel, 2026-11-25).

        Se permite leer y escribir en cualquier ruta local, salvo el código de
        Atenea y su estado en ``%LOCALAPPDATA%\\Atenea`` para escrituras.
        Siguen bloqueadas las rutas UNC y los segmentos '..' (AT-07). Las rutas
        relativas se resuelven contra la primera carpeta configurada.
        """
        mod = rust_rules.cargar_modulo()
        if mod is not None:
            alcance_temporal = proyecto_autorizado_actual()
            estado_raw = str(Path(os.environ.get("LOCALAPPDATA", "")) / "Atenea")
            try:
                resuelta = mod.validar_ruta(
                    str(ruta),
                    escritura,
                    [str(c) for c in self._carpetas],
                    str(alcance_temporal) if alcance_temporal is not None else None,
                    str(RAIZ),
                    estado_raw,
                    bool(getattr(self.config, "autoedicion_codigo", False)),
                )
            except mod.RustPermissionDenied as exc:
                raise PermissionDenied(str(exc)) from None
            return Path(resuelta)

        texto = str(ruta).strip()
        if not texto:
            raise PermissionDenied("ruta vacia")

        if texto.startswith(("\\\\", "//")):
            raise PermissionDenied("rutas de red no permitidas")

        ruta_obj = Path(texto)
        if ".." in ruta_obj.parts:
            raise PermissionDenied("la ruta contiene '..'")

        alcance_temporal = proyecto_autorizado_actual()
        if not self._carpetas and alcance_temporal is None:
            raise PermissionDenied("no hay carpetas autorizadas")

        if ruta_obj.is_absolute():
            candidato = ruta_obj.resolve()
        else:
            base = alcance_temporal or self._carpetas[0]
            candidato = (base / ruta_obj).resolve()

        if alcance_temporal is not None:
            try:
                candidato.relative_to(alcance_temporal)
            except ValueError as exc:
                raise PermissionDenied(
                    f"la ruta sale de la carpeta autorizada para esta tarea: {alcance_temporal}"
                ) from exc

        if escritura and self._es_ruta_protegida(candidato):
            raise PermissionDenied(
                "Atenea tiene prohibido escribir en su propio codigo o estado: "
                f"{candidato}"
            )

        return candidato

    def _es_ruta_protegida(self, candidato: Path) -> bool:
        mod = rust_rules.cargar_modulo()
        if mod is not None:
            estado_raw = str(Path(os.environ.get("LOCALAPPDATA", "")) / "Atenea")
            return bool(
                mod.es_ruta_protegida(
                    str(candidato),
                    str(RAIZ),
                    estado_raw,
                    bool(getattr(self.config, "autoedicion_codigo", False)),
                )
            )
        if candidato == RAIZ or candidato.is_relative_to(RAIZ):
            if not getattr(self.config, "autoedicion_codigo", False):
                return True
            return _es_sensible_en_codigo(candidato)
        estado = Path(os.environ.get("LOCALAPPDATA", "")) / "Atenea"
        if estado.exists() or str(estado).strip(os.sep):
            try:
                return candidato == estado.resolve() or candidato.is_relative_to(estado.resolve())
            except OSError:
                return False
        return False

    def validar_cwd_terminal(self, ruta: str = "") -> Path:
        """Carpeta de trabajo del terminal: nunca el código propio."""
        mod = rust_rules.cargar_modulo()
        if mod is not None:
            alcance_temporal = proyecto_autorizado_actual()
            estado_raw = str(Path(os.environ.get("LOCALAPPDATA", "")) / "Atenea")
            try:
                resuelta = mod.validar_cwd_terminal(
                    str(ruta),
                    [str(c) for c in self._carpetas],
                    str(self.config.carpeta_salida) if self.config.carpeta_salida else None,
                    str(alcance_temporal) if alcance_temporal is not None else None,
                    str(Path.home()),
                    str(RAIZ),
                    estado_raw,
                    bool(getattr(self.config, "autoedicion_codigo", False)),
                )
            except mod.RustPermissionDenied as exc:
                raise PermissionDenied(str(exc)) from None
            return Path(resuelta)
        if not str(ruta).strip():
            base = proyecto_autorizado_actual() or self.config.carpeta_salida or (
                self._carpetas[0] if self._carpetas else Path.home()
            )
            return Path(base).resolve()
        candidato = self.validar_ruta(ruta)
        if (
            candidato == RAIZ or candidato.is_relative_to(RAIZ)
        ) and not getattr(self.config, "autoedicion_codigo", False):
            raise PermissionDenied("el terminal no puede trabajar dentro del codigo de Atenea")
        if not candidato.is_dir():
            raise PermissionDenied(f"la carpeta de trabajo no existe: {candidato}")
        return candidato

    def validar_comando_terminal(self, comando: str) -> str:
        """Acepta shell completo pero rechaza apuntar al código propio.

        Se revisan los tokens absolutos del comando. Se exceptúa el intérprete
        del entorno virtual (``.venv``) para poder instalar paquetes con
        ``python -m pip`` sin prohibir el propio ejecutable de Atenea.
        """
        mod = rust_rules.cargar_modulo()
        if mod is not None:
            try:
                return str(
                    mod.validar_comando_terminal(
                        str(comando or ""),
                        str(RAIZ),
                        bool(getattr(self.config, "autoedicion_codigo", False)),
                    )
                )
            except mod.RustPermissionDenied as exc:
                raise PermissionDenied(str(exc)) from None
        texto = str(comando or "").strip()
        if not texto:
            raise PermissionDenied("comando vacio")
        if getattr(self.config, "autoedicion_codigo", False):
            # Con autoedición activa el terminal puede trabajar sobre el código
            # (git, pytest, ruff...). Sigue siendo N3 con confirmación.
            return texto
        for token in re.split(r"[\s\"'&|;]+", texto):
            limpio = token.strip().strip("\"'")
            if not limpio:
                continue
            try:
                candidato = Path(limpio)
                if not candidato.is_absolute():
                    continue
                resuelta = candidato.resolve()
            except (OSError, ValueError):
                continue
            if (
                resuelta == RAIZ or resuelta.is_relative_to(RAIZ)
            ) and ".venv" not in resuelta.parts:
                raise PermissionDenied(
                    "el terminal no puede ejecutar comandos sobre el codigo de Atenea"
                )
        return texto

    def validar_paquete(self, paquete: str, gestor: str = "pip") -> str:
        """Nombre de paquete sin caracteres de shell (inyección)."""
        mod = rust_rules.cargar_modulo()
        if mod is not None:
            try:
                return str(mod.validar_paquete(str(paquete or ""), str(gestor)))
            except mod.RustPermissionDenied as exc:
                raise PermissionDenied(str(exc)) from None
        nombre = str(paquete or "").strip()
        if not nombre or len(nombre) > 200:
            raise PermissionDenied("nombre de paquete invalido")
        if gestor not in {"pip", "winget", "npm"}:
            raise PermissionDenied(f"gestor de paquetes no soportado: {gestor}")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._@/+=\-]*", nombre):
            raise PermissionDenied("nombre de paquete con caracteres no permitidos")
        return nombre

    # --------------------------------------------------------------- apps
    def esta_en_lista_negra(self, app_o_exe: str) -> bool:
        """Determina si un nombre, id o ruta de ejecutable está en la lista negra."""
        if not app_o_exe:
            return False
        mod = rust_rules.cargar_modulo()
        if mod is not None:
            return bool(
                mod.esta_en_lista_negra(
                    str(app_o_exe),
                    self.config.lista_negra,
                    self.config.apps_bloqueadas,
                )
            )
        cand = str(app_o_exe).strip().lower()
        cand_stem = Path(cand).stem.lower() if ("/" in cand or "\\" in cand or cand.endswith(".exe")) else cand
        if cand in self.config.lista_negra or cand_stem in self.config.lista_negra:
            return True
        for k, v in self.config.apps_bloqueadas.items():
            k_low = str(k).strip().lower()
            v_low = str(v).strip().lower()
            v_stem = Path(v_low).stem.lower()
            if cand in {k_low, v_low, v_stem} or cand_stem in {k_low, v_low, v_stem}:
                return True
        return False

    def ejecutable_de(self, app: str) -> str:
        """Devuelve el ejecutable de una app o deniega si está en lista negra o no existe.

        Si la app no está en la lista negra, Atenea la resuelve dinámicamente en el sistema
        (Start Menu, StartApps, PATH, etc.) para manipularla cuando el usuario lo ordene.
        """
        clave = str(app).strip().lower()

        # 1. Comprobar si la app está en la lista negra (prohibida)
        if self.esta_en_lista_negra(clave):
            raise PermissionDenied(f"la aplicacion '{app}' esta en la lista negra (bloqueada). Atenea tiene prohibido interactuar con ella.")

        # 2. Buscar ejecutable en apps configuradas
        ejecutable = self.config.apps.get(clave)
        if not ejecutable:
            _aliases = {
                "microsoft-edge": "edge",
                "microsoft_edge": "edge",
                "msedge": "edge",
                "google-chrome": "chrome",
                "google_chrome": "chrome",
                "discord": "discord",
            }
            if clave in _aliases:
                ejecutable = self.config.apps.get(_aliases[clave])

        # 2.1 Caso especial Discord en Windows
        if not ejecutable and clave == "discord" and os.name == "nt":
            upd = Path(os.environ.get("LOCALAPPDATA", "")) / "Discord" / "Update.exe"
            if upd.is_file():
                ejecutable = str(upd)
            else:
                d_lnk = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Discord.lnk"
                if d_lnk.is_file():
                    ejecutable = str(d_lnk)

        # 2.2 Si la app solicitada es un sitio/servicio web conocido (ej: "youtube", "twitch", "youtube.com"),
        # o tiene formato de dominio web, se resuelve automáticamente al navegador web disponible en el sistema.
        if not ejecutable:
            try:
                from skills.apps import SITIOS_WEB_COMUNES, resolver_url
                es_web = clave in SITIOS_WEB_COMUNES or bool(resolver_url(clave)) or any(clave.endswith(ext) for ext in (".com", ".tv", ".io", ".org", ".net", ".app", ".ai", ".co", ".mx"))
                if es_web:
                    for nav in ("edge", "chrome", "firefox", "brave"):
                        if nav in self.config.apps:
                            ejecutable = self.config.apps[nav]
                            break
                    if not ejecutable and os.name == "nt":
                        for p_cand in [
                            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Google" / "Chrome" / "Application" / "chrome.exe",
                            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Google" / "Chrome" / "Application" / "chrome.exe",
                            Path(os.environ.get("LOCALAPPDATA", "")) / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe",
                        ]:
                            if p_cand.is_file():
                                ejecutable = str(p_cand)
                                break
            except Exception:
                pass

        # 3. Si no está en config.apps, resolver dinámicamente en Windows
        if not ejecutable:
            try:
                from core.app_resolver import resolver_app
                hallada = resolver_app(clave)
                if hallada and hallada.get("ejecutable"):
                    ejecutable = hallada["ejecutable"]
            except Exception:
                pass

        if not ejecutable:
            import shutil
            which_path = shutil.which(clave) or shutil.which(f"{clave}.exe")
            if which_path:
                ejecutable = which_path

        # 4. Si la app solicitada es un sitio/servicio web conocido (ej: "youtube", "twitch", "youtube.com"),
        # o tiene formato de dominio web, se resuelve automáticamente al navegador web disponible en el sistema.
        if not ejecutable:
            try:
                from skills.apps import SITIOS_WEB_COMUNES, resolver_url
                es_web = clave in SITIOS_WEB_COMUNES or bool(resolver_url(clave)) or any(clave.endswith(ext) for ext in (".com", ".tv", ".io", ".org", ".net", ".app", ".ai", ".co", ".mx"))
                if es_web:
                    import shutil
                    for nav in ("edge", "chrome", "firefox", "brave"):
                        if nav in self.config.apps:
                            ejecutable = self.config.apps[nav]
                            break
                        which_nav = shutil.which(nav) or shutil.which(f"{nav}.exe") or (shutil.which("msedge.exe") if nav == "edge" else None)
                        if which_nav:
                            ejecutable = which_nav
                            break
                    if not ejecutable and os.name == "nt":
                        p_edge = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
                        if p_edge.is_file():
                            ejecutable = str(p_edge)
                        else:
                            p_edge_std = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
                            if p_edge_std.is_file():
                                ejecutable = str(p_edge_std)
            except Exception:
                pass

        if not ejecutable:
            # Último intento: resolución profunda local (sin web, sin ejecución)
            try:
                from core.app_resolver import resolver_app
                hallada = resolver_app(clave)
                if hallada and hallada.get("ejecutable"):
                    ejecutable = str(hallada["ejecutable"])
            except Exception:
                pass

        if not ejecutable:
            raise PermissionDenied(f"la aplicacion '{app}' no existe o no se encontro en el sistema")

        # 4. Validar que el ejecutable resuelto no esté en la lista negra
        if self.esta_en_lista_negra(ejecutable):
            raise PermissionDenied(f"el ejecutable '{ejecutable}' esta en la lista negra (bloqueado). Atenea tiene prohibido interactuar con ella.")

        # 5. Validaciones de formato y seguridad
        mod = rust_rules.cargar_modulo()
        if mod is not None:
            try:
                return str(mod.validar_ejecutable_formato(str(ejecutable), str(RAIZ)))
            except mod.RustPermissionDenied as exc:
                raise PermissionDenied(str(exc)) from None

        if str(ejecutable).lower().startswith("shell:appsfolder\\"):
            if any(c in ejecutable for c in ['"', "'", ";", "&", "|", "`", "\n", "\r"]):
                raise PermissionDenied("AppID de AppsFolder invalido")
            return ejecutable

        if "/" in ejecutable or "\\" in ejecutable:
            ruta = Path(ejecutable)
            if not ruta.is_absolute():
                raise PermissionDenied("el ejecutable debe ser un nombre simple o una ruta absoluta")
            if ruta.suffix.lower() not in {".exe", ".url", ".lnk"}:
                raise PermissionDenied("la ruta de la aplicacion debe apuntar a un .exe")
            try:
                resuelta = ruta.resolve(strict=True)
            except OSError as exc:
                raise PermissionDenied(f"la aplicacion no existe: {ruta}") from exc
            if not resuelta.is_file():
                raise PermissionDenied(f"la aplicacion no es un archivo: {ruta}")
            if resuelta.is_relative_to(RAIZ):
                raise PermissionDenied("no se ejecuta codigo del propio proyecto")
            return str(resuelta)

        return ejecutable

    def validar_obs(self) -> None:
        """Valida que OBS solo se controle por WebSocket en loopback."""
        mod = rust_rules.cargar_modulo()
        if mod is not None:
            try:
                mod.validar_obs(
                    str(self.config.obs_host),
                    int(self.config.obs_puerto),
                    str(self.config.obs_password_env),
                    float(self.config.obs_timeout),
                )
                return
            except mod.RustPermissionDenied as exc:
                raise PermissionDenied(str(exc)) from None
        host = str(self.config.obs_host).strip()
        try:
            ip = ipaddress.ip_address(host)
        except ValueError as exc:
            raise PermissionDenied("OBS solo puede conectarse a una IP de loopback") from exc
        if ip.version != 4 or not ip.is_loopback:
            raise PermissionDenied("OBS solo permite 127.0.0.1")
        if not 1 <= int(self.config.obs_puerto) <= 65535:
            raise PermissionDenied("puerto de OBS invalido")
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", self.config.obs_password_env):
            raise PermissionDenied("nombre de variable de contrasena de OBS invalido")
        if not 0.1 <= float(self.config.obs_timeout) <= 30:
            raise PermissionDenied("timeout de OBS fuera de rango")

    def dispositivo_de(self, nombre: str) -> DispositivoHardware:
        """Devuelve un dispositivo permitido y valida sus limites de red."""
        clave = str(nombre).strip().lower()
        dispositivo = self.config.dispositivos.get(clave)
        if dispositivo is None:
            raise PermissionDenied(f"dispositivo no permitido: {nombre}")
        mod = rust_rules.cargar_modulo()
        if mod is not None:
            try:
                mod.validar_dispositivo_hardware(
                    str(dispositivo.host),
                    int(dispositivo.puerto),
                    str(dispositivo.token_env),
                    dispositivo.relay_id,
                )
                return dispositivo
            except mod.RustPermissionDenied as exc:
                raise PermissionDenied(str(exc)) from None
        try:
            ip = ipaddress.ip_address(dispositivo.host)
        except ValueError as exc:
            raise PermissionDenied("el ESP32 debe tener una direccion IP configurada") from exc
        if not isinstance(ip, ipaddress.IPv4Address) or not (
            (ip.is_private and not ip.is_loopback and not ip.is_unspecified)
            or ip.is_link_local
        ):
            raise PermissionDenied("el ESP32 debe estar en una red IPv4 privada")
        if not 1 <= dispositivo.puerto <= 65535 or dispositivo.puerto == 8765:
            raise PermissionDenied("puerto ESP32 invalido o reservado para la API de Atenea")
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", dispositivo.token_env):
            raise PermissionDenied("nombre de variable de token invalido")
        if dispositivo.relay_id is not None and not 0 <= dispositivo.relay_id <= 255:
            raise PermissionDenied("id de rele invalido")
        return dispositivo

    # ------------------------------------------------------- comprobaciones
    _ACCIONES_LECTURA_ARCHIVOS = frozenset(
        {
            "listar_archivos",
            "leer_archivo",
            "buscar_archivos",
            "buscar_en_archivos",
            "buscar_en_proyecto",
            "analizar_proyecto",
            "git_inspeccionar",
            "explorar_repositorio",
            "inspeccionar_skill",
            "leer_codigo_app",
            "buscar_en_codigo_app",
            "verificar_codigo_proyecto",
        }
    )
    _ACCIONES_EDICION_ARCHIVOS = frozenset(
        {
            "editar_archivo",
            "sobrescribir_archivo",
            "eliminar_archivo",
            "crear_documento",
            "convertir_documentos",
            "aplicar_cambios_proyecto",
            "revertir_cambios_proyecto",
        }
    )
    _ACCIONES_COMANDOS = frozenset(
        {"ejecutar_terminal", "ejecutar_pruebas_proyecto"}
    )
    _ACCIONES_WEB = frozenset(
        {
            "buscar_internet",
            "investigar_programacion",
            "investigar_y_abrir",
            "research_and_open",
            "abrir_pestanas",
            "open_tabs",
            "navegar_navegador",
            "leer_pagina_navegador",
            "interactuar_pagina_navegador",
            "gmail_buscar",
            "gmail_leer",
            "gmail_enviar",
        }
    )

    def _permiso_chat(self, clave: str) -> bool:
        """Permiso efectivo del chat actual; sin override se permite."""
        overrides = _PERMISOS_CHAT.get()
        if overrides is not None and clave in overrides:
            return bool(overrides[clave])
        return True

    def denegacion_chat(self, accion: str) -> str:
        """Mensaje de bloqueo si el chat actual apagó la capacidad requerida.

        Los 4 permisos del chat (leer/editar/comandos/internet) no bloquean duro:
        cuando están desactivados, `exige_confirmacion()` pide confirmación;
        cuando están activados, se ejecuta sin preguntar.
        """
        # Compat: si el módulo Rust aplica bloqueo duro, no lo usamos para los
        # 4 permisos por-chat; la decisión la toma exige_confirmacion().
        categoria = self._categoria_permiso_chat(accion)
        if categoria is not None:
            return ""
        mod = rust_rules.cargar_modulo()
        if mod is not None:
            return str(mod.denegacion_chat(str(accion), _PERMISOS_CHAT.get()))
        return ""

    def comprobar(self, accion: str, parametros: Any) -> None:
        """Lanza PermissionDenied si la accion no cumple la politica vigente."""
        denegado = self.denegacion_chat(accion)
        if denegado:
            raise PermissionDenied(denegado)
        mod = rust_rules.cargar_modulo()
        if accion == "listar_archivos":
            self.validar_ruta(parametros.carpeta)
        elif accion == "leer_archivo":
            self.validar_ruta(parametros.ruta)
        elif accion == "editar_archivo":
            self.validar_ruta(parametros.ruta, escritura=True)
        elif accion == "eliminar_archivo":
            self.validar_ruta(parametros.ruta, escritura=True)
            if mod is not None:
                try:
                    mod.comprobar_politica_accion(
                        accion,
                        self.config.internet_habilitado,
                        self.config.spotify_habilitado,
                        self.config.spotify_client_id,
                        self.config.terminal_habilitada,
                        self.config.instalar_software_habilitado,
                        self.config.eliminar_habilitado,
                        self.config.sobrescribir_habilitado,
                        proyecto_autorizado_actual() is not None,
                    )
                except mod.RustPermissionDenied as exc:
                    raise PermissionDenied(str(exc)) from None
            elif not self.config.eliminar_habilitado:
                raise PermissionDenied(
                    "eliminar archivos esta deshabilitado hasta activarlo en configuracion"
                )
        elif accion == "sobrescribir_archivo":
            self.validar_ruta(parametros.ruta, escritura=True)
            if mod is not None:
                try:
                    mod.comprobar_politica_accion(
                        accion,
                        self.config.internet_habilitado,
                        self.config.spotify_habilitado,
                        self.config.spotify_client_id,
                        self.config.terminal_habilitada,
                        self.config.instalar_software_habilitado,
                        self.config.eliminar_habilitado,
                        self.config.sobrescribir_habilitado,
                        proyecto_autorizado_actual() is not None,
                    )
                except mod.RustPermissionDenied as exc:
                    raise PermissionDenied(str(exc)) from None
            elif not self.config.sobrescribir_habilitado:
                raise PermissionDenied(
                    "sobrescribir archivos esta deshabilitado hasta activarlo en configuracion"
                )
        elif accion == "crear_documento":
            if self.config.carpeta_salida is None:
                raise PermissionDenied("no hay carpeta de salida configurada")
            salida = self.validar_ruta(self.config.carpeta_salida, escritura=True)
            if not salida.exists():
                try:
                    salida.mkdir(parents=True, exist_ok=True)
                except OSError:
                    pass
            if not salida.is_dir():
                raise PermissionDenied("la carpeta de salida no existe o no es directorio")
        elif accion == "captura_pantalla":
            self.validar_ruta(parametros.guardar_en, escritura=True)
        elif accion == "grabar_pantalla":
            if getattr(parametros, "motor", "ffmpeg") == "obs":
                self.validar_obs()
        elif accion in {"obs_cambiar_escena", "obs_control"}:
            self.validar_obs()
        elif accion == "abrir_aplicacion":
            self.ejecutable_de(parametros.app)
        elif accion == "control_luz":
            if not parametros.dispositivo:
                raise PermissionDenied("falta el dispositivo de luz autorizado")
            dispositivo = self.dispositivo_de(parametros.dispositivo)
            if dispositivo.relay_id is None:
                raise PermissionDenied("el dispositivo no tiene un rele de luz configurado")
        elif accion == "wol":
            validar_mac_wol(self.config.wol_mac)
            validar_config_wol(self.config.wol_broadcast, self.config.wol_puerto)
        elif accion in {
            "spotify_reproducir",
            "buscar_internet",
            "investigar_programacion",
            "investigar_y_abrir",
            "research_and_open",
            "gmail_buscar",
            "gmail_leer",
            "gmail_enviar",
            "instalar_software",
            "ejecutar_terminal",
            "instalar_paquete",
            "configurar_confirmacion",
        }:
            if mod is not None:
                modo_param = (
                    str(getattr(parametros, "modo", ""))
                    if accion == "configurar_confirmacion"
                    else None
                )
                try:
                    mod.comprobar_politica_accion(
                        accion,
                        self.config.internet_habilitado,
                        self.config.spotify_habilitado,
                        self.config.spotify_client_id,
                        self.config.terminal_habilitada,
                        self.config.instalar_software_habilitado,
                        self.config.eliminar_habilitado,
                        self.config.sobrescribir_habilitado,
                        proyecto_autorizado_actual() is not None,
                        modo_param,
                    )
                except mod.RustPermissionDenied as exc:
                    raise PermissionDenied(str(exc)) from None
            elif accion == "spotify_reproducir":
                if not self.config.spotify_habilitado:
                    raise PermissionDenied(
                        "Spotify esta deshabilitado; active el modulo opt-in en el panel"
                    )
                if not self.config.internet_habilitado:
                    raise PermissionDenied("internet esta deshabilitado en la configuracion")
                if not self.config.spotify_client_id:
                    raise PermissionDenied("falta el client_id de Spotify en la configuracion")
            elif accion in {
                "buscar_internet",
                "investigar_programacion",
                "investigar_y_abrir",
                "research_and_open",
                "gmail_buscar",
                "gmail_leer",
                "gmail_enviar",
            }:
                overrides = _PERMISOS_CHAT.get()
                chat_internet = None
                if overrides is not None and "investigar_web" in overrides:
                    chat_internet = bool(overrides["investigar_web"])
                # Chat ON => permitido (sin bloqueo duro). Chat OFF => no bloquear
                # duro aqui; exige_confirmacion() pedira confirmacion.
                # Sin override de chat => respetar config global.
                if chat_internet is None and not self.config.internet_habilitado:
                    raise PermissionDenied("internet esta deshabilitado en la configuracion")
            elif (
                accion == "instalar_software"
                and not self.config.instalar_software_habilitado
                and proyecto_autorizado_actual() is None
            ):
                raise PermissionDenied("instalar software esta deshabilitado en la configuracion")
            elif accion == "ejecutar_terminal" and not self.config.terminal_habilitada:
                raise PermissionDenied("el terminal esta deshabilitado en la configuracion")
            elif accion == "instalar_paquete" and not self.config.instalar_software_habilitado:
                raise PermissionDenied("instalar paquetes esta deshabilitado en la configuracion")
            elif accion == "configurar_confirmacion":
                if str(getattr(parametros, "modo", "")).strip().lower() not in {
                    "por_comando",
                    "desarrollador",
                }:
                    raise PermissionDenied("modo de confirmacion desconocido")

            if accion == "ejecutar_terminal":
                self.validar_comando_terminal(getattr(parametros, "comando", ""))
                self.validar_cwd_terminal(getattr(parametros, "cwd", ""))
            elif accion == "instalar_paquete":
                self.validar_paquete(
                    getattr(parametros, "paquete", ""),
                    str(getattr(parametros, "gestor", "pip")).strip().lower(),
                )

    # ------------------------------------------------------- confirmaciones
    def _categoria_permiso_chat(self, accion: str) -> str | None:
        if accion in self._ACCIONES_LECTURA_ARCHIVOS:
            return "leer_archivos"
        if accion in self._ACCIONES_EDICION_ARCHIVOS:
            return "editar_archivos"
        if accion in self._ACCIONES_COMANDOS:
            return "ejecutar_comandos"
        if accion in self._ACCIONES_WEB:
            return "investigar_web"
        return None

    def exige_confirmacion(self, nivel: Nivel, accion: str = "", *, origen_voz: bool = False) -> bool:
        """Politica de confirmacion (D6 actualizada, decision 2026-12-18).

        - N0/N1: sin confirmacion.
        - N2: una confirmacion.
        - N3: una confirmacion (la doble se reserva a acciones destructivas
          concretas, controlada por el orquestador).
        - Acciones que instalan/ejecutan codigo externo o tocan proyecto/correo
          sensible: SIEMPRE confirman, incluso por voz o en modo desarrollador.
        - Modo desarrollador (temporal): omite confirmacion solo para acciones no
          sensibles; permisos, cuotas, rutas protegidas y auditoria siguen igual.
        - Si el chat actual tiene habilitado explicitamente el permiso de la
          categoria (leer/editar/comandos/internet), no se pide confirmacion extra
          para acciones normales de esa categoria; si esta desactivado, la accion
          se bloquea antes en comprobar().
        """
        # La autorreparacion y las acciones que instalan o ejecutan codigo
        # externo siempre requieren permiso, incluso por voz o en modo desarrollador.
        if accion in {
            "ejecutar_autorreparacion",
            "instalar_skill",
            "ejecutar_skill",
            "instalar_software",
            "instalar_paquete",
            "aplicar_cambios_proyecto",
            "ejecutar_pruebas_proyecto",
            "revertir_cambios_proyecto",
            "guardar_aprendizaje_programacion",
            "verificar_aprendizaje_programacion",
            "gmail_enviar",
        }:
            return True
        # Modo desarrollador (N3, con caducidad): no pide confirmacion, pero
        # permisos, cuotas, rutas protegidas y auditoria siguen igual.
        if _modo_desarrollador_activo():
            return False
        overrides = _PERMISOS_CHAT.get()
        categoria = self._categoria_permiso_chat(accion)
        if categoria is not None and overrides is not None:
            # Permiso por-chat activado: no pedir confirmacion para acciones
            # normales de esa categoria (el usuario ya dio permiso en el chat).
            if bool(overrides.get(categoria, True)):
                if accion in {"eliminar_archivo", "sobrescribir_archivo"}:
                    return True
                return False
            # Permiso por-chat desactivado: pedir confirmacion (no bloquear duro).
            # Las acciones siempre-sensibles ya retornaron True arriba.
            if accion in {"eliminar_archivo", "sobrescribir_archivo"}:
                return True
            return True
        mod = rust_rules.cargar_modulo()
        if mod is not None:
            return bool(
                mod.exige_confirmacion(
                    int(nivel),
                    str(accion),
                    bool(_modo_desarrollador_activo()),
                    bool(origen_voz),
                )
            )
        if nivel >= Nivel.N2:
            return True
        # N0/N1: sin confirmacion (ejecucion directa).
        return False

    def confirmar(self, nivel: Nivel, respuesta: str | None) -> bool:
        """Interpreta la respuesta del usuario.

        N1/N2 aceptan s/si/y. N3 exige 'si' explicito: una 's' suelta no basta (AT-08).
        """
        mod = rust_rules.cargar_modulo()
        if mod is not None:
            return bool(
                mod.confirmar(
                    int(nivel),
                    None if respuesta is None else str(respuesta),
                )
            )
        if nivel == Nivel.N0:
            return True
        if respuesta is None:
            return False
        limpia = " ".join(str(respuesta).strip().lower().split())
        limpia = "".join(
            c for c in unicodedata.normalize("NFD", limpia) if not unicodedata.combining(c)
        )
        if nivel == Nivel.N3:
            return limpia in {"si.", "si!"} or limpia == "si"
        return limpia in {"s", "si", "si.", "si!", "y", "yes"}


def validar_mac_wol(mac: str | None) -> str:
    mod = rust_rules.cargar_modulo()
    if mod is not None:
        try:
            return str(mod.validar_mac_wol(None if mac is None else str(mac)))
        except mod.RustPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from None
    if mac is None or not re.fullmatch(r"(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}", mac):
        raise PermissionDenied("configura un MAC valido para Wake-on-LAN")
    normalizada = mac.replace("-", ":").lower()
    bytes_mac = bytes.fromhex(normalizada.replace(":", ""))
    if bytes_mac == b"\x00" * 6 or bytes_mac == b"\xff" * 6 or bytes_mac[0] & 1:
        raise PermissionDenied("Wake-on-LAN requiere un MAC unicast valido")
    return normalizada


def validar_config_wol(broadcast: str, puerto: int) -> None:
    mod = rust_rules.cargar_modulo()
    if mod is not None:
        try:
            mod.validar_config_wol(str(broadcast), int(puerto))
            return
        except mod.RustPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from None
    try:
        ip = ipaddress.IPv4Address(broadcast)
    except ipaddress.AddressValueError as exc:
        raise PermissionDenied("direccion broadcast IPv4 invalida") from exc
    if str(ip) != "255.255.255.255":
        raise PermissionDenied("Wake-on-LAN solo permite broadcast IPv4 limitado")
    if not 1 <= puerto <= 65535:
        raise PermissionDenied("puerto UDP de Wake-on-LAN invalido")
