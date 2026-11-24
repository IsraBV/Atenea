"""Pruebas aisladas del control basico de OBS (H7); no abren OBS ni sockets."""
import json
from types import SimpleNamespace
from typing import Self
from unittest.mock import MagicMock, patch

import pytest

from app.interfaz.terminal import _resumen_confirmacion
from brain.rules import CerebroReglas
from core.permissions import RAIZ, Config, Permisos, PermissionDenied, cargar_config
from core.schemas import Nivel, ParamGrabarPantalla, nivel_de
from skills import screen_capture

pytestmark = pytest.mark.h7


class _WSFalso:
    """Doble minimo de un cliente websockets sincrono de obs-websocket v5."""

    def __init__(self, *, auth: bool, resultado: bool = True) -> None:
        self.auth = auth
        self.resultado = resultado
        self.enviados: list[dict] = []
        self._recibidos = 0

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False

    def send(self, datos: str) -> None:
        self.enviados.append(json.loads(datos))

    def recv(self, timeout: float | None = None) -> str:
        self._recibidos += 1
        if self._recibidos == 1:
            datos: dict = {}
            if self.auth:
                datos["authentication"] = {"salt": "sal", "challenge": "reto"}
            return json.dumps({"op": 0, "d": datos})
        if self._recibidos == 2:
            return json.dumps({"op": 2, "d": {}})
        peticion = self.enviados[-1]["d"]
        return json.dumps(
            {
                "op": 7,
                "d": {
                    "requestId": peticion["requestId"],
                    "requestStatus": {
                        "result": self.resultado,
                        "code": 100 if self.resultado else 600,
                        "comment": "" if self.resultado else "rechazado",
                    },
                    "responseData": {"outputActive": True},
                },
            }
        )


@pytest.fixture(autouse=True)
def _estado_obs_limpio():
    """Cada prueba parte sin grabacion de OBS y deja el modulo limpio."""
    screen_capture._obs_indicador = None
    screen_capture._obs_conexion = None
    screen_capture._obs_iniciado_por_atenea = False
    yield
    screen_capture._obs_indicador = None
    screen_capture._obs_conexion = None
    screen_capture._obs_iniciado_por_atenea = False


@pytest.fixture
def permisos():
    return Permisos(Config())


# =============================================================================
# AUTENTICACION Y PROTOCOLO obs-websocket v5
# =============================================================================


class TestProtocoloObs:
    def test_autenticacion_coincide_con_el_vector_conocido(self):
        assert (
            screen_capture._obs_auth("secreto", "sal", "reto")
            == "jfC9IsMJG6Jv896Dvngpksii+MVK1nPKVzq2axMG5fM="
        )

    def test_uri_solo_loopback(self):
        assert screen_capture._obs_uri("127.0.0.1", 4455) == "ws://127.0.0.1:4455"

    def test_peticion_con_contrasena(self, monkeypatch):
        monkeypatch.setenv("ATENEA_OBS_PASSWORD", "secreto")
        ws = _WSFalso(auth=True)
        with patch("websockets.sync.client.connect", return_value=ws) as conectar:
            datos = screen_capture._obs_solicitar(
                "127.0.0.1", 4455, "ATENEA_OBS_PASSWORD", 1.0, "GetRecordStatus"
            )

        identify = ws.enviados[0]
        assert identify["op"] == 1
        assert identify["d"]["rpcVersion"] == 1
        assert (
            identify["d"]["authentication"]
            == "jfC9IsMJG6Jv896Dvngpksii+MVK1nPKVzq2axMG5fM="
        )
        assert ws.enviados[1]["op"] == 6
        assert ws.enviados[1]["d"]["requestType"] == "GetRecordStatus"
        assert datos == {"outputActive": True}
        assert conectar.call_args.args[0] == "ws://127.0.0.1:4455"
        assert conectar.call_args.kwargs["open_timeout"] == 1.0
        assert conectar.call_args.kwargs["close_timeout"] == 1

    def test_peticion_sin_contrasena_si_obs_no_la_exige(self):
        ws = _WSFalso(auth=False)
        with patch("websockets.sync.client.connect", return_value=ws):
            screen_capture._obs_solicitar(
                "127.0.0.1", 4455, "ATENEA_OBS_PASSWORD", 1.0, "StartRecord"
            )
        assert "authentication" not in ws.enviados[0]["d"]

    def test_falla_si_obs_exige_contrasena_y_no_esta_definida(self, monkeypatch):
        monkeypatch.delenv("ATENEA_OBS_PASSWORD", raising=False)
        ws = _WSFalso(auth=True)
        with (
            patch("websockets.sync.client.connect", return_value=ws),
            pytest.raises(RuntimeError, match="contrasena"),
        ):
            screen_capture._obs_solicitar(
                "127.0.0.1", 4455, "ATENEA_OBS_PASSWORD", 1.0, "StartRecord"
            )

    def test_falla_si_obs_rechaza_la_peticion(self):
        ws = _WSFalso(auth=False, resultado=False)
        with (
            patch("websockets.sync.client.connect", return_value=ws),
            pytest.raises(RuntimeError, match="StartRecord"),
        ):
            screen_capture._obs_solicitar(
                "127.0.0.1", 4455, "ATENEA_OBS_PASSWORD", 1.0, "StartRecord"
            )

    def test_falla_con_mensaje_util_si_obs_esta_cerrado(self):
        with (
            patch("websockets.sync.client.connect", side_effect=OSError("rechazado")),
            pytest.raises(RuntimeError, match="OBS WebSocket"),
        ):
            screen_capture._obs_solicitar(
                "127.0.0.1", 4455, "ATENEA_OBS_PASSWORD", 1.0, "StartRecord"
            )


# =============================================================================
# PERMISOS: SOLO LOOPBACK Y RUTA ABSOLUTA DE LISTA BLANCA
# =============================================================================


class TestPermisosObs:
    def test_loopback_por_defecto_es_valido(self, permisos):
        permisos.validar_obs()

    @pytest.mark.parametrize("host", ["192.168.1.10", "10.0.0.2", "localhost", "0.0.0.0"])
    def test_rechaza_cualquier_host_que_no_sea_loopback(self, host):
        permisos = Permisos(Config(obs_host=host))
        with pytest.raises(PermissionDenied, match="loopback|127.0.0.1"):
            permisos.validar_obs()

    @pytest.mark.parametrize("puerto", [0, -1, 70000])
    def test_rechaza_puerto_invalido(self, puerto):
        permisos = Permisos(Config(obs_puerto=puerto))
        with pytest.raises(PermissionDenied, match="puerto"):
            permisos.validar_obs()

    def test_rechaza_nombre_de_variable_invalido(self):
        permisos = Permisos(Config(obs_password_env="1-MAL"))
        with pytest.raises(PermissionDenied, match="variable"):
            permisos.validar_obs()

    @pytest.mark.parametrize("timeout", [0.0, -1.0, 60.0])
    def test_rechaza_timeout_fuera_de_rango(self, timeout):
        permisos = Permisos(Config(obs_timeout=timeout))
        with pytest.raises(PermissionDenied, match="timeout"):
            permisos.validar_obs()

    def test_grabar_con_obs_pasa_por_validacion_de_loopback(self):
        parametros = ParamGrabarPantalla(accion="iniciar", motor="obs")
        Permisos(Config()).comprobar("grabar_pantalla", parametros)

        with pytest.raises(PermissionDenied, match="loopback|127.0.0.1"):
            Permisos(Config(obs_host="192.168.1.10")).comprobar(
                "grabar_pantalla", parametros
            )

    def test_ejecutable_con_ruta_absoluta_fuera_del_proyecto(self, tmp_path):
        exe = tmp_path / "obs64.exe"
        exe.touch()
        permisos = Permisos(Config(apps={"obs": str(exe)}))
        assert permisos.ejecutable_de("obs") == str(exe.resolve())

    def test_ejecutable_no_puede_estar_dentro_del_proyecto(self, tmp_path, monkeypatch):
        import core.permissions as modulo

        exe = tmp_path / "malo.exe"
        exe.touch()
        monkeypatch.setattr(modulo, "RAIZ", tmp_path)
        permisos = Permisos(Config(apps={"malo": str(exe)}))
        with pytest.raises(PermissionDenied, match="propio proyecto"):
            permisos.ejecutable_de("malo")

    def test_ejecutable_relativo_con_barra_se_rechaza(self):
        permisos = Permisos(Config(apps={"malo": "bin\\malo.exe"}))
        with pytest.raises(PermissionDenied, match="ruta absoluta"):
            permisos.ejecutable_de("malo")

    def test_ejecutable_debe_ser_exe(self, tmp_path):
        archivo = tmp_path / "obs64.bat"
        archivo.touch()
        permisos = Permisos(Config(apps={"obs": str(archivo)}))
        with pytest.raises(PermissionDenied, match=".exe"):
            permisos.ejecutable_de("obs")

    def test_ejecutable_inexistente_se_rechaza(self, tmp_path):
        permisos = Permisos(Config(apps={"obs": str(tmp_path / "no_existe.exe")}))
        with pytest.raises(PermissionDenied, match="no existe"):
            permisos.ejecutable_de("obs")


# =============================================================================
# CONFIGURACION
# =============================================================================


class TestConfigObs:
    def test_carga_seccion_obs_y_app(self, tmp_path):
        (tmp_path / "settings.toml").write_text(
            "[obs]\nhost = \"127.0.0.1\"\npuerto = 4567\n"
            "password_env = \"ATENEA_OBS_PASSWORD\"\ntimeout_segundos = 2.5\n",
            encoding="utf-8",
        )
        (tmp_path / "allowed_apps.toml").write_text(
            "[apps]\nobs = 'C:\\Program Files\\obs-studio\\bin\\64bit\\obs64.exe'\n",
            encoding="utf-8",
        )
        config = cargar_config(tmp_path)
        assert config.obs_host == "127.0.0.1"
        assert config.obs_puerto == 4567
        assert config.obs_timeout == 2.5
        assert config.apps["obs"].endswith("obs64.exe")

    def test_timeout_invalido_rompe_la_carga(self, tmp_path):
        (tmp_path / "settings.toml").write_text(
            "[obs]\ntimeout_segundos = 0\n", encoding="utf-8"
        )
        with pytest.raises(ValueError, match="timeout_segundos"):
            cargar_config(tmp_path)

    def test_config_versionada_incluye_obs(self):
        config = cargar_config()
        assert config.obs_host == "127.0.0.1"
        assert config.obs_puerto == 4455
        assert "obs" in config.apps
        assert config.apps["obs"].endswith("obs64.exe")


# =============================================================================
# SKILL: INICIO, PARADA Y EMERGENCIA
# =============================================================================


class TestGrabarConObs:
    def test_iniciar_muestra_indicador_antes_de_grabar(self, permisos, monkeypatch):
        orden: list[str] = []
        indicador = MagicMock()
        indicador.iniciar.side_effect = lambda: orden.append("indicador")
        monkeypatch.setattr(screen_capture, "_IndicadorGrabacion", lambda: indicador)

        def solicitar(_conexion, tipo):
            orden.append(tipo)
            return {}

        monkeypatch.setattr(screen_capture, "_obs_solicitar_con_espera", solicitar)
        monkeypatch.setattr(screen_capture, "_obs_esta_grabando", lambda _c: True)
        monkeypatch.setattr(screen_capture.time, "sleep", lambda _s: None)
        parametros = SimpleNamespace(accion="iniciar", motor="obs")

        resultado = screen_capture.grabar_pantalla(parametros, permisos)

        assert orden == ["GetRecordStatus", "indicador", "StartRecord"]
        assert orden.index("indicador") < orden.index("StartRecord")
        assert "OBS iniciada" in resultado
        assert screen_capture._obs_iniciado_por_atenea is True
        assert screen_capture._obs_indicador is indicador

    def test_si_el_indicador_falla_no_se_graba(self, permisos, monkeypatch):
        indicador = MagicMock()
        indicador.iniciar.side_effect = RuntimeError("sin pantalla")
        monkeypatch.setattr(screen_capture, "_IndicadorGrabacion", lambda: indicador)
        solicitar = MagicMock(return_value={})
        monkeypatch.setattr(screen_capture, "_obs_solicitar_con_espera", solicitar)

        with pytest.raises(RuntimeError, match="sin pantalla"):
            screen_capture.grabar_pantalla(
                SimpleNamespace(accion="iniciar", motor="obs"), permisos
            )

        assert [llamada.args[1] for llamada in solicitar.call_args_list] == [
            "GetRecordStatus"
        ]
        assert screen_capture._obs_iniciado_por_atenea is False

    def test_si_obs_falla_al_grabar_se_cierra_el_indicador(self, permisos, monkeypatch):
        indicador = MagicMock()
        monkeypatch.setattr(screen_capture, "_IndicadorGrabacion", lambda: indicador)

        def solicitar(_conexion, tipo):
            if tipo == "StartRecord":
                raise RuntimeError("OBS rechazo StartRecord")
            return {}

        monkeypatch.setattr(screen_capture, "_obs_solicitar_con_espera", solicitar)

        with pytest.raises(RuntimeError, match="StartRecord"):
            screen_capture.grabar_pantalla(
                SimpleNamespace(accion="iniciar", motor="obs"), permisos
            )

        indicador.cerrar.assert_called_once_with()
        assert screen_capture._obs_iniciado_por_atenea is False

    def test_si_obs_ya_grababa_no_duplica_ni_muestra_indicador(
        self, permisos, monkeypatch
    ):
        indicador = MagicMock()
        monkeypatch.setattr(screen_capture, "_IndicadorGrabacion", lambda: indicador)
        solicitar = MagicMock(return_value={"outputActive": True})
        monkeypatch.setattr(screen_capture, "_obs_solicitar_con_espera", solicitar)

        resultado = screen_capture.grabar_pantalla(
            SimpleNamespace(accion="iniciar", motor="obs"), permisos
        )

        assert "ya esta en marcha" in resultado
        indicador.iniciar.assert_not_called()
        assert [llamada.args[1] for llamada in solicitar.call_args_list] == [
            "GetRecordStatus"
        ]

    def test_espera_a_que_obs_termine_de_iniciar(self, monkeypatch):
        intentos: list[str] = []

        def solicitar(*args):
            intentos.append(args[-1])
            if len(intentos) < 3:
                raise RuntimeError(
                    "OBS rechazo GetRecordStatus: OBS is not ready to perform "
                    "the request."
                )
            return {"outputActive": False}

        monkeypatch.setattr(screen_capture, "_obs_solicitar", solicitar)
        monkeypatch.setattr(screen_capture.time, "sleep", lambda _s: None)

        datos = screen_capture._obs_solicitar_con_espera(
            ("127.0.0.1", 4455, "ATENEA_OBS_PASSWORD", 1.0), "GetRecordStatus"
        )

        assert datos == {"outputActive": False}
        assert intentos == ["GetRecordStatus"] * 3

    def test_error_no_recuperable_no_se_reintenta(self, monkeypatch):
        solicitar = MagicMock(side_effect=RuntimeError("OBS rechazo StartRecord: no"))
        monkeypatch.setattr(screen_capture, "_obs_solicitar", solicitar)

        with pytest.raises(RuntimeError, match="StartRecord"):
            screen_capture._obs_solicitar_con_espera(
                ("127.0.0.1", 4455, "ATENEA_OBS_PASSWORD", 1.0), "StartRecord"
            )

        solicitar.assert_called_once()

    def test_espera_agotada_da_un_mensaje_claro(self, monkeypatch):
        monkeypatch.setattr(
            screen_capture,
            "_obs_solicitar",
            MagicMock(side_effect=RuntimeError("OBS is not ready")),
        )

        with pytest.raises(RuntimeError, match="no termino de iniciar"):
            screen_capture._obs_solicitar_con_espera(
                ("127.0.0.1", 4455, "ATENEA_OBS_PASSWORD", 1.0),
                "GetRecordStatus",
                timeout=0,
            )

    def test_detener_para_obs_y_cierra_indicador(self, permisos, monkeypatch):
        indicador = MagicMock()
        screen_capture._obs_indicador = indicador
        screen_capture._obs_iniciado_por_atenea = True
        screen_capture._obs_conexion = ("127.0.0.1", 4455, "ATENEA_OBS_PASSWORD", 3.0)
        monkeypatch.setattr(screen_capture, "_obs_esta_grabando", lambda _c: True)
        solicitar = MagicMock(return_value={})
        monkeypatch.setattr(screen_capture, "_obs_solicitar", solicitar)

        resultado = screen_capture.grabar_pantalla(
            SimpleNamespace(accion="detener", motor="obs"), permisos
        )

        assert "detenida" in resultado
        assert solicitar.call_args.args[-1] == "StopRecord"
        indicador.cerrar.assert_called_once_with()
        assert screen_capture._obs_indicador is None
        assert screen_capture._obs_iniciado_por_atenea is False
        assert screen_capture._obs_conexion is None

    def test_detener_sin_grabacion_no_llama_a_obs(self, permisos, monkeypatch):
        monkeypatch.setattr(screen_capture, "_obs_esta_grabando", lambda _c: False)
        solicitar = MagicMock()
        monkeypatch.setattr(screen_capture, "_obs_solicitar", solicitar)

        resultado = screen_capture.grabar_pantalla(
            SimpleNamespace(accion="detener", motor="obs"), permisos
        )

        assert "no esta en marcha" in resultado
        solicitar.assert_not_called()

    def test_no_mezcla_grabaciones_ffmpeg_y_obs(self, monkeypatch):
        grabador = MagicMock()
        grabador.esta_activo.return_value = True
        monkeypatch.setattr(screen_capture, "_grabador", grabador)
        with pytest.raises(RuntimeError, match="ffmpeg"):
            screen_capture.grabar_pantalla(
                SimpleNamespace(accion="iniciar", motor="obs"), Permisos(Config())
            )

        screen_capture._obs_iniciado_por_atenea = True
        with pytest.raises(RuntimeError, match="OBS"):
            screen_capture.grabar_pantalla(
                SimpleNamespace(accion="iniciar"), Permisos(Config())
            )

    def test_emergencia_detiene_la_grabacion_de_obs(self, monkeypatch):
        indicador = MagicMock()
        screen_capture._obs_indicador = indicador
        screen_capture._obs_iniciado_por_atenea = True
        screen_capture._obs_conexion = ("127.0.0.1", 4455, "ATENEA_OBS_PASSWORD", 9.0)
        monkeypatch.setattr(screen_capture, "_obs_esta_grabando", lambda _c: True)
        solicitar = MagicMock(return_value={})
        monkeypatch.setattr(screen_capture, "_obs_solicitar", solicitar)

        resultado = screen_capture.detener_grabacion_activa()

        assert resultado is not None and "emergencia" in resultado
        assert solicitar.call_args.args[-1] == "StopRecord"
        assert solicitar.call_args.args[3] == 2.0
        indicador.cerrar.assert_called_once_with()
        assert screen_capture._obs_iniciado_por_atenea is False

    def test_emergencia_no_rompe_si_obs_no_responde(self, monkeypatch):
        screen_capture._obs_iniciado_por_atenea = True
        screen_capture._obs_conexion = ("127.0.0.1", 4455, "ATENEA_OBS_PASSWORD", 3.0)
        monkeypatch.setattr(
            screen_capture,
            "_obs_solicitar",
            MagicMock(side_effect=RuntimeError("OBS cerrado")),
        )

        resultado = screen_capture.detener_grabacion_activa()

        assert resultado is not None and "No se pudo detener" in resultado
        assert screen_capture._obs_iniciado_por_atenea is False

    def test_emergencia_sin_obs_iniciado_no_hace_nada(self):
        assert screen_capture._detener_obs_de_emergencia() is None


class TestConfirmacionGrabacionObs:
    def test_grabacion_activa_se_confirma(self, monkeypatch):
        monkeypatch.setattr(screen_capture, "_obs_esta_grabando", lambda _c: True)
        monkeypatch.setattr(screen_capture.time, "sleep", lambda _s: None)

        screen_capture._obs_confirmar_grabacion(
            ("127.0.0.1", 4455, "ATENEA_OBS_PASSWORD", 1.0), espera=0
        )

    def test_aborto_por_ruta_invalida_se_detecta(self, monkeypatch):
        monkeypatch.setattr(screen_capture, "_obs_esta_grabando", lambda _c: False)
        monkeypatch.setattr(screen_capture.time, "sleep", lambda _s: None)

        with pytest.raises(RuntimeError, match="carpeta de grabacion"):
            screen_capture._obs_confirmar_grabacion(
                ("127.0.0.1", 4455, "ATENEA_OBS_PASSWORD", 1.0), espera=0
            )

    def test_salida_que_cae_tras_arrancar_se_detecta(self, monkeypatch):
        estados = iter([True, False])
        monkeypatch.setattr(
            screen_capture, "_obs_esta_grabando", lambda _c: next(estados)
        )
        monkeypatch.setattr(screen_capture.time, "sleep", lambda _s: None)

        with pytest.raises(RuntimeError, match="detuvo al instante"):
            screen_capture._obs_confirmar_grabacion(
                ("127.0.0.1", 4455, "ATENEA_OBS_PASSWORD", 1.0), espera=0
            )

    def test_iniciar_abortado_cierra_indicador_y_no_marca_grabacion(
        self, permisos, monkeypatch
    ):
        indicador = MagicMock()
        monkeypatch.setattr(screen_capture, "_IndicadorGrabacion", lambda: indicador)
        monkeypatch.setattr(
            screen_capture, "_obs_solicitar_con_espera", MagicMock(return_value={})
        )
        monkeypatch.setattr(screen_capture, "_obs_esta_grabando", lambda _c: False)
        monkeypatch.setattr(screen_capture.time, "sleep", lambda _s: None)

        with pytest.raises(RuntimeError, match="carpeta de grabacion"):
            screen_capture.grabar_pantalla(
                SimpleNamespace(accion="iniciar", motor="obs"), permisos
            )

        indicador.cerrar.assert_called_once_with()
        assert screen_capture._obs_iniciado_por_atenea is False
        assert screen_capture._obs_indicador is None
        assert screen_capture._obs_conexion is None


# =============================================================================
# REGLAS, EXTRACTOR, NIVEL Y RESUMEN DE CONFIRMACION
# =============================================================================


class TestCerebroYResumenObs:
    @pytest.mark.parametrize(
        ("texto", "accion", "motor"),
        [
            ("inicia la grabacion con obs", "iniciar", "obs"),
            ("dale play en obs", "iniciar", "obs"),
            ("deten la grabacion de obs", "detener", "obs"),
            ("para la grabacion del escritorio", "detener", "ffmpeg"),
            ("graba la pantalla", "iniciar", "ffmpeg"),
        ],
    )
    def test_reglas_detectan_grabacion_y_motor(self, texto, accion, motor):
        propuesta = CerebroReglas().interpretar(texto)
        assert propuesta.accion == "grabar_pantalla"
        assert propuesta.parametros == {"accion": accion, "motor": motor}

    def test_reglas_abren_obs_como_aplicacion(self):
        propuesta = CerebroReglas().interpretar("abre obs studio")
        assert propuesta.accion == "abrir_aplicacion"
        assert propuesta.parametros == {"app": "obs"}

    def test_grabar_pantalla_sigue_siendo_n2(self):
        assert nivel_de("grabar_pantalla") == Nivel.N2

    def test_resumen_obs_avisa_del_indicador(self):
        resumen = _resumen_confirmacion(
            "grabar_pantalla", {"accion": "iniciar", "motor": "obs"}
        )
        assert "OBS Studio" in resumen
        assert "WebSocket local" in resumen
        assert "indicador visible" in resumen

    def test_resumen_ffmpeg_no_menciona_obs(self):
        resumen = _resumen_confirmacion("grabar_pantalla", {"accion": "detener"})
        assert "ffmpeg" in resumen
        assert "OBS" not in resumen


def test_ruta_de_obs_no_apunta_dentro_de_raiz():
    config = cargar_config()
    ruta = config.apps["obs"]
    from pathlib import Path

    if Path(ruta).is_absolute():
        assert not Path(ruta).resolve().is_relative_to(RAIZ)
