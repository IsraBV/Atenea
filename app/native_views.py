"""Vistas nativas complementarias del panel: OBS, rutinas, notas y recordatorios.

 Todo sigue pasando por la API local (8765). Las notas son el único contenido
 que se guarda en disco desde la GUI, en un JSON local junto al resto de la
 configuración; no se inventa memoria que el backend no expone.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from tkinter import ttk

FONDO = "#0D0B14"
FONDO_PANEL = "#151221"
FONDO_TARJETA = "#1E1A2E"
TEXTO = "#EDE9F6"
TEXTO_SUAVE = "#A9A2C0"
ACENTO = "#7C6CF2"
VERDE = "#35D07F"

RUTINAS: tuple[tuple[str, str, str], ...] = (
    ("🚀 Iniciar Directo", "«Atenea, empezamos directo»", "Abre OBS, escena de bienvenida y silencia apps secundarias."),
    ("🔴 Modo Stream", "«Modo stream»", "Abre OBS Studio, Spotify y NohBoard para iniciar el directo."),
    ("☕ Pausa / Volvemos", "«Pausa de 5 minutos»", "Cambia a escena BRB y pone música lofi en Spotify."),
    ("🏁 Cierre de Directo", "«Terminamos directo»", "Guarda repetición, apaga el stream y despide por voz."),
)

RECORDATORIOS: tuple[tuple[str, str], ...] = (
    ("💧 Hidratación (Beber agua)", "Cada 45 minutos durante transmisiones."),
    ("🧘 Postura & Descanso visual", "Cada 60 minutos: pausa de 2 minutos para descansar los ojos."),
)

ESCENAS_FALLBACK: tuple[str, ...] = (
    "Charla / Cámara", "Juego / Pantalla", "Pausa / BRB", "Starting Soon", "Fin de Stream"
)

RUTA_NOTAS = Path(__file__).resolve().parents[1] / "config" / "notas_locales.json"


class PanelVistas(ttk.Frame):
    """Notebook con las vistas que el panel web mostraba fuera del chat."""

    def __init__(
        self,
        master,
        api,
        *,
        avisar: Callable[[str], None],
        enviar_chat: Callable[[str], None],
        abrir_config: Callable[[str], None],
    ) -> None:
        super().__init__(master)
        self.api = api
        self._avisar = avisar
        self._enviar_chat = enviar_chat
        self._abrir_config = abrir_config
        self._notas: list[dict[str, str]] = []
        self._escenas: list[str] = list(ESCENAS_FALLBACK)

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=6, pady=6)
        self._vistas: dict[str, ttk.Frame] = {}
        for nombre in ("Overlays/OBS", "Rutinas", "Notas", "Recordatorios", "Integraciones"):
            self._vistas[nombre] = ttk.Frame(self.notebook)
            self.notebook.add(self._vistas[nombre], text=nombre)

        self._construir_obs()
        self._construir_rutinas()
        self._construir_notas()
        self._construir_recordatorios()
        self._construir_integraciones()
        self._cargar_notas()
        self.recargar()

    def _boton(self, madre, texto: str, comando):
        return ttk.Button(madre, text=texto, command=comando)

    def _titulo(self, madre, texto: str) -> None:
        ttk.Label(madre, text=texto, font=("Segoe UI", 12, "bold")).pack(
            anchor="w", padx=12, pady=(12, 4)
        )

    def _nota(self, madre, texto: str) -> None:
        ttk.Label(madre, text=texto, foreground=TEXTO_SUAVE, wraplength=620, justify="left").pack(
            anchor="w", padx=12, pady=(0, 8)
        )

    def _en_hilo(self, objetivo, nombre: str) -> None:
        threading.Thread(target=objetivo, daemon=True, name=nombre).start()

    def _publicar(self, funcion, *argumentos) -> None:
        self.after(0, lambda: funcion(*argumentos))

    # ------------------------------------------------------------ Overlays/OBS
    def _construir_obs(self) -> None:
        madre = self._vistas["Overlays/OBS"]
        self.etiqueta_obs = ttk.Label(
            madre, text="OBS: consultando…", font=("Segoe UI", 11, "bold")
        )
        self.etiqueta_obs.pack(anchor="w", padx=12, pady=(12, 2))
        botones = ttk.Frame(madre)
        botones.pack(anchor="w", padx=12, pady=4)
        self._boton(botones, "🔴 Directo", self._toggle_directo).pack(side="left", padx=(0, 6))
        self._boton(botones, "⏺ Grabar", self._toggle_grabar).pack(side="left", padx=(0, 6))
        self._boton(botones, "📸 Capturar pantalla", self._capturar).pack(side="left")
        self._titulo(madre, "Escenas")
        self.marco_escenas = ttk.Frame(madre)
        self.marco_escenas.pack(fill="x", padx=12)
        self.etiqueta_overlay = ttk.Label(
            madre, text="Overlay de escritorio: consultando…", font=("Segoe UI", 11, "bold")
        )
        self.etiqueta_overlay.pack(anchor="w", padx=12, pady=(14, 2))
        botones_overlay = ttk.Frame(madre)
        botones_overlay.pack(anchor="w", padx=12, pady=4)
        self._boton(botones_overlay, "🚀 Lanzar overlay", self._abrir_overlay).pack(side="left", padx=(0, 6))
        self._boton(botones_overlay, "⏹️ Detener overlay", self._cerrar_overlay).pack(side="left")
        self._titulo(madre, "Browser Source para OBS")
        self._nota(madre, "Agrega esta URL como Fuente de Navegador en OBS Studio:")
        fila = ttk.Frame(madre)
        fila.pack(fill="x", padx=12)
        self.url_overlay = ttk.Entry(fila, width=48)
        self.url_overlay.insert(0, "http://127.0.0.1:8765/overlay")
        self.url_overlay.configure(state="readonly")
        self.url_overlay.pack(side="left", fill="x", expand=True)
        self._boton(fila, "Copiar URL", self._copiar_url).pack(side="left", padx=6)
        self._titulo(madre, "Chat del directo")
        fila_chat = ttk.Frame(madre)
        fila_chat.pack(fill="x", padx=12)
        self.canal_chat = ttk.Entry(fila_chat, width=20)
        self.canal_chat.pack(side="left")
        self._boton(fila_chat, "Conectar", self._conectar_chat).pack(side="left", padx=6)
        self.lista_chat = tk_listbox(madre, height=5)
        fila_mensaje = ttk.Frame(madre)
        fila_mensaje.pack(fill="x", padx=12, pady=4)
        self.mensaje_chat = ttk.Entry(fila_mensaje, width=38)
        self.mensaje_chat.pack(side="left", fill="x", expand=True)
        self.mensaje_chat.bind("<Return>", lambda _e: self._enviar_chat_obs())
        self._boton(fila_mensaje, "Enviar", self._enviar_chat_obs).pack(side="left", padx=6)

    def recargar(self) -> None:
        def tarea() -> None:
            estado: dict[str, Any] = {}
            try:
                estado = self.api.obs_estado()
            except Exception:
                pass
            overlay: dict[str, Any] = {}
            try:
                overlay = self.api.overlay_estado()
            except Exception:
                pass
            mensajes: list[Any] = []
            try:
                valores = self.api.obs_chat_mensajes().get("mensajes")
                mensajes = valores if isinstance(valores, list) else []
            except Exception:
                pass
            self._publicar(self._aplicar_estado, estado, overlay, mensajes)

        self._en_hilo(tarea, "atenea-vistas-recargar")

    def _aplicar_estado(
        self, estado: dict[str, Any], overlay: dict[str, Any], mensajes: list[Any]
    ) -> None:
        if estado:
            conectado = bool(estado.get("conectado"))
            self.etiqueta_obs.configure(
                text=(
                    f"OBS: {'🟢 conectado' if conectado else '🔴 desconectado'}"
                    f" · escena: {estado.get('escena_actual') or '—'}"
                    f" · directo: {'sí' if estado.get('transmitiendo') else 'no'}"
                    f" · grabando: {'sí' if estado.get('grabando') else 'no'}"
                )
            )
            escenas = estado.get("escenas")
            if isinstance(escenas, list) and escenas:
                self._escenas = [str(e) for e in escenas]
            self.marco_escenas.pack_forget()
            for widget in list(self.marco_escenas.winfo_children()):
                widget.destroy()
            self.marco_escenas.pack(fill="x", padx=12)
            for escena in self._escenas[:10]:
                self._boton(
                    self.marco_escenas, escena,
                    lambda e=escena: self._accion_obs("escena", {"escena": e}),
                ).pack(side="left", padx=(0, 6), pady=4, ipady=3)
        if overlay:
            activo = bool(overlay.get("activo") or overlay.get("visible"))
            self.etiqueta_overlay.configure(
                text=f"Overlay de escritorio: {'🟢 visible' if activo else '⚪ oculto'}"
            )
        self.lista_chat.delete(0, "end")
        for mensaje in mensajes[-20:]:
            if isinstance(mensaje, dict):
                usuario = str(mensaje.get("usuario") or "Espectador")
                texto = str(mensaje.get("texto") or "")
            else:
                usuario, texto = "Espectador", str(mensaje)
            self.lista_chat.insert("end", f"{usuario}: {texto[:180]}")

    def _accion_obs(self, accion: str, datos: dict[str, Any] | None = None) -> None:
        def tarea() -> None:
            try:
                respuesta = self.api.obs(accion, datos or {})
                self._publicar(self._avisar, str(respuesta.get("mensaje") or f"OBS: {accion}"))
            except Exception as exc:
                self._publicar(self._avisar, f"No pude ejecutar {accion} en OBS: {exc}")
            self.recargar()

        self._en_hilo(tarea, f"atenea-obs-{accion}")

    def _toggle_directo(self) -> None:
        self._accion_obs("directo")

    def _toggle_grabar(self) -> None:
        self._accion_obs("grabar")

    def _capturar(self) -> None:
        def tarea() -> None:
            try:
                respuesta = self.api.capturar_pantalla()
                self._publicar(self._avisar, str(respuesta.get("mensaje") or "Captura solicitada"))
            except Exception as exc:
                self._publicar(self._avisar, f"No pude capturar: {exc}")

        self._en_hilo(tarea, "atenea-captura")

    def _accion_overlay(self, accion: str) -> None:
        def tarea() -> None:
            try:
                self.api.overlay(accion)
                self._publicar(self._avisar, f"Overlay {accion}")
            except Exception as exc:
                self._publicar(self._avisar, f"No pude {accion} el overlay: {exc}")
            self.recargar()

        self._en_hilo(tarea, f"atenea-overlay-{accion}")

    def _abrir_overlay(self) -> None:
        self._accion_overlay("abrir")

    def _cerrar_overlay(self) -> None:
        self._accion_overlay("cerrar")

    def _copiar_url(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(self.url_overlay.get())
        self._avisar("URL copiada")

    def _conectar_chat(self) -> None:
        canal = self.canal_chat.get().strip().lstrip("#")
        if not canal:
            self._avisar("Escribe el canal de Twitch")
            return

        def tarea() -> None:
            try:
                respuesta = self.api.obs_chat_conectar(canal)
                self._publicar(self._avisar, str(respuesta.get("mensaje") or f"Conectando a #{canal}"))
            except Exception as exc:
                self._publicar(self._avisar, f"No pude conectar el chat: {exc}")

        self._en_hilo(tarea, "atenea-chat-conectar")

    def _enviar_chat_obs(self) -> None:
        texto = self.mensaje_chat.get().strip()
        if not texto:
            return
        self.mensaje_chat.delete(0, "end")

        def tarea() -> None:
            try:
                self.api.obs_chat_mensaje("Panel", texto)
                self.recargar()
            except Exception as exc:
                self._publicar(self._avisar, f"No pude enviar el mensaje: {exc}")

        self._en_hilo(tarea, "atenea-chat-enviar")

    # ---------------------------------------------------------------- Rutinas
    def _construir_rutinas(self) -> None:
        madre = self._vistas["Rutinas"]
        self._titulo(madre, "Rutinas y automatizaciones")
        self._nota(
            madre,
            "Secuencias de acciones preparadas para ejecutarse por voz con lenguaje natural. "
            "Al pulsarlas se envía la frase a Atenea por el mismo conductor del chat.",
        )
        for nombre, frase, detalle in RUTINAS:
            tarjeta = ttk.Frame(madre, padding=8)
            tarjeta.pack(fill="x", padx=12, pady=4)
            ttk.Label(tarjeta, text=nombre, font=("Segoe UI", 11, "bold")).pack(anchor="w")
            ttk.Label(tarjeta, text=f"Frase: {frase} → {detalle}", foreground=TEXTO_SUAVE).pack(
                anchor="w"
            )
            self._boton(
                tarjeta, "Ejecutar por voz", lambda f=frase.strip("«»"): self._enviar_chat(f)
            ).pack(anchor="w", pady=(4, 0))

    # ------------------------------------------------------------------- Notas
    def _construir_notas(self) -> None:
        madre = self._vistas["Notas"]
        self._titulo(madre, "Notas & Memoria de Atenea")
        self._nota(
            madre,
            "Notas de stream y listas de tareas guardadas en local (config/notas_locales.json). "
            "El panel web mostraba esta vista sin cablearla; aquí sí se pueden guardar notas.",
        )
        self.lista_notas = tk_listbox(madre, height=8)
        self.lista_notas.bind("<<ListboxSelect>>", self._seleccionar_nota)
        self.texto_nota = tk_text(madre, height=5)
        botones = ttk.Frame(madre)
        botones.pack(anchor="w", padx=12, pady=6)
        self._boton(botones, "Guardar nota", self._guardar_nota).pack(side="left", padx=(0, 6))
        self._boton(botones, "Borrar nota", self._borrar_nota).pack(side="left")

    def _cargar_notas(self) -> None:
        try:
            datos = json.loads(RUTA_NOTAS.read_text(encoding="utf-8"))
            self._notas = [n for n in datos if isinstance(n, dict)] if isinstance(datos, list) else []
        except Exception:
            self._notas = []
        self._mostrar_notas()

    def _mostrar_notas(self) -> None:
        self.lista_notas.delete(0, "end")
        for nota in self._notas:
            texto = str(nota.get("texto") or "").replace("\n", " ")
            self.lista_notas.insert("end", texto[:90])

    def _seleccionar_nota(self, _evento=None) -> None:
        seleccion = self.lista_notas.curselection()
        if not seleccion:
            return
        indice = int(seleccion[0])
        if indice < len(self._notas):
            self.texto_nota.delete("1.0", "end")
            self.texto_nota.insert("1.0", str(self._notas[indice].get("texto") or ""))

    def _guardar_nota(self) -> None:
        texto = self.texto_nota.get("1.0", "end").strip()
        if not texto:
            return
        seleccion = self.lista_notas.curselection()
        indice = int(seleccion[0]) if seleccion and int(seleccion[0]) < len(self._notas) else None
        if indice is not None:
            self._notas[indice]["texto"] = texto
        else:
            self._notas.append({
                "texto": texto, "creado": datetime.now().astimezone().isoformat(timespec="seconds")
            })
            indice = len(self._notas) - 1
        try:
            RUTA_NOTAS.parent.mkdir(parents=True, exist_ok=True)
            RUTA_NOTAS.write_text(
                json.dumps(self._notas, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            self._mostrar_notas()
            self.lista_notas.selection_clear(0, "end")
            self.lista_notas.selection_set(indice)
            self._avisar("Nota guardada en local")
        except Exception as exc:
            self._avisar(f"No pude guardar la nota: {exc}")

    def _borrar_nota(self) -> None:
        seleccion = self.lista_notas.curselection()
        if not seleccion:
            return
        indice = int(seleccion[0])
        if indice >= len(self._notas):
            return
        self._notas.pop(indice)
        try:
            RUTA_NOTAS.write_text(
                json.dumps(self._notas, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            self.texto_nota.delete("1.0", "end")
            self._mostrar_notas()
            self._avisar("Nota borrada")
        except Exception as exc:
            self._avisar(f"No pude borrar la nota: {exc}")

    # ----------------------------------------------------------- Recordatorios
    def _construir_recordatorios(self) -> None:
        madre = self._vistas["Recordatorios"]
        self._titulo(madre, "Recordatorios por Hora y Evento")
        self._nota(madre, "Avisos automáticos audibles o en pantalla mientras trabajas o transmites.")
        for nombre, detalle in RECORDATORIOS:
            tarjeta = ttk.Frame(madre, padding=8)
            tarjeta.pack(fill="x", padx=12, pady=4)
            fila = ttk.Frame(tarjeta)
            fila.pack(fill="x")
            ttk.Label(fila, text=nombre, font=("Segoe UI", 11, "bold")).pack(side="left")
            ttk.Label(fila, text="Activo", foreground=VERDE).pack(side="right")
            ttk.Label(tarjeta, text=detalle, foreground=TEXTO_SUAVE).pack(anchor="w")

    # ----------------------------------------------------------- Integraciones
    def _construir_integraciones(self) -> None:
        madre = self._vistas["Integraciones"]
        self._titulo(madre, "Integraciones Locales")
        self._nota(madre, "Servicios conectados con Atenea. Toda credencial se almacena en local.")
        tarjetas = (
            ("🎥 OBS Studio", "OBS WebSocket v5 en 127.0.0.1:4455 para escenas y grabación.", "Conectado"),
            ("🎵 Spotify Web API", "Control multimedia y playlists vía OAuth PKCE local.", None),
            ("💬 Discord", "Envío de notificaciones y alertas mediante webhooks locales.", "Opcional"),
            ("✈ Telegram", "Bot de alertas privadas y recordatorios móviles.", "Opcional"),
        )
        for nombre, detalle, estado in tarjetas:
            tarjeta = ttk.Frame(madre, padding=8)
            tarjeta.pack(fill="x", padx=12, pady=4)
            fila = ttk.Frame(tarjeta)
            fila.pack(fill="x")
            ttk.Label(fila, text=nombre, font=("Segoe UI", 11, "bold")).pack(side="left")
            if estado:
                color = VERDE if estado == "Conectado" else TEXTO_SUAVE
                ttk.Label(fila, text=estado, foreground=color).pack(side="right")
            else:
                self._boton(
                    fila, "Configurar", lambda: self._abrir_config("Spotify")
                ).pack(side="right")
            ttk.Label(tarjeta, text=detalle, foreground=TEXTO_SUAVE).pack(anchor="w")


def tk_listbox(madre, height: int = 6):
    from tkinter import Listbox

    lista = Listbox(
        madre, height=height, bg=FONDO_TARJETA, fg=TEXTO,
        selectbackground=ACENTO, relief="flat", highlightthickness=0,
    )
    lista.pack(fill="x", expand=True, padx=12, pady=4)
    return lista


def tk_text(madre, height: int = 5):
    from tkinter import Text

    texto = Text(
        madre, height=height, bg=FONDO_TARJETA, fg=TEXTO,
        relief="flat", highlightthickness=0, wrap="word",
    )
    texto.pack(fill="x", expand=True, padx=12, pady=4)
    return texto
