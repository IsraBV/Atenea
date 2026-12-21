"""Harness diferencial de equivalencia Python vs Rust para `atenea_rules`.

Ejecuta el mismo corpus de entradas validas, limite y adversariales contra la
implementacion Python pura (`ATENEA_DISABLE_RUST=1`) y contra el crate PyO3
`atenea_rules`, verificando equivalencia exacta de salidas y errores, ademas
de comprobar el fallback y los guardarrailes D30 / C1 / D13.
"""
from __future__ import annotations

import inspect
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import pytest
from pydantic import ValidationError

from core import modo_confirmacion, rust_rules, schemas
from core.permissions import (
    RAIZ,
    Config,
    DispositivoHardware,
    Permisos,
    PermissionDenied,
    alcance_permisos_chat,
    autorizar_proyecto_temporalmente,
    validar_config_wol,
    validar_mac_wol,
)
from core.schemas import ACCIONES, MODELOS, Nivel, Propuesta, nivel_de, validar


def _ejecutar_en_ambos_motores(
    monkeypatch: pytest.MonkeyPatch, fn: Callable[[], Any]
) -> tuple[tuple[str, Any], tuple[str, Any]]:
    """Corre `fn` con Rust activo (incluidos todos los schemas) y con fallback Python puro."""
    monkeypatch.delenv("ATENEA_DISABLE_RUST", raising=False)
    monkeypatch.setenv("ATENEA_RUST_SCHEMAS", "all")
    assert rust_rules.rust_activo() is True
    try:
        res_rust = ("ok", fn())
    except Exception as exc:
        res_rust = ("err", type(exc))

    monkeypatch.setenv("ATENEA_DISABLE_RUST", "1")
    assert rust_rules.rust_activo() is False
    try:
        res_py = ("ok", fn())
    except Exception as exc:
        res_py = ("err", type(exc))

    monkeypatch.delenv("ATENEA_DISABLE_RUST", raising=False)
    monkeypatch.delenv("ATENEA_RUST_SCHEMAS", raising=False)
    return res_rust, res_py


# ---------------------------------------------------------------------------
# 1. Disponibilidad, modo hibrido, fallback y cobertura del registro D30
# ---------------------------------------------------------------------------


def test_rust_disponible_hibrido_y_fallback_controlable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ATENEA_DISABLE_RUST", raising=False)
    monkeypatch.delenv("ATENEA_RUST_SCHEMAS", raising=False)
    assert rust_rules.rust_activo() is True
    assert rust_rules.modo_schemas_rust() == "hibrido"
    assert rust_rules.debe_usar_rust_en_schema("control_orbe") is True
    assert rust_rules.debe_usar_rust_en_schema("abrir_aplicacion") is False
    assert rust_rules.debe_usar_rust_en_propuesta() is False

    reg_info = rust_rules.obtener_registro_schemas(ACCIONES, MODELOS)
    assert reg_info is not None
    registro, _ = reg_info
    assert registro.cantidad_acciones() == len(ACCIONES)

    # Modo hibrido operativo en schemas pesados y simples
    assert validar("control_orbe", {"emocion": "azul marino", "duracion": "2 minutos"}).duracion == 120
    assert validar("abrir_aplicacion", {"app": "notepad"}).app == "notepad"

    monkeypatch.setenv("ATENEA_DISABLE_RUST", "1")
    assert rust_rules.rust_activo() is False
    assert rust_rules.debe_usar_rust_en_schema("control_orbe") is False
    assert nivel_de("consultar_hora") == Nivel.N0
    assert validar("abrir_aplicacion", {"app": "notepad"}).app == "notepad"


def test_equivalencia_nivel_de_todas_las_acciones(monkeypatch: pytest.MonkeyPatch) -> None:
    for accion in list(ACCIONES.keys()) + ["accion_inexistente_xyz", "", "formatear_disco"]:
        r_rust, r_py = _ejecutar_en_ambos_motores(monkeypatch, lambda a=accion: nivel_de(a))
        assert r_rust == r_py, f"Divergencia en nivel_de({accion!r}): rust={r_rust} py={r_py}"


# ---------------------------------------------------------------------------
# 2. Equivalencia diferencial de schemas.validar y Propuesta
# ---------------------------------------------------------------------------

SCHEMA_CORPUS: list[tuple[str, dict[str, Any]]] = [
    # Basicos y extra="forbid" (AT-06)
    ("consultar_hora", {}),
    ("consultar_hora", {"extra_prohibido": 1}),
    ("consultar_recursos", {"recurso": "ram"}),
    ("consultar_recursos", {"recurso": "disco"}),
    ("abrir_aplicacion", {"app": "edge"}),
    ("abrir_aplicacion", {"app": "edge", "argumento": ["--new-window", "https://a.com"]}),
    ("abrir_aplicacion", {"app": ""}),
    ("abrir_aplicacion", {"app": "x" * 65}),
    ("abrir_aplicacion", {"app": 123}),  # type: ignore[dict-item]
    # control_multimedia (coercion nivel + NFKD app)
    ("control_multimedia", {"accion": "fijar_volumen", "nivel": "75", "app": "Música Spotify"}),
    ("control_multimedia", {"accion": "pausar", "nivel": "", "app": "película YouTube"}),
    ("control_multimedia", {"accion": "subir_volumen", "nivel": "no_es_num", "app": "otra"}),
    ("control_multimedia", {"accion": "fijar_volumen", "nivel": 150}),
    ("control_multimedia", {"accion": "accion_mala"}),
    # control_youtube
    ("control_youtube", {"accion": "reproducir", "consulta": "  lofi beats  ", "navegador": "Brave"}),
    ("control_youtube", {"accion": "buscar", "consulta": "   "}),
    ("control_youtube", {"accion": "buscar", "consulta": "hola\x00mundo"}),
    ("control_youtube", {"accion": "buscar", "consulta": "rust", "navegador": "chrome"}),
    # analizar_video
    ("analizar_video", {}),
    ("analizar_video", {"url": "https://youtu.be/abc123", "enfoque": "  resumen   general  "}),
    ("analizar_video", {"url": "ftp://malo.com/v.mp4"}),
    ("analizar_video", {"url": "javascript:alert(1)"}),
    ("analizar_video", {"url": "https://example.com", "enfoque": "á" * 600}),
    # control_orbe (todos los validadores de estado_orbe + model_validator)
    ("control_orbe", {"emocion": "azul marino", "duracion": "por 2 minutos"}),
    ("control_orbe", {"emocion": "Automático", "posicion": "arriba a la derecha", "tamano": "grande"}),
    ("control_orbe", {"posicion": "esquina izquierda", "tamano": "180 px"}),
    ("control_orbe", {"tamano": 50}),
    ("control_orbe", {"tamano": 999}),
    ("control_orbe", {"flotante": True}),
    ("control_orbe", {"emocion": "color_inventado_xyz"}),
    ("control_orbe", {"posicion": "ningun_lugar_xyz"}),
    ("control_orbe", {"tamano": "invalido"}),
    ("control_orbe", {}),  # falla _al_menos_un_cambio
    # spotify_reproducir
    ("spotify_reproducir", {"playlist": None, "cancion": "Nutshell", "artista": None}),
    # investigar_y_abrir
    ("investigar_y_abrir", {"query": "pyo3", "open_results": 0, "max_results": 5}),
    ("investigar_y_abrir", {"query": "pyo3", "open_results": 2}),
    ("investigar_y_abrir", {"query": "pyo3", "max_results": 99}),
    # gmail
    ("gmail_buscar", {"consulta": "  from:israel  ", "max_resultados": 5}),
    ("gmail_buscar", {"consulta": "bad\nquery"}),
    ("gmail_leer", {"mensaje_id": "abc_123-XYZ"}),
    ("gmail_leer", {"mensaje_id": "bad id!"}),
    ("gmail_enviar", {"destinatario": "user@example.com", "asunto": "Hola", "cuerpo": "Mensaje"}),
    ("gmail_enviar", {"destinatario": "a@b.com, c@d.com", "asunto": "Hola", "cuerpo": "Ok"}),
    ("gmail_enviar", {"destinatario": "user@example.com", "asunto": "Hola\r\nBcc:x@y.com", "cuerpo": "Ok"}),
    ("gmail_enviar", {"destinatario": "user@example.com", "asunto": "Hola", "cuerpo": "   "}),
    # navegador
    ("navegar_navegador", {"navegador": "Edge", "url": "https://example.com/ruta"}),
    ("navegar_navegador", {"url": "https://user:pass@example.com"}),
    ("navegar_navegador", {"url": "https://@example.com"}),
    ("navegar_navegador", {"url": "javascript:alert(1)"}),
    ("leer_pagina_navegador", {"navegador": "BRAVE"}),
    ("interactuar_pagina_navegador", {"accion": "escribir", "objetivo": " Buscar ", "texto": "hola"}),
    ("interactuar_pagina_navegador", {"accion": "escribir", "objetivo": "Buscar"}),
    ("interactuar_pagina_navegador", {"accion": "clic_boton", "objetivo": "Enviar", "texto": "sobra"}),
    ("interactuar_pagina_navegador", {"accion": "clic_boton", "objetivo": "   "}),
    # ingenieria inversa
    ("analizar_ingenieria_inversa", {"accion": "estado_motor"}),
    ("analizar_ingenieria_inversa", {"accion": "rea_cli", "comando_rea": "doctor"}),
    ("analizar_ingenieria_inversa", {"accion": "analizar_binario", "objetivo": ""}),
    ("analizar_ingenieria_inversa", {"accion": "analizar_binario", "objetivo": "app.exe", "rva_inicio": 4096}),
    # modelos anidados: actualizar_plan y aplicar_cambios_proyecto
    ("actualizar_plan", {"pasos": [{"titulo": "Paso 1", "estado": "en_curso"}, {"titulo": "Paso 2"}]}),
    ("actualizar_plan", {"pasos": []}),
    ("actualizar_plan", {"pasos": [{"titulo": "Paso 1", "estado": "invalido"}]}),
    (
        "aplicar_cambios_proyecto",
        {
            "cambios": [
                {"ruta_relativa": "src/app.py", "ediciones": [{"buscar": "a", "reemplazar": "b"}]},
                {"ruta_relativa": "nuevo.txt", "contenido": "hola"},
            ]
        },
    ),
    ("aplicar_cambios_proyecto", {"cambios": [{"ruta_relativa": "../escape.py", "contenido": "x"}]}),
    ("aplicar_cambios_proyecto", {"cambios": [{"ruta_relativa": "C:\\win.py", "contenido": "x"}]}),
    ("aplicar_cambios_proyecto", {"cambios": [{"ruta_relativa": "a.py"}]}),
    # guardar_aprendizaje_programacion
    (
        "guardar_aprendizaje_programacion",
        {
            "tema": "PyO3",
            "conocimiento": "Usar maturin y PyO3 para bindings seguros en Python.",
            "fuentes": ["https://pyo3.rs/v0.23/", "https://docs.python.org/3/", "https://pyo3.rs/v0.23/"],
        },
    ),
    (
        "guardar_aprendizaje_programacion",
        {
            "tema": "PyO3",
            "conocimiento": "Usar maturin y PyO3 para bindings seguros en Python.",
            "fuentes": ["https://pyo3.rs/", "https://pyo3.rs/"],
        },
    ),
    (
        "guardar_aprendizaje_programacion",
        {
            "tema": "PyO3",
            "conocimiento": "Usar maturin y PyO3 para bindings seguros en Python.",
            "fuentes": ["http://inseguro.com", "https://pyo3.rs/"],
        },
    ),
    # proponer_autorreparacion
    (
        "proponer_autorreparacion",
        {
            "titulo": "Fix bug",
            "que_fallo": "Error en X",
            "que_hara": "Corregir X",
            "cambios": '{"archivo": "a.py"}',
            "como_lo_hara": "Editar a.py",
            "pruebas_validar": "",
        },
    ),
    # programar_tarea (pattern)
    ("programar_tarea", {"titulo": "T", "instruccion": "Haz algo", "hora_diaria": "09:30"}),
    ("programar_tarea", {"titulo": "T", "instruccion": "Haz algo", "hora_diaria": "mal"}),
    # accion desconocida
    ("accion_que_no_existe", {}),
]


@pytest.mark.parametrize("accion,params", SCHEMA_CORPUS)
def test_equivalencia_validar_schemas(
    monkeypatch: pytest.MonkeyPatch, accion: str, params: dict[str, Any]
) -> None:
    def _run() -> Any:
        inst = validar(accion, params)
        return (type(inst).__name__, inst.model_dump())

    r_rust, r_py = _ejecutar_en_ambos_motores(monkeypatch, _run)
    assert r_rust == r_py, f"Divergencia validar({accion!r}, {params!r}): rust={r_rust} py={r_py}"


@pytest.mark.parametrize(
    "crudo",
    [
        {"accion": "consultar_hora"},
        {"accion": "leer_archivo", "parametros": {"ruta": "a.txt"}, "confianza": 0.85},
        {"accion": "consultar_hora", "confianza": 1.5},
        {"accion": "consultar_hora", "confianza": -0.1},
        {"accion": "consultar_hora", "extra": True},
        {"parametros": {}},
        {"accion": 42},
        {"accion": "consultar_hora", "parametros": "no_es_dict"},
    ],
)
def test_equivalencia_propuesta(monkeypatch: pytest.MonkeyPatch, crudo: dict[str, Any]) -> None:
    r_rust, r_py = _ejecutar_en_ambos_motores(
        monkeypatch, lambda: Propuesta.model_validate(crudo).model_dump()
    )
    assert r_rust == r_py, f"Divergencia Propuesta({crudo!r}): rust={r_rust} py={r_py}"


# ---------------------------------------------------------------------------
# 3. Equivalencia diferencial de core/permissions.py
# ---------------------------------------------------------------------------


def test_equivalencia_validar_ruta_y_autoedicion(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    estado_fake = tmp_path / "localappdata_fake"
    (estado_fake / "Atenea").mkdir(parents=True)
    monkeypatch.setenv("LOCALAPPDATA", str(estado_fake))

    work = tmp_path / "trabajo"
    work.mkdir()
    p_normal = Permisos(Config(carpetas=[work], autoedicion_codigo=False))
    p_auto = Permisos(Config(carpetas=[work], autoedicion_codigo=True))

    casos: list[tuple[Permisos, str | Path, bool]] = [
        (p_normal, work / "doc.txt", False),
        (p_normal, work / "doc.txt", True),
        (p_normal, "sub/archivo.txt", True),
        (p_normal, "", False),
        (p_normal, r"\\servidor\recurso\a.txt", False),
        (p_normal, "//servidor/recurso/a.txt", False),
        (p_normal, str(work / ".." / "escape.txt"), False),
        (p_normal, RAIZ / "core" / "schemas.py", False),
        (p_normal, RAIZ / "core" / "schemas.py", True),
        (p_auto, RAIZ / "core" / "schemas.py", True),
        (p_auto, RAIZ / ".env", True),
        (p_auto, RAIZ / ".git" / "config", True),
        (p_auto, RAIZ / ".venv" / "pyvenv.cfg", True),
        (p_auto, RAIZ / "memory" / "memoria.db", True),
        (p_auto, RAIZ / "data" / "spotify_token.json", True),
        (p_auto, RAIZ / "cert.pem", True),
        (p_auto, RAIZ, True),
        (p_auto, estado_fake / "Atenea" / "estado.json", True),
    ]
    for perms, ruta, escritura in casos:
        r_rust, r_py = _ejecutar_en_ambos_motores(
            monkeypatch, lambda p=perms, r=ruta, e=escritura: p.validar_ruta(r, escritura=e)
        )
        assert r_rust == r_py, f"Divergencia validar_ruta({ruta!r}, esc={escritura}): {r_rust} vs {r_py}"

    # Con alcance de proyecto temporal
    proyecto = tmp_path / "mi_proyecto"
    proyecto.mkdir()
    with autorizar_proyecto_temporalmente(proyecto):
        for ruta in (proyecto / "main.py", work / "fuera.py"):
            r_rust, r_py = _ejecutar_en_ambos_motores(
                monkeypatch, lambda r=ruta: p_normal.validar_ruta(r, escritura=True)
            )
            assert r_rust == r_py


def test_equivalencia_terminal_paquetes_blacklist_red_y_wol(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    perms = Permisos(
        Config(
            carpetas=[tmp_path],
            carpeta_salida=tmp_path,
            apps_bloqueadas={"cmd": "C:\\Windows\\System32\\cmd.exe"},
            lista_negra={"powershell", "cmd", "cmd.exe"},
            obs_host="127.0.0.1",
            obs_puerto=4455,
            dispositivos={
                "luz_ok": DispositivoHardware(host="192.168.1.40", puerto=8766, relay_id=1),
                "luz_loopback": DispositivoHardware(host="127.0.0.1", puerto=8766, relay_id=1),
                "luz_publica": DispositivoHardware(host="8.8.8.8", puerto=8766, relay_id=1),
                "luz_puerto_api": DispositivoHardware(host="192.168.1.40", puerto=8765, relay_id=1),
                "luz_link_local": DispositivoHardware(host="169.254.1.5", puerto=8766, relay_id=0),
                "luz_relay_mal": DispositivoHardware(host="10.0.0.5", puerto=8766, relay_id=300),
            },
        )
    )

    for cmd in (
        "",
        "echo hola",
        f'"{RAIZ / ".venv" / "Scripts" / "python.exe"}" -m pip --version',
        f"dir {RAIZ}",
    ):
        r_rust, r_py = _ejecutar_en_ambos_motores(
            monkeypatch, lambda c=cmd: perms.validar_comando_terminal(c)
        )
        assert r_rust == r_py, f"Divergencia comando {cmd!r}: {r_rust} vs {r_py}"

    for pkg, gest in (
        ("requests", "pip"),
        ("@types/node", "npm"),
        ("requests; echo x", "pip"),
        ("pkg", "brew"),
        ("", "pip"),
    ):
        r_rust, r_py = _ejecutar_en_ambos_motores(
            monkeypatch, lambda p=pkg, g=gest: perms.validar_paquete(p, g)
        )
        assert r_rust == r_py

    for app in ("", "cmd", "CMD.EXE", r"C:\Windows\System32\cmd.exe", "notepad.exe", "powershell"):
        r_rust, r_py = _ejecutar_en_ambos_motores(
            monkeypatch, lambda a=app: perms.esta_en_lista_negra(a)
        )
        assert r_rust == r_py

    for host, port, env, timeout in (
        ("127.0.0.1", 4455, "ATENEA_OBS_PASSWORD", 3.0),
        ("192.168.1.10", 4455, "ATENEA_OBS_PASSWORD", 3.0),
        ("::1", 4455, "ATENEA_OBS_PASSWORD", 3.0),
        ("127.0.0.1", 0, "ATENEA_OBS_PASSWORD", 3.0),
        ("127.0.0.1", 4455, "1BAD", 3.0),
        ("127.0.0.1", 4455, "ATENEA_OBS_PASSWORD", 60.0),
    ):
        p_obs = Permisos(
            Config(obs_host=host, obs_puerto=port, obs_password_env=env, obs_timeout=timeout)
        )
        r_rust, r_py = _ejecutar_en_ambos_motores(monkeypatch, p_obs.validar_obs)
        assert r_rust == r_py

    for dev in ("luz_ok", "luz_loopback", "luz_publica", "luz_puerto_api", "luz_link_local", "luz_relay_mal", "no_existe"):
        r_rust, r_py = _ejecutar_en_ambos_motores(
            monkeypatch, lambda d=dev: perms.dispositivo_de(d)
        )
        assert r_rust == r_py

    for mac in (None, "AA-BB-CC-DD-EE-FF", "00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff", "01:11:22:33:44:55", "mal"):
        r_rust, r_py = _ejecutar_en_ambos_motores(monkeypatch, lambda m=mac: validar_mac_wol(m))
        assert r_rust == r_py

    for bc, port in (("255.255.255.255", 9), ("192.168.1.255", 9), ("255.255.255.255", 0), ("bad", 9)):
        r_rust, r_py = _ejecutar_en_ambos_motores(
            monkeypatch, lambda b=bc, p=port: validar_config_wol(b, p)
        )
        assert r_rust == r_py


def test_equivalencia_chat_comprobar_y_confirmaciones(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    perms_off = Permisos(Config(carpetas=[tmp_path]))
    perms_on = Permisos(
        Config(
            carpetas=[tmp_path],
            internet_habilitado=True,
            spotify_habilitado=True,
            spotify_client_id="client-123",
            terminal_habilitada=True,
            instalar_software_habilitado=True,
            eliminar_habilitado=True,
            sobrescribir_habilitado=True,
        )
    )

    with alcance_permisos_chat(
        {"leer_archivos": False, "editar_archivos": False, "ejecutar_comandos": False, "investigar_web": False}
    ):
        for acc in ("leer_archivo", "editar_archivo", "ejecutar_terminal", "buscar_internet", "consultar_hora"):
            r_rust, r_py = _ejecutar_en_ambos_motores(
                monkeypatch, lambda a=acc: perms_on.denegacion_chat(a)
            )
            assert r_rust == r_py

    dummy_ruta = SimpleNamespace(ruta=str(tmp_path / "f.txt"), carpeta=str(tmp_path))
    dummy_term = SimpleNamespace(comando="echo ok", cwd=str(tmp_path))
    dummy_pkg = SimpleNamespace(paquete="requests", gestor="pip")
    dummy_cfg_ok = SimpleNamespace(modo="desarrollador")
    dummy_cfg_bad = SimpleNamespace(modo="invalido")

    for perms in (perms_off, perms_on):
        for acc, param in (
            ("leer_archivo", dummy_ruta),
            ("eliminar_archivo", dummy_ruta),
            ("sobrescribir_archivo", dummy_ruta),
            ("spotify_reproducir", None),
            ("buscar_internet", None),
            ("gmail_enviar", None),
            ("instalar_software", None),
            ("ejecutar_terminal", dummy_term),
            ("instalar_paquete", dummy_pkg),
            ("configurar_confirmacion", dummy_cfg_ok),
            ("configurar_confirmacion", dummy_cfg_bad),
        ):
            r_rust, r_py = _ejecutar_en_ambos_motores(
                monkeypatch, lambda pr=perms, a=acc, pm=param: pr.comprobar(a, pm)
            )
            assert r_rust == r_py, f"Divergencia comprobar({acc!r}): {r_rust} vs {r_py}"

    # Confirmaciones (modo normal y desarrollador, N0-N3, acentos y AT-08)
    try:
        for dev_mode in (False, True):
            if dev_mode:
                modo_confirmacion.activar("desarrollador", 5)
            else:
                modo_confirmacion.restablecer()
            for nivel in (Nivel.N0, Nivel.N1, Nivel.N2, Nivel.N3):
                for acc in ("consultar_hora", "abrir_aplicacion", "editar_archivo", "ejecutar_terminal", "instalar_paquete", "gmail_enviar"):
                    for voz in (False, True):
                        r_rust, r_py = _ejecutar_en_ambos_motores(
                            monkeypatch,
                            lambda n=nivel, a=acc, v=voz: perms_off.exige_confirmacion(n, a, origen_voz=v),
                        )
                        assert r_rust == r_py
    finally:
        modo_confirmacion.restablecer()

    for nivel in (Nivel.N0, Nivel.N1, Nivel.N2, Nivel.N3):
        for resp in (None, "", "s", "si", "Sí", "sí!", "si.", "  SI  ", "y", "yes", "n", "no"):
            r_rust, r_py = _ejecutar_en_ambos_motores(
                monkeypatch, lambda n=nivel, rs=resp: perms_off.confirmar(n, rs)
            )
            assert r_rust == r_py, f"Divergencia confirmar({nivel}, {resp!r}): {r_rust} vs {r_py}"

    # Doble confirmacion destructiva coincide con el orquestador
    mod = rust_rules.cargar_modulo()
    assert mod is not None
    assert mod.es_doble_confirmacion("eliminar_archivo") is True
    assert mod.es_doble_confirmacion("sobrescribir_archivo") is True
    assert mod.es_doble_confirmacion("editar_archivo") is False


# ---------------------------------------------------------------------------
# 4. Guardarrailes D30 / C1 / D13
# ---------------------------------------------------------------------------


def test_guardarrailes_d30_tool_registry_y_responder_sin_tool_calls() -> None:
    from brain.conversacion import llm_local
    from core import tool_registry

    tools = tool_registry.generar_tools_openai()
    assert len(tools) > 50
    clases_con_responder = [
        obj
        for _, obj in inspect.getmembers(llm_local, inspect.isclass)
        if hasattr(obj, "responder")
    ]
    assert clases_con_responder, "Debe existir al menos una clase con responder() en llm_local"
    for cls in clases_con_responder:
        sig = inspect.signature(cls.responder)
        assert "tool_calls" not in sig.parameters
        assert "tools" not in sig.parameters
