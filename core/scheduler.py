"""Planificador persistente local (recordatorios y automatizaciones en SQLite).

Guarda tareas programadas en ``%LOCALAPPDATA%\\Atenea\\scheduler.db`` para que
sobrevivan reinicios. Soporta:
- Temporizador único (``en_minutos``)
- Repetición periódica (``cada_minutos``)
- Hora diaria fija (``hora_diaria = "HH:MM"``)
"""
from __future__ import annotations

import logging
import os
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

logger = logging.getLogger("atenea.core.scheduler")

RUTA_DB_DEFECTO = (
    Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Atenea" / "scheduler.db"
)


def _proxima_hora_diaria(hora_hhmm: str, ahora: datetime) -> datetime:
    h_str, m_str = hora_hhmm.strip().split(":", 1)
    h, m = int(h_str), int(m_str)
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError("hora_diaria debe estar entre 00:00 y 23:59")
    objetivo = ahora.replace(hour=h, minute=m, second=0, microsecond=0)
    if objetivo <= ahora:
        objetivo += timedelta(days=1)
    return objetivo


class PlanificadorLocal:
    """Gestor persistente de recordatorios y tareas programadas."""

    def __init__(
        self,
        ruta_db: Path | None = None,
        *,
        on_disparo: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.ruta_db = Path(ruta_db) if ruta_db is not None else RUTA_DB_DEFECTO
        self.on_disparo = on_disparo
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._hilo: threading.Thread | None = None
        self._inicializar()

    def _conectar(self) -> sqlite3.Connection:
        self.ruta_db.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.ruta_db), timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _inicializar(self) -> None:
        with self._lock:
            conn = self._conectar()
            try:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS tareas_programadas (
                        id TEXT PRIMARY KEY,
                        titulo TEXT NOT NULL,
                        instruccion TEXT NOT NULL,
                        tipo TEXT NOT NULL,
                        cada_minutos INTEGER DEFAULT 0,
                        hora_diaria TEXT DEFAULT '',
                        proxima_ejecucion TEXT NOT NULL,
                        ultima_ejecucion TEXT DEFAULT '',
                        activa INTEGER NOT NULL DEFAULT 1,
                        creada_en TEXT NOT NULL
                    )
                    """
                )
                conn.commit()
            finally:
                conn.close()

    def programar(
        self,
        *,
        titulo: str,
        instruccion: str,
        en_minutos: int | None = None,
        cada_minutos: int | None = None,
        hora_diaria: str = "",
        fecha_hora: str = "",
        ahora: datetime | None = None,
    ) -> dict[str, Any]:
        ref = ahora or datetime.now()
        titulo_limpio = str(titulo or "").strip()[:140]
        inst_limpia = str(instruccion or "").strip()[:1000]
        if not titulo_limpio or not inst_limpia:
            raise ValueError("se requieren titulo e instruccion para programar la tarea")

        fecha_hora_limpia = str(fecha_hora or "").strip()
        if fecha_hora_limpia:
            try:
                proxima = datetime.fromisoformat(fecha_hora_limpia.replace(" ", "T"))
            except ValueError as exc:
                raise ValueError("fecha_hora invalida (usa YYYY-MM-DD HH:MM)") from exc
            if proxima <= ref:
                raise ValueError("la fecha y hora deben estar en el futuro")
            tipo = "fecha"
            intervalo = 0
        elif hora_diaria:
            proxima = _proxima_hora_diaria(hora_diaria, ref)
            tipo = "diaria"
            intervalo = 0
        elif cada_minutos and int(cada_minutos) > 0:
            intervalo = int(cada_minutos)
            proxima = ref + timedelta(minutes=intervalo)
            tipo = "periodica"
        elif en_minutos and int(en_minutos) > 0:
            intervalo = 0
            proxima = ref + timedelta(minutes=int(en_minutos))
            tipo = "unica"
        else:
            raise ValueError("indica fecha_hora, en_minutos, cada_minutos o hora_diaria (HH:MM)")

        tid = uuid.uuid4().hex[:8]
        registro = {
            "id": tid,
            "titulo": titulo_limpio,
            "instruccion": inst_limpia,
            "tipo": tipo,
            "cada_minutos": intervalo,
            "hora_diaria": hora_diaria.strip(),
            "proxima_ejecucion": proxima.isoformat(timespec="seconds"),
            "ultima_ejecucion": "",
            "activa": 1,
            "creada_en": ref.isoformat(timespec="seconds"),
        }
        with self._lock:
            conn = self._conectar()
            try:
                conn.execute(
                    """
                    INSERT INTO tareas_programadas(
                        id, titulo, instruccion, tipo, cada_minutos, hora_diaria,
                        proxima_ejecucion, ultima_ejecucion, activa, creada_en
                    ) VALUES(
                        :id, :titulo, :instruccion, :tipo, :cada_minutos, :hora_diaria,
                        :proxima_ejecucion, :ultima_ejecucion, :activa, :creada_en
                    )
                    """,
                    registro,
                )
                conn.commit()
            finally:
                conn.close()
        return registro

    def listar(self, *, solo_activas: bool = True) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._conectar()
            try:
                q = "SELECT * FROM tareas_programadas"
                if solo_activas:
                    q += " WHERE activa = 1"
                q += " ORDER BY proxima_ejecucion ASC"
                filas = conn.execute(q).fetchall()
                return [dict(f) for f in filas]
            finally:
                conn.close()

    def cancelar(self, id_tarea: str) -> bool:
        tid = str(id_tarea or "").strip()
        if not tid:
            return False
        with self._lock:
            conn = self._conectar()
            try:
                cur = conn.execute(
                    "UPDATE tareas_programadas SET activa = 0 WHERE id = ? AND activa = 1",
                    (tid,),
                )
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def tick(self, ahora: datetime | None = None) -> list[dict[str, Any]]:
        """Evalúa tareas vencidas, actualiza su próxima ejecución y dispara callbacks."""
        ref = ahora or datetime.now()
        ref_iso = ref.isoformat(timespec="seconds")
        disparadas: list[dict[str, Any]] = []
        with self._lock:
            conn = self._conectar()
            try:
                filas = conn.execute(
                    "SELECT * FROM tareas_programadas WHERE activa = 1 AND proxima_ejecucion <= ?",
                    (ref_iso,),
                ).fetchall()
                for fila in filas:
                    tarea = dict(fila)
                    disparadas.append(tarea)
                    tipo = tarea["tipo"]
                    if tipo == "unica":
                        conn.execute(
                            "UPDATE tareas_programadas SET activa = 0, ultima_ejecucion = ? WHERE id = ?",
                            (ref_iso, tarea["id"]),
                        )
                    elif tipo == "periodica":
                        prox = (ref + timedelta(minutes=max(1, int(tarea["cada_minutos"] or 1)))).isoformat(
                            timespec="seconds"
                        )
                        conn.execute(
                            "UPDATE tareas_programadas SET ultima_ejecucion = ?, proxima_ejecucion = ? WHERE id = ?",
                            (ref_iso, prox, tarea["id"]),
                        )
                    elif tipo == "diaria":
                        prox = _proxima_hora_diaria(tarea["hora_diaria"], ref + timedelta(seconds=1)).isoformat(
                            timespec="seconds"
                        )
                        conn.execute(
                            "UPDATE tareas_programadas SET ultima_ejecucion = ?, proxima_ejecucion = ? WHERE id = ?",
                            (ref_iso, prox, tarea["id"]),
                        )
                conn.commit()
            finally:
                conn.close()

        for tarea in disparadas:
            logger.info("Tarea programada disparada: %s (%s)", tarea["id"], tarea["titulo"])
            if callable(self.on_disparo):
                try:
                    self.on_disparo(tarea)
                except Exception:
                    logger.warning("Error en callback de tarea programada %s", tarea["id"], exc_info=True)
        return disparadas

    def iniciar_daemon(self, intervalo_segundos: float = 15.0) -> None:
        if self._hilo is not None and self._hilo.is_alive():
            return
        self._stop.clear()

        def _loop() -> None:
            while not self._stop.wait(intervalo_segundos):
                try:
                    self.tick()
                except Exception:
                    logger.debug("Error en tick del planificador", exc_info=True)

        self._hilo = threading.Thread(target=_loop, daemon=True, name="atenea-scheduler")
        self._hilo.start()

    def detener_daemon(self) -> None:
        self._stop.set()


_INSTANCIA: PlanificadorLocal | None = None


def obtener_planificador() -> PlanificadorLocal:
    global _INSTANCIA
    if _INSTANCIA is None:
        _INSTANCIA = PlanificadorLocal()
    return _INSTANCIA


def configurar_planificador(instancia: PlanificadorLocal | None) -> None:
    global _INSTANCIA
    _INSTANCIA = instancia


def construir_xml_toast(titulo: str, mensaje: str) -> str:
    """Construye el XML seguro para una notificación Toast nativa de Windows."""
    import html

    t = html.escape(str(titulo or "Atenea")[:120])
    m = html.escape(str(mensaje or "")[:280])
    return (
        "<toast><visual><binding template='ToastGeneric'>"
        f"<text>Atenea — {t}</text><text>{m}</text>"
        "</binding></visual></toast>"
    )


def notificar_windows(titulo: str, mensaje: str) -> bool:
    """Muestra una notificación Toast nativa en Windows 10/11 sin dependencias externas."""
    import subprocess
    import sys

    if sys.platform != "win32":
        return False
    xml_toast = construir_xml_toast(titulo, mensaje)
    # Pasar el XML por variable de entorno evita cualquier problema de escapado en PowerShell
    ps_script = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null; "
        "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null; "
        "$xml = New-Object Windows.Data.Xml.Dom.XmlDocument; "
        "$xml.LoadXml($env:ATENEA_TOAST_XML); "
        "$toast = [Windows.UI.Notifications.ToastNotification]::new($xml); "
        "$appId = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'; "
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show($toast)"
    )
    env = dict(os.environ)
    env["ATENEA_TOAST_XML"] = xml_toast
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
            env=env,
            capture_output=True,
            timeout=6,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
        )
        return proc.returncode == 0
    except Exception:
        return False
