"""Ojos de Atenea: la cámara trasera del teléfono como visión en vivo.

El Web Companion de DeskLink (``core/dispositivos_web.py``) abre la cámara del
teléfono con ``getUserMedia``, reduce cada fotograma a JPEG y lo envía a la PC
por WebSocket/HTTP. Este módulo guarda **solo el último fotograma en memoria**
(nada de disco, nada de nube) y se lo entrega al chat para que el modelo
multimodal describa lo que la cámara ve.

La fuente es opt-in y se apaga al cerrar el stream, al desactivarla desde la
vista Dispositivos o al reiniciar Atenea (nunca queda encendida sola).
"""
from __future__ import annotations

import base64
import io
import shutil
from pathlib import Path
import subprocess  # nosec B404
import threading
import time
from collections import deque
from typing import Any
from urllib.parse import quote

# Un fotograma JPEG de 640x480 con calidad media ronda 30-70 KB. El límite evita
# que un cliente defectuoso pueda inflar la memoria de la app.
MAX_FRAME_BYTES = 6 * 1024 * 1024

# Edad máxima para considerar el fotograma "en vivo" al responder un turno.
TTL_FRAME_S = 6.0

_MAGIC = {
    b"\xff\xd8\xff": "image/jpeg",
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"\x00\x00\x00\x0c": "image/heic",  # caja ISOBMFF (HEIC/HEIF de iPhone)
}

_lock = threading.RLock()
_cable_lock = threading.Lock()
_cable_stop: threading.Event | None = None
_cable_hilo: threading.Thread | None = None
_frames_ts: deque[float] = deque(maxlen=240)
_estado: dict[str, Any] = {
    "activo": False,
    "frame": b"",
    "mime": "image/jpeg",
    "ts": 0.0,
    "ancho": 0,
    "alto": 0,
    "dispositivo": "",
    "fuente": "",
    "modo": "companion",  # "companion" (navegador) o "cable" (USB + adb)
    "serial": "",
    "frames": 0,
    "iniciado": 0.0,
    "ultimo_error": "",
}


def _detectar_mime(datos: bytes) -> str:
    for firma, mime in _MAGIC.items():
        if datos.startswith(firma):
            return mime
    return ""


def _decodificar(datos: bytes | str) -> bytes:
    """Acepta bytes crudos, base64 crudo o data URL (``data:image/...;base64,...``)."""
    if isinstance(datos, bytes):
        return datos
    texto = str(datos or "").strip()
    if not texto:
        return b""
    if texto.startswith("data:"):
        _, _, resto = texto.partition(",")
        texto = resto
    try:
        return base64.b64decode(texto, validate=False)
    except ValueError:
        return b""


def activar(*, dispositivo: str = "", fuente: str = "cámara trasera") -> dict[str, Any]:
    """Marca los ojos como activos (aunque el primer fotograma aún no llegue)."""
    with _lock:
        if not _estado["activo"]:
            _estado["iniciado"] = time.time()
            _estado["ultimo_error"] = ""
        _estado["activo"] = True
        if dispositivo:
            _estado["dispositivo"] = str(dispositivo)[:80]
        if fuente:
            _estado["fuente"] = str(fuente)[:80]
        return estado()


def desactivar(*, motivo: str = "") -> dict[str, Any]:
    """Apaga los ojos y borra el último fotograma de la memoria."""
    detener_cable()
    with _lock:
        _estado["activo"] = False
        _estado["frame"] = b""
        _estado["ts"] = 0.0
        _estado["ancho"] = 0
        _estado["alto"] = 0
        _estado["dispositivo"] = ""
        _estado["fuente"] = ""
        _estado["modo"] = "companion"
        _estado["serial"] = ""
        _estado["iniciado"] = 0.0
        _frames_ts.clear()
        if motivo:
            _estado["ultimo_error"] = str(motivo)[:200]
        return estado()


def publicar_frame(
    datos: bytes | str,
    *,
    ancho: int = 0,
    alto: int = 0,
    dispositivo: str = "",
    origen: str = "companion",
) -> tuple[bool, str]:
    """Guarda un fotograma nuevo. Devuelve ``(ok, mensaje)``."""
    jpeg = _decodificar(datos)
    if not jpeg:
        return False, "fotograma vacío"
    if len(jpeg) > MAX_FRAME_BYTES:
        return False, f"fotograma demasiado grande ({len(jpeg)} bytes)"
    mime = _detectar_mime(jpeg)
    if not mime:
        with _lock:
            _estado["ultimo_error"] = "formato de imagen no reconocido"
        return False, "formato de imagen no reconocido"
    ahora = time.time()
    with _lock:
        modo = str(_estado["modo"])
        if modo == "cable" and origen != "cable":
            # El navegador puede seguir emitiendo; en modo cable manda el USB.
            return False, "los ojos están en modo cable USB"
        if origen == "cable" and not _estado["activo"]:
            return False, "los ojos están apagados"
        _estado["activo"] = True
        if not _estado["iniciado"]:
            _estado["iniciado"] = ahora
        _estado["frame"] = jpeg
        _estado["mime"] = mime
        _estado["ts"] = ahora
        _estado["ancho"] = max(0, int(ancho))
        _estado["alto"] = max(0, int(alto))
        if dispositivo:
            _estado["dispositivo"] = str(dispositivo)[:80]
        _estado["frames"] = int(_estado["frames"]) + 1
        _estado["ultimo_error"] = ""
        _frames_ts.append(ahora)
        while _frames_ts and ahora - _frames_ts[0] > 3.0:
            _frames_ts.popleft()
        return True, "ok"


def ultimo_frame(max_edad_s: float = TTL_FRAME_S) -> bytes | None:
    """Devuelve el último fotograma si los ojos están activos y es reciente."""
    ahora = time.time()
    with _lock:
        if not _estado["activo"]:
            return None
        frame = _estado["frame"]
        ts = float(_estado["ts"] or 0.0)
    if not frame or not ts:
        return None
    if max_edad_s > 0 and ahora - ts > float(max_edad_s):
        return None
    return bytes(frame)


def data_url(max_edad_s: float = TTL_FRAME_S) -> str | None:
    """Último fotograma como data URL lista para el modelo multimodal."""
    frame = ultimo_frame(max_edad_s=max_edad_s)
    if not frame:
        return None
    with _lock:
        mime = str(_estado.get("mime") or "image/jpeg")
    return f"data:{mime};base64,{base64.b64encode(frame).decode('ascii')}"


def edad_s() -> float:
    with _lock:
        ts = float(_estado["ts"] or 0.0)
    return max(0.0, time.time() - ts) if ts else 0.0


def estado() -> dict[str, Any]:
    """Resumen sin exponer el fotograma (para UI y endpoints)."""
    with _lock:
        activo = bool(_estado["activo"])
        tiene = bool(_estado["frame"])
        ts = float(_estado["ts"] or 0.0)
        iniciado = float(_estado["iniciado"] or 0.0)
        frames = [t for t in _frames_ts if time.time() - t <= 3.0]
        fps = round(len(frames) / 3.0, 1) if frames else 0.0
        return {
            "activo": activo,
            "tiene_frame": tiene,
            "fresco": bool(activo and tiene and ts and (time.time() - ts) <= TTL_FRAME_S),
            "edad_s": round(max(0.0, time.time() - ts), 2) if ts else 0.0,
            "ancho": int(_estado["ancho"]),
            "alto": int(_estado["alto"]),
            "dispositivo": str(_estado["dispositivo"] or ""),
            "fuente": str(_estado["fuente"] or ""),
            "modo": str(_estado["modo"] or "companion"),
            "serial": str(_estado["serial"] or ""),
            "frames": int(_estado["frames"]),
            "fps": fps,
            "activo_desde_s": round(max(0.0, time.time() - iniciado), 1) if iniciado else 0.0,
            "ultimo_error": str(_estado["ultimo_error"] or ""),
            "ttl_s": TTL_FRAME_S,
        }


def _serial_autorizado(adb: str, serial: str = "") -> tuple[str, str]:
    """Elige un Android autorizado por USB. Devuelve ``(serial, error)``."""
    autorizados, pendientes = _adb_dispositivos(adb)
    objetivo = str(serial or "").strip()
    if objetivo:
        if objetivo in autorizados:
            return objetivo, ""
        if objetivo in pendientes:
            return "", (
                f"El teléfono {objetivo} está conectado pero sin autorizar. Desbloquéalo y "
                "acepta el aviso «¿Permitir depuración USB?» (marca «Siempre permitir»)."
            )
        return "", f"El teléfono {objetivo} no aparece como autorizado en adb."
    if autorizados:
        return autorizados[0], ""
    if pendientes:
        return "", (
            f"El teléfono {pendientes[0]} está conectado pero sin autorizar. Desbloquéalo y "
            "acepta el aviso «¿Permitir depuración USB?» (marca «Siempre permitir»)."
        )
    return "", (
        "No hay ningún Android conectado por USB. Conéctalo, activa «Depuración USB» "
        "en Opciones de desarrollador y acepta el aviso de la PC."
    )


def _mantener_pantalla_encendida(adb: str, serial: str, *, activar: bool) -> None:
    """Evita (o restaura) el bloqueo de pantalla mientras se usa la cámara por USB."""
    valor = "3" if activar else "0"  # 3 = USB+AC
    comandos = [
        [adb, "-s", serial, "shell", "settings", "put", "global", "stay_on_while_plugged_in", valor],
        [adb, "-s", serial, "shell", "svc", "power", "stayon", "usb" if activar else "false"],
    ]
    for cmd in comandos:
        try:
            subprocess.run(  # nosec B603
                cmd, capture_output=True, text=True, timeout=5, check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass


def _adb_shell(adb: str, serial: str, *args: str, timeout: float = 5.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # nosec B603
        [adb, "-s", serial, "shell", *args],
        capture_output=True, text=True, timeout=timeout, check=False,
    )


def _pantalla_bloqueada(adb: str, serial: str) -> tuple[bool, bool]:
    """Devuelve (pantalla_apagada_o_bloqueada, keyguard_visible). Best-effort."""
    apagada = False
    keyguard = False
    try:
        cp = _adb_shell(adb, serial, "dumpsys", "window", timeout=6.0)
        out = (cp.stdout or "") + "\n" + (cp.stderr or "")
        low = out.lower()
        # señales comunes (varían por Android/Huawei)
        if "mdreaminglockscreen=true" in low or "miskeyguardshowing=true" in low or "mshowinglockscreen=true" in low:
            keyguard = True
        if "minputrestricted=true" in low and ("keyguard" in low or "lockscreen" in low):
            keyguard = True
        if "mawake=false" in low or "minteractive=false" in low or "mdisplayready=false" in low:
            apagada = True
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        cp2 = _adb_shell(adb, serial, "dumpsys", "power", timeout=5.0)
        low2 = ((cp2.stdout or "") + (cp2.stderr or "")).lower()
        if "mdisplaypowerstate=off" in low2 or "state=off" in low2 or "minteractive=false" in low2:
            apagada = True
        if "mwakefulness=asleep" in low2 or "mwakefulness=dozing" in low2:
            apagada = True
    except (OSError, subprocess.SubprocessError):
        pass
    return apagada, keyguard


def _despertar_y_desbloquear(adb: str, serial: str) -> str:
    """Best-effort: enciende pantalla y quita lockscreen no seguro (swipe/sin PIN).

    No introduce PIN/contraseña/patrón. Si hay bloqueo seguro, solo despierta y
    reporta que hace falta desbloqueo manual.
    """
    try:
        apagada, keyguard = _pantalla_bloqueada(adb, serial)
        if not apagada and not keyguard:
            return "pantalla_activa"

        # despertar pantalla
        _adb_shell(adb, serial, "input", "keyevent", "224", timeout=4.0)  # KEYCODE_WAKEUP
        time.sleep(0.4)
        _adb_shell(adb, serial, "input", "keyevent", "82", timeout=4.0)   # MENU (despierta en algunos Huawei)
        time.sleep(0.3)

        # intentar descartar keyguard no seguro
        _adb_shell(adb, serial, "wm", "dismiss-keyguard", timeout=4.0)
        time.sleep(0.3)
        # swipe hacia arriba (desbloqueo por deslizamiento, com?n en Huawei/Android)
        _adb_shell(adb, serial, "input", "swipe", "540", "1800", "540", "600", "220", timeout=5.0)
        time.sleep(0.3)
        _adb_shell(adb, serial, "input", "keyevent", "82", timeout=4.0)
        time.sleep(0.2)

        apagada2, keyguard2 = _pantalla_bloqueada(adb, serial)
        if keyguard2:
            return "keyguard_activo"
        return "desbloqueado"
    except (OSError, subprocess.SubprocessError):
        return "error"


def despertar_y_preparar_camara(adb: str, serial: str) -> str:
    """API pública: despierta la pantalla y descarta lockscreen no seguro.

    Se usa cuando el usuario pide ver por la cámara pero el teléfono quedó
    con pantalla apagada/bloqueo por deslizamiento. No introduce PIN/patrón.
    """
    return _despertar_y_desbloquear(adb, serial)


def _abrir_camara(adb: str, serial: str) -> tuple[bool, str]:
    """Abre la app nativa de Cámara y confirma que quedó al frente."""
    try:
        subprocess.run(  # nosec B603
            [
                adb,
                "-s",
                serial,
                "shell",
                "am",
                "start",
                "-a",
                "android.media.action.STILL_IMAGE_CAMERA",
            ],
            capture_output=True,
            text=True,
            timeout=12,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"No pude abrir la cámara del teléfono: {exc}"

    # Paquetes de cámara conocidos (Huawei, Google, Samsung, etc.)
    paquetes_camara = (
        "com.huawei.camera",
        "com.android.camera",
        "com.android.camera2",
        "com.google.android.GoogleCamera",
        "com.sec.android.app.camera",
        "com.miui.camera",
        "com.oneplus.camera",
        "com.oppo.camera",
        "com.vivo.camera",
    )

    def _camara_en_primer_plano() -> bool:
        """Comprueba si una app de cámara está en primer plano (vía window focus)."""
        try:
            cp = subprocess.run(  # nosec B603
                [adb, "-s", serial, "shell", "dumpsys", "window", "windows"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        salida = (cp.stdout or "").lower()
        for pkg in paquetes_camara:
            if pkg.lower() in salida and "mcurrentfocus" in salida:
                # mCurrentFocus=Window{... u0 com.huawei.camera/...}
                return True
        return False

    for _ in range(10):
        time.sleep(0.4)
        if _camara_en_primer_plano():
            return True, ""
        # Fallback: dumpsys activity activities (algunos dispositivos)
        try:
            cp = subprocess.run(  # nosec B603
                [adb, "-s", serial, "shell", "dumpsys", "activity", "activities"],
                capture_output=True,
                text=True,
                timeout=6,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        salida = cp.stdout or ""
        bajo = salida.lower()
        for linea in salida.splitlines():
            if (
                "mresumedactivity" in linea.lower()
                or "mfocusedactivity" in linea.lower()
                or "topresumedactivity" in linea.lower()
            ) and "camera" in linea.lower():
                return True, ""
        if "permissioncontroller" in bajo or "grantpermissions" in bajo:
            return False, (
                "El teléfono está pidiendo permiso de cámara. Acepta el aviso en la "
                "pantalla del Huawei y vuelve a pulsar «Ojos por cable»."
            )
    return False, (
        "No pude confirmar que la app de Cámara quedara abierta. Desbloquea el Huawei, "
        "abre la Cámara a mano y vuelve a pulsar «Ojos por cable»."
    )


def _capturar_cable(adb: str, serial: str, *, timeout: float = 6.0) -> bytes:
    """Una captura PNG de la pantalla del teléfono por USB (sin navegador)."""
    try:
        cp = subprocess.run(  # nosec B603
            [adb, "-s", serial, "exec-out", "screencap", "-p"],
            capture_output=True,
            timeout=max(2.0, float(timeout)),
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return b""
    if cp.returncode != 0:
        return b""
    return bytes(cp.stdout or b"")


def _optimizar_frame_cable(png: bytes) -> tuple[bytes, int, int]:
    """Reduce la captura a un JPEG manejable para el modelo (sin tocar el disco)."""
    try:
        from PIL import Image
    except ImportError:
        return png, 0, 0
    try:
        with Image.open(io.BytesIO(png)) as imagen:
            imagen = imagen.convert("RGB")
            ancho, alto = imagen.size
            lado_max = 1280
            if max(ancho, alto) > lado_max:
                escala = lado_max / float(max(ancho, alto))
                imagen = imagen.resize(
                    (max(1, round(ancho * escala)), max(1, round(alto * escala))),
                    Image.Resampling.LANCZOS,
                )
            buf = io.BytesIO()
            imagen.save(buf, format="JPEG", quality=72, optimize=False)
            return buf.getvalue(), imagen.width, imagen.height
    except (OSError, ValueError):
        return b"", 0, 0


def _error_cable(texto: str) -> None:
    with _lock:
        if _estado["modo"] == "cable":
            _estado["ultimo_error"] = str(texto)[:200]


def _bucle_cable(adb: str, serial: str, stop: threading.Event, fps: float) -> None:
    """Captura la pantalla de la cámara por USB a un ritmo estable."""
    intervalo = 1.0 / max(0.5, min(5.0, float(fps or 2.5)))
    fallos = 0
    while not stop.is_set():
        inicio = time.time()
        png = _capturar_cable(adb, serial, timeout=max(4.0, intervalo * 4.0))
        if stop.is_set():
            break
        if png:
            jpeg, ancho, alto = _optimizar_frame_cable(png)
            if jpeg:
                ok, _ = publicar_frame(
                    jpeg,
                    ancho=ancho,
                    alto=alto,
                    dispositivo=serial,
                    origen="cable",
                )
                if ok:
                    fallos = 0
            else:
                fallos += 1
                _error_cable("Recibí una captura del teléfono pero no pude convertirla.")
        else:
            fallos += 1
            if fallos in (3, 10, 30):
                _error_cable(
                    "No pude leer la pantalla del Huawei por USB. Mantén la app de Cámara "
                    "abierta y el teléfono desbloqueado."
                )
        espera = intervalo - (time.time() - inicio)
        if espera > 0:
            stop.wait(espera)


def iniciar_cable(*, serial: str = "", fps: float = 2.5) -> tuple[bool, str]:
    """Ojos por cable: captura la cámara del teléfono directamente por USB.

    No usa navegador, WebSocket ni base64 del teléfono: abre la app de Cámara y
    lee su pantalla con ``adb exec-out screencap``. Es el modo más estable y con
    menos carga para el teléfono.
    """
    global _cable_stop, _cable_hilo

    detener_cable()
    adb = shutil.which("adb") or ""
    if not adb:
        return False, (
            "No encontré adb. Conecta el Huawei por USB con depuración USB activada "
            "o instala las Android platform-tools."
        )
    objetivo, error = _serial_autorizado(adb, serial)
    if error:
        return False, error
    # Si la pantalla está apagada/bloqueada, intentar despertarla y quitar
    # lockscreen no seguro (swipe). Nunca se introduce PIN/contraseña/patrón.
    estado_desbloqueo = _despertar_y_desbloquear(adb, objetivo)
    if estado_desbloqueo == "keyguard_activo":
        return False, (
            "El teléfono está bloqueado con PIN/contraseña/patrón. "
            "Desbloquéalo manualmente una vez y vuelve a pedirme ver por la cámara."
        )

    abierta, mensaje = _abrir_camara(adb, objetivo)
    if not abierta and estado_desbloqueo != "pantalla_activa":
        # un reintento tras despertar (algunos dispositivos tardan en mostrar la cámara)
        _despertar_y_desbloquear(adb, objetivo)
        abierta, mensaje = _abrir_camara(adb, objetivo)
    if not abierta:
        return False, mensaje

    stop = threading.Event()
    with _cable_lock:
        _cable_stop = stop
    with _lock:
        _estado["modo"] = "cable"
        _estado["serial"] = objetivo
        _estado["ultimo_error"] = ""
    activar(dispositivo=objetivo, fuente="cámara trasera por cable USB")
    hilo = threading.Thread(
        target=_bucle_cable,
        args=(adb, objetivo, stop, fps),
        name="atenea-ojos-cable",
        daemon=True,
    )
    with _cable_lock:
        _cable_hilo = hilo
    hilo.start()
    return True, (
        f"Ojos por cable activos en {objetivo}. Apunta la cámara trasera a lo que "
        "quieras que vea; no cierres la app de Cámara del teléfono."
    )


def detener_cable(*, motivo: str = "") -> dict[str, Any]:
    """Detiene el hilo de captura USB y vuelve al modo companion."""
    global _cable_stop, _cable_hilo

    with _cable_lock:
        stop = _cable_stop
        hilo = _cable_hilo
        _cable_stop = None
        _cable_hilo = None
    if stop is not None:
        stop.set()
    if hilo is not None and hilo.is_alive() and hilo is not threading.current_thread():
        hilo.join(timeout=2.0)
    with _lock:
        serial = str(_estado.get("serial") or "")
        _estado["modo"] = "companion"
        _estado["serial"] = ""
        if motivo:
            _estado["ultimo_error"] = str(motivo)[:200]
        est = estado()
    if serial:
        adb = shutil.which("adb") or r"C:\Users\ifgom\AppData\Local\Atenea\platform-tools\adb.exe"
        if Path(adb).exists():
            _mantener_pantalla_encendida(adb, serial, activar=False)
    return est

def _adb_dispositivos(adb: str) -> tuple[list[str], list[str]]:
    """Devuelve ``(autorizados, no_autorizados)`` según ``adb devices``."""
    try:
        cp = subprocess.run(  # nosec B603
            [adb, "devices"], capture_output=True, text=True, timeout=5, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return [], []
    autorizados: list[str] = []
    pendientes: list[str] = []
    for linea in (cp.stdout or "").splitlines()[1:]:
        partes = linea.strip().split()
        if len(partes) < 2:
            continue
        if partes[1] == "device":
            autorizados.append(partes[0])
        elif partes[1] == "unauthorized":
            pendientes.append(partes[0])
    return autorizados, pendientes


def preparar_adb(*, serial: str = "", pin: str = "", puerto: int = 8766) -> tuple[bool, str]:
    """Prepara el Android conectado por USB para ser los ojos de Atenea.

    Hace dos cosas idempotentes y sin instalar nada en el teléfono:

    1. ``adb reverse tcp:8766 tcp:8766`` para que el navegador del teléfono abra
       ``http://localhost:8766`` (``localhost`` es contexto seguro y habilita
       ``getUserMedia`` aunque la PC no tenga HTTPS).
    2. Abre el Web Companion con el PIN ya puesto y el modo ojos encendido.

    Devuelve ``(ok, mensaje)`` con instrucciones claras si falta autorizar el
    teléfono, para que la vista Dispositivos las muestre tal cual.
    """
    adb = shutil.which("adb") or ""
    if not adb:
        return False, (
            "No encontré adb. Conecta el Huawei por USB con depuración USB activada "
            "o instala las Android platform-tools."
        )
    detener_cable()
    autorizados, pendientes = _adb_dispositivos(adb)
    objetivo = str(serial or "").strip()
    if objetivo and objetivo not in autorizados:
        if objetivo in pendientes:
            return False, (
                f"El teléfono {objetivo} está conectado pero sin autorizar. Desbloquéalo y "
                "acepta el aviso «¿Permitir depuración USB?» (marca «Siempre permitir»)."
            )
        return False, f"El teléfono {objetivo} no aparece como autorizado en adb."
    if not objetivo:
        if autorizados:
            objetivo = autorizados[0]
        elif pendientes:
            return False, (
                f"El teléfono {pendientes[0]} está conectado pero sin autorizar. Desbloquéalo "
                "y acepta el aviso «¿Permitir depuración USB?» (marca «Siempre permitir»)."
            )
        else:
            return False, (
                "No hay ningún Android conectado por USB. Conéctalo, activa «Depuración USB» "
                "en Opciones de desarrollador y acepta el aviso de la PC."
            )

    url = f"http://localhost:{int(puerto)}/"
    if pin:
        url += f"?pin={quote(str(pin))}&ojos=1"
    comandos = [
        [adb, "-s", objetivo, "reverse", f"tcp:{int(puerto)}", f"tcp:{int(puerto)}"],
        [
            adb,
            "-s",
            objetivo,
            "shell",
            "am",
            "start",
            "-a",
            "android.intent.action.VIEW",
            "-d",
            url,
        ],
    ]
    for cmd in comandos:
        try:
            cp = subprocess.run(  # nosec B603
                cmd, capture_output=True, text=True, timeout=15, check=False
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return False, f"adb falló: {exc}"
        if cp.returncode != 0:
            detalle = (cp.stderr or cp.stdout or "adb falló").strip()
            return False, detalle[:300]
    with _lock:
        _estado["dispositivo"] = objetivo
        _estado["ultimo_error"] = ""
    return True, (
        f"Abrí Atenea DeskLink en el teléfono ({objetivo}) por USB. Acepta el permiso de "
        "cámara una vez y Atenea empezará a ver por la cámara trasera."
    )


__all__ = [
    "MAX_FRAME_BYTES",
    "TTL_FRAME_S",
    "activar",
    "data_url",
    "desactivar",
    "edad_s",
    "estado",
    "preparar_adb",
    "publicar_frame",
    "ultimo_frame",
]
