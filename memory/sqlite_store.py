"""Memoria de Atenea en SQLite (seccion 11 del Documento Maestro V5.0).

Reglas:
- Solo se guarda cuando el usuario lo ordena explicitamente (AT-11).
- El borrado es efectivo: la fila desaparece, no se marca como inactiva.
- No se almacenan datos sensibles (contrasenas, tokens, claves).
- La base usa WAL para no bloquear lecturas mientras se escribe.
"""
from __future__ import annotations

import sqlite3
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from typing import Self

from core.permissions import RAIZ

RUTA_POR_DEFECTO = RAIZ / "memoria.db"

# Patrones que nunca deben terminar en la memoria de Atenea.
_PALABRAS_SENSIBLES = (
    "contrasena",
    "password",
    "passwd",
    "token",
    "api key",
    "api_key",
    "apikey",
    "clave secreta",
    "clave privada",
    "tarjeta de credito",
)


def _normalizar(texto: str) -> str:
    base = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in base if not unicodedata.combining(c)).lower()


def _comprobar_sensible(clave: str, valor: str) -> None:
    contenido = f"{_normalizar(clave)} {_normalizar(valor)}"
    for palabra in _PALABRAS_SENSIBLES:
        if palabra in contenido:
            raise ValueError("no se guardan datos sensibles en la memoria de Atenea")


class Memoria:
    """CRUD minimo de recuerdos del usuario."""

    def __init__(self, ruta: str | Path | None = None) -> None:
        self.ruta = Path(ruta) if ruta is not None else RUTA_POR_DEFECTO
        self._en_memoria = str(self.ruta) == ":memory:"
        if not self._en_memoria:
            self.ruta.parent.mkdir(parents=True, exist_ok=True)

        self._conn = sqlite3.connect(str(self.ruta), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        if not self._en_memoria:
            self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS memoria_usuario (
                clave TEXT PRIMARY KEY,
                valor TEXT NOT NULL,
                actualizado TEXT NOT NULL
            )
            """
        )
        self._conn.commit()
        if not self._en_memoria:
            # En Windows chmod es limitado, pero en POSIX deja la base en 0600.
            try:
                self.ruta.chmod(0o600)
            except OSError:
                pass

    @staticmethod
    def _ahora() -> str:
        return datetime.now(UTC).isoformat()

    def recordar(self, clave: str, valor: str) -> None:
        """Guarda o actualiza un recuerdo. Orden explicito del usuario."""
        clave = str(clave).strip()
        valor = str(valor)
        if not clave:
            raise ValueError("la clave del recuerdo no puede estar vacia")
        _comprobar_sensible(clave, valor)
        momento = self._ahora()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO memoria_usuario (clave, valor, actualizado)
                VALUES (?, ?, ?)
                ON CONFLICT(clave) DO UPDATE SET
                    valor = excluded.valor,
                    actualizado = excluded.actualizado
                """,
                (clave, valor, momento),
            )

    def consultar(self, clave: str) -> str | None:
        fila = self._conn.execute(
            "SELECT valor FROM memoria_usuario WHERE clave = ?", (str(clave).strip(),)
        ).fetchone()
        return None if fila is None else str(fila["valor"])

    def listar(self) -> list[dict[str, str]]:
        filas = self._conn.execute(
            "SELECT clave, valor, actualizado FROM memoria_usuario ORDER BY clave"
        ).fetchall()
        return [dict(fila) for fila in filas]

    def editar(self, clave: str, valor: str) -> None:
        """Cambia el valor de un recuerdo existente; falla si no existe."""
        clave = str(clave).strip()
        valor = str(valor)
        _comprobar_sensible(clave, valor)
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE memoria_usuario SET valor = ?, actualizado = ? WHERE clave = ?",
                (valor, self._ahora(), clave),
            )
        if cursor.rowcount == 0:
            raise KeyError(f"no existe el recuerdo: {clave}")

    def olvidar(self, clave: str) -> bool:
        """Borra el recuerdo de verdad. Devuelve si existia."""
        with self._conn:
            cursor = self._conn.execute(
                "DELETE FROM memoria_usuario WHERE clave = ?", (str(clave).strip(),)
            )
        return cursor.rowcount > 0

    def cerrar(self) -> None:
        self._conn.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_excepcion: object) -> None:
        self.cerrar()
