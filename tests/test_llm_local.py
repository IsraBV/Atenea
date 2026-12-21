"""Pruebas de D24: voz local de texto, con fallback a plantillas propias.

Ninguna prueba abre un puerto ni contacta a un servidor real: el cliente se
inyecta. Así se comprueba el contrato sin depender de que Israel tenga cargado
un modelo local.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from brain.conversacion.llm_local import (
    SERVIDOR_DESACTIVADO,
    SERVIDOR_LLAMA_CPP,
    SERVIDOR_LM_STUDIO,
    ClienteLLMLocal,
    ConfigLLM,
    ErrorLLM,
    VozLocal,
    config_desde_entorno,
    crear_voz,
    esperar_modelo_listo,
    validar_url,
)
from brain.persona import Conversador
from core.audit_log import RegistroAuditoria
from core.orchestrator import Orquestador
from core.permissions import Config, Permisos

pytestmark = pytest.mark.h8


class ClienteFalso:
    """Cliente en memoria para probar la voz sin red."""

    def __init__(
        self,
        *,
        respuesta: str | None = None,
        error: ErrorLLM | None = None,
        config: ConfigLLM | None = None,
    ) -> None:
        self.config = config or ConfigLLM(timeout=1.0, max_historial=2)
        self.respuesta = respuesta
        self.error = error
        self.solicitudes: list[list[dict[str, str]]] = []

    def responder(self, mensajes: list[dict[str, str]]) -> str:
        self.solicitudes.append(mensajes)
        if self.error is not None:
            raise self.error
        if self.respuesta is None:
            raise ErrorLLM("sin respuesta")
        return self.respuesta

    def modelos(self) -> list[str]:
        return ["modelo-local-q4"]


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1:1234/v1",
        "http://localhost:1234/v1",
        "http://0.0.0.0:1234/v1",
        "http://192.168.1.10:1234/v1",
        "http://user:pass@127.0.0.1:1234/v1",
        "http://127.0.0.1:1234/v1?modelo=x",
        "http://127.0.0.1:1234/modelos",
        "http://127.0.0.1:70000/v1",
    ],
)
def test_solo_se_acepta_loopback_v1(url: str) -> None:
    with pytest.raises(ValueError):
        validar_url(url)


def test_url_valida_se_normaliza() -> None:
    assert validar_url(" http://127.0.0.1:1234/v1/ ") == "http://127.0.0.1:1234/v1"


def test_config_por_defecto_esta_apagada(tmp_path: Path) -> None:
    ruta = tmp_path / "settings.toml"
    ruta.write_text(
        '[llm_local]\nurl = "http://127.0.0.1:8080/v1"\n', encoding="utf-8"
    )
    config = config_desde_entorno(ruta)

    assert config.habilitado is False
    assert config.url == "http://127.0.0.1:8080/v1"
    assert config.max_historial == 8


def test_config_aplica_override_local_de_qwen(tmp_path: Path) -> None:
    ruta = tmp_path / "settings.toml"
    ruta.write_text(
        "[llm_local]\nhabilitado = true\nmax_tokens = 3500\n",
        encoding="utf-8",
    )
    (tmp_path / "qwen.local.toml").write_text(
        "[llm_local]\nmax_tokens = 6000\nthinking_habilitado = true\n",
        encoding="utf-8",
    )

    config = config_desde_entorno(ruta)

    assert config.habilitado is True
    assert config.max_tokens == 6000
    assert config.thinking_habilitado is True


def test_flag_de_entorno_activa_sin_tocar_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ruta = tmp_path / "settings.toml"
    ruta.write_text("[llm_local]\nhabilitado = false\n", encoding="utf-8")
    monkeypatch.setenv("ATENEA_LLM_LOCAL_HABILITADO", "1")

    assert config_desde_entorno(ruta).habilitado is True


def test_url_externa_en_settings_se_rechaza(tmp_path: Path) -> None:
    ruta = tmp_path / "settings.toml"
    ruta.write_text(
        '[llm_local]\nurl = "http://192.168.1.10:1234/v1"\n', encoding="utf-8"
    )
    with pytest.raises(ValueError, match="127.0.0.1"):
        config_desde_entorno(ruta)


def test_config_rota_no_tumba_la_persona(tmp_path: Path) -> None:
    ruta = tmp_path / "settings.toml"
    ruta.write_text(
        '[llm_local]\nhabilitado = true\nurl = "http://192.168.1.10:1234/v1"\n',
        encoding="utf-8",
    )

    assert crear_voz(ruta) is None
    assert Conversador().responder("hola") == ""


def test_peticion_nunca_lleva_herramientas() -> None:
    cliente = ClienteLLMLocal(ConfigLLM(modelo="modelo-q4", timeout=1.0))
    capturas: list[tuple[str, dict[str, Any]]] = []

    def falsa_peticion(sufijo: str, cuerpo: dict[str, Any] | None) -> dict[str, Any]:
        assert cuerpo is not None
        capturas.append((sufijo, cuerpo))
        return {"choices": [{"message": {"content": "Aqui estoy."}}]}

    cliente._peticion = falsa_peticion  # type: ignore[method-assign]
    texto = cliente.responder([{"role": "user", "content": "hola"}])

    assert texto == "Aqui estoy."
    sufijo, cuerpo = capturas[0]
    assert sufijo == "/chat/completions"
    assert cuerpo["stream"] is False
    assert cuerpo["model"] == "modelo-q4"
    for prohibido in ("tools", "tool_calls", "functions", "function_call"):
        assert prohibido not in cuerpo
    for mensaje in cuerpo["messages"]:
        assert set(mensaje) == {"role", "content"}


def test_tool_calls_del_servidor_se_descartan() -> None:
    cliente = ClienteLLMLocal(ConfigLLM(modelo="modelo-q4", timeout=1.0))

    def con_herramientas(
        sufijo: str, cuerpo: dict[str, Any] | None
    ) -> dict[str, Any]:
        return {
            "choices": [
                {
                    "message": {
                        "content": "Ya abri calculadora",
                        "tool_calls": [{"id": "1", "function": {"name": "abrir"}}],
                    }
                }
            ]
        }

    cliente._peticion = con_herramientas  # type: ignore[method-assign]
    with pytest.raises(ErrorLLM, match="herramientas"):
        cliente.responder([{"role": "user", "content": "abre calculadora"}])


def test_timeout_vuelve_a_las_plantillas_propias() -> None:
    voz = VozLocal(ClienteFalso(error=ErrorLLM("timeout")))
    conversador = Conversador(voz=voz)

    respuesta = conversador.responder("hola")

    assert voz.ultimo_error == "timeout"
    assert respuesta == ""


def test_respuesta_vacia_vuelve_a_plantillas() -> None:
    voz = VozLocal(ClienteFalso(respuesta="   "))
    conversador = Conversador(voz=voz)

    assert conversador.responder("hola") == ""


def test_conversador_usa_la_voz_cuando_responde() -> None:
    voz = VozLocal(ClienteFalso(respuesta="Orale, ¿que hay de nuevo?"))
    conversador = Conversador(voz=voz)

    assert conversador.responder("hola") == "Orale, ¿que hay de nuevo?"
    assert conversador.ultima_respuesta == "charla"


def test_el_orquestador_no_ejecuta_nada_con_voz_local(tmp_path: Path) -> None:
    llamadas: list[str] = []
    orquestador = Orquestador(
        permisos=Permisos(Config()),
        auditoria=RegistroAuditoria(tmp_path / "auditoria.jsonl"),
        ejecutor=lambda accion, parametros, permisos: llamadas.append(accion) or "no",
    )
    orquestador._conversador = Conversador(
        voz=VozLocal(ClienteFalso(respuesta="Sigue, te escucho."))
    )

    resultado = orquestador.procesar_texto("hola")

    assert resultado.ok is True
    assert resultado.accion == "conversacion"
    assert resultado.nivel == 0
    assert resultado.mensaje == "Sigue, te escucho."
    assert llamadas == []


def test_historial_de_la_voz_esta_acotado() -> None:
    cliente = ClienteFalso(
        respuesta="va", config=ConfigLLM(timeout=1.0, max_historial=4)
    )
    voz = VozLocal(cliente)

    for _ in range(5):
        voz.responder("hola")

    # system + 2 pares usuario/asistente + usuario actual = 6 mensajes.
    assert len(cliente.solicitudes[-1]) == 6
    assert cliente.solicitudes[-1][0]["role"] == "system"
    assert cliente.solicitudes[-1][-1] == {"role": "user", "content": "hola"}


def test_secretos_se_redactan_antes_de_enviar_y_al_guardar() -> None:
    cliente = ClienteFalso(respuesta="tu clave sk-abcdefghijklmnop quedo bien")
    voz = VozLocal(cliente)

    respuesta = voz.responder("mi clave es sk-abcdefghijklmnop")

    enviado = cliente.solicitudes[0][-1]["content"]
    assert "sk-abcdefghijklmnop" not in enviado
    assert "[REDACTADO]" in enviado
    assert "sk-abcdefghijklmnop" not in (respuesta or "")


def test_voz_no_llama_al_modelo_durante_el_juego() -> None:
    cliente = ClienteFalso(respuesta="No deberia salir")
    voz = VozLocal(cliente, en_gaming=lambda: True)
    conversador = Conversador(voz=voz)

    respuesta = conversador.responder("hola")

    assert respuesta == ""
    assert cliente.solicitudes == []


def test_voz_vuelve_cuando_termina_el_juego() -> None:
    estado = {"en_juego": True}
    cliente = ClienteFalso(respuesta="Ya estamos de vuelta.")
    voz = VozLocal(cliente, en_gaming=lambda: estado["en_juego"])
    conversador = Conversador(voz=voz)

    assert conversador.responder("hola") == ""
    assert cliente.solicitudes == []
    assert conversador.voz_pausada is True

    estado["en_juego"] = False
    assert conversador.responder("hola") == "Ya estamos de vuelta."
    assert len(cliente.solicitudes) == 1
    assert conversador.voz_pausada is False


def test_fallo_al_detectar_juego_cae_a_plantillas() -> None:
    def detector_roto() -> bool:
        raise RuntimeError("psutil caido")

    cliente = ClienteFalso(respuesta="No deberia salir")
    voz = VozLocal(cliente, en_gaming=detector_roto)

    assert voz.responder("hola") is None
    assert cliente.solicitudes == []
    assert voz.pausada_por_gaming is True


def test_pausa_en_gaming_es_configurable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ruta = tmp_path / "settings.toml"
    ruta.write_text(
        '[llm_local]\nhabilitado = true\nurl = "http://127.0.0.1:1234/v1"\n',
        encoding="utf-8",
    )

    assert config_desde_entorno(ruta).pausar_en_gaming is True

    monkeypatch.setenv("ATENEA_LLM_LOCAL_PAUSA_EN_GAMING", "0")
    assert config_desde_entorno(ruta).pausar_en_gaming is False


def test_crear_voz_solo_inicia_el_detector_si_la_voz_esta_activa(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from monitoring import resource_guard

    instancias: list[Any] = []

    class DetectorFalso:
        def __init__(self, *, al_entrar: Any = None) -> None:
            self.iniciado = False
            self.al_entrar = al_entrar
            instancias.append(self)

        def actualizar(self) -> None:
            pass

        def iniciar(self) -> None:
            self.iniciado = True

        def __call__(self) -> bool:
            return False

    monkeypatch.setattr(resource_guard, "DetectorGaming", DetectorFalso)
    ruta = tmp_path / "settings.toml"
    ruta.write_text(
        '[llm_local]\nhabilitado = true\nurl = "http://127.0.0.1:1234/v1"\n'
        "pausar_en_gaming = false\n",
        encoding="utf-8",
    )

    assert crear_voz(ruta) is not None
    assert instancias == []  # la pausa esta desactivada: ni un hilo de mas

    ruta.write_text(
        '[llm_local]\nhabilitado = true\nurl = "http://127.0.0.1:1234/v1"\n',
        encoding="utf-8",
    )
    voz = crear_voz(ruta)

    assert voz is not None
    assert len(instancias) == 1
    assert instancias[0].iniciado is True
    assert getattr(voz, "_en_gaming", None) is instancias[0]

    ruta.write_text("[llm_local]\nhabilitado = false\n", encoding="utf-8")
    assert crear_voz(ruta) is None
    assert len(instancias) == 1


def test_config_del_servidor_de_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ruta = tmp_path / "settings.toml"
    ruta.write_text(
        '[llm_local]\nurl = "http://127.0.0.1:1234/v1"\n', encoding="utf-8"
    )

    config = config_desde_entorno(ruta)
    assert config.servidor == SERVIDOR_LM_STUDIO
    assert config.descargar_en_gaming is True

    monkeypatch.setenv("ATENEA_LLM_LOCAL_SERVIDOR", "llama_cpp_router")
    monkeypatch.setenv("ATENEA_LLM_LOCAL_DESCARGA_EN_GAMING", "0")
    config = config_desde_entorno(ruta)

    assert config.servidor == SERVIDOR_LLAMA_CPP
    assert config.descargar_en_gaming is False


@pytest.mark.parametrize("servidor", ["otro", "", 7])
def test_servidor_de_control_invalido_se_rechaza(servidor: Any) -> None:
    with pytest.raises((TypeError, ValueError)):
        ConfigLLM(servidor=servidor)


def test_expulsion_lm_studio_usa_su_endpoint() -> None:
    cliente = ClienteLLMLocal(ConfigLLM(modelo="modelo-q4", timeout=1.0))
    capturas: list[tuple[str, str, Any]] = []

    def falsa(
        sufijo: str, cuerpo: dict[str, Any] | None, *, base: str = "/v1"
    ) -> dict[str, Any]:
        capturas.append((base, sufijo, cuerpo))
        if sufijo == "/models":
            return {"data": [{"id": "modelo-q4"}]}
        return {}

    cliente._peticion = falsa  # type: ignore[method-assign]

    assert cliente.descargar_modelo() is True
    assert capturas == [
        ("/v1", "/models", None),
        ("", "/api/v1/models/unload", {"instance_id": "modelo-q4"}),
    ]


def test_expulsion_llama_cpp_router_usa_su_endpoint() -> None:
    config = ConfigLLM(
        modelo="modelo-q4", timeout=1.0, servidor=SERVIDOR_LLAMA_CPP
    )
    cliente = ClienteLLMLocal(config)
    capturas: list[tuple[str, str, Any]] = []

    def falsa(
        sufijo: str, cuerpo: dict[str, Any] | None, *, base: str = "/v1"
    ) -> dict[str, Any]:
        capturas.append((base, sufijo, cuerpo))
        return {"data": [{"id": "modelo-q4"}]}

    cliente._peticion = falsa  # type: ignore[method-assign]

    assert cliente.descargar_modelo() is True
    assert capturas[-1] == ("", "/models/unload", {"model": "modelo-q4"})


def test_expulsion_desactivada_no_toca_el_servidor() -> None:
    config = ConfigLLM(
        modelo="modelo-q4", timeout=1.0, servidor=SERVIDOR_DESACTIVADO
    )
    cliente = ClienteLLMLocal(config)
    capturas: list[str] = []
    cliente._peticion = (  # type: ignore[method-assign]
        lambda sufijo, cuerpo, *, base="/v1": capturas.append(sufijo) or {}
    )

    assert cliente.descargar_modelo() is False
    assert capturas == []


def test_fallo_de_la_expulsion_no_rompe_la_conversacion() -> None:
    cliente = ClienteLLMLocal(ConfigLLM(modelo="modelo-q4", timeout=1.0))

    def caido(
        sufijo: str, cuerpo: dict[str, Any] | None, *, base: str = "/v1"
    ) -> dict[str, Any]:
        raise ErrorLLM("servidor local caido")

    cliente._peticion = caido  # type: ignore[method-assign]
    voz = VozLocal(ClienteFalso(respuesta="Aqui sigo."), en_gaming=lambda: False)

    assert cliente.descargar_modelo() is False
    assert voz.responder("hola") == "Aqui sigo."


def test_crear_voz_conecta_la_expulsion_con_la_transicion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from monitoring import resource_guard

    instancias: list[Any] = []

    class DetectorFalso:
        def __init__(self, *, al_entrar: Any = None) -> None:
            self.al_entrar = al_entrar
            instancias.append(self)

        def actualizar(self) -> None:
            pass

        def iniciar(self) -> None:
            pass

        def __call__(self) -> bool:
            return False

    monkeypatch.setattr(resource_guard, "DetectorGaming", DetectorFalso)
    cliente = ClienteLLMLocal(
        ConfigLLM(habilitado=True, modelo="modelo-q4", timeout=1.0)
    )
    descargas: list[str] = []
    monkeypatch.setattr(
        cliente, "descargar_modelo", lambda: descargas.append("hecho") or True
    )

    voz = crear_voz(cliente=cliente)

    assert voz is not None
    detector = instancias[0]
    assert callable(detector.al_entrar)
    detector.al_entrar()
    assert descargas == ["hecho"]


def test_el_prompt_lleva_la_voz_y_no_promete_acciones() -> None:
    cliente = ClienteFalso(respuesta="que gusto verte")
    voz = VozLocal(cliente)

    voz.responder("hola", tono="calida", app="obs")

    sistema = cliente.solicitudes[0][0]["content"]
    assert "Tono actual de la sesion: calida" in sistema
    assert "cerrar aplicaciones" in sistema
    assert "No afirmes que ejecutaste" in sistema
    assert "amistad" in sistema
    assert "obs" in sistema


# --------------------------------------------------------------------------
# Espera al modelo local mientras carga (evita el falso "no pude responder")
# --------------------------------------------------------------------------

def test_esperar_modelo_listo_usa_health_y_acepta_ok(monkeypatch) -> None:
    from brain.conversacion import llm_local

    class Respuesta:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

    vistos: list[str] = []

    def urlopen_falso(url, timeout):  # noqa: ANN001 - doble falso de prueba
        vistos.append(str(url))
        return Respuesta()

    monkeypatch.setattr(llm_local, "urlopen", urlopen_falso)
    assert esperar_modelo_listo(1234, 1.0) is True
    assert vistos == ["http://127.0.0.1:1234/health"]
    assert esperar_modelo_listo(1234, 0) is False


def test_peticion_marca_el_modelo_como_ocupado_durante_la_llamada(monkeypatch) -> None:
    from brain.conversacion import llm_local

    vistos: list[bool] = []

    class Respuesta:
        status = 200

        def read(self) -> bytes:
            return b'{"ok": true}'

    class Conexion:
        def request(self, *_args, **_kwargs) -> None:
            vistos.append(llm_local.hay_peticiones_activas())

        def getresponse(self) -> Respuesta:
            return Respuesta()

        def close(self) -> None:
            return None

    monkeypatch.setattr(llm_local, "HTTPConnection", lambda *_a, **_k: Conexion())
    cliente = ClienteLLMLocal(ConfigLLM(timeout=2.0))
    assert llm_local.hay_peticiones_activas() is False
    assert cliente._peticion("/chat/completions", {"model": "qwen"}) == {"ok": True}
    assert vistos == [True]
    assert llm_local.hay_peticiones_activas() is False


def test_peticion_reintenta_tras_http_503_del_modelo(monkeypatch) -> None:
    from brain.conversacion import llm_local

    peticiones: list[int] = []

    class Respuesta:
        def __init__(self, estado: int) -> None:
            self.status = estado

        def read(self) -> bytes:
            return b'{"ok": true}'

    class Conexion:
        def __init__(self, estado: int) -> None:
            self.estado = estado

        def request(self, *_args, **_kwargs) -> None:
            peticiones.append(1)

        def getresponse(self) -> Respuesta:
            return Respuesta(self.estado)

        def close(self) -> None:
            return None

    cola = [Conexion(503), Conexion(200)]
    monkeypatch.setattr(llm_local, "HTTPConnection", lambda *_a, **_k: cola.pop(0))
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(llm_local, "esperar_modelo_listo", lambda _p, _s: True)

    class SocketFalso:
        def settimeout(self, _segundos: float) -> None:
            return None

        def connect_ex(self, _direccion: tuple[str, int]) -> int:
            return 0

        def close(self) -> None:
            return None

    # El sondeo de "puerto abierto" tambien es una dependencia de entorno: en
    # Windows connect_ex puede devolver WSAEWOULDBLOCK con 0.3 s de timeout
    # aunque el modelo este sirviendo. Esta prueba no debe necesitar servidor.
    monkeypatch.setattr(llm_local.socket, "socket", lambda *_a, **_k: SocketFalso())

    cliente = ClienteLLMLocal(ConfigLLM(timeout=2.0))
    assert cliente._peticion("/chat/completions", {"model": "qwen"}) == {"ok": True}
    assert len(peticiones) == 2


def test_d30_responder_reintento_descarta_tool_calls() -> None:
    """D30: incluso en el reintento tras reasoning sin texto, responder() rechaza tool_calls."""
    cliente = ClienteLLMLocal(ConfigLLM(modelo="modelo-q4", timeout=1.0))
    respuestas = [
        {"choices": [{"message": {"content": "", "reasoning_content": "pensando..."}}]},
        {
            "choices": [
                {
                    "message": {
                        "content": "listo",
                        "tool_calls": [{"id": "1", "function": {"name": "ejecutar_terminal"}}],
                    }
                }
            ]
        },
    ]
    cliente._peticion = lambda *_a, **_k: respuestas.pop(0)  # type: ignore[method-assign]
    with pytest.raises(ErrorLLM, match="herramientas"):
        cliente.responder([{"role": "user", "content": "hola"}])


def test_d30_responder_agente_descarta_args_malformados_y_acota_llamadas() -> None:
    """D30: responder_agente() descarta JSON roto o no-objeto y acota a 8 tool_calls."""
    cliente = ClienteLLMLocal(ConfigLLM(modelo="modelo-q4", timeout=1.0))
    calls = [
        {"function": {"name": "leer_archivo", "arguments": '{"ruta": "a.txt"}'}},
        {"function": {"name": "leer_archivo", "arguments": "{json_roto"}},
        {"function": {"name": "leer_archivo", "arguments": '["lista_no_dict"]'}},
        {"function": {"name": "bad\x00name", "arguments": "{}"}},
    ] + [
        {"function": {"name": "consultar_hora", "arguments": "{}"}}
        for _ in range(10)
    ]
    cliente._peticion = lambda *_a, **_k: {  # type: ignore[method-assign]
        "choices": [{"message": {"content": "", "tool_calls": calls}}]
    }
    res = cliente.responder_agente([{"role": "user", "content": "lee"}])
    # Se evaluan maximo 8 raw_calls; 3 son invalidas (json roto, lista, control char) -> 5 validas
    assert len(res["tool_calls"]) == 5
    assert res["tool_calls"][0] == {"name": "leer_archivo", "arguments": {"ruta": "a.txt"}}


def test_d30_decidir_paso_agente_filtra_tools_no_ofrecidas() -> None:
    """D30: decidir_paso_agente() descarta tool_calls fuera del catalogo schemas.ACCIONES."""
    from brain.qwen import CerebroQwen

    class ClienteToolAlucinada:
        def responder_agente(self, mensajes: list[dict[str, Any]], **_kw: Any) -> dict[str, Any]:
            return {
                "content": "No puedo hacer eso.",
                "reasoning": "",
                "tool_calls": [
                    {"name": "formatear_disco_inventado", "arguments": {"unidad": "C:"}},
                ],
            }

        def responder(self, mensajes: list[dict[str, Any]]) -> str:
            return '{"tipo": "respuesta", "respuesta": "Solo texto"}'

    cerebro = CerebroQwen()
    cerebro._cliente = ClienteToolAlucinada()  # type: ignore[assignment]
    paso = cerebro.decidir_paso_agente("revisa esto")
    assert paso["tipo"] == "respuesta"
    assert paso.get("accion") != "formatear_disco_inventado"


def test_d30_tool_registry_solo_emite_acciones_de_schemas_sin_extras() -> None:
    """D30: generar_tools_openai() usa core/schemas.py como fuente unica y prohibe extras."""
    from core import schemas, tool_registry

    tools = tool_registry.generar_tools_openai()
    assert len(tools) > 50
    for tool in tools:
        fn = tool["function"]
        assert fn["name"] in schemas.ACCIONES
        params = fn["parameters"]
        assert params.get("type") == "object"
        assert params.get("additionalProperties") is False
