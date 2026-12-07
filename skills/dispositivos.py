"""Skills de Atenea DeskLink (estilo TwinDesk): control multi-dispositivo local.

Permite a Atenea por voz o chat:
- Consultar estado, URL/PIN y dispositivos conectados (LAN + Android ADB).
- Iniciar o detener el Hub LAN.
- Compartir archivos de la PC hacia el teléfono/tablet o por ADB.
- Enviar texto al portapapeles de los dispositivos conectados.
- Contestar o colgar llamadas entrantes (ADB / eventos del hub).
"""
from __future__ import annotations

from typing import Any

from core.dispositivos_hub import enviar_archivo_adb, obtener_hub


def dispositivos_estado(parametros: Any = None, permisos: Any = None) -> dict[str, Any]:
    """Devuelve estado del Hub DeskLink, URL de emparejamiento, PIN y dispositivos conectados."""
    hub = obtener_hub()
    est = hub.estado()
    devs = est["dispositivos"]
    resumen_devs = (
        ", ".join(f"{d['nombre']} ({d['plataforma']})" for d in devs)
        if devs
        else "ninguno conectado todavía"
    )
    estado_txt = (
        f"Hub DeskLink ACTIVO en {est['url']} (PIN: {est['pin']}). Dispositivos: {resumen_devs}."
        if est["activo"]
        else f"Hub DeskLink apagado. Dispositivos USB/ADB detectados: {resumen_devs}. Puedes iniciarlo desde la pestaña Dispositivos o pidiéndome 'activa DeskLink'."
    )
    return {"status": "ok", "mensaje": estado_txt, "estado": est}


def dispositivos_control(parametros: Any, permisos: Any = None) -> dict[str, Any]:
    """Controla el Hub DeskLink: iniciar, detener, enviar archivo, portapapeles o contestar/colgar llamada."""
    hub = obtener_hub()
    accion = str(getattr(parametros, "accion", "") or "").strip().lower()
    valor = str(getattr(parametros, "valor", "") or "").strip()

    if accion in {"iniciar", "activar", "encender", "start"}:
        est = hub.iniciar()
        return {
            "status": "ok",
            "mensaje": f"DeskLink iniciado en {est['url']} con PIN {est['pin']}. Escanea el QR en la vista Dispositivos desde tu celular o tablet.",
            "estado": est,
        }

    if accion in {"detener", "apagar", "desactivar", "stop"}:
        est = hub.detener()
        return {"status": "ok", "mensaje": "Hub DeskLink detenido.", "estado": est}

    if accion in {"compartir_archivo", "enviar_archivo", "archivo"}:
        if not valor:
            return {"status": "error", "mensaje": "Indica la ruta del archivo a compartir."}
        # Si hay Android por ADB y piden push directo o hub está apagado, intentar ADB también
        try:
            info = hub.compartir_archivo_pc(valor)
            ok_adb, msg_adb = enviar_archivo_adb(valor)
            extra = f" Además: {msg_adb}" if ok_adb else ""
            return {
                "status": "ok",
                "mensaje": f"Archivo '{info['nombre']}' compartido en DeskLink ({info['tamano_kb']} KB).{extra}",
                "archivo": info,
            }
        except Exception as exc:
            return {"status": "error", "mensaje": str(exc)}

    if accion in {"portapapeles", "enviar_portapapeles", "clipboard"}:
        if not valor:
            try:
                from skills.clipboard import leer_portapapeles

                valor = str(leer_portapapeles().get("texto") or "")
            except Exception:
                valor = ""
        n = hub.enviar_portapapeles_a_dispositivos(valor)
        return {
            "status": "ok",
            "mensaje": f"Portapapeles enviado a {n} dispositivo(s) conectado(s).",
            "enviados": n,
        }

    if accion in {"contestar_llamada", "contestar", "responder_llamada", "colgar_llamada", "colgar", "rechazar_llamada"}:
        act = "contestar" if ("contestar" in accion or "responder" in accion) else "colgar"
        ok, msg = hub.gestionar_llamada(act)
        return {"status": "ok" if ok else "error", "mensaje": msg}

    if accion in {"control_remoto_on", "permitir_control"}:
        hub.permitir_control_remoto = True
        return {"status": "ok", "mensaje": "Control remoto de PC desde dispositivos ACTIVADO."}

    if accion in {"control_remoto_off", "bloquear_control"}:
        hub.permitir_control_remoto = False
        return {"status": "ok", "mensaje": "Control remoto de PC desde dispositivos DESACTIVADO."}

    return {
        "status": "error",
        "mensaje": f"Acción '{accion}' no reconocida. Usa: iniciar, detener, compartir_archivo, portapapeles, contestar_llamada, colgar_llamada, control_remoto_on/off.",
    }
