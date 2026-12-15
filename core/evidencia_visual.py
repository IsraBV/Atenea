"""Autoridad única para decidir si Atenea tiene imagen visual utilizable.

Antes, varias rutas distintas decidían por su cuenta si había "visión":
la presence de un string en el texto, un keyframe en caché, un panel abierto
o una imagen vieja en el historial. Eso permitía que Atenea describiera el
escritorio aunque no hubiera captura ni monitor compartido.

Aquí la decisión es una sola y explicita:

* ``adjunta``: el usuario pegó/subió una imagen en este turno. Sirve para
  describir **esa imagen**, nunca para afirmar el estado actual del monitor.
* ``captura`` / ``stream``: imagen tomada por el capturador local. Solo cuenta
  como estado en vivo si hay al menos un monitor en verde y no ha caducado.
* ``camara``: fotograma de la cámara trasera del teléfono (Ojos de Atenea).
  Cuenta como estado en vivo mientras el usuario tenga los ojos activos y el
  fotograma sea reciente; no depende de los monitores de la PC.
* ``ninguna``: no hay evidencia; Atenea debe decir con naturalidad que no ve.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

# Una captura de pantalla debe sobrevivir al propio análisis OCR/visión del turno (10-25s).
TTL_CAPTURA_S = 45.0

_ORIGENES = frozenset({"adjunta", "captura", "stream", "camara", "ninguna"})


@dataclass(frozen=True)
class EvidenciaVisual:
    """Imagen disponible en este turno y contexto en que fue obtenida."""

    b64: str | None = None
    timestamp: float = 0.0
    monitores_autorizados: tuple[int, ...] = ()
    origen: str = "ninguna"

    @property
    def edad_s(self) -> float:
        return max(0.0, time.time() - float(self.timestamp or 0.0))

    @property
    def hay_imagen(self) -> bool:
        return bool(self.b64) and self.origen in {"adjunta", "captura", "stream", "camara"}

    @property
    def fresca_y_autorizada(self) -> bool:
        """Hay una imagen que el modelo puede mirar en este turno."""
        if not self.hay_imagen:
            return False
        # La imagen pegada es un dato que el usuario entregó ahora; sigue siendo
        # válida como imagen aunque pasen unos segundos mientras responde.
        if self.origen == "adjunta":
            return True
        # Los ojos del teléfono son un permiso explícito del usuario: no exigimos
        # monitores de la PC, solo que el fotograma siga siendo reciente.
        if self.origen == "camara":
            return self.edad_s <= TTL_CAPTURA_S
        return self.edad_s <= TTL_CAPTURA_S and bool(self.monitores_autorizados)

    @property
    def estado_actual_autorizado(self) -> bool:
        """Solo esto autoriza a decir 'veo tu pantalla en este momento'."""
        return (
            self.hay_imagen
            and self.origen in {"captura", "stream", "camara"}
            and self.edad_s <= TTL_CAPTURA_S
            and (bool(self.monitores_autorizados) or self.origen == "camara")
        )

    def etiqueta(self) -> str:
        if not self.fresca_y_autorizada:
            return "SIN EVIDENCIA VISUAL"
        if self.origen == "camara":
            return f"CÁMARA DEL TELÉFONO EN VIVO - hace {int(self.edad_s)}s"
        if self.estado_actual_autorizado:
            return (
                f"CAPTURA FRESCA AUTORIZADA - hace {int(self.edad_s)}s - "
                f"origen={self.origen} - monitores={list(self.monitores_autorizados)}"
            )
        return f"IMAGEN ADJUNTA POR ISRAEL - hace {int(self.edad_s)}s"


def _monitores_visibles() -> tuple[int, ...]:
    try:
        from app.voz import vision_local

        return tuple(sorted(int(i) for i in vision_local.cargar_monitores_visibles()))
    except Exception:
        return ()


def desde_adjuntas(imagenes: list[str] | None, *, origen: str = "adjunta") -> EvidenciaVisual:
    """Construye evidencia a partir de data URLs enviadas por /chat."""
    limpias = [
        img for img in (imagenes or [])
        if isinstance(img, str) and img.startswith("data:image/")
    ]
    if not limpias:
        return EvidenciaVisual()
    origen = origen if origen in {"adjunta", "stream"} else "adjunta"
    return EvidenciaVisual(
        b64=limpias[0],
        timestamp=time.time(),
        monitores_autorizados=_monitores_visibles() if origen == "stream" else (),
        origen=origen,
    )


def desde_captura(b64: str | None) -> EvidenciaVisual:
    """Construye evidencia a partir de una captura local recién tomada.

    Acepta tanto data URLs (``data:image/...``) como base64 crudo devuelto por
    ``vision_local.capturar_b64``.
    """
    if not isinstance(b64, str) or not b64.strip():
        return EvidenciaVisual()
    limpio = b64.strip()
    data_url = limpio if limpio.startswith("data:image/") else f"data:image/jpeg;base64,{limpio}"
    # Se leen los monitores DESPUÉS de capturar para no usar un permiso caducado.
    visibles = _monitores_visibles()
    if not visibles:
        return EvidenciaVisual()
    return EvidenciaVisual(
        b64=data_url,
        timestamp=time.time(),
        monitores_autorizados=visibles,
        origen="captura",
    )


def desde_camara(b64: str | None) -> EvidenciaVisual:
    """Construye evidencia a partir de un fotograma de los Ojos de Atenea.

    La cámara del teléfono es un permiso explícito del usuario, así que no
    depende de que haya monitores marcados en verde.
    """
    if not isinstance(b64, str) or not b64.strip():
        return EvidenciaVisual()
    limpio = b64.strip()
    data_url = limpio if limpio.startswith("data:image/") else f"data:image/jpeg;base64,{limpio}"
    return EvidenciaVisual(
        b64=data_url,
        timestamp=time.time(),
        monitores_autorizados=(),
        origen="camara",
    )


def sin_evidencia() -> EvidenciaVisual:
    return EvidenciaVisual()


__all__ = [
    "EvidenciaVisual",
    "TTL_CAPTURA_S",
    "desde_adjuntas",
    "desde_camara",
    "desde_captura",
    "sin_evidencia",
]
