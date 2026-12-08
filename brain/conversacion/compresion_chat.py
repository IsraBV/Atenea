"""Compresión local del historial cuando el prompt se acerca al contexto.

``llama-server`` responde 400 (*request exceeds the available context size*)
cuando system prompt + historial + turno actual superan ``ctx_size``. Antes ese
400 se convertía en un falso «No pude responder con el modelo local».

Este módulo comprime **antes** de enviar: conserva los últimos mensajes verbatim
y sustituye los antiguos por un resumen extractivo de lo importante. Es
determinista, no hace inferencia extra y no toca el chat que ve el usuario.
"""
from __future__ import annotations

import json
import math
import os
import re
import time
import urllib.request
from typing import Any

CHARS_POR_TOKEN = 4
MARGEN_TOKENS = 320
LIMITE_RESUMEN_CHARS = 1400

# El contexto configurado puede no ser el que sirve el motor ahora mismo: tras
# cambiar de perfil (o editar qwen.local.toml) el llama-server en marcha sigue
# con su ``-c`` hasta reiniciarse. Presupuestar de más provoca justo el 400 que
# este módulo evita, así que se consulta ``/props`` con una caché corta.
URL_PROPS = os.environ.get("ATENEA_LLM_PROPS", "http://127.0.0.1:1234/props")
TTL_CTX_SEGUNDOS = 15.0
_cache_ctx: tuple[float, int] | None = None

# Presupuesto conservador por imagen multimodal. Una captura ~1080p ronda los
# 1.5-2.6k tokens con Qwen4; se reserva de más para no rebasar el contexto.
TOKENS_POR_IMAGEN = 3072
# Colchón para los bloques que el prompt real añade al system (contexto
# temporal, skills, diseño, memoria, programación) y que no están en
# ``_SISTEMA_CONVERSA``.
RESERVA_SISTEMA_EXTRA = 1024

_IMPORTANTE = re.compile(
    r"(me llamo|mi nombre|vivo en|trabajo en|prefiero|no me gusta|me gusta|"
    r"recuerda|importante|mi cumple|tengo |es mi |hemos decidido|"
    r"no quiero|quiero que|llevamos|estoy haciendo)",
    re.IGNORECASE,
)


def estimar_tokens(texto: Any) -> int:
    """Aproximación conservadora sin dependencias de tokenizador."""
    return max(1, math.ceil(len(str(texto or "")) / CHARS_POR_TOKEN))


def tokens_de(mensajes: list[dict[str, Any]]) -> int:
    """Tokens estimados de una lista de mensajes (4 por mensaje de sobrecarga)."""
    return sum(
        estimar_tokens(m.get("content") or m.get("texto") or "") + 4
        for m in mensajes
    )


def tokens_de_imagenes(imagenes: list[Any] | None) -> int:
    """Reserva de contexto para las imágenes que viajan en el turno actual."""
    return sum(
        TOKENS_POR_IMAGEN
        for img in (imagenes or [])
        if isinstance(img, str) and img.startswith("data:image/")
    )


def ctx_del_motor(timeout: float = 0.4) -> int | None:
    """Contexto real con el que está sirviendo ``llama-server`` (o ``None``).

    Es best-effort: si el motor no responde se usa el valor configurado. Bajo
    pytest no se toca la red para que las pruebas sean herméticas.
    """
    global _cache_ctx
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    ahora = time.monotonic()
    if _cache_ctx is not None and ahora - _cache_ctx[0] < TTL_CTX_SEGUNDOS:
        return _cache_ctx[1] or None
    try:
        with urllib.request.urlopen(URL_PROPS, timeout=timeout) as respuesta:
            datos = json.loads(respuesta.read().decode("utf-8", "replace"))
        n_ctx = int(
            (datos.get("default_generation_settings") or {}).get("n_ctx") or 0
        )
    except Exception:
        # Si el motor acaba de caer, se acepta la última lectura solo mientras
        # siga siendo reciente; una caché vieja podría presupuestar de más.
        if _cache_ctx is not None and ahora - _cache_ctx[0] < TTL_CTX_SEGUNDOS:
            return _cache_ctx[1] or None
        return None
    _cache_ctx = (ahora, n_ctx)
    return n_ctx or None


def ctx_efectivo(configurado: int | None, piso: int = 2048) -> int:
    """El menor entre el contexto configurado y el que sirve el motor ahora.

    Así un ``ctx_size`` nuevo (p. ej. 16384) no hace que la compresión reserve
    de más mientras el proceso en marcha sigue con 8192: el 400 seguiría
    apareciendo. Cuando el motor se reinicie, ``/props`` devolverá el nuevo.
    """
    configurado = max(piso, int(configurado or 8192))
    real = ctx_del_motor()
    if real is not None and real >= piso:
        return min(configurado, real)
    return configurado


def _frases_importantes(contenido: str) -> list[str]:
    partes = [p.strip() for p in re.split(r"(?<=[.!?])\s+|\n+", contenido) if p.strip()]
    claves = [p for p in partes if _IMPORTANTE.search(p)]
    return claves[-3:] if claves else []


def resumir_descartados(
    descartados: list[dict[str, Any]],
    limite_chars: int = LIMITE_RESUMEN_CHARS,
) -> str:
    """Resume lo importante de los mensajes que se van a descartar."""
    lineas: list[str] = []
    for mensaje in descartados:
        contenido = str(mensaje.get("content") or mensaje.get("texto") or "").strip()
        if not contenido:
            continue
        rol = str(mensaje.get("role") or mensaje.get("rol") or "user").lower()
        etiqueta = "Usuario" if rol in ("user", "usuario", "human") else "Atenea"
        claves = _frases_importantes(contenido)
        dato = " ".join(claves[-2:]) if claves else contenido[:220]
        lineas.append(f"{etiqueta}: {dato.strip()}")
    return "\n".join(lineas)[:max(0, int(limite_chars))]


def comprimir_historial(
    historial: list[dict[str, Any]] | None,
    *,
    system_text: str = "",
    texto: str = "",
    ctx_size: int = 8192,
    max_tokens: int = 512,
    conservar: int = 4,
    agresivo: bool = False,
    reserva_extra: int = 0,
) -> tuple[list[dict[str, Any]], bool]:
    """Devuelve ``(historial_para_el_modelo, hubo_compresion)``.

    ``conservar`` es el número de mensajes recientes que se mantienen verbatim.
    Con ``agresivo=True`` no se conserva ninguno: solo el resumen, como red de
    seguridad si aun así llegó un 400 por contexto.
    """
    limpio = [
        dict(m)
        for m in (historial or [])
        if str(m.get("content") or m.get("texto") or "").strip()
    ]
    if not limpio:
        return [], False

    fijos = (
        estimar_tokens(system_text)
        + estimar_tokens(texto)
        + max(0, int(reserva_extra))
        + 8
    )
    # El 400 de llama-server lo provoca solo el prompt de ENTRADA: la salida se
    # trunca sola al llenarse el contexto. Reservar los 3500 tokens completos de
    # max_tokens comprimiria el historial casi siempre, sin haber llegado al
    # limite. Reservamos como maximo 1024 (512 en voz) y el margen habitual.
    reserva_salida = min(int(max_tokens), 1024)
    presupuesto = max(
        256,
        int(ctx_size) - reserva_salida - MARGEN_TOKENS - fijos,
    )
    if tokens_de(limpio) <= presupuesto:
        return limpio, False

    if agresivo:
        mantle: list[dict[str, Any]] = []
    else:
        mantle = list(limpio)
        objective = max(0, int(conservar))
        while mantle and len(mantle) > objective and tokens_de(mantle) > presupuesto:
            mantle.pop(0)
        while mantle and tokens_de(mantle) > presupuesto:
            mantle.pop(0)

    descartados = limpio[: len(limpio) - len(mantle)]
    resumen = resumir_descartados(descartados)
    while resumen and tokens_de([{"content": resumen}, *mantle]) > presupuesto:
        resumen = resumen[: max(0, len(resumen) // 2)]

    sintetico = {
        "role": "user",
        "content": "[RESUMEN DE LA CONVERSACIÓN ANTERIOR]\n" + resumen
        if resumen
        else "[RESUMEN DE LA CONVERSACIÓN ANTERIOR]\n(se omitió el historial antiguo)",
    }
    if tokens_de([sintetico, *mantle]) > presupuesto:
        return mantle, True
    return [sintetico, *mantle], True
