"""Terminal de shell completo e instalación de paquetes (N3).

Solo se alcanza a través del orquestador: permisos N3, confirmación (salvo
modo desarrollador), cuota, auditoría y parada de emergencia siguen vigentes.
El ``cwd`` y el comando se validan antes de tocar el sistema; Atenea tiene
prohibido operar sobre su propio código.
"""
from __future__ import annotations

import subprocess  # nosec B404
import sys
from pathlib import Path
from typing import Any

from core.permissions import PermissionDenied

_LIMITE_SALIDA = 20000
_LIMITE_PASO = 1000
_LIMITE_DETALLE = 4000
_CARACTERES_PROHIBIDOS_EXTRA = set(";&|`$<>()\n\r")


def _recortar(texto: str) -> str:
    texto = (texto or "").strip()
    if len(texto) <= _LIMITE_SALIDA:
        return texto
    mitad = _LIMITE_SALIDA // 2
    return f"{texto[:mitad]}\n...[salida recortada]...\n{texto[-mitad:]}"


def _paso_comando(comando: str) -> str:
    """Etiqueta corta para el paso; el comando íntegro va en el detalle."""
    if len(comando) <= _LIMITE_PASO:
        return f"Terminal: {comando}"
    return f"Terminal: {comando[:_LIMITE_PASO]}...[ver detalle]"


def _detalle_comando(comando: str, cwd: Path, resultado: str = "") -> str:
    texto = comando if len(comando) <= _LIMITE_DETALLE else comando[:_LIMITE_DETALLE] + "...[recortado]"
    detalle = f"$ {texto}\ncwd: {cwd}"
    if resultado:
        detalle = f"{detalle}\n{resultado}"
    from core import progreso

    return progreso.redactar_detalle(detalle)


def _ejecutar(comando: str, permisos: Any, timeout: int) -> str:
    """Ejecuta ya validado; ``shell=True`` da el shell completo pedido.

    El comando se publica en el bus de progreso para que aparezca en el bloque
    «Thought» del chat mientras se ejecuta y en el historial después.
    """
    from core import progreso

    comando = permisos.validar_comando_terminal(comando)
    cwd = permisos.validar_cwd_terminal("")
    comando_visible = progreso.redactar_detalle(comando)
    paso = _paso_comando(comando_visible)
    pid = progreso.actual()
    detalle = _detalle_comando(comando_visible, cwd)
    progreso.registrar_paso(pid, paso, "en_curso", detalle)
    progreso.registrar_actividad(
        "terminal",
        "Ejecutando comando en terminal",
        recurso=str(cwd),
        detalle=detalle,
        estado="en_curso",
        pid=pid,
    )

    try:
        resultado = subprocess.run(
            comando,
            shell=True,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )  # nosec B602 - shell completo autorizado por Israel, N3 auditado
    except subprocess.TimeoutExpired:
        progreso.registrar_paso(
            pid, paso, "error", _detalle_comando(comando, cwd, f"timeout de {timeout}s")
        )
        progreso.registrar_actividad(
            "terminal",
            "Falló comando de terminal por tiempo de espera",
            recurso=str(cwd),
            detalle=_detalle_comando(comando, cwd, f"timeout de {timeout}s"),
            estado="error",
            pid=pid,
        )
        raise PermissionDenied(
            f"el comando supero el limite de {timeout} segundos"
        ) from None
    except Exception as exc:  # se refleja en el thought del chat
        progreso.registrar_paso(
            pid, paso, "error", _detalle_comando(comando, cwd, f"error: {exc}"[:200])
        )
        progreso.registrar_actividad(
            "terminal",
            "Falló comando de terminal",
            recurso=str(cwd),
            detalle=_detalle_comando(comando, cwd, f"error: {exc}"[:200]),
            estado="error",
            pid=pid,
        )
        raise

    resultado_texto = f"codigo {resultado.returncode}"
    progreso.registrar_paso(
        pid, paso, "listo", _detalle_comando(comando, cwd, resultado_texto)
    )
    progreso.registrar_actividad(
        "terminal",
        "Ejecutó comando de terminal",
        recurso=str(cwd),
        detalle=_detalle_comando(comando, cwd, resultado_texto),
        estado="listo" if resultado.returncode == 0 else "error",
        pid=pid,
    )

    partes = [f"Comando ejecutado en {cwd} (codigo {resultado.returncode})."]
    salida = _recortar(resultado.stdout or "")
    errores = _recortar(resultado.stderr or "")
    if salida:
        partes.append(f"Salida:\n{salida}")
    if errores:
        partes.append(f"Errores:\n{errores}")
    return "\n".join(partes)


def ejecutar_terminal(parametros: Any, permisos: Any) -> str:
    comando = str(getattr(parametros, "comando", "") or "")
    timeout = int(getattr(parametros, "timeout", 120) or 120)
    return _ejecutar(comando, permisos, timeout)


def _validar_extra(extra: str) -> str:
    limpio = str(extra or "").strip()
    if any(c in limpio for c in _CARACTERES_PROHIBIDOS_EXTRA):
        raise PermissionDenied("los argumentos extra contienen caracteres de shell no permitidos")
    return limpio


def instalar_paquete(parametros: Any, permisos: Any) -> str:
    gestor = str(getattr(parametros, "gestor", "pip") or "pip").strip().lower()
    paquete = permisos.validar_paquete(getattr(parametros, "paquete", ""), gestor)
    extra = _validar_extra(getattr(parametros, "extra", ""))
    partes_extra = extra.split() if extra else []

    if gestor == "pip":
        argv = [sys.executable, "-m", "pip", "install", paquete]
    elif gestor == "winget":
        argv = [
            "winget",
            "install",
            "--id",
            paquete,
            "--accept-package-agreements",
            "--accept-source-agreements",
            "--silent",
        ]
    else:
        argv = ["npm", "install", "-g", paquete]

    comando = subprocess.list2cmdline([*argv, *partes_extra])
    return _ejecutar(comando, permisos, 600)


# ------------------------------------------------------- procesos en segundo plano
from collections import deque
import threading
import time
import uuid

_BLOQUEO_PROCESOS = threading.Lock()
_PROCESOS_FONDO: dict[str, dict[str, Any]] = {}
_MAX_PROCESOS_FONDO = 8
_MAX_LINEAS_LOG = 300


def _drenar_salida(proc: subprocess.Popen[str], buffer: deque[str]) -> None:
    try:
        if proc.stdout is None:
            return
        for linea in proc.stdout:
            buffer.append(linea.rstrip("\r\n"))
    except Exception:
        pass


def iniciar_proceso_fondo(parametros: Any, permisos: Any) -> dict[str, Any]:
    """Inicia un proceso de desarrollo en segundo plano (servidor dev, watcher, etc.)."""
    from core import progreso

    comando_raw = str(getattr(parametros, "comando", "") or "")
    cwd_raw = str(getattr(parametros, "cwd", "") or "")
    comando = permisos.validar_comando_terminal(comando_raw)
    cwd = permisos.validar_cwd_terminal(cwd_raw)

    with _BLOQUEO_PROCESOS:
        activos = [p for p in _PROCESOS_FONDO.values() if p["proc"].poll() is None]
        if len(activos) >= _MAX_PROCESOS_FONDO:
            raise PermissionDenied(
                f"ya hay {_MAX_PROCESOS_FONDO} procesos en segundo plano activos; detén alguno primero"
            )

    proc = subprocess.Popen(
        comando,
        shell=True,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
    )  # nosec B602 - comando validado N3 por permisos
    buffer: deque[str] = deque(maxlen=_MAX_LINEAS_LOG)
    hilo = threading.Thread(
        target=_drenar_salida, args=(proc, buffer), daemon=True, name=f"atenea-bg-{proc.pid}"
    )
    hilo.start()

    id_proc = uuid.uuid4().hex[:8]
    with _BLOQUEO_PROCESOS:
        _PROCESOS_FONDO[id_proc] = {
            "id": id_proc,
            "pid": proc.pid,
            "comando": progreso.redactar_detalle(comando),
            "cwd": str(cwd),
            "proc": proc,
            "buffer": buffer,
            "iniciado_en": time.time(),
        }

    # Esperar brevemente para capturar logs iniciales o errores inmediatos de arranque
    time.sleep(0.4)
    codigo = proc.poll()
    inicial = "\n".join(list(buffer)[-25:])
    estado = "activo" if codigo is None else f"terminado (código {codigo})"
    progreso.registrar_actividad(
        "terminal_fondo",
        f"Proceso en fondo {id_proc} ({estado})",
        recurso=str(cwd),
    )
    return {
        "status": "ok" if codigo in (None, 0) else "error",
        "id_proceso": id_proc,
        "pid": proc.pid,
        "estado": estado,
        "exit_code": codigo,
        "salida_inicial": inicial,
        "mensaje": f"Proceso `{id_proc}` (PID {proc.pid}) {estado}."
        + (f"\nSalida inicial:\n{inicial}" if inicial else ""),
    }


def ver_proceso_fondo(parametros: Any, permisos: Any = None) -> dict[str, Any]:
    """Lista procesos en segundo plano o consulta las últimas líneas de salida de uno."""
    id_proc = str(getattr(parametros, "id_proceso", "") or "").strip()
    lineas = max(1, min(_MAX_LINEAS_LOG, int(getattr(parametros, "lineas", 60) or 60)))

    with _BLOQUEO_PROCESOS:
        if not id_proc:
            resumen = []
            for pid_id, info in _PROCESOS_FONDO.items():
                code = info["proc"].poll()
                resumen.append({
                    "id_proceso": pid_id,
                    "pid": info["pid"],
                    "estado": "activo" if code is None else f"terminado ({code})",
                    "comando": info["comando"][:120],
                    "cwd": info["cwd"],
                })
            if not resumen:
                return {"status": "ok", "procesos": [], "mensaje": "No hay procesos en segundo plano registrados."}
            texto = "\n".join(
                f"- `{p['id_proceso']}` (PID {p['pid']}, {p['estado']}): {p['comando']}"
                for p in resumen
            )
            return {"status": "ok", "procesos": resumen, "mensaje": texto}

        info = _PROCESOS_FONDO.get(id_proc)
        if info is None:
            return {"status": "error", "error": f"No existe el proceso en fondo '{id_proc}'."}
        code = info["proc"].poll()
        ultimas = "\n".join(list(info["buffer"])[-lineas:])
        estado = "activo" if code is None else f"terminado (código {code})"
        return {
            "status": "ok",
            "id_proceso": id_proc,
            "pid": info["pid"],
            "estado": estado,
            "exit_code": code,
            "salida": ultimas,
            "mensaje": f"Proceso `{id_proc}` ({estado}):\n{ultimas or '(sin salida todavía)'}",
        }


def detener_proceso_fondo(parametros: Any, permisos: Any = None) -> dict[str, Any]:
    """Detiene un proceso en segundo plano iniciado previamente por Atenea."""
    id_proc = str(getattr(parametros, "id_proceso", "") or "").strip()
    with _BLOQUEO_PROCESOS:
        info = _PROCESOS_FONDO.get(id_proc)
    if info is None:
        return {"status": "error", "error": f"No existe el proceso en fondo '{id_proc}'."}

    proc: subprocess.Popen[str] = info["proc"]
    if proc.poll() is None:
        try:
            if sys.platform == "win32":
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
            else:
                proc.terminate()
                proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
    return {
        "status": "ok",
        "id_proceso": id_proc,
        "pid": info["pid"],
        "mensaje": f"Proceso en segundo plano `{id_proc}` (PID {info['pid']}) detenido.",
    }
