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

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core import estado_orbe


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
    # Cambiar el color de tu propia esfera es solo visual: no toca la PC.
    "control_orbe": Nivel.N0,
    "proponer_app": Nivel.N0,
    "listar_archivos": Nivel.N1,
    "leer_archivo": Nivel.N1,
    "control_luz": Nivel.N1,
    "captura_pantalla": Nivel.N1,
    "recordar": Nivel.N1,
    "consultar_memoria_usuario": Nivel.N1,
    "olvidar": Nivel.N1,
    "crear_documento": Nivel.N2,
    "editar_archivo": Nivel.N2,
    "esp32_comando": Nivel.N2,
    "wol": Nivel.N2,
    "buscar_internet": Nivel.N2,
    "grabar_pantalla": Nivel.N2,
    "spotify_reproducir": Nivel.N2,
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
    "desambiguar": Nivel.N0,
    "mcp_listar_herramientas": Nivel.N0,
    "mcp_ejecutar_herramienta": Nivel.N2,
    "eliminar_archivo": Nivel.N3,
    "sobrescribir_archivo": Nivel.N3,
    "suspender": Nivel.N3,
    "apagar": Nivel.N3,
    "instalar_software": Nivel.N3,
    "ejecutar_terminal": Nivel.N3,
    "instalar_paquete": Nivel.N3,
    "configurar_confirmacion": Nivel.N3,
    "escanear_seguridad": Nivel.N2,
    "convertir_documentos": Nivel.N2,
    "instalar_skill": Nivel.N2,
    "inspeccionar_skill": Nivel.N0,
    "listar_skills_instaladas": Nivel.N0,
    "consultar_capacidades_app": Nivel.N0,
    "leer_codigo_app": Nivel.N0,
    "proponer_autorreparacion": Nivel.N0,
    "ejecutar_autorreparacion": Nivel.N3,
    "generar_modelo_3d": Nivel.N1,
    "ejecutar_skill": Nivel.N2,
}


def nivel_de(accion: str) -> Nivel:
    """Devuelve el nivel de una accion. Una accion desconocida lanza KeyError (se rechaza)."""
    if accion in ACCIONES:
        return ACCIONES[accion]
    try:
        from skills.installer import _cargar_manifiesto
        man = _cargar_manifiesto()
        limpio = accion.removeprefix("skill_")
        if limpio in man.get("skills", {}):
            return Nivel.N2
    except Exception:
        pass
    return ACCIONES[accion]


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


class ParamEsp32(_Parametros):
    dispositivo: str = Field(min_length=1)
    comando: str = Field(min_length=1)


class ParamEnergia(_Parametros):
    comando: Literal["wol", "suspend", "shutdown"]


class ParamInstalarSoftware(_Parametros):
    id_winget: str = Field(min_length=1)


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


class ParamCapturaPantalla(_Parametros):
    guardar_en: str = Field(min_length=1)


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


class ParamGuardarNota(_Parametros):
    titulo: str = Field(min_length=1, max_length=200)
    contenido: str = Field(min_length=1, max_length=5000)


class ParamAbrirPestanas(_Parametros):
    urls: list[str] = Field(min_length=1)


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


class ParamLeerCodigoApp(_Parametros):
    ruta_relativa: str = Field(min_length=1, max_length=300)
    inicio: int = Field(default=1, ge=1)
    fin: int = Field(default=200, ge=1, le=2000)


class ParamProponerAutorreparacion(_Parametros):
    titulo: str = Field(min_length=3, max_length=200)
    que_fallo: str = Field(min_length=3, max_length=4000)
    que_hara: str = Field(min_length=3, max_length=4000)
    cambios: list[dict[str, Any]] = Field(min_length=1)
    como_lo_hara: list[str] = Field(default_factory=list)
    pruebas_validar: list[str] = Field(default_factory=list)
    tipo: Literal["reparacion", "mejora_app"] = "reparacion"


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
    "control_orbe": ParamControlOrbe,
    "proponer_app": ParamProponerApp,
    "listar_archivos": ParamCarpeta,
    "leer_archivo": ParamRuta,
    "control_luz": ParamControlLuz,
    "captura_pantalla": ParamCapturaPantalla,
    "recordar": ParamMemoria,
    "consultar_memoria_usuario": ParamClave,
    "olvidar": ParamMemoria,
    "crear_documento": ParamCrearDocumento,
    "editar_archivo": ParamEditarArchivo,
    "esp32_comando": ParamEsp32,
    "wol": SinParametros,
    "buscar_internet": ParamBuscarInternet,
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
    "abrir_pestanas": ParamAbrirPestanas,
    "open_tabs": ParamAbrirPestanas,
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
    "convertir_documentos": ParamConvertirDocumentos,
    "instalar_skill": ParamInstalarSkill,
    "inspeccionar_skill": ParamInspeccionarSkill,
    "listar_skills_instaladas": ParamListarSkillsInstaladas,
    "consultar_capacidades_app": SinParametros,
    "leer_codigo_app": ParamLeerCodigoApp,
    "proponer_autorreparacion": ParamProponerAutorreparacion,
    "ejecutar_autorreparacion": ParamEjecutarAutorreparacion,
    "generar_modelo_3d": ParamGenerarModelo3D,
    "ejecutar_skill": ParamEjecutarSkill,
    # No es una accion ejecutable: se responde "no entendi" (AT-04).
    "desconocido": SinParametros,
}


def validar(accion: str, parametros: dict[str, Any] | None = None) -> Any:
    """Valida los parametros de una accion. Accion desconocida -> KeyError."""
    modelo = MODELOS.get(accion)
    if modelo is None:
        try:
            from skills.installer import _cargar_manifiesto
            man = _cargar_manifiesto()
            limpio = accion.removeprefix("skill_")
            if limpio in man.get("skills", {}):
                return ParamSkillDinamica.model_validate(parametros or {})
        except Exception:
            pass
        raise KeyError(accion)
    return modelo.model_validate(parametros or {})


class Propuesta(BaseModel):
    """Lo que el cerebro entrega al orquestador. La confianza no autoriza nada."""

    model_config = ConfigDict(extra="forbid")

    accion: str
    parametros: dict[str, Any] = Field(default_factory=dict)
    confianza: float = Field(default=0.0, ge=0.0, le=1.0)
