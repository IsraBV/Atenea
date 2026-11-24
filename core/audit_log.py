"""Registro de auditoria append-only (seccion 7.2 del Documento Maestro V5.0).

Cada accion, aceptada o rechazada, deja una linea con:
fecha, origen, accion, parametros, nivel, decision y resultado (AT-10).
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.permissions import RAIZ


class RegistroAuditoria:
    def __init__(self, ruta: str | Path | None = None) -> None:
        self.ruta = Path(ruta) if ruta is not None else RAIZ / "auditoria.jsonl"
        self.ruta.parent.mkdir(parents=True, exist_ok=True)

    def registrar(
        self,
        *,
        origen: str,
        accion: str,
        parametros: dict[str, Any] | None,
        nivel: int | None,
        decision: str,
        resultado: str,
    ) -> dict[str, Any]:
        linea: dict[str, Any] = {
            "fecha": datetime.now(UTC).isoformat(),
            "origen": origen,
            "accion": accion,
            "parametros": parametros or {},
            "nivel": nivel,
            "decision": decision,
            "resultado": resultado,
        }
        with self.ruta.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(linea, ensure_ascii=False, default=str) + "\n")
        return linea

    def leer(self) -> list[dict[str, Any]]:
        if not self.ruta.exists():
            return []
        lineas = []
        for cruda in self.ruta.read_text(encoding="utf-8").splitlines():
            cruda = cruda.strip()
            if cruda:
                lineas.append(json.loads(cruda))
        return lineas
