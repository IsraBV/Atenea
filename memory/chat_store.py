r"""Almacenamiento local de conversaciones y proyectos de Atenea.

Datos locales fuera del repo por defecto en %LOCALAPPDATA%\Atenea\chats.db.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

DIR_DATOS = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Atenea"
RUTA_POR_DEFECTO = DIR_DATOS / "chats.db"

# Permisos que Israel puede encender/apagar por conversación. Cada chat guarda
# su propia copia; cambiar uno no afecta a los demás.
PERMISOS_CHAT_POR_DEFECTO: dict[str, bool] = {
    "leer_archivos": True,
    "editar_archivos": True,
    "ejecutar_comandos": True,
    "investigar_web": True,
}


_ULTIMO_AHORA = ""
_BLOQUEO_AHORA = threading.Lock()


def _ahora() -> str:
    """Marca de tiempo estrictamente creciente.

    El reloj de Windows puede repetir la misma marca durante varias inserciones
    rapidas; como el historial ordena por ``creado``, eso dejaba los ultimos
    mensajes en orden aleatorio (desempataba por id, que es un UUID).
    """
    global _ULTIMO_AHORA
    with _BLOQUEO_AHORA:
        actual = datetime.now(UTC).isoformat()
        if actual <= _ULTIMO_AHORA:
            actual = (datetime.fromisoformat(_ULTIMO_AHORA) + timedelta(microseconds=1)).isoformat()
        _ULTIMO_AHORA = actual
        return actual


def _id() -> str:
    return uuid.uuid4().hex[:16]


class ChatStore:
    def __init__(self, ruta: str | Path | None = None) -> None:
        self._lock = threading.RLock()
        self.ruta = Path(ruta) if ruta is not None else RUTA_POR_DEFECTO
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._conn = sqlite3.connect(str(self.ruta), check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._init()
        try:
            self.ruta.chmod(0o600)
        except OSError:
            pass

    def _init(self) -> None:
        with self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS proyectos (
                    id TEXT PRIMARY KEY,
                    nombre TEXT NOT NULL,
                    carpeta TEXT NOT NULL DEFAULT '',
                    creado TEXT NOT NULL,
                    actualizado TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS chats (
                    id TEXT PRIMARY KEY,
                    proyecto_id TEXT,
                    titulo TEXT NOT NULL,
                    creado TEXT NOT NULL,
                    actualizado TEXT NOT NULL,
                    permisos_json TEXT NOT NULL DEFAULT '{}',
                    FOREIGN KEY(proyecto_id) REFERENCES proyectos(id) ON DELETE SET NULL
                );
                CREATE TABLE IF NOT EXISTS mensajes (
                    id TEXT PRIMARY KEY,
                    chat_id TEXT NOT NULL,
                    rol TEXT NOT NULL,
                    texto TEXT NOT NULL,
                    pensamiento TEXT NOT NULL DEFAULT '',
                    meta_json TEXT NOT NULL DEFAULT '{}',
                    creado TEXT NOT NULL,
                    FOREIGN KEY(chat_id) REFERENCES chats(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_chats_proyecto ON chats(proyecto_id, actualizado DESC);
                CREATE INDEX IF NOT EXISTS idx_chats_actualizado ON chats(actualizado DESC);
                CREATE INDEX IF NOT EXISTS idx_mensajes_chat ON mensajes(chat_id, creado ASC);
                """
            )
            # Migración para bases creadas antes de los permisos por chat.
            columnas = {
                str(fila["name"])
                for fila in self._conn.execute("PRAGMA table_info(chats)").fetchall()
            }
            if "permisos_json" not in columnas:
                self._conn.execute(
                    "ALTER TABLE chats ADD COLUMN permisos_json TEXT NOT NULL DEFAULT '{}'"
                )

    def crear_proyecto(self, nombre: str, carpeta: str = "") -> dict[str, Any]:
        nombre = str(nombre or "").strip()[:120] or "Proyecto"
        carpeta = str(carpeta or "").strip()
        ahora = _ahora()
        pid = _id()
        with self._conn:
            self._conn.execute(
                "INSERT INTO proyectos(id,nombre,carpeta,creado,actualizado) VALUES(?,?,?,?,?)",
                (pid, nombre, carpeta, ahora, ahora),
            )
        return {"id": pid, "nombre": nombre, "carpeta": carpeta, "creado": ahora, "actualizado": ahora}

    def actualizar_carpeta_proyecto(self, proyecto_id: str, carpeta: str) -> dict[str, Any] | None:
        """Guarda la carpeta detectada al crear/usar un chat de proyecto."""
        carpeta = str(carpeta or "").strip()
        if not carpeta:
            return self.obtener_proyecto(proyecto_id)
        with self._conn:
            self._conn.execute(
                "UPDATE proyectos SET carpeta=?, actualizado=? WHERE id=?",
                (carpeta, _ahora(), str(proyecto_id)),
            )
        return self.obtener_proyecto(proyecto_id)

    def listar_proyectos(self) -> list[dict[str, Any]]:
        filas = self._conn.execute(
            "SELECT id,nombre,carpeta,creado,actualizado FROM proyectos ORDER BY actualizado DESC"
        ).fetchall()
        return [dict(f) for f in filas]

    def obtener_proyecto(self, proyecto_id: str) -> dict[str, Any] | None:
        f = self._conn.execute(
            "SELECT id,nombre,carpeta,creado,actualizado FROM proyectos WHERE id=?", (str(proyecto_id),)
        ).fetchone()
        return dict(f) if f else None

    def crear_chat(self, proyecto_id: str | None = None, titulo: str = "Nuevo chat") -> dict[str, Any]:
        titulo = str(titulo or "").strip()[:120] or "Nuevo chat"
        pid = str(proyecto_id).strip() if proyecto_id else None
        if pid and not self.obtener_proyecto(pid):
            pid = None
        ahora = _ahora()
        cid = _id()
        with self._conn:
            self._conn.execute(
                "INSERT INTO chats(id,proyecto_id,titulo,creado,actualizado) VALUES(?,?,?,?,?)",
                (cid, pid, titulo, ahora, ahora),
            )
            if pid:
                self._conn.execute("UPDATE proyectos SET actualizado=? WHERE id=?", (ahora, pid))
        return {"id": cid, "proyecto_id": pid, "titulo": titulo, "creado": ahora, "actualizado": ahora}

    def listar_chats(self, proyecto_id: str | None = None, incluir_sin_proyecto: bool = True) -> list[dict[str, Any]]:
        if proyecto_id:
            filas = self._conn.execute(
                "SELECT id,proyecto_id,titulo,creado,actualizado FROM chats WHERE proyecto_id=? ORDER BY actualizado DESC",
                (str(proyecto_id),),
            ).fetchall()
        elif incluir_sin_proyecto:
            filas = self._conn.execute(
                "SELECT id,proyecto_id,titulo,creado,actualizado FROM chats ORDER BY actualizado DESC LIMIT 100"
            ).fetchall()
        else:
            filas = self._conn.execute(
                "SELECT id,proyecto_id,titulo,creado,actualizado FROM chats WHERE proyecto_id IS NULL ORDER BY actualizado DESC LIMIT 100"
            ).fetchall()
        return [dict(f) for f in filas]

    def obtener_chat(self, chat_id: str) -> dict[str, Any] | None:
        f = self._conn.execute(
            "SELECT id,proyecto_id,titulo,creado,actualizado FROM chats WHERE id=?", (str(chat_id),)
        ).fetchone()
        return dict(f) if f else None

    def obtener_permisos_chat(self, chat_id: str) -> dict[str, bool]:
        """Permisos propios de un chat; los chats sin ajustes heredan los defaults."""
        with self._lock:
            fila = self._conn.execute(
                "SELECT permisos_json FROM chats WHERE id=?", (str(chat_id),)
            ).fetchone()
        datos: dict[str, Any] = {}
        if fila is not None:
            try:
                cargado = json.loads(fila["permisos_json"] or "{}")
                if isinstance(cargado, dict):
                    datos = cargado
            except (TypeError, ValueError):
                datos = {}
        return {
            clave: bool(datos.get(clave, defecto))
            for clave, defecto in PERMISOS_CHAT_POR_DEFECTO.items()
        }

    def guardar_permisos_chat(
        self, chat_id: str, permisos: dict[str, Any]
    ) -> dict[str, bool]:
        """Guarda solo los permisos del chat indicado (aislado de los demás)."""
        actual = self.obtener_permisos_chat(chat_id)
        for clave in PERMISOS_CHAT_POR_DEFECTO:
            if clave in permisos:
                actual[clave] = bool(permisos[clave])
        with self._lock:
            with self._conn:
                self._conn.execute(
                    "UPDATE chats SET permisos_json=? WHERE id=?",
                    (json.dumps(actual, ensure_ascii=False), str(chat_id)),
                )
        return actual

    def tocar_chat(self, chat_id: str, titulo: str | None = None) -> None:
        ahora = _ahora()
        with self._conn:
            if titulo:
                self._conn.execute("UPDATE chats SET actualizado=?, titulo=? WHERE id=?", (ahora, str(titulo)[:120], str(chat_id)))
            else:
                self._conn.execute("UPDATE chats SET actualizado=? WHERE id=?", (ahora, str(chat_id)))
            row = self._conn.execute("SELECT proyecto_id FROM chats WHERE id=?", (str(chat_id),)).fetchone()
            if row and row["proyecto_id"]:
                self._conn.execute("UPDATE proyectos SET actualizado=? WHERE id=?", (ahora, row["proyecto_id"]))

    def agregar_mensaje(self, chat_id: str, rol: str, texto: str, pensamiento: str = "", meta: dict[str, Any] | None = None) -> dict[str, Any]:
        ahora = _ahora()
        mid = _id()
        meta_json = json.dumps(meta or {}, ensure_ascii=False)
        with self._lock:
            with self._conn:
                self._conn.execute(
                    "INSERT INTO mensajes(id,chat_id,rol,texto,pensamiento,meta_json,creado) VALUES(?,?,?,?,?,?,?)",
                    (mid, str(chat_id), str(rol)[:20], str(texto or ""), str(pensamiento or ""), meta_json, ahora),
                )
            self.tocar_chat(chat_id)
        return {"id": mid, "chat_id": chat_id, "rol": rol, "texto": texto, "pensamiento": pensamiento, "meta": meta or {}, "creado": ahora}

    def listar_mensajes(self, chat_id: str, limite: int = 200) -> list[dict[str, Any]]:
        with self._lock:
            filas = self._conn.execute(
                "SELECT id,chat_id,rol,texto,pensamiento,meta_json,creado FROM "
                "(SELECT id,chat_id,rol,texto,pensamiento,meta_json,creado FROM mensajes "
                "WHERE chat_id=? ORDER BY creado DESC, id DESC LIMIT ?) "
                "ORDER BY creado ASC, id ASC",
                (str(chat_id), max(1, min(int(limite), 500))),
            ).fetchall()
        out = []
        for f in filas:
            d = dict(f)
            try:
                d["meta"] = json.loads(d.pop("meta_json", "{}") or "{}")
            except Exception:
                d["meta"] = {}
                d.pop("meta_json", None)
            out.append(d)
        return out

    def borrar_mensaje(self, mensaje_id: str) -> bool:
        mid = str(mensaje_id or "").strip()
        if not mid:
            return False
        with self._lock:
            with self._conn:
                c = self._conn.execute("DELETE FROM mensajes WHERE id=?", (mid,))
                return c.rowcount > 0

    def retroceder_desde_mensaje(self, chat_id: str, mensaje_id: str, incluir_mismo: bool = True) -> list[str]:
        cid = str(chat_id or "").strip()
        mid = str(mensaje_id or "").strip()
        if not cid:
            return []
        with self._lock:
            if not mid or mid.lower() in ("ultimo", "last"):
                fila = self._conn.execute(
                    "SELECT id, rowid FROM mensajes WHERE chat_id=? AND rol='user' ORDER BY rowid DESC LIMIT 1",
                    (cid,),
                ).fetchone()
            else:
                fila = self._conn.execute("SELECT id, rowid FROM mensajes WHERE id=? AND chat_id=?", (mid, cid)).fetchone()
            if not fila:
                return []
            target_rowid = fila["rowid"]
            op = ">=" if incluir_mismo else ">"
            borrar_filas = self._conn.execute(
                f"SELECT id FROM mensajes WHERE chat_id=? AND rowid {op} ?", (cid, target_rowid)
            ).fetchall()
            ids = [r["id"] for r in borrar_filas]
            if ids:
                with self._conn:
                    self._conn.execute(
                        f"DELETE FROM mensajes WHERE chat_id=? AND rowid {op} ?", (cid, target_rowid)
                    )
            return ids

    def borrar_chat(self, chat_id: str) -> bool:
        chat_id = str(chat_id)
        with self._lock:
            with self._conn:
                existe = self._conn.execute("SELECT 1 FROM chats WHERE id=?", (chat_id,)).fetchone()
                if not existe:
                    return False
                self._conn.execute("DELETE FROM mensajes WHERE chat_id=?", (chat_id,))
                self._conn.execute("DELETE FROM chats WHERE id=?", (chat_id,))
            return True

    def borrar_proyecto(self, proyecto_id: str) -> bool:
        proyecto_id = str(proyecto_id)
        with self._lock:
            with self._conn:
                existe = self._conn.execute("SELECT 1 FROM proyectos WHERE id=?", (proyecto_id,)).fetchone()
                if not existe:
                    return False
                chats = [r["id"] for r in self._conn.execute("SELECT id FROM chats WHERE proyecto_id=?", (proyecto_id,)).fetchall()]
                for cid in chats:
                    self._conn.execute("DELETE FROM mensajes WHERE chat_id=?", (cid,))
                self._conn.execute("DELETE FROM chats WHERE proyecto_id=?", (proyecto_id,))
                self._conn.execute("DELETE FROM proyectos WHERE id=?", (proyecto_id,))
            return True

    def contexto_proyecto(self, proyecto_id: str, limite_mensajes: int = 12) -> str:
        proyecto = self.obtener_proyecto(proyecto_id)
        if not proyecto:
            return ""
        chats = self.listar_chats(proyecto_id=proyecto_id)[:3]
        partes: list[str] = [
            f"Proyecto: {proyecto.get('nombre', '')}",
        ]
        if proyecto.get("carpeta"):
            partes.append(f"Carpeta del proyecto: {proyecto['carpeta']}")
        for c in chats:
            msgs = self.listar_mensajes(c["id"], limite=limite_mensajes)
            if not msgs:
                continue
            lineas = [f"Chat: {c.get('titulo','')}"]
            for m in msgs[-limite_mensajes:]:
                rol = "Usuario" if m.get("rol") == "user" else "Atenea"
                txt = str(m.get("texto", "")).strip().replace("\n", " ")[:300]
                if txt:
                    lineas.append(f"- {rol}: {txt}")
            partes.append("\n".join(lineas))
        return "\n\n".join(partes)[:6000]

    def cerrar(self) -> None:
        self._conn.close()
