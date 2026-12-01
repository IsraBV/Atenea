"""Skills de archivos (N1/N2/N3).

Reglas:
- Todo pasa por ``Permisos.validar_ruta`` (rutas canonizadas, sin '..', sin UNC).
- Una skill nunca escribe dentro del codigo de Atenea (AT-09).
- Leer fuera de las carpetas autorizadas se deniega.
"""
from __future__ import annotations

import re
import shutil
import subprocess  # nosec B404
import tempfile
from pathlib import Path
from typing import Any

from docx import Document

from brain.documentos import (
    LIMITE_ARCHIVO_BYTES,
    extensiones_soportadas,
    extraer_texto,
)
from core.permissions import RAIZ, PermissionDenied
from core.snapshots import guardar_snapshot_archivo

_LIMITE_LECTURA = LIMITE_ARCHIVO_BYTES
_CARPETAS_INTERNAS_ATENEA = {"brain", "skills", "core", "api", "config", "memory", "monitoring", ".venv", ".git"}


def _bloquear_codigo(destino: Path, accion: str = "escribir dentro de") -> None:
    """Defensa en profundidad: no se puede escribir ni escarbar en el código interno de Atenea."""
    cand = destino.resolve()
    if cand == RAIZ:
        raise PermissionDenied("Atenea tiene prohibido acceder o modificar su propia carpeta raíz interna")
    if cand.is_relative_to(RAIZ):
        if accion == "escribir dentro de":
            raise PermissionDenied("una skill no puede escribir dentro del codigo de Atenea")
        rel = cand.relative_to(RAIZ)
        primer_segmento = rel.parts[0] if rel.parts else ""
        if primer_segmento in _CARPETAS_INTERNAS_ATENEA or cand.name.startswith(".env") or "token" in cand.name.lower():
            raise PermissionDenied(f"Atenea tiene prohibido {accion} sus archivos internos de código o configuración")


def escribir_texto(ruta: str | Path, contenido: str, permisos: Any) -> str:
    from core import progreso

    destino = permisos.validar_ruta(ruta, escritura=True)
    _bloquear_codigo(Path(destino))
    existia = Path(destino).is_file()
    with progreso.Etapa(
        "Editando archivo" if existia else "Creando archivo",
        detalle=str(destino),
    ):
        guardar_snapshot_archivo(destino)
        Path(destino).parent.mkdir(parents=True, exist_ok=True)
        Path(destino).write_text(contenido, encoding="utf-8")
    progreso.registrar_actividad(
        "archivo_editado" if existia else "archivo_creado",
        "Editó archivo" if existia else "Creó archivo",
        recurso=str(destino),
    )
    return f"Escrito: {destino}"


def _nombre_seguro(titulo: str, extension: str) -> str:
    limpio = re.sub(r"[^A-Za-z0-9 _-]+", "", titulo).strip().replace(" ", "_")
    return f"{limpio or 'documento'}.{extension}"


def listar_archivos(parametros: Any, permisos: Any) -> str:
    from core import progreso

    carpeta = permisos.validar_ruta(parametros.carpeta)
    _bloquear_codigo(carpeta, accion="listar o explorar en")
    with progreso.Etapa("Listando archivos", detalle=str(carpeta.name or carpeta)):
        if not carpeta.exists():
            return f"No existe la carpeta: {carpeta}"
        if not carpeta.is_dir():
            return f"No es una carpeta: {carpeta}"
        nombres = sorted(p.name for p in carpeta.iterdir())
        progreso.registrar_actividad(
            "directorio_listado",
            f"Listó {len(nombres)} elemento(s)",
            recurso=str(carpeta),
            detalle=", ".join(nombres[:30])
            + (f", y {len(nombres) - 30} más" if len(nombres) > 30 else ""),
        )
        if not nombres:
            return f"{carpeta} esta vacia"
        return f"Contenido de {carpeta}:\n" + "\n".join(nombres)


def leer_archivo(parametros: Any, permisos: Any) -> str:
    from core import progreso

    ruta = permisos.validar_ruta(parametros.ruta)
    _bloquear_codigo(ruta, accion="escarbar o leer dentro de")
    with progreso.Etapa("Leyendo archivo", detalle=str(ruta.name or ruta)):
        if not ruta.is_file():
            return f"No existe el archivo: {ruta}"
        if ruta.stat().st_size > _LIMITE_LECTURA:
            return f"Archivo demasiado grande para leer en 0.1: {ruta}"
        if ruta.suffix.lower() in extensiones_soportadas():
            # R4/C10: el texto extraído se devuelve como dato al usuario; nunca se
            # reenvía al cerebro para que decida acciones.
            try:
                texto = extraer_texto(ruta).texto
            except (OSError, ValueError, RuntimeError) as exc:
                progreso.registrar_actividad(
                    "archivo_leido", "No pudo leer archivo", recurso=str(ruta),
                    estado="error", detalle=str(exc),
                )
                return f"No se pudo extraer texto del documento: {exc}"
        else:
            texto = ruta.read_text(encoding="utf-8", errors="replace")
        progreso.registrar_actividad(
            "archivo_leido", "Leyó archivo", recurso=str(ruta)
        )
        return texto


def crear_documento(parametros: Any, permisos: Any) -> str:
    if permisos.config.carpeta_salida is None:
        raise PermissionDenied("no hay carpeta de salida configurada")
    salida = permisos.validar_ruta(permisos.config.carpeta_salida, escritura=True)
    if not salida.exists():
        try:
            salida.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
    if not salida.is_dir():
        raise PermissionDenied("la carpeta de salida no existe o no es directorio")

    # Soporte para múltiples documentos en una sola llamada
    docs = getattr(parametros, "documentos", None)
    if docs and isinstance(docs, list):
        creados = []
        for d in docs:
            if isinstance(d, dict):
                t_tipo = str(d.get("tipo", "word")).lower()
                t_tit = str(d.get("titulo", "documento")).strip() or "documento"
                t_cont = str(d.get("contenido", ""))
                if len(t_cont.encode("utf-8")) > _LIMITE_LECTURA:
                    creados.append(f"Error en '{t_tit}': contenido supera 1 MiB")
                    continue
                if t_tipo in ("latex", "pdf"):
                    creados.append(_crear_latex(t_tit, t_cont, salida, permisos))
                else:
                    creados.append(_crear_word(t_tit, t_cont, salida))
        if creados:
            return "\n".join(creados)

    # Documento individual
    cont = getattr(parametros, "contenido", "") or ""
    if len(cont.encode("utf-8")) > _LIMITE_LECTURA:
        raise ValueError("el contenido del documento supera el limite de 1 MiB")
    tipo = getattr(parametros, "tipo", "word")
    titulo = getattr(parametros, "titulo", "documento") or "documento"
    if tipo in ("latex", "pdf"):
        return _crear_latex(titulo, cont, salida, permisos)
    return _crear_word(titulo, cont, salida)


def _crear_word(titulo: str, contenido: str, salida: Path) -> str:
    from core import progreso

    destino = salida / _nombre_seguro(titulo, "docx")
    with progreso.Etapa("Creando documento Word", detalle=str(destino)):
        guardar_snapshot_archivo(destino)
        documento = Document()
        documento.add_heading(titulo, level=1)
        for linea in contenido.splitlines():
            documento.add_paragraph(linea)
        documento.save(str(destino))
    progreso.registrar_actividad(
        "archivo_creado", "Creó documento Word", recurso=str(destino)
    )
    return f"Documento Word creado: {destino}"


def _escapar_latex(texto: str) -> str:
    reemplazos = {
        "\\": r"\textbackslash{}",
        "{": r"\{",
        "}": r"\}",
        "$": r"\$",
        "&": r"\&",
        "%": r"\%",
        "#": r"\#",
        "_": r"\_",
        "^": r"\textasciicircum{}",
        "~": r"\textasciitilde{}",
    }
    return "".join(reemplazos.get(caracter, caracter) for caracter in texto)


def _crear_latex(titulo: str, contenido: str, salida: Path, permisos: Any) -> str:
    from core import progreso

    compilador = shutil.which("pdflatex")
    if compilador is None:
        raise FileNotFoundError("pdflatex no esta instalado; instala MiKTeX o TeX Live")

    nombre = _nombre_seguro(titulo, "tex")
    destino_tex = salida / nombre
    cuerpo = "\n\\par\n".join(_escapar_latex(linea) for linea in contenido.splitlines())
    fuente = (
        "\\documentclass{article}\n"
        "\\usepackage[utf8]{inputenc}\n"
        "\\begin{document}\n"
        f"\\section*{{{_escapar_latex(titulo)}}}\n"
        f"{cuerpo}\n"
        "\\end{document}\n"
    )
    with progreso.Etapa("Creando archivo LaTeX", detalle=str(destino_tex)):
        destino_tex.write_text(fuente, encoding="utf-8")
    progreso.registrar_actividad(
        "archivo_creado", "Creó archivo LaTeX", recurso=str(destino_tex)
    )

    with tempfile.TemporaryDirectory(prefix="atenea-latex-") as temporal:
        carpeta_temporal = Path(temporal)
        archivo_temporal = carpeta_temporal / nombre
        archivo_temporal.write_text(fuente, encoding="utf-8")
        with progreso.Etapa("Compilando documento LaTeX", detalle=nombre):
            resultado = subprocess.run(
                [
                    compilador,
                    "-no-shell-escape",
                    "-interaction=nonstopmode",
                    "-halt-on-error",
                    f"-output-directory={temporal}",
                    str(archivo_temporal),
                ],
                cwd=temporal,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
                shell=False,
            )  # nosec B603
        if resultado.returncode != 0:
            detalle = (resultado.stderr or resultado.stdout)[-2000:]
            raise RuntimeError(f"pdflatex fallo ({resultado.returncode}): {detalle}")
        pdf_temporal = carpeta_temporal / f"{Path(nombre).stem}.pdf"
        if not pdf_temporal.is_file():
            raise RuntimeError("pdflatex termino sin generar el PDF esperado")
        destino_pdf = salida / pdf_temporal.name
        shutil.copyfile(pdf_temporal, destino_pdf)
    progreso.registrar_actividad(
        "archivo_creado", "Creó PDF", recurso=str(destino_pdf)
    )
    return f"Documento LaTeX y PDF creados: {destino_tex}, {destino_pdf}"


def editar_archivo(parametros: Any, permisos: Any) -> str:
    """Agrega, reemplaza el archivo completo o sustituye un bloque literal."""
    from core import progreso

    ruta = permisos.validar_ruta(parametros.ruta, escritura=True)
    if not ruta.is_file():
        raise PermissionDenied(f"no existe el archivo a editar: {ruta}")
    modo = str(getattr(parametros, "modo", "agregar") or "agregar").strip().lower()

    if modo == "reemplazar":
        return escribir_texto(str(ruta), getattr(parametros, "cambios", "") or "", permisos)

    if modo == "buscar":
        buscado = str(getattr(parametros, "buscar", "") or "")
        if not buscado:
            raise PermissionDenied("el modo 'buscar' necesita el parametro 'buscar'")
        texto = ruta.read_text(encoding="utf-8")
        if buscado not in texto:
            raise PermissionDenied("el bloque a reemplazar no aparece en el archivo")
        reemplazo = str(getattr(parametros, "reemplazar", "") or "")
        if bool(getattr(parametros, "todo", True)):
            nuevo = texto.replace(buscado, reemplazo)
        else:
            nuevo = texto.replace(buscado, reemplazo, 1)
        _bloquear_codigo(ruta)
        guardar_snapshot_archivo(ruta)
        with progreso.Etapa("Editando archivo", detalle=str(ruta.name or ruta)):
            ruta.write_text(nuevo, encoding="utf-8")
        progreso.registrar_actividad(
            "archivo_editado", "Editó archivo", recurso=str(ruta)
        )
        return f"Editado (bloque reemplazado): {ruta}"

    guardar_snapshot_archivo(ruta)
    with (
        progreso.Etapa("Editando archivo", detalle=str(ruta.name or ruta)),
        ruta.open("a", encoding="utf-8") as fh,
    ):
        fh.write(parametros.cambios)
    progreso.registrar_actividad(
        "archivo_editado", "Editó archivo", recurso=str(ruta)
    )
    return f"Editado: {ruta}"


def eliminar_archivo(parametros: Any, permisos: Any) -> str:
    from core import progreso

    ruta = permisos.validar_ruta(parametros.ruta, escritura=True)
    if not ruta.is_file():
        raise PermissionDenied(f"no existe el archivo a eliminar: {ruta}")
    guardar_snapshot_archivo(ruta)
    with progreso.Etapa("Eliminando archivo", detalle=str(ruta.name or ruta)):
        ruta.unlink()
    progreso.registrar_actividad(
        "archivo_eliminado", "Eliminó archivo", recurso=str(ruta)
    )
    return f"Eliminado: {ruta}"


def sobrescribir_archivo(parametros: Any, permisos: Any) -> str:
    from core import progreso

    with progreso.Etapa("Sobrescribiendo archivo", detalle=str(parametros.ruta)):
        return escribir_texto(parametros.ruta, parametros.cambios, permisos)
