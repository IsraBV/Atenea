"""Registro de skills disponibles (seccion 5.3 del Documento Maestro V5.0).

Una skill es una funcion concreta con parametros ya validados por el
orquestador. Si una accion no tiene skill, el orquestador la marca como error
en vez de improvisar.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from skills.antivirus import escanear_seguridad
from skills.autoreparacion_skill import (
    buscar_en_codigo_app,
    consultar_capacidades_app,
    ejecutar_autorreparacion,
    leer_codigo_app,
    proponer_autorreparacion,
)
from skills.converter import convertir_documentos
from skills.installer import inspeccionar_skill, instalar_skill, listar_skills_instaladas
from skills.modelo_3d import generar_modelo_3d
from skills.proyectos import buscar_en_proyecto
from skills.project_workbench import (
    analizar_proyecto,
    aplicar_cambios_proyecto,
    ejecutar_pruebas_proyecto,
    revertir_cambios_proyecto,
)
from skills.programming_learning import (
    consultar_aprendizaje_programacion,
    guardar_aprendizaje_programacion,
    investigar_programacion,
    verificar_aprendizaje_programacion,
)
from skills.clipboard import copiar_portapapeles, leer_portapapeles
from skills.dispositivos import dispositivos_control, dispositivos_estado
from skills.dev_tools import (
    abrir_en_vscode,
    actualizar_plan,
    delegar_subtarea,
    explorar_repositorio,
    git_inspeccionar,
    git_operar,
    verificar_codigo_proyecto,
)
from skills.dynamic_runner import ejecutar_skill
from skills.apps import abrir_aplicacion, abrir_pestanas_skill
from skills.browser_control import (
    interactuar_pagina_navegador,
    leer_pagina_navegador,
    navegar_navegador,
)
from skills.discord_desktop import controlar_discord_escritorio
from skills.configuracion import proponer_app
from skills.files import (
    buscar_archivos,
    buscar_en_archivos,
    crear_documento,
    editar_archivo,
    eliminar_archivo,
    leer_archivo,
    listar_archivos,
    sobrescribir_archivo,
)
from skills.gmail import buscar_correos as gmail_buscar
from skills.gmail import enviar_correo as gmail_enviar
from skills.gmail import leer_correo as gmail_leer
from skills.game_mode import modo_juego
from skills.hardware import apagar, control_luz, suspender, wol
from skills.ingenieria_inversa import analizar_ingenieria_inversa
from skills.mcp_bridge import mcp_ejecutar_herramienta, mcp_listar_herramientas
from skills.memory import buscar_memoria_profunda, consultar_memoria_usuario, olvidar, recordar
from skills.scheduler_skill import (
    cancelar_tarea_programada,
    listar_tareas_programadas,
    programar_tarea,
)
from skills.multimedia import control_multimedia
from skills.notes import guardar_nota
from skills.obs import cambiar_escena as obs_cambiar_escena
from skills.obs import control_obs as obs_control
from skills.orbe import control_orbe
from skills.avatar_control import control_avatar
from skills.game_mode import modo_juego
from skills.research_and_open import investigar_y_abrir
from skills.screen_capture import (
    captura_pantalla,
    grabar_pantalla,
    instalar_software,
)
from skills.ui_windows import inspeccionar_ui
from skills.aprendizaje_uso import generar_resumen_aprendizaje
from skills.seguridad import configurar_confirmacion
from skills.spotify import reproducir as spotify_reproducir
from skills.stream_chat import leer_chat_stream
from skills.stream_mode import modo_stream
from skills.system_info import consultar_hora, consultar_ram, consultar_recursos
from skills.terminal import (
    detener_proceso_fondo,
    ejecutar_terminal,
    iniciar_proceso_fondo,
    instalar_paquete,
    ver_proceso_fondo,
)
from skills.video_understanding import analizar_video
from skills.web_research import buscar_internet
from skills.youtube import control_youtube

Skill = Callable[[Any, Any], Any]

REGISTRO: dict[str, Skill] = {
    # N0
    "consultar_hora": consultar_hora,
    "consultar_ram": consultar_ram,
    "consultar_recursos": consultar_recursos,
    "leer_chat_stream": leer_chat_stream,
    "mcp_listar_herramientas": mcp_listar_herramientas,
    "listar_skills_instaladas": listar_skills_instaladas,
    "inspeccionar_skill": inspeccionar_skill,
    "consultar_capacidades_app": consultar_capacidades_app,
    "buscar_en_codigo_app": buscar_en_codigo_app,
    "leer_codigo_app": leer_codigo_app,
    "proponer_autorreparacion": proponer_autorreparacion,
    "actualizar_plan": actualizar_plan,
    "listar_tareas_programadas": listar_tareas_programadas,
    # N0 (solo propone; no escribe configuracion)
    "proponer_app": proponer_app,
    # N1
    "abrir_aplicacion": abrir_aplicacion,
    "control_multimedia": control_multimedia,
    "control_youtube": control_youtube,
    "analizar_video": analizar_video,
    "control_orbe": control_orbe,
    "control_avatar": control_avatar,
    "listar_archivos": listar_archivos,
    "leer_archivo": leer_archivo,
    "buscar_en_archivos": buscar_en_archivos,
    "buscar_archivos": buscar_archivos,
    "git_inspeccionar": git_inspeccionar,
    "verificar_codigo_proyecto": verificar_codigo_proyecto,
    "explorar_repositorio": explorar_repositorio,
    "abrir_en_vscode": abrir_en_vscode,
    "delegar_subtarea": delegar_subtarea,
    "buscar_memoria_profunda": buscar_memoria_profunda,
    "cancelar_tarea_programada": cancelar_tarea_programada,
    "leer_portapapeles": leer_portapapeles,
    "dispositivos_estado": dispositivos_estado,
    "dispositivos_control": dispositivos_control,
    "copiar_portapapeles": copiar_portapapeles,
    "ver_proceso_fondo": ver_proceso_fondo,
    "buscar_en_proyecto": buscar_en_proyecto,
    "analizar_proyecto": analizar_proyecto,
    "aplicar_cambios_proyecto": aplicar_cambios_proyecto,
    "ejecutar_pruebas_proyecto": ejecutar_pruebas_proyecto,
    "revertir_cambios_proyecto": revertir_cambios_proyecto,
    "guardar_aprendizaje_programacion": guardar_aprendizaje_programacion,
    "consultar_aprendizaje_programacion": consultar_aprendizaje_programacion,
    "verificar_aprendizaje_programacion": verificar_aprendizaje_programacion,
    "investigar_programacion": investigar_programacion,
    "recordar": recordar,
    "consultar_memoria_usuario": consultar_memoria_usuario,
    "olvidar": olvidar,
    "control_luz": control_luz,
    "captura_pantalla": captura_pantalla,
    "inspeccionar_ui": inspeccionar_ui,
    "generar_resumen_aprendizaje": generar_resumen_aprendizaje,
    "obs_cambiar_escena": obs_cambiar_escena,
    "obs_control": obs_control,
    "modo_stream": modo_stream,
    "modo_juego": modo_juego,
    "investigar_y_abrir": investigar_y_abrir,
    "research_and_open": investigar_y_abrir,
    "guardar_nota": guardar_nota,
    "save_note": guardar_nota,
    "gmail_buscar": gmail_buscar,
    "gmail_leer": gmail_leer,
    "abrir_pestanas": abrir_pestanas_skill,
    "open_tabs": abrir_pestanas_skill,
    "navegar_navegador": navegar_navegador,
    "leer_pagina_navegador": leer_pagina_navegador,
    "interactuar_pagina_navegador": interactuar_pagina_navegador,
    "control_discord_escritorio": controlar_discord_escritorio,
    "generar_modelo_3d": generar_modelo_3d,
    # N2
    "crear_documento": crear_documento,
    "editar_archivo": editar_archivo,
    "wol": wol,
    "grabar_pantalla": grabar_pantalla,
    "spotify_reproducir": spotify_reproducir,
    "buscar_internet": buscar_internet,
    "mcp_ejecutar_herramienta": mcp_ejecutar_herramienta,
    "escanear_seguridad": escanear_seguridad,
    "analizar_ingenieria_inversa": analizar_ingenieria_inversa,
    "convertir_documentos": convertir_documentos,
    "instalar_skill": instalar_skill,
    "ejecutar_skill": ejecutar_skill,
    "git_operar": git_operar,
    "programar_tarea": programar_tarea,
    "detener_proceso_fondo": detener_proceso_fondo,
    # N3
    "gmail_enviar": gmail_enviar,
    "eliminar_archivo": eliminar_archivo,
    "sobrescribir_archivo": sobrescribir_archivo,
    "apagar": apagar,
    "suspender": suspender,
    "instalar_software": instalar_software,
    "ejecutar_terminal": ejecutar_terminal,
    "iniciar_proceso_fondo": iniciar_proceso_fondo,
    "instalar_paquete": instalar_paquete,
    "configurar_confirmacion": configurar_confirmacion,
    "ejecutar_autorreparacion": ejecutar_autorreparacion,
}


def ejecutar(accion: str, parametros: Any, permisos: Any) -> Any:
    skill = REGISTRO.get(accion)
    if skill is None:
        raise NotImplementedError(f"skill no implementada en este hito: {accion}")
    return skill(parametros, permisos)


def _cargar_skills_dinamicas_al_inicio() -> None:
    """Carga en REGISTRO cualquier skill dinámica previamente instalada en manifest.json."""
    try:
        from skills.installer import _cargar_manifiesto
        man = _cargar_manifiesto()
        for nom, datos in man.get("skills", {}).items():
            def _crear_handler(nombre_skill: str, info_skill: dict[str, Any]):
                def _handler(params: Any = None, perms: Any = None) -> dict[str, Any]:
                    return {"skill": nombre_skill, "info": info_skill, "status": "ok"}
                return _handler
            h = _crear_handler(nom, datos)
            REGISTRO[f"skill_{nom}"] = h
            REGISTRO[nom] = h
    except Exception:
        pass


_cargar_skills_dinamicas_al_inicio()
