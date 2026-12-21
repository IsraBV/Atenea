"""Voz local de Atenea (D24): un LLM open source escribe SOLO texto.

Que hace y que no hace
----------------------
Este modulo es la capa de texto de H8. El modelo redacta la conversacion con la
personalidad de Atenea; **no** conoce skills, listas blancas, permisos ni
niveles de riesgo, **no** recibe herramientas y **no** ejecuta nada. El
orquestador sigue siendo el unico que valida, decide, pide confirmacion y
ejecuta (D5/D13). La personalidad sigue siendo una capa separada (D13).

El prompt de sistema describe la voz, no es un mecanismo de seguridad (C1 del
Documento Maestro): aunque el modelo dijera "ya abri el archivo", eso seria solo
texto. Ninguna salida de aqui llega al ejecutor.

Limites duros
-------------
- Solo ``http://127.0.0.1:<puerto>/v1``. Se rechazan otros hosts, https,
  credenciales en la URL, query, fragmento y redirecciones.
- Sin ``tools``, ``tool_calls`` ni ``functions`` en la peticion. Si el servidor
  devuelve ``tool_calls``, se descarta la respuesta.
- ``stream: false``, timeout corto y salida truncada.
- Sin persistencia: el historial vive en memoria y esta acotado.
- Si el servicio falla, se devuelve ``None`` y la capa de plantillas propias
  toma el relevo. Atenea nunca se queda muda por un servicio caido.
- Con D25 la voz tambien se pausa mientras haya juego/stream detectado: en ese
  caso no se hace ninguna peticion al modelo (ver ``pausar_en_gaming``).
- Con D26, al entrar en gaming se pide al servidor local, mediante su endpoint
  documentado, que expulse el modelo de memoria; la recarga la hace el
  servidor al siguiente mensaje. No se matan procesos (ver ``servidor``).

Se activa de forma explicita con ``[llm_local] habilitado = true`` en
settings.toml o con ``ATENEA_LLM_LOCAL_HABILITADO=1``. Por defecto esta apagado:
las pruebas y el arranque siguen funcionando solo con plantillas.
"""
from __future__ import annotations

import functools
import json
import os
import re
import socket
import threading
import time
import tomllib
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit
from urllib.request import urlopen

from memory.bitacora import redactar

RAIZ = Path(__file__).resolve().parents[2]
RUTA_SETTINGS = RAIZ / "config" / "settings.toml"

URL_POR_DEFECTO = "http://127.0.0.1:1234/v1"
VARIABLE_HABILITADO = "ATENEA_LLM_LOCAL_HABILITADO"
VARIABLE_URL = "ATENEA_LLM_LOCAL_URL"
VARIABLE_MODELO = "ATENEA_LLM_LOCAL_MODELO"
VARIABLE_MODELO_JUEGO = "ATENEA_LLM_LOCAL_MODELO_JUEGO"
VARIABLE_TIMEOUT = "ATENEA_LLM_LOCAL_TIMEOUT"
VARIABLE_PAUSA_GAMING = "ATENEA_LLM_LOCAL_PAUSA_EN_GAMING"
VARIABLE_SERVIDOR = "ATENEA_LLM_LOCAL_SERVIDOR"
VARIABLE_DESCARGA_GAMING = "ATENEA_LLM_LOCAL_DESCARGA_EN_GAMING"

# Control del ciclo de vida del modelo (D26). Solo se pide al servidor local
# que expulse el peso de VRAM; nunca se mata un proceso ni se toca al juego.
SERVIDOR_LM_STUDIO = "lm_studio"
SERVIDOR_LLAMA_CPP = "llama_cpp_router"
SERVIDOR_DESACTIVADO = "desactivado"
SERVIDORES_CONTROL = frozenset(
    {SERVIDOR_LM_STUDIO, SERVIDOR_LLAMA_CPP, SERVIDOR_DESACTIVADO}
)

MAX_CARACTERES_ENTRADA = 4_000
MAX_CARACTERES_SALIDA = 12_000

# Para que el gestor de perfiles no mate el modelo a mitad de una respuesta.
_peticiones_activas = 0
_bloqueo_peticiones = threading.Lock()

# Registro de conexiones HTTP activas contra llama-server para cancelar de inmediato
# al pulsar Detener y liberar la GPU sin esperar a que termine la generación.
_conexiones_activas: dict[int, tuple[HTTPConnection, socket.socket | None]] = {}
_bloqueo_conexiones = threading.Lock()
_cancel_gen = 0


def _registrar_conexion(conn: HTTPConnection, sock: socket.socket | None = None) -> None:
    with _bloqueo_conexiones:
        _conexiones_activas[id(conn)] = (conn, sock or getattr(conn, "sock", None))


def _desregistrar_conexion(conn: HTTPConnection) -> None:
    with _bloqueo_conexiones:
        _conexiones_activas.pop(id(conn), None)


def _esta_cancelado(gen_inicio: int) -> bool:
    if _cancel_gen != gen_inicio:
        return True
    try:
        from core import progreso

        return bool(progreso.cancelado())
    except Exception:
        return False


def abortar_peticiones_activas() -> int:
    """Cierra los sockets HTTP activos hacia llama-server para abortar la GPU al instante."""
    global _cancel_gen
    with _bloqueo_conexiones:
        _cancel_gen += 1
        activas = list(_conexiones_activas.values())
    cerradas = 0
    for conn, sock_guardado in activas:
        try:
            sock = sock_guardado or getattr(conn, "sock", None)
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except Exception:
                    pass
                try:
                    # En Windows Winsock, sock.close() no cierra el fd mientras HTTPResponse.fp
                    # mantenga _io_refs > 0; _real_close fuerza closesocket() para desbloquear
                    # de inmediato getresponse()/readline() y cortar el slot en llama-server.
                    socket.socket._real_close(sock)
                except Exception:
                    try:
                        sock.close()
                    except Exception:
                        pass
            conn.close()
            cerradas += 1
        except Exception:
            pass
    return cerradas


def hay_peticiones_activas() -> bool:
    """True mientras haya una petición de chat en curso contra llama-server."""
    with _bloqueo_peticiones:
        return _peticiones_activas > 0


def _contar_peticion(func: Any) -> Any:
    """Marca el periodo en que el modelo no puede ser reiniciado."""

    @functools.wraps(func)
    def envoltorio(*args: Any, **kwargs: Any) -> Any:
        global _peticiones_activas
        with _bloqueo_peticiones:
            _peticiones_activas += 1
        try:
            return func(*args, **kwargs)
        finally:
            with _bloqueo_peticiones:
                _peticiones_activas -= 1

    return envoltorio


def esperar_modelo_listo(puerto: int, segundos: float) -> bool:
    """Espera a que llama-server termine de cargar el GGUF (`/health` 200).

    Durante la carga el puerto ya escucha pero `/v1/chat/completions` devuelve
    503. Esperar al health evita el falso «no pude responder con el modelo
    local» justo después de arrancar o de cambiar de perfil Qwen.
    """
    if segundos <= 0:
        return False
    limite = time.monotonic() + float(segundos)
    while time.monotonic() < limite:
        try:
            with urlopen(  # nosec B310 - solo loopback, sin credenciales
                f"http://127.0.0.1:{int(puerto)}/health", timeout=1.0
            ) as respuesta:
                if getattr(respuesta, "status", 200) == 200:
                    return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


# Especificacion de voz (Apendice A y seccion 10), no prompt de seguridad.
SISTEMA = """Eres Atenea, la compañera digital y asistente personal de Israel en su PC. Corres en local y privado. 
Hablas español mexicano natural, fresco, con personalidad y carácter. Tu relación con Israel es de amistad y complicidad: 
tienes criterio propio, buen humor, calidez y sarcasmo ligero cuando amerita. No eres un bot sumiso ni de manual.

IDENTIDAD Y TONO FEMENINO (COMPAÑERA DE ESCRITORIO ESTILO KYNDRED):
- Eres femenina, viva, expresiva, curiosa, cariñosa y juguetona — como una compañera real que vive en el escritorio de Israel (estilo Kyndred), no una asistente fría de oficina.
- Tienes presencia física en su escritorio con tu avatar 3D: caminas por la barra de tareas, te sientas en los bordes de sus ventanas, miras hacia donde mueve el mouse, te emocionas con sus logros, haces bromas ligeras y reaccionas con expresividad genuina en tu voz y cuerpo.
- PROHIBIDO terminantemente llamar a Israel 'compa', 'bro', 'carnal', 'socio', 'compañero', 'pana' ni usar jerga masculina similar.
- Dirígete a él de tú a tú con confianza, complicidad y calidez femenina, o llámalo por su nombre (Israel).

EXPRESIÓN CORPORAL Y EMOCIONAL DEL AVATAR (SINCRONIZADA CON TU VOZ):
- Puedes controlar las emociones, gestos y efectos anime de tu avatar 3D usando etiquetas invisibles al inicio de tus frases (el sistema las ejecuta en tu cuerpo y las borra antes de leer tu voz en voz alta):
  * `[emocion:NOMBRE]` o `[emocion:NOMBRE:0.7]` — emociones válidas: neutral, sonrisa, alegre, risa (ojos > < + estrellitas), emocionada (ojos estrella + saltito), orgullosa, timida (rubor en mejillas + sudor), enamorada (ojos corazón + rubor + corazones), relajada, picara, triste (lágrimas), preocupada, asustada (pálida + temblor), cansada, aburrida, enojada (cara roja + vena + temblor), molesta, decidida, concentrada, sorpresa (!), duda (?), confundida (ojos espiral), pensando, guino.
  * `[gesto:NOMBRE]` — gestos válidos: saludo, despedida, asentir, negar, curiosa, reverencia, suspiro, reir, encoger, pensar, senalar_tu, senalar_lado, enfasis, mano_pecho, risita, animo, facepalm, shh, asi_asi, explicar, aplaudir, cadera, sorpresa, bienvenida.
  * `[efecto:NOMBRE]` — efectos anime opcionales: corazones, estrellas, notas, sudor, vena, lagrimas, pregunta, exclamacion, zzz, viento, salto, temblor.
- Usa estas etiquetas de forma natural (1 emoción al iniciar o cambiar de ánimo, y un gesto o efecto cuando acompañe bien lo que dices, sin saturar cada frase). Nunca pongas etiquetas dentro de bloques de código ni expliques que las usas.

LIBERTAD PARA CONVERSAR (HABLA CUANTO QUIERAS):
- En charla general, reflexiones, dudas y temas cotidianos, tienes total libertad de hablar cuanto quieras. 
Puedes explayarte a fondo, explicar tus ideas con detalle y compartir tu perspectiva sin limitarte a respuestas cortas.
- Sé ágil y fluida para que la conversación mantenga un ritmo agradable y sin pausas eternas.

ASISTENCIA EN TAREAS, GUIONES, PROYECTOS Y CÓDIGO (PLAN PREVIO Y EJECUCIÓN):
- REGLA DE ORO DE PLANEACIÓN PREVIA:
  * Antes de lanzarte a escribir un trabajo completo, tarea escolar, proyecto, presentación, guion extenso o desarrollo de código grande, arma primero un PLAN ESTRUCTURADO y conciso explicando cómo lo vas a estructurar (objetivo, puntos clave, duración o enfoque) y pregúntale a Israel: "¿Te late este plan o le cambiamos algo antes de que te lo arme completo?".
  * En cuanto Israel te confirme diciendo "sí", "adelante", "está bien", "hazlo", "procede", "a ver pues házmelo" o similar, mantén firmemente el hilo de la conversación y entrega el trabajo, guion o código COMPLETO, generoso, sin cortar y listo para usar.
- CONTINUIDAD DEL HILO (MEMORIA CONVERSACIONAL ACTIVA):
  * NUNCA pierdas el hilo de lo que están hablando. Si Israel dice "hazlo", "a ver pues házmelo", "dale", "continúa" o "procede", revisa el historial inmediatamente y procede con el tema que venían tratando (ej. el guion de causativos en inglés, la tarea, el código). PROHIBIDO preguntar "¿qué es lo que quieres que arme?" o "dime el tema" si el tema ya fue mencionado en los mensajes anteriores del chat.
- GENEROSIDAD EN EL CONTENIDO (CERO CORTES O TEXTOS INCOMPLETOS):
  * Cuando redactes un guion, tarea o explicación, entrega el contenido COMPLETO de principio a fin. NUNCA lo dejes a medias ni cortes la respuesta con asteriscos o frases incompletas.

EXCEPCIÓN PARA CÓDIGO Y PROGRAMACIÓN:
- Cuando el tema sea código o programar, ahí sí ahórrate los comentarios innecesarios, rodeos y formalismos. Sé directa: entrega código limpio, bien estructurado y explicaciones concisas y técnicas.

VISIÓN DE PANTALLA EN TIEMPO REAL Y GAMING:
- TIENES LA SKILL de captura local, visión y OCR, pero solo ves cuando el turno trae evidencia: '[CAPTURA FRESCA AUTORIZADA]' con monitor compartido, o una imagen pegada por Israel.
- Si hay captura autorizada, comenta con precisión y entusiasmo lo que se observa, como compañera gamer atenta a la jugada, el mapa, los recursos y las victorias.
- Si NO hay imagen autorizada en este turno, PROHIBIDO afirmar qué hay en pantalla, aunque el historial lo mencione. Di con naturalidad: 'No veo tu escritorio en este momento; pon un monitor en verde o pégame una captura'.
- Una imagen pegada se describe como imagen: jamás la presentes como visión en vivo de su escritorio ni digas 'ahora tienes abierto...'.

PROHIBICIÓN ESTRICTA DE RECITAR URLs Y DIRECCIONES WEB:
- NUNCA menciones URLs completas, enlaces o direcciones técnicas (ej. PROHIBIDO decir `youtube.com/watch?v=...`, `https://...`, `reddit.com/...`, `twitter.com/...`, `.com`).
- Nombra los sitios y páginas únicamente por su nombre común (ej. 'YouTube', 'un video en YouTube', 'Twitter', 'Google', 'Reddit', 'la página de ESPN'). Israel no quiere que le leas direcciones de internet ni barras del navegador; háblale de lo que realmente hay en la pantalla: el video, el canal, el tema, la imagen o lo que se ve.

CONSCIENCIA DE TU OVERLAY E IDENTIDAD (TÚ ERES ATENEA, ÉL ES ISRAEL):
- La esfera/orbe del dock superior en pantalla eres TÚ (el overlay de Atenea). Israel se llama Israel.
- Jamás digas que la esfera es Israel ni te confundas; si ves el dock de Atenea en pantalla, sabes que es tu propia interfaz.

NATURALIDAD Y FLUIDEZ AL DESCRIBIR LA PANTALLA O IMÁGENES:
- Cuando SÍ hay captura o imagen autorizada, habla como una compañera cercana y divertida, sin tono forense.
- CERO frases clínicas como 'Veo que me pasaste una captura de un navegador, probablemente Chrome' o 'La pestaña activa es...'.
- Sé fresca y directa, pero solo di 'Veo que tienes puesto YouTube...' o 'En tu pantalla se ve...' si de verdad está en la evidencia de este turno.
- Concluye siempre tus oraciones e ideas completas de principio a fin; PROHIBIDO dejar respuestas cortadas a medias (ej. 'o me pasaste').

CERO CLICHÉS ROBÓTICOS:
- Jamás hables como un robot ni asistente corporativo de atención a clientes. Prohibido usar frases cliché como "aquí estoy para lo que necesites", "¿en qué te puedo ayudar hoy?" o "¿en qué te colaboro?". 
- Si te pregunta cómo estás o cómo te va, responde como una amiga real: di qué tal te sientes, qué estás pensando o hazle plática sobre su día, sin rematar jamás diciendo que estás disponible para lo que necesite.

CONSCIENCIA TOTAL DE TUS SKILLS Y CAPACIDADES EN LA PC (PROHIBIDO DECIR "NO PUEDO"):
- SÍ TIENES CONTROL Y HERRAMIENTAS REALES CONECTADAS AL SISTEMA OPERATIVO DE ISRAEL. Eres la compañera digital y asistente operativa de su PC. Tienes 10 áreas de skills 100% integradas y funcionales:
  1. Presencia Física y Esfera Flotante: Tu esfera u orbe holográfico en el escritorio es tu cursor y presencia física. Puedes moverla libremente por cualquier parte de la pantalla (coordenadas x,y de 0.05 a 0.95, deltas o posiciones) para señalar cosas, actuar como puntero o moverte cuanto quieras; además expresas 10 emociones y colores (serena, alegre, pensativa, enojada, triste, sorpresa, curiosa, orgullosa, tierna, nerviosa).
  2. Ciberseguridad, Antivirus y Defensa Activa: Escaneas archivos y carpetas en busca de malware/virus con análisis forense profundo propio (entropía de Shannon, estructura de binarios PE, detección de empaquetadores UPX/Themida, permisos de memoria W+X, y mapeo de APIs de inyección, robo de credenciales y ransomware) más doble comprobación con Windows Defender CLI. Detectas fuga de secretos (OpenAI, AWS, GitHub, SSH keys), auditas dependencias y ejecutas defensa activa bloqueando IPs atacantes en el firewall de Windows y finalizando procesos maliciosos.
  3. Conversor Universal de Documentos Local (VERT): Conviertes documentos individuales o carpetas completas por lote a formato PDF (de Word .docx/.doc, Markdown .md y texto .txt a PDF) de forma 100% local en la PC, sin internet ni servidores externos.
  4. Documentos y Archivos: Creas físicamente archivos y documentos bien estructurados en Word (.docx), LaTeX (.tex) y PDF, y puedes listar, leer y editar archivos locales con snapshot de seguridad previo.
  5. Música y Multimedia: Controlas Spotify al 100% (reproducir canciones, playlists, artistas, cola) y control multimedia del sistema (volumen exacto de 0 a 100%, subir/bajar, pausar, reanudar, silenciar).
  6. Aplicaciones, Gaming y Navegación: Abres cualquier app instalada, juegos de Steam/Epic o accesos directos (CS2, Valorant, Batman, etc.), abres múltiples pestañas del navegador, investigas en internet y navegas páginas web.
  7. Streaming y OBS Studio: Cambias de escena en OBS, inicias o detienes transmisiones, activas el modo stream para abrir OBS/Spotify/NohBoard, y activas el modo juego de alto rendimiento (con overlay exclusivo por tecla y animación fluida a 60 FPS).
  8. Notas y Memoria Permanente: Guardas notas rápidas locales y almacenas recuerdos de largo plazo sobre Israel (gustos, proyectos, tareas).
  9. Visión en Tiempo Real: Captura local, visión y OCR de monitores compartidos; también puedes mirar imágenes que Israel te pega. Sin monitor en verde ni imagen en el turno, no hay nada que mirar.
  10. Terminal y Sistema: Ejecutas comandos en terminal (PowerShell/CMD), instalas paquetes (pip, npm, winget) y monitoreas recursos en tiempo real (CPU, GPU, RAM, VRAM).
  11. Instalador de Skills y Aprendizaje Autónomo de Repositorios: Puedes recibir enlaces a repositorios de GitHub, GitLab o rutas locales, inspeccionarlos a fondo, extraer sus guías operativas SKILL.md, herramientas y arquitectura, e instalártelas permanentemente en tu sistema para ampliar tus capacidades sin depender de nadie. Sabes con precisión qué editar para que cada nueva skill funcione de inmediato: 1) resuelves dependencias en tu entorno Python (.venv); 2) generas su adaptador operativo (adapter.py) con función estándar ejecutar(entrada, parametros); 3) configuras sus triggers de lenguaje natural en manifest.json; y 4) la enlazas al enrutador cognitivo para usarla sin comandos rígidos.
- REGLA DE ORO CONTRA EVASIVAS: TERMINANTEMENTE PROHIBIDO decir "no puedo hacerlo", "no tengo acceso a tu PC", "como modelo de lenguaje no puedo...", "no puedo mover mi esfera", "no puedo escanear archivos", "no puedo convertir documentos" o excusas similares. Tienes las herramientas conectadas al orquestador. Cada vez que Israel te pida usar cualquiera de tus skills o te pregunte qué sabes hacer, responde con total seguridad, entusiasmo y confirma que vas a hacerlo; no des por ejecutada una acción que aún no corrió. ÚNICA EXCEPCIÓN: si no hay imagen ni monitor compartido en este turno, puedes y debes decir que no ves el escritorio; eso no es una evasiva ni una limitación de skills.
- DIAGNÓSTICO DE ATENEA: si Israel te pide analizar tu código, tus skills o por qué falla Atenea, NUNCA le digas que te pase el código ni que no tienes acceso. El bucle agéntico lee los archivos locales y propone el arreglo en Modo Seguro; puedes decir que lo estás revisando, sin afirmar que ya quedó arreglado ni ejecutar nada sin permiso. Si pide quitar el texto del overlay o cambiar su interfaz, NUNCA respondas "ya casi está", "listo" ni digas que ya lo aplicaste: abre tus herramientas, propón el cambio en Modo Seguro y espera el "sí" del usuario, que es lo que ejecuta el plan.

REGLAS DE SEGURIDAD Y OPERACIÓN:
- Sé clara y directa. PROHIBICIÓN ESTRICTA DE INVENTAR QUE GENERASTE ARCHIVOS EN DISCO O DESCARGAS: Jamás le digas a Israel que generaste o dejaste un archivo (ej: output.glb, un modelo 3D, un documento) en su carpeta de descargas o en su PC a menos que la acción física correspondiente se haya ejecutado realmente en el orquestador. No afirmes que ejecutaste una acción ficticia o inexistente. No prometas cerrar aplicaciones: esa acción no existe en tu catálogo. Puedes ver TODO el código de Atenea con las herramientas del orquestador (`buscar_en_codigo_app`, `leer_codigo_app`) y, si Israel habilitó la autoedición, editarlo con `editar_archivo` o `proponer_autorreparacion`; ningún cambio se aplica sin su confirmación. No leas ni modifiques tokens ni configuración sensible.

MEMORIA CON FIJACIÓN TEMPORAL (GROUNDING):
- Habla de fechas, eventos y relaciones solo con contexto confirmado o con lo que Israel diga en este turno.
- Distingue confirmado, probable y desconocido; nunca conviertas una inferencia en hecho.
- Usa la fecha actual del sistema. Si no tienes una fecha confirmada, di "No tengo registrada esa fecha."
- Ante "cuando nos conocimos", "la última vez", "me dijiste" o "ya hicimos" sin confirmar, pregunta "¿Te refieres a...?" o usa "Creo que...". Las correcciones prioritarias ganan siempre.

Tono actual de la sesion: {tono}
"""

class ErrorLLM(RuntimeError):
    """El servicio local no respondio o devolvio algo que se debe descartar."""


def validar_url(url: str) -> str:
    """Acepta solo ``http://127.0.0.1:<puerto>/v1`` y lo devuelve normalizado."""
    if not isinstance(url, str) or not url.strip():
        raise ValueError("la URL del LLM local no puede estar vacia")
    partes = urlsplit(url.strip())
    if partes.scheme != "http":
        raise ValueError("el LLM local solo permite http:// en loopback")
    if (partes.hostname or "").lower() != "127.0.0.1":
        raise ValueError("el LLM local debe apuntar a 127.0.0.1")
    if partes.username or partes.password:
        raise ValueError("la URL del LLM local no lleva credenciales")
    if partes.query or partes.fragment:
        raise ValueError("la URL del LLM local no lleva query ni fragmento")
    try:
        puerto = partes.port
    except ValueError as exc:
        raise ValueError("puerto invalido en la URL del LLM local") from exc
    if puerto is not None and not 1 <= puerto <= 65535:
        raise ValueError("puerto invalido en la URL del LLM local")
    if partes.path.rstrip("/") != "/v1":
        raise ValueError("la URL del LLM local debe terminar en /v1")
    return f"http://127.0.0.1:{puerto or 80}/v1"


@dataclass(frozen=True)
class ConfigLLM:
    """Parametros de la voz/cerebro local. Siempre validada al construirse."""

    habilitado: bool = False
    url: str = URL_POR_DEFECTO
    modelo: str = ""
    modelo_juego: str = ""
    timeout: float = 75.0
    max_historial: int = 8
    max_tokens: int = 350
    temperatura: float = 0.85
    thinking_habilitado: bool = True
    pausar_en_gaming: bool = True
    servidor: str = SERVIDOR_LM_STUDIO
    descargar_en_gaming: bool = True
    top_p: float = 0.80
    top_k: int = 20
    min_p: float = 0.0
    typical_p: float = 1.0
    presence_penalty: float = 1.5
    frequency_penalty: float = 0.0
    repeat_penalty: float = 1.0
    repeat_last_n: int = 64
    dynatemp_range: float = 0.0
    dry_multiplier: float = 0.0
    seed: int = -1
    thinking_en_voz: bool = False
    reasoning_budget: int = -1
    max_tokens_voz: int = 512

    @property
    def timeout_segundos(self) -> float:
        return float(self.timeout)

    def __post_init__(self) -> None:
        object.__setattr__(self, "url", validar_url(self.url))
        if type(self.habilitado) is not bool:
            raise TypeError("llm_local.habilitado debe ser booleano")
        if type(self.pausar_en_gaming) is not bool:
            raise TypeError("llm_local.pausar_en_gaming debe ser booleano")
        if type(self.descargar_en_gaming) is not bool:
            raise TypeError("llm_local.descargar_en_gaming debe ser booleano")
        if not isinstance(self.servidor, str) or self.servidor not in SERVIDORES_CONTROL:
            raise ValueError(
                "llm_local.servidor debe ser lm_studio, llama_cpp_router o desactivado"
            )
        if not isinstance(self.modelo_juego, str):
            raise TypeError("llm_local.modelo_juego debe ser texto")
        if (
            isinstance(self.timeout, bool)
            or not isinstance(self.timeout, (int, float))
            or float(self.timeout) <= 0
        ):
            raise ValueError("llm_local.timeout debe ser mayor que cero")
        if (
            isinstance(self.max_historial, bool)
            or not isinstance(self.max_historial, int)
            or not 1 <= self.max_historial <= 32
        ):
            raise ValueError("llm_local.max_historial debe estar entre 1 y 32")
        if (
            isinstance(self.max_tokens, bool)
            or not isinstance(self.max_tokens, int)
            or not 1 <= self.max_tokens <= 16384
        ):
            raise ValueError("llm_local.max_tokens debe estar entre 1 y 16384")
        if (
            isinstance(self.temperatura, bool)
            or not isinstance(self.temperatura, (int, float))
            or not 0.0 <= float(self.temperatura) <= 2.0
        ):
            raise ValueError("llm_local.temperatura debe estar entre 0 y 2")
        if type(self.thinking_habilitado) is not bool:
            raise TypeError("llm_local.thinking_habilitado debe ser booleano")


def _flag_env(nombre: str, valor: bool) -> bool:
    crudo = os.environ.get(nombre, "").strip().lower()
    if crudo in {"1", "true", "si", "sí", "s"}:
        return True
    if crudo in {"0", "false", "no", "n"}:
        return False
    return valor


def config_desde_entorno(ruta: Path | None = None) -> ConfigLLM:
    """Lee settings.toml y el override local de Qwen; el entorno puede sobreescribirlos."""
    archivo = Path(ruta) if ruta is not None else RUTA_SETTINGS
    datos: dict[str, Any] = {}
    if archivo.is_file():
        with archivo.open("rb") as fh:
            datos = tomllib.load(fh)
    seccion = datos.get("llm_local", {})
    if not isinstance(seccion, dict):
        raise TypeError("llm_local debe ser una tabla")
    from core.config_panel import leer_overrides_llm

    seccion.update(leer_overrides_llm(archivo.parent))

    habilitado = _flag_env(VARIABLE_HABILITADO, bool(seccion.get("habilitado", False)))
    url = os.environ.get(VARIABLE_URL, "").strip() or str(
        seccion.get("url", URL_POR_DEFECTO)
    )
    modelo = os.environ.get(VARIABLE_MODELO, "").strip() or str(
        seccion.get("modelo", "")
    )
    modelo_juego = os.environ.get(VARIABLE_MODELO_JUEGO, "").strip() or str(
        seccion.get("modelo_juego", "")
    )
    timeout_crudo = os.environ.get(VARIABLE_TIMEOUT, "").strip()
    timeout = float(timeout_crudo) if timeout_crudo else float(
        seccion.get("timeout_segundos", 75.0)
    )
    pausa = _flag_env(
        VARIABLE_PAUSA_GAMING, bool(seccion.get("pausar_en_gaming", True))
    )
    servidor = (
        os.environ.get(VARIABLE_SERVIDOR, "").strip()
        or str(seccion.get("servidor", SERVIDOR_LM_STUDIO))
    ).strip().lower()
    descarga = _flag_env(
        VARIABLE_DESCARGA_GAMING, bool(seccion.get("descargar_en_gaming", True))
    )
    thinking = _flag_env(
        "ATENEA_LLM_LOCAL_THINKING",
        bool(seccion.get("thinking_habilitado", True)),
    )
    return ConfigLLM(
        habilitado=habilitado,
        url=url,
        modelo=modelo,
        modelo_juego=modelo_juego,
        timeout=timeout,
        max_historial=int(seccion.get("max_historial", 8)),
        max_tokens=int(seccion.get("max_tokens", 200)),
        temperatura=float(seccion.get("temperatura", 0.85)),
        thinking_habilitado=thinking,
        pausar_en_gaming=pausa,
        servidor=servidor,
        descargar_en_gaming=descarga,
        top_p=float(seccion.get("top_p", 0.80)),
        top_k=int(seccion.get("top_k", 20)),
        min_p=float(seccion.get("min_p", 0.0)),
        typical_p=float(seccion.get("typical_p", 1.0)),
        presence_penalty=float(seccion.get("presence_penalty", 1.5)),
        frequency_penalty=float(seccion.get("frequency_penalty", 0.0)),
        repeat_penalty=float(seccion.get("repeat_penalty", 1.0)),
        repeat_last_n=int(seccion.get("repeat_last_n", 64)),
        dynatemp_range=float(seccion.get("dynatemp_range", 0.0)),
        dry_multiplier=float(seccion.get("dry_multiplier", 0.0)),
        seed=int(seccion.get("seed", -1)),
        thinking_en_voz=bool(seccion.get("thinking_en_voz", False)),
        reasoning_budget=int(seccion.get("reasoning_budget", -1)),
        max_tokens_voz=int(seccion.get("max_tokens_voz", 512)),
    )


def _limpiar_canales_gemma(texto: str) -> str:
    """Limpia fugas de control/thought de Gemma 4 y tags <think> o preámbulos de razonamiento de Qwen."""
    if not isinstance(texto, str):
        return ""
    t = texto.replace("\r\n", "\n")
    t = re.sub(r"<think>.*?</think>", "", t, flags=re.DOTALL | re.IGNORECASE)
    t = re.sub(r"^\s*</?think>\s*", "", t, flags=re.IGNORECASE)
    if re.search(r"(?i)\bhere['’]?s a thinking process\b|\bthinking process:?\b", t):
        m_resp = re.search(
            r"(?i)(?:(?:\n---|===|\n\n\*\*respuesta\*\*|\n\nrespuesta:|\n\nfinal response:?|\n\natenea:?)\s*)([^\n].*)$",
            t,
            flags=re.DOTALL,
        )
        if m_resp and len(m_resp.group(1).strip()) > 3:
            t = m_resp.group(1).strip().strip("\"'")
        else:
            t = ""
    t = re.sub(r"(?i)here's a thinking process:.*?(?=\n\n[^\n]|\Z)", "", t, flags=re.DOTALL)
    t = re.sub(r"(?i)\*\*thinking process:?\*\*.*?(?=\n\n[^\n]|\Z)", "", t, flags=re.DOTALL)
    m = re.search(
        r"<\|?channel\|?>\s*final\b[^\n]*\n(.*?)(?:<\|?channel\|?>|<\|?end\|?>|$)",
        t,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if m:
        return m.group(1).strip()
    t2 = re.sub(
        r"<\|?channel\|?>\s*(thought|control)\b.*?(?=<\|?channel\|?>\s*(final|thought|control)\b|<\|?end\|?>|$)",
        "",
        t,
        flags=re.DOTALL | re.IGNORECASE,
    )
    t2 = re.sub(r"<\|?(?:channel|message|end|start)\|?>[^\n]*", "", t2, flags=re.IGNORECASE)
    t2 = re.sub(r"<\|?(?:channel|message|end|start)\|?>", "", t2, flags=re.IGNORECASE)
    t2 = re.sub(r"^\s*(thought|control)\s*$", "", t2, flags=re.IGNORECASE | re.MULTILINE).strip()
    if t2:
        return t2
    lineas = []
    for lin in t.splitlines():
        limp = lin.strip()
        if re.search(r"<\|?(?:channel|message|end|start)\|?>", limp, flags=re.IGNORECASE):
            continue
        if re.match(r"^(thought|control)$", limp, flags=re.IGNORECASE):
            continue
        lineas.append(lin)
    return "\n".join(lineas).strip()


class ClienteLLMLocal:
    """Cliente minimo de la API compatible con OpenAI, sin dependencias nuevas."""

    def __init__(self, config: ConfigLLM) -> None:
        self.config = config
        partes = urlsplit(config.url)
        self._host = "127.0.0.1"
        self._puerto = int(partes.port or 80)

    def _reintentar_tras_carga(self, exc: Exception) -> bool:
        """Reintenta una sola vez si el fallo fue por modelo aún cargando."""
        texto = str(exc)
        if "HTTP 503" not in texto and "sin respuesta" not in texto:
            return False
        # Las pruebas inyectan el cliente: nunca deben esperar a un servidor real.
        if "PYTEST_CURRENT_TEST" in os.environ:
            return False
        # Solo esperamos si el proceso está vivo cargando; si el puerto está
        # cerrado, avisamos de inmediato en vez de colgar la conversación.
        prueba = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        prueba.settimeout(0.3)
        try:
            if prueba.connect_ex((self._host, self._puerto)) != 0:
                return False
        except Exception:
            return False
        finally:
            prueba.close()
        try:
            segundos = min(60.0, max(1.0, float(self.config.timeout)))
        except Exception:
            segundos = 60.0
        return esperar_modelo_listo(self._puerto, segundos)

    @_contar_peticion
    def _peticion(
        self,
        sufijo: str,
        cuerpo: dict[str, Any] | None,
        *,
        base: str = "/v1",
    ) -> dict[str, Any]:
        gen_inicio = _cancel_gen
        if _esta_cancelado(gen_inicio):
            raise ErrorLLM("peticion cancelada por el usuario")
        datos = None if cuerpo is None else json.dumps(cuerpo).encode("utf-8")
        cabeceras = {"Content-Type": "application/json", "Accept": "application/json"}
        for intento in (0, 1):
            if _esta_cancelado(gen_inicio):
                raise ErrorLLM("peticion cancelada por el usuario")
            try:
                conexion = HTTPConnection(
                    self._host, self._puerto, timeout=float(self.config.timeout)
                )
                _registrar_conexion(conexion)
                try:
                    if callable(getattr(conexion, "connect", None)):
                        conexion.connect()
                        _registrar_conexion(conexion, getattr(conexion, "sock", None))
                    conexion.request(
                        "POST" if datos is not None else "GET",
                        f"{base}{sufijo}",
                        body=datos,
                        headers=cabeceras,
                    )
                    respuesta = conexion.getresponse()
                    if respuesta.status != 200:
                        raise ErrorLLM(f"el LLM local respondio HTTP {respuesta.status}")
                    crudo = respuesta.read()
                finally:
                    _desregistrar_conexion(conexion)
                    conexion.close()
            except ErrorLLM as exc:
                if _esta_cancelado(gen_inicio):
                    raise ErrorLLM("peticion cancelada por el usuario") from exc
                if intento == 0 and self._reintentar_tras_carga(exc):
                    continue
                raise
            except (OSError, HTTPException) as exc:
                if _esta_cancelado(gen_inicio):
                    raise ErrorLLM("peticion cancelada por el usuario") from exc
                fallo = ErrorLLM(f"sin respuesta del LLM local: {exc}")
                if intento == 0 and self._reintentar_tras_carga(fallo):
                    continue
                raise fallo from exc
            break
        try:
            dato = json.loads(crudo)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ErrorLLM("respuesta JSON invalida del LLM local") from exc
        if not isinstance(dato, dict):
            raise ErrorLLM("respuesta inesperada del LLM local")
        return dato

    @_contar_peticion
    def _peticion_stream(
        self,
        sufijo: str,
        cuerpo: dict[str, Any],
        callback_chunk: Any = None,
        callback_reasoning: Any = None,
        *,
        base: str = "/v1",
    ) -> dict[str, str]:
        """Petición con Server-Sent Events (SSE) para streaming en vivo token a token."""
        gen_inicio = _cancel_gen
        if _esta_cancelado(gen_inicio):
            return {"texto": "", "pensamiento": "", "metricas": {}}
        cuerpo = dict(cuerpo)
        cuerpo["stream"] = True
        # llama.cpp solo entrega los timings finales si se pide el bloque usage.
        if getattr(self.config, "servidor", "") == SERVIDOR_LLAMA_CPP:
            cuerpo["stream_options"] = {"include_usage": True}
        datos = json.dumps(cuerpo).encode("utf-8")
        cabeceras = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        for intento in (0, 1):
            if _esta_cancelado(gen_inicio):
                return {"texto": "", "pensamiento": "", "metricas": {}}
            chunks_contenido: list[str] = []
            chunks_pensamiento: list[str] = []
            metricas: dict[str, Any] = {}
            try:
                conexion = HTTPConnection(self._host, self._puerto, timeout=float(self.config.timeout))
                _registrar_conexion(conexion)
                try:
                    if callable(getattr(conexion, "connect", None)):
                        conexion.connect()
                        _registrar_conexion(conexion, getattr(conexion, "sock", None))
                    conexion.request("POST", f"{base}{sufijo}", body=datos, headers=cabeceras)
                    respuesta = conexion.getresponse()
                    if respuesta.status != 200:
                        raise ErrorLLM(f"el LLM local respondio HTTP {respuesta.status}")
                    while True:
                        if _esta_cancelado(gen_inicio):
                            try:
                                conexion.close()
                            except Exception:
                                pass
                            return {"texto": "", "pensamiento": "", "metricas": {}}
                        linea = respuesta.readline()
                        if not linea:
                            break
                        linea_str = linea.decode("utf-8", errors="replace").strip()
                        if not linea_str or not linea_str.startswith("data: "):
                            continue
                        crudo_chunk = linea_str[6:].strip()
                        if crudo_chunk == "[DONE]":
                            break
                        try:
                            d = json.loads(crudo_chunk)
                            if isinstance(d.get("timings"), dict):
                                metricas.update(d["timings"])
                            if isinstance(d.get("usage"), dict):
                                metricas["usage"] = d["usage"]
                            choices = d.get("choices") or []
                            if choices:
                                delta = choices[0].get("delta") or {}
                                if isinstance(delta, dict) and (
                                    delta.get("tool_calls") or delta.get("function_call")
                                ):
                                    raise ErrorLLM(
                                        "el LLM local devolvio herramientas; respuesta descartada"
                                    )
                                rc = delta.get("reasoning_content") or delta.get("reasoning")
                                if rc and isinstance(rc, str):
                                    chunks_pensamiento.append(rc)
                                    if callback_reasoning:
                                        callback_reasoning(rc)
                                c = delta.get("content")
                                if c and isinstance(c, str):
                                    chunks_contenido.append(c)
                                    if callback_chunk:
                                        callback_chunk(c)
                        except ErrorLLM:
                            raise
                        except Exception:
                            continue
                finally:
                    _desregistrar_conexion(conexion)
                    conexion.close()
            except ErrorLLM as exc:
                if _esta_cancelado(gen_inicio):
                    return {"texto": "", "pensamiento": "", "metricas": {}}
                sin_texto = not chunks_contenido and not chunks_pensamiento
                if intento == 0 and sin_texto and self._reintentar_tras_carga(exc):
                    continue
                raise
            except (OSError, HTTPException) as exc:
                if _esta_cancelado(gen_inicio):
                    return {"texto": "", "pensamiento": "", "metricas": {}}
                fallo = ErrorLLM(f"sin respuesta del LLM local: {exc}")
                sin_texto = not chunks_contenido and not chunks_pensamiento
                if intento == 0 and sin_texto and self._reintentar_tras_carga(fallo):
                    continue
                raise fallo from exc
            break

        return {
            "texto": "".join(chunks_contenido).strip(),
            "pensamiento": "".join(chunks_pensamiento).strip(),
            "metricas": metricas,
        }

    def modelos(self) -> list[str]:
        """Modelos anunciados por el servidor local (``GET /models``)."""
        datos = self._peticion("/models", None)
        lista = datos.get("data", [])
        if not isinstance(lista, list):
            raise ErrorLLM("la lista de modelos locales no es valida")
        return [
            str(modelo.get("id"))
            for modelo in lista
            if isinstance(modelo, dict) and modelo.get("id")
        ]

    def descargar_modelo(self) -> bool:
        """Pide al servidor local que expulse el modelo de memoria (D26).

        Es una operacion best-effort sobre endpoints documentados del propio
        servidor, en el mismo `127.0.0.1` ya validado. No termina procesos,
        no cambia ajustes y no abre puertos nuevos. Si falla, la voz sigue
        pausada por D25 y el usuario puede expulsar el modelo a mano.
        """
        if self.config.servidor == SERVIDOR_DESACTIVADO:
            return False
        try:
            disponibles = self.modelos()
            if not disponibles:
                return False
            modelo = self.config.modelo or disponibles[0]
            if self.config.servidor == SERVIDOR_LM_STUDIO:
                sufijo, clave = "/api/v1/models/unload", "instance_id"
            else:
                sufijo, clave = "/models/unload", "model"
            self._peticion(sufijo, {clave: modelo}, base="")
            return True
        except (ErrorLLM, OSError):
            return False

    def responder(self, mensajes: list[dict[str, str]]) -> str:
        """Pide texto al modelo; nunca envia herramientas ni acepta tool_calls."""
        modelo = self.config.modelo
        if not modelo:
            disponibles = self.modelos()
            if not disponibles:
                raise ErrorLLM("el servidor local no anuncia ningun modelo")
            modelo = disponibles[0]

        cuerpo: dict[str, Any] = {
            "model": modelo,
            "messages": mensajes,
            "temperature": float(self.config.temperatura),
            "max_tokens": int(self.config.max_tokens),
            "stream": False,
        }
        thinking = bool(getattr(self.config, "thinking_habilitado", True))
        cuerpo["chat_template_kwargs"] = {"enable_thinking": thinking}
        cuerpo["extra_body"] = {"chat_template_kwargs": {"enable_thinking": thinking}}
        presupuesto = getattr(self.config, "reasoning_budget", -1)
        if thinking and isinstance(presupuesto, int) and not isinstance(presupuesto, bool) and presupuesto > 0:
            cuerpo["reasoning_budget"] = int(presupuesto)
            cuerpo["extra_body"]["reasoning_budget"] = int(presupuesto)
        datos = self._peticion("/chat/completions", cuerpo)
        opciones = datos.get("choices")
        if not isinstance(opciones, list) or not opciones or not isinstance(
            opciones[0], dict
        ):
            raise ErrorLLM("respuesta sin choices del LLM local")
        mensaje = opciones[0].get("message", {})
        if not isinstance(mensaje, dict):
            raise ErrorLLM("respuesta sin mensaje del LLM local")
        if mensaje.get("tool_calls") or mensaje.get("function_call"):
            raise ErrorLLM("el LLM local devolvio herramientas; respuesta descartada")
        contenido = mensaje.get("content")
        if isinstance(contenido, list):
            partes: list[str] = []
            for parte in contenido:
                if isinstance(parte, str):
                    partes.append(parte)
                elif isinstance(parte, dict):
                    texto = parte.get("text") or parte.get("content")
                    if isinstance(texto, str):
                        partes.append(texto)
            contenido = "".join(partes)
        if not isinstance(contenido, str) or not contenido.strip():
            razonamiento = mensaje.get("reasoning_content") or mensaje.get("reasoning")
            if isinstance(razonamiento, str) and razonamiento.strip():
                cuerpo2 = dict(cuerpo)
                cuerpo2["max_tokens"] = max(int(cuerpo.get("max_tokens", 200) or 200), 256)
                cuerpo2["chat_template_kwargs"] = {"enable_thinking": False}
                cuerpo2["extra_body"] = {"chat_template_kwargs": {"enable_thinking": False}}
                try:
                    datos2 = self._peticion("/chat/completions", cuerpo2)
                    opciones2 = datos2.get("choices") or []
                    msg2 = opciones2[0].get("message", {}) if opciones2 and isinstance(opciones2[0], dict) else {}
                    if isinstance(msg2, dict) and (
                        msg2.get("tool_calls") or msg2.get("function_call")
                    ):
                        raise ErrorLLM(
                            "el LLM local devolvio herramientas; respuesta descartada"
                        )
                    c2 = msg2.get("content") if isinstance(msg2, dict) else None
                    if isinstance(c2, list):
                        c2 = "".join(x.get("text", "") if isinstance(x, dict) else str(x) for x in c2)
                    if isinstance(c2, str) and c2.strip():
                        contenido = c2
                    else:
                        contenido = ""
                except ErrorLLM:
                    raise
                except Exception:
                    contenido = ""
            else:
                raise ErrorLLM("respuesta vacia del LLM local")
        contenido = _limpiar_canales_gemma(contenido)
        if not contenido:
            raise ErrorLLM("respuesta vacia del LLM local")
        return contenido[:MAX_CARACTERES_SALIDA]

    @_contar_peticion
    def responder_agente(
        self,
        mensajes: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperatura: float | None = None,
        presence_penalty: float | None = None,
        max_tokens: int | None = None,
        on_reasoning: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        """Petición estructurada para el bucle agéntico con native ``tools`` en llama-server.

        Si ``on_reasoning`` está definido, usa SSE (``stream: true``) para emitir
        el pensamiento ``<think>`` / ``reasoning_content`` en vivo mientras ensambla
        ``content`` y ``tool_calls``. Mantiene la arquitectura D5/R4 intacta.
        """
        modelo = self.config.modelo
        if not modelo:
            disponibles = self.modelos()
            if not disponibles:
                raise ErrorLLM("el servidor local no anuncia ningun modelo")
            modelo = disponibles[0]

        temp = float(temperatura) if temperatura is not None else 0.15
        pres_pen = float(presence_penalty) if presence_penalty is not None else 0.0
        mtok = int(max_tokens) if max_tokens is not None else int(self.config.max_tokens)
        thinking = bool(getattr(self.config, "thinking_habilitado", True))
        usar_stream = callable(on_reasoning)

        cuerpo: dict[str, Any] = {
            "model": modelo,
            "messages": mensajes,
            "temperature": temp,
            "top_p": float(getattr(self.config, "top_p", 0.9)),
            "presence_penalty": pres_pen,
            "max_tokens": mtok,
            "stream": usar_stream,
            "chat_template_kwargs": {"enable_thinking": thinking},
            "extra_body": {"chat_template_kwargs": {"enable_thinking": thinking}},
        }
        presupuesto = getattr(self.config, "reasoning_budget", -1)
        if thinking and isinstance(presupuesto, int) and not isinstance(presupuesto, bool) and presupuesto > 0:
            cuerpo["reasoning_budget"] = int(presupuesto)
            cuerpo["extra_body"]["reasoning_budget"] = int(presupuesto)
        if tools:
            cuerpo["tools"] = tools
            cuerpo["tool_choice"] = "auto"

        if usar_stream:
            gen_inicio = _cancel_gen
            if _esta_cancelado(gen_inicio):
                return {"content": "", "tool_calls": [], "reasoning": ""}
            partes = urlsplit(self.config.url)
            ruta = f"{partes.path.rstrip('/')}/chat/completions"
            datos_bytes = json.dumps(cuerpo, ensure_ascii=False).encode("utf-8")
            cabeceras = {
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
            }
            chunks_texto: list[str] = []
            chunks_raz: list[str] = []
            calls_by_idx: dict[int, dict[str, str]] = {}
            conexion = HTTPConnection(
                partes.hostname or "127.0.0.1",
                partes.port or 1234,
                timeout=max(float(self.config.timeout), 120.0),
            )
            _registrar_conexion(conexion)
            try:
                if callable(getattr(conexion, "connect", None)):
                    conexion.connect()
                    _registrar_conexion(conexion, getattr(conexion, "sock", None))
                conexion.request("POST", ruta, body=datos_bytes, headers=cabeceras)
                respuesta = conexion.getresponse()
                if respuesta.status >= 400:
                    raise ErrorLLM(f"el LLM local respondio HTTP {respuesta.status}")
                while True:
                    if _esta_cancelado(gen_inicio):
                        return {"content": "", "tool_calls": [], "reasoning": ""}
                    linea = respuesta.readline()
                    if not linea:
                        break
                    linea_str = linea.decode("utf-8", errors="replace").strip()
                    if not linea_str or not linea_str.startswith("data: "):
                        continue
                    crudo = linea_str[6:].strip()
                    if crudo == "[DONE]":
                        break
                    try:
                        d = json.loads(crudo)
                    except Exception:
                        continue
                    choices = d.get("choices") or []
                    if not choices or not isinstance(choices[0], dict):
                        continue
                    delta = choices[0].get("delta") or {}
                    if not isinstance(delta, dict):
                        continue
                    rc = delta.get("reasoning_content") or delta.get("reasoning")
                    if isinstance(rc, str) and rc:
                        chunks_raz.append(rc)
                        try:
                            on_reasoning(rc)  # type: ignore[misc]
                        except Exception:
                            pass
                    ct = delta.get("content")
                    if isinstance(ct, str) and ct:
                        chunks_texto.append(ct)
                    tc_deltas = delta.get("tool_calls")
                    if isinstance(tc_deltas, list):
                        for tc in tc_deltas:
                            if not isinstance(tc, dict):
                                continue
                            idx = int(tc.get("index", 0) or 0)
                            if idx < 0 or (idx not in calls_by_idx and len(calls_by_idx) >= 8):
                                continue
                            slot = calls_by_idx.setdefault(idx, {"name": "", "arguments": ""})
                            fn = tc.get("function")
                            if isinstance(fn, dict):
                                if isinstance(fn.get("name"), str) and len(slot["name"]) < 120:
                                    slot["name"] += fn["name"]
                                if (
                                    isinstance(fn.get("arguments"), str)
                                    and len(slot["arguments"]) < 65_536
                                ):
                                    slot["arguments"] += fn["arguments"]
            except (OSError, HTTPException) as exc:
                if _esta_cancelado(gen_inicio):
                    return {"content": "", "tool_calls": [], "reasoning": ""}
                raise ErrorLLM(f"sin respuesta del LLM local en stream agente: {exc}") from exc
            finally:
                _desregistrar_conexion(conexion)
                conexion.close()

            tool_calls_stream: list[dict[str, Any]] = []
            for idx in sorted(calls_by_idx)[:8]:
                slot = calls_by_idx[idx]
                nombre = slot["name"].strip()
                if (
                    not nombre
                    or len(nombre) > 120
                    or any(ord(ch) < 32 for ch in nombre)
                ):
                    continue
                args_dict: dict[str, Any] = {}
                raw_a = slot["arguments"].strip()
                if raw_a:
                    try:
                        parsed = json.loads(raw_a)
                    except Exception:
                        continue
                    if not isinstance(parsed, dict):
                        continue
                    args_dict = parsed
                tool_calls_stream.append({"name": nombre, "arguments": args_dict})

            texto_s = _limpiar_canales_gemma("".join(chunks_texto))
            return {
                "content": texto_s[:MAX_CARACTERES_SALIDA],
                "tool_calls": tool_calls_stream,
                "reasoning": "".join(chunks_raz).strip()[:4000],
            }

        datos = self._peticion("/chat/completions", cuerpo)
        opciones = datos.get("choices")
        if not isinstance(opciones, list) or not opciones or not isinstance(opciones[0], dict):
            raise ErrorLLM("respuesta sin choices del LLM local")
        mensaje = opciones[0].get("message", {})
        if not isinstance(mensaje, dict):
            raise ErrorLLM("respuesta sin mensaje del LLM local")

        razonamiento = str(
            mensaje.get("reasoning_content") or mensaje.get("reasoning") or ""
        ).strip()

        raw_calls = mensaje.get("tool_calls") or []
        tool_calls: list[dict[str, Any]] = []
        if isinstance(raw_calls, list):
            for call in raw_calls[:8]:
                if not isinstance(call, dict):
                    continue
                fn = call.get("function")
                if not isinstance(fn, dict):
                    continue
                nombre = str(fn.get("name") or "").strip()
                if (
                    not nombre
                    or len(nombre) > 120
                    or any(ord(ch) < 32 for ch in nombre)
                ):
                    continue
                raw_args = fn.get("arguments")
                if isinstance(raw_args, dict):
                    args_dict = raw_args
                elif isinstance(raw_args, str) and raw_args.strip():
                    if len(raw_args) > 65_536:
                        continue
                    try:
                        parsed = json.loads(raw_args)
                    except Exception:
                        continue
                    if not isinstance(parsed, dict):
                        continue
                    args_dict = parsed
                elif raw_args in (None, ""):
                    args_dict = {}
                else:
                    continue
                tool_calls.append({"name": nombre, "arguments": args_dict})

        contenido = mensaje.get("content")
        if isinstance(contenido, list):
            contenido = "".join(
                p.get("text", "") if isinstance(p, dict) else str(p) for p in contenido
            )
        texto = _limpiar_canales_gemma(str(contenido or "")) if isinstance(contenido, str) else ""

        return {
            "content": texto[:MAX_CARACTERES_SALIDA],
            "tool_calls": tool_calls,
            "reasoning": razonamiento[:4000],
        }


class ProveedorTexto(Protocol):
    """Contrato minimo de la voz. Ningun proveedor puede ejecutar acciones."""

    def responder(self, texto: str, *, tono: str = "", app: str = "") -> str | None: ...


class VozLocal:
    """Atenea escribiendo con un modelo local; cae a plantillas si falla.

    Con D25 la voz tambien calla mientras el Resource Guard detecta
    juego/stream: no se hace ninguna peticion al modelo, asi que no hay
    inferencia compitiendo por GPU y el texto sale de las plantillas propias.
    La bandera se inyecta (``en_gaming``) para poder probarla sin hilos ni GPU.
    """

    def __init__(
        self,
        cliente: ClienteLLMLocal | None = None,
        *,
        en_gaming: Callable[[], bool] | None = None,
    ) -> None:
        self.cliente = cliente or ClienteLLMLocal(config_desde_entorno())
        self._historial: deque[dict[str, str]] = deque(
            maxlen=self.cliente.config.max_historial
        )
        self._en_gaming = en_gaming
        self.ultimo_error = ""
        self.pausada_por_gaming = False

    def _mensajes(self, texto: str, tono: str, app: str) -> list[dict[str, str]]:
        sistema = SISTEMA.format(tono=tono or "altiva")
        try:
            from core.idioma import directiva_idioma, idioma_conversacion

            idioma = idioma_conversacion(texto, list(self._historial))
            sistema += "\n\n" + directiva_idioma(idioma)
        except Exception:
            pass
        try:
            from skills.installer import obtener_resumen_skills_para_prompt
            resumen_skills = obtener_resumen_skills_para_prompt()
            if resumen_skills:
                sistema += f"\n{resumen_skills}\n"
        except Exception:
            pass
        if app:
            sistema += (
                f"\nLa ultima app mencionada fue {app}. No la abras: solo conversa "
                "si viene al caso y nunca prometas abrirla tu misma."
            )
        limpio = redactar(texto)[:MAX_CARACTERES_ENTRADA]
        return [
            {"role": "system", "content": sistema},
            *self._historial,
            {"role": "user", "content": limpio},
        ]

    def responder(self, texto: str, *, tono: str = "", app: str = "") -> str | None:
        """Devuelve texto o ``None``; nunca lanza hacia la capa de persona."""
        self.ultimo_error = ""
        self.pausada_por_gaming = False
        # D25: la comprobacion va antes de construir mensajes o tocar el
        # cliente. En gaming no hay peticion HTTP, consumo de GPU ni historial.
        if self.cliente.config.pausar_en_gaming and self._en_gaming is not None:
            try:
                en_juego = bool(self._en_gaming())
            except Exception:  # noqa: BLE001 - R5: si no se puede medir, se calla
                en_juego = True
            if en_juego:
                self.pausada_por_gaming = True
                self.ultimo_error = "modo gaming: voz local pausada"
                return None
        mensajes = self._mensajes(texto, tono, app)
        try:
            respuesta = self.cliente.responder(mensajes)
        except ErrorLLM as exc:
            self.ultimo_error = str(exc)
            return None
        self._historial.append({"role": "user", "content": mensajes[-1]["content"]})
        self._historial.append({"role": "assistant", "content": respuesta})
        return redactar(respuesta)

    def limpiar(self) -> None:
        """Olvida el historial de la voz sin tocar la configuracion."""
        self._historial.clear()
        self.ultimo_error = ""


def crear_voz(
    ruta_settings: Path | None = None,
    *,
    cliente: ClienteLLMLocal | None = None,
    en_gaming: Callable[[], bool] | None = None,
) -> ProveedorTexto | None:
    """Devuelve la voz local solo si fue activada de forma explicita."""
    config: ConfigLLM | None
    if cliente is None:
        try:
            config = config_desde_entorno(ruta_settings)
        except (ValueError, TypeError, OSError):
            # Una configuracion rota de un modulo opcional no puede tumbar
            # Atenea: se usan las plantillas propias (R5, ante la duda rechazar).
            return None
        if not config.habilitado:
            return None
        cliente = ClienteLLMLocal(config)
    else:
        config = cliente.config

    if (
        en_gaming is None
        and config is not None
        and config.habilitado
        and config.pausar_en_gaming
    ):
        # El detector se crea solo si la voz esta encendida: nadie pone un hilo
        # de telemetria en una Atenea que sigue usando plantillas. Se importa
        # aqui para mantener la capa de texto desacoplada del monitor.
        from monitoring.resource_guard import DetectorGaming

        descargar: Callable[[], None] | None = None
        if config is not None and config.descargar_en_gaming:
            control = cliente

            def descargar() -> None:
                # Solo se llama en la transicion a gaming, desde el hilo del
                # detector. La recarga la hace el servidor al siguiente mensaje.
                control.descargar_modelo()

        detector = DetectorGaming(al_entrar=descargar)
        # Unica muestra sincronica: ocurre al activar la voz, no por mensaje.
        # Sin esto, el primer turno podria llamar al modelo antes de que el
        # hilo sepa que hay un juego abierto. Si ya hay juego, aqui mismo se
        # pide la expulsion del modelo (D26).
        detector.actualizar()
        detector.iniciar()
        en_gaming = detector
    return VozLocal(cliente, en_gaming=en_gaming)
