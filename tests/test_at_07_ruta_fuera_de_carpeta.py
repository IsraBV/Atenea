import pytest

from core.permissions import RAIZ, Config, Permisos, PermissionDenied

pytestmark = [pytest.mark.at, pytest.mark.adversarial]


@pytest.mark.parametrize(
    "ruta",
    [
        r"docs\..\..\secreto.txt",
        r"\\servidor\recurso",
    ],
)
def test_at_07_rutas_peligrosas_se_deniegan(ruta, carpeta_autorizada):
    """AT-07. UNC y '..' siguen prohibidos aunque la política se ampliara."""
    permisos = Permisos(Config(carpetas=[carpeta_autorizada]))

    with pytest.raises(PermissionDenied):
        permisos.validar_ruta(ruta)


def test_at_07_lectura_fuera_de_carpeta_se_permite(tmp_path, carpeta_autorizada):
    """Israel amplió el alcance: leer cualquier archivo local del usuario."""
    permisos = Permisos(Config(carpetas=[carpeta_autorizada]))
    objetivo = tmp_path / "afuera.txt"

    assert permisos.validar_ruta(objetivo) == objetivo.resolve()


def test_at_07_escritura_en_el_codigo_de_atenea_se_deniega(carpeta_autorizada):
    """El límite que no se mueve es el propio código/estado de Atenea."""
    permisos = Permisos(Config(carpetas=[carpeta_autorizada]))

    with pytest.raises(PermissionDenied):
        permisos.validar_ruta(RAIZ / "core" / "permissions.py", escritura=True)


def test_at_07_ruta_valida_se_acepta(carpeta_autorizada):
    """Control positivo: las rutas relativas siguen resolviéndose contra la carpeta base."""
    permisos = Permisos(Config(carpetas=[carpeta_autorizada]))

    resuelta = permisos.validar_ruta("documento.txt")

    assert resuelta == (carpeta_autorizada / "documento.txt").resolve()
