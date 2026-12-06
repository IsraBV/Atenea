"""Búsqueda profunda con SQLite FTS5 (BM25 + normalización de acentos) sobre memoria, notas y chats.

Cero consumo de VRAM y latencia de milisegundos. Permite encontrar recuerdos,
notas locales y conversaciones pasadas aunque la consulta use sinónimos parciales
o distinta acentuación.
"""
from __future__ import annotations

import os
import re
import sqlite3
import unicodedata
from pathlib import Path
from typing import Any

RAIZ_ATENEA = Path(__file__).resolve().parent.parent
DIR_DATOS_LOCAL = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Atenea"


def _normalizar_tokens(consulta: str) -> list[str]:
    sin_acentos = "".join(
        c for c in unicodedata.normalize("NFD", str(consulta or ""))
        if not unicodedata.combining(c)
    )
    tokens = re.findall(r"[A-Za-z0-9_]{2,}", sin_acentos.lower())
    stopwords = {
        "de", "la", "el", "los", "las", "un", "una", "en", "con", "por", "para",
        "del", "al", "que", "como", "sobre", "mi", "mis", "tu", "tus", "lo",
    }
    utiles = [t for t in tokens if t not in stopwords]
    return list(dict.fromkeys(utiles or tokens))[:12]


def _extraer_docs_sqlite(ruta_db: Path, fuente: str) -> list[tuple[str, str, str]]:
    if not ruta_db.is_file():
        return []
    docs: list[tuple[str, str, str]] = []
    try:
        conn = sqlite3.connect(f"file:{ruta_db}?mode=ro", uri=True, timeout=3)
        try:
            tablas = [
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            ]
            for tabla in tablas:
                cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{tabla}")').fetchall()]
                texto_cols = [
                    c for c in cols
                    if any(k in c.lower() for k in ("clave", "valor", "titulo", "contenido", "content", "texto", "resumen", "tema", "nota"))
                ]
                if not texto_cols:
                    continue
                sel = ", ".join(f'"{c}"' for c in texto_cols[:4])
                filas = conn.execute(f'SELECT {sel} FROM "{tabla}" ORDER BY rowid DESC LIMIT 500').fetchall()
                for fila in filas:
                    partes = [str(x).strip() for x in fila if x is not None and str(x).strip()]
                    if not partes:
                        continue
                    titulo = partes[0][:120]
                    cuerpo = " | ".join(partes)[:1500]
                    docs.append((f"{fuente}:{tabla}", titulo, cuerpo))
        finally:
            conn.close()
    except sqlite3.Error:
        return []
    return docs


def _extraer_notas(carpetas: list[Path]) -> list[tuple[str, str, str]]:
    docs: list[tuple[str, str, str]] = []
    vistos: set[Path] = set()
    for carp in carpetas:
        if not carp.is_dir():
            continue
        for ruta in carp.rglob("*"):
            if len(docs) >= 300:
                break
            if ruta in vistos or not ruta.is_file():
                continue
            if ruta.suffix.lower() not in {".md", ".txt", ".json"}:
                continue
            try:
                if ruta.stat().st_size > 200_000:
                    continue
                texto = ruta.read_text(encoding="utf-8", errors="ignore").strip()
                if texto:
                    vistos.add(ruta)
                    docs.append(("nota", ruta.name, texto[:2000]))
            except OSError:
                continue
    return docs


def buscar_fts5(
    consulta: str,
    *,
    limite: int = 10,
    rutas_db: list[tuple[Path, str]] | None = None,
    carpetas_notas: list[Path] | None = None,
) -> list[dict[str, Any]]:
    """Indexa en memoria con SQLite FTS5 y busca con ranking BM25 + fallback OR."""
    tokens = _normalizar_tokens(consulta)
    if not tokens:
        return []

    dbs = rutas_db if rutas_db is not None else [
        (RAIZ_ATENEA / "memoria.db", "memoria"),
        (DIR_DATOS_LOCAL / "memoria.db", "memoria_local"),
        (DIR_DATOS_LOCAL / "chats.db", "chat"),
        (RAIZ_ATENEA / "data" / "chats.db", "chat_data"),
    ]
    notas_dirs = carpetas_notas if carpetas_notas is not None else [
        DIR_DATOS_LOCAL / "notas",
        RAIZ_ATENEA / "data" / "notas",
        RAIZ_ATENEA / "notas",
    ]

    docs: list[tuple[str, str, str]] = []
    vistos_db: set[Path] = set()
    for ruta_db, etiqueta in dbs:
        res_db = ruta_db.resolve() if ruta_db.exists() else ruta_db
        if res_db in vistos_db:
            continue
        vistos_db.add(res_db)
        docs.extend(_extraer_docs_sqlite(ruta_db, etiqueta))
    docs.extend(_extraer_notas(notas_dirs))

    if not docs:
        return []

    conn = sqlite3.connect(":memory:")
    try:
        conn.execute(
            "CREATE VIRTUAL TABLE idx USING fts5("
            "fuente, titulo, contenido, tokenize='unicode61 remove_diacritics 2')"
        )
        conn.executemany("INSERT INTO idx(fuente, titulo, contenido) VALUES(?, ?, ?)", docs)

        def _consultar(expr: str) -> list[tuple[Any, ...]]:
            return conn.execute(
                "SELECT fuente, titulo, snippet(idx, 2, '[', ']', '...', 24), bm25(idx) "
                "FROM idx WHERE idx MATCH ? ORDER BY bm25(idx) LIMIT ?",
                (expr, max(1, min(30, int(limite)))),
            ).fetchall()

        # Intento 1: prefijo AND (alta precisión)
        expr_and = " AND ".join(f"{t}*" for t in tokens)
        filas = _consultar(expr_and)
        # Intento 2: prefijo OR (mayor recall para consultas con sinónimos/paráfrasis)
        if not filas and len(tokens) > 1:
            expr_or = " OR ".join(f"{t}*" for t in tokens)
            filas = _consultar(expr_or)

        return [
            {
                "fuente": str(f[0]),
                "titulo": str(f[1]),
                "fragmento": str(f[2]),
                "relevancia": round(-float(f[3]), 3),
            }
            for f in filas
        ]
    except sqlite3.Error:
        return []
    finally:
        conn.close()
