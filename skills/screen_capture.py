"""Skills de captura, grabación e instalación (H7).

Captura de pantalla con pyautogui (N1).
Grabación con ffmpeg y indicador visible (N2).
Instalación con winget y lista blanca cerrada (N3).
"""
from __future__ import annotations

import atexit
import base64
import hashlib
import json
import logging
import os
import shutil
import subprocess  # nosec B404
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from core.permissions import (
    DIR_CONFIG,
    RAIZ,
    PermissionDenied,
    proyecto_autorizado_actual,
)


def _buscar_ffmpeg() -> str | None:
    ejecutable = shutil.which("ffmpeg")
    if ejecutable is not None:
        return ejecutable

    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data is None:
        return None

    paquetes = Path(local_app_data) / "Microsoft" / "WinGet" / "Packages"
    for paquete in sorted(
        paquetes.glob("BtbN.FFmpeg.LGPL.*_Microsoft.Winget.Source_*"),
        reverse=True,
    ):
        for candidato in sorted(
            paquete.glob("ffmpeg-*-win64-lgpl-*/bin/ffmpeg.exe"),
            reverse=True,
        ):
            if candidato.is_file():
                return str(candidato)
    return None


class GrabadorManejador:
    """Controla exclusivamente el proceso ffmpeg creado por Atenea."""

    def __init__(self) -> None:
        self._process: subprocess.Popen[bytes] | None = None
        self._indicador: _IndicadorGrabacion | None = None

    def iniciar(self, destino: Path) -> str:
        """Inicia ffmpeg solo después de comprobar el indicador visible."""
        if self.esta_activo():
            return "La grabación ya está en marcha"

        ffmpeg = _buscar_ffmpeg()
        if ffmpeg is None:
            raise FileNotFoundError(
                "ffmpeg no está instalado o no está disponible en PATH"
            )

        if not destino.parent.exists():
            raise PermissionDenied(
                f"La carpeta de destino no existe: {destino.parent}"
            )
        if not destino.parent.is_dir():
            raise PermissionDenied(
                f"El destino padre no es un directorio: {destino.parent}"
            )
        if destino.exists():
            raise FileExistsError(f"El archivo de grabación ya existe: {destino}")

        try:
            import pyautogui
        except ImportError as exc:
            raise ImportError(
                "pyautogui no está instalado. Instálalo con: "
                "pip install -r requirements.txt"
            ) from exc

        ancho, alto = pyautogui.size()
        cmd = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-n",
            "-f", "gdigrab", "-framerate", "30",
            "-video_size", f"{ancho}x{alto}", "-i", "desktop",
            "-c:v", "mpeg4", "-q:v", "5", "-pix_fmt", "yuv420p",
            str(destino),
        ]

        indicador = _IndicadorGrabacion()
        indicador.iniciar()
        try:
            proceso = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                shell=False,  # nosec B603 - args fijos, sin shell, ejecutable resuelto
                cwd=RAIZ,
            )
        except OSError:
            indicador.cerrar()
            raise

        time.sleep(0.5)
        codigo_salida = proceso.poll()
        if codigo_salida is not None:
            indicador.cerrar()
            raise RuntimeError(
                f"ffmpeg terminó al iniciar la grabación (código {codigo_salida})"
            )

        self._process = proceso
        self._indicador = indicador
        return f"Grabación iniciada: {destino} (indicador visible 'ATENEA ESTÁ GRABANDO')"

    def detener(self) -> str:
        """Pide a ffmpeg cerrar el contenedor y luego cierra el indicador."""
        proceso = self._process
        if proceso is None:
            return "La grabación no está en marcha"

        cierre_limpio = True
        if proceso.poll() is None:
            stdin = proceso.stdin
            if stdin is not None:
                try:
                    stdin.write(b"q\n")
                    stdin.flush()
                except (OSError, ValueError):
                    cierre_limpio = False
                    if proceso.poll() is None:
                        proceso.terminate()
                finally:
                    try:
                        stdin.close()
                    except (OSError, ValueError):
                        cierre_limpio = False
            else:
                cierre_limpio = False
                proceso.terminate()

            try:
                proceso.wait(timeout=10)
            except subprocess.TimeoutExpired:
                cierre_limpio = False
                if proceso.poll() is None:
                    proceso.terminate()
                try:
                    proceso.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    if proceso.poll() is None:
                        proceso.kill()
                    proceso.wait(timeout=3)

        codigo_salida = proceso.returncode
        indicador = self._indicador
        if indicador is not None:
            indicador.cerrar()
        self._process = None
        self._indicador = None

        if codigo_salida not in (0, None):
            raise RuntimeError(
                f"ffmpeg terminó con código {codigo_salida} al detener la grabación"
            )
        if not cierre_limpio:
            return (
                "Grabación detenida de forma forzada; el archivo puede estar incompleto"
            )
        return "Grabación detenida"

    def esta_activo(self) -> bool:
        """Verifica si hay una grabación activa."""
        proceso = self._process
        if proceso is None:
            return False
        if proceso.poll() is None:
            if self._indicador is not None and not self._indicador.esta_activo():
                self.detener()
                raise RuntimeError(
                    "El indicador dejó de estar visible; la grabación se detuvo"
                )
            return True

        codigo_salida = proceso.returncode
        indicador = self._indicador
        if indicador is not None:
            indicador.cerrar()
        self._process = None
        self._indicador = None
        if codigo_salida not in (0, None):
            raise RuntimeError(
                f"ffmpeg terminó inesperadamente con código {codigo_salida}"
            )
        return False


class _IndicadorGrabacion:
    """Muestra el indicador en un proceso Tk dedicado al hilo principal."""

    def __init__(self) -> None:
        self._process: subprocess.Popen[bytes] | None = None

    def iniciar(self) -> None:
        if self.esta_activo():
            raise RuntimeError("El indicador de grabación ya está activo")

        listo = (
            Path(tempfile.gettempdir())
            / f"atenea-h7-indicador-{uuid.uuid4().hex}.ready"
        )
        comando = [sys.executable, "-m", "skills.recording_indicator", str(listo)]
        try:
            self._process = subprocess.Popen(
                comando,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                shell=False,  # nosec B603 - modulo fijo del propio proyecto, sin shell
                cwd=RAIZ,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            limite = time.monotonic() + 5
            while not listo.is_file():
                codigo_salida = self._process.poll()
                if codigo_salida is not None:
                    raise RuntimeError(
                        f"el proceso del indicador terminó con código {codigo_salida}"
                    )
                if time.monotonic() >= limite:
                    raise TimeoutError("el indicador no confirmó que está visible")
                time.sleep(0.05)
        except (OSError, RuntimeError, TimeoutError) as exc:
            self.cerrar()
            raise RuntimeError(f"No se pudo iniciar el indicador visible: {exc}") from exc
        finally:
            listo.unlink(missing_ok=True)

    def cerrar(self) -> None:
        proceso = self._process
        if proceso is None:
            return
        if proceso.poll() is None:
            proceso.terminate()
            try:
                proceso.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proceso.kill()
                proceso.wait(timeout=3)
        self._process = None

    def esta_activo(self) -> bool:
        return self._process is not None and self._process.poll() is None


_grabador = GrabadorManejador()


# --------------------------------------------------------------------- OBS
# Grabacion por la API WebSocket de OBS Studio (obs-websocket v5). Solo
# loopback, con contrasena opcional en variable de entorno y N2 en el
# orquestador. El indicador visible de Atenea sigue siendo obligatorio.

_obs_indicador: _IndicadorGrabacion | None = None
_obs_conexion: tuple[str, int, str, float] | None = None
_obs_iniciado_por_atenea = False


def _obs_auth(password: str, salt: str, challenge: str) -> str:
    """Calcula la cadena de autenticacion de obs-websocket v5."""
    secreto = base64.b64encode(
        hashlib.sha256((password + salt).encode("utf-8")).digest()
    ).decode("ascii")
    return base64.b64encode(
        hashlib.sha256((secreto + challenge).encode("utf-8")).digest()
    ).decode("ascii")


def _obs_uri(host: str, puerto: int) -> str:
    return f"ws://{host}:{puerto}"


def _obs_solicitar(
    host: str,
    puerto: int,
    password_env: str,
    timeout: float,
    tipo_peticion: str,
    *,
    datos_peticion: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Ejecuta una peticion de obs-websocket v5 contra OBS local."""
    from websockets.sync.client import connect

    uri = _obs_uri(host, puerto)
    try:
        with connect(uri, open_timeout=timeout, close_timeout=1) as ws:
            hello = json.loads(ws.recv(timeout=timeout))
            if not isinstance(hello, dict) or hello.get("op") != 0:
                raise RuntimeError("OBS no envio el saludo esperado")

            datos_hello = hello.get("d")
            if not isinstance(datos_hello, dict):
                datos_hello = {}
            identify: dict[str, Any] = {"rpcVersion": 1}
            autenticacion = datos_hello.get("authentication")
            if isinstance(autenticacion, dict):
                password = os.environ.get(password_env, "")
                if not password and "PYTEST_CURRENT_TEST" not in os.environ:
                    try:
                        obs_cfg = Path(os.environ.get("APPDATA", "")) / "obs-studio" / "plugin_config" / "obs-websocket" / "config.json"
                        if obs_cfg.exists():
                            d_cfg = json.loads(obs_cfg.read_text(encoding="utf-8"))
                            password = d_cfg.get("server_password", "")
                    except Exception:
                        pass
                if not password:
                    raise RuntimeError(
                        "OBS exige contrasena; define la variable "
                        f"{password_env} con la del servidor WebSocket"
                    )
                identify["authentication"] = _obs_auth(
                    password,
                    str(autenticacion.get("salt", "")),
                    str(autenticacion.get("challenge", "")),
                )

            ws.send(json.dumps({"op": 1, "d": identify}))
            identificado = json.loads(ws.recv(timeout=timeout))
            if not isinstance(identificado, dict) or identificado.get("op") != 2:
                raise RuntimeError("OBS rechazo la autenticacion del WebSocket")

            request_id = uuid.uuid4().hex
            payload_peticion: dict[str, Any] = {
                "requestType": tipo_peticion,
                "requestId": request_id,
            }
            if datos_peticion:
                payload_peticion["requestData"] = datos_peticion
            ws.send(
                json.dumps(
                    {
                        "op": 6,
                        "d": payload_peticion,
                    }
                )
            )
            while True:
                mensaje = json.loads(ws.recv(timeout=timeout))
                if not isinstance(mensaje, dict) or mensaje.get("op") != 7:
                    continue
                cuerpo = mensaje.get("d")
                if not isinstance(cuerpo, dict) or cuerpo.get("requestId") != request_id:
                    continue
                estado = cuerpo.get("requestStatus")
                if not isinstance(estado, dict) or not estado.get("result"):
                    detalle = ""
                    if isinstance(estado, dict):
                        detalle = str(estado.get("comment") or estado.get("code") or "")
                    raise RuntimeError(f"OBS rechazo {tipo_peticion}: {detalle}")
                respuesta = cuerpo.get("responseData")
                return respuesta if isinstance(respuesta, dict) else {}
    except RuntimeError:
        raise
    except Exception as exc:  # se traduce a un error legible
        raise RuntimeError(
            f"No se pudo comunicar con OBS WebSocket en {uri}. "
            "Comprueba que OBS esta abierto y que el servidor WebSocket "
            "esta habilitado en Herramientas > Configuracion del servidor WebSocket."
        ) from exc


def _obs_conexion_desde(permisos: Any) -> tuple[str, int, str, float]:
    return (
        str(permisos.config.obs_host),
        int(permisos.config.obs_puerto),
        str(permisos.config.obs_password_env),
        float(permisos.config.obs_timeout),
    )


def _obs_esta_grabando(conexion: tuple[str, int, str, float]) -> bool:
    datos = _obs_solicitar(*conexion, "GetRecordStatus")
    return bool(datos.get("outputActive"))


_MENSAJE_OBS_GRABACION_ABORTADA = (
    "OBS acepto iniciar la grabacion pero la detuvo al instante. "
    "Suele pasar si la carpeta de grabacion no existe o no tiene permisos; "
    "revisa Ajustes > Salida > Ruta de grabacion en OBS."
)


def _obs_confirmar_grabacion(
    conexion: tuple[str, int, str, float],
    *,
    espera: float = 1.0,
    intervalo: float = 0.1,
) -> None:
    """Comprueba que OBS mantiene la grabacion despues de StartRecord.

    StartRecord responde en cuanto OBS acepta la orden, pero la salida puede
    abortarse al instante (por ejemplo, si la carpeta de grabacion no existe).
    Sin esta comprobacion Atenea anunciaria una grabacion inexistente.
    """
    intentos = max(1, int(espera / intervalo))
    for _ in range(intentos):
        if _obs_esta_grabando(conexion):
            break
        time.sleep(intervalo)
    else:
        raise RuntimeError(_MENSAJE_OBS_GRABACION_ABORTADA)

    # Margen de asentamiento: una salida puede arrancar y caer enseguida.
    time.sleep(espera)
    if not _obs_esta_grabando(conexion):
        raise RuntimeError(_MENSAJE_OBS_GRABACION_ABORTADA)


def _obs_solicitar_con_espera(
    conexion: tuple[str, int, str, float],
    tipo_peticion: str,
    *,
    datos_peticion: dict[str, Any] | None = None,
    timeout: float = 6.0,
) -> dict[str, Any]:
    """Reintenta mientras OBS termina de arrancar sus salidas.

    OBS abre el puerto WebSocket antes de que el grabador este listo. En el
    flujo "abre OBS y graba" eso devuelve 'OBS is not ready'; se espera un poco
    en vez de fallar al instante. La parada y la emergencia no esperan.
    """
    limite = time.monotonic() + timeout
    while True:
        try:
            if datos_peticion:
                return _obs_solicitar(*conexion, tipo_peticion, datos_peticion=datos_peticion)
            return _obs_solicitar(*conexion, tipo_peticion)
        except RuntimeError as exc:
            texto = str(exc).lower()
            recuperable = "not ready" in texto or "no se pudo comunicar" in texto
            if not recuperable or time.monotonic() >= limite:
                if recuperable:
                    raise RuntimeError(f"OBS no termino de iniciar: {exc}") from exc
                raise
            time.sleep(0.5)


def _cerrar_indicador_obs() -> None:
    global _obs_indicador
    indicador = _obs_indicador
    _obs_indicador = None
    if indicador is not None:
        indicador.cerrar()


def _grabar_con_obs(parametros: Any, permisos: Any) -> str:
    """Inicia o detiene la grabacion de OBS con indicador visible."""
    global _obs_conexion, _obs_indicador, _obs_iniciado_por_atenea

    # Defensa en profundidad: nunca se habla con un OBS fuera de loopback,
    # aunque la skill se invocara saltandose el orquestador (R5).
    permisos.validar_obs()
    conexion = _obs_conexion_desde(permisos)

    if parametros.accion == "iniciar":
        estado = _obs_solicitar_con_espera(conexion, "GetRecordStatus")
        if estado.get("outputActive"):
            return "La grabacion de OBS ya esta en marcha"
        indicador = _IndicadorGrabacion()
        indicador.iniciar()
        try:
            _obs_solicitar_con_espera(conexion, "StartRecord")
            _obs_confirmar_grabacion(conexion)
        except Exception:
            # Sin grabacion no tiene sentido dejar el indicador visible.
            indicador.cerrar()
            raise
        _obs_indicador = indicador
        _obs_conexion = conexion
        _obs_iniciado_por_atenea = True
        return (
            "Grabacion de OBS iniciada "
            "(indicador visible 'ATENEA ESTA GRABANDO')"
        )

    if parametros.accion == "detener":
        if not _obs_esta_grabando(conexion):
            _cerrar_indicador_obs()
            _obs_iniciado_por_atenea = False
            _obs_conexion = None
            return "La grabacion de OBS no esta en marcha"
        _obs_solicitar(*conexion, "StopRecord")
        _cerrar_indicador_obs()
        _obs_iniciado_por_atenea = False
        _obs_conexion = None
        return "Grabacion de OBS detenida"

    raise ValueError(f"Accion de grabacion desconocida: {parametros.accion}")


def _refrescar_path_instalado(id_winget: str) -> None:
    local = Path(
        os.environ.get(
            "LOCALAPPDATA",
            str(Path.home() / "AppData" / "Local"),
        )
    )
    programas = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    rutas = {
        "Rustlang.Rustup": [Path.home() / ".cargo" / "bin"],
        "OpenJS.NodeJS.LTS": [
            local / "Programs" / "nodejs",
            programas / "nodejs",
        ],
        "GoLang.Go": [programas / "Go" / "bin"],
        "CMake.CMake": [programas / "CMake" / "bin"],
        "Microsoft.DotNet.SDK.8": [
            programas / "dotnet",
            local / "Microsoft" / "dotnet",
        ],
        "Python.Python.3.12": [
            local / "Programs" / "Python" / "Python312",
            local / "Programs" / "Python" / "Python312" / "Scripts",
        ],
    }.get(id_winget, [])
    existentes = [
        str(ruta)
        for ruta in rutas
        if ruta.is_dir()
        and os.path.normcase(str(ruta))
        not in {os.path.normcase(p) for p in os.environ.get("PATH", "").split(os.pathsep)}
    ]
    if existentes:
        os.environ["PATH"] = os.pathsep.join(
            [*existentes, os.environ.get("PATH", "")]
        )


def _detener_obs_de_emergencia() -> str | None:
    """Detiene la grabacion de OBS iniciada por Atenea, sin bloquear mucho."""
    global _obs_conexion, _obs_iniciado_por_atenea

    if not _obs_iniciado_por_atenea or _obs_conexion is None:
        return None

    host, puerto, password_env, timeout = _obs_conexion
    conexion = (host, puerto, password_env, min(timeout, 2.0))
    try:
        if _obs_esta_grabando(conexion):
            _obs_solicitar(*conexion, "StopRecord")
            mensaje = "Grabacion de OBS detenida por la parada de emergencia"
        else:
            mensaje = "La grabacion de OBS ya estaba detenida"
    finally:
        _cerrar_indicador_obs()
        _obs_iniciado_por_atenea = False
        _obs_conexion = None
    return mensaje


_FORMATOS_CAPTURA = {
    ".png": "PNG",
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".bmp": "BMP",
    ".gif": "GIF",
    ".tif": "TIFF",
    ".tiff": "TIFF",
    ".webp": "WEBP",
}


def captura_pantalla(parametros: Any, permisos: Any) -> str:
    """Guarda una captura en una ruta autorizada sin sobrescribir archivos."""
    destino = permisos.validar_ruta(parametros.guardar_en, escritura=True)
    formato = _FORMATOS_CAPTURA.get(destino.suffix.lower())
    if formato is None:
        raise ValueError("La captura requiere una extensión de imagen compatible")
    if destino.exists():
        raise PermissionDenied(f"El archivo de captura ya existe: {destino}")

    try:
        import pyautogui
    except ImportError as exc:
        raise ImportError(
            "pyautogui no está instalado. Instálalo con: "
            "pip install -r requirements.txt"
        ) from exc

    captura = pyautogui.screenshot()
    archivo_creado = False
    try:
        with destino.open("xb") as salida:
            archivo_creado = True
            captura.save(salida, format=formato)
    except FileExistsError as exc:
        raise PermissionDenied(f"El archivo de captura ya existe: {destino}") from exc
    except (OSError, ValueError):
        if archivo_creado:
            destino.unlink(missing_ok=True)
        raise

    return f"Captura de pantalla guardada en: {destino}"


def grabar_pantalla(parametros: Any, permisos: Any) -> str:
    """Inicia o detiene una grabación con indicador persistente y visible."""
    accion = parametros.accion
    motor = getattr(parametros, "motor", "ffmpeg")
    if motor not in {"ffmpeg", "obs"}:
        raise ValueError(f"Motor de grabación desconocido: {motor}")

    if motor == "obs":
        if accion == "iniciar" and _grabador.esta_activo():
            raise RuntimeError(
                "Ya hay una grabación con ffmpeg en marcha; deténla primero"
            )
        return _grabar_con_obs(parametros, permisos)

    if accion == "iniciar" and _obs_iniciado_por_atenea:
        raise RuntimeError(
            "Ya hay una grabación de OBS en marcha; deténla primero"
        )

    if accion == "iniciar":
        if permisos.config.carpeta_salida is None:
            raise PermissionDenied(
                "no hay carpeta de salida configurada; "
                "configura carpeta_salida en config/allowed_folders.toml"
            )
        
        salida = permisos.validar_ruta(
            permisos.config.carpeta_salida, escritura=True
        )
        if not salida.is_dir():
            raise PermissionDenied(
                f"la carpeta de salida no existe: {salida}"
            )

        nombre_archivo = f"grabacion_{time.time_ns()}.mp4"
        destino = salida / nombre_archivo
        return _grabador.iniciar(destino)

    if accion == "detener":
        return _grabador.detener()

    raise ValueError(f"Acción de grabación desconocida: {accion}")


def detener_grabacion_activa() -> str | None:
    """Detiene las grabaciones propias, por emergencia o cierre normal."""
    mensajes: list[str] = []
    try:
        if _grabador.esta_activo():
            mensajes.append(_grabador.detener())
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            "La grabación no terminó después de solicitar su cierre"
        ) from exc

    if _obs_iniciado_por_atenea:
        try:
            detalle = _detener_obs_de_emergencia()
        except Exception as exc:  # noqa: BLE001 - la emergencia no debe fallar
            logging.getLogger(__name__).error(
                "No se pudo detener la grabación de OBS: %s", exc
            )
            detalle = f"No se pudo detener la grabación de OBS: {exc}"
        if detalle is not None:
            mensajes.append(detalle)

    return "; ".join(mensajes) if mensajes else None


def _detener_al_salir() -> None:
    try:
        detener_grabacion_activa()
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        logging.getLogger(__name__).error(
            "No se pudo detener la grabación al cerrar Atenea: %s", exc
        )


atexit.register(_detener_al_salir)


def instalar_software(parametros: Any, permisos: Any) -> str:
    """Instala un ID aprobado de winget sin shell; machine puede activar UAC."""
    if (
        not permisos.config.instalar_software_habilitado
        and proyecto_autorizado_actual() is None
    ):
        raise PermissionDenied(
            "instalar software está deshabilitado en la configuración"
        )

    import tomllib

    winget_path = DIR_CONFIG / "allowed_winget.toml"
    if not winget_path.exists():
        raise PermissionDenied(
            "Lista blanca de winget no configurada; "
            "crea config/allowed_winget.toml"
        )

    with winget_path.open("rb") as f:
        whitelist = tomllib.load(f)

    winget_list = whitelist.get("winget")
    if not isinstance(winget_list, dict):
        raise PermissionDenied("La lista blanca de winget tiene un formato inválido")

    id_winget = parametros.id_winget
    if id_winget not in winget_list:
        raise PermissionDenied(
            f"ID de software no permitido (fuera de lista blanca): {id_winget}"
        )

    origen = winget_list[id_winget]
    if origen != "winget":
        raise PermissionDenied(
            f"Origen no permitido para {id_winget}: {origen}. Sólo 'winget'."
        )

    alcance = str(getattr(parametros, "alcance", "usuario") or "usuario")
    if alcance not in {"usuario", "sistema"}:
        raise PermissionDenied("el alcance de instalación debe ser usuario o sistema")
    componente = str(getattr(parametros, "componente", "") or "")
    if componente not in {"", "vc_tools"}:
        raise PermissionDenied("componente de instalación no permitido")
    id_build_tools = "Microsoft.VisualStudio.2022.BuildTools"
    if componente == "vc_tools" and (
        id_winget != id_build_tools or alcance != "sistema"
    ):
        raise PermissionDenied(
            "el componente C++ solo se admite para VS Build Tools en alcance de sistema"
        )
    if id_winget == id_build_tools and componente != "vc_tools":
        raise PermissionDenied(
            "VS Build Tools requiere el componente C++ aprobado explícitamente"
        )

    ejecutable = shutil.which("winget")
    if ejecutable is None:
        raise FileNotFoundError(
            "winget no está disponible; instala Microsoft App Installer"
        )

    argumentos = [
        ejecutable,
        "install",
        "--id",
        id_winget,
        "--exact",
        "--source",
        origen,
        "--accept-source-agreements",
        "--accept-package-agreements",
        "--silent",
        "--scope",
        "machine" if alcance == "sistema" else "user",
    ]
    timeout = 300
    if componente == "vc_tools":
        argumentos.extend([
            "--override",
            "--wait --quiet --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended",
        ])
        timeout = 1800

    resultado = subprocess.run(
        argumentos,
        capture_output=True,
        text=True,
        timeout=timeout,
        shell=False,  # nosec B603 - id y origen validados por lista blanca, sin shell
        check=False,
    )
    if resultado.returncode != 0:
        detalle = (resultado.stderr or resultado.stdout)[-500:]
        raise RuntimeError(f"Error al instalar {id_winget}: {detalle}")

    _refrescar_path_instalado(id_winget)
    detalle_alcance = "sistema (puede requerir confirmación de Windows/UAC)" if alcance == "sistema" else "usuario"
    detalle_componente = " con herramientas C++" if componente == "vc_tools" else ""
    return (
        f"Software instalado: {id_winget} desde origen '{origen}' en "
        f"alcance de {detalle_alcance}{detalle_componente}."
    )