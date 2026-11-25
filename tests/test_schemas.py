import pytest

from core.schemas import Nivel, nivel_de


def test_acciones_destructivas_son_n3():
    for a in ("eliminar_archivo", "sobrescribir_archivo", "apagar", "instalar_software"):
        assert nivel_de(a) == Nivel.N3


def test_consultas_son_n0():
    for a in ("consultar_hora", "consultar_ram"):
        assert nivel_de(a) == Nivel.N0


def test_accion_desconocida_se_rechaza():
    with pytest.raises(KeyError):
        nivel_de("formatear_disco")


def test_terminal_instalacion_y_confirmacion_son_n3():
    """Terminal, paquetes y cambio de modo: N3, auditados (decisión 2026-11-25)."""
    for accion in ("ejecutar_terminal", "instalar_paquete", "configurar_confirmacion"):
        assert nivel_de(accion) == Nivel.N3
