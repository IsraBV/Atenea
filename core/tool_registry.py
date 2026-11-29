"""Registro Dinámico de Herramientas de Atenea (fuente única de verdad para el cerebro).

Genera automáticamente el catálogo estructurado de herramientas disponibles a partir de:
1. `core.schemas.ACCIONES` y sus modelos Pydantic `MODELOS`.
2. Las skills dinámicas instaladas en `skills/instaladas/manifest.json`.
3. El estado real de capacidades/visores de la app (`core.capabilities`).

Así Atenea nunca opera con un catálogo manual desactualizado y puede deducir por sí
misma qué herramienta usar (y encadenar varias) ante cualquier instrucción natural.
"""
from __future__ import annotations

from typing import Any

from core import capabilities, schemas

# Descripciones semánticas claras por acción para que el LLM deduzca cuándo usarlas.
_DESCRIPCIONES: dict[str, str] = {
    "consultar_hora": "Consulta la fecha y hora actual del sistema.",
    "consultar_ram": "Consulta el uso actual de memoria RAM.",
    "consultar_recursos": "Consulta métricas del PC (CPU, RAM, GPU, disco, procesos).",
    "abrir_aplicacion": "Abre una aplicación permitida en Windows (ej. Spotify, OBS, navegador, VS Code).",
    "control_multimedia": "Controla reproducción multimedia (play, pausa, siguiente, anterior, subir/bajar volumen, silenciar).",
    "control_orbe": "Cambia color, estado visual o visibilidad del orbe flotante de Atenea.",
    "proponer_app": "Propone agregar una aplicación nueva a la lista de apps permitidas.",
    "listar_archivos": "Lista archivos y carpetas en un directorio permitido del usuario.",
    "leer_archivo": "Lee el contenido de un archivo de texto permitido del usuario.",
    "crear_documento": "Crea un documento o archivo nuevo con texto/contenido.",
    "editar_archivo": "Edita o agrega contenido en un archivo permitido del usuario.",
    "eliminar_archivo": "Elimina un archivo permitido (N3, requiere confirmación estricta).",
    "sobrescribir_archivo": "Sobrescribe completamente un archivo permitido (N3).",
    "recordar": "Guarda un dato, preferencia o recuerdo en la memoria persistente de Atenea.",
    "consultar_memoria_usuario": "Busca datos guardados previamente sobre el usuario.",
    "olvidar": "Elimina un recuerdo de la memoria persistente.",
    "buscar_internet": "Busca información actualizada en internet y devuelve resultados.",
    "investigar_y_abrir": "Investiga un tema en internet y abre resultados útiles en el navegador.",
    "abrir_pestanas": "Abre una o varias URLs en pestañas del navegador.",
    "guardar_nota": "Guarda una nota rápida.",
    "captura_pantalla": "Toma una captura de pantalla para inspección o análisis visual.",
    "grabar_pantalla": "Inicia o detiene la grabación de pantalla.",
    "spotify_reproducir": "Busca y reproduce canciones, artistas o playlists en Spotify.",
    "obs_cambiar_escena": "Cambia la escena activa en OBS Studio.",
    "obs_control": "Controla streaming/grabación en OBS Studio.",
    "modo_stream": "Activa o desactiva la configuración de modo stream.",
    "modo_juego": "Activa o desactiva el modo juego.",
    "leer_chat_stream": "Lee mensajes recientes del chat del stream.",
    "control_luz": "Controla luces inteligentes permitidas.",
    "esp32_comando": "Envía un comando a un dispositivo ESP32 permitido.",
    "wol": "Envía paquete Wake-on-LAN a un equipo permitido.",
    "escanear_seguridad": "Escanea seguridad/antivirus o auditoría local.",
    "convertir_documentos": "Convierte documentos entre formatos (PDF, DOCX, TXT, MD, etc.).",
    "mcp_listar_herramientas": "Lista herramientas disponibles en servidores MCP configurados.",
    "mcp_ejecutar_herramienta": "Ejecuta una herramienta específica de un servidor MCP.",
    "instalar_software": "Instala un programa permitido con winget (N3).",
    "ejecutar_terminal": "Ejecuta un comando permitido en terminal (N3).",
    "instalar_paquete": "Instala un paquete Python permitido (N3).",
    "configurar_confirmacion": "Cambia el modo de confirmación temporal (N3).",
    "inspeccionar_skill": "Inspecciona un repositorio/URL de skill ANTES de instalarla: revisa dependencias, compatibilidad, adaptaciones necesarias y si falta algún visor/capacidad en la app de Atenea.",
    "instalar_skill": "Instala y adapta una skill desde un repositorio/URL (copia paquete completo, crea adapter.py y detecta brechas de visor).",
    "listar_skills_instaladas": "Lista todas las skills dinámicas instaladas actualmente.",
    "ejecutar_skill": "Ejecuta una skill dinámica instalada pasándole su nombre, entrada y parámetros.",
    "generar_modelo_3d": "Genera un archivo de modelo 3D (.glb/.obj/.stl) a partir de una imagen y lo abre en el Visor 3D interactivo.",
    "consultar_capacidades_app": "Consulta qué visores UI (3D, PDF, audio, video, HTML, imagen), runtimes y hardware tiene realmente implementados la app Atenea.",
    "leer_codigo_app": "Lee código fuente dentro de la propia app Atenea (solo lectura) para diagnosticar errores o planear una mejora interna.",
    "proponer_autorreparacion": "Crea un plan completo de autorreparación o mejora interna de la app Atenea en Modo Seguro (qué falló, qué hará, cómo lo hará, diff) y pide permiso explícito al usuario sin modificar nada todavía.",
    "ejecutar_autorreparacion": "Aplica en Modo Seguro (respaldo persistente, validación AST/pytest y rollback automático) un plan de autorreparación YA aprobado explícitamente por el usuario (N3).",
}

# Acciones internas de enrutamiento que no deben listarse como herramientas ejecutables
_ACCIONES_OMITIDAS = frozenset({
    "conversacion",
    "desambiguar",
    "desconocido",
    "research_and_open",
    "save_note",
    "open_tabs",
    "apagar",
    "suspender",
})


def _resumen_parametros_modelo(accion: str) -> str:
    modelo = schemas.MODELOS.get(accion)
    if modelo is None:
        return "{}"
    campos = getattr(modelo, "model_fields", {}) or {}
    if not campos:
        return "{}"
    partes: list[str] = []
    for nombre, info in campos.items():
        req = "*" if info.is_required() else ""
        partes.append(f"{nombre}{req}")
    return "{" + ", ".join(partes) + "}"


def listar_herramientas_disponibles(*, incluir_skills_dinamicas: bool = True) -> list[dict[str, Any]]:
    """Devuelve la lista estructurada de todas las herramientas disponibles para el agente."""
    herramientas: list[dict[str, Any]] = []
    for accion, nivel in schemas.ACCIONES.items():
        if accion in _ACCIONES_OMITIDAS:
            continue
        herramientas.append({
            "nombre": accion,
            "nivel": f"N{int(nivel)}",
            "parametros": _resumen_parametros_modelo(accion),
            "descripcion": _DESCRIPCIONES.get(accion, f"Ejecuta la acción '{accion}'."),
            "origen": "nativa",
        })

    if incluir_skills_dinamicas:
        try:
            from skills.installer import _cargar_manifiesto

            man = _cargar_manifiesto()
            for nom, datos in man.get("skills", {}).items():
                desc = str(datos.get("descripcion") or f"Skill dinámica '{nom}'")
                tipo_in = str(datos.get("tipo_entrada") or "texto")
                salidas = ", ".join(datos.get("extensiones_salida") or [])
                extra = f" (entrada: {tipo_in}" + (f", salidas: {salidas}" if salidas else "") + ")"
                herramientas.append({
                    "nombre": f"ejecutar_skill(skill='{nom}')",
                    "accion_real": "ejecutar_skill",
                    "skill": nom,
                    "nivel": "N2",
                    "parametros": "{skill*, entrada, parametros}",
                    "descripcion": f"{desc}{extra}",
                    "origen": "skill_instalada",
                })
        except Exception:
            pass

    return herramientas


def generar_catalogo_texto(*, incluir_capacidades: bool = True) -> str:
    """Genera un catálogo compacto y actualizado listo para el prompt del agente."""
    herramientas = listar_herramientas_disponibles()
    lineas = ["HERRAMIENTAS DISPONIBLES (campos con * son obligatorios):"]
    for h in herramientas:
        lineas.append(f"- {h['nombre']} [{h['nivel']}] {h['parametros']}: {h['descripcion']}")
    if incluir_capacidades:
        lineas.append("")
        lineas.append(f"ESTADO DE LA APP ATENEA: {capabilities.resumen_capacidades_texto()}")
    return "\n".join(lineas)
