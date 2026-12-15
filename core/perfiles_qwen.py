"""Dos perfiles del cerebro Qwen local: trabajo (rapido) y juego (VRAM acotada).

El perfil de trabajo usa la cache MoE de 2048 MiB y batch 1024/512. El de juego
apaga esa cache y vuelve al batch 512/128 para no pasar de 4 GB de VRAM. En
ambos se usa el mismo GGUF oficial y el mismo ``mmproj``; solo cambian tres
banderas del motor, nunca los pesos, el encoder visual ni la personalidad.

La conmutacion es best-effort: si el servidor no levanta se conserva el perfil
anterior y se deja constancia en la auditoria. El cambio requiere tres muestras
consecutivas y un minimo de tiempo entre transiciones para no reiniciar el motor
por telemetria erratica (H10/D25).
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any

from core.audit_log import RegistroAuditoria

TRABAJO = "trabajo"
JUEGO = "juego"
_PERFILES_VALIDOS = frozenset({TRABAJO, JUEGO})

# Los 3 únicos modos oficiales de Atenea.
MODO_NORMAL = "Normal"
MODO_JUEGO = "Modo Juego"
MODO_RAZONAMIENTO = "Razonamiento Máximo"
MODOS_OFICIALES: tuple[str, ...] = (MODO_NORMAL, MODO_JUEGO, MODO_RAZONAMIENTO)

# Nombres que muestra el panel de configuración -> perfil del motor.
# Se mantienen alias legados solo para migrar configuraciones antiguas hacia los 3 modos oficiales.
PERFILES_VISIBLES: dict[str, str] = {
    MODO_NORMAL: TRABAJO,
    "Modo Normal": TRABAJO,
    "Modo Trabajo": TRABAJO,
    "Trabajo": TRABAJO,
    MODO_JUEGO: JUEGO,
    "Juego": JUEGO,
    MODO_RAZONAMIENTO: TRABAJO,
    "Razonamiento Maximo": TRABAJO,
}


def canonizar_nombre_visible(nombre: str) -> str:
    """Normaliza cualquier alias al nombre oficial de los 3 modos."""
    t = str(nombre or "").strip()
    low = t.lower()
    if low in {"razonamiento máximo", "razonamiento maximo"}:
        return MODO_RAZONAMIENTO
    if low in {"modo juego", "juego"}:
        return MODO_JUEGO
    if low in {"normal", "modo normal", "modo trabajo", "trabajo"}:
        return MODO_NORMAL
    return ""

# Medidos en este equipo con Qwen4-35B-A3B Q4_K_M y reasoning off:
#   trabajo: ~54 t/s, prefill ~320 t/s, ~9.1 GB VRAM totales (incluye escritorio)
#   juego:   ~30 t/s, prefill ~230 t/s, VRAM acotada (techo de 4 GB de Atenea)
# El total de la tarjeta incluye ~2.0 GB de otras apps ya abiertas.
_OVERRIDES: dict[str, dict[str, Any]] = {
    TRABAJO: {
        "moe_cache_mib": 1024,
        "batch_size": 1024,
        "ubatch_size": 512,
        "ctx_size": 16384,
        "mmproj_offload": True,
    },
    JUEGO: {
        "moe_cache_mib": 0,
        "batch_size": 512,
        "ubatch_size": 128,
        # El system prompt de Atenea ronda 5.8k tokens: con 8192 una captura de
        # pantalla ya no cabe. 16384 no sube VRAM en "Ultra Mínima VRAM" porque
        # el KV cache vive en RAM (--no-kv-offload).
        "ctx_size": 16384,
        "mmproj_offload": False,
        "thinking_habilitado": False,
        "reasoning_budget": 0,
    },
}

_INTERVALO_SEGUNDOS = 3.0
_MUESTRAS_DEBOUNCE = 3
# Un pico de GPU/VRAM de la propia inferencia de Atenea no es un juego: el
# umbral solo cuenta si se sostiene durante ~30 s. Un proceso de juego/stream
# conocido cuenta de inmediato.
_UMBRAL_MUESTRAS_SOSTENIDAS = 10
_MINIMO_ENTRE_CAMBIOS_SEGUNDOS = 45.0

_log = logging.getLogger(__name__)
_bloqueo = threading.RLock()
_perfil = TRABAJO
_perfil_visible = MODO_NORMAL
_en_juego = False
_iniciado = False
_servidor_listo = False
_muestras = 0
_ultimo_cambio = 0.0
_parada = threading.Event()
_hilo: threading.Thread | None = None
_auditoria = RegistroAuditoria()


def _auditar(perfil: str, motivo: str, exito: bool) -> None:
    try:
        _auditoria.registrar(
            origen="sistema",
            accion="_perfil_qwen",
            parametros={
                "perfil": perfil,
                "motivo": motivo,
                "muestras_debounce": _MUESTRAS_DEBOUNCE,
            },
            nivel=1,
            decision="aceptada" if exito else "rechazada",
            resultado=(
                f"perfil Qwen {perfil} aplicado"
                if exito
                else f"no se pudo aplicar el perfil Qwen {perfil}; se conserva el anterior"
            ),
        )
    except Exception:  # noqa: BLE001 - la auditoria nunca tumba el cambio
        _log.warning("No se pudo auditar el cambio de perfil Qwen", exc_info=True)


def overrides_activos() -> dict[str, int]:
    """Devuelve una copia de las banderas del perfil vigente."""
    with _bloqueo:
        if not _iniciado:
            return {}
        return dict(_OVERRIDES[_perfil])


def nombre_activo() -> str:
    with _bloqueo:
        return _perfil


def nombre_visible() -> str:
    """Nombre legible del perfil vigente: es lo que debe mostrar el overlay."""
    with _bloqueo:
        return _perfil_visible


def sincronizar(nombre: str, *, motivo: str = "panel") -> bool:
    """Actualiza el perfil vigente SIN reiniciar el motor.

    El panel ya guardó los números en qwen.local.toml y ya reinició llama-server
    con ellos. Llamar a `aplicar()` aquí volvería a reiniciar con los overrides
    fijos del perfil y descartaría los valores que eligió el usuario.
    """
    global _perfil, _perfil_visible, _en_juego, _iniciado
    texto = str(nombre or "").strip()
    canon = canonizar_nombre_visible(texto)
    motor = PERFILES_VISIBLES.get(canon or texto)
    if motor is None and texto in _PERFILES_VALIDOS:
        motor = texto
        canon = MODO_JUEGO if motor == JUEGO else MODO_NORMAL
    if motor is None:
        return False
    visible = canon or (MODO_JUEGO if motor == JUEGO else MODO_NORMAL)
    with _bloqueo:
        _perfil = motor
        _perfil_visible = visible
        _en_juego = motor == JUEGO
        _iniciado = True
    _auditar(motor, f"{motivo}: nombre visible {visible}", True)
    if motor == JUEGO or visible == MODO_RAZONAMIENTO:
        try:
            from app.voz import stt_local

            stt_local.liberar_vram()
        except Exception:
            pass
    return True


def estado() -> dict[str, Any]:
    with _bloqueo:
        return {
            "perfil": _perfil,
            "perfil_nombre": _perfil_visible,
            "en_juego": _en_juego,
            "iniciado": _iniciado,
            "servidor_listo": _servidor_listo,
            "muestras": _muestras,
            "overrides": dict(_OVERRIDES[_perfil]),
        }


def es_modo_juego() -> bool:
    """True si el perfil activo es de juego / VRAM acotada."""
    with _bloqueo:
        if _iniciado:
            return _en_juego
        visible = (_perfil_visible or "").strip().lower()
    if visible in {"modo juego", "juego"}:
        return True
    try:
        from pathlib import Path
        import tomllib

        ruta = Path(__file__).resolve().parent.parent / "config" / "qwen.local.toml"
        if ruta.is_file():
            data = tomllib.loads(ruta.read_text(encoding="utf-8")).get("llm_local", {})
            perfil_cfg = str(data.get("perfil") or "").strip().lower()
            if perfil_cfg in {"modo juego", "juego"}:
                return True
    except Exception:
        pass
    return False


def es_razonamiento_maximo() -> bool:
    """True si el perfil activo es 'Razonamiento Máximo' (o thinking profundo configurado)."""
    with _bloqueo:
        visible = (_perfil_visible or "").strip().lower()
        en_juego = _en_juego
        iniciado = _iniciado
    if visible in {"razonamiento máximo", "razonamiento maximo"}:
        return True
    if en_juego or iniciado:
        return False
    # Si el perfil aún no se sincronizó en memoria, leer el override local de disco
    try:
        from pathlib import Path
        import tomllib

        ruta = Path(__file__).resolve().parent.parent / "config" / "qwen.local.toml"
        if ruta.is_file():
            data = tomllib.loads(ruta.read_text(encoding="utf-8")).get("llm_local", {})
            perfil_cfg = str(data.get("perfil") or "").strip().lower()
            if perfil_cfg in {"razonamiento máximo", "razonamiento maximo"} and bool(
                data.get("thinking_habilitado")
            ):
                return True
            if bool(data.get("thinking_habilitado")) and int(data.get("reasoning_budget") or 0) >= 2048:
                return True
    except Exception:
        pass
    return False


def _modelo_en_uso() -> bool:
    """True mientras llama-server está atendiendo una petición de chat."""
    try:
        from brain.conversacion import llm_local

        return bool(llm_local.hay_peticiones_activas())
    except Exception:  # noqa: BLE001 - sin telemetria del cliente, no diferimos
        return False


def _programar_reinicio_diferido(perfil: str) -> None:
    """Aplica el reinicio de llama-server en segundo plano en cuanto termine la inferencia actual."""
    def worker() -> None:
        global _servidor_listo
        for _ in range(40):
            time.sleep(0.5)
            if not _modelo_en_uso():
                break
        try:
            from app.desktop_app import reiniciar_llama_server

            listo = bool(
                reiniciar_llama_server(
                    overrides=dict(_OVERRIDES[perfil]), esperar_segundos=120.0
                )
            )
            with _bloqueo:
                _servidor_listo = listo
            _auditar(perfil, "reinicio diferido completado", listo)
        except Exception:
            with _bloqueo:
                _servidor_listo = False
            _log.warning("Fallo en reinicio diferido para perfil %s", perfil, exc_info=True)

    t = threading.Thread(target=worker, daemon=True, name=f"atenea-perfil-diferido-{perfil}")
    t.start()


def aplicar(perfil: str, *, forzar: bool = False, motivo: str = "manual") -> bool:
    """Aplica un perfil reiniciando el motor. Devuelve True si quedo activo."""
    global _perfil, _perfil_visible, _en_juego, _iniciado, _servidor_listo, _muestras, _ultimo_cambio
    if perfil not in _PERFILES_VALIDOS:
        raise ValueError(f"perfil Qwen desconocido: {perfil}")
    with _bloqueo:
        if perfil == _perfil and not forzar:
            return False
        anterior = _perfil

    # Si la petición es explícita del usuario (voz, comando, rutina, panel)
    # o forzada, el estado de Modo Juego debe quedar activo de inmediato.
    es_orden_explicita = forzar or motivo.startswith("modo_juego") or motivo in ("voz", "panel")

    # Matar el modelo a mitad de una respuesta era la causa del falso
    # «no pude responder con el modelo local». Se reprograma para el siguiente
    # muestreo en vez de cortar la generación.
    if _modelo_en_uso():
        if es_orden_explicita:
            with _bloqueo:
                _perfil = perfil
                _perfil_visible = MODO_JUEGO if perfil == JUEGO else MODO_NORMAL
                _en_juego = perfil == JUEGO
                _iniciado = True
                _servidor_listo = True  # el motor sigue sirviendo con el perfil anterior
                _ultimo_cambio = time.monotonic()
            _auditar(perfil, f"{motivo} (activo en memoria, reinicio diferido)", True)
            _programar_reinicio_diferido(perfil)
            return True
        _auditar(perfil, f"{motivo} (diferido: modelo en uso)", False)
        return False
    exito = False
    visible_destino = MODO_JUEGO if perfil == JUEGO else MODO_NORMAL
    overrides_aplicar = dict(_OVERRIDES[perfil])
    try:
        from core import config_panel

        guardado_modo = config_panel.leer_overrides_perfil_cerebro(visible_destino)
        if isinstance(guardado_modo, dict) and guardado_modo:
            overrides_aplicar.update(guardado_modo)
    except Exception:
        pass
    try:
        from app.desktop_app import reiniciar_llama_server

        exito = bool(
            reiniciar_llama_server(
                overrides=overrides_aplicar, esperar_segundos=120.0
            )
        )
    except Exception:  # noqa: BLE001 - best-effort, nunca tumban la conversacion
        _log.warning("Fallo al reiniciar llama-server para el perfil %s", perfil, exc_info=True)
    with _bloqueo:
        if exito or es_orden_explicita:
            _perfil = perfil
            _perfil_visible = visible_destino
            _en_juego = perfil == JUEGO
            _iniciado = True
            _servidor_listo = exito
            _ultimo_cambio = time.monotonic()
        else:
            _servidor_listo = False
            _muestras = 0
    _auditar(perfil, motivo, exito)
    if perfil == JUEGO:
        try:
            from app.voz import stt_local

            stt_local.liberar_vram()
        except Exception:
            pass
    if not exito:
        _log.warning("Motor no listo para el perfil %s; se conserva %s", perfil, anterior)
    return exito


def notar_muestra(en_juego: bool) -> None:
    """Cuenta muestras consecutivas antes de conmutar (R5: ante la duda, esperar)."""
    global _en_juego, _muestras
    with _bloqueo:
        if bool(en_juego) == _en_juego:
            _muestras = 0
            return
        _muestras += 1
        if _muestras < _MUESTRAS_DEBOUNCE:
            return
        if time.monotonic() - _ultimo_cambio < _MINIMO_ENTRE_CAMBIOS_SEGUNDOS:
            _muestras = 0
            return
        objetivo = JUEGO if en_juego else TRABAJO
        if objetivo == _perfil:
            _en_juego = bool(en_juego)
            _muestras = 0
            return
        _muestras = _MUESTRAS_DEBOUNCE - 1  # reintenta si el reinicio falla
    if aplicar(objetivo, motivo="gaming"):
        with _bloqueo:
            _en_juego = bool(en_juego)
            _muestras = 0


def _evaluar_telemetria(muestra: Any, consecutivas: int) -> tuple[bool, int]:
    """Decide si hay juego con criterio conservador (R5).

    Un proceso conocido manda de inmediato. Un umbral de GPU/VRAM alto debe
    sostenerse para contar: si no, la propia inferencia de Atenea se provoca
    un reinicio a sí misma en bucle. El ``modo_gaming`` que queda después de
    descartar proceso y umbral es un override manual.
    """
    procesos = tuple(getattr(muestra, "procesos_detectados", ()) or ())
    if procesos:
        return True, 0
    if bool(getattr(muestra, "umbral_alto", False)):
        consecutivas += 1
        return consecutivas >= _UMBRAL_MUESTRAS_SOSTENIDAS, consecutivas
    return bool(getattr(muestra, "modo_gaming", False)), 0


def _ciclo(guard: Any) -> None:
    # El modo juego ahora solo se activa por orden de voz explícita del usuario.
    # Se eliminó la conmutación automática de fondo por umbrales de RAM/VRAM/GPU.
    while not _parada.wait(_INTERVALO_SEGUNDOS):
        try:
            if guard is not None:
                guard.muestrear()
        except Exception:
            pass


def iniciar() -> None:
    """Arranca el gestor de perfiles respetando EXACTAMENTE lo guardado por el usuario."""
    global _perfil, _perfil_visible, _iniciado, _en_juego, _servidor_listo, _hilo
    with _bloqueo:
        if _iniciado:
            return
        _iniciado = True
    if "PYTEST_CURRENT_TEST" in os.environ:
        return

    # Respetar exactamente el perfil y parámetros guardados en qwen.local.toml sin sobrescribirlos jamás.
    guardado = ""
    cfg_guardada: dict[str, Any] = {}
    try:
        from core import config_panel

        cfg_guardada = config_panel.leer_llm()
        guardado = str(cfg_guardada.get("perfil") or "").strip()
    except Exception:  # noqa: BLE001 - configuración opcional en pruebas
        pass
    visible = canonizar_nombre_visible(guardado) or MODO_NORMAL
    motor = PERFILES_VISIBLES.get(visible, TRABAJO)
    with _bloqueo:
        _perfil = motor
        _perfil_visible = visible
        _en_juego = motor == JUEGO
    _auditar(motor, f"arranque: respetando perfil guardado {visible}", True)
    try:
        from app.desktop_app import asegurar_llama_server

        listo = bool(asegurar_llama_server(esperar_segundos=120.0))
        with _bloqueo:
            _servidor_listo = listo
    except Exception:  # noqa: BLE001
        pass

    try:
        from monitoring.resource_guard import ResourceGuard

        guard = ResourceGuard.desde_config()
    except Exception:
        guard = None
    _parada.clear()
    _hilo = threading.Thread(
        target=_ciclo, args=(guard,), name="atenea-perfiles-qwen", daemon=True
    )
    _hilo.start()


def detener() -> None:
    _parada.set()


def _reset() -> None:
    """Reinicia el estado del modulo. Uso exclusivo de pruebas."""
    global _perfil, _perfil_visible, _en_juego, _iniciado, _servidor_listo, _muestras, _ultimo_cambio, _hilo
    detener()
    with _bloqueo:
        _perfil = TRABAJO
        _perfil_visible = MODO_NORMAL
        _en_juego = False
        _iniciado = False
        _servidor_listo = False
        _muestras = 0
        _ultimo_cambio = 0.0
        _hilo = None
