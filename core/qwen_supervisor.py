"""Supervisor transaccional de tickets de codigo para Qwen local.

Flujo determinista (Fase 1 — Opción A):
  ticket -> prompt con contrato + aprendizajes filtrados -> Qwen propone parche
  -> validacion pre-escritura (alcance, unicidad, diff, zonas protegidas, prohibidos)
  -> escritura atomica -> puertas de verificacion (analyze/test/build/pytest/ruff)
  -> si falla: rollback inmediato + reintento con error literal (max N)
  -> si agota reintentos: rollback garantizado + reporte 'bloqueado' (nunca 'listo').

Respeta C1/D13/D30: no toca el orquestador ni delega autoridad de ejecucion al LLM.
"""
from __future__ import annotations

import json
import os
import shlex
import tempfile
import time
import urllib.request
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from core.code_guardrails import (
    REGLAS_PROHIBIDAS_BASE,
    ErrorGuardrail,
    ResultadoGate,
    ResultadoGuardrail,
    aplicar_parches_texto,
    cargar_aprendizajes_filtrados,
    detectar_stack,
    ejecutar_gate,
    evaluar_guardarrailes,
    extraer_parches,
    limpiar_salida_codigo,
    resolver_gates_automaticos,
    validar_alcance_archivo,
)
from core.guardrail_promotion import (
    extraer_incidencia_de_error,
    registrar_error_y_promover,
    ruta_reglas_promovidas_defecto,
)

URL_LLM_DEFECTO = "http://127.0.0.1:1234/v1/chat/completions"
MODELO_DEFECTO = "qwen4-35b-a3b"
_HOSTS_LOCALES = frozenset({"127.0.0.1", "localhost", "::1"})

# Presupuestos de caracteres para cuidar ctx_size=16384 en llama-server.
_MAX_CHARS_ARCHIVO_PROMPT = 22_000
_MAX_CHARS_CONTRATO_PROMPT = 6_000
_MAX_CHARS_APRENDIZAJES_PROMPT = 3_500
_MAX_CHARS_DIFF_REINTENTO = 3_500


@dataclass
class TicketCodigo:
    """Especificacion declarativa de un ticket atomico (1 ticket = 1 archivo)."""

    objetivo: str
    archivo: str
    raiz_proyecto: str
    modo: str = "parche"  # "parche" | "crear" | "reemplazar"
    permitir_reemplazo_completo: bool = False
    contrato: str = ""
    archivo_contrato: str = ""
    archivos_aprendizaje: list[str] = field(default_factory=list)
    stack: str = "auto"
    etiquetas_contrato: list[str] = field(default_factory=list)
    prohibidos: list[str] = field(default_factory=list)
    firmas_protegidas: list[str] = field(default_factory=list)
    claves_pubspec_permitidas: list[str] = field(default_factory=list)
    max_lineas_cambiadas: int | None = 120
    max_ratio_cambio: float | None = 0.55
    gates: Any = "auto"  # "auto" | list[str | dict]
    exigir_gate: bool = True
    max_intentos: int = 3
    think: bool = True
    temperatura: float = 0.15
    max_tokens: int = 4096
    url_llm: str = URL_LLM_DEFECTO
    modelo: str = MODELO_DEFECTO
    timeout_llm: int = 300
    dry_run: bool = False
    ruta_reglas_externas: str = ""
    dir_bitacora: str = ""
    promocion_automatica: bool = True
    umbral_promocion: int = 2
    dir_promocion: str = ""

    @classmethod
    def desde_dict(cls, data: dict[str, Any]) -> TicketCodigo:
        campos = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**campos)

    @classmethod
    def desde_archivo(cls, ruta: str | Path) -> TicketCodigo:
        p = Path(ruta)
        raw = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise TypeError("El archivo de ticket debe contener un objeto JSON.")
        return cls.desde_dict(raw)


@dataclass
class RespuestaLLM:
    """Respuesta cruda del modelo junto con metricas para A/B de think."""

    contenido: str
    razonamiento: str = ""
    tokens: int = 0
    tokens_por_segundo: float = 0.0
    duracion_ms: float = 0.0


@dataclass
class RegistroIntento:
    """Trazabilidad completa de un intento del supervisor."""

    numero: int
    fase_fallo: str  # "" | "llm" | "formato" | "guardrail" | "gate"
    ok: bool
    error: str = ""
    metricas_llm: dict[str, Any] = field(default_factory=dict)
    guardrail: dict[str, Any] = field(default_factory=dict)
    gates: list[dict[str, Any]] = field(default_factory=list)

    def a_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ResultadoTicket:
    """Veredicto final del supervisor: 'verde', 'bloqueado' o 'dry_run_ok'."""

    ok: bool
    estado: str  # "verde" | "bloqueado" | "dry_run_ok"
    run_id: str
    archivo: str
    ruta_relativa: str
    modo: str
    stack: str
    think: bool
    intentos_usados: int
    rollback_aplicado: bool
    resumen: str
    diff_final: str = ""
    dir_reporte: str = ""
    aprendizaje_sugerido: str = ""
    reglas_promovidas: list[str] = field(default_factory=list)
    intentos: list[RegistroIntento] = field(default_factory=list)

    def a_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["intentos"] = [i.a_dict() for i in self.intentos]
        return d


InvocadorLLM = Callable[[list[dict[str, str]], TicketCodigo], RespuestaLLM]
EjecutorGate = Callable[[str, list[str], str, int], ResultadoGate]


def _validar_url_local(url: str) -> None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or host not in _HOSTS_LOCALES:
        raise ValueError(
            f"Solo se permite inferencia en loopback local (127.0.0.1/localhost); recibido: {url!r}"
        )


def llamar_qwen_local(
    mensajes: list[dict[str, str]],
    ticket: TicketCodigo,
) -> RespuestaLLM:
    """Llama a llama-server local (OpenAI-compatible) con think configurable A/B."""
    _validar_url_local(ticket.url_llm)
    cuerpo: dict[str, Any] = {
        "model": ticket.modelo,
        "messages": mensajes,
        "temperature": float(ticket.temperatura),
        "top_p": 0.8,
        "top_k": 20,
        "presence_penalty": 0.0,
        "max_tokens": int(ticket.max_tokens),
        "stream": False,
        "cache_prompt": True,
        "think": bool(ticket.think),
    }
    req = urllib.request.Request(
        ticket.url_llm,
        data=json.dumps(cuerpo).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    inicio = time.perf_counter()
    with urllib.request.urlopen(req, timeout=int(ticket.timeout_llm)) as resp:
        datos = json.loads(resp.read().decode("utf-8"))
    duracion_ms = (time.perf_counter() - inicio) * 1000.0

    opciones = datos.get("choices") or []
    if not opciones or not isinstance(opciones[0], dict):
        raise RuntimeError("Respuesta invalida del servidor LLM (sin choices).")
    msg = opciones[0].get("message") or {}
    contenido = str(msg.get("content") or "")
    razonamiento = str(msg.get("reasoning_content") or msg.get("reasoning") or "")

    timings = datos.get("timings") if isinstance(datos.get("timings"), dict) else {}
    usage = datos.get("usage") if isinstance(datos.get("usage"), dict) else {}
    tokens = int(
        timings.get("predicted_n")
        or usage.get("completion_tokens")
        or 0
    )
    tps = float(timings.get("predicted_per_second") or 0.0)
    return RespuestaLLM(
        contenido=contenido,
        razonamiento=razonamiento,
        tokens=tokens,
        tokens_por_segundo=round(tps, 1),
        duracion_ms=round(duracion_ms, 1),
    )


def _dir_bitacora_defecto() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / ".atenea"))
    return base / "Atenea" / "ticket_supervisor"


def _escribir_atomico(destino: Path, contenido: str) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = ""
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="",
            delete=False,
            dir=str(destino.parent),
            prefix=f".{destino.name}.qsup-",
        ) as tmp:
            temporal = tmp.name
            tmp.write(contenido)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(temporal, destino)
    finally:
        if temporal and os.path.exists(temporal):
            try:
                os.unlink(temporal)
            except OSError:
                pass


def _restaurar_original(destino: Path, existia: bool, bytes_originales: bytes | None) -> None:
    if existia and bytes_originales is not None:
        destino.parent.mkdir(parents=True, exist_ok=True)
        temporal = ""
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                delete=False,
                dir=str(destino.parent),
                prefix=f".{destino.name}.rollback-",
            ) as tmp:
                temporal = tmp.name
                tmp.write(bytes_originales)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(temporal, destino)
        finally:
            if temporal and os.path.exists(temporal):
                try:
                    os.unlink(temporal)
                except OSError:
                    pass
    elif not existia and destino.exists():
        try:
            destino.unlink()
        except OSError:
            pass


def _normalizar_gates(
    ticket: TicketCodigo,
    raiz: Path,
    ruta_relativa: str,
    stack: str,
) -> list[dict[str, Any]]:
    if ticket.gates == "auto" or ticket.gates is None:
        return resolver_gates_automaticos(raiz, ruta_relativa, stack=stack)
    if not isinstance(ticket.gates, list):
        raise TypeError("El campo 'gates' debe ser 'auto' o una lista de comandos.")
    salida: list[dict[str, Any]] = []
    for idx, item in enumerate(ticket.gates, 1):
        if isinstance(item, str) and item.strip():
            texto_gate = item.strip()
            partes: list[str]
            if texto_gate.startswith("["):
                try:
                    parsed = json.loads(texto_gate)
                except ValueError:
                    parsed = None
                if isinstance(parsed, list) and parsed and all(isinstance(x, str) for x in parsed):
                    partes = parsed
                else:
                    partes = [p.strip("\"'") for p in shlex.split(texto_gate, posix=False) if p]
            else:
                partes = [p.strip("\"'") for p in shlex.split(texto_gate, posix=False) if p]
            salida.append({
                "nombre": f"gate_{idx}",
                "comando": partes,
                "cwd": str(raiz),
                "timeout": 240,
            })
        elif isinstance(item, dict) and item.get("comando"):
            cmd = item["comando"]
            if isinstance(cmd, str):
                cmd = [p.strip("\"'") for p in shlex.split(cmd, posix=False) if p]
            salida.append({
                "nombre": str(item.get("nombre") or f"gate_{idx}"),
                "comando": list(cmd),
                "cwd": str(item.get("cwd") or raiz),
                "timeout": int(item.get("timeout") or 240),
            })
        else:
            raise ValueError(f"Gate #{idx} invalido: {item!r}")
    return salida


def _cargar_contrato(ticket: TicketCodigo) -> str:
    partes: list[str] = []
    if ticket.contrato.strip():
        partes.append(ticket.contrato.strip())
    if ticket.archivo_contrato.strip():
        p = Path(ticket.archivo_contrato)
        if p.is_file():
            partes.append(p.read_text(encoding="utf-8", errors="replace").strip())
    texto = "\n\n".join(partes).strip()
    if len(texto) > _MAX_CHARS_CONTRATO_PROMPT:
        return texto[: _MAX_CHARS_CONTRATO_PROMPT - 40] + "\n...[contrato truncado]..."
    return texto


def _etiquetas_efectivas(
    ticket: TicketCodigo,
    raiz: Path,
    ruta_relativa: str,
    contrato: str,
) -> list[str]:
    etiquetas = [e.strip().lower() for e in ticket.etiquetas_contrato if str(e).strip()]
    referencia = f"{raiz} {ruta_relativa} {contrato}".lower()
    if "desklink" in referencia and "desklink" not in etiquetas:
        etiquetas.append("desklink")
    return etiquetas


def construir_mensajes_ticket(
    *,
    ticket: TicketCodigo,
    ruta_relativa: str,
    stack: str,
    contenido_original: str,
    contrato: str,
    aprendizajes: str,
) -> list[dict[str, str]]:
    """Construye el prompt inicial acotado y con formato estricto por modo."""
    if ticket.modo == "parche":
        sistema = (
            "Eres un ingeniero de software estricto trabajando bajo un supervisor automatizado.\n"
            "REGLAS OBLIGATORIAS:\n"
            "1. Entrega UNICAMENTE bloques de parche exactos con este formato literal:\n"
            "<<<<<<< SEARCH\n"
            "<lineas EXACTAS del archivo actual, con contexto suficiente para ser unicas>\n"
            "=======\n"
            "<lineas de reemplazo>\n"
            ">>>>>>> REPLACE\n"
            "2. PROHIBIDO reescribir el archivo completo, resumir con '...', agregar explicaciones "
            "fuera de los bloques o tocar secciones no pedidas.\n"
            "3. PROHIBIDO inventar rutas, nombres de campos, clases, metodos o recursos que no "
            "esten en el archivo actual o en el CONTRATO REAL.\n"
            "4. Respeta todas las firmas protegidas y reglas de APRENDIZAJES."
        )
    else:
        sistema = (
            "Eres un ingeniero de software estricto trabajando bajo un supervisor automatizado.\n"
            "REGLAS OBLIGATORIAS:\n"
            "1. Entrega UNICAMENTE el contenido completo del archivo pedido, sin explicaciones "
            "ni bloques markdown.\n"
            "2. PROHIBIDO inventar rutas, APIs, metodos, dependencias o recursos fuera del "
            "CONTRATO REAL.\n"
            "3. Respeta todas las reglas de APRENDIZAJES y prohibiciones."
        )

    bloques: list[str] = [
        f"OBJETIVO DEL TICKET:\n{ticket.objetivo.strip()}",
        f"ARCHIVO OBJETIVO (unico permitido): {ruta_relativa}\nSTACK: {stack}\nMODO: {ticket.modo}",
    ]
    if ticket.modo == "parche" and ticket.max_lineas_cambiadas is not None:
        bloques.append(
            f"LIMITE DE ALCANCE: maximo {ticket.max_lineas_cambiadas} lineas cambiadas. "
            "Modifica solo lo estrictamente necesario."
        )
    if contrato:
        bloques.append(f"CONTRATO REAL (PROHIBIDO INVENTAR FUERA DE ESTO):\n{contrato}")
    if aprendizajes:
        bloques.append(f"APRENDIZAJES Y REGLAS OBLIGATORIAS:\n{aprendizajes}")
    if ticket.prohibidos:
        lista_p = "\n".join(f"- {p}" for p in ticket.prohibidos)
        bloques.append(f"SIMBOLOS / PATRONES PROHIBIDOS:\n{lista_p}")
    if ticket.firmas_protegidas:
        lista_f = "\n".join(f"- {f}" for f in ticket.firmas_protegidas)
        bloques.append(f"FIRMAS / ANCLAS PROTEGIDAS (NO ALTERAR NI BORRAR):\n{lista_f}")

    if ticket.modo != "crear":
        cuerpo_archivo = contenido_original
        if len(cuerpo_archivo) > _MAX_CHARS_ARCHIVO_PROMPT:
            cuerpo_archivo = (
                cuerpo_archivo[: _MAX_CHARS_ARCHIVO_PROMPT - 80]
                + "\n...[archivo truncado por presupuesto de contexto]..."
            )
        bloques.append(f"CONTENIDO ACTUAL EXACTO DE `{ruta_relativa}`:\n```\n{cuerpo_archivo}\n```")

    return [
        {"role": "system", "content": sistema},
        {"role": "user", "content": "\n\n".join(bloques)},
    ]


def construir_prompt_correccion(
    *,
    fase: str,
    error_literal: str,
    diff_fallido: str,
    modo: str,
    intento_siguiente: int,
    max_intentos: int,
) -> str:
    """Construye el mensaje de autocorreccion con el error literal exacto."""
    partes = [
        f"CORRECCION OBLIGATORIA (intento {intento_siguiente}/{max_intentos}).",
        f"El intento anterior fallo en la puerta `{fase}` y fue REVERTIDO al archivo original limpio.",
        f"ERROR LITERAL:\n{error_literal}",
    ]
    if diff_fallido:
        partes.append(f"DIFF QUE FALLO:\n{diff_fallido[:_MAX_CHARS_DIFF_REINTENTO]}")
    if modo == "parche":
        partes.append(
            "INSTRUCCION: el archivo en disco vuelve a ser el ORIGINAL exacto que recibiste "
            "al inicio. Corrige el problema entregando nuevos bloques "
            "`<<<<<<< SEARCH ... ======= ... >>>>>>> REPLACE` que coincidan literalmente con el "
            "archivo ORIGINAL y eliminen por completo el error literal sin romper reglas ni firmas."
        )
    else:
        partes.append(
            "INSTRUCCION: entrega de nuevo el archivo completo corregido eliminando por completo "
            "el error literal sin inventar APIs ni romper el contrato."
        )
    return "\n\n".join(partes)


def _sugerir_aprendizaje(
    ruta_relativa: str,
    stack: str,
    intentos_fallidos: list[RegistroIntento],
) -> str:
    if not intentos_fallidos:
        return ""
    primero = intentos_fallidos[0]
    fecha = datetime.now(UTC).strftime("%Y-%m-%d")
    sintoma = primero.error.splitlines()[0][:200] if primero.error else "fallo en verificacion"
    return (
        f"- {fecha} [{stack}] `{ruta_relativa}`: fallo en `{primero.fase_fallo}` "
        f"({sintoma}) -> corregido en reintento y verificado por gates."
    )


def _procesar_promocion_errores(
    *,
    ticket: TicketCodigo,
    ruta_relativa: str,
    stack: str,
    etiquetas: list[str],
    intentos: list[RegistroIntento],
) -> list[str]:
    """Registra errores literales de gate (max 1 ocurrencia por firma y ticket) y promueve."""
    if not ticket.promocion_automatica or ticket.dry_run:
        return []
    dir_base = Path(ticket.dir_promocion) if ticket.dir_promocion else None
    patrones_base = {r.patron for r in REGLAS_PROHIBIDAS_BASE}
    firmas_vistas: set[str] = set()
    promovidas: list[str] = []
    for intento in intentos:
        if intento.ok or intento.fase_fallo != "gate" or not intento.error:
            continue
        inc = extraer_incidencia_de_error(intento.error, stack)
        if inc is None or inc.firma in firmas_vistas:
            continue
        firmas_vistas.add(inc.firma)
        res_p = registrar_error_y_promover(
            error_literal=intento.error,
            stack=stack,
            ruta_relativa=ruta_relativa,
            etiquetas=etiquetas,
            umbral_promocion=ticket.umbral_promocion,
            dir_base=dir_base,
            patrones_existentes=patrones_base,
        )
        if res_p.promovida and res_p.regla_id:
            promovidas.append(res_p.regla_id)
    return promovidas


def ejecutar_ticket(
    ticket: TicketCodigo,
    *,
    invocar_llm: InvocadorLLM = llamar_qwen_local,
    ejecutar_gate_fn: EjecutorGate | None = None,
) -> ResultadoTicket:
    """Ejecuta un ticket completo bajo transaccion, guardarrailes, gates y rollback."""
    modo = str(ticket.modo or "parche").strip().lower()
    if modo not in {"parche", "crear", "reemplazar"}:
        raise ValueError(f"Modo de ticket no soportado: {modo!r}")
    if modo == "reemplazar" and not ticket.permitir_reemplazo_completo:
        raise ErrorGuardrail(
            "Modo 'reemplazar' (reescritura completa) bloqueado por politica: "
            "usa modo 'parche' para editar archivos existentes o 'crear' para archivos nuevos "
            "(o habilita explicitamente permitir_reemplazo_completo / --permitir-reemplazo-completo)."
        )

    raiz = Path(ticket.raiz_proyecto).resolve()
    destino, ruta_relativa = validar_alcance_archivo(
        ticket.archivo,
        raiz,
        archivos_permitidos=[Path(ticket.archivo).as_posix()]
        if not Path(ticket.archivo).is_absolute()
        else None,
    )
    stack = detectar_stack(ruta_relativa) if ticket.stack in {"", "auto"} else ticket.stack.lower()

    existia = destino.is_file()
    if modo == "crear" and existia:
        raise ErrorGuardrail(
            f"Modo 'crear' rechazado porque el archivo ya existe: {ruta_relativa}. "
            "Usa modo 'parche'."
        )
    if modo in {"parche", "reemplazar"} and not existia:
        raise ErrorGuardrail(
            f"Modo '{modo}' rechazado porque el archivo no existe: {ruta_relativa}. "
            "Usa modo 'crear'."
        )

    bytes_originales: bytes | None = destino.read_bytes() if existia else None
    contenido_original = bytes_originales.decode("utf-8") if bytes_originales is not None else ""

    gates = _normalizar_gates(ticket, raiz, ruta_relativa, stack)
    if ticket.exigir_gate and not ticket.dry_run and not gates:
        raise ErrorGuardrail(
            f"No se detectaron puertas de verificacion (gates) para '{ruta_relativa}' "
            f"(stack={stack}). Configura 'gates' explicitamente o verifica el toolchain."
        )

    run_id = f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:8]}"
    base_bitacora = Path(ticket.dir_bitacora) if ticket.dir_bitacora else _dir_bitacora_defecto()
    run_dir = base_bitacora / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    if bytes_originales is not None:
        (run_dir / "backup_original").write_bytes(bytes_originales)

    contrato = _cargar_contrato(ticket)
    etiquetas = _etiquetas_efectivas(ticket, raiz, ruta_relativa, contrato)
    aprendizajes = cargar_aprendizajes_filtrados(
        list(ticket.archivos_aprendizaje),
        stack=stack,
        ruta_relativa=ruta_relativa,
        etiquetas_contrato=etiquetas,
        max_chars=_MAX_CHARS_APRENDIZAJES_PROMPT,
    )

    mensajes_base = construir_mensajes_ticket(
        ticket=ticket,
        ruta_relativa=ruta_relativa,
        stack=stack,
        contenido_original=contenido_original,
        contrato=contrato,
        aprendizajes=aprendizajes,
    )

    max_intentos = max(1, min(5, int(ticket.max_intentos or 3)))
    runner_gate = ejecutar_gate_fn or (
        lambda nombre, cmd, cwd, timeout: ejecutar_gate(nombre, cmd, cwd=cwd, timeout=timeout)
    )

    intentos: list[RegistroIntento] = []
    mensajes_actuales = list(mensajes_base)
    diff_ultimo = ""
    rollback_aplicado = False

    try:
        for num in range(1, max_intentos + 1):
            (run_dir / f"intento_{num}_prompt.json").write_text(
                json.dumps(mensajes_actuales, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            try:
                resp = invocar_llm(mensajes_actuales, ticket)
            except Exception as exc:  # noqa: BLE001 - cualquier fallo de red/LLM queda registrado
                reg = RegistroIntento(
                    numero=num,
                    fase_fallo="llm",
                    ok=False,
                    error=f"Error invocando LLM: {exc}",
                )
                intentos.append(reg)
                continue

            metricas = {
                "tokens": resp.tokens,
                "tokens_por_segundo": resp.tokens_por_segundo,
                "duracion_ms": resp.duracion_ms,
                "razonamiento_chars": len(resp.razonamiento or ""),
                "think": bool(ticket.think),
            }
            (run_dir / f"intento_{num}_respuesta.txt").write_text(
                resp.contenido,
                encoding="utf-8",
            )

            # 1) Parsear parche o contenido completo
            try:
                if modo == "parche":
                    parches = extraer_parches(resp.contenido)
                    candidato = aplicar_parches_texto(contenido_original, parches)
                else:
                    candidato = limpiar_salida_codigo(resp.contenido)
                    if not candidato.strip():
                        raise ErrorGuardrail("El modelo devolvio contenido vacio.")
            except ErrorGuardrail as exc:
                reg = RegistroIntento(
                    numero=num,
                    fase_fallo="formato",
                    ok=False,
                    error=str(exc),
                    metricas_llm=metricas,
                )
                intentos.append(reg)
                if num < max_intentos:
                    mensajes_actuales = list(mensajes_base) + [
                        {"role": "assistant", "content": resp.contenido[:4000]},
                        {
                            "role": "user",
                            "content": construir_prompt_correccion(
                                fase="formato/parche",
                                error_literal=str(exc),
                                diff_fallido="",
                                modo=modo,
                                intento_siguiente=num + 1,
                                max_intentos=max_intentos,
                            ),
                        },
                    ]
                continue

            # 2) Evaluar guardarrailes pre-escritura
            ruta_ext = ticket.ruta_reglas_externas or None
            cargar_def = True
            if ticket.dir_promocion:
                cargar_def = False
                if ruta_ext is None:
                    ruta_ext = str(ruta_reglas_promovidas_defecto(ticket.dir_promocion))
            res_guard: ResultadoGuardrail = evaluar_guardarrailes(
                contenido_original=contenido_original,
                contenido_final=candidato,
                ruta_relativa=ruta_relativa,
                modo=modo,
                stack=stack,
                etiquetas_contrato=etiquetas,
                prohibidos_extra=ticket.prohibidos,
                firmas_protegidas=ticket.firmas_protegidas,
                claves_pubspec_permitidas=ticket.claves_pubspec_permitidas,
                max_lineas_cambiadas=ticket.max_lineas_cambiadas if modo == "parche" else None,
                max_ratio_cambio=ticket.max_ratio_cambio if modo == "parche" else None,
                ruta_reglas_externas=ruta_ext,
                cargar_promovidas_por_defecto=cargar_def,
            )
            diff_ultimo = res_guard.diff_unificado
            if not res_guard.ok:
                errores_txt = "\n".join(
                    f"- [{h.codigo}]"
                    + (f" linea {h.linea}" if h.linea else "")
                    + f": {h.mensaje}"
                    + (f" | {h.muestra}" if h.muestra else "")
                    for h in res_guard.hallazgos
                    if h.severidad == "error"
                )
                reg = RegistroIntento(
                    numero=num,
                    fase_fallo="guardrail",
                    ok=False,
                    error=errores_txt,
                    metricas_llm=metricas,
                    guardrail=res_guard.a_dict(),
                )
                intentos.append(reg)
                if num < max_intentos:
                    mensajes_actuales = list(mensajes_base) + [
                        {"role": "assistant", "content": resp.contenido[:4000]},
                        {
                            "role": "user",
                            "content": construir_prompt_correccion(
                                fase="guardarrailes_pre_escritura",
                                error_literal=errores_txt,
                                diff_fallido=res_guard.diff_unificado,
                                modo=modo,
                                intento_siguiente=num + 1,
                                max_intentos=max_intentos,
                            ),
                        },
                    ]
                continue

            if ticket.dry_run:
                reg = RegistroIntento(
                    numero=num,
                    fase_fallo="",
                    ok=True,
                    metricas_llm=metricas,
                    guardrail=res_guard.a_dict(),
                )
                intentos.append(reg)
                resultado = ResultadoTicket(
                    ok=True,
                    estado="dry_run_ok",
                    run_id=run_id,
                    archivo=str(destino),
                    ruta_relativa=ruta_relativa,
                    modo=modo,
                    stack=stack,
                    think=bool(ticket.think),
                    intentos_usados=num,
                    rollback_aplicado=False,
                    resumen=(
                        f"Dry-run OK en intento {num}/{max_intentos}: guardarrailes en verde "
                        f"({res_guard.lineas_cambiadas} lineas cambiadas). Sin cambios en disco."
                    ),
                    diff_final=res_guard.diff_unificado,
                    dir_reporte=str(run_dir),
                    intentos=intentos,
                )
                (run_dir / "reporte.json").write_text(
                    json.dumps(resultado.a_dict(), ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                return resultado

            # 3) Escritura atomica + ejecucion de puertas obligatorias
            _escribir_atomico(destino, candidato)
            resultados_gates: list[ResultadoGate] = []
            gate_fallido: ResultadoGate | None = None
            for g in gates:
                rg = runner_gate(g["nombre"], g["comando"], g["cwd"], int(g.get("timeout", 240)))
                resultados_gates.append(rg)
                if not rg.ok:
                    gate_fallido = rg
                    break

            if gate_fallido is None:
                reg = RegistroIntento(
                    numero=num,
                    fase_fallo="",
                    ok=True,
                    metricas_llm=metricas,
                    guardrail=res_guard.a_dict(),
                    gates=[rg.a_dict() for rg in resultados_gates],
                )
                intentos.append(reg)
                sugerido = _sugerir_aprendizaje(
                    ruta_relativa, stack, [i for i in intentos if not i.ok]
                )
                reglas_prom = _procesar_promocion_errores(
                    ticket=ticket,
                    ruta_relativa=ruta_relativa,
                    stack=stack,
                    etiquetas=etiquetas,
                    intentos=intentos,
                )
                resultado = ResultadoTicket(
                    ok=True,
                    estado="verde",
                    run_id=run_id,
                    archivo=str(destino),
                    ruta_relativa=ruta_relativa,
                    modo=modo,
                    stack=stack,
                    think=bool(ticket.think),
                    intentos_usados=num,
                    rollback_aplicado=False,
                    resumen=(
                        f"VERDE en intento {num}/{max_intentos}: "
                        f"{len(resultados_gates)} puerta(s) aprobada(s), "
                        f"{res_guard.lineas_cambiadas} linea(s) cambiada(s)."
                    ),
                    diff_final=res_guard.diff_unificado,
                    dir_reporte=str(run_dir),
                    aprendizaje_sugerido=sugerido,
                    reglas_promovidas=reglas_prom,
                    intentos=intentos,
                )
                (run_dir / "reporte.json").write_text(
                    json.dumps(resultado.a_dict(), ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                return resultado

            # 4) Gate fallo -> rollback inmediato antes del siguiente reintento
            _restaurar_original(destino, existia, bytes_originales)
            rollback_aplicado = True
            err_gate = (
                f"Gate `{gate_fallido.nombre}` fallo (exit={gate_fallido.codigo_salida}):\n"
                f"{gate_fallido.error_compacto}"
            )
            reg = RegistroIntento(
                numero=num,
                fase_fallo="gate",
                ok=False,
                error=err_gate,
                metricas_llm=metricas,
                guardrail=res_guard.a_dict(),
                gates=[rg.a_dict() for rg in resultados_gates],
            )
            intentos.append(reg)
            if num < max_intentos:
                mensajes_actuales = list(mensajes_base) + [
                    {"role": "assistant", "content": resp.contenido[:4000]},
                    {
                        "role": "user",
                        "content": construir_prompt_correccion(
                            fase=f"gate:{gate_fallido.nombre}",
                            error_literal=err_gate,
                            diff_fallido=res_guard.diff_unificado,
                            modo=modo,
                            intento_siguiente=num + 1,
                            max_intentos=max_intentos,
                        ),
                    },
                ]
    except Exception:
        _restaurar_original(destino, existia, bytes_originales)
        raise

    # Agoto todos los intentos -> asegurar rollback limpio y reportar bloqueo
    _restaurar_original(destino, existia, bytes_originales)
    rollback_aplicado = True
    ultimo_error = intentos[-1].error if intentos else "Sin intentos ejecutados."
    reglas_prom = _procesar_promocion_errores(
        ticket=ticket,
        ruta_relativa=ruta_relativa,
        stack=stack,
        etiquetas=etiquetas,
        intentos=intentos,
    )
    resultado = ResultadoTicket(
        ok=False,
        estado="bloqueado",
        run_id=run_id,
        archivo=str(destino),
        ruta_relativa=ruta_relativa,
        modo=modo,
        stack=stack,
        think=bool(ticket.think),
        intentos_usados=len(intentos),
        rollback_aplicado=rollback_aplicado,
        resumen=(
            f"BLOQUEADO tras {len(intentos)}/{max_intentos} intento(s); "
            f"rollback garantizado al archivo original. Ultimo error: "
            f"{ultimo_error.splitlines()[0][:200]}"
        ),
        diff_final=diff_ultimo,
        dir_reporte=str(run_dir),
        reglas_promovidas=reglas_prom,
        intentos=intentos,
    )
    (run_dir / "reporte.json").write_text(
        json.dumps(resultado.a_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return resultado
