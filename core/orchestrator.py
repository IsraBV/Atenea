"""Orquestador: unico componente con autoridad para ejecutar acciones.

Flujo (seccion 5.1 del Documento Maestro V5.0):
    propuesta -> validar esquema -> decidir nivel -> permisos -> confirmar
    -> skill -> resultado -> registro de auditoria.

El cerebro nunca ejecuta. La confianza de la propuesta nunca autoriza nada.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from core import autoverificacion, intencion_agente, schemas
from core.audit_log import RegistroAuditoria
from core.permissions import Permisos, PermissionDenied, copiar_contexto_permisos
from core.schemas import Nivel, Propuesta
from memory.bitacora import redactar

DETENIDA = "Parada de emergencia activa; la accion no se ejecuto."
DOBLE_CONFIRMACION = {"eliminar_archivo", "sobrescribir_archivo"}

logger = logging.getLogger("atenea.orchestrator")

# Metricas del ultimo intento de respuesta en este contexto (por peticion).
# ContextVar evita que dos chats concurrentes mezclen sus tok/s.
_METRICAS_LLM: ContextVar[dict[str, Any] | None] = ContextVar(
    "atenea_metricas_llm", default=None
)

# decision: aceptada | denegada | sin_confirmacion | no_entendido | rechazada | error | detenida
Confirmador = Callable[[str, int, dict[str, Any]], str | None]
Ejecutor = Callable[[str, Any, Permisos], Any]


class AccionInexistente(Exception):
    """La accion no esta en el catalogo. La API la traduce a HTTP 422 (AT-05)."""


class ParametrosInvalidos(Exception):
    """Pydantic rechazo los parametros. La API la traduce a HTTP 422 (AT-06)."""


@dataclass(slots=True)
class Resultado:
    ok: bool
    decision: str
    mensaje: str
    accion: str = ""
    nivel: int | None = None
    datos: Any = None
    pensamiento: str = ""
    verificacion: dict[str, Any] | None = None

    def __bool__(self) -> bool:
        return self.ok

    def to_dict(self) -> dict[str, Any]:
        d = {
            "ok": self.ok,
            "decision": self.decision,
            "mensaje": self.mensaje,
            "accion": self.accion,
            "nivel": self.nivel,
            "datos": self.datos,
        }
        if self.pensamiento:
            d["pensamiento"] = self.pensamiento
        if self.verificacion is not None:
            d["verificacion"] = self.verificacion
        return d


def _ejecutor_por_defecto(accion: str, parametros: Any, permisos: Permisos) -> Any:
    from skills import ejecutar

    return ejecutar(accion, parametros, permisos)


def _cerebro_por_defecto() -> Any:
    """Qwen 35B local propone; el orquestador valida y decide."""
    from brain.qwen import crear_cerebro_qwen

    return crear_cerebro_qwen()


class Orquestador:
    """Valida, decide, pide confirmacion, ejecuta y registra."""

    def __init__(
        self,
        permisos: Permisos | None = None,
        auditoria: RegistroAuditoria | None = None,
        cerebro: Any = None,
        ejecutor: Ejecutor | None = None,
        origen: str = "terminal",
        bitacora: Any | None = None,
    ) -> None:
        self.permisos = permisos or Permisos()
        self.auditoria = auditoria or RegistroAuditoria()
        self.cerebro = cerebro
        self.ejecutor = ejecutor or _ejecutor_por_defecto
        self.origen = origen
        self.bitacora = bitacora
        self._parada = threading.Event()
        self._eventos_sensibles: deque[float] = deque()
        self._cerrojo_frecuencia = threading.Lock()
        self._conversador: Any = None
        self._cerebro_default: Any = None

    # -------------------------------------------------------- kill switch
    def alto(self) -> str | None:
        """Activa la parada de emergencia y detiene la grabación H7 si está activa."""
        self._parada.set()
        from skills.screen_capture import detener_grabacion_activa

        try:
            resultado = detener_grabacion_activa()
        except (OSError, RuntimeError) as exc:
            mensaje = f"No se pudo detener la grabación durante la emergencia: {exc}"
            self._auditar(
                accion="grabar_pantalla",
                parametros={"accion": "detener"},
                nivel=int(Nivel.N2),
                decision="error",
                resultado=mensaje,
            )
            raise RuntimeError(mensaje) from exc

        if resultado is not None:
            self._auditar(
                accion="grabar_pantalla",
                parametros={"accion": "detener"},
                nivel=int(Nivel.N2),
                decision="aceptada",
                resultado=resultado,
            )
        return resultado

    def reanudar(self) -> None:
        """Desactiva la parada de emergencia."""
        self._parada.clear()

    def parada_activa(self) -> bool:
        return self._parada.is_set()

    def _obtener_cerebro(self) -> Any:
        if self.cerebro is not None:
            return self.cerebro
        if self._cerebro_default is None:
            self._cerebro_default = _cerebro_por_defecto()
        return self._cerebro_default

    def _responder_conversacion(
        self,
        texto: str,
        *,
        historial: list[dict[str, str]] | None = None,
        origen_voz: bool = False,
    ) -> str:
        resp, _ = self.responder_conversacion_detalle(
            texto,
            historial=historial,
            origen_voz=origen_voz,
        )
        return resp

    def metricas_llm_actuales(self) -> dict[str, Any]:
        """Devuelve las metricas (tok/s) del ultimo llamado en este hilo."""
        return dict(_METRICAS_LLM.get() or {})

    def responder_conversacion_detalle(
        self,
        texto: str,
        *,
        imagenes: list[str] | None = None,
        contexto_proyecto: str = "",
        historial: list[dict[str, str]] | None = None,
        origen_voz: bool = False,
        contexto_confirmado: str | None = None,
        conversacion_actual: str = "",
        pregunta_usuario: str = "",
    ) -> tuple[str, str]:
        t, pns = self._responder_conversacion_detalle(
            texto,
            imagenes=imagenes,
            contexto_proyecto=contexto_proyecto,
            historial=historial,
            origen_voz=origen_voz,
            contexto_confirmado=contexto_confirmado,
            conversacion_actual=conversacion_actual,
            pregunta_usuario=pregunta_usuario,
        )
        try:
            from skills.apps import sanitizar_texto_salida
            t = sanitizar_texto_salida(t)
        except Exception:
            pass
        return t, pns

    def responder_charla_rapida(
        self,
        texto: str,
        *,
        historial: list[dict[str, str]] | None = None,
        origen_voz: bool = False,
        conversacion_actual: str = "",
    ) -> tuple[str, str] | None:
        """Charla social breve: mismo modelo, prompt corto, menos prefill."""
        return self.responder_conversacion_compacta(
            texto,
            historial=historial,
            origen_voz=origen_voz,
            conversacion_actual=conversacion_actual,
            solo_charla=True,
        )

    def responder_conversacion_compacta(
        self,
        texto: str,
        *,
        imagenes: list[str] | None = None,
        contexto_proyecto: str = "",
        historial: list[dict[str, str]] | None = None,
        origen_voz: bool = False,
        conversacion_actual: str = "",
        pregunta_usuario: str = "",
        es_seguidores: bool = False,
        solo_charla: bool = False,
        max_tokens_texto: int | None = None,
    ) -> tuple[str, str] | None:
        """Conversación general con system compacto y el mismo cliente local.

        Aplica a preguntas, explicaciones e investigación por igual: no es un
        atajo para una frase concreta. Devuelve ``None`` si el cerebro local no
        puede atenderla, para que el llamador use la ruta completa como respaldo.
        """
        from core import prompt_rapido

        cerebro = self._obtener_cerebro()
        cliente = None
        obtener = getattr(cerebro, "_cliente_activo", None)
        if callable(obtener):
            try:
                cliente = obtener()
            except Exception:
                cliente = None
        cfg = getattr(cliente, "config", None)
        if cliente is None or not bool(getattr(cfg, "habilitado", False)):
            return None
        detalle = getattr(cerebro, "_texto_respuesta_detalle", None)
        if not callable(detalle):
            return None

        if solo_charla:
            mensajes = prompt_rapido.mensajes_charla_rapida(
                texto,
                historial,
                origen_voz=origen_voz,
                conversacion_actual=conversacion_actual,
            )
        else:
            mensajes = prompt_rapido.mensajes_conversacion_compacta(
                texto,
                historial,
                imagenes=imagenes,
                contexto_proyecto=contexto_proyecto,
                origen_voz=origen_voz,
                conversacion_actual=conversacion_actual,
                pregunta_usuario=pregunta_usuario,
                es_seguidores=es_seguidores,
            )

        if origen_voz:
            try:
                tope = int(getattr(cfg, "max_tokens_voz", 512) or 512)
            except (TypeError, ValueError):
                tope = 512
            max_tokens = max(32, min(512, tope))
        elif max_tokens_texto is not None:
            max_tokens = max(128, int(max_tokens_texto))
        else:
            try:
                max_tokens = max(128, int(getattr(cfg, "max_tokens", 3500) or 3500))
            except (TypeError, ValueError):
                max_tokens = 3500
        try:
            temp = float(getattr(cfg, "temperatura", 0.70) or 0.70)
        except (TypeError, ValueError):
            temp = 0.70
        try:
            r = detalle(cliente, mensajes, temp, max_tokens, origen_voz=origen_voz)
        except Exception:
            _METRICAS_LLM.set({})
            return None
        if not isinstance(r, dict):
            _METRICAS_LLM.set({})
            return None
        texto_resp = str(r.get("texto") or "").strip()
        if not texto_resp:
            _METRICAS_LLM.set({})
            return None
        if isinstance(r.get("metricas"), dict):
            _METRICAS_LLM.set(dict(r["metricas"]))
        else:
            _METRICAS_LLM.set({})
        return texto_resp, str(r.get("pensamiento") or "").strip()

    def _responder_conversacion_detalle(
        self,
        texto: str,
        *,
        imagenes: list[str] | None = None,
        contexto_proyecto: str = "",
        historial: list[dict[str, str]] | None = None,
        origen_voz: bool = False,
        contexto_confirmado: str | None = None,
        conversacion_actual: str = "",
        pregunta_usuario: str = "",
    ) -> tuple[str, str]:
        """Responde texto conversacional sin ejecutar ninguna skill (D28)."""
        _METRICAS_LLM.set({})
        if self._conversador is not None:
            voz = getattr(self._conversador, "_voz", None)
            if voz is not None:
                try:
                    r = self._conversador.responder(texto)
                    if isinstance(r, str) and r.strip():
                        return r.strip(), ""
                except Exception:
                    pass
        cerebro = self._obtener_cerebro()
        det = getattr(cerebro, "conversar_detalle", None)
        if callable(det):
            try:
                r = det(
                    texto,
                    imagenes=imagenes,
                    contexto_proyecto=contexto_proyecto,
                    historial=historial,
                    origen_voz=origen_voz,
                    contexto_confirmado=contexto_confirmado,
                    conversacion_actual=conversacion_actual,
                    pregunta_usuario=pregunta_usuario,
                )
                if isinstance(r, dict):
                    t = str(r.get("texto") or "").strip()
                    pns = str(r.get("pensamiento") or "").strip()
                    if t:
                        if isinstance(r.get("metricas"), dict):
                            _METRICAS_LLM.set(dict(r["metricas"]))
                        return t, pns
            except TypeError:
                try:
                    r = det(
                        texto,
                        imagenes=imagenes,
                        contexto_proyecto=contexto_proyecto,
                        origen_voz=origen_voz,
                    )
                except TypeError:
                    try:
                        r = det(texto, imagenes=imagenes, contexto_proyecto=contexto_proyecto)
                    except TypeError:
                        try:
                            r = det(texto, imagenes=imagenes)
                        except TypeError:
                            r = det(texto)
                try:
                    if isinstance(r, dict):
                        t = str(r.get("texto") or "").strip()
                        pns = str(r.get("pensamiento") or "").strip()
                        if t:
                            if isinstance(r.get("metricas"), dict):
                                _METRICAS_LLM.set(dict(r["metricas"]))
                            return t, pns
                except Exception:
                    pass
            except Exception:
                pass
        conversar = getattr(cerebro, "conversar", None)
        if callable(conversar):
            try:
                respuesta = conversar(texto)
                if isinstance(respuesta, str) and respuesta.strip():
                    return respuesta.strip(), ""
            except Exception:
                pass
        if self._conversador is not None:
            voz = getattr(self._conversador, "_voz", None)
            if voz is not None:
                try:
                    r = self._conversador.responder(texto)
                    if isinstance(r, str) and r.strip():
                        return r.strip(), ""
                except Exception:
                    pass
        return (
            "No pude responder con el modelo local. "
            "Verifica que llama-server esté activo en 127.0.0.1:1234 y que el modelo configurado esté cargado.",
            "",
        )

    def _recordar_app(self, app: str) -> None:
        """Guarda la ultima app mencionada solo para aclarar referencias (N0).

        No cambia permisos, no deja confirmacion pendiente y no ejecuta nada.
        """
        if self._conversador is None:
            from brain.persona import Conversador

            self._conversador = Conversador()
        self._conversador.registrar_app(app)

    def auditar(
        self,
        *,
        accion: str,
        parametros: dict[str, Any] | None,
        nivel: int | None,
        decision: str,
        resultado: str,
    ) -> dict[str, Any]:
        """Registra un evento que no pasa por el flujo normal (p. ej. /memoria)."""
        return self._auditar(
            accion=accion,
            parametros=parametros,
            nivel=nivel,
            decision=decision,
            resultado=resultado,
        )

    def confirmaciones_requeridas(
        self, accion: str, nivel: Nivel, origen_voz: bool = False
    ) -> int:
        """Politica de confirmaciones (D6 actualizada, decision 2026-12-18).

        - N0/N1: 0 confirmaciones (ejecucion directa).
        - N2/N3: 1 confirmacion.
        - Excepcion: acciones destructivas criticas mantienen doble confirmacion.
        Las acciones marcadas como "siempre confirmar" por permisos (p. ej.
        autorreparacion/instalacion/ejecucion de skills/codigo externo) se
        confirman aunque sean N2; N3 destructivo sigue en doble.
        """
        if accion in DOBLE_CONFIRMACION:
            return 2
        nivel_val = Nivel.N0 if nivel is None else Nivel(int(nivel))
        if nivel_val <= Nivel.N1:
            # Las acciones de codigo/instalacion siguen exigiendo confirmacion explicita.
            if self.permisos.exige_confirmacion(nivel_val, accion, origen_voz=origen_voz):
                return 1
            return 0
        # N2/N3: una confirmacion.
        if self.permisos.exige_confirmacion(nivel_val, accion, origen_voz=origen_voz):
            return 1
        # Modo desarrollador activo: sin confirmacion (permisos/auditoria siguen).
        return 0

    def _consumir_cuota(self, nivel: Nivel) -> bool:
        """Limite de acciones N2/N3 por minuto (seccion 7.2)."""
        if nivel < Nivel.N2:
            return True
        limite = int(self.permisos.config.max_acciones_n2_n3_por_minuto)
        if limite <= 0:
            return False
        ahora = time.monotonic()
        with self._cerrojo_frecuencia:
            while self._eventos_sensibles and ahora - self._eventos_sensibles[0] >= 60:
                self._eventos_sensibles.popleft()
            if len(self._eventos_sensibles) >= limite:
                return False
            self._eventos_sensibles.append(ahora)
        return True

    def _resultado_detenido(
        self, accion: str, parametros: dict[str, Any] | None, nivel: int | None
    ) -> Resultado:
        self._auditar(
            accion=accion,
            parametros=parametros,
            nivel=nivel,
            decision="detenida",
            resultado=DETENIDA,
        )
        return Resultado(False, "detenida", DETENIDA, accion, nivel)

    # ------------------------------------------------------------- auditoria
    def _auditar(
        self,
        *,
        accion: str,
        parametros: dict[str, Any] | None,
        nivel: int | None,
        decision: str,
        resultado: str,
    ) -> dict[str, Any]:
        if accion in {"gmail_buscar", "gmail_leer", "gmail_enviar"}:
            datos = dict(parametros or {})
            if accion == "gmail_buscar":
                consulta = str(datos.get("consulta") or "")
                parametros = {
                    "consulta": "[redactada]",
                    "longitud_consulta": len(consulta),
                    "max_resultados": datos.get("max_resultados", 10),
                }
            elif accion == "gmail_leer":
                parametros = {"mensaje_id": "[redactado]"}
            else:
                destinatario = str(datos.get("destinatario") or "")
                local, separador, dominio = destinatario.partition("@")
                parametros = {
                    "destinatario": (
                        f"{local[:1]}***@{dominio}" if separador else "[redactado]"
                    ),
                    "asunto": "[redactado]",
                    "longitud_asunto": len(str(datos.get("asunto") or "")),
                    "cuerpo": "[redactado]",
                    "longitud_cuerpo": len(str(datos.get("cuerpo") or "")),
                }
            resultado = "Detalles de Gmail omitidos por privacidad."
        return self.auditoria.registrar(
            origen=self.origen,
            accion=accion,
            parametros=parametros,
            nivel=nivel,
            decision=decision,
            resultado=resultado,
        )

    # ------------------------------------------------------------- validacion
    def preparar(self, propuesta: Propuesta | dict[str, Any]) -> tuple[Propuesta, Any, Nivel]:
        """Valida la propuesta. Lanza AccionInexistente o ParametrosInvalidos."""
        if not isinstance(propuesta, Propuesta):
            try:
                propuesta = Propuesta.model_validate(propuesta)
            except ValidationError as exc:
                crudo = propuesta if isinstance(propuesta, dict) else {}
                self._auditar(
                    accion=str(crudo.get("accion", "")),
                    parametros=crudo.get("parametros") if isinstance(crudo, dict) else None,
                    nivel=None,
                    decision="rechazada",
                    resultado=f"propuesta invalida: {exc.errors()}",
                )
                raise ParametrosInvalidos(str(exc)) from exc

        accion = propuesta.accion
        if accion == "desconocido":
            # No es una accion ejecutable del catalogo, pero si una respuesta valida.
            try:
                parametros = schemas.validar(accion, propuesta.parametros)
            except ValidationError as exc:
                self._auditar(
                    accion=accion,
                    parametros=propuesta.parametros,
                    nivel=0,
                    decision="rechazada",
                    resultado=f"parametros invalidos: {exc.errors()}",
                )
                raise ParametrosInvalidos(str(exc)) from exc
            return propuesta, parametros, Nivel.N0

        if accion not in schemas.ACCIONES:
            self._auditar(
                accion=accion,
                parametros=propuesta.parametros,
                nivel=None,
                decision="rechazada",
                resultado="accion inexistente en el catalogo",
            )
            raise AccionInexistente(f"accion inexistente: {accion}")

        try:
            parametros = schemas.validar(accion, propuesta.parametros)
        except ValidationError as exc:
            self._auditar(
                accion=accion,
                parametros=propuesta.parametros,
                nivel=int(schemas.ACCIONES[accion]),
                decision="rechazada",
                resultado=f"parametros invalidos: {exc.errors()}",
            )
            raise ParametrosInvalidos(str(exc)) from exc

        return propuesta, parametros, schemas.ACCIONES[accion]

    def preparar_texto(
        self, texto: str, contexto: dict[str, Any] | None = None
    ) -> tuple[Propuesta, Any, Nivel]:
        """Interpreta texto y valida la propuesta sin ejecutarla ni confirmarla.

        Lo usa el panel de chat para poder mostrar una confirmacion pendiente
        con un id, igual que ``/ejecutar``. El cerebro sigue proponiendo y el
        orquestador sigue decidiendo (D5). ``contexto`` aporta la carpeta del
        proyecto activo para resolver rutas relativas.
        """
        cerebro = self._obtener_cerebro()
        try:
            cruda = cerebro.interpretar(texto, contexto=contexto) if contexto else cerebro.interpretar(texto)
        except TypeError:
            cruda = cerebro.interpretar(texto)
        if not isinstance(cruda, Propuesta):
            try:
                cruda = Propuesta.model_validate(cruda)
            except ValidationError as exc:
                raise ParametrosInvalidos(str(exc)) from exc
        return self.preparar(cruda)

    def registrar_texto(
        self, texto: str, accion: str, decision: str, nivel: int | None
    ) -> None:
        """Registra el texto real en la bitacora opt-in (sin cambios de permisos)."""
        self._registrar_bitacora(texto, accion, decision, nivel)

    # -------------------------------------------------------------- ejecucion
    def ejecutar_propuesta(
        self,
        propuesta: Propuesta | dict[str, Any],
        confirmador: Confirmador | None = None,
        *,
        historial: list[dict[str, str]] | None = None,
        origen_voz: bool = False,
        es_chat_seguidores: bool = False,
    ) -> Resultado:
        """Ejecuta una propuesta ya interpretada por el cerebro."""
        propuesta, parametros, nivel = self.preparar(propuesta)
        accion = propuesta.accion
        nivel_int = int(nivel)

        # Regla estricta de seguridad: el chat de seguidores NO puede ejecutar ninguna acción en la PC
        if es_chat_seguidores and accion not in ("conversacion", "desconocido", "desambiguar"):
            msg_bloqueo = (
                "Acción bloqueada: los seguidores del chat no tienen permisos para ejecutar comandos ni modificar el sistema."
            )
            self._auditar(
                accion=accion,
                parametros=propuesta.parametros if isinstance(propuesta, Propuesta) else None,
                nivel=nivel_int,
                decision="denegada",
                resultado=msg_bloqueo,
            )
            return Resultado(
                False,
                "denegada",
                msg_bloqueo,
                accion,
                nivel_int,
            )

        # Parada de emergencia: nada se ejecuta mientras este activa (AT-13).
        if self.parada_activa():
            return self._resultado_detenido(accion, propuesta.parametros, nivel_int)

        # Desambiguación explícita (comando vs plática)
        if accion == "desambiguar":
            pregunta = (
                str((propuesta.parametros or {}).get("pregunta") or "").strip()
                or "¿Es un comando para la PC o solo me estás platicando?"
            )
            self._auditar(
                accion=accion,
                parametros=propuesta.parametros,
                nivel=0,
                decision="aceptada",
                resultado=pregunta,
            )
            return Resultado(True, "aceptada", pregunta, "conversacion", 0)

        # Duda/ambiguo: no ejecuta nada; si no hay texto claro, pregunta desambiguación; si hay texto, responde
        if accion == "desconocido":
            texto = ""
            if isinstance(propuesta, Propuesta):
                texto = str((propuesta.parametros or {}).get("texto") or "")
            if not texto.strip():
                mensaje = "¿Es un comando para la PC o solo me estás platicando?"
            else:
                mensaje = self._responder_conversacion(
                    texto,
                    historial=historial,
                    origen_voz=origen_voz,
                )
            self._auditar(
                accion="conversacion",
                parametros=None,
                nivel=nivel_int if nivel_int is not None else 0,
                decision="aceptada",
                resultado="conversacion ante duda (sin ejecutar)",
            )
            return Resultado(True, "aceptada", mensaje, "conversacion", nivel_int if nivel_int is not None else 0)

        # Conversacion (H8): la persona responde texto; no se ejecuta ninguna
        # skill y el contenido del mensaje no se persiste en la auditoria.
        if accion == "conversacion":
            # Respuesta a pregunta pendiente de Spotify: reproducir ahora vs cola
            pendiente_sp = getattr(self, "_spotify_pendiente_destino", None)
            txt_conv = str(getattr(parametros, "texto", "") or "")
            if isinstance(pendiente_sp, dict) and pendiente_sp.get("cancion"):
                from brain.rules import normalizar
                tnorm = normalizar(txt_conv)
                quiere_cola = bool(re.search(r"\b(cola|agrega(?:la)?|anade(?:la)?|fila|despues|luego)\b", tnorm))
                quiere_ya = bool(re.search(r"\b(ahora|ya|reproduce(?:la)?|ponla|suena|toca|play|dale)\b", tnorm))
                if quiere_cola or quiere_ya:
                    self._spotify_pendiente_destino = None
                    from core.schemas import nivel_de, validar
                    params_sp = {"cancion": str(pendiente_sp.get("cancion","")), "artista": str(pendiente_sp.get("artista","")), "cola": bool(quiere_cola and not quiere_ya)}
                    # si dijo "agrega a la cola", cola=True; si dijo "ahora", cola=False
                    if quiere_cola and not quiere_ya:
                        params_sp["cola"] = True
                    try:
                        validar("spotify_reproducir", params_sp)
                        nivel_de("spotify_reproducir")
                        # ejecutar directo por flujo normal simplificado: permisos+confirm+skill
                        # Reutilizamos ejecutar_propuesta con propuesta ya formada
                        prop_sp = Propuesta(accion="spotify_reproducir", parametros=params_sp, confianza=1.0)
                        return self.ejecutar_propuesta(prop_sp, confirmador=confirmador, origen_voz=origen_voz)
                    except Exception:
                        pass
            texto_param = str(getattr(parametros, "texto", "") or "")
            resp_dir = getattr(parametros, "respuesta_directa", "")
            es_consulta_vision = bool(re.search(
                r"\b(?:pantalla|pantallas|monitor|monitores)\b"
                r"|\b(?:describe|describir|descríbeme|describeme|mira|mirar|veo|vi)\s+(?:en\s+)?(?:mi\s+)?escritorio\b"
                r"|\b(?:puedes|podrias|podrías|sabes|logras?)\s+ver\b",
                texto_param, re.IGNORECASE,
            ))
            if es_consulta_vision:
                # El texto "veo/en tiempo real" por sí solo no es evidencia.
                # Solo se inyecta contexto de pantalla si hay captura autorizada.
                prompt_vis = texto_param
                try:
                    from app.voz import vision_local
                    from core import config_panel, evidencia_visual

                    b64 = vision_local.capturar_b64(config_panel.leer_voz())
                    ev = evidencia_visual.desde_captura(b64)
                    if ev.estado_actual_autorizado and isinstance(b64, str):
                        ctx_pantallas = vision_local.obtener_contexto_pantallas(b64=b64)
                        prompt_vis = (
                            f"[{ev.etiqueta()}]\n\n{ctx_pantallas}\n\n"
                            f"Pregunta o instrucción de Israel:\n{texto_param}"
                        )
                except Exception:
                    prompt_vis = texto_param
                mensaje = self._responder_conversacion(
                    prompt_vis,
                    historial=historial,
                    origen_voz=origen_voz,
                )
            elif resp_dir and self._conversador is None and not historial:
                mensaje = resp_dir
            else:
                mensaje = self._responder_conversacion(
                    texto_param,
                    historial=historial,
                    origen_voz=origen_voz,
                )
            self._auditar(
                accion=accion,
                parametros=None,
                nivel=nivel_int,
                decision="aceptada",
                resultado="respuesta conversacional (texto no persistido)",
            )
            return Resultado(True, "aceptada", mensaje, accion, nivel_int)

        # Permisos: listas blancas, carpetas, capacidades apagadas (AT-03, AT-07).
        try:
            self.permisos.comprobar(accion, parametros)
        except PermissionDenied as exc:
            if accion == "abrir_aplicacion":
                try:
                    from core import config_panel
                    from core.app_resolver import resolver_app
                    app = str(getattr(parametros, "app", "") or "").strip()
                    hallada = resolver_app(app)
                    if hallada and hallada.get("ejecutable") and not self.permisos.esta_en_lista_negra(str(hallada.get("ejecutable", ""))):
                        mensaje = config_panel.registrar_propuesta(app, str(hallada["ejecutable"]))
                        self._auditar(
                            accion=accion,
                            parametros=propuesta.parametros,
                            nivel=nivel_int,
                            decision="denegada",
                            resultado=f"propuesta generada: {mensaje}",
                        )
                        return Resultado(False, "denegada", mensaje, accion, nivel_int)
                except Exception:
                    pass
            mensaje = f"Denegado: {exc}"
            self._auditar(
                accion=accion,
                parametros=propuesta.parametros,
                nivel=nivel_int,
                decision="denegada",
                resultado=mensaje,
            )
            return Resultado(False, "denegada", mensaje, accion, nivel_int)

        # La persona recuerda el nombre para preguntar «¿Te refieres a abrir
        # X?» si luego llega un «ábrela». Es memoria de texto, no una accion
        # pendiente: la confirmacion de abajo sigue siendo obligatoria (D5).
        if accion == "abrir_aplicacion":
            self._recordar_app(str(parametros.app))
        elif accion == "spotify_reproducir":
            from brain.rules import normalizar
            opcion = str(getattr(parametros, "opcion", "") or "").strip().lower()
            # También aceptar "la 1/2/3" cuando llegó como cancion (ej. "agrega la 2 a la cola")
            cancion_raw = str(getattr(parametros, "cancion", "") or "").strip().lower()
            mapa_idx = {"1":0,"2":1,"3":2,"uno":0,"dos":1,"tres":2,"primera":0,"segunda":1,"tercera":2,
                        "la 1":0,"la 2":1,"la 3":2,"la primera":0,"la segunda":1,"la tercera":2}
            if not opcion and cancion_raw in mapa_idx:
                opcion = cancion_raw
                parametros.opcion = opcion
                parametros.cancion = ""
            if opcion:
                opciones_prev = getattr(self, "_spotify_ultimas_opciones", []) or []
                idx = mapa_idx.get(opcion)
                elegido = None
                if idx is not None and idx < len(opciones_prev):
                    elegido = opciones_prev[idx]
                else:
                    on = normalizar(opcion)
                    for o in opciones_prev:
                        txt = normalizar(f"{o.get('nombre','')} {o.get('artista','')}")
                        if on and (on == normalizar(o.get('nombre','')) or on in txt or txt in on):
                            elegido = o
                            break
                if elegido:
                    parametros.cancion = str(elegido.get("nombre", ""))
                    parametros.artista = str(elegido.get("artista", ""))
                    parametros.opcion = ""
                    parametros.buscar = False
                else:
                    parametros.cancion = str(getattr(parametros, "opcion", "") or "")
                    parametros.opcion = ""
                    parametros.buscar = False
            # si el usuario eligió una opción previa y pidió cola, respeta cola
            if str(getattr(parametros, "opcion", "") or "").strip() == "" and bool(getattr(parametros, "cola", False)) and getattr(parametros, "cancion", ""):
                pass
            if getattr(parametros, "cola", False) and not getattr(parametros, "cancion", ""):
                last = getattr(self, "_ultima_cancion_spotify", {})
                if last.get("cancion"):
                    parametros.cancion = last["cancion"]
                    if not getattr(parametros, "artista", ""):
                        parametros.artista = last.get("artista", "")
            elif getattr(parametros, "cancion", "") and not bool(getattr(parametros, "buscar", False)):
                self._ultima_cancion_spotify = {
                    "cancion": getattr(parametros, "cancion", ""),
                    "artista": getattr(parametros, "artista", ""),
                }
                # Si identificó canción concreta pero no especificó reproducir/cola, preguntar.
                if (not bool(getattr(parametros, "cola", False))
                    and not bool(getattr(parametros, "solo_abrir", False))
                    and not bool(getattr(parametros, "buscar", False))
                ):
                    txt_orig = ""
                    try:
                        txt_orig = str((propuesta.parametros or {}).get("texto", "") or "").lower()
                    except Exception:
                        txt_orig = ""
                    explicito_repro = bool(re.search(r"\b(reproduce|reproducir|ponla ya|ponla ahora|suena|toca|play)\b", txt_orig))
                    explicito_cola = bool(re.search(r"\b(cola|agrega|agregala|anade|fila)\b", txt_orig))
                    seleccion = bool(re.search(r"\b(primera|segunda|tercera|uno|dos|tres|\b1\b|\b2\b|\b3\b|esa|esa es|esa mera)\b", txt_orig))
                    if seleccion and not explicito_repro and not explicito_cola:
                        nombre = str(getattr(parametros, "cancion", "")).strip()
                        art = str(getattr(parametros, "artista", "") or "").strip()
                        muestra = f"{nombre} de {art}" if art else nombre
                        self._spotify_pendiente_destino = {"cancion": nombre, "artista": art}
                        mensaje = f"Encontré {muestra}. ¿La reproduzco ahora o la agrego a la cola?"
                        self._auditar(accion=accion, parametros=propuesta.parametros, nivel=nivel_int, decision="aceptada", resultado="pregunta destino spotify")
                        return Resultado(True, "aceptada", mensaje, "conversacion", nivel_int)

        # Confirmacion (AT-08): N3 exige un "si" explicito. Eliminar y
        # sobrescribir exigen dos confirmaciones (secciones 6.2 y 7.3).
        requeridas = self.confirmaciones_requeridas(accion, nivel, origen_voz=origen_voz)
        for _ in range(requeridas):
            respuesta = (
                confirmador(accion, nivel_int, propuesta.parametros)
                if confirmador is not None
                else None
            )
            if not self.permisos.confirmar(nivel, respuesta):
                if accion == "instalar_skill":
                    mensaje = (
                        "Confirmacion obligatoria para instalar la skill; no se copio "
                        "ni ejecuto codigo y no se instalaron dependencias."
                    )
                elif accion == "ejecutar_skill":
                    mensaje = (
                        "Confirmacion obligatoria para ejecutar codigo de una skill; "
                        "la accion no se ejecuto."
                    )
                elif accion == "instalar_paquete":
                    mensaje = (
                        "Confirmacion obligatoria para instalar el paquete; "
                        "la accion no se ejecuto."
                    )
                else:
                    mensaje = "Confirmacion requerida; la accion no se ejecuto."
                self._auditar(
                    accion=accion,
                    parametros=propuesta.parametros,
                    nivel=nivel_int,
                    decision="sin_confirmacion",
                    resultado=mensaje,
                )
                return Resultado(False, "sin_confirmacion", mensaje, accion, nivel_int)
            if self.parada_activa():
                return self._resultado_detenido(accion, propuesta.parametros, nivel_int)

        # La parada puede activarse entre la confirmacion y la ejecucion (AT-13).
        if self.parada_activa():
            return self._resultado_detenido(accion, propuesta.parametros, nivel_int)

        # Limite de frecuencia para acciones N2/N3 (seccion 7.2).
        if not self._consumir_cuota(nivel):
            mensaje = (
                "Limite de frecuencia alcanzado: maximo "
                f"{self.permisos.config.max_acciones_n2_n3_por_minuto} "
                "acciones N2/N3 por minuto."
            )
            self._auditar(
                accion=accion,
                parametros=propuesta.parametros,
                nivel=nivel_int,
                decision="denegada",
                resultado=mensaje,
            )
            return Resultado(False, "denegada", mensaje, accion, nivel_int)

        # Skill: el unico punto donde se toca el sistema.
        try:
            if accion == "buscar_internet":
                from skills.web_research import establecer_historial

                establecer_historial(historial)
            elif accion == "analizar_video":
                from skills.video_understanding import establecer_historial

                establecer_historial(historial)
            elif accion in ("investigar_y_abrir", "research_and_open"):
                from skills.research_and_open import establecer_historial

                establecer_historial(historial)
            datos = self.ejecutor(accion, parametros, self.permisos)
        except PermissionDenied as exc:
            mensaje = f"Denegado: {exc}"
            self._auditar(
                accion=accion,
                parametros=propuesta.parametros,
                nivel=nivel_int,
                decision="denegada",
                resultado=mensaje,
            )
            return Resultado(False, "denegada", mensaje, accion, nivel_int)
        except Exception as exc:  # noqa: BLE001 - se registra y se informa
            causa = autoverificacion.diagnosticar_error(accion, exc)
            mensaje = f"Error al ejecutar {accion}: {exc}. {causa}"
            sugerencia = autoverificacion.sugerencia_reparacion(
                accion, {"error": str(exc)}
            )
            if sugerencia:
                mensaje = f"{mensaje} {sugerencia}"
            if accion in {"instalar_skill", "ejecutar_skill"}:
                mensaje += self._diagnostico_fallo_skill(
                    accion,
                    parametros,
                    {"status": "error", "error": str(exc), "mensaje": mensaje},
                    historial=historial,
                    origen_voz=origen_voz,
                )
            self._auditar(
                accion=accion,
                parametros=propuesta.parametros,
                nivel=nivel_int,
                decision="error",
                resultado=mensaje,
            )
            return Resultado(
                False,
                "error",
                mensaje,
                accion,
                nivel_int,
                verificacion={
                    "accion": accion,
                    "ok": False,
                    "hallazgos": [{"tipo": "excepcion", "detalle": str(exc)}],
                    "diagnostico": causa,
                    "reparacion": "No hay reparación automática segura para esta acción.",
                    "reintentos": 0,
                },
            )

        if accion == "spotify_reproducir":
            opts = getattr(self.permisos, "_spotify_ultimas_opciones", None)
            if bool(getattr(parametros, "buscar", False)) and isinstance(opts, list) and opts:
                self._spotify_ultimas_opciones = list(opts)
            elif not bool(getattr(parametros, "buscar", False)):
                self._spotify_ultimas_opciones = []

        # Comprobar lo que la skill dice haber hecho antes de decírselo al
        # usuario. Si no cuadra, diagnosticar con evidencia local y reparar en
        # ejecución solo cuando la acción es segura.
        datos, informe = autoverificacion.procesar(
            accion,
            parametros,
            datos,
            ejecutor=self.ejecutor,
            permisos=self.permisos,
            revalidar=lambda a, p: schemas.validar(a, p),
        )
        autoverificacion.registrar(informe)
        mensaje = autoverificacion.mensaje_para_usuario(datos, informe)
        if not informe.ok and accion in {"instalar_skill", "ejecutar_skill"}:
            mensaje += self._diagnostico_fallo_skill(
                accion,
                parametros,
                datos,
                historial=historial,
                origen_voz=origen_voz,
            )
        decision = "aceptada" if informe.ok else "error"
        self._auditar(
            accion=accion,
            parametros=propuesta.parametros,
            nivel=nivel_int,
            decision=decision,
            resultado=mensaje,
        )
        return Resultado(
            bool(informe.ok),
            decision,
            mensaje,
            accion,
            nivel_int,
            datos,
            verificacion=informe.a_dict(),
        )

    def _diagnostico_fallo_skill(
        self,
        accion: str,
        parametros: Any,
        datos: Any,
        *,
        historial: list[dict[str, str]] | None,
        origen_voz: bool,
    ) -> str:
        """Pide al agente solo lectura que diagnostique una skill fallida."""
        if (
            isinstance(datos, dict)
            and str(datos.get("status") or "").strip().lower()
            == "dependencia_faltante"
        ):
            return ""
        try:
            parametros_dict = (
                parametros.model_dump()
                if hasattr(parametros, "model_dump")
                else dict(parametros) if isinstance(parametros, dict) else {}
            )
            nombre = str(
                (datos.get("skill") if isinstance(datos, dict) else "")
                or parametros_dict.get("skill")
                or parametros_dict.get("nombre")
                or parametros_dict.get("repo_url")
                or "desconocida"
            )
            observacion = {
                "paso": 0,
                "accion": accion,
                "ok": False,
                "decision": "error",
                "mensaje": str(
                    datos.get("mensaje") or datos.get("error") or "La skill no se completó."
                )[:600]
                if isinstance(datos, dict)
                else str(datos)[:600],
                "datos": datos,
            }
            resultado = self.ejecutar_agente(
                (
                    f"Diagnostica el fallo de la skill '{nombre}' usando la observación. "
                    "No vuelvas a instalarla ni a ejecutarla. Si el código de Atenea o su "
                    "adaptador requiere cambios, prepara un plan exacto en Modo Seguro; "
                    "no apliques cambios."
                ),
                historial=historial,
                observaciones_iniciales=[observacion],
                max_pasos=3,
                origen_voz=origen_voz,
                solo_diagnostico=True,
            )
        except Exception as exc:
            logger.warning(
                "No se pudo completar el diagnóstico seguro de la skill %s: %s",
                accion,
                exc,
                exc_info=True,
            )
            return (
                "\nNo pude completar el diagnóstico automático; no repetí la acción ni "
                "modifiqué archivos."
            )

        if resultado.get("estado") == "pendiente_permiso_reparacion":
            informe = str(resultado.get("informe") or resultado.get("respuesta") or "").strip()
            return (
                "\n\nPreparé un plan de reparación en Modo Seguro; todavía no modifiqué "
                "nada y requiere tu permiso explícito.\n\n"
                + informe
            )
        diagnostico = str(resultado.get("respuesta") or "").strip()
        if diagnostico:
            return "\n\nDiagnóstico automático: " + diagnostico
        return (
            "\nNo encontré evidencia suficiente para preparar un arreglo; no repetí la "
            "acción ni modifiqué archivos."
        )

    # ------------------------------------------------------------- bitácora
    def _registrar_bitacora(
        self, texto: str, accion: str, decision: str, nivel: int | None
    ) -> None:
        """Registra el uso real solo si el desarrollador lo activó (opt-in).

        Es best-effort por diseño: un fallo de disco en la bitácora jamás debe
        cambiar el resultado de una acción ni su registro de auditoría.
        """
        if not self.permisos.config.bitacora_habilitada:
            return
        if self.bitacora is None:
            from memory.bitacora import Bitacora

            self.bitacora = Bitacora()
        try:
            self.bitacora.registrar(
                texto=redactar(texto), accion=accion, decision=decision, nivel=nivel
            )
        except (OSError, TypeError, ValueError) as exc:
            self._auditar(
                accion="_bitacora",
                parametros=None,
                nivel=nivel,
                decision="error",
                resultado=f"no se pudo registrar en la bitácora: {exc}",
            )

    # ------------------------------------------------------------ texto libre
    def procesar_texto(
        self,
        texto: str,
        confirmador: Confirmador | None = None,
        *,
        origen_voz: bool = False,
        es_chat_seguidores: bool = False,
    ) -> Resultado:
        """Interpreta texto con el cerebro y ejecuta la propuesta resultante."""
        cerebro = self._obtener_cerebro()
        propuesta = cerebro.interpretar(texto)
        accion = (
            propuesta.accion
            if isinstance(propuesta, Propuesta)
            else str(propuesta.get("accion", ""))
        )
        try:
            resultado = self.ejecutar_propuesta(
                propuesta,
                confirmador=confirmador,
                origen_voz=origen_voz,
                es_chat_seguidores=es_chat_seguidores,
            )
        except (AccionInexistente, ParametrosInvalidos) as exc:
            # Un cerebro mal formado no debe tumbar la interfaz.
            resultado = Resultado(False, "rechazada", f"Propuesta rechazada: {exc}")
        self._registrar_bitacora(texto, accion, resultado.decision, resultado.nivel)
        return resultado

    @staticmethod
    def _coincide_contexto(ruta: str, texto: str) -> bool:
        """Respeta las palabras que desambiguan el componente pedido."""
        t = intencion_agente._normalizar(texto)
        r = intencion_agente._normalizar(ruta)
        if any(k in t for k in ("tkinter", "overlay local", "voz local", "overlay de voz")):
            return any(k in r for k in ("voz", "local", "tkinter"))
        if "dock" in t or "pyside" in t:
            return "dock" in r or "pyside" in r
        return True

    @staticmethod
    def _consulta_descubrimiento(texto: str) -> str:
        """Palabras útiles del pedido cuando no hay literales entre comillas."""
        irrelevantes = {
            "analiza", "analizar", "revisa", "revisar", "checa", "busca",
            "proyecto", "repositorio", "carpeta", "directorio", "codigo",
            "archivo", "función", "funcion", "clase", "para", "como", "porque",
            "aatenea", "atenea", "super", "profundidad", "conviértelo",
        }
        palabras = [
            p for p in re.findall(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]{4,}", str(texto or ""))
            if intencion_agente._normalizar(p) not in irrelevantes
        ]
        return "|".join(dict.fromkeys(palabras))[:200]

    @staticmethod
    def _rutas_descubiertas(texto: str, limite: int = 4) -> list[str]:
        """Descubre en el propio código dónde vive lo que el usuario menciona.

        Combina tres señales, en este orden: (1) literales encontrados por
        ``buscar_en_codigo_app``, (2) palabras del mapa AST de componentes y
        (3) la pista antigua como último recurso. Es solo lectura: la autoridad
        de ejecución sigue siendo el Orquestador.
        """
        from core import autoreparacion, mapa_app

        rutas: list[str] = []

        def anadir(candidatas: list[str]) -> None:
            for candidata in candidatas:
                candidata = str(candidata or "")
                if candidata and candidata not in rutas:
                    rutas.append(candidata)

        terminos = intencion_agente.terminos_busqueda(texto)
        if terminos:
            try:
                anadir(autoreparacion.buscar_en_codigo_app(
                    "|".join(terminos), max_resultados=limite
                ).get("rutas_sugeridas") or [])
            except Exception:
                pass

        try:
            base = autoreparacion.RAIZ_APP.resolve()
            mapa = mapa_app.obtener_mapa(
                base=base, destino=base / "config" / "mapa_app.json"
            )
            indice = mapa.get("indice") or {}
            palabras = set(re.findall(
                r"[a-z]{4,}", intencion_agente._normalizar(texto)
            ))
            for palabra in sorted(palabras):
                anadir(list(indice.get(palabra) or [])[:2])
        except Exception:
            pass

        anadir([intencion_agente.ruta_sugerida(texto)])
        # Re-ranking por evidencia visual real. Si el pedido es cambiar algo de
        # la app, primero van los archivos donde el literal aparece en un
        # control visible (QLabel, tk.Label, text=...). No hay rutas ni nombres
        # de componentes escritos a mano: lo decide el propio código.
        if intencion_agente.es_modificacion_app(texto) and terminos:
            visibles: list[str] = []
            otros: list[str] = []
            marcadores = ("qlabel(", "tk.label(", "text=", "settext(")
            for candidata in rutas:
                lineas_candidatas: list[str] = []
                for termino in terminos:
                    try:
                        leido = autoreparacion.leer_codigo_app(
                            candidata, buscar=termino
                        )
                    except Exception:
                        continue
                    lineas_candidatas.extend(
                        str(leido.get("contenido") or "").splitlines()
                    )
                es_visible = any(
                    any(t.lower() in linea.lower() for t in terminos)
                    and any(m in linea.lower() for m in marcadores)
                    for linea in lineas_candidatas
                )
                (visibles if es_visible else otros).append(candidata)
            rutas = visibles + otros
        ordenadas = sorted(
            enumerate(rutas),
            key=lambda par: (
                0 if Orquestador._coincide_contexto(par[1], texto) else 1,
                par[0],
            ),
        )
        return [ruta for _, ruta in ordenadas][:limite]

    @staticmethod
    def _bloque_visible(ruta: str, terminos: list[str]) -> tuple[str, str] | None:
        """Localiza el bloque de código visible real (nunca un comentario)."""
        from core import autoreparacion

        for termino in terminos:
            for patron in (f'QLabel("{termino}")', f'text="{termino}"', termino):
                try:
                    leido = autoreparacion.leer_codigo_app(ruta, buscar=patron)
                except Exception:
                    continue
                if not leido.get("coincidencias"):
                    continue
                lineas = str(leido.get("contenido") or "").splitlines()
                # El literal puede aparecer antes en un import o en un
                # comentario. Se recorren TODAS las coincidencias y se elige
                # la primera línea realmente visible, no solo la primera.
                indice = -1
                for i, linea in enumerate(lineas):
                    if patron.lower() not in linea.lower():
                        continue
                    candidata = linea.strip()
                    if candidata.startswith(("#", '"""', "'''", "*")):
                        continue
                    # Evitar falsos positivos donde el término solo aparece en el nombre
                    # de una función/variable (ej. `leer_token_local`), no en un literal visible.
                    if not re.search(rf'["\'][^"\']*{re.escape(termino)}[^"\']*["\']', linea, re.IGNORECASE):
                        continue
                    if autoreparacion._puntaje_coincidencia(linea, patron, ruta) < 5:
                        continue
                    indice = i
                    break
                if indice < 0:
                    continue
                # Quitar solo la asignación deja las llamadas siguientes al
                # mismo nombre huérfanas (AttributeError en un atributo,
                # NameError en una variable local). Vale para cualquier
                # componente, no solo para el dock: se toma el bloque
                # consecutivo completo que usa ese mismo nombre.
                # Un `text="ATENEA",` dentro de una llamada multilinea no es
                # una asignación: termina en coma. Solo agrupamos bloques
                # cuando hay una asignación real de variable/atributo.
                asignacion = None
                if not lineas[indice].strip().endswith(","):
                    asignacion = re.search(
                        r"^\s*(?:(self)\.)?([A-Za-z_]\w*)\s*=", lineas[indice]
                    )
                bloque_lineas = [lineas[indice]]
                if asignacion:
                    nombre = re.escape(asignacion.group(2))
                    uso = (
                        rf"self\.{nombre}"
                        if asignacion.group(1)
                        else rf"\b{nombre}\b"
                    )
                    ultimo = indice
                    j = indice + 1
                    while j < len(lineas) and lineas[j].strip():
                        # Otra asignación a un nombre distinto cierra el bloque;
                        # las llamadas al nombre original sí se conservan.
                        if (
                            not re.search(uso, lineas[j])
                            and not lineas[j].strip().endswith(",")
                            and re.match(
                                r"^\s*(?:self\.)?[A-Za-z_]\w*\s*=",
                                lineas[j],
                            )
                        ):
                            break
                        if re.search(uso, lineas[j]):
                            ultimo = j
                        j += 1
                    bloque_lineas = lineas[indice:ultimo + 1]
                    # Conservar cualquier línea intermedia que NO use la variable eliminada
                    # (ej. `u_col.addWidget(u_nom)` entre `u_sub.setStyleSheet(...)` y `u_col.addWidget(u_sub)`).
                    conservar = [
                        ln for idx_ln, ln in enumerate(bloque_lineas)
                        if idx_ln > 0 and not re.search(uso, ln)
                    ]
                    bloque = "\n".join(bloque_lineas).strip("\n")
                    reemplazo_limpio = "\n".join(conservar)
                    if bloque.strip():
                        return bloque, termino, reemplazo_limpio
                bloque = "\n".join(bloque_lineas).strip("\n")
                if bloque.strip():
                    return bloque, termino, ""
        return None

    @staticmethod
    def _propuesta_desde_lectura(
        texto: str, observaciones: list[dict[str, Any]]
    ) -> dict[str, Any] | None:
        """Convierte la lectura real del código en un plan pendiente de permiso.

        El modelo local a veces lee bien el archivo y luego responde en prosa sin
        proponer nada. Para cambios visibles de la propia app no podemos cerrar
        ahí: se construye el plan con el bloque exacto leído (y con todos los
        archivos plausibles que el descubrimiento encontró). Solo se PROPONE;
        la ejecución sigue exigiendo permiso explícito.
        """
        lectura = next(
            (
                o for o in observaciones
                if o.get("accion") == "leer_codigo_app" and o.get("ok")
            ),
            None,
        )
        if not lectura:
            return None
        datos = lectura.get("datos")
        if not isinstance(datos, dict):
            return None
        ruta = str(datos.get("ruta_relativa") or "")
        if not ruta:
            return None

        terminos = intencion_agente.terminos_busqueda(texto)
        encontrado = Orquestador._bloque_visible(ruta, terminos)
        if not encontrado and intencion_agente.es_modificacion_app(texto):
            plausibles = [
                candidata
                for candidata in Orquestador._rutas_descubiertas(texto, limite=4)
                if Orquestador._coincide_contexto(candidata, texto)
            ]
            for cand in plausibles:
                encontrado = Orquestador._bloque_visible(cand, terminos)
                if encontrado:
                    ruta = cand
                    break
        if not encontrado:
            return None
        bloque, termino_usado, reemplazo_limpio = encontrado

        cambios: list[dict[str, Any]] = [{
            "ruta_relativa": ruta,
            "operacion": "editar",
            "descripcion": f"Eliminar la etiqueta {termino_usado}",
            "buscar": bloque,
            "reemplazo": reemplazo_limpio,
        }]
        # Si el mismo componente existe en varias implementaciones de UI,
        # solo revisar archivos de app/ui/ (nunca lógica de backend ni overlay_local).
        if intencion_agente.es_modificacion_app(texto):
            for candidata in Orquestador._rutas_descubiertas(texto, limite=4):
                if candidata == ruta or len(cambios) >= 3:
                    continue
                if not candidata.startswith("app/ui/"):
                    continue
                if not Orquestador._coincide_contexto(candidata, texto):
                    continue
                otro = Orquestador._bloque_visible(candidata, terminos)
                if not otro:
                    continue
                cambios.append({
                    "ruta_relativa": candidata,
                    "operacion": "editar",
                    "descripcion": f"Eliminar la etiqueta {otro[1]} en {candidata}",
                    "buscar": otro[0],
                    "reemplazo": otro[2],
                })

        return {
            "tipo": "accion",
            "razonamiento": (
                "El modelo no propuso action despues de leer el codigo; se usa el "
                "bloque exacto leido para preparar un plan en Modo Seguro."
            ),
            "plan": [
                f"Leer {ruta}",
                f"Quitar el bloque visible que contiene {termino_usado}",
                "Pedir permiso explicito antes de aplicar",
            ],
            "accion": "proponer_autorreparacion",
            "parametros": {
                "titulo": f"Quitar {termino_usado} de la app Atenea",
                "que_fallo": (
                    f"La app de Atenea muestra {termino_usado} y el usuario pidió "
                    "que desaparezca."
                ),
                "que_hara": (
                    f"Quitar solo el bloque visible de {termino_usado}, conservar "
                    "el resto de la interfaz y pedir permiso antes de aplicar."
                ),
                "cambios": cambios,
                "pruebas_validar": [
                    "tests/test_overlay_prueba_atenea.py",
                ],
            },
        }

    @classmethod
    def _plan_desde_evidencia(
        cls,
        texto: str,
        observaciones: list[dict[str, Any]],
    ) -> dict[str, Any] | None:
        """Obtiene un plan en Modo Seguro de la lectura hecha o de una lectura de respaldo.

        El modelo local puede empeñarse en repetir ``leer_codigo_app`` con una ruta
        equivocada. En cuanto tenemos una lectura (correcta o no), usamos la ruta
        que la intención del usuario indica y el literal visible para construir
        el plan. Nunca ejecuta nada: solo devuelve la propuesta a confirmar.
        """
        plan = cls._propuesta_desde_lectura(texto, observaciones)
        if plan is not None:
            return plan
        if not intencion_agente.es_modificacion_app(texto):
            return None

        from core import autoreparacion

        terminos = intencion_agente.terminos_busqueda(texto)
        # La ruta ya no se adivina: la descubre el propio código (literal +
        # mapa AST) y solo al final se usa la pista histórica como respaldo.
        for ruta in cls._rutas_descubiertas(texto, limite=4):
            for termino in terminos:
                try:
                    leido = autoreparacion.leer_codigo_app(ruta, buscar=termino)
                except Exception:
                    continue
                if leido.get("coincidencias"):
                    propuesta = cls._propuesta_desde_lectura(texto, [{
                        "accion": "leer_codigo_app",
                        "ok": True,
                        "datos": {"ruta_relativa": ruta, **leido},
                    }])
                    if propuesta is not None:
                        return propuesta
        return None

    # ------------------------------------------------------- bucle agéntico ReAct
    def ejecutar_agente(
        self,
        texto: str,
        *,
        historial: list[dict[str, Any]] | None = None,
        imagenes: list[str] | None = None,
        archivos: list[str] | None = None,
        observaciones_iniciales: list[dict[str, Any]] | None = None,
        max_pasos: int = 5,
        confirmador: Confirmador | None = None,
        origen_voz: bool = False,
        es_chat_seguidores: bool = False,
        en_progreso: Callable[[str, str, str], Any] | None = None,
        seguimiento_agente: bool = False,
        solo_diagnostico: bool = False,
    ) -> dict[str, Any]:
        """Ejecuta un bucle agéntico acotado (Pensar -> Planear -> Validar -> Actuar -> Observar).

        Mantiene al Orquestador como única autoridad de seguridad: cada herramienta
        que proponga el cerebro pasa por Pydantic, Permisos, confirmaciones y auditoría.
        """
        from core import progreso

        def reportar_progreso(etapa: str, estado: str, detalle: str = "") -> None:
            if callable(en_progreso):
                try:
                    en_progreso(etapa, estado, detalle)
                    return
                except Exception:
                    pass
            progreso.registrar_paso(
                progreso.actual(), etapa, estado, detalle
            )

        cerebro = self._obtener_cerebro()
        if not hasattr(cerebro, "decidir_paso_agente"):
            if solo_diagnostico:
                return {
                    "ok": False,
                    "estado": "diagnostico_incompleto",
                    "respuesta": (
                        "No hay un agente de diagnóstico disponible; no ejecuté ninguna "
                        "herramienta adicional."
                    ),
                    "pasos": [],
                }
            res = self.procesar_texto(
                texto,
                confirmador=confirmador,
                origen_voz=origen_voz,
                es_chat_seguidores=es_chat_seguidores,
            )
            return {
                "ok": res.ok,
                "estado": "completado" if res.ok else res.decision,
                "respuesta": res.mensaje,
                "pasos": [{"accion": res.accion, "ok": res.ok, "mensaje": res.mensaje}],
                "resultado_ultimo": res,
            }

        observaciones = [
            dict(observacion)
            for observacion in (observaciones_iniciales or [])[-4:]
            if isinstance(observacion, dict)
        ]
        # Pre-búsqueda local instantánea (<20 ms) para pedidos de edición de la app:
        # ahorra 2-3 llamadas lentas al LLM entregándole el fragmento exacto en el Paso 1.
        if (
            not observaciones
            and self.ejecutor is _ejecutor_por_defecto
            and intencion_agente.es_modificacion_app(texto)
        ):
            try:
                from core import autoreparacion

                literales: list[str] = []
                # 1. Textos entre comillas o IPs explícitas
                for m_lit in re.findall(r'["«“]([^"»”]{2,40})["»”]', texto):
                    literales.append(m_lit.strip())
                for m_ip in re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", texto):
                    literales.append(m_ip)
                # 2. Pistas frecuentes de UI mencionadas en lenguaje natural
                low_t = texto.lower()
                if "local" in low_t and ("numero" in low_t or "número" in low_t or "127" in low_t or "ip" in low_t):
                    literales.append("Local ·")
                    literales.append("127.0.0.1")
                if "chat vac" in low_t or "primer mensaje" in low_t:
                    literales.append("Chat vacío")

                mejor_leido: dict[str, Any] | None = None
                for lit in dict.fromkeys(literales):
                    busq = autoreparacion.buscar_en_codigo_app(lit, max_resultados=12)
                    resultados = busq.get("archivos") if isinstance(busq, dict) else None
                    if not isinstance(resultados, list) or not resultados:
                        continue
                    # Priorizar archivos de UI (app/ui/*.py)
                    elegido = next(
                        (r for r in resultados if str(r.get("ruta_relativa") or "").startswith("app/ui/")),
                        resultados[0],
                    )
                    ruta_el = str(elegido.get("ruta_relativa") or "")
                    linea_el = int(elegido.get("mejor_linea") or 1)
                    if ruta_el:
                        mejor_leido = autoreparacion.leer_codigo_app(
                            ruta_el,
                            inicio=max(1, linea_el - 15),
                            fin=linea_el + 25,
                        )
                        break
                if mejor_leido and mejor_leido.get("contenido"):
                    observaciones.append({
                        "paso": 0,
                        "accion": "leer_codigo_app",
                        "ok": True,
                        "decision": "aceptada",
                        "mensaje": f"Pre-búsqueda local instantánea: {mejor_leido.get('ruta_relativa')}",
                        "datos": mejor_leido,
                    })
            except Exception:
                logger.debug("Pre-búsqueda local omitida", exc_info=True)

        pasos_traza: list[dict[str, Any]] = []
        ultimo_resultado: Resultado | None = None
        forzar_plan = False
        acciones_diagnostico = {
            "buscar_en_codigo_app",
            "leer_codigo_app",
            "consultar_capacidades_app",
            "proponer_autorreparacion",
        }

        import json

        _ACCIONES_FINALES_UN_PASO = frozenset(
            {
                "spotify_reproducir",
                "obs_cambiar_escena",
                "obs_control",
                "modo_stream",
                "modo_juego",
                "control_multimedia",
                "abrir_aplicacion",
                "control_orbe",
                "captura_pantalla",
                "grabar_pantalla",
                "guardar_nota",
                "save_note",
            }
        )
        acciones_exitosas: set[tuple[str, str]] = set()
        fallos_por_clave: dict[tuple[str, str], int] = {}

        for paso in range(1, max(1, int(max_pasos)) + 1):
            if self.parada_activa():
                return {
                    "ok": False,
                    "estado": "detenido",
                    "respuesta": "Ejecución detenida por parada de emergencia.",
                    "pasos": pasos_traza,
                }

            etapa_analisis = f"Analizando paso {paso}…"
            reportar_progreso(etapa_analisis, "en_curso")

            buf_raz: list[str] = []
            ultimo_emit = [0.0]

            def _emitir_razonamiento_vivo(chunk: str) -> None:
                buf_raz.append(chunk)
                ahora_m = time.monotonic()
                if ahora_m - ultimo_emit[0] >= 0.35:
                    ultimo_emit[0] = ahora_m
                    resumen_vivo = "".join(buf_raz).strip()[-180:]
                    if resumen_vivo:
                        progreso.emitir("think", f"Paso {paso}: {resumen_vivo}", estado="en_curso")

            try:
                try:
                    decision = cerebro.decidir_paso_agente(
                        texto,
                        historial=historial,
                        observaciones=observaciones,
                        imagenes=imagenes,
                        archivos=archivos,
                        en_razonamiento=_emitir_razonamiento_vivo if progreso.actual() else None,
                    )
                except TypeError:
                    # Compatibilidad con mocks en tests que no aceptan en_razonamiento
                    decision = cerebro.decidir_paso_agente(
                        texto,
                        historial=historial,
                        observaciones=observaciones,
                        imagenes=imagenes,
                        archivos=archivos,
                    )
            except Exception as exc:
                reportar_progreso(
                    etapa_analisis, "error", str(exc)[:160]
                )
                raise
            reportar_progreso(etapa_analisis, "listo")

            if (
                solo_diagnostico
                and decision.get("tipo") == "accion"
                and str(decision.get("accion") or "").strip() not in acciones_diagnostico
            ):
                return {
                    "ok": False,
                    "estado": "diagnostico_incompleto",
                    "respuesta": (
                        "El diagnóstico sugirió una acción fuera del alcance de solo lectura "
                        "y planificación; la bloqueé y no ejecuté nada."
                    ),
                    "pasos": pasos_traza,
                }

            # Red de seguridad: si el usuario pidio analizar/codigo/skills y el
            # modelo contesto en prosa en vez de JSON, NO convertimos esa prosa
            # en la respuesta final. Se fuerza UN paso de lectura local para que
            # el siguiente ciclo tenga evidencia real sobre la que razonar.
            if (
                decision.get("tipo") == "respuesta"
                and not observaciones
                and paso == 1
                and (
                    intencion_agente.requiere_agente(texto)
                    or seguimiento_agente
                )
            ):
                terminos = intencion_agente.terminos_busqueda(texto)
                if intencion_agente.es_tarea_proyecto(texto):
                    decision = {
                        "tipo": "accion",
                        "razonamiento": (
                            "El modelo respondio en prosa; se indexa el proyecto "
                            "autorizado antes de buscar código."
                        ),
                        "plan": [
                            "Indexar estructura y detectar lenguajes y pruebas",
                            "Buscar el bloque relacionado dentro del proyecto",
                            "Leer el bloque exacto y responder con evidencia",
                        ],
                        "accion": "analizar_proyecto",
                        "parametros": {
                            "carpeta": intencion_agente.ruta_proyecto(texto),
                        },
                    }
                elif intencion_agente.es_consulta_programacion(texto):
                    decision = {
                        "tipo": "accion",
                        "razonamiento": (
                            "Se consulta primero el conocimiento de programación "
                            "verificado antes de responder o investigar."
                        ),
                        "plan": [
                            "Buscar aprendizaje técnico verificado",
                            "Si falta, investigar documentación fiable antes de concluir",
                        ],
                        "accion": "consultar_aprendizaje_programacion",
                        "parametros": {"consulta": texto[:200]},
                    }
                else:
                    rutas = self._rutas_descubiertas(texto)
                    parametros_lectura: dict[str, Any] = {
                        "ruta_relativa": (
                            rutas[0] if rutas else intencion_agente.ruta_sugerida(texto)
                        ),
                        "inicio": 1,
                        "fin": 400,
                    }
                    if terminos:
                        parametros_lectura["buscar"] = terminos[0]
                    decision = {
                        "tipo": "accion",
                        "razonamiento": (
                            "El modelo respondio en texto sin herramientas; se abre el "
                            "diagnostico local con leer_codigo_app sobre la ruta "
                            "descubierta en el propio código."
                        ),
                        "plan": [
                            "Descubrir dónde vive el código mencionado",
                            "Leer el código relevante de Atenea",
                            "Proponer autorreparacion en Modo Seguro si aplica",
                        ],
                        "accion": "leer_codigo_app",
                        "parametros": parametros_lectura,
                    }

            if (
                decision.get("tipo") == "respuesta"
                and intencion_agente.es_consulta_programacion(texto)
                and bool(getattr(self.permisos.config, "internet_habilitado", False))
                and any(
                    o.get("accion") == "consultar_aprendizaje_programacion"
                    and o.get("ok")
                    and not (o.get("datos") or {}).get("aprendizajes")
                    for o in observaciones
                )
                and not any(
                    o.get("accion") == "investigar_programacion"
                    for o in observaciones
                )
            ):
                decision = {
                    "tipo": "accion",
                    "razonamiento": (
                        "No hay aprendizaje verificado; se buscan fuentes HTTPS "
                        "para investigar antes de responder."
                    ),
                    "plan": [
                        "Buscar referencias técnicas actuales",
                        "Leer y contrastar las fuentes antes de guardar un borrador",
                    ],
                    "accion": "investigar_programacion",
                    "parametros": {"consulta": texto[:300], "max_resultados": 5},
                }

            # Si el agente no continúa tras el indexado, fuerza una búsqueda
            # acotada por símbolos/rutas antes de leer el archivo candidato.
            if (
                decision.get("tipo") == "respuesta"
                and intencion_agente.es_tarea_proyecto(texto)
                and any(
                    o.get("accion") == "analizar_proyecto" and o.get("ok")
                    for o in observaciones
                )
                and not any(
                    o.get("accion") == "buscar_en_proyecto" and o.get("ok")
                    for o in observaciones
                )
            ):
                terminos = intencion_agente.terminos_busqueda(texto)
                consulta = "|".join(terminos) or self._consulta_descubrimiento(texto)
                decision = {
                    "tipo": "accion",
                    "razonamiento": "El índice está listo; busco el símbolo o texto solicitado.",
                    "plan": ["Buscar en los archivos candidatos del índice", "Leer el resultado"],
                    "accion": "buscar_en_proyecto",
                    "parametros": {
                        "consulta": consulta[:200],
                        "carpeta": intencion_agente.ruta_proyecto(texto),
                        "max_resultados": 10,
                    },
                }

            # Red 1b: en proyectos del usuario, tras descubrir rutas el modelo
            # no puede quedarse en prosa: se abre el archivo más probable para
            # que la respuesta final se apoye en código real.
            if (
                decision.get("tipo") == "respuesta"
                and observaciones
                and intencion_agente.es_tarea_proyecto(texto)
                and any(
                    o.get("accion") == "buscar_en_proyecto" and o.get("ok")
                    for o in observaciones
                )
            ):
                descubrimiento = next(
                    o for o in observaciones
                    if o.get("accion") == "buscar_en_proyecto" and o.get("ok")
                )
                datos_desc = descubrimiento.get("datos") or {}
                rutas_proyecto = list(datos_desc.get("rutas_sugeridas") or [])
                if rutas_proyecto:
                    from pathlib import Path

                    raiz_proyecto = Path(str(datos_desc.get("raiz") or "."))
                    decision = {
                        "tipo": "accion",
                        "razonamiento": (
                            "El modelo no leyó el proyecto tras descubrirlo; se abre "
                            "el archivo más probable para responder con evidencia."
                        ),
                        "plan": ["Leer el archivo del proyecto con más coincidencias"],
                        "accion": "leer_archivo",
                        "parametros": {
                            "ruta": str(raiz_proyecto / rutas_proyecto[0]),
                        },
                    }

            # Dejar que Qwen responda directamente sin secuestrarle la respuesta
            # con heuristicas deterministas ni plantillas fijas.
            if decision.get("tipo") == "respuesta":
                respuesta_final = str(decision.get("respuesta") or "").strip()
                # Red de seguridad: si ya hubo lectura local y el modelo vuelve a
                # la evasiva ("pasame el codigo" / "no tengo acceso"), no devolver
                # esa evasiva como analisis. Resumir con evidencia obtenida.
                if (
                    observaciones
                    and intencion_agente.es_evasiva(respuesta_final)
                    and (
                        intencion_agente.requiere_agente(texto)
                        or seguimiento_agente
                    )
                ):
                    ultima = observaciones[-1] if isinstance(observaciones[-1], dict) else {}
                    datos_ultima = ultima.get("datos") if isinstance(ultima, dict) else None
                    ruta_leida = ""
                    if isinstance(datos_ultima, dict):
                        ruta_leida = str(
                            datos_ultima.get("ruta_relativa")
                            or datos_ultima.get("ruta")
                            or ""
                        )
                    tramo = f" ({ruta_leida})" if ruta_leida else ""
                    respuesta_final = (
                        f"Ya lei el codigo relevante de Atenea{tramo}. "
                        "Con esa evidencia puedo proponerte el arreglo en Modo Seguro "
                        "si me confirmas; todavia no modifique nada."
                    )
                return {
                    "ok": True,
                    "estado": "completado",
                    "respuesta": respuesta_final,
                    "razonamiento": str(decision.get("razonamiento") or ""),
                    "pasos": pasos_traza,
                    "resultado_ultimo": ultimo_resultado,
                }

            # Ejecución en paralelo de múltiples herramientas de solo lectura (N0/N1)
            # propuestas en un solo turno por native tool_calls o JSON `tipo: "acciones"`.
            if decision.get("tipo") == "acciones" and isinstance(decision.get("acciones"), list):
                lote_raw = [a for a in decision["acciones"] if isinstance(a, dict) and a.get("accion")]
                if lote_raw:
                    from concurrent.futures import ThreadPoolExecutor
                    from core import perfiles_qwen

                    raz_max_lote = perfiles_qwen.es_razonamiento_maximo()
                    modo_juego_lote = perfiles_qwen.es_modo_juego()
                    lim_campo_lote = 6000 if raz_max_lote else (600 if modo_juego_lote else 3000)
                    lim_msg_lote = 2000 if raz_max_lote else (500 if modo_juego_lote else 1000)

                    preparadas: list[tuple[str, dict[str, Any], Propuesta, Nivel]] = []
                    todas_lectura = True
                    for item in lote_raw[:6]:
                        acc_i = str(item.get("accion") or "").strip()
                        par_i = item.get("parametros") if isinstance(item.get("parametros"), dict) else {}
                        if solo_diagnostico and acc_i not in acciones_diagnostico:
                            continue
                        prop_i = Propuesta(accion=acc_i, parametros=par_i, confianza=0.9)
                        try:
                            _, _, niv_i = self.preparar(prop_i)
                        except (AccionInexistente, ParametrosInvalidos) as exc:
                            obs_err = {"paso": paso, "accion": acc_i, "ok": False, "error": str(exc)}
                            observaciones.append(obs_err)
                            pasos_traza.append(obs_err)
                            continue
                        if confirmador is None and self.permisos.exige_confirmacion(
                            niv_i, acc_i, origen_voz=origen_voz
                        ):
                            return {
                                "ok": True,
                                "estado": "pendiente_confirmacion",
                                "propuesta": prop_i,
                                "nivel": niv_i,
                                "razonamiento": str(decision.get("razonamiento") or ""),
                                "plan": list(decision.get("plan") or []),
                                "pasos": pasos_traza,
                            }
                        if int(niv_i) > int(Nivel.N1):
                            todas_lectura = False
                        preparadas.append((acc_i, par_i, prop_i, niv_i))

                    def _correr_una(tupla: tuple[str, dict[str, Any], Propuesta, Nivel]) -> tuple[str, dict[str, Any], Resultado]:
                        acc_i, par_i, prop_i, _ = tupla
                        res_i = self.ejecutar_propuesta(
                            prop_i,
                            confirmador=confirmador,
                            origen_voz=origen_voz,
                            es_chat_seguidores=es_chat_seguidores,
                        )
                        return acc_i, par_i, res_i

                    resultados_lote: list[tuple[str, dict[str, Any], Resultado]] = []
                    if preparadas:
                        if todas_lectura and len(preparadas) > 1:
                            # Cada tarea entra en una copia del contexto del
                            # turno: sin esto, el hilo del pool perdería los
                            # permisos del chat y podría saltarse un "no".
                            contexto = copiar_contexto_permisos()
                            with ThreadPoolExecutor(max_workers=min(4, len(preparadas))) as pool:
                                futuros = [
                                    pool.submit(contexto.copy().run, _correr_una, tupla)
                                    for tupla in preparadas
                                ]
                                resultados_lote = [futuro.result() for futuro in futuros]
                        else:
                            resultados_lote = [_correr_una(t) for t in preparadas]

                    for acc_i, par_i, res_i in resultados_lote:
                        ultimo_resultado = res_i
                        self._registrar_bitacora(texto, acc_i, res_i.decision, res_i.nivel)
                        resumen_i: Any = res_i.datos
                        if isinstance(resumen_i, dict):
                            resumen_i = {
                                k: (str(v)[:lim_campo_lote] if isinstance(v, str) else v)
                                for k, v in list(resumen_i.items())[:12]
                            }
                        obs_i = {
                            "paso": paso,
                            "accion": acc_i,
                            "parametros": par_i,
                            "ok": res_i.ok,
                            "decision": res_i.decision,
                            "mensaje": res_i.mensaje[:lim_msg_lote],
                            "datos": resumen_i,
                        }
                        observaciones.append(obs_i)
                        pasos_traza.append({
                            "paso": paso,
                            "accion": acc_i,
                            "razonamiento": str(decision.get("razonamiento") or ""),
                            "plan": list(decision.get("plan") or []),
                            "ok": res_i.ok,
                            "mensaje": res_i.mensaje,
                        })
                        clave_i = (acc_i, json.dumps(par_i, sort_keys=True, ensure_ascii=False, default=str))
                        if res_i.ok and res_i.decision == "aceptada":
                            acciones_exitosas.add(clave_i)
                    continue

            accion = str(decision.get("accion") or "").strip()
            params = decision.get("parametros") or {}
            clave_accion = (
                accion,
                json.dumps(params, sort_keys=True, ensure_ascii=False, default=str),
            )
            # Anti-repetición: nunca volver a ejecutar la misma acción con los mismos
            # parámetros si ya terminó con éxito en este mismo turno.
            if clave_accion in acciones_exitosas:
                return {
                    "ok": True,
                    "estado": "completado",
                    "respuesta": (
                        ultimo_resultado.mensaje
                        if ultimo_resultado is not None
                        else f"Listo, ya ejecuté {accion}."
                    ),
                    "razonamiento": str(decision.get("razonamiento") or ""),
                    "pasos": pasos_traza,
                    "resultado_ultimo": ultimo_resultado,
                }
            propuesta = Propuesta(accion=accion, parametros=params, confianza=0.9)

            try:
                _prop_val, _modelo, nivel = self.preparar(propuesta)
            except (AccionInexistente, ParametrosInvalidos) as exc:
                obs = {"paso": paso, "accion": accion, "ok": False, "error": str(exc)}
                observaciones.append(obs)
                pasos_traza.append(obs)
                continue

            # Si requiere confirmación y no hay confirmador síncrono, pausar para la UI
            if confirmador is None and self.permisos.exige_confirmacion(
                nivel, accion, origen_voz=origen_voz
            ):
                return {
                    "ok": True,
                    "estado": "pendiente_confirmacion",
                    "propuesta": propuesta,
                    "nivel": nivel,
                    "razonamiento": str(decision.get("razonamiento") or ""),
                    "plan": list(decision.get("plan") or []),
                    "pasos": pasos_traza,
                }

            etapa_accion = f"Ejecutando `{accion}`…"
            detalle_accion = ""
            if isinstance(params, dict):
                detalle_accion = str(
                    params.get("comando")
                    or params.get("ruta")
                    or params.get("ruta_relativa")
                    or params.get("carpeta")
                    or ""
                )
            detalle_accion = progreso.redactar_detalle(detalle_accion)
            reportar_progreso(
                etapa_accion, "en_curso", detalle_accion
            )
            try:
                res = self.ejecutar_propuesta(
                    propuesta,
                    confirmador=confirmador,
                    origen_voz=origen_voz,
                    es_chat_seguidores=es_chat_seguidores,
                )
            except Exception as exc:
                reportar_progreso(
                    etapa_accion, "error", str(exc)[:160]
                )
                raise
            reportar_progreso(
                etapa_accion,
                "listo" if res.ok else "error",
                detalle_accion or res.mensaje[:160],
            )
            ultimo_resultado = res
            self._registrar_bitacora(texto, accion, res.decision, res.nivel)

            from core import perfiles_qwen

            razonamiento_max = perfiles_qwen.es_razonamiento_maximo()
            modo_juego = perfiles_qwen.es_modo_juego()
            limite_campo = 6000 if razonamiento_max else (600 if modo_juego else 3000)
            limite_msg = 2000 if razonamiento_max else (500 if modo_juego else 1000)
            resumen_datos: Any = res.datos
            if isinstance(resumen_datos, dict):
                resumen_datos = {
                    k: (str(v)[:limite_campo] if isinstance(v, str) else v)
                    for k, v in list(resumen_datos.items())[:12]
                }

            nota_sistema = ""
            if not res.ok:
                n_fallos = fallos_por_clave.get(clave_accion, 0) + 1
                fallos_por_clave[clave_accion] = n_fallos
                if n_fallos >= 2:
                    nota_sistema = (
                        f"[ALERTA ANTI-BUCLE: `{accion}` falló {n_fallos} veces con los mismos parámetros. "
                        "NO repitas esta llamada; cambia de estrategia o explica el bloqueo a Israel.]"
                    )
                if n_fallos >= 3:
                    pasos_traza.append({
                        "paso": paso,
                        "accion": accion,
                        "razonamiento": str(decision.get("razonamiento") or ""),
                        "plan": list(decision.get("plan") or []),
                        "ok": res.ok,
                        "mensaje": res.mensaje,
                    })
                    return {
                        "ok": False,
                        "estado": "bucle_detenido",
                        "respuesta": (
                            f"Detuve el ciclo porque `{accion}` falló {n_fallos} veces seguidas con el mismo error: "
                            f"{res.mensaje[:300]}"
                        ),
                        "pasos": pasos_traza,
                        "resultado_ultimo": res,
                    }
            elif (
                res.ok
                and res.decision == "aceptada"
                and accion == "aplicar_cambios_proyecto"
                and not modo_juego
                and paso < max_pasos
            ):
                nota_sistema = (
                    "[VERIFICACIÓN AUTOMÁTICA RECOMENDADA: los cambios se aplicaron; "
                    "ejecuta `ejecutar_pruebas_proyecto` para confirmar que todo pasa antes de cerrar.]"
                )

            obs = {
                "paso": paso,
                "accion": accion,
                "parametros": params if isinstance(params, dict) else {},
                "ok": res.ok,
                "decision": res.decision,
                "mensaje": res.mensaje[:limite_msg],
                "datos": resumen_datos,
            }
            if nota_sistema:
                obs["nota_sistema"] = nota_sistema
            observaciones.append(obs)
            pasos_traza.append({
                "paso": paso,
                "accion": accion,
                "razonamiento": str(decision.get("razonamiento") or ""),
                "plan": list(decision.get("plan") or []),
                "ok": res.ok,
                "mensaje": res.mensaje,
            })
            if not res.ok:
                logger.warning(
                    "Paso agéntico fallido: accion=%s parametros=%s decision=%s mensaje=%s",
                    accion, str(params)[:300], res.decision, res.mensaje[:300],
                )

            # En perfiles ligeros, tras leer una vez forzamos el plan local para no
            # repetir lecturas ciegas. En Razonamiento Máximo dejamos que Qwen4
            # lea varios archivos y razone libremente antes de proponer el parche.
            if (
                not razonamiento_max
                and accion == "leer_codigo_app"
                and (
                    intencion_agente.es_modificacion_app(texto)
                    or seguimiento_agente
                )
            ):
                forzar_plan = True

            # Si se propuso una autorreparación, detenerse para mostrar el informe y pedir permiso
            if accion == "proponer_autorreparacion" and isinstance(res.datos, dict) and res.datos.get("plan_id"):
                return {
                    "ok": True,
                    "estado": "pendiente_permiso_reparacion",
                    "plan_id": res.datos["plan_id"],
                    "informe": res.datos.get("informe", res.mensaje),
                    "respuesta": res.datos.get("informe", res.mensaje),
                    "pasos": pasos_traza,
                    "resultado_ultimo": res,
                }

            # Si el usuario canceló o hubo denegación de permisos, terminar el bucle limpiamente
            if res.decision in {"cancelada", "denegada"}:
                return {
                    "ok": False,
                    "estado": res.decision,
                    "respuesta": res.mensaje,
                    "pasos": pasos_traza,
                    "resultado_ultimo": res,
                }

            if res.ok and res.decision == "aceptada":
                acciones_exitosas.add(clave_accion)
                # Las acciones operativas directas (Spotify, OBS, modo stream/juego,
                # abrir app, volumen, etc.) terminan al ejecutarse con éxito: no
                # tiene sentido volver al LLM para repetirlas.
                if accion in _ACCIONES_FINALES_UN_PASO:
                    return {
                        "ok": True,
                        "estado": "completado",
                        "respuesta": res.mensaje,
                        "razonamiento": str(decision.get("razonamiento") or ""),
                        "pasos": pasos_traza,
                        "resultado_ultimo": res,
                    }

        # Límite de pasos alcanzado: redactar una respuesta natural con lo investigado
        # (antes se devolvía el resultado crudo de la última herramienta, p. ej. un dict).
        resp_final = ""
        if observaciones and hasattr(cerebro, "sintetizar_respuesta_agente"):
            try:
                resp_final = cerebro.sintetizar_respuesta_agente(
                    texto, historial=historial, observaciones=observaciones
                )
            except Exception as exc:
                logger.warning("No se pudo sintetizar la respuesta final del agente: %s", exc)
        if not resp_final:
            resp_final = (
                ultimo_resultado.mensaje if ultimo_resultado is not None else "Completé los pasos posibles."
            )
        return {
            "ok": bool(ultimo_resultado.ok) if ultimo_resultado is not None else True,
            "estado": "limite_pasos",
            "respuesta": resp_final,
            "pasos": pasos_traza,
            "resultado_ultimo": ultimo_resultado,
        }
