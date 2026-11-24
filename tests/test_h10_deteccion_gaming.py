"""H10: deteccion de juego/stream sin tocar procesos del usuario (seccion 14)."""
from types import SimpleNamespace

import pytest

from monitoring import resource_guard
from monitoring.resource_guard import ConfigGaming, DetectorGaming, ResourceGuard

pytestmark = pytest.mark.h10


@pytest.fixture(autouse=True)
def _sin_gpu(monkeypatch):
    """Las pruebas no dependen de la GPU real del equipo."""
    monkeypatch.setattr(resource_guard, "leer_gpu", lambda: (None, None))


def test_detecta_proceso_y_pausa_el_entrenamiento(monkeypatch):
    monkeypatch.setattr(
        resource_guard,
        "procesos_activos",
        lambda nombres: ("valorant.exe",),
    )
    guard = ResourceGuard(
        config=ConfigGaming(
            procesos=frozenset({"valorant.exe"}),
            deteccion_automatica=True,
        )
    )

    muestra = guard.muestrear()

    assert muestra.procesos_detectados == ("valorant.exe",)
    assert muestra.modo_gaming is True
    assert muestra.entrenamiento_pausado is True


def test_detecta_umbral_de_gpu(monkeypatch):
    monkeypatch.setattr(resource_guard, "leer_gpu", lambda: (92.0, 40.0))
    guard = ResourceGuard(
        config=ConfigGaming(umbral_gpu=85.0, deteccion_automatica=True)
    )

    muestra = guard.muestrear()

    assert muestra.umbral_alto is True
    assert muestra.modo_gaming is True
    assert muestra.entrenamiento_pausado is True
    assert muestra.procesos_detectados == ()


def test_detecta_umbral_de_vram(monkeypatch):
    monkeypatch.setattr(resource_guard, "leer_gpu", lambda: (30.0, 95.0))
    guard = ResourceGuard(
        config=ConfigGaming(umbral_vram=90.0, deteccion_automatica=True)
    )

    assert guard.muestrear().modo_gaming is True


def test_sin_proceso_ni_umbral_no_entra_en_gaming(monkeypatch):
    # El equipo puede tener el juego abierto: la prueba no debe depender de ello.
    monkeypatch.setattr(resource_guard, "procesos_activos", lambda nombres: ())
    guard = ResourceGuard(
        config=ConfigGaming(
            procesos=frozenset({"valorant.exe"}),
            umbral_gpu=85.0,
            deteccion_automatica=True,
        )
    )

    muestra = guard.muestrear()

    assert muestra.modo_gaming is False
    assert muestra.entrenamiento_pausado is False
    assert muestra.umbral_alto is False


def test_el_override_manual_gana_a_la_deteccion(monkeypatch):
    monkeypatch.setattr(
        resource_guard,
        "procesos_activos",
        lambda nombres: ("valorant.exe",),
    )
    guard = ResourceGuard(
        config=ConfigGaming(
            procesos=frozenset({"valorant.exe"}),
            deteccion_automatica=True,
        )
    )

    assert guard.activar_modo_gaming(False) is False
    assert guard.muestrear().modo_gaming is False

    guard.activar_modo_gaming(True)
    assert guard.muestrear().entrenamiento_pausado is True

    # La pausa se puede medir por separado, con el modo gaming todavia activo.
    guard.pausar_entrenamiento(False)
    assert guard.muestrear().entrenamiento_pausado is False


def test_la_deteccion_desactivada_no_cambia_nada(monkeypatch):
    monkeypatch.setattr(
        resource_guard,
        "procesos_activos",
        lambda nombres: ("valorant.exe",),
    )
    guard = ResourceGuard(
        config=ConfigGaming(
            procesos=frozenset({"valorant.exe"}),
            deteccion_automatica=False,
        )
    )

    muestra = guard.muestrear()

    assert muestra.procesos_detectados == ()
    assert muestra.modo_gaming is False


def test_procesos_activos_solo_lee_nombres(monkeypatch):
    class ProcesoFalso:
        def __init__(self, nombre: str) -> None:
            self.info = {"name": nombre}

        def kill(self) -> None:
            raise AssertionError("el guard no debe terminar procesos")

    monkeypatch.setattr(
        resource_guard.psutil,
        "process_iter",
        lambda attrs: iter(
            [
                ProcesoFalso("System"),
                ProcesoFalso("VALORANT-Win64-Shipping.exe"),
            ]
        ),
    )

    assert resource_guard.procesos_activos(
        frozenset({"valorant-win64-shipping.exe"})
    ) == ("valorant-win64-shipping.exe",)


def test_carga_la_configuracion_de_gaming(tmp_path):
    archivo = tmp_path / "settings.toml"
    archivo.write_text(
        "[gaming]\n"
        "deteccion_automatica = true\n"
        'procesos = ["valorant.exe", "obs64.exe"]\n'
        "umbral_gpu = 80.0\n"
        "umbral_vram = 90\n",
        encoding="utf-8",
    )

    config = resource_guard.cargar_config_gaming(archivo)

    assert config.deteccion_automatica is True
    assert config.procesos == frozenset({"valorant.exe", "obs64.exe"})
    assert config.umbral_gpu == 80.0
    assert config.umbral_vram == 90.0


@pytest.mark.parametrize(
    "contenido",
    [
        "[gaming]\ndeteccion_automatica = 'si'\n",
        "[gaming]\nprocesos = 'valorant.exe'\n",
        "[gaming]\numbral_gpu = 150\n",
    ],
)
def test_rechaza_configuracion_invalida(tmp_path, contenido):
    archivo = tmp_path / "settings.toml"
    archivo.write_text(contenido, encoding="utf-8")

    with pytest.raises((TypeError, ValueError)):
        resource_guard.cargar_config_gaming(archivo)


class GuardFalso:
    def __init__(self, *estados: bool) -> None:
        self.estados = iter(estados)
        self.llamadas = 0

    def muestrear(self):
        self.llamadas += 1
        return SimpleNamespace(modo_gaming=next(self.estados, False))


def test_detector_gaming_publica_la_bandera_sin_muestrear_en_el_chat():
    guard = GuardFalso(True, False)
    detector = DetectorGaming(guard, intervalo=0.5)

    assert detector() is False  # lectura del chat: cero llamadas al guard
    assert guard.llamadas == 0

    detector.actualizar()
    assert detector() is True
    assert guard.llamadas == 1

    detector.actualizar()
    assert detector() is False


def test_detector_gaming_falla_cerrado():
    class GuardRoto:
        def muestrear(self):
            raise RuntimeError("nvml caido")

    detector = DetectorGaming(GuardRoto(), intervalo=0.5)

    detector.actualizar()

    assert detector() is True  # R5: si no se puede medir, se calla la voz


def test_detector_gaming_dispara_callbacks_solo_en_transiciones():
    entradas: list[str] = []
    salidas: list[str] = []
    guard = GuardFalso(True, True, False, False, True)
    detector = DetectorGaming(
        guard,
        intervalo=0.5,
        al_entrar=lambda: entradas.append("dentro"),
        al_salir=lambda: salidas.append("fuera"),
    )

    detector.actualizar()  # False -> True: entra
    detector.actualizar()  # True -> True: no repite
    detector.actualizar()  # True -> False: sale
    detector.actualizar()  # False -> False: no repite
    detector.actualizar()  # False -> True: vuelve a entrar

    assert entradas == ["dentro", "dentro"]
    assert salidas == ["fuera"]
    assert detector() is True


def test_detector_gaming_callback_que_falla_no_tumba_la_bandera():
    def explota() -> None:
        raise RuntimeError("servidor local caido")

    guard = GuardFalso(True, False)
    detector = DetectorGaming(
        guard, intervalo=0.5, al_entrar=explota, al_salir=explota
    )

    detector.actualizar()
    assert detector() is True  # la bandera se publico aunque fallara el callback

    detector.actualizar()
    assert detector() is False  # y sigue reaccionando a la siguiente transicion


def test_detector_gaming_falla_cerrado_sin_repetir_la_expulsion():
    class GuardRoto:
        def muestrear(self):
            raise RuntimeError("nvml caido")

    entradas: list[str] = []
    detector = DetectorGaming(
        GuardRoto(), intervalo=0.5, al_entrar=lambda: entradas.append("dentro")
    )

    detector.actualizar()
    detector.actualizar()
    detector.actualizar()

    assert detector() is True
    assert entradas == ["dentro"]  # una sola vez, no cada 3 s


def test_detector_gaming_es_un_hilo_daemon_e_idempotente():
    detector = DetectorGaming(GuardFalso(False), intervalo=0.5)

    detector.iniciar()
    hilo = detector._hilo
    detector.iniciar()

    assert hilo is not None
    assert hilo.daemon is True
    assert detector._hilo is hilo

    detector.detener()
    assert detector._parada.is_set() is True
    hilo.join(timeout=1)


def test_la_configuracion_del_repo_tiene_los_procesos_esperados():
    config = resource_guard.cargar_config_gaming()

    assert config.deteccion_automatica is True
    assert {"valorant.exe", "rocketleague.exe", "obs64.exe"}.issubset(
        config.procesos
    )
