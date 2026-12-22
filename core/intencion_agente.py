"""Deteccion determinista de pedidos que necesitan el bucle agente de Atenea.

Este modulo existia como hueco: las herramientas de autorreparacion y de skills
viven en ``core.tool_registry`` y solo se entregan a ``decidir_paso_agente``,
pero el flujo normal de ``/chat`` nunca llegaba ahi. Aqui se decide, sin LLM y
sin efectos secundarios, cuando un mensaje debe desviarse al agente antes de
caer en la respuesta conversacional.

No ejecuta nada: solo clasifica y sugiere un archivo de código para empezar el
diagnostico. La autoridad de ejecucion sigue siendo el Orquestador.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

# Objeto sobre el que puede trabajar el agente. Sin uno de estos tokens no se
# secuestra una charla normal ni un control multimedia.
_OBJETO = re.compile(
    r"(?:"
    r"autorepara(?:r|cion|ci[oó]n|do)?|autorrepara(?:r|cion|ci[oó]n|do)?|"
    r"autoarreglado|modo\s+seguro|"
    r"c[oó]digo|codigo|\.py\b|"
    r"skills?|repositorio|github\.com|gitlab\.com|"
    r"visor|modelo\s*3d|\.glb\b|"
    r"app\s+de\s+atenea|atenea|"
    r"cli|visual\s+studio|"
    r"falla|fallas|fallo|error|bug"
    r")",
    re.IGNORECASE,
)
_RE_PROGRAMACION = re.compile(
    r"\b(?:programaci[oó]n|programar|c[oó]digo|codificar|compilar|"
    r"framework|librer[ií]a|paquete|api|sdk|algoritmo|"
    r"python|javascript|typescript|java|c\+\+|c#|golang|rust|ruby|php|"
    r"react|next\.?js|vue|angular|svelte|node\.?js|django|flask|fastapi|"
    r"pytorch|tensorflow|sql|git|docker|kubernetes|"
    r"cli|visual\s+studio|"
    r"html|css|regex|endpoint|backend|frontend|base\s+de\s+datos|"
    r"pruebas?\s+(?:unitarias|automatizadas|de\s+integraci[oó]n))\b",
    re.IGNORECASE,
)

# Accion de diagnostico o mejora. El objeto solo no basta: "mi app de Atenea
# suena bien" no debe abrir el agente.
_ACCION = re.compile(
    r"(?:"
    r"analiza(?:r|me)?|analisis|an[aá]lisis|"
    r"checa(?:r|me)?|revisa(?:r|me)?|inspecciona(?:r)?|diagnostica(?:r)?|"
    r"diagn[oó]stico|averigua(?:r)?|"
    r"repara(?:r|me)?|arregla(?:r|me)?|mejora(?:r)?|"
    r"busca\s+(?:el\s+)?error|por\s+qu[eé]\s+falla|no\s+funciona"
    r")",
    re.IGNORECASE,
)

# Cambios visibles de la propia interfaz. Estos pedidos casi nunca dicen
# "código" ni ".py": hablan de la barra, la esfera o el nombre en pantalla.
# Sin esta rama, "quita el texto ATENEA del overlay" caía en la charla normal
# y el modelo contestaba "ya casi está... listo" sin tocar un solo archivo.
_MODIFICAR = re.compile(
    r"(?:"
    r"quita(?:r|le|lo|la|los|las|s)?|quites|elimina(?:r|le|lo|la|los|las)?|elimines|"
    r"borra(?:r|le|lo|la|los|las)?|borres|remueve|remover|remuevas|"
    r"cambia(?:r|le|lo|la|los|las)?|cambies|modifica(?:r|le)?|modifiques|"
    r"oculta(?:r|lo|la)?|ocultes|esconde(?:r|lo|la)?|muestra(?:r|lo|la)?|"
    r"pon(?:er|le|lo|la)?|pongas|deja(?:r|lo|la)?|dejes|mueve|mover|muevas|"
    r"agranda(?:r)?|achica(?:r)?|reduce|reducir|ajusta(?:r)?|ajustes|"
    r"acomoda(?:r|lo|la)?|acomodes|centra(?:r|lo|la)?|corrige|corregir|corrijas|"
    r"arregla(?:r|lo|la)?|arregles|quepa|no\s+cabe|se\s+corta|cortad[oa]|recortad[oa]|"
    r"renombra(?:r)?|reemplaza(?:r)?|reemplaces"
    r")\b",
    re.IGNORECASE,
)

_OBJETO_UI = re.compile(
    r"\b(?:overlay|barra|dock|esfera|orbe|ventana|botones?|etiqueta|"
    r"icono|interfaz|apariencia|diseno|chat|tarjeta|cuadro|altura|ancho|margen)\b",
    re.IGNORECASE,
)

# "texto" o "nombre" solos son demasiado genéricos; solo cuentan si el pedido
# menciona a Atenea (ej. "quita el texto ATENEA"). La frase real del usuario
# hablaba de "la palabra Local" y "la ruta 127", así que esos sustantivos
# también son objeto de una modificación de la propia app.
_OBJETO_TEXTO = re.compile(
    r"\b(?:texto|nombre|letras?|titulo|palabras?|ruta|direccion|ip|"
    r"numeros?|etiqueta|frase|valor)\b",
    re.IGNORECASE,
)

# "tu app" / "mi app" también señala el código de Atenea aunque el mensaje no
# escriba la palabra "Atenea" ni nombre un componente visual.
_OBJETO_APP = re.compile(
    r"\b(?:(?:tu|mi|nuestra|la)\s+app|app\s+de\s+atenea)\b",
    re.IGNORECASE,
)

# Frases que siempre se atienden en su ruta propia y no deben pasar por agente.
_EXCLUIR = re.compile(
    r"(?:"
    r"^\s*(?:hola|buenos|buenas|qu[eé]\s+tal|c[oó]mo\s+est[aá]s|gracias)\b"
    r"|(?:sube|baja|pausa|reanuda|silencia|play|spotify|m[uú]sica)\b"
    r"|(?:pantalla|monitor|escritorio|en\s+vivo)"
    r")",
    re.IGNORECASE,
)

_ACCION_HERRAMIENTA = re.compile(
    r"\b(?:abre|abrir|abrirme|abreme|inicia|iniciar|lanza|lanzar|"
    r"ejecuta|ejecutar|corre|correr|usa|usar|utiliza|utilizar|"
    r"prueba|probar|instala|instalar|"
    r"busca(?:r|me|melo|mela|lo|la)?|investiga(?:r|me|melo|mela|lo|la)?|"
    r"encuentra(?:me|lo|la)?|checa(?:me|melo|lo|la)?|"
    r"crea|crear|genera|generar|edita|editar|lee|leer|graba|grabar|"
    r"captura|capturar|controla|controlar|activa|activar|desactiva|"
    r"desactivar|reproduce|reproducir|pausa|pausar|reanuda|reanudar|"
    r"consulta|consultar|guarda|guardar|escribe|escribir|convierte|"
    r"convertir|suspende|suspender|apaga|apagar|mira|mirar|ver|"
    r"mueve|mover|pon|poner|sube|subir|baja|bajar)\b",
    re.IGNORECASE,
)

_OBJETO_HERRAMIENTA = re.compile(
    r"\b(?:pc|computadora|ordenador|escritorio|pantalla|monitor|"
    r"aplicaci[oó]n|app|programa|navegador|chrome|edge|firefox|"
    r"calculadora|spotify|obs|discord|steam|vscode|notepad|paint|"
    r"terminal|powershell|cmd|software|paquete|archivo|carpeta|documento|internet|web|"
    r"repositorio|repo|github|url|enlace|link|p[aá]gina|"
    r"skill|habilidad|herramienta|modelo\s*3d|luz|wol|memoria|"
    r"ram|cpu|gpu|volumen|m[uú]sica|nota|stream|mcp|word|excel|"
    r"powerpoint|explorador|bloc\s+de\s+notas)\b",
    re.IGNORECASE,
)

# Verbos operativos con pronombre clitico ("buscamelo", "investigalo",
# "abrelo", "instalalo", "verificalo", "checamelo", "guardalo", "mandalo"):
# el objeto ya viene implicito en el pronombre (anaforico al turno anterior)
# y no hace falta repetir el sustantivo.
_ACCION_CLITICA_BUSQUEDA = re.compile(
    r"\b(?:busca|investiga|encuentra|checa|averigua|verifica|"
    r"abre|cierra|instala|guarda|manda|envia|corrige|arregla|ejecuta|pon|quita)"
    r"(?:me(?:lo|la|los|las)?|lo|la|los|las)\b",
    re.IGNORECASE,
)

_AFIRMACION_OFERTA = re.compile(
    r"^\s*(?:si|sip|simon|claro|dale|va|vale|ok|okay|porfa|por\s+favor|"
    r"hazlo|hazmelo|procede|adelante|orale|venga|de\s+una|por\s+supuesto)\b",
    re.IGNORECASE,
)

_OFERTA_OPERATIVA_ASISTENTE = re.compile(
    r"(?:quieres\s+que|te\s+gustaria\s+que|gustas\s+que|puedo|deseas\s+que|"
    r"lo\s+busco|lo\s+abro|lo\s+reviso|lo\s+instalo|lo\s+verifico|lo\s+guardo)"
    r".{0,120}\b(?:busquemos|buscar|busque|investigar|investigue|verificar|verifique|"
    r"abrir|abra|revisar|revise|instalar|instale|ejecutar|ejecute|arreglar|arregle|"
    r"enviar|envie|mandar|mande|guardar|guarde|crear|cree|generar|genere|"
    r"reproducir|reproduzca|poner|ponga|escanear|escanee|inspeccionar|inspeccione|"
    r"descargar|descargue|abrirlo|abrirla|buscarlo|buscarla|revisarlo|instalarlo)\b",
    re.IGNORECASE | re.DOTALL,
)


def es_aceptacion_de_oferta_operativa(texto: Any, ultimo_asistente: Any = "") -> bool:
    """True si el usuario acepta una accion concreta que Atenea ofrecio en el turno previo."""
    t = _normalizar(texto).strip()
    prev = _normalizar(ultimo_asistente).strip()
    if not t or not prev or len(t) > 160:
        return False
    if not _AFIRMACION_OFERTA.search(t):
        return False
    return bool(_OFERTA_OPERATIVA_ASISTENTE.search(prev))

_PREGUNTA_ACCESO = re.compile(
    r"\b(?:tienes|tiene|cuentas\s+con|est[aá]s\s+conectad[oa])\b"
    r".{0,80}\bacceso\b",
    re.IGNORECASE,
)


def _normalizar(texto: Any) -> str:
    bruto = str(texto or "")
    return "".join(
        c for c in unicodedata.normalize("NFD", bruto) if not unicodedata.combining(c)
    ).lower()


def es_modificacion_app(texto: Any) -> bool:
    """Detecta una orden de cambiar algo visible de la propia app Atenea."""
    t = _normalizar(texto)
    if not t or not _MODIFICAR.search(t):
        return False
    if _OBJETO_UI.search(t) or _OBJETO_APP.search(t):
        return True
    return bool(_OBJETO_TEXTO.search(t) and re.search(r"\batenea\b", t))


# Confirmaciones cortas ("hazlo", "sí, procede") que responden a una oferta
# previa de Atenea de editar su propia interfaz o código.
_CONFIRMAR_AGENTE = re.compile(
    r"^\s*(?:"
    r"si|claro|dale|hazlo|haz\s+eso|procede|adelante|aplica(?:lo|la)?|"
    r"te\s+confirmo|confirmo|confirmado|autorizo|te\s+autorizo|de\s+acuerdo|"
    r"quita(?:lo|la)?|cambia(?:lo|la)?|arregla(?:lo|la)?|retoma(?:lo|la)?|"
    r"continua(?:lo|la)?|intenta(?:lo|la)?|es\s+tu\s+app|en\s+tu\s+app|tu\s+app|"
    r"ok|vale|va|por\s+favor"
    r")\b",
    re.IGNORECASE,
)

_OFERTA_AGENTE = re.compile(
    r"(?:"
    r"overlay|barra|esfera|orbe|interfaz|apariencia|codigo|autorreparacion|"
    r"modo\s+seguro|plan|permiso|editar|modificar|ajustar|cambiar|"
    r"retomar|herramientas|carpeta|proyecto|programa|entorno|archivo|"
    r"visual\s+studio|cli|script|"
    r"archivos?\s+del?\s+overlay"
    r")",
    re.IGNORECASE,
)


def es_confirmacion_de_agente(texto: Any, ultimo_asistente: Any = "") -> bool:
    """¿El usuario está confirmando una edición que Atenea ofreció antes?

    Sin esto, un "hazlo", "retómalo" o "es tu app" después de una oferta o
    pregunta previa volvía a caer en la charla normal y el modelo inventaba
    que ya había aplicado el cambio.
    """
    t = _normalizar(texto).strip()
    # Un pedido completo ("quita el texto ATENEA del overlay y deja solo la
    # esfera") empieza con "quita" y antes se confundía con un "quítalo" de
    # confirmación. Las confirmaciones son frases cortas; los pedidos van al
    # agente por su propia intención, no como aprobación de un plan cualquiera.
    if not t or len(t) > 40 or es_modificacion_app(t):
        return False
    if not _CONFIRMAR_AGENTE.match(t):
        return False
    return bool(_OFERTA_AGENTE.search(_normalizar(ultimo_asistente)))


def es_seguimiento_modificacion_app(
    texto: Any,
    historial: list[dict[str, Any]] | None = None,
) -> bool:
    """Detecta aclaraciones multiturno como 'Es tu app' o 'tu carpeta está en el escritorio'.

    Si el turno actual señala la app/carpeta de Atenea y un turno reciente del
    usuario ya contenía un verbo de modificación ('quita', 'arregla', 'cambia'),
    se debe entrar al bucle agente en vez de caer en conversación.
    """
    t = _normalizar(texto).strip()
    if not t or not historial:
        return False
    senala_atenea = bool(
        _OBJETO_APP.search(t)
        or re.search(r"\batenea\b", t)
        or _OBJETO_UI.search(t)
    )
    if not senala_atenea:
        return False
    for turno in reversed(historial[-4:]):
        if turno.get("role") == "user":
            prev = _normalizar(turno.get("content") or "")
            if _MODIFICAR.search(prev) or _ACCION.search(prev):
                return True
    return False


def requiere_agente(
    texto: Any,
    *,
    imagenes: bool = False,
    es_chat_seguidores: bool = False,
    correccion_visual: bool = False,
    seguimiento_visual: bool = False,
    es_consulta_pantalla: bool = False,
    seguimiento_agente: bool = False,
) -> bool:
    """Indica si el mensaje pide diagnostico/codigo/skills de la propia Atenea."""
    t = _normalizar(texto).strip()
    if not t or len(t) > 1500:
        return False
    if es_chat_seguidores:
        return False
    # Un "hazlo" que responde a una oferta de edición ya viene contextualizado.
    if seguimiento_agente:
        return True
    # Cambiar el overlay/la barra/la esfera es trabajo interno aunque venga con
    # una captura o se diga "en mi pantalla".
    if es_modificacion_app(t):
        return True
    # Consulta de pantalla en vivo / seguimiento visual: prioridad al flujo de vision.
    # (no secuestrar por palabras de diagnostico; el modo pantalla tiene su propia ruta)
    if es_consulta_pantalla or correccion_visual or seguimiento_visual:
        return False
    # Una orden explAcita de autorreparacion/codigo/proyecto (ej. "haz esta
    # autoreparacion" con captura adjunta del bug) tampoco debe bloquearse por
    # traer imagen.
    if not _EXCLUIR.search(t):
        if es_tarea_proyecto(texto):
            return True
        if _OBJETO.search(t) and _ACCION.search(t):
            return True
    if imagenes:
        return False
    if _EXCLUIR.search(t):
        return False
    if es_consulta_programacion(texto):
        return True
    return False


def requiere_agente_operativo(
    texto: Any,
    *,
    es_chat_seguidores: bool = False,
    correccion_visual: bool = False,
    seguimiento_visual: bool = False,
    es_consulta_pantalla: bool = False,
    ultimo_asistente: Any = "",
) -> bool:
    """Detecta peticiones operativas que el clasificador ordinario no reconoció."""
    t = _normalizar(texto).strip()
    if not t or len(t) > 1500 or es_chat_seguidores:
        return False
    if correccion_visual or seguimiento_visual or es_consulta_pantalla:
        return False
    if re.match(r"^(?:hola|buenos|buenas|qu[eé]\s+tal|gracias)\b", t):
        return False
    if _PREGUNTA_ACCESO.search(t):
        return False
    if _ACCION_CLITICA_BUSQUEDA.search(t):
        return True
    if ultimo_asistente and es_aceptacion_de_oferta_operativa(t, ultimo_asistente):
        return True
    if not _OBJETO_HERRAMIENTA.search(t):
        return False
    return bool(_ACCION_HERRAMIENTA.search(t))


_EVASIVA = re.compile(
    r"(?:"
    r"p[aá]same\s+el\s+c[oó]digo|comp[aá]rtelo|comp[aá]rtemelo|"
    r"no\s+tengo\s+acceso|sin\s+acceso|no\s+puedo\s+(?:ver|leer|acceder)|"
    r"no\s+tengo\s+(?:los\s+)?archivos|"
    # La frase exacta que Atenea dijo en la prueba fallida. Sin esto, el bucle
    # abría herramientas pero devolvía igualmente el "listo" inventado.
    r"ya\s+casi\s+est[aá]|ya\s+(?:esta|est[aá])\s+(?:listo|hecho|aplicado)|"
    r"ya\s+lo\s+(?:ajuste|hice|arregle|cambie|aplique|modifique|borre)|"
    r"perfecto[,\.]?\s+voy\s+a|(?:^|[\s\.])listo[.!]*\s*$"
    r")",
    re.IGNORECASE,
)


def es_evasiva(respuesta: Any) -> bool:
    """Detecta la respuesta tipica de un LLM sin herramientas."""
    return bool(_EVASIVA.search(_normalizar(respuesta)))


# El falso éxito del reporte del usuario: "Ya lo ajusté. Edité el código...".
# El bucle agéntico ya evita muchas evasivas, pero esta red se aplica también en
# /chat para que ninguna prosa con pretérito se publique como cambio aplicado
# cuando no corrió ni una herramienta.
_AFIRMA_EDICION = re.compile(
    r"(?:"
    r"ya\s+(?:lo\s+)?(?:ajuste|hice|arregle|cambie|modifique|borre|elimine|"
    r"aplique|quite|deje|cree|genere|escribi|implemente|construi|"
    r"esta\s+(?:listo|hecho|aplicado))"
    r"|(?:edite|modifique|borre|elimine|cambie|aplique|quite|cree|genere|"
    r"escribi|implemente|construi)\s+"
    r"(?:el\s+)?(?:codigo|archivo|etiqueta|texto|interfaz|overlay|configuracion)"
    r"|(?:cambio|edicion|ajuste)\s+(?:aplicado|realizado|hecho)"
    r")",
    re.IGNORECASE,
)

_NEGACION_EDICION = re.compile(
    r"(?:no\s+(?:hice|aplique|modifique|edite|cambie|ejecute|toque)|"
    r"todavia\s+no|aun\s+no|sin\s+aplicar|no\s+modifique|no\s+ejecute|"
    r"no\s+hice\s+ningun\s+cambio)",
    re.IGNORECASE,
)

_AFIRMA_LECTURA = re.compile(
    r"\b(?:le[ií]|revis[eé]|inspeccion[eé]|analic[eé]|busqu[eé]|encontr[eé])\s+"
    r"(?:el|la|los|las|un|una)?\s*"
    r"(?:c[oó]digo|archivo|proyecto|repositorio|skill|cli|script|visual\s+studio)\b",
    re.IGNORECASE,
)
_AFIRMA_TERMINAL = re.compile(
    r"\b(?:ejecut[eé]|corr[ií]|compil[eé]|prob[eé]|instal[eé])\s+"
    r"(?:el|la|los|las|un|una)?\s*"
    r"(?:comando|terminal|pruebas?|pytest|build|compilaci[oó]n|paquete|"
    r"script|cli|proyecto)\b",
    re.IGNORECASE,
)


def es_afirmacion_edicion(respuesta: Any) -> bool:
    """¿La respuesta afirma en pretérito que ya editó/archivó algo?"""
    t = _normalizar(respuesta)
    if not t or _NEGACION_EDICION.search(t):
        return False
    return bool(_AFIRMA_EDICION.search(t))


_AFIRMA_INICIO_TRABAJO = re.compile(
    r"\b(?:"
    r"voy\s+a\s+(?:abrir|crear|escribir|editar|modificar|generar|implementar|"
    r"ejecutar|compilar|probar|instalar|buscar|leer|construir|armar)|"
    r"empiezo\s+(?:a\s+)?(?:abrir|crear|escribir|editar|modificar|generar|"
    r"implementar|ejecutar|compilar|probar|instalar|buscar|leer|construir|armar)|"
    r"(?:empiezo|empezar[eé])\s+(?:abriendo|creando|escribiendo|editando|"
    r"modificando|generando|implementando|ejecutando|compilando|probando|"
    r"instalando|buscando|leyendo|construyendo|armando)|"
    r"empec[eé]\s+a\s+(?:abrir|crear|escribir|editar|modificar|generar|"
    r"implementar|ejecutar|compilar|probar|instalar|buscar|leer|construir|armar)|"
    r"estoy\s+(?:abriendo|creando|escribiendo|editando|modificando|generando|"
    r"implementando|ejecutando|compilando|probando|instalando|buscando|leyendo|"
    r"construyendo|armando)"
    r")\b",
    re.IGNORECASE,
)


def es_afirmacion_inicio_trabajo(respuesta: Any) -> bool:
    """Detecta que la respuesta afirma haber iniciado una operación concreta."""
    return bool(_AFIRMA_INICIO_TRABAJO.search(_normalizar(respuesta)))


def categoria_inicio_trabajo(respuesta: Any) -> str:
    """Clasifica la evidencia que debe existir antes de afirmar ese inicio."""
    t = _normalizar(respuesta)
    if not _AFIRMA_INICIO_TRABAJO.search(t):
        return ""
    if re.search(
        r"\b(?:crear|escribir|editar|modificar|generar|implementar|construir|armar|"
        r"creando|escribiendo|editando|modificando|generando|implementando|"
        r"construyendo|armando)\b",
        t,
    ):
        return "escritura"
    if re.search(
        r"\b(?:ejecutar|compilar|probar|instalar|ejecutando|compilando|probando|"
        r"instalando)\b",
        t,
    ):
        return "terminal"
    if re.search(r"\b(?:buscar|buscando)\b", t):
        return "busqueda"
    if re.search(r"\b(?:leer|leyendo)\b", t):
        return "lectura"
    if "terminal" in t:
        return "terminal"
    return "herramienta"


def categoria_trabajo_afirmado(respuesta: Any) -> str:
    """Clasifica una afirmación de inicio o finalización para exigir evidencia."""
    categoria_inicio = categoria_inicio_trabajo(respuesta)
    if categoria_inicio:
        return categoria_inicio
    t = _normalizar(respuesta)
    if es_afirmacion_edicion(respuesta):
        return "escritura"
    if _AFIRMA_TERMINAL.search(t):
        return "terminal"
    if re.search(r"\b(?:busqu[eé]|encontr[eé])\s+", t):
        return "busqueda"
    if _AFIRMA_LECTURA.search(t):
        return "lectura"
    return ""


# Un proyecto del usuario se nombra con "proyecto/repo/carpeta/..." o con una
# ruta literal. Esto habilita la exploración de código FUERA de Atenea; el
# diagnóstico de la propia app sigue yendo por es_modificacion_app.
_RE_PROYECTO = re.compile(
    r"\b(?:proyecto|repositorio|repo|workspace|carpeta|directorio|libreria|paquete)\b",
    re.IGNORECASE,
)
_RE_RUTA_USUARIO = re.compile(
    r"(?:[A-Za-z]:[\\/]|\\\\[^\\\s]+[\\/]|~[\\/])[^\s\"'“”]+"
)


def es_tarea_proyecto(texto: Any) -> bool:
    """Indica si el pedido apunta a código de un proyecto del usuario."""
    if es_modificacion_app(texto):
        return False
    return bool(_RE_RUTA_USUARIO.search(str(texto or "")) or _RE_PROYECTO.search(str(texto or "")))


def es_consulta_programacion(texto: Any) -> bool:
    """Detecta temas técnicos para consultar o investigar conocimiento reutilizable."""
    return bool(_RE_PROGRAMACION.search(str(texto or "")))


def ruta_proyecto(texto: Any) -> str:
    """Extrae la ruta que el usuario dio, si la dio; si no, devuelve ''."""
    coincidencia = _RE_RUTA_USUARIO.search(str(texto or ""))
    return coincidencia.group(0).rstrip(".,;:") if coincidencia else ""


def ruta_sugerida(texto: Any) -> str:
    """Devuelve el archivo mas probable para empezar a leer, solo como pista."""
    t = _normalizar(texto)
    # El overlay de voz tiene una implementacion Tkinter de respaldo. Sin esta
    # rama, cualquier mencion a "overlay" ganaba y el agente editaba el dock
    # PySide6 aunque el pedido dijera explicitamente "local"/"tkinter"/"voz".
    if any(k in t for k in ("tkinter", "overlay local", "overlay de voz", "voz local")):
        return "app/voz/overlay_local.py"
    if any(k in t for k in ("overlay", "barra", "dock", "esfera", "orbe", "hud")):
        return "app/ui/overlay_dock.py"
    if any(k in t for k in ("chat", "mensaje", "conversacion")):
        return "app/ui/chat_view.py"
    if any(k in t for k in ("ventana", "interfaz", "boton", "icono", "apariencia")):
        return "app/ui/main_window.py"
    if any(k in t for k in ("volumen", "voz", "tts", "audio")):
        return "app/voz/overlay_local.py"
    if any(k in t for k in ("qwen", "prompt", "regla", "clasifica", "conversacion")):
        return "brain/qwen.py"
    if any(k in t for k in ("skill", "repositorio", "github", "gitlab", "visor")):
        return "core/skill_router.py"
    if any(k in t for k in ("autorepara", "autoarregla", "modo seguro", "integridad")):
        return "core/autoreparacion.py"
    return "api/local_server.py"


_RE_COMILLAS = re.compile(r"[\"'“”‘’]([^\"'“”‘’]{2,60})[\"'“”‘’]")
_RE_MAYUSCULAS = re.compile(r"\b([A-ZÁÉÍÓÚÑ][A-ZÁÉÍÓÚÑ0-9_]{2,})\b")
_RE_IP = re.compile(r"\b(?:\d{1,3}\.){2,3}\d{1,3}\b|\b\d{2,5}\b")
# Cualquier sustantivo que introduzca un literal ("la palabra X", "la ruta Y",
# "el texto Z", "el número N") señala qué hay que buscar. No está atado a X, Y
# ni a un componente concreto: el descubrimiento decide después en qué archivo.
_RE_LITERAL_MARCADO = re.compile(
    r"\b(?:palabra|texto|nombre|letras?|titulo|etiqueta|frase|ruta|"
    r"direccion|ip|numero|numeros|valor)\s+"
    r"(?:(?:de|del|la|el|las|los)\s+){0,2}"
    r"[\"“”'‘]?([A-Za-z0-9][\w.\-]*)[\"“”'‘]?",
    re.IGNORECASE,
)


_IGNORAR_TERMINOS = {
    "tu", "mi", "la", "el", "los", "las", "un", "una", "app",
    "esto", "esta", "ese", "esa", "eso", "algo", "demas", "otros", "otras",
    "con", "sin", "para", "por", "del", "de", "que", "como",
}


def terminos_busqueda(texto: Any) -> list[str]:
    """Extrae literales probables para buscar dentro del código.

    Sin conocer el caso concreto: comillas, MAYÚSCULAS, direcciones IP y
    cualquier literal introducido por "palabra/ruta/texto/número/etiqueta".
    El usuario nunca tiene que adivinar cómo se llama el componente ni Atenea
    tiene que tener metido su ejemplo en el código.
    """
    bruto = str(texto or "")
    candidatos = [m.strip() for m in _RE_COMILLAS.findall(bruto)]
    candidatos += [m.strip() for m in _RE_MAYUSCULAS.findall(bruto)]
    candidatos += [m.strip() for m in _RE_IP.findall(bruto)]
    candidatos += [m.strip() for m in _RE_LITERAL_MARCADO.findall(bruto)]
    for m_lo in re.findall(r"\blo\s+de\s+([A-Za-z0-9_.\-]{3,30})\b", bruto, re.IGNORECASE):
        candidatos.append(m_lo.strip())
    salida: list[str] = []
    for termino in candidatos:
        if (
            termino
            and termino.lower() not in _IGNORAR_TERMINOS
            and termino not in salida
        ):
            salida.append(termino)
    return salida[:3]
