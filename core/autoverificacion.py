"""Autoverificación local de las acciones de Atenea.

Después de ejecutar una skill se comprueban postcondiciones observables: los
archivos que la acción dice haber creado existen y no están vacíos, los flags
que afirma son coherentes y el visor que dice haber abierto dejó constancia en
la ventana nativa. Si algo no cuadra se reúne evidencia local (error de la
skill, bitácora de errores del servidor y auditoría), se deduce una causa y se
intenta una reparación segura en ejecución: normalizar parámetros y repetir la
acción una sola vez, o reenviar la apertura del visor por el relevo local.

Nunca edita código, reinicia servicios ni toca Discord/voz. Las acciones
potencialmente destructivas o arbitrarias no se reintentan.
"""
from __future__ import annotations

import os
import re
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from core.audit_log import RegistroAuditoria

# Claves cuyo valor se sabe que es una ruta de artefacto.
CLAVES_RUTA = {
    "ruta", "ruta_archivo", "ruta_salida", "ruta_destino", "destino",
    "archivo", "archivo_salida", "destino_tex", "destino_pdf", "ruta_pdf",
    "ruta_tex", "ruta_imagen", "ruta_audio", "ruta_video",
}

# Solo se reintentan acciones idempotentes o de creación, nunca destructivas,
# arbitrarias, de red, de voz ni de configuración del sistema.
REPARABLES = {
    "generar_modelo_3d",
    "captura_pantalla",
    "convertir_documentos",
    "crear_documento",
    "guardar_nota",
    "save_note",
    "abrir_pestanas",
    "open_tabs",
    "investigar_y_abrir",
    "research_and_open",
    "control_orbe",
    "listar_archivos",
    "leer_archivo",
    "consultar_hora",
    "consultar_ram",
    "consultar_recursos",
    "consultar_memoria_usuario",
}

# Acciones de solo lectura: el contenido devuelto puede contener rutas de
# código que no son artefactos creados. Verificarlas como si lo fueran daba un
# falso "no existe" y tumbaba el diagnóstico del bucle agéntico.
_SIN_VERIFICAR_RUTAS = {
    "buscar_en_codigo_app",
    "buscar_en_proyecto",
    "analizar_proyecto",
    "leer_codigo_app",
    "proponer_autorreparacion",
}

_ESTADOS_ERROR = {
    "error",
    "fallo",
    "failed",
    "falso",
    "false",
    "denegada",
    "rechazada",
    "conflicto",
    "dependencia_faltante",
}
_RE_RUTA = re.compile(
    r"(?:[A-Za-z]:[\\/][^\r\n\"']+|\\\\[^\\]+\\[^\r\n\"']+|/{1}[^\r\n\"']+?)"
    r"\.[A-Za-z0-9]{1,5}\b"
)

ULTIMOS_INFORMES: deque[dict[str, Any]] = deque(maxlen=40)


@dataclass(slots=True)
class Hallazgo:
    tipo: str
    detalle: str


@dataclass(slots=True)
class Informe:
    accion: str
    ok: bool = True
    hallazgos: list[Hallazgo] = field(default_factory=list)
    diagnostico: str = ""
    reparacion: str = ""
    reintentos: int = 0

    def a_dict(self) -> dict[str, Any]:
        return {
            "accion": self.accion,
            "ok": self.ok,
            "hallazgos": [{"tipo": h.tipo, "detalle": h.detalle} for h in self.hallazgos],
            "diagnostico": self.diagnostico,
            "reparacion": self.reparacion,
            "reintentos": self.reintentos,
        }


def _ruta_datos() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    base = Path(local) if local else Path.home() / "AppData" / "Local"
    return base / "Atenea"


def _texto(datos: Any) -> str:
    if isinstance(datos, str):
        return datos
    if isinstance(datos, dict):
        for clave in ("mensaje", "resumen_atenea", "resumen", "informe", "error", "detalle", "razon"):
            valor = datos.get(clave)
            if isinstance(valor, str) and valor.strip():
                return valor
        return resumir_datos_legible(datos)
    if isinstance(datos, (list, tuple)):
        return f"Obtuve {len(datos)} resultado(s)." if datos else ""
    return str(datos or "")


def resumir_datos_legible(datos: dict[str, Any]) -> str:
    """Resume un resultado estructurado en una frase humana (nunca un dict crudo)."""
    ruta = str(datos.get("ruta_relativa") or datos.get("ruta") or datos.get("archivo") or "").strip()
    if ruta and ("contenido" in datos or "total_lineas" in datos):
        ini, fin = datos.get("inicio"), datos.get("fin")
        rango = f" (líneas {ini}–{fin})" if ini and fin else ""
        coinc = datos.get("coincidencias")
        extra = f"; {len(coinc)} coincidencia(s)" if isinstance(coinc, list) and coinc else ""
        return f"Revisé el código de `{ruta}`{rango}{extra}."
    resultados = datos.get("resultados") or datos.get("archivos") or datos.get("items")
    if isinstance(resultados, list):
        return f"Encontré {len(resultados)} resultado(s)." if resultados else "No encontré resultados."
    estado = str(datos.get("status") or datos.get("estado") or "").strip()
    if estado and estado.lower() not in {"ok", "completado"}:
        return f"Operación terminada con estado: {estado}."
    return "Operación completada."


def _parece_ruta(valor: str) -> bool:
    if not valor or len(valor) > 600:
        return False
    if valor.startswith(("http://", "https://", "spotify:", "data:")):
        return False
    if "\n" in valor or "{" in valor:
        return False
    return bool(re.search(r"[A-Za-z]:[\\/]|[/\\]|~", valor))


def _rutas_en_texto(texto: str) -> list[Path]:
    if not isinstance(texto, str) or not _parece_ruta(texto):
        return []
    return [Path(coincidencia) for coincidencia in _RE_RUTA.findall(texto)]


def _extraer_rutas(datos: Any, nivel: int = 0) -> list[Path]:
    """Recoge rutas de campos conocidos y de frases como 'Guardado en: ...'."""
    if nivel > 4:
        return []
    salida: list[Path] = []
    if isinstance(datos, dict):
        for clave, valor in datos.items():
            if isinstance(valor, str) and str(clave).lower() in CLAVES_RUTA:
                if _parece_ruta(valor):
                    salida.append(Path(valor).expanduser())
            elif isinstance(valor, (dict, list)):
                salida.extend(_extraer_rutas(valor, nivel + 1))
            elif isinstance(valor, str):
                salida.extend(_rutas_en_texto(valor))
    elif isinstance(datos, list):
        for valor in datos[:20]:
            salida.extend(_extraer_rutas(valor, nivel + 1))
    elif isinstance(datos, str):
        salida.extend(_rutas_en_texto(datos))

    vistas: set[str] = set()
    unicas: list[Path] = []
    for ruta in salida:
        try:
            clave = str(ruta.expanduser().resolve()).lower()
        except OSError:
            clave = str(ruta).lower()
        if clave not in vistas:
            vistas.add(clave)
            unicas.append(ruta)
    return unicas


def _fallo_ruta(ruta: Path) -> str | None:
    try:
        objetivo = ruta.expanduser()
        if not objetivo.exists():
            return f"dice que dejó '{ruta}' pero no existe"
        if objetivo.is_file() and objetivo.stat().st_size <= 0:
            return f"dice que dejó '{ruta}' pero está vacío"
    except OSError as exc:
        return f"no pude comprobar '{ruta}': {exc}"
    return None


def _apertura_valida(apertura: dict[str, Any], ruta: str) -> bool:
    if not apertura.get("ok"):
        return False
    if time.time() - float(apertura.get("t") or 0) > 180:
        return False
    abierta = str(apertura.get("ruta") or "")
    if not ruta or not abierta:
        return bool(abierta)
    try:
        return Path(abierta).resolve() == Path(ruta).resolve()
    except OSError:
        return abierta == ruta


def _esperar_apertura(ruta: str, espera: float = 2.0) -> bool:
    from core import visor_solicitud

    fin = time.monotonic() + espera
    while True:
        if _apertura_valida(visor_solicitud.ultima_apertura() or {}, ruta):
            return True
        if time.monotonic() >= fin:
            return False
        time.sleep(0.08)


def verificar(accion: str, parametros: Any, datos: Any) -> Informe:
    """Comprueba las postcondiciones que la propia acción dice haber cumplido."""
    informe = Informe(accion=accion)
    if datos is None:
        return informe

    if isinstance(datos, dict):
        estado = str(datos.get("status") or datos.get("estado") or "").strip().lower()
        if estado in _ESTADOS_ERROR:
            informe.hallazgos.append(
                Hallazgo("estado", f"la acción devolvió estado '{estado}'")
            )
        validacion = datos.get("validacion")
        if (
            accion == "instalar_skill"
            and isinstance(validacion, dict)
            and validacion.get("adaptador_sintaxis_ok") is False
        ):
            informe.hallazgos.append(
                Hallazgo("adaptador", "el adaptador generado no pasó la validación sintáctica")
            )
        for clave in ("ok", "exito", "éxito", "guardado", "completado"):
            if datos.get(clave) is False:
                informe.hallazgos.append(
                    Hallazgo("estado", f"la acción marcó '{clave}' como falso")
                )

    if accion not in _SIN_VERIFICAR_RUTAS:
        for ruta in _extraer_rutas(datos):
            fallo = _fallo_ruta(ruta)
            if fallo:
                informe.hallazgos.append(Hallazgo("archivo", fallo))

    if isinstance(datos, dict) and bool(datos.get("visor_abierto")):
        ruta = str(
            datos.get("ruta_archivo") or datos.get("ruta") or ""
        )
        if not _esperar_apertura(ruta):
            informe.hallazgos.append(
                Hallazgo("visor", "dice que abrió el visor 3D pero la ventana no lo confirmó")
            )

    informe.ok = not informe.hallazgos
    return informe


def _ultimas_lineas(ruta: Path, cantidad: int) -> list[str]:
    try:
        with ruta.open("r", encoding="utf-8", errors="replace") as fh:
            return list(deque(fh, maxlen=cantidad))
    except OSError:
        return []


def _causa(texto: str) -> str:
    bajo = texto.lower()
    if "no module named" in bajo or "modulenotfounderror" in bajo:
        return "falta una dependencia local"
    if "permission denied" in bajo or "acceso denegado" in bajo:
        return "permisos insuficientes"
    if "sin aplicacion qt" in bajo or "qthread" in bajo or "qwidget" in bajo:
        return "la ventana de Qt no estaba disponible en el proceso que lo intentó"
    if "no such file" in bajo or "file not found" in bajo or "no existe" in bajo:
        return "la ruta indicada no existe"
    if "401" in bajo or "403" in bajo or "connectionerror" in bajo or "timed out" in bajo:
        return "el servicio local rechazó la petición o no respondió"
    if "no space left" in bajo or "sin espacio" in bajo:
        return "no hay espacio en disco"
    return "causa no determinada con la evidencia local"


def diagnosticar(
    accion: str, parametros: Any, datos: Any, informe: Informe
) -> str:
    """Reúne evidencia local y devuelve una causa probable breve."""
    partes = [_texto(datos)]
    partes.extend(h.detalle for h in informe.hallazgos)

    lineas = _ultimas_lineas(_ruta_datos() / "servidor.err.log", 60)
    recientes = [
        linea.strip()
        for linea in lineas
        if re.search(
            r"error|traceback|exception|warning|401|403|no se pudo|fall",
            linea,
            re.IGNORECASE,
        )
    ][-6:]
    partes.extend(recientes)

    try:
        registros = RegistroAuditoria().leer()[-30:]
        for registro in registros:
            if (
                registro.get("accion") == accion
                and str(registro.get("decision")) in {"error", "denegada"}
            ):
                partes.append(str(registro.get("resultado") or ""))
    except Exception:
        pass

    causa = _causa(" | ".join(parte for parte in partes if parte))
    evidencia = " | ".join(recientes[-2:])
    return f"{causa}. Evidencia: {evidencia}" if evidencia else causa


def diagnosticar_error(accion: str, exc: BaseException) -> str:
    """Diagnóstico shortcuts para excepciones lanzadas por la skill."""
    informe = Informe(accion=accion, ok=False)
    return diagnosticar(accion, None, {"error": str(exc)}, informe)


def _normalizar(parametros: Any) -> Any:
    """Convierte el modelo validado en dict y sanea rutas relativas."""
    if hasattr(parametros, "model_dump"):
        try:
            base = parametros.model_dump()
        except Exception:
            return parametros
    elif isinstance(parametros, dict):
        base = dict(parametros)
    else:
        return parametros
    for clave, valor in list(base.items()):
        if str(clave).lower() in CLAVES_RUTA and isinstance(valor, str) and valor:
            try:
                ruta = Path(valor).expanduser()
                if not ruta.is_absolute() and ruta.exists():
                    base[clave] = str(ruta.resolve())
            except OSError:
                pass
    return base


def procesar(
    accion: str,
    parametros: Any,
    datos: Any,
    *,
    ejecutor: Callable[[str, Any, Any], Any] | None = None,
    permisos: Any = None,
    revalidar: Callable[[str, dict[str, Any]], Any] | None = None,
) -> tuple[Any, Informe]:
    """Verifica, diagnostica y (si es seguro) repara una acción ya ejecutada."""
    informe = verificar(accion, parametros, datos)
    if informe.ok:
        return datos, informe

    informe.diagnostico = diagnosticar(accion, parametros, datos, informe)
    if accion not in REPARABLES or ejecutor is None:
        informe.reparacion = "No hay reparación automática segura para esta acción."
        return datos, informe

    tipos = {h.tipo for h in informe.hallazgos}

    # El visor se abre en otro proceso: no hace falta repetir la generación
    # del modelo, basta con reenviar la petición por el relevo local.
    if tipos == {"visor"} and isinstance(datos, dict):
        ruta = str(datos.get("ruta_archivo") or datos.get("ruta") or "")
        if ruta and Path(ruta).expanduser().exists():
            try:
                from core import visor_solicitud

                visor_solicitud.solicitar(ruta)
                if _esperar_apertura(ruta):
                    informe = verificar(accion, parametros, datos)
                    informe.diagnostico = diagnosticar(accion, parametros, datos, informe)
                    informe.reparacion = "Reenvié la apertura del visor a la ventana nativa."
                    return datos, informe
            except Exception as exc:
                informe.hallazgos.append(
                    Hallazgo("reparacion", f"no pude reenviar el visor: {exc}")
                )

    try:
        normalizados = _normalizar(parametros)
        if revalidar is not None and isinstance(normalizados, dict):
            normalizados = revalidar(accion, normalizados)
        nuevos = ejecutor(accion, normalizados, permisos)
    except Exception as exc:
        informe.hallazgos.append(
            Hallazgo("reparacion", f"el reintento tampoco funcionó: {exc}")
        )
        informe.ok = False
        return datos, informe

    informe.reintentos = 1
    nuevo_informe = verificar(accion, parametros, nuevos)
    if nuevo_informe.ok:
        nuevo_informe.diagnostico = informe.diagnostico
        nuevo_informe.reparacion = "Repetí la acción con los parámetros normalizados."
        nuevo_informe.reintentos = 1
        return nuevos, nuevo_informe

    informe.hallazgos.extend(nuevo_informe.hallazgos)
    informe.ok = False
    return nuevos, informe


def mensaje_para_usuario(datos: Any, informe: Informe) -> str:
    """Construye un mensaje honesto a partir del resultado y la verificación."""
    base = _texto(datos) or "Operación completada."
    if informe.ok and not informe.reparacion:
        return base
    if informe.ok and informe.reparacion:
        return f"{base} (Verifiqué el resultado y lo corregí: {informe.reparacion})"
    detalles = "; ".join(h.detalle for h in informe.hallazgos) or "no se confirmó el resultado"
    mensaje = (
        f"Algo salió mal: {detalles}. {informe.diagnostico} "
        "No pude arreglarlo automáticamente."
    )
    if isinstance(datos, dict):
        error = str(datos.get("error") or datos.get("detalle") or "").strip()
        if error and error not in detalles:
            mensaje += f" Detalle reportado: {error[:500]}."
    mensaje += " " + sugerencia_reparacion(informe.accion, datos)
    return mensaje.strip()


def sugerencia_reparacion(accion: str, datos: Any) -> str:
    """Propone el siguiente paso seguro sin editar ni ejecutar código externo."""
    if accion not in {"instalar_skill", "ejecutar_skill"}:
        return ""
    if isinstance(datos, dict):
        if str(datos.get("status") or "").strip().lower() == "dependencia_faltante":
            modulo = str(datos.get("modulo") or "la dependencia requerida").strip()
            return (
                f"Puedo solicitar la instalación de {modulo} como una acción aparte; "
                "no instalé nada y esa acción requiere permiso explícito."
            )
        validacion = datos.get("validacion")
        if (
            accion == "instalar_skill"
            and isinstance(validacion, dict)
            and validacion.get("adaptador_sintaxis_ok") is False
        ):
            return (
                "Puedo inspeccionar el adaptador y preparar un plan de reparación en "
                "Modo Seguro; no modificaré ni ejecutaré el código del repositorio "
                "sin permiso."
            )
    return (
        "Puedo inspeccionar la skill y preparar un diagnóstico o plan de reparación; "
        "no volveré a ejecutar código externo ni modificaré archivos sin permiso."
    )


def registrar(informe: Informe) -> None:
    """Guarda el informe en memoria para poder inspeccionarlo desde la API."""
    registro = informe.a_dict()
    registro["t"] = time.time()
    ULTIMOS_INFORMES.append(registro)


def ultimos_informes() -> list[dict[str, Any]]:
    return [dict(registro) for registro in ULTIMOS_INFORMES]


# Reparación de enrutamiento: el modelo puede prometer una skill con una imagen
# adjunta aunque el clasificador haya devuelto "conversacion". No reintentamos
# una acción ejecutada (eso ya lo hace `procesar`), sino que reenviamos la
# intención evidente a la acción local antes de contestar con una promesa vacía.
_RE_INTENCION_3D = re.compile(
    r"\b(?:skills?|habilidades?|capacidades|herramientas?|modelado|modela(?:r|do)|"
    r"tripos?r|tripo\s*sr|3d|modelo|figura|malla)\b",
    re.IGNORECASE,
)
_RE_ACCION_SKILL = re.compile(
    r"\b(?:transform\w*|convierte|convertir|conviertes|haz|hacer|"
    r"genera(?:r|s)?|crea(?:r|s)?|pone(?:r|s)?|pon|"
    r"prueba|probar|testea|testear|usa|usar|utiliza|utilizar|ejecuta|ejecutar|"
    r"corre|correr|aplica|aplicar|renderiza(?:r)?|modela(?:r)?)\b",
    re.IGNORECASE,
)
_RE_SOLO_PREGUNTA = re.compile(
    r"^\s*¿?\s*(?:qu[eé]|que|para\s+qu[eé]|para\s+que|c[oó]mo|como|"
    r"cu[aá]l|cual|cu[aá]ndo|cuando|d[oó]nde|donde)\b",
    re.IGNORECASE,
)
_RE_SOLO_EXPLICACION = re.compile(
    r"\b(?:explicar\w*|descr\w+|analiz\w+)\b",
    re.IGNORECASE,
)
_RE_IMAGEN_MENCIONADA = re.compile(
    r"\b(?:imagen|im[aá]genes|foto|adjunta|esta|este|esa|ese)\b", re.IGNORECASE
)
# El usuario puede anunciar la intención en un turno y pasar la imagen en el
# siguiente («Mira esta es la imagen», «Va esta es la imagen», «Ahora con esta»);
# el contexto reciente trae esa intención.
_RE_CONTINUACION_IMAGEN = re.compile(
    r"^\s*(?:va|dale|ok|okay|bueno|ahora|mira|mire|aqu[ií]|aki|esta\s+es|este\s+es|esa\s+es|ese\s+es|"
    r"con\s+esta|con\s+este|te\s+la\s+(?:paso|mando|dejo)|ya\s+est[aá]|listo|aquí\s+va|aqui\s+va)\b",
    re.IGNORECASE,
)


def reparar_intencion_sin_accion(
    texto: Any, imagen: Any = None, contexto: str = ""
) -> Any:
    """Reenruta una skill 3D evidente que el clasificador no despachó.

    Solo actúa con imagen adjunta, intención de modelado/3D (en el turno actual
    o en el contexto reciente) y un verbo de acción. No edita código, no
    reinicia, no toca voz/Discord y no sale a internet. Devuelve ``None`` si la
    petición es solo una pregunta.
    """
    if not imagen:
        return None
    limpio = str(texto or "").strip()
    if not limpio or len(limpio) > 400:
        return None
    if _RE_SOLO_PREGUNTA.match(limpio):
        return None
    if _RE_SOLO_EXPLICACION.search(limpio) and not re.search(
        r"\b(?:transform\w*|convierte|convertir|genera\w*|crea\w*|haz\b|hacer\b|renderiza\w*)\b",
        limpio,
        re.IGNORECASE,
    ):
        return None
    ctx = str(contexto or "")[:800]
    intencion = bool(_RE_INTENCION_3D.search(limpio) or _RE_INTENCION_3D.search(ctx))
    accion = bool(_RE_ACCION_SKILL.search(limpio) or _RE_ACCION_SKILL.search(ctx))
    imagen_mencionada = bool(
        _RE_IMAGEN_MENCIONADA.search(limpio) or _RE_CONTINUACION_IMAGEN.match(limpio)
    )
    if not (intencion and accion and imagen_mencionada):
        return None

    from core.schemas import Propuesta

    registrar(
        Informe(
            accion="generar_modelo_3d",
            ok=True,
            hallazgos=[
                Hallazgo(
                    "accion_no_despachada",
                    "Clasificador devolvió conversación con imagen adjunta e intención 3D.",
                )
            ],
            diagnostico="La frase o su contexto reciente no coincidió con las reglas estrictas de generar_modelo_3d.",
            reparacion="Reenrutado localmente a generar_modelo_3d con la imagen adjunta y la intención 3D pendiente.",
            reintentos=1,
        )
    )
    return Propuesta(
        accion="generar_modelo_3d",
        parametros={
            "imagen": str(imagen),
            "nombre": "output",
            "formato": "glb",
            "abrir_visor": True,
        },
        confianza=0.9,
    )


__all__ = [
    "Hallazgo",
    "Informe",
    "procesar",
    "verificar",
    "diagnosticar",
    "diagnosticar_error",
    "mensaje_para_usuario",
    "registrar",
    "ultimos_informes",
    "reparar_intencion_sin_accion",
]
