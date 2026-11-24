import pytest

from core import integrity

pytestmark = pytest.mark.at


def test_at_15_integridad_nucleo(tmp_path):
    """AT-15. Modificar o borrar codigo y anadir uno nuevo se detecta."""
    base = tmp_path / "nucleo"
    base.mkdir()
    (base / "a.py").write_text("version = 1\n", encoding="utf-8")
    (base / "b.py").write_text("otro = 2\n", encoding="utf-8")
    manifiesto = tmp_path / "integridad.json"

    integrity.guardar_manifiesto(base, manifiesto)
    limpio = integrity.verificar(base, manifiesto)
    assert limpio.ok is True
    assert limpio.modificados == []
    assert limpio.faltantes == []
    assert limpio.nuevos == []

    (base / "a.py").write_text("version = 999\n", encoding="utf-8")
    (base / "b.py").unlink()
    (base / "c.py").write_text("nuevo = True\n", encoding="utf-8")

    informe = integrity.verificar(base, manifiesto)

    assert informe.ok is False
    assert informe.modificados == ["a.py"]
    assert informe.faltantes == ["b.py"]
    assert informe.nuevos == ["c.py"]
    assert "AVISO DE INTEGRIDAD" in informe.mensaje()
    assert "a.py" in informe.mensaje()


def test_integridad_hash_independiente_de_finales_de_linea(tmp_path):
    """Generar/verificar debe ser consistente aunque cambien CRLF/LF."""
    base = tmp_path / "nucleo"
    base.mkdir()
    archivo = base / "a.py"
    archivo.write_bytes(b"x = 1\r\ny = 2\r\n")
    manifiesto = tmp_path / "integridad.json"

    integrity.guardar_manifiesto(base, manifiesto)
    hash_crlf = integrity.cargar_manifiesto(manifiesto)["a.py"]

    archivo.write_bytes(b"x = 1\ny = 2\n")
    hash_lf = integrity._sha256(archivo)
    assert hash_lf == hash_crlf
    assert integrity.verificar(base, manifiesto).ok is True

    archivo.write_bytes(b"x = 1\ny = 3\n")
    assert integrity.verificar(base, manifiesto).ok is False
