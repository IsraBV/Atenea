"""App de escritorio local de Atenea (Windows).

Levanta la API local (127.0.0.1), abre Atenea en su interfaz nativa y
gestiona el ciclo de vida del overlay. Incluye icono en bandeja del sistema.
"""
from __future__ import annotations

import atexit
import json
import logging
import os
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

import uvicorn

# --- Modo sin consola (pythonw): evita ventanas CMD en el arranque ---------
# 1) Sin consola, sys.stdout/sys.stderr son None; se redirigen a devnull para
#    que print() y logging no fallen.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115

# 2) Todo subproceso que lance Atenea (taskkill, powershell, nvidia-smi...) se
#    ejecuta sin abrir una ventana de consola, salvo que se indique otra cosa.
if sys.platform == "win32":
    import subprocess as _subprocess

    _CREATE_NO_WINDOW = getattr(_subprocess, "CREATE_NO_WINDOW", 0x08000000)
    _popen_original = _subprocess.Popen

    class _PopenSinConsola(_popen_original):  # type: ignore[misc, valid-type]
        def __init__(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            kwargs["creationflags"] = kwargs.get("creationflags", 0) | _CREATE_NO_WINDOW
            super().__init__(*args, **kwargs)

    _subprocess.Popen = _PopenSinConsola  # type: ignore[misc]

try:
    from core.env_local import cargar_env
    cargar_env()
except Exception:
    pass

# Asegurar raíz del repo en sys.path cuando se ejecuta como script.
RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from api.local_server import crear_app  # noqa: E402
from core import config_panel  # noqa: E402

_log = logging.getLogger(__name__)


def matar_procesos_overlay() -> None:
    """Mata de forma inmediata y forzada cualquier proceso de overlay."""
    # 1. Matar vía PID guardado en .pid_overlay
    try:
        pid_file = RAIZ / ".pid_overlay"
        if pid_file.exists():
            pid_txt = pid_file.read_text(encoding="utf-8").strip()
            pid_file.unlink(missing_ok=True)
            if pid_txt.isdigit():
                pid = int(pid_txt)
                if sys.platform == "win32":
                    import subprocess

                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, check=False)
                else:
                    import os
                    import signal

                    os.kill(pid, signal.SIGKILL)
    except Exception:
        pass

    # 2. Matar vía psutil cualquier proceso del listener de voz (overlay_local.py)
    #    o del overlay 3D nativo (atenea-overlay.exe).
    try:
        import psutil

        pid_actual = os.getpid()
        for p in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                if p.pid == pid_actual:
                    continue
                name = (p.info.get("name") or "").lower()
                cmd = " ".join(p.info.get("cmdline") or [])
                if "overlay_local.py" in cmd or "atenea-overlay" in name:
                    if sys.platform == "win32":
                        import subprocess

                        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, check=False)
                    else:
                        p.kill()
            except Exception:
                pass
    except Exception:
        pass


def matar_procesos_servidor() -> None:
    """Mata cualquier proceso de api.local_server para asegurar cierre completo."""
    try:
        import psutil

        pid_actual = os.getpid()
        for p in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                if p.pid == pid_actual:
                    continue
                cmd = " ".join(p.info.get("cmdline") or [])
                if "-m api.local_server" in cmd or "api/local_server.py" in cmd or "api\\local_server.py" in cmd:
                    if sys.platform == "win32":
                        import subprocess

                        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, check=False)
                    else:
                        p.kill()
            except Exception:
                pass
    except Exception:
        pass


PUERTO_MODELO_UNICO = 1234


def _puerto_de_args(cmd: list[str]) -> str:
    """Lee ``--port N`` o ``--port=N`` de la linea de comandos."""
    for i, arg in enumerate(cmd):
        if arg == "--port" and i + 1 < len(cmd):
            return str(cmd[i + 1])
        if arg.startswith("--port="):
            return arg.split("=", 1)[1]
    return ""


def _es_llama_server_de_atenea(cmd: list[str]) -> bool:
    """Distinguye nuestros llama-server de otros llama.cpp del equipo."""
    return any(
        "Qwen3.6-35B" in arg or "Qwen4-35B" in arg or "mmproj-Qwen" in arg
        for arg in cmd
    )


def _resolver_rutas_motor(llm_cfg: dict[str, Any]) -> tuple[Path, Path, Path | None]:
    """Resuelve binario, GGUF y mmproj del cerebro local.

    Qwen4 necesita su propio build de llama.cpp (b12977 o superior): los
    binarios anteriores no conocen esa arquitectura. La configuración puede
    sobreescribir cualquiera de las tres rutas; si no, se prefiere Qwen4 y se
    cae al binario/GGUF anteriores para no romper instalaciones viejas.
    """
    localappdata = Path(os.environ.get("LOCALAPPDATA", ""))
    modelos = Path(r"C:\Users\ifgom\Atenea\models")

    candidatos_bin: list[Path] = []
    configurado = str(llm_cfg.get("ruta_llama_server") or "").strip()
    if configurado:
        candidatos_bin.append(Path(configurado))
    candidatos_bin.extend(
        [
            localappdata / "Atenea" / "llama.cpp-qwen4" / "bin" / "llama-server.exe",
            localappdata / "Atenea" / "llama.cpp" / "bin" / "llama-server.exe",
        ]
    )
    exe = next((p for p in candidatos_bin if p.is_file()), candidatos_bin[0])

    modelo_cfg = str(llm_cfg.get("ruta_modelo") or "").strip()
    modelo = (
        Path(modelo_cfg)
        if modelo_cfg
        else modelos / "Qwen4" / "Qwen4-35B-A3B-Q4_K_M-00001-of-00003.gguf"
    )

    mmproj_cfg = str(llm_cfg.get("ruta_mmproj") or "").strip()
    if mmproj_cfg:
        mmproj = Path(mmproj_cfg)
    elif "Qwen4" in str(modelo):
        mmproj = modelos / "Qwen4" / "mmproj-Qwen4-35B-A3B-Q8_0.gguf"
    else:
        mmproj = modelos / "Qwen" / "mmproj-Qwen_Qwen3.6-35B-A3B-bf16.gguf"

    return exe, modelo, mmproj if mmproj.is_file() else None


def _procesos_llama_de_atenea() -> list[Any]:
    """Devuelve los llama-server que cargan el GGUF de Atenea."""
    encontrados: list[Any] = []
    try:
        import psutil

        for p in psutil.process_iter(["pid", "name", "exe"]):
            try:
                nombre = (p.info.get("name") or "").lower()
                exe = (p.info.get("exe") or "").lower()
                if "llama-server" not in nombre and "llama-server.exe" not in exe:
                    continue
                cmd = [str(x) for x in (p.cmdline() or [])]
                if _es_llama_server_de_atenea(cmd):
                    encontrados.append(p)
            except Exception:
                continue
    except Exception:
        pass
    return encontrados


def matar_llama_servers_duplicados() -> list[int]:
    """Deja UN SOLO llama-server de Atenea, siempre en el puerto 1234.

    Hubo un servidor de vision en 8081 con el MISMO GGUF y mmproj. Ademas, si la
    API y la GUI arrancan a la vez, ambas pueden lanzar un servidor en 1234: en
    Windows los dos llegan a escuchar el mismo puerto. Se conserva el mas
    antiguo y se retira el resto.
    """
    matados: list[int] = []
    servidores_canon: list[Any] = []
    for p in _procesos_llama_de_atenea():
        try:
            if _puerto_de_args([str(x) for x in (p.cmdline() or [])]) != str(
                PUERTO_MODELO_UNICO
            ):
                p.kill()
                matados.append(p.pid)
            else:
                servidores_canon.append(p)
        except Exception:
            continue

    if len(servidores_canon) > 1:
        def _antiguedad(p: Any) -> tuple[float, int]:
            try:
                return (float(p.create_time()), int(p.pid))
            except Exception:
                return (float("inf"), int(p.pid))

        for p in sorted(servidores_canon, key=_antiguedad)[1:]:
            try:
                p.kill()
                matados.append(p.pid)
            except Exception:
                continue
    return matados


def hay_llama_server_en_puerto_unico() -> bool:
    """Cierto si ya hay un llama-server de Atenea cargando o sirviendo en 1234.

    Se usa ademas del puerto TCP porque, mientras el GGUF esta cargando, el
    puerto aun no responde: otro proceso no debe lanzar un segundo modelo.
    """
    return any(
        _puerto_de_args([str(x) for x in (p.cmdline() or [])])
        == str(PUERTO_MODELO_UNICO)
        for p in _procesos_llama_de_atenea()
    )


class _LockModeloUnico:
    """Mutex entre procesos para arrancar/reiniciar el modelo uno a la vez."""

    def __init__(self, timeout_segundos: float = 180.0) -> None:
        self._timeout = max(1.0, float(timeout_segundos))
        self._handle: Any = None
        self._adquirido = False
        self._archivo: Any = None

    def __enter__(self) -> "_LockModeloUnico":
        if sys.platform == "win32":
            import ctypes

            kernel32 = ctypes.windll.kernel32
            crear = kernel32.CreateMutexW
            crear.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
            crear.restype = ctypes.c_void_p
            esperar = kernel32.WaitForSingleObject
            esperar.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
            esperar.restype = ctypes.c_ulong
            self._handle = crear(None, False, r"Local\AteneaModeloUnicoLock")
            if self._handle:
                resultado = esperar(self._handle, int(self._timeout * 1000))
                # 0 = WAIT_OBJECT_0, 0x80 = WAIT_ABANDONED (proceso previo muerto)
                self._adquirido = resultado in (0, 0x80)
        else:
            import fcntl
            import tempfile

            ruta = Path(tempfile.gettempdir()) / "atenea_modelo_unico.lock"
            self._archivo = ruta.open("a+")
            fcntl.flock(self._archivo.fileno(), fcntl.LOCK_EX)
            self._adquirido = True
        return self

    def __exit__(self, *_exc: Any) -> None:
        if not self._adquirido:
            return
        if self._handle is not None:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            kernel32.ReleaseMutex.argtypes = [ctypes.c_void_p]
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel32.ReleaseMutex(self._handle)
            kernel32.CloseHandle(self._handle)
        elif self._archivo is not None:
            import fcntl

            fcntl.flock(self._archivo.fileno(), fcntl.LOCK_UN)
            self._archivo.close()
        self._adquirido = False


def detener_llama_server() -> None:
    """Detiene el unico llama-server de Atenea y cualquier duplicado heredado."""
    pids_a_matar = set()
    try:
        import psutil

        # 1. Por puerto 1234 (puerto de llama-server configurado para Atenea)
        try:
            for c in psutil.net_connections(kind="inet"):
                if c.laddr and c.laddr.port == 1234 and c.status == "LISTEN" and c.pid:
                    pids_a_matar.add(c.pid)
        except Exception:
            pass

        # 2. El puerto canonico y cualquier llama-server de Atenea en otro
        #    puerto. El antiguo servidor de vision (8081) cargaba el mismo
        #    GGUF: dejarlo vivo duplicaba el modelo y saturaba la GPU.
        for p in psutil.process_iter(["pid", "name", "exe"]):
            try:
                n = (p.info.get("name") or "").lower()
                exe = (p.info.get("exe") or "").lower()
                if not (
                    n in ("llama-server.exe", "llama-server")
                    or "llama-server.exe" in exe
                ):
                    continue
                cmd = [str(x) for x in (p.cmdline() or [])]
                if (
                    _puerto_de_args(cmd) == str(PUERTO_MODELO_UNICO)
                    or _es_llama_server_de_atenea(cmd)
                ):
                    pids_a_matar.add(p.pid)
            except Exception:
                pass

        for pid in pids_a_matar:
            try:
                proc = psutil.Process(pid)
                proc.kill()
                try:
                    proc.wait(timeout=2.0)
                except Exception:
                    pass
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
    except Exception:
        pass

    # 3. Respaldo PowerShell en Windows
    if sys.platform == "win32":
        try:
            import subprocess

            ps_cmd = (
                "Get-NetTCPConnection -LocalPort 1234 -State Listen -ErrorAction SilentlyContinue | "
                "ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }"
            )
            subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
                capture_output=True,
                check=False,
                timeout=4,
            )
        except Exception:
            pass
    # Espera breve para asegurar liberación del puerto en el stack TCP de Windows
    time.sleep(0.4)


def construir_args_llama_server(
    exe: Path,
    model_qwen: Path,
    mmproj_qwen: Path | None,
    llm_cfg: dict[str, Any],
) -> list[str]:
    """Construye los argumentos completos de llama-server desde config/settings.toml."""
    cpu_moe = bool(llm_cfg.get("cpu_moe", True))
    n_cpu_moe = max(0, int(llm_cfg.get("n_cpu_moe", 0) or 0))
    moe_cache_mib = max(0, int(llm_cfg.get("moe_cache_mib", 0) or 0))
    ngl = max(0, min(99, int(llm_cfg.get("ngl", 99) if llm_cfg.get("ngl") is not None else 99)))
    mmproj_offload = bool(llm_cfg.get("mmproj_offload", False))
    kv_offload = bool(llm_cfg.get("kv_offload", True))
    fit_habilitado = bool(llm_cfg.get("fit_habilitado", False))
    fit_target = max(512, int(llm_cfg.get("fit_target", 4096) or 4096))
    # El perfil juego ahorra VRAM con moe_cache_mib=0 y batch 512/128, pero NO
    # puede recortar el contexto: el system prompt de Atenea ronda 5.8k tokens y
    # con -c 8192 una captura de pantalla ya no cabe. llama-server devuelve 400
    # ("request exceeds the available context size") y el orquestador lo
    # convertia en un falso "modelo local no activo". Se usan 16384 en ambos
    # perfiles; en "Ultra Mínima VRAM" el KV cache vive en RAM (--no-kv-offload),
    # asi que subir contexto no consume VRAM.
    ctx_size = max(2048, int(llm_cfg.get("ctx_size", 16384) or 16384))
    batch_size = max(128, int(llm_cfg.get("batch_size", 512) or 512))
    ubatch_size = max(64, int(llm_cfg.get("ubatch_size", 128) or 128))
    flash_attn = "on" if bool(llm_cfg.get("flash_attn", True)) else "off"
    cache_k = str(llm_cfg.get("cache_type_k", "q8_0") or "q8_0")
    cache_v = str(llm_cfg.get("cache_type_v", "q8_0") or "q8_0")
    threads = max(1, int(llm_cfg.get("threads", 8) or 8))
    threads_batch = max(1, int(llm_cfg.get("threads_batch", 16) or 16))
    parallel = max(1, int(llm_cfg.get("parallel", 1) or 1))
    load_mode = str(llm_cfg.get("load_mode", "auto") or "auto").strip()
    thinking_hab = bool(llm_cfg.get("thinking_habilitado", True))
    reasoning_budget = int(llm_cfg.get("reasoning_budget", -1) if llm_cfg.get("reasoning_budget") is not None else -1)
    alias = str(llm_cfg.get("alias", "qwen4-35b-a3b") or "qwen4-35b-a3b")
    image_min_tokens = max(0, int(llm_cfg.get("image_min_tokens", 1024) or 0))
    reasoning_preserve = bool(llm_cfg.get("reasoning_preserve", False))

    args = [
        str(exe),
        "-m", str(model_qwen),
        "--device", "CUDA0",
        "--split-mode", "none",
        "-ngl", str(ngl),
        "--host", "127.0.0.1",
        "--port", "1234",
        "-c", str(ctx_size),
        "--parallel", str(parallel),
        "-b", str(batch_size),
        "-ub", str(ubatch_size),
        "--flash-attn", flash_attn,
        "--threads", str(threads),
        "--threads-batch", str(threads_batch),
        "--alias", alias,
        "--reasoning-format", "deepseek",
        "--reasoning", "on" if thinking_hab else "off",
        "--reasoning-budget", str(reasoning_budget if thinking_hab else 0),
        "--cache-type-k", cache_k,
        "--cache-type-v", cache_v,
        "--jinja",
        "--temp", str(float(llm_cfg.get("temperatura", 0.70))),
        "--top-p", str(float(llm_cfg.get("top_p", 0.80))),
        "--top-k", str(int(llm_cfg.get("top_k", 20))),
        "--min-p", str(float(llm_cfg.get("min_p", 0.0))),
        "--presence-penalty", str(float(llm_cfg.get("presence_penalty", 1.5))),
        "--repeat-penalty", str(float(llm_cfg.get("repeat_penalty", 1.0))),
    ]
    if fit_habilitado:
        args.extend(["--fit", "on", "--fit-target", str(fit_target)])
    else:
        args.extend(["--fit", "off"])
    if not reasoning_preserve:
        args.append("--no-reasoning-preserve")
    if cpu_moe:
        args.append("--cpu-moe")
    elif n_cpu_moe > 0:
        args.extend(["--n-cpu-moe", str(n_cpu_moe)])
    args.extend(["--moe-cache-mib", str(moe_cache_mib)])
    if not kv_offload:
        args.append("--no-kv-offload")
    if load_mode and load_mode != "auto":
        args.extend(["--load-mode", load_mode])
    if mmproj_qwen is not None and mmproj_qwen.exists():
        args.extend(["--mmproj", str(mmproj_qwen)])
        if image_min_tokens > 0:
            args.extend(["--image-min-tokens", str(image_min_tokens)])
        if not mmproj_offload:
            args.append("--no-mmproj-offload")
    return args


def llama_salud_ok() -> bool:
    """True solo cuando el GGUF ya cargó (/health 200), no con el puerto abierto."""
    try:
        with urlopen(Request("http://127.0.0.1:1234/health"), timeout=1.5) as respuesta:
            datos = json.loads(respuesta.read().decode("utf-8", errors="replace"))
            return isinstance(datos, dict) and datos.get("status") == "ok"
    except Exception:
        return False


def _abrir_log_llama_server() -> Any:
    """Abre el log del motor; DEVNULL solo si ni siquiera se puede crear."""
    import subprocess  # nosec B404 - solo para DEVNULL

    try:
        ruta = Path(os.environ.get("LOCALAPPDATA", str(RAIZ))) / "Atenea" / "llama_server.err.log"
        ruta.parent.mkdir(parents=True, exist_ok=True)
        return ruta.open("a", encoding="utf-8", errors="replace")
    except Exception:
        return subprocess.DEVNULL


def asegurar_llama_server(
    dir_config: Path | None = None,
    overrides: dict[str, Any] | None = None,
) -> bool:
    """Asegura el UNICO llama-server, serializado entre API, GUI y vision.

    ``overrides`` permite al gestor de perfiles cambiar la cache MoE y el batch
    sin escribir la configuracion del usuario ni crear carpetas duplicadas.
    """
    with _LockModeloUnico():
        return _asegurar_llama_server_sin_lock(dir_config, overrides)


def _asegurar_llama_server_sin_lock(
    dir_config: Path | None = None,
    overrides: dict[str, Any] | None = None,
) -> bool:
    """Cuerpo de ``asegurar_llama_server``; solo se llama con el mutex tomado."""
    import socket

    # Un solo servidor: se retiran duplicados heredados (8081 o un segundo
    # proceso en 1234) antes de reutilizar o lanzar el modelo principal.
    matar_llama_servers_duplicados()
    if hay_llama_server_en_puerto_unico():
        return True  # otro proceso ya esta cargando el mismo GGUF

    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.3)
    try:
        res = s.connect_ex(("127.0.0.1", PUERTO_MODELO_UNICO))
        if res == 0:
            return True  # Ya está corriendo
    except Exception:
        pass
    finally:
        s.close()

    if sys.platform == "win32":
        log_llama: Any | None = None
        try:
            import subprocess

            log_llama = _abrir_log_llama_server()
            llm_cfg = config_panel.leer_llm(dir_config)
            if overrides is not None:
                llm_cfg.update(overrides)
            elif dir_config is None:
                # Solo despues de iniciar(): las pruebas no cambian de perfil.
                from core import perfiles_qwen

                llm_cfg.update(perfiles_qwen.overrides_activos())
            exe, model_qwen, mmproj_qwen = _resolver_rutas_motor(llm_cfg)

            creationflags = (
                getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
                | getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            )

            # 1. Si existe el binario y el GGUF, lanzar directamente sin intermediarios de consola
            if exe.is_file() and model_qwen.is_file():
                args = construir_args_llama_server(exe, model_qwen, mmproj_qwen, llm_cfg)
                subprocess.Popen(
                    args,
                    cwd=str(exe.parent),
                    stdin=subprocess.DEVNULL,
                    stdout=log_llama,
                    stderr=log_llama,
                    creationflags=creationflags,
                )
                return True

            # 2. Fallback: script de powershell con WindowStyle Hidden para que nunca aparezca ventana CMD
            script = RAIZ / "scripts" / "iniciar_llama_server.ps1"
            if script.exists():
                subprocess.Popen(
                    ["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                    cwd=str(RAIZ),
                    stdin=subprocess.DEVNULL,
                    stdout=log_llama,
                    stderr=log_llama,
                    creationflags=creationflags,
                )
                return True
        except Exception:
            pass
        finally:
            if log_llama is not None and hasattr(log_llama, "close"):
                try:
                    log_llama.close()
                except Exception:
                    pass
    return False


def reiniciar_llama_server(
    dir_config: Path | None = None,
    esperar_segundos: float = 120.0,
    overrides: dict[str, Any] | None = None,
) -> bool:
    """Reinicia llama-server con la configuración actualizada y espera /health ok."""
    detener_llama_server()
    time.sleep(0.6)
    if not asegurar_llama_server(dir_config=dir_config, overrides=overrides):
        return False
    limite = time.monotonic() + max(2.0, float(esperar_segundos))
    while time.monotonic() < limite:
        try:
            req = Request("http://127.0.0.1:1234/health")
            with urlopen(req, timeout=1.5) as resp:  # nosec B310
                datos = json.loads(resp.read().decode("utf-8", errors="replace"))
                if isinstance(datos, dict) and datos.get("status") == "ok":
                    return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


def asegurar_modelo_para_uso(esperar_segundos: float = 60.0) -> bool:
    """Levanta el UNICO llama-server si el modelo no está respondiendo.

    Se llama justo antes de una inferencia. Si el puerto ya está ocupado por el
    motor cargando, ``asegurar_llama_server`` lo reutiliza y aquí solo se espera
    a que ``/health`` pase a ``ok``: nunca se lanza un segundo GGUF.
    """
    if llama_salud_ok():
        return True
    try:
        if not asegurar_llama_server():
            return False
    except Exception:
        _log.warning("No se pudo asegurar el modelo local antes de responder", exc_info=True)
        return False
    limite = time.monotonic() + max(2.0, float(esperar_segundos))
    while time.monotonic() < limite:
        if llama_salud_ok():
            return True
        time.sleep(0.5)
    return False


def resolver_dispositivo_audio(nombre: str, es_entrada: bool = True) -> int | None:
    """Resuelve el índice numérico de PortAudio/sounddevice para un nombre de dispositivo."""
    if not nombre or not str(nombre).strip():
        return None
    try:
        import sounddevice as sd

        devices = sd.query_devices()
        busqueda = str(nombre).strip().lower()
        hostapis = {i: h["name"] for i, h in enumerate(sd.query_hostapis())}
        candidatos = []
        for idx, d in enumerate(devices):
            ch = d.get("max_input_channels" if es_entrada else "max_output_channels", 0)
            if ch <= 0:
                continue
            n = (d.get("name") or "").strip().lower()
            if busqueda in n or n in busqueda:
                api_name = hostapis.get(d["hostapi"], "").lower()
                # Priorizar DirectSound o MME para evitar errores de sample rate exclusivo en Windows
                prio = 1 if "directsound" in api_name else (2 if "mme" in api_name else 3)
                candidatos.append((prio, idx, d["name"]))
        if candidatos:
            candidatos.sort(key=lambda x: x[0])
            return candidatos[0][1]
    except Exception:
        pass
    return None


def obtener_dispositivos_audio() -> dict[str, Any]:
    """Devuelve listas limpias y sin duplicados de dispositivos de audio de entrada y salida."""
    try:
        import sounddevice as sd

        devices = sd.query_devices()
        def_in, def_out = sd.default.device
        hostapis = {i: h["name"] for i, h in enumerate(sd.query_hostapis())}

        def prio_h(h_id: int) -> int:
            h_name = hostapis.get(h_id, "").lower()
            if "directsound" in h_name:
                return 1
            if "mme" in h_name:
                return 2
            if "wasapi" in h_name:
                return 3
            return 4

        indices_ordenados = sorted(range(len(devices)), key=lambda i: prio_h(devices[i]["hostapi"]))

        entradas: list[dict[str, Any]] = []
        salidas: list[dict[str, Any]] = []
        vistos_in: set[str] = set()
        vistos_out: set[str] = set()

        for idx in indices_ordenados:
            d = devices[idx]
            name = (d.get("name") or "").strip()
            in_ch = d.get("max_input_channels", 0)
            out_ch = d.get("max_output_channels", 0)

            if name.lower() in (
                "primary sound driver",
                "primary sound capture driver",
                "microsoft sound mapper - input",
                "microsoft sound mapper - output",
            ):
                continue

            clave = name.lower()
            if in_ch > 0 and clave not in vistos_in:
                vistos_in.add(clave)
                entradas.append({
                    "id": name,
                    "nombre": name,
                    "indice": idx,
                    "canales": in_ch,
                    "predeterminado": (idx == def_in),
                })

            if out_ch > 0 and clave not in vistos_out:
                vistos_out.add(clave)
                salidas.append({
                    "id": name,
                    "nombre": name,
                    "indice": idx,
                    "canales": out_ch,
                    "predeterminado": (idx == def_out),
                })

        return {"ok": True, "entradas": entradas, "salidas": salidas}
    except Exception as exc:
        return {"ok": False, "error": str(exc), "entradas": [], "salidas": []}


HOST = "127.0.0.1"
PUERTO = 8765
ICONO = RAIZ / "app" / "assets" / "icon-atenea.ico"
APP_USER_MODEL_ID = "Atenea.App.1"


def _set_app_user_model_id() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass


_MUTEX_HANDLE = None


def _adquirir_mutex_instancia() -> bool:
    """Evita múltiples instancias de Atenea desktop en Windows."""
    global _MUTEX_HANDLE
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        from ctypes import wintypes

        name = "Local\\AteneaDesktopSingleInstance"
        kernel32 = ctypes.windll.kernel32
        CreateMutexW = kernel32.CreateMutexW
        CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        CreateMutexW.restype = wintypes.HANDLE
        handle = CreateMutexW(None, False, name)
        ERROR_ALREADY_EXISTS = 183
        last = kernel32.GetLastError()
        if handle and last == ERROR_ALREADY_EXISTS:
            try:
                kernel32.CloseHandle(handle)
            except Exception:
                pass
            return False
        _MUTEX_HANDLE = handle
        return True
    except Exception:
        return True


def _set_window_aumid(hwnd: int) -> None:
    if sys.platform != "win32" or not hwnd:
        return
    try:

        from win32com.propsys import propsys, pscon  # type: ignore

        store = propsys.SHGetPropertyStoreForWindow(hwnd, propsys.IID_IPropertyStore)
        store.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(APP_USER_MODEL_ID))
        store.Commit()
    except Exception:
        # Fallback: no pywin32/propsys available; taskbar icon still usually comes from window icon.
        pass


def _aplicar_icono_ventana_win(titulo: str) -> None:
    if sys.platform != "win32" or not ICONO.exists():
        return
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        WM_SETICON = 0x0080
        ICON_SMALL = 0
        ICON_BIG = 1
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010

        hwnd = 0
        for _ in range(60):
            hwnd = user32.FindWindowW(None, titulo)
            if hwnd:
                break
            time.sleep(0.25)
        if not hwnd:
            return
        for size, kind in ((256, ICON_BIG), (48, ICON_SMALL)):
            hicon = user32.LoadImageW(None, str(ICONO), IMAGE_ICON, size, size, LR_LOADFROMFILE)
            if hicon:
                user32.SendMessageW(wintypes.HWND(hwnd), WM_SETICON, kind, hicon)
        _set_window_aumid(hwnd)
    except Exception:
        pass


def _puerto_libre(host: str, puerto: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex((host, puerto)) != 0


def _esperar_api(host: str, puerto: int, timeout: float = 20.0) -> bool:
    limite = time.time() + timeout
    while time.time() < limite:
        try:
            with socket.create_connection((host, puerto), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


class ServidorLocal:
    def __init__(self) -> None:
        self.servidor: uvicorn.Server | None = None
        self.hilo: threading.Thread | None = None
        self.error: str = ""
        self.app = None

    def iniciar(self, token: str) -> bool:
        if not _puerto_libre(HOST, PUERTO):
            # Ya hay algo en el puerto; asumimos API activa si responde.
            return _esperar_api(HOST, PUERTO, timeout=3.0)

        app = crear_app(token=token)
        self.app = app
        config = uvicorn.Config(app, host=HOST, port=PUERTO, log_level="info", access_log=True)
        self.servidor = uvicorn.Server(config)
        self.servidor.install_signal_handlers = lambda: None  # type: ignore[method-assign]
        app.state.servidor = self.servidor

        def correr() -> None:
            try:
                self.servidor.run()
            except Exception as exc:  # pragma: no cover
                self.error = str(exc)

        self.hilo = threading.Thread(target=correr, name="atenea-api", daemon=True)
        self.hilo.start()
        return _esperar_api(HOST, PUERTO)

    def detener(self) -> None:
        srv = self.servidor
        if srv is not None:
            srv.should_exit = True
        hilo = self.hilo
        if hilo is not None and hilo.is_alive():
            hilo.join(timeout=3.0)


def _cargar_icono_tray():
    try:
        from PIL import Image

        if ICONO.exists():
            return Image.open(ICONO).convert("RGBA")
    except Exception:
        pass
    try:
        alt_icono = RAIZ / "app" / "assets" / "icon.ico"
        if alt_icono.exists():
            return Image.open(alt_icono).convert("RGBA")
    except Exception:
        pass
    try:
        from PIL import Image, ImageDraw

        img = Image.new("RGBA", (64, 64), (13, 11, 20, 255))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([6, 6, 58, 58], radius=16, fill=(23, 19, 35, 255), outline=(139, 92, 246, 255), width=3)
        d.polygon([(32, 14), (45, 50), (40, 50), (37, 43), (27, 43), (24, 50), (19, 50)], fill=(243, 238, 255, 255))
        return img
    except Exception:
        return None


def _api_post_local(ruta: str, token: str) -> dict:
    req = Request(
        f"http://{HOST}:{PUERTO}{ruta}",
        data=b"",
        headers={"X-Atenea-Token": token},
        method="POST",
    )
    try:
        with urlopen(req, timeout=4) as resp:  # nosec B310 - loopback local
            body = resp.read().decode("utf-8", errors="replace")
            dato = json.loads(body)
            return dato if isinstance(dato, dict) else {"ok": True}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _configurar_logging() -> Path:
    import logging
    from logging.handlers import RotatingFileHandler
    log_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Atenea"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "atenea-debug.log"
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    fh = RotatingFileHandler(log_path, maxBytes=2_000_000, backupCount=2, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stderr)
    sh.setFormatter(fmt)
    if not any(isinstance(h, RotatingFileHandler) and getattr(h, "baseFilename", "") == str(log_path) for h in root.handlers):
        root.addHandler(fh)
    if not any(isinstance(h, logging.StreamHandler) and not isinstance(h, RotatingFileHandler) for h in root.handlers):
        root.addHandler(sh)
    return log_path


def main() -> int:
    log_path = _configurar_logging()
    print(f"[Atenea] Log: {log_path}", flush=True)
    try:
        from app.native_ui import VentanaAtenea
    except Exception as exc:
        print(f"No pude cargar la ventana nativa: {exc}", file=sys.stderr)
        return 1

    _set_app_user_model_id()
    print(f"[Atenea] Iniciando en http://{HOST}:{PUERTO} ...", flush=True)
    token = (
        os.environ.get("ATENEA_TOKEN", "").strip()
        or config_panel.leer_token_local()
        or config_panel.crear_token_local()
    )

    # Single-instance fuerte (Windows mutex). Si ya existe, pide mostrar ventana y sale.
    if not _adquirir_mutex_instancia():
        print("Atenea ya está en ejecución. Mostrando la ventana existente...", file=sys.stderr, flush=True)
        try:
            if _esperar_api(HOST, PUERTO, timeout=3.0):
                _api_post_local("/app/mostrar", token)
        except Exception:
            pass
        return 0

    # Fallback por si el mutex no está disponible: API activa => si ya tiene GUI, mostrarla y salir.
    if not _puerto_libre(HOST, PUERTO) and _esperar_api(HOST, PUERTO, timeout=2.0):
        try:
            r = _api_post_local("/app/mostrar", token)
            if isinstance(r, dict) and r.get("ok"):
                print("Atenea ya está en ejecución (puerto 8765 ocupado). Mostrando ventana existente...", file=sys.stderr, flush=True)
                return 0
        except Exception:
            pass

    srv = ServidorLocal()
    if not srv.iniciar(token):
        print("No se pudo iniciar la API local de Atenea.", file=sys.stderr, flush=True)
        if srv.error:
            print(srv.error, file=sys.stderr, flush=True)
        return 1
    print(f"[Atenea] API lista en http://{HOST}:{PUERTO}", flush=True)

    # Marca de sesión viva: si el proceso muere sin pasar por salir_app(), el
    # próximo arranque podrá avisar. No toca ningún aviso ya detectado por el API.
    try:
        from core import cierre_estado

        cierre_estado.marcar_inicio(os.getpid())
    except Exception:
        pass

    # Solo el modelo de texto se asegura aquí. La voz (Whisper + XTTS) la
    # precarga la API, que es el único proceso que transcribe y sintetiza; la
    # GUI no atiende peticiones de voz y cargar una segunda copia solo duplicaba
    # ~3,8 GB de RAM y presión de VRAM sin mejorar calidad ni latencia.
    def _asegurar_modelo_al_arrancar() -> None:
        try:
            asegurar_llama_server()
        except Exception:
            pass

    threading.Thread(target=_asegurar_modelo_al_arrancar, daemon=True, name="atenea-modelo-warmup").start()

    # Iniciar automáticamente el overlay en el escritorio una vez que el modelo esté cargado
    try:
        voz_cfg = config_panel.leer_voz()
        if bool(voz_cfg.get("overlay_habilitado", True)):
            def _abrir_overlay_cuando_listo() -> None:
                # Espera al /health real: con el puerto abierto todavía se está
                # cargando el GGUF y cualquier voz obtendría un HTTP 503.
                for _ in range(180):
                    if llama_salud_ok():
                        break
                    time.sleep(0.5)
                time.sleep(0.6)
                _api_post_local("/voz/overlay/abrir", token)

            threading.Thread(
                target=_abrir_overlay_cuando_listo,
                daemon=True,
                name="atenea-auto-overlay",
            ).start()
    except Exception:
        pass

    cerrando = {"valor": False}
    tray_icon = {"icon": None}
    ventana: Any = None

    def detener_audio_global() -> None:
        try:
            from app.voz.tts_local import detener_audio

            detener_audio()
        except Exception:
            pass

    def mostrar_ventana() -> None:
        try:
            if ventana is not None:
                ventana.mostrar()
        except Exception:
            pass

    def ocultar_ventana() -> None:
        detener_audio_global()
        try:
            if ventana is not None:
                ventana.ocultar()
        except Exception:
            pass

    def salir_app(liberar_memoria: bool = False) -> None:
        if cerrando["valor"]:
            return
        cerrando["valor"] = True

        # Antes de ocultar o lanzar hilos: `os._exit(0)` más abajo no ejecuta
        # atexit, así que la marca de cierre limpio debe escribirse ya.
        try:
            from core import cierre_estado

            cierre_estado.marcar_limpio("salir_app")
        except Exception:
            pass

        # 1. Ocultar inmediatamente la ventana nativa (feedback instantáneo al usuario)
        ocultar_ventana()

        # 2. Detener icono del tray inmediatamente
        icon = tray_icon.get("icon")
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                pass

        # 3. Limpieza y apagado en hilo dedicado para evitar congelar el bucle de la GUI.
        # Por defecto mantiene llama-server en RAM para que Atenea abra instantáneamente (1s).
        # Solo se apaga llama-server si se solicitó explícitamente liberar_memoria=True.
        def _limpieza_y_apagado() -> None:
            try:
                _api_post_local("/servidor/salir", token)
            except Exception:
                pass
            matar_procesos_overlay()
            matar_procesos_servidor()
            if liberar_memoria:
                detener_llama_server()
            try:
                srv.detener()
            except Exception:
                pass
            os._exit(0)

        threading.Thread(target=_limpieza_y_apagado, daemon=True, name="atenea-salir-clean").start()
        # Fallback de seguridad: da tiempo real a detener_llama_server() si se pidió liberar memoria
        threading.Timer(3.5 if liberar_memoria else 0.6, lambda: os._exit(0)).start()

    def _ruta_atenea_desktop_exe() -> Path | None:
        for cand in (
            RAIZ / "atenea-desktop" / "src-tauri" / "target" / "release" / "atenea-desktop.exe",
            RAIZ / "atenea-desktop" / "src-tauri" / "target" / "debug" / "atenea-desktop.exe",
        ):
            if cand.is_file():
                return cand
        return None

    usar_qt = ("--qt" in sys.argv) or (os.environ.get("ATENEA_USE_QT", "").strip() == "1")
    exe_tauri = None if usar_qt else _ruta_atenea_desktop_exe()

    if exe_tauri is not None:
        env_tauri = dict(os.environ)
        env_tauri["ATENEA_API_URL"] = f"http://{HOST}:{PUERTO}"
        env_tauri["ATENEA_TOKEN"] = str(token or "")
        proc_tauri = _subprocess.Popen(
            [str(exe_tauri)],
            stdin=_subprocess.PIPE,
            env=env_tauri,
            cwd=str(RAIZ),
        )

        def _mostrar_tauri() -> None:
            try:
                if proc_tauri.stdin and proc_tauri.poll() is None:
                    proc_tauri.stdin.write(b"SHOW\n")
                    proc_tauri.stdin.flush()
            except Exception:
                pass

        try:
            app_obj = getattr(srv, "app", None)
            if app_obj is not None and hasattr(app_obj, "state"):
                app_obj.state.mostrar_ventana = _mostrar_tauri
        except Exception:
            pass

        atexit.register(matar_procesos_overlay)
        atexit.register(matar_procesos_servidor)
        exit_code = proc_tauri.wait()
        liberar_mem = exit_code == 42
        cerrando["valor"] = True
        try:
            from core import cierre_estado

            cierre_estado.marcar_limpio("tauri_exit")
        except Exception:
            pass
        try:
            _api_post_local("/servidor/salir", token)
        except Exception:
            pass
        matar_procesos_overlay()
        matar_procesos_servidor()
        if liberar_mem:
            detener_llama_server()
        srv.detener()
        try:
            if _MUTEX_HANDLE is not None and sys.platform == "win32":
                import ctypes
                ctypes.windll.kernel32.ReleaseMutex(_MUTEX_HANDLE)
                ctypes.windll.kernel32.CloseHandle(_MUTEX_HANDLE)
        except Exception:
            pass
        return 0

    def al_cerrar() -> None:
        if cerrando["valor"]:
            return
        try:
            from core.config_panel import leer_sistema
            cfg_sis = leer_sistema(RAIZ / "config")
            debe_minimizar = bool(cfg_sis.get("minimizar_al_cerrar", True))
        except Exception:
            debe_minimizar = True

        if debe_minimizar:
            ocultar_ventana()  # Se oculta y sigue en la bandeja
            return
        salir_app(liberar_memoria=False)

    try:
        ventana = VentanaAtenea(
            token,
            al_salir=lambda: salir_app(liberar_memoria=False),
            al_cerrar=al_cerrar,
        )
    except Exception as exc:
        print(f"No pude abrir la ventana nativa: {exc}", file=sys.stderr)
        return 1
    threading.Thread(
        target=_aplicar_icono_ventana_win, args=("Atenea",), daemon=True
    ).start()

    try:
        # Permite que la API local pida mostrar la ventana (single-instance).
        app = getattr(srv, "app", None)
        if app is not None and hasattr(app, "state"):
            app.state.mostrar_ventana = mostrar_ventana
    except Exception:
        pass

    def iniciar_tray() -> None:
        try:
            import pystray
            from pystray import Menu
            from pystray import MenuItem as Item
        except Exception:
            return
        image = _cargar_icono_tray()
        if image is None:
            return

        def _abrir(_icon=None, _item=None):
            mostrar_ventana()

        def _overlay(_icon=None, _item=None):
            _api_post_local("/voz/overlay/abrir", token)

        def _avatar_escritorio(_icon=None, _item=None):
            _api_post_local("/voz/overlay/desktop/toggle", token)

        def _salir(_icon=None, _item=None):
            salir_app(liberar_memoria=False)

        def _salir_total(_icon=None, _item=None):
            salir_app(liberar_memoria=True)

        menu = Menu(
            Item("Abrir Atenea", _abrir, default=True),
            Item("Abrir overlay/dock", _overlay),
            Item("Avatar paseando por el escritorio", _avatar_escritorio),
            Item("Salir", _salir),
            Item("Salir y liberar memoria", _salir_total),
        )
        icon = pystray.Icon("Atenea", image, "Atenea", menu)
        tray_icon["icon"] = icon
        try:
            icon.run_detached()
        except Exception:
            try:
                threading.Thread(target=icon.run, daemon=True).start()
            except Exception:
                tray_icon["icon"] = None

    iniciar_tray()
    atexit.register(matar_procesos_overlay)
    atexit.register(matar_procesos_servidor)
    ventana.mainloop()
    cerrando["valor"] = True
    try:
        from core import cierre_estado

        cierre_estado.marcar_limpio("mainloop")
    except Exception:
        pass
    try:
        _api_post_local("/servidor/salir", token)
    except Exception:
        pass
    matar_procesos_overlay()
    matar_procesos_servidor()
    icon = tray_icon.get("icon")
    if icon is not None:
        try:
            icon.stop()
        except Exception:
            pass
    srv.detener()
    try:
        if _MUTEX_HANDLE is not None and sys.platform == "win32":
            import ctypes
            ctypes.windll.kernel32.ReleaseMutex(_MUTEX_HANDLE)
            ctypes.windll.kernel32.CloseHandle(_MUTEX_HANDLE)
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
