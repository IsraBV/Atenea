"""Orquestador: unico componente con autoridad para ejecutar acciones.

Flujo (seccion 5.1 del Documento Maestro V5.0):
    propuesta -> validar esquema -> decidir nivel -> permisos -> confirmar
    -> skill -> resultado -> registro de auditoria.

El cerebro nunca ejecuta. La confianza de la propuesta nunca autoriza nada.
"""
from __future__ import annotations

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
from core.permissions import Permisos, PermissionDenied
from core.schemas import Nivel, Propuesta
from memory.bitacora import redactar

DETENIDA = "Parada de emergencia activa; la accion no se ejecuto."
DOBLE_CONFIRMACION = {"eliminar_archivo", "sobrescribir_archivo"}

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
        """N3 destructivo exige doble confirmacion (secciones 6.2 y 7.3)."""
        if not self.permisos.exige_confirmacion(nivel, accion, origen_voz=origen_voz):
            return 0
        if nivel == Nivel.N3 and accion in DOBLE_CONFIRMACION:
            return 2
        return 1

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

    def preparar_texto(self, texto: str) -> tuple[Propuesta, Any, Nivel]:
        """Interpreta texto y valida la propuesta sin ejecutarla ni confirmarla.

        Lo usa el panel de chat para poder mostrar una confirmacion pendiente
        con un id, igual que ``/ejecutar``. El cerebro sigue proponiendo y el
        orquestador sigue decidiendo (D5).
        """
        cerebro = self._obtener_cerebro()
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

    # ------------------------------------------------------- bucle agéntico ReAct
    def ejecutar_agente(
        self,
        texto: str,
        *,
        historial: list[dict[str, Any]] | None = None,
        imagenes: list[str] | None = None,
        archivos: list[str] | None = None,
        max_pasos: int = 5,
        confirmador: Confirmador | None = None,
        origen_voz: bool = False,
        es_chat_seguidores: bool = False,
        en_progreso: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        """Ejecuta un bucle agéntico acotado (Pensar -> Planear -> Validar -> Actuar -> Observar).

        Mantiene al Orquestador como única autoridad de seguridad: cada herramienta
        que proponga el cerebro pasa por Pydantic, Permisos, confirmaciones y auditoría.
        """
        cerebro = self._obtener_cerebro()
        if not hasattr(cerebro, "decidir_paso_agente"):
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

        observaciones: list[dict[str, Any]] = []
        pasos_traza: list[dict[str, Any]] = []
        ultimo_resultado: Resultado | None = None

        for paso in range(1, max(1, int(max_pasos)) + 1):
            if self.parada_activa():
                return {
                    "ok": False,
                    "estado": "detenido",
                    "respuesta": "Ejecución detenida por parada de emergencia.",
                    "pasos": pasos_traza,
                }

            if callable(en_progreso):
                try:
                    en_progreso(f"Analizando paso {paso}…")
                except Exception:
                    pass

            decision = cerebro.decidir_paso_agente(
                texto,
                historial=historial,
                observaciones=observaciones,
                imagenes=imagenes,
                archivos=archivos,
            )

            # Red de seguridad: si el usuario pidio analizar/codigo/skills y el
            # modelo contesto en prosa en vez de JSON, NO convertimos esa prosa
            # en la respuesta final. Se fuerza UN paso de lectura local para que
            # el siguiente ciclo tenga evidencia real sobre la que razonar.
            if (
                decision.get("tipo") == "respuesta"
                and not observaciones
                and paso == 1
                and intencion_agente.requiere_agente(texto)
            ):
                decision = {
                    "tipo": "accion",
                    "razonamiento": (
                        "El modelo respondio en texto sin herramientas; se abre el "
                        "diagnostico local con leer_codigo_app."
                    ),
                    "plan": [
                        "Leer el codigo relevante de Atenea",
                        "Proponer autorreparacion en Modo Seguro si aplica",
                    ],
                    "accion": "leer_codigo_app",
                    "parametros": {
                        "ruta_relativa": intencion_agente.ruta_sugerida(texto),
                        "inicio": 1,
                        "fin": 160,
                    },
                }

            if decision.get("tipo") == "respuesta":
                respuesta_final = str(decision.get("respuesta") or "").strip()
                # Si ya leimos codigo local y el modelo vuelve a la evasiva, no
                # devolvemos esa evasiva como si fuera un analisis: resumimos la
                # evidencia real obtenida en el paso anterior.
                if (
                    observaciones
                    and intencion_agente.requiere_agente(texto)
                    and intencion_agente.es_evasiva(respuesta_final)
                ):
                    ultima = observaciones[-1]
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
                        f"Ya leí el código relevante de Atenea{tramo}. "
                        "Con esa evidencia puedo proponer el arreglo en Modo Seguro "
                        "si me confirmas; todavía no modifiqué nada."
                    )
                return {
                    "ok": True,
                    "estado": "completado",
                    "respuesta": respuesta_final,
                    "razonamiento": str(decision.get("razonamiento") or ""),
                    "pasos": pasos_traza,
                    "resultado_ultimo": ultimo_resultado,
                }

            accion = str(decision.get("accion") or "").strip()
            params = decision.get("parametros") or {}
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

            if callable(en_progreso):
                try:
                    en_progreso(f"Ejecutando `{accion}`…")
                except Exception:
                    pass

            res = self.ejecutar_propuesta(
                propuesta,
                confirmador=confirmador,
                origen_voz=origen_voz,
                es_chat_seguidores=es_chat_seguidores,
            )
            ultimo_resultado = res
            self._registrar_bitacora(texto, accion, res.decision, res.nivel)

            resumen_datos: Any = res.datos
            if isinstance(resumen_datos, dict):
                resumen_datos = {
                    k: (str(v)[:600] if isinstance(v, str) else v)
                    for k, v in list(resumen_datos.items())[:12]
                }

            obs = {
                "paso": paso,
                "accion": accion,
                "ok": res.ok,
                "decision": res.decision,
                "mensaje": res.mensaje[:500],
                "datos": resumen_datos,
            }
            observaciones.append(obs)
            pasos_traza.append({
                "paso": paso,
                "accion": accion,
                "razonamiento": str(decision.get("razonamiento") or ""),
                "plan": list(decision.get("plan") or []),
                "ok": res.ok,
                "mensaje": res.mensaje,
            })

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

        # Límite de pasos alcanzado: resumir el último resultado
        resp_final = ultimo_resultado.mensaje if ultimo_resultado is not None else "Completé los pasos posibles."
        return {
            "ok": bool(ultimo_resultado.ok) if ultimo_resultado is not None else True,
            "estado": "limite_pasos",
            "respuesta": resp_final,
            "pasos": pasos_traza,
            "resultado_ultimo": ultimo_resultado,
        }
