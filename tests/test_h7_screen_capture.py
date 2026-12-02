"""Pruebas aisladas para las skills H7; no capturan, graban ni instalan de verdad."""
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.interfaz.terminal import _resumen_confirmacion
from core.permissions import (
    RAIZ,
    Config,
    Permisos,
    PermissionDenied,
    autorizar_proyecto_temporalmente,
)
from core.schemas import Nivel, nivel_de
from skills import screen_capture


@pytest.fixture
def carpeta_autorizada(tmp_path):
    carpeta = tmp_path / "autorizada"
    carpeta.mkdir()
    return carpeta


@pytest.fixture
def carpeta_salida(tmp_path):
    salida = tmp_path / "salida_grabacion"
    salida.mkdir()
    return salida


@pytest.fixture
def permisos(carpeta_autorizada, carpeta_salida):
    return Permisos(
        Config(
            carpetas=[carpeta_autorizada, carpeta_salida],
            carpeta_salida=carpeta_salida,
            instalar_software_habilitado=True,
        )
    )


@pytest.fixture
def _lista_blanca(tmp_path, monkeypatch):
    carpeta_config = tmp_path / "config"
    carpeta_config.mkdir()
    (carpeta_config / "allowed_winget.toml").write_text(
        '[winget]\n"Git.Git" = "winget"\n"Python.Python.3.12" = "winget"\n'
        '"Microsoft.VisualStudio.2022.BuildTools" = "winget"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(screen_capture, "DIR_CONFIG", carpeta_config)
    return carpeta_config


# =============================================================================
# PRUEBAS DE CAPTURA DE PANTALLA (N1)
# =============================================================================

@pytest.mark.h7
class TestCapturaPantalla:
    def test_captura_exitosa_ruta_autorizada(self, permisos, carpeta_salida):
        destino = carpeta_salida / "captura.png"
        parametros = SimpleNamespace(guardar_en=str(destino))
        mock_img = MagicMock()

        def guardar(archivo, format):
            assert format == "PNG"
            archivo.write(b"captura")

        mock_img.save.side_effect = guardar
        mock_pyautogui = MagicMock()
        mock_pyautogui.screenshot = MagicMock(return_value=mock_img)
        with patch.dict("sys.modules", {"pyautogui": mock_pyautogui}):
            resultado = screen_capture.captura_pantalla(parametros, permisos)
        mock_pyautogui.screenshot.assert_called_once_with()
        mock_img.save.assert_called_once()
        assert mock_img.save.call_args.kwargs == {"format": "PNG"}
        assert destino.is_file()
        assert destino.read_bytes() == b"captura"
        assert str(destino) in resultado

    def test_captura_falla_ruta_en_codigo_de_atenea(self, permisos, tmp_path):
        """El límite ya no es la carpeta de pruebas, sino el código propio."""
        destino = RAIZ / "core" / "captura_prohibida.png"
        parametros = SimpleNamespace(guardar_en=str(destino))
        with pytest.raises(PermissionDenied):
            screen_capture.captura_pantalla(parametros, permisos)

    def test_captura_no_sobrescribe_archivo_existente(
        self, permisos, carpeta_salida
    ):
        destino = carpeta_salida / "captura.png"
        destino.write_bytes(b"original")
        parametros = SimpleNamespace(guardar_en=str(destino))
        mock_pyautogui = MagicMock()
        with (
            patch.dict("sys.modules", {"pyautogui": mock_pyautogui}),
            pytest.raises(PermissionDenied, match="ya existe"),
        ):
            screen_capture.captura_pantalla(parametros, permisos)
        mock_pyautogui.screenshot.assert_not_called()
        assert destino.read_bytes() == b"original"

    def test_captura_rechaza_extension_no_compatible(self, permisos, carpeta_salida):
        parametros = SimpleNamespace(guardar_en=str(carpeta_salida / "captura.txt"))
        with pytest.raises(ValueError, match="extensión"):
            screen_capture.captura_pantalla(parametros, permisos)

    def test_captura_falla_sin_pyautogui(self, permisos, carpeta_salida):
        import builtins

        destino = carpeta_salida / "captura.png"
        parametros = SimpleNamespace(guardar_en=str(destino))
        original_import = builtins.__import__

        def mock_import(name, *args, **kwargs):
            if name == "pyautogui":
                raise ImportError("pyautogui no está instalado")
            return original_import(name, *args, **kwargs)

        with (
            patch.object(builtins, "__import__", side_effect=mock_import),
            pytest.raises(ImportError, match="pyautogui"),
        ):
            screen_capture.captura_pantalla(parametros, permisos)


# =============================================================================
# PRUEBAS DE GRABACIÓN DE PANTALLA (N2)
# =============================================================================

@pytest.mark.h7
class TestGrabarPantalla:
    def test_grabar_inicia_sin_ffmpeg(self, permisos):
        parametros = SimpleNamespace(accion="iniciar")
        with (
            patch.object(screen_capture, "_buscar_ffmpeg", return_value=None),
            pytest.raises(FileNotFoundError, match="ffmpeg"),
        ):
            screen_capture.grabar_pantalla(parametros, permisos)

    def test_grabar_falla_sin_carpeta_salida(self, tmp_path):
        carpeta = tmp_path / "test"
        carpeta.mkdir()
        permisos_sin_salida = Permisos(
            Config(carpetas=[carpeta], carpeta_salida=None)
        )
        parametros = SimpleNamespace(accion="iniciar")
        with pytest.raises(PermissionDenied, match="carpeta de salida"):
            screen_capture.grabar_pantalla(parametros, permisos_sin_salida)

    def test_grabar_inicia_exitoso(self, permisos):
        mock_process = MagicMock()
        mock_process.poll.return_value = None
        mock_pyautogui = MagicMock()
        mock_pyautogui.size.return_value = (1920, 1080)
        mock_indicator = MagicMock()
        grabador = screen_capture.GrabadorManejador()
        with (
            patch.object(subprocess, "Popen", return_value=mock_process) as mock_popen,
            patch.object(
                screen_capture,
                "_buscar_ffmpeg",
                return_value="C:\\tools\\ffmpeg.exe",
            ),
            patch.object(screen_capture.time, "sleep"),
            patch.object(screen_capture.time, "time_ns", return_value=1234567890),
            patch.dict("sys.modules", {"pyautogui": mock_pyautogui}),
            patch.object(screen_capture, "_grabador", grabador),
            patch.object(
                screen_capture, "_IndicadorGrabacion", return_value=mock_indicator
            ),
        ):
            parametros = SimpleNamespace(accion="iniciar")
            resultado = screen_capture.grabar_pantalla(parametros, permisos)

        assert "Grabación iniciada" in resultado
        comando = mock_popen.call_args.args[0]
        assert comando[0] == "C:\\tools\\ffmpeg.exe"
        assert "-n" in comando and "-y" not in comando
        assert "mpeg4" in comando and "libx264" not in comando
        assert "1920x1080" in comando
        mock_pyautogui.size.assert_called_once_with()
        mock_indicator.iniciar.assert_called_once_with()
        assert mock_popen.call_args.kwargs["stdin"] == subprocess.PIPE
        assert mock_popen.call_args.kwargs["shell"] is False
        assert mock_popen.call_args.kwargs["cwd"] == RAIZ

    def test_grabar_falla_si_ffmpeg_termina_al_iniciar(self, permisos):
        mock_process = MagicMock()
        mock_process.poll.return_value = 1
        mock_process.returncode = 1
        mock_indicator = MagicMock()
        mock_pyautogui = MagicMock()
        mock_pyautogui.size.return_value = (1920, 1080)
        with (
            patch.object(subprocess, "Popen", return_value=mock_process),
            patch.object(screen_capture, "_buscar_ffmpeg", return_value="ffmpeg"),
            patch.object(screen_capture.time, "sleep"),
            patch.dict("sys.modules", {"pyautogui": mock_pyautogui}),
            patch.object(
                screen_capture, "_IndicadorGrabacion", return_value=mock_indicator
            ),
        ):
            grabador = screen_capture.GrabadorManejador()
            with pytest.raises(RuntimeError, match="terminó al iniciar"):
                grabador.iniciar(permisos.config.carpeta_salida / "fallida.mp4")
        mock_indicator.cerrar.assert_called_once_with()

    def test_grabar_rechaza_sobrescribir_archivo(self, tmp_path):
        destino = tmp_path / "grabacion.mp4"
        destino.write_bytes(b"original")
        with (
            patch.object(screen_capture, "_buscar_ffmpeg", return_value="ffmpeg"),
            patch.object(screen_capture, "_IndicadorGrabacion") as indicador,
        ):
            grabador = screen_capture.GrabadorManejador()
            with pytest.raises(FileExistsError, match="ya existe"):
                grabador.iniciar(destino)
        indicador.assert_not_called()

    def test_grabar_detener_cierra_propio_proceso(self):
        grabador = screen_capture.GrabadorManejador()
        mock_process = MagicMock()
        mock_process.poll.return_value = None
        mock_process.returncode = 0
        grabador._process = mock_process
        indicador = MagicMock()
        grabador._indicador = indicador
        resultado = grabador.detener()
        mock_process.stdin.write.assert_called_once_with(b"q\n")
        mock_process.wait.assert_called_once_with(timeout=10)
        mock_process.terminate.assert_not_called()
        indicador.cerrar.assert_called_once_with()
        assert "detenida" in resultado

    def test_grabar_informa_cierre_forzado(self):
        grabador = screen_capture.GrabadorManejador()
        mock_process = MagicMock()
        mock_process.poll.return_value = None
        mock_process.returncode = 0
        mock_process.stdin.write.side_effect = OSError("pipe cerrado")
        mock_process.wait.return_value = 0
        grabador._process = mock_process
        grabador._indicador = MagicMock()

        resultado = grabador.detener()

        mock_process.terminate.assert_called_once_with()
        assert "archivo puede estar incompleto" in resultado

    def test_grabar_se_detiene_si_el_indicador_desaparece(self):
        grabador = screen_capture.GrabadorManejador()
        proceso = MagicMock()
        proceso.poll.return_value = None
        proceso.returncode = 0
        grabador._process = proceso
        indicador = MagicMock()
        indicador.esta_activo.return_value = False
        grabador._indicador = indicador

        with pytest.raises(RuntimeError, match="indicador dejó"):
            grabador.esta_activo()
        proceso.stdin.write.assert_called_once_with(b"q\n")
        indicador.cerrar.assert_called_once_with()

    def test_grabar_no_detiene_sin_proceso(self):
        grabador = screen_capture.GrabadorManejador()
        resultado = grabador.detener()
        assert "no está en marcha" in resultado

    def test_detener_grabacion_activa_detiene_proceso(self, monkeypatch):
        grabador = MagicMock()
        grabador.esta_activo.return_value = True
        grabador.detener.return_value = "Grabación detenida"
        monkeypatch.setattr(screen_capture, "_grabador", grabador)

        assert screen_capture.detener_grabacion_activa() == "Grabación detenida"
        grabador.detener.assert_called_once_with()

    def test_detener_grabacion_activa_no_hace_nada_si_esta_inactiva(self, monkeypatch):
        grabador = MagicMock()
        grabador.esta_activo.return_value = False
        monkeypatch.setattr(screen_capture, "_grabador", grabador)

        assert screen_capture.detener_grabacion_activa() is None
        grabador.detener.assert_not_called()


# =============================================================================
# PRUEBAS DE INDICADOR VISUAL
# =============================================================================

@pytest.mark.h7
class TestIndicadorVisual:
    def test_indicador_se_inicia_en_proceso_separado(self):
        proceso = MagicMock()
        proceso.poll.return_value = None
        with (
            patch.object(subprocess, "Popen", return_value=proceso) as mock_popen,
            patch.object(Path, "is_file", return_value=True),
        ):
            indicador = screen_capture._IndicadorGrabacion()
            indicador.iniciar()
            indicador.cerrar()
        comando = mock_popen.call_args.args[0]
        assert comando[1:3] == ["-m", "skills.recording_indicator"]
        assert mock_popen.call_args.kwargs["shell"] is False
        assert mock_popen.call_args.kwargs["cwd"] == RAIZ
        proceso.terminate.assert_called_once_with()

    def test_indicador_falla_cerrado_si_el_proceso_no_arranca(self):
        proceso = MagicMock()
        proceso.poll.return_value = 1
        with (
            patch.object(subprocess, "Popen", return_value=proceso),
            patch.object(Path, "is_file", return_value=False),
        ):
            indicador = screen_capture._IndicadorGrabacion()
            with pytest.raises(RuntimeError, match="indicador visible"):
                indicador.iniciar()
        assert not indicador.esta_activo()

    def test_busca_ffmpeg_portable_instalado_por_winget(
        self, tmp_path, monkeypatch
    ):
        raiz_local = tmp_path
        binario = (
            raiz_local
            / "Microsoft"
            / "WinGet"
            / "Packages"
            / "BtbN.FFmpeg.LGPL.9.0_Microsoft.Winget.Source_test"
            / "ffmpeg-n9.0.2-win64-lgpl-9.0"
            / "bin"
            / "ffmpeg.exe"
        )
        binario.parent.mkdir(parents=True)
        binario.touch()
        monkeypatch.setenv("LOCALAPPDATA", str(raiz_local))
        monkeypatch.setattr(screen_capture.shutil, "which", lambda _: None)

        assert screen_capture._buscar_ffmpeg() == str(binario)


# =============================================================================
# PRUEBAS DE INSTALACIÓN DE SOFTWARE (N3)
# =============================================================================

@pytest.mark.h7
class TestInstalarSoftware:
    def test_instalar_id_permitido(self, permisos, _lista_blanca):
        parametros = SimpleNamespace(id_winget="Git.Git")
        mock_run = MagicMock()
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
        with (
            patch.object(subprocess, "run", mock_run),
            patch.object(screen_capture.shutil, "which", return_value="winget.exe"),
        ):
            resultado = screen_capture.instalar_software(parametros, permisos)
        assert "Git.Git" in resultado
        args = mock_run.call_args.args[0]
        assert args[0] == "winget.exe" and "install" in args
        assert args[-2:] == ["--scope", "user"]

    def test_instalar_id_no_permitido(self, permisos, _lista_blanca):
        parametros = SimpleNamespace(id_winget="No.Existe")
        with pytest.raises(PermissionDenied, match="no permitido"):
            screen_capture.instalar_software(parametros, permisos)

    def test_instalar_usa_argumentos_fijos_sin_shell(self, permisos, _lista_blanca):
        parametros = SimpleNamespace(id_winget="Git.Git")
        mock_run = MagicMock()
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
        with (
            patch.object(subprocess, "run", mock_run),
            patch.object(screen_capture.shutil, "which", return_value="winget.exe"),
        ):
            screen_capture.instalar_software(parametros, permisos)
        assert mock_run.call_args.kwargs["shell"] is False
        assert mock_run.call_args.kwargs["timeout"] == 300

    def test_instalar_muestra_id_y_origen(self, permisos, _lista_blanca):
        parametros = SimpleNamespace(id_winget="Python.Python.3.12")
        mock_run = MagicMock()
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
        with (
            patch.object(subprocess, "run", mock_run),
            patch.object(screen_capture.shutil, "which", return_value="winget.exe"),
        ):
            resultado = screen_capture.instalar_software(parametros, permisos)
        assert "Python.Python.3.12" in resultado and "winget" in resultado

    def test_instalar_en_alcance_sistema_muestra_uac(self, permisos, _lista_blanca):
        parametros = SimpleNamespace(id_winget="Git.Git", alcance="sistema")
        mock_run = MagicMock(return_value=MagicMock(returncode=0, stdout="", stderr=""))
        with (
            patch.object(subprocess, "run", mock_run),
            patch.object(screen_capture.shutil, "which", return_value="winget.exe"),
        ):
            resultado = screen_capture.instalar_software(parametros, permisos)
        assert "alcance de sistema" in resultado
        assert "UAC" in resultado
        assert mock_run.call_args.args[0][-2:] == ["--scope", "machine"]

    def test_vs_build_tools_solo_instala_componente_cpp_fijo(
        self, permisos, _lista_blanca
    ):
        parametros = SimpleNamespace(
            id_winget="Microsoft.VisualStudio.2022.BuildTools",
            alcance="sistema",
            componente="vc_tools",
        )
        mock_run = MagicMock(return_value=MagicMock(returncode=0, stdout="", stderr=""))
        with (
            patch.object(subprocess, "run", mock_run),
            patch.object(screen_capture.shutil, "which", return_value="winget.exe"),
        ):
            resultado = screen_capture.instalar_software(parametros, permisos)
        argumentos = mock_run.call_args.args[0]
        assert argumentos[-2:] == [
            "--override",
            "--wait --quiet --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended",
        ]
        assert mock_run.call_args.kwargs["timeout"] == 1800
        assert "herramientas C++" in resultado

    def test_instalacion_temporal_no_habilita_fuera_de_la_tarea(
        self, carpeta_autorizada, _lista_blanca, monkeypatch
    ):
        permisos = Permisos(
            Config(carpetas=[carpeta_autorizada], instalar_software_habilitado=False)
        )
        parametros = SimpleNamespace(id_winget="Git.Git")
        mock_run = MagicMock(return_value=MagicMock(returncode=0, stdout="", stderr=""))
        monkeypatch.setattr(screen_capture.shutil, "which", lambda _nombre: "winget.exe")
        monkeypatch.setattr(subprocess, "run", mock_run)

        with pytest.raises(PermissionDenied, match="deshabilitado"):
            screen_capture.instalar_software(parametros, permisos)
        with autorizar_proyecto_temporalmente(carpeta_autorizada):
            screen_capture.instalar_software(parametros, permisos)
        assert mock_run.call_count == 1

    def test_instalar_falla_sin_whitelist(self, permisos, tmp_path, monkeypatch):
        parametros = SimpleNamespace(id_winget="Git.Git")
        monkeypatch.setattr(screen_capture, "DIR_CONFIG", tmp_path / "inexistente")
        with pytest.raises(PermissionDenied, match="Lista blanca"):
            screen_capture.instalar_software(parametros, permisos)

    def test_instalar_falla_si_proceso_falla(self, permisos, _lista_blanca):
        parametros = SimpleNamespace(id_winget="Git.Git")
        mock_run = MagicMock()
        mock_run.return_value = MagicMock(returncode=1, stdout="", stderr="Error")
        with (
            patch.object(subprocess, "run", mock_run),
            patch.object(screen_capture.shutil, "which", return_value="winget.exe"),
            pytest.raises(RuntimeError, match="Error al instalar"),
        ):
            screen_capture.instalar_software(parametros, permisos)

    def test_instalar_deshabilitado_por_defecto(self):
        permisos = Permisos(Config())
        parametros = SimpleNamespace(id_winget="Git.Git")
        with (
            patch.object(subprocess, "run") as mock_run,
            pytest.raises(PermissionDenied, match="deshabilitado"),
        ):
            screen_capture.instalar_software(parametros, permisos)
        mock_run.assert_not_called()

    def test_instalar_falla_si_winget_no_esta_disponible(
        self, permisos, _lista_blanca
    ):
        parametros = SimpleNamespace(id_winget="Git.Git")
        with (
            patch.object(screen_capture.shutil, "which", return_value=None),
            pytest.raises(FileNotFoundError, match="winget"),
        ):
            screen_capture.instalar_software(parametros, permisos)

    def test_instalar_rechaza_origen_no_aprobado(
        self, permisos, _lista_blanca
    ):
        (_lista_blanca / "allowed_winget.toml").write_text(
            '[winget]\n"Git.Git" = "msstore"\n',
            encoding="utf-8",
        )
        parametros = SimpleNamespace(id_winget="Git.Git")
        with pytest.raises(PermissionDenied, match="Origen no permitido"):
            screen_capture.instalar_software(parametros, permisos)


# =============================================================================
# PRUEBAS DE PERMISOS H7
# =============================================================================

@pytest.mark.h7
class TestPermisosH7:
    def test_instalar_software_es_n3(self):
        assert nivel_de("instalar_software") == Nivel.N3

    def test_skills_h7_estan_registradas(self):
        from skills import REGISTRO

        assert {
            "captura_pantalla",
            "grabar_pantalla",
            "instalar_software",
        } <= REGISTRO.keys()

    def test_confirmacion_instalacion_muestra_id_y_origen(self):
        resumen = _resumen_confirmacion(
            "instalar_software", {"id_winget": "Git.Git"}
        )
        assert resumen == "instalar Git.Git desde winget (alcance solo usuario)"

    def test_instalacion_siempre_exige_confirmacion_incluso_en_modo_desarrollador(
        self, monkeypatch
    ):
        permisos = Permisos(Config(modo_estricto=False))
        monkeypatch.setattr(
            "core.permissions._modo_desarrollador_activo", lambda: True
        )
        assert permisos.exige_confirmacion(Nivel.N3, "instalar_software")

    def test_confirmacion_sistema_advierte_de_uac(self):
        resumen = _resumen_confirmacion(
            "instalar_software",
            {
                "id_winget": "Microsoft.VisualStudio.2022.BuildTools",
                "alcance": "sistema",
                "componente": "vc_tools",
            },
        )
        assert "alcance sistema" in resumen
        assert "UAC" in resumen
        assert "herramientas C++" in resumen