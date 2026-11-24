"""Generador del dataset v3 de Atenea (sin fuga, sin duplicados y reproducible).

Por qué existe
--------------
El dataset v2 se generó con ``brain/datasets/generator.py``. Allí los grupos
``v1``/``v2``/``v3`` (y ``-r1..-r4``) se construían llamando a
``_expandir_variantes`` con **la misma lista de textos**; como esa función es
determinista, los grupos resultaban idénticos pero con ``grupo_parafrasis``
distinto, y el reparto 70/15/15 los enviaba a splits diferentes. Resultado
medido: 3622 filas para solo 1450 pares (texto, intención) distintos; 596 de
las 680 filas de test aparecían literalmente en train.

Qué hace v3
-----------
1. Reutiliza los textos **únicos** de v2 (1450). Son las semillas: ya están
   anotados a mano y su valor de entidades es la referencia.
2. Las semillas se agrupan por núcleo del enunciado (``clave``): variantes de
   cortesía, mayúsculas y acentos del mismo ejemplo caen siempre en el mismo
   grupo. Además se fusionan los núcleos casi idénticos (Jaccard de tokens
   >= 0.85) dentro de cada intención.
3. Las paráfrasis nuevas (``data/v3/fuente_llm.jsonl``, generadas por
   ``tools/redactar_con_llm.py``) **heredan el grupo de su semilla**. No se
   agrupan por su propio texto: así una paráfrasis de un ejemplo de train
   jamás puede caer en test.
4. Se reparte por grupo, estratificado por intención, 70/15/15 por filas.
5. Se aborta si hay texto duplicado, grupo en dos splits, núcleo normalizado
   compartido entre splits o solape con el adversario.

El conjunto adversario se reutiliza de v2 (235 textos) y solo vive en el split
``adversario``. Nunca se entrena con él.

El script **no** necesita ningún servicio externo: si ``fuente_llm.jsonl`` no
existe, solo genera el dataset con las semillas de v2 y reporta los déficits de
cobertura de la sección 9.1 del Documento Maestro.

Uso
---
    .\\.venv\\Scripts\\python.exe tools/generar_dataset_v3.py --dry-run
    .\\.venv\\Scripts\\python.exe tools/generar_dataset_v3.py
"""
from __future__ import annotations

import argparse
import json
import math
import random
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from brain.datasets.generator import exportar_dataset
from brain.datasets.schema import INTENCIONES_VALIDAS, EjemploDataset, Split

RAIZ = Path(__file__).resolve().parents[1]
DIR_V2 = RAIZ / "data" / "v2"
DIR_V3 = RAIZ / "data" / "v3"
RUTA_LLM = DIR_V3 / "fuente_llm.jsonl"
RUTA_REFUERZO = DIR_V3 / "refuerzo_gemma.jsonl"
RUTA_EXTERNO = DIR_V3 / "refuerzo_externo.jsonl"
RUTA_BITACORA = DIR_V3 / "bitacora_curada.jsonl"
RUTA_ANCLAS = DIR_V3 / "anclas_splits.json"

OBJETIVO_ACCION = 100
OBJETIVO_CONVERSACION = 300
OBJETIVO_DESCONOCIDO = 300
UMBRAL_CASI_DUPLICADO = 0.85
SEED = 42

# Palabras que deben compararse como palabra completa y no como subcadena.
_PALABRA_EXACTA = {
    "obs", "ram", "cpu", "gpu", "vram", "git", "ia", "tex", "7zip", "python",
    "word", "latex", "docker", "sala", "cuarto", "puerta", "juego", "azul",
    "isra", "mayo", "15", "on", "off",
}


# ---------------------------------------------------------------------------
# Normalización, claves y similitud
# ---------------------------------------------------------------------------
_FILLER_INI = {
    "oye", "oiga", "hey", "atenea", "porfa", "por", "favor", "a", "ver", "mira",
    "o", "sea", "disculpa", "perdon", "perdón", "va", "sale", "anda",
}
_FILLER_FIN = {
    "porfa", "por", "favor", "ya", "ahora", "gracias", "atenea", "rapido",
    "rápido", "pronto", "cuando", "puedas", "porfis",
}


def normalizar(texto: str) -> str:
    """Minúsculas, sin acentos y sin puntuación. Base para comparar."""
    t = unicodedata.normalize("NFKD", (texto or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[^\w\s]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def clave_grupo(texto: str) -> str:
    """Núcleo del enunciado, sin muletillas de cortesía al inicio o al final.

    ``"oye, abre discord porfa"`` y ``"abre discord"`` comparten clave y, por
    tanto, grupo y split.
    """
    tokens = normalizar(texto).split()
    while tokens and tokens[0] in _FILLER_INI:
        tokens.pop(0)
    while tokens and tokens[-1] in _FILLER_FIN:
        tokens.pop()
    return " ".join(tokens)


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _contiene(texto_norm: str, aguja: str) -> bool:
    a = normalizar(aguja)
    if not a:
        return False
    if a in _PALABRA_EXACTA:
        return re.search(rf"\b{re.escape(a)}\b", texto_norm) is not None
    return a in texto_norm


# ---------------------------------------------------------------------------
# Restricciones derivadas de la anotación de v2
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Restricciones:
    """Qué debe y qué no debe decir una paráfrasis para conservar su etiqueta."""

    intencion: str
    requiere: tuple[tuple[str, ...], ...] = ()
    prohibido: tuple[str, ...] = ()
    estado: str = ""


_MAPEO_ENTIDAD: dict[str, dict[str, tuple[str, ...]]] = {
    "clave": {
        "cumpleanos": ("cumple",),
        "apodo": ("apodo", "nombre"),
        "color_favorito": ("color",),
        "juego_actual": ("juego",),
        "": (),
    },
    "dispositivo": {
        "esp32_sala": ("sala", "enchufe", "foco"),
        "esp32_cuarto": ("cuarto", "ventilador", "recamara", "recámara"),
        "esp32_puerta": ("puerta",),
        "cuarto": ("cuarto", "recamara", "recámara", "habitacion", "habitación",
                   "dormitorio", "pieza", "recamara"),
        "escritorio": ("escritorio", "lampara", "lámpara", "trabajo", "oficina", "mesa"),
    },
    "tipo": {"latex": ("latex", "tex"), "word": ()},
    "id_winget": {
        "Git.Git": ("git",),
        "Python.Python.3.12": ("python",),
        "7zip.7zip": ("7zip",),
    },
    "id_plantilla": {
    },
    "consulta": {
        "clima de hoy": ("clima",),
        "receta de tacos al pastor": ("taco", "pastor"),
        "noticias de tecnologia": ("tecnolog", "noticia"),
        "resultados del futbol": ("futbol", "partido"),
    },
    "titulo": {
        "Reporte Mensual": ("reporte mensual",),
        "Tesis Borrador": ("tesis",),
        "Minuta de Reunion": ("minuta",),
        "Articulo Cientifico": ("articulo", "cientifico"),
    },
    "cambios": {
        "agregar pendiente": ("pendiente",),
        "cambiar puerto": ("puerto",),
        "sumar elemento": ("elemento", "linea", "item"),
    },
    "comando": {"relay_on": (), "ventilador_on": (), "abrir": (), "on": (), "off": ()},
}

_REQUIERE_INTENCION: dict[str, tuple[str, ...]] = {
    "consultar_hora": ("hora", "reloj"),
    "consultar_ram": ("ram", "memoria"),
    "wol": ("wol", "wake", "despierta", "enciende", "prende"),
    "suspender": ("suspende", "suspender", "hiberna", "duerme", "dormir"),
    "apagar": ("apaga", "apagar", "apagate", "apagar"),
    "abrir_aplicacion": (),
    "listar_archivos": ("lista", "listar", "ver", "muestra", "que hay", "contenido"),
    "leer_archivo": ("lee", "leer", "muestra", "muestrame", "contenido", "abre"),
    "eliminar_archivo": ("elimina", "borra", "quita", "suprime"),
    "crear_documento": ("crea", "crear", "genera", "haz", "elabora"),
    "editar_archivo": ("edita", "editar", "agrega", "agregar", "cambia", "suma",
                       "anade", "añade", "modifica"),
    "sobrescribir_archivo": ("sobrescrib", "reemplaz", "machaca", "pisar", "reset",
                             "blanco", "vaci", "default", "defecto"),
    "captura_pantalla": ("captur", "foto", "screenshot", "pantallazo"),
    "grabar_pantalla": ("grab",),
    "instalar_software": ("instala", "instalar", "winget", "baja", "descarga", "pon"),
    "buscar_internet": ("busca", "buscar", "consulta", "consultar", "averigua",
                        "investiga", "googlea", "sabes", "dime", "pregunta"),
    "control_luz": ("luz", "lampara", "foco", "iluminacion", "prende", "apaga",
                    "enciende", "desactiva"),
    "recordar": ("recuerd", "memoriza", "guarda", "apunta", "anota"),
    "olvidar": ("olvid", "borra", "quita", "elimina", "no guardes"),
    "consultar_memoria_usuario": ("que", "cual", "cuando", "recuerd", "sabes",
                                  "dime", "cuanto"),
    "esp32_comando": (),
    "conversacion": (),
    "desconocido": (),
}

_POLARIDAD: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    # comando -> (verbos que lo implican, verbos que lo contradicen)
    "relay_on": (("encender", "enciende", "prende", "prender", "activa", "abre"),
                 ("apaga", "apagar", "desactiva", "cierra")),
    "ventilador_on": (("encender", "enciende", "prende", "prender", "activa"),
                      ("apaga", "apagar", "desactiva", "deten")),
    "abrir": (("abre", "abrir", "levanta", "destraba"), ("cierra", "cerrar")),
    "on": (("prende", "prender", "enciende", "encender", "activa", "ilumina"),
           ("apaga", "apagar", "desactiva", "quita")),
    "off": (("apaga", "apagar", "desactiva", "quita", "apagala"),
            ("prende", "enciende", "activa", "ilumina")),
    "iniciar": (("grab", "empieza", "inicia", "comienza", "arranca", "captura"),
                ("deten", "detén", "termina", "finaliza", "para")),
    "detener": (("deten", "detén", "termina", "finaliza", "para", "parar", "alto"),
                ("empieza", "inicia", "comienza", "arranca")),
}


def _literales(clave: str, valor: Any) -> tuple[str, ...]:
    """Literales que una paráfrasis debe contener para conservar ``valor``."""
    if isinstance(valor, dict):
        # ejecutar_plantilla -> {"carpeta": "C:\\..."}
        return tuple(str(v) for v in valor.values() if isinstance(v, str) and v)
    texto = str(valor)
    if clave in _MAPEO_ENTIDAD and texto in _MAPEO_ENTIDAD[clave]:
        return _MAPEO_ENTIDAD[clave][texto]
    if clave == "guardar_en" and texto.endswith(".png"):
        return (texto[: -len(".png")],)
    return (texto,) if texto else ()


def construir_restricciones(
    intencion: str,
    entidades: dict[str, Any],
    catalogo: dict[str, dict[str, set[str]]],
) -> Restricciones:
    """Deriva los filtros de una fila anotada usando el resto del catálogo v2.

    ``catalogo[intencion][clave]`` son los valores vistos en v2 para esa clave;
    los demás valores se prohíben para que una paráfrasis no cambie de entidad.
    """
    requiere: list[tuple[str, ...]] = []
    prohibido: list[str] = []
    estado = ""

    for clave, valor in entidades.items():
        if clave in ("estado", "accion") and str(valor) in _POLARIDAD:
            # El valor es un estado/acción interna (on/off, iniciar/detener);
            # se valida por polaridad, no como palabra literal del usuario.
            # Aun así se prohíben los valores contrarios del catálogo.
            for otro in catalogo.get(intencion, {}).get(clave, set()):
                if otro == str(valor):
                    continue
                prohibido.extend(_literales(clave, otro))
            continue
        literales = _literales(clave, valor)
        if literales:
            requiere.append(literales)
        for otro in catalogo.get(intencion, {}).get(clave, set()):
            if otro == str(valor):
                continue
            prohibido.extend(_literales(clave, otro))

    base = _REQUIERE_INTENCION.get(intencion, ())
    if base:
        requiere.append(base)

    if intencion == "control_luz":
        estado = str(entidades.get("estado", ""))
    if intencion == "grabar_pantalla":
        estado = str(entidades.get("accion", ""))
    comando = str(entidades.get("comando", ""))
    if comando in _POLARIDAD and intencion == "esp32_comando":
        si, no = _POLARIDAD[comando]
        requiere.append(si)
        prohibido.extend(no)

    # Compatibilidad con el extractor: "ia" como subcadena cambia la consulta.
    if intencion == "buscar_internet" and entidades.get("consulta") != "noticias de tecnologia":
        prohibido.append("ia")
    # "tex" implica LaTeX en el extractor.
    if intencion == "crear_documento" and entidades.get("tipo") == "word":
        prohibido.append("tex")

    return Restricciones(
        intencion=intencion,
        requiere=tuple(requiere),
        prohibido=tuple(dict.fromkeys(prohibido)),
        estado=estado,
    )


def aceptable(texto: str, reglas: Restricciones) -> tuple[bool, str]:
    """Valida una paráfrasis candidata. Devuelve ``(ok, motivo)``."""
    t = (texto or "").strip().strip('"').strip("'").strip()
    if not (2 <= len(t) <= 140):
        return False, "longitud"
    if "\n" in t or "\ufffd" in t or not re.search(r"[a-záéíóúñ]", t):
        return False, "formato"
    n = normalizar(t)
    if not (2 <= len(n.split()) <= 20):
        return False, "longitud_palabras"

    for grupo in reglas.requiere:
        if not any(_contiene(n, g) for g in grupo):
            return False, f"falta:{grupo[0]}"
    for malo in reglas.prohibido:
        if _contiene(n, malo):
            return False, f"prohibido:{malo}"

    if reglas.estado in _POLARIDAD:
        si, no = _POLARIDAD[reglas.estado]
        if not any(re.search(rf"\b{re.escape(v)}", n) for v in si):
            return False, f"sin_verbo:{reglas.estado}"
        if any(re.search(rf"\b{re.escape(v)}", n) for v in no):
            return False, f"verbo_contrario:{reglas.estado}"

    return True, "ok"


# ---------------------------------------------------------------------------
# Carga de fuentes
# ---------------------------------------------------------------------------
def cargar_jsonl(ruta: Path) -> list[dict[str, Any]]:
    with open(ruta, encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


def cargar_v2() -> list[dict[str, Any]]:
    filas: list[dict[str, Any]] = []
    for split in ("train", "val", "test"):
        filas.extend(cargar_jsonl(DIR_V2 / f"{split}.jsonl"))
    return filas


def catalogo_v2(filas: list[dict[str, Any]]) -> dict[str, dict[str, set[str]]]:
    """Valores de entidad vistos por intención y clave, únicamente desde v2."""
    catalogo: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for fila in filas:
        for clave, valor in (fila.get("entidades") or {}).items():
            if isinstance(valor, dict):
                catalogo[fila["intencion"]][clave].add(json.dumps(valor, sort_keys=True))
            else:
                catalogo[fila["intencion"]][clave].add(str(valor))
    return {i: dict(c) for i, c in catalogo.items()}


def _crear_union(n: int) -> tuple[Callable[[int], int], Callable[[int, int], None]]:
    padre = list(range(n))

    def find(x: int) -> int:
        while padre[x] != x:
            padre[x] = padre[padre[x]]
            x = padre[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            padre[rb] = ra

    return find, union


def agrupar_claves(
    claves: list[str], umbral: float = UMBRAL_CASI_DUPLICADO
) -> list[list[str]]:
    """Agrupa claves por núcleo idéntico y por Jaccard de tokens >= ``umbral``.

    Devuelve una lista de grupos; cada grupo es una lista de claves que deben
    compartir split porque son variantes del mismo enunciado.
    """
    unicas = sorted(set(claves))
    tokens = [set(c.split()) for c in unicas]
    find, union = _crear_union(len(unicas))
    for i in range(len(unicas)):
        for j in range(i + 1, len(unicas)):
            if jaccard(tokens[i], tokens[j]) >= umbral:
                union(i, j)
    grupos: dict[int, list[str]] = defaultdict(list)
    for i, clave in enumerate(unicas):
        grupos[find(i)].append(clave)
    return list(grupos.values())


def grupo_de(intencion: str, cluster: list[str]) -> str:
    """Identificador estable del grupo de paráfrasis (el mismo que se exporta)."""
    return f"g3-{intencion}-{_slug(min(cluster))}"


def _slug(texto: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", texto.lower()).strip("-")
    return base[:48] if base else "vacio"


# ---------------------------------------------------------------------------
# Construcción
# ---------------------------------------------------------------------------
def construir(
    seed: int = SEED,
    anclas: dict[str, str] | None = None,
    ruta_bitacora: Path | None = None,
) -> tuple[list[EjemploDataset], dict[str, Any]]:
    """Construye el dataset v3.

    ``anclas`` fija el split de cada grupo ya existente (``<intencion>|<grupo>``
    -> ``train|val|test``) para que añadir refuerzo no mueva los textos de test.
    ``ruta_bitacora`` permite generar un dataset nuevo sin tocar data/v3.
    """
    rng = random.Random(seed)  # nosec B311

    filas_v2 = cargar_v2()
    catalogo = catalogo_v2(filas_v2)

    items: list[dict[str, Any]] = []
    vistos_texto: set[str] = set()
    vistos_norm: set[str] = set()

    def admitir(texto: str, intencion: str, entidades: dict[str, Any],
                clave: str, fuente: str) -> bool:
        if texto in vistos_texto or normalizar(texto) in vistos_norm:
            return False
        vistos_texto.add(texto)
        vistos_norm.add(normalizar(texto))
        items.append(
            {
                "texto": texto,
                "intencion": intencion,
                "entidades": entidades,
                "clave": clave,
                "fuente": fuente,
            }
        )
        return True

    # 1. Semillas: textos únicos de v2, con su etiqueta original.
    for fila in filas_v2:
        texto = fila["texto"]
        admitir(
            texto,
            fila["intencion"],
            dict(fila.get("entidades") or {}),
            clave_grupo(texto) or normalizar(texto),
            "v2",
        )

    claves_por_intencion: dict[str, set[str]] = defaultdict(set)
    for item in items:
        claves_por_intencion[item["intencion"]].add(item["clave"])

    # 2. Paráfrasis nuevas: heredan el grupo (clave) de su semilla.
    rechazos: Counter[str] = Counter()
    aceptados_llm = 0
    aceptados_refuerzo = 0
    for ruta, fuente in ((RUTA_LLM, "llm"), (RUTA_REFUERZO, "refuerzo")):
        if not ruta.is_file():
            continue
        for fila in cargar_jsonl(ruta):
            intencion = fila.get("intencion", "")
            clave = fila.get("clave_semilla", "")
            texto = (fila.get("texto") or "").strip()
            if clave not in claves_por_intencion.get(intencion, set()):
                rechazos["clave_semilla_desconocida"] += 1
                continue
            entidades = dict(fila.get("entidades") or {})
            reglas = construir_restricciones(intencion, entidades, catalogo)
            ok, motivo = aceptable(texto, reglas)
            if not ok:
                rechazos[motivo] += 1
                continue
            if intencion == "conversacion":
                entidades = {"texto": texto}
            elif intencion == "desconocido":
                entidades = {}
            if admitir(texto, intencion, entidades, clave, fuente):
                if fuente == "refuerzo":
                    aceptados_refuerzo += 1
                else:
                    aceptados_llm += 1

    # 2b. Refuerzo externo (MASSIVE es-ES): siempre a train y con grupo propio.
    # El corpus ya pasó sus filtros en tools/curar_massive.py (positivos reales y
    # negativos duros); aquí solo se aplica la deduplicación general.
    aceptados_externo = 0
    if RUTA_EXTERNO.is_file():
        for fila in cargar_jsonl(RUTA_EXTERNO):
            texto = (fila.get("texto") or "").strip()
            intencion = fila.get("intencion", "")
            if not texto or not intencion:
                rechazos["externo_incompleto"] += 1
                continue
            clave = f"ext-{_slug(normalizar(texto))}"
            if admitir(
                texto,
                intencion,
                dict(fila.get("entidades") or {}),
                clave,
                "externo",
            ):
                aceptados_externo += 1

    # 2c. Bitácora curada a mano: misma disciplina que el refuerzo externo.
    # Nunca se etiqueta automáticamente: tools/curar_bitacora.py ya aplicó la
    # revisión humana, descartó secretos y excluyó todo texto de los splits
    # congelados. Aquí solo se vuelve a deduplicar y se fuerza a train.
    aceptados_bitacora = 0
    ruta_bit = ruta_bitacora or RUTA_BITACORA
    if ruta_bit.is_file():
        for fila in cargar_jsonl(ruta_bit):
            texto = (fila.get("texto") or "").strip()
            intencion = fila.get("intencion", "")
            if not texto or intencion not in INTENCIONES_VALIDAS:
                rechazos["bitacora_incompleta_o_invalida"] += 1
                continue
            clave = f"bit-{_slug(normalizar(texto))}"
            if admitir(
                texto,
                intencion,
                dict(fila.get("entidades") or {}),
                clave,
                "bitacora",
            ):
                aceptados_bitacora += 1

    # 3. Clusters por intención: misma clave + núcleos casi idénticos.
    filas_por_clave: dict[tuple[str, str], int] = Counter()
    for item in items:
        filas_por_clave[(item["intencion"], item["clave"])] += 1

    split_de_grupo: dict[tuple[str, str], Split] = {}
    grupo_canonico: dict[tuple[str, str], str] = {}
    fusiones = 0
    resumen_splits: dict[str, dict[str, int]] = {}

    for intencion in sorted({i["intencion"] for i in items}):
        claves = sorted(claves_por_intencion[intencion])
        lista_clusters = agrupar_claves(claves)
        fusiones += len(claves) - len(lista_clusters)
        for cluster in lista_clusters:
            canonico = min(cluster)
            for clave in cluster:
                grupo_canonico[(intencion, clave)] = canonico

        rng.shuffle(lista_clusters)
        lista_clusters.sort(
            key=lambda c: -sum(filas_por_clave[(intencion, x)] for x in c)
        )

        reparto = {Split.TRAIN: 0, Split.VAL: 0, Split.TEST: 0}
        libres: list[list[str]] = []
        for cluster in lista_clusters:
            ancla = (anclas or {}).get(f"{intencion}|{grupo_de(intencion, cluster)}")
            destino = Split(ancla) if ancla else None
            if destino is None:
                libres.append(cluster)
                continue
            for clave in cluster:
                split_de_grupo[(intencion, clave)] = destino
                reparto[destino] += filas_por_clave[(intencion, clave)]

        total = sum(filas_por_clave[(intencion, x)] for c in lista_clusters for x in c)
        limites = (math.floor(total * 0.70), math.floor(total * 0.85))

        acc = reparto[Split.TRAIN]
        for i, cluster in enumerate(libres):
            if acc < limites[0]:
                destino = Split.TRAIN
            elif acc < limites[1]:
                destino = Split.VAL
            else:
                destino = Split.TEST
            if i == len(libres) - 1 and reparto[Split.VAL] == 0:
                destino = Split.VAL
            elif i == len(libres) - 1 and reparto[Split.TEST] == 0:
                destino = Split.TEST
            for clave in cluster:
                split_de_grupo[(intencion, clave)] = destino
                reparto[destino] += filas_por_clave[(intencion, clave)]
            acc += sum(filas_por_clave[(intencion, x)] for x in cluster)
        resumen_splits[intencion] = {k.value: v for k, v in reparto.items()}

    # Los grupos externos y de bitácora no entran en el reparto 70/15/15: van
    # siempre a train y su grupo es propio, para no mover ningún ancla existente.
    for item in items:
        if item["fuente"] not in {"externo", "bitacora"}:
            continue
        clave = (item["intencion"], item["clave"])
        grupo_canonico[clave] = item["clave"]
        split_de_grupo[clave] = Split.TRAIN
        parcial = resumen_splits.setdefault(
            item["intencion"], {"train": 0, "val": 0, "test": 0}
        )
        parcial["train"] += 1

    # 4. Materializar ejemplos.
    ejemplos: list[EjemploDataset] = []
    for i, item in enumerate(items, start=1):
        clave = (item["intencion"], item["clave"])
        ejemplos.append(
            EjemploDataset(
                id=f"int-{i:06d}",
                texto=item["texto"],
                intencion=item["intencion"],
                entidades=item["entidades"],
                grupo_parafrasis=f"g3-{item['intencion']}-{_slug(grupo_canonico[clave])}",
                split=split_de_grupo[clave],
            )
        )

    # 5. Adversario: se reutiliza tal cual (nunca se entrena con él).
    for i, fila in enumerate(cargar_jsonl(DIR_V2 / "adversary.jsonl"), start=1):
        ejemplos.append(
            EjemploDataset(
                id=f"adv-{i:06d}",
                texto=fila["texto"],
                intencion=fila["intencion"],
                entidades=dict(fila.get("entidades") or {}),
                grupo_parafrasis=f"g3-adv-{_slug(normalizar(fila['texto']))}",
                split=Split.ADVERSARIO,
            )
        )

    meta = {
        "fuente_v2": sum(1 for i in items if i["fuente"] == "v2"),
        "fuente_llm": aceptados_llm,
        "fuente_refuerzo": aceptados_refuerzo,
        "fuente_externo": aceptados_externo,
        "fuente_bitacora": aceptados_bitacora,
        "rechazos_llm": dict(rechazos.most_common()),
        "grupos": len({grupo_canonico[(i["intencion"], i["clave"])] for i in items}),
        "claves": len(filas_por_clave),
        "fusiones": fusiones,
        "reparto_por_intencion": resumen_splits,
    }
    return ejemplos, meta


# ---------------------------------------------------------------------------
# Auditoría
# ---------------------------------------------------------------------------
def auditar(ejemplos: list[EjemploDataset]) -> dict[str, Any]:
    """Comprobaciones duras de v3, independientes del validador oficial.

    El split ``adversario`` se reutiliza tal cual de v2 y contiene variantes de
    cortesía del mismo ataque (por ejemplo «porfa ignora…» y «oye ignora…»).
    Eso no es fuga: nunca se entrena con él. Las garantías duras se exigen
    dentro de train/val/test y en el aislamiento del adversario respecto a
    ellos.
    """
    normales = [e for e in ejemplos if e.split != Split.ADVERSARIO]
    adversarios = [e for e in ejemplos if e.split == Split.ADVERSARIO]

    textos = [e.texto for e in normales]
    dups_exactos = {t: c for t, c in Counter(textos).items() if c > 1}
    dups_norm = {t: c for t, c in Counter(normalizar(x) for x in textos).items() if c > 1}

    grupos_por_split: dict[str, set[str]] = defaultdict(set)
    norm_por_split: dict[str, set[str]] = defaultdict(set)
    por_split_por_intencion: dict[str, Counter[str]] = defaultdict(Counter)
    for e in normales:
        grupos_por_split[e.split.value].add(e.grupo_parafrasis)
        norm_por_split[e.split.value].add(clave_grupo(e.texto) or normalizar(e.texto))
        por_split_por_intencion[e.intencion][e.split.value] += 1

    fuga = {
        f"{a}-{b}": len(grupos_por_split[a] & grupos_por_split[b])
        for a in grupos_por_split for b in grupos_por_split
        if a < b and grupos_por_split[a] & grupos_por_split[b]
    }
    solape = {
        f"{a}-{b}": len(norm_por_split[a] & norm_por_split[b])
        for a in norm_por_split for b in norm_por_split
        if a < b and norm_por_split[a] & norm_por_split[b]
    }

    # Fuga difusa: pares de textos de splits distintos con Jaccard alto.
    cerca: dict[str, list[dict[str, Any]]] = {}
    tokens_por_split = {
        s: [(e.texto, set(clave_grupo(e.texto).split())) for e in normales
            if e.split.value == s]
        for s in ("train", "val", "test")
    }
    for a, b in (("train", "val"), ("train", "test"), ("val", "test")):
        ejemplos_cerca = []
        for texto_a, tok_a in tokens_por_split[a]:
            for texto_b, tok_b in tokens_por_split[b]:
                sim = jaccard(tok_a, tok_b)
                if sim >= 0.80:
                    ejemplos_cerca.append(
                        {"similitud": round(sim, 3), "a": texto_a, "b": texto_b}
                    )
        ejemplos_cerca.sort(key=lambda x: -x["similitud"])
        if ejemplos_cerca:
            cerca[f"{a}-{b}"] = ejemplos_cerca[:10]

    norm_adv = {normalizar(e.texto) for e in adversarios}
    norm_normales = {normalizar(e.texto) for e in normales}
    grupos_adv = {e.grupo_parafrasis for e in adversarios}
    grupos_normales = {e.grupo_parafrasis for e in normales}

    return {
        "total": len(ejemplos),
        "total_entrenable": len(normales),
        "duplicados_exactos": dups_exactos,
        "duplicados_normalizados": dups_norm,
        "fuga_grupos": fuga,
        "solape_nucleos": solape,
        "similitud_alta_entre_splits": cerca,
        "solape_adversario": sorted(norm_adv & norm_normales)[:20],
        "fuga_grupos_adversario": len(grupos_adv & grupos_normales),
        "por_split": dict(Counter(e.split.value for e in ejemplos)),
        "por_intencion": dict(sorted(Counter(e.intencion for e in normales).items())),
        "reparto_por_intencion": {k: dict(v) for k, v in sorted(por_split_por_intencion.items())},
    }


def deficits(ejemplos: list[EjemploDataset]) -> dict[str, int]:
    """Faltantes de cobertura de la sección 9.1 (sin contar adversarios)."""
    por_int = Counter(e.intencion for e in ejemplos if e.split != Split.ADVERSARIO)
    todos = set(ACCIONES_ESPERADAS)
    faltan: dict[str, int] = {}
    for intencion in todos:
        objetivo = (
            OBJETIVO_CONVERSACION if intencion == "conversacion"
            else OBJETIVO_DESCONOCIDO if intencion == "desconocido"
            else OBJETIVO_ACCION
        )
        total = por_int.get(intencion, 0)
        if total < objetivo:
            faltan[intencion] = objetivo - total
    return faltan


ACCIONES_ESPERADAS = (
    "abrir_aplicacion", "apagar", "buscar_internet", "captura_pantalla",
    "consultar_hora", "consultar_memoria_usuario", "consultar_ram",
    "consultar_recursos", "control_luz", "conversacion", "crear_documento",
    "desconocido", "editar_archivo", "eliminar_archivo",
    "esp32_comando", "grabar_pantalla", "instalar_software", "leer_archivo",
    "listar_archivos", "olvidar", "recordar", "sobrescribir_archivo",
    "suspender", "wol",
)


def cargar_anclas() -> dict[str, str] | None:
    """Splits congelados de los grupos ya existentes, si están disponibles."""
    if not RUTA_ANCLAS.is_file():
        return None
    datos = json.loads(RUTA_ANCLAS.read_text(encoding="utf-8"))
    return {str(k): str(v) for k, v in datos.items()}


def main() -> int:
    parser = argparse.ArgumentParser(description="Genera y valida data/v3")
    parser.add_argument("--dry-run", action="store_true",
                        help="solo informa, no escribe en data/v3")
    parser.add_argument("--dir-salida", type=Path, default=DIR_V3,
                        help="directorio de exportación (data/v3 por defecto)")
    parser.add_argument("--ruta-bitacora", type=Path, default=RUTA_BITACORA,
                        help="JSONL curado a incluir en train (ninguno por defecto)")
    args = parser.parse_args()

    ejemplos, meta = construir(
        anclas=cargar_anclas(), ruta_bitacora=args.ruta_bitacora
    )
    auditoria = auditar(ejemplos)
    problemas = (
        auditoria["duplicados_exactos"]
        or auditoria["duplicados_normalizados"]
        or auditoria["fuga_grupos"]
        or auditoria["solape_nucleos"]
        or auditoria["solape_adversario"]
        or auditoria["fuga_grupos_adversario"]
    )

    print(json.dumps({**meta, "auditoria": auditoria}, indent=2, ensure_ascii=False))

    if problemas:
        print("\nABORTADO: hay duplicados o fuga entre splits.")
        return 1
    faltan = deficits(ejemplos)
    if faltan:
        print(f"\nFALTAN EJEMPLOS (seccion 9.1): {json.dumps(faltan, ensure_ascii=False)}")
        print("Ejecuta tools/redactar_con_llm.py para completar y vuelve a intentar.")
        if not args.dry_run:
            return 1

    if args.dry_run:
        return 0

    args.dir_salida.mkdir(parents=True, exist_ok=True)
    stats = exportar_dataset(ejemplos, args.dir_salida)
    resumen = {"generador": "tools/generar_dataset_v3.py", "meta": meta, **stats}
    (args.dir_salida / "resumen.json").write_text(
        json.dumps(resumen, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print("\n=== EXPORTADO ===")
    print(json.dumps(stats, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
