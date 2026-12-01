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
