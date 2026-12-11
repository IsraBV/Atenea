"""Acuses breves ("Vale, deja te lo investigo", "Vale, abriendo...") para hacer amena la espera."""
from __future__ import annotations

import random
from typing import Any

_INVESTIGAR = (
    "Vale, deja te lo investigo.",
    "Va, deja te lo investigo.",
    "Vale, déjame te lo investigo y te digo.",
    "Va, deja investigo los detalles.",
)
_ABRIR_APP = (
    "Vale, deja te abro {app}.",
    "Va, abriendo {app}.",
    "Vale, ahorita te abro {app}.",
)
_SPOTIFY = (
    "Vale, deja te lo pongo en Spotify.",
    "Va, poniéndolo en Spotify.",
    "Vale, ya te lo reproduzco en Spotify.",
)
_ARCHIVOS_LEER = (
    "Vale, deja lo reviso.",
    "Va, déjame checar ese archivo.",
)
_ARCHIVOS_EDITAR = (
    "Vale, deja edito ese archivo.",
    "Va, aplicando los cambios.",
)
_RELLENO_PENSAMIENTO = (
    "A ver, déjame checarlo con calma.",
    "A ver, dame un segundito.",
    "A ver, deja me pongo a planearlo.",
    "A ver, déjame pensarlo bien.",
    "Va, en eso estoy.",
)
_RELLENO_PANTALLA = (
    "A ver, déjame ver qué tienes en pantalla...",
    "A ver, échale... ya le estoy echando un ojo.",
    "A ver, déjame ver qué hay por acá.",
    "A ver, deja miro qué tienes abierto.",
)
_VIDEO = (
    "Vale, deja me veo el video.",
    "Va, dame un momento mientras lo veo.",
    "Vale, ahorita le echo un ojo al video.",
)
_GENERICO = ("Vale, dame un segundo.", "Va, en eso estoy.", "Vale, ya me pongo a ello.")


def acuse_pantalla() -> str:
    """Devuelve un acuse natural e inmediato para cuando Atenea va a mirar la pantalla."""
    return random.choice(_RELLENO_PANTALLA)  # nosec B311


def acuse_para(accion: str, parametros: dict[str, Any] | None) -> str:
    """Devuelve el acuse a decir antes de ejecutar, o '' si no hace falta."""
    p = parametros or {}
    if accion == "buscar_internet":
        if str(p.get("consulta", "")) == "__fuentes__":
            return ""
        return random.choice(_INVESTIGAR)  # nosec B311
    if accion == "abrir_aplicacion":
        app = str(p.get("app", "") or "").strip()
        arg = str(p.get("argumento", "") or "").strip()
        from skills.apps import limpiar_nombre_app_o_web
        if app in {"edge", "chrome", "firefox", "brave", "navegador"} and arg:
            return limpiar_nombre_app_o_web(arg)
        nombre_bonito = limpiar_nombre_app_o_web(app)
        return nombre_bonito
    if accion == "spotify_reproducir":
        return random.choice(_SPOTIFY)  # nosec B311
    if accion in {"leer_archivo", "listar_archivos"}:
        return random.choice(_ARCHIVOS_LEER)  # nosec B311
    if accion in {"editar_archivo", "sobrescribir_archivo", "crear_documento"}:
        return random.choice(_ARCHIVOS_EDITAR)  # nosec B311
    if accion in {"captura_pantalla", "grabar_pantalla", "instalar_software"}:
        return random.choice(_GENERICO)  # nosec B311
    if accion == "analizar_video":
        return random.choice(_VIDEO)  # nosec B311
    if accion == "obs_cambiar_escena":
        esc = str(p.get("escena", "") or "").strip()
        return f"Va, cambiando a la escena {esc} en OBS." if esc else "Va, cambiando la escena en OBS."
    if accion == "obs_control":
        return "Vale, ajustando OBS."
    if accion == "modo_stream":
        acc = str(p.get("accion", "ejecutar")).strip().lower()
        if acc in {"programar", "configurar"}:
            return "Vale, vamos a configurar el modo stream."
        return "Vale, iniciando el modo stream y preparando tus aplicaciones."
    if accion == "modo_juego":
        acc = str(p.get("accion", "activar")).strip().lower()
        if acc in {"desactivar", "salir", "quitar", "apagar"}:
            return "Vale, desactivando modo juego y volviendo a perfil de trabajo."
        return "Vale, activando modo juego y optimizando recursos."
    if accion == "leer_chat_stream":
        return "Va, déjame revisar qué dice el chat del stream."
    if accion in {"investigar_y_abrir", "research_and_open"}:
        q = str(p.get("query", "") or p.get("consulta", "")).strip()
        if any(k in q.lower() for k in ("repo", "repos", "github")):
            return "Va, deja investigo esos repositorios y te abro las pestañas."
        return "Vale, deja investigo los enlaces y te abro las pestañas en tu navegador."
    if accion in {"guardar_nota", "save_note"}:
        return "Vale, guardando tu nota."
    if accion in {"abrir_pestanas", "open_tabs"}:
        return "Vale, abriendo las pestañas en el navegador."
    if accion in {"conversacion", "desconocido"}:
        return ""
    return ""
