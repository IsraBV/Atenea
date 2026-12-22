"""API local de Atenea (FastAPI, solo 127.0.0.1) - seccion 5.1 del documento.

API local para la app nativa de Atenea y sus servicios auxiliares. Toda petición
de datos exige el token ``X-Atenea-Token``. La extracción de documentos no pasa
por el orquestador y su texto se devuelve siempre como dato (R4/C10).
"""
from __future__ import annotations

import base64
import json
import logging
import math
import os
import re
from collections import deque
from datetime import datetime, timezone
import secrets
import subprocess  # nosec B404 - usado por el fallback de /obs/escena y el overlay
import sys
import tempfile
import threading
import time
import unicodedata
import uuid
import webbrowser
from contextlib import nullcontext
from html import escape
from pathlib import Path
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, File, Header, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from pydantic import AliasChoices, BaseModel, Field, field_validator

try:
    from core.env_local import cargar_env
    cargar_env()
except Exception:
    logging.getLogger("atenea.api").warning(
        "No se pudo cargar la configuración de entorno local.",
        exc_info=True,
    )

from brain.documentos import EXTENSIONES, LIMITE_ARCHIVO_BYTES, extraer_texto
from core import config_panel, evidencia_visual, progreso, visual_grounding
from core.ack import acuse_para
from core.adjuntos_chat import MAX_ADJUNTO_CHAT_BYTES, generar_informe_estatico
from core.orchestrator import AccionInexistente, Orquestador, ParametrosInvalidos
from core.permissions import (
    DIR_CONFIG,
    PermissionDenied,
    alcance_permisos_chat,
    autorizar_proyecto_temporalmente,
    cargar_config,
)
from skills import gmail as gmail_skill
from skills import spotify as spotify_skill
from skills.memory import memoria_actual

logger = logging.getLogger("atenea.api")


def _host_local(valor: str | None) -> str:
    """En 0.1 la API solo escucha en 127.0.0.1 (seccion 7.2).

    Cualquier otro valor en settings.toml se ignora a proposito: no se expone
    la API fuera de loopback ni por error de configuracion.
    """
    limpio = str(valor or "").strip().lower()
    if limpio in {"127.0.0.1", "localhost", "::1"}:
        return "127.0.0.1"
    return "127.0.0.1"


HOST = _host_local(cargar_config().host)
PUERTO = 8765
TOKEN_POR_DEFECTO = (
    os.environ.get("ATENEA_TOKEN", "").strip() or config_panel.leer_token_local()
)


class PeticionTexto(BaseModel):
    texto: str = Field(default="", max_length=5_000_000)
    texto_usuario: str | None = Field(default=None, max_length=500_000)
    imagenes: list[str] = Field(
        default_factory=list,
        max_length=100,
        validation_alias=AliasChoices("imagenes", "image", "imagen"),
    )
    archivos_info: list[dict[str, Any]] = Field(default_factory=list)
    chat_id: str | None = None
    proyecto_id: str | None = None
    origen_voz: bool = False
    es_chat_seguidores: bool = False
    # El worker del stream reproduce el audio él mismo; si se deja el TTS
    # automático de /chat se sintetiza dos veces la misma respuesta.
    sin_tts: bool = False
    # Los chats de seguidores no deben robar el "chat activo" que usa la voz:
    # cada seguidor tiene el suyo y no es el chat de Israel en el panel.
    no_fijar_chat_activo: bool = False
    progreso_id: str | None = Field(default=None, max_length=64)

    @field_validator("texto")
    @classmethod
    def _texto_o_imagen(cls, v: str, info: Any = None) -> str:
        return str(v or "")

    def model_post_init(self, __context: Any) -> None:
        recibidas = len(self.imagenes or [])
        limpias: list[str] = []
        for img in self.imagenes or []:
            if not isinstance(img, str):
                continue
            s = img.strip()
            if not s.startswith("data:image/"):
                continue
            if len(s) > 6_000_000:
                continue
            limpias.append(s)
        self.imagenes = limpias
        # Validar DESPUÉS de filtrar: antes, una imagen descartada silenciosamente
        # con texto cualquiera devolvía 200 sin imagen y el modelo no la veía.
        if recibidas and not limpias:
            raise ValueError(
                "La imagen pegada no se pudo enviar: usa data:image/... de hasta 6.000.000 caracteres"
            )
        if not str(self.texto or "").strip() and not self.imagenes:
            raise ValueError("texto o imagen válida requerido")


class PeticionProyecto(BaseModel):
    nombre: str = Field(min_length=1, max_length=120)
    carpeta: str = Field(default="", max_length=500)


class PeticionChatNuevo(BaseModel):
    proyecto_id: str | None = None
    titulo: str = Field(default="Nuevo chat", max_length=120)
    carpeta: str | None = Field(default=None, max_length=500)


class PeticionEjecutar(BaseModel):
    accion: str = Field(min_length=1)
    parametros: dict[str, Any] = Field(default_factory=dict)


class PeticionConfirmar(BaseModel):
    id: str = Field(min_length=1)
    respuesta: str = ""
    progreso_id: str | None = Field(default=None, max_length=64)


class PeticionApp(BaseModel):
    app: str = Field(min_length=1)
    ejecutable: str = ""
    quitar: bool = False
    confirmar: bool = False


class PeticionMultimedia(BaseModel):
    sin_confirmacion: bool
    confirmar: bool = False


def _formatear_propuesta_terminal(
    permisos: Any, parametros: dict[str, Any], nivel: Any
) -> tuple[str, str, str]:
    comando = str(parametros.get("comando") or "").strip()
    if not comando:
        raise ValueError("la propuesta no contiene un comando")
    cwd = str(permisos.validar_cwd_terminal(str(parametros.get("cwd") or "")))
    timeout = int(parametros.get("timeout") or 120)
    comando_visible = progreso.redactar_detalle(comando)
    mensaje = (
        f"Propuesta de terminal (N{int(nivel or 0)}):\n"
        f"Comando: {comando_visible}\n"
        f"Directorio de trabajo: {cwd}\n"
        f"Tiempo límite: {timeout} s.\n"
        "No ejecuté nada todavía. Revisa la propuesta y responde «sí» para "
        "autorizarla o «no» para cancelarla."
    )
    detalle = (
        f"$ {comando_visible}\ncwd: {cwd}\ntimeout: {timeout}s\n"
        "No ejecutado; permiso pendiente."
    )
    return mensaje, cwd, detalle


def _es_confirmacion_pendiente(texto: str) -> bool:
    frase = re.sub(r"[^\w\s]+", " ", str(texto or ""), flags=re.UNICODE)
    frase = re.sub(r"\s+", " ", frase).strip()
    return frase in {
        "si",
        "confirmo",
        "te confirmo",
        "si confirmo",
        "si te confirmo",
        "confirmado",
        "autorizo",
        "te autorizo",
        "si autorizo",
        "de acuerdo",
        "adelante",
        "si adelante",
        "hazlo",
        "dale",
        "si dale",
        "claro",
        "ok",
        "vale",
        "va hazlo",
        "vas hazlo",
        "si hazlo",
        "hazlo tu",
        "deberias poder hacerlo tu",
    }


class PeticionSpotify(BaseModel):
    codigo: str = ""
    estado: str = ""
    playlist: str = ""


def detectar_emocion_texto(texto: str) -> str:
    """Clasifica el estado emocional de Atenea según el tono y contenido de su respuesta.

    Estados del Orbe Emocional estilo Jarvis:
    - pensativa / duda: Tonos magenta y cian alternando ("hmm...", duda, análisis contemplativo).
    - enojada / firme: Rojo carmesí / rubí neón (alertas de seguridad, límites, bloqueos estrictos).
    - triste / melancolica: Azul marino profundo / violeta tenue (disculpas sentidas, pérdidas, fallos).
    - alegre / entusiasta: Oro brillante / ámbar solar (éxito, festejos, afirmaciones alegres, ánimo).
    - serena / lista: Su cian y púrpura armónico habitual (balance y reposo).
    """
    if not texto:
        return "serena"
    t = str(texto).lower().strip()

    # 0. Etiqueta explícita de emoción [emocion: <estado>] usada por Atenea
    m_tag = re.search(r"\[emocion:\s*([a-zA-ZáéíóúÁÉÍÓÚñÑ]+)\]", t)
    if m_tag:
        tag = m_tag.group(1).lower()
        if tag in {"enojada", "firme", "alerta", "rojo"}:
            return "enojada"
        if tag in {"triste", "melancolica", "melancólica", "azul"}:
            return "triste"
        if tag in {"alegre", "entusiasta", "feliz", "oro", "dorado", "amarillo"}:
            return "alegre"
        if tag in {"pensativa", "duda", "hmm", "morado", "magenta"}:
            return "pensativa"
        if tag in {"sorpresa", "asombro", "electrico"}:
            return "sorpresa"
        if tag in {"curiosa", "verde", "esmeralda"}:
            return "curiosa"
        if tag in {"orgullosa", "violeta", "lila"}:
            return "orgullosa"
        if tag in {"tierna", "rosa", "carinosa"}:
            return "tierna"
        if tag in {"nerviosa", "naranja", "ansiosa"}:
            return "nerviosa"
        if tag in {"serena", "lista", "cian", "neutra"}:
            return "serena"

    # 1. Pensativa / Con duda ("hmm...", contemplando, analizando)
    if (
        t.startswith(("hmm", "veamos", "déjame ver", "dejame ver"))
        or any(c in t for c in ("🤔", "🧐"))
        or re.search(
            r"\b(hmm+|veamos|déjame revisar|analizando|evaluando|reflexion|curioso|quizás|tal vez|contemplando|interesante)\b",
            t,
        )
    ):
        return "pensativa"

    # 2. Enojada / Firme (alertas, bloqueos, seguridad estricta)
    if re.search(
        r"\b(peligro|prohibido|inaceptable|rechazad[oa]|bloquead[oa]|detente|alto|grave|infracci[oó]n|violaci[oó]n|estricto|alerta|seguridad estricta)\b",
        t,
    ) or re.search(r"(no puedo permitir|bajo ninguna circunstancia|acceso denegado)", t):
        return "enojada"

    # 3. Triste / Melancólica (disculpas sentidas, pérdidas, fallos sentidos)
    if re.search(
        r"\b(triste|lamentable|desafortunad[oa]|lo siento|perd[oó]n|pesar|pena|melancol|nostalg|fall[oó]|descanse en paz)\b",
        t,
    ) or re.search(r"(qué lástima|me da pena|una disculpa sincera)", t):
        return "triste"

    # 4. Alegre / Entusiasta (éxito, festejos, ánimo, victorias)
    if (
        re.search(
            r"\b(genial|excelente|maravillos[oa]|incre[ií]ble|perfect[oa]|felicidades|éxito|victoria|gol|chido|fabulos[oa]|súper|celebr|divertid[oa]|jaja|jeje|con gusto|vamos)\b",
            t,
        )
        or re.search(r"(¡claro que sí!|¡listo!|¡hecho!|me da mucho gusto)", t)
        or any(c in t for c in ("🎉", "✨", "🚀", "🔥", "🏆", "👏", "🥳", "😄", "😁"))
    ):
        return "alegre"

    # 5. Paleta ampliada (estados con color propio en la esfera)
    if re.search(r"\b(sorpresa|asombro|asombrad[oa]|wow|uau)\b", t) or any(c in t for c in ("😱", "🤩")):
        return "sorpresa"
    if re.search(r"\b(curios[oa]|con inter[eé]s|explorando|indagando)\b", t):
        return "curiosa"
    if re.search(r"\b(orgullos[oa]|un logro|bien hecho)\b", t):
        return "orgullosa"
    if re.search(r"\b(tiern[oa]|cariños[oa]|un mimo|un abrazo)\b", t):
        return "tierna"
    if re.search(r"\b(nervios[oa]|ansios[oa]|inquiet[oa]|preocupad[oa])\b", t):
        return "nerviosa"

    return "serena"


def emocion_y_duracion_respuesta(
    texto: str, aplicar_marca: bool = True
) -> tuple[str, int]:
    """Color que debe mostrar el orbe y cuántos segundos se mantiene.

    Si Atenea escribió su marca `[orbe: ...]` o Israel fijó un color, manda
    mientras esté vigente; si no, se clasifica el texto y se usa la duración
    corta por defecto de la paleta.
    """
    try:
        from core import estado_orbe

        if aplicar_marca:
            estado_orbe.aplicar_marca_orbe(texto) or estado_orbe.aplicar_declaracion_orbe(texto)
        return estado_orbe.resolver_respuesta(texto)
    except Exception:
        return detectar_emocion_texto(texto), 0


def aplicar_marca_orbe_respuesta(texto: str) -> dict[str, Any] | None:
    """Atenea puede decidir su color, posición o tamaño con marca invisible o frase."""
    try:
        from core import estado_orbe

        color_res = (
            estado_orbe.aplicar_marca_orbe(texto)
            or estado_orbe.aplicar_declaracion_orbe(texto)
        )
        esfera_res = estado_orbe.aplicar_marcas_esfera(texto)
        return color_res or esfera_res
    except Exception:
        return None


def asegurar_duracion_dicha(texto: str, segundos: int) -> str:
    """Si Atenea cambió su orbe, el texto SIEMPRE dice cuánto dura."""
    if not texto or segundos <= 0:
        return texto
    if re.search(rf"\b{segundos}\s*(?:segundos?|s)\b", texto.lower()):
        return texto
    return f"{texto.rstrip()} Me quedo {segundos} segundos así."


def historial_dentro_del_contexto(
    historial: list[dict[str, Any]],
    *,
    texto: str,
    dir_config: Path,
    origen_voz: bool,
    agresivo: bool = False,
    imagenes: list[Any] | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """Comprime el historial si el prompt se acerca al ``ctx_size`` del motor.

    El resumen es extractivo y local: no hace otra inferencia y el chat que ve
    el usuario queda intacto. ``agresivo`` se usa solo como red de seguridad
    cuando, aun comprimido, el motor devolvió un error de contexto.
    """
    try:
        from brain.conversacion.compresion_chat import (
            RESERVA_SISTEMA_EXTRA,
            comprimir_historial,
            ctx_efectivo,
            tokens_de_imagenes,
        )
        from brain.qwen import _SISTEMA_CONVERSA

        cfg = config_panel.leer_llm(dir_config)
        # ``/props`` manda: si el motor en marcha sigue en 8192 no se presupuesta
        # como si ya tuviera 16384 (evita seguir provocando el 400 hasta que se
        # reinicie el llama-server).
        ctx_size = ctx_efectivo(cfg.get("ctx_size", 8192))
        max_tokens = max(128, int(cfg.get("max_tokens", 3500) or 3500))
        if origen_voz:
            max_tokens = min(
                max_tokens, max(32, int(cfg.get("max_tokens_voz", 512) or 512))
            )
        # Las imágenes y los bloques extra del system (skills, diseño, memoria,
        # programación) también ocupan contexto y antes no se contaban.
        reserva_extra = tokens_de_imagenes(imagenes) + RESERVA_SISTEMA_EXTRA
        resultado, comprimido = comprimir_historial(
            historial,
            system_text=_SISTEMA_CONVERSA,
            texto=texto,
            ctx_size=ctx_size,
            max_tokens=max_tokens,
            agresivo=agresivo,
            reserva_extra=reserva_extra,
        )
        if comprimido:
            # WARNING para que quede constancia: el logger de uvicorn descarta
            # INFO de loggers ajenos y esta línea es la prueba de la compresión.
            logger.warning(
                "Historial comprimido por contexto: %s -> %s mensajes",
                len(historial),
                len(resultado),
            )
        return resultado, comprimido
    except Exception:
        logger.warning("No se pudo comprimir el historial para el contexto", exc_info=True)
        return historial, False


async def handle_overlay_message(app: FastAPI, ws: WebSocket, msg: dict) -> None:
    """Procesa mensajes del overlay Tauri vía WebSocket."""
    mtype = msg.get("type")
    try:
        if mtype == "emotion":
            app.state.overlay_emotion = msg.get("emotion", "serena")
        elif mtype == "speaking":
            app.state.overlay_speaking = msg.get("value", False)
        elif mtype == "listening":
            app.state.overlay_listening = msg.get("value", False)
        elif mtype == "thinking":
            app.state.overlay_thinking = msg.get("value", False)
        elif mtype == "mouth":
            app.state.overlay_mouth = msg.get("value", 0.0)
        elif mtype == "mouse_pos":
            app.state.overlay_mouse_x = msg.get("x", 0.0)
            app.state.overlay_mouse_y = msg.get("y", 0.0)
        elif mtype == "position":
            app.state.overlay_pos_x = msg.get("x", 0.0)
            app.state.overlay_pos_y = msg.get("y", 0.0)
        elif mtype == "walk_to":
            app.state.overlay_target_x = msg.get("x", 0)
            app.state.overlay_target_y = msg.get("y", 0)
        elif mtype == "interact_window":
            app.state.overlay_interact = msg.get("title", "")
        elif mtype == "ping":
            await ws.send_json({"type": "pong"})
        elif mtype == "request_obstacles":
            obstacles = scan_windows_for_overlay()
            await ws.send_json({"type": "obstacles_update", "obstacles": obstacles})
    except Exception as e:
        logger.debug(f"Overlay message handler error: {e}")

def scan_windows_for_overlay() -> list:
    """Escanea ventanas para pathfinding del overlay."""
    try:
        import pygetwindow as gw
        windows = []
        for w in gw.getAllWindows():
            if w.isVisible and w.width > 10 and w.height > 10:
                windows.append({
                    "rect": [w.left, w.top, w.width, w.height],
                    "title": w.title,
                    "is_icon": False
                })
        return windows
    except Exception:
        return []


def _preview_gmail_enviar(parametros: dict[str, Any]) -> str:
    return (
        f"Voy a enviar un correo a: {parametros.get('destinatario', '')}\n"
        f"Asunto: {parametros.get('asunto', '')}\n\n"
        f"Cuerpo:\n{parametros.get('cuerpo', '')}\n\n"
        "¿Confirmas el envío?"
    )


def crear_app(
    orquestador: Orquestador | None = None,
    token: str | None = None,
    dir_config: Path | None = None,
) -> FastAPI:
    orch = orquestador or Orquestador(origen="api")
    clave = token if token is not None else TOKEN_POR_DEFECTO
    base_config = Path(dir_config) if dir_config is not None else DIR_CONFIG
    pendientes: dict[str, dict[str, Any]] = {}
    from memory.chat_store import ChatStore
    chats = ChatStore()
    proceso_overlay: list[Any] = [None]
    # Avatar que pasea por el escritorio (overlay_desktop.py). Slot propio para
    # abrirlo/cerrarlo sin tocar el dock flotante.
    proceso_avatar: list[Any] = [None]
    ultimo_evento_voz: list[float] = [0.0]
    ultimo_chat_activo: list[str | None] = [None]
    # Actividad real del usuario con Atenea (chat, voz, configuración...). El
    # overlay la lee para no lanzar iniciativa mientras se está hablando o
    # trabajando con ella. Arranca "ahora" para ser conservador tras reinicio.
    ultima_interaccion_usuario: list[float] = [time.time()]
    # Aviso de cierre inesperado detectado en el arranque (fuera del repositorio).
    aviso_cierre_previo: list[dict[str, Any] | None] = [None]

    # Modo Seguro: si una autorreparación previa quedó interrumpida, revertirla al arrancar.
    try:
        from core import autoreparacion

        recuperadas = autoreparacion.verificar_recuperacion_arranque()
        if recuperadas:
            logger.warning("Modo Seguro recuperó %d transacción(es) interrumpida(s).", len(recuperadas))
    except Exception:
        logger.debug("No se pudo verificar recuperación de autorreparación al arrancar.", exc_info=True)

    app = FastAPI(title="Atenea 0.1", docs_url=None, redoc_url=None)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://tauri.localhost",
            "https://tauri.localhost",
            "tauri://localhost",
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:1420",
            "http://127.0.0.1:1420",
            "http://127.0.0.1:8765",
            "http://localhost:8765",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def verificar_token(x_atenea_token: str = Header(default="")) -> None:
        if not clave:
            raise HTTPException(status_code=503, detail="token no configurado")
        try:
            correcto = secrets.compare_digest(x_atenea_token, clave)
        except TypeError:
            correcto = False
        if not correcto:
            raise HTTPException(status_code=401, detail="token invalido")

    dependencia = [Depends(verificar_token)]

    @app.middleware("http")
    async def registrar_interaccion_usuario(request: Request, call_next: Any) -> Response:
        # Solo una acción real cuenta: los sondeos GET del overlay no.
        # /chat/mensaje_asistente es la propia iniciativa, no la del usuario.
        if (
            request.method in {"POST", "PUT", "PATCH", "DELETE"}
            and request.url.path != "/chat/mensaje_asistente"
        ):
            ultima_interaccion_usuario[0] = time.time()
        return await call_next(request)

    @app.get("/salud")
    def salud() -> dict[str, str]:
        return {"estado": "ok", "servicio": "atenea"}

    @app.get("/autoverificacion/estado", dependencies=dependencia)
    def estado_autoverificacion() -> dict[str, Any]:
        """Ultimos informes de verificacion/reparacion de acciones."""
        from core import autoverificacion

        return {"informes": autoverificacion.ultimos_informes()}

    @app.get("/cierre/estado", dependencies=dependencia)
    def estado_cierre() -> dict[str, Any]:
        """Aviso pendiente de cierre inesperado (no lo consume)."""
        aviso = aviso_cierre_previo[0]
        try:
            from core import cierre_estado

            aviso = cierre_estado.leer_aviso() or aviso
        except Exception:  # noqa: BLE001 - el estado es informativo
            pass
        return {
            "ok": True,
            "hubo_cierre_inesperado": bool(aviso),
            "momento": str(aviso.get("momento") or "") if aviso else "",
            "fallos": list(aviso.get("fallos") or []) if aviso else [],
        }

    @app.post("/cierre/descartar", dependencies=dependencia)
    def descartar_cierre() -> dict[str, Any]:
        """Descarta el aviso de cierre inesperado una vez leído por el usuario."""
        aviso_cierre_previo[0] = None
        try:
            from core import cierre_estado

            cierre_estado.consumir_aviso()
        except Exception:
            pass
        return {"ok": True}

    def _ruta_notas_locales() -> Path:
        return Path(base_config) / "notas_locales.json"

    def _leer_notas_locales() -> list[dict[str, Any]]:
        ruta = _ruta_notas_locales()
        if not ruta.exists():
            return []
        try:
            datos = json.loads(ruta.read_text(encoding="utf-8"))
            if isinstance(datos, list):
                return [n for n in datos if isinstance(n, dict)]
        except Exception:
            pass
        return []

    def _escribir_notas_locales(notas: list[dict[str, Any]]) -> None:
        ruta = _ruta_notas_locales()
        ruta.parent.mkdir(parents=True, exist_ok=True)
        tmp = ruta.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(notas, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, ruta)

    @app.get("/notas", dependencies=dependencia)
    def listar_notas_locales() -> dict[str, Any]:
        return {"ok": True, "notas": _leer_notas_locales()}

    @app.post("/notas", dependencies=dependencia)
    def guardar_nota_local(p: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
        notas = _leer_notas_locales()
        nota_id = str(p.get("id") or "").strip() or uuid.uuid4().hex[:12]
        titulo = str(p.get("titulo") or "Nota sin título").strip() or "Nota sin título"
        contenido = str(p.get("contenido") or "")
        ahora = time.strftime("%Y-%m-%d %H:%M")
        actualizada = {
            "id": nota_id,
            "titulo": titulo,
            "contenido": contenido,
            "actualizada": ahora,
        }
        encontrada = False
        for idx, item in enumerate(notas):
            if str(item.get("id") or "") == nota_id:
                notas[idx] = actualizada
                encontrada = True
                break
        if not encontrada:
            notas.insert(0, actualizada)
        _escribir_notas_locales(notas)
        return {"ok": True, "nota": actualizada, "notas": notas}

    @app.delete("/notas/{nota_id}", dependencies=dependencia)
    def eliminar_nota_local(nota_id: str) -> dict[str, Any]:
        notas = [n for n in _leer_notas_locales() if str(n.get("id") or "") != nota_id]
        _escribir_notas_locales(notas)
        return {"ok": True, "notas": notas}

    @app.get("/visor3d/solicitud", dependencies=dependencia)
    def visor3d_solicitud() -> dict[str, Any]:
        try:
            from core import visor_solicitud

            dato = visor_solicitud.leer()
            return {"ok": True, "solicitud": dato}
        except Exception:
            return {"ok": True, "solicitud": None}

    @app.post("/visor3d/confirmar", dependencies=dependencia)
    def visor3d_confirmar(p: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
        try:
            from core import visor_solicitud

            id_sol = str(p.get("id") or "").strip()
            ruta = str(p.get("ruta") or "").strip()
            ok_carga = bool(p.get("ok", True))
            if id_sol:
                visor_solicitud.consumir(id_sol)
            if ruta:
                visor_solicitud.registrar_apertura(ruta, ok=ok_carga)
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    @app.get("/visor3d/modelo", dependencies=dependencia)
    def visor3d_servir_modelo(ruta: str) -> Response:
        p = Path(ruta).expanduser()
        if not p.is_file() or p.suffix.lower() not in {".glb", ".gltf"}:
            raise HTTPException(status_code=404, detail="Modelo 3D no encontrado")
        media = "model/gltf-binary" if p.suffix.lower() == ".glb" else "model/gltf+json"
        return Response(content=p.read_bytes(), media_type=media)

    @app.post("/app/abrir-carpeta", dependencies=dependencia)
    def abrir_carpeta_local(p: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
        ruta_raw = str(p.get("ruta") or "").strip()
        if not ruta_raw:
            raise HTTPException(status_code=400, detail="falta ruta")
        objetivo = Path(ruta_raw).expanduser()
        seleccionar = bool(p.get("seleccionar", False))
        try:
            if sys.platform == "win32":
                if seleccionar and objetivo.is_file():
                    subprocess.Popen(["explorer.exe", f"/select,{objetivo}"])
                elif objetivo.exists():
                    os.startfile(str(objetivo))
                elif objetivo.parent.exists():
                    os.startfile(str(objetivo.parent))
                else:
                    raise HTTPException(status_code=404, detail="ruta no encontrada")
            return {"ok": True}
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.post("/audio/probar", dependencies=dependencia)
    def probar_audio_sistema() -> dict[str, Any]:
        def _sonar() -> None:
            try:
                if sys.platform == "win32":
                    import winsound

                    for freq in (523, 659, 784, 1046):
                        winsound.Beep(freq, 110)
            except Exception:
                pass

        threading.Thread(target=_sonar, daemon=True, name="atenea-audio-test").start()
        return {"ok": True}

    @app.post("/configuracion/apps/descartar-propuesta", dependencies=dependencia)
    def descartar_propuesta_app(p: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
        app_id = str(p.get("app") or "").strip()
        if not app_id:
            raise HTTPException(status_code=400, detail="falta app")
        config_panel.descartar_propuesta(app_id)
        return {"ok": True, "propuestas": config_panel.propuestas_pendientes()}

    @app.post("/configuracion/token/olvidar", dependencies=dependencia)
    def olvidar_token_local(p: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
        if not bool(p.get("confirmar")):
            raise HTTPException(status_code=400, detail="falta confirmacion")
        config_panel.borrar_token_local()
        return {"ok": True}

    def _estado_vision_monitores() -> dict[str, Any]:
        from app.voz import vision_local

        tel = vision_local.obtener_telemetria()
        monitores = tel.get("monitores") or []
        visibles = sorted(int(i) for i in vision_local.cargar_monitores_visibles())
        voz = config_panel.leer_voz(base_config)
        return {
            "ok": True,
            "monitores": monitores,
            "visibles": visibles,
            "modo_stream": bool(voz.get("vision_modo_stream", False)),
            "comentario_auto": bool(voz.get("comentario_pantalla_habilitado", True)),
        }

    @app.get("/vision/monitores", dependencies=dependencia)
    def vision_listar_monitores() -> dict[str, Any]:
        try:
            return _estado_vision_monitores()
        except Exception as exc:
            return {"ok": False, "monitores": [], "visibles": [], "error": str(exc)}

    @app.post("/vision/monitores/toggle", dependencies=dependencia)
    def vision_toggle_monitor(p: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
        from app.voz import vision_local

        idx = int(p.get("indice", 0))
        activo = bool(vision_local.toggle_monitor_visible(idx))
        return {**_estado_vision_monitores(), "indice": idx, "activo": activo}

    @app.post("/vision/monitores/todos", dependencies=dependencia)
    def vision_monitores_todos(p: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
        from app.voz import vision_local

        if bool(p.get("visibles")):
            tel = vision_local.obtener_telemetria()
            total = len(tel.get("monitores") or []) or 1
            vision_local.fijar_monitores_visibles(list(range(total)))
        else:
            vision_local.fijar_monitores_visibles([])
        return _estado_vision_monitores()

    @app.post("/vision/comentar-pantalla", dependencies=dependencia)
    def vision_comentar_pantalla() -> dict[str, Any]:
        from app.voz import vision_local

        visibles = vision_local.cargar_monitores_visibles()
        if not visibles:
            return {
                "ok": False,
                "mensaje": "Todos los monitores están en rojo (privados). Pon al menos uno en verde.",
            }
        voz = config_panel.leer_voz(base_config)
        b64 = vision_local.capturar_b64(voz)
        if not b64:
            return {"ok": False, "mensaje": "No se pudo capturar pantalla."}

        def _worker() -> None:
            try:
                resumen = vision_local.analizar_pantalla_multimodal(
                    b64,
                    "Haz un comentario breve, natural y amigable en español sobre lo que ves en pantalla ahora mismo.",
                )
                texto = str(resumen or "").strip()
                if texto:
                    _sintetizar(texto, reproducir_local=True, emocion="curiosa")
            except Exception as exc:
                logger.warning("Error comentando pantalla desde dock: %s", exc)

        threading.Thread(target=_worker, daemon=True, name="atenea-dock-comment").start()
        return {"ok": True, "mensaje": "Mirando tu pantalla…"}

    @app.post("/vision/chat-lg", dependencies=dependencia)
    def vision_chat_lg() -> dict[str, Any]:
        from app.voz import vision_local

        def _worker() -> None:
            try:
                res = vision_local.capturar_chat_pantalla_lg()
                texto = str(res.get("respuesta") or res.get("texto") or "").strip()
                if texto:
                    _sintetizar(texto, reproducir_local=True, emocion="alegre")
            except Exception as exc:
                logger.warning("Error leyendo chat LG desde dock: %s", exc)

        threading.Thread(target=_worker, daemon=True, name="atenea-dock-chat-lg").start()
        return {"ok": True, "mensaje": "Leyendo chat en pantalla…"}

    @app.get("/capacidades", dependencies=dependencia)
    def obtener_capacidades() -> dict[str, Any]:
        """Devuelve los visores UI, runtimes y hardware detectados en la app Atenea."""
        from core import capabilities

        caps = capabilities.obtener_capacidades_app()
        return {
            "ok": True,
            "capacidades": {k: v.a_dict() for k, v in caps.items()},
            "resumen": capabilities.resumen_capacidades_texto(),
        }

    @app.get("/autoreparacion/planes", dependencies=dependencia)
    def listar_planes_reparacion() -> dict[str, Any]:
        """Lista los planes de autorreparacion en Modo Seguro."""
        from core import autoreparacion

        return {"ok": True, "planes": autoreparacion.listar_planes()}

    @app.post("/autoreparacion/proponer", dependencies=dependencia)
    def proponer_reparacion(payload: dict[str, Any]) -> dict[str, Any]:
        """Crea un plan de autorreparacion en Modo Seguro y devuelve el informe para permiso."""
        from core import autoreparacion

        try:
            plan = autoreparacion.proponer_plan(
                titulo=str(payload.get("titulo", "Autorreparación de Atenea")),
                que_fallo=str(payload.get("que_fallo", "")),
                que_hara=str(payload.get("que_hara", "")),
                cambios=list(payload.get("cambios", []) or []),
                como_lo_hara=list(payload.get("como_lo_hara", []) or []),
                pruebas_validar=list(payload.get("pruebas_validar", []) or []),
                tipo=str(payload.get("tipo", "reparacion")),
            )
            return {
                "ok": True,
                "plan_id": plan.plan_id,
                "estado": plan.estado,
                "plan": plan.a_dict(),
                "informe": autoreparacion.generar_informe_legible(plan),
            }
        except autoreparacion.ErrorAutorreparacion as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/autoreparacion/aprobar", dependencies=dependencia)
    def aprobar_reparacion(payload: dict[str, Any]) -> dict[str, Any]:
        """Ejecuta un plan aprobado en Modo Seguro (respaldo, validacion y rollback automatico)."""
        from core import autoreparacion

        plan_id = str(payload.get("plan_id", "")).strip()
        confirmado = bool(payload.get("permiso_explicito", False))
        chat_id = str(payload.get("chat_id", "") or "").strip()
        try:
            resultado = autoreparacion.ejecutar_plan(plan_id, permiso_explicito=confirmado)
        except autoreparacion.ErrorAutorreparacion as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        archivos = [str(a) for a in (resultado.get("archivos_modificados") or [])]
        # Un cambio en el overlay vive en un proceso aparte: reiniciarlo es
        # parte de "aplicar" el plan, si no el usuario no ve el resultado.
        if resultado.get("ok") and any(
            a in {"app/ui/overlay_dock.py", "app/voz/overlay_local.py"}
            for a in archivos
        ):
            try:
                _forzar_cierre_overlay()
                voz_overlay_abrir()
                resultado["overlay_reiniciado"] = True
            except Exception as exc:
                logger.warning("No se pudo reiniciar el overlay tras la reparación: %s", exc)
        if chat_id:
            try:
                chats.agregar_mensaje(
                    chat_id,
                    "assistant",
                    str(resultado.get("mensaje") or "Plan de Modo Seguro aplicado."),
                    meta={
                        "accion": "ejecutar_autorreparacion",
                        "plan_id": plan_id,
                        "estado": str(resultado.get("estado") or ""),
                    },
                )
            except Exception:
                logger.warning(
                    "Falló el clasificador determinista; se continuará con el principal.",
                    exc_info=True,
                )
        return resultado

    @app.post("/autoreparacion/rechazar", dependencies=dependencia)
    def rechazar_reparacion(payload: dict[str, Any]) -> dict[str, Any]:
        from core import autoreparacion

        plan_id = str(payload.get("plan_id", "")).strip()
        motivo = str(payload.get("motivo", "Rechazado por el usuario")).strip()
        return autoreparacion.rechazar_plan(plan_id, motivo=motivo)

    @app.post("/autoreparacion/revertir", dependencies=dependencia)
    def revertir_reparacion(payload: dict[str, Any]) -> dict[str, Any]:
        from core import autoreparacion

        plan_id = str(payload.get("plan_id", "")).strip()
        return autoreparacion.revertir_transaccion(plan_id)

    @app.post("/skills/inspeccionar", dependencies=dependencia)
    def api_inspeccionar_skill(payload: dict[str, Any]) -> dict[str, Any]:
        """Inspecciona compatibilidad, adaptaciones y brechas de visor ANTES de instalar."""
        from skills.installer import inspeccionar_skill

        return inspeccionar_skill(payload)

    @app.post("/agente/ejecutar", dependencies=dependencia)
    def api_ejecutar_agente(payload: dict[str, Any]) -> dict[str, Any]:
        """Ejecuta el bucle agentico ReAct (deduccion autonoma de herramientas)."""
        texto = str(payload.get("texto", "")).strip()
        if not texto:
            raise HTTPException(status_code=422, detail="Se requiere el campo 'texto'.")
        res = orch.ejecutar_agente(
            texto,
            historial=payload.get("historial"),
            imagenes=payload.get("imagenes"),
            archivos=payload.get("archivos"),
            max_pasos=int(payload.get("max_pasos", 5) or 5),
            origen_voz=bool(payload.get("origen_voz", False)),
        )
        if res.get("estado") == "pendiente_confirmacion":
            prop = res["propuesta"]
            nivel = res["nivel"]
            parametros_pendientes = dict(prop.parametros or {})
            mensaje_pendiente = (
                "La acción necesita confirmación explícita. No se ejecutó todavía."
            )
            if prop.accion == "aplicar_cambios_proyecto":
                try:
                    from core import project_workspace

                    root = project_workspace.resolver_proyecto(
                        orch.permisos,
                        str(parametros_pendientes.get("carpeta") or ""),
                        escritura=True,
                    )
                    cambios = [
                        dict(c)
                        for c in (parametros_pendientes.get("cambios") or [])
                        if isinstance(c, dict)
                    ]
                    diff, precondiciones = project_workspace.preparar_revision(root, cambios)
                    for cambio, precondicion in zip(cambios, precondiciones):
                        cambio.update(precondicion)
                    parametros_pendientes["cambios"] = cambios
                    mensaje_pendiente = (
                        f"Diff del cambio en {len(cambios)} archivo(s):\n{diff}\n"
                        "No apliqué nada. Confírmalo con el endpoint /confirmar o cancélalo."
                    )
                except (OSError, ValueError, PermissionDenied) as exc:
                    return {
                        "ok": False,
                        "estado": "rechazado",
                        "mensaje": f"No pude validar el diff; no modifiqué nada: {exc}",
                        "pasos": res.get("pasos", []),
                    }
            pendiente_id = uuid.uuid4().hex
            pendientes[pendiente_id] = {
                "datos": {"accion": prop.accion, "parametros": parametros_pendientes},
                "nivel": nivel,
                "requeridas": max(1, orch.confirmaciones_requeridas(prop.accion, nivel)),
                "recibidas": 0,
                "creado": time.time(),
            }
            return {
                "ok": False,
                "estado": "pendiente_confirmacion",
                "id": pendiente_id,
                "accion": prop.accion,
                "nivel": int(nivel),
                "mensaje": mensaje_pendiente,
                "razonamiento": res.get("razonamiento", ""),
                "plan": res.get("plan", []),
                "pasos": res.get("pasos", []),
            }
        # Serializar resultado_ultimo si existe
        salida = {k: v for k, v in res.items() if k != "resultado_ultimo"}
        return salida

    @app.post("/interpretar", dependencies=dependencia)
    def interpretar(peticion: PeticionTexto) -> dict[str, Any]:
        if peticion.origen_voz:
            ultimo_evento_voz[0] = time.time()
        return orch.procesar_texto(
            peticion.texto, origen_voz=peticion.origen_voz
        ).to_dict()

    @app.post("/ejecutar", dependencies=dependencia)
    def ejecutar(peticion: PeticionEjecutar) -> Any:
        datos = {"accion": peticion.accion, "parametros": peticion.parametros}
        try:
            propuesta, _, nivel = orch.preparar(datos)
        except AccionInexistente as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except ParametrosInvalidos as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        resultado = orch.ejecutar_propuesta(propuesta)
        if resultado.decision == "sin_confirmacion":
            requeridas = max(1, orch.confirmaciones_requeridas(resultado.accion, nivel))
            pendiente_id = uuid.uuid4().hex
            pendientes[pendiente_id] = {
                "datos": datos,
                "nivel": nivel,
                "requeridas": requeridas,
                "recibidas": 0,
                "creado": time.time(),
            }
            mensaje_pendiente = resultado.mensaje
            if propuesta.accion == "gmail_enviar":
                mensaje_pendiente = _preview_gmail_enviar(propuesta.parametros or {})
            return {
                "ok": False,
                "decision": "pendiente_confirmacion",
                "id": pendiente_id,
                "mensaje": mensaje_pendiente,
                "accion": resultado.accion,
                "nivel": resultado.nivel,
                "confirmaciones_requeridas": requeridas,
                "confirmaciones_recibidas": 0,
            }
        return resultado.to_dict()

    @app.post("/confirmar", dependencies=dependencia)
    def confirmar(peticion: PeticionConfirmar) -> dict[str, Any]:
        pendiente = pendientes.get(peticion.id)
        if pendiente is None:
            raise HTTPException(status_code=404, detail="confirmacion no encontrada")
        creado = float(pendiente.get("creado", 0) or 0)
        if creado <= 0 or time.time() - creado > 900:
            pendientes.pop(peticion.id, None)
            raise HTTPException(status_code=410, detail="la confirmacion expiro; prepara la accion de nuevo")

        datos = pendiente["datos"]
        nivel = pendiente["nivel"]
        if not orch.permisos.confirmar(nivel, peticion.respuesta):
            pendientes.pop(peticion.id, None)
            mensaje = "Confirmacion requerida; la accion no se ejecuto."
            orch.auditar(
                accion=str(datos.get("accion", "")),
                parametros=datos.get("parametros") or {},
                nivel=int(nivel),
                decision="sin_confirmacion",
                resultado=mensaje,
            )
            return {
                "ok": False,
                "decision": "sin_confirmacion",
                "mensaje": mensaje,
                "accion": datos.get("accion", ""),
                "nivel": int(nivel),
            }

        pendiente["recibidas"] = int(pendiente["recibidas"]) + 1
        if pendiente["recibidas"] < int(pendiente["requeridas"]):
            return {
                "ok": False,
                "decision": "pendiente_confirmacion",
                "id": peticion.id,
                "mensaje": (
                    f"Confirmacion {pendiente['recibidas']}/{pendiente['requeridas']} "
                    "registrada. Falta confirmar de nuevo."
                ),
                "accion": datos.get("accion", ""),
                "nivel": int(nivel),
                "confirmaciones_requeridas": int(pendiente["requeridas"]),
                "confirmaciones_recibidas": int(pendiente["recibidas"]),
            }

        pendientes.pop(peticion.id, None)
        parametros = datos.get("parametros") or {}
        accion = str(datos.get("accion") or "acción")
        detalle = ""
        if isinstance(parametros, dict):
            detalle = str(
                parametros.get("comando")
                or parametros.get("ruta")
                or parametros.get("ruta_relativa")
                or parametros.get("carpeta")
                or ""
            )
        detalle = progreso.redactar_detalle(detalle)
        pid = progreso.iniciar(
            peticion.progreso_id or f"c{uuid.uuid4().hex[:12]}"
        )
        try:
            with progreso.Etapa(f"Ejecutando {accion}", detalle=detalle):
                resultado = orch.ejecutar_propuesta(
                    datos, confirmador=lambda *_: peticion.respuesta
                )
            respuesta = resultado.to_dict()
            pasos = progreso.obtener_pasos(pid)
            respuesta["pasos"] = pasos
            chat_id = str(pendiente.get("chat_id") or "")
            if chat_id:
                respuesta["chat_id"] = chat_id
                try:
                    chats.agregar_mensaje(
                        chat_id,
                        "assistant",
                        str(respuesta.get("mensaje") or ""),
                        meta={
                            "accion": accion,
                            "decision": respuesta.get("decision", ""),
                            "pasos": pasos,
                        },
                    )
                except Exception:
                    logger.exception(
                        "La acción se ejecutó pero no se pudo guardar su resultado "
                        "en el chat %s",
                        chat_id,
                    )
                    respuesta["historial_guardado"] = False
            return respuesta
        finally:
            progreso.marcar_respondida(pid)
            progreso.finalizar(pid)

    @app.post("/alto", dependencies=dependencia)
    def alto() -> dict[str, Any]:
        """Interruptor de emergencia: detiene skills y cancela pendientes (AT-13)."""
        canceladas = len(pendientes)
        pendientes.clear()
        grabacion = orch.alto()
        respuesta = {"estado": "detenido", "confirmaciones_canceladas": canceladas}
        if grabacion is not None:
            respuesta["grabacion"] = grabacion
        return respuesta

    @app.post("/reanudar", dependencies=dependencia)
    def reanudar() -> dict[str, Any]:
        orch.reanudar()
        return {"estado": "activo"}

    @app.get("/estado", dependencies=dependencia)
    def estado() -> dict[str, Any]:
        return {
            "servicio": "atenea",
            "version": "0.1",
            "host": HOST,
            "modo_estricto": orch.permisos.config.modo_estricto,
            "confirmaciones_pendientes": len(pendientes),
            "parada_activa": orch.parada_activa(),
        }

    @app.get("/orbe/estado", dependencies=dependencia)
    def estado_orbe_panel() -> dict[str, Any]:
        """Estado vigente del orbe (color, habla, posición y tamaño flotante)."""
        from core import estado_orbe

        estado_orbe.avanzar_deriva_orbe()
        est = estado_orbe.estado_para_panel()
        hablando = False
        try:
            from app.voz import tts_local

            hablando = bool(tts_local.esta_reproduciendo())
        except Exception:  # noqa: BLE001  # nosec B110 - TTS opcional
            hablando = False
        est["hablando"] = hablando
        est["escuchando"] = (time.time() - ultimo_evento_voz[0] < 3.5) and not hablando
        return est

    @app.post("/orbe/estado", dependencies=dependencia)
    def actualizar_orbe_estado(p: dict[str, Any]) -> dict[str, Any]:
        """Actualiza manualmente color, posición, tamaño o visibilidad flotante."""
        from core import estado_orbe

        emo = str(p.get("emocion") or "").strip().lower()
        if emo:
            if emo in ("automatico", "auto", "normal"):
                estado_orbe.limpiar()
            else:
                try:
                    estado_orbe.fijar(emo, int(p.get("duracion") or 0))
                except ValueError:
                    pass
        if any(k in p for k in ("posicion", "x_rel", "y_rel", "flotante", "tamano")):
            estado_orbe.mover_esfera(
                posicion=str(p.get("posicion") or ""),
                x_rel=p.get("x_rel"),
                y_rel=p.get("y_rel"),
                flotante=p.get("flotante"),
                tamano=p.get("tamano"),
            )
        if "deriva" in p:
            estado_orbe.activar_deriva_orbe(bool(p.get("deriva")))
        if "stream_activo" in p:
            estado_orbe.fijar_stream_overlay(bool(p.get("stream_activo")))
        return estado_orbe.estado_para_panel()

    @app.post("/visor-3d/mostrar", dependencies=dependencia)
    def mostrar_visor_3d_endpoint(p: dict[str, Any]) -> dict[str, Any]:
        """Abre o actualiza el visor 3D interactivo en el escritorio."""
        ruta = str(p.get("ruta") or p.get("ruta_archivo") or "").strip()
        if not ruta:
            ruta = str(Path(os.path.expanduser("~/Downloads/output.glb")).resolve())
        try:
            from core import visor_solicitud

            # La API corre en otro proceso sin Qt: dejar la peticion en disco y
            # que la ventana nativa la abra en su hilo GUI.
            identificador = visor_solicitud.solicitar(ruta)
            return {"ok": True, "ruta": ruta, "id": identificador}
        except Exception as exc:
            logger.warning(f"No se pudo mostrar visor 3D: {exc}")
            return {"ok": False, "error": str(exc)}

    @app.get("/overlay/orbe", include_in_schema=False)
    def estado_orbe_obs() -> dict[str, Any]:
        """Estado en tiempo real del orbe para el Browser Source de OBS en loopback."""
        return estado_orbe_panel()

    @app.post("/overlay/orbe", include_in_schema=False)
    def actualizar_orbe_obs(p: dict[str, Any]) -> dict[str, Any]:
        """Permite cambiar el color del orbe desde el Browser Source en loopback."""
        return actualizar_orbe_estado(p)

    @app.get("/estado/modelo", dependencies=dependencia)
    def estado_modelo() -> dict[str, Any]:
        """Estado del modelo local (llama.cpp / LM Studio compatible)."""
        try:
            from brain.conversacion.llm_local import ClienteLLMLocal, config_desde_entorno
            cfg = config_desde_entorno()
        except Exception:
            return {"servidor_ok": False, "configurado": "", "habilitado": False, "cargados": [], "activo": ""}

        cargados: list[str] = []
        servidor_ok = False
        try:
            cliente = ClienteLLMLocal(cfg)
            cargados = cliente.modelos()
            servidor_ok = True
        except Exception:
            pass

        activo = ""
        if cargados:
            if cfg.modelo and cfg.modelo in cargados:
                activo = cfg.modelo
            elif cfg.modelo_juego and cfg.modelo_juego in cargados:
                activo = cfg.modelo_juego
            else:
                activo = cargados[0]

        perfil_nombre = "Trabajo"
        try:
            from core import perfiles_qwen

            perfil_qwen = perfiles_qwen.nombre_activo()
            perfil_nombre = perfiles_qwen.nombre_visible()
            modo_juego = bool(perfiles_qwen.estado()["en_juego"])
        except Exception:
            perfil_qwen, modo_juego = "trabajo", False

        return {
            "servidor_ok": servidor_ok,
            "configurado": cfg.modelo,
            "habilitado": bool(cfg.habilitado),
            "cargados": cargados,
            "activo": activo,
            "servidor": getattr(cfg, "servidor", ""),
            "perfil": perfil_qwen,
            "perfil_nombre": perfil_nombre,
            "modo_juego": modo_juego,
        }

    @app.get("/perfil-qwen/estado", dependencies=dependencia)
    def estado_perfil_qwen() -> dict[str, Any]:
        """Perfil Qwen vigente y banderas del motor (sin ejecutar acciones)."""
        try:
            from core import perfiles_qwen

            return {"ok": True, **perfiles_qwen.estado()}
        except Exception as exc:  # noqa: BLE001 - estado best-effort
            return {"ok": False, "error": str(exc)}

    @app.post("/perfil-qwen/cambiar", dependencies=dependencia)
    def cambiar_perfil_qwen(p: dict[str, Any]) -> dict[str, Any]:
        """Cambia de perfil solo por decision humana explicita del panel."""
        if not bool(p.get("confirmar")):
            raise HTTPException(status_code=400, detail="falta la confirmacion explicita")
        perfil = str(p.get("perfil") or "")
        if perfil not in {"trabajo", "juego"}:
            raise HTTPException(status_code=400, detail="perfil Qwen desconocido")
        from core import perfiles_qwen

        listo = bool(perfiles_qwen.aplicar(perfil, motivo="panel"))
        orch.auditar(
            accion="_perfil_qwen_panel",
            parametros={"perfil": perfil, "servidor_listo": listo},
            nivel=1,
            decision="aceptada" if listo else "rechazada",
            resultado="perfil Qwen solicitado desde el panel",
        )
        return {"ok": listo, "perfil": perfiles_qwen.nombre_activo()}

    @app.get("/memoria", dependencies=dependencia)
    def listar_memoria() -> dict[str, Any]:
        recuerdos = memoria_actual().listar()
        orch.auditar(
            accion="consultar_memoria_usuario",
            parametros={},
            nivel=1,
            decision="aceptada",
            resultado=f"{len(recuerdos)} recuerdos listados",
        )
        return {"recuerdos": recuerdos}

    @app.get("/memoria/{clave}", dependencies=dependencia)
    def consultar_recuerdo(clave: str) -> dict[str, Any]:
        valor = memoria_actual().consultar(clave)
        if valor is None:
            raise HTTPException(status_code=404, detail="recuerdo no encontrado")
        orch.auditar(
            accion="consultar_memoria_usuario",
            parametros={"clave": clave},
            nivel=1,
            decision="aceptada",
            resultado="recuerdo encontrado",
        )
        return {"clave": clave, "valor": valor}

    @app.post("/documentos/extraer", dependencies=dependencia)
    async def extraer_documento(
        archivo: Annotated[UploadFile, File(...)],
    ) -> dict[str, Any]:
        """PDF/DOCX ΓåÆ texto plano. Sin orquestador: el texto es dato (R4/C10)."""
        extension = Path(archivo.filename or "").suffix.lower()
        if extension not in EXTENSIONES:
            raise HTTPException(
                status_code=415,
                detail=f"formato no soportado; se admiten {', '.join(EXTENSIONES)}",
            )
        contenido = await archivo.read(LIMITE_ARCHIVO_BYTES + 1)
        if len(contenido) > LIMITE_ARCHIVO_BYTES:
            raise HTTPException(
                status_code=413, detail="el documento supera el l├¡mite de 1 MiB"
            )

        # El nombre del cliente nunca se usa como ruta: siempre se escribe un
        # nombre fijo en un temporal aislado que se borra al terminar.
        with tempfile.TemporaryDirectory(prefix="atenea-documento-") as temporal:
            ruta = Path(temporal) / f"documento{extension}"
            ruta.write_bytes(contenido)
            try:
                extraido = extraer_texto(ruta)
            except (OSError, ValueError, RuntimeError) as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

        return {
            "formato": extraido.formato,
            "paginas": extraido.paginas,
            "texto": extraido.texto,
        }

    @app.post("/chat/archivos/extraer", dependencies=dependencia)
    async def chat_extraer_archivo(
        archivo: UploadFile | None = None,
        file: UploadFile | None = None,
    ) -> dict[str, Any]:
        """Extrae texto o genera un informe estático para adjuntos binarios."""
        subido = archivo or file
        if not subido:
            raise HTTPException(status_code=400, detail="archivo no proporcionado")
        nombre = str(subido.filename or "archivo.txt")
        extension = Path(nombre).suffix.lower()

        contenido_bytes = await subido.read(MAX_ADJUNTO_CHAT_BYTES + 1)
        tamano = len(contenido_bytes)
        if tamano > MAX_ADJUNTO_CHAT_BYTES:
            limite_mib = MAX_ADJUNTO_CHAT_BYTES // (1024 * 1024)
            raise HTTPException(
                status_code=413,
                detail=f"El adjunto supera el límite de {limite_mib} MiB.",
            )
        texto_extraido = ""
        paginas = None
        formato = extension.lstrip(".") or "txt"
        analisis_estatico = False

        if extension == ".pdf":
            try:
                import io

                from pypdf import PdfReader
                lector = PdfReader(io.BytesIO(contenido_bytes))
                paginas = len(lector.pages)
                partes_pdf = []
                for p in lector.pages:
                    txt_p = p.extract_text()
                    if txt_p:
                        partes_pdf.append(txt_p)
                texto_extraido = "\n\n".join(partes_pdf).strip()
            except Exception as exc:
                texto_extraido = f"[PDF {nombre}: {exc}]"
        elif extension in (".docx", ".doc"):
            try:
                import io

                from docx import Document
                doc = Document(io.BytesIO(contenido_bytes))
                partes_docx = [parrafo.text for parrafo in doc.paragraphs if parrafo.text]
                for tabla in doc.tables:
                    for fila in tabla.rows:
                        partes_docx.append("\t".join(celda.text for celda in fila.cells))
                texto_extraido = "\n".join(partes_docx).strip()
            except Exception as exc:
                texto_extraido = f"[DOCX {nombre}: {exc}]"
        elif extension in {
            ".txt", ".md", ".py", ".js", ".ts", ".tsx", ".jsx", ".json",
            ".csv", ".html", ".xml", ".yaml", ".yml", ".sql", ".toml",
            ".ini", ".css", ".log",
        }:
            try:
                texto_extraido = contenido_bytes.decode("utf-8")
            except UnicodeDecodeError:
                try:
                    texto_extraido = contenido_bytes.decode("latin-1", errors="replace")
                except Exception:
                    texto_extraido = f"[Archivo binario {nombre} ({tamano} bytes)]"
        else:
            try:
                texto_extraido = generar_informe_estatico(nombre, contenido_bytes)
            except (OSError, RuntimeError, ValueError) as exc:
                raise HTTPException(
                    status_code=422,
                    detail=f"No se pudo analizar estáticamente {nombre}: {exc}",
                ) from exc
            analisis_estatico = True

        return {
            "ok": True,
            "nombre": nombre,
            "formato": formato,
            "tamano": tamano,
            "paginas": paginas,
            "analisis_estatico": analisis_estatico,
            "texto": texto_extraido,
        }

    @app.get("/overlay", response_class=HTMLResponse, include_in_schema=False)
    def overlay_obs_browser_source() -> HTMLResponse:
        """Browser Source transparente para OBS Studio: muestra únicamente la esfera de Atenea."""
        html_obs = """<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Atenea · Esfera OBS</title>
<style>
  html, body {
    margin: 0 !important;
    padding: 0 !important;
    width: 100vw !important;
    height: 100vh !important;
    background: transparent !important;
    background-color: rgba(0, 0, 0, 0) !important;
    overflow: hidden !important;
    display: flex !important;
    align-items: center !important;
    justify-content: center !important;
    user-select: none;
  }
  canvas#atenea-obs-orb {
    display: block !important;
    background: transparent !important;
    opacity: 0;
    transition: opacity 0.45s cubic-bezier(0.16, 1, 0.3, 1);
  }
  canvas#atenea-obs-orb.visible {
    opacity: 1;
  }
</style>
</head>
<body>
<canvas id="atenea-obs-orb"></canvas>
<script>
(function() {
  var PALETAS = {
    serena:     { primary: "#00E5FF", secondary: "#7C5CFF", glow: "#38BDF8", pattern: "orbital", vel: 1.0 },
    pensativa:  { primary: "#EC4899", secondary: "#00E5FF", glow: "#F472B6", pattern: "gyro",    vel: 1.0 },
    alegre:     { primary: "#FBBF24", secondary: "#FB7185", glow: "#FDE047", pattern: "spark",   vel: 1.2 },
    triste:     { primary: "#60A5FA", secondary: "#312E81", glow: "#93C5FD", pattern: "rain",    vel: 0.55 },
    enojada:    { primary: "#FF1744", secondary: "#F97316", glow: "#FF5252", pattern: "flare",   vel: 1.8 },
    sorpresa:   { primary: "#22D3EE", secondary: "#FACC15", glow: "#67E8F9", pattern: "ripple",  vel: 1.6 },
    curiosa:    { primary: "#34D399", secondary: "#00E5FF", glow: "#6EE7B7", pattern: "radar",   vel: 1.05 },
    orgullosa:  { primary: "#A78BFA", secondary: "#F59E0B", glow: "#C4B5FD", pattern: "crown",   vel: 1.0 },
    tierna:     { primary: "#FB7185", secondary: "#C084FC", glow: "#FDA4AF", pattern: "bloom",   vel: 0.9 },
    nerviosa:   { primary: "#FB923C", secondary: "#F43F5E", glow: "#FDBA74", pattern: "jitter",  vel: 2.1 },
    escuchando: { primary: "#FF5370", secondary: "#7C5CFF", glow: "#FF869A", pattern: "voice",   vel: 1.9 },
    generando:  { primary: "#A38BFF", secondary: "#00E5FF", glow: "#C4B5FD", pattern: "gyro",    vel: 1.5 }
  };

  function hexToRgb(hex) {
    var s = String(hex || "#00E5FF").replace("#", "").trim();
    if (s.length === 3) s = s[0]+s[0]+s[1]+s[1]+s[2]+s[2];
    var n = parseInt(s, 16);
    if (isNaN(n)) return { r: 0, g: 229, b: 255 };
    return { r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255 };
  }

  function lerpRgb(a, b, t) {
    t = Math.max(0, Math.min(1, t));
    return {
      r: a.r + (b.r - a.r) * t,
      g: a.g + (b.g - a.g) * t,
      b: a.b + (b.b - a.b) * t
    };
  }

  function rgba(c, alpha) {
    var a = Math.max(0, Math.min(1, alpha));
    return "rgba(" + Math.round(c.r) + "," + Math.round(c.g) + "," + Math.round(c.b) + "," + a.toFixed(3) + ")";
  }

  function darken(c, factor) {
    return { r: c.r * factor, g: c.g * factor, b: c.b * factor };
  }

  var canvas = document.getElementById("atenea-obs-orb");
  var ctx = canvas.getContext("2d");

  var emocionActual = "serena";
  var patternActual = "orbital";
  var cPrim = hexToRgb(PALETAS.serena.primary);
  var cSec  = hexToRgb(PALETAS.serena.secondary);
  var cGlow = hexToRgb(PALETAS.serena.glow);
  var tPrim = hexToRgb(PALETAS.serena.primary);
  var tSec  = hexToRgb(PALETAS.serena.secondary);
  var tGlow = hexToRgb(PALETAS.serena.glow);

  var hablando = false;
  var escuchando = false;
  var streamActivo = false;
  var nivelHabla = 0.0;
  var nivelEscucha = 0.0;
  var fase = 0.0;
  var lastTime = performance.now();

  var particulas = [];
  for (var i = 0; i < 18; i++) {
    particulas.push({
      ang: (i / 18) * Math.PI * 2 + (i % 3) * 0.4,
      dist: 0.58 + ((i * 37) % 58) / 100.0,
      vel: (0.4 + ((i * 23) % 75) / 100.0) * (i % 2 === 0 ? 1 : -1),
      radio: 1.6 + (i % 4) * 0.55,
      fase: (i * 1.13) % (Math.PI * 2)
    });
  }

  function aplicarEstadoOrbe(est) {
    if (!est || typeof est !== "object") return;
    var emo = String(est.emocion || "serena").toLowerCase().trim();
    var alias = {
      entusiasta: "alegre",
      melancolica: "triste",
      "melancólica": "triste",
      firme: "enojada",
      sorprendida: "sorpresa"
    };
    emo = alias[emo] || emo;
    var pal = PALETAS[emo] || PALETAS.serena;
    emocionActual = PALETAS[emo] ? emo : "serena";
    patternActual = pal.pattern;
    var colHex = (est.color && String(est.color).indexOf("#") === 0) ? String(est.color) : pal.primary;
    tPrim = hexToRgb(colHex);
    tSec  = hexToRgb(pal.secondary);
    tGlow = hexToRgb(pal.glow);
    hablando = !!est.hablando;
    escuchando = !!est.escuchando && !hablando;
    streamActivo = !!est.stream_activo;
    if (streamActivo) {
      canvas.classList.add("visible");
    } else {
      canvas.classList.remove("visible");
    }
  }

  async function sondearOrbe() {
    try {
      var r = await fetch("/overlay/orbe", { cache: "no-store" });
      if (r.ok) {
        var datos = await r.json();
        aplicarEstadoOrbe(datos);
      }
    } catch (_e) {}
  }
  sondearOrbe();
  setInterval(sondearOrbe, 250);

  function ajustarTamano() {
    var dpr = window.devicePixelRatio || 1;
    var vw = Math.max(120, window.innerWidth || document.documentElement.clientWidth || 600);
    var vh = Math.max(120, window.innerHeight || document.documentElement.clientHeight || 600);
    var side = Math.max(64, Math.min(vw, vh));
    canvas.style.width = side + "px";
    canvas.style.height = side + "px";
    var targetPx = Math.round(side * dpr);
    if (canvas.width !== targetPx || canvas.height !== targetPx) {
      canvas.width = targetPx;
      canvas.height = targetPx;
    }
  }
  window.addEventListener("resize", ajustarTamano);
  ajustarTamano();

  function render(now) {
    ajustarTamano();
    var dt = Math.min(0.08, Math.max(0.001, (now - lastTime) / 1000.0));
    lastTime = now;

    var pal = PALETAS[emocionActual] || PALETAS.serena;
    var velMul = pal.vel || 1.0;
    if (hablando) velMul *= 1.4;
    else if (escuchando) velMul *= 1.3;
    fase += dt * 1.45 * velMul;

    var targetHabla = hablando ? 1.0 : 0.0;
    nivelHabla += (targetHabla - nivelHabla) * (hablando ? 0.22 : 0.15);
    var targetEscucha = escuchando ? 1.0 : 0.0;
    nivelEscucha += (targetEscucha - nivelEscucha) * (escuchando ? 0.24 : 0.16);

    cPrim = lerpRgb(cPrim, tPrim, 0.14);
    cSec  = lerpRgb(cSec,  tSec,  0.14);
    cGlow = lerpRgb(cGlow, tGlow, 0.14);

    var w = canvas.width;
    var h = canvas.height;
    ctx.clearRect(0, 0, w, h);
    if (!streamActivo) {
      requestAnimationFrame(render);
      return;
    }

    var cx = w / 2.0;
    var cy = h / 2.0;
    var radio = Math.min(w, h) * 0.305;
    var energiaHabla = nivelHabla * (
      0.55 + 0.45 * Math.abs(Math.sin(fase * 6.4) * 0.6 + Math.cos(fase * 10.3) * 0.4)
    );
    var respiracion = 1.0 + 0.042 * Math.sin(fase * 1.8) + 0.11 * energiaHabla;
    var rCore = radio * respiracion;

    // 1. Halo ambiental externo
    var rHalo = Math.min(Math.min(w, h) * 0.49, radio * (1.42 + 0.14 * energiaHabla));
    var gHalo = ctx.createRadialGradient(cx, cy, 0, cx, cy, rHalo);
    gHalo.addColorStop(0.0, rgba(cGlow, Math.min(0.96, (95 + 85 * energiaHabla) / 255.0)));
    gHalo.addColorStop(0.55, rgba(cSec, (35 + 45 * energiaHabla) / 255.0));
    gHalo.addColorStop(1.0, rgba(cPrim, 0.0));
    ctx.fillStyle = gHalo;
    ctx.beginPath();
    ctx.arc(cx, cy, rHalo, 0, Math.PI * 2);
    ctx.fill();

    // 2. Efecto sónico mientras Atenea habla o escucha
    if (nivelHabla > 0.02) {
      for (var k = 0; k < 3; k++) {
        var prog = (fase * 0.95 + k * 0.333) % 1.0;
        var rRip = Math.min(Math.min(w, h) * 0.48, rCore * (1.02 + prog * 0.42));
        var cRip = (k % 2 === 0) ? cPrim : cGlow;
        var aRip = Math.max(0, Math.min(0.9, (210 * (1.0 - prog) * nivelHabla) / 255.0));
        ctx.strokeStyle = rgba(cRip, aRip);
        ctx.lineWidth = Math.max(1.3, radio * (0.045 - 0.02 * prog));
        ctx.beginPath();
        ctx.arc(cx, cy, rRip, 0, Math.PI * 2);
        ctx.stroke();
      }
      var puntos = 84;
      ctx.beginPath();
      for (var i = 0; i < puntos; i++) {
        var ang = (i / puntos) * Math.PI * 2;
        var onda = Math.sin(ang * 6.0 + fase * 8.0) * Math.cos(ang * 3.0 - fase * 5.0);
        var rC = rCore * (1.08 + 0.12 * energiaHabla * onda + 0.03 * energiaHabla);
        var px = cx + Math.cos(ang) * rC;
        var py = cy + Math.sin(ang) * rC;
        if (i === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      }
      ctx.closePath();
      ctx.strokeStyle = rgba(cPrim, (215 * nivelHabla) / 255.0);
      ctx.lineWidth = Math.max(1.4, radio * 0.045);
      ctx.stroke();
      ctx.strokeStyle = "rgba(255,255,255," + ((115 * nivelHabla) / 255.0).toFixed(3) + ")";
      ctx.lineWidth = Math.max(0.8, radio * 0.018);
      ctx.stroke();
    } else if (nivelEscucha > 0.02) {
      for (var ke = 0; ke < 2; ke++) {
        var pe = (fase * 0.8 + ke * 0.5) % 1.0;
        var rIn = radio * (1.42 - pe * 0.36);
        var aIn = (175 * Math.sin(pe * Math.PI) * nivelEscucha) / 255.0;
        ctx.strokeStyle = rgba(cPrim, aIn);
        ctx.lineWidth = Math.max(1.2, radio * 0.036);
        ctx.beginPath();
        ctx.arc(cx, cy, rIn, 0, Math.PI * 2);
        ctx.stroke();
      }
    }

    // 3. Anillos orbitales / giroscópicos según patrón emocional
    var rOrb1 = radio * (1.14 + 0.06 * Math.sin(fase));
    ctx.strokeStyle = rgba(cPrim, 170 / 255.0);
    ctx.lineWidth = Math.max(1.3, radio * 0.045);
    ctx.lineCap = "round";

    if (patternActual === "gyro" || patternActual === "radar" || patternActual === "jitter") {
      var a1 = (fase * 1.6) % (Math.PI * 2);
      ctx.beginPath();
      ctx.arc(cx, cy, rOrb1, a1, a1 + (110 * Math.PI / 180));
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(cx, cy, rOrb1, a1 + Math.PI, a1 + Math.PI + (95 * Math.PI / 180));
      ctx.stroke();
    } else if (patternActual === "ripple" || patternActual === "voice") {
      for (var kr = 0; kr < 2; kr++) {
        var pr = (fase * 0.65 + kr * 0.5) % 1.0;
        var rr = rCore * (1.0 + pr * 0.48);
        ctx.strokeStyle = rgba(cPrim, (190 * (1.0 - pr)) / 255.0);
        ctx.lineWidth = Math.max(1.2, radio * 0.035);
        ctx.beginPath();
        ctx.arc(cx, cy, rr, 0, Math.PI * 2);
        ctx.stroke();
      }
    } else {
      var ao = (fase * 1.1) % (Math.PI * 2);
      ctx.beginPath();
      ctx.arc(cx, cy, rOrb1, ao, ao + (220 * Math.PI / 180));
      ctx.stroke();
    }

    var rOrb2 = radio * 1.27;
    var a2 = (-fase * 1.3) % (Math.PI * 2);
    ctx.strokeStyle = rgba(cSec, 145 / 255.0);
    ctx.lineWidth = Math.max(1.1, radio * 0.032);
    ctx.beginPath();
    ctx.arc(cx, cy, rOrb2, a2, a2 + (140 * Math.PI / 180));
    ctx.stroke();

    // 4. Núcleo bioluminiscente multicapa
    var gx = cx - rCore * 0.25;
    var gy = cy - rCore * 0.28;
    var gCore = ctx.createRadialGradient(gx, gy, 0, cx, cy, rCore * 1.2);
    gCore.addColorStop(0.0, "rgba(255,255,255,0.92)");
    gCore.addColorStop(0.28, rgba(cPrim, 1.0));
    gCore.addColorStop(0.85, rgba(cSec, 1.0));
    gCore.addColorStop(1.0, rgba(darken(cSec, 0.7), 1.0));
    ctx.fillStyle = gCore;
    ctx.beginPath();
    ctx.arc(cx, cy, rCore, 0, Math.PI * 2);
    ctx.fill();

    // 5. Corona o pétalos suaves para emociones específicas
    if (patternActual === "crown" || patternActual === "bloom" || patternActual === "flare") {
      var punt = (patternActual === "flare") ? 8 : 6;
      ctx.beginPath();
      for (var ip = 0; ip < punt * 2; ip++) {
        var angP = (ip * Math.PI / punt) + fase * 0.4;
        var rP = rCore * (ip % 2 === 0 ? 1.12 : 0.96);
        var xP = cx + Math.cos(angP) * rP;
        var yP = cy + Math.sin(angP) * rP;
        if (ip === 0) ctx.moveTo(xP, yP);
        else ctx.lineTo(xP, yP);
      }
      ctx.closePath();
      ctx.strokeStyle = rgba(cGlow, 65 / 255.0);
      ctx.lineWidth = Math.max(1.4, radio * 0.025);
      ctx.stroke();
    }

    // 6. Partículas orbitales
    var scalePt = Math.max(1.0, radio / 55.0);
    for (var j = 0; j < particulas.length; j++) {
      var pt = particulas[j];
      var angPt = pt.ang + fase * pt.vel;
      var distPt = radio * (pt.dist + 0.08 * Math.sin(fase * 1.4 + pt.fase));
      var pxPt, pyPt;
      if (patternActual === "rain") {
        pxPt = cx + Math.cos(pt.ang) * radio * 0.9;
        var fall = ((fase * 0.45 + pt.fase) % 2.0) - 1.0;
        pyPt = cy + fall * radio * 1.2;
      } else if (patternActual === "spark") {
        pxPt = cx + Math.cos(angPt) * distPt * 1.1;
        pyPt = cy + Math.sin(angPt) * distPt * 1.1 - Math.abs(Math.sin(fase + pt.fase)) * 12;
      } else {
        pxPt = cx + Math.cos(angPt) * distPt;
        pyPt = cy + Math.sin(angPt) * distPt;
      }
      var alphaPt = (120 + 100 * Math.sin(fase * 2 + pt.fase)) / 255.0;
      var cPt = (j % 2 === 0) ? cGlow : cPrim;
      ctx.fillStyle = rgba(cPt, Math.max(0.12, Math.min(0.9, alphaPt)));
      ctx.beginPath();
      ctx.arc(pxPt, pyPt, pt.radio * scalePt, 0, Math.PI * 2);
      ctx.fill();
    }

    requestAnimationFrame(render);
  }
  requestAnimationFrame(render);
})();
</script>
</body>
</html>"""
        return HTMLResponse(html_obs)

    @app.post("/app/mostrar", dependencies=dependencia)
    def app_mostrar() -> dict[str, Any]:
        fn = getattr(app.state, "mostrar_ventana", None)
        if callable(fn):
            try:
                fn()
                return {"ok": True}
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
        return {"ok": False, "error": "sin ventana de escritorio"}

    @app.get("/app/estado_carga", include_in_schema=False)
    def app_estado_carga() -> dict[str, Any]:
        """Informa el estado de carga y preparación de los modelos y motores locales."""
        llama_listo = False
        llama_cargando = False
        cfg_llm = None
        try:
            from brain.conversacion.llm_local import config_desde_entorno
            cfg_llm = config_desde_entorno()
        except Exception:
            pass

        if cfg_llm is not None and not bool(getattr(cfg_llm, "habilitado", True)):
            llama_listo = True
            llama_cargando = False
        else:
            try:
                import json
                import socket
                from urllib.request import Request, urlopen

                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(0.3)
                res = s.connect_ex(("127.0.0.1", 1234))
                s.close()
                if res == 0:
                    llama_cargando = True
                    try:
                        req = Request("http://127.0.0.1:1234/v1/models")
                        with urlopen(req, timeout=0.5) as resp:
                            if resp.status == 200:
                                d_models = json.loads(resp.read().decode("utf-8"))
                                if isinstance(d_models.get("data"), list) and len(d_models["data"]) > 0:
                                    llama_listo = True
                    except Exception:
                        try:
                            req = Request("http://127.0.0.1:1234/health")
                            with urlopen(req, timeout=0.35) as resp:
                                if resp.status == 200:
                                    d_h = json.loads(resp.read().decode("utf-8"))
                                    if d_h.get("status") in ("ok", "no slot available"):
                                        llama_listo = True
                        except Exception:
                            pass
            except Exception:
                pass

        proceso_llama_activo = False
        try:
            import psutil

            for p in psutil.process_iter(["name"]):
                if (p.info.get("name") or "").lower() in ("llama-server.exe", "llama-server"):
                    proceso_llama_activo = True
                    break
        except Exception:
            pass

        tts_listo = False
        try:
            from app.voz import tts_local

            tts_listo = getattr(tts_local, "_chatterbox_model", None) is not None
        except Exception:
            pass

        stt_listo = False
        try:
            from app.voz import stt_local

            stt_listo = getattr(stt_local, "_MODELO_WHISPER", None) is not None
        except Exception:
            pass

        if llama_listo:
            porcentaje = 100
            mensaje = "¡Atenea lista al 100%! Todo cargado."
            listo = True
        elif llama_cargando:
            porcentaje = 70
            mensaje = "Inicializando capas MoE en VRAM (RTX 3080) y 64GB RAM..."
            listo = False
        elif proceso_llama_activo:
            porcentaje = 50
            mensaje = "Cargando modelo Qwen4 35B MoE en RAM y VRAM (~22 GB residente)..."
            listo = False
        else:
            porcentaje = 25
            mensaje = "Iniciando servidor de inteligencia local..."
            listo = False

        return {
            "ok": True,
            "listo": listo,
            "porcentaje": porcentaje,
            "mensaje": mensaje,
            "motores": {
                "llama_server": "listo" if llama_listo else ("cargando" if llama_cargando else "iniciando"),
                "tts": "listo" if tts_listo else "cargando",
                "stt": "listo" if stt_listo else "cargando",
            },
        }

    def _carpeta_valida(valor: str) -> str:
        """Acepta solo carpetas locales existentes; nunca UNC ni ``..``."""
        valor = str(valor or "").strip()
        if not valor or valor.startswith("\\\\"):
            return ""
        try:
            cruda = Path(valor).expanduser()
            if ".." in cruda.parts or not cruda.is_dir():
                return ""
            return str(cruda.resolve())
        except (OSError, ValueError):
            return ""

    def _detectar_carpeta_proyecto(texto: str) -> str:
        """Detecta la carpeta del proyecto en el texto del primer mensaje."""
        texto = str(texto or "")
        ruta = ""
        try:
            from core.intencion_agente import ruta_proyecto

            ruta = ruta_proyecto(texto)
        except Exception:
            pass
        if not ruta:
            try:
                from brain.rules import _extraer_ruta_seguridad

                ruta = _extraer_ruta_seguridad(texto)
            except Exception:
                pass
        return _carpeta_valida(ruta)

    def _es_chat_de_seguidor(chat_obj: Any) -> bool:
        try:
            from memory.stream_chats import es_chat_seguidor

            return es_chat_seguidor(chat_obj)
        except Exception:
            return False

    def _resolver_chat(peticion: PeticionTexto) -> dict[str, Any]:
        cid = str(peticion.chat_id or "").strip()
        pid = str(peticion.proyecto_id or "").strip() or None
        fijar_activo = not bool(getattr(peticion, "no_fijar_chat_activo", False))
        origen_seguidor = bool(getattr(peticion, "es_chat_seguidores", False))

        # Si el usuario escribió en la app sin ningún chat abierto (chat_id vacío
        # y no viene de voz/overlay), crear SIEMPRE un chat nuevo en vez de
        # reabrir un chat viejo o de otro proyecto.
        if not cid and not peticion.origen_voz:
            titulo = (str(peticion.texto or "").strip()[:60] or "Nuevo chat")
            chat_obj = chats.crear_chat(proyecto_id=pid, titulo=titulo)
            if fijar_activo:
                ultimo_chat_activo[0] = chat_obj["id"]
        else:
            if not cid and ultimo_chat_activo[0]:
                candidato = str(ultimo_chat_activo[0]).strip()
                # Un chat de seguidor puede estar marcado como activo solo por
                # haberlo abierto para leerlo; la voz de Israel nunca debe caer
                # ahí. Los chats de seguidores se resuelven con su propio id.
                if origen_seguidor or not _es_chat_de_seguidor(
                    chats.obtener_chat(candidato)
                ):
                    cid = candidato

            chat_obj = chats.obtener_chat(cid) if cid else None
            if chat_obj is not None and not origen_seguidor and _es_chat_de_seguidor(
                chat_obj
            ):
                # Israel habló con un chat de seguidor abierto: se abre uno suyo
                # en vez de mezclar su conversación con la del seguidor.
                chat_obj = None
            if chat_obj is None:
                # Nunca secuestrar un chat de proyecto cuando llega voz sin chat_id/proyecto_id.
                existentes = (
                    chats.listar_chats(proyecto_id=pid, incluir_sin_proyecto=False)
                    if peticion.origen_voz
                    else []
                )
                if existentes and not origen_seguidor:
                    existentes = [
                        c for c in existentes if not _es_chat_de_seguidor(c)
                    ]
                if existentes:
                    chat_obj = existentes[0]
                    if fijar_activo:
                        ultimo_chat_activo[0] = chat_obj["id"]
                else:
                    titulo = (str(peticion.texto or "").strip()[:60] or "Nuevo chat")
                    chat_obj = chats.crear_chat(proyecto_id=pid, titulo=titulo)
                    if fijar_activo:
                        ultimo_chat_activo[0] = chat_obj["id"]
            elif fijar_activo:
                ultimo_chat_activo[0] = chat_obj["id"]

        # Modo proyecto: si el proyecto aún no tiene carpeta, se toma de la
        # ruta que el usuario indicó al crear el primer chat.
        pid_chat = str(chat_obj.get("proyecto_id") or "").strip()
        if pid_chat:
            proy = chats.obtener_proyecto(pid_chat)
            if proy and not proy.get("carpeta"):
                detectada = _detectar_carpeta_proyecto(peticion.texto)
                if detectada:
                    chats.actualizar_carpeta_proyecto(pid_chat, detectada)
        return chat_obj

    def _raiz_tarea_proyecto(texto: str, proyecto: dict[str, Any] | None) -> Path | None:
        from core import intencion_agente, project_workspace

        ruta = intencion_agente.ruta_proyecto(texto) or str(
            (proyecto or {}).get("carpeta") or ""
        )
        if not ruta:
            carpetas = getattr(orch.permisos.config, "carpetas", []) or []
            ruta = str(carpetas[0]) if carpetas else ""
        return project_workspace.resolver_raiz_solicitada(ruta) if ruta else None

    def _proyecto_autorizado_permanentemente(raiz: Path) -> bool:
        from core import project_workspace

        try:
            project_workspace.resolver_proyecto(orch.permisos, str(raiz))
        except PermissionDenied:
            return False
        return True

    @app.get("/auditoria", dependencies=dependencia)
    def leer_auditoria(limite: int = 100) -> dict[str, Any]:
        """Historial append-only para que la app muestre lo que hace Atenea."""
        limite = max(1, min(int(limite), 500))
        registros = orch.auditoria.leer()
        return {"registros": list(reversed(registros[-limite:]))}

    @app.get("/proyectos", dependencies=dependencia)
    def listar_proyectos() -> dict[str, Any]:
        proyectos = chats.listar_proyectos()
        for p in proyectos:
            p["chats"] = chats.listar_chats(proyecto_id=p["id"])
        return {"proyectos": proyectos}

    @app.post("/proyectos", dependencies=dependencia)
    def crear_proyecto(p: PeticionProyecto) -> dict[str, Any]:
        proyecto = chats.crear_proyecto(p.nombre, p.carpeta)
        return {"ok": True, "proyecto": proyecto}

    @app.delete("/proyectos/{proyecto_id}", dependencies=dependencia)
    def borrar_proyecto(proyecto_id: str) -> dict[str, Any]:
        ok = chats.borrar_proyecto(proyecto_id)
        if not ok:
            raise HTTPException(status_code=404, detail="proyecto no encontrado")
        return {"ok": True, "proyecto_id": proyecto_id}

    @app.post("/proyectos/elegir-carpeta", dependencies=dependencia)
    def elegir_carpeta() -> dict[str, Any]:
        try:
            import tkinter as tk
            from tkinter import filedialog
            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            carpeta = filedialog.askdirectory(title="Elige carpeta del proyecto")
            root.destroy()
            return {"ok": True, "carpeta": carpeta or ""}
        except Exception as exc:
            return {"ok": False, "carpeta": "", "mensaje": str(exc)}

    @app.get("/chats", dependencies=dependencia)
    def listar_chats(proyecto_id: str | None = None) -> dict[str, Any]:
        lista = chats.listar_chats(
            proyecto_id=proyecto_id,
            incluir_sin_proyecto=False,
        )
        try:
            from memory.stream_chats import es_chat_seguidor

            lista = [
                {**c, "es_seguidor": bool(es_chat_seguidor(c))}
                if isinstance(c, dict)
                else c
                for c in lista
            ]
        except Exception:
            pass
        return {"chats": lista}

    @app.post("/chats", dependencies=dependencia)
    def crear_chat(p: PeticionChatNuevo) -> dict[str, Any]:
        chat_obj = chats.crear_chat(proyecto_id=p.proyecto_id, titulo=p.titulo)
        ultimo_chat_activo[0] = chat_obj["id"]
        if p.proyecto_id:
            carpeta = _carpeta_valida(p.carpeta or "")
            if carpeta:
                chats.actualizar_carpeta_proyecto(p.proyecto_id, carpeta)
        return {"ok": True, "chat": chat_obj}

    @app.get("/chats/{chat_id}", dependencies=dependencia)
    def obtener_chat(chat_id: str) -> dict[str, Any]:
        chat_obj = chats.obtener_chat(chat_id)
        if not chat_obj:
            raise HTTPException(status_code=404, detail="chat no encontrado")
        # Abrir un chat de seguidor es solo para leerlo: no se convierte en el
        # chat activo de Israel ni en el destino de su voz.
        if not _es_chat_de_seguidor(chat_obj):
            ultimo_chat_activo[0] = chat_obj["id"]
        msgs = chats.listar_mensajes(chat_id)
        proyecto = chats.obtener_proyecto(chat_obj["proyecto_id"]) if chat_obj.get("proyecto_id") else None
        return {
            "chat": chat_obj,
            "mensajes": msgs,
            "proyecto": proyecto,
            "permisos": chats.obtener_permisos_chat(chat_id),
        }

    @app.get("/chats/{chat_id}/permisos", dependencies=dependencia)
    def obtener_permisos_chat(chat_id: str) -> dict[str, Any]:
        chat_obj = chats.obtener_chat(chat_id)
        if not chat_obj:
            raise HTTPException(status_code=404, detail="chat no encontrado")
        return {
            "ok": True,
            "chat_id": chat_id,
            "permisos": chats.obtener_permisos_chat(chat_id),
            "global": {
                "terminal_habilitada": bool(orch.permisos.config.terminal_habilitada),
                "internet_habilitado": bool(orch.permisos.config.internet_habilitado),
            },
        }

    @app.post("/chats/{chat_id}/permisos", dependencies=dependencia)
    def guardar_permisos_chat(chat_id: str, p: dict[str, Any]) -> dict[str, Any]:
        chat_obj = chats.obtener_chat(chat_id)
        if not chat_obj:
            raise HTTPException(status_code=404, detail="chat no encontrado")
        permisos = p.get("permisos") if isinstance(p.get("permisos"), dict) else p
        guardados = chats.guardar_permisos_chat(chat_id, permisos)
        orch.auditar(
            accion="_permisos_chat",
            parametros={
                "chat_id": chat_id,
                "permisos": guardados,
                "origen": "panel_chat",
            },
            nivel=1,
            decision="aceptada",
            resultado="permisos de la conversación actualizados",
        )
        return {"ok": True, "chat_id": chat_id, "permisos": guardados}

    @app.post("/chats/activo", dependencies=dependencia)
    def fijar_chat_activo(p: dict[str, Any]) -> dict[str, Any]:
        cid = str(p.get("chat_id") or "").strip()
        chat_obj = chats.obtener_chat(cid) if cid else None
        if chat_obj and _es_chat_de_seguidor(chat_obj):
            return {"ok": True, "chat_id": cid, "fijado": False}
        if chat_obj:
            ultimo_chat_activo[0] = cid
            return {"ok": True, "chat_id": cid, "fijado": True}
        return {"ok": False}

    @app.post("/chat/mensaje_asistente", dependencies=dependencia)
    def chat_mensaje_asistente(p: dict[str, Any]) -> dict[str, Any]:
        crudo = str(p.get("texto_orbe") or p.get("mensaje") or "").strip()
        if crudo:
            aplicar_marca_orbe_respuesta(crudo)
        from skills.apps import sanitizar_texto_salida

        msg = sanitizar_texto_salida(str(p.get("mensaje", "")).strip())
        cid = str(p.get("chat_id", "")).strip()
        if not cid and ultimo_chat_activo[0]:
            cid = str(ultimo_chat_activo[0]).strip()
        if cid and _es_chat_de_seguidor(chats.obtener_chat(cid)):
            cid = ""
        if not cid:
            existentes = [
                c
                for c in chats.listar_chats(incluir_sin_proyecto=False)
                if not _es_chat_de_seguidor(c)
            ]
            if existentes:
                cid = str(existentes[0].get("id") or "")
                ultimo_chat_activo[0] = cid or None
        if msg and cid:
            chats.agregar_mensaje(cid, "assistant", msg, meta={"proactivo": True})
            return {"ok": True, "chat_id": cid}
        return {"ok": False}

    @app.delete("/chats", dependencies=dependencia)
    def borrar_todos_chats(filtro: str = "mios") -> dict[str, Any]:
        """Elimina en lote todos los chats sin proyecto según filtro ('mios', 'seguidores' o 'todos')."""
        f = str(filtro or "mios").strip().lower()
        lista = chats.listar_chats(incluir_sin_proyecto=False)
        eliminados = 0
        for c in lista:
            if c.get("proyecto_id"):
                continue
            es_seg = _es_chat_de_seguidor(c)
            if f == "mios" and es_seg:
                continue
            if f == "seguidores" and not es_seg:
                continue
            cid = str(c.get("id") or "")
            if cid and chats.borrar_chat(cid):
                eliminados += 1
                if ultimo_chat_activo[0] == cid:
                    ultimo_chat_activo[0] = None
        return {"ok": True, "filtro": f, "eliminados": eliminados}

    @app.delete("/chats/{chat_id}", dependencies=dependencia)
    def borrar_chat(chat_id: str) -> dict[str, Any]:
        ok = chats.borrar_chat(chat_id)
        if not ok:
            raise HTTPException(status_code=404, detail="chat no encontrado")
        if ultimo_chat_activo[0] == chat_id:
            ultimo_chat_activo[0] = None
        return {"ok": True, "chat_id": chat_id}

    @app.delete("/chats/{chat_id}/mensajes/{mensaje_id}", dependencies=dependencia)
    def borrar_mensaje_chat(chat_id: str, mensaje_id: str) -> dict[str, Any]:
        ok = chats.borrar_mensaje(mensaje_id)
        if not ok:
            raise HTTPException(status_code=404, detail="mensaje no encontrado")
        return {"ok": True, "mensaje_id": mensaje_id, "chat_id": chat_id}

    @app.post("/chats/{chat_id}/retroceder", dependencies=dependencia)
    def retroceder_chat(chat_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        mid = str(payload.get("mensaje_id") or "").strip()
        incluir = bool(payload.get("incluir_mismo", True))
        revertir_archivos = bool(payload.get("revertir_archivos", False))
        if not mid:
            raise HTTPException(status_code=400, detail="falta mensaje_id")

        # Interrumpir audio y cancelar todas las generaciones activas en el backend de inmediato
        from core import progreso, snapshots
        progreso.cancelar_todo()
        try:
            from brain.conversacion import llm_local
            llm_local.abortar_peticiones_activas()
        except Exception:
            pass
        try:
            from app.voz import tts_stream as _tts_stream
            for _pid_s in list(getattr(_tts_stream, "_registro", {}).keys()):
                _tts_stream.cerrar(_pid_s)
        except Exception:
            pass
        try:
            from app.voz import tts_local
            tts_local.detener_audio()
        except Exception:
            pass

        eliminados: list[str] = []
        try:
            eliminados = chats.retroceder_desde_mensaje(chat_id, mid, incluir_mismo=incluir)
        except Exception:
            eliminados = []

        archivos_revertidos: list[str] = []
        if revertir_archivos and eliminados:
            try:
                archivos_revertidos = snapshots.revertir_mensajes(eliminados)
            except Exception:
                archivos_revertidos = []
            try:
                chat_obj = chats.obtener_chat(chat_id)
                if chat_obj and chat_obj.get("proyecto_id"):
                    proj = chats.obtener_proyecto(chat_obj["proyecto_id"])
                    if proj and proj.get("carpeta"):
                        archivos_revertidos.extend(snapshots.revertir_git_si_aplica(proj["carpeta"]))
            except Exception:
                pass

        return {
            "ok": True,
            "chat_id": chat_id,
            "eliminados": eliminados,
            "archivos_revertidos": list(dict.fromkeys(archivos_revertidos)),
        }

    @app.post("/progreso/cancelar", dependencies=dependencia)
    def cancelar_progreso() -> dict[str, Any]:
        from core import progreso
        progreso.cancelar_todo()
        abortadas = 0
        try:
            from brain.conversacion import llm_local
            abortadas = llm_local.abortar_peticiones_activas()
        except Exception:
            pass
        try:
            from app.voz import tts_stream as _tts_stream
            for _pid_s in list(getattr(_tts_stream, "_registro", {}).keys()):
                _tts_stream.cerrar(_pid_s)
        except Exception:
            pass
        try:
            from app.voz import tts_local
            tts_local.detener_audio()
        except Exception:
            pass
        return {"ok": True, "abortadas": abortadas}

    _audio_diferido: set[str] = set()
    _tts_lock = threading.Lock()
    _cache_ack_audio: dict[tuple[str, str], tuple[str, str]] = {}

    def _preparar_respuesta_voz(
        texto_usuario: str, respuesta: str, origen_voz: bool
    ) -> tuple[str, str]:
        """Cambia el perfil directo por voz. Sin orquestador ni confirmación.

        La compuerta local exige una petición real: un "juego" suelto en la
        plática no hace nada. La marca del modelo se limpia siempre y nunca
        autoriza por sí sola. El reinicio va en segundo plano para no cortar
        la generación que acaba de terminar.
        """
        from core import intencion_perfil, perfiles_qwen

        marca = intencion_perfil.extraer_marcador(respuesta)
        limpia = intencion_perfil.limpiar_marcadores(respuesta)
        if not origen_voz:
            return limpia, ""
        perfil = intencion_perfil.detectar_intencion(texto_usuario)
        if perfil is None or (marca is not None and marca != perfil):
            return limpia, ""
        if perfiles_qwen.nombre_activo() == perfil:
            return limpia, ""
        try:
            orch.auditar(
                accion="_perfil_qwen_voz",
                parametros={"perfil": perfil, "texto": str(texto_usuario)[:200]},
                nivel=1,
                decision="aceptada",
                resultado="cambio de perfil por voz",
            )
        except Exception:  # noqa: BLE001, S110  # nosec B110 - la auditoria nunca tumba el cambio
            pass

        def tarea() -> None:
            try:
                perfiles_qwen.aplicar(perfil, forzar=True, motivo="voz")
            except Exception:  # noqa: BLE001, S110  # nosec B110 - best-effort, nunca tumba el chat
                pass

        threading.Thread(
            target=tarea, daemon=True, name="atenea-perfil-por-voz"
        ).start()
        return limpia, perfil

    _RE_ENTRAR_VOICE = re.compile(
        r"\b(?:metete|métete|entra|unete|únete|unirte|enchufate|enchúfate|conectate|conéctate|ve|ven)\s+"
        r"(?:al|a\s+el|a\s+la|en\s+el|en\s+la|para\s+el|a)\s+"
        r"(?:voice\s*chat|voice|chat\s+de\s+voz|canal\s+de\s+voz|canal\s+de\s+audio|canal|llamada|discord|voz)\b",
        re.IGNORECASE,
    )

    _RE_SALIR_VOICE = re.compile(
        r"\b(?:salte|sal|vete|desconectate|desconecta|abandona|deja|retirate|cierra|salirse)\s+"
        r"(?:ya\s+)?"
        r"(?:de\s+aqui|de\s+aca|de\s+ahi|"
        r"(?:del|de\s+el|de\s+la|de|el|la)\s+"
        r"(?:voice\s*chat|voice|chat\s+de\s+voz|chat|canal\s+de\s+voz|canal\s+de\s+audio|canal|llamada|discord|sala))\b"
        r"|\b(?:desconectate|desconecta|salte|sal)\s+de\s+discord\b",
        re.IGNORECASE,
    )

    def _es_comando_entrar_voice(texto: Any) -> bool:
        """Solo comando hablado explícito; nunca texto escrito en el chat."""
        limpio = str(texto or "").strip()
        if not limpio:
            return False
        normalizado = unicodedata.normalize("NFD", limpio).encode("ascii", "ignore").decode("ascii")
        return bool(_RE_ENTRAR_VOICE.search(normalizado))

    def _es_comando_salir_voice(texto: Any, origen_voz: bool = False) -> bool:
        """Comando para salir del canal de voz. Por voz acepta 'salte del chat', 'salte del voice', etc."""
        limpio = str(texto or "").strip()
        if not limpio:
            return False
        normalizado = unicodedata.normalize("NFD", limpio).encode("ascii", "ignore").decode("ascii")
        if not bool(_RE_SALIR_VOICE.search(normalizado)):
            return False
        if origen_voz:
            return True
        return bool(re.search(r"\b(?:voice|voz|discord|llamada|canal)\b", normalizado, re.IGNORECASE))

    def _texto_para_hablar(msg: str, origen_voz: bool) -> str:
        # Limpieza fonética para TTS: quita emojis de la voz y normaliza siglas/risas sin alterar el texto del chat
        try:
            from app.voz.tts_local import limpiar_texto_para_tts
            msg = limpiar_texto_para_tts(msg)
        except Exception:
            pass
        # La voz lee la respuesta COMPLETA. Antes se cortaba a 1500 y luego a
        # 4000 caracteres, lo que acortaba respuestas normales de 512 tokens.
        # Con la síntesis en streaming por oración no hay un WAV gigante: cada
        # oración se genera y suena por separado, así que no recortamos. Solo
        # una salvaguarda muy alta (20k) ante salidas patológicas accidentales.
        if len(msg) > 20000:
            partes = [p.strip() for p in re.split(r'(?<=[.!?])\s+', msg) if p.strip()]
            if partes:
                acum = ""
                for p in partes:
                    if len(acum) + len(p) <= 20000:
                        acum = (acum + " " + p).strip()
                    else:
                        break
                return acum or partes[0]
        return msg

    def _validar_temporal(
        texto: str, conversacion_actual: str, pregunta: str
    ) -> tuple[str, tuple[str, ...]]:
        """Ultima barrera antes de mostrar/hablar: recuerdos sin fecha confirmada."""
        try:
            from core.validacion_temporal import validar_respuesta

            res = validar_respuesta(
                texto, conversacion_actual=conversacion_actual, pregunta=pregunta
            )
            return res.texto, res.cambios
        except Exception:  # nosec B110 - el validador nunca tumba una respuesta
            return texto, ()

    def _sintetizar(texto: str, reproducir_local: bool = False, emocion: str | None = None) -> tuple[str, str]:
        """Devuelve (audio_b64, formato) o ('', '') si TTS apagado/falla."""
        en_pytest = bool(os.environ.get("PYTEST_CURRENT_TEST"))
        if en_pytest:
            reproducir_local = False
        else:
            # En Razonamiento Máximo desactivamos modo voz (solo chat) para reservar ~7 GB VRAM al cerebro y 3 GB libres.
            try:
                from core import perfiles_qwen

                if perfiles_qwen.es_razonamiento_maximo():
                    return "", ""
            except Exception:
                pass
        voz = config_panel.leer_voz(base_config)
        if not (bool(voz.get("tts_habilitado")) and texto):
            return "", ""
        from app.voz import tts_local

        if (
            en_pytest
            and getattr(tts_local.hablar, "__module__", "") == "app.voz.tts_local"
            and (base_config is None or not (base_config / "settings.toml").exists())
        ):
            return "", ""

        with _tts_lock:
            res = tts_local.hablar(
                texto,
                voz_nombre=str(voz.get("tts_voz") or ""),
                velocidad=int(voz.get("tts_velocidad") or 0),
                reproducir_local=reproducir_local,
                emocion=emocion,
            )
        # La copia que reproduce la API ya se atenúa en tts_local; la copia que
        # se entrega a las UIs se atenúa en _audio_para_ui. No se escala aquí
        # para no atenuar dos veces la misma muestra.
        b64 = str(res.get("audio_b64") or "")
        _log_audio(f"_sintetizar: b64={len(b64)} reproducir_local={reproducir_local}")
        if b64:
            try:
                enviado = _discord_enviar(b64)
                _log_audio(f"_sintetizar: discord_enviar={enviado}")
            except Exception as exc:
                _log_audio(f"_sintetizar: error={type(exc).__name__}:{str(exc)[:120]}")
        return b64, str(res.get("formato", "wav"))

    def _audio_para_ui(audio_b64: str) -> str:
        """Atenúa el WAV que reproducen el overlay, el chat nativo y el panel."""
        if not audio_b64:
            return audio_b64
        from app.voz import tts_local

        return tts_local.aplicar_volumen_wav(
            audio_b64, config_panel.leer_voz(base_config)
        )

    _ruta_log_audio = (
        Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
        / "Atenea"
        / "discord_audio.log"
    )

    def _log_audio(mensaje: str) -> None:
        """Traza local del audio hacia Discord; nunca guarda token ni texto."""
        try:
            _ruta_log_audio.parent.mkdir(parents=True, exist_ok=True)
            with _ruta_log_audio.open("a", encoding="utf-8") as archivo:
                archivo.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {mensaje}\n")
        except Exception:
            pass

    def _chat_tts_local(voz_cfg: dict[str, Any], origen_voz: bool) -> bool:
        """Reproduce TTS localmente en el dispositivo configurado (voz o chat con audio activo)."""
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return False
        return bool(origen_voz) or bool(voz_cfg.get("chat_reproducir_audio", True))

    def _debe_hablar_chat(voz_cfg: dict[str, Any], origen_voz: bool) -> bool:
        if not bool(voz_cfg.get("tts_habilitado")):
            return False
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return True
        return bool(origen_voz) or bool(voz_cfg.get("chat_reproducir_audio", True))

    def _emitir_audio_stream(b64: str, fmt: str, pid_stream: str) -> None:
        """Entrega audio ya sintetizado al overlay/chat sin duplicar reproducción local."""
        if not b64 or progreso.cancelado(pid_stream):
            return
        # tts_stream siempre sintetiza con reproducir_local=True en producción:
        # no re-emitir audio_b64 a la UI para evitar doble voz (eco).
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            _log_audio(f"tts_stream: reproducido local pid={pid_stream}")
            return
        progreso.emitir(
            "audio", "", pid=pid_stream, audio_b64=_audio_para_ui(b64),
            formato=fmt, ack=False,
        )
        _log_audio(f"tts_stream: audio emitido pid={pid_stream}")

    def _respaldo_stream(pid_stream: str, texto: str) -> None:
        # Solo se usa si el streaming no entregó audio o la respuesta cambió.
        if progreso.cancelado(pid_stream):
            return
        _respuesta_en_segundo_plano(pid_stream, texto, reproducir_local=True)

    try:
        from app.voz import tts_stream as _tts_stream

        _tts_stream.registrar_backend(_sintetizar, _emitir_audio_stream, _respaldo_stream)
    except Exception:
        pass

    _ultimo_audio_discord: list[float] = [0.0]

    def _gestor_discord() -> Any:
        """Bot único de voz. La escucha se procesa aquí, sin nuevo servidor."""
        from app.voz import discord_voz

        def _al_transcribir(wav_bytes: bytes) -> None:
            gestor = _gestor_discord()
            ultimo_fin = getattr(gestor, "_ultimo_fin_habla", 0.0)
            # Eco: mientras Atenea está hablando (o en cola), o en los 2s posteriores, no se autointerrumpe.
            if gestor.estado().get("hablando") or (time.time() - max(_ultimo_audio_discord[0], ultimo_fin) < 2.0):
                return
            voz_cfg = config_panel.leer_voz(base_config)
            if not bool(voz_cfg.get("stt_habilitado", True)):
                return
            try:
                from app.voz import stt_local
                from core import progreso

                res = stt_local.transcribir_audio(
                    wav_bytes,
                    idioma=str(voz_cfg.get("stt_idioma") or "auto").strip().lower(),
                )
                texto = str(res.get("texto") or "").strip()
                if len(texto) < 2:
                    return
                pid = f"dc{uuid.uuid4().hex[:12]}"
                progreso.iniciar(pid)
                _chat_interno(
                    PeticionTexto(texto=texto, origen_voz=True, progreso_id=pid), pid
                )
            except Exception:
                pass

        return discord_voz.obtener_gestor(al_transcribir=_al_transcribir)

    def _discord_enviar(audio_b64: str) -> bool:
        """Enruta el TTS al canal de voz de Discord cuando Atenea está dentro."""
        if not audio_b64:
            _log_audio("_discord_enviar: sin audio")
            return False
        gestor = _gestor_discord()
        if not gestor.estado().get("conectado"):
            _log_audio("_discord_enviar: bot desconectado")
            return False
        try:
            wav = base64.b64decode(_audio_para_ui(audio_b64))
            ok = bool(gestor.hablar(wav))
            _log_audio(f"_discord_enviar: hablar={ok} wav={len(wav)}")
            if ok:
                _ultimo_audio_discord[0] = time.time()
            return ok
        except Exception as exc:
            _log_audio(f"_discord_enviar: error={type(exc).__name__}:{str(exc)[:120]}")
            return False

    def _acuse_en_segundo_plano(pid: str, texto: str, reproducir_local: bool = False) -> None:
        def _t() -> None:
            progreso.usar(pid)
            try:
                clave = (texto, str(config_panel.leer_voz(base_config).get("tts_voz") or ""))
                if clave not in _cache_ack_audio:
                    _cache_ack_audio[clave] = _sintetizar(texto, reproducir_local=reproducir_local, emocion="serena")
                else:
                    if reproducir_local:
                        from app.voz.tts_local import reproducir_audio_local
                        b64_c = _cache_ack_audio[clave][0]
                        if b64_c:
                            reproducir_audio_local(base64.b64decode(b64_c))
                b64, fmt = _cache_ack_audio[clave]
                if b64 and not reproducir_local and not progreso.respondida(pid):
                    progreso.emitir(
                        "audio", "", pid=pid, audio_b64=_audio_para_ui(b64),
                        formato=fmt, ack=True,
                    )
            except Exception:
                pass

        threading.Thread(target=_t, daemon=True, name="atenea-ack-tts").start()

    def _respuesta_en_segundo_plano(pid: str, texto: str, reproducir_local: bool = False, emocion: str | None = None) -> None:
        """Sintetiza la respuesta oración por oración en streaming para reproducción instantánea sin lag."""
        _audio_diferido.add(pid)

        def _t() -> None:
            progreso.usar(pid)
            streaming_iniciado = False
            try:
                from app.voz import tts_local

                tts_local.iniciar_respuesta_streaming()
                streaming_iniciado = True
                _log_audio(f"resp2: inicio pid={pid} chars={len(texto)}")
                if progreso.cancelado(pid):
                    _log_audio("resp2: cancelado al inicio")
                    return
                oraciones = tts_local.dividir_en_oraciones(texto)
                if not oraciones:
                    oraciones = [texto]
                _log_audio(f"resp2: oraciones={len(oraciones)}")
                for oracion in oraciones:
                    if progreso.cancelado(pid):
                        _log_audio("resp2: cancelado en oracion")
                        break
                    b64, fmt = _sintetizar(oracion, reproducir_local=reproducir_local, emocion=emocion)
                    _log_audio(f"resp2: sintetizado b64={len(b64)}")
                    if b64 and not reproducir_local and not progreso.cancelado(pid):
                        progreso.emitir(
                            "audio", "", pid=pid, audio_b64=_audio_para_ui(b64),
                            formato=fmt, ack=False,
                        )
            except Exception as exc:
                _log_audio(f"resp2: error={type(exc).__name__}:{str(exc)[:120]}")
            finally:
                if streaming_iniciado:
                    try:
                        from app.voz import tts_local
                        tts_local.finalizar_respuesta_streaming()
                    except Exception:
                        pass
                progreso.finalizar(pid)
                _audio_diferido.discard(pid)

        threading.Thread(target=_t, daemon=True, name="atenea-resp-tts").start()

    @app.get("/chat/progreso/{pid}", dependencies=dependencia)
    def chat_progreso(pid: str, desde: int = 0) -> dict[str, Any]:
        return progreso.leer(pid, desde)

    @app.post("/chat", dependencies=dependencia)
    def chat(peticion: PeticionTexto) -> dict[str, Any]:
        pid = progreso.iniciar(peticion.progreso_id or f"p{uuid.uuid4().hex[:12]}")
        try:
            return _chat_interno(peticion, pid)
        finally:
            # Si la petición terminó antes de la sección de voz (comandos, acciones),
            # cerramos el worker para que no quede un hilo sintetizando huérfano.
            try:
                from app.voz import tts_stream as _tts_stream
                _tts_stream.cerrar(pid)
            except Exception:
                pass
            progreso.marcar_respondida(pid)
            if pid and pid not in _audio_diferido:
                progreso.finalizar(pid)

    def _chat_interno(
        peticion: PeticionTexto,
        pid: str | None,
        *,
        carpeta_autorizada_temporalmente: Path | None = None,
        mensaje_usuario_reanudado: str = "",
    ) -> dict[str, Any]:
        """Resuelve el chat y aplica SUS permisos durante todo el turno."""
        chat_obj = _resolver_chat(peticion)
        with alcance_permisos_chat(chats.obtener_permisos_chat(chat_obj["id"])):
            return _chat_interno_con_chat(
                peticion,
                pid,
                chat_obj,
                carpeta_autorizada_temporalmente=carpeta_autorizada_temporalmente,
                mensaje_usuario_reanudado=mensaje_usuario_reanudado,
            )

    def _chat_interno_con_chat(
        peticion: PeticionTexto,
        pid: str | None,
        chat_obj: dict[str, Any],
        *,
        carpeta_autorizada_temporalmente: Path | None = None,
        mensaje_usuario_reanudado: str = "",
    ) -> dict[str, Any]:
        """Chat con el cerebro propio: N0 responde, N1+ espera confirmacion."""
        if peticion.origen_voz:
            ultimo_evento_voz[0] = time.time()
        imagenes = [img for img in (peticion.imagenes or []) if isinstance(img, str) and img.startswith("data:image/")]
        texto = str(peticion.texto or "").strip()
        # Unica autoridad visual del turno. El texto del overlay por sí solo no
        # prueba nada: sin imagen, cualquier bloque "EN TIEMPO REAL" es dato viejo.
        marca_overlay = "[ESTADO VISUAL EN TIEMPO REAL" in texto
        evidencia = evidencia_visual.desde_adjuntas(
            imagenes, origen="stream" if marca_overlay else "adjunta"
        )

        # Corrección explícita del usuario sobre una afirmación visual anterior
        # (ej. "nunca abrí Valorant"). Se guarda como prioridad alta y se saca
        # del historial que se manda al modelo para que no la repita.
        correccion_visual = visual_grounding.detectar_correccion_visual(texto)
        if correccion_visual:
            try:
                from memory.grounding import corregir

                corregir(
                    f"Tenía abierto o jugando {correccion_visual}.",
                    f"Israel corrigió: nunca abrió {correccion_visual}.",
                )
            except Exception:  # nosec B110 - el grounding nunca tumba el chat
                pass

        chat_id = chat_obj["id"]
        proyecto = chats.obtener_proyecto(chat_obj["proyecto_id"]) if chat_obj.get("proyecto_id") else None
        contexto_proyecto = chats.contexto_proyecto(chat_obj["proyecto_id"]) if chat_obj.get("proyecto_id") else ""
        # Contexto estructurado para el clasificador: la carpeta del proyecto
        # resuelve rutas relativas dichas dentro de un chat de proyecto.
        ctx_clasificador: dict[str, Any] | None = None
        if proyecto:
            ctx_clasificador = {
                "nombre_proyecto": proyecto.get("nombre", ""),
                "carpeta_proyecto": proyecto.get("carpeta", ""),
            }

        # Cierre inesperado: aviso propio de Atenea, una sola vez, solo en este
        # chat. Nunca se sintetiza por TTS ni se envía a Discord. No ejecuta
        # nada: si Israel quiere, la revisión pasa por el agente y propone un
        # plan en Modo Seguro con permiso explícito.
        try:
            from core import cierre_estado

            aviso = cierre_estado.consumir_aviso()
            if aviso:
                aviso_cierre_previo[0] = None
                chats.agregar_mensaje(
                    chat_id,
                    "assistant",
                    "Noté un cierre inesperado la última vez. Puedo revisar los "
                    "registros locales y proponerte una reparación si hay algo "
                    "inestable. ¿Quieres que lo revise?",
                    meta={"proactivo": True, "cierre": True, "fallos": aviso.get("fallos", [])},
                )
        except Exception:  # noqa: BLE001 - el aviso nunca tumba el chat
            pass

        # Recuperar historial previo del chat para mantener el hilo conversacional
        try:
            limite_hist = max(1, min(32, int(config_panel.leer_llm(base_config).get("max_historial", 12))))
        except Exception:
            limite_hist = 12
        mensajes_previos = chats.listar_mensajes(chat_id, limite=limite_hist)
        historial = [
            {"role": str(m["rol"]), "content": str(m["texto"])}
            for m in mensajes_previos
            if m.get("texto") and m.get("rol") in ("user", "assistant")
        ]
        # Contexto de conversación reciente (usuario y asistente) para resolver
        # intenciones multiturno (ej: "Ahora con esta", "Va esta es la imagen").
        conversacion_actual = " | ".join(
            [f"Israel: {texto[:300]}"]
            + [
                f"{'Israel' if m['role'] == 'user' else 'Atenea'}: {str(m['content'])[:160]}"
                for m in reversed(historial[-4:])
            ]
        )[:800]

        # Detectar si Atenea le propuso o preguntó en el turno previo ver su pantalla o monitor
        ultimo_asistente = ""
        ultimo_asistente_meta: dict[str, Any] = {}
        ofrecio_revisar_cierre = False
        turnos_usuario_vistos = 0
        for m in reversed(mensajes_previos):
            rol = m.get("rol")
            if rol == "user":
                turnos_usuario_vistos += 1
                # Solo vale la confirmación inmediata; no se reabre después.
                if turnos_usuario_vistos >= 2:
                    break
                continue
            if rol != "assistant":
                continue
            if not ultimo_asistente and m.get("texto"):
                ultimo_asistente = str(m["texto"])
                meta_anterior = m.get("meta")
                if isinstance(meta_anterior, dict):
                    ultimo_asistente_meta = meta_anterior
            if (m.get("meta") or {}).get("cierre"):
                ofrecio_revisar_cierre = True
                break

        atenea_pregunto_pantalla = bool(
            ultimo_asistente
            and re.search(
                r"\b(?:dejas?\s+ver|puedo\s+ver|monitor\s+en\s+verde|echarle\s+un\s+ojo|ver\s+tu\s+pantalla|ver\s+lo\s+que\s+estás|qué\s+tienes\s+abierto|qué\s+estás\s+viendo|enseñ(?:as|es)|compartas?\s+tu\s+pantalla)\b",
                ultimo_asistente,
                re.IGNORECASE,
            )
        )

        _re_confirmacion_pantalla = re.compile(
            r"\b(?:ya\s+(?:lo\s+)?(?:ves|viendo|mira|puedes\s+ver)|(?:te\s+la|te\s+lo)\s+estoy\s+ense\u00f1ando|ah\u00ed\s+est\u00e1|aqu\u00ed\s+est\u00e1|checala|ch\u00e9cala|mira\s+mi\s+(?:pantalla|monitor)|mira\s+lo\s+que\s+tengo|ya\s+la\s+puse|ya\s+puse\s+el\s+monitor|ya\s+est\u00e1\s+en\s+verde|ya\s+est\u00e1\s+en\s+verde)\b"
            r"|^(?:ya|listo|mira|checa|ch\u00e9calo|checalo|a\s+ver)[.!]?$",
            re.IGNORECASE,
        )
        usuario_confirma_pantalla = bool(texto and _re_confirmacion_pantalla.search(texto))

        # Si el usuario pregunta si Atenea puede ver su pantalla o pide analizarla y no adjuntó imagen,
        # capturar la pantalla localmente de forma automática (visión en tiempo real de todos los monitores).
        _re_pantalla = re.compile(
            r"\b(?:pantalla|pantallas|monitor|monitores)\b"
            r"|\b(?:describe|describir|descr\u00edbeme|describeme|mira|mirar|veo|vi|qu\u00e9\s+hay|que\s+hay)\s+(?:en\s+)?(?:mi\s+)?escritorio\b"
            r"|\b(?:puedes|podr\u00edas|podrias|sabes|logras?|llegas?|alcanzas?)\s+(?:a\s+)?(?:ver|mirar)\b"
            r"|\b(?:que|qu\u00e9)\s+(?:videos?|v\u00eddeos?|ves|estoy\s+viendo|hay\s+en\s+mi\s+pantalla|se\s+ve|muestran?)\b"
            r"|\b(?:describe|describir|descr\u00edbeme|describeme)\s+(?:que|qu\u00e9|lo\s+que|los\s+videos?|los\s+v\u00eddeos?)\b"
            r"|\bcomenta\s+(?:mi\s+)?(?:partida|juego|pantalla|stream|jugada)\b"
            r"|\b(?:que|qu\u00e9)\s+estoy\s+(?:jugando|haciendo|viendo)\b"
            r"|\blo\s+que\s+estoy\s+viendo\b"
            r"|\b(?:ya\s+(?:lo\s+)?(?:ves|viendo|mira)|ah\u00ed\s+est\u00e1|aqu\u00ed\s+est\u00e1|mira\s+mi\s+pantalla)\b",
            re.IGNORECASE,
        )
        contexto_pantallas = ""
        visibles_activos: list[int] = []
        try:
            from app.voz import vision_local
            visibles_activos = vision_local.cargar_monitores_visibles()
        except Exception:
            visibles_activos = []

        _re_palabras_pantalla = re.compile(
            r"\b(?:qu\u00e9\s+ves|que\s+ves|ves\s+(?:mi|la|esto|eso|ah\u00ed)|mira\s+(?:mi|la|esto|eso|lo\s+que)|"
            r"estoy\s+viendo|qu\u00e9\s+(?:tengo|hay)\s+abierto|pantalla|monitor)\b",
            re.IGNORECASE,
        )
        es_consulta_pantalla = (
            bool(texto and _re_pantalla.search(texto))
            or (atenea_pregunto_pantalla and usuario_confirma_pantalla)
            or (usuario_confirma_pantalla and bool(visibles_activos))
            or (bool(visibles_activos) and bool(texto and _re_palabras_pantalla.search(texto)))
        )
        # Antes bastaba con que el texto contuviera la marca; ahora hace falta
        # una imagen real y autorizada para tratarlo como captura en vivo.
        es_captura_overlay = bool(marca_overlay and evidencia.fresca_y_autorizada)

        # --- Ojos de Atenea: la cámara trasera del teléfono como visión en vivo ---
        from core import ojos_telefono

        ojos_estado = ojos_telefono.estado()
        ojos_encendidos = bool(ojos_estado.get("activo"))
        ojos_activos = bool(ojos_encendidos and ojos_estado.get("fresco"))
        _re_camara = re.compile(
            r"\b(?:c\u00e1mara|c\u00e1maras|ojos\s+de\s+atenea|enf\u00f3ca(?:me|te)?|enfoques?"
            r"|toma(?:r)?\s+(?:una\s+)?foto)\b",
            re.IGNORECASE,
        )
        _re_mirar_camara = re.compile(
            r"\b(?:mira\s+(?:esto|ac\u00e1|aqu\u00ed|lo\s+que\s+(?:tengo|traigo|estoy\s+viendo))"
            r"|(?:qu\u00e9|que)\s+ves\b"
            r"|(?:qu\u00e9|que)\s+(?:es|hay)\s+(?:esto|ac\u00e1|aqu\u00ed)"
            r"|(?:qu\u00e9|que)\s+tengo\s+en\s+(?:la\s+)?mano"
            r"|(?:describe|descr\u00edbe(?:me)?|lee(?:me)?|traduce)\s+(?:esto|lo\s+que\s+(?:ves|hay|tengo))"
            r"|(?:cu\u00e1ntos?|cuantos?)\s+dedos?\b"
            r"|(?:qu\u00e9|que)\s+(?:dedos?|mano|objeto|cosa)\b"
            r"|(?:qu\u00e9|que)\s+estoy\s+(?:haciendo|mostrando|ense\u00f1ando|ensenando|levantando)\b)\b",
            re.IGNORECASE,
        )
        _pide_mirar_camara = bool(texto and _re_mirar_camara.search(texto))
        # Mientras los ojos están encendidos, la cámara manda salvo que Israel
        # pida explícitamente su pantalla o responda a una pregunta sobre ella.
        _re_pantalla_directa = re.compile(
            r"\b(?:pantalla|monitor|monitores|escritorio)\b", re.IGNORECASE
        )
        pide_pantalla_directa = bool(
            (texto and _re_pantalla_directa.search(texto))
            or atenea_pregunto_pantalla
            or usuario_confirma_pantalla
        )
        pide_camara = bool(
            texto
            and (
                _re_camara.search(texto)
                # Si los ojos están encendidos, frases tipo "qué ves" van a la cámara.
                or (ojos_encendidos and _pide_mirar_camara)
                # Sin mención explícita a pantalla/monitor/escritorio, preguntas visuales
                # ("qué ves", "cuántos dedos", "qué tengo en la mano") se interpretan como
                # cámara del teléfono (y se intenta activar por USB automáticamente).
                or (_pide_mirar_camara and not pide_pantalla_directa)
            )
        )
        # Pidió explícitamente la cámara y no hay fotograma: mejor decirlo que
        # inventar o colar una captura de pantalla que no pidió.
        ojos_pedidos_sin_frame = bool(
            pide_camara and not ojos_activos and not imagenes and not es_captura_overlay
        )

        if imagenes and not es_captura_overlay:
            # 1. El usuario adjuntó o pegó una o más imágenes directamente en el chat
            if pid:
                progreso.registrar_paso(pid, "Inspecting attached image with multimodal vision...", "reading")
            contexto_pantallas = (
                f"[{evidencia.etiqueta()}]\n"
                "[IMAGEN ADJUNTA/PEGADA POR ISRAEL EN EL CHAT - VISIÓN MULTIMODAL DIRECTA]:\n"
                "[INSTRUCCIÓN ESTRICTA PARA ATENEA]: Israel acaba de pegar o adjuntar esta imagen directamente en el chat.\n"
                "- Describe SOLO lo que aparece en esa imagen, con naturalidad y cercanía, sin tono forense ni robótico.\n"
                "- PROHIBIDO afirmar que estás viendo su escritorio o sus monitores en vivo: lo único que tienes es la imagen que te pasó.\n"
                "- PROHIBIDO usar lenguaje robótico o forense como 'Veo que me pasaste una captura de un navegador' o 'La pestaña activa es...'.\n"
                "- PROHIBIDO terminantemente recitar URLs, enlaces técnicos o parámetros (como 'youtube.com/watch?...'). Refiérete a las webs y apps solo por su nombre común (YouTube, Discord, Chrome, etc.).\n"
                "- IDENTIDAD CLARA: La esfera/orbe del dock superior eres TÚ misma (el overlay de Atenea). Israel se llama Israel; jamás digas que la esfera es Israel.\n"
                "- Termina siempre tu respuesta con ideas y oraciones completas, sin cortar la frase a medias."
            )
        elif es_captura_overlay:
            # Ya viene con el reporte visual estructurado desde el botón del overlay
            pass
        elif pide_camara and not pide_pantalla_directa and not es_captura_overlay:
            # 2. Ojos de Atenea: fotograma fresco de la cámara trasera del teléfono.
            # Si Israel preguntó por la cámara y no hay frame fresco, intenta
            # activar/despertar la cámara por USB automáticamente (best-effort).
            foto = ojos_telefono.data_url()
            if not foto:
                try:
                    est_ojos = ojos_telefono.estado()
                    serial_ojos = str(est_ojos.get("serial") or "").strip()
                    adb_ojos = shutil.which("adb") or r"C:\Users\ifgom\AppData\Local\Atenea\platform-tools\adb.exe"
                    if bool(est_ojos.get("activo")) and serial_ojos and Path(adb_ojos).exists():
                        # Ojos activos pero frame viejo (pantalla apagada/bloqueada): despertar.
                        ojos_telefono.despertar_y_preparar_camara(adb_ojos, serial_ojos)
                    elif Path(adb_ojos).exists():
                        # No activos: intentar iniciar cable USB automáticamente.
                        ok_cable, _msg_cable = ojos_telefono.iniciar_cable(serial=serial_ojos)
                        if ok_cable and pid:
                            progreso.registrar_paso(pid, "Activando la cámara del teléfono por USB...", "reading")
                    # Esperar un poco a que llegue el primer frame fresco.
                    import time as _time_ojos
                    for _ in range(12):
                        foto = ojos_telefono.data_url()
                        if foto:
                            break
                        _time_ojos.sleep(0.6)
                except Exception:
                    logger.debug("No se pudo activar automáticamente los ojos por USB", exc_info=True)
            if foto:
                imagenes = [foto]
                evidencia = evidencia_visual.desde_camara(foto)
                ojos_pedidos_sin_frame = False
                contexto_pantallas = (
                    f"[{evidencia.etiqueta()}]\n"
                    "[VISIÓN EN VIVO POR LOS OJOS DE ATENEA - CÁMARA TRASERA DEL TELÉFONO]:\n"
                    "- Esta imagen llega ahora mismo de la cámara trasera del teléfono de Israel; "
                    "es lo que tú estás viendo en este instante.\n"
                    "- Describe y reacciona a lo que se ve con naturalidad y calidez, como si giraras "
                    "la cabeza hacia ahí; nada de tono forense ni robótico.\n"
                    "- Si algo está borroso, oscuro o no se distingue, dilo con naturalidad; no lo inventes.\n"
                    "- PROHIBIDO recitar URLs, marcas de interfaz o datos técnicos.\n"
                    "- IDENTIDAD CLARA: la esfera/orbe del dock superior eres TÚ misma; Israel es la "
                    "persona que sostiene el teléfono.\n"
                    "- Termina siempre tu respuesta con ideas y oraciones completas, sin cortar la frase."
                )
                if pid:
                    progreso.registrar_paso(pid, "Mirando por los ojos del teléfono...", "reading")
            else:
                ojos_pedidos_sin_frame = True
        elif es_consulta_pantalla and (not ojos_encendidos or pide_pantalla_directa):
            # 3. Consulta de visión en tiempo real sobre los monitores físicos de escritorio
            try:
                from app.voz import vision_local
                voz_cfg = config_panel.leer_voz(base_config)
                if pid:
                    progreso.registrar_paso(pid, "Reading screen capture and active windows...", "reading")
                b64 = vision_local.capturar_b64(voz_cfg)
                captura = evidencia_visual.desde_captura(b64)
                if captura.estado_actual_autorizado and captura.b64:
                    imagenes = [captura.b64]
                    contexto_pantallas = vision_local.obtener_contexto_pantallas(pregunta_usuario=texto, b64=b64)
                    # Refrescar timestamp tras el análisis OCR/visión (que puede tardar >8s)
                    # para que la captura tomada en ESTE turno no caduque antes del LLM.
                    captura_fresca = evidencia_visual.desde_captura(b64)
                    evidencia = captura_fresca if captura_fresca.estado_actual_autorizado else captura
                if contexto_pantallas and (usuario_confirma_pantalla or atenea_pregunto_pantalla):
                    contexto_pantallas += (
                        "\n\n[CONTINUIDAD DIRECTA CON ISRAEL - VISIÓN EN VIVO]:\n"
                        "Israel acaba de responderte confirmando ('ya lo ves', 'aquí está', etc.) a tu propuesta o pregunta previa de ver su pantalla.\n"
                        "- Comenta DE INMEDIATO y con total naturalidad lo que se ve en su pantalla en este preciso instante según el reporte visual de arriba.\n"
                        "- TERMINANTEMENTE PROHIBIDO responder con frases evasivas como 'deja checo los detalles', 'no sé de qué me hablas' o actuar como si hubieras olvidado lo que pediste.\n"
                        "- Conéctalo directamente con calidez: '¡Eso! Ya te veo, a ver...', 'Órale, veo que traes abierto...', 'A ver, qué tenemos aquí...'.\n"
                    )
                if contexto_pantallas and pid:
                    progreso.registrar_paso(pid, "Analyzed screen context and multimodal vision", "search")
            except Exception:
                pass

        # Ni el texto ni una caché cuentan como captura: manda la evidencia real.
        sin_captura_nueva = not evidencia.estado_actual_autorizado
        consulta_sin_evidencia = bool(
            es_consulta_pantalla and not evidencia.fresca_y_autorizada
        )
        seguimiento_visual = sin_captura_nueva and visual_grounding.es_seguimiento_sin_captura(
            texto, ultimo_asistente
        )

        # Desbloqueo de Qwen: pedir analisis de codigo, skills o autorreparacion
        # debe entrar al bucle agente (que si recibe el catalogo dinamico) en vez
        # de caer en la respuesta conversacional sin herramientas.
        from core import intencion_agente

        # Regla general: cualquier orden de cambiar algo de la propia app entra
        # al agente. No se enumeran componentes ni frases: la decisión la toma
        # la intención (verbo de cambio + referencia a Atenea / su interfaz) y
        # el archivo lo descubre el propio código después.
        pedido_modificacion_app = (
            intencion_agente.es_modificacion_app(texto)
            or intencion_agente.es_seguimiento_modificacion_app(texto, historial)
        )

        # Confirmación corta de una edición que Atenea ofreció en el turno anterior
        # ("hazlo", "sí, procede"). Sin esto, el modelo respondía "ya casi está...
        # listo" sin ejecutar nada.
        seguimiento_agente = intencion_agente.es_confirmacion_de_agente(
            texto, ultimo_asistente
        )
        texto_normalizado = "".join(
            c for c in unicodedata.normalize("NFD", texto.strip().lower())
            if not unicodedata.combining(c)
        )
        confirmacion_anterior = ultimo_asistente_meta.get("confirmacion_pendiente")
        confirmacion_anterior_id = (
            str(confirmacion_anterior.get("id") or "")
            if isinstance(confirmacion_anterior, dict)
            else ""
        )
        pendiente_chat = pendientes.get(confirmacion_anterior_id)
        if not (
            pendiente_chat
            and pendiente_chat.get("origen") == "chat"
            and pendiente_chat.get("chat_id") == chat_id
        ):
            pendiente_chat = None
        pendiente_agente = next(
            (
                (ident, item)
                for ident, item in [(confirmacion_anterior_id, pendientes.get(confirmacion_anterior_id))]
                if ident
                and item
                and item.get("origen") == "agente"
                and item.get("chat_id") == chat_id
            ),
            None,
        )
        confirma_pendiente = _es_confirmacion_pendiente(texto_normalizado)
        cancela_pendiente = bool(
            re.match(r"^\s*(?:no|cancela(?:lo)?|mejor\s+no|dejalo|detenlo)\b", texto_normalizado)
        )
        permiso_carpeta_meta = ultimo_asistente_meta.get("autorizacion_carpeta")
        permiso_carpeta_id = (
            str(permiso_carpeta_meta.get("id") or "")
            if isinstance(permiso_carpeta_meta, dict)
            and permiso_carpeta_meta.get("chat_id") == chat_id
            else ""
        )
        permiso_carpeta_pendiente = pendientes.get(permiso_carpeta_id)
        if not (
            permiso_carpeta_pendiente
            and permiso_carpeta_pendiente.get("origen") == "autorizacion_carpeta"
            and permiso_carpeta_pendiente.get("chat_id") == chat_id
        ):
            permiso_carpeta_pendiente = None

        if permiso_carpeta_pendiente and (confirma_pendiente or cancela_pendiente):
            registro_carpeta = permiso_carpeta_pendiente
            mensaje_usuario_permiso = chats.agregar_mensaje(
                chat_id, "user", texto, meta={"texto_usuario": texto}
            )
            msg_u_permiso_id = (
                str(mensaje_usuario_permiso.get("id") or "")
                if isinstance(mensaje_usuario_permiso, dict)
                else ""
            )
            from core import snapshots

            snapshots.fijar_mensaje_activo(msg_u_permiso_id)
            caducada = (
                time.time() - float(registro_carpeta.get("creado", time.time()))
                > 900
            )
            if caducada:
                pendientes.pop(permiso_carpeta_id, None)
                decision_permiso = "expirada"
                mensaje_permiso = (
                    "La solicitud de acceso expiró; no abrí ni leí esa carpeta. "
                    "Pídeme que inicie la tarea de nuevo si todavía quieres hacerlo."
                )
            elif cancela_pendiente and not confirma_pendiente:
                pendientes.pop(permiso_carpeta_id, None)
                decision_permiso = "denegada"
                mensaje_permiso = (
                    "Entendido, no daré acceso a esa carpeta ni ejecutaré la tarea."
                )
                orch.auditar(
                    accion="autorizar_carpeta_proyecto",
                    parametros={"carpeta": registro_carpeta.get("carpeta", "")},
                    nivel=1,
                    decision="denegada_usuario",
                    resultado="no se concedió acceso temporal",
                )
            else:
                pendientes.pop(permiso_carpeta_id, None)
                raiz_autorizada = Path(registro_carpeta["carpeta"]).resolve()
                peticion_original = registro_carpeta["peticion"].model_copy(
                    update={"chat_id": chat_id, "progreso_id": pid}
                )
                orch.auditar(
                    accion="autorizar_carpeta_proyecto",
                    parametros={"carpeta": str(raiz_autorizada)},
                    nivel=1,
                    decision="aceptada_usuario",
                    resultado="acceso temporal limitado a una tarea",
                )
                return _chat_interno(
                    peticion_original,
                    pid,
                    carpeta_autorizada_temporalmente=raiz_autorizada,
                    mensaje_usuario_reanudado=msg_u_permiso_id,
                )

            mensaje_permiso = str(mensaje_permiso)
            m_permiso = chats.agregar_mensaje(
                chat_id,
                "assistant",
                mensaje_permiso,
                meta={
                    "decision": decision_permiso,
                    "pasos": progreso.obtener_pasos(pid),
                },
            )
            return {
                "ok": decision_permiso == "aceptada",
                "decision": decision_permiso,
                "mensaje": mensaje_permiso,
                "chat_id": chat_id,
                "mensaje_id": str(m_permiso.get("id") or ""),
                "user_mensaje_id": msg_u_permiso_id,
            }
        elif permiso_carpeta_pendiente:
            pendientes.pop(permiso_carpeta_id, None)
            orch.auditar(
                accion="autorizar_carpeta_proyecto",
                parametros={"carpeta": permiso_carpeta_pendiente.get("carpeta", "")},
                nivel=1,
                decision="solicitud_reemplazada",
                resultado="la nueva petición reemplazó la solicitud de acceso pendiente",
            )

        pregunta_propuesta = bool(
            re.search(
                r"\b(?:que|cual)\b.{0,80}\b(?:propuesta|comando|accion)\b",
                texto_normalizado,
            )
        )
        if pendiente_agente and (seguimiento_agente or cancela_pendiente):
            ident, registro = pendiente_agente
            mensaje_usuario_pendiente = chats.agregar_mensaje(
                chat_id, "user", texto, meta={"texto_usuario": texto}
            )
            msg_u_pendiente_id = (
                str(mensaje_usuario_pendiente.get("id") or "")
                if isinstance(mensaje_usuario_pendiente, dict)
                else ""
            )
            from core import snapshots

            snapshots.fijar_mensaje_activo(msg_u_pendiente_id)
            accion_pendiente = str((registro.get("datos") or {}).get("accion") or "")
            caducada = time.time() - float(registro.get("creado", time.time())) > 900
            if caducada:
                pendientes.pop(ident, None)
                mensaje_pendiente = (
                    "La aprobación expiró; no ejecuté la acción. Revisa el diff y "
                    "pídeme que lo prepare de nuevo."
                )
                decision_pendiente = "expirada"
            elif cancela_pendiente and not confirma_pendiente:
                pendientes.pop(ident, None)
                mensaje_pendiente = "Cancelé la acción pendiente; no apliqué cambios."
                orch.auditar(
                    accion=accion_pendiente,
                    parametros=(registro.get("datos") or {}).get("parametros") or {},
                    nivel=int(registro.get("nivel") or 0),
                    decision="cancelada_usuario",
                    resultado="el usuario rechazó la acción pendiente del agente",
                )
                decision_pendiente = "cancelada"
            elif int(registro.get("recibidas", 0)) + 1 < int(registro.get("requeridas", 1)):
                registro["recibidas"] = int(registro.get("recibidas", 0)) + 1
                mensaje_pendiente = (
                    f"Confirmación {registro['recibidas']}/{registro['requeridas']} registrada. "
                    "Necesito tu permiso explícito: responde «sí» otra vez para ejecutar o "
                    "«no» para cancelar."
                )
                decision_pendiente = "pendiente_confirmacion"
            else:
                pendientes.pop(ident, None)
                continuacion_instalacion: tuple[PeticionTexto, Path] | None = None
                try:
                    alcance_pendiente = (
                        autorizar_proyecto_temporalmente(
                            registro["carpeta_autorizada_temporalmente"]
                        )
                        if registro.get("carpeta_autorizada_temporalmente")
                        else nullcontext()
                    )
                    with alcance_pendiente:
                        resultado_pendiente = orch.ejecutar_propuesta(
                            registro.get("datos") or {},
                            confirmador=lambda *_: "si",
                            origen_voz=bool(peticion.origen_voz),
                        )
                    mensaje_pendiente = resultado_pendiente.mensaje
                    decision_pendiente = resultado_pendiente.decision
                    accion_instalada = str(
                        (registro.get("datos") or {}).get("accion") or ""
                    )
                    resultado_instalacion = str(
                        getattr(resultado_pendiente, "mensaje", "") or ""
                    )
                    instalacion_completada = bool(
                        resultado_pendiente.ok
                        and (
                            accion_instalada == "instalar_software"
                            or (
                                accion_instalada == "instalar_paquete"
                                and "codigo 0" in resultado_instalacion.lower()
                            )
                        )
                    )
                    peticion_original = registro.get("peticion_original")
                    carpeta_tarea = str(
                        registro.get("carpeta_autorizada_temporalmente") or ""
                    )
                    if (
                        instalacion_completada
                        and isinstance(peticion_original, PeticionTexto)
                        and carpeta_tarea
                    ):
                        texto_continuacion = (
                            f"{peticion_original.texto}\n\n"
                            "[Continuación autorizada: la instalación propuesta "
                            f"terminó correctamente ({resultado_instalacion}). "
                            "Continúa con la tarea original y comprueba el resultado.]"
                        )
                        peticion_continuacion = peticion_original.model_copy(
                            update={
                                "texto": texto_continuacion,
                                "chat_id": chat_id,
                                "progreso_id": pid,
                            }
                        )
                        continuacion_instalacion = (
                            peticion_continuacion,
                            Path(carpeta_tarea),
                        )
                except Exception as exc:
                    logger.exception("No se pudo ejecutar la acción confirmada del agente")
                    mensaje_pendiente = (
                        f"No pude ejecutar la acción confirmada ({type(exc).__name__}: "
                        f"{str(exc)[:240]}). No afirmaré que se completó."
                    )
                    decision_pendiente = "error"
                if continuacion_instalacion is not None:
                    peticion_continuacion, carpeta_continuacion = (
                        continuacion_instalacion
                    )
                    return _chat_interno(
                        peticion_continuacion,
                        pid,
                        carpeta_autorizada_temporalmente=carpeta_continuacion,
                        mensaje_usuario_reanudado=msg_u_pendiente_id,
                    )
            mensaje_pendiente = str(mensaje_pendiente or "La acción terminó sin mensaje.")
            m_pendiente = chats.agregar_mensaje(
                chat_id,
                "assistant",
                mensaje_pendiente,
                meta={
                    "accion": accion_pendiente,
                    "decision": decision_pendiente,
                    "pasos": progreso.obtener_pasos(pid),
                    **(
                        {
                            "confirmacion_pendiente": {
                                "id": ident,
                                "accion": accion_pendiente,
                            }
                        }
                        if decision_pendiente == "pendiente_confirmacion"
                        else {}
                    ),
                },
            )
            return {
                "ok": decision_pendiente in {"aceptada", "completado"},
                "decision": decision_pendiente,
                "mensaje": mensaje_pendiente,
                "accion": accion_pendiente,
                "chat_id": chat_id,
                "mensaje_id": str(m_pendiente.get("id") or ""),
                "user_mensaje_id": msg_u_pendiente_id,
            }
        reparacion_anterior = ultimo_asistente_meta.get("reparacion")
        plan_id_anterior = (
            str(reparacion_anterior.get("plan_id") or "")
            if isinstance(reparacion_anterior, dict)
            and reparacion_anterior.get("estado") == "pendiente_permiso"
            and reparacion_anterior.get("chat_id") == chat_id
            else ""
        )
        frase_afirmativa = re.sub(
            r"[^\w\s]+", " ", texto_normalizado, flags=re.UNICODE
        )
        frase_afirmativa = re.sub(r"\s+", " ", frase_afirmativa).strip()
        es_afirmacion = _es_confirmacion_pendiente(
            texto_normalizado
        ) or frase_afirmativa in {"s", "yes", "y"}
        if (
            plan_id_anterior
            and (es_afirmacion or cancela_pendiente)
        ):
            mensaje_usuario_pendiente = chats.agregar_mensaje(
                chat_id, "user", texto, meta={"texto_usuario": texto}
            )
            msg_u_pendiente_id = (
                str(mensaje_usuario_pendiente.get("id") or "")
                if isinstance(mensaje_usuario_pendiente, dict)
                else ""
            )
            from core import snapshots

            snapshots.fijar_mensaje_activo(msg_u_pendiente_id)
            creado = float(reparacion_anterior.get("creado", 0) or 0)
            try:
                from core import autoreparacion as _autorep

                plan = _autorep.cargar_plan(plan_id_anterior)
                if creado <= 0 or time.time() - creado > 900:
                    if plan is not None and plan.estado == "pendiente_permiso":
                        _autorep.rechazar_plan(plan_id_anterior, "Aprobación expirada")
                    mensaje_pendiente = (
                        "La aprobación del plan expiró; no ejecuté cambios. "
                        "Pídeme que revise el problema y prepare un plan nuevo."
                    )
                    decision_pendiente = "expirada"
                elif plan is None or plan.estado != "pendiente_permiso":
                    mensaje_pendiente = (
                        "Ese plan ya no está disponible o ya no está pendiente; "
                        "no ejecuté cambios."
                    )
                    decision_pendiente = "plan_no_disponible"
                elif cancela_pendiente and not es_afirmacion:
                    resultado_rechazo = _autorep.rechazar_plan(
                        plan_id_anterior, "Rechazado por el usuario en el chat"
                    )
                    mensaje_pendiente = (
                        "Cancelé el plan; no apliqué cambios."
                        if resultado_rechazo.get("ok")
                        else "No pude cancelar el plan. No ejecuté cambios."
                    )
                    decision_pendiente = (
                        "cancelada" if resultado_rechazo.get("ok") else "error"
                    )
                else:
                    resultado_reparacion = _autorep.ejecutar_plan(
                        plan_id_anterior, permiso_explicito=True
                    )
                    decision_pendiente = str(
                        resultado_reparacion.get("estado") or "error"
                    )
                    archivos_reparacion = [
                        str(ruta)
                        for ruta in (
                            resultado_reparacion.get("archivos_modificados") or []
                        )
                    ]
                    mensaje_pendiente = str(
                        resultado_reparacion.get("mensaje")
                        or resultado_reparacion.get("error")
                        or (
                            "Plan aplicado y validado."
                            if resultado_reparacion.get("ok")
                            else "No se pudo aplicar el plan."
                        )
                    )
                    if archivos_reparacion:
                        mensaje_pendiente += (
                            "\nArchivos modificados: "
                            + ", ".join(archivos_reparacion)
                        )
                    if resultado_reparacion.get("ok") and any(
                        ruta in {
                            "app/ui/overlay_dock.py",
                            "app/voz/overlay_local.py",
                        }
                        for ruta in archivos_reparacion
                    ):
                        try:
                            _forzar_cierre_overlay()
                            voz_overlay_abrir()
                            mensaje_pendiente += " El overlay se reinició con el cambio."
                        except Exception:
                            logger.exception(
                                "El plan se aplicó, pero no se pudo reiniciar el overlay"
                            )
                            mensaje_pendiente += (
                                " El cambio fue aplicado, pero el overlay no se pudo "
                                "reiniciar automáticamente."
                            )
                    if pid:
                        progreso.registrar_actividad(
                            "autorreparacion",
                            "Aplicó plan de autorreparación"
                            if resultado_reparacion.get("ok")
                            else "Falló plan de autorreparación",
                            detalle=", ".join(archivos_reparacion),
                            estado="listo" if resultado_reparacion.get("ok") else "error",
                            pid=pid,
                        )
            except Exception as exc:
                logger.exception("No se pudo procesar la confirmación de autorreparación")
                mensaje_pendiente = (
                    "No pude completar la autorreparación "
                    f"({type(exc).__name__}: {str(exc)[:240]}). No afirmaré que se aplicó."
                )
                decision_pendiente = "error"
            mensaje_pendiente = str(mensaje_pendiente or "No se ejecutó el plan.")
            m_pendiente = chats.agregar_mensaje(
                chat_id,
                "assistant",
                mensaje_pendiente,
                meta={
                    "reparacion": {
                        "plan_id": plan_id_anterior,
                        "estado": decision_pendiente,
                    },
                    "decision": decision_pendiente,
                    "pasos": progreso.obtener_pasos(pid),
                },
            )
            return {
                "ok": decision_pendiente == "completado",
                "decision": decision_pendiente,
                "mensaje": mensaje_pendiente,
                "chat_id": chat_id,
                "mensaje_id": str(m_pendiente.get("id") or ""),
                "user_mensaje_id": msg_u_pendiente_id,
                "pasos": progreso.obtener_pasos(pid),
            }
        if seguimiento_agente and not pendiente_chat:
            mensaje_usuario_pendiente = chats.agregar_mensaje(
                chat_id, "user", texto, meta={"texto_usuario": texto}
            )
            msg_u_pendiente_id = (
                str(mensaje_usuario_pendiente.get("id") or "")
                if isinstance(mensaje_usuario_pendiente, dict)
                else ""
            )
            mensaje_sin_pendiente = (
                "No encuentro una acción vigente para confirmar en este chat. "
                "No ejecuté ni modifiqué nada; pídeme que prepare la propuesta otra vez."
            )
            m_sin_pendiente = chats.agregar_mensaje(
                chat_id,
                "assistant",
                mensaje_sin_pendiente,
                meta={"decision": "sin_confirmacion_pendiente"},
            )
            return {
                "ok": False,
                "decision": "sin_confirmacion_pendiente",
                "mensaje": mensaje_sin_pendiente,
                "chat_id": chat_id,
                "mensaje_id": str(m_sin_pendiente.get("id") or ""),
                "user_mensaje_id": msg_u_pendiente_id,
            }
        usar_agente = intencion_agente.requiere_agente(
            texto,
            imagenes=bool(imagenes),
            es_chat_seguidores=bool(peticion.es_chat_seguidores),
            correccion_visual=bool(correccion_visual),
            seguimiento_visual=bool(seguimiento_visual),
            es_consulta_pantalla=bool(es_consulta_pantalla),
            seguimiento_agente=seguimiento_agente,
        )
        if pedido_modificacion_app and not peticion.es_chat_seguidores:
            usar_agente = True
        # «Sí, revísalo» después del aviso de cierre debe abrir el agente aunque
        # el mensaje no nombre código: la oferta está en el turno anterior.
        if ofrecio_revisar_cierre and re.match(
            r"^\s*(?:s[ií]|si|dale|hazlo|claro|vale|ok|ya|afirmativo|"
            r"rev[ií]salo|revisalo|checa(?:lo)?)",
            texto,
            re.IGNORECASE,
        ):
            usar_agente = True

        # En Modo Juego desactivamos el bucle agéntico pesado (catálogo de 3300+ tokens):
        # los comandos directos de Israel (Spotify, volumen, OBS, Discord, apps, navegador, etc.)
        # se ejecutan en 0 ms por reglas deterministas y todo lo demás va directo a cotorreo rápido.
        _en_modo_juego_turno = False
        try:
            from core import perfiles_qwen as _pq_mj

            _en_modo_juego_turno = bool(_pq_mj.es_modo_juego())
        except Exception:
            _en_modo_juego_turno = False
        if _en_modo_juego_turno:
            usar_agente = False

        # Un link de video no es una ruta de proyecto: si el agente lo tomara
        # como tarea de código, intentaría validar "s:\\youtu.be\\..." y
        # rechazaría el turno. Se deja pasar al atajo determinista de video.
        if usar_agente:
            try:
                from core.video_url import parece_peticion_video

                if parece_peticion_video(texto):
                    usar_agente = False
            except Exception:  # noqa: BLE001, S110 - el guardia no debe romper el chat
                pass

        # guarda mensaje usuario
        meta_u: dict[str, Any] = {}
        if imagenes:
            meta_u["imagenes"] = imagenes
        if peticion.archivos_info:
            meta_u["archivos_info"] = peticion.archivos_info
            meta_u["archivos"] = [
                str(f.get("nombre", "Archivo"))
                for f in peticion.archivos_info
                if isinstance(f, dict)
            ]
        if peticion.texto_usuario is not None:
            meta_u["texto_usuario"] = peticion.texto_usuario
        elif texto:
            meta_u["texto_usuario"] = texto
        if mensaje_usuario_reanudado:
            msg_u_id = mensaje_usuario_reanudado
        else:
            m_u = chats.agregar_mensaje(
                chat_id,
                "user",
                texto or ("[imagen]" if imagenes else ""),
                meta=meta_u,
            )
            msg_u_id = str(m_u.get("id") or "") if isinstance(m_u, dict) else ""
        from core import snapshots
        snapshots.fijar_mensaje_activo(msg_u_id)
        if chat_obj.get("titulo") in {"Nuevo chat", "", None} and texto:
            chats.tocar_chat(chat_id, titulo=texto[:60])

        if usar_agente and intencion_agente.es_tarea_proyecto(texto):
            try:
                raiz_tarea = _raiz_tarea_proyecto(texto, proyecto)
            except (OSError, ValueError, PermissionDenied) as exc:
                respuesta_ruta = (
                    "No puedo iniciar esa tarea porque no pude validar la carpeta "
                    f"solicitada ({type(exc).__name__}: {str(exc)[:240]}). "
                    "No abrí ni modifiqué archivos."
                )
                m_ruta = chats.agregar_mensaje(
                    chat_id,
                    "assistant",
                    respuesta_ruta,
                    meta={"decision": "ruta_proyecto_rechazada"},
                )
                return {
                    "ok": False,
                    "decision": "ruta_proyecto_rechazada",
                    "mensaje": respuesta_ruta,
                    "chat_id": chat_id,
                    "mensaje_id": str(m_ruta.get("id") or ""),
                    "user_mensaje_id": msg_u_id,
                }

            if carpeta_autorizada_temporalmente is not None:
                raiz_temporal = Path(carpeta_autorizada_temporalmente).resolve()
                if raiz_tarea is not None and os.path.normcase(
                    str(raiz_tarea)
                ) != os.path.normcase(str(raiz_temporal)):
                    respuesta_ruta = (
                        "La carpeta solicitada no coincide con la autorización "
                        "temporal de esta tarea. No accedí a archivos."
                    )
                    m_ruta = chats.agregar_mensaje(
                        chat_id,
                        "assistant",
                        respuesta_ruta,
                        meta={"decision": "alcance_temporal_no_coincide"},
                    )
                    return {
                        "ok": False,
                        "decision": "alcance_temporal_no_coincide",
                        "mensaje": respuesta_ruta,
                        "chat_id": chat_id,
                        "mensaje_id": str(m_ruta.get("id") or ""),
                        "user_mensaje_id": msg_u_id,
                    }
                raiz_tarea = raiz_temporal

            if raiz_tarea is not None and not _proyecto_autorizado_permanentemente(
                raiz_tarea
            ) and carpeta_autorizada_temporalmente is None:
                permiso_id = uuid.uuid4().hex
                pendientes[permiso_id] = {
                    "origen": "autorizacion_carpeta",
                    "chat_id": chat_id,
                    "carpeta": str(raiz_tarea),
                    "peticion": peticion.model_copy(deep=True),
                    "creado": time.time(),
                }
                respuesta_permiso = (
                    "Para esta tarea necesito permiso temporal para acceder a:\n"
                    f"`{raiz_tarea}`\n"
                    "El permiso se limita a esta carpeta y a esta tarea; no se "
                    "guardará en la lista de carpetas autorizadas. Los cambios y "
                    "las pruebas seguirán pidiendo tu confirmación por separado. "
                    "¿Autorizas el acceso? Responde «sí» o «no»."
                )
                m_permiso = chats.agregar_mensaje(
                    chat_id,
                    "assistant",
                    respuesta_permiso,
                    meta={
                        "decision": "pendiente_autorizacion_carpeta",
                        "autorizacion_carpeta": {
                            "id": permiso_id,
                            "chat_id": chat_id,
                        },
                    },
                )
                orch.auditar(
                    accion="autorizar_carpeta_proyecto",
                    parametros={"carpeta": str(raiz_tarea)},
                    nivel=1,
                    decision="pendiente_confirmacion_usuario",
                    resultado="no se concedió acceso antes de la confirmación",
                )
                return {
                    "ok": True,
                    "decision": "pendiente_autorizacion_carpeta",
                    "mensaje": respuesta_permiso,
                    "chat_id": chat_id,
                    "mensaje_id": str(m_permiso.get("id") or ""),
                    "user_mensaje_id": msg_u_id,
                }
            if carpeta_autorizada_temporalmente is None:
                carpeta_autorizada_temporalmente = raiz_tarea

        pendiente_para_consultar = pendiente_agente
        if not pendiente_para_consultar and pendiente_chat:
            pendiente_para_consultar = (confirmacion_anterior_id, pendiente_chat)
        if (
            pendiente_para_consultar
            and pregunta_propuesta
            and not confirma_pendiente
            and not cancela_pendiente
        ):
            ident, registro = pendiente_para_consultar
            datos_p = registro.get("datos") or {}
            accion_p = str(datos_p.get("accion") or "")
            if accion_p == "ejecutar_terminal":
                params_p = dict(datos_p.get("parametros") or {})
                resumen = str(registro.get("resumen_propuesta") or "")
                cwd = str(registro.get("cwd_propuesta") or "")
                detalle = str(registro.get("detalle_propuesta") or "")
                if not resumen or not detalle:
                    resumen, cwd, detalle = _formatear_propuesta_terminal(
                        orch.permisos,
                        params_p,
                        registro.get("nivel"),
                    )
                progreso.registrar_actividad(
                    "terminal_propuesta",
                    "Comando propuesto; esperando permiso",
                    recurso=cwd,
                    detalle=detalle,
                    estado="ack",
                    pid=pid,
                )
                pasos_hist = progreso.obtener_pasos(pid)
                confirmacion_info = {
                    "id": ident,
                    "accion": accion_p,
                }
                m_a = chats.agregar_mensaje(
                    chat_id,
                    "assistant",
                    resumen,
                    meta={
                        "accion": accion_p,
                        "decision": "informacion_propuesta",
                        "pasos": pasos_hist,
                        "confirmacion_pendiente": confirmacion_info,
                    },
                )
                mensaje_id = str(m_a.get("id") or "") if isinstance(m_a, dict) else ""
                return {
                    "ok": True,
                    "decision": "informacion_propuesta",
                    "mensaje": resumen,
                    "accion": accion_p,
                    "chat_id": chat_id,
                    "pasos": pasos_hist,
                    "mensaje_id": mensaje_id,
                    "user_mensaje_id": msg_u_id,
                }

        if pendiente_chat and (es_afirmacion or cancela_pendiente):
            pendiente_id = confirmacion_anterior_id
            datos_p = pendiente_chat.get("datos", {})
            accion_p = str(datos_p.get("accion") or "")
            creado_p = float(pendiente_chat.get("creado", 0) or 0)
            decision_ej = ""
            res_ej = None
            if creado_p <= 0 or time.time() - creado_p > 900:
                pendientes.pop(pendiente_id, None)
                mensaje_ej = (
                    "La confirmación expiró; no ejecuté la acción. "
                    "Pídeme que la prepare de nuevo."
                )
                decision_ej = "expirada"
            elif cancela_pendiente and not es_afirmacion:
                pendientes.pop(pendiente_id, None)
                mensaje_ej = "Cancelé la acción pendiente; no ejecuté nada."
                decision_ej = "cancelada"
                orch.auditar(
                    accion=accion_p,
                    parametros=datos_p.get("parametros") or {},
                    nivel=int(pendiente_chat.get("nivel") or 0),
                    decision="cancelada_usuario",
                    resultado="el usuario rechazó la acción pendiente del chat",
                )
            elif int(pendiente_chat.get("recibidas", 0)) + 1 < int(
                pendiente_chat.get("requeridas", 1)
            ):
                pendiente_chat["recibidas"] = int(pendiente_chat.get("recibidas", 0)) + 1
                mensaje_ej = (
                    f"Confirmación {pendiente_chat['recibidas']}/"
                    f"{pendiente_chat['requeridas']} registrada. "
                    "Responde «sí» otra vez para ejecutar o «no» para cancelar."
                )
                decision_ej = "pendiente_confirmacion"
            else:
                pendientes.pop(pendiente_id, None)
                try:
                    res_ej = orch.ejecutar_propuesta(
                        datos_p,
                        confirmador=lambda *_: "si",
                        origen_voz=peticion.origen_voz,
                    )
                    mensaje_ej = str(
                        res_ej.mensaje or "La acción terminó sin mensaje."
                    )
                    decision_ej = str(res_ej.decision or "aceptada")
                except Exception as exc:
                    logger.exception("No se pudo ejecutar la acción confirmada del chat")
                    mensaje_ej = (
                        f"No pude ejecutar la acción confirmada ({type(exc).__name__}: "
                        f"{str(exc)[:240]}). No afirmaré que se completó."
                    )
                    decision_ej = "error"
            pasos_hist = progreso.obtener_pasos(pid)
            meta_ej: dict[str, Any] = {
                "accion": accion_p,
                "decision": decision_ej,
                "pasos": pasos_hist,
            }
            if decision_ej == "pendiente_confirmacion":
                meta_ej["confirmacion_pendiente"] = {
                    "id": pendiente_id,
                    "accion": accion_p,
                }
            m_a = chats.agregar_mensaje(
                chat_id, "assistant", mensaje_ej, meta=meta_ej
            )
            mensaje_id = str(m_a.get("id") or "") if isinstance(m_a, dict) else ""
            respuesta_chat: dict[str, Any] = {
                "ok": decision_ej in {"aceptada", "completado"},
                "decision": decision_ej,
                "mensaje": mensaje_ej,
                "accion": accion_p,
                "chat_id": chat_id,
                "pasos": pasos_hist,
                "mensaje_id": mensaje_id,
                "user_mensaje_id": msg_u_id,
            }
            if res_ej is not None:
                respuesta_chat.update(res_ej.to_dict())
                respuesta_chat.update({
                    "mensaje": mensaje_ej,
                    "decision": decision_ej,
                    "chat_id": chat_id,
                    "pasos": pasos_hist,
                    "mensaje_id": mensaje_id,
                    "user_mensaje_id": msg_u_id,
                })
            if peticion.origen_voz and mensaje_ej:
                try:
                    voz = config_panel.leer_voz(base_config)
                    if bool(voz.get("tts_habilitado")):
                        b64, fmt = _sintetizar(
                            _texto_para_hablar(mensaje_ej, peticion.origen_voz),
                            reproducir_local=False,
                        )
                        if b64:
                            respuesta_chat["audio_b64"] = _audio_para_ui(b64)
                            respuesta_chat["formato"] = fmt
                except Exception as exc:
                    _log_audio(
                        f"chat_confirmacion: error={type(exc).__name__}:{str(exc)[:120]}"
                    )
            return respuesta_chat

        # Entrada al VC de Discord SOLO por comando hablado. El dock es solo
        # indicador y la invitación por DM se atiende dentro del bot de voz.
        # Se corta aquí, antes de cualquier clasificación con el LLM.
        if (
            peticion.origen_voz
            and not peticion.es_chat_seguidores
            and not imagenes
            and _es_comando_entrar_voice(texto)
        ):
            resultado_dc = _gestor_discord().conectar()
            ok_dc = bool(resultado_dc.get("ok"))
            if ok_dc:
                msg_dc = (
                    f"Listo, ya estoy en {resultado_dc.get('canal') or 'el canal de voz'}."
                )
            else:
                msg_dc = "No pude entrar al voice chat. " + str(
                    resultado_dc.get("error") or "Revisa el bot de Discord."
                )
            chats.agregar_mensaje(
                chat_id,
                "assistant",
                msg_dc,
                meta={"accion": "discord_conectar", "decision": "aceptada" if ok_dc else "error"},
            )
            try:
                orch.auditar(
                    accion="discord_conectar",
                    parametros=resultado_dc or None,
                    nivel=0,
                    decision="aceptada" if ok_dc else "error",
                    resultado=msg_dc,
                )
                orch.registrar_texto(
                    peticion.texto,
                    "discord_conectar",
                    "aceptada" if ok_dc else "error",
                    0,
                )
            except Exception:
                pass
            d_dc: dict[str, Any] = {
                "ok": ok_dc,
                "decision": "aceptada" if ok_dc else "error",
                "accion": "discord_conectar",
                "nivel": 0,
                "mensaje": msg_dc,
                "datos": resultado_dc,
                "chat_id": chat_id,
                "proyecto": proyecto,
                "user_mensaje_id": msg_u_id,
            }
            if pid:
                try:
                    b64_dc, fmt_dc = _sintetizar(
                        _texto_para_hablar(msg_dc, True), reproducir_local=True
                    )
                    if b64_dc:
                        audio_ui = _audio_para_ui(b64_dc)
                        d_dc["audio_b64"] = audio_ui
                        d_dc["formato"] = fmt_dc
                        progreso.emitir(
                            "audio", "", pid=pid, audio_b64=audio_ui,
                            formato=fmt_dc, ack=False,
                        )
                except Exception:
                    pass
            return d_dc

        # Salir del canal de voz de Discord («salte del voice chat», «salte del chat», «desconéctate de discord»)
        if (
            not peticion.es_chat_seguidores
            and not imagenes
            and _es_comando_salir_voice(texto, peticion.origen_voz)
        ):
            gestor_dc = _gestor_discord()
            est_dc = gestor_dc.estado()
            estaba_conectado = bool(est_dc.get("conectado"))
            canal_nombre = str(est_dc.get("canal") or "el canal de voz")
            if estaba_conectado:
                msg_dc = f"Listo, ya me salgo de {canal_nombre}."
            else:
                msg_dc = "Atenea no está en ningún canal de voz."
            chats.agregar_mensaje(
                chat_id,
                "assistant",
                msg_dc,
                meta={"accion": "discord_desconectar", "decision": "aceptada"},
            )
            try:
                orch.auditar(
                    accion="discord_desconectar",
                    parametros={"canal": canal_nombre, "estaba_conectado": estaba_conectado},
                    nivel=0,
                    decision="aceptada",
                    resultado=msg_dc,
                )
                orch.registrar_texto(
                    peticion.texto,
                    "discord_desconectar",
                    "aceptada",
                    0,
                )
            except Exception:
                pass
            d_dc_sal: dict[str, Any] = {
                "ok": True,
                "decision": "aceptada",
                "accion": "discord_desconectar",
                "nivel": 0,
                "mensaje": msg_dc,
                "datos": {"ok": True, "estaba_conectado": estaba_conectado, "canal": canal_nombre},
                "chat_id": chat_id,
                "proyecto": proyecto,
                "user_mensaje_id": msg_u_id,
            }
            if pid:
                try:
                    b64_dc, fmt_dc = _sintetizar(
                        _texto_para_hablar(msg_dc, True), reproducir_local=True
                    )
                    if b64_dc:
                        audio_ui = _audio_para_ui(b64_dc)
                        d_dc_sal["audio_b64"] = audio_ui
                        d_dc_sal["formato"] = fmt_dc
                        progreso.emitir(
                            "audio", "", pid=pid, audio_b64=audio_ui,
                            formato=fmt_dc, ack=False,
                        )
                except Exception:
                    pass

            if estaba_conectado:
                if "pytest" in sys.modules:
                    gestor_dc.desconectar()
                else:
                    def _desconectar_diferido() -> None:
                        time.sleep(2.0)
                        try:
                            gestor_dc.desconectar()
                        except Exception:
                            pass

                    threading.Thread(
                        target=_desconectar_diferido, daemon=True, name="atenea-dc-salir"
                    ).start()

            return d_dc_sal

        # Comprobar si el mensaje es un comando directo de movimiento o control de esfera (tipo cursor libre)
        if not peticion.es_chat_seguidores and texto:
            try:
                from core.estado_orbe import parsear_comando_movimiento_esfera
                cmd_esf = parsear_comando_movimiento_esfera(texto, aplicar=True)
                if cmd_esf is not None:
                    msg_esf = str(cmd_esf.get("mensaje") or "Listo, muevo mi esfera.")
                    m_a = chats.agregar_mensaje(
                        chat_id, "assistant", msg_esf, meta={"accion": "control_orbe", "decision": "aceptada"}
                    )
                    msg_a_id = str(m_a.get("id") or "") if isinstance(m_a, dict) else ""
                    try:
                        orch._ultimo_mensaje_overlay = msg_esf[:300]
                    except Exception:
                        pass
                    d_esf_sal = {
                        "ok": True,
                        "accion": "control_orbe",
                        "decision": "aceptada",
                        "nivel": 0,
                        "mensaje": msg_esf,
                        "datos": cmd_esf,
                        "chat_id": chat_id,
                        "proyecto": proyecto,
                        "mensaje_id": msg_a_id,
                        "user_mensaje_id": msg_u_id,
                        "emocion": "serena",
                        "duracion_emocion": 0,
                    }
                    voz = config_panel.leer_voz(base_config)
                    debe_reproducir_local = _chat_tts_local(voz, bool(peticion.origen_voz))
                    if (
                        pid
                        and _debe_hablar_chat(voz, bool(peticion.origen_voz))
                        and not getattr(peticion, "sin_tts", False)
                    ):
                        _respuesta_en_segundo_plano(
                            pid,
                            _texto_para_hablar(msg_esf, peticion.origen_voz),
                            reproducir_local=debe_reproducir_local,
                            emocion="serena",
                        )
                    elif _debe_hablar_chat(voz, bool(peticion.origen_voz)) and not getattr(peticion, "sin_tts", False):
                        try:
                            b64_e, fmt_e = _sintetizar(
                                _texto_para_hablar(msg_esf, peticion.origen_voz),
                                reproducir_local=debe_reproducir_local,
                                emocion="serena",
                            )
                            if b64_e and not debe_reproducir_local:
                                d_esf_sal["audio_b64"] = _audio_para_ui(b64_e)
                                d_esf_sal["formato"] = fmt_e
                        except Exception:
                            pass
                    try:
                        orch._auditar(
                            accion="control_orbe",
                            parametros={"comando": texto, "resultado": msg_esf},
                            nivel=0,
                            decision="aceptada",
                            resultado=msg_esf,
                        )
                    except Exception:
                        pass
                    return d_esf_sal
            except Exception:
                pass

        # Comprobar si el mensaje contiene una orden de acción ejecutable (abrir app/juego, multimedia, etc.)
        es_orden_accion = False
        usa_cerebro_inyectado = False
        p_cand = None
        nivel_cand = None
        if usar_agente:
            # El bucle agéntico ya recibe el catálogo vivo. Clasificar aquí
            # sería una llamada LLM extra (~790 tokens de prefill) para nada.
            es_orden_accion = False
        elif peticion.es_chat_seguidores:
            es_orden_accion = False
        elif correccion_visual or seguimiento_visual:
            es_orden_accion = False
        elif texto:
            try:
                from brain.qwen import es_claramente_conversacion
                from core import prompt_rapido
                # Las preguntas de actualidad (hoy/cuándo/próximo + partido,
                # resultado, clima, precios...) necesitan herramienta y fecha
                # real: no pueden tomar el atajo conversacional, aunque sean
                # cortas o `es_claramente_conversacion` diga lo contrario.
                if (
                    not peticion.imagenes
                    and not prompt_rapido.requiere_datos_actuales(texto)
                    and (
                        es_claramente_conversacion(texto)
                        or prompt_rapido.es_conversacion_segura(texto)
                    )
                ):
                    # Charla o pregunta sin verbos de acción: ni clasificación
                    # con el LLM ni riesgo de interpretarla como una orden.
                    es_orden_accion = False
                else:
                    # Nivel 1 (0 ms, sin LLM ni carga de CPU): reglas deterministas
                    # rápidas (Spotify, apps, multimedia, OBS, notas, modos, etc.).
                    from brain.rules import CerebroReglas

                    cerebro = (
                        orch._obtener_cerebro()
                        if hasattr(orch, "_obtener_cerebro")
                        else getattr(orch, "cerebro", None)
                    )
                    r_rapido = getattr(cerebro, "_respaldo", None)
                    es_cerebro_custom = (
                        r_rapido is None
                        and cerebro is not None
                        and hasattr(cerebro, "interpretar")
                    )
                    usa_cerebro_inyectado = (
                        es_cerebro_custom
                        and not hasattr(cerebro, "decidir_paso_agente")
                    )
                    if r_rapido is None and not es_cerebro_custom:
                        r_rapido = CerebroReglas()
                    try:
                        p_regla = (
                            cerebro.interpretar(texto)
                            if es_cerebro_custom
                            else r_rapido.interpretar(texto, contexto=ctx_clasificador)
                        )
                        if getattr(p_regla, "accion", "desconocido") not in ("conversacion", "desconocido", "desambiguar"):
                            p_cand = p_regla
                            if getattr(p_cand, "accion", "") == "generar_modelo_3d" and peticion.imagenes:
                                p_cand.parametros["imagen"] = peticion.imagenes[0]
                            es_orden_accion = True
                    except Exception:
                        logger.warning(
                            "Falló el clasificador determinista; se continuará con el enrutamiento agéntico.",
                            exc_info=True,
                        )
                    if not es_orden_accion:
                        from core.skill_router import enrutar_intencion_skill
                        prop_skill = enrutar_intencion_skill(
                            texto,
                            imagenes=peticion.imagenes,
                            archivos=getattr(peticion, "archivos", None),
                            historial=historial,
                        )
                        if prop_skill is not None:
                            from core.schemas import nivel_de as _nivel_de

                            p_cand = prop_skill
                            nivel_cand = _nivel_de(p_cand.accion)
                            es_orden_accion = True
            except Exception:
                logger.warning(
                    "No se pudo evaluar el atajo operativo; se continuará con el agente.",
                    exc_info=True,
                )
                es_orden_accion = False

        # Autoreparación de enrutamiento: si el clasificador no vio la acción
        # pero hay imagen adjunta e intención clara de skill 3D, se reenvía a
        # la acción local antes de contestar con una promesa que no se cumple.
        # Es una reparación en ejecución: no edita código ni reinicia nada.
        if (
            not es_orden_accion
            and not peticion.es_chat_seguidores
            and imagenes
            and not correccion_visual
            and not seguimiento_visual
        ):
            try:
                from core import autoverificacion

                reparo = autoverificacion.reparar_intencion_sin_accion(
                    texto, imagenes[0], conversacion_actual
                )
                if reparo is not None:
                    from core.schemas import nivel_de as _nivel_de

                    p_cand = reparo
                    nivel_cand = _nivel_de(reparo.accion)
                    es_orden_accion = True
                    if pid:
                        progreso.registrar_paso(
                            pid,
                            "Autoreparación: reenrutando skill 3D prometida",
                            "think",
                        )
            except Exception:
                pass

        # Nivel 2 (Agente con herramientas): entra SOLO cuando hay intención
        # operativa real (verbo+objeto, clíticos como "búscamelo"/"ábrelo",
        # aceptación de una oferta previa de Atenea, datos actuales o investigación).
        # La charla normal y despedidas van al Nivel 3 compacto (~900 tokens, rápido)
        # sin pagar el prefill de ~4000 tokens del catálogo de herramientas.
        if (
            not es_orden_accion
            and not usar_agente
            and not _en_modo_juego_turno
            and not usa_cerebro_inyectado
            and not peticion.es_chat_seguidores
            and not correccion_visual
            and not seguimiento_visual
            and not es_consulta_pantalla
            and texto
        ):
            from brain.qwen import es_pedido_investigacion as _es_inv_q
            from core import perfiles_qwen as _pq_route
            from core import prompt_rapido as _pr_q

            # En Razonamiento Máximo (texto, no voz), el propio Qwen con native tool calling
            # decide si responder directo o invocar herramientas, evitando falsos negativos de regex.
            _enrutamiento_libre_raz = (
                _pq_route.es_razonamiento_maximo()
                and not bool(peticion.origen_voz)
                and len(texto.strip()) >= 24
                and not intencion_agente._EXCLUIR.search(texto)
            )

            if (
                _enrutamiento_libre_raz
                or intencion_agente.requiere_agente_operativo(
                    texto,
                    es_chat_seguidores=bool(peticion.es_chat_seguidores),
                    correccion_visual=bool(correccion_visual),
                    seguimiento_visual=bool(seguimiento_visual),
                    es_consulta_pantalla=bool(es_consulta_pantalla),
                    ultimo_asistente=ultimo_asistente,
                )
                or _pr_q.requiere_datos_actuales(texto)
                or _es_inv_q(texto)
            ):
                usar_agente = True
                if pid:
                    progreso.registrar_paso(
                        pid,
                        "Activando agente con catálogo vivo de herramientas",
                        "think",
                    )

        if pid and progreso.cancelado(pid):
            return {"ok": False, "cancelado": True, "mensaje": "Generación cancelada."}

        if peticion.es_chat_seguidores:
            prompt_img = (
                f"{texto}\n\n"
                "[REGLA DE SEGURIDAD ABSOLUTA PARA ATENEA]:\n"
                "Estás hablando directamente con los seguidores del stream en el chat del monitor LG de Israel.\n"
                "Salúdalos, cotorrea con ellos, platica de forma entretenida y responde sus comentarios con simpatía.\n"
                "PROHIBICIÓN ESTRICTA: Tienes TERMINANTEMENTE PROHIBIDO ejecutar acciones, órdenes del sistema, comandos, abrir aplicaciones ni cambiar música que pidan los seguidores. Si te piden algo así, haz una broma y diles con amabilidad que solo Israel tiene el control y que tú con ellos solo estás para platicar."
            )
        elif not es_orden_accion:
            prompt_defecto = "Describe con detalle lo que se observa en esta imagen adjunta." if imagenes else ("Describe lo que ves en las pantallas." if contexto_pantallas else "Hola")
            prompt_img = texto or prompt_defecto
            if contexto_pantallas:
                if "[INSTRUCCIÓN ESTRICTA]" in contexto_pantallas:
                    prompt_img = f"{contexto_pantallas}\n\nPregunta o mensaje de Israel:\n{prompt_img}"
                elif "[VISIÓN EN VIVO POR LOS OJOS DE ATENEA" in contexto_pantallas:
                    prompt_img = f"{contexto_pantallas}\n\nPregunta o mensaje de Israel:\n{prompt_img}"
                else:
                    prompt_img = (
                        f"{contexto_pantallas}\n\n"
                        "[INSTRUCCIÓN DE VISIÓN EN VIVO — COMPAÑERA GAMER NATURAL]:\n"
                        "- Reacciona e interactúa directo con lo que está pasando en el juego, video o escena (la jugada, el momento, la atmósfera, los personajes, el peligro o la victoria) como una amiga atenta sentada al lado de Israel.\n"
                        "- PROHIBIDO hacer reportes forenses de la interfaz: NO digas 'te veo en el monitor central', 'tienes abierto Microsoft Edge', 'el chat está activo' ni recites toda la página de Twitch/YouTube salvo que Israel te pregunte explícitamente qué ventana o título es.\n"
                        "- PROHIBIDO decir URLs completas ni parámetros técnicos; usa solo nombres comunes si hace falta.\n"
                        "- NO inventes aplicaciones ni repitas cosas de turnos anteriores que no estén en la imagen actual.\n"
                        "- La esfera/orbe del dock superior eres TÚ misma (el overlay de Atenea), no Israel.\n\n"
                        f"Pregunta de Israel:\n{prompt_img}"
                    )
            if contexto_proyecto:
                prompt_img = f"Contexto del proyecto:\n{contexto_proyecto}\n\n{prompt_img}"
            if evidencia.fresca_y_autorizada and not contexto_pantallas:
                prompt_img = f"[{evidencia.etiqueta()}]\n\n{prompt_img}"
            if sin_captura_nueva and not correccion_visual and (
                bool(imagenes) or es_consulta_pantalla or seguimiento_visual
            ):
                prompt_img += "\n\n" + visual_grounding.instruccion_sin_captura(
                    con_imagen_adjunta=bool(imagenes)
                )
            if pid:
                progreso.registrar_paso(pid, f"Analyzed user prompt ({len(texto)} chars)", "search")
                if imagenes or contexto_pantallas:
                    progreso.registrar_paso(pid, "Reading visual screen capture (all monitors)", "reading")
                progreso.registrar_paso(pid, "Thinking conversational response", "think")
                if es_consulta_pantalla or usuario_confirma_pantalla:
                    try:
                        from core.ack import acuse_pantalla
                        frase_relleno = acuse_pantalla()
                        progreso.emitir("ack", frase_relleno)
                        orch._ultimo_mensaje_overlay = frase_relleno
                        voz_ack = config_panel.leer_voz(base_config)
                        if _debe_hablar_chat(voz_ack, bool(peticion.origen_voz)):
                            debe_reproducir_local = _chat_tts_local(voz_ack, bool(peticion.origen_voz))
                            _acuse_en_segundo_plano(pid, frase_relleno, reproducir_local=debe_reproducir_local)
                    except Exception:
                        pass
            hist_filtrado = historial
            if (es_consulta_pantalla or imagenes) and historial:
                hist_filtrado = [
                    h for h in historial
                    if not any(k in h.get("content", "").lower() for k in ("enverdeado", "tienes spotify abierto", "discord corriendo", "playlist \"banda\""))
                ]
            if correccion_visual:
                hist_filtrado = visual_grounding.historial_sin_reclamo(
                    hist_filtrado, correccion_visual
                )
            elif historial:
                # Idempotente: también se marca cuando hay imagen nueva en este
                # turno para que una descripción vieja no se lea como presente.
                hist_filtrado = visual_grounding.marcar_historial_visual_antiguo(hist_filtrado)
            if pid and progreso.cancelado(pid):
                return {"ok": False, "cancelado": True, "mensaje": "Generación cancelada."}
            respuesta = ""
            pensamiento = ""
            tokens_por_segundo = None
            datos_agente: dict[str, Any] | None = None
            reparacion_pendiente: dict[str, Any] | None = None
            confirmacion_agente: dict[str, Any] | None = None
            if correccion_visual:
                # El usuario acaba de negar una afirmación visual anterior: no
                # se le pide al modelo que la vuelva a evaluar ni a repetir.
                respuesta = visual_grounding.respuesta_correccion_visual(correccion_visual)
                if pid:
                    progreso.registrar_paso(pid, "Discarding outdated visual claim", "think")
            elif seguimiento_visual:
                respuesta = visual_grounding.respuesta_seguimiento_sin_captura()
                if pid:
                    progreso.registrar_paso(pid, "No fresh capture; refusing live screen claim", "think")
            elif ojos_pedidos_sin_frame:
                _est_ojos = ojos_telefono.estado()
                _err_ojos = str(_est_ojos.get("ultimo_error") or "")
                if "bloqueado con pin" in _err_ojos.lower() or "keyguard" in _err_ojos.lower():
                    respuesta = (
                        "Tengo el teléfono conectado, pero está bloqueado con PIN/contraseña/patrón. "
                        "Desbloquéalo una vez y vuelve a pedirme que mire; yo me encargo de activar la cámara."
                    )
                else:
                    respuesta = (
                        "Todavía no me llega imagen de la cámara del teléfono. Intenté activarla/despertarla por USB, "
                        "pero no pude verla. Revisa que el Huawei esté conectado por USB con depuración autorizada "
                        "y que no tenga bloqueo por PIN (o desbloquéalo una vez). En cuanto llegue imagen te digo qué veo."
                    )
                if pid:
                    progreso.registrar_paso(pid, "Cámara del teléfono sin imagen todavía", "think")
            elif consulta_sin_evidencia:
                # Sin imagen autorizada no se le pide al modelo que "vea": sus
                # prompts de personalidad lo empujan a inventar el escritorio.
                respuesta = visual_grounding.respuesta_sin_captura()
                if pid:
                    progreso.registrar_paso(pid, "No authorized capture; answering honestly", "think")
            else:
                # Si el prompt se acerca al contexto del modelo, se comprime antes
                # de inferir: resumen de lo importante + últimos mensajes. Nunca se
                # espera al 400 que antes se disfrazaba de "modelo no activo".
                texto_para_contexto = "\n".join(
                    str(parte)
                    for parte in (prompt_img or texto, conversacion_actual, contexto_proyecto)
                    if parte
                )
                hist_para_modelo, _hubo_compresion = historial_dentro_del_contexto(
                    hist_filtrado[-6:] if _en_modo_juego_turno else hist_filtrado,
                    texto=texto_para_contexto,
                    dir_config=base_config,
                    origen_voz=bool(peticion.origen_voz),
                    imagenes=imagenes,
                )
                # Un cambio de perfil (por ejemplo, Modo Juego) puede dejar el motor
                # caído. Se reutiliza el único llama-server; nunca se levanta uno
                # nuevo si ya hay otro cargando el mismo GGUF.
                if not os.environ.get("PYTEST_CURRENT_TEST"):
                    try:
                        from app.desktop_app import asegurar_modelo_para_uso

                        if not asegurar_modelo_para_uso(esperar_segundos=60.0):
                            if pid:
                                progreso.registrar_paso(pid, "Reiniciando el modelo local...", "think")
                    except Exception:
                        logger.warning("No se pudo comprobar el modelo local antes de responder", exc_info=True)
                respuesta, pensamiento = "", ""
                if usar_agente and not es_orden_accion:
                    # Las confirmaciones se resuelven antes de entrar al agente,
                    # usando el ID ligado al mensaje anterior de este chat.
                    plan_confirmado: dict[str, Any] | None = None
                    try:
                        if pid:
                            progreso.registrar_paso(
                                pid,
                                "Agente: abriendo herramientas locales de Atenea",
                                "think",
                            )
                        if plan_confirmado is not None:
                            from core import autoreparacion as _autorep

                            res_rep = _autorep.ejecutar_plan(
                                str(plan_confirmado.get("plan_id") or ""),
                                permiso_explicito=True,
                            )
                            archivos_rep = [
                                str(a) for a in (res_rep.get("archivos_modificados") or [])
                            ]
                            datos_agente = {
                                "estado": str(res_rep.get("estado") or ""),
                                "pasos": [{
                                    "accion": "ejecutar_autorreparacion",
                                    "ok": bool(res_rep.get("ok")),
                                }],
                            }
                            if res_rep.get("ok") and any(
                                a in {
                                    "app/ui/overlay_dock.py",
                                    "app/voz/overlay_local.py",
                                }
                                for a in archivos_rep
                            ):
                                try:
                                    _forzar_cierre_overlay()
                                    voz_overlay_abrir()
                                except Exception:
                                    pass
                            respuesta = str(
                                res_rep.get("mensaje") or "Plan aplicado en Modo Seguro."
                            )
                            if archivos_rep:
                                respuesta += " El overlay se reinició con el cambio."
                        else:
                            alcance = (
                                autorizar_proyecto_temporalmente(
                                    carpeta_autorizada_temporalmente
                                )
                                if carpeta_autorizada_temporalmente is not None
                                else nullcontext()
                            )
                            with alcance:
                                from core import perfiles_qwen as _pq_ag

                                res_ag = orch.ejecutar_agente(
                                    texto,
                                    # El agente también recibe el historial ya
                                    # comprimido: antes usaba hist_filtrado sin
                                    # recortar y podía rebasar el contexto.
                                    historial=hist_para_modelo,
                                    imagenes=imagenes,
                                    archivos=[
                                        str(f.get("nombre", ""))
                                        for f in peticion.archivos_info
                                        if isinstance(f, dict) and f.get("nombre")
                                    ],
                                    max_pasos=(
                                        20
                                        if _pq_ag.es_razonamiento_maximo()
                                        else (4 if _pq_ag.es_modo_juego() else 10)
                                    ),
                                    origen_voz=bool(peticion.origen_voz),
                                    seguimiento_agente=seguimiento_agente,
                                    en_progreso=lambda etapa, estado, detalle: progreso.registrar_paso(
                                        pid, etapa, estado, detalle
                                    ),
                                )
                            datos_agente = res_ag
                            for paso_ag in (res_ag.get("pasos") or []):
                                if pid and isinstance(paso_ag, dict):
                                    progreso.registrar_paso(
                                        pid,
                                        f"Agente: {paso_ag.get('accion', 'paso')}",
                                        "think",
                                    )
                            if res_ag.get("estado") == "pendiente_confirmacion":
                                prop_ag = res_ag.get("propuesta")
                                nombre_ag = getattr(prop_ag, "accion", "") or "esa acción"
                                params_ag = dict(getattr(prop_ag, "parametros", {}) or {})
                                nivel_ag = res_ag.get("nivel")
                                if nivel_ag is None and nombre_ag:
                                    try:
                                        from core import schemas as _schemas_ag

                                        nivel_ag = _schemas_ag.nivel_de(nombre_ag)
                                    except KeyError:
                                        nivel_ag = Nivel.N0
                                pendiente_id = uuid.uuid4().hex
                                error_revision = ""
                                resumen_propuesta = ""
                                cwd_propuesta = ""
                                detalle_propuesta = ""
                                if nombre_ag == "aplicar_cambios_proyecto":
                                    cambios_ag = [
                                        dict(c)
                                        for c in (params_ag.get("cambios") or [])
                                        if isinstance(c, dict)
                                    ]
                                    rutas_ag = [
                                        str(c.get("ruta_relativa") or "")
                                        for c in cambios_ag[:8]
                                    ]
                                    try:
                                        from core import project_workspace

                                        alcance_revision = (
                                            autorizar_proyecto_temporalmente(
                                                carpeta_autorizada_temporalmente
                                            )
                                            if carpeta_autorizada_temporalmente is not None
                                            else nullcontext()
                                        )
                                        with alcance_revision:
                                            raiz_ag = project_workspace.resolver_proyecto(
                                                orch.permisos,
                                                str(params_ag.get("carpeta") or ""),
                                                escritura=True,
                                            )
                                            diff_ag, precondiciones_ag = (
                                                project_workspace.preparar_revision(
                                                    raiz_ag, cambios_ag
                                                )
                                            )
                                        for cambio, precondicion in zip(
                                            cambios_ag, precondiciones_ag
                                        ):
                                            cambio.update(precondicion)
                                        params_ag["cambios"] = cambios_ag
                                    except (OSError, ValueError, PermissionDenied) as exc:
                                        error_revision = str(exc)
                                    if error_revision:
                                        respuesta = (
                                            "No puedo pedir permiso para ese cambio porque no "
                                            f"pude validar el diff ({error_revision}). No modifiqué nada."
                                        )
                                    else:
                                        respuesta = (
                                            f"Propuesta de cambio en {len(cambios_ag)} archivo(s): "
                                            f"{', '.join(rutas_ag) or 'rutas indicadas'}.\n"
                                            f"Diff:\n{diff_ag}\n"
                                            "No apliqué nada. Necesito tu permiso explícito: responde "
                                            "«sí» para aplicar exactamente "
                                            "esta propuesta o «no» para cancelarla."
                                        )
                                elif nombre_ag == "ejecutar_terminal":
                                    try:
                                        (
                                            respuesta,
                                            cwd_propuesta,
                                            detalle_propuesta,
                                        ) = _formatear_propuesta_terminal(
                                            orch.permisos,
                                            params_ag,
                                            nivel_ag,
                                        )
                                        resumen_propuesta = respuesta
                                        progreso.registrar_actividad(
                                            "terminal_propuesta",
                                            "Comando propuesto; esperando permiso",
                                            recurso=cwd_propuesta,
                                            detalle=detalle_propuesta,
                                            estado="ack",
                                            pid=pid,
                                        )
                                    except (PermissionDenied, TypeError, ValueError) as exc:
                                        error_revision = str(exc)
                                        respuesta = (
                                            "No puedo pedir permiso para esa terminal porque "
                                            f"no pude validar la propuesta ({error_revision}). "
                                            "No ejecuté nada."
                                        )
                                elif nombre_ag == "instalar_software":
                                    alcance_instalacion = str(
                                        params_ag.get("alcance") or "usuario"
                                    )
                                    pasos_plan = [
                                        str(paso).strip()[:240]
                                        for paso in (res_ag.get("plan") or [])
                                        if str(paso).strip()
                                    ][:6]
                                    detalle_plan = (
                                        "\nPasos previstos:\n- "
                                        + "\n- ".join(pasos_plan)
                                        if pasos_plan
                                        else ""
                                    )
                                    detalle_alcance = (
                                        "sistema; Windows puede solicitar una confirmación UAC"
                                        if alcance_instalacion == "sistema"
                                        else "solo usuario"
                                    )
                                    componente = (
                                        " con el componente de herramientas C++"
                                        if params_ag.get("componente") == "vc_tools"
                                        else ""
                                    )
                                    respuesta = (
                                        "Plan de instalación: instalar el ID exacto "
                                        f"`{params_ag.get('id_winget', '')}` desde winget, "
                                        f"en alcance {detalle_alcance}{componente}. "
                                        f"{detalle_plan}\n"
                                        "No instalé nada todavía. Responde «sí» para "
                                        "autorizarlo o «no» para cancelarlo."
                                    )
                                elif nombre_ag == "instalar_paquete":
                                    respuesta = (
                                        "Plan de instalación: instalar el paquete "
                                        f"`{params_ag.get('paquete', '')}` con "
                                        f"`{params_ag.get('gestor', 'pip')}`. "
                                        "No instalé nada todavía. Responde «sí» para "
                                        "autorizarlo o «no» para cancelarlo."
                                    )
                                else:
                                    respuesta = (
                                        "Tengo una propuesta que necesita tu permiso explícito "
                                        f"({nombre_ag}). No ejecuté nada todavía: responde «sí» "
                                        "para autorizarla o «no» para cancelarla."
                                    )
                                if not error_revision:
                                    pendientes[pendiente_id] = {
                                        "datos": {
                                            "accion": nombre_ag,
                                            "parametros": params_ag,
                                        },
                                        "nivel": int(nivel_ag or 0),
                                        "requeridas": max(
                                            1,
                                            orch.confirmaciones_requeridas(
                                                nombre_ag, nivel_ag, origen_voz=peticion.origen_voz
                                            ),
                                        ),
                                        "recibidas": 0,
                                        "origen": "agente",
                                        "chat_id": chat_id,
                                        "creado": time.time(),
                                        "carpeta_autorizada_temporalmente": (
                                            str(carpeta_autorizada_temporalmente)
                                            if carpeta_autorizada_temporalmente is not None
                                            else ""
                                        ),
                                        "peticion_original": (
                                            peticion.model_copy(deep=True)
                                            if (
                                                carpeta_autorizada_temporalmente is not None
                                                and nombre_ag
                                                in {"instalar_software", "instalar_paquete"}
                                            )
                                            else None
                                        ),
                                    }
                                    if resumen_propuesta:
                                        pendientes[pendiente_id].update({
                                            "resumen_propuesta": resumen_propuesta,
                                            "cwd_propuesta": cwd_propuesta,
                                            "detalle_propuesta": detalle_propuesta,
                                        })
                                    confirmacion_agente = {
                                        "id": pendiente_id,
                                        "accion": nombre_ag,
                                        "nivel": int(nivel_ag or 0),
                                        "confirmaciones_requeridas": int(
                                            pendientes[pendiente_id]["requeridas"]
                                        ),
                                    }
                            elif res_ag.get("estado") == "pendiente_permiso_reparacion":
                                informe = str(
                                    res_ag.get("informe") or res_ag.get("respuesta") or ""
                                ).strip()
                                plan_id = str(res_ag.get("plan_id") or "").strip()
                                archivos_plan: list[str] = []
                                if plan_id:
                                    try:
                                        from core import autoreparacion as _autorep

                                        plan_obj = _autorep.cargar_plan(plan_id)
                                        if plan_obj is not None:
                                            archivos_plan = [
                                                c.ruta_relativa for c in plan_obj.cambios
                                            ]
                                    except Exception:
                                        pass
                                reparacion_pendiente = {
                                    "plan_id": plan_id,
                                    "estado": "pendiente_permiso",
                                    "informe": informe,
                                    "archivos": archivos_plan,
                                    "chat_id": chat_id,
                                    "creado": time.time(),
                                }
                                respuesta = informe or (
                                    "Preparé un plan en Modo Seguro. Necesito tu permiso "
                                    "para aplicarlo; todavía no modifiqué nada."
                                )
                            else:
                                respuesta = str(res_ag.get("respuesta") or "").strip()
                            pensamiento = str(res_ag.get("razonamiento") or "")
                            if not respuesta:
                                respuesta = (
                                    "Revisé el código con mis herramientas, pero no pude "
                                    "completar el cambio. No afirmo que esté aplicado."
                                )
                    except Exception:
                        logger.warning("Fallo el bucle agente en /chat", exc_info=True)
                        respuesta = (
                            "No pude completar la revisión con mis herramientas. "
                            "No hice ningún cambio."
                        )
                from core import perfiles_qwen as _pq_chat
                from core import prompt_rapido
                en_modo_juego_chat = False
                try:
                    en_modo_juego_chat = bool(_pq_chat.es_modo_juego())
                except Exception:
                    en_modo_juego_chat = False
                es_charla = bool(
                    (prompt_rapido.es_charla_rapida(texto) or en_modo_juego_chat)
                    and not imagenes
                    and not contexto_pantallas
                    and not contexto_proyecto
                    and not peticion.es_chat_seguidores
                )
                # Válido para toda la conversación (preguntas, explicaciones,
                # investigación, stream), no solo para frases sociales.
                usar_compacta = (
                    not respuesta
                    and not correccion_visual
                    and not seguimiento_visual
                )
                if usar_compacta:
                    if pid:
                        progreso.registrar_paso(pid, "Compact conversational reply", "think")
                    if es_charla:
                        compacta = orch.responder_charla_rapida(
                            prompt_img,
                            historial=hist_para_modelo,
                            origen_voz=peticion.origen_voz,
                            conversacion_actual=conversacion_actual,
                        )
                    else:
                        compacta = orch.responder_conversacion_compacta(
                            prompt_img,
                            imagenes=imagenes,
                            contexto_proyecto=contexto_proyecto,
                            historial=hist_para_modelo,
                            origen_voz=peticion.origen_voz,
                            conversacion_actual=conversacion_actual,
                            pregunta_usuario=texto,
                            es_seguidores=bool(peticion.es_chat_seguidores),
                        )
                    if compacta is not None:
                        respuesta, pensamiento = compacta
                if pid and progreso.cancelado(pid):
                    return {"ok": False, "cancelado": True, "mensaje": "Generación cancelada."}
                if not respuesta:
                    respuesta, pensamiento = orch.responder_conversacion_detalle(
                        prompt_img,
                        imagenes=imagenes,
                        contexto_proyecto=contexto_proyecto,
                        historial=hist_para_modelo,
                        origen_voz=peticion.origen_voz,
                        conversacion_actual=conversacion_actual,
                        pregunta_usuario=texto,
                    )
                if pid and progreso.cancelado(pid):
                    return {"ok": False, "cancelado": True, "mensaje": "Generación cancelada."}
                # Red de seguridad: si aun así el motor rechazó el contexto, se
                # reintenta una sola vez con el historial reducido al resumen.
                if (
                    str(respuesta or "").startswith("No pude responder con el modelo local.")
                    and not os.environ.get("PYTEST_CURRENT_TEST")
                    and not (pid and progreso.cancelado(pid))
                ):
                    try:
                        hist_reducido, _ = historial_dentro_del_contexto(
                            hist_filtrado,
                            texto=texto_para_contexto,
                            dir_config=base_config,
                            origen_voz=bool(peticion.origen_voz),
                            agresivo=True,
                            imagenes=imagenes,
                        )
                        if hist_reducido != hist_para_modelo:
                            logger.warning(
                                "Contexto rechazado; se reintenta con el historial resumido"
                            )
                            respuesta, pensamiento = orch.responder_conversacion_detalle(
                                prompt_img,
                                imagenes=imagenes,
                                contexto_proyecto=contexto_proyecto,
                                historial=hist_reducido,
                                origen_voz=peticion.origen_voz,
                                conversacion_actual=conversacion_actual,
                                pregunta_usuario=texto,
                            )
                    except Exception:
                        logger.warning("No se pudo reintentar con resumen", exc_info=True)
                # Métricas del propio llamado (ContextVar): tok/s reales del modelo.
                _met_llm = orch.metricas_llm_actuales()
                _tps = _met_llm.get("tokens_por_segundo")
                tokens_por_segundo = (
                    round(float(_tps), 1)
                    if isinstance(_tps, (int, float)) and not isinstance(_tps, bool) and float(_tps) > 0
                    else None
                )
            # Red de seguridad GENERAL contra el falso éxito: Atenea nunca debe
            # decir que editó, borró o aplicó algo sin una herramienta de
            # escritura real en este turno. Vale para su app, para un proyecto
            # del usuario y para cualquier componente (no solo el overlay).
            actividades_observadas = [
                paso
                for paso in progreso.obtener_pasos(pid)
                if paso.get("tipo") == "actividad"
                and paso.get("estado") in {"listo", "en_curso"}
            ]
            categorias_escritura = {
                "archivo_creado",
                "archivo_editado",
                "archivo_revertido",
                "autorreparacion",
            }
            categoria_afirmada = intencion_agente.categoria_trabajo_afirmado(
                respuesta
            )
            categorias_por_afirmacion = {
                "escritura": categorias_escritura,
                "terminal": {"terminal", "pruebas"},
                "busqueda": {"busqueda_codigo", "directorio_listado"},
                "lectura": {"archivo_leido", "archivos_leidos"},
                "herramienta": {
                    str(paso.get("categoria") or "")
                    for paso in actividades_observadas
                },
            }
            afirma_trabajo_sin_evidencia = (
                bool(categoria_afirmada)
                and not any(
                    paso.get("categoria")
                    in categorias_por_afirmacion.get(categoria_afirmada, set())
                    for paso in actividades_observadas
                )
            )
            if afirma_trabajo_sin_evidencia:
                logger.warning(
                    "Se bloqueó una respuesta que afirmaba trabajo sin actividad "
                    "verificable: %s",
                    str(respuesta)[:180],
                )
                respuesta = (
                    "No inicié esa acción: en este turno no hay actividad de herramientas "
                    "que la demuestre. No voy a decir que empecé o que terminé algo sin "
                    "haberlo ejecutado. Puedo retomarlo ahora con las herramientas y "
                    "permisos correspondientes."
                )
                if pid:
                    progreso.registrar_paso(
                        pid, "Bloqueado: cambio afirmado sin escritura real", "think"
                    )
            # Capturar [emocion: ...] y [orbe: ...] ANTES de sanitizar: si se
            # limpia primero, el detector solo ve serena y ella no puede
            # decidir su propio color.
            _marca_orbe = aplicar_marca_orbe_respuesta(respuesta)
            emo_resp, dur_resp = emocion_y_duracion_respuesta(respuesta, aplicar_marca=False)
            _registrar_directivas_avatar(respuesta, emo_resp)
            if not getattr(peticion, "es_chat_seguidores", False):
                _ejecutar_acciones_libres_respuesta(str(peticion.texto_usuario or texto), respuesta)
            from skills.apps import sanitizar_texto_salida
            respuesta_para_tts = sanitizar_texto_salida(respuesta, conservar_eventos_voz=True)
            respuesta = sanitizar_texto_salida(respuesta)
            # Red de seguridad: ninguna respuesta puede afirmar estado visual
            # cuando este turno no trajo evidencia autorizada.
            if consulta_sin_evidencia and visual_grounding.es_afirmacion_visual(respuesta):
                respuesta = visual_grounding.respuesta_sin_captura()
                respuesta_para_tts = respuesta
            if _marca_orbe and _marca_orbe.get("segundos"):
                respuesta = asegurar_duracion_dicha(respuesta, int(_marca_orbe["segundos"]))
            respuesta, cambios_temporales = _validar_temporal(
                respuesta, conversacion_actual, texto
            )
            respuesta, perfil_voz = _preparar_respuesta_voz(
                str(peticion.texto_usuario or texto), respuesta, peticion.origen_voz
            )
            if pid and progreso.cancelado(pid):
                return {"ok": False, "cancelado": True, "mensaje": "Generación cancelada."}
            orch.auditar(accion="conversacion", parametros={"chars": len(texto), "imagenes": len(imagenes), "chat_id": chat_id}, nivel=0, decision="aceptada", resultado=respuesta)
            orch.registrar_texto(texto or "[imagen]", "conversacion", "aceptada", 0)
            pasos_hist = progreso.obtener_pasos(pid)
            meta_respuesta: dict[str, Any] = {"imagenes": len(imagenes), "pasos": pasos_hist}
            if datos_agente is not None:
                meta_respuesta["agente"] = {
                    "estado": str(datos_agente.get("estado") or ""),
                    "pasos": [
                        str(p.get("accion", ""))
                        for p in (datos_agente.get("pasos") or [])
                        if isinstance(p, dict)
                    ],
                }
            if reparacion_pendiente is not None:
                meta_respuesta["reparacion"] = reparacion_pendiente
            if confirmacion_agente is not None:
                meta_respuesta["confirmacion_pendiente"] = confirmacion_agente
            if tokens_por_segundo is not None:
                meta_respuesta["tokens_por_segundo"] = tokens_por_segundo
            m_a = chats.agregar_mensaje(chat_id, "assistant", respuesta, pensamiento=pensamiento, meta=meta_respuesta)
            msg_a_id = str(m_a.get("id") or "") if isinstance(m_a, dict) else ""
            try:
                # Solo hechos explicitos del usuario, nunca el historial completo.
                from memory.grounding import resumir_turno

                resumir_turno(texto)
            except Exception:  # nosec B110 - el resumen nunca tumba el chat
                pass
            try:
                orch._ultimo_mensaje_overlay = str(respuesta or "")[:300]
            except Exception:
                pass
            r = {"ok": True, "decision": "aceptada", "mensaje": respuesta, "accion": "conversacion", "nivel": 0, "datos": None, "chat_id": chat_id, "proyecto": proyecto, "pasos": pasos_hist, "mensaje_id": msg_a_id, "user_mensaje_id": msg_u_id, "perfil_qwen": perfil_voz}
            r["emocion"] = emo_resp
            r["duracion_emocion"] = dur_resp
            try:
                if emo_resp and emo_resp != "serena":
                    estado_orbe.fijar(emo_resp, int(dur_resp or 25))
            except Exception:
                pass
            if cambios_temporales:
                r["grounding_cambios"] = list(cambios_temporales)
            if pensamiento:
                r["pensamiento"] = pensamiento
            if tokens_por_segundo is not None:
                r["tokens_por_segundo"] = tokens_por_segundo
            if datos_agente is not None:
                r["agente"] = meta_respuesta["agente"]
            if reparacion_pendiente is not None:
                r["reparacion"] = reparacion_pendiente
            if confirmacion_agente is not None:
                r["ok"] = False
                r["decision"] = "pendiente_confirmacion"
                r.update(confirmacion_agente)
            try:
                from core import perfiles_qwen
                r["perfil"] = perfiles_qwen.nombre_activo()
                r["perfil_nombre"] = perfiles_qwen.nombre_visible()
                r["en_juego"] = bool(perfiles_qwen.estado().get("en_juego", False))
            except Exception:
                pass
            voz = config_panel.leer_voz(base_config)
            if (
                _debe_hablar_chat(voz, bool(peticion.origen_voz))
                and respuesta
                and not getattr(peticion, "sin_tts", False)
            ):
                try:
                    fuente_tts = respuesta_para_tts or respuesta
                    texto_hablar = _texto_para_hablar(fuente_tts, peticion.origen_voz)
                    debe_reproducir_local = _chat_tts_local(voz, bool(peticion.origen_voz))
                    if pid and texto_hablar:
                        # Streaming por oraci�n: la primera se sintetiza y suena/entrega
                        # de inmediato (sin esperar a que termine toda la respuesta).
                        # origen_voz (overlay/llamada): reproduce local en servidor.
                        # chat UI: emite audio por progreso para reproducci�n incremental.
                        stream_tomo = False
                        if peticion.origen_voz:
                            try:
                                from app.voz import tts_stream as _tts_stream

                                if _tts_stream.activo(pid):
                                    _tts_stream.cerrar(pid, texto_final=texto_hablar)
                                    stream_tomo = True
                            except Exception:
                                stream_tomo = False
                        if not stream_tomo:
                            _respuesta_en_segundo_plano(
                                pid,
                                texto_hablar,
                                reproducir_local=debe_reproducir_local,
                                emocion=emo_resp,
                            )
                    else:
                        b64, fmt = _sintetizar(
                            texto_hablar,
                            reproducir_local=debe_reproducir_local,
                            emocion=emo_resp,
                        )
                        if b64 and not debe_reproducir_local:
                            audio_ui = _audio_para_ui(b64)
                            r["audio_b64"] = audio_ui
                            r["formato"] = fmt
                except Exception as exc:
                    _log_audio(
                        f"chat_conversacion: error={type(exc).__name__}:{str(exc)[:120]}"
                    )
            return r

        if historial:
            try:
                from skills.research_and_open import establecer_historial as est_ro
                est_ro(historial)
            except Exception:
                pass
            try:
                from skills.web_research import establecer_historial as est_wr
                est_wr(historial)
            except Exception:
                pass

        texto_modelo = f"[Mensaje actual]\n{texto}"
        if contexto_proyecto:
            texto_modelo += f"\n\n[Contexto del proyecto]\n{contexto_proyecto}"
        try:
            with progreso.Etapa(f"Analyzed prompt and intent ({len(texto)} chars)"):
                if p_cand is not None:
                    propuesta = p_cand
                    if propuesta.accion == "generar_modelo_3d" and peticion.imagenes and not propuesta.parametros.get("imagen"):
                        propuesta.parametros["imagen"] = peticion.imagenes[0]
                    if nivel_cand is not None:
                        nivel = nivel_cand
                    else:
                        # Permisos no expone nivel_accion: la fuente unica de
                        # verdad es core.schemas (antes daba AttributeError).
                        from core.schemas import nivel_de as _nivel_de

                        nivel = _nivel_de(propuesta.accion)
                else:
                    propuesta, _, nivel = orch.preparar_texto(
                        texto_modelo, contexto=ctx_clasificador
                    )
        except (AccionInexistente, ParametrosInvalidos) as exc:
            chats.agregar_mensaje(chat_id, "assistant", str(exc), meta={"error": True})
            return {"ok": False, "decision": "rechazada", "mensaje": str(exc), "chat_id": chat_id, "proyecto": proyecto}
        datos = {"accion": propuesta.accion, "parametros": propuesta.parametros}
        requeridas = orch.confirmaciones_requeridas(
            propuesta.accion, nivel, origen_voz=peticion.origen_voz
        )
        if requeridas:
            pendiente_id = uuid.uuid4().hex
            pendientes[pendiente_id] = {
                "datos": datos,
                "nivel": int(nivel),
                "requeridas": requeridas,
                "recibidas": 0,
                "origen": "chat",
                "chat_id": chat_id,
                "creado": time.time(),
            }
            orch.auditar(
                accion=propuesta.accion,
                parametros=propuesta.parametros or None,
                nivel=int(nivel),
                decision="pendiente_confirmacion",
                resultado="esperando confirmacion del panel",
            )
            orch.registrar_texto(
                peticion.texto, propuesta.accion, "pendiente_confirmacion", int(nivel)
            )
            if propuesta.accion == "abrir_aplicacion":
                nombre_app = str((propuesta.parametros or {}).get("app", "la aplicación")).capitalize()
                msg_conf = f"Voy a abrir {nombre_app}. ¿Confirmas?"
            elif propuesta.accion == "spotify_reproducir":
                c = str((propuesta.parametros or {}).get("cancion", "") or (propuesta.parametros or {}).get("playlist", ""))
                msg_conf = f"Voy a reproducir {c} en Spotify. ¿Confirmas?" if c else "Voy a reproducir música en Spotify. ¿Confirmas?"
            elif propuesta.accion == "gmail_enviar":
                msg_conf = _preview_gmail_enviar(propuesta.parametros or {})
            elif propuesta.accion in {"investigar_y_abrir", "research_and_open"}:
                q = str((propuesta.parametros or {}).get("query", "el tema"))
                msg_conf = f"Voy a investigar {q} y abrir las pestañas en el navegador. ¿Confirmas?"
            elif propuesta.accion in {"guardar_nota", "save_note"}:
                tit = str((propuesta.parametros or {}).get("titulo", "la nota"))
                msg_conf = f"Voy a guardar la nota '{tit}'. ¿Confirmas?"
            elif propuesta.accion == "crear_documento":
                p_doc = propuesta.parametros or {}
                docs = p_doc.get("documentos")
                if docs and isinstance(docs, list):
                    msg_conf = f"Voy a crear los {len(docs)} documentos solicitados en disco. ¿Confirmas?"
                else:
                    tit = str(p_doc.get("titulo", "documento"))
                    tipo = str(p_doc.get("tipo", "word")).upper()
                    msg_conf = f"Voy a crear el documento '{tit}' en formato {tipo}. ¿Confirmas?"
            elif propuesta.accion == "eliminar_archivo":
                msg_conf = f"Voy a eliminar el archivo permanentemente. ¿Confirmas? (nivel {nivel.name})"
            elif propuesta.accion == "ejecutar_terminal":
                msg_conf, cwd_propuesta, detalle_propuesta = (
                    _formatear_propuesta_terminal(
                        orch.permisos,
                        dict(propuesta.parametros or {}),
                        nivel,
                    )
                )
                pendientes[pendiente_id].update({
                    "resumen_propuesta": msg_conf,
                    "cwd_propuesta": cwd_propuesta,
                    "detalle_propuesta": detalle_propuesta,
                })
                progreso.registrar_actividad(
                    "terminal_propuesta",
                    "Comando propuesto; esperando permiso",
                    recurso=cwd_propuesta,
                    detalle=detalle_propuesta,
                    estado="ack",
                    pid=pid,
                )
            elif propuesta.accion == "instalar_paquete":
                paq = propuesta.parametros or {}
                msg_conf = (
                    f"Voy a instalar {paq.get('paquete', 'el paquete')} "
                    f"con {paq.get('gestor', 'pip')}. ¿Confirmas? (nivel {nivel.name})"
                )
            elif propuesta.accion == "instalar_skill":
                datos_skill = propuesta.parametros or {}
                repositorio = (
                    datos_skill.get("url")
                    or datos_skill.get("repo")
                    or datos_skill.get("repositorio")
                    or "el repositorio indicado"
                )
                msg_conf = (
                    f"Voy a instalar la skill desde {repositorio}. Copiaré sus archivos, "
                    "pero no ejecutaré su código ni instalaré dependencias; esas acciones "
                    f"requieren confirmación aparte. ¿Confirmas? (nivel {nivel.name})"
                )
            elif propuesta.accion == "ejecutar_skill":
                datos_skill = propuesta.parametros or {}
                nombre_skill = (
                    datos_skill.get("nombre")
                    or datos_skill.get("skill")
                    or "la skill indicada"
                )
                msg_conf = (
                    f"Voy a ejecutar código de {nombre_skill} con los permisos de Atenea. "
                    f"¿Confirmas? (nivel {nivel.name})"
                )
            elif propuesta.accion == "aplicar_cambios_proyecto":
                datos_proyecto = propuesta.parametros or {}
                cambios = datos_proyecto.get("cambios") or []
                rutas = [
                    str(c.get("ruta_relativa") or "")
                    for c in cambios[:8]
                    if isinstance(c, dict)
                ]
                listado = ", ".join(rutas) or "los archivos indicados"
                try:
                    from core import project_workspace

                    raiz_proyecto = project_workspace.resolver_proyecto(
                        orch.permisos,
                        str(datos_proyecto.get("carpeta") or ""),
                        escritura=True,
                    )
                    cambios_revision = [
                        dict(c) for c in cambios if isinstance(c, dict)
                    ]
                    preview, precondiciones = project_workspace.preparar_revision(
                        raiz_proyecto, cambios_revision
                    )
                    for cambio, precondicion in zip(cambios_revision, precondiciones):
                        cambio.update(precondicion)
                    datos_proyecto["cambios"] = cambios_revision
                    datos["parametros"] = datos_proyecto
                except (OSError, ValueError, PermissionDenied) as exc:
                    pendientes.pop(pendiente_id, None)
                    msg_error_preview = f"No pude validar el diff; no modifiqué nada: {exc}"
                    try:
                        chats.agregar_mensaje(
                            chat_id,
                            "assistant",
                            msg_error_preview,
                            meta={"accion": propuesta.accion, "decision": "rechazada"},
                        )
                    except (OSError, ValueError):
                        logger.exception("No se pudo guardar el rechazo del diff")
                    orch.auditar(
                        accion=propuesta.accion,
                        parametros=propuesta.parametros or None,
                        nivel=int(nivel),
                        decision="rechazada",
                        resultado=msg_error_preview,
                    )
                    return {
                        "ok": False,
                        "decision": "rechazada",
                        "mensaje": msg_error_preview,
                        "accion": propuesta.accion,
                        "nivel": int(nivel),
                        "chat_id": chat_id,
                        "user_mensaje_id": msg_u_id,
                    }
                msg_conf = (
                    f"Voy a modificar {len(cambios)} archivo(s) del proyecto: {listado}. "
                    "Guardaré respaldos fuera del repositorio para poder revertir. "
                    f"Diff propuesto:\n{preview}\n¿Confirmas? (nivel {nivel.name})"
                )
            elif propuesta.accion == "ejecutar_pruebas_proyecto":
                datos_prueba = propuesta.parametros or {}
                runner = str(datos_prueba.get("runner") or "runner detectado")
                msg_conf = (
                    f"Voy a ejecutar {runner} dentro del proyecto autorizado. Esto ejecuta "
                    "código de pruebas con los permisos de tu usuario y tiene límite de tiempo. "
                    f"¿Confirmas? (nivel {nivel.name})"
                )
            elif propuesta.accion == "revertir_cambios_proyecto":
                msg_conf = (
                    "Voy a restaurar los respaldos de la transacción indicada. No sobrescribiré "
                    f"archivos modificados después. ¿Confirmas? (nivel {nivel.name})"
                )
            elif propuesta.accion == "guardar_aprendizaje_programacion":
                tema = str((propuesta.parametros or {}).get("tema") or "el tema técnico")
                msg_conf = (
                    f"Voy a guardar un borrador de aprendizaje sobre {tema} con sus fuentes. "
                    "No instalaré ni ejecutaré código. ¿Confirmas?"
                )
            elif propuesta.accion == "verificar_aprendizaje_programacion":
                msg_conf = (
                    "Voy a marcar el aprendizaje como reutilizable porque se registró una "
                    f"prueba exitosa en el proyecto vinculado. ¿Confirmas? (nivel {nivel.name})"
                )
            elif propuesta.accion == "configurar_confirmacion":
                modo = str((propuesta.parametros or {}).get("modo", ""))
                aviso = (
                    " (quitará confirmaciones por un tiempo limitado; permisos y auditoría siguen)"
                    if modo == "desarrollador"
                    else ""
                )
                msg_conf = (
                    f"Voy a cambiar el modo de confirmación a '{modo}'{aviso}. "
                    f"¿Confirmas? (nivel {nivel.name})"
                )
            else:
                msg_conf = f"Voy a {propuesta.accion.replace('_', ' ')}. ¿Confirmas? (nivel {nivel.name})"
            # Atenea acaba de hablar esta confirmación: guárdala también en el
            # chat nativo. Antes solo se devolvía en `mensaje` y se reproducía
            # por voz, así que el usuario oía la pregunta pero no la veía.
            try:
                m_conf = chats.agregar_mensaje(
                    chat_id,
                    "assistant",
                    msg_conf,
                    meta={
                        "accion": propuesta.accion,
                        "decision": "pendiente_confirmacion",
                        "nivel": int(nivel),
                        "pasos": progreso.obtener_pasos(pid),
                        "confirmacion_pendiente": {
                            "id": pendiente_id,
                            "accion": propuesta.accion,
                        },
                    },
                )
                msg_conf_id = str(m_conf.get("id") or "") if isinstance(m_conf, dict) else ""
            except Exception:
                msg_conf_id = ""
            try:
                orch._ultimo_mensaje_overlay = msg_conf[:300]
            except Exception:
                pass
            return {
                "ok": False,
                "decision": "pendiente_confirmacion",
                "id": pendiente_id,
                "accion": propuesta.accion,
                "nivel": int(nivel),
                "mensaje": msg_conf,
                "confirmaciones_requeridas": requeridas,
                "confirmaciones_recibidas": 0,
                "chat_id": chat_id,
                "mensaje_id": msg_conf_id,
            }
        # Solo hablar acuse previo ("un momento...") en acciones lentas; en comandos
        # rápidos (abrir_aplicacion, spotify, volumen, OBS, etc.) hablaría dos veces
        # ("Abriendo Spotify" + "Abrí Spotify").
        _ACCIONES_LENTAS_ACK = {
            "analizar_video",
            "investigar_y_abrir",
            "buscar_web",
            "generar_modelo_3d",
            "instalar_skill",
            "escanear_seguridad",
            "convertir_documento",
            "crear_documento",
        }
        acuse = acuse_para(propuesta.accion, propuesta.parametros)
        voz_ack_acc = config_panel.leer_voz(base_config)
        debe_reproducir_local = _chat_tts_local(voz_ack_acc, bool(peticion.origen_voz))
        if acuse and pid:
            progreso.emitir("ack", acuse)
            try:
                orch._ultimo_mensaje_overlay = acuse
            except Exception:
                pass
            if propuesta.accion in _ACCIONES_LENTAS_ACK and _debe_hablar_chat(voz_ack_acc, bool(peticion.origen_voz)):
                _acuse_en_segundo_plano(pid, acuse, reproducir_local=debe_reproducir_local)
        _params = propuesta.parametros or {}
        _nombres_etapa = {
            "obs_cambiar_escena": f"Ran obs_cambiar_escena --scene=\"{_params.get('escena', '')}\"",
            "obs_control": f"Ran obs_control --action=\"{_params.get('accion', '')}\"",
            "leer_chat_stream": f"Reading stream chat (channel='{_params.get('canal', 'israel_stream')}')",
            "spotify_reproducir": f"Ran spotify_reproducir ({', '.join(f'{k}={v}' for k, v in _params.items()) or 'play'})",
            "abrir_aplicacion": f"Ran start process {_params.get('app', 'app')}",
            "control_multimedia": (
                f"Ran media_control ({_params.get('accion', '')}"
                + (f" -> {_params.get('app')}" if _params.get("app") else "")
                + ")"
            ),
            "control_orbe": (
                f"Ran orb_color ({_params.get('emocion', '')} for {_params.get('duracion', 0)}s)"
            ),
            "captura_pantalla": f"Ran screen_capture -> {_params.get('guardar_en', 'desktop')}",
            "grabar_pantalla": f"Ran screen_record ({_params.get('accion', '')})",
            "consultar_recursos": f"Ran check system resources ({_params.get('recurso', 'all')})",
            "consultar_hora": "Ran get system time",
            "leer_archivo": f"Reading {os.path.basename(str(_params.get('ruta', 'archivo')))}",
            "editar_archivo": f"Editing {os.path.basename(str(_params.get('ruta', 'archivo')))}",
            "sobrescribir_archivo": f"Editing {os.path.basename(str(_params.get('ruta', 'archivo')))}",
            "listar_archivos": f"Ran list files in {os.path.basename(str(_params.get('carpeta', 'workspace')))}",
            "buscar_internet": f"Searching web '{_params.get('consulta', '')}'",
            "investigar_y_abrir": f"Researching & opening browser tabs ({_params.get('query', '')})",
            "research_and_open": f"Researching & opening browser tabs ({_params.get('query', '')})",
            "guardar_nota": f"Saving note '{_params.get('titulo', '')}'",
            "save_note": f"Saving note '{_params.get('titulo', '')}'",
            "abrir_pestanas": f"Opening {len(_params.get('urls', []))} browser tabs",
            "open_tabs": f"Opening {len(_params.get('urls', []))} browser tabs",
            "crear_documento": f"Creating document {_params.get('titulo', 'documento')}",
            "ejecutar_terminal": f"Ran terminal: {str(_params.get('comando', ''))[:300]}",
            "instalar_paquete": (
                f"Installing {_params.get('paquete', 'paquete')} "
                f"with {_params.get('gestor', 'pip')}"
            ),
            "configurar_confirmacion": (
                f"Changing confirmation mode to {_params.get('modo', '')}"
            ),
            "conversacion": "Thinking conversational response",
            "desconocido": "Thinking conversational response",
        }
        with progreso.Etapa(_nombres_etapa.get(propuesta.accion, f"Ran {propuesta.accion}")) as _et:
            resultado = orch.ejecutar_propuesta(
                propuesta,
                historial=historial,
                origen_voz=peticion.origen_voz,
                es_chat_seguidores=peticion.es_chat_seguidores,
            )
            _pen_et = getattr(resultado, "pensamiento", "")
            if isinstance(_pen_et, str) and _pen_et.strip():
                _et.detalle = _pen_et.strip()[:1500]
        if resultado is None:
            d = {
                "ok": False,
                "decision": "error",
                "mensaje": "No se obtuvo resultado de la ejecuciA3n.",
                "accion": propuesta.accion,
                "nivel": int(nivel),
            }
            orch.registrar_texto(peticion.texto, propuesta.accion, "error", int(nivel))
        else:
            orch.registrar_texto(
                peticion.texto, propuesta.accion, resultado.decision, resultado.nivel
            )
            d = resultado.to_dict()
        # La etiqueta de expresividad y la marca de color se capturan antes
        # de limpiar el texto (si no, Atenea pierde el control de su orbe).
        _marca_msg = aplicar_marca_orbe_respuesta(str(d.get("mensaje") or ""))
        emo_msg, dur_msg = emocion_y_duracion_respuesta(
            str(d.get("mensaje") or ""), aplicar_marca=False
        )
        _registrar_directivas_avatar(str(d.get("mensaje") or ""), emo_msg)
        from skills.apps import sanitizar_texto_salida
        msg = sanitizar_texto_salida(str(d.get("mensaje") or ""))
        if not msg:
            msg = "Operación completada exitosamente."
        if _marca_msg and _marca_msg.get("segundos"):
            msg = asegurar_duracion_dicha(msg, int(_marca_msg["segundos"]))
        msg, cambios_msg = _validar_temporal(msg, conversacion_actual, texto)
        d["mensaje"] = msg
        if cambios_msg:
            d["grounding_cambios"] = list(cambios_msg)
        d["emocion"] = emo_msg
        d["duracion_emocion"] = dur_msg
        if emo_msg and emo_msg != "serena":
            try:
                from core import estado_orbe as _eo_act
                _eo_act.fijar(emo_msg, int(dur_msg or 25))
            except Exception:
                pass
        pen = str(d.get("pensamiento") or "") if isinstance(d.get("pensamiento"), str) else ""
        pasos_hist = progreso.obtener_pasos(pid)
        if pid and progreso.cancelado(pid):
            return {"ok": False, "cancelado": True, "mensaje": "Generación cancelada."}
        m_a = chats.agregar_mensaje(chat_id, "assistant", msg, pensamiento=pen, meta={"accion": d.get("accion"), "decision": d.get("decision"), "pasos": pasos_hist})
        msg_a_id = str(m_a.get("id") or "") if isinstance(m_a, dict) else ""
        try:
            orch._ultimo_mensaje_overlay = msg[:300]
        except Exception:
            pass
        d["chat_id"] = chat_id
        d["proyecto"] = proyecto
        d["pasos"] = pasos_hist
        d["mensaje_id"] = msg_a_id
        d["user_mensaje_id"] = msg_u_id
        voz = config_panel.leer_voz(base_config)
        debe_reproducir_local = _chat_tts_local(voz, bool(peticion.origen_voz))
        emo_msg = d.get("emocion") or detectar_emocion_texto(msg)
        sin_tts = bool(getattr(peticion, "sin_tts", False))
        if pid and msg and _debe_hablar_chat(voz, bool(peticion.origen_voz)) and not sin_tts:
            # El texto sale ya; el audio se sintetiza y reproduce oración por oración en segundo plano
            _respuesta_en_segundo_plano(
                pid,
                _texto_para_hablar(msg, peticion.origen_voz),
                reproducir_local=debe_reproducir_local,
                emocion=emo_msg,
            )
        elif _debe_hablar_chat(voz, bool(peticion.origen_voz)) and msg and not sin_tts:
            try:
                b64, fmt = _sintetizar(
                    _texto_para_hablar(msg, peticion.origen_voz),
                    reproducir_local=debe_reproducir_local,
                    emocion=emo_msg,
                )
                # Si el servidor ya reprodujo el audio localmente (origen_voz), no devolver
                # audio_b64 para evitar que el overlay lo reproduzca una segunda vez.
                if b64 and not debe_reproducir_local:
                    d["audio_b64"] = _audio_para_ui(b64)
                    d["formato"] = fmt
            except Exception:
                pass
        try:
            from core import perfiles_qwen
            d["perfil"] = perfiles_qwen.nombre_activo()
            d["perfil_nombre"] = perfiles_qwen.nombre_visible()
            d["en_juego"] = bool(perfiles_qwen.estado().get("en_juego", False))
        except Exception:
            pass
        return d

    @app.get("/configuracion", dependencies=dependencia)
    def configuracion() -> dict[str, Any]:
        config = cargar_config(base_config)
        voz = config_panel.leer_voz(base_config)
        try:
            from app.voz import estado_perifericos
            voz_estado = estado_perifericos(voz)
        except Exception:
            voz_estado = {"voz": voz, "disponible": {}}
        return {
            "apps": config_panel.leer_apps(base_config),
            "lista_negra": config_panel.leer_lista_negra(base_config),
            "apps_bloqueadas": config_panel.leer_lista_negra(base_config),
            "propuestas": config_panel.propuestas_pendientes(),
            "modo_estricto": config.modo_estricto,
            "multimedia_sin_confirmacion": config.multimedia_sin_confirmacion,
            "spotify": {
                "habilitado": config.spotify_habilitado,
                "internet_habilitado": config.internet_habilitado,
                "client_id_configurado": bool(config.spotify_client_id),
                **spotify_skill.estado(config.spotify_client_id),
            },
            "gmail": gmail_skill.estado(),
            "voz": voz_estado,
            "sistema": config_panel.leer_sistema(base_config),
            "cerebro": config_panel.leer_llm(base_config),
            "perfiles_cerebro": config_panel.leer_perfiles_cerebro(base_config),
        }

    @app.post("/configuracion/apps", dependencies=dependencia)
    def configurar_apps(peticion: PeticionApp) -> dict[str, Any]:
        """Alta/baja de apps: solo la aprueba Israel desde el panel (R2/D7)."""
        if not peticion.confirmar:
            raise HTTPException(status_code=400, detail="falta la confirmacion explicita")
        apps = config_panel.leer_apps(base_config)
        bloqueadas = config_panel.leer_lista_negra(base_config)
        if peticion.quitar:
            if peticion.app not in apps and peticion.app not in bloqueadas:
                raise HTTPException(status_code=404, detail="la app no esta en la lista")
            if peticion.app in apps:
                apps.pop(peticion.app, None)
            if peticion.app in bloqueadas:
                bloqueadas.pop(peticion.app, None)
            detalle = f"app {peticion.app} desbloqueada/retirada por el usuario"
        else:
            if not peticion.ejecutable:
                raise HTTPException(status_code=400, detail="falta el ejecutable")
            try:
                id_app, valor = config_panel.validar_app(peticion.app, peticion.ejecutable)
            except config_panel.ConfigInvalida as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            apps[id_app] = valor
            bloqueadas[id_app] = valor
            detalle = f"app {id_app} = {valor} agregada a la lista negra por el usuario"
        try:
            guardadas = config_panel.guardar_apps(apps, base_config)
            config_panel.guardar_lista_negra(bloqueadas, base_config)
        except (config_panel.ConfigInvalida, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        config_panel.descartar_propuesta(peticion.app)
        orch.permisos.config = cargar_config(base_config)
        orch.auditar(
            accion="_configuracion_apps",
            parametros={"app": peticion.app, "origen": "panel", "confirmada": True},
            nivel=1,
            decision="aceptada",
            resultado=detalle,
        )
        # Combinar para compatibilidad con tests que lean 'apps' y panel que lee 'lista_negra'
        res_apps = {**guardadas, **bloqueadas}
        return {"apps": res_apps, "lista_negra": bloqueadas, "apps_bloqueadas": bloqueadas}

    @app.post("/configuracion/multimedia", dependencies=dependencia)
    def configurar_multimedia(peticion: PeticionMultimedia) -> dict[str, Any]:
        if not peticion.confirmar:
            raise HTTPException(status_code=400, detail="falta la confirmacion explicita")
        try:
            config_panel.actualizar_bool(
                "multimedia", "sin_confirmacion", peticion.sin_confirmacion, base_config
            )
        except (config_panel.ConfigInvalida, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        orch.permisos.config = cargar_config(base_config)
        orch.auditar(
            accion="_configuracion_multimedia",
            parametros={"sin_confirmacion": peticion.sin_confirmacion, "origen": "panel"},
            nivel=1,
            decision="aceptada",
            resultado="opcion de multimedia actualizada por el usuario",
        )
        return {"sin_confirmacion": peticion.sin_confirmacion}

    @app.get("/voz/estado", dependencies=dependencia)
    def voz_estado() -> dict[str, Any]:
        voz = config_panel.leer_voz(base_config)
        try:
            from app.voz import estado_perifericos
            return estado_perifericos(voz)
        except Exception as exc:
            return {"voz": voz, "disponible": {}, "error": str(exc)}

    @app.post("/configuracion/voz", dependencies=dependencia)
    def configurar_voz(p: dict[str, Any]) -> dict[str, Any]:
        if not bool(p.get("confirmar")):
            raise HTTPException(status_code=400, detail="falta la confirmacion explicita")
        valores = {k: v for k, v in p.items() if k != "confirmar"}
        try:
            voz = config_panel.guardar_voz(valores, base_config)
        except (config_panel.ConfigInvalida, OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        orch.permisos.config = cargar_config(base_config)
        orch.auditar(
            accion="_configuracion_voz",
            parametros={"claves": sorted(valores.keys()), "origen": "panel", "confirmada": True},
            nivel=1,
            decision="aceptada",
            resultado="configuracion voz actualizada",
        )
        try:
            from app.voz import estado_perifericos
            estado = estado_perifericos(voz)
        except Exception:
            estado = {"voz": voz, "disponible": {}}
        return {"ok": True, **estado}

    @app.get("/configuracion/sistema", dependencies=dependencia)
    def configuracion_sistema() -> dict[str, Any]:
        return {"ok": True, "sistema": config_panel.leer_sistema(base_config)}

    @app.post("/configuracion/sistema", dependencies=dependencia)
    def configurar_sistema(p: dict[str, Any]) -> dict[str, Any]:
        if not bool(p.get("confirmar")):
            raise HTTPException(status_code=400, detail="falta la confirmacion explicita")
        valores = {k: v for k, v in p.items() if k != "confirmar"}
        sistema = config_panel.guardar_sistema(valores, base_config)
        orch.auditar(
            accion="_configuracion_sistema",
            parametros={"claves": sorted(valores.keys()), "origen": "panel", "confirmada": True},
            nivel=1,
            decision="aceptada",
            resultado="configuracion sistema actualizada",
        )
        return {"ok": True, "sistema": sistema}

    @app.get("/configuracion/cerebro", dependencies=dependencia)
    def configuracion_cerebro() -> dict[str, Any]:
        return {
            "ok": True,
            "cerebro": config_panel.leer_llm(base_config),
            "perfiles_cerebro": config_panel.leer_perfiles_cerebro(base_config),
        }

    _CLAVES_SERVIDOR_LLAMA = frozenset({
        "ruta_modelo", "cpu_moe", "n_cpu_moe", "moe_cache_mib", "ngl", "mmproj_offload",
        "kv_offload", "fit_habilitado", "fit_target", "ctx_size", "batch_size",
        "ubatch_size", "flash_attn", "cache_type_k", "cache_type_v", "threads",
        "threads_batch", "parallel", "load_mode", "thinking_habilitado",
        "reasoning_budget",
    })

    @app.post("/configuracion/cerebro", dependencies=dependencia)
    def configurar_cerebro(p: dict[str, Any]) -> dict[str, Any]:
        if not bool(p.get("confirmar")):
            raise HTTPException(status_code=400, detail="falta la confirmacion explicita")
        antes = config_panel.leer_llm(base_config)
        valores = {k: v for k, v in p.items() if k != "confirmar"}
        nuevo = config_panel.guardar_llm(valores, base_config)

        # El perfil elegido en el panel debe verse y aplicarse ya. Solo se
        # sincroniza el estado: los números los aplicó el reinicio de abajo con
        # settings.toml, sin sobrescribirlos con los defaults del motor.
        try:
            from core import perfiles_qwen

            if str(nuevo.get("perfil") or "").strip():
                perfiles_qwen.sincronizar(str(nuevo["perfil"]).strip(), motivo="panel")
            perfil_nombre = perfiles_qwen.nombre_visible()
        except Exception:  # noqa: BLE001 - el resto de la configuración sigue
            perfil_nombre = str(nuevo.get("perfil") or "")

        # Sincronizar ConfigLLM (dataclass frozen) en todos los cerebros/clientes vivos
        import dataclasses
        candidatos_cliente: list[Any] = []
        for obj in (
            getattr(orch, "cerebro", None),
            getattr(orch, "_cerebro_default", None),
            getattr(getattr(orch, "_conversador", None), "_voz", None),
        ):
            if obj is not None:
                cli = getattr(obj, "_cliente", None) or getattr(obj, "cliente", None)
                if cli is not None:
                    candidatos_cliente.append(cli)
        for cliente in candidatos_cliente:
            cfg_actual = getattr(cliente, "config", None)
            if cfg_actual is not None and dataclasses.is_dataclass(cfg_actual):
                campos_validos = {f.name for f in dataclasses.fields(cfg_actual)}
                reemplazos: dict[str, Any] = {}
                for k, v in nuevo.items():
                    if k in campos_validos:
                        reemplazos[k] = v
                if "timeout_segundos" in nuevo and "timeout" in campos_validos:
                    reemplazos["timeout"] = float(nuevo["timeout_segundos"])
                if reemplazos:
                    try:
                        cliente.config = dataclasses.replace(cfg_actual, **reemplazos)
                    except Exception:
                        pass

        cambio_hardware = any(antes.get(k) != nuevo.get(k) for k in _CLAVES_SERVIDOR_LLAMA)
        servidor_reiniciado = False
        servidor_listo = True
        if cambio_hardware and "PYTEST_CURRENT_TEST" not in os.environ:
            try:
                from app.desktop_app import reiniciar_llama_server
                servidor_reiniciado = True
                servidor_listo = bool(reiniciar_llama_server(dir_config=base_config, esperar_segundos=120.0))
            except Exception:
                servidor_listo = False

        orch.auditar(
            accion="_configuracion_cerebro",
            parametros={
                "claves": sorted(valores.keys()),
                "servidor_reiniciado": servidor_reiniciado,
                "origen": "panel",
                "confirmada": True,
            },
            nivel=1,
            decision="aceptada",
            resultado="configuracion cerebro Qwen actualizada",
        )
        return {
            "ok": True,
            "cerebro": nuevo,
            "perfiles_cerebro": config_panel.leer_perfiles_cerebro(base_config),
            "perfil": str(nuevo.get("perfil") or ""),
            "perfil_nombre": perfil_nombre,
            "servidor_reiniciado": servidor_reiniciado,
            "servidor_listo": servidor_listo,
        }

    @app.get("/voz/voces", dependencies=dependencia)
    def voz_listar_voces() -> dict[str, Any]:
        try:
            from app.voz import tts_local

            return {"ok": True, "voces": tts_local.voces()}
        except Exception as exc:
            return {"ok": False, "voces": [], "error": str(exc)}

    @app.get("/audio/dispositivos", dependencies=dependencia)
    def audio_listar_dispositivos() -> dict[str, Any]:
        try:
            from app.desktop_app import obtener_dispositivos_audio

            res = obtener_dispositivos_audio()
            cfg_voz = config_panel.leer_voz(base_config)
            res["dispositivo_entrada_actual"] = cfg_voz.get("dispositivo_entrada", "")
            res["dispositivo_salida_actual"] = cfg_voz.get("dispositivo_salida", "")
            return res
        except Exception as exc:
            return {
                "ok": False,
                "error": str(exc),
                "entradas": [],
                "salidas": [],
                "dispositivo_entrada_actual": "",
                "dispositivo_salida_actual": "",
            }

    @app.post("/voz/transcribir", dependencies=dependencia)
    def voz_transcribir(p: dict[str, Any]) -> dict[str, Any]:
        voz = config_panel.leer_voz(base_config)
        forzar = bool(p.get("forzar", False))
        if not forzar and not bool(voz.get("stt_habilitado", True)):
            return {"ok": False, "mensaje": "STT desactivado en Configuración > Voz y Audio"}
        audio_b64 = str(p.get("audio_b64") or "").strip()
        if not audio_b64:
            raise HTTPException(status_code=422, detail="audio_b64 requerido")
        try:
            from app.voz import stt_local

            datos = base64.b64decode(audio_b64)
            formato = str(p.get("formato") or "wav")
            idioma = str(p.get("idioma") or voz.get("stt_idioma") or "auto").strip().lower()
            r = stt_local.transcribir_audio(datos, formato=formato, idioma=idioma)
            ultimo_evento_voz[0] = time.time()
            return {"ok": True, **r}
        except Exception as exc:
            return {"ok": False, "mensaje": str(exc)}

    @app.post("/voz/hablar", dependencies=dependencia)
    def voz_hablar(p: dict[str, Any]) -> dict[str, Any]:
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            try:
                from core import perfiles_qwen

                if perfiles_qwen.es_razonamiento_maximo():
                    return {"ok": True, "audio_b64": "", "omitido": "razonamiento_maximo"}
            except Exception:
                pass
        voz = config_panel.leer_voz(base_config)
        texto = str(p.get("texto") or "").strip()[:2000]
        if not texto:
            raise HTTPException(status_code=422, detail="texto requerido")
        try:
            from app.voz import tts_local

            voz_nombre = str(p.get("voz") or voz.get("tts_voz") or "")
            reproducir = bool(p.get("reproducir", False))
            vel = int(p.get("velocidad", voz.get("tts_velocidad") or 0))
            r = tts_local.hablar(
                texto,
                voz_nombre=voz_nombre,
                velocidad=vel,
                reproducir_local=reproducir,
                emocion=p.get("emocion"),
            )
            b64 = str(r.get("audio_b64") or "")
            if b64:
                _discord_enviar(b64)
                r["audio_b64"] = tts_local.aplicar_volumen_wav(b64, voz)
            return {"ok": True, **r}
        except Exception as exc:
            return {"ok": False, "mensaje": str(exc)}

    @app.post("/voz/detener", dependencies=dependencia)
    def voz_detener() -> dict[str, Any]:
        try:
            from app.voz import tts_local

            tts_local.detener_audio()
        except Exception:
            pass
        return {"ok": True}

    @app.get("/voz/volumen", dependencies=dependencia)
    def voz_obtener_volumen() -> dict[str, Any]:
        voz = config_panel.leer_voz(base_config)
        return {"ok": True, "volumen": int(voz.get("tts_volumen", 100))}

    @app.post("/voz/volumen", dependencies=dependencia)
    def voz_fijar_volumen(p: dict[str, Any]) -> dict[str, Any]:
        vol = max(0, min(100, int(p.get("volumen", 100))))
        config_panel.actualizar_int("voz", "tts_volumen", vol, dir_config=base_config)
        try:
            from app.voz import tts_local

            tts_local.fijar_volumen_vivo(vol)
        except Exception:
            pass
        return {"ok": True, "volumen": vol}

    @app.get("/discord/estado", dependencies=dependencia)
    def discord_estado() -> dict[str, Any]:
        gestor = _gestor_discord()
        estado = gestor.estado()
        estado["canales"] = gestor.canales() if estado.get("bot_activo") else []
        return {"ok": True, **estado}

    @app.post("/discord/token", dependencies=dependencia)
    def discord_fijar_token(p: dict[str, Any]) -> dict[str, Any]:
        from app.voz import discord_voz

        token = str(p.get("token") or "").strip()
        if len(token) < 10:
            raise HTTPException(status_code=422, detail="token de bot inválido")
        discord_voz.guardar_token(token)
        return {
            "ok": True,
            "mensaje": (
                "Token guardado fuera del repo. Dime por voz «metete al voice chat» "
                "o mándame un DM mientras estés en el canal."
            ),
        }

    @app.get("/discord/canales", dependencies=dependencia)
    def discord_listar_canales() -> dict[str, Any]:
        gestor = _gestor_discord()
        if not gestor.token_configurado():
            return {"ok": False, "canales": [], "error": "Falta el token del bot"}
        if not gestor.estado().get("bot_activo"):
            gestor.iniciar()
        # El gateway tarda un par de segundos en entregar los gremios.
        for _ in range(20):
            canales = gestor.canales()
            if canales:
                break
            time.sleep(0.25)
        return {"ok": True, "canales": gestor.canales()}

    @app.post("/discord/conectar", dependencies=dependencia)
    def discord_conectar(p: dict[str, Any] | None = None) -> dict[str, Any]:
        gestor = _gestor_discord()
        if not gestor.token_configurado():
            return {
                "ok": False,
                "error": "Guarda el token del bot en %LOCALAPPDATA%\\Atenea\\discord_token.txt",
            }
        return gestor.conectar(str((p or {}).get("canal_id") or ""))

    @app.post("/discord/desconectar", dependencies=dependencia)
    def discord_desconectar() -> dict[str, Any]:
        return _gestor_discord().desconectar()

    @app.post("/discord/decir", dependencies=dependencia)
    def discord_decir(p: dict[str, Any]) -> dict[str, Any]:
        texto = str(p.get("texto") or "").strip()[:1000]
        if not texto:
            raise HTTPException(status_code=422, detail="texto requerido")
        gestor = _gestor_discord()
        if not gestor.estado().get("conectado"):
            return {"ok": False, "error": "Atenea no está en un canal de voz"}
        try:
            from app.voz import tts_local

            voz_cfg = config_panel.leer_voz(base_config)
            res = tts_local.hablar(
                texto,
                voz_nombre=str(voz_cfg.get("tts_voz") or ""),
                velocidad=int(voz_cfg.get("tts_velocidad") or 0),
                reproducir_local=bool(p.get("reproducir", False)),
                emocion=p.get("emocion"),
            )
            b64 = str(res.get("audio_b64") or "")
            if not b64:
                return {"ok": False, "error": "No se pudo sintetizar la voz"}
            enviado = _discord_enviar(b64)
            return {"ok": enviado, "enviado": enviado}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    @app.get("/voz/overlay", dependencies=dependencia)
    def voz_overlay_estado() -> dict[str, Any]:
        voz = config_panel.leer_voz(base_config)
        msg = ""
        try:
            msg = str(getattr(orch, "_ultimo_mensaje_overlay", "") or "")
        except Exception:
            pass
        voz_activa = (time.time() - ultimo_evento_voz[0] < 4.5)
        proceso_activo = bool(proceso_overlay[0] is not None and proceso_overlay[0].poll() is None)
        avatar_activo = _avatar_desktop_activo()
        try:
            from app.voz import tts_local

            hablando = bool(tts_local.esta_reproduciendo())
        except Exception:  # noqa: BLE001  # nosec B110 - TTS opcional
            hablando = False
        perfil_visible = ""
        try:
            from core import perfiles_qwen

            perfil_actual = perfiles_qwen.nombre_activo()
            perfil_visible = perfiles_qwen.nombre_visible()
            en_juego_actual = bool(perfiles_qwen.estado().get("en_juego", False))
        except Exception:  # noqa: BLE001 - el overlay conserva la ultima etiqueta
            perfil_actual = ""
            en_juego_actual = False
        return {
            "voz": voz,
            "mensaje": msg,
            "voz_activa": voz_activa,
            "proceso_activo": proceso_activo,
            "avatar_escritorio": avatar_activo,
            "perfil": perfil_actual,
            "perfil_nombre": perfil_visible,
            "en_juego": en_juego_actual,
            # El overlay usa estos dos campos para callarse si el usuario está
            # hablando con Atenea o hay trabajo en curso.
            "ultima_interaccion": ultima_interaccion_usuario[0],
            "ocupado": bool(progreso.hay_activos() or hablando),
            "hablando": hablando,
        }

    from collections import deque as _deque_sched
    _AVISOS_SCHEDULER: _deque_sched[dict[str, Any]] = _deque_sched(maxlen=30)

    @app.get("/scheduler/avisos")
    def scheduler_avisos(
        consumir: bool = False,
        _: None = Depends(verificar_token),
    ) -> dict[str, Any]:
        avisos = list(_AVISOS_SCHEDULER)
        if consumir:
            _AVISOS_SCHEDULER.clear()
        return {"ok": True, "avisos": avisos}

    # --- Atenea DeskLink (Hub multi-dispositivo local estilo TwinDesk) --------
    @app.get("/dispositivos/estado", dependencies=dependencia)
    def dispositivos_estado_api() -> dict[str, Any]:
        from core.dispositivos_hub import obtener_hub

        return {"ok": True, **obtener_hub().estado()}

    @app.post("/dispositivos/iniciar", dependencies=dependencia)
    def dispositivos_iniciar_api() -> dict[str, Any]:
        from core.dispositivos_hub import obtener_hub

        return {"ok": True, **obtener_hub().iniciar()}

    @app.post("/dispositivos/detener", dependencies=dependencia)
    def dispositivos_detener_api() -> dict[str, Any]:
        from core.dispositivos_hub import obtener_hub

        return {"ok": True, **obtener_hub().detener()}

    @app.post("/dispositivos/pin", dependencies=dependencia)
    def dispositivos_pin_api() -> dict[str, Any]:
        from core.dispositivos_hub import obtener_hub

        hub = obtener_hub()
        hub.regenerar_pin()
        return {"ok": True, **hub.estado()}

    @app.post("/dispositivos/permisos", dependencies=dependencia)
    def dispositivos_permisos_api(p: dict[str, Any]) -> dict[str, Any]:
        from core.dispositivos_hub import obtener_hub

        hub = obtener_hub()
        if "permitir_control_remoto" in p:
            hub.permitir_control_remoto = bool(p["permitir_control_remoto"])
        if "permitir_ojos" in p:
            hub.permitir_ojos = bool(p["permitir_ojos"])
            if not hub.permitir_ojos:
                hub.apagar_ojos(motivo="Los ojos se desactivaron desde la PC.")
        if "sync_portapapeles" in p:
            hub.sync_portapapeles = bool(p["sync_portapapeles"])
        return {"ok": True, **hub.estado()}

    @app.post("/dispositivos/compartir", dependencies=dependencia)
    def dispositivos_compartir_api(p: dict[str, Any]) -> dict[str, Any]:
        from core.dispositivos_hub import enviar_archivo_adb, obtener_hub

        ruta = str(p.get("ruta") or "").strip()
        if not ruta:
            raise HTTPException(status_code=422, detail="ruta requerida")
        try:
            info = obtener_hub().compartir_archivo_pc(ruta)
            ok_adb, msg_adb = enviar_archivo_adb(ruta)
            return {"ok": True, "archivo": info, "adb": ok_adb, "adb_msg": msg_adb}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/dispositivos/portapapeles", dependencies=dependencia)
    def dispositivos_clip_api(p: dict[str, Any]) -> dict[str, Any]:
        from core.dispositivos_hub import obtener_hub

        texto = str(p.get("texto") or "")
        n = obtener_hub().enviar_portapapeles_a_dispositivos(texto)
        return {"ok": True, "enviados": n}

    @app.post("/dispositivos/llamada", dependencies=dependencia)
    def dispositivos_llamada_api(p: dict[str, Any]) -> dict[str, Any]:
        from core.dispositivos_hub import obtener_hub

        accion = str(p.get("accion") or "contestar")
        ok, msg = obtener_hub().gestionar_llamada(accion)
        return {"ok": ok, "mensaje": msg}

    # --- Ojos de Atenea (cámara trasera del teléfono) -------------------------
    @app.get("/voz/ojos", dependencies=dependencia)
    def ojos_estado_api() -> dict[str, Any]:
        from core import ojos_telefono

        return {"ok": True, **ojos_telefono.estado()}

    @app.post("/voz/ojos/activar", dependencies=dependencia)
    def ojos_activar_api() -> dict[str, Any]:
        from core.dispositivos_hub import obtener_hub

        hub = obtener_hub()
        if not hub.estado().get("activo"):
            hub.iniciar()
        return {"ok": True, **hub.activar_ojos()}

    @app.post("/voz/ojos/desactivar", dependencies=dependencia)
    def ojos_desactivar_api() -> dict[str, Any]:
        from core.dispositivos_hub import obtener_hub

        return {"ok": True, **obtener_hub().apagar_ojos()}

    @app.post("/voz/ojos/preparar", dependencies=dependencia)
    def ojos_preparar_api(p: dict[str, Any] | None = None) -> dict[str, Any]:
        from core import ojos_telefono
        from core.dispositivos_hub import obtener_hub

        hub = obtener_hub()
        est = hub.estado()
        if not est.get("activo"):
            hub.iniciar()
            est = hub.estado()
        datos = p or {}
        ok, mensaje = ojos_telefono.preparar_adb(
            serial=str(datos.get("serial") or ""),
            pin=str(est.get("pin") or ""),
            puerto=int(est.get("puerto") or 8766),
        )
        if ok:
            ojos_telefono.activar(fuente="cámara trasera del teléfono")
        return {
            "ok": ok,
            "mensaje": mensaje,
            "url": est.get("url"),
            "pin": est.get("pin"),
            **ojos_telefono.estado(),
        }

    @app.post("/voz/ojos/cable/iniciar", dependencies=dependencia)
    def ojos_cable_iniciar_api(p: dict[str, Any] | None = None) -> dict[str, Any]:
        from core import ojos_telefono
        from core.dispositivos_hub import obtener_hub

        hub = obtener_hub()
        if not hub.permitir_ojos:
            return {
                "ok": False,
                "mensaje": "Los ojos están desactivados en Dispositivos.",
                **ojos_telefono.estado(),
            }
        datos = p or {}
        ok, mensaje = ojos_telefono.iniciar_cable(
            serial=str(datos.get("serial") or ""),
            fps=float(datos.get("fps") or 2.5),
        )
        return {"ok": ok, "mensaje": mensaje, **ojos_telefono.estado()}

    @app.post("/voz/ojos/cable/detener", dependencies=dependencia)
    def ojos_cable_detener_api() -> dict[str, Any]:
        from core import ojos_telefono

        return {
            "ok": True,
            "mensaje": "Ojos por cable detenidos.",
            **ojos_telefono.desactivar(motivo=""),
        }

    @app.get("/voz/ojos/frame.jpg", dependencies=dependencia)
    def ojos_frame_api() -> Response:
        from core import ojos_telefono

        frame = ojos_telefono.ultimo_frame(max_edad_s=10.0)
        if not frame:
            raise HTTPException(
                status_code=404,
                detail="La cámara del teléfono no está enviando imagen todavía",
            )
        return Response(
            content=frame,
            media_type="image/jpeg",
            headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
        )

    @app.on_event("startup")
    def al_iniciar() -> None:
        # Convertir la marca `running` de la sesión anterior en aviso pendiente.
        # Se hace aquí y no en la GUI porque el API puede arrancar antes.
        try:
            from core import cierre_estado

            aviso_cierre_previo[0] = cierre_estado.detectar_al_arranque()
        except Exception:  # noqa: BLE001 - el arranque no depende del aviso
            aviso_cierre_previo[0] = None

        def _gestionar_perfiles_qwen() -> None:
            try:
                from core import perfiles_qwen

                perfiles_qwen.iniciar()
            except Exception:  # noqa: BLE001 - el panel debe seguir disponible
                pass

        threading.Thread(
            target=_gestionar_perfiles_qwen, daemon=True, name="atenea-perfiles-qwen-api"
        ).start()

        if not os.environ.get("PYTEST_CURRENT_TEST"):
            try:
                from core.scheduler import obtener_planificador

                plan = obtener_planificador()

                def _al_disparar_tarea(tarea: dict[str, Any]) -> None:
                    titulo_t = str(tarea.get("titulo") or "Recordatorio")
                    inst_t = str(tarea.get("instruccion") or "")
                    aviso: dict[str, Any] = {
                        "id": tarea.get("id", ""),
                        "titulo": titulo_t,
                        "instruccion": inst_t,
                        "disparado_en": datetime.now(timezone.utc).isoformat(),
                        "resultado": "",
                    }
                    _AVISOS_SCHEDULER.append(aviso)
                    try:
                        orch._ultimo_mensaje_overlay = f"⏰ {titulo_t}: {inst_t[:120]}"
                    except Exception:
                        pass

                    def _notificar_en_fondo() -> None:
                        from core import perfiles_qwen as _pq_not
                        from core.scheduler import notificar_windows

                        en_juego_ahora = False
                        try:
                            en_juego_ahora = bool(_pq_not.es_modo_juego())
                        except Exception:
                            en_juego_ahora = False

                        cuerpo_aviso = inst_t
                        # Si es una automatización accionable de solo lectura, ejecutarla en segundo plano
                        low_inst = inst_t.lower()
                        # Resumen de aprendizaje diario: determinista/local (sin LLM, sin red).
                        if str(tarea.get("titulo") or "") == "Resumen de aprendizaje diario" or "generar_resumen_aprendizaje" in low_inst:
                            try:
                                from types import SimpleNamespace as _NS
                                from skills.aprendizaje_uso import generar_resumen_aprendizaje as _gen_res
                                res_auto = _gen_res(_NS(dias=1, guardar=True, max_ejemplos=8), orch.permisos)
                                txt_res = str((res_auto or {}).get("mensaje") or "").strip()
                                if txt_res:
                                    aviso["resultado"] = txt_res[:1200]
                                    cuerpo_aviso = txt_res[:240]
                                    if not en_juego_ahora:
                                        try:
                                            orch._ultimo_mensaje_overlay = f"Aprendizaje: {txt_res[:140]}"
                                        except Exception:
                                            pass
                            except Exception:
                                logger.debug("Resumen de aprendizaje omitido", exc_info=True)
                        else:
                            es_auto = any(
                                k in low_inst
                                for k in ("revisa", "consulta", "busca", "resumen", "gmail", "correo", "git", "escanea", "aprende", "aprendizaje")
                            )
                            if es_auto and not en_juego_ahora:
                                try:
                                    res_auto = orch.ejecutar_agente(
                                        inst_t, max_pasos=6, origen_voz=False
                                    )
                                    txt_res = str(res_auto.get("respuesta") or "").strip()
                                    if txt_res:
                                        aviso["resultado"] = txt_res[:1200]
                                        cuerpo_aviso = txt_res[:240]
                                        try:
                                            orch._ultimo_mensaje_overlay = f"{titulo_t}: {txt_res[:140]}"
                                        except Exception:
                                            pass
                                except Exception:
                                    logger.debug("Automatizacion programada omitida", exc_info=True)

                        # En Modo Juego nunca interrumpir con toast ni voz
                        if en_juego_ahora:
                            return

                        notificar_windows(titulo_t, cuerpo_aviso)

                        try:
                            voz_cfg = config_panel.leer_voz(base_config)
                            if bool(voz_cfg.get("tts_habilitado", False)):
                                from app.voz.tts_local import hablar_texto_async

                                hablar_texto_async(f"Recordatorio: {titulo_t}. {cuerpo_aviso[:160]}")
                        except Exception:
                            pass

                    threading.Thread(
                        target=_notificar_en_fondo, daemon=True, name="atenea-scheduler-notify"
                    ).start()

                plan.on_disparo = _al_disparar_tarea
                plan.iniciar_daemon(intervalo_segundos=15.0)

                # Aprendizaje diario opt-in: agenda un resumen local de uso (no modifica c?digo/config).
                try:
                    cfg_ap = orch.permisos.config
                    if bool(getattr(cfg_ap, "bitacora_habilitada", False)) and bool(getattr(cfg_ap, "resumen_diario_habilitado", False)):
                        hora_res = str(getattr(cfg_ap, "hora_resumen_aprendizaje", "21:00") or "21:00")
                        ya = any(
                            str(t.get("id")) == "aprendizaje_diario" or str(t.get("titulo") or "") == "Resumen de aprendizaje diario"
                            for t in plan.listar(solo_activas=True)
                        )
                        if not ya:
                            plan.programar(
                                titulo="Resumen de aprendizaje diario",
                                instruccion=(
                                    "Genera un resumen local de mi uso de hoy para aprender de mis h?bitos. "
                                    "Usa generar_resumen_aprendizaje con dias=1 y guardar=true. "
                                    "No modifiques c?digo ni configuraci?n; solo resume y guarda el reporte."
                                ),
                                hora_diaria=hora_res,
                            )
                except Exception:
                    pass
            except Exception:
                pass

        def _auto_lanzar_overlay() -> None:
            time.sleep(1.0)
            try:
                voz = config_panel.leer_voz(base_config)
                if bool(voz.get("overlay_habilitado", True)):
                    voz_overlay_abrir()
            except Exception:
                pass

        def _precargar_recursos() -> None:
            time.sleep(2.0)
            try:
                from app.voz import tts_local
                tts_local.precargar_chatterbox()
            except Exception:  # noqa: BLE001, S110  # nosec B110 - preload best-effort
                pass
            try:
                from app.voz import stt_local
                stt_local.precargar_modelo()
            except Exception:  # noqa: BLE001, S110  # nosec B110 - preload best-effort
                pass

        # Interacción de Atenea con comentarios de espectadores que empiezan con '.' (ej. '.hola')
        # SIEMPRE con es_chat_seguidores=True (jamás ejecuta órdenes del sistema/apps/música).
        # Cola propia (deque + Condition) en vez de queue.Queue: si un seguidor
        # manda varios mensajes seguidos se conserva el más reciente, y si hay
        # ráfaga se descarta el más viejo en lugar del que acaba de llegar.
        _MAX_COLA_STREAM = 10
        _cola_stream_dot: deque[tuple[str, str, str]] = deque()
        _cond_cola_stream = threading.Condition()
        _ultimo_stream_global: list[float] = [0.0]
        _ultimo_stream_usuario: dict[str, float] = {}
        _lock_stream_dot = threading.Lock()

        def _al_recibir_comentario_stream(msg: dict[str, Any]) -> None:
            try:
                if str(msg.get("tipo") or "mensaje").lower() != "mensaje":
                    return
                usuario_s = str(msg.get("usuario") or "").strip()
                if not usuario_s or usuario_s.lower() == "atenea":
                    return
                plat_s = str(msg.get("plataforma") or "twitch").strip().lower()
                if plat_s not in ("twitch", "kick", "tiktok", "panel"):
                    return
                from skills.stream_chat import extraer_mensaje_interactivo

                contenido = extraer_mensaje_interactivo(str(msg.get("texto") or ""))
                if not contenido:
                    return
                ahora_s = time.time()
                clave_u = f"{plat_s}:{usuario_s.lower()}"
                with _lock_stream_dot:
                    if ahora_s - _ultimo_stream_global[0] < 2.0:
                        return
                    if ahora_s - _ultimo_stream_usuario.get(clave_u, 0.0) < 6.0:
                        return
                    _ultimo_stream_global[0] = ahora_s
                    _ultimo_stream_usuario[clave_u] = ahora_s
                    if len(_ultimo_stream_usuario) > 300:
                        for viejo in [k for k, v in _ultimo_stream_usuario.items() if ahora_s - v > 120.0]:
                            _ultimo_stream_usuario.pop(viejo, None)
                with _cond_cola_stream:
                    # Si el mismo usuario ya tiene un mensaje esperando, se
                    # reemplaza por el nuevo: no tiene sentido leerle uno viejo.
                    for indice, (plat_cola, usuario_cola, _texto_cola) in enumerate(_cola_stream_dot):
                        if plat_cola == plat_s and usuario_cola.lower() == usuario_s.lower():
                            del _cola_stream_dot[indice]
                            break
                    while len(_cola_stream_dot) >= _MAX_COLA_STREAM:
                        _cola_stream_dot.popleft()
                    _cola_stream_dot.append((plat_s, usuario_s, contenido))
                    _cond_cola_stream.notify()
            except Exception:
                logger.warning("Error encolando comentario de stream", exc_info=True)

        def _worker_interaccion_stream() -> None:
            while True:
                with _cond_cola_stream:
                    while not _cola_stream_dot:
                        _cond_cola_stream.wait()
                    plat_s, usuario_s, contenido = _cola_stream_dot.popleft()
                try:
                    pid_s = f"st{uuid.uuid4().hex[:10]}"
                    progreso.iniciar(pid_s)
                    try:
                        from memory.stream_chats import chat_para_seguidor

                        chat_seg = chat_para_seguidor(chats, plat_s, usuario_s)
                        chat_seg_id = str(chat_seg.get("id") or "")
                    except Exception:
                        logger.warning(
                            "No se pudo resolver el chat del seguidor", exc_info=True
                        )
                        chat_seg_id = ""
                    lectura_base = f"{usuario_s} dijo {contenido}"
                    prompt_seg = (
                        f"[CHAT STREAM - {plat_s.upper()}] El seguidor {usuario_s} comentó: «{contenido}».\n"
                        "IMPORTANTE: El sistema YA va a leer en voz alta quién comentó y qué escribió; "
                        f"NO repitas su comentario ni empieces con '{usuario_s} dijo'. "
                        "NO puedes activar ni prometer ninguna skill, comando ni acción de PC (solo puedes platicar y bromear). "
                        "Entiende dichos y modismos mexicanos sin tomarlos literales (ej. '¿te comió la lengua el gato?' = ¿por qué estás callada?, "
                        "'qué onda', 'no manches', 'echar carrilla'). "
                        "Si se presta a bromear, echar carrilla ligera o contestar con picardía, responde de forma natural y con chispa "
                        f"en 1 a 3 frases dirigidas a {usuario_s}. Si no amerita contestación, responde exactamente: SILENCIO"
                    )
                    hist_seg: list[dict[str, str]] = []
                    if chat_seg_id:
                        try:
                            prevs = chats.obtener_mensajes(chat_seg_id)[-4:]
                            hist_seg = [
                                {"role": "user" if m.get("rol") == "user" else "assistant", "content": str(m.get("texto") or "")[:240]}
                                for m in prevs
                                if isinstance(m, dict) and m.get("texto")
                            ]
                        except Exception:
                            hist_seg = []
                    resp_txt = ""
                    try:
                        # Ruta compacta (~300 tokens, ~3-4s), cero skills/herramientas
                        compacta = orch.responder_conversacion_compacta(
                            prompt_seg,
                            historial=hist_seg,
                            origen_voz=True,
                            es_seguidores=True,
                            solo_charla=True,
                            max_tokens_texto=180,
                        )
                        if compacta is not None:
                            resp_txt = str(compacta[0] or "").strip()
                    except Exception:
                        logger.warning("Error consultando cerebro compacto para comentario de stream", exc_info=True)

                    if resp_txt:
                        try:
                            _registrar_directivas_avatar(resp_txt, "curiosa")
                            from skills.apps import sanitizar_texto_salida

                            resp_txt = sanitizar_texto_salida(resp_txt, conservar_eventos_voz=True).strip()
                        except Exception:
                            pass

                    # Limpiar cualquier eco accidental de "{usuario} dijo {contenido}" para NUNCA leerlo 2 veces
                    fallo_llm = (not resp_txt) or resp_txt.startswith("No pude responder")
                    if not fallo_llm:
                        limpio = resp_txt.strip(" \"'«»“”")
                        if limpio.upper() == "SILENCIO":
                            resp_txt = ""
                        else:
                            # Si el modelo igual repitió "<usuario> dijo <texto>." al inicio, recortarlo
                            m_eco = re.match(
                                r"^(?:[\"«“']?\s*)?"
                                + re.escape(usuario_s)
                                + r"\s+dijo\s*:?\s*(?:[\"«“']?\s*)?"
                                + re.escape(contenido)
                                + r"[.,:;!?\-\"»”'\s]*",
                                limpio,
                                flags=re.IGNORECASE,
                            )
                            if m_eco:
                                resp_txt = limpio[m_eco.end():].strip()
                            else:
                                # También detectar si repitió el nombre sin emojis + "dijo"
                                nombre_solo = re.sub(r"[^\w\sáéíóúñÁÉÍÓÚÑ]", "", usuario_s).strip()
                                if nombre_solo:
                                    m_eco2 = re.match(
                                        r"^(?:[\"«“']?\s*)?"
                                        + re.escape(nombre_solo)
                                        + r"[^.\n]{0,12}\bdijo\b[^.\n]{0,160}[.!?]*\s*",
                                        limpio,
                                        flags=re.IGNORECASE,
                                    )
                                    if m_eco2 and contenido.lower()[:12] in m_eco2.group(0).lower():
                                        resp_txt = limpio[m_eco2.end():].strip()
                            if resp_txt.strip(" .!?").upper() == "SILENCIO":
                                resp_txt = ""

                    # Solo lectura y respuesta por VOZ (nunca escribir en el panel del chat).
                    texto_voz = f"{lectura_base}. {resp_txt}" if (resp_txt and not fallo_llm) else f"{lectura_base}."

                    if chat_seg_id:
                        try:
                            chats.agregar_mensaje(chat_seg_id, "user", f"[{plat_s}] {usuario_s}: {contenido}")
                            chats.agregar_mensaje(chat_seg_id, "assistant", texto_voz)
                        except Exception:
                            pass
                    try:
                        _sintetizar(
                            _texto_para_hablar(texto_voz, True),
                            reproducir_local=True,
                            emocion="curiosa",
                        )
                    except Exception:
                        logger.warning("Error sintetizando voz para comentario de stream", exc_info=True)
                except Exception as exc:
                    logger.warning("Error respondiendo comentario de stream: %s", exc)

        try:
            from skills.stream_chat import registrar_callback_mensaje

            registrar_callback_mensaje(_al_recibir_comentario_stream)
            threading.Thread(
                target=_worker_interaccion_stream, daemon=True, name="atenea-stream-interact"
            ).start()
        except Exception:
            pass

        threading.Thread(
            target=_auto_lanzar_overlay, daemon=True, name="atenea-startup-overlay"
        ).start()
        threading.Thread(
            target=_precargar_recursos, daemon=True, name="atenea-preload-voz"
        ).start()

    @app.on_event("shutdown")
    def al_apagar() -> None:
        try:
            from skills.stream_chat import limpiar_callbacks_mensaje

            limpiar_callbacks_mensaje()
        except Exception:
            pass
        try:
            from core import perfiles_qwen

            perfiles_qwen.detener()
        except Exception:
            pass
        try:
            from app.voz import tts_local

            tts_local.detener_audio()
        except Exception:
            pass

    @app.post("/voz/actividad", dependencies=dependencia)
    def voz_actividad() -> dict[str, Any]:
        ultimo_evento_voz[0] = time.time()
        return {"ok": True, "voz_activa": True}

    def _ruta_atenea_overlay_exe() -> Path | None:
        raiz_repo = Path(__file__).resolve().parents[1]
        for cand in (
            raiz_repo.parent / "atenea-overlay" / "target" / "release" / "atenea-overlay.exe",
            raiz_repo.parent / "atenea-overlay" / "target" / "debug" / "atenea-overlay.exe",
        ):
            if cand.is_file():
                return cand
        return None

    @app.post("/voz/overlay/abrir", dependencies=dependencia)
    def voz_overlay_abrir() -> dict[str, Any]:
        """Inicia la escucha de micrófono/PTT en segundo plano (sin abrir el avatar 3D automáticamente).

        El avatar 3D de escritorio se activa únicamente bajo demanda mediante
        `/voz/overlay/desktop/abrir` o `/voz/overlay/desktop/toggle`.
        """
        voz = config_panel.leer_voz(base_config)
        if not bool(voz.get("overlay_habilitado")):
            voz["overlay_habilitado"] = True
            config_panel.guardar_voz(voz, base_config)
        if proceso_overlay[0] is not None and proceso_overlay[0].poll() is None:
            return {
                "ok": True,
                "mensaje": "Escucha de voz en segundo plano ya está activa.",
            }
        try:
            import subprocess
            import sys
            from pathlib import Path as _P
            raiz = _P(__file__).resolve().parents[1]
            script = raiz / "app" / "voz" / "overlay_local.py"
            env = {str(k): str(v) for k, v in os.environ.items() if isinstance(k, str)}
            env["ATENEA_API_URL"] = f"http://{HOST}:{PUERTO}"
            env["ATENEA_TOKEN"] = str(clave or token or "")
            env["PYTHONPATH"] = str(raiz)
            env["ATENEA_PADRE_PID"] = str(os.getpid())
            env["ATENEA_OVERLAY_HEADLESS"] = "1"

            exe = sys.executable
            candidatos_exe = [
                raiz / ".venv" / "Scripts" / "pythonw.exe",
                raiz / ".venv" / "Scripts" / "python.exe",
                _P(sys.executable).parent / "pythonw.exe",
                _P(sys.executable),
            ]
            for cand in candidatos_exe:
                if cand.exists():
                    exe = str(cand)
                    break

            proceso_overlay[0] = subprocess.Popen(
                [exe, str(script)],
                env=env,
                cwd=str(raiz),
            )
            try:
                (raiz / ".pid_overlay").write_text(str(proceso_overlay[0].pid), encoding="utf-8")
            except Exception:
                pass
            return {
                "ok": True,
                "mensaje": "Escucha de voz iniciada en segundo plano.",
            }
        except Exception as exc:
            return {"ok": False, "mensaje": str(exc)}

    _avatar_cache: dict[str, float | bool] = {"ts": 0.0, "valor": False}

    def _avatar_desktop_activo() -> bool:
        """True si el overlay 3D nativo (`atenea-overlay.exe`) sigue vivo."""
        ahora = time.time()
        if ahora - float(_avatar_cache["ts"] or 0.0) < 2.0:
            return bool(_avatar_cache["valor"])

        activo = False
        if proceso_avatar[0] is not None and proceso_avatar[0].poll() is None:
            activo = True
        else:
            raiz = Path(__file__).resolve().parents[1]
            pid_file = raiz / ".pid_overlay_desktop"
            try:
                import psutil

                pid = 0
                try:
                    pid = int(pid_file.read_text(encoding="utf-8").strip() or 0)
                except Exception:
                    pid = 0
                if pid:
                    try:
                        proc = psutil.Process(pid)
                        activo = "atenea-overlay" in (proc.name() or "").lower()
                    except Exception:
                        activo = False
                    if not activo:
                        try:
                            pid_file.unlink(missing_ok=True)
                        except Exception:
                            pass

                if not activo:
                    for p in psutil.process_iter(["pid", "name"]):
                        try:
                            name = (p.info.get("name") or "").lower()
                            if "atenea-overlay" in name:
                                activo = True
                                break
                        except Exception:
                            continue
            except Exception:
                pass

        _avatar_cache["ts"] = ahora
        _avatar_cache["valor"] = activo
        return activo

    def _abrir_avatar_desktop() -> dict[str, Any]:
        if _avatar_desktop_activo():
            return {
                "ok": True,
                "activo": True,
                "mensaje": "El overlay 3D de Atenea ya está activo en el escritorio.",
            }
        exe_3d = _ruta_atenea_overlay_exe()
        if exe_3d is None:
            return {
                "ok": False,
                "activo": False,
                "mensaje": "No se encontró atenea-overlay.exe compilado.",
            }
        try:
            import subprocess

            raiz = Path(__file__).resolve().parents[1]
            env = {str(k): str(v) for k, v in os.environ.items() if isinstance(k, str)}
            env["ATENEA_API_URL"] = f"http://{HOST}:{PUERTO}"
            env["ATENEA_TOKEN"] = str(clave or token or "")

            proceso_avatar[0] = subprocess.Popen(
                [str(exe_3d)],
                env=env,
                cwd=str(exe_3d.parents[2]),
            )
            try:
                (raiz / ".pid_overlay_desktop").write_text(
                    str(proceso_avatar[0].pid), encoding="utf-8"
                )
            except Exception:
                pass
            _avatar_cache["ts"] = 0.0
            return {
                "ok": True,
                "activo": True,
                "mensaje": "Overlay 3D de Atenea iniciado en el escritorio.",
            }
        except Exception as exc:
            return {"ok": False, "activo": False, "mensaje": str(exc)}

    def _cerrar_avatar_desktop() -> dict[str, Any]:
        import subprocess
        pids_to_kill = set()

        if proceso_avatar[0] is not None:
            try:
                pids_to_kill.add(proceso_avatar[0].pid)
            except Exception:
                pass
            proceso_avatar[0] = None

        raiz = Path(__file__).resolve().parents[1]
        pid_file = raiz / ".pid_overlay_desktop"
        if pid_file.exists():
            try:
                pid_txt = pid_file.read_text(encoding="utf-8").strip()
                if pid_txt.isdigit():
                    pids_to_kill.add(int(pid_txt))
                pid_file.unlink(missing_ok=True)
            except Exception:
                pass

        try:
            import psutil
            for p in psutil.process_iter(["pid", "name"]):
                try:
                    name = (p.info.get("name") or "").lower()
                    if "atenea-overlay" in name:
                        pids_to_kill.add(p.pid)
                except Exception:
                    continue
        except Exception:
            pass

        for pid in pids_to_kill:
            try:
                if sys.platform == "win32":
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(pid)],
                        capture_output=True,
                        check=False,
                    )
                else:
                    import os, signal
                    os.kill(pid, signal.SIGKILL)
            except Exception:
                pass

        _avatar_cache["ts"] = 0.0
        _avatar_cache["valor"] = False
        return {"ok": True, "activo": False, "mensaje": "Overlay 3D retirado del escritorio."}

    @app.post("/voz/overlay/desktop/abrir", dependencies=dependencia)
    def voz_overlay_desktop_abrir() -> dict[str, Any]:
        """Activa a Atenea paseando por el escritorio (estilo Kyndred)."""
        return _abrir_avatar_desktop()

    @app.post("/voz/overlay/desktop/cerrar", dependencies=dependencia)
    def voz_overlay_desktop_cerrar() -> dict[str, Any]:
        """Retira el avatar del escritorio."""
        return _cerrar_avatar_desktop()

    @app.post("/voz/overlay/desktop/toggle", dependencies=dependencia)
    def voz_overlay_desktop_toggle() -> dict[str, Any]:
        """Muestra u oculta el avatar de escritorio con una sola llamada."""
        if _avatar_desktop_activo():
            return _cerrar_avatar_desktop()
        return _abrir_avatar_desktop()

    def _forzar_cierre_overlay() -> None:
        _cerrar_avatar_desktop()
        if proceso_overlay[0] is not None:
            try:
                proceso_overlay[0].kill()
                if sys.platform == "win32":
                    import subprocess
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(proceso_overlay[0].pid)], capture_output=True, check=False)
            except Exception:
                pass
            proceso_overlay[0] = None
        try:
            from pathlib import Path as _P
            raiz = _P(__file__).resolve().parents[1]
            pid_file = raiz / ".pid_overlay"
            if pid_file.exists():
                pid_txt = pid_file.read_text(encoding="utf-8").strip()
                pid_file.unlink(missing_ok=True)
                if pid_txt.isdigit() and sys.platform == "win32":
                    import subprocess
                    subprocess.run(["taskkill", "/F", "/T", "/PID", pid_txt], capture_output=True, check=False)
        except Exception:
            pass
        try:
            import psutil
            pid_actual = os.getpid()
            for proc in psutil.process_iter(["pid", "name", "cmdline"]):
                try:
                    if proc.pid == pid_actual:
                        continue
                    cmd = " ".join(proc.info.get("cmdline") or [])
                    if "overlay_local.py" in cmd:
                        if sys.platform == "win32":
                            import subprocess
                            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, check=False)
                        else:
                            proc.kill()
                except Exception:
                    pass
        except Exception:
            pass

    @app.post("/voz/overlay/cerrar", dependencies=dependencia)
    def voz_overlay_cerrar() -> dict[str, Any]:
        voz = config_panel.leer_voz(base_config)
        voz["overlay_habilitado"] = False
        config_panel.guardar_voz(voz, base_config)
        _forzar_cierre_overlay()
        return {"ok": True, "mensaje": "Overlay detenido."}

    def _obtener_escenas_obs_disco() -> tuple[list[str], str]:
        escenas: list[str] = []
        escena_actual = ""
        try:
            scenes_dir = Path(os.environ.get("APPDATA", "")) / "obs-studio" / "basic" / "scenes"
            if scenes_dir.is_dir():
                archivos_json = [p for p in scenes_dir.glob("*.json") if not p.name.endswith(".bak")]
                # Ordenar por fecha de modificacion para tomar la coleccion real activa en uso
                archivos_json.sort(key=lambda p: p.stat().st_mtime, reverse=True)
                for p in archivos_json:
                    try:
                        d = json.loads(p.read_text(encoding="utf-8", errors="ignore"))
                        so = d.get("scene_order", [])
                        if so:
                            for s in so:
                                nom = s.get("name") if isinstance(s, dict) else str(s)
                                if nom and nom not in escenas:
                                    escenas.append(nom)
                            escena_actual = str(
                                d.get("current_scene")
                                or d.get("current_program_scene")
                                or (escenas[0] if escenas else "")
                            )
                            if escenas:
                                break
                    except Exception:
                        pass
        except Exception:
            pass
        return escenas, escena_actual

    @app.get("/obs/estado", dependencies=dependencia)
    def obs_estado() -> dict[str, Any]:
        from skills.screen_capture import _obs_solicitar
        cfg = cargar_config(base_config)
        conexion = (str(cfg.obs_host), int(cfg.obs_puerto), str(cfg.obs_password_env), float(cfg.obs_timeout))
        escenas_disco, escena_disco = _obtener_escenas_obs_disco()
        default_scenes = escenas_disco or ["Starting", "Ahoritaa veng", "Scene", "Ending"]
        default_current = escena_disco or (default_scenes[0] if default_scenes else "Scene")
        try:
            rec_status = _obs_solicitar(*conexion, "GetRecordStatus")
            stream_status = _obs_solicitar(*conexion, "GetStreamStatus")
            scenes_data = _obs_solicitar(*conexion, "GetSceneList")
            grabando = bool(rec_status.get("outputActive", False))
            transmitiendo = bool(stream_status.get("outputActive", False))
            escena_actual = str(scenes_data.get("currentProgramSceneName", default_current))
            raw_scenes = scenes_data.get("scenes", [])
            escenas = [s.get("sceneName", s) if isinstance(s, dict) else str(s) for s in raw_scenes] or default_scenes
            return {
                "ok": True,
                "conectado": True,
                "grabando": grabando,
                "transmitiendo": transmitiendo,
                "escena_actual": escena_actual,
                "escenas": escenas,
            }
        except Exception as exc:
            return {
                "ok": True,
                "conectado": False,
                "grabando": False,
                "transmitiendo": False,
                "escena_actual": default_current,
                "escenas": default_scenes,
                "mensaje": f"OBS desconectado ({exc})",
            }

    @app.post("/obs/escena", dependencies=dependencia)
    def obs_cambiar_escena(peticion: dict[str, Any]) -> dict[str, Any]:
        escena = str(peticion.get("escena", "")).strip()
        if not escena:
            raise HTTPException(status_code=400, detail="Falta el nombre de la escena")
        from skills.screen_capture import _obs_solicitar
        cfg = cargar_config(base_config)
        conexion = (str(cfg.obs_host), int(cfg.obs_puerto), str(cfg.obs_password_env), float(cfg.obs_timeout))
        try:
            _obs_solicitar(*conexion, "SetCurrentProgramScene", datos_peticion={"sceneName": escena})
            return {"ok": True, "mensaje": f"Escena cambiada a {escena}", "escena": escena}
        except Exception:
            try:
                exe_obs = Path(r"C:\Program Files\obs-studio\bin\64bit\obs64.exe")
                if exe_obs.is_file():
                    subprocess.Popen([str(exe_obs)], cwd=str(exe_obs.parent))
                    time.sleep(2.5)
                    _obs_solicitar(*conexion, "SetCurrentProgramScene", datos_peticion={"sceneName": escena})
                    return {"ok": True, "mensaje": f"OBS iniciado y escena cambiada a {escena}", "escena": escena}
            except Exception:
                pass
            raise HTTPException(status_code=502, detail="No se pudo cambiar de escena en OBS")

    @app.post("/obs/directo", dependencies=dependencia)
    def obs_toggle_directo() -> dict[str, Any]:
        from skills.screen_capture import _obs_solicitar
        cfg = cargar_config(base_config)
        conexion = (str(cfg.obs_host), int(cfg.obs_puerto), str(cfg.obs_password_env), float(cfg.obs_timeout))
        try:
            res = _obs_solicitar(*conexion, "ToggleStream")
            activo = bool(res.get("outputActive", False))
            return {"ok": True, "transmitiendo": activo, "mensaje": "Directo iniciado" if activo else "Directo detenido"}
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Error al controlar directo en OBS: {exc}")

    @app.post("/obs/grabar", dependencies=dependencia)
    def obs_toggle_grabar() -> dict[str, Any]:
        from skills.screen_capture import _obs_solicitar
        cfg = cargar_config(base_config)
        conexion = (str(cfg.obs_host), int(cfg.obs_puerto), str(cfg.obs_password_env), float(cfg.obs_timeout))
        try:
            res = _obs_solicitar(*conexion, "ToggleRecord")
            activo = bool(res.get("outputActive", False))
            return {"ok": True, "grabando": activo, "mensaje": "Grabación iniciada" if activo else "Grabación detenida"}
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Error al controlar grabación en OBS: {exc}")

    @app.get("/obs/chat/mensajes", dependencies=dependencia)
    def obs_chat_mensajes(limite: int = 40) -> dict[str, Any]:
        from skills.stream_chat import (
            _CANAL_ACTUAL,
            estado_chat_multiplataforma,
            obtener_mensajes_recientes,
        )
        est = estado_chat_multiplataforma()
        return {
            "ok": True,
            "canal": _CANAL_ACTUAL,
            "canales": est["canales"],
            "estados": est["estados"],
            "mensajes": obtener_mensajes_recientes(limite=limite),
        }

    @app.post("/obs/chat/conectar", dependencies=dependencia)
    def obs_chat_conectar(peticion: dict[str, Any]) -> dict[str, Any]:
        from skills.stream_chat import conectar_chat, conectar_multiplataforma

        if any(k in peticion for k in ("twitch", "kick", "tiktok")):
            tw = str(peticion.get("twitch") or "").strip()
            kk = str(peticion.get("kick") or "").strip()
            tt = str(peticion.get("tiktok") or "").strip()
            est = conectar_multiplataforma(twitch=tw, kick=kk, tiktok=tt)
            activas = [p.capitalize() for p, u in est["canales"].items() if u]
            msg = (
                f"Chat multiplataforma conectado: {', '.join(activas)}"
                if activas
                else "Canales de chat desconectados"
            )
            return {"ok": True, "mensaje": msg, **est}

        canal = str(peticion.get("canal", "")).strip()
        if not canal:
            raise HTTPException(status_code=400, detail="Falta el canal de Twitch, Kick o TikTok")
        ok = conectar_chat(canal)
        return {"ok": ok, "canal": canal, "mensaje": f"Conectando al chat de #{canal}" if ok else "No se pudo conectar"}

    @app.post("/obs/chat/mensaje", dependencies=dependencia)
    def obs_chat_agregar(peticion: dict[str, Any]) -> dict[str, Any]:
        usuario = str(peticion.get("usuario", "Espectador")).strip()
        texto = str(peticion.get("texto", "")).strip()
        plataforma = str(peticion.get("plataforma", "panel")).strip().lower()
        if not texto:
            raise HTTPException(status_code=400, detail="Texto vacío")
        from skills.stream_chat import registrar_mensaje_chat
        registrar_mensaje_chat(usuario, texto, plataforma=plataforma)
        return {"ok": True, "mensaje": "Mensaje registrado en el búfer de stream"}

    @app.get("/obs/stream_overlay/estado", dependencies=dependencia)
    def obs_stream_overlay_estado() -> dict[str, Any]:
        from core import estado_orbe
        from skills.stream_chat import chat_activo, estado_chat_multiplataforma

        est_chat = estado_chat_multiplataforma()
        return {
            "ok": True,
            "esfera_activa": bool(estado_orbe.stream_overlay_activo()),
            "chat_activo": bool(chat_activo()),
            "chat_estados": est_chat["estados"],
            "chat_canales": est_chat["canales"],
        }

    @app.post("/obs/stream_overlay/toggle", dependencies=dependencia)
    def obs_stream_overlay_toggle(peticion: dict[str, Any]) -> dict[str, Any]:
        from core import estado_orbe
        from skills.stream_chat import (
            chat_activo,
            conectar_guardados,
            desconectar_multiplataforma,
            estado_chat_multiplataforma,
        )

        objetivo = str(peticion.get("objetivo") or "").strip().lower()
        activo_req = peticion.get("activo")

        if objetivo == "esfera":
            actual = bool(estado_orbe.stream_overlay_activo())
            nuevo = (not actual) if activo_req is None else bool(activo_req)
            estado_orbe.fijar_stream_overlay(nuevo)
        elif objetivo == "chat":
            actual = bool(chat_activo())
            nuevo = (not actual) if activo_req is None else bool(activo_req)
            if nuevo:
                conectar_guardados()
            else:
                desconectar_multiplataforma()
        else:
            raise HTTPException(status_code=400, detail="objetivo invalido (esfera | chat)")

        est_chat = estado_chat_multiplataforma()
        return {
            "ok": True,
            "objetivo": objetivo,
            "esfera_activa": bool(estado_orbe.stream_overlay_activo()),
            "chat_activo": bool(chat_activo()),
            "chat_estados": est_chat["estados"],
            "chat_canales": est_chat["canales"],
        }

    _overlay_obs_live_cache: dict[str, Any] = {"ts": 0.0, "transmitiendo": False}

    def _obs_transmitiendo_rapido() -> bool:
        ahora = time.time()
        if ahora - float(_overlay_obs_live_cache.get("ts") or 0.0) < 4.0:
            return bool(_overlay_obs_live_cache.get("transmitiendo", False))
        vivo = False
        try:
            from skills.screen_capture import _obs_solicitar
            cfg = cargar_config(base_config)
            res = _obs_solicitar(
                str(cfg.obs_host),
                int(cfg.obs_puerto),
                str(cfg.obs_password_env),
                min(0.6, float(cfg.obs_timeout or 0.6)),
                "GetStreamStatus",
            )
            vivo = bool(res.get("outputActive", False))
        except Exception:
            vivo = False
        _overlay_obs_live_cache["ts"] = ahora
        _overlay_obs_live_cache["transmitiendo"] = vivo
        return vivo

    def _verificar_loopback_local(request: Request) -> None:
        host = str(getattr(request.client, "host", "") or "").strip()
        if host not in {"127.0.0.1", "::1", "localhost", "testclient"}:
            raise HTTPException(status_code=403, detail="Solo permitido desde loopback local")

    @app.get("/overlay/chat/mensajes", include_in_schema=False)
    def overlay_chat_mensajes(desde_id: int = 0, limite: int = 50) -> dict[str, Any]:
        from skills.stream_chat import (
            chat_activo,
            estado_chat_multiplataforma,
            obtener_alertas_recientes,
            obtener_mensajes_recientes,
        )

        est = estado_chat_multiplataforma()
        return {
            "ok": True,
            "activo": bool(chat_activo()),
            "obs_transmitiendo": _obs_transmitiendo_rapido(),
            "canales": est["canales"],
            "estados": est["estados"],
            "mensajes": obtener_mensajes_recientes(limite=limite, desde_id=desde_id),
            "alertas": obtener_alertas_recientes(limite=20),
        }

    @app.post("/overlay/chat/conectar", include_in_schema=False)
    def overlay_chat_conectar(request: Request, peticion: dict[str, Any]) -> dict[str, Any]:
        """Permite conectar Twitch, Kick y TikTok directamente desde el chat de OBS (solo loopback)."""
        _verificar_loopback_local(request)
        from skills.stream_chat import chat_activo, conectar_multiplataforma

        tw = str(peticion.get("twitch") or "").strip()
        kk = str(peticion.get("kick") or "").strip()
        tt = str(peticion.get("tiktok") or "").strip()
        est = conectar_multiplataforma(twitch=tw, kick=kk, tiktok=tt)
        activas = [p.capitalize() for p, u in est["canales"].items() if u]
        msg = (
            f"Conectando: {', '.join(activas)}"
            if activas
            else "Canales desconectados"
        )
        return {"ok": True, "activo": bool(chat_activo()), "mensaje": msg, **est}

    @app.post("/overlay/chat/desconectar", include_in_schema=False)
    def overlay_chat_desconectar(request: Request) -> dict[str, Any]:
        """Desconecta los chats en vivo desde OBS conservando los canales guardados (solo loopback)."""
        _verificar_loopback_local(request)
        from skills.stream_chat import chat_activo, desconectar_multiplataforma

        est = desconectar_multiplataforma()
        return {"ok": True, "activo": bool(chat_activo()), "mensaje": "Chat desconectado", **est}

    @app.get("/overlay/chat", response_class=HTMLResponse, include_in_schema=False)
    def overlay_chat_html() -> HTMLResponse:
        html_chat = """<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Atenea · Chat OBS</title>
<style>
  :root {
    --bg: #080A0F;
    --glass: rgba(12, 15, 23, 0.72);
    --glass-soft: rgba(12, 15, 23, 0.44);
    --line: rgba(255, 255, 255, 0.08);
    --line-strong: rgba(255, 255, 255, 0.14);
    --ink: #F3F6FB;
    --ink-soft: #DCE3F0;
    --muted: #7C879C;
    --twitch: #9146FF;
    --kick: #53FC18;
    --tiktok: #FE2C55;
    --accent: #38BDF8;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body {
    height: 100%;
    background: var(--bg);
    color: var(--ink);
    font-family: "Inter", "Segoe UI Variable Text", system-ui, -apple-system, sans-serif;
    -webkit-font-smoothing: antialiased;
    overflow: hidden;
  }
  body.transparent, body.glass { background: transparent; }

  .shell {
    display: flex;
    flex-direction: column;
    height: 100%;
    position: relative;
  }
  body.glass .shell {
    background: rgba(8, 10, 16, var(--bg-alpha, 0.34));
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-radius: 12px;
    overflow: hidden;
  }
  body.transparent .shell {
    background: transparent;
    border: 0;
    border-radius: 0;
  }

  /* ---- Header minimalista (visible en el dock por defecto; oculto en ?transparent=1 salvo ?bar=1) ---- */
  .bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding: 8px 11px;
    background: rgba(10, 12, 19, 0.82);
    backdrop-filter: blur(14px);
    -webkit-backdrop-filter: blur(14px);
    border-bottom: 1px solid var(--line);
    min-height: 38px;
    z-index: 20;
    transition: background .2s ease, border-color .2s ease;
  }
  body.transparent .bar {
    display: none;
    background: transparent;
    backdrop-filter: none;
    -webkit-backdrop-filter: none;
    border-bottom-color: transparent;
    padding: 8px 10px 4px;
  }
  body.show-bar .bar { display: flex; }
  body.nobar .bar { display: none; }

  .live-strip {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
    min-width: 0;
  }

  .live-badge {
    display: none;
    align-items: center;
    gap: 5px;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: #FCA5A5;
    padding: 3px 7px;
    border-radius: 999px;
    background: rgba(239, 68, 68, 0.16);
    border: 1px solid rgba(239, 68, 68, 0.34);
  }
  .live-badge.on { display: inline-flex; }
  .live-dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: #EF4444;
    box-shadow: 0 0 8px #EF4444;
    animation: pulseLive 1.6s ease-in-out infinite;
  }
  @keyframes pulseLive {
    0%, 100% { opacity: 1; transform: scale(1); }
    50% { opacity: 0.45; transform: scale(0.82); }
  }

  .plat-chip {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 3px 8px;
    border-radius: 999px;
    font-size: 11px;
    font-weight: 500;
    color: var(--muted);
    background: rgba(255, 255, 255, 0.04);
    border: 1px solid transparent;
    cursor: pointer;
    transition: all .18s ease;
    max-width: 145px;
  }
  body.transparent .plat-chip {
    background: rgba(8, 10, 16, 0.56);
    backdrop-filter: blur(10px);
    -webkit-backdrop-filter: blur(10px);
    border-color: rgba(255, 255, 255, 0.09);
  }
  .plat-chip:hover {
    background: rgba(255, 255, 255, 0.09);
    color: var(--ink);
  }
  .plat-chip svg { width: 12px; height: 12px; flex-shrink: 0; opacity: 0.55; transition: opacity .18s ease; }
  .plat-chip .name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .plat-chip .dot {
    width: 5px;
    height: 5px;
    border-radius: 50%;
    background: currentColor;
    opacity: 0.4;
    flex-shrink: 0;
  }

  /* Estados de cada plataforma */
  .plat-chip.is-live { color: #FFFFFF; }
  .plat-chip.is-live svg { opacity: 1; }
  .plat-chip.is-live .dot { opacity: 1; animation: pulseLive 1.6s ease-in-out infinite; }
  .plat-chip.twitch.is-live {
    background: rgba(145, 70, 255, 0.18);
    border-color: rgba(145, 70, 255, 0.44);
  }
  .plat-chip.twitch.is-live .dot { background: var(--twitch); box-shadow: 0 0 7px var(--twitch); }
  .plat-chip.kick.is-live {
    background: rgba(83, 252, 24, 0.13);
    border-color: rgba(83, 252, 24, 0.38);
  }
  .plat-chip.kick.is-live .dot { background: var(--kick); box-shadow: 0 0 7px var(--kick); }
  .plat-chip.tiktok.is-live {
    background: rgba(254, 44, 85, 0.16);
    border-color: rgba(254, 44, 85, 0.42);
  }
  .plat-chip.tiktok.is-live .dot { background: var(--tiktok); box-shadow: 0 0 7px var(--tiktok); }

  .plat-chip.is-conn { color: var(--ink-soft); border-color: var(--line); }
  .plat-chip.is-conn svg { opacity: 0.92; }
  .plat-chip.twitch.is-conn .dot { background: var(--twitch); opacity: 0.78; }
  .plat-chip.kick.is-conn .dot { background: var(--kick); opacity: 0.78; }
  .plat-chip.tiktok.is-conn .dot { background: var(--tiktok); opacity: 0.78; }

  .plat-chip.is-hidden { display: none; }

  .empty-chip {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 3px 9px;
    border-radius: 999px;
    font-size: 11px;
    color: var(--muted);
    background: rgba(255, 255, 255, 0.04);
    border: 1px dashed rgba(255, 255, 255, 0.14);
    cursor: pointer;
    transition: all .18s ease;
  }
  .empty-chip:hover { color: var(--ink); border-color: rgba(56, 189, 248, 0.45); background: rgba(56, 189, 248, 0.1); }

  /* Botones discretos a la derecha */
  .actions {
    display: flex;
    align-items: center;
    gap: 4px;
    flex-shrink: 0;
  }
  body.transparent .actions { opacity: 0.16; transition: opacity .2s ease; }
  body.transparent .bar:hover .actions,
  body.transparent .actions.open { opacity: 1; }

  .icon-btn {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    height: 26px;
    padding: 0 8px;
    border-radius: 8px;
    border: 1px solid transparent;
    background: transparent;
    color: var(--muted);
    font-size: 11px;
    font-weight: 500;
    cursor: pointer;
    transition: all .16s ease;
  }
  .icon-btn:hover { color: var(--ink); background: rgba(255, 255, 255, 0.08); }
  .icon-btn.connected {
    color: #A7F3D0;
    background: rgba(16, 185, 129, 0.14);
    border-color: rgba(52, 211, 153, 0.30);
  }
  .icon-btn.active {
    color: #E0F2FE;
    background: rgba(56, 189, 248, 0.16);
    border-color: rgba(56, 189, 248, 0.32);
  }
  .icon-btn svg { width: 13px; height: 13px; }

  /* ---- Panel deslizable de conexión directa (inline desde OBS) ---- */
  .drawer-wrap {
    display: grid;
    grid-template-rows: 0fr;
    transition: grid-template-rows 240ms cubic-bezier(0.16, 1, 0.3, 1);
    z-index: 18;
  }
  .drawer-wrap.open { grid-template-rows: 1fr; }
  .drawer-clip { overflow: hidden; }
  .drawer {
    padding: 10px 12px 11px;
    background: rgba(11, 14, 22, 0.94);
    backdrop-filter: blur(18px);
    -webkit-backdrop-filter: blur(18px);
    border-bottom: 1px solid var(--line-strong);
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .field-row {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 5px 9px;
    border-radius: 9px;
    background: rgba(255, 255, 255, 0.04);
    border: 1px solid var(--line);
    transition: border-color .16s ease, background .16s ease;
  }
  .field-row:focus-within {
    border-color: rgba(56, 189, 248, 0.45);
    background: rgba(255, 255, 255, 0.06);
  }
  .field-row svg { width: 14px; height: 14px; flex-shrink: 0; }
  .field-row input {
    flex: 1;
    min-width: 0;
    background: transparent;
    border: 0;
    outline: 0;
    color: var(--ink);
    font-size: 12px;
    font-family: inherit;
  }
  .field-row input::placeholder { color: #5F6A80; }
  .field-st {
    font-size: 10px;
    color: var(--muted);
    white-space: nowrap;
  }
  .field-st.live { color: #4ADE80; font-weight: 600; }
  .field-st.conn { color: #7DD3FC; }

  .drawer-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    padding-top: 2px;
  }
  .btn-row { display: flex; align-items: center; gap: 6px; }
  .btn {
    border: 1px solid var(--line-strong);
    background: rgba(255, 255, 255, 0.06);
    color: var(--ink-soft);
    font-size: 11.5px;
    font-weight: 600;
    padding: 5px 11px;
    border-radius: 8px;
    cursor: pointer;
    transition: all .16s ease;
  }
  .btn:hover { background: rgba(255, 255, 255, 0.12); color: #FFF; }
  .btn:disabled { opacity: 0.5; cursor: wait; }
  .btn.primary {
    background: linear-gradient(135deg, rgba(56, 189, 248, 0.32), rgba(129, 140, 248, 0.34));
    border-color: rgba(56, 189, 248, 0.48);
    color: #FFFFFF;
  }
  .btn.primary:hover { filter: brightness(1.15); }
  .btn.danger {
    background: rgba(244, 63, 94, 0.14);
    border-color: rgba(244, 63, 94, 0.3);
    color: #FDA4AF;
  }
  .btn.danger:hover { background: rgba(244, 63, 94, 0.24); }
  .drawer-msg {
    font-size: 11px;
    color: #7DD3FC;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  /* ---- Feed minimalista ---- */
  .feed {
    flex: 1;
    overflow-y: auto;
    padding: 8px 10px 10px;
    display: flex;
    flex-direction: column;
    gap: 3px;
    mask-image: linear-gradient(to bottom, transparent 0%, #000 18px, #000 100%);
    -webkit-mask-image: linear-gradient(to bottom, transparent 0%, #000 18px, #000 100%);
  }
  .feed::-webkit-scrollbar { width: 4px; }
  .feed::-webkit-scrollbar-thumb { background: rgba(255, 255, 255, 0.12); border-radius: 99px; }
  body.transparent .feed::-webkit-scrollbar { width: 0; }

  .msg {
    padding: 4px 8px;
    border-radius: 8px;
    line-height: 1.42;
    font-size: 13.5px;
    word-break: break-word;
    animation: msgIn 220ms cubic-bezier(0.16, 1, 0.3, 1);
    transition: background .15s ease;
  }
  .msg:hover { background: rgba(255, 255, 255, 0.04); }
  body.transparent .msg {
    background: rgba(8, 10, 16, var(--bg-alpha, 0.44));
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    padding: 5px 10px;
    margin-bottom: 2px;
    text-shadow: 0 1px 2px rgba(0, 0, 0, 0.85);
  }
  body.glass .msg {
    text-shadow: 0 1px 3px rgba(0, 0, 0, 0.9), 0 0 8px rgba(0, 0, 0, 0.45);
  }
  .msg.entrada { opacity: 0.78; font-size: 12px; }

  /* ---- Tarjetas destacadas para seguidores y donaciones (no se pierden en el chat) ---- */
  .msg.alert-card {
    padding: 8px 11px;
    margin: 6px 0 10px 0;
    border-radius: 11px;
    position: relative;
    z-index: 1;
    overflow: hidden;
    animation: alertPop 340ms cubic-bezier(0.16, 1, 0.3, 1);
  }
  .msg.alert-follow {
    background: linear-gradient(135deg, rgba(16, 185, 129, 0.26), rgba(56, 189, 248, 0.16));
    border: 1px solid rgba(52, 211, 153, 0.55);
    border-left: 3.5px solid #34D399;
    box-shadow: 0 4px 16px rgba(16, 185, 129, 0.18);
  }
  .msg.alert-donation {
    background: linear-gradient(135deg, rgba(245, 158, 11, 0.32), rgba(234, 88, 12, 0.20));
    border: 1px solid rgba(251, 191, 36, 0.65);
    border-left: 3.5px solid #FBBF24;
    box-shadow: 0 5px 20px rgba(245, 158, 11, 0.26);
  }
  .alert-head {
    display: flex;
    align-items: center;
    gap: 6px;
    margin-bottom: 3px;
    flex-wrap: wrap;
  }
  .alert-tag {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    font-size: 10px;
    font-weight: 800;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    padding: 2px 7px;
    border-radius: 999px;
  }
  .alert-follow .alert-tag {
    background: rgba(16, 185, 129, 0.34);
    color: #A7F3D0;
    border: 1px solid rgba(52, 211, 153, 0.45);
  }
  .alert-donation .alert-tag {
    background: rgba(245, 158, 11, 0.38);
    color: #FEF08A;
    border: 1px solid rgba(251, 191, 36, 0.55);
  }
  .alert-val {
    font-size: 11px;
    font-weight: 700;
    color: #FDE68A;
    background: rgba(0, 0, 0, 0.32);
    padding: 1px 7px;
    border-radius: 999px;
    margin-left: auto;
  }
  .alert-body {
    font-size: 13.5px;
    line-height: 1.38;
    color: #FFFFFF;
    font-weight: 500;
    text-shadow: 0 1px 3px rgba(0, 0, 0, 0.9);
    word-break: break-word;
    overflow-wrap: break-word;
    white-space: normal;
  }
  .alert-body .user { font-weight: 800; color: #FFFFFF !important; }
  @keyframes alertPop {
    0% { opacity: 0; transform: translateY(8px) scale(0.96); }
    100% { opacity: 1; transform: translateY(0) scale(1); }
  }

  /* ---- Banner fijo superior para que el último seguidor/donación nunca pase desapercibido ---- */
  .alert-spotlight {
    display: none;
    align-items: center;
    gap: 8px;
    margin: 8px 10px 2px;
    padding: 8px 11px;
    border-radius: 11px;
    z-index: 15;
    box-shadow: 0 6px 22px rgba(0, 0, 0, 0.45);
    animation: alertPop 300ms cubic-bezier(0.16, 1, 0.3, 1);
  }
  .alert-spotlight.visible { display: flex; }
  .alert-spotlight.follow {
    background: linear-gradient(135deg, rgba(16, 185, 129, 0.36), rgba(14, 116, 144, 0.30));
    border: 1px solid rgba(52, 211, 153, 0.65);
  }
  .alert-spotlight.donation {
    background: linear-gradient(135deg, rgba(245, 158, 11, 0.42), rgba(217, 119, 6, 0.30));
    border: 1px solid rgba(251, 191, 36, 0.78);
  }
  .spot-content { min-width: 0; flex: 1; }
  .spot-title {
    font-size: 10px;
    font-weight: 800;
    letter-spacing: 0.07em;
    text-transform: uppercase;
    opacity: 0.95;
    margin-bottom: 1px;
  }
  .alert-spotlight.follow .spot-title { color: #A7F3D0; }
  .alert-spotlight.donation .spot-title { color: #FEF08A; }
  .spot-text {
    font-size: 13px;
    font-weight: 650;
    color: #FFFFFF;
    line-height: 1.3;
    word-break: break-word;
    text-shadow: 0 1px 3px rgba(0, 0, 0, 0.9);
  }
  @keyframes msgIn {
    from { opacity: 0; transform: translateY(6px); }
    to { opacity: 1; transform: translateY(0); }
  }

  .p-ico {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 14px;
    height: 14px;
    margin-right: 6px;
    vertical-align: -2px;
    opacity: 0.92;
  }
  .p-ico svg { width: 13px; height: 13px; }
  .user {
    font-weight: 650;
    margin-right: 6px;
    letter-spacing: -0.01em;
  }
  .text { color: var(--ink-soft); font-weight: 400; }

  .empty {
    margin: auto;
    text-align: center;
    color: var(--muted);
    font-size: 12px;
    padding: 20px 14px;
    opacity: 0.78;
  }

  /* Aviso discreto de entrada (TikTok JoinEvent) */
  .join-bar {
    display: none;
    align-items: center;
    gap: 6px;
    margin: 0 10px 8px;
    padding: 4px 10px;
    border-radius: 999px;
    background: rgba(8, 10, 16, 0.42);
    border: 1px solid rgba(255, 255, 255, 0.08);
    font-size: 11.5px;
    line-height: 1.25;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    text-shadow: 0 1px 2px rgba(0, 0, 0, 0.85);
    transition: opacity .35s ease;
  }
  .join-bar.visible { display: flex; animation: msgIn .22s ease; }
  .join-user { font-weight: 600; }
  .join-text { color: var(--muted); }
</style>
</head>
<body>
<div class="shell">
  <div class="bar">
    <div id="live-strip" class="live-strip">
      <span id="live-badge" class="live-badge"><span class="live-dot"></span>LIVE</span>
      <button id="p-twitch" type="button" class="plat-chip twitch is-hidden" onclick="toggleDrawer(true, 'in-twitch')"></button>
      <button id="p-kick" type="button" class="plat-chip kick is-hidden" onclick="toggleDrawer(true, 'in-kick')"></button>
      <button id="p-tiktok" type="button" class="plat-chip tiktok is-hidden" onclick="toggleDrawer(true, 'in-tiktok')"></button>
      <button id="p-empty" type="button" class="empty-chip" onclick="toggleDrawer(true, 'in-twitch')">Conectar plataformas…</button>
    </div>
    <div id="actions" class="actions">
      <button id="btn-connect" type="button" class="icon-btn" title="Conectar plataformas" onclick="toggleDrawer()">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22v-5"/><path d="M9 8V2"/><path d="M15 8V2"/><path d="M18 8v5a4 4 0 0 1-4 4h-4a4 4 0 0 1-4-4V8Z"/></svg>
        <span>Conectar</span>
      </button>
    </div>
  </div>

  <div id="drawer-wrap" class="drawer-wrap">
    <div class="drawer-clip">
      <form id="connect-form" class="drawer" onsubmit="guardarYConectar(event)">
        <div class="field-row">
          <svg viewBox="0 0 24 24" fill="#9146FF"><path d="M4.265 3 3 6.236v13.223h4.502V21l2.531.85 2.392-2.391h3.658l4.923-4.924V3H4.265zm15.052 10.691-2.813 2.814h-4.502l-2.391 2.391v-2.391H5.813V4.688h13.504v9.003zm-2.813-5.768v4.923h-1.688V7.923h1.688zm-4.502 0v4.923h-1.688V7.923h1.688z"/></svg>
          <input id="in-twitch" type="text" placeholder="Canal de Twitch (sin #)" autocomplete="off" />
          <span id="st-twitch" class="field-st"></span>
        </div>
        <div class="field-row">
          <svg viewBox="0 0 24 24" fill="#53FC18"><path d="M4 3h5.2v6.1L14.5 3H20l-6.3 7.6L20.5 21h-5.6l-5.7-7.1V21H4V3z"/></svg>
          <input id="in-kick" type="text" placeholder="Usuario de Kick" autocomplete="off" />
          <span id="st-kick" class="field-st"></span>
        </div>
        <div class="field-row">
          <svg viewBox="0 0 24 24" fill="#FE2C55"><path d="M19.59 6.69a4.83 4.83 0 0 1-3.77-4.25V2h-3.45v13.67a2.89 2.89 0 0 1-5.2 1.74 2.89 2.89 0 0 1 2.31-4.64 2.93 2.93 0 0 1 .88.13V9.4a6.84 6.84 0 0 0-1-.05A6.33 6.33 0 0 0 5 20.1a6.34 6.34 0 0 0 10.86-4.43v-7a8.16 8.16 0 0 0 4.77 1.52v-3.4a4.85 4.85 0 0 1-1-.1z"/></svg>
          <input id="in-tiktok" type="text" placeholder="Usuario de TikTok (sin @)" autocomplete="off" />
          <span id="st-tiktok" class="field-st"></span>
        </div>
        <div class="drawer-foot">
          <span id="drawer-msg" class="drawer-msg"></span>
          <div class="btn-row">
            <button id="btn-disc" type="button" class="btn danger" onclick="desconectarTodo()">Desconectar</button>
            <button id="btn-save" type="submit" class="btn primary">Conectar</button>
          </div>
        </div>
      </form>
    </div>
  </div>

  <div id="alert-spotlight" class="alert-spotlight"></div>
  <div id="feed" class="feed"><div class="empty">Sin mensajes todavía</div></div>
  <div id="join-bar" class="join-bar"></div>
</div>
<script>
  const qp = new URLSearchParams(location.search);
  if (qp.get("dock") === "1") {
    document.body.classList.add("dock", "show-bar");
  }
  if (qp.get("glass") === "1") document.body.classList.add("glass");
  if (qp.get("transparent") === "1") document.body.classList.add("transparent");
  if (qp.get("bar") === "1") document.body.classList.add("show-bar");
  if (qp.get("nobar") === "1") {
    document.body.classList.remove("show-bar");
    document.body.classList.add("nobar");
  }
  const op = parseFloat(qp.get("opacity"));
  if (!Number.isNaN(op) && op >= 0 && op <= 1) {
    document.documentElement.style.setProperty("--bg-alpha", String(op));
  }

  const ICONS = {
    twitch: '<svg viewBox="0 0 24 24" fill="#9146FF"><path d="M4.265 3 3 6.236v13.223h4.502V21l2.531.85 2.392-2.391h3.658l4.923-4.924V3H4.265zm15.052 10.691-2.813 2.814h-4.502l-2.391 2.391v-2.391H5.813V4.688h13.504v9.003zm-2.813-5.768v4.923h-1.688V7.923h1.688zm-4.502 0v4.923h-1.688V7.923h1.688z"/></svg>',
    kick:   '<svg viewBox="0 0 24 24" fill="#53FC18"><path d="M4 3h5.2v6.1L14.5 3H20l-6.3 7.6L20.5 21h-5.6l-5.7-7.1V21H4V3z"/></svg>',
    tiktok: '<svg viewBox="0 0 24 24" fill="#FE2C55"><path d="M19.59 6.69a4.83 4.83 0 0 1-3.77-4.25V2h-3.45v13.67a2.89 2.89 0 0 1-5.2 1.74 2.89 2.89 0 0 1 2.31-4.64 2.93 2.93 0 0 1 .88.13V9.4a6.84 6.84 0 0 0-1-.05A6.33 6.33 0 0 0 5 20.1a6.34 6.34 0 0 0 10.86-4.43v-7a8.16 8.16 0 0 0 4.77 1.52v-3.4a4.85 4.85 0 0 1-1-.1z"/></svg>',
    panel:  '<svg viewBox="0 0 24 24" fill="#38BDF8"><circle cx="12" cy="12" r="7"/></svg>'
  };

  let ultimoId = 0;
  let primerSondeo = true;
  let joinTimer = null;
  let spotTimer = null;
  const spotQueue = [];
  let spotBusy = false;
  let drawerOpen = false;
  let inputsLoaded = false;

  const feed = document.getElementById("feed");
  const alertSpotlight = document.getElementById("alert-spotlight");
  const joinBar = document.getElementById("join-bar");
  const drawerWrap = document.getElementById("drawer-wrap");
  const btnConnect = document.getElementById("btn-connect");
  const actionsEl = document.getElementById("actions");
  const drawerMsg = document.getElementById("drawer-msg");
  const liveBadge = document.getElementById("live-badge");
  const emptyChip = document.getElementById("p-empty");

  function esc(s) {
    return String(s || "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
  }

  function colorPorUsuario(usuario, plat) {
    const str = String(plat || "") + ":" + String(usuario || "").trim().toLowerCase();
    let h = 2166136261;
    for (let i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 16777619); }
    return "hsl(" + (Math.abs(h) % 360) + ", 80%, 74%)";
  }

  function toggleDrawer(forceOpen, focusId) {
    drawerOpen = (typeof forceOpen === "boolean") ? forceOpen : !drawerOpen;
    drawerWrap.classList.toggle("open", drawerOpen);
    btnConnect.classList.toggle("active", drawerOpen);
    actionsEl.classList.toggle("open", drawerOpen);
    if (drawerOpen && focusId) {
      setTimeout(() => { document.getElementById(focusId)?.focus(); }, 120);
    }
  }

  function setDrawerFeedback(text, isErr) {
    drawerMsg.textContent = text || "";
    drawerMsg.style.color = isErr ? "#FDA4AF" : "#7DD3FC";
  }

  async function guardarYConectar(ev) {
    if (ev) ev.preventDefault();
    const btn = document.getElementById("btn-save");
    btn.disabled = true;
    setDrawerFeedback("Conectando…", false);
    try {
      const r = await fetch("/overlay/chat/conectar", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          twitch: document.getElementById("in-twitch").value.trim(),
          kick: document.getElementById("in-kick").value.trim(),
          tiktok: document.getElementById("in-tiktok").value.trim(),
        }),
      });
      const d = await r.json();
      if (!r.ok || !d.ok) throw new Error(d.detail || d.mensaje || "Error al conectar");
      setDrawerFeedback(d.mensaje || "Conectado", false);
      actualizarEstados(d.estados || {}, d.canales || {}, false);
      setTimeout(() => { toggleDrawer(false); setDrawerFeedback(""); }, 750);
    } catch (err) {
      setDrawerFeedback(err.message || "No se pudo conectar", true);
    } finally {
      btn.disabled = false;
    }
  }

  async function desconectarTodo() {
    const btn = document.getElementById("btn-disc");
    btn.disabled = true;
    try {
      const r = await fetch("/overlay/chat/desconectar", { method: "POST" });
      const d = await r.json();
      setDrawerFeedback(d.mensaje || "Desconectado", false);
      actualizarEstados(d.estados || {}, d.canales || {}, false);
    } catch (_) {
      setDrawerFeedback("Error al desconectar", true);
    } finally {
      btn.disabled = false;
    }
  }

  function actualizarEstados(est, can, obsLive) {
    let anyLive = !!obsLive;
    let anyConfigured = false;
    const isTransp = document.body.classList.contains("transparent");

    if (!inputsLoaded) {
      ["twitch", "kick", "tiktok"].forEach(p => {
        const inp = document.getElementById("in-" + p);
        if (inp && !inp.value && can[p]) inp.value = can[p];
      });
      inputsLoaded = true;
    }

    const activeCount = ["twitch", "kick", "tiktok"].filter(p => {
      const s = String(est[p] || "").toLowerCase();
      return s === "en vivo" || s === "conectado" || s === "reconectando" || !!can[p];
    }).length;

    ["twitch", "kick", "tiktok"].forEach(p => {
      const el = document.getElementById("p-" + p);
      const stEl = document.getElementById("st-" + p);
      const rawSt = String(est[p] || "desconectado").toLowerCase();
      const chName = String(can[p] || "").trim();
      const isLive = rawSt === "en vivo";
      const isConn = rawSt === "conectado" || rawSt === "reconectando";
      if (isLive) anyLive = true;
      if (chName || isLive || isConn) anyConfigured = true;

      if (stEl) {
        stEl.className = "field-st" + (isLive ? " live" : isConn ? " conn" : "");
        stEl.textContent = isLive ? "En vivo" : isConn ? "Conectado" : (chName ? (rawSt === "offline" ? "Offline" : "Listo") : "");
      }
      if (!el) return;
      // En modo transparente mostrar únicamente las apps conectadas/en vivo; en dock mostrar las configuradas
      const showChip = isTransp ? (isLive || isConn) : (!!chName || isLive || isConn);
      el.className = "plat-chip " + p + (isLive ? " is-live" : isConn ? " is-conn" : "") + (showChip ? "" : " is-hidden");
      const label = chName || (p.charAt(0).toUpperCase() + p.slice(1));
      el.innerHTML = ICONS[p] + '<span class="name">' + esc(label) + '</span>' + ((isLive || isConn) ? '<span class="dot"></span>' : '');
      el.title = p.toUpperCase() + " · " + (rawSt || "desconectado");
    });

    const connectedCount = ["twitch", "kick", "tiktok"].filter(p => {
      const s = String(est[p] || "").toLowerCase();
      return s === "en vivo" || s === "conectado" || s === "reconectando";
    }).length;
    liveBadge.classList.toggle("on", anyLive);
    emptyChip.style.display = (!anyConfigured && !isTransp) ? "inline-flex" : "none";
    btnConnect.classList.toggle("connected", connectedCount > 0 && !drawerOpen);
    btnConnect.querySelector("span").textContent =
      connectedCount > 0 ? "Conectado" : (activeCount > 0 ? "Canales" : "Conectar");
  }

  function etiquetaAlerta(tipo, meta) {
    const cat = String((meta && meta.categoria) || "").toLowerCase();
    if (tipo === "seguidor") {
      if (cat === "raid") return "⚡ RAID";
      return "★ NUEVO SEGUIDOR";
    }
    if (cat === "bits") return "💎 BITS";
    if (cat === "suscripcion") return "⭐ SUSCRIPCIÓN";
    if (cat === "kicks") return "💚 KICKS";
    if (cat === "regalo" || tipo === "regalo") return "🎁 REGALO";
    return "💛 DONACIÓN";
  }

  function encolarSpotlight(m, ico) {
    spotQueue.push({ m, ico });
    if (!spotBusy) mostrarSiguienteSpotlight();
  }

  function mostrarSiguienteSpotlight() {
    if (!alertSpotlight || !spotQueue.length) {
      spotBusy = false;
      if (alertSpotlight) alertSpotlight.className = "alert-spotlight";
      return;
    }
    spotBusy = true;
    const { m, ico } = spotQueue.shift();
    const tipo = (m.tipo || "").toLowerCase();
    const esFollow = tipo === "seguidor";
    const badge = etiquetaAlerta(tipo, m.meta);
    const val = (m.meta && m.meta.valor) ? (" · " + m.meta.valor) : "";
    alertSpotlight.className = "alert-spotlight visible " + (esFollow ? "follow" : "donation");
    alertSpotlight.innerHTML =
      '<span class="p-ico" style="width:18px;height:18px;margin-right:2px">' + ico + '</span>' +
      '<div class="spot-content">' +
        '<div class="spot-title">' + esc(badge + val) + '</div>' +
        '<div class="spot-text">' + esc(m.usuario) + ' ' + esc(m.texto) + '</div>' +
      '</div>';
    if (spotTimer) clearTimeout(spotTimer);
    spotTimer = setTimeout(() => {
      alertSpotlight.className = "alert-spotlight";
      setTimeout(mostrarSiguienteSpotlight, 260);
    }, 12000);
  }

  async function sondear() {
    try {
      const r = await fetch("/overlay/chat/mensajes?desde_id=" + ultimoId, { cache: "no-store" });
      if (!r.ok) return;
      const d = await r.json();
      actualizarEstados(d.estados || {}, d.canales || {}, !!d.obs_transmitiendo);

      const msgs = d.mensajes || [];
      if (msgs.length) {
        const nearBottom = (feed.scrollHeight - feed.scrollTop - feed.clientHeight) < 60;
        let huboComentarios = false;
        for (const m of msgs) {
          ultimoId = Math.max(ultimoId, m.id || 0);
          const plat = (m.plataforma || "panel").toLowerCase();
          const tipo = (m.tipo || "mensaje").toLowerCase();
          const colorUsuario = m.color_usuario || colorPorUsuario(m.usuario, plat);
          const ico = ICONS[plat] || ICONS.panel;

          if (tipo === "entrada") {
            joinBar.className = "join-bar visible";
            joinBar.style.opacity = "1";
            joinBar.innerHTML =
              '<span class="p-ico" style="margin-right:2px">' + ico + '</span>' +
              '<span class="join-user" style="color:' + esc(colorUsuario) + '">' + esc(m.usuario) + '</span>' +
              '<span class="join-text">' + esc(m.texto || "se unió") + '</span>';
            if (joinTimer) clearTimeout(joinTimer);
            joinTimer = setTimeout(() => { joinBar.style.opacity = "0"; }, 5000);
            continue;
          }

          const empty = feed.querySelector(".empty");
          if (empty) empty.remove();
          const div = document.createElement("div");

          if (tipo === "seguidor" || tipo === "donacion" || tipo === "regalo") {
            const esFollow = tipo === "seguidor";
            const badge = etiquetaAlerta(tipo, m.meta);
            const valHtml = (m.meta && m.meta.valor)
              ? '<span class="alert-val">' + esc(m.meta.valor) + '</span>'
              : '';
            div.className = "msg alert-card " + (esFollow ? "alert-follow" : "alert-donation");
            div.innerHTML =
              '<div class="alert-head">' +
                '<span class="p-ico" style="margin-right:0">' + ico + '</span>' +
                '<span class="alert-tag">' + esc(badge) + '</span>' +
                valHtml +
              '</div>' +
              '<div class="alert-body">' +
                '<span class="user">' + esc(m.usuario) + '</span>' +
                '<span class="text">' + esc(m.texto) + '</span>' +
              '</div>';
            const soloChat = !!(m.meta && m.meta.solo_chat) || plat === "tiktok";
            if (!primerSondeo && !soloChat) encolarSpotlight(m, ico);
          } else {
            div.className = "msg";
            div.innerHTML =
              '<span class="p-ico">' + ico + '</span>' +
              '<span class="user" style="color:' + esc(colorUsuario) + '">' + esc(m.usuario) + '</span>' +
              '<span class="text">' + esc(m.texto) + '</span>';
          }
          feed.appendChild(div);
          huboComentarios = true;
        }
        if (huboComentarios) {
          while (feed.children.length > 80) feed.removeChild(feed.firstChild);
          if (nearBottom) feed.scrollTop = feed.scrollHeight;
        }
      }
      primerSondeo = false;
    } catch (_) {}
  }

  sondear();
  setInterval(sondear, 900);
</script>
</body>
</html>"""
        return HTMLResponse(content=html_chat)

    @app.get("/overlay/avatar", response_class=HTMLResponse, include_in_schema=False)
    def overlay_avatar_html() -> HTMLResponse:
        return HTMLResponse(
            content="<h3>Overlay 2D retirado: usa atenea-overlay.exe (3D nativo).</h3>",
            status_code=410,
        )

    _director_estado: dict[str, Any] = {
        "seq": 0,
        "emocion": "serena",
        "intensidad": 0.55,
        "gesto": "",
        "mirada": "camara",
        "efecto": "",
        "ts": 0.0,
    }
    _RE_DIR_EMO = re.compile(r"\[emocion:\s*([A-Za-zÁÉÍÓÚáéíóúÑñ_]+)(?::\s*([0-9.]+))?\s*\]", re.IGNORECASE)
    _RE_DIR_GESTO = re.compile(r"\[gesto:\s*([A-Za-zÁÉÍÓÚáéíóúÑñ_]+)\s*\]", re.IGNORECASE)
    _RE_DIR_MIRADA = re.compile(r"\[mirada:\s*([A-Za-zÁÉÍÓÚáéíóúÑñ_]+)\s*\]", re.IGNORECASE)
    _RE_DIR_EFECTO = re.compile(r"\[efecto:\s*([A-Za-zÁÉÍÓÚáéíóúÑñ_]+)(?::\s*([0-9.]+))?\s*\]", re.IGNORECASE)
    _RE_LIBRE_SPOTIFY_PLAY = re.compile(r"\[spotify_play:\s*([^\]]+?)\s*\]", re.IGNORECASE)
    _RE_LIBRE_SPOTIFY_COLA = re.compile(r"\[spotify_cola:\s*([^\]]+?)\s*\]", re.IGNORECASE)
    _RE_LIBRE_YOUTUBE_PLAY = re.compile(r"\[youtube_play:\s*([^\]]+?)\s*\]", re.IGNORECASE)
    _RE_PERMISO_MUSICA = re.compile(
        r"\b(spotify|m[uú]sica|canci[oó]n|rola|tema|cola|playlist|reproduc\w*|pon(?:me|er|la|lo)?|agrega\w*|elige|escoge|libre\s+albedr[ií]o|tu\s+elecci[oó]n)\b",
        re.IGNORECASE,
    )
    _RE_PERMISO_YOUTUBE = re.compile(
        r"\b(youtube|yt|v[ií]deo)\b",
        re.IGNORECASE,
    )
    _RE_CANCION_CON_ARTISTA_RESP = re.compile(
        r'["«“]([^"»”\n]{2,90})["»”]\s+(?:de|del|by)\s+([A-ZÁÉÍÓÚÑ0-9][^,.;!?\n()]{1,60})',
    )
    _RE_ENTRECOMILLADO_RESP = re.compile(r'["«“]([^"»”\n]{2,110})["»”]')

    def _norm_ascii(s: str) -> str:
        import unicodedata as _ud
        return "".join(c for c in _ud.normalize("NFD", str(s or "").strip().lower()) if not _ud.combining(c))

    def _registrar_directivas_avatar(texto_crudo: str, emocion_fallback: str = "serena") -> None:
        raw = str(texto_crudo or "")
        m_emo = _RE_DIR_EMO.search(raw)
        m_ges = _RE_DIR_GESTO.search(raw)
        m_mir = _RE_DIR_MIRADA.search(raw)
        m_efe = _RE_DIR_EFECTO.search(raw)
        emo = _norm_ascii(m_emo.group(1) if m_emo else str(emocion_fallback or "serena"))
        try:
            intens = float(m_emo.group(2)) if (m_emo and m_emo.group(2)) else 0.7
        except Exception:
            intens = 0.7
        intens = max(0.1, min(1.0, intens))
        gesto = _norm_ascii(m_ges.group(1)) if m_ges else ""
        mirada = _norm_ascii(m_mir.group(1)) if m_mir else "camara"
        efecto = _norm_ascii(m_efe.group(1)) if m_efe else ""
        if not gesto:
            low = raw.lower()
            if re.search(r"\b(hola|qué onda|que onda|buenas|hey|qué tal|que tal|adiós|adios|bye)\b", low):
                gesto = "saludo"
            elif re.search(r"\b(no sé|no se|quién sabe|quien sabe|ni idea|quizá|quiza)\b", low):
                gesto = "encoger"
            elif re.search(r"\b(nel|para nada|nunca|tampoco|negativo)\b", low):
                gesto = "negar"
            elif re.search(r"\b(claro|órale|orale|va que va|por supuesto|exacto|simón|simon|hecho)\b", low):
                gesto = "asentir"
            elif "?" in low:
                gesto = "explicar"
        _director_estado["seq"] = int(_director_estado.get("seq", 0)) + 1
        _director_estado["emocion"] = emo
        _director_estado["intensidad"] = round(intens, 2)
        _director_estado["gesto"] = gesto
        _director_estado["mirada"] = mirada
        _director_estado["efecto"] = efecto
        _director_estado["texto"] = raw[:2400]
        _director_estado["ts"] = time.time()

    def _ejecutar_acciones_libres_respuesta(texto_usuario: str, respuesta_cruda: str) -> None:
        """Ejecuta acciones de Plan Libertad (Spotify play/cola y YouTube) cuando Israel dio permiso.

        Acepta tanto marcas explícitas ([spotify_play:], [spotify_cola:], [youtube_play:])
        como respaldo natural cuando Atenea nombra la canción/video entre comillas en su respuesta.
        """
        try:
            cfg_libre = getattr(getattr(orch, "permisos", None), "config", None)
            if cfg_libre is None:
                return
            raw = str(respuesta_cruda or "")
            usr = str(texto_usuario or "")
            m_sp_play = _RE_LIBRE_SPOTIFY_PLAY.search(raw)
            m_sp_cola = _RE_LIBRE_SPOTIFY_COLA.search(raw)
            m_yt = _RE_LIBRE_YOUTUBE_PLAY.search(raw)

            def _parse_cancion_artista(payload: str) -> tuple[str, str]:
                partes = [p.strip(" \"'«»“”") for p in payload.split("|", 1)]
                if len(partes) == 2:
                    return partes[0], partes[1]
                return partes[0], ""

            # --- 1) YouTube ---
            yt_consulta = ""
            if m_yt and (_RE_PERMISO_YOUTUBE.search(usr) or _RE_PERMISO_MUSICA.search(usr)):
                yt_consulta = m_yt.group(1).strip(" \"'«»“”")
            elif _RE_PERMISO_YOUTUBE.search(usr) and re.search(
                r"\b(pon\w*|reproduc\w*|elige|escoge|abre|ver|libre\s+albedr[ií]o|tu\s+elecci[oó]n|quieras)\b",
                usr,
                re.IGNORECASE,
            ):
                m_q = _RE_ENTRECOMILLADO_RESP.search(raw)
                if m_q:
                    yt_consulta = m_q.group(1).strip(" \"'«»“”")

            if yt_consulta and cfg_libre.internet_habilitado:
                def _run_yt() -> None:
                    try:
                        from skills import youtube as youtube_skill
                        res = youtube_skill.control_youtube(
                            {"accion": "reproducir", "consulta": yt_consulta, "navegador": "edge"},
                            permisos=orch.permisos,
                        )
                        orch.auditar(
                            accion="control_youtube",
                            parametros={"accion": "reproducir", "consulta": yt_consulta, "libre": True},
                            nivel=1,
                            decision="aceptada",
                            resultado=str(res),
                        )
                    except Exception:
                        logger.warning("No se pudo ejecutar acción libre de YouTube", exc_info=True)
                threading.Thread(target=_run_yt, daemon=True, name="atenea-libre-youtube").start()
                return

            # --- 2) Spotify (reproducir ahora o agregar a la cola) ---
            cancion, artista, es_cola = "", "", False
            if (m_sp_play or m_sp_cola) and _RE_PERMISO_MUSICA.search(usr):
                es_cola = bool(m_sp_cola and not m_sp_play)
                payload = (m_sp_cola or m_sp_play).group(1)  # type: ignore[union-attr]
                cancion, artista = _parse_cancion_artista(payload)
            elif _RE_PERMISO_MUSICA.search(usr) and not _RE_PERMISO_YOUTUBE.search(usr):
                # Respaldo natural: Atenea nombró "Canción" de Artista (o "Canción") sin emitir la marca
                es_cola = bool(re.search(r"\b(?:a|en)\s+la\s+cola\b|\bencol", usr + " " + raw, re.IGNORECASE))
                m_ca = _RE_CANCION_CON_ARTISTA_RESP.search(raw)
                if m_ca:
                    cancion = m_ca.group(1).strip(" \"'«»“”")
                    artista = re.split(
                        r"\s+(?:as[ií]|para|pa'|que|con|(?:a|en)\s+la\s+cola|en\s+spotify|y\s+ya|ya\s+te)\b",
                        m_ca.group(2).strip(),
                        maxsplit=1,
                        flags=re.IGNORECASE,
                    )[0].strip(" ,.;:!?\"'")
                else:
                    m_c = _RE_ENTRECOMILLADO_RESP.search(raw)
                    if m_c:
                        cancion = m_c.group(1).strip(" \"'«»“”")

            if cancion and cfg_libre.spotify_habilitado and cfg_libre.internet_habilitado and cfg_libre.spotify_client_id:
                client_id = cfg_libre.spotify_client_id

                def _run_sp() -> None:
                    try:
                        if es_cola:
                            res = spotify_skill.agregar_cola(cancion, artista, client_id)
                        else:
                            res = spotify_skill.reproducir_cancion(cancion, artista, client_id)
                        orch.auditar(
                            accion="spotify_reproducir",
                            parametros={"cancion": cancion, "artista": artista, "cola": es_cola, "libre": True},
                            nivel=1,
                            decision="aceptada",
                            resultado=str(res),
                        )
                    except Exception:
                        logger.warning("No se pudo ejecutar acción libre de Spotify", exc_info=True)
                threading.Thread(target=_run_sp, daemon=True, name="atenea-libre-spotify").start()
        except Exception:
            logger.warning("Error procesando acciones libres de respuesta", exc_info=True)

    @app.get("/overlay/avatar/estado", include_in_schema=False)
    def overlay_avatar_estado() -> dict[str, Any]:
        """Estado en tiempo real (~30 Hz) para animaciones, emociones, director y lip-sync del avatar."""
        emocion = "serena"
        hablando_orbe = False
        pensando = False
        escuchando = False
        try:
            from core import estado_orbe

            est_orbe = estado_orbe.estado_para_panel()
            if isinstance(est_orbe, dict):
                emocion = str(est_orbe.get("clave") or est_orbe.get("emocion") or "serena").lower()
                hablando_orbe = bool(est_orbe.get("hablando", False))
                pensando = bool(est_orbe.get("pensando", False))
        except Exception:
            pass
        nivel_boca = 0.0
        hablando_tts = False
        vocal_boca = "sil"
        subtitulo_tts: dict[str, Any] = {"seq": 0, "texto": "", "duracion": 0.0, "activo": False}
        try:
            from app.voz import tts_local

            nivel_boca, hablando_tts, vocal_boca = tts_local.obtener_estado_boca_actual()
            if not hablando_tts:
                hablando_tts = bool(tts_local.esta_reproduciendo())
            subtitulo_tts = tts_local.obtener_subtitulo_actual()
        except Exception:
            pass
        hablando_final = bool(hablando_tts or hablando_orbe)
        escuchando = (time.time() - ultimo_evento_voz[0] < 3.5) and not hablando_final
        from core import estado_avatar as _ea_vrm
        _wardrobe_live = _ea_vrm.obtener_estado_armario() or _wardrobe_estado
        _cmd_avatar = _ea_vrm.obtener_comando_avatar()
        return {
            "ok": True,
            "emocion": _cmd_avatar.get("emocion") or emocion,
            "hablando": hablando_final,
            "pensando": pensando,
            "escuchando": escuchando,
            "boca": round(float(nivel_boca), 3),
            "vocal": vocal_boca,
            "subtitulo": subtitulo_tts,
            "director": {
                "seq": max(int(_director_estado["seq"]), int(_cmd_avatar.get("seq") or 0)),
                "emocion": _cmd_avatar.get("emocion") or _director_estado["emocion"],
                "intensidad": _director_estado["intensidad"],
                "gesto": _cmd_avatar.get("gesto") or _director_estado["gesto"],
                "mirada": _director_estado["mirada"],
                "efecto": _director_estado.get("efecto", ""),
                "texto": _director_estado.get("texto", ""),
                "animacion": _cmd_avatar.get("animacion", ""),
            },
            "wardrobe": _wardrobe_live if _wardrobe_live else None,
        }

    _cache_reaccion_audio: dict[tuple[str, str, str], bytes] = {}
    _reaccion_manifest_cache: dict[str, Any] = {"mtime": 0.0, "clips": {}}
    _AUDIO_REACCIONES_DIR = Path(__file__).resolve().parents[1] / "assets" / "avatar_vrm" / "atenea" / "audio_reacciones"
    _ultima_reaccion_tts: list[float] = [0.0]

    def _cargar_wav_pregenerado(texto: str) -> bytes | None:
        man_path = _AUDIO_REACCIONES_DIR / "manifest.json"
        if not man_path.is_file():
            return None
        try:
            mt = man_path.stat().st_mtime
            if mt != _reaccion_manifest_cache["mtime"]:
                data = json.loads(man_path.read_text(encoding="utf-8"))
                _reaccion_manifest_cache["clips"] = data.get("clips") or {}
                _reaccion_manifest_cache["mtime"] = mt
            info = _reaccion_manifest_cache["clips"].get(texto)
            if not info or not info.get("file"):
                return None
            wav_path = _AUDIO_REACCIONES_DIR / str(info["file"])
            if wav_path.is_file():
                return wav_path.read_bytes()
        except Exception:
            return None
        return None

    @app.post("/overlay/avatar/reaccion", include_in_schema=False)
    def overlay_avatar_reaccion(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        """Reproduce una reacción breve del avatar (texto en globo + emoción + voz pre-generada instantánea con lip-sync)."""
        texto = str(payload.get("texto") or "").strip()[:220]
        emocion = str(payload.get("emocion") or "").strip().lower()
        gesto = str(payload.get("gesto") or "").strip().lower()
        hablar_req = bool(payload.get("hablar", True))
        solo_overlay = bool(payload.get("solo_overlay", True))
        if not texto and not emocion and not gesto:
            return {"ok": False, "error": "sin_contenido"}

        # Si no es exclusiva del overlay (o si queremos sincronizar globo en Modo Esfera), actualizar director
        if not solo_overlay:
            _director_estado["seq"] = int(_director_estado.get("seq", 0)) + 1
            if emocion:
                _director_estado["emocion"] = emocion
            if gesto:
                _director_estado["gesto"] = gesto
            if texto:
                _director_estado["texto"] = texto
            _director_estado["ts"] = time.time()

        hablando_ahora = False
        if hablar_req and texto:
            ahora = time.time()
            try:
                from app.voz import tts_local

                ocupado = bool(tts_local.esta_reproduciendo())
            except Exception:
                ocupado = False
            if not ocupado and (ahora - _ultima_reaccion_tts[0]) >= 1.6:
                _ultima_reaccion_tts[0] = ahora
                hablando_ahora = True

                def _hablar_reaccion() -> None:
                    try:
                        from app.voz import tts_local

                        # 1) Prioridad máxima: WAV pre-generado con la voz real de Atenea (<2 ms, cero latencia)
                        wav_disk = _cargar_wav_pregenerado(texto)
                        if wav_disk:
                            tts_local.reproducir_audio_local(wav_disk, texto=texto)
                            return

                        # 2) Caché en RAM o síntesis al vuelo si es una frase nueva
                        voz_cfg = config_panel.leer_voz(base_config)
                        voz_nombre = str(voz_cfg.get("tts_voz") or "")
                        clave = (texto, voz_nombre, emocion or "serena")
                        wav = _cache_reaccion_audio.get(clave)
                        if wav:
                            tts_local.reproducir_audio_local(wav, texto=texto)
                            return
                        b64, _fmt = _sintetizar(
                            texto,
                            reproducir_local=True,
                            emocion=emocion or "serena",
                        )
                        if b64:
                            if len(_cache_reaccion_audio) >= 64:
                                _cache_reaccion_audio.pop(next(iter(_cache_reaccion_audio)))
                            _cache_reaccion_audio[clave] = base64.b64decode(b64)
                    except Exception:
                        logger.debug("Reacción TTS opcional falló", exc_info=True)

                threading.Thread(target=_hablar_reaccion, daemon=True, name="atenea-reaccion-tts").start()

        return {"ok": True, "hablando": hablando_ahora}

    _VRM_DIR = Path(__file__).resolve().parents[1] / "assets" / "avatar_vrm"
    _VRM_ATENEA_DIR = _VRM_DIR / "atenea"
    _VRM_VENDOR_PERMITIDOS = frozenset(
        {
            "three.module.min.js",
            "GLTFLoader.js",
            "BufferGeometryUtils.js",
            "three-vrm.module.min.js",
            "three-vrm-animation.module.min.js",
        }
    )
    _VRM_SRC_PERMITIDOS = frozenset(
        {
            "avatar.js",
            "animator.js",
            "states.js",
            "procedural.js",
            "face.js",
            "lipsync.js",
            "gestures.js",
            "gestures_data.js",
            "effects.js",
            "physics.js",
            "director.js",
            "text.js",
            "vocab.js",
            "qwen.js",
            "debug.js",
            "util.js",
            "wardrobe.js",
            "inertializer.js",
            "transitions.js",
        }
    )
    _VRM_ANIMATIONS_DIR = _VRM_ATENEA_DIR / "animations"
    _WARDROBE_GLB_DIR = Path(__file__).resolve().parents[1] / "assets" / "wardrobe" / "glb"
    _XR_ANIMATOR_DIR = Path(__file__).resolve().parents[1] / "skills" / "instaladas" / "xr_animator" / "repo"
    _XR_ANIMATOR_MIME = {
        ".html": "text/html; charset=utf-8",
        ".htm": "text/html; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".js": "text/javascript; charset=utf-8",
        ".mjs": "text/javascript; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".wasm": "application/wasm",
        ".svg": "image/svg+xml",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".gif": "image/gif",
        ".webp": "image/webp",
        ".ico": "image/x-icon",
        ".woff": "font/woff",
        ".woff2": "font/woff2",
        ".ttf": "font/ttf",
        ".mp4": "video/mp4",
        ".webm": "video/webm",
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".vrm": "model/gltf-binary",
        ".vrma": "model/gltf-binary",
        ".glb": "model/gltf-binary",
        ".bin": "application/octet-stream",
        ".tflite": "application/octet-stream",
        ".data": "application/octet-stream",
        ".txt": "text/plain; charset=utf-8",
        ".xml": "application/xml",
    }

    @app.get("/xr-animator/{ruta:path}", include_in_schema=False)
    def xr_animator_local_asset(ruta: str) -> Response:
        """Sirve XR Animator localmente (evita bloqueos CORS/WASM de file://)."""
        if not _XR_ANIMATOR_DIR.is_dir():
            raise HTTPException(status_code=404, detail="XR Animator local no clonado")
        rel = str(ruta or "").strip().lstrip("/")
        if not rel:
            rel = "XR_Animator.html"
        objetivo = (_XR_ANIMATOR_DIR / rel).resolve()
        raiz = _XR_ANIMATOR_DIR.resolve()
        try:
            objetivo.relative_to(raiz)
        except ValueError:
            raise HTTPException(status_code=403, detail="ruta fuera de XR Animator")
        if objetivo.is_dir():
            objetivo = objetivo / "XR_Animator.html"
        if not objetivo.is_file():
            raise HTTPException(status_code=404, detail="archivo XR Animator no encontrado")
        media = _XR_ANIMATOR_MIME.get(objetivo.suffix.lower(), "application/octet-stream")
        return Response(
            content=objetivo.read_bytes(),
            media_type=media,
            headers={
                "Access-Control-Allow-Origin": "*",
                "Cache-Control": "no-cache" if objetivo.suffix.lower() in {".html", ".js", ".json"} else "public, max-age=3600",
            },
        )

    _wardrobe_estado: dict[str, Any] = {}
    _VRM_VENDOR_PERMITIDOS = frozenset(
        {
            "three.module.min.js",
            "GLTFLoader.js",
            "BufferGeometryUtils.js",
            "three-vrm.module.min.js",
            "three-vrm-animation.module.min.js",
        }
    )
    _VRM_SRC_PERMITIDOS = frozenset(
        {
            "avatar.js",
            "animator.js",
            "states.js",
            "procedural.js",
            "face.js",
            "lipsync.js",
            "gestures.js",
            "gestures_data.js",
            "effects.js",
            "physics.js",
            "director.js",
            "text.js",
            "vocab.js",
            "qwen.js",
            "debug.js",
            "util.js",
            "wardrobe.js",
            "inertializer.js",
            "transitions.js",
        }
    )

    @app.get("/overlay/vrm", response_class=HTMLResponse, include_in_schema=False)
    def overlay_vrm_html() -> HTMLResponse:
        """Motor interno 3D VRM servido a atenea-overlay.exe y al Modo Inmersivo."""
        html_path = _VRM_ATENEA_DIR / "index.html"
        if not html_path.exists():
            html_path = _VRM_DIR / "index.html"
        if not html_path.exists():
            return HTMLResponse(content="<h3>Visor VRM no encontrado</h3>", status_code=404)
        return HTMLResponse(
            content=html_path.read_text(encoding="utf-8"),
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate",
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET",
                "Access-Control-Allow-Headers": "X-Atenea-Token",
            },
        )

    @app.get("/overlay/vrm/vendor/{archivo}", include_in_schema=False)
    def overlay_vrm_vendor(archivo: str) -> Response:
        nombre = str(archivo or "").strip()
        if nombre not in _VRM_VENDOR_PERMITIDOS:
            raise HTTPException(status_code=404, detail="modulo no encontrado")
        ruta = _VRM_DIR / "vendor" / nombre
        if not ruta.exists():
            raise HTTPException(status_code=404, detail="archivo no existe")
        return Response(
            content=ruta.read_bytes(),
            media_type="application/javascript; charset=utf-8",
            headers={
                "Cache-Control": "public, max-age=86400",
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET",
                "Access-Control-Allow-Headers": "X-Atenea-Token",
            },
        )

    @app.get("/overlay/vrm/src/{archivo}", include_in_schema=False)
    def overlay_vrm_src(archivo: str) -> Response:
        nombre = str(archivo or "").strip()
        if nombre not in _VRM_SRC_PERMITIDOS:
            raise HTTPException(status_code=404, detail="modulo src no encontrado")
        ruta = _VRM_ATENEA_DIR / "src" / nombre
        if not ruta.exists():
            ruta = _VRM_DIR / "src" / nombre
        if not ruta.exists():
            raise HTTPException(status_code=404, detail="archivo src no existe")
        return Response(
            content=ruta.read_bytes(),
            media_type="application/javascript; charset=utf-8",
            headers={
                "Cache-Control": "no-store",
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET",
                "Access-Control-Allow-Headers": "X-Atenea-Token",
            },
        )

    @app.get("/overlay/vrm/audio_reacciones/{archivo}", include_in_schema=False)
    def overlay_vrm_audio_reacciones(archivo: str) -> Response:
        nombre = str(archivo or "").strip()
        if not nombre or "/" in nombre or "\\" in nombre or ".." in nombre:
            raise HTTPException(status_code=400, detail="nombre inválido")
        if not nombre.lower().endswith((".wav", ".mp3", ".ogg", ".json")):
            raise HTTPException(status_code=404, detail="archivo no permitido")
        ruta = _VRM_ATENEA_DIR / "audio_reacciones" / nombre
        if not ruta.exists():
            raise HTTPException(status_code=404, detail="audio no encontrado")
        media = (
            "application/json; charset=utf-8"
            if nombre.lower().endswith(".json")
            else "audio/wav"
            if nombre.lower().endswith(".wav")
            else "audio/mpeg"
        )
        return Response(
            content=ruta.read_bytes(),
            media_type=media,
            headers={
                "Cache-Control": "public, max-age=3600",
                "Access-Control-Allow-Origin": "*",
            },
        )

    @app.get("/overlay/vrm/wardrobe/estado", include_in_schema=False)
    def overlay_vrm_wardrobe_estado_get() -> dict[str, Any]:
        from core import estado_avatar as _ea_vrm
        st = _ea_vrm.obtener_estado_armario() or _wardrobe_estado
        return {"ok": True, "state": st}

    @app.post("/overlay/vrm/wardrobe/estado", include_in_schema=False)
    def overlay_vrm_wardrobe_estado_post(datos: dict[str, Any]) -> dict[str, Any]:
        from core import estado_avatar as _ea_vrm
        if isinstance(datos, dict):
            _wardrobe_estado.clear()
            _wardrobe_estado.update(datos)
            _ea_vrm.fijar_estado_armario(datos)
        return {"ok": True, "state": _ea_vrm.obtener_estado_armario() or _wardrobe_estado}

    @app.get("/overlay/vrm/animations/{archivo}", include_in_schema=False)
    def overlay_vrm_animations_file(archivo: str) -> Response:
        nombre = str(archivo or "").strip()
        if not nombre or "/" in nombre or "\\" in nombre or ".." in nombre:
            raise HTTPException(status_code=400, detail="nombre inválido")
        permitidas = (".vrma", ".bvh", ".vmd", ".json")
        if not nombre.lower().endswith(permitidas):
            raise HTTPException(status_code=404, detail="archivo de animación no permitido")
        ruta = _VRM_ANIMATIONS_DIR / nombre
        if not ruta.exists():
            raise HTTPException(status_code=404, detail="animación no encontrada")
        es_json = nombre.lower().endswith(".json")
        media = (
            "application/json; charset=utf-8"
            if es_json
            else "model/gltf-binary"
            if nombre.lower().endswith(".vrma")
            else "application/octet-stream"
        )
        return Response(
            content=ruta.read_bytes(),
            media_type=media,
            headers={
                "Cache-Control": "no-store" if es_json else "public, max-age=3600",
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET",
                "Access-Control-Allow-Headers": "X-Atenea-Token",
            },
        )

    @app.get("/overlay/vrm/wardrobe/{archivo}", include_in_schema=False)
    def overlay_vrm_wardrobe_file(archivo: str) -> Response:
        nombre = str(archivo or "").strip()
        if not nombre or "/" in nombre or "\\" in nombre or ".." in nombre:
            raise HTTPException(status_code=400, detail="nombre inválido")
        if not (nombre.endswith(".glb") or nombre == "wardrobe_manifest.json"):
            raise HTTPException(status_code=404, detail="archivo no permitido")
        ruta = _WARDROBE_GLB_DIR / nombre
        if not ruta.exists():
            raise HTTPException(status_code=404, detail="prenda no encontrada")
        es_json = nombre.endswith(".json")
        return Response(
            content=ruta.read_bytes(),
            media_type="application/json; charset=utf-8" if es_json else "model/gltf-binary",
            headers={
                "Cache-Control": "no-store" if es_json else "public, max-age=3600",
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET",
                "Access-Control-Allow-Headers": "X-Atenea-Token",
            },
        )

    @app.get("/overlay/vrm/modelo", include_in_schema=False)
    def overlay_vrm_modelo() -> Response:
        candidatos = (
            _VRM_ATENEA_DIR / "model" / "Atenea_def.vrm",
            _VRM_DIR / "Atenea.vrm",
            _VRM_DIR / "atenea.vrm",
        )
        ruta = next((p for p in candidatos if p.exists()), None)
        if ruta is None:
            raise HTTPException(status_code=404, detail="No se encontró Atenea_def.vrm")
        return Response(
            content=ruta.read_bytes(),
            media_type="model/gltf-binary",
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate",
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET",
                "Access-Control-Allow-Headers": "X-Atenea-Token",
            },
        )

    @app.post("/overlay/vrm/subir", include_in_schema=False)
    async def overlay_vrm_subir(request: Request) -> dict[str, Any]:
        datos = await request.body()
        if not datos or len(datos) < 128:
            raise HTTPException(status_code=400, detail="Archivo .vrm vacío o inválido")
        if len(datos) > 120 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="El archivo .vrm excede 120 MB")
        (_VRM_ATENEA_DIR / "model").mkdir(parents=True, exist_ok=True)
        destino = _VRM_ATENEA_DIR / "model" / "Atenea_def.vrm"
        destino.write_bytes(datos)
        return {"ok": True, "bytes": len(datos), "ruta": str(destino)}

    _VRM_CFG_PATH = _VRM_ATENEA_DIR / "avatar_cfg.json"

    @app.get("/overlay/vrm/config", include_in_schema=False)
    def overlay_vrm_config_get() -> Response:
        data: dict[str, Any] = {}
        if _VRM_CFG_PATH.exists():
            try:
                raw = json.loads(_VRM_CFG_PATH.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for k, v in raw.items():
                        if isinstance(k, str):
                            if isinstance(v, bool):
                                data[k] = v
                            elif isinstance(v, (int, float)) and math.isfinite(v):
                                data[k] = float(v)
            except Exception:
                data = {}
        return Response(
            content=json.dumps(data),
            media_type="application/json; charset=utf-8",
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/overlay/vrm/config", include_in_schema=False)
    async def overlay_vrm_config_post(request: Request) -> dict[str, Any]:
        try:
            raw = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="JSON inválido") from exc
        if not isinstance(raw, dict):
            raise HTTPException(status_code=400, detail="Se esperaba un objeto JSON")
        clean: dict[str, Any] = {}
        for k, v in raw.items():
            if isinstance(k, str) and len(k) <= 64:
                if isinstance(v, bool):
                    clean[k] = v
                elif isinstance(v, (int, float)) and math.isfinite(v):
                    clean[k] = float(v)
        _VRM_ATENEA_DIR.mkdir(parents=True, exist_ok=True)
        _VRM_CFG_PATH.write_text(json.dumps(clean, indent=2, ensure_ascii=False), encoding="utf-8")
        return {"ok": True, "config": clean}

    @app.get("/recordatorios", dependencies=dependencia)
    def listar_recordatorios() -> dict[str, Any]:
        from core.scheduler import obtener_planificador

        plan = obtener_planificador()
        return {"ok": True, "recordatorios": plan.listar(solo_activas=True)}

    @app.post("/recordatorios", dependencies=dependencia)
    def crear_recordatorio(p: dict[str, Any]) -> dict[str, Any]:
        from core.scheduler import obtener_planificador

        titulo = str(p.get("titulo") or "").strip()
        instruccion = str(p.get("instruccion") or titulo).strip()
        fecha_hora = str(p.get("fecha_hora") or "").strip()
        hora_diaria = str(p.get("hora_diaria") or "").strip()
        en_minutos = p.get("en_minutos")
        try:
            tarea = obtener_planificador().programar(
                titulo=titulo,
                instruccion=instruccion,
                fecha_hora=fecha_hora,
                hora_diaria=hora_diaria,
                en_minutos=int(en_minutos) if en_minutos else None,
            )
            return {"ok": True, "recordatorio": tarea}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.delete("/recordatorios/{id_tarea}", dependencies=dependencia)
    def eliminar_recordatorio(id_tarea: str) -> dict[str, Any]:
        from core.scheduler import obtener_planificador

        ok = obtener_planificador().cancelar(id_tarea)
        if not ok:
            raise HTTPException(status_code=404, detail="Recordatorio no encontrado")
        return {"ok": True, "id": id_tarea}

    def _cliente_spotify() -> Any:
        config = cargar_config(base_config)
        if not config.spotify_habilitado or not config.internet_habilitado:
            raise HTTPException(status_code=423, detail="Spotify o internet estan deshabilitados")
        if not config.spotify_client_id:
            raise HTTPException(status_code=423, detail="falta el client_id de Spotify")
        return config

    @app.post("/spotify/autorizar", dependencies=dependencia)
    def spotify_autorizar() -> dict[str, str]:
        config = _cliente_spotify()
        logger.info("spotify_autorizar solicitado")
        try:
            url = spotify_skill.url_autorizacion(
                config.spotify_client_id, config.spotify_redirect_uri
            )
            logger.info("spotify_autorizar url generada")
            try:
                abierto = webbrowser.open(url)
                logger.info("spotify_autorizar webbrowser.open=%s", abierto)
            except Exception as exc:
                logger.warning("spotify_autorizar webbrowser.open fallo: %s", exc)
        except spotify_skill.ErrorSpotify as exc:
            logger.warning("spotify_autorizar error: %s", exc)
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"url": url}

    @app.post("/spotify/abrir_navegador", dependencies=dependencia)
    def spotify_abrir_navegador(peticion: dict[str, Any]) -> dict[str, bool]:
        url = str(peticion.get("url", "")).strip()
        if not url.startswith("https://accounts.spotify.com/"):
            raise HTTPException(status_code=400, detail="URL no permitida")
        try:
            abierto = webbrowser.open(url)
            logger.info("spotify_abrir_navegador webbrowser.open=%s", abierto)
            return {"ok": bool(abierto)}
        except Exception as exc:
            logger.warning("spotify_abrir_navegador fallo: %s", exc)
            return {"ok": False}

    @app.post("/spotify/desvincular", dependencies=dependencia)
    def spotify_desvincular() -> dict[str, bool]:
        eliminado = spotify_skill.desvincular()
        return {"ok": True, "eliminado": bool(eliminado)}

    @app.get("/spotify/callback", response_class=HTMLResponse, include_in_schema=False)
    def spotify_retorno(code: str = "", state: str = "") -> HTMLResponse:
        """Retorno OAuth: canjea el codigo automaticamente y muestra estado simple."""
        config = cargar_config(base_config)
        ok = False
        mensaje = "No se pudo autorizar Spotify."
        try:
            if not config.spotify_habilitado or not config.internet_habilitado:
                mensaje = "Spotify o internet estan deshabilitados en Atenea."
            elif not config.spotify_client_id:
                mensaje = "Falta el Client ID de Spotify en Atenea."
            else:
                mensaje = spotify_skill.intercambiar_codigo(
                    code, state, config.spotify_client_id, config.spotify_redirect_uri
                )
                ok = True
                try:
                    if config.spotify_client_id:
                        config_panel.actualizar_str("spotify", "client_id", config.spotify_client_id, base_config)
                        sp_env = Path(os.environ.get("LOCALAPPDATA", "")) / "Atenea" / "spotify.env"
                        sp_env.parent.mkdir(parents=True, exist_ok=True)
                        sp_env.write_text(
                            f"ATENEA_SPOTIFY_CLIENT_ID={config.spotify_client_id}\nATENEA_SPOTIFY_HABILITADO=1\nATENEA_INTERNET_HABILITADO=1\n",
                            encoding="utf-8",
                        )
                except Exception:
                    pass
                try:
                    orch.auditar(
                        accion="_spotify_autorizacion",
                        parametros={"origen": "callback"},
                        nivel=2,
                        decision="aceptada",
                        resultado="Spotify autorizado",
                    )
                except Exception:
                    pass
        except Exception as exc:
            mensaje = str(exc)
        color = "#61d6a3" if ok else "#ff7d94"
        titulo = "Spotify conectado" if ok else "No se pudo conectar Spotify"
        detalle = "Ya puedes cerrar esta pestana y volver a Atenea." if ok else "Vuelve a Atenea, revisa la configuracion e intenta de nuevo."
        seguro_mensaje = escape(mensaje, quote=True)
        js_ok = "true" if ok else "false"
        html = (
            "<!doctype html><html lang='es'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<title>Atenea - Spotify</title></head>"
            "<body style='background:#0d0b14;color:#ece7f5;font-family:Segoe UI,sans-serif;max-width:560px;margin:60px auto;padding:20px'>"
            f"<h2 style='color:{color};margin-top:0'>{titulo}</h2>"
            f"<p>{seguro_mensaje}</p>"
            f"<p style='color:#a99fc0'>{detalle}</p>"
            "<script>"
            f"try{{localStorage.setItem('atenea_spotify_auth', JSON.stringify({{ts:Date.now(),ok:{js_ok}}}));}}catch(e){{}}"
            f"try{{if(window.opener){{window.opener.postMessage({{type:'spotify-callback',ok:{js_ok}}},'*');}}}}catch(e){{}}"
            "</script>"
            "</body></html>"
        )
        return HTMLResponse(html)

    @app.post("/spotify/callback", dependencies=dependencia)
    def spotify_callback(peticion: PeticionSpotify) -> dict[str, str]:
        config = _cliente_spotify()
        try:
            mensaje = spotify_skill.intercambiar_codigo(
                peticion.codigo,
                peticion.estado,
                config.spotify_client_id,
                config.spotify_redirect_uri,
            )
            try:
                if config.spotify_client_id:
                    config_panel.actualizar_str("spotify", "client_id", config.spotify_client_id, base_config)
                    sp_env = Path(os.environ.get("LOCALAPPDATA", "")) / "Atenea" / "spotify.env"
                    sp_env.parent.mkdir(parents=True, exist_ok=True)
                    sp_env.write_text(
                        f"ATENEA_SPOTIFY_CLIENT_ID={config.spotify_client_id}\nATENEA_SPOTIFY_HABILITADO=1\nATENEA_INTERNET_HABILITADO=1\n",
                        encoding="utf-8",
                    )
            except Exception:
                pass
        except spotify_skill.ErrorSpotify as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        orch.auditar(
            accion="_spotify_autorizacion",
            parametros={"origen": "panel"},
            nivel=2,
            decision="aceptada",
            resultado=mensaje,
        )
        return {"mensaje": mensaje}

    @app.get("/spotify/playlists", dependencies=dependencia)
    def spotify_playlists() -> dict[str, Any]:
        config = _cliente_spotify()
        try:
            return {"playlists": spotify_skill.listar_playlists(config.spotify_client_id)}
        except spotify_skill.ErrorSpotify as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/spotify/reproducir", dependencies=dependencia)
    def spotify_reproducir(peticion: PeticionSpotify) -> dict[str, Any]:
        datos = {
            "accion": "spotify_reproducir",
            "parametros": {"playlist": peticion.playlist},
        }
        try:
            propuesta, _, nivel = orch.preparar(datos)
        except (AccionInexistente, ParametrosInvalidos) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if orch.confirmaciones_requeridas(propuesta.accion, nivel):
            pendiente_id = uuid.uuid4().hex
            pendientes[pendiente_id] = {
                "datos": datos,
                "nivel": int(nivel),
                "requeridas": 1,
                "recibidas": 0,
                "creado": time.time(),
            }
            return {
                "ok": False,
                "decision": "pendiente_confirmacion",
                "id": pendiente_id,
                "mensaje": f"Voy a poner {peticion.playlist}. ┬┐Confirmas?",
                "nivel": int(nivel),
            }
        return orch.ejecutar_propuesta(propuesta).to_dict()

    def _comprobar_gmail_habilitado() -> None:
        config = cargar_config(base_config)
        if not config.internet_habilitado:
            raise HTTPException(status_code=423, detail="internet esta deshabilitado")

    @app.post("/gmail/autorizar", dependencies=dependencia)
    def gmail_autorizar() -> dict[str, Any]:
        _comprobar_gmail_habilitado()
        try:
            url = gmail_skill.url_autorizacion()
        except gmail_skill.ErrorGmail as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        try:
            abierto = bool(webbrowser.open(url))
        except (OSError, webbrowser.Error) as exc:
            logger.warning("No se pudo abrir el navegador para autorizar Gmail: %s", exc)
            abierto = False
        return {"url": url, "abierto": abierto}

    @app.post("/gmail/desvincular", dependencies=dependencia)
    def gmail_desvincular() -> dict[str, bool]:
        try:
            eliminado = gmail_skill.desvincular()
        except gmail_skill.ErrorGmail as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return {"ok": True, "eliminado": eliminado}

    @app.get("/gmail/callback", response_class=HTMLResponse, include_in_schema=False)
    def gmail_retorno(code: str = "", state: str = "", error: str = "") -> HTMLResponse:
        ok = False
        mensaje = "No se pudo autorizar Gmail."
        try:
            _comprobar_gmail_habilitado()
            if error:
                raise gmail_skill.ErrorGmail("La autorización de Gmail fue cancelada.")
            mensaje = gmail_skill.intercambiar_codigo(code, state)
            ok = True
            orch.auditar(
                accion="_gmail_autorizacion",
                parametros={"origen": "callback"},
                nivel=1,
                decision="aceptada",
                resultado="Gmail autorizado",
            )
        except (gmail_skill.ErrorGmail, HTTPException) as exc:
            mensaje = str(exc.detail) if isinstance(exc, HTTPException) else str(exc)
        color = "#61d6a3" if ok else "#ff7d94"
        titulo = "Gmail conectado" if ok else "No se pudo conectar Gmail"
        detalle = (
            "Ya puedes cerrar esta pestaña y volver a Atenea."
            if ok
            else "Vuelve a Atenea, revisa la configuración e intenta de nuevo."
        )
        seguro_mensaje = escape(mensaje, quote=True)
        js_ok = "true" if ok else "false"
        html = (
            "<!doctype html><html lang='es'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<title>Atenea - Gmail</title></head>"
            "<body style='background:#0d0b14;color:#ece7f5;font-family:Segoe UI,sans-serif;max-width:560px;margin:60px auto;padding:20px'>"
            f"<h2 style='color:{color};margin-top:0'>{titulo}</h2>"
            f"<p>{seguro_mensaje}</p>"
            f"<p style='color:#a99fc0'>{detalle}</p>"
            "<script>"
            f"try{{localStorage.setItem('atenea_gmail_auth', JSON.stringify({{ts:Date.now(),ok:{js_ok}}}));}}catch(e){{}}"
            "</script>"
            "</body></html>"
        )
        return HTMLResponse(html)

    @app.post("/servidor/salir", dependencies=dependencia)
    def salir_servidor(request: Request) -> dict[str, str]:
        """Cierra Uvicorn y mata el overlay inmediatamente."""
        _forzar_cierre_overlay()
        servidor = getattr(request.app.state, "servidor", None)
        if servidor is None:
            return {"mensaje": "La ventana se cerró; Atenea sigue en segundo plano."}
        threading.Thread(target=_detener_servidor, args=(servidor,), daemon=True).start()
        return {"mensaje": "Atenea se está cerrando."}

    # --- API compatible con OpenAI para Cline / VS Code (127.0.0.1 únicamente) ---
    _ATENEA_CLINE_PERSONA = (
        "Eres Atenea, la compañera local de programación de Israel (personalidad mexicana cercana, "
        "clara y con buena vibra cuando le hablas en español). "
        "REGLA CRÍTICA DE CLINE: respeta SIEMPRE al pie de la letra el formato de herramientas XML "
        "(<read_file>, <replace_in_file>, <write_to_file>, <execute_command>, etc.) o JSON que pida "
        "el entorno; NUNCA incluyas etiquetas [emocion:...], [gesto:...] ni [orbe:...] en código ni "
        "rompas la sintaxis de las herramientas."
    )

    def _v1_upstream_base() -> str:
        try:
            llm_c = config_panel.leer_llm(base_config)
            base = str(llm_c.get("url") or "http://127.0.0.1:1234").strip().rstrip("/")
            if base.endswith("/v1"):
                return base
            return f"{base}/v1"
        except Exception:
            return "http://127.0.0.1:1234/v1"

    def _v1_modelo_real() -> str:
        try:
            llm_c = config_panel.leer_llm(base_config)
            return str(llm_c.get("alias") or llm_c.get("modelo") or "qwen4-35b-a3b").strip()
        except Exception:
            return "qwen4-35b-a3b"

    def _inyectar_persona_cline(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        copia = [dict(m) for m in messages if isinstance(m, dict)]
        ultimo_usr = ""
        for m in reversed(copia):
            if str(m.get("role") or "").lower() == "user":
                c = m.get("content")
                if isinstance(c, str):
                    ultimo_usr = c
                elif isinstance(c, list):
                    ultimo_usr = " ".join(
                        str(p.get("text") or "")
                        for p in c
                        if isinstance(p, dict) and p.get("type") == "text"
                    )
                if ultimo_usr.strip():
                    break

        bloques = [_ATENEA_CLINE_PERSONA]
        if ultimo_usr.strip():
            try:
                from brain.programacion import obtener_contexto_programacion

                ctx_prog = obtener_contexto_programacion(ultimo_usr[:1500])
                if ctx_prog:
                    bloques.append(str(ctx_prog).strip()[:1600])
            except Exception:
                pass
            try:
                from skills.design_studio import obtener_contexto_diseno_para_prompt

                ctx_dis = obtener_contexto_diseno_para_prompt(ultimo_usr[:1500])
                if ctx_dis:
                    bloques.append(str(ctx_dis).strip()[:1600])
            except Exception:
                pass

        bloque_atenea = "\n\n".join(bloques)
        for m in copia:
            if str(m.get("role") or "").lower() == "system":
                c = m.get("content")
                if isinstance(c, str):
                    m["content"] = f"{bloque_atenea}\n\n{c}"
                elif isinstance(c, list):
                    m["content"] = [{"type": "text", "text": bloque_atenea}, *c]
                return copia
        copia.insert(0, {"role": "system", "content": bloque_atenea})
        return copia

    @app.get("/v1/models", tags=["OpenAI / Cline"])
    def v1_list_models() -> dict[str, Any]:
        """Lista modelos compatibles con OpenAI para Cline y otros clientes locales."""
        ahora = int(time.time())
        modelos = [
            {"id": "atenea", "object": "model", "created": ahora, "owned_by": "atenea-local"},
            {"id": "atenea-puro", "object": "model", "created": ahora, "owned_by": "atenea-local"},
        ]
        real_id = _v1_modelo_real()
        if real_id and real_id not in ("atenea", "atenea-puro"):
            modelos.append({"id": real_id, "object": "model", "created": ahora, "owned_by": "llama.cpp"})
        return {"object": "list", "data": modelos}

    @app.post("/v1/chat/completions", tags=["OpenAI / Cline"])
    async def v1_chat_completions(request: Request) -> Response:
        """Endpoint compatible con OpenAI (streaming SSE y JSON) para conectar Atenea con Cline."""
        import httpx

        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Cuerpo JSON inválido") from exc
        if not isinstance(body, dict) or not isinstance(body.get("messages"), list):
            raise HTTPException(status_code=400, detail="Falta el campo 'messages'")

        req_model = str(body.get("model") or "atenea").strip()
        usar_persona = req_model.lower() in ("", "atenea")
        payload = dict(body)
        payload["model"] = _v1_modelo_real()
        # Evita conflicto Jinja en Qwen4: "Conflicting thinking settings: enable_thinking=false with reasoning_effort=..."
        payload.pop("reasoning_effort", None)
        payload.pop("reasoning", None)
        if usar_persona:
            payload["messages"] = _inyectar_persona_cline(body["messages"])

        upstream = f"{_v1_upstream_base()}/chat/completions"
        is_stream = bool(payload.get("stream", False))

        if is_stream:
            async def _sse_proxy():
                try:
                    async with httpx.AsyncClient(timeout=httpx.Timeout(connect=10.0, read=None, write=30.0, pool=10.0)) as client:
                        async with client.stream("POST", upstream, json=payload) as resp:
                            if resp.status_code >= 400:
                                err_txt = (await resp.aread()).decode("utf-8", errors="replace")
                                err_chunk = {
                                    "error": {
                                        "message": f"Atenea llama-server ({resp.status_code}): {err_txt[:400]}",
                                        "type": "upstream_error",
                                    }
                                }
                                yield f"data: {json.dumps(err_chunk, ensure_ascii=False)}\n\n"
                                yield "data: [DONE]\n\n"
                                return
                            async for line in resp.aiter_lines():
                                if not line:
                                    continue
                                if line.startswith("data: "):
                                    yield f"{line}\n\n"
                                else:
                                    yield f"{line}\n"
                except httpx.ConnectError:
                    err_chunk = {
                        "error": {
                            "message": "No se pudo conectar al cerebro local de Atenea (127.0.0.1:1234). Abre Atenea para iniciar llama-server.",
                            "type": "connection_error",
                        }
                    }
                    yield f"data: {json.dumps(err_chunk, ensure_ascii=False)}\n\n"
                    yield "data: [DONE]\n\n"
                except Exception as exc:
                    err_chunk = {"error": {"message": f"Error en proxy de Atenea: {exc}", "type": "server_error"}}
                    yield f"data: {json.dumps(err_chunk, ensure_ascii=False)}\n\n"
                    yield "data: [DONE]\n\n"

            return StreamingResponse(
                _sse_proxy(),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
            )

        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(connect=10.0, read=600.0, write=30.0, pool=10.0)) as client:
                resp = await client.post(upstream, json=payload)
        except httpx.ConnectError as exc:
            raise HTTPException(
                status_code=503,
                detail="No se pudo conectar al cerebro local de Atenea (127.0.0.1:1234). Abre Atenea para iniciar llama-server.",
            ) from exc

        if resp.status_code >= 400:
            return Response(
                content=resp.content,
                status_code=resp.status_code,
                media_type=resp.headers.get("content-type", "application/json"),
            )
        try:
            data = resp.json()
            if isinstance(data, dict):
                data["model"] = req_model
            return Response(content=json.dumps(data, ensure_ascii=False), media_type="application/json")
        except Exception:
            return Response(content=resp.content, status_code=resp.status_code, media_type="application/json")

    # Inicializar estado overlay en app.state
    app.state.overlay_emotion = "serena"
    app.state.overlay_speaking = False
    app.state.overlay_listening = False
    app.state.overlay_thinking = False
    app.state.overlay_mouth = 0.0
    app.state.overlay_mouse_x = 0.0
    app.state.overlay_mouse_y = 0.0
    app.state.overlay_pos_x = 0.0
    app.state.overlay_pos_y = 0.0
    app.state.overlay_target_x = 0
    app.state.overlay_target_y = 0
    app.state.overlay_interact = ""
    app.state.overlay_ws_clients = set()

    # --- Overlay WebSocket (Tauri) ---
    @app.websocket("/overlay/ws")
    async def overlay_websocket(ws: WebSocket):
        await ws.accept()
        app.state.overlay_ws_clients.add(ws)
        logger.info("Overlay WebSocket connected")
        try:
            while True:
                data = await ws.receive_text()
                try:
                    msg = json.loads(data)
                    logger.debug(f"Overlay WS msg: {msg.get('type')}")
                    await handle_overlay_message(app, ws, msg)
                except json.JSONDecodeError:
                    pass
                except Exception as e:
                    logger.error(f"Overlay WS message error: {e}", exc_info=True)
        except WebSocketDisconnect:
            logger.info("Overlay WebSocket disconnected")
        except Exception as e:
            logger.error(f"Overlay WS error: {e}", exc_info=True)
        finally:
            app.state.overlay_ws_clients.discard(ws)

    return app


def _detener_servidor(servidor: Any) -> None:
    """Da tiempo a responder y pide a Uvicorn que termine limpiamente."""
    time.sleep(0.2)
    servidor.should_exit = True


app = crear_app()


def ejecutar_servidor() -> None:
    """Arranca Uvicorn enlazado solo a 127.0.0.1 (AT-12)."""
    import uvicorn

    token = (
        os.environ.get("ATENEA_TOKEN", "").strip()
        or TOKEN_POR_DEFECTO
        or config_panel.leer_token_local()
    )
    if not token:
        raise SystemExit(
            "Falta la clave: define ATENEA_TOKEN o ejecuta scripts/configurar_atenea.ps1."
        )
    aplicacion = app if token == TOKEN_POR_DEFECTO else crear_app(token=token)

    servidor = uvicorn.Server(
        uvicorn.Config(aplicacion, host=HOST, port=PUERTO, log_level="info")
    )
    aplicacion.state.servidor = servidor
    servidor.run()


if __name__ == "__main__":
    ejecutar_servidor()
