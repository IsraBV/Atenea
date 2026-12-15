"""Banco controlado de pruebas reales de todas las skills registradas.

Cada caso llama al despacho real ``skills.ejecutar`` con parametros validados
por ``core.schemas``. El entorno esta aislado (tmp_path + LOCALAPPDATA propio)
y solo se sustituyen los bordes externos: procesos, red, audio, GUI y hardware.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import types
import urllib.request
import webbrowser
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from docx import Document
from PIL import Image

import skills
import skills.hardware as hardware
import skills.installer as installer
import skills.obs as obs
import skills.memory as skills_memory
import skills.multimedia as multimedia
import skills.screen_capture as screen_capture
import skills.spotify as spotify
import skills.stream_chat as stream_chat
import skills.stream_mode as stream_mode
import skills.web_research as web_research
from core import autoreparacion, modo_confirmacion, perfiles_qwen, schemas, snapshots
from core.permissions import Config, DispositivoHardware, Permisos
from memory.sqlite_store import Memoria

# Instantánea antes de que las pruebas instalen skills dinámicas en memoria.
REGISTRO_BASE = dict(skills.REGISTRO)

# Casos (accion, parametros). Se validan con el modelo real antes de ejecutar.
CASOS: list[tuple[str, dict[str, Any]]] = [
    ("consultar_hora", {}),
    ("consultar_ram", {}),
    ("consultar_recursos", {"recurso": "ram"}),
    ("leer_chat_stream", {"accion": "leer", "canal": ""}),
    ("mcp_listar_herramientas", {}),
    ("listar_skills_instaladas", {}),
    ("inspeccionar_skill", {"repo_url": "https://github.com/octocat/Hello-World"}),
    ("consultar_capacidades_app", {}),
    ("buscar_en_codigo_app", {"consulta": "VALOR", "max_resultados": 5}),
    ("leer_codigo_app", {"ruta_relativa": "banco.py", "buscar": "VALOR"}),
    ("buscar_en_proyecto", {"consulta": "VALOR", "carpeta": "__PROYECTO__"}),
    ("proponer_autorreparacion", {
        "titulo": "Prueba controlada",
        "que_fallo": "El banco comprueba la propuesta sin aplicarla.",
        "que_hara": "Generar un plan pendiente en un LOCALAPPDATA aislado.",
        "cambios": [{"ruta_relativa": "banco.py", "operacion": "editar",
                     "descripcion": "Cambio de prueba", "buscar": "VALOR = 1",
                     "reemplazo": "VALOR = 3"}],
        "pruebas_validar": [],
    }),
    ("proponer_app", {"app": "Calculadora"}),
    ("abrir_aplicacion", {"app": "banco"}),
    ("control_multimedia", {"accion": "subir_volumen"}),
    ("control_orbe", {"emocion": "azul", "duracion": 5}),
    ("control_avatar", {"accion": "estado"}),
    ("listar_archivos", {"carpeta": "__AUTORIZADA__"}),
    ("leer_archivo", {"ruta": "__ARCHIVO__"}),
    ("recordar", {"clave": "banco_clave", "valor": "banco_valor"}),
    ("consultar_memoria_usuario", {"clave": "banco_clave"}),
    ("olvidar", {"clave": "banco_clave"}),
    ("control_luz", {"estado": "on", "dispositivo": "banco"}),
    ("captura_pantalla", {"guardar_en": "__CAPTURA__"}),
    ("obs_cambiar_escena", {"escena": "Banco"}),
    ("obs_control", {"accion": "toggle_directo"}),
    ("modo_stream", {"accion": "consultar"}),
    ("modo_juego", {"accion": "estado"}),
    ("investigar_y_abrir", {"query": "python", "open_results": False, "tipo": "web"}),
    ("research_and_open", {"query": "python", "open_results": False, "tipo": "web"}),
    ("guardar_nota", {"titulo": "Nota banco", "contenido": "Contenido de prueba"}),
    ("save_note", {"titulo": "Nota banco 2", "contenido": "Contenido de prueba"}),
    ("abrir_pestanas", {"urls": ["http://127.0.0.1:8765/"]}),
    ("open_tabs", {"urls": ["http://127.0.0.1:8765/"]}),
    ("generar_modelo_3d", {"imagen": "__IMAGEN__", "nombre": "banco", "formato": "glb", "abrir_visor": True}),
    ("crear_documento", {"tipo": "word", "titulo": "Banco", "contenido": "Prueba controlada"}),
    ("editar_archivo", {"ruta": "__EDITABLE__", "modo": "agregar", "cambios": "\nAñadido por el banco."}),
    ("wol", {}),
    ("grabar_pantalla", {"accion": "iniciar", "motor": "ffmpeg"}),
    ("spotify_reproducir", {"playlist": "Banco"}),
    ("buscar_internet", {"consulta": "resultado banco hoy"}),
    ("mcp_ejecutar_herramienta", {"herramienta": "eco", "argumentos": {"texto": "hola"}}),
    ("escanear_seguridad", {"accion": "escanear_archivo", "objetivo": "__ARCHIVO__"}),
    ("convertir_documentos", {"origen": "__MARKDOWN__", "accion": "archivo", "destino": "__PDF__", "extension": "pdf"}),
    ("instalar_skill", {"repo_url": "https://github.com/octocat/Hello-World",
                        "nombre": "banco_skill", "categoria": "general",
                        "descripcion": "Skill de prueba del banco"}),
    ("ejecutar_skill", {"skill": "banco_skill", "entrada": "hola", "parametros": {}, "abrir_resultado": False}),
    ("eliminar_archivo", {"ruta": "__BORRAR__"}),
    ("sobrescribir_archivo", {"ruta": "__SOBREESCRIBIR__", "modo": "reemplazar", "cambios": "nuevo contenido"}),
    ("apagar", {}),
    ("suspender", {}),
    ("instalar_software", {"id_winget": "Banco.Banco"}),
    ("ejecutar_terminal", {"comando": "echo banco", "timeout": 10}),
    ("instalar_paquete", {"paquete": "requests", "gestor": "pip"}),
    ("configurar_confirmacion", {"modo": "por_comando", "duracion_minutos": 1}),
    ("ejecutar_autorreparacion", {"plan_id": "__PLAN__", "permiso_explicito": True}),
]

ID = [accion for accion, _ in CASOS]


class _StdinFalso:
    def write(self, _datos: Any) -> None:
        return None

    def flush(self) -> None:
        return None

    def close(self) -> None:
        return None


class _ProcesoFalso:
    def __init__(self) -> None:
        self.returncode: int | None = None
        self.stdin = _StdinFalso()

    def poll(self) -> int | None:
        return self.returncode if self.returncode is not None else None

    def wait(self, timeout: float | None = None) -> int:
        self.returncode = 0
        return 0

    def terminate(self) -> None:
        self.returncode = 0

    def kill(self) -> None:
        self.returncode = 0

    def communicate(self, *_a: Any, **_kw: Any) -> tuple[str, str]:
        return ("OK banco", "")

    def __enter__(self) -> "_ProcesoFalso":
        return self

    def __exit__(self, *_a: Any) -> None:
        return None


class _SocketFalso:
    def __enter__(self) -> "_SocketFalso":
        return self

    def __exit__(self, *_a: Any) -> None:
        return None

    def setsockopt(self, *_a: Any) -> None:
        return None

    def sendto(self, datos: bytes, destino: Any) -> None:
        self.datos = datos
        self.destino = destino


class _WebsocketFalso:
    def __enter__(self) -> "_WebsocketFalso":
        return self

    def __exit__(self, *_a: Any) -> None:
        return None

    def send(self, mensaje: str) -> None:
        self.ultimo_mensaje = mensaje

    def recv(self, timeout: float | None = None) -> str:
        return '{"id":1,"result":{"scenes":[{"sceneName":"Banco"}],"outputActive":true}}'


class _RespuestaFalsa:
    status = 200

    def read(self) -> bytes:
        return b"contenido de prueba"

    def __enter__(self) -> "_RespuestaFalsa":
        return self

    def __exit__(self, *_a: Any) -> None:
        return None


class _GestorMCPFalso:
    def listar_herramientas(self, servidor: str = "") -> list[dict[str, Any]]:
        return [{"name": "eco", "description": "Repite el texto", "servidor_mcp": "banco"}]

    def listar_servidores(self) -> list[dict[str, Any]]:
        return [{"nombre": "banco", "habilitado": True}]

    def ejecutar_herramienta(self, servidor: str, herramienta: str, argumentos: dict[str, Any]) -> dict[str, Any]:
        return {"content": [{"type": "text", "text": str(argumentos.get("texto", ""))}]}


@pytest.fixture
def banco(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    local = tmp_path / "localappdata"
    autorizada = tmp_path / "autorizada"
    salida = tmp_path / "salida"
    instalar = tmp_path / "instaladas"
    raiz_app = tmp_path / "app_root"
    for carpeta in (local, autorizada, salida, instalar, raiz_app):
        carpeta.mkdir(parents=True, exist_ok=True)
    (local / "Atenea").mkdir(exist_ok=True)

    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("ATENEA_BANCO_TOKEN", "token-de-prueba")
    monkeypatch.setattr(snapshots, "DIR_SNAPSHOTS", local / "Atenea" / "snapshots")

    proyecto = autorizada / "proyecto"
    proyecto.mkdir()
    (proyecto / "modelo.py").write_text(
        'class Valor:\n    etiqueta = "VALOR"\n', encoding="utf-8"
    )
    archivo = autorizada / "hola.txt"
    archivo.write_text("Hola desde el banco controlado.", encoding="utf-8")
    editable = autorizada / "editable.txt"
    editable.write_text("linea inicial", encoding="utf-8")
    borrar = autorizada / "borrar.txt"
    borrar.write_text("borrar", encoding="utf-8")
    sobreescribir = autorizada / "sobreescribir.txt"
    sobreescribir.write_text("viejo", encoding="utf-8")
    imagen = autorizada / "imagen.png"
    Image.new("RGB", (16, 16), (30, 60, 90)).save(imagen)
    docx = autorizada / "origen.docx"
    documento = Document()
    documento.add_paragraph("Prueba controlada")
    documento.save(docx)
    markdown = autorizada / "origen.md"
    markdown.write_text("# Banco\nPrueba controlada de conversión.\n", encoding="utf-8")
    captura = salida / "captura.png"
    pdf = salida / "convertido.pdf"

    cfg = Config(
        modo_estricto=False,
        internet_habilitado=True,
        spotify_habilitado=True,
        spotify_client_id="cliente-de-prueba",
        terminal_habilitada=True,
        instalar_software_habilitado=True,
        eliminar_habilitado=True,
        sobrescribir_habilitado=True,
        simular_hardware=True,
        carpetas=[autorizada, salida],
        carpeta_salida=salida,
        apps={"banco": "notepad.exe"},
        wol_mac="00:11:22:33:44:55",
        wol_broadcast="255.255.255.255",
        dispositivos={"banco": DispositivoHardware(
            host="192.168.1.50", puerto=8766, token_env="ATENEA_BANCO_TOKEN",
            relay_id=1, comandos={"ping": {"type": "ping"}},
        )},
    )
    permisos = Permisos(cfg)
    skills_memory.configurar_memoria(Memoria(tmp_path / "memoria.db"))

    # Procesos: nunca se lanza nada real.
    monkeypatch.setattr(subprocess, "run", lambda args, *a, **kw: subprocess.CompletedProcess(args, 0, "OK banco", ""))
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: _ProcesoFalso())
    monkeypatch.setattr(subprocess, "check_output", lambda *a, **kw: "OK banco")
    monkeypatch.setattr(os, "startfile", lambda *_a: None, raising=False)
    monkeypatch.setattr(webbrowser, "open", lambda *_a, **_kw: True)
    monkeypatch.setattr(socket, "socket", lambda *_a, **_kw: _SocketFalso())

    # Red: solo respuestas falsas locales.
    monkeypatch.setattr(urllib.request, "urlopen", lambda *_a, **_kw: _RespuestaFalsa())
    monkeypatch.setattr(spotify, "urlopen", lambda *_a, **_kw: _RespuestaFalsa())

    # GUI: pantalla falsa, sin ventana real.
    pyautogui = types.ModuleType("pyautogui")
    pyautogui.screenshot = lambda: Image.new("RGB", (16, 16), (1, 2, 3))
    pyautogui.size = lambda: (16, 16)
    pyautogui.hotkey = lambda *_a: None
    pyautogui.press = lambda *_a: None
    pyautogui.write = lambda *_a: None
    pyautogui.click = lambda *_a, **_kw: None
    pyautogui.PAUSE = 0
    pyautogui.FAILSAFE = False
    monkeypatch.setitem(sys.modules, "pyautogui", pyautogui)

    # Bordes que tienen protocolo propio.
    monkeypatch.setattr(hardware, "_conectar_websocket", lambda *_a, **_kw: _WebsocketFalso())
    respuesta_obs = {"scenes": [{"sceneName": "Banco"}], "outputActive": True}
    monkeypatch.setattr(screen_capture, "_obs_solicitar", lambda *_a, **_kw: respuesta_obs)
    # skills.obs importó la función directamente: hay que parchear esa copia.
    monkeypatch.setattr(obs, "_obs_solicitar", lambda *_a, **_kw: respuesta_obs)
    monkeypatch.setattr(screen_capture, "_buscar_ffmpeg", lambda: "ffmpeg")

    class _IndicadorFalso:
        def iniciar(self) -> None:
            return None

        def cerrar(self) -> None:
            return None

        def esta_activo(self) -> bool:
            return False

    monkeypatch.setattr(screen_capture, "_IndicadorGrabacion", _IndicadorFalso)
    monkeypatch.setattr(screen_capture, "DIR_CONFIG", tmp_path / "config_banco")
    (tmp_path / "config_banco").mkdir(exist_ok=True)
    (tmp_path / "config_banco" / "allowed_winget.toml").write_text(
        '[winget]\n"Banco.Banco" = "winget"\n', encoding="utf-8"
    )
    which_real = shutil.which
    monkeypatch.setattr(shutil, "which", lambda nombre=None, *a, **kw: (
        "winget" if nombre == "winget" else which_real(nombre, *a, **kw)
    ))

    monkeypatch.setattr(multimedia, "_enviar_appcommand", lambda *_a: True)
    monkeypatch.setattr(multimedia, "_enviar_tecla", lambda *_a: None)
    monkeypatch.setattr(multimedia, "_ventanas_media", lambda: [(1, "Banco")])

    monkeypatch.setattr(spotify, "_token", lambda *_a, **_kw: "token-falso")
    monkeypatch.setattr(spotify, "_http_json", lambda *_a, **_kw: {})
    monkeypatch.setattr(spotify, "reproducir_playlist", lambda nombre, *_a, **_kw: f"Reproducida {nombre} en Spotify")
    monkeypatch.setattr(spotify, "reproducir_cancion", lambda cancion, *_a, **_kw: f"Reproducida {cancion}")
    monkeypatch.setattr(spotify, "agregar_cola", lambda cancion, *_a, **_kw: f"En cola {cancion}")
    monkeypatch.setattr(spotify, "_abrir_uri_local", lambda *_a, **_kw: None)

    monkeypatch.setattr(web_research, "_noticias", lambda *_a, **_kw: [
        {"fecha": "hoy", "titulo": "Banco: resultados de prueba", "fuente": "Banco", "url": "http://127.0.0.1:8765/"}
    ])
    monkeypatch.setattr(web_research, "_cliente_rapido", lambda *_a, **_kw: None)

    import skills.research_and_open as research
    monkeypatch.setattr(research, "buscar_web_ddgs", lambda *_a, **_kw: [
        {"titulo": "Banco en la web", "url": "http://127.0.0.1:8765/", "descripcion": "prueba"}
    ])
    monkeypatch.setattr(research, "buscar_repositorios_github", lambda *_a, **_kw: [])
    monkeypatch.setattr(research, "_cliente_llm", lambda: None)
    monkeypatch.setattr(research, "abrir_pestanas", lambda *_a, **_kw: 2)

    monkeypatch.setattr(perfiles_qwen, "aplicar", lambda *_a, **_kw: True)
    monkeypatch.setattr(perfiles_qwen, "estado", lambda: {"en_juego": False, "perfil": "trabajo", "servidor_listo": True})
    monkeypatch.setattr(modo_confirmacion, "activar", lambda modo, minutos: {
        "activo": modo == "desarrollador", "segundos_restantes": minutos * 60,
    })

    import core.mcp_client as mcp_client
    monkeypatch.setattr(mcp_client, "obtener_gestor_mcp", lambda: _GestorMCPFalso())

    import skills.antivirus as antivirus
    monkeypatch.setattr(antivirus, "ejecutar_defender_cli", lambda *_a, **_kw: (0, "sin amenazas"))
    monkeypatch.setattr(antivirus, "inspeccionar_sistema", lambda: {"estado": "ok"})

    # Skills instaladas:Raíz temporal para no tocar skills/instaladas reales.
    monkeypatch.setattr(installer, "DIR_SKILLS_INSTALADAS", instalar)
    monkeypatch.setattr(installer, "MANIFESTO_SKILLS", instalar / "manifest.json")
    monkeypatch.setattr(installer, "_instalar_dependencias_skill", lambda *_a, **_kw: {"ok": True})
    import skills.dynamic_runner as dynamic_runner
    monkeypatch.setattr(dynamic_runner, "DIR_SKILLS_INSTALADAS", instalar)
    monkeypatch.setattr(dynamic_runner, "DIR_DESCARGAS", salida)
    skill_dir = instalar / "banco_skill"
    skill_dir.mkdir(exist_ok=True)
    (skill_dir / "adapter.py").write_text("print('{}')\n", encoding="utf-8")
    (instalar / "manifest.json").write_text(json.dumps({"version": "1.0", "skills": {}}), encoding="utf-8")
    repo = tmp_path / "repo_inspeccion"
    repo.mkdir(exist_ok=True)
    (repo / "README.md").write_text("# Banco skill\nHerramienta de prueba.\n", encoding="utf-8")
    monkeypatch.setattr(installer, "_clonar_o_inspeccionar", lambda *_a, **_kw: repo)

    import skills.modelo_3d as modelo_3d
    monkeypatch.setattr(modelo_3d, "RUTA_DESCARGAS_DEFAULT", salida)
    monkeypatch.setattr(modelo_3d, "abrir_visor_3d_local", lambda *_a, **_kw: True)

    # Autorreparación: plan real dentro de una raíz temporal.
    monkeypatch.setattr(autoreparacion, "RAIZ_APP", raiz_app)
    (raiz_app / "banco.py").write_text("VALOR = 1\n", encoding="utf-8")
    plan = autoreparacion.proponer_plan(
        titulo="Banco autorreparacion",
        que_fallo="Prueba controlada del motor.",
        que_hara="Cambiar VALOR a 2 en un archivo temporal.",
        cambios=[{"ruta_relativa": "banco.py", "operacion": "editar",
                  "descripcion": "Cambiar el valor", "buscar": "VALOR = 1", "reemplazo": "VALOR = 2"}],
        pruebas_validar=[],
        raiz=raiz_app,
    )
    import core.integrity as integrity
    monkeypatch.setattr(integrity, "guardar_manifiesto", lambda *_a, **_kw: {})
    stream_chat.registrar_mensaje_chat("banco", "Hola desde el banco")

    marcadores = {
        "__AUTORIZADA__": str(autorizada),
        "__PROYECTO__": str(proyecto),
        "__ARCHIVO__": str(archivo),
        "__CAPTURA__": str(captura),
        "__IMAGEN__": str(imagen),
        "__EDITABLE__": str(editable),
        "__BORRAR__": str(borrar),
        "__SOBREESCRIBIR__": str(sobreescribir),
        "__DOCX__": str(docx),
        "__MARKDOWN__": str(markdown),
        "__PDF__": str(pdf),
        "__PLAN__": plan.plan_id,
    }

    yield SimpleNamespace(
        tmp_path=tmp_path, permisos=permisos, marcadores=marcadores,
        autorizada=autorizada, salida=salida, raiz_app=raiz_app, plan=plan,
    )

    # El grabador queda detenido antes de que corra el atexit real.
    try:
        screen_capture.detener_grabacion_activa()
    except Exception:
        pass


def _sustituir(parametros: dict[str, Any], marcadores: dict[str, str]) -> dict[str, Any]:
    salida: dict[str, Any] = {}
    for clave, valor in parametros.items():
        if isinstance(valor, str) and valor in marcadores:
            salida[clave] = marcadores[valor]
        elif isinstance(valor, list):
            salida[clave] = [
                marcadores.get(item, item) if isinstance(item, str) else item for item in valor
            ]
        else:
            salida[clave] = valor
    return salida


def _comprobar(resultado: Any, accion: str) -> None:
    if isinstance(resultado, dict):
        texto = json.dumps(resultado, ensure_ascii=False, default=str)
        estado = str(resultado.get("status") or resultado.get("estado") or "").lower()
        assert estado not in {"error", "fallo", "revertido", "denegada"}, f"{accion}: {texto}"
        assert resultado.get("ok", True) is not False, f"{accion}: {texto}"
    else:
        texto = str(resultado)
    assert texto.strip(), f"{accion}: resultado vacío"
    bajo = texto.lower()
    for marca in ("traceback", "no se pudo", "no pude", "error al", "exception"):
        assert marca not in bajo, f"{accion}: respuesta de fallo: {texto}"


@pytest.mark.parametrize("accion,parametros", CASOS, ids=ID)
def test_skill_se_ejecuta_de_verdad_en_entorno_controlado(banco: SimpleNamespace, accion: str, parametros: dict[str, Any]) -> None:
    crudos = _sustituir(parametros, banco.marcadores)
    validados = schemas.validar(accion, crudos)
    resultado = skills.ejecutar(accion, validados, banco.permisos)
    _comprobar(resultado, accion)


def test_catalogo_y_registro_estan_sincronizados() -> None:
    """Toda accion del catalogo tiene modelo; toda skill publica esta en el catalogo."""
    from skills.installer import _cargar_manifiesto

    dinamicas = set(_cargar_manifiesto().get("skills", {}).keys())
    for accion in schemas.ACCIONES:
        assert accion in schemas.MODELOS, f"{accion} sin modelo de parametros"
    for accion in REGISTRO_BASE:
        if accion.startswith("skill_") or accion in dinamicas:
            continue
        assert accion in schemas.ACCIONES, f"skill {accion} no es ejecutable desde el orquestador"


def test_ejecutar_autorreparacion_exige_permiso_explicito(banco: SimpleNamespace) -> None:
    plan_id = banco.marcadores["__PLAN__"]
    parametros = schemas.validar("ejecutar_autorreparacion", {
        "plan_id": plan_id, "permiso_explicito": False,
    })
    resultado = skills.ejecutar("ejecutar_autorreparacion", parametros, banco.permisos)
    assert resultado["status"] == "error"
    assert resultado.get("ok") is False
    assert "permiso" in resultado["error"].lower()
    assert (banco.raiz_app / "banco.py").read_text(encoding="utf-8") == "VALOR = 1\n"


def test_la_autorreparacion_aplicada_quedo_validada(banco: SimpleNamespace) -> None:
    parametros = schemas.validar("ejecutar_autorreparacion", {
        "plan_id": banco.plan.plan_id, "permiso_explicito": True,
    })
    resultado = skills.ejecutar("ejecutar_autorreparacion", parametros, banco.permisos)
    assert resultado["estado"] == "completado", resultado
    assert "VALOR = 2" in (banco.raiz_app / "banco.py").read_text(encoding="utf-8")
    plan = autoreparacion.cargar_plan(banco.plan.plan_id)
    assert plan is not None
    assert plan.estado == "completado"
