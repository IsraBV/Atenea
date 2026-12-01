"""Límites y análisis de solo lectura para archivos adjuntos del chat."""
from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path

MAX_ADJUNTO_CHAT_BYTES = 128 * 1024 * 1024
_MAX_INSTRUCCIONES_ADJUNTO = 32
_MAX_INFORME_ADJUNTO = 32_000


def generar_informe_estatico(nombre: str, contenido: bytes) -> str:
    """Analiza un adjunto binario sin ejecutarlo y devuelve evidencia acotada."""
    if len(contenido) > MAX_ADJUNTO_CHAT_BYTES:
        raise ValueError(
            "El adjunto supera el límite de "
            f"{MAX_ADJUNTO_CHAT_BYTES // (1024 * 1024)} MiB."
        )

    nombre_visible = re.split(r"[\\/]", str(nombre or "adjunto"))[-1][:200] or "adjunto"
    extension = Path(nombre_visible).suffix.lower().lstrip(".")
    extension = re.sub(r"[^a-z0-9]", "", extension)[:10]
    sufijo = f".{extension}" if extension else ".bin"

    from skills.ingenieria_inversa import analizar_binario, desensamblar_pe

    with tempfile.TemporaryDirectory(prefix="atenea-adjunto-") as temporal:
        ruta = Path(temporal) / f"muestra{sufijo}"
        ruta.write_bytes(contenido)
        analisis = analizar_binario(str(ruta), escanear_defender=False)
        if not analisis.get("exito"):
            error = str(analisis.get("error") or "el motor no devolvió resultados")
            raise ValueError(f"No se pudo analizar estáticamente el adjunto: {error}")

        resumen = str(analisis.get("resumen") or "").replace(ruta.name, nombre_visible)
        lineas = [
            "Informe de análisis estático de Atenea.",
            f"Archivo: {nombre_visible}",
            resumen,
            "El archivo no se ejecutó ni se cargó como código.",
        ]

        pe = analisis.get("pe")
        if isinstance(pe, dict) and pe.get("es_pe"):
            imports = pe.get("imports")
            imports_acotados: dict[str, list[str]] = {}
            if isinstance(imports, dict):
                for dll, funciones in list(imports.items())[:16]:
                    if isinstance(funciones, list):
                        imports_acotados[str(dll)] = [
                            str(funcion) for funcion in funciones[:12]
                        ]
            entrypoint = pe.get("entrypoint_rva")
            detalles = {
                "arquitectura": pe.get("arquitectura"),
                "plataforma": pe.get("plataforma"),
                "entrypoint_rva": (
                    f"0x{entrypoint:X}"
                    if isinstance(entrypoint, int)
                    else entrypoint
                ),
                "secciones": (pe.get("secciones") or [])[:32],
                "imports": imports_acotados,
                "imports_sensibles": pe.get("imports_sensibles") or {},
                "firmado": pe.get("firmado"),
                "tls_callbacks_presentes": pe.get("tls_callbacks_presentes"),
                "pdb": (pe.get("debug") or {}).get("pdb", ""),
            }
            lineas.append(
                "Detalles PE acotados:\n"
                + json.dumps(detalles, ensure_ascii=False, separators=(",", ":"))
            )

            desensamble = desensamblar_pe(
                ruta, max_instrucciones=_MAX_INSTRUCCIONES_ADJUNTO
            )
            if desensamble.get("exito"):
                lineas.append(
                    f"Desensamblado estático desde RVA "
                    f"0x{int(desensamble['rva_inicio']):X} "
                    f"({desensamble['cantidad_instrucciones']} instrucciones):"
                )
                lineas.extend(
                    f"{ins['direccion']}: {ins['bytes']:<24} "
                    f"{ins['mnemonico']} {ins['operandos']}".rstrip()
                    for ins in desensamble["instrucciones"]
                )
            else:
                lineas.append(
                    "Desensamblado estático no disponible: "
                    + str(desensamble.get("error") or "sin instrucciones")
                )
        elif isinstance(pe, dict):
            detalle_pe = pe.get("error") or pe.get("motivo")
            if detalle_pe:
                lineas.append(f"Cabecera PE: {detalle_pe}")

        indicadores = analisis.get("indicadores")
        if isinstance(indicadores, dict):
            for clave in (
                "urls",
                "dominios_inusuales",
                "ips_publicas",
                "rutas_pdb",
                "claves_registro",
                "tokens_tecnicas_sospechosas",
            ):
                valores = indicadores.get(clave)
                if isinstance(valores, list) and valores:
                    lineas.append(
                        f"Indicadores {clave}: "
                        + ", ".join(str(valor) for valor in valores[:8])
                    )

        informe = "\n".join(linea for linea in lineas if linea)

    if len(informe) > _MAX_INFORME_ADJUNTO:
        aviso = "\n...[informe recortado por límite de salida]"
        informe = informe[: _MAX_INFORME_ADJUNTO - len(aviso)] + aviso
    return informe
