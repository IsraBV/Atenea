"""Enrutador cognitivo de skills y análisis de intenciones operativas.

Inspecciona dinámicamente las skills instaladas y determina de forma autónoma
cuándo una solicitud del usuario (con o sin imágenes/archivos adjuntos) requiere
la activación y ejecución real de una herramienta, eliminando alucinaciones.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from core.schemas import Propuesta

logger = logging.getLogger("atenea.core.skill_router")


def _obtener_skills_instaladas() -> dict[str, Any]:
    """Lee las skills instaladas desde el manifiesto dinámico."""
    try:
        from skills.installer import _cargar_manifiesto
        man = _cargar_manifiesto()
        return man.get("skills", {})
    except Exception:
        logger.warning(
            "No se pudo cargar el manifiesto de skills para el enrutamiento.",
            exc_info=True,
        )
        return {}


def enrutar_intencion_skill(
    texto: str,
    *,
    imagenes: list[str] | None = None,
    archivos: list[str] | None = None,
    historial: list[dict[str, Any]] | None = None,
) -> Propuesta | None:
    """Analiza la intención del usuario para mapearla a una skill instalada o nativa."""
    t_limpio = texto.strip().lower()
    if re.search(r"\bmcp\b", t_limpio):
        return None

    # Preguntas informativas o explicativas sobre qué es o para qué sirve una skill
    es_pregunta_informativa = bool(
        re.search(
            r"\b(?:para\s+qu[eé]\s+sirve|qu[eé]\s+es|sabes\s+qu[eé]\s+es|sabes\s+para\s+qu[eé]|expl[ií]came|cu[eé]ntame|c[oó]mo\s+funciona|qu[eé]\s+hace|de\s+qu[eé]\s+trata)\b",
            t_limpio,
        )
    )
    if es_pregunta_informativa:
        return None

    skills_map = _obtener_skills_instaladas()

    entrada_principal = ""
    if imagenes and len(imagenes) > 0:
        entrada_principal = imagenes[0]
    elif archivos and len(archivos) > 0:
        entrada_principal = archivos[0]

    # 0. Continuidad Multiturno: Si hay imagen adjunta y en el historial reciente
    # el usuario o Atenea hablaron de generar un modelo 3D / TripoSR / convertir imagen a 3D
    if entrada_principal and (imagenes or archivos):
        hist_reciente = ""
        if historial:
            hist_reciente = " ".join(
                str(m.get("content") or m.get("texto") or "").lower()
                for m in historial[-3:]
            )

        hubo_peticion_3d_reciente = bool(
            re.search(r"\b(?:modelo\s*3d|figura\s*3d|triposr|tripo\s*sr|3d|reconstrucci[oó]n\s*3d|espacio\s+3d|visor\s+3d)\b", hist_reciente)
            or re.search(r"\b(?:hacer\s+de\s+una\s+imagen\s+a\s+un\s+modelo|convertir\s+(?:im[aá]genes|imagen)\s+en\s+modelos\s+3d)\b", hist_reciente)
            or re.search(r"\b(?:pegar\s+una\s+captura\s+de\s+pantalla|subir\s+(?:la\s+)?imagen)\b", hist_reciente)
        )
        es_entrega_material = bool(
            re.search(r"\b(?:va\s+(?:esta\s+es\s+)?(?:la\s+)?imagen|mira\s+(?:esta\s+es\s+)?(?:la\s+)?imagen|aqu[ií]\s+(?:est[aá]|tienes|va)|esta\s+es|mira|ahora\s+con\s+esta|con\s+esta|esta|hazlo|procede|dale|usa\s+la\s+skill)\b", t_limpio)
            or len(t_limpio) < 35
        )
        if hubo_peticion_3d_reciente and (es_entrega_material or not t_limpio):
            return Propuesta(
                accion="generar_modelo_3d",
                parametros={
                    "imagen": entrada_principal,
                    "nombre": "output",
                    "formato": "glb",
                    "abrir_visor": True,
                },
                confianza=0.98,
            )

    # 1. Comprobar si el usuario menciona explícitamente alguna skill instalada
    # (o pide probar "esa skill" / "la skill recién instalada")
    pide_probar_skill = bool(
        re.search(
            r"\b(?:pon\s+a\s+prueba|prueba|probar|testea|testear|usa|usar|utiliza|utilizar|ejecuta|ejecutar|corre|correr|aplica|aplicar)\s+(?:esa\s+skill|la\s+skill|esta\s+skill|tu\s+skill)\b",
            t_limpio,
        )
        or re.search(r"\b(?:usa|utiliza|prueba|ejecuta)\s+(?:la\s+skill|esa\s+skill|esta\s+skill)\b", t_limpio)
        or re.search(r"\b(?:skill\s+3d|skill\s+de\s+triposr|skill\s+triposr)\b", t_limpio)
    )

    # 2. Buscar coincidencias con los nombres o capacidades de skills instaladas
    for nombre_skill, meta in skills_map.items():
        nombre_clean = nombre_skill.lower().replace("_", " ").replace("-", " ")
        triggers = meta.get("triggers", []) if isinstance(meta, dict) else []
        tipo_entrada = meta.get("tipo_entrada", "texto") if isinstance(meta, dict) else "texto"

        entrada_skill = entrada_principal
        if tipo_entrada == "imagen" and imagenes:
            entrada_skill = imagenes[0]
        elif tipo_entrada == "archivo" and archivos:
            entrada_skill = archivos[0]

        menciona_nombre = (
            nombre_clean in t_limpio
            or nombre_skill.lower() in t_limpio
            or (nombre_clean.split()[0] in t_limpio and len(nombre_clean.split()[0]) > 4)
            or any(trig.lower() in t_limpio for trig in triggers)
        )

        if menciona_nombre or (pide_probar_skill and len(skills_map) == 1):
            # Si es TripoSR o reconstrucción 3D (nunca interceptar xr_animator aunque mencionen 3D)
            es_triposr = "triposr" in nombre_clean or (
                nombre_skill != "xr_animator" and ("3d" in nombre_clean or "tripo" in t_limpio)
            )
            if es_triposr:
                return Propuesta(
                    accion="generar_modelo_3d",
                    parametros={
                        "imagen": entrada_skill,
                        "nombre": "output",
                        "formato": "glb",
                        "abrir_visor": True,
                    },
                    confianza=0.98,
                )

            # Para abrir XR Animator directamente en el navegador (N1, sin fricción de confirmación N2)
            if nombre_skill == "xr_animator":
                es_solo_abrir = bool(
                    re.search(
                        r"\b(?:abre|abrir|[aá]brelo|[aá]breme|open|lanza|launch|inicia|start|muestra)\b",
                        t_limpio,
                    )
                ) and not bool(
                    re.search(
                        r"\b(?:importa|importar|clona|clonar|descarga|suaviza|lista|listar|reproduce|reproducir)\b",
                        t_limpio,
                    )
                ) and not entrada_skill
                if es_solo_abrir:
                    return Propuesta(
                        accion="abrir_aplicacion",
                        parametros={"app": "xr_animator", "argumento": ""},
                        confianza=0.98,
                    )

            # Para cualquier otra skill instalada (ej. xr_animator)
            return Propuesta(
                accion="ejecutar_skill",
                parametros={
                    "skill": nombre_skill,
                    "entrada": entrada_skill or texto,
                    "parametros": {},
                    "abrir_resultado": True,
                },
                confianza=0.98,
            )

    # 3. Si pide probar una skill con una imagen pero no nombró la skill
    if pide_probar_skill and entrada_principal:
        # Si la única o última skill instalada procesa imágenes (ej: triposr)
        if any("triposr" in s or "3d" in s or "imagen" in str(meta).lower() for s, meta in skills_map.items()):
            return Propuesta(
                accion="generar_modelo_3d",
                parametros={
                    "imagen": entrada_principal,
                    "nombre": "output",
                    "formato": "glb",
                    "abrir_visor": True,
                },
                confianza=0.98,
            )

    # 4. Peticiones de modelado o reconstrucción 3D general
    if re.search(
        r"\b(?:modelo\s*3d|figura\s*3d|malla\s*3d|triposr|tripo\s*sr|"
        r"conviert(?:e|ir)\s+a\s*3d|"
        r"transform(?:a|ar|es|e)\s+(?:esta\s+|la\s+|tu\s+|esa\s+)?imagen\s+"
        r"(?:en|a)\s*(?:un\s+)?(?:modelo|modelado|figura|malla)(?:\s*3d)?|"
        r"usa(?:r)?\s+(?:tu\s+|esa\s+|la\s+)?skill\s+(?:de\s+)?"
        r"(?:modelad\w*|3d|tripos?r|tripo\s*sr)|"
        r"usa(?:r)?\s+(?:tu\s+|esa\s+|la\s+)?skill\s+para\s+"
        r"(?:hacer|convertir|transformar|generar|crear|pasar)\b.*?\b(?:modelo\s*3d|3d)|"
        r"(?:hacer|haz|convertir|transformar|generar|crear|pasar)\s+(?:de\s+)?"
        r"(?:una\s+|esta\s+|la\s+)?imagen\s+(?:en|a)\s*(?:un\s+)?modelo\s*3d|"
        r"(?:quiero|queria|deseo)\s+(?:testear|probar|poner\s+a\s+prueba)\b.*?"
        r"\b(?:skill|modelo\s*3d|3d|tripo)|"
        r"pon(?:er)?\s+(?:esta\s+|la\s+)?imagen\s+en\s+(?:un\s+)?"
        r"(?:modelado|modelo)\s*3d)\b",
        t_limpio,
    ):
        return Propuesta(
            accion="generar_modelo_3d",
            parametros={
                "imagen": entrada_principal,
                "nombre": "output",
                "formato": "glb",
                "abrir_visor": True,
            },
            confianza=0.95,
        )

    return None
