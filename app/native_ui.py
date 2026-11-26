"""Ventana nativa de Atenea con Tkinter (sin Edge WebView2).

La interfaz habla con la API local por HTTP, igual que el panel web, pero se
dibuja con widgets nativos: no inicia navegador embebido, no crea procesos
``msedgewebview2.exe`` y mantiene el consumo de RAM/GPU al mínimo.

Reglas de diseño:
- Tkinter solo toca widgets en el hilo principal.
- Toda petición HTTP se hace en un hilo daemon y vuelve por ``root.after``.
- El texto del chat se muestra tal cual llega; la API ya se encarga del TTS.
"""
from __future__ import annotations

import json
import queue
import threading
from pathlib import Path
from typing import Any, Callable
from urllib.request import Request, urlopen

RAIZ = Path(__file__).resolve().parents[1]
BASE_API = "http://127.0.0.1:8765"

FONDO = "#0D0B14"
FONDO_PANEL = "#151221"
FONDO_TARJETA = "#1E1A2E"
TEXTO = "#EDE9F6"
TEXTO_SUAVE = "#A9A2C0"
ACENTO = "#7C6CF2"
USUARIO = "#8FD6FF"


class ApiLocal:
    """Cliente mínimo de la API local con la cabecera de token correcta."""

    def __init__(self, token: str, base: str = BASE_API) -> None:
        self.token = str(token or "")
        self.base = base.rstrip("/")

    def peticion(
        self,
        metodo: str,
        ruta: str,
        datos: dict[str, Any] | None = None,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        cuerpo = json.dumps(datos).encode("utf-8") if datos is not None else None
        cabeceras = {"X-Atenea-Token": self.token}
        if cuerpo is not None:
            cabeceras["Content-Type"] = "application/json"
        peticion = Request(
            self.base + ruta,
            data=cuerpo,
            headers=cabeceras,
            method=metodo,
        )
        with urlopen(peticion, timeout=timeout) as respuesta:  # nosec B310 - loopback
            return json.loads(respuesta.read().decode("utf-8", errors="replace"))

    def listar_chats(self) -> list[dict[str, Any]]:
        datos = self.peticion("GET", "/chats")
        chats = datos.get("chats")
        return [c for c in chats if isinstance(c, dict)] if isinstance(chats, list) else []

    def crear_chat(self, titulo: str = "Nuevo chat") -> dict[str, Any] | None:
        datos = self.peticion("POST", "/chats", {"titulo": titulo})
        chat = datos.get("chat")
        return chat if isinstance(chat, dict) else None

    def obtener_chat(self, chat_id: str) -> dict[str, Any]:
        return self.peticion("GET", f"/chats/{chat_id}")

    def enviar(self, texto: str, chat_id: str | None = None) -> dict[str, Any]:
        enviar: dict[str, Any] = {"texto": texto}
        if chat_id:
            enviar["chat_id"] = chat_id
        return self.peticion("POST", "/chat", enviar, timeout=300.0)

    def orbe_estado(self) -> dict[str, Any]:
        return self.peticion("GET", "/orbe/estado", timeout=3.0)

    def perfil_estado(self) -> dict[str, Any]:
        return self.peticion("GET", "/perfil-qwen/estado", timeout=3.0)


class VentanaAtenea:
    """Ventana principal nativa: chats a la izquierda, conversación a la derecha."""

    def __init__(
        self,
        token: str,
        al_salir: Callable[[], None] | None = None,
        al_cerrar: Callable[[], None] | None = None,
    ) -> None:
        import tkinter as tk
        from tkinter import ttk

        self._tk = tk
        self._ttk = ttk
        self.api = ApiLocal(token)
        self._al_salir = al_salir
        self._al_cerrar = al_cerrar
        self._chat_actual: str | None = None
        self._enviando = False
        self._sondeando = False
        self._cola: queue.Queue[tuple[Callable[..., None], tuple[Any, ...]]] = queue.Queue()

        self.root = tk.Tk()
        self.root.title("Atenea")
        self.root.geometry("1160x800")
        self.root.minsize(900, 620)
        self.root.configure(bg=FONDO)
        icono = RAIZ / "api" / "panel" / "icon.ico"
        if icono.exists():
            try:
                self.root.iconbitmap(str(icono))
            except Exception:
                pass

        self._estilo = ttk.Style()
        try:
            self._estilo.theme_use("clam")
        except Exception:
            pass
        self._estilo.configure("Atenea.TFrame", background=FONDO)
        self._estilo.configure("Panel.TFrame", background=FONDO_PANEL)
        self._estilo.configure("Atenea.TButton", background=ACENTO, foreground="#FFFFFF")
        self._estilo.configure("Atenea.TEntry", fieldbackground=FONDO_TARJETA, foreground=TEXTO)

        self._construir()
        self.root.protocol("WM_DELETE_WINDOW", self._cerrar)
        self.root.after(80, self._drenar_cola)
        self._programar_estado()
        self._cargar_chats()

    def _publicar(self, funcion: Callable[..., None], *argumentos: Any) -> None:
        """Encola una acción de UI para ejecutarla en el hilo de Tkinter."""
        self._cola.put((funcion, argumentos))

    def _drenar_cola(self) -> None:
        while True:
            try:
                funcion, argumentos = self._cola.get_nowait()
            except queue.Empty:
                break
            try:
                funcion(*argumentos)
            except Exception:
                pass
        self.root.after(80, self._drenar_cola)

    def _construir(self) -> None:
        tk = self._tk
        ttk = self._ttk

        contenedor = ttk.Frame(self.root, style="Atenea.TFrame")
        contenedor.pack(fill="both", expand=True, padx=10, pady=10)

        izquierda = ttk.Frame(contenedor, style="Panel.TFrame", width=250)
        izquierda.pack(side="left", fill="y", padx=(0, 10))
        izquierda.pack_propagate(False)

        tk.Label(
            izquierda, text="Atenea", bg=FONDO_PANEL, fg=TEXTO,
            font=("Segoe UI", 15, "bold"),
        ).pack(anchor="w", padx=12, pady=(12, 6))

        tk.Button(
            izquierda, text="+  Nuevo chat", command=self._nuevo_chat,
            bg=ACENTO, fg="#FFFFFF", relief="flat", borderwidth=0,
            activebackground=ACENTO, cursor="hand2",
        ).pack(fill="x", padx=10, pady=(4, 10), ipady=6)

        self.lista = tk.Listbox(
            izquierda, bg=FONDO_TARJETA, fg=TEXTO, selectbackground=ACENTO,
            selectforeground="#FFFFFF", relief="flat", highlightthickness=0,
            font=("Segoe UI", 10),
        )
        self.lista.pack(fill="both", expand=True, padx=8, pady=(0, 10))
        self.lista.bind("<<ListboxSelect>>", self._seleccionar_chat)

        derecha = ttk.Frame(contenedor, style="Atenea.TFrame")
        derecha.pack(side="right", fill="both", expand=True)

        cabecera = ttk.Frame(derecha, style="Panel.TFrame")
        cabecera.pack(fill="x", pady=(0, 8))
        self.etiqueta_estado = tk.Label(
            cabecera, text="●  Conectando…", bg=FONDO_PANEL, fg=TEXTO_SUAVE,
            font=("Segoe UI", 10), anchor="w",
        )
        self.etiqueta_estado.pack(side="left", padx=12, pady=8)
        tk.Button(
            cabecera, text="Salir", command=self._salir,
            bg=FONDO_TARJETA, fg=TEXTO_SUAVE, relief="flat", borderwidth=0,
            cursor="hand2",
        ).pack(side="right", padx=8, pady=6)

        marco_texto = tk.Frame(derecha, bg=FONDO_TARJETA)
        marco_texto.pack(fill="both", expand=True)
        self.texto = tk.Text(
            marco_texto, bg=FONDO_TARJETA, fg=TEXTO, wrap="word",
            relief="flat", highlightthickness=0, font=("Segoe UI", 11),
            spacing1=2, spacing3=6, padx=14, pady=12,
        )
        scroll = ttk.Scrollbar(marco_texto, command=self.texto.yview)
        self.texto.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.texto.pack(side="left", fill="both", expand=True)
        self.texto.configure(state="disabled")
        self.texto.tag_configure("usuario_nombre", foreground=USUARIO, font=("Segoe UI", 10, "bold"))
        self.texto.tag_configure("atenea_nombre", foreground=ACENTO, font=("Segoe UI", 10, "bold"))
        self.texto.tag_configure("usuario", foreground=TEXTO)
        self.texto.tag_configure("atenea", foreground=TEXTO)
        self.texto.tag_configure("aviso", foreground=TEXTO_SUAVE)

        entrada_marco = ttk.Frame(derecha, style="Panel.TFrame")
        entrada_marco.pack(fill="x", pady=(8, 0))
        self.entrada = ttk.Entry(entrada_marco, style="Atenea.TEntry", font=("Segoe UI", 11))
        self.entrada.pack(side="left", fill="x", expand=True, padx=(10, 6), pady=10, ipady=7)
        self.boton_enviar = tk.Button(
            entrada_marco, text="Enviar", command=self.enviar,
            bg=ACENTO, fg="#FFFFFF", relief="flat", borderwidth=0,
            activebackground=ACENTO, cursor="hand2",
        )
        self.boton_enviar.pack(side="right", padx=(0, 10), pady=10, ipady=6, ipadx=10)
        self.entrada.bind("<Return>", lambda _evento: self.enviar())

        self._mensaje_aviso("Escribe para hablar con Atenea. El orbe flotante gestiona la voz.")

    def _mensaje_aviso(self, texto: str) -> None:
        self.texto.configure(state="normal")
        self.texto.insert("end", texto + "\n", ("aviso",))
        self.texto.configure(state="disabled")
        self.texto.see("end")

    def _en_hilo(self, objetivo: Callable[[], None], nombre: str) -> None:
        threading.Thread(target=objetivo, daemon=True, name=nombre).start()

    def _programar_estado(self) -> None:
        self.root.after(2500, self._consultar_estado)

    def _consultar_estado(self) -> None:
        if self._sondeando:
            self._programar_estado()
            return
        self._sondeando = True

        def tarea() -> None:
            etiqueta = ""
            try:
                orbe = self.api.orbe_estado()
                emocion = str(orbe.get("etiqueta") or orbe.get("emocion") or "serena")
                duracion = int(orbe.get("duracion") or orbe.get("duracion_emocion") or 0)
                etiqueta = f"●  Orbe: {emocion}" + (f" · {duracion}s" if duracion else "")
            except Exception:
                etiqueta = "●  Orbe: sin conexión"
            self._publicar(self._aplicar_estado, etiqueta)

        self._en_hilo(tarea, "atenea-estado-ui")
        self._programar_estado()

    def _aplicar_estado(self, etiqueta: str) -> None:
        self._sondeando = False
        self.etiqueta_estado.configure(text=etiqueta)

    def _cargar_chats(self, seleccionar_actual: bool = True) -> None:
        def tarea() -> None:
            try:
                chats = self.api.listar_chats()
            except Exception:
                chats = []
            self._publicar(self._aplicar_chats, chats, seleccionar_actual)

        self._en_hilo(tarea, "atenea-chats-ui")

    def _aplicar_chats(self, chats: list[dict[str, Any]], seleccionar_actual: bool) -> None:
        self._ids_chats = [str(c.get("id") or "") for c in chats]
        self.lista.delete(0, "end")
        for chat in chats:
            titulo = str(chat.get("titulo") or "Sin título")
            self.lista.insert("end", titulo[:60])
        if seleccionar_actual and self._chat_actual in self._ids_chats:
            indice = self._ids_chats.index(self._chat_actual)
            self.lista.selection_clear(0, "end")
            self.lista.selection_set(indice)
            self.lista.activate(indice)
        elif not self._chat_actual and self._ids_chats:
            self.lista.selection_set(0)
            self._abrir_chat(self._ids_chats[0])

    def _seleccionar_chat(self, _evento: Any) -> None:
        seleccion = self.lista.curselection()
        if not seleccion:
            return
        indice = int(seleccion[0])
        ids = getattr(self, "_ids_chats", [])
        if indice >= len(ids):
            return
        self._abrir_chat(ids[indice])

    def _abrir_chat(self, chat_id: str) -> None:
        self._chat_actual = chat_id

        def tarea() -> None:
            try:
                datos = self.api.obtener_chat(chat_id)
            except Exception as exc:
                self._publicar(self._mensaje_aviso, f"No pude abrir el chat: {exc}")
                return
            mensajes = datos.get("mensajes")
            self._publicar(
                self._aplicar_mensajes,
                [m for m in mensajes if isinstance(m, dict)] if isinstance(mensajes, list) else [],
            )

        self._en_hilo(tarea, "atenea-abrir-chat")

    def _aplicar_mensajes(self, mensajes: list[dict[str, Any]]) -> None:
        self.texto.configure(state="normal")
        self.texto.delete("1.0", "end")
        for mensaje in mensajes:
            rol = str(mensaje.get("rol") or mensaje.get("role") or "")
            contenido = str(mensaje.get("texto") or "")
            if not contenido:
                continue
            if rol == "user":
                self.texto.insert("end", "Tú\n", ("usuario_nombre",))
                self.texto.insert("end", contenido + "\n\n", ("usuario",))
            else:
                self.texto.insert("end", "Atenea\n", ("atenea_nombre",))
                self.texto.insert("end", contenido + "\n\n", ("atenea",))
        self.texto.configure(state="disabled")
        self.texto.see("end")

    def _nuevo_chat(self) -> None:
        def tarea() -> None:
            try:
                chat = self.api.crear_chat()
            except Exception as exc:
                self._publicar(self._mensaje_aviso, f"No pude crear el chat: {exc}")
                return
            if chat:
                self._publicar(self._abrir_chat, str(chat.get("id") or ""))
            self._publicar(self._cargar_chats)

        self._en_hilo(tarea, "atenea-nuevo-chat")

    def enviar(self) -> None:
        if self._enviando:
            return
        texto = self.entrada.get().strip()
        if not texto:
            return
        self._enviando = True
        self.boton_enviar.configure(state="disabled")
        self.entrada.delete(0, "end")
        chat_id = self._chat_actual

        def tarea() -> None:
            try:
                respuesta = self.api.enviar(texto, chat_id)
                self._publicar(self._respuesta_listo, respuesta)
            except Exception as exc:
                self._publicar(self._respuesta_error, str(exc))

        self._en_hilo(tarea, "atenea-enviar")

    def _respuesta_listo(self, respuesta: dict[str, Any]) -> None:
        chat_id = str(respuesta.get("chat_id") or self._chat_actual or "")
        self._chat_actual = chat_id or None
        self._enviando = False
        self.boton_enviar.configure(state="normal")
        if chat_id:
            self._abrir_chat(chat_id)
        self._cargar_chats()

    def _respuesta_error(self, error: str) -> None:
        self._enviando = False
        self.boton_enviar.configure(state="normal")
        self._mensaje_aviso(f"No pude responder: {error}")

    def mainloop(self) -> None:
        self.root.mainloop()

    def mostrar(self) -> None:
        self._publicar(self._mostrar)

    def _mostrar(self) -> None:
        self.root.deiconify()
        self.root.lift()
        try:
            self.root.focus_force()
        except Exception:
            pass

    def ocultar(self) -> None:
        self._publicar(self.root.withdraw)

    def minimizar(self) -> None:
        self._publicar(self.root.iconify)

    def _salir(self) -> None:
        """El botón 'Salir' sale de verdad; la X respeta 'minimizar al cerrar'."""
        if self._al_salir is not None:
            self._al_salir()
        else:
            self._cerrar()

    def _cerrar(self) -> None:
        if self._al_cerrar is not None:
            self._al_cerrar()
        elif self._al_salir is not None:
            self._al_salir()
        else:
            self.root.destroy()
