"""Hub local multi-dispositivo de Atenea (Atenea DeskLink, inspirado en TwinDesk).

Permite conectar teléfonos (iPhone, Android), tablets y otras PCs en la misma
red local sin nube ni cuentas:
- Emparejamiento con PIN de 6 dígitos y código QR (Web Companion en puerto 8766).
- Envío y recepción de archivos (Drag & Drop PC <-> Dispositivo).
- Portapapeles compartido en vivo (PC <-> Dispositivos).
- Control remoto opt-in (trackpad, teclado, multimedia, vista de pantalla).
- Llamadas y notificaciones (Web Companion + puente ADB para Android conectado).
"""
from __future__ import annotations

import asyncio
import io
import os
import re
import secrets
import shutil
import socket
import subprocess  # nosec B404
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, File, Header, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, Response

from core import ojos_telefono
from core.dispositivos_web import HTML_COMPANION

PUERTO_DEFECTO = 8766


def obtener_ip_lan() -> str:
    """Detecta la IPv4 local en LAN para generar la URL y QR de emparejamiento."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return str(ip)
    except Exception:
        pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith("127."):
            return str(ip)
    except Exception:
        pass
    return "127.0.0.1"


def _carpeta_recibidos() -> Path:
    base = Path.home() / "Downloads" / "Atenea_Recibidos"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _sanitizar_nombre_archivo(nombre: str) -> str:
    base = Path(str(nombre or "archivo.bin")).name
    limpio = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", base).strip(" .")
    return (limpio or f"archivo_{int(time.time())}.bin")[:180]


def detectar_dispositivos_adb() -> list[dict[str, Any]]:
    """Detecta teléfonos/tablets Android conectados vía ADB (USB o Wi-Fi) si adb existe."""
    adb = shutil.which("adb")
    if not adb:
        return []
    try:
        cp = subprocess.run(  # nosec B603
            [adb, "devices", "-l"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if cp.returncode != 0:
            return []
        salida: list[dict[str, Any]] = []
        for linea in (cp.stdout or "").splitlines()[1:]:
            partes = linea.strip().split()
            if len(partes) >= 2 and partes[1] == "device":
                serial = partes[0]
                modelo = serial
                for p in partes[2:]:
                    if p.startswith("model:"):
                        modelo = p.split(":", 1)[1].replace("_", " ")
                        break
                salida.append(
                    {
                        "id": f"adb:{serial}",
                        "serial": serial,
                        "nombre": modelo,
                        "plataforma": "Android (ADB)",
                        "tipo": "adb",
                        "conectado": True,
                    }
                )
        return salida
    except Exception:
        return []


def accion_llamada_adb(accion: str, serial: str = "") -> tuple[bool, str]:
    """Contesta o cuelga una llamada entrante en Android vía ADB."""
    adb = shutil.which("adb")
    if not adb:
        return False, "No se encontró 'adb' en el sistema para controlar llamadas por USB."
    devs = detectar_dispositivos_adb()
    if not devs:
        return False, "No hay ningún dispositivo Android conectado por ADB."
    objetivo = serial.strip() or str(devs[0]["serial"])
    acc = (accion or "").strip().lower()
    if acc in {"contestar", "responder", "aceptar", "answer"}:
        # KEYCODE_HEADSETHOOK (79) / KEYCODE_CALL (5)
        cmd = [adb, "-s", objetivo, "shell", "input", "keyevent", "5"]
        etiqueta = "Llamada contestada en Android"
    elif acc in {"colgar", "rechazar", "finalizar", "hangup", "reject"}:
        cmd = [adb, "-s", objetivo, "shell", "input", "keyevent", "6"]
        etiqueta = "Llamada colgada/rechazada en Android"
    else:
        return False, f"Acción de llamada no reconocida: {accion}"
    try:
        cp = subprocess.run(cmd, capture_output=True, text=True, timeout=5, check=False)  # nosec B603
        if cp.returncode == 0:
            return True, f"{etiqueta} ({objetivo})."
        return False, (cp.stderr or cp.stdout or "Error ejecutando ADB").strip()
    except Exception as exc:
        return False, str(exc)


def enviar_archivo_adb(ruta_archivo: str, serial: str = "") -> tuple[bool, str]:
    """Envía un archivo local al almacenamiento /sdcard/Download de un Android vía ADB."""
    adb = shutil.which("adb")
    if not adb:
        return False, "No se encontró 'adb' en el sistema."
    p = Path(ruta_archivo).expanduser().resolve()
    if not p.is_file():
        return False, f"No existe el archivo: {p}"
    devs = detectar_dispositivos_adb()
    if not devs:
        return False, "No hay ningún Android conectado por ADB."
    objetivo = serial.strip() or str(devs[0]["serial"])
    try:
        cp = subprocess.run(  # nosec B603
            [adb, "-s", objetivo, "push", str(p), f"/sdcard/Download/{p.name}"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if cp.returncode == 0:
            return True, f"Archivo enviado a Android (/sdcard/Download/{p.name})."
        return False, (cp.stderr or cp.stdout or "Error en adb push").strip()
    except Exception as exc:
        return False, str(exc)


class HubDispositivos:
    """Servidor local LAN multi-dispositivo (HTTP + WebSocket) sin nube."""

    def __init__(self, puerto: int = PUERTO_DEFECTO) -> None:
        self.puerto = int(puerto)
        self._lock = threading.RLock()
        self._activo = False
        self._server: Any = None
        self._hilo: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

        self.pin: str = f"{secrets.randbelow(900000) + 100000}"
        self.permitir_control_remoto: bool = False
        self.permitir_ojos: bool = True
        self.sync_portapapeles: bool = True

        self._sesiones: dict[str, dict[str, Any]] = {}  # token -> info dispositivo
        self._websockets: dict[str, Any] = {}  # token -> WebSocket
        self._compartidos: dict[str, dict[str, Any]] = {}  # file_id -> {id, nombre, ruta, tamano_kb, fecha}
        self._recibidos: list[dict[str, Any]] = []
        self._notificaciones: list[dict[str, Any]] = []
        self._llamada_activa: dict[str, Any] | None = None

    def regenerar_pin(self) -> str:
        with self._lock:
            self.pin = f"{secrets.randbelow(900000) + 100000}"
            return self.pin

    def url_conexion(self) -> str:
        return f"http://{obtener_ip_lan()}:{self.puerto}"

    def url_qr(self) -> str:
        return f"{self.url_conexion()}/?pin={self.pin}"

    def estado(self) -> dict[str, Any]:
        with self._lock:
            dispositivos_lan = [
                {
                    "id": info["id"],
                    "nombre": info["nombre"],
                    "plataforma": info["plataforma"],
                    "tipo": "lan",
                    "conectado": tok in self._websockets,
                    "ultimo_visto": info["ultimo_visto"],
                }
                for tok, info in self._sesiones.items()
            ]
            dispositivos_adb = detectar_dispositivos_adb()
            return {
                "activo": self._activo,
                "puerto": self.puerto,
                "ip_lan": obtener_ip_lan(),
                "url": self.url_conexion(),
                "url_qr": self.url_qr(),
                "pin": self.pin,
                "host": socket.gethostname(),
                "permitir_control_remoto": self.permitir_control_remoto,
                "permitir_ojos": self.permitir_ojos,
                "sync_portapapeles": self.sync_portapapeles,
                "ojos": ojos_telefono.estado(),
                "dispositivos": dispositivos_lan + dispositivos_adb,
                "compartidos": list(self._compartidos.values())[-30:],
                "recibidos": list(self._recibidos)[-30:],
                "notificaciones": list(self._notificaciones)[-20:],
                "llamada_activa": self._llamada_activa,
                "carpeta_recibidos": str(_carpeta_recibidos()),
            }

    def compartir_archivo_pc(self, ruta: str) -> dict[str, Any]:
        p = Path(ruta).expanduser().resolve()
        if not p.is_file():
            raise FileNotFoundError(f"Archivo no encontrado: {p}")
        fid = uuid.uuid4().hex[:12]
        info = {
            "id": fid,
            "nombre": p.name,
            "ruta": str(p),
            "tamano_kb": max(1, int(round(p.stat().st_size / 1024.0))),
            "fecha": time.strftime("%H:%M:%S"),
        }
        with self._lock:
            self._compartidos[fid] = info
        self._broadcast({"tipo": "archivo_nuevo", "archivo": info})
        return info

    def enviar_portapapeles_a_dispositivos(self, texto: str) -> int:
        txt = str(texto or "")
        if not txt:
            return 0
        self._broadcast({"tipo": "portapapeles", "texto": txt})
        with self._lock:
            return len(self._websockets)

    def registrar_notificacion(self, tipo: str, titulo: str, cuerpo: str, dispositivo: str = "") -> dict[str, Any]:
        ev = {
            "id": uuid.uuid4().hex[:10],
            "tipo": str(tipo or "aviso"),
            "titulo": str(titulo or "Dispositivo")[:120],
            "cuerpo": str(cuerpo or "")[:400],
            "dispositivo": str(dispositivo or "Dispositivo"),
            "hora": time.strftime("%H:%M:%S"),
        }
        with self._lock:
            self._notificaciones.append(ev)
            self._notificaciones = self._notificaciones[-40:]
            if ev["tipo"] == "llamada":
                self._llamada_activa = ev
        try:
            from core.scheduler import _notificar_toast_windows

            _notificar_toast_windows(f"Atenea · {ev['titulo']}", ev["cuerpo"] or "Aviso de dispositivo")
        except Exception:
            pass
        return ev

    def gestionar_llamada(self, accion: str) -> tuple[bool, str]:
        acc = (accion or "").strip().lower()
        ok_adb, msg_adb = accion_llamada_adb(acc)
        with self._lock:
            if acc in {"colgar", "rechazar", "finalizar", "contestar", "responder"}:
                self._llamada_activa = None
        self._broadcast({"tipo": "llamada_accion", "accion": acc})
        if ok_adb:
            return True, msg_adb
        return True, f"Acción '{acc}' enviada a los dispositivos conectados (ADB no conectado)."

    def _broadcast(self, payload: dict[str, Any]) -> None:
        loop = self._loop
        if loop is None or not loop.is_running():
            return
        with self._lock:
            sockets = list(self._websockets.values())
        for ws in sockets:
            try:
                asyncio.run_coroutine_threadsafe(ws.send_json(payload), loop)
            except Exception:
                pass

    def activar_ojos(self) -> dict[str, Any]:
        """Enciende los Ojos de Atenea y pide a los teléfonos abrir la cámara."""
        if not self.permitir_ojos:
            return {**ojos_telefono.estado(), "ok": False, "mensaje": "Los ojos están desactivados."}
        ojos_telefono.detener_cable()
        ojos_telefono.activar(fuente="cámara trasera del teléfono")
        self._broadcast({"tipo": "ojos_activar"})
        return {**ojos_telefono.estado(), "ok": True}

    def apagar_ojos(self, motivo: str = "") -> dict[str, Any]:
        """Apaga los Ojos de Atenea y ordena a los teléfonos soltar la cámara."""
        ojos_telefono.desactivar(motivo=motivo)
        self._broadcast({"tipo": "ojos_detener"})
        return ojos_telefono.estado()

    def publicar_frame_camara(
        self,
        datos: bytes | str,
        *,
        ancho: int = 0,
        alto: int = 0,
        dispositivo: str = "",
    ) -> tuple[bool, str]:
        """Valida y guarda un fotograma enviado por el teléfono."""
        if not self.permitir_ojos:
            return False, "Los ojos están desactivados en esta PC."
        return ojos_telefono.publicar_frame(
            datos, ancho=ancho, alto=alto, dispositivo=dispositivo
        )

    def _procesar_mensaje_dispositivo(self, token: str, data: dict[str, Any]) -> None:
        """Mensajes del teléfono: cámara/ojos. El resto sigue siendo control remoto."""
        tipo = str(data.get("tipo") or "").strip().lower()
        with self._lock:
            ses = self._sesiones.get(token) or {}
        nombre = str(ses.get("nombre") or "Teléfono")
        if tipo == "camara_inicio":
            if self.permitir_ojos:
                ojos_telefono.activar(dispositivo=nombre, fuente="cámara trasera del teléfono")
        elif tipo in {"camara_fin", "ojos_detener"}:
            ojos_telefono.desactivar(motivo="El teléfono cerró la cámara.")
        elif tipo == "camara_frame":
            self.publicar_frame_camara(
                data.get("jpeg") or data.get("frame") or "",
                ancho=int(data.get("ancho") or 0),
                alto=int(data.get("alto") or 0),
                dispositivo=nombre,
            )
        else:
            self._ejecutar_control_remoto(data)

    def _ejecutar_control_remoto(self, data: dict[str, Any]) -> tuple[bool, str]:
        if not self.permitir_control_remoto:
            return False, "Control remoto desactivado en Atenea (actívalo en Dispositivos)."
        tipo = str(data.get("tipo") or "").strip().lower()
        try:
            import pyautogui

            pyautogui.FAILSAFE = False
            if tipo == "mover":
                dx = max(-400, min(400, int(data.get("dx") or 0)))
                dy = max(-400, min(400, int(data.get("dy") or 0)))
                pyautogui.moveRel(dx, dy, duration=0)
                return True, "ok"
            if tipo == "click":
                boton = "right" if str(data.get("boton")) == "right" else "left"
                pyautogui.click(button=boton)
                return True, "ok"
            if tipo == "click_rel":
                rx = max(0.0, min(1.0, float(data.get("rx") or 0.5)))
                ry = max(0.0, min(1.0, float(data.get("ry") or 0.5)))
                sw, sh = pyautogui.size()
                pyautogui.click(int(sw * rx), int(sh * ry))
                return True, "ok"
            if tipo == "scroll":
                dy = max(-10, min(10, int(data.get("dy") or 0)))
                pyautogui.scroll(dy * 120)
                return True, "ok"
            if tipo == "escribir":
                txt = str(data.get("texto") or "")[:300]
                if txt:
                    pyautogui.write(txt, interval=0.01)
                return True, "ok"
            if tipo == "tecla":
                tecla = str(data.get("tecla") or "").strip().lower()
                if tecla in {"enter", "backspace", "escape", "tab", "space", "up", "down", "left", "right"}:
                    pyautogui.press(tecla)
                return True, "ok"
            if tipo == "media":
                acc = str(data.get("accion") or "").strip().lower()
                mapa = {"vol_up": "volumeup", "vol_down": "volumedown", "mute": "volumemute", "play_pause": "playpause"}
                if acc in mapa:
                    pyautogui.press(mapa[acc])
                return True, "ok"
            return False, "acción desconocida"
        except Exception as exc:
            return False, str(exc)

    def _construir_app_lan(self) -> Any:
        hub = self
        app_lan = FastAPI(title="Atenea DeskLink", docs_url=None, redoc_url=None)

        def _validar_token(token: str) -> dict[str, Any]:
            with hub._lock:
                ses = hub._sesiones.get(token)
            if not ses:
                raise HTTPException(status_code=401, detail="Sesión no autorizada")
            ses["ultimo_visto"] = time.strftime("%H:%M:%S")
            return ses

        @app_lan.get("/", response_class=HTMLResponse)
        def inicio() -> str:
            return HTML_COMPANION

        @app_lan.post("/api/emparejar")
        def emparejar(p: dict[str, Any] = Body(...)) -> dict[str, Any]:
            pin_in = str(p.get("pin") or "").strip()
            if not secrets.compare_digest(pin_in, hub.pin):
                raise HTTPException(status_code=403, detail="PIN incorrecto")
            tok = secrets.token_urlsafe(24)
            nombre = str(p.get("nombre") or "Dispositivo")[:48]
            plat = str(p.get("plataforma") or "Web")[:32]
            with hub._lock:
                hub._sesiones[tok] = {
                    "id": uuid.uuid4().hex[:10],
                    "nombre": nombre,
                    "plataforma": plat,
                    "ultimo_visto": time.strftime("%H:%M:%S"),
                }
            return {"ok": True, "token": tok, "host": socket.gethostname()}

        @app_lan.get("/api/archivos")
        def listar_archivos(x_desk_token: str = Header(default="", alias="X-Desk-Token")) -> dict[str, Any]:
            _validar_token(x_desk_token)
            with hub._lock:
                return {"ok": True, "compartidos": list(hub._compartidos.values())[-30:]}

        @app_lan.get("/api/descargar/{file_id}")
        def descargar(file_id: str, token: str = "") -> FileResponse:
            _validar_token(token)
            with hub._lock:
                info = hub._compartidos.get(file_id)
            if not info or not Path(info["ruta"]).is_file():
                raise HTTPException(status_code=404, detail="Archivo no disponible")
            return FileResponse(info["ruta"], filename=info["nombre"])

        @app_lan.post("/api/subir")
        async def subir(
            x_desk_token: str = Header(default="", alias="X-Desk-Token"),
            archivo: UploadFile = File(...),
        ) -> dict[str, Any]:
            ses = _validar_token(x_desk_token)
            nombre = _sanitizar_nombre_archivo(archivo.filename or "archivo.bin")
            destino = _carpeta_recibidos() / nombre
            if destino.exists():
                destino = _carpeta_recibidos() / f"{destino.stem}_{int(time.time())}{destino.suffix}"
            contenido = await archivo.read()
            if len(contenido) > 250 * 1024 * 1024:
                raise HTTPException(status_code=413, detail="Archivo mayor a 250 MB")
            destino.write_bytes(contenido)
            reg = {
                "id": uuid.uuid4().hex[:10],
                "nombre": destino.name,
                "ruta": str(destino),
                "tamano_kb": max(1, int(round(len(contenido) / 1024.0))),
                "origen": ses["nombre"],
                "fecha": time.strftime("%H:%M:%S"),
            }
            with hub._lock:
                hub._recibidos.append(reg)
                hub._recibidos = hub._recibidos[-40:]
            hub.registrar_notificacion("archivo", f"Archivo de {ses['nombre']}", destino.name, ses["nombre"])
            return {"ok": True, **reg}

        @app_lan.get("/api/portapapeles")
        def leer_clip(x_desk_token: str = Header(default="", alias="X-Desk-Token")) -> dict[str, Any]:
            _validar_token(x_desk_token)
            try:
                from skills.clipboard import leer_portapapeles

                res = leer_portapapeles()
                return {"ok": True, "texto": str(res.get("texto") or "")}
            except Exception:
                return {"ok": True, "texto": ""}

        @app_lan.post("/api/portapapeles")
        def escribir_clip(
            x_desk_token: str = Header(default="", alias="X-Desk-Token"),
            p: dict[str, Any] = Body(...),
        ) -> dict[str, Any]:
            _validar_token(x_desk_token)
            if not hub.sync_portapapeles:
                raise HTTPException(status_code=403, detail="Sincronización de portapapeles desactivada")
            texto = str(p.get("texto") or "")[:8000]
            try:
                from core.schemas import ParamCopiarPortapapeles
                from skills.clipboard import copiar_portapapeles

                copiar_portapapeles(ParamCopiarPortapapeles(texto=texto))
            except Exception:
                pass
            return {"ok": True}

        @app_lan.post("/api/control")
        def control_http(
            x_desk_token: str = Header(default="", alias="X-Desk-Token"),
            p: dict[str, Any] = Body(...),
        ) -> dict[str, Any]:
            _validar_token(x_desk_token)
            ok, msg = hub._ejecutar_control_remoto(p)
            return {"ok": ok, "mensaje": msg}

        @app_lan.get("/api/pantalla.jpg")
        def pantalla_jpg(token: str = "") -> Response:
            _validar_token(token)
            if not hub.permitir_control_remoto:
                raise HTTPException(status_code=403, detail="Control remoto / pantalla desactivado")
            try:
                from PIL import ImageGrab

                img = ImageGrab.grab()
                img.thumbnail((960, 540))
                buf = io.BytesIO()
                img.convert("RGB").save(buf, format="JPEG", quality=62)
                return Response(content=buf.getvalue(), media_type="image/jpeg")
            except Exception as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc

        @app_lan.get("/api/camara/estado")
        def camara_estado(token: str = "") -> dict[str, Any]:
            _validar_token(token)
            return {"ok": True, "permitir_ojos": hub.permitir_ojos, **ojos_telefono.estado()}

        @app_lan.post("/api/camara/frame")
        def camara_frame(
            x_desk_token: str = Header(default="", alias="X-Desk-Token"),
            p: dict[str, Any] = Body(...),
        ) -> dict[str, Any]:
            ses = _validar_token(x_desk_token)
            ok, msg = hub.publicar_frame_camara(
                p.get("jpeg") or p.get("frame") or "",
                ancho=int(p.get("ancho") or 0),
                alto=int(p.get("alto") or 0),
                dispositivo=str(ses.get("nombre") or "Teléfono"),
            )
            if not ok:
                raise HTTPException(status_code=422, detail=msg)
            return {"ok": True}

        @app_lan.post("/api/camara/inicio")
        def camara_inicio(
            x_desk_token: str = Header(default="", alias="X-Desk-Token"),
        ) -> dict[str, Any]:
            ses = _validar_token(x_desk_token)
            if not hub.permitir_ojos:
                raise HTTPException(status_code=403, detail="Los ojos están desactivados en esta PC")
            ojos_telefono.activar(
                dispositivo=str(ses.get("nombre") or "Teléfono"),
                fuente="cámara trasera del teléfono",
            )
            return {"ok": True, **ojos_telefono.estado()}

        @app_lan.post("/api/camara/fin")
        def camara_fin(
            x_desk_token: str = Header(default="", alias="X-Desk-Token"),
        ) -> dict[str, Any]:
            _validar_token(x_desk_token)
            ojos_telefono.desactivar(motivo="El teléfono cerró la cámara.")
            return {"ok": True, **ojos_telefono.estado()}

        @app_lan.post("/api/notificacion")
        def notificacion(
            x_desk_token: str = Header(default="", alias="X-Desk-Token"),
            p: dict[str, Any] = Body(...),
        ) -> dict[str, Any]:
            ses = _validar_token(x_desk_token)
            tipo = str(p.get("tipo") or "aviso")
            titulo = str(p.get("titulo") or ses["nombre"])
            cuerpo = str(p.get("cuerpo") or "")
            ev = hub.registrar_notificacion(tipo, titulo, cuerpo, ses["nombre"])
            if tipo == "rezume" and cuerpo.startswith(("http://", "https://")):
                try:
                    import webbrowser

                    webbrowser.open(cuerpo)
                except Exception:
                    pass
            return {"ok": True, "evento": ev}

        @app_lan.websocket("/ws")
        async def ws_endpoint(ws: WebSocket, token: str = "") -> None:
            try:
                _validar_token(token)
            except HTTPException:
                await ws.close(code=4401)
                return
            await ws.accept()
            with hub._lock:
                hub._websockets[token] = ws
                hub._loop = asyncio.get_running_loop()
            try:
                while True:
                    data = await ws.receive_json()
                    if isinstance(data, dict):
                        hub._procesar_mensaje_dispositivo(token, data)
            except WebSocketDisconnect:
                pass
            except Exception:
                pass
            finally:
                with hub._lock:
                    hub._websockets.pop(token, None)

        return app_lan

    def iniciar(self) -> dict[str, Any]:
        with self._lock:
            if self._activo:
                return self.estado()
            import uvicorn

            app_lan = self._construir_app_lan()
            cfg = uvicorn.Config(
                app_lan,
                host="0.0.0.0",  # nosec B104 - servicio LAN opt-in protegido por PIN
                port=self.puerto,
                log_level="warning",
            )
            server = uvicorn.Server(cfg)
            self._server = server
            self._activo = True

            def _run() -> None:
                try:
                    server.run()
                finally:
                    with self._lock:
                        self._activo = False
                        self._server = None

            self._hilo = threading.Thread(target=_run, daemon=True, name="atenea-desklink-hub")
            self._hilo.start()
        time.sleep(0.25)
        return self.estado()

    def detener(self) -> dict[str, Any]:
        with self._lock:
            srv = self._server
            if srv is not None:
                srv.should_exit = True
            self._activo = False
            self._websockets.clear()
        ojos_telefono.desactivar(motivo="DeskLink se detuvo.")
        return self.estado()


_HUB_SINGLETON: HubDispositivos | None = None
_HUB_LOCK = threading.Lock()


def obtener_hub() -> HubDispositivos:
    global _HUB_SINGLETON
    with _HUB_LOCK:
        if _HUB_SINGLETON is None:
            _HUB_SINGLETON = HubDispositivos()
        return _HUB_SINGLETON
