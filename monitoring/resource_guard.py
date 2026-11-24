"""Resource Guard basico (seccion 14 del Documento Maestro V5.0).

Mide CPU, RAM, GPU y VRAM. La GPU se lee con NVML (pynvml) y, si no esta
disponible, con ``nvidia-smi`` como respaldo. El modo gaming solo cambia
banderas en 0.1: no mata procesos ni toca nada del usuario (prohibido en 5.2).
"""
from __future__ import annotations

import subprocess  # nosec B404
import threading
import tomllib
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import psutil

try:  # pynvml es opcional: sin GPU o sin el paquete se devuelve None.
    import pynvml
except ImportError:  # pragma: no cover - depende del equipo
    pynvml = None  # type: ignore[assignment]


@dataclass(slots=True)
class Muestra:
    cpu_percent: float
    ram_percent: float
    gpu_percent: float | None
    vram_percent: float | None
    modo_gaming: bool
    entrenamiento_pausado: bool
    timestamp: str
    procesos_detectados: tuple[str, ...] = ()
    umbral_alto: bool = False


def _leer_gpu_nvml() -> tuple[float | None, float | None]:
    if pynvml is None:
        return None, None
    try:
        pynvml.nvmlInit()
        try:
            handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            uso = float(pynvml.nvmlDeviceGetUtilizationRates(handle).gpu)
            memoria = pynvml.nvmlDeviceGetMemoryInfo(handle)
            total = float(memoria.total)
            vram = (float(memoria.used) / total * 100) if total > 0 else None
        finally:
            pynvml.nvmlShutdown()
    except Exception:  # noqa: BLE001 - NVML lanza errores propios y no hay GPU
        return None, None
    return round(uso, 1), round(vram, 1) if vram is not None else None


def _leer_gpu_smi() -> tuple[float | None, float | None]:
    comando = [
        "nvidia-smi",
        "--query-gpu=utilization.gpu,memory.used,memory.total",
        "--format=csv,noheader,nounits",
    ]
    try:
        salida = subprocess.run(  # nosec B603 B607
            comando,
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None, None
    if salida.returncode != 0:
        return None, None
    lineas = salida.stdout.strip().splitlines()
    if not lineas:
        return None, None
    partes = [parte.strip() for parte in lineas[0].split(",")]
    if len(partes) < 3:
        return None, None
    try:
        uso = float(partes[0])
        usado = float(partes[1])
        total = float(partes[2])
    except ValueError:
        return None, None
    return round(uso, 1), round(usado / total * 100, 1) if total > 0 else None


def leer_gpu() -> tuple[float | None, float | None]:
    """Devuelve (uso_gpu, uso_vram) en porcentaje, o (None, None) sin GPU."""
    uso, vram = _leer_gpu_nvml()
    if uso is not None or vram is not None:
        return uso, vram
    return _leer_gpu_smi()


RUTA_CONFIG = Path(__file__).resolve().parents[1] / "config"


@dataclass(slots=True, frozen=True)
class ConfigGaming:
    """Deteccion de juego/stream segun la seccion 14 del Documento Maestro."""

    procesos: frozenset[str] = frozenset()
    umbral_gpu: float | None = None
    umbral_vram: float | None = None
    deteccion_automatica: bool = False


def cargar_config_gaming(ruta: Path | None = None) -> ConfigGaming:
    """Lee ``[gaming]`` de settings.toml sin tocar la configuracion de seguridad."""
    archivo = ruta or (RUTA_CONFIG / "settings.toml")
    if not archivo.exists():
        return ConfigGaming()
    with archivo.open("rb") as fh:
        datos = tomllib.load(fh)
    seccion = datos.get("gaming", {})
    if not isinstance(seccion, dict):
        raise TypeError("gaming debe ser una tabla")

    activo = seccion.get("deteccion_automatica", False)
    if type(activo) is not bool:
        raise TypeError("gaming.deteccion_automatica debe ser booleano")

    crudos = seccion.get("procesos", [])
    if not isinstance(crudos, list) or any(
        not isinstance(p, str) or not p.strip() for p in crudos
    ):
        raise ValueError("gaming.procesos debe ser una lista de nombres no vacios")
    procesos = frozenset(str(p).strip().lower() for p in crudos)

    umbrales: list[float | None] = []
    for clave in ("umbral_gpu", "umbral_vram"):
        valor = seccion.get(clave)
        if valor is not None and (
            type(valor) not in {int, float} or not 0 <= float(valor) <= 100
        ):
            raise ValueError(f"gaming.{clave} debe estar entre 0 y 100")
        umbrales.append(float(valor) if valor is not None else None)

    return ConfigGaming(
        procesos=procesos,
        umbral_gpu=umbrales[0],
        umbral_vram=umbrales[1],
        deteccion_automatica=activo,
    )


def procesos_activos(nombres: frozenset[str]) -> tuple[str, ...]:
    """Nombres de proceso en ejecucion que estan en la lista, en minusculas.

    Solo consulta ``psutil.process_iter``: no senales, no termina procesos.
    """
    if not nombres:
        return ()
    encontrados: set[str] = set()
    try:
        for proceso in psutil.process_iter(["name"]):
            try:
                nombre = (proceso.info.get("name") or "").strip().lower()
            except (psutil.Error, OSError, KeyError):
                continue
            if nombre in nombres:
                encontrados.add(nombre)
    except (psutil.Error, OSError):
        return ()
    return tuple(sorted(encontrados))


class ResourceGuard:
    """Muestreo de recursos y banderas de modo gaming/entrenamiento."""

    def __init__(
        self,
        intervalo: float = 0.0,
        config: ConfigGaming | None = None,
    ) -> None:
        self.intervalo = max(0.0, float(intervalo))
        self.config = config or ConfigGaming()
        self._modo_gaming = False
        self._entrenamiento_pausado = False
        self._override_modo: bool | None = None
        self._override_pausa: bool | None = None
        # Primera medida de psutil: la siguiente ya es representativa.
        psutil.cpu_percent(interval=None)

    @classmethod
    def desde_config(
        cls,
        intervalo: float = 0.0,
        ruta_config: Path | None = None,
    ) -> ResourceGuard:
        """Crea el guard con la configuracion de gaming de settings.toml."""
        return cls(intervalo=intervalo, config=cargar_config_gaming(ruta_config))

    @property
    def modo_gaming(self) -> bool:
        return self._modo_gaming

    @property
    def entrenamiento_pausado(self) -> bool:
        return self._entrenamiento_pausado

    def activar_modo_gaming(self, activo: bool = True) -> bool:
        """Fuerza el modo a mano; la deteccion automatica no lo contradice."""
        self._override_modo = bool(activo)
        self._modo_gaming = bool(activo)
        self._entrenamiento_pausado = bool(activo)
        return self._modo_gaming

    def pausar_entrenamiento(self, pausado: bool = True) -> bool:
        """Fuerza la pausa a mano; util para medir con y sin Atenea."""
        self._override_pausa = bool(pausado)
        self._entrenamiento_pausado = bool(pausado)
        return self._entrenamiento_pausado

    def muestrear(self) -> Muestra:
        cpu = round(float(psutil.cpu_percent(interval=self.intervalo)), 1)
        ram = round(float(psutil.virtual_memory().percent), 1)
        gpu, vram = leer_gpu()

        detectados: tuple[str, ...] = ()
        umbral_alto = False
        if self.config.deteccion_automatica:
            detectados = procesos_activos(self.config.procesos)
            if self.config.umbral_gpu is not None and gpu is not None:
                umbral_alto |= gpu >= self.config.umbral_gpu
            if self.config.umbral_vram is not None and vram is not None:
                umbral_alto |= vram >= self.config.umbral_vram
            detectado = bool(detectados) or umbral_alto
            if self._override_modo is None:
                self._modo_gaming = detectado
                self._entrenamiento_pausado = detectado

        return Muestra(
            cpu_percent=cpu,
            ram_percent=ram,
            gpu_percent=gpu,
            vram_percent=vram,
            modo_gaming=self._modo_gaming,
            entrenamiento_pausado=self._entrenamiento_pausado,
            timestamp=datetime.now(UTC).isoformat(),
            procesos_detectados=detectados,
            umbral_alto=umbral_alto,
        )


class DetectorGaming:
    """Bandera de juego/stream para pausar la voz sin bloquear el chat.

    ``muestrear()`` tarda centenares de milisegundos la primera vez que enumera
    procesos en Windows, asi que no se puede llamar dentro de un turno de
    conversacion. Este detector muestrea en un hilo daemon cada ``intervalo``
    segundos; el chat solo lee un booleano en memoria (D25).

    Solo lee telemetria, igual que ``ResourceGuard``: no termina procesos, no
    baja prioridades y no toca ajustes del juego (seccion 5.2 y D12). Si la
    telemetria falla, la bandera pasa a ``True``: ante la duda se usan las
    plantillas propias y no se despierta al modelo (R5).
    """

    def __init__(
        self,
        guard: ResourceGuard | None = None,
        *,
        intervalo: float = 3.0,
        al_entrar: Callable[[], None] | None = None,
        al_salir: Callable[[], None] | None = None,
    ) -> None:
        self._guard = guard or ResourceGuard.desde_config()
        self.intervalo = max(0.5, float(intervalo))
        self._activo = False
        self._al_entrar = al_entrar
        self._al_salir = al_salir
        self._parada = threading.Event()
        self._hilo: threading.Thread | None = None

    def actualizar(self) -> None:
        """Toma una muestra, actualiza la bandera y avisa de los cambios.

        Los callbacks solo se disparan en transiciones: expulsar un modelo de
        VRAM cada 3 segundos sería peor que no hacerlo. Son best-effort: un
        fallo del servidor local nunca puede tumbar la conversación.
        """
        try:
            activo = bool(self._guard.muestrear().modo_gaming)
        except Exception:  # noqa: BLE001 - NVML/psutil pueden fallar en cualquier momento
            activo = True
        if activo == self._activo:
            return
        self._activo = activo
        callback = self._al_entrar if activo else self._al_salir
        if callback is None:
            return
        # La gestion del modelo es best-effort: un fallo del servidor local no
        # puede tumbar la conversacion ni el hilo de telemetria.
        with suppress(Exception):
            callback()

    def _ciclo(self) -> None:
        # Quien crea el detector toma la primera muestra antes de iniciar el
        # hilo: asi el primer mensaje de chat ya ve el estado real del juego.
        while not self._parada.wait(self.intervalo):
            self.actualizar()

    def iniciar(self) -> None:
        """Arranca el muestreo en segundo plano. Es idempotente."""
        if self._hilo is None:
            self._hilo = threading.Thread(
                target=self._ciclo, name="atenea-gaming-voz", daemon=True
            )
            self._hilo.start()

    def detener(self) -> None:
        """Pide al hilo que pare tras la muestra actual."""
        self._parada.set()

    def __call__(self) -> bool:
        return self._activo
