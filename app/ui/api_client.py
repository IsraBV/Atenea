"""Cliente HTTP de la API local de Atenea (127.0.0.1:8765).

Cubre las rutas usadas por la app nativa con la cabecera ``X-Atenea-Token`` y
soporta inyección de ``urlopen`` desde ``app.native_ui`` para pruebas unitarias.
"""
from __future__ import annotations

import json
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request
from urllib.request import urlopen as _urllib_urlopen

RAIZ = Path(__file__).resolve().parents[2]
BASE_API = "http://127.0.0.1:8765"


def _resolver_urlopen():
    mod = sys.modules.get("app.native_ui")
    if mod is not None and hasattr(mod, "urlopen"):
        return mod.urlopen
    return _urllib_urlopen


class ApiLocal:
    """Cliente completo de la API local con la cabecera de token correcta."""

    def __init__(self, token: str, base: str = BASE_API) -> None:
        self.token = str(token or "")
        self.base = base.rstrip("/")

    def peticion(
        self,
        metodo: str,
        ruta: str,
        datos: dict[str, Any] | None = None,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        cuerpo = json.dumps(datos).encode("utf-8") if datos is not None else None
        cabeceras = {"X-Atenea-Token": self.token}
        if cuerpo is not None:
            cabeceras["Content-Type"] = "application/json"
        peticion = Request(
            self.base + ruta,
            data=cuerpo,
            headers=cabeceras,
            method=metodo,
        )
        fn_urlopen = _resolver_urlopen()
        try:
            with fn_urlopen(peticion, timeout=timeout) as respuesta:  # nosec B310 - loopback
                return json.loads(respuesta.read().decode("utf-8", errors="replace"))
        except HTTPError as exc:
            try:
                cuerpo_err = exc.read().decode("utf-8", errors="replace")
                info = json.loads(cuerpo_err)
                detalle = info.get("detail")
                if isinstance(detalle, list):
                    msgs = [d.get("msg", str(d)) for d in detalle if isinstance(d, dict)]
                    detalle = "; ".join(msgs) if msgs else str(detalle)
                elif not isinstance(detalle, str):
                    detalle = str(detalle) if detalle is not None else cuerpo_err
            except Exception:
                detalle = str(exc)
            raise RuntimeError(detalle or str(exc)) from exc

    def listar_chats(self, proyecto_id: str | None = None) -> list[dict[str, Any]]:
        ruta = f"/chats?proyecto_id={proyecto_id}" if proyecto_id else "/chats"
        return _lista(self.peticion("GET", ruta), "chats")

    def crear_chat(
        self, titulo: str = "Nuevo chat", proyecto_id: str | None = None
    ) -> dict[str, Any] | None:
        payload: dict[str, Any] = {"titulo": titulo}
        if proyecto_id:
            payload["proyecto_id"] = proyecto_id
        datos = self.peticion("POST", "/chats", payload)
        chat = datos.get("chat")
        return chat if isinstance(chat, dict) else None

    def obtener_chat(self, chat_id: str) -> dict[str, Any]:
        return self.peticion("GET", f"/chats/{chat_id}")

    def marcar_chat_activo(self, chat_id: str | None) -> dict[str, Any]:
        return self.peticion("POST", "/chats/activo", {"chat_id": chat_id or ""})

    def obtener_permisos_chat(self, chat_id: str) -> dict[str, Any]:
        """Permisos propios de esta conversación (aislados de los demás chats)."""
        return self.peticion("GET", f"/chats/{chat_id}/permisos", timeout=8.0)

    def guardar_permisos_chat(
        self, chat_id: str, permisos: dict[str, Any]
    ) -> dict[str, Any]:
        return self.peticion(
            "POST", f"/chats/{chat_id}/permisos", {"permisos": permisos}, timeout=8.0
        )

    def enviar(
        self,
        texto: str,
        chat_id: str | None = None,
        proyecto_id: str | None = None,
        imagenes: list[str] | None = None,
        archivos_info: list[dict[str, Any]] | None = None,
        origen_voz: bool = False,
        progreso_id: str | None = None,
        texto_usuario: str | None = None,
    ) -> dict[str, Any]:
        enviar: dict[str, Any] = {
            "texto": texto,
            "imagenes": imagenes or [],
            "archivos_info": archivos_info or [],
            "origen_voz": origen_voz,
            "progreso_id": progreso_id or uuid.uuid4().hex[:12],
        }
        if chat_id:
            enviar["chat_id"] = chat_id
        if proyecto_id:
            enviar["proyecto_id"] = proyecto_id
        if texto_usuario is not None:
            enviar["texto_usuario"] = texto_usuario
        return self.peticion("POST", "/chat", enviar, timeout=1800.0)

    def orbe_estado(self) -> dict[str, Any]:
        return self.peticion("GET", "/orbe/estado", timeout=3.0)

    def actualizar_orbe(self, **datos: Any) -> dict[str, Any]:
        return self.peticion("POST", "/orbe/estado", datos, timeout=3.0)

    def perfil_estado(self) -> dict[str, Any]:
        return self.peticion("GET", "/perfil-qwen/estado", timeout=3.0)

    def cambiar_perfil_qwen(self, perfil: str) -> dict[str, Any]:
        return self.peticion(
            "POST", "/perfil-qwen/cambiar", {"perfil": perfil, "confirmar": True}, timeout=30.0
        )

    # --- Chats, proyectos y mensajes -------------------------------------------------
    def proyectos(self) -> list[dict[str, Any]]:
        datos = self.peticion("GET", "/proyectos")
        return _lista(datos, "proyectos")

    def crear_proyecto(self, nombre: str, carpeta: str = "") -> dict[str, Any] | None:
        datos = self.peticion("POST", "/proyectos", {"nombre": nombre, "carpeta": carpeta})
        proyecto = datos.get("proyecto")
        return proyecto if isinstance(proyecto, dict) else None

    def elegir_carpeta(self) -> str:
        return str(self.peticion("POST", "/proyectos/elegir-carpeta", timeout=120.0).get("carpeta") or "")

    def borrar_proyecto(self, proyecto_id: str) -> dict[str, Any]:
        return self.peticion("DELETE", f"/proyectos/{proyecto_id}")

    def borrar_chat(self, chat_id: str) -> dict[str, Any]:
        return self.peticion("DELETE", f"/chats/{chat_id}")

    def borrar_mensaje(self, chat_id: str, mensaje_id: str) -> dict[str, Any]:
        return self.peticion("DELETE", f"/chats/{chat_id}/mensajes/{mensaje_id}")

    def retroceder(self, chat_id: str, mensaje_id: str) -> dict[str, Any]:
        return self.peticion(
            "POST",
            f"/chats/{chat_id}/retroceder",
            {"mensaje_id": mensaje_id, "incluir_mismo": True, "revertir_archivos": False},
            timeout=60.0,
        )

    def confirmar(
        self,
        confirm_id: str,
        respuesta: str = "si",
        progreso_id: str | None = None,
    ) -> dict[str, Any]:
        datos: dict[str, Any] = {"id": confirm_id, "respuesta": respuesta}
        if progreso_id:
            datos["progreso_id"] = progreso_id
        return self.peticion(
            "POST", "/confirmar", datos, timeout=1800.0
        )

    def aprobar_reparacion(
        self, plan_id: str, chat_id: str | None = None
    ) -> dict[str, Any]:
        datos: dict[str, Any] = {"plan_id": plan_id, "permiso_explicito": True}
        if chat_id:
            datos["chat_id"] = chat_id
        return self.peticion(
            "POST", "/autoreparacion/aprobar", datos, timeout=300.0
        )

    def rechazar_reparacion(self, plan_id: str, motivo: str = "") -> dict[str, Any]:
        return self.peticion(
            "POST",
            "/autoreparacion/rechazar",
            {"plan_id": plan_id, "motivo": motivo or "Rechazado por el usuario"},
            timeout=30.0,
        )

    def progreso(self, pid: str, desde: int = 0) -> dict[str, Any]:
        return self.peticion("GET", f"/chat/progreso/{pid}?desde={desde}", timeout=5.0)

    def cancelar_progreso(self) -> dict[str, Any]:
        return self.peticion("POST", "/progreso/cancelar", timeout=5.0)

    # --- Voz, audio y estado ---------------------------------------------------------
    def detener_voz(self) -> dict[str, Any]:
        return self.peticion("POST", "/voz/detener", timeout=5.0)

    def actividad_voz(self) -> dict[str, Any]:
        return self.peticion("POST", "/voz/actividad", timeout=5.0)

    def transcribir(self, audio_b64: str, formato: str = "wav", idioma: str = "es") -> dict[str, Any]:
        return self.peticion(
            "POST",
            "/voz/transcribir",
            {"audio_b64": audio_b64, "formato": formato, "idioma": idioma},
            timeout=180.0,
        )

    def hablar(
        self,
        texto: str,
        voz: str = "",
        velocidad: int | None = None,
        reproducir: bool = False,
    ) -> dict[str, Any]:
        datos: dict[str, Any] = {"texto": texto, "reproducir": reproducir}
        if voz:
            datos["voz"] = voz
        if velocidad is not None:
            datos["velocidad"] = velocidad
        return self.peticion("POST", "/voz/hablar", datos, timeout=120.0)

    def voces(self) -> list[str]:
        datos = self.peticion("GET", "/voz/voces", timeout=10.0)
        valores = datos.get("voces")
        return [str(v) for v in valores if isinstance(v, str)] if isinstance(valores, list) else []

    def audio_dispositivos(self) -> dict[str, Any]:
        return self.peticion("GET", "/audio/dispositivos", timeout=10.0)

    def estado_modelo(self) -> dict[str, Any]:
        return self.peticion("GET", "/estado/modelo", timeout=5.0)

    def estado_carga(self) -> dict[str, Any]:
        return self.peticion("GET", "/app/estado_carga", timeout=10.0)

    def configuracion(self) -> dict[str, Any]:
        return self.peticion("GET", "/configuracion", timeout=10.0)

    def guardar_configuracion(self, seccion: str, datos: dict[str, Any]) -> dict[str, Any]:
        return self.peticion("POST", f"/configuracion/{seccion}", datos, timeout=120.0)

    def overlay_estado(self) -> dict[str, Any]:
        return self.peticion("GET", "/voz/overlay", timeout=5.0)

    def overlay(self, accion: str) -> dict[str, Any]:
        return self.peticion("POST", f"/voz/overlay/{accion}", timeout=15.0)

    def overlay_avatar(self, accion: str) -> dict[str, Any]:
        """Activa/retira el avatar que pasea por el escritorio."""
        return self.peticion("POST", f"/voz/overlay/desktop/{accion}", timeout=15.0)

    def ejecutar(self, accion: str, parametros: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.peticion(
            "POST", "/ejecutar", {"accion": accion, "parametros": parametros or {}}, timeout=120.0
        )

    def spotify(self, accion: str, datos: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.peticion("POST", f"/spotify/{accion}", datos or {}, timeout=90.0)

    def gmail(self, accion: str, datos: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.peticion("POST", f"/gmail/{accion}", datos or {}, timeout=30.0)

    def spotify_playlists(self) -> dict[str, Any]:
        return self.peticion("GET", "/spotify/playlists", timeout=30.0)

    def spotify_reproducir(self, uri: str = "", nombre: str = "") -> dict[str, Any]:
        datos: dict[str, Any] = {}
        if uri:
            datos["uri"] = uri
        if nombre:
            datos["nombre"] = nombre
        return self.peticion("POST", "/spotify/reproducir", datos, timeout=30.0)

    def obs(self, accion: str, datos: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.peticion("POST", f"/obs/{accion}", datos or {}, timeout=90.0)

    def obs_estado(self) -> dict[str, Any]:
        return self.peticion("GET", "/obs/estado", timeout=15.0)

    def obs_chat_mensajes(self, limite: int = 20) -> dict[str, Any]:
        return self.peticion("GET", f"/obs/chat/mensajes?limite={limite}", timeout=15.0)

    def obs_chat_conectar(self, canal: str) -> dict[str, Any]:
        return self.peticion("POST", "/obs/chat/conectar", {"canal": canal}, timeout=30.0)

    def obs_chat_conectar_multiplataforma(
        self, twitch: str = "", kick: str = "", tiktok: str = ""
    ) -> dict[str, Any]:
        return self.peticion(
            "POST",
            "/obs/chat/conectar",
            {"twitch": twitch, "kick": kick, "tiktok": tiktok},
            timeout=30.0,
        )

    def obs_chat_mensaje(self, usuario: str, texto: str, plataforma: str = "panel") -> dict[str, Any]:
        return self.peticion(
            "POST",
            "/obs/chat/mensaje",
            {"usuario": usuario, "texto": texto, "plataforma": plataforma},
            timeout=15.0,
        )

    def recordatorios_listar(self) -> dict[str, Any]:
        return self.peticion("GET", "/recordatorios", timeout=15.0)

    def recordatorios_crear(
        self,
        titulo: str,
        fecha_hora: str = "",
        instruccion: str = "",
        en_minutos: int | None = None,
        hora_diaria: str = "",
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "titulo": titulo,
            "instruccion": instruccion or titulo,
            "fecha_hora": fecha_hora,
            "hora_diaria": hora_diaria,
        }
        if en_minutos:
            payload["en_minutos"] = int(en_minutos)
        return self.peticion("POST", "/recordatorios", payload, timeout=15.0)

    def recordatorios_eliminar(self, id_tarea: str) -> dict[str, Any]:
        return self.peticion("DELETE", f"/recordatorios/{id_tarea}", timeout=15.0)

    def capturar_pantalla(self) -> dict[str, Any]:
        return self.ejecutar("capturar_pantalla", {"motor": "pantalla"})

    def servidor_salir(self) -> dict[str, Any]:
        return self.peticion("POST", "/servidor/salir", timeout=10.0)

    def extraer_archivo(self, nombre: str, contenido: bytes) -> dict[str, Any]:
        limite = uuid.uuid4().hex
        partes = (
            f"--{limite}\r\n"
            f'Content-Disposition: form-data; name="archivo"; filename="{nombre}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode() + contenido + f"\r\n--{limite}--\r\n".encode()
        peticion = Request(
            self.base + "/chat/archivos/extraer",
            data=partes,
            headers={
                "X-Atenea-Token": self.token,
                "Content-Type": f"multipart/form-data; boundary={limite}",
            },
            method="POST",
        )
        fn_urlopen = _resolver_urlopen()
        with fn_urlopen(peticion, timeout=180.0) as respuesta:  # nosec B310 - loopback
            return json.loads(respuesta.read().decode("utf-8", errors="replace"))

    # --- Atenea DeskLink (Dispositivos) ---------------------------------------
    def dispositivos_estado(self) -> dict[str, Any]:
        return self.peticion("GET", "/dispositivos/estado")

    def dispositivos_iniciar(self) -> dict[str, Any]:
        return self.peticion("POST", "/dispositivos/iniciar", {})

    def dispositivos_detener(self) -> dict[str, Any]:
        return self.peticion("POST", "/dispositivos/detener", {})

    def dispositivos_nuevo_pin(self) -> dict[str, Any]:
        return self.peticion("POST", "/dispositivos/pin", {})

    def dispositivos_permisos(
        self,
        *,
        permitir_control_remoto: bool | None = None,
        sync_portapapeles: bool | None = None,
    ) -> dict[str, Any]:
        datos: dict[str, Any] = {}
        if permitir_control_remoto is not None:
            datos["permitir_control_remoto"] = bool(permitir_control_remoto)
        if sync_portapapeles is not None:
            datos["sync_portapapeles"] = bool(sync_portapapeles)
        return self.peticion("POST", "/dispositivos/permisos", datos)

    def dispositivos_compartir_archivo(self, ruta: str) -> dict[str, Any]:
        return self.peticion("POST", "/dispositivos/compartir", {"ruta": ruta})

    def dispositivos_enviar_portapapeles(self, texto: str) -> dict[str, Any]:
        return self.peticion("POST", "/dispositivos/portapapeles", {"texto": texto})

    def dispositivos_llamada(self, accion: str) -> dict[str, Any]:
        return self.peticion("POST", "/dispositivos/llamada", {"accion": accion})

    # --- Ojos de Atenea (cámara trasera del teléfono) -------------------------
    def ojos_estado(self) -> dict[str, Any]:
        return self.peticion("GET", "/voz/ojos", timeout=8.0)

    def ojos_activar(self) -> dict[str, Any]:
        return self.peticion("POST", "/voz/ojos/activar", {}, timeout=20.0)

    def ojos_desactivar(self) -> dict[str, Any]:
        return self.peticion("POST", "/voz/ojos/desactivar", {}, timeout=8.0)

    def ojos_preparar(self, serial: str = "") -> dict[str, Any]:
        return self.peticion(
            "POST", "/voz/ojos/preparar", {"serial": serial}, timeout=30.0
        )

    def ojos_cable_iniciar(self, serial: str = "") -> dict[str, Any]:
        return self.peticion(
            "POST", "/voz/ojos/cable/iniciar", {"serial": serial}, timeout=40.0
        )

    def ojos_cable_detener(self) -> dict[str, Any]:
        return self.peticion("POST", "/voz/ojos/cable/detener", {}, timeout=10.0)

    def ojos_frame(self, timeout: float = 6.0) -> bytes:
        cabeceras = {"X-Atenea-Token": self.token}
        peticion = Request(
            self.base + "/voz/ojos/frame.jpg", headers=cabeceras, method="GET"
        )
        fn_urlopen = _resolver_urlopen()
        with fn_urlopen(peticion, timeout=timeout) as respuesta:  # nosec B310 - loopback
            return respuesta.read()


def _lista(datos: dict[str, Any], clave: str) -> list[dict[str, Any]]:
    valores = datos.get(clave)
    return [v for v in valores if isinstance(v, dict)] if isinstance(valores, list) else []


def _hora_relativa(valor: str) -> str:
    if not valor:
        return ""
    try:
        fecha = datetime.fromisoformat(valor.replace("Z", "+00:00"))
        if fecha.tzinfo is None:
            fecha = fecha.replace(tzinfo=UTC)
        segundos = max(0, int((datetime.now(UTC) - fecha).total_seconds()))
    except Exception:
        return ""
    if segundos < 60:
        return "ahora"
    if segundos < 3600:
        return f"hace {segundos // 60}m"
    if segundos < 86400:
        return f"hace {segundos // 3600}h"
    return f"hace {segundos // 86400}d"
