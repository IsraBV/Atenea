"""Contrato de acciones de Atenea (secciones 6.1 a 6.3 del Documento Maestro V5.0).

El cerebro solo PROPONE; el orquestador valida con estos modelos y decide.
Las reglas de seguridad viven en el orquestador y en el motor de permisos,
nunca en el prompt (decision C1).
"""
from __future__ import annotations

import re
import unicodedata
from enum import IntEnum
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core import estado_orbe, rust_rules


class Nivel(IntEnum):
    N0 = 0  # informativo
    N1 = 1  # bajo
    N2 = 2  # medio
    N3 = 3  # critico


# Accion -> nivel de riesgo. Fuente unica de verdad; el orquestador la consulta.
ACCIONES: dict[str, Nivel] = {
    "consultar_hora": Nivel.N0,
    "consultar_ram": Nivel.N0,
    "consultar_recursos": Nivel.N0,
    "conversacion": Nivel.N0,
    "abrir_aplicacion": Nivel.N1,
    "control_multimedia": Nivel.N1,
    "control_youtube": Nivel.N1,
    # Leer un video es solo descarga temporal y vision local: no modifica la PC.
    "analizar_video": Nivel.N1,
    "control_discord_escritorio": Nivel.N2,
    # Cambiar el color de tu propia esfera o apariencia del avatar es solo visual: no toca la PC.
    "control_orbe": Nivel.N0,
    "control_avatar": Nivel.N0,
    "proponer_app": Nivel.N0,
    "listar_archivos": Nivel.N1,
    "leer_archivo": Nivel.N1,
    "buscar_en_archivos": Nivel.N1,
    "buscar_archivos": Nivel.N1,
    "git_inspeccionar": Nivel.N1,
    "git_operar": Nivel.N2,
    "verificar_codigo_proyecto": Nivel.N1,
    "explorar_repositorio": Nivel.N1,
    "abrir_en_vscode": Nivel.N1,
    "delegar_subtarea": Nivel.N1,
    "actualizar_plan": Nivel.N0,
    "buscar_memoria_profunda": Nivel.N1,
    "programar_tarea": Nivel.N2,
    "listar_tareas_programadas": Nivel.N0,
    "cancelar_tarea_programada": Nivel.N1,
    "leer_portapapeles": Nivel.N1,
    "copiar_portapapeles": Nivel.N1,
    "dispositivos_estado": Nivel.N0,
    "dispositivos_control": Nivel.N1,
    "ver_proceso_fondo": Nivel.N1,
    "detener_proceso_fondo": Nivel.N2,
    "iniciar_proceso_fondo": Nivel.N3,
    "buscar_en_proyecto": Nivel.N1,
    "analizar_proyecto": Nivel.N1,
    "consultar_aprendizaje_programacion": Nivel.N0,
    "control_luz": Nivel.N1,
    "captura_pantalla": Nivel.N1,
    "inspeccionar_ui": Nivel.N1,
    "recordar": Nivel.N1,
    "consultar_memoria_usuario": Nivel.N1,
    "olvidar": Nivel.N1,
    "crear_documento": Nivel.N2,
    "editar_archivo": Nivel.N2,
    "wol": Nivel.N2,
    "buscar_internet": Nivel.N2,
    "investigar_programacion": Nivel.N2,
    "grabar_pantalla": Nivel.N2,
    "spotify_reproducir": Nivel.N1,
    "obs_cambiar_escena": Nivel.N1,
    "obs_control": Nivel.N1,
    "modo_stream": Nivel.N1,
    "modo_juego": Nivel.N1,
    "leer_chat_stream": Nivel.N0,
    "investigar_y_abrir": Nivel.N1,
    "research_and_open": Nivel.N1,
    "guardar_nota": Nivel.N1,
    "save_note": Nivel.N1,
    "abrir_pestanas": Nivel.N1,
    "open_tabs": Nivel.N1,
    "navegar_navegador": Nivel.N1,
    "leer_pagina_navegador": Nivel.N1,
    "interactuar_pagina_navegador": Nivel.N2,
    "desambiguar": Nivel.N0,
    "mcp_listar_herramientas": Nivel.N0,
    "mcp_ejecutar_herramienta": Nivel.N2,
    "gmail_buscar": Nivel.N1,
    "gmail_leer": Nivel.N1,
    "gmail_enviar": Nivel.N3,
    "eliminar_archivo": Nivel.N3,
    "sobrescribir_archivo": Nivel.N3,
    "suspender": Nivel.N3,
    "apagar": Nivel.N3,
    "instalar_software": Nivel.N3,
    "ejecutar_terminal": Nivel.N3,
    "instalar_paquete": Nivel.N3,
    "aplicar_cambios_proyecto": Nivel.N3,
    "ejecutar_pruebas_proyecto": Nivel.N3,
    "revertir_cambios_proyecto": Nivel.N3,
    "guardar_aprendizaje_programacion": Nivel.N2,
    "verificar_aprendizaje_programacion": Nivel.N3,
    "generar_resumen_aprendizaje": Nivel.N1,
    "configurar_confirmacion": Nivel.N3,
    "escanear_seguridad": Nivel.N2,
    # Ingenieria inversa defensiva: solo lectura, nunca ejecuta el objetivo.
    "analizar_ingenieria_inversa": Nivel.N2,
    "convertir_documentos": Nivel.N2,
    "instalar_skill": Nivel.N2,
    "inspeccionar_skill": Nivel.N0,
    "listar_skills_instaladas": Nivel.N0,
    "consultar_capacidades_app": Nivel.N0,
    "buscar_en_codigo_app": Nivel.N0,
    "leer_codigo_app": Nivel.N0,
    "proponer_autorreparacion": Nivel.N0,
    "ejecutar_autorreparacion": Nivel.N3,
    "generar_modelo_3d": Nivel.N1,
    "ejecutar_skill": Nivel.N2,
}


def _cargar_skills_dinamicas() -> list[str] | None:
    try:
        from skills.installer import _cargar_manifiesto

        man = _cargar_manifiesto()
        skills = man.get("skills", {})
        if isinstance(skills, dict):
            return list(skills.keys())
    except Exception:
        pass
    return None


def _nivel_de_python(accion: str) -> Nivel:
    """Implementacion Python pura de nivel_de (fuente de fallback y equivalencia)."""
    if accion in ACCIONES:
        return ACCIONES[accion]
    skills = _cargar_skills_dinamicas()
    if skills is not None:
        limpio = accion.removeprefix("skill_")
        if limpio in skills:
            return Nivel.N2
    return ACCIONES[accion]


def nivel_de(accion: str) -> Nivel:
    """Devuelve el nivel de una accion. Una accion desconocida lanza KeyError (se rechaza)."""
    if rust_rules.debe_usar_rust_en_propuesta():
        skills = None if accion in ACCIONES else _cargar_skills_dinamicas()
        nivel_int = rust_rules.nivel_de_rust(ACCIONES, MODELOS, accion, skills)
        if nivel_int is not None:
            return Nivel(nivel_int)
    return _nivel_de_python(accion)


class _Parametros(BaseModel):
    """Base de todos los parametros: rechaza campos extra (AT-06)."""

    model_config = ConfigDict(extra="forbid")


class SinParametros(_Parametros):
    pass


class ParamConsultarRecursos(_Parametros):
    recurso: Literal["ram", "cpu", "gpu", "vram"]


class ParamAbrirAplicacion(_Parametros):
    app: str = Field(min_length=1, max_length=64)
    argumento: str | list[str] = Field(default="")


class ParamControlMultimedia(_Parametros):
    accion: Literal[
        "subir_volumen",
        "bajar_volumen",
        "fijar_volumen",
        "silenciar",
        "pausar",
        "reanudar",
        "siguiente",
        "anterior",
    ]
    nivel: int | None = Field(default=None, ge=0, le=100)
    # Reproductor al que va dirigida la orden. "" = sin objetivo explícito: la
    # skill decide por la ventana en primer plano o pide aclaración.
    app: Literal["", "spotify", "video"] = ""

    @field_validator("nivel", mode="before")
    @classmethod
    def _limpiar_nivel(cls, v: Any) -> int | None:
        if v is None or v == "":
            return None
        try:
            return int(v)
        except Exception:
            return None

    @field_validator("app", mode="before")
    @classmethod
    def _limpiar_app_multimedia(cls, v: Any) -> str:
        texto = "".join(
            c
            for c in unicodedata.normalize("NFKD", str(v or "").strip().lower())
            if not unicodedata.combining(c)
        )
        if re.search(r"spotify|musica|cancion|playlist|audio", texto):
            return "spotify"
        if re.search(
            r"video|youtube|netflix|twitch|pelicula|serie|navegador|chrome|edge", texto
        ):
            return "video"
        return ""


class ParamControlYouTube(_Parametros):
    accion: Literal["buscar", "reproducir"]
    consulta: str = Field(min_length=1, max_length=200)
    navegador: Literal["edge", "brave"] = "edge"

    @field_validator("navegador", mode="before")
    @classmethod
    def _normalizar_navegador_youtube(cls, valor: Any) -> str:
        return str(valor or "edge").strip().lower()

    @field_validator("consulta", mode="before")
    @classmethod
    def _limpiar_consulta_youtube(cls, valor: Any) -> str:
        consulta = str(valor or "").strip()
        if not consulta or any(ord(caracter) < 32 for caracter in consulta):
            raise ValueError("Indica una búsqueda de YouTube válida.")
        return consulta


class ParamAnalizarVideo(_Parametros):
    """Link de video a analizar. Vacío = usar el último link del chat."""

    url: str = Field(default="", max_length=2000)
    enfoque: str = Field(default="", max_length=500)

    @field_validator("url", mode="before")
    @classmethod
    def _validar_url_video(cls, valor: Any) -> str:
        url = str(valor or "").strip()
        if not url:
            return ""
        partes = urlsplit(url)
        if partes.scheme not in ("http", "https") or not partes.netloc:
            raise ValueError("El link del video debe empezar con http:// o https://.")
        return url

    @field_validator("enfoque", mode="before")
    @classmethod
    def _limpiar_enfoque_video(cls, valor: Any) -> str:
        return " ".join(str(valor or "").split())[:500]


class ParamControlDiscordEscritorio(_Parametros):
    accion: Literal["alternar_microfono", "alternar_sordera"]


class ParamControlOrbe(_Parametros):
    """Color, posición, tamaño y visibilidad de la esfera de Atenea."""

    emocion: str = Field(default="", max_length=40)
    duracion: int = Field(default=30, ge=0, le=600)
    posicion: str = Field(default="", max_length=40)
    tamano: int | str = Field(default="")
    flotante: bool | None = Field(default=None)
    dx: float | None = Field(default=None)
    dy: float | None = Field(default=None)
    deriva: bool | None = Field(default=None)
    respuesta_directa: str = Field(default="", max_length=300)

    @field_validator("emocion", mode="before")
    @classmethod
    def _limpiar_emocion_orbe(cls, v: Any) -> str:
        valor = str(v or "").strip().lower()
        if not valor:
            return ""
        if estado_orbe._sin_acentos(valor) in ("automatico", "auto", "normal"):
            return "automatico"
        clave = estado_orbe.resolver_emocion(valor)
        if not clave or clave == "automatico":
            raise ValueError("color de orbe no reconocido")
        return clave

    @field_validator("duracion", mode="before")
    @classmethod
    def _limpiar_duracion_orbe(cls, v: Any) -> int:
        if v is None or v == "":
            return 30
        if isinstance(v, str):
            return estado_orbe.duracion_en_texto(v) or 30
        try:
            return min(600, max(0, int(v)))
        except Exception:
            return 30

    @field_validator("posicion", mode="before")
    @classmethod
    def _limpiar_posicion_orbe(cls, v: Any) -> str:
        valor = str(v or "").strip()
        if not valor:
            return ""
        pos = estado_orbe.resolver_posicion(valor)
        if not pos:
            raise ValueError("posición de orbe no reconocida")
        return pos

    @field_validator("tamano", mode="before")
    @classmethod
    def _limpiar_tamano_orbe(cls, v: Any) -> int | str:
        if v is None or v == "" or v == 0:
            return ""
        px = estado_orbe.resolver_tamano(v)
        if px <= 0:
            raise ValueError("tamaño de orbe no reconocido")
        return px

    @model_validator(mode="after")
    def _al_menos_un_cambio(self) -> ParamControlOrbe:
        if (
            not self.emocion
            and not self.posicion
            and not self.tamano
            and self.flotante is None
            and self.dx is None
            and self.dy is None
            and self.deriva is None
        ):
            raise ValueError("indica color, posición, tamaño o visibilidad del orbe")
        return self


class ParamSpotifyReproducir(_Parametros):
    playlist: str | None = Field(default="", max_length=120)
    cancion: str | None = Field(default="", max_length=200)
    artista: str | None = Field(default="", max_length=120)
    cola: bool = Field(default=False)
    solo_abrir: bool = Field(default=False)
    buscar: bool = Field(default=False)
    opcion: str | None = Field(default="", max_length=200)

    @field_validator("playlist", "cancion", "artista", "opcion", mode="before")
    @classmethod
    def _convertir_none_a_str(cls, v: Any) -> str:
        if v is None:
            return ""
        return str(v)


class ParamProponerApp(_Parametros):
    app: str = Field(min_length=1, max_length=64)


class ParamCarpeta(_Parametros):
    carpeta: str = Field(min_length=1)


class ParamRuta(_Parametros):
    ruta: str = Field(min_length=1)


class ParamLeerArchivo(_Parametros):
    ruta: str = Field(min_length=1)
    inicio_linea: int | None = Field(default=None, ge=1)
    fin_linea: int | None = Field(default=None, ge=1)


class ParamBuscarEnArchivos(_Parametros):
    carpeta: str = Field(min_length=1)
    patron: str = Field(min_length=1, max_length=200)
    glob: str = Field(default="", max_length=80)
    max_resultados: int = Field(default=30, ge=1, le=100)


class ParamBuscarArchivos(_Parametros):
    carpeta: str = Field(min_length=1)
    patron: str = Field(default="*", min_length=1, max_length=120)
    max_resultados: int = Field(default=50, ge=1, le=200)


class ParamGitInspeccionar(_Parametros):
    carpeta: str = Field(min_length=1, max_length=500)
    accion: Literal["status", "diff", "diff_completo", "log", "branches"] = "status"
    archivo: str = Field(default="", max_length=300)
    limite: int = Field(default=15, ge=1, le=50)


class ParamVerificarCodigoProyecto(_Parametros):
    carpeta: str = Field(min_length=1, max_length=500)
    herramienta: Literal["auto", "ruff", "mypy", "pyright", "tsc", "eslint", "cargo_check", "py_compile"] = "auto"


class ParamExplorarRepositorio(_Parametros):
    carpeta: str = Field(min_length=1, max_length=500)
    objetivo: str = Field(default="", max_length=400)
    max_archivos: int = Field(default=8, ge=1, le=15)


class ParamIniciarProcesoFondo(_Parametros):
    comando: str = Field(min_length=1, max_length=1000)
    cwd: str = Field(default="", max_length=500)


class ParamVerProcesoFondo(_Parametros):
    id_proceso: str = Field(default="", max_length=32)
    lineas: int = Field(default=60, ge=1, le=300)


class ParamDetenerProcesoFondo(_Parametros):
    id_proceso: str = Field(min_length=1, max_length=32)


class ParamPasoPlan(_Parametros):
    titulo: str = Field(min_length=1, max_length=140)
    estado: Literal["pendiente", "en_curso", "listo", "error", "omitido"] = "pendiente"


class ParamActualizarPlan(_Parametros):
    pasos: list[ParamPasoPlan] = Field(min_length=1, max_length=12)


class ParamGitOperar(_Parametros):
    carpeta: str = Field(min_length=1, max_length=500)
    accion: Literal["commit", "crear_rama", "cambiar_rama", "stash", "stash_pop"]
    mensaje: str = Field(default="", max_length=300)
    archivos: list[str] = Field(default_factory=list, max_length=40)
    rama: str = Field(default="", max_length=80)


class ParamDelegarSubtarea(_Parametros):
    objetivo: str = Field(min_length=3, max_length=500)
    carpeta: str = Field(default="", max_length=500)
    max_archivos: int = Field(default=8, ge=1, le=12)


class ParamBuscarMemoriaProfunda(_Parametros):
    consulta: str = Field(min_length=1, max_length=200)
    limite: int = Field(default=10, ge=1, le=30)


class ParamProgramarTarea(_Parametros):
    titulo: str = Field(min_length=1, max_length=140)
    instruccion: str = Field(min_length=1, max_length=1000)
    en_minutos: int | None = Field(default=None, ge=1, le=43200)
    cada_minutos: int | None = Field(default=None, ge=1, le=43200)
    hora_diaria: str = Field(default="", pattern=r"^$|^\d{1,2}:\d{2}$")


class ParamCancelarTarea(_Parametros):
    id_tarea: str = Field(min_length=1, max_length=32)


class ParamCopiarPortapapeles(_Parametros):
    texto: str = Field(min_length=1, max_length=50_000)


class ParamAbrirEnVscode(_Parametros):
    ruta: str = Field(min_length=1, max_length=500)
    linea: int | None = Field(default=None, ge=1)
    columna: int | None = Field(default=None, ge=1)


class ParamCrearDocumento(_Parametros):
    tipo: Literal["word", "latex", "pdf"] = "word"
    titulo: str = Field(default="documento", min_length=1, max_length=200)
    contenido: str = ""
    documentos: list[dict[str, Any]] | None = None


class ParamEditarArchivo(_Parametros):
    ruta: str = Field(min_length=1)
    cambios: str = ""
    # agregar conserva el comportamiento histórico; reemplazar sustituye el
    # archivo completo y buscar sustituye un bloque literal (todo=False: solo
    # la primera aparición). Siempre con snapshot previo.
    modo: Literal["agregar", "reemplazar", "buscar"] = "agregar"
    buscar: str = ""
    reemplazar: str = ""
    todo: bool = True


class ParamControlLuz(_Parametros):
    estado: Literal["on", "off"]
    dispositivo: str | None = None


class ParamControlAvatar(_Parametros):
    accion: Literal[
        "cambiar_ropa",
        "expresion",
        "gesto",
        "animacion",
        "listar_ropa",
        "reset_ropa",
        "estado",
    ] = "estado"
    prenda: str = Field(default="", max_length=160)
    emocion: str = Field(default="", max_length=60)
    gesto: str = Field(default="", max_length=60)
    animacion: str = Field(default="", max_length=200)


class ParamEnergia(_Parametros):
    comando: Literal["wol", "suspend", "shutdown"]


class ParamInstalarSoftware(_Parametros):
    id_winget: str = Field(min_length=1)
    alcance: Literal["usuario", "sistema"] = "usuario"
    componente: Literal["", "vc_tools"] = ""


class ParamEjecutarTerminal(_Parametros):
    comando: str = Field(min_length=1, max_length=8000)
    cwd: str = ""
    timeout: int = Field(default=120, ge=1, le=600)


class ParamInstalarPaquete(_Parametros):
    paquete: str = Field(min_length=1, max_length=200)
    gestor: Literal["pip", "winget", "npm"] = "pip"
    extra: str = Field(default="", max_length=300)


class ParamConfigurarConfirmacion(_Parametros):
    modo: Literal["por_comando", "desarrollador"]
    duracion_minutos: int = Field(default=30, ge=1, le=60)


class ParamBuscarInternet(_Parametros):
    consulta: str = Field(min_length=1)


class ParamInvestigarProgramacion(_Parametros):
    consulta: str = Field(min_length=3, max_length=300)
    max_resultados: int = Field(default=5, ge=2, le=8)


class ParamCapturaPantalla(_Parametros):
    guardar_en: str = Field(min_length=1)


class ParamInspeccionarUi(_Parametros):
    """Inspecci?n de UI de Windows por accesibilidad (UIA), sin captura de imagen."""

    modo: Literal["ventanas", "arbol"] = "ventanas"
    filtro: str = Field(default="", max_length=120)
    profundidad: int = Field(default=4, ge=1, le=8)
    max_hijos: int = Field(default=40, ge=5, le=120)
    max_ventanas: int = Field(default=12, ge=1, le=30)
    solo_interactivos: bool = True


class ParamGrabarPantalla(_Parametros):
    accion: Literal["iniciar", "detener"]
    # ffmpeg es el motor por defecto; obs usa la API WebSocket local (H7).
    motor: Literal["ffmpeg", "obs"] = "ffmpeg"


class ParamMemoria(_Parametros):
    clave: str = Field(min_length=1)
    valor: str | None = None


class ParamClave(_Parametros):
    clave: str = Field(default="", max_length=200)


class ParamConversacion(_Parametros):
    texto: str = ""
    respuesta_directa: str = ""


class ParamObsCambiarEscena(_Parametros):
    escena: str = Field(min_length=1, max_length=100)


class ParamObsControl(_Parametros):
    accion: Literal[
        "cambiar_escena",
        "iniciar_directo",
        "detener_directo",
        "iniciar_grabacion",
        "detener_grabacion",
        "toggle_directo",
        "toggle_grabacion",
    ]
    escena: str = Field(default="", max_length=100)


class ParamChatStream(_Parametros):
    canal: str = Field(default="", max_length=100)
    responder: bool = Field(default=False)
    pregunta: str = Field(default="", max_length=200)
    accion: Literal["leer", "responder", "conectar"] = "leer"


class ParamModoStream(_Parametros):
    accion: Literal["ejecutar", "programar", "consultar", "iniciar", "detener"] = "ejecutar"
    apps: list[str] = Field(default_factory=list)
    escena: str = Field(default="", max_length=100)
    detalles: str = Field(default="", max_length=300)


class ParamModoJuego(_Parametros):
    accion: Literal["activar", "desactivar", "ejecutar", "salir", "estado", "consultar"] = "activar"


class ParamInvestigarYAbrir(_Parametros):
    query: str = Field(min_length=1, max_length=300)
    open_results: bool = Field(default=True)
    max_results: int = Field(default=3, ge=1, le=10)
    tipo: Literal["auto", "github", "web"] = "auto"

    @field_validator("open_results", mode="before")
    @classmethod
    def _coercer_open_results(cls, v: Any) -> Any:
        if isinstance(v, int) and not isinstance(v, bool):
            return v > 0
        return v


class ParamGuardarNota(_Parametros):
    titulo: str = Field(min_length=1, max_length=200)
    contenido: str = Field(min_length=1, max_length=5000)


class ParamGmailBuscar(_Parametros):
    consulta: str = Field(default="", max_length=500)
    max_resultados: int = Field(default=10, ge=1, le=10)

    @field_validator("consulta")
    @classmethod
    def _validar_consulta_gmail(cls, valor: str) -> str:
        consulta = str(valor or "").strip()
        if any(ord(caracter) < 32 for caracter in consulta):
            raise ValueError("La búsqueda de Gmail contiene caracteres no permitidos.")
        return consulta


class ParamGmailLeer(_Parametros):
    mensaje_id: str = Field(min_length=1, max_length=256, pattern=r"^[A-Za-z0-9_-]+$")


class ParamGmailEnviar(_Parametros):
    destinatario: str = Field(min_length=3, max_length=254)
    asunto: str = Field(min_length=1, max_length=200)
    cuerpo: str = Field(min_length=1, max_length=8000)

    @field_validator("destinatario")
    @classmethod
    def _validar_destinatario_gmail(cls, valor: str) -> str:
        destinatario = str(valor or "").strip()
        if not re.fullmatch(
            r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*@"
            r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}",
            destinatario,
        ):
            raise ValueError("Indica una sola dirección de correo válida.")
        return destinatario

    @field_validator("asunto")
    @classmethod
    def _validar_asunto_gmail(cls, valor: str) -> str:
        asunto = str(valor or "").strip()
        if any(caracter in asunto for caracter in "\r\n"):
            raise ValueError("El asunto no puede contener saltos de línea.")
        return asunto

    @field_validator("cuerpo")
    @classmethod
    def _validar_cuerpo_gmail(cls, valor: str) -> str:
        cuerpo = str(valor or "")
        if not cuerpo.strip():
            raise ValueError("El cuerpo del correo no puede estar vacío.")
        return cuerpo


class ParamAbrirPestanas(_Parametros):
    urls: list[str] = Field(min_length=1)


def _validar_url_http(valor: str) -> str:
    url = str(valor or "").strip()
    try:
        partes = urlsplit(url)
        _ = partes.port
    except ValueError as exc:
        raise ValueError("La URL no es válida.") from exc
    if (
        partes.scheme.lower() not in {"http", "https"}
        or not partes.hostname
        or partes.username is not None
        or partes.password is not None
        or any(c in url for c in "\r\n")
    ):
        raise ValueError("La URL debe usar HTTP o HTTPS y no incluir credenciales.")
    return url


class ParamNavegarNavegador(_Parametros):
    navegador: Literal["edge", "brave"] = "edge"
    url: str = Field(min_length=1, max_length=2048)

    @field_validator("navegador", mode="before")
    @classmethod
    def _normalizar_navegador(cls, valor: Any) -> str:
        return str(valor or "edge").strip().lower()

    @field_validator("url")
    @classmethod
    def _validar_url(cls, valor: str) -> str:
        return _validar_url_http(valor)


class ParamLeerPaginaNavegador(_Parametros):
    navegador: Literal["edge", "brave"] = "edge"

    @field_validator("navegador", mode="before")
    @classmethod
    def _normalizar_navegador(cls, valor: Any) -> str:
        return str(valor or "edge").strip().lower()


class ParamInteractuarPaginaNavegador(_Parametros):
    navegador: Literal["edge", "brave"] = "edge"
    accion: Literal["clic_boton", "clic_enlace", "escribir"]
    objetivo: str = Field(min_length=1, max_length=160)
    texto: str | None = Field(default=None, max_length=2000)

    @field_validator("navegador", mode="before")
    @classmethod
    def _normalizar_navegador(cls, valor: Any) -> str:
        return str(valor or "edge").strip().lower()

    @field_validator("objetivo")
    @classmethod
    def _normalizar_objetivo(cls, valor: str) -> str:
        return valor.strip()

    @model_validator(mode="after")
    def _validar_texto_accion(self) -> ParamInteractuarPaginaNavegador:
        if self.accion == "escribir" and self.texto is None:
            raise ValueError("La acción escribir requiere el campo texto.")
        if self.accion != "escribir" and self.texto is not None:
            raise ValueError("El campo texto solo aplica a la acción escribir.")
        if not self.objetivo:
            raise ValueError("Indica el nombre accesible del elemento web.")
        return self


class ParamDesambiguar(_Parametros):
    texto: str = ""
    pregunta: str = Field(default="¿Es un comando para la PC o solo me estás platicando?")


class ParamMcpListarHerramientas(_Parametros):
    servidor: str = Field(default="")


class ParamMcpEjecutarHerramienta(_Parametros):
    herramienta: str = Field(min_length=1, max_length=120)
    servidor: str = Field(default="")
    argumentos: dict[str, Any] = Field(default_factory=dict)


class ParamSeguridadAntivirus(_Parametros):
    accion: Literal[
        "escanear_archivo",
        "escanear_carpeta",
        "escanear_secretos",
        "auditar_dependencias",
        "inspeccionar_sistema",
        "defensa_activa",
    ] = "escanear_archivo"
    objetivo: str = Field(default="")
    tipo_defensa: Literal["", "bloquear_ip", "terminar_proceso", "aislar_red"] = ""
    opciones: dict[str, Any] = Field(default_factory=dict)


class ParamAnalizarIngenieriaInversa(_Parametros):
    """Analisis estatico defensivo: identifica y describe, nunca ejecuta."""

    accion: Literal[
        "analizar_binario",
        "desensamblar_binario",
        "indicadores",
        "inventariar_torrent",
        "inventariar_zip",
        "inspeccionar_modelo",
        "inspeccionar_sqlite",
        "inspeccionar_asar",
        "inspeccionar_apk_jar",
        "inspeccionar_web",
        "cuarentena",
        "auditar_proyecto_portabilidad",
        "estado_motor",
        "rea_cli",
    ] = "analizar_binario"
    objetivo: str = Field(default="", max_length=1000)
    rva_inicio: int | None = Field(default=None, ge=0, le=0xFFFFFFFF)
    max_instrucciones: int = Field(default=100, ge=1, le=500)
    destino: str = Field(default="", max_length=1000)
    comando_rea: str = Field(default="", max_length=120)
    escanear_defender: bool = True
    autorizacion_confirmada: bool = Field(
        default=False,
        description="Confirma que tienes permiso para auditar el proyecto fuente indicado.",
    )

    @model_validator(mode="after")
    def _objetivo_obligatorio(self) -> ParamAnalizarIngenieriaInversa:
        sin_objetivo = {"estado_motor"}
        if self.accion == "rea_cli" and self.comando_rea.strip() in {"providers", "capabilities", "doctor"}:
            return self
        if self.accion not in sin_objetivo and not self.objetivo.strip():
            raise ValueError(f"La accion '{self.accion}' necesita una ruta en 'objetivo'.")
        return self


class ParamConvertirDocumentos(_Parametros):
    accion: Literal["archivo", "lote"] = "archivo"
    origen: str = Field(min_length=1)
    destino: str = Field(default="")
    extension: str = Field(default="docx")


class ParamInstalarSkill(_Parametros):
    repo_url: str = Field(min_length=3, max_length=500)
    nombre: str = Field(default="", max_length=100)
    categoria: str = Field(default="general", max_length=100)
    descripcion: str = Field(default="", max_length=500)
    codigo_adaptador: str = Field(default="")


class ParamInspeccionarSkill(_Parametros):
    repo_url: str = Field(min_length=3, max_length=500)
    nombre: str = Field(default="", max_length=100)


class ParamBuscarEnProyecto(_Parametros):
    consulta: str = Field(min_length=1, max_length=200)
    carpeta: str = Field(default="", max_length=500)
    max_resultados: int = Field(default=20, ge=1, le=100)


class ParamAnalizarProyecto(_Parametros):
    carpeta: str = Field(default="", max_length=500)
    forzar_reindexado: bool = False


class ParamEdicionBloque(_Parametros):
    buscar: str = Field(min_length=1, max_length=200_000)
    reemplazar: str = Field(default="", max_length=200_000)


class ParamCambioProyecto(_Parametros):
    ruta_relativa: str = Field(min_length=1, max_length=500)
    contenido: str | None = Field(default=None, max_length=1_000_000)
    ediciones: list[ParamEdicionBloque] | None = Field(default=None, max_length=50)
    existe_esperado: bool | None = None
    sha256_esperado: str = Field(default="", pattern=r"^[a-fA-F0-9]{0,64}$")
    permitir_reemplazo_completo: bool = False
    firmas_protegidas: list[str] = Field(default_factory=list, max_length=20)
    prohibidos: list[str] = Field(default_factory=list, max_length=30)
    etiquetas_contrato: list[str] = Field(default_factory=list, max_length=10)
    claves_pubspec_permitidas: list[str] = Field(default_factory=list, max_length=10)
    max_lineas_cambiadas: int | None = Field(default=None, ge=1, le=2000)

    @field_validator("ruta_relativa")
    @classmethod
    def _ruta_relativa_sin_travesia(cls, valor: str) -> str:
        ruta = valor.replace("\\", "/")
        if ruta.startswith("/") or re.match(r"^[A-Za-z]:", ruta) or ".." in ruta.split("/"):
            raise ValueError("la ruta del cambio debe ser relativa al proyecto")
        return valor

    @model_validator(mode="after")
    def _contenido_o_ediciones(self) -> ParamCambioProyecto:
        if self.contenido is None and not self.ediciones:
            raise ValueError("indica contenido completo o una lista de ediciones [{buscar, reemplazar}]")
        return self


class ParamAplicarCambiosProyecto(_Parametros):
    carpeta: str = Field(default="", max_length=500)
    cambios: list[ParamCambioProyecto] = Field(min_length=1, max_length=10)


class ParamEjecutarPruebasProyecto(_Parametros):
    carpeta: str = Field(default="", max_length=500)
    runner: Literal[
        "pytest",
        "ruff",
        "npm_test",
        "npm_lint",
        "npm_build",
        "cargo_test",
        "go_test",
        "dotnet_test",
        "flutter_analyze",
        "flutter_test",
        "flutter_build_apk",
        "gradle_compile_kotlin",
    ]
    timeout: int = Field(default=600, ge=1, le=600)


class ParamRevertirCambiosProyecto(_Parametros):
    carpeta: str = Field(default="", max_length=500)
    transaction_id: str = Field(min_length=32, max_length=64)


class ParamGuardarAprendizajeProgramacion(_Parametros):
    tema: str = Field(min_length=3, max_length=200)
    conocimiento: str = Field(min_length=20, max_length=6000)
    fuentes: list[str] = Field(min_length=2, max_length=5)
    proyecto: str = Field(default="", max_length=500)

    @field_validator("fuentes")
    @classmethod
    def _fuentes_https(cls, valores: list[str]) -> list[str]:
        normalizadas: list[str] = []
        for valor in valores:
            url = str(valor).strip()
            try:
                partes = urlsplit(url)
                _ = partes.port
            except ValueError as exc:
                raise ValueError("una fuente no contiene una URL válida") from exc
            if (
                partes.scheme.lower() != "https"
                or not partes.hostname
                or partes.username is not None
                or partes.password is not None
                or any(c in url for c in "\r\n")
            ):
                raise ValueError("las fuentes deben ser URL HTTPS sin credenciales")
            if url not in normalizadas:
                normalizadas.append(url)
        if len(normalizadas) < 2:
            raise ValueError("se requieren al menos dos fuentes distintas")
        return normalizadas


class ParamConsultarAprendizajeProgramacion(_Parametros):
    consulta: str = Field(min_length=2, max_length=200)
    incluir_borradores: bool = False


class ParamVerificarAprendizajeProgramacion(_Parametros):
    aprendizaje_id: str = Field(min_length=12, max_length=64)
    run_id: str = Field(min_length=32, max_length=64)


class ParamGenerarResumenAprendizaje(_Parametros):
    """Resumen local de patrones de uso (lee bit?cora redactada, opt-in)."""

    dias: int = Field(default=1, ge=1, le=30)
    guardar: bool = True
    max_ejemplos: int = Field(default=8, ge=3, le=20)


class ParamBuscarEnCodigoApp(_Parametros):
    consulta: str = Field(min_length=1, max_length=200)
    max_resultados: int = Field(default=20, ge=1, le=100)


class ParamLeerCodigoApp(_Parametros):
    ruta_relativa: str = Field(min_length=1, max_length=300)
    inicio: int = Field(default=1, ge=1)
    fin: int = Field(default=200, ge=1, le=2000)
    buscar: str = Field(default="", max_length=200)


class ParamDispositivosControl(_Parametros):
    accion: str = Field(min_length=2, max_length=64)
    valor: str = Field(default="", max_length=4000)


class ParamProponerAutorreparacion(_Parametros):
    titulo: str = Field(min_length=3, max_length=200)
    que_fallo: str = Field(min_length=3, max_length=4000)
    que_hara: str = Field(min_length=3, max_length=4000)
    cambios: list[dict[str, Any]] = Field(min_length=1)
    como_lo_hara: list[str] = Field(default_factory=list)
    pruebas_validar: list[str] = Field(default_factory=list)
    tipo: Literal["reparacion", "mejora_app"] = "reparacion"

    @field_validator("cambios", mode="before")
    @classmethod
    def _normalizar_cambios(cls, v: Any) -> Any:
        if isinstance(v, str):
            s = v.strip()
            if s.startswith(("[", "{")):
                try:
                    import json

                    v = json.loads(s)
                except Exception:
                    pass
        if isinstance(v, dict):
            return [v]
        return v

    @field_validator("como_lo_hara", "pruebas_validar", mode="before")
    @classmethod
    def _normalizar_lista_str(cls, v: Any) -> Any:
        if v is None or v == "":
            return []
        if isinstance(v, str):
            return [v.strip()] if v.strip() else []
        return v


class ParamEjecutarAutorreparacion(_Parametros):
    plan_id: str = Field(min_length=4, max_length=100)
    permiso_explicito: bool = False


class ParamListarSkillsInstaladas(_Parametros):
    filtro: str = Field(default="", max_length=100)


class ParamGenerarModelo3D(_Parametros):
    imagen: str = Field(default="")
    nombre: str = Field(default="output", max_length=100)
    formato: Literal["glb", "obj", "stl"] = "glb"
    abrir_visor: bool = True


class ParamEjecutarSkill(_Parametros):
    skill: str = Field(min_length=1, max_length=100)
    entrada: str = Field(default="")
    parametros: dict[str, Any] = Field(default_factory=dict)
    abrir_resultado: bool = True


class ParamSkillDinamica(BaseModel):
    model_config = ConfigDict(extra="allow")


# Accion -> modelo de parametros. Mantener sincronizado con ACCIONES.
MODELOS: dict[str, type[_Parametros]] = {
    "consultar_hora": SinParametros,
    "consultar_ram": SinParametros,
    "consultar_recursos": ParamConsultarRecursos,
    "conversacion": ParamConversacion,
    "desambiguar": ParamDesambiguar,
    "abrir_aplicacion": ParamAbrirAplicacion,
    "control_multimedia": ParamControlMultimedia,
    "control_youtube": ParamControlYouTube,
    "analizar_video": ParamAnalizarVideo,
    "control_discord_escritorio": ParamControlDiscordEscritorio,
    "control_orbe": ParamControlOrbe,
    "control_avatar": ParamControlAvatar,
    "proponer_app": ParamProponerApp,
    "listar_archivos": ParamCarpeta,
    "leer_archivo": ParamLeerArchivo,
    "buscar_en_archivos": ParamBuscarEnArchivos,
    "buscar_archivos": ParamBuscarArchivos,
    "git_inspeccionar": ParamGitInspeccionar,
    "git_operar": ParamGitOperar,
    "verificar_codigo_proyecto": ParamVerificarCodigoProyecto,
    "explorar_repositorio": ParamExplorarRepositorio,
    "abrir_en_vscode": ParamAbrirEnVscode,
    "delegar_subtarea": ParamDelegarSubtarea,
    "actualizar_plan": ParamActualizarPlan,
    "buscar_memoria_profunda": ParamBuscarMemoriaProfunda,
    "programar_tarea": ParamProgramarTarea,
    "listar_tareas_programadas": SinParametros,
    "cancelar_tarea_programada": ParamCancelarTarea,
    "leer_portapapeles": SinParametros,
    "copiar_portapapeles": ParamCopiarPortapapeles,
    "dispositivos_estado": SinParametros,
    "dispositivos_control": ParamDispositivosControl,
    "iniciar_proceso_fondo": ParamIniciarProcesoFondo,
    "ver_proceso_fondo": ParamVerProcesoFondo,
    "detener_proceso_fondo": ParamDetenerProcesoFondo,
    "buscar_en_proyecto": ParamBuscarEnProyecto,
    "analizar_proyecto": ParamAnalizarProyecto,
    "aplicar_cambios_proyecto": ParamAplicarCambiosProyecto,
    "ejecutar_pruebas_proyecto": ParamEjecutarPruebasProyecto,
    "revertir_cambios_proyecto": ParamRevertirCambiosProyecto,
    "guardar_aprendizaje_programacion": ParamGuardarAprendizajeProgramacion,
    "consultar_aprendizaje_programacion": ParamConsultarAprendizajeProgramacion,
    "verificar_aprendizaje_programacion": ParamVerificarAprendizajeProgramacion,
    "generar_resumen_aprendizaje": ParamGenerarResumenAprendizaje,
    "control_luz": ParamControlLuz,
    "captura_pantalla": ParamCapturaPantalla,
    "inspeccionar_ui": ParamInspeccionarUi,
    "recordar": ParamMemoria,
    "consultar_memoria_usuario": ParamClave,
    "olvidar": ParamMemoria,
    "crear_documento": ParamCrearDocumento,
    "editar_archivo": ParamEditarArchivo,
    "wol": SinParametros,
    "buscar_internet": ParamBuscarInternet,
    "investigar_programacion": ParamInvestigarProgramacion,
    "grabar_pantalla": ParamGrabarPantalla,
    "spotify_reproducir": ParamSpotifyReproducir,
    "obs_cambiar_escena": ParamObsCambiarEscena,
    "obs_control": ParamObsControl,
    "modo_stream": ParamModoStream,
    "modo_juego": ParamModoJuego,
    "leer_chat_stream": ParamChatStream,
    "investigar_y_abrir": ParamInvestigarYAbrir,
    "research_and_open": ParamInvestigarYAbrir,
    "guardar_nota": ParamGuardarNota,
    "save_note": ParamGuardarNota,
    "gmail_buscar": ParamGmailBuscar,
    "gmail_leer": ParamGmailLeer,
    "gmail_enviar": ParamGmailEnviar,
    "abrir_pestanas": ParamAbrirPestanas,
    "open_tabs": ParamAbrirPestanas,
    "navegar_navegador": ParamNavegarNavegador,
    "leer_pagina_navegador": ParamLeerPaginaNavegador,
    "interactuar_pagina_navegador": ParamInteractuarPaginaNavegador,
    "mcp_listar_herramientas": ParamMcpListarHerramientas,
    "mcp_ejecutar_herramienta": ParamMcpEjecutarHerramienta,
    "eliminar_archivo": ParamRuta,
    "sobrescribir_archivo": ParamEditarArchivo,
    "suspender": SinParametros,
    "apagar": SinParametros,
    "instalar_software": ParamInstalarSoftware,
    "ejecutar_terminal": ParamEjecutarTerminal,
    "instalar_paquete": ParamInstalarPaquete,
    "configurar_confirmacion": ParamConfigurarConfirmacion,
    "escanear_seguridad": ParamSeguridadAntivirus,
    "analizar_ingenieria_inversa": ParamAnalizarIngenieriaInversa,
    "convertir_documentos": ParamConvertirDocumentos,
    "instalar_skill": ParamInstalarSkill,
    "inspeccionar_skill": ParamInspeccionarSkill,
    "listar_skills_instaladas": ParamListarSkillsInstaladas,
    "consultar_capacidades_app": SinParametros,
    "buscar_en_codigo_app": ParamBuscarEnCodigoApp,
    "leer_codigo_app": ParamLeerCodigoApp,
    "proponer_autorreparacion": ParamProponerAutorreparacion,
    "ejecutar_autorreparacion": ParamEjecutarAutorreparacion,
    "generar_modelo_3d": ParamGenerarModelo3D,
    "ejecutar_skill": ParamEjecutarSkill,
    # No es una accion ejecutable: se responde "no entendi" (AT-04).
    "desconocido": SinParametros,
}


def _validar_python(accion: str, parametros: dict[str, Any] | None = None) -> Any:
    """Implementacion Python pura de validar (fuente de fallback y equivalencia)."""
    modelo = MODELOS.get(accion)
    if modelo is None:
        skills = _cargar_skills_dinamicas()
        if skills is not None:
            limpio = accion.removeprefix("skill_")
            if limpio in skills:
                return ParamSkillDinamica.model_validate(parametros or {})
        raise KeyError(accion)
    return modelo.model_validate(parametros or {})


def validar(accion: str, parametros: dict[str, Any] | None = None) -> Any:
    """Valida los parametros de una accion. Accion desconocida -> KeyError."""
    if rust_rules.debe_usar_rust_en_schema(accion):
        skills = None if accion in MODELOS else _cargar_skills_dinamicas()
        ok, resultado = rust_rules.validar_rust(
            ACCIONES, MODELOS, ParamSkillDinamica, accion, parametros, skills
        )
        if ok:
            return resultado
    return _validar_python(accion, parametros)


class Propuesta(BaseModel):
    """Lo que el cerebro entrega al orquestador. La confianza no autoriza nada."""

    model_config = ConfigDict(extra="forbid")

    accion: str
    parametros: dict[str, Any] = Field(default_factory=dict)
    confianza: float = Field(default=0.0, ge=0.0, le=1.0)

    @classmethod
    def model_validate(cls, obj: Any, **kwargs: Any) -> Propuesta:
        if isinstance(obj, dict) and not kwargs and rust_rules.debe_usar_rust_en_propuesta():
            res = rust_rules.validar_propuesta_rust(ACCIONES, MODELOS, obj)
            if res is not None:
                accion, parametros, confianza = res
                return cls.model_construct(
                    accion=accion, parametros=parametros, confianza=confianza
                )
        return super().model_validate(obj, **kwargs)
