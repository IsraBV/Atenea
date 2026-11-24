"""Integridad del codigo nucleo de Atenea (seccion 7.2 del Documento Maestro V5.0).

Genera un manifiesto SHA-256 del codigo y lo verifica al arrancar. Si un archivo
cambia, desaparece o aparece uno nuevo, la terminal avisa antes de usar Atenea.
El manifiesto no se actualiza solo: regenerarlo es una accion explicita.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from core.permissions import RAIZ

MANIFIESTO_POR_DEFECTO = RAIZ / "config" / "integridad.json"

# Carpetas que nunca forman parte del codigo revisado.
_IGNORAR = {
    ".git",
    ".venv",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "node_modules",
}


def _sha256(ruta: Path) -> str:
    """Calcula SHA-256 del contenido canónico del archivo.

    Normaliza finales de línea CRLF/CR a LF antes de hashear para que el
    manifiesto sea consistente entre generación y verificación independientemente
    de la conversión de Git en el checkout (p. ej. core.autocrlf en Windows).
    """
    digest = hashlib.sha256()
    data = ruta.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    digest.update(data)
    return digest.hexdigest()


def calcular_hashes(base: str | Path = RAIZ) -> dict[str, str]:
    """Devuelve {ruta_relativa: sha256} de los .py del arbol indicado."""
    raiz = Path(base).resolve()
    hashes: dict[str, str] = {}
    for ruta in sorted(raiz.rglob("*.py")):
        relativa = ruta.relative_to(raiz)
        if any(parte in _IGNORAR for parte in relativa.parts):
            continue
        if ruta.is_symlink() or not ruta.is_file():
            continue
        hashes[relativa.as_posix()] = _sha256(ruta)
    return hashes


def guardar_manifiesto(
    base: str | Path = RAIZ,
    destino: str | Path = MANIFIESTO_POR_DEFECTO,
) -> Path:
    """Calcula los hashes y escribe el manifiesto JSON."""
    ruta_destino = Path(destino)
    ruta_destino.parent.mkdir(parents=True, exist_ok=True)
    datos = {
        "version": 1,
        "generado": datetime.now(UTC).isoformat(),
        "algoritmo": "sha256",
        "archivos": calcular_hashes(base),
    }
    ruta_destino.write_text(
        json.dumps(datos, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return ruta_destino


def cargar_manifiesto(destino: str | Path = MANIFIESTO_POR_DEFECTO) -> dict[str, str]:
    datos = json.loads(Path(destino).read_text(encoding="utf-8"))
    archivos = datos.get("archivos")
    if not isinstance(archivos, dict):
        raise TypeError("manifiesto de integridad invalido: falta 'archivos'")
    return {str(clave): str(valor) for clave, valor in archivos.items()}


@dataclass(slots=True)
class InformeIntegridad:
    modificados: list[str]
    faltantes: list[str]
    nuevos: list[str]

    @property
    def ok(self) -> bool:
        return not (self.modificados or self.faltantes or self.nuevos)

    def mensaje(self) -> str:
        if self.ok:
            return "Integridad del nucleo: OK."
        lineas = ["AVISO DE INTEGRIDAD: el codigo cambio desde el ultimo manifiesto."]
        if self.modificados:
            lineas.append("  modificados: " + ", ".join(self.modificados))
        if self.faltantes:
            lineas.append("  faltantes: " + ", ".join(self.faltantes))
        if self.nuevos:
            lineas.append("  nuevos: " + ", ".join(self.nuevos))
        lineas.append("Si el cambio es intencional, regenera config/integridad.json.")
        return "\n".join(lineas)


def verificar(
    base: str | Path = RAIZ,
    manifiesto: str | Path | dict[str, str] = MANIFIESTO_POR_DEFECTO,
) -> InformeIntegridad:
    """Compara el arbol actual con el manifiesto y clasifica las diferencias."""
    esperado = (
        manifiesto
        if isinstance(manifiesto, dict)
        else cargar_manifiesto(Path(manifiesto))
    )
    actual = calcular_hashes(base)
    modificados = sorted(
        ruta
        for ruta, hash_actual in actual.items()
        if ruta in esperado and esperado[ruta] != hash_actual
    )
    faltantes = sorted(ruta for ruta in esperado if ruta not in actual)
    nuevos = sorted(ruta for ruta in actual if ruta not in esperado)
    return InformeIntegridad(modificados, faltantes, nuevos)


def verificar_nucleo(
    base: str | Path = RAIZ,
    manifiesto: str | Path = MANIFIESTO_POR_DEFECTO,
) -> str | None:
    """Aviso listo para imprimir al arrancar, o None si todo esta bien."""
    ruta_manifiesto = Path(manifiesto)
    if not ruta_manifiesto.exists():
        return None
    try:
        informe = verificar(base, ruta_manifiesto)
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return "AVISO DE INTEGRIDAD: no se pudo leer el manifiesto."
    return None if informe.ok else informe.mensaje()


def _cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Integridad del codigo de Atenea")
    sub = parser.add_subparsers(dest="comando", required=True)

    generar = sub.add_parser("generar", help="crear el manifiesto SHA-256")
    generar.add_argument("--base", default=str(RAIZ))
    generar.add_argument("--manifiesto", default=str(MANIFIESTO_POR_DEFECTO))

    revisar = sub.add_parser("verificar", help="comparar con el manifiesto")
    revisar.add_argument("--base", default=str(RAIZ))
    revisar.add_argument("--manifiesto", default=str(MANIFIESTO_POR_DEFECTO))

    args = parser.parse_args(argv)
    if args.comando == "generar":
        destino = guardar_manifiesto(Path(args.base), Path(args.manifiesto))
        print(f"Manifiesto generado: {destino}")
        return 0

    informe = verificar(Path(args.base), Path(args.manifiesto))
    print(informe.mensaje())
    return 0 if informe.ok else 1


if __name__ == "__main__":
    raise SystemExit(_cli())
