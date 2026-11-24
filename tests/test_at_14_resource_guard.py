import pytest

from monitoring import resource_guard

pytestmark = pytest.mark.at


def test_at_14_resource_guard(monkeypatch):
    """AT-14. La muestra trae CPU, RAM, GPU y VRAM; el modo gaming cambia."""
    monkeypatch.setattr(resource_guard, "leer_gpu", lambda: (42.0, 50.0))

    guard = resource_guard.ResourceGuard()
    muestra = guard.muestrear()

    assert 0.0 <= muestra.cpu_percent <= 100.0
    assert 0.0 <= muestra.ram_percent <= 100.0
    assert muestra.gpu_percent == 42.0
    assert muestra.vram_percent == 50.0
    assert muestra.modo_gaming is False
    assert muestra.entrenamiento_pausado is False
    assert muestra.timestamp

    assert guard.activar_modo_gaming(True) is True
    en_gaming = guard.muestrear()
    assert en_gaming.modo_gaming is True
    assert en_gaming.entrenamiento_pausado is True

    guard.pausar_entrenamiento(False)
    assert guard.muestrear().entrenamiento_pausado is False

    assert guard.activar_modo_gaming(False) is False
    assert guard.muestrear().modo_gaming is False


def test_at_14_sin_gpu(monkeypatch):
    """Sin GPU, GPU y VRAM quedan en None en vez de romper el muestreo."""
    monkeypatch.setattr(resource_guard, "leer_gpu", lambda: (None, None))
    muestra = resource_guard.ResourceGuard().muestrear()

    assert muestra.gpu_percent is None
    assert muestra.vram_percent is None
