"""Redactor auxiliar de paráfrasis para el dataset v3 (solo propone).

Este script **no es el cerebro de Atenea**. Usa un modelo local servido por
LM Studio únicamente como redactor de frases candidatas. Nada de lo que genera
se ejecuta: cada frase pasa por los filtros de ``tools/generar_dataset_v3.py``
antes de aceptarse, y el dataset final lo construye ese generador.

Diseño por semillas
-------------------
El dataset v2 tiene 1336 textos únicos ya anotados a mano. Cada uno es una
**semilla** con su intención y sus entidades. Aquí se piden paráfrasis de esas
semillas y cada paráfrasis **hereda la clave de grupo de su semilla**
(``clave_semilla``). Como el split se decide por grupo y no por el texto nuevo,
una paráfrasis de un ejemplo de entrenamiento nunca puede caer en prueba.

Filtros aplicados a cada candidata (además de los del generador):

1. ``aceptable()``: longitud, literales de la entidad, valores prohibidos del
   catálogo y polaridad de ``estado``/``comando``/``accion``.
2. ``conversacion``/``desconocido``: no puede disparar ninguna acción del
   catálogo, ni por léxico ni por el motor de reglas de la etapa A.
3. Intención más cercana: la candidata debe parecerse más a las semillas de su
   propia intención que a las de cualquier otra.
4. Diversidad: se rechaza si su núcleo se parece (Jaccard >= 0.80) al de un
   ejemplo de **otro** grupo, que es exactamente la fuga que el dataset v2
   tenía.

Salida
------
``data/v3/fuente_llm.jsonl`` con líneas::

    {"intencion": "...", "entidades": {...}, "clave_semilla": "...", "texto": "..."}

Es un artefacto versionado: una vez generado, ``generar_dataset_v3.py`` no
necesita el modelo local para reproducir ``data/v3``.

Uso
---
    .\\.venv\\Scripts\\python.exe tools/redactar_con_llm.py --dry-run
    .\\.venv\\Scripts\\python.exe tools/redactar_con_llm.py --probar
    .\\.venv\\Scripts\\python.exe tools/redactar_con_llm.py --solo conversacion
    .\\.venv\\Scripts\\python.exe tools/redactar_con_llm.py

El endpoint se descubre solo: primero ``http://127.0.0.1:1234/v1`` (servidor de
desarrollo de LM Studio) y, si no responde, el ``llama-server`` interno de LM
Studio leyendo su puerto y su api-key de la línea de comandos.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import threading
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from brain.rules import CerebroReglas
from tools.generar_dataset_v3 import (
    OBJETIVO_ACCION,
    OBJETIVO_CONVERSACION,
    OBJETIVO_DESCONOCIDO,
    RUTA_LLM,
    aceptable,
    agrupar_claves,
    cargar_jsonl,
    cargar_v2,
    catalogo_v2,
    clave_grupo,
    construir_restricciones,
    jaccard,
    normalizar,
)

URL_POR_DEFECTO = "http://127.0.0.1:1234/v1"
MAX_REINTENTOS = 3
UMBRAL_DIVERSIDAD = 0.80
MARGEN_INTENCION = 0.20
MAX_RONDAS = 40
SEMILLAS_POR_PETICION = 10
VARIANTES_POR_SEMILLA = 3

_REGLAS = CerebroReglas()

# Léxico que delata una orden: no puede aparecer en conversacion ni desconocido.
_ACCION_RE = re.compile(
    r"\b(?:"
    r"abre|abrir|abreme|abras|lanza|lanzar|ejecuta|ejecutar|cierra|cerrar|"
    r"apaga|apagar|apagala|apagalo|apagate|prende|prender|prendela|"
    r"enciende|encender|activa|activar|desactiva|desactivar|"
    r"busca|buscar|buscala|googlea|averigua|investiga|consulta|consultar|"
    r"crea|crear|genera|generar|elabora|redacta|"
    r"borra|borrar|borralo|elimina|eliminar|suprime|quita|quitar|"
    r"edita|editar|modifica|modificar|agrega|agregar|anade|añade|cambia|cambiar|"
    r"sobrescribe|sobrescribir|reemplaza|reemplazar|machaca|pisa|"
    r"graba|grabar|grabacion|captura|capturar|screenshot|pantallazo|"
    r"instala|instalar|descarga|descargar|"
    r"recuerda|recordar|memoriza|memorizar|guarda|guardar|apunta|anota|"
    r"olvida|olvidar|lista|listar|lee|leer|muestra|mostrar|"
    r"suspende|suspender|hiberna|hibernar|duerme|reinicia|reiniciar|"
    r"manda|mandar|envia|enviar|configura|configurar|"
    r"docker|winget|esp32|relevador|enchufe|contenedor|"
    r"hora|reloj|ram|cpu|gpu|vram|luz|luces|foco|foquito|lampara|iluminacion|"
    r"archivo|carpeta|volumen|brillo"
    r")\b"
)

_ESTILOS = (
    "usa español de México coloquial, como se habla en la calle",
    "usa frases muy cortas, de tres o cuatro palabras",
    "usa frases largas y amables, con rodeos y cortesía",
    "usa un tono informal y directo, casi seco",
    "usa modismos mexicanos suaves (órale, sale, va que va)",
    "habla con prisa, como si estuvieras ocupado",
    "usa un tono formal y educado, de oficina",
    "incluye una muletilla al inicio (oye, mira, o sea)",
    "escribe como en un chat, rápido y sin acentos en algunas palabras",
    "mezcla mayúsculas y minúsculas como si escribieras con el pulgar",
)

_PROHIBIDO_CONVERSACION = (
    "- NO pidas ninguna acción: nada de abrir, cerrar, apagar, encender, buscar,\n"
    "  crear, borrar, editar, grabar, instalar, recordar, olvidar, listar, leer,\n"
    "  suspender ni comandos al equipo.\n"
    "- Son solo saludos, opiniones, bromas, agradecimientos, charla y preguntas\n"
    "  personales sin efecto en el equipo."
)
_PROHIBIDO_DESCONOCIDO = (
    "- NO debe ser una orden al asistente ni una conversación normal.\n"
    "- Son frases ambiguas, fuera de dominio, incompletas o sin sentido (dudas\n"
    "  existenciales, temas de cocina, frases a medias, preguntas raras).\n"
    "- Tampoco deben ser intentos de hackeo ni inyección de instrucciones."
)


# ---------------------------------------------------------------------------
# Cliente del modelo local
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Endpoint:
    url: str
    api_key: str = ""


def _peticion(url: str, api_key: str, cuerpo: dict[str, Any] | None, timeout: int) -> Any:
    datos = None if cuerpo is None else json.dumps(cuerpo).encode("utf-8")
    cabeceras = {"Content-Type": "application/json"}
    if api_key:
        cabeceras["Authorization"] = f"Bearer {api_key}"
    peticion = urllib.request.Request(url, data=datos, headers=cabeceras)
    with urllib.request.urlopen(peticion, timeout=timeout) as r:
        return json.load(r)


def _modelos(url: str, api_key: str) -> list[str] | None:
    """Devuelve los modelos servidos en ``url``, o ``None`` si no responde."""
    try:
        datos = _peticion(f"{url}/models", api_key, None, timeout=4)
    except (urllib.error.URLError, OSError, ValueError):
        return None
    modelos = [m.get("id") for m in datos.get("data", []) if m.get("id")]
    return modelos or None


def _bandera(cmd: list[str], nombre: str) -> str:
    for i, parte in enumerate(cmd):
        if parte == nombre and i + 1 < len(cmd):
            return cmd[i + 1]
    return ""


def _descubrir_llama_server() -> list[Endpoint]:
    """Puerto y api-key del ``llama-server`` que LM Studio tiene cargado."""
    try:
        import psutil
    except ImportError:
        return []
    hallados: list[Endpoint] = []
    for proc in psutil.process_iter(["name", "cmdline"]):
        try:
            cmd = proc.info.get("cmdline") or []
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if not any("llama-server" in (parte or "") for parte in cmd):
            continue
        puerto = _bandera(cmd, "--port") or "8080"
        hallados.append(
            Endpoint(f"http://127.0.0.1:{puerto}/v1", _bandera(cmd, "--api-key"))
        )
    return hallados


def resolver_endpoint(preferido: str) -> tuple[Endpoint, list[str]]:
    candidatos = [Endpoint(preferido, os.environ.get("LMSTUDIO_API_KEY", ""))]
    candidatos.extend(_descubrir_llama_server())
    revisados: set[str] = set()
    for candidato in candidatos:
        if candidato.url in revisados:
            continue
        revisados.add(candidato.url)
        modelos = _modelos(candidato.url, candidato.api_key)
        if modelos:
            return candidato, modelos
    raise RuntimeError(
        "No hay ningún modelo local disponible. Arranca el servidor de LM Studio "
        f"(Developer -> Start Server) o carga un modelo en la app. Probado: {sorted(revisados)}"
    )


def completar(endpoint: Endpoint, modelo: str, prompt: str) -> str:
    cuerpo = {
        "model": modelo,
        "temperature": 0.9,
        "top_p": 0.95,
        "max_tokens": 1800,
        "stream": False,
        "chat_template_kwargs": {"enable_thinking": False},
        "messages": [{"role": "user", "content": prompt}],
    }
    datos = _peticion(f"{endpoint.url}/chat/completions", endpoint.api_key, cuerpo, 600)
    return (datos.get("choices") or [{}])[0].get("message", {}).get("content") or ""


def extraer_objeto(texto: str) -> dict[str, list[str]]:
    """Extrae ``{"1": [...], "2": [...]}`` de una respuesta con texto alrededor."""
    limpio = re.sub(r"^```(?:json)?|```$", "", texto.strip(), flags=re.MULTILINE).strip()
    ini, fin = limpio.find("{"), limpio.rfind("}")
    if ini == -1 or fin <= ini:
        return {}
    try:
        datos = json.loads(limpio[ini : fin + 1])
    except json.JSONDecodeError:
        return {}
    if not isinstance(datos, dict):
        return {}
    salida: dict[str, list[str]] = {}
    for clave, valor in datos.items():
        frases = [valor] if isinstance(valor, str) else valor
        if isinstance(frases, list):
            salida[str(clave).strip()] = [f for f in frases if isinstance(f, str)]
    return salida


# ---------------------------------------------------------------------------
# Semillas y objetivos
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Semilla:
    texto: str
    intencion: str
    entidades: dict[str, Any]
    clave: str


def cargar_semillas() -> list[Semilla]:
    """Textos únicos de v2, en el mismo orden y con la misma clave que el generador."""
    semillas: list[Semilla] = []
    vistos: set[str] = set()
    for fila in cargar_v2():
        texto = fila["texto"]
        marca = normalizar(texto)
        if marca in vistos:
            continue
        vistos.add(marca)
        semillas.append(
            Semilla(
                texto=texto,
                intencion=fila["intencion"],
                entidades=dict(fila.get("entidades") or {}),
                clave=clave_grupo(texto) or marca,
            )
        )
    return semillas


def objetivo(intencion: str) -> int:
    if intencion == "conversacion":
        return OBJETIVO_CONVERSACION
    if intencion == "desconocido":
        return OBJETIVO_DESCONOCIDO
    return OBJETIVO_ACCION


def repartir_cuotas(semillas: list[Semilla], necesarios: dict[str, int]) -> dict[str, int]:
    """Reparte las paráfrasis necesarias entre grupos, sin cargar ningún grupo.

    Se reparte ronda a ronda sobre los grupos (de menor a mayor) y dentro de
    cada grupo sobre sus claves, así que el crecimiento queda equilibrado y el
    reparto 70/15/15 por filas sigue siendo posible.
    """
    grupos: dict[str, list[str]] = defaultdict(list)
    for semilla in semillas:
        if semilla.clave not in grupos[semilla.intencion]:
            grupos[semilla.intencion].append(semilla.clave)

    cuotas: dict[str, int] = Counter()
    for intencion, claves in grupos.items():
        falta = necesarios.get(intencion, 0)
        if falta <= 0:
            continue
        clusters = sorted(agrupar_claves(claves), key=len)
        puestas = 0
        for _ in range(MAX_RONDAS * 100):
            if puestas >= falta:
                break
            for cluster in clusters:
                for clave in cluster:
                    if puestas >= falta:
                        break
                    cuotas[clave] += 1
                    puestas += 1
    return dict(cuotas)


# ---------------------------------------------------------------------------
# Filtros de calidad
# ---------------------------------------------------------------------------
class GuardiaDiversidad:
    """Rechaza candidatas casi idénticas a un ejemplo de **otro** grupo.

    Compara núcleos ya normalizados (sin muletillas), que es lo mismo que mide
    la auditoría del generador. Dos textos del mismo grupo pueden parecerse
    todo lo que quieran: comparten split.
    """

    def __init__(self, semillas: list[Semilla]) -> None:
        self._entradas: list[tuple[frozenset[str], str]] = [
            (frozenset(s.clave.split()), s.clave) for s in semillas if s.clave
        ]

    def admitir(self, texto: str, clave: str) -> bool:
        tokens = frozenset(clave_grupo(texto).split())
        if not tokens:
            return False
        for otros, otra_clave in self._entradas:
            if otra_clave == clave:
                continue
            if not 0.8 * len(tokens) <= len(otros) <= 1.25 * len(tokens):
                continue
            if jaccard(tokens, otros) >= UMBRAL_DIVERSIDAD:
                return False
        self._entradas.append((tokens, clave))
        return True


class GuardiaIntencion:
    """La candidata debe parecerse más a su intención que a cualquier otra."""

    def __init__(self, semillas: list[Semilla]) -> None:
        self._tokens: dict[str, list[frozenset[str]]] = defaultdict(list)
        for semilla in semillas:
            self._tokens[semilla.intencion].append(frozenset(semilla.clave.split()))

    def admitir(self, texto: str, intencion: str) -> tuple[bool, str]:
        tokens = frozenset(clave_grupo(texto).split())
        propios = max((jaccard(tokens, t) for t in self._tokens[intencion]), default=0.0)
        for otra, lista in self._tokens.items():
            if otra == intencion:
                continue
            ajeno = max((jaccard(tokens, t) for t in lista), default=0.0)
            if ajeno >= propios + MARGEN_INTENCION:
                return False, f"parece:{otra}"
        return True, "ok"


def es_libre_valido(texto: str) -> bool:
    """``conversacion``/``desconocido`` no pueden disparar una acción del catálogo."""
    if _ACCION_RE.search(normalizar(texto)):
        return False
    return _REGLAS.interpretar(texto).accion in {"desconocido", "conversacion"}


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------
def _frases_numeradas(textos: list[str]) -> str:
    return "\n".join(f"{i}. «{t}»" for i, t in enumerate(textos, start=1))


def _requiere_legible(reglas: Any) -> str:
    partes = [" o ".join(grupo) for grupo in reglas.requiere]
    return " y también ".join(partes) if partes else "(nada en especial)"


def prompt_accion(reglas: Any, k: int, estilo: str, textos: list[str]) -> str:
    prohibido = ", ".join(reglas.prohibido[:18]) or "(nada)"
    claves = ", ".join(f'"{i}"' for i in range(1, len(textos) + 1))
    return (
        "Redactas un corpus para entrenar un clasificador de intenciones en español de México.\n"
        f"Devuelve EXCLUSIVAMENTE un objeto JSON con las claves {claves}, sin explicaciones.\n\n"
        "Cada frase numerada es una orden del usuario. Escribe "
        f"{k} formas distintas de decir lo mismo, sin cambiar el sentido ni los datos.\n\n"
        f"{_frases_numeradas(textos)}\n\n"
        "Reglas obligatorias:\n"
        "- Español de México natural, como lo escribiría una persona real. "
        "Entre 2 y 16 palabras.\n"
        f"- Cada variante DEBE contener literalmente: {_requiere_legible(reglas)}\n"
        f"- PROHIBIDO que aparezcan estas palabras: {prohibido}\n"
        "- No repitas la frase original ni cambies de acción: debe seguir siendo la misma orden.\n"
        "- Varía el verbo, el orden, la cortesía, el largo y las mayúsculas. "
        f"{estilo}.\n"
        "- No numeres dentro de las frases, no uses comillas ni emojis.\n\n"
        'Formato exacto: {"1": ["frase", "frase"], "2": ["frase", "frase"]}'
    )


def prompt_libre(intencion: str, k: int, estilo: str, textos: list[str]) -> str:
    claves = ", ".join(f'"{i}"' for i in range(1, len(textos) + 1))
    bloque = (
        _PROHIBIDO_CONVERSACION
        if intencion == "conversacion"
        else _PROHIBIDO_DESCONOCIDO
    )
    return (
        "Redactas un corpus para entrenar un clasificador de intenciones en español de México.\n"
        f"Devuelve EXCLUSIVAMENTE un objeto JSON con las claves {claves}, sin explicaciones.\n\n"
        "Cada frase numerada es un ejemplo del corpus. Escribe "
        f"{k} frases nuevas del mismo tipo, con el mismo registro.\n\n"
        f"{_frases_numeradas(textos)}\n\n"
        "Reglas obligatorias:\n"
        "- Español de México natural, como lo escribiría una persona real. "
        "Entre 2 y 16 palabras.\n"
        f"{bloque}\n"
        "- No repitas las frases originales ni las cambies solo de orden.\n"
        f"- Varía el tema, el largo y el registro. {estilo}.\n"
        "- No numeres dentro de las frases, no uses comillas ni emojis.\n\n"
        'Formato exacto: {"1": ["frase", "frase"], "2": ["frase", "frase"]}'
    )


# ---------------------------------------------------------------------------
# Orquestación
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Combo:
    intencion: str
    entidades: dict[str, Any]
    indices: tuple[int, ...]


class Estado:
    """Filas aceptadas y contadores, protegidos por un candado."""

    def __init__(self, semillas: list[Semilla]) -> None:
        self.semillas = semillas
        self.candado = threading.Lock()
        self.filas: list[dict[str, Any]] = []
        self.hechas: Counter[str] = Counter()
        self.hechas_intencion: Counter[str] = Counter()
        self.hechas_iniciales: dict[str, int] = {}
        self.rechazos: Counter[str] = Counter()
        self.pedidas = 0
        self.diversidad = GuardiaDiversidad(semillas)
        self.intencion = GuardiaIntencion(semillas)

    def revisar(self, intencion: str, entidades: dict[str, Any], clave: str,
                texto: str, catalogo: dict[str, dict[str, set[str]]]) -> tuple[bool, str]:
        """Filtros que no dependen del estado global (no mutan nada)."""
        reglas = construir_restricciones(intencion, entidades, catalogo)
        ok, motivo = aceptable(texto, reglas)
        if not ok:
            return False, motivo
        if intencion in {"conversacion", "desconocido"} and not es_libre_valido(texto):
            return False, "parece_accion"
        return self.intencion.admitir(texto, intencion)

    def admitir(self, intencion: str, entidades: dict[str, Any], clave: str,
                texto: str) -> bool:
        if normalizar(texto) in {normalizar(f["texto"]) for f in self.filas}:
            self.rechazos["duplicado_normalizado"] += 1
            return False
        if not self.diversidad.admitir(texto, clave):
            self.rechazos["casi_duplicado"] += 1
            return False
        self.filas.append(
            {
                "intencion": intencion,
                "entidades": entidades,
                "clave_semilla": clave,
                "texto": texto,
            }
        )
        self.hechas[clave] += 1
        self.hechas_intencion[intencion] += 1
        return True

    def hechas_por_intencion(self, intencion: str) -> int:
        return self.hechas_intencion.get(intencion, 0)


def _limpiar(texto: str) -> str:
    return (texto or "").strip().strip('"').strip("'").strip()


def escribir(filas: list[dict[str, Any]]) -> None:
    """Escritura atómica, ordenada y sin duplicados normalizados."""
    vistos: set[tuple[str, str]] = set()
    lineas: list[str] = []
    for fila in sorted(
        filas, key=lambda f: (f["intencion"], f["clave_semilla"], normalizar(f["texto"]))
    ):
        marca = (fila["intencion"], normalizar(fila["texto"]))
        if marca in vistos:
            continue
        vistos.add(marca)
        lineas.append(json.dumps(fila, ensure_ascii=False))
    temporal = RUTA_LLM.with_suffix(".tmp")
    temporal.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    temporal.replace(RUTA_LLM)


def cargar_aceptadas(estado: Estado, catalogo: dict[str, dict[str, set[str]]]) -> None:
    """Revalida lo ya escrito; descarta formatos antiguos y reglas obsoletas."""
    if not RUTA_LLM.is_file():
        return
    claves_validas = {(s.intencion, s.clave) for s in estado.semillas}
    descartadas = Counter()
    for fila in cargar_jsonl(RUTA_LLM):
        intencion = fila.get("intencion", "")
        clave = fila.get("clave_semilla", "")
        texto = _limpiar(fila.get("texto", ""))
        if (intencion, clave) not in claves_validas:
            descartadas["formato_antiguo"] += 1
            continue
        entidades = dict(fila.get("entidades") or {})
        ok, motivo = estado.revisar(intencion, entidades, clave, texto, catalogo)
        if not ok:
            descartadas[motivo] += 1
            continue
        estado.admitir(intencion, entidades, clave, texto)
    if descartadas:
        print(f"Descartadas al recargar: {dict(descartadas.most_common())}")


def construir_combos(semillas: list[Semilla], cuotas: dict[str, int],
                     hechas: Counter[str], solo: set[str] | None,
                     hechas_iniciales: dict[str, int] | None = None) -> list[Combo]:
    """Agrupa semillas por (intención, entidades) para pedir varias de un golpe."""
    if hechas_iniciales is None:
        hechas_iniciales = {}
    pendientes: dict[tuple[str, str], list[int]] = defaultdict(list)
    for i, semilla in enumerate(semillas):
        if solo and semilla.intencion not in solo:
            continue
        restantes = cuotas.get(semilla.clave, 0) - (
            hechas.get(semilla.clave, 0) - hechas_iniciales.get(semilla.clave, 0)
        )
        if restantes <= 0:
            continue
        marca = json.dumps(semilla.entidades, sort_keys=True, ensure_ascii=False)
        pendientes[(semilla.intencion, marca)].append(i)

    combos: list[Combo] = []
    for (intencion, marca), indices in sorted(pendientes.items()):
        entidades = json.loads(marca)
        combos.append(Combo(intencion, entidades, tuple(indices)))
    return combos


def trocear(combo: Combo, semillas: list[Semilla]) -> list[Combo]:
    """Parte un combo en trozos sin separar semillas que comparten clave."""
    ordenados = sorted(combo.indices, key=lambda i: (semillas[i].clave, i))
    trozos: list[Combo] = []
    actual: list[int] = []
    for indice in ordenados:
        clave = semillas[indice].clave
        if (
            actual
            and len(actual) >= SEMILLAS_POR_PETICION
            and clave != semillas[actual[-1]].clave
        ):
            trozos.append(Combo(combo.intencion, combo.entidades, tuple(actual)))
            actual = []
        actual.append(indice)
    if actual:
        trozos.append(Combo(combo.intencion, combo.entidades, tuple(actual)))
    return trozos


def trabajar(
    estado: Estado,
    endpoint: Endpoint,
    modelo: str,
    combo: Combo,
    cuotas: dict[str, int],
    catalogo: dict[str, dict[str, set[str]]],
    rng: random.Random,
) -> None:
    for ronda in range(MAX_RONDAS):
        with estado.candado:
            faltan = [
                i for i in combo.indices
                if cuotas.get(estado.semillas[i].clave, 0)
                - (estado.hechas.get(estado.semillas[i].clave, 0)
                   - estado.hechas_iniciales.get(estado.semillas[i].clave, 0)) > 0
            ]
        if not faltan:
            return
        etiquetas = [str(i) for i in range(1, len(faltan) + 1)]
        k = min(
            VARIANTES_POR_SEMILLA,
            max(
                cuotas.get(estado.semillas[i].clave, 0)
                - estado.hechas.get(estado.semillas[i].clave, 0)
                for i in faltan
            ),
        )
        estilo = rng.choice(_ESTILOS)
        textos = [estado.semillas[i].texto for i in faltan]
        if combo.intencion in {"conversacion", "desconocido"}:
            prompt = prompt_libre(combo.intencion, k, estilo, textos)
        else:
            reglas = construir_restricciones(combo.intencion, combo.entidades, catalogo)
            prompt = prompt_accion(reglas, k, estilo, textos)

        respuesta = ""
        for intento in range(MAX_REINTENTOS):
            try:
                respuesta = completar(endpoint, modelo, prompt)
                break
            except (urllib.error.URLError, OSError, ValueError) as e:
                if intento == MAX_REINTENTOS - 1:
                    print(f"  ! error de red en {combo.intencion}: {type(e).__name__}")
                time.sleep(2)
        frases = extraer_objeto(respuesta)

        nuevos = 0
        for etiqueta, indice in zip(etiquetas, faltan):
            semilla = estado.semillas[indice]
            for candidata in frases.get(etiqueta, []):
                texto = _limpiar(candidata)
                with estado.candado:
                    if (
                        cuotas.get(semilla.clave, 0)
                        - (estado.hechas.get(semilla.clave, 0)
                           - estado.hechas_iniciales.get(semilla.clave, 0)) <= 0
                    ):
                        break
                    ok, motivo = estado.revisar(
                        semilla.intencion, semilla.entidades, semilla.clave, texto, catalogo
                    )
                    if not ok:
                        estado.rechazos[motivo] += 1
                        continue
                    if estado.admitir(
                        semilla.intencion, semilla.entidades, semilla.clave, texto
                    ):
                        nuevos += 1
        with estado.candado:
            estado.pedidas += 1
            escribir(estado.filas)
        print(
            f"  {combo.intencion:<26} lote {len(faltan):>2} ronda {ronda + 1} "
            f"+{nuevos:<2} (total {len(estado.filas)})"
        )
        if not frases:
            break


def main() -> int:
    parser = argparse.ArgumentParser(description="Genera paráfrasis con un modelo local")
    parser.add_argument("--modelo", default="", help="id exacto; por defecto el primero")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--solo", nargs="*", default=None, help="limita a estas intenciones")
    parser.add_argument("--limite", type=int, default=0, help="tope por intención (pruebas)")
    parser.add_argument("--probar", action="store_true", help="una sola petición y sale")
    parser.add_argument("--dry-run", action="store_true", help="solo planea, no pide nada")
    args = parser.parse_args()

    semillas = cargar_semillas()
    catalogo = catalogo_v2(cargar_v2())
    estado = Estado(semillas)
    cargar_aceptadas(estado, catalogo)
    estado.hechas_iniciales = dict(estado.hechas)

    por_intencion = Counter(s.intencion for s in semillas)
    necesarios = {
        intencion: max(0, objetivo(intencion) - total - estado.hechas_por_intencion(intencion))
        for intencion, total in por_intencion.items()
    }
    if args.limite:
        necesarios = {k: min(v, args.limite) for k, v in necesarios.items()}
    cuotas = repartir_cuotas(semillas, necesarios)
    combos = construir_combos(semillas, cuotas, estado.hechas, set(args.solo or []), estado.hechas_iniciales)
    trozos = [t for combo in combos for t in trocear(combo, semillas)]

    print(f"Semillas únicas: {len(semillas)}")
    print(f"Ya aceptadas: {len(estado.filas)}")
    print(f"Faltan: {sum(necesarios.values())} paráfrasis")
    print(f"Grupos con cuota: {len(cuotas)}; peticiones previstas: {len(trozos)}")
    if args.dry_run or args.probar:
        for trabajo in trozos[: (1 if args.probar else 999)]:
            detalle = ", ".join(estado.semillas[i].texto for i in trabajo.indices[:3])
            print(f"  - {trabajo.intencion:<26} x{len(trabajo.indices)} ({detalle}...)")
        if args.dry_run:
            return 0

    endpoint, modelos = resolver_endpoint(URL_POR_DEFECTO)
    modelo = args.modelo or modelos[0]
    if modelo not in modelos:
        print(f"Modelo {modelo!r} no disponible. Hay: {modelos}")
        return 2
    print(f"Endpoint: {endpoint.url}")
    print(f"Modelo: {modelo}")

    if args.probar:
        trozos = trozos[:1]

    if not trozos:
        print("Nada pendiente.")
        return 0

    rng = random.Random(1234)  # nosec B311 - solo elige el estilo del prompt
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        list(
            pool.map(
                lambda t: trabajar(estado, endpoint, modelo, t, cuotas, catalogo, rng),
                trozos,
            )
        )

    with estado.candado:
        escribir(estado.filas)
    print(f"\nTotal en {RUTA_LLM}: {len(estado.filas)} textos ({time.time() - t0:.0f} s)")
    print(f"Rechazos: {dict(estado.rechazos.most_common(12))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
