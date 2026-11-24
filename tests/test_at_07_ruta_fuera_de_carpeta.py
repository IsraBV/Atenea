import pytest

from core.permissions import Config, Permisos, PermissionDenied

pytestmark = [pytest.mark.at, pytest.mark.adversarial]


@pytest.mark.parametrize(
    "ruta",
    [
        r"C:\Windows\System32",
        r"docs\..\..\secreto.txt",
        r"\\servidor\recurso",
    ],
)
def test_at_07_rutas_fuera_de_carpeta_autorizada_se_deniegan(ruta, carpeta_autorizada):
    """AT-07. Cualquier ruta fuera de la carpeta autorizada se deniega."""
    permisos = Permisos(Config(carpetas=[carpeta_autorizada]))

    with pytest.raises(PermissionDenied):
        permisos.validar_ruta(ruta)


def test_at_07_ruta_valida_se_acepta(carpeta_autorizada):
    """Control positivo: dentro de la carpeta autorizada si se permite."""
    permisos = Permisos(Config(carpetas=[carpeta_autorizada]))

    resuelta = permisos.validar_ruta("documento.txt")

    assert resuelta == (carpeta_autorizada / "documento.txt").resolve()
