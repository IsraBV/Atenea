"""Interfaz de terminal de Atenea 0.1 (seccion 5.2 del documento).

Las acciones pasan por el orquestador. El modo /chat opt-in solo responde texto
y no puede ejecutar acciones. ``alto`` y Ctrl+C durante una confirmacion activan
la parada de emergencia (AT-13).
"""
from __future__ import annotations

from typing import Any

from app.interfaz.laguna_chat import ChatLaguna, ErrorChatLaguna
from core.integrity import verificar_nucleo
from core.orchestrator import Orquestador


def _resumen_confirmacion(accion: str, parametros: dict[str, Any]) -> str:
    if accion == "instalar_software":
        alcance = str(parametros.get("alcance", "usuario") or "usuario")
        destino = (
            "alcance sistema; Windows puede solicitar confirmación UAC"
            if alcance == "sistema"
            else "alcance solo usuario"
        )
        componente = (
            " con herramientas C++"
            if parametros.get("componente") == "vc_tools"
            else ""
        )
        return (
            f"instalar {parametros['id_winget']} desde winget "
            f"({destino}{componente})"
        )
    if accion == "grabar_pantalla":
        verbo = "iniciar" if parametros.get("accion") == "iniciar" else "detener"
        if parametros.get("motor", "ffmpeg") == "obs":
            return (
                f"{verbo} la grabacion en OBS Studio por WebSocket local "
                "(indicador visible obligatorio)"
            )
        return f"{verbo} la grabacion de pantalla con ffmpeg (indicador visible obligatorio)"
    return f"{accion} {parametros}"


def main() -> None:
    orquestador = Orquestador(origen="terminal")
    chat_laguna_habilitado = orquestador.permisos.config.laguna_chat_habilitado
    chat_laguna: ChatLaguna | None = None

    aviso = verificar_nucleo()
    if aviso:
        print(aviso)

    print("Atenea 0.1 - escribe 'salir' para terminar.")
    if chat_laguna_habilitado:
        print("Chat Laguna experimental: escribe '/chat' para entrar.")

    def activar_parada() -> None:
        try:
            detalle = orquestador.alto()
        except RuntimeError as exc:
            print(f"Parada de emergencia activa; error al detener grabación: {exc}")
            return
        print("Parada de emergencia activada.")
        if detalle is not None:
            print(detalle)

    def confirmar(accion: str, nivel: int, parametros: dict[str, Any]) -> str | None:
        print(f"\n[N{nivel}] Voy a ejecutar: {_resumen_confirmacion(accion, parametros)}")
        try:
            respuesta = input("¿Confirmas? (s/N): ")
        except (EOFError, KeyboardInterrupt):
            activar_parada()
            return None
        if respuesta.strip().lower() in {"alto", "detener", "parar"}:
            activar_parada()
            return None
        return respuesta

    while True:
        try:
            texto = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not texto:
            continue

        minusculas = texto.lower()
        if minusculas in {"salir", "exit", "quit"}:
            break
        if minusculas in {"alto", "detener", "parar"}:
            activar_parada()
            print("Usa 'reanudar' para continuar.")
            continue
        if minusculas in {"reanudar", "continuar"}:
            orquestador.reanudar()
            print("Atenea reanudada.")
            continue
        if minusculas == "estado":
            activa = "si" if orquestador.parada_activa() else "no"
            print(f"Parada de emergencia activa: {activa}")
            continue

        if minusculas == "/chat":
            if not chat_laguna_habilitado:
                print("Chat Laguna deshabilitado en config/settings.toml.")
            elif chat_laguna is not None:
                print("El chat Laguna ya esta activo.")
            else:
                chat_laguna = ChatLaguna()
                print("Chat Laguna activo: solo texto, sin herramientas ni ejecucion.")
                print("Escribe '/salir_chat' para volver al modo de acciones.")
            continue

        if minusculas == "/salir_chat":
            if chat_laguna is None:
                print("El chat Laguna no esta activo.")
            else:
                chat_laguna.limpiar()
                chat_laguna = None
                print("Chat Laguna cerrado.")
            continue

        if chat_laguna is not None:
            try:
                print(chat_laguna.responder(texto))
            except ErrorChatLaguna as exc:
                print(f"Error en chat Laguna: {exc}")
            continue

        resultado = orquestador.procesar_texto(texto, confirmador=confirmar)
        print(resultado.mensaje)


if __name__ == "__main__":
    main()
