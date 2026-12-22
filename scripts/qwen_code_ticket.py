"""CLI del Supervisor de Tickets de Codigo para Qwen local (Fase 1).

Reemplaza el flujo directo sin protecciones por ``core.qwen_supervisor``:
parches exactos unicos por defecto, guardarrailes pre-escritura, backup/rollback
transaccional, puertas de verificacion obligatorias, reintentos con error literal
e inyeccion automatica de aprendizajes.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

_RAIZ_ATENEA = Path(__file__).resolve().parent.parent
if str(_RAIZ_ATENEA) not in sys.path:
    sys.path.insert(0, str(_RAIZ_ATENEA))

from core.code_guardrails import ErrorGuardrail
from core.guardrail_promotion import (
    desactivar_regla_promovida,
    listar_incidencias,
    listar_reglas_promovidas,
)
from core.qwen_supervisor import (
    MODELO_DEFECTO,
    URL_LLM_DEFECTO,
    TicketCodigo,
    ejecutar_ticket,
)

_APRENDIZAJES_FLUTTER_DEFECTO = _RAIZ_ATENEA / "docs" / "FLUTTER_APP_APRENDIZAJES.md"


def _construir_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description=(
            "Supervisor transaccional de tickets para Qwen local: "
            "parche -> guardarrailes -> gates -> reintento con error literal -> rollback."
        )
    )
    ap.add_argument("--ticket", help="Ruta a un archivo JSON declarativo de ticket.")
    ap.add_argument("--archivo", help="Archivo objetivo (relativo a --raiz o absoluto dentro).")
    ap.add_argument("--raiz", help="Carpeta raiz del proyecto (ej. mobile o Atenea).")
    ap.add_argument("--objetivo", help="Objetivo atomico del ticket (texto directo).")
    ap.add_argument("--prompt-file", help="Archivo de texto con el objetivo/instrucciones.")
    ap.add_argument(
        "--modo",
        choices=("parche", "crear", "reemplazar"),
        default=None,
        help="Modo de edicion (por defecto: parche; 'reemplazar' requiere --permitir-reemplazo-completo).",
    )
    ap.add_argument(
        "--permitir-reemplazo-completo",
        action="store_true",
        default=False,
        help="Desbloqueo explicito requerido si se usa --modo reemplazar.",
    )
    ap.add_argument("--contrato", help="Texto con rutas/firmas reales del contrato.")
    ap.add_argument("--contrato-file", help="Archivo con el contrato real a inyectar.")
    ap.add_argument(
        "--aprendizajes",
        action="append",
        default=[],
        help="Archivo markdown de aprendizajes a inyectar (repetible).",
    )
    ap.add_argument("--stack", default=None, help="auto|python|dart|kotlin|pubspec|web.")
    ap.add_argument(
        "--etiqueta",
        action="append",
        default=[],
        help="Etiqueta de contrato para reglas (ej. desklink). Repetible.",
    )
    ap.add_argument(
        "--prohibido",
        action="append",
        default=[],
        help="Regex o simbolo prohibido adicional para este ticket (repetible).",
    )
    ap.add_argument(
        "--proteger",
        action="append",
        default=[],
        help="Firma o ancla literal que debe sobrevivir intacta (repetible).",
    )
    ap.add_argument(
        "--permitir-pubspec",
        action="append",
        default=[],
        help="Clave de pubspec.yaml desbloqueada para este ticket (repetible).",
    )
    ap.add_argument("--max-lineas", type=int, default=None, help="Tope de lineas cambiadas.")
    ap.add_argument("--max-ratio", type=float, default=None, help="Tope de fraccion modificada.")
    ap.add_argument(
        "--gate",
        action="append",
        default=[],
        help=(
            "Comando de verificacion explicito (repetible; acepta texto o lista JSON "
            'como \'["python", "-m", "pytest"]\'). Si se omite, se autodetectan.'
        ),
    )
    ap.add_argument(
        "--sin-gate",
        action="store_true",
        help="Permite correr sin gates (solo para depuracion controlada).",
    )
    ap.add_argument("--max-intentos", type=int, default=None, help="Maximo de intentos (1-5).")
    grupo_think = ap.add_mutually_exclusive_group()
    grupo_think.add_argument(
        "--think",
        dest="think",
        action="store_true",
        default=None,
        help="Activa modo think en Qwen (A/B).",
    )
    grupo_think.add_argument(
        "--no-think",
        dest="think",
        action="store_false",
        help="Desactiva modo think en Qwen (A/B).",
    )
    ap.add_argument("--temperatura", type=float, default=None)
    ap.add_argument("--max-tokens", type=int, default=None)
    ap.add_argument("--modelo", default=None)
    ap.add_argument("--url", default=None)
    ap.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Valida parche y guardarrailes sin escribir cambios en disco.",
    )
    ap.add_argument("--reglas-json", default=None, help="JSON externo de reglas promovidas.")
    ap.add_argument("--dir-bitacora", default=None, help="Carpeta para reportes y respaldos.")
    ap.add_argument("--dir-promocion", default=None, help="Carpeta para reglas promovidas.")
    ap.add_argument(
        "--sin-promocion",
        action="store_true",
        default=False,
        help="Desactiva la promocion automatica de errores repetidos en esta corrida.",
    )
    ap.add_argument("--umbral-promocion", type=int, default=None, help="Ocurrencias para promover.")
    ap.add_argument(
        "--listar-reglas",
        action="store_true",
        default=False,
        help="Lista reglas promovidas e incidencias registradas y sale.",
    )
    ap.add_argument(
        "--desactivar-regla",
        default=None,
        help="Desactiva/elimina una regla promovida por su ID y sale.",
    )
    ap.add_argument("--json-out", default=None, help="Imprime o guarda el resultado en JSON.")
    return ap


def _construir_ticket(args: argparse.Namespace) -> TicketCodigo:
    if args.ticket:
        ticket = TicketCodigo.desde_archivo(args.ticket)
    else:
        objetivo = (args.objetivo or "").strip()
        if args.prompt_file:
            objetivo = Path(args.prompt_file).read_text(encoding="utf-8").strip()
        if not objetivo or not args.archivo:
            raise ValueError(
                "Debes indicar --ticket <archivo.json> o al menos --archivo y --objetivo/--prompt-file."
            )
        raiz = args.raiz
        if not raiz:
            archivo_p = Path(args.archivo)
            raiz = str(archivo_p.resolve().parent if archivo_p.is_absolute() else Path.cwd())
        ticket = TicketCodigo(
            objetivo=objetivo,
            archivo=args.archivo,
            raiz_proyecto=raiz,
        )

    # Sobrescrituras explicitas desde CLI
    if args.archivo:
        ticket.archivo = args.archivo
    if args.raiz:
        ticket.raiz_proyecto = args.raiz
    if args.objetivo:
        ticket.objetivo = args.objetivo
    if args.prompt_file:
        ticket.objetivo = Path(args.prompt_file).read_text(encoding="utf-8").strip()
    if args.modo is not None:
        ticket.modo = args.modo
    if args.permitir_reemplazo_completo:
        ticket.permitir_reemplazo_completo = True
    if args.contrato is not None:
        ticket.contrato = args.contrato
    if args.contrato_file is not None:
        ticket.archivo_contrato = args.contrato_file
    if args.aprendizajes:
        ticket.archivos_aprendizaje = list(
            dict.fromkeys([*ticket.archivos_aprendizaje, *args.aprendizajes])
        )
    if args.stack is not None:
        ticket.stack = args.stack
    if args.etiqueta:
        ticket.etiquetas_contrato = list(dict.fromkeys([*ticket.etiquetas_contrato, *args.etiqueta]))
    if args.prohibido:
        ticket.prohibidos = list(dict.fromkeys([*ticket.prohibidos, *args.prohibido]))
    if args.proteger:
        ticket.firmas_protegidas = list(dict.fromkeys([*ticket.firmas_protegidas, *args.proteger]))
    if args.permitir_pubspec:
        ticket.claves_pubspec_permitidas = list(
            dict.fromkeys([*ticket.claves_pubspec_permitidas, *args.permitir_pubspec])
        )
    if args.max_lineas is not None:
        ticket.max_lineas_cambiadas = args.max_lineas
    if args.max_ratio is not None:
        ticket.max_ratio_cambio = args.max_ratio
    if args.gate:
        ticket.gates = list(args.gate)
    if args.sin_gate:
        ticket.exigir_gate = False
        if not args.gate and ticket.gates == "auto":
            ticket.gates = []
    if args.max_intentos is not None:
        ticket.max_intentos = args.max_intentos
    if args.think is not None:
        ticket.think = args.think
    if args.temperatura is not None:
        ticket.temperatura = args.temperatura
    if args.max_tokens is not None:
        ticket.max_tokens = args.max_tokens
    if args.modelo is not None:
        ticket.modelo = args.modelo
    elif not ticket.modelo:
        ticket.modelo = MODELO_DEFECTO
    if args.url is not None:
        ticket.url_llm = args.url
    elif not ticket.url_llm:
        ticket.url_llm = URL_LLM_DEFECTO
    if args.dry_run:
        ticket.dry_run = True
    if args.reglas_json is not None:
        ticket.ruta_reglas_externas = args.reglas_json
    if args.dir_bitacora is not None:
        ticket.dir_bitacora = args.dir_bitacora
    if args.dir_promocion is not None:
        ticket.dir_promocion = args.dir_promocion
    if args.sin_promocion:
        ticket.promocion_automatica = False
    if args.umbral_promocion is not None:
        ticket.umbral_promocion = args.umbral_promocion

    # Auto-inyectar FLUTTER_APP_APRENDIZAJES.md cuando el ticket apunta a mobile/
    ref = f"{ticket.raiz_proyecto} {ticket.archivo}".lower()
    if (
        not ticket.archivos_aprendizaje
        and ("mobile" in ref or "desklink" in ref)
        and _APRENDIZAJES_FLUTTER_DEFECTO.is_file()
    ):
        ticket.archivos_aprendizaje = [str(_APRENDIZAJES_FLUTTER_DEFECTO)]

    return ticket


def main(argv: list[str] | None = None) -> int:
    ap = _construir_parser()
    args = ap.parse_args(argv)
    dir_prom = args.dir_promocion or None

    if args.listar_reglas:
        payload = {
            "reglas_promovidas": listar_reglas_promovidas(dir_base=dir_prom),
            "incidencias": listar_incidencias(dir_base=dir_prom),
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if args.desactivar_regla:
        ok_des = desactivar_regla_promovida(args.desactivar_regla, dir_base=dir_prom)
        if ok_des:
            print(f"OK: regla promovida '{args.desactivar_regla}' desactivada.")
            return 0
        print(f"NO_ENCONTRADA: '{args.desactivar_regla}'", file=sys.stderr)
        return 1

    try:
        ticket = _construir_ticket(args)
        resultado = ejecutar_ticket(ticket)
    except (ValueError, TypeError, ErrorGuardrail, OSError) as exc:
        print(f"ERROR_CONFIG: {exc}", file=sys.stderr)
        return 2

    datos: dict[str, Any] = resultado.a_dict()
    if args.json_out:
        if args.json_out == "-":
            print(json.dumps(datos, ensure_ascii=False, indent=2))
        else:
            out_path = Path(args.json_out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(datos, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

    print(f"[{resultado.estado.upper()}] {resultado.resumen}")
    print(f"  archivo: {resultado.ruta_relativa} (stack={resultado.stack}, think={resultado.think})")
    print(f"  reporte: {resultado.dir_reporte}")
    if resultado.aprendizaje_sugerido:
        print(f"  aprendizaje sugerido: {resultado.aprendizaje_sugerido}")
    if resultado.reglas_promovidas:
        print(f"  reglas promovidas: {', '.join(resultado.reglas_promovidas)}")
    return 0 if resultado.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
