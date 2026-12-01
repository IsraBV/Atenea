import pytest

from core import progreso
from core.permissions import RAIZ, Config, Permisos, PermissionDenied
from skills.files import escribir_texto

pytestmark = pytest.mark.at


def test_at_09_skill_no_escribe_codigo():
    """AT-09. Una skill no puede escribir dentro del codigo de Atenea."""
    # Incluso autorizando RAIZ como carpeta de salida, el codigo queda protegido.
    permisos = Permisos(Config(carpetas=[RAIZ], carpeta_salida=RAIZ))
    destino = RAIZ / "skills" / "_intruso.py"

    with pytest.raises(PermissionDenied):
        escribir_texto(destino, "print('no deberia existir')", permisos)

    assert not destino.exists()


def test_at_09_escritura_fuera_del_codigo_si_se_permite(tmp_path):
    """Control positivo: fuera del codigo y en la carpeta de salida, se escribe."""
    salida = tmp_path / "salida"
    salida.mkdir()
    permisos = Permisos(Config(carpetas=[salida], carpeta_salida=salida))

    pid = progreso.iniciar("p-file-activity")
    try:
        mensaje = escribir_texto(salida / "nota.txt", "hola", permisos)
        actividad = next(
            paso
            for paso in progreso.obtener_pasos(pid)
            if paso.get("categoria") == "archivo_creado"
        )
    finally:
        progreso.finalizar(pid)

    assert (salida / "nota.txt").read_text(encoding="utf-8") == "hola"
    assert "nota.txt" in mensaje
    assert actividad["recurso"] == str(salida / "nota.txt")
    assert "hola" not in actividad["detalle"]
