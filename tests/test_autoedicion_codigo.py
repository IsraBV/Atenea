"""Autoedición del código propio (decisión de Israel 2026-12-16)."""
import pytest

from core.permissions import RAIZ, Config, Permisos, PermissionDenied


def _permisos(habilitado: bool) -> Permisos:
    return Permisos(Config(carpetas=[RAIZ.parent], autoedicion_codigo=habilitado))


def test_sin_flag_el_codigo_sigue_protegido():
    with pytest.raises(PermissionDenied):
        _permisos(False).validar_ruta(RAIZ / "core" / "permissions.py", escritura=True)


def test_con_flag_puede_escribir_su_codigo():
    destino = _permisos(True).validar_ruta(RAIZ / "app" / "ui" / "chat_view.py", escritura=True)
    assert destino == (RAIZ / "app" / "ui" / "chat_view.py").resolve()


@pytest.mark.parametrize(
    "relativo",
    [".env", ".git/config", ".venv/pyvenv.cfg", "data/spotify_token.json", "memory/memoria.db"],
)
def test_con_flag_secretos_y_estado_siguen_protegidos(relativo):
    with pytest.raises(PermissionDenied):
        _permisos(True).validar_ruta(RAIZ / relativo, escritura=True)


def test_con_flag_no_se_opera_sobre_la_raiz():
    with pytest.raises(PermissionDenied):
        _permisos(True).validar_ruta(RAIZ, escritura=True)


def test_con_flag_terminal_puede_trabajar_en_su_codigo():
    permisos = _permisos(True)
    assert permisos.validar_cwd_terminal(str(RAIZ)) == RAIZ.resolve()
    assert permisos.validar_comando_terminal(f"git -C {RAIZ} status")
