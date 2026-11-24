import pytest

from core.schemas import ACCIONES, Nivel, nivel_de


def test_acciones_destructivas_son_n3():
    for a in ("eliminar_archivo", "sobrescribir_archivo", "apagar", "instalar_software"):
        assert nivel_de(a) == Nivel.N3


def test_consultas_son_n0():
    for a in ("consultar_hora", "consultar_ram"):
        assert nivel_de(a) == Nivel.N0


def test_accion_desconocida_se_rechaza():
    with pytest.raises(KeyError):
        nivel_de("formatear_disco")


def test_no_existe_ejecutar_terminal_libre():
    assert "ejecutar_terminal" not in ACCIONES
