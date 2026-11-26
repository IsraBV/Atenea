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

import base64
import json
import queue
import threading
import uuid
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

    def listar_chats(self, proyecto_id: str | None = None) -> list[dict[str, Any]]:
        ruta = f"/chats?proyecto_id={proyecto_id}" if proyecto_id else "/chats"
        return _lista(self.peticion("GET", ruta), "chats")

    def crear_chat(self, titulo: str = "Nuevo chat") -> dict[str, Any] | None:
        datos = self.peticion("POST", "/chats", {"titulo": titulo})
        chat = datos.get("chat")
        return chat if isinstance(chat, dict) else None

    def obtener_chat(self, chat_id: str) -> dict[str, Any]:
        return self.peticion("GET", f"/chats/{chat_id}")

    def enviar(
        self,
        texto: str,
        chat_id: str | None = None,
        proyecto_id: str | None = None,
        imagenes: list[str] | None = None,
        archivos_info: list[dict[str, Any]] | None = None,
        origen_voz: bool = False,
        progreso_id: str | None = None,
    ) -> dict[str, Any]:
        enviar: dict[str, Any] = {
            "texto": texto,
            "imagenes": imagenes or [],
            "archivos_info": archivos_info or [],
            "origen_voz": origen_voz,
            "progreso_id": progreso_id or uuid.uuid4().hex[:12],
        }
        if chat_id:
            enviar["chat_id"] = chat_id
        if proyecto_id:
            enviar["proyecto_id"] = proyecto_id
        return self.peticion("POST", "/chat", enviar, timeout=300.0)

    def orbe_estado(self) -> dict[str, Any]:
        return self.peticion("GET", "/orbe/estado", timeout=3.0)

    def perfil_estado(self) -> dict[str, Any]:
        return self.peticion("GET", "/perfil-qwen/estado", timeout=3.0)

    # --- Chats, proyectos y mensajes -------------------------------------------------
    def proyectos(self) -> list[dict[str, Any]]:
        datos = self.peticion("GET", "/proyectos")
        return _lista(datos, "proyectos")

    def crear_proyecto(self, nombre: str, carpeta: str = "") -> dict[str, Any] | None:
        datos = self.peticion("POST", "/proyectos", {"nombre": nombre, "carpeta": carpeta})
        proyecto = datos.get("proyecto")
        return proyecto if isinstance(proyecto, dict) else None

    def elegir_carpeta(self) -> str:
        return str(self.peticion("POST", "/proyectos/elegir-carpeta").get("carpeta") or "")

    def borrar_proyecto(self, proyecto_id: str) -> dict[str, Any]:
        return self.peticion("DELETE", f"/proyectos/{proyecto_id}")

    def borrar_chat(self, chat_id: str) -> dict[str, Any]:
        return self.peticion("DELETE", f"/chats/{chat_id}")

    def borrar_mensaje(self, chat_id: str, mensaje_id: str) -> dict[str, Any]:
        return self.peticion("DELETE", f"/chats/{chat_id}/mensajes/{mensaje_id}")

    def retroceder(self, chat_id: str, mensaje_id: str) -> dict[str, Any]:
        return self.peticion(
            "POST",
            f"/chats/{chat_id}/retroceder",
            {"mensaje_id": mensaje_id, "incluir_mismo": True, "revertir_archivos": False},
            timeout=60.0,
        )

    def confirmar(self, confirm_id: str, respuesta: str = "s") -> dict[str, Any]:
        return self.peticion(
            "POST", "/confirmar", {"id": confirm_id, "respuesta": respuesta}, timeout=300.0
        )

    def progreso(self, pid: str, desde: int = 0) -> dict[str, Any]:
        return self.peticion("GET", f"/chat/progreso/{pid}?desde={desde}", timeout=5.0)

    def cancelar_progreso(self) -> dict[str, Any]:
        return self.peticion("POST", "/progreso/cancelar", timeout=5.0)

    # --- Voz, audio y estado ---------------------------------------------------------
    def detener_voz(self) -> dict[str, Any]:
        return self.peticion("POST", "/voz/detener", timeout=5.0)

    def actividad_voz(self) -> dict[str, Any]:
        return self.peticion("POST", "/voz/actividad", timeout=5.0)

    def transcribir(self, audio_b64: str, formato: str = "wav", idioma: str = "es") -> dict[str, Any]:
        return self.peticion(
            "POST",
            "/voz/transcribir",
            {"audio_b64": audio_b64, "formato": formato, "idioma": idioma},
            timeout=180.0,
        )

    def hablar(
        self,
        texto: str,
        voz: str = "",
        velocidad: int | None = None,
        reproducir: bool = False,
    ) -> dict[str, Any]:
        datos: dict[str, Any] = {"texto": texto, "reproducir": reproducir}
        if voz:
            datos["voz"] = voz
        if velocidad is not None:
            datos["velocidad"] = velocidad
        return self.peticion("POST", "/voz/hablar", datos, timeout=120.0)

    def voces(self) -> list[str]:
        datos = self.peticion("GET", "/voz/voces", timeout=10.0)
        valores = datos.get("voces")
        return [str(v) for v in valores if isinstance(v, str)] if isinstance(valores, list) else []

    def audio_dispositivos(self) -> dict[str, Any]:
        return self.peticion("GET", "/audio/dispositivos", timeout=10.0)

    def estado_modelo(self) -> dict[str, Any]:
        return self.peticion("GET", "/estado/modelo", timeout=5.0)

    def estado_carga(self) -> dict[str, Any]:
        return self.peticion("GET", "/app/estado_carga", timeout=10.0)

    def configuracion(self) -> dict[str, Any]:
        return self.peticion("GET", "/configuracion", timeout=10.0)

    def guardar_configuracion(self, seccion: str, datos: dict[str, Any]) -> dict[str, Any]:
        return self.peticion("POST", f"/configuracion/{seccion}", datos, timeout=120.0)

    def overlay_estado(self) -> dict[str, Any]:
        return self.peticion("GET", "/voz/overlay", timeout=5.0)

    def overlay(self, accion: str) -> dict[str, Any]:
        return self.peticion("POST", f"/voz/overlay/{accion}", timeout=15.0)

    def ejecutar(self, accion: str, parametros: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.peticion(
            "POST", "/ejecutar", {"accion": accion, "parametros": parametros or {}}, timeout=120.0
        )

    def spotify(self, accion: str, datos: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.peticion("POST", f"/spotify/{accion}", datos or {}, timeout=90.0)

    def spotify_playlists(self) -> dict[str, Any]:
        return self.peticion("GET", "/spotify/playlists", timeout=30.0)

    def obs(self, accion: str, datos: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.peticion("POST", f"/obs/{accion}", datos or {}, timeout=90.0)

    def obs_estado(self) -> dict[str, Any]:
        return self.peticion("GET", "/obs/estado", timeout=15.0)

    def obs_chat_mensajes(self, limite: int = 20) -> dict[str, Any]:
        return self.peticion("GET", f"/obs/chat/mensajes?limite={limite}", timeout=15.0)

    def obs_chat_conectar(self, canal: str) -> dict[str, Any]:
        return self.peticion("POST", "/obs/chat/conectar", {"canal": canal}, timeout=30.0)

    def obs_chat_mensaje(self, usuario: str, texto: str) -> dict[str, Any]:
        return self.peticion(
            "POST", "/obs/chat/mensaje", {"usuario": usuario, "texto": texto}, timeout=15.0
        )

    def capturar_pantalla(self) -> dict[str, Any]:
        return self.ejecutar("capturar_pantalla", {"motor": "pantalla"})

    def servidor_salir(self) -> dict[str, Any]:
        return self.peticion("POST", "/servidor/salir", timeout=10.0)

    def extraer_archivo(self, nombre: str, contenido: bytes) -> dict[str, Any]:
        limite = uuid.uuid4().hex
        partes = (
            f"--{limite}\r\n"
            f'Content-Disposition: form-data; name="archivo"; filename="{nombre}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode("utf-8") + contenido + f"\r\n--{limite}--\r\n".encode("utf-8")
        peticion = Request(
            self.base + "/chat/archivos/extraer",
            data=partes,
            headers={
                "X-Atenea-Token": self.token,
                "Content-Type": f"multipart/form-data; boundary={limite}",
            },
            method="POST",
        )
        with urlopen(peticion, timeout=180.0) as respuesta:  # nosec B310 - loopback
            return json.loads(respuesta.read().decode("utf-8", errors="replace"))


def _lista(datos: dict[str, Any], clave: str) -> list[dict[str, Any]]:
    valores = datos.get(clave)
    return [v for v in valores if isinstance(v, dict)] if isinstance(valores, list) else []


def _hora_relativa(valor: str) -> str:
    if not valor:
        return ""
    try:
        from datetime import datetime, timezone

        fecha = datetime.fromisoformat(valor.replace("Z", "+00:00"))
        if fecha.tzinfo is None:
            fecha = fecha.replace(tzinfo=timezone.utc)
        segundos = max(0, int((datetime.now(timezone.utc) - fecha).total_seconds()))
    except Exception:
        return ""
    if segundos < 60:
        return "ahora"
    if segundos < 3600:
        return f"hace {segundos // 60}m"
    if segundos < 86400:
        return f"hace {segundos // 3600}h"
    return f"hace {segundos // 86400}d"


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
        self._splash = None
        self._esfera = None
        self._atajos_mic: list[str] = []
        self.root.withdraw()
        self.root.after(0, self._mostrar_splash)
        self.root.bind("<Escape>", self._escape)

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

    def _boton(
        self, madre, texto: str, comando, *,
        principal: bool = False, ancho: int = 0, tooltip: str | None = None,
    ):
        tk = self._tk
        boton = tk.Button(
            madre, text=texto, command=comando, width=ancho or 0,
            bg=ACENTO if principal else FONDO_TARJETA,
            fg="#FFFFFF" if principal else TEXTO_SUAVE,
            activebackground=ACENTO if principal else "#2A2440",
            activeforeground="#FFFFFF", relief="flat", borderwidth=0,
            cursor="hand2", font=("Segoe UI", 9),
        )
        if tooltip:
            self._tooltip(boton, tooltip)
        return boton

    def _tooltip(self, widget, texto: str) -> None:
        tk = self._tk
        aviso: list[Any] = []

        def mostrar() -> None:
            if aviso:
                return
            ayuda = tk.Toplevel(self.root)
            ayuda.overrideredirect(True)
            ayuda.configure(bg="#2A2440")
            tk.Label(
                ayuda, text=texto, bg="#2A2440", fg=TEXTO,
                font=("Segoe UI", 9), padx=8, pady=4,
            ).pack()
            ayuda.geometry(
                f"+{widget.winfo_pointerx() + 14}+{widget.winfo_pointery() + 16}"
            )
            aviso.append(ayuda)

        def ocultar() -> None:
            if aviso and aviso[0].winfo_exists():
                aviso[0].destroy()
            aviso.clear()

        widget.bind("<Enter>", lambda _e: mostrar())
        widget.bind("<Leave>", lambda _e: ocultar())

    def _construir(self) -> None:
        tk = self._tk
        ttk = self._ttk
        self._tab_lista = "chats"
        self._proyecto_actual: str | None = None
        self._ids_chats: list[str] = []
        self._ids_proyectos: list[str] = []
        self._seleccion: set[str] = set()
        self._adjuntos: list[dict[str, Any]] = []
        self._mensajes_cache: list[dict[str, Any]] = []
        self._grabando = False

        # Navegación lateral completa, con vistas perezosas: solo se construyen
        # cuando se abre su pestaña para no cargar OBS ni widgets de más.
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=6, pady=6)
        contenedor = ttk.Frame(self.notebook, style="Atenea.TFrame")
        self.notebook.add(contenedor, text="Chat")
        self._vistas_perezosas: dict[str, Any] = {}
        for nombre in (
            "Overlays/OBS", "Rutinas", "Notas", "Recordatorios", "Integraciones"
        ):
            marca = ttk.Frame(self.notebook)
            self.notebook.add(marca, text=nombre)
            self._vistas_perezosas[nombre] = marca
        self._panel_vistas: Any = None
        self.notebook.bind("<<NotebookTabChanged>>", self._al_cambiar_seccion)

        # ---------- Columna izquierda: chats / proyectos ----------
        izquierda = ttk.Frame(contenedor, style="Panel.TFrame", width=260)
        izquierda.pack(side="left", fill="y", padx=(0, 8))
        izquierda.pack_propagate(False)

        tk.Label(
            izquierda, text="Atenea", bg=FONDO_PANEL, fg=TEXTO,
            font=("Segoe UI", 15, "bold"),
        ).pack(anchor="w", padx=12, pady=(10, 6))

        pestanas = tk.Frame(izquierda, bg=FONDO_PANEL)
        pestanas.pack(fill="x", padx=8)
        self._boton_chats = self._boton(
            pestanas, "Chats", lambda: self._cambiar_tab_lista("chats"), principal=True
        )
        self._boton_chats.pack(side="left", expand=True, fill="x", ipady=4)
        self._boton_proyectos = self._boton(
            pestanas, "Proyectos", lambda: self._cambiar_tab_lista("proyectos")
        )
        self._boton_proyectos.pack(side="left", expand=True, fill="x", ipady=4)

        self.lista = tk.Listbox(
            izquierda, bg=FONDO_TARJETA, fg=TEXTO, selectbackground=ACENTO,
            selectforeground="#FFFFFF", relief="flat", highlightthickness=0,
            font=("Segoe UI", 10), selectmode="extended",
        )
        self.lista.pack(fill="both", expand=True, padx=8, pady=8)
        self.lista.bind("<<ListboxSelect>>", self._seleccionar_chat)

        self.barra_seleccion = tk.Frame(izquierda, bg=FONDO_PANEL)
        self.var_todos = tk.BooleanVar(value=False)
        tk.Checkbutton(
            self.barra_seleccion, text="Todos", variable=self.var_todos,
            command=self._marcar_todos, bg=FONDO_PANEL, fg=TEXTO_SUAVE,
            selectcolor=FONDO_TARJETA, activebackground=FONDO_PANEL,
        ).pack(side="left", padx=(8, 2))
        self.etiqueta_seleccion = tk.Label(
            self.barra_seleccion, text="0", bg=FONDO_PANEL, fg=TEXTO_SUAVE,
            font=("Segoe UI", 9),
        )
        self.etiqueta_seleccion.pack(side="left")
        self._boton(
            self.barra_seleccion, "Eliminar", self._eliminar_seleccion
        ).pack(side="left", padx=2)
        self._boton(
            self.barra_seleccion, "✕", lambda: self._cambiar_modo_seleccion(False)
        ).pack(side="left", padx=2)

        acciones = tk.Frame(izquierda, bg=FONDO_PANEL)
        acciones.pack(fill="x", padx=8, pady=(0, 8))
        self.boton_nuevo_chat = self._boton(
            acciones, "+ Nuevo chat", self._nuevo_chat, principal=True
        )
        self.boton_nuevo_chat.pack(side="left", expand=True, fill="x", ipady=5)
        self.boton_nuevo_proyecto = self._boton(
            acciones, "+ Proyecto", self._nuevo_proyecto
        )
        self.boton_nuevo_proyecto.pack(side="left", expand=True, fill="x", padx=(4, 0), ipady=5)

        # ---------- Columna derecha: conversación ----------
        derecha = ttk.Frame(contenedor, style="Atenea.TFrame")
        derecha.pack(side="right", fill="both", expand=True)

        cabecera = ttk.Frame(derecha, style="Panel.TFrame")
        cabecera.pack(fill="x", pady=(0, 6))
        self.etiqueta_estado = tk.Label(
            cabecera, text="●  Orbe: serena", bg=FONDO_PANEL, fg=ACENTO,
            font=("Segoe UI", 10, "bold"), anchor="w",
        )
        self.etiqueta_estado.pack(side="left", padx=10, pady=6)
        self.etiqueta_tiempo = tk.Label(
            cabecera, text="", bg=FONDO_PANEL, fg=TEXTO_SUAVE, font=("Segoe UI", 9)
        )
        self.etiqueta_tiempo.pack(side="left", pady=6)
        self.etiqueta_modelo = tk.Label(
            cabecera, text="Modelo: …", bg=FONDO_PANEL, fg=TEXTO_SUAVE, font=("Segoe UI", 9)
        )
        self.etiqueta_modelo.pack(side="left", padx=(10, 0), pady=6)
        self.etiqueta_voz = tk.Label(
            cabecera, text="Voz: …", bg=FONDO_PANEL, fg=TEXTO_SUAVE, font=("Segoe UI", 9)
        )
        self.etiqueta_voz.pack(side="left", padx=(10, 0), pady=6)
        self._boton(
            cabecera, "◉ Esfera", self._alternar_esfera, tooltip="Modo Esfera a pantalla completa (Escape para salir)"
        ).pack(side="right", padx=(2, 4), pady=4, ipady=3)
        self._boton(
            cabecera, "⚙ Configuración", self._abrir_configuracion,
            tooltip="Permisos, voz, OBS, Spotify, cerebro e inicio",
        ).pack(side="right", padx=(2, 4), pady=4, ipady=3)
        self._boton(
            cabecera, "Salir", self._salir, tooltip="Cerrar Atenea definitivamente"
        ).pack(side="right", padx=8, pady=4)
        self.titulo_chat = tk.Label(
            derecha, text="", bg=FONDO, fg=TEXTO_SUAVE, font=("Segoe UI", 10), anchor="w"
        )
        self.titulo_chat.pack(fill="x")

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
        for etiqueta, color in (
            ("usuario_nombre", USUARIO), ("atenea_nombre", ACENTO),
            ("usuario", TEXTO), ("atenea", TEXTO), ("aviso", TEXTO_SUAVE),
            ("sistema", "#F0B866"), ("codigo", "#B8A9FF"), ("pasos", TEXTO_SUAVE),
        ):
            self.texto.tag_configure(etiqueta, foreground=color)
        self.texto.tag_configure("codigo", lmargin1=14, lmargin2=14, background="#161426")
        self.texto.tag_configure("lista", lmargin1=18, lmargin2=18)
        self.texto.tag_configure("titulo_usuario", foreground=USUARIO, font=("Segoe UI", 9, "bold"))
        self.texto.tag_configure("titulo_atenea", foreground=ACENTO, font=("Segoe UI", 9, "bold"))
        self.texto.bind("<Button-3>", self._menu_mensaje)

        # Panel de pasos/razonamiento (equivale al bloque "Thought for Xs").
        self.marco_progreso = tk.Frame(derecha, bg=FONDO_PANEL)
        self.texto_progreso = tk.Text(
            self.marco_progreso, height=5, bg=FONDO_PANEL, fg=TEXTO_SUAVE,
            relief="flat", highlightthickness=0, font=("Consolas", 9), wrap="word",
        )
        self.texto_progreso.pack(fill="both", expand=True, padx=6, pady=4)

        self.visor_adjuntos = tk.Frame(derecha, bg=FONDO_PANEL)
        self.visor_adjuntos.pack(fill="x")
        self.visor_adjuntos.pack_forget()

        self.etiqueta_escucha = tk.Label(
            derecha, text="🎙️ Escuchando… habla ahora", bg="#7A1F2B", fg="#FFFFFF",
            font=("Segoe UI", 10, "bold"),
        )
        self.etiqueta_escucha.pack(fill="x")
        self.etiqueta_escucha.pack_forget()

        entrada_marco = ttk.Frame(derecha, style="Panel.TFrame")
        entrada_marco.pack(fill="x", pady=(6, 0))
        self._boton(
            entrada_marco, "🖼", self._adjuntar_imagen, tooltip="Adjuntar imagen (o Ctrl+V)"
        ).pack(side="left", padx=(8, 2), pady=8, ipady=4)
        self._boton(
            entrada_marco, "📎", self._adjuntar_documento, tooltip="Adjuntar documento local"
        ).pack(side="left", padx=2, pady=8, ipady=4)
        self.boton_mic = self._boton(
            entrada_marco, "🎤", self._alternar_microfono,
            tooltip="Micrófono local: habla y Atenea transcribe con Whisper",
        )
        self.boton_mic.pack(side="left", padx=2, pady=8, ipady=4)
        class EntradaChat(tk.Text):
            """Text de una línea con API de Entry: Enter envía, Mayús+Enter salta línea."""

            def get(self, *_args: Any) -> str:
                return super().get("1.0", "end-1c")

            def delete(self, *args: Any) -> None:
                return super().delete("1.0", "end") if not args else super().delete(*args)

            def insert(self, indice: Any, texto: str, *etiquetas: Any) -> None:
                inicio = "1.0" if indice in (0, "0", "end") else indice
                return super().insert(inicio, texto, *etiquetas)

        self.entrada = EntradaChat(
            entrada_marco, bg=FONDO_TARJETA, fg=TEXTO, relief="flat",
            highlightthickness=0, font=("Segoe UI", 11), wrap="word", height=1,
        )
        self.entrada.pack(side="left", fill="x", expand=True, padx=6, pady=10, ipady=5)
        self.boton_detener = self._boton(
            entrada_marco, "⏹", self.detener, tooltip="Detener la respuesta en curso"
        )
        self.boton_detener.pack(side="left", padx=2, pady=8, ipady=4)
        self.boton_detener.pack_forget()
        self.boton_enviar = self._boton(
            entrada_marco, "Enviar", self.enviar, principal=True,
            tooltip="Enviar (Enter). Mayús+Enter añade salto de línea",
        )
        self.boton_enviar.pack(side="right", padx=(2, 8), pady=8, ipady=5, ipadx=8)
        self.entrada.bind("<Return>", self._al_enter)
        self.entrada.bind("<Control-Return>", self._al_enter)
        self.entrada.bind("<Control-v>", self._pegar_imagen)
        try:
            self.root.tk.call("package", "require", "tkdnd")
            self.texto.drop_target_register("DND_Files")
            self.texto.dnd_bind("<<Drop>>", self._al_soltar_archivos)
        except Exception:
            pass

        self._mensaje_aviso("Escribe para hablar con Atenea. 🎤 usa el micrófono local.")

    def _mensaje_aviso(self, texto: str) -> None:
        self.texto.configure(state="normal")
        self.texto.insert("end", texto + "\n", ("aviso",))
        self.texto.configure(state="disabled")
        self.texto.see("end")

    def _en_hilo(self, objetivo: Callable[[], None], nombre: str) -> None:
        threading.Thread(target=objetivo, daemon=True, name=nombre).start()

    # --- Splash de arranque ---------------------------------------------------------
    def _mostrar_splash(self) -> None:
        tk = self._tk
        ttk = self._ttk
        splash = tk.Toplevel(self.root)
        splash.overrideredirect(True)
        splash.configure(bg=FONDO)
        splash.geometry("640x330")
        splash.tk.eval(f"tk::PlaceWindow {splash} center")
        tk.Label(
            splash, text="Atenea", bg=FONDO, fg=ACENTO, font=("Segoe UI", 28, "bold")
        ).pack(pady=(34, 4))
        tk.Label(
            splash, text="Asistente local · 100 % en tu equipo",
            bg=FONDO, fg=TEXTO_SUAVE, font=("Segoe UI", 10),
        ).pack()
        tk.Label(
            splash,
            text="🎮 RTX 3080   🧠 Qwen 3.6 35B-A3B   ⚡ 64 GB RAM (CPU-MoE)   🎙️ XTTS-v2",
            bg=FONDO, fg=TEXTO_SUAVE, font=("Segoe UI", 9),
        ).pack(pady=(18, 14))
        barra = ttk.Progressbar(splash, mode="determinate", maximum=100, length=520)
        barra.pack()
        mensaje = tk.Label(
            splash, text="Iniciando servidores locales…", bg=FONDO, fg=TEXTO,
            font=("Segoe UI", 10), wraplength=540,
        )
        mensaje.pack(pady=16)
        self._splash = splash
        self._splash_barra = barra
        self._splash_mensaje = mensaje
        self._splash_intentos = 0
        self._sondear_carga()

    def _sondear_carga(self) -> None:
        def tarea() -> None:
            datos: dict[str, Any] = {}
            try:
                datos = self.api.estado_carga()
            except Exception:
                datos = {"porcentaje": 20, "mensaje": "Iniciando API y entorno de Atenea…"}
            self._publicar(self._aplicar_carga, datos)

        self._en_hilo(tarea, "atenea-splash-carga")

    def _aplicar_carga(self, datos: dict[str, Any]) -> None:
        splash = getattr(self, "_splash", None)
        if splash is None or not splash.winfo_exists():
            return
        porcentaje = int(datos.get("porcentaje") or 0)
        if not bool(datos.get("listo")) and porcentaje >= 90:
            porcentaje = 88  # no desbloquear antes de que el modelo esté listo
        self._splash_barra["value"] = porcentaje
        self._splash_mensaje.configure(text=str(datos.get("mensaje") or "Cargando…"))
        self._splash_intentos += 1
        if (bool(datos.get("listo")) and porcentaje >= 100) or self._splash_intentos >= 240:
            self._cerrar_splash()
        else:
            self.root.after(500, self._sondear_carga)

    def _cerrar_splash(self) -> None:
        splash = getattr(self, "_splash", None)
        self._splash = None
        if splash is not None and splash.winfo_exists():
            splash.destroy()
        self.root.deiconify()
        self.root.lift()
        self.entrada.focus_set()

    # --- Modo Esfera ----------------------------------------------------------------
    def _alternar_esfera(self) -> None:
        if getattr(self, "_esfera", None) is not None and self._esfera.winfo_exists():
            self._esfera.destroy()
            self._esfera = None
            return
        tk = self._tk
        ventana = tk.Toplevel(self.root)
        ventana.attributes("-fullscreen", True)
        ventana.configure(bg="#05040A")
        self._esfera = ventana
        lienzo = tk.Canvas(ventana, bg="#05040A", highlightthickness=0)
        lienzo.pack(fill="both", expand=True)
        ancho, alto = 900, 560
        self._orbe_base = (
            (ventana.winfo_screenwidth() - ancho) // 2,
            (ventana.winfo_screenheight() - alto) // 2,
            (ventana.winfo_screenwidth() + ancho) // 2,
            (ventana.winfo_screenheight() + alto) // 2,
        )
        self._orbe_circulo = lienzo.create_oval(*self._orbe_base, fill=ACENTO, outline="")
        self._orbe_lienzo = lienzo
        self._orbe_fase = 0
        barra = tk.Frame(ventana, bg="#05040A")
        barra.place(relx=0.5, rely=0.93, anchor="center")
        self._boton(barra, "🎤 Hablar", self._alternar_microfono).pack(side="left", padx=8, ipady=8)
        entrada = tk.Entry(barra, bg=FONDO_TARJETA, fg=TEXTO, relief="flat", width=52, font=("Segoe UI", 12))
        entrada.pack(side="left", ipady=8)
        entrada.bind("<Return>", lambda _e: self._enviar_desde_esfera(entrada))
        self._boton(barra, "Enviar", lambda: self._enviar_desde_esfera(entrada), principal=True).pack(
            side="left", padx=8, ipady=8
        )
        self._boton(barra, "✕ Salir", self._cerrar_esfera).pack(side="left", padx=8, ipady=8)
        tk.Label(
            ventana, text="Escape para volver · Atenea te escucha en local",
            bg="#05040A", fg=TEXTO_SUAVE, font=("Segoe UI", 10),
        ).place(relx=0.5, rely=0.97, anchor="center")
        ventana.bind("<Escape>", lambda _e: self._cerrar_esfera())
        self._animar_esfera()

    def _enviar_desde_esfera(self, entrada) -> None:
        texto = entrada.get().strip()
        if not texto:
            return
        entrada.delete(0, "end")
        self._enviar_texto_chat(texto)
        self._cerrar_esfera()

    def _cerrar_esfera(self) -> None:
        ventana = getattr(self, "_esfera", None)
        self._esfera = None
        if ventana is not None and ventana.winfo_exists():
            ventana.destroy()

    def _animar_esfera(self) -> None:
        ventana = getattr(self, "_esfera", None)
        if ventana is None or not ventana.winfo_exists():
            return
        self._orbe_fase = (self._orbe_fase + 1) % 60
        factor = 1.0 + 0.05 * (1 if self._orbe_fase < 30 else -1)
        x0, y0, x1, y1 = self._orbe_base
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        rx, ry = (x1 - x0) / 2 * factor, (y1 - y0) / 2 * factor
        self._orbe_lienzo.coords(self._orbe_circulo, cx - rx, cy - ry, cx + rx, cy + ry)
        self.root.after(90, self._animar_esfera)

    def _escape(self, _evento: Any = None) -> None:
        if getattr(self, "_esfera", None) is not None:
            self._cerrar_esfera()
        elif self._seleccion:
            self._cambiar_modo_seleccion(False)
        elif (
            getattr(self, "_ventana_config", None) is not None
            and self._ventana_config.winfo_exists()
        ):
            self._ventana_config.destroy()

    def _programar_estado(self) -> None:
        self.root.after(1000, self._consultar_estado)

    def _consultar_estado(self) -> None:
        if self._sondeando:
            self._programar_estado()
            return
        self._sondeando = True

        def tarea() -> None:
            orbe: dict[str, Any] = {}
            modelo: dict[str, Any] = {}
            voz: dict[str, Any] = {}
            try:
                orbe = self.api.orbe_estado()
            except Exception:
                pass
            try:
                modelo = self.api.estado_modelo()
            except Exception:
                pass
            try:
                voz = self.api.configuracion().get("voz", {})
            except Exception:
                pass
            self._publicar(self._aplicar_estado, orbe, modelo, voz)

        self._en_hilo(tarea, "atenea-estado-ui")
        self._programar_estado()

    def _aplicar_estado(
        self, orbe: dict[str, Any], modelo: dict[str, Any], voz: dict[str, Any]
    ) -> None:
        self._sondeando = False
        if not orbe:
            self.etiqueta_estado.configure(text="●  Orbe: sin conexión", fg=TEXTO_SUAVE)
        else:
            emocion = str(orbe.get("etiqueta") or orbe.get("emocion") or "Serena")
            color = str(orbe.get("color") or ACENTO)
            version = orbe.get("version")
            duracion = int(orbe.get("duracion") or 0)
            if version != getattr(self, "_version_orbe", None):
                self._version_orbe = version
                self._restante_orbe = duracion
            elif getattr(self, "_restante_orbe", 0) > 0:
                self._restante_orbe -= 1
            sufijo = f" · ⏱ {self._restante_orbe}s" if getattr(self, "_restante_orbe", 0) > 0 else ""
            self.etiqueta_estado.configure(text=f"●  Orbe: {emocion}{sufijo}", fg=color)
            self.etiqueta_tiempo.configure(text="")
            if getattr(self, "_esfera", None) is not None and self._esfera.winfo_exists():
                try:
                    self._orbe_lienzo.itemconfigure(self._orbe_circulo, fill=color)
                except Exception:
                    pass

        if modelo:
            listo = bool(modelo.get("servidor_ok"))
            perfil = str(modelo.get("perfil") or "trabajo")
            self.etiqueta_modelo.configure(
                text=f"Modelo: {'Listo' if listo else 'Offline'} · {perfil}",
                fg=ACENTO if listo else TEXTO_SUAVE,
            )
        if isinstance(voz, dict):
            stt = bool(voz.get("stt_habilitado", True))
            tts = bool(voz.get("tts_habilitado", True))
            tecla = str(voz.get("push_to_talk_tecla") or "ctrl+space")
            self.etiqueta_voz.configure(text=f"Voz: {'STT' if stt else '—'}+{'TTS' if tts else '—'}+Dock")
            if tecla != getattr(self, "_atajo_mic_actual", ""):
                self._atajo_mic_actual = tecla
                self._enlazar_atajo_mic(tecla)

    def _al_cambiar_seccion(self, _evento: Any = None) -> None:
        try:
            nombre = str(self.notebook.tab("current", "text"))
        except Exception:
            return
        marca = self._vistas_perezosas.get(nombre)
        if marca is None:
            return
        if not marca.winfo_children():
            from app.native_views import PanelVistas

            self._panel_vistas = PanelVistas(
                marca,
                self.api,
                avisar=self._toast,
                enviar_chat=self._enviar_texto_chat,
                abrir_config=self._abrir_configuracion,
            )
            self._panel_vistas.pack(fill="both", expand=True)
        elif self._panel_vistas is not None:
            self._panel_vistas.recargar()

    def _cambiar_tab_lista(self, tab: str) -> None:
        self._tab_lista = tab
        activo, inactivo = ACENTO, FONDO_TARJETA
        self._boton_chats.configure(
            bg=activo if tab == "chats" else inactivo,
            fg="#FFFFFF" if tab == "chats" else TEXTO_SUAVE,
        )
        self._boton_proyectos.configure(
            bg=activo if tab == "proyectos" else inactivo,
            fg="#FFFFFF" if tab == "proyectos" else TEXTO_SUAVE,
        )
        self.boton_nuevo_chat.pack_forget()
        self.boton_nuevo_proyecto.pack_forget()
        (self.boton_nuevo_chat if tab == "chats" else self.boton_nuevo_proyecto).pack(
            side="left", expand=True, fill="x", ipady=5
        )
        self._cambiar_modo_seleccion(False)
        if tab == "chats":
            self._cargar_chats()
        else:
            self._cargar_proyectos()

    def _cargar_chats(self, seleccionar_actual: bool = True) -> None:
        def tarea() -> None:
            try:
                chats = self.api.listar_chats(self._proyecto_actual)
            except Exception:
                chats = []
            self._publicar(self._aplicar_chats, chats, seleccionar_actual)

        self._en_hilo(tarea, "atenea-chats-ui")

    def _aplicar_chats(self, chats: list[dict[str, Any]], seleccionar_actual: bool) -> None:
        self._ids_chats = [str(c.get("id") or "") for c in chats]
        self.lista.delete(0, "end")
        for chat in chats:
            self.lista.insert("end", str(chat.get("titulo") or "Sin título")[:60])
        if self._seleccion:
            for mid in self._seleccion:
                if mid in self._ids_chats:
                    self.lista.selection_set(self._ids_chats.index(mid))
            self.etiqueta_seleccion.configure(text=str(len(self._seleccion)))
            return
        if seleccionar_actual and self._chat_actual in self._ids_chats:
            indice = self._ids_chats.index(self._chat_actual)
            self.lista.selection_clear(0, "end")
            self.lista.selection_set(indice)
            self.lista.activate(indice)
        elif not self._chat_actual and self._ids_chats:
            self.lista.selection_set(0)
            self._abrir_chat(self._ids_chats[0])

    def _cargar_proyectos(self) -> None:
        def tarea() -> None:
            try:
                proyectos = self.api.proyectos()
            except Exception:
                proyectos = []
            self._publicar(self._aplicar_proyectos, proyectos)

        self._en_hilo(tarea, "atenea-proyectos-ui")

    def _aplicar_proyectos(self, proyectos: list[dict[str, Any]]) -> None:
        self._ids_proyectos = [str(p.get("id") or "") for p in proyectos]
        self.lista.delete(0, "end")
        for proyecto in proyectos:
            carpeta = str(proyecto.get("carpeta") or "")
            sufijo = f" — {carpeta}" if carpeta else ""
            self.lista.insert("end", (str(proyecto.get("nombre") or "Proyecto") + sufijo)[:70])

    def _seleccionar_chat(self, _evento: Any) -> None:
        seleccion = self.lista.curselection()
        if not seleccion:
            return
        indices = [int(i) for i in seleccion]
        if self._tab_lista == "proyectos":
            indice = indices[0]
            if indice >= len(self._ids_proyectos):
                return
            pid = self._ids_proyectos[indice]
            self._proyecto_actual = pid
            self.titulo_chat.configure(text=f"Proyecto: {self.lista.get(indice)}")
            self._cambiar_tab_lista("chats")
            return
        ids = self._ids_chats
        if len(indices) > 1:
            self._seleccion = {ids[i] for i in indices if i < len(ids)}
            self._cambiar_modo_seleccion(True, conservar=True)
            return
        if self._seleccion:
            self._seleccion = {ids[indices[0]]}
            self.etiqueta_seleccion.configure(text="1")
            return
        if indices[0] < len(ids):
            self._abrir_chat(ids[indices[0]])

    def _cambiar_modo_seleccion(self, activo: bool, conservar: bool = False) -> None:
        if activo:
            self.barra_seleccion.pack(before=self.lista, fill="x")
        else:
            self.barra_seleccion.pack_forget()
            self._seleccion.clear()
            self.var_todos.set(False)
            if conservar:
                return
            self._cargar_chats(seleccionar_actual=False)

    def _marcar_todos(self) -> None:
        if self.var_todos.get():
            self._seleccion = set(self._ids_chats)
            self.lista.selection_set(0, "end")
        else:
            self._seleccion.clear()
            self.lista.selection_clear(0, "end")
        self.etiqueta_seleccion.configure(text=str(len(self._seleccion)))

    def _eliminar_seleccion(self) -> None:
        cantidad = len(self._seleccion)
        if not cantidad:
            return
        texto = "chat" if cantidad == 1 else "chats"
        if not self._confirmar(
            f"¿Borrar {cantidad} {texto}?", "Esta acción no se puede deshacer.", "Eliminar"
        ):
            return
        ids = list(self._seleccion)

        def tarea() -> None:
            for cid in ids:
                try:
                    self.api.borrar_chat(cid)
                except Exception:
                    pass
            self._publicar(self._fin_eliminar, ids)

        self._en_hilo(tarea, "atenea-borrar-chats")

    def _fin_eliminar(self, ids: list[str]) -> None:
        self._cambiar_modo_seleccion(False)
        if self._chat_actual in ids:
            self._chat_actual = None
            self.texto.configure(state="normal")
            self.texto.delete("1.0", "end")
            self.texto.configure(state="disabled")
        self._cargar_chats()

    def _confirmar(self, titulo: str, mensaje: str, aceptar: str = "Aceptar") -> bool:
        tk = self._tk
        ventana = tk.Toplevel(self.root)
        ventana.title(titulo)
        ventana.configure(bg=FONDO)
        ventana.transient(self.root)
        ventana.resizable(False, False)
        tk.Label(ventana, text=titulo, bg=FONDO, fg=TEXTO, font=("Segoe UI", 12, "bold")).pack(
            padx=20, pady=(18, 4)
        )
        tk.Label(ventana, text=mensaje, bg=FONDO, fg=TEXTO_SUAVE, wraplength=340).pack(
            padx=20, pady=(0, 14)
        )
        resultant: list[bool] = [False]
        botones = tk.Frame(ventana, bg=FONDO)
        botones.pack(pady=(0, 16))

        def elegir(valor: bool) -> None:
            resultant[0] = valor
            ventana.destroy()

        self._boton(botones, "Cancelar", lambda: elegir(False)).pack(side="left", padx=6, ipady=5, ipadx=12)
        self._boton(botones, aceptar, lambda: elegir(True), principal=True).pack(
            side="left", padx=6, ipady=5, ipadx=12
        )
        ventana.grab_set()
        ventana.wait_window(ventana)
        return resultant[0]

    def _abrir_chat(self, chat_id: str) -> None:
        self._chat_actual = chat_id

        def tarea() -> None:
            try:
                datos = self.api.obtener_chat(chat_id)
            except Exception as exc:
                self._publicar(self._mensaje_aviso, f"No pude abrir el chat: {exc}")
                return
            mensajes = datos.get("mensajes")
            proyecto = datos.get("proyecto") or {}
            chat_obj = datos.get("chat") or {}
            contexto = str(chat_obj.get("titulo") or "Chat")
            if isinstance(proyecto, dict) and proyecto.get("nombre"):
                contexto = f"{proyecto['nombre']} · {contexto}"
            self._publicar(self.titulo_chat.configure, text=contexto)
            self._publicar(
                self._aplicar_mensajes,
                [m for m in mensajes if isinstance(m, dict)] if isinstance(mensajes, list) else [],
            )

        self._en_hilo(tarea, "atenea-abrir-chat")

    def _insertar_contenido(self, contenido: str, etiqueta: str) -> None:
        """Resalta código y listas sin cambiar ni una coma del texto original."""
        dentro_codigo = False
        for linea in contenido.splitlines(keepends=True):
            if linea.lstrip().startswith("```"):
                dentro_codigo = not dentro_codigo
                self.texto.insert("end", linea, ("codigo",))
            elif dentro_codigo:
                self.texto.insert("end", linea, ("codigo",))
            elif linea.lstrip().startswith(("- ", "* ", "1. ")):
                self.texto.insert("end", linea, ("lista", etiqueta))
            else:
                self.texto.insert("end", linea, (etiqueta,))

    def _aplicar_mensajes(self, mensajes: list[dict[str, Any]]) -> None:
        self._mensajes_cache = mensajes
        self._lineas_mensajes: list[tuple[str, str, str, str]] = []
        self.texto.configure(state="normal")
        self.texto.delete("1.0", "end")
        for mensaje in mensajes:
            rol = str(mensaje.get("rol") or mensaje.get("role") or "")
            contenido = str(mensaje.get("texto") or "")
            if not contenido:
                continue
            cabecera = "Tú" if rol == "user" else "Atenea" if rol == "assistant" else "Sistema"
            etiqueta = (
                "titulo_usuario" if rol == "user"
                else "titulo_atenea" if rol == "assistant"
                else "sistema"
            )
            hora = _hora_relativa(str(mensaje.get("creado") or ""))
            inicio = self.texto.index("end-1c")
            self.texto.insert("end", f"{cabecera}  {hora}\n", (etiqueta,))
            self._insertar_contenido(contenido, "usuario" if rol == "user" else "atenea")
            self.texto.insert("end", "\n")
            meta = mensaje.get("meta") or {}
            if isinstance(meta, dict):
                if meta.get("tps"):
                    self.texto.insert("end", f"  ·  {meta['tps']} tok/s\n", ("pasos",))
                pasos = meta.get("pasos")
                if isinstance(pasos, list) and pasos:
                    self.texto.insert("end", f"  ·  {len(pasos)} pasos\n", ("pasos",))
            self.texto.insert("end", "\n")
            self._lineas_mensajes.append(
                (inicio, self.texto.index("end-1c"), rol, str(mensaje.get("id") or ""))
            )
        self.texto.configure(state="disabled")
        self.texto.see("end")

    def _nuevo_chat(self) -> None:
        proyecto_id = self._proyecto_actual if self._tab_lista == "chats" else None

        def tarea() -> None:
            try:
                chat = self.api.crear_chat(proyecto_id=proyecto_id)
            except Exception as exc:
                self._publicar(self._mensaje_aviso, f"No pude crear el chat: {exc}")
                return
            if chat:
                self._publicar(self._abrir_chat, str(chat.get("id") or ""))
            self._publicar(self._cargar_chats)

        self._en_hilo(tarea, "atenea-nuevo-chat")

    def _nuevo_proyecto(self) -> None:
        tk = self._tk
        ventana = tk.Toplevel(self.root)
        ventana.title("Nuevo proyecto")
        ventana.configure(bg=FONDO)
        ventana.transient(self.root)
        ventana.resizable(False, False)

        tk.Label(ventana, text="Nombre", bg=FONDO, fg=TEXTO_SUAVE).grid(row=0, column=0, sticky="w", padx=16, pady=(16, 4))
        nombre = tk.Entry(ventana, bg=FONDO_TARJETA, fg=TEXTO, relief="flat", width=34)
        nombre.grid(row=0, column=1, padx=16, pady=(16, 4))
        tk.Label(ventana, text="Carpeta", bg=FONDO, fg=TEXTO_SUAVE).grid(row=1, column=0, sticky="w", padx=16, pady=4)
        carpeta = tk.Entry(ventana, bg=FONDO_TARJETA, fg=TEXTO, relief="flat", width=34)
        carpeta.grid(row=1, column=1, padx=16, pady=4)
        self._boton(
            ventana, "Examinar…",
            lambda: carpeta.delete(0, "end") or carpeta.insert(0, self.api.elegir_carpeta()),
        ).grid(row=2, column=1, sticky="w", padx=16, pady=(0, 12))
        nombre.focus_set()

        def crear() -> None:
            valor = nombre.get().strip()
            if not valor:
                return
            ruta = carpeta.get().strip()
            ventana.destroy()

            def tarea() -> None:
                try:
                    proyecto = self.api.crear_proyecto(valor, ruta)
                    if proyecto:
                        self.api.crear_chat(proyecto_id=str(proyecto.get("id") or ""))
                except Exception as exc:
                    self._publicar(self._mensaje_aviso, f"No pude crear el proyecto: {exc}")
                self._publicar(self._cargar_proyectos)

            self._en_hilo(tarea, "atenea-nuevo-proyecto")

        fila = tk.Frame(ventana, bg=FONDO)
        fila.grid(row=3, column=0, columnspan=2, pady=(4, 16))
        self._boton(fila, "Cancelar", ventana.destroy).pack(side="left", padx=6, ipady=5, ipadx=10)
        self._boton(fila, "Crear", crear, principal=True).pack(side="left", padx=6, ipady=5, ipadx=10)

    def enviar(self, origen_voz: bool = False) -> None:
        if self._enviando:
            return
        texto_usuario = self.entrada.get().strip()
        adjuntos = list(self._adjuntos)
        if not texto_usuario and not adjuntos:
            return

        partes: list[str] = [texto_usuario] if texto_usuario else []
        imagenes: list[str] = []
        archivos: list[dict[str, Any]] = []
        for numero, adjunto in enumerate(adjuntos, 1):
            if adjunto.get("tipo") == "imagen":
                imagenes.append(str(adjunto.get("dato") or ""))
            else:
                nombre = str(adjunto.get("nombre") or "archivo")
                contenido = str(adjunto.get("texto") or "")[:120_000]
                partes.append(f"### Archivo {numero}: {nombre}\n{contenido}")
                archivos.append({
                    "nombre": nombre,
                    "formato": str(adjunto.get("formato") or ""),
                    "tamano": int(adjunto.get("tamano") or 0),
                    "paginas": adjunto.get("paginas"),
                })
        texto = "\n\n".join(partes)
        pid = uuid.uuid4().hex[:12]
        self._enviando = True
        self._pid_actual = pid
        self.boton_enviar.configure(state="disabled")
        self.boton_detener.pack(side="left", padx=2, pady=8, ipady=4)
        self.entrada.delete(0, "end")
        self._limpiar_adjuntos()
        self.marco_progreso.pack(fill="x", pady=(4, 0))
        self.texto_progreso.delete("1.0", "end")
        chat_id = self._chat_actual
        proyecto_id = self._proyecto_actual

        def tarea() -> None:
            try:
                respuesta = self.api.enviar(
                    texto, chat_id, proyecto_id, imagenes, archivos, origen_voz, pid
                )
                self._publicar(self._respuesta_listo, respuesta)
            except Exception as exc:
                self._publicar(self._respuesta_error, str(exc))

        self._en_hilo(tarea, "atenea-enviar")
        self._sondear_progreso(pid)

    def _sondear_progreso(self, pid: str) -> None:
        def tarea() -> None:
            if pid != getattr(self, "_pid_actual", ""):
                return
            try:
                datos = self.api.progreso(pid)
                pasos = datos.get("pasos")
                if isinstance(pasos, list):
                    self._publicar(self._mostrar_pasos, pasos)
            except Exception:
                pass
            if self._enviando:
                self.root.after(250, lambda: self._sondear_progreso(pid))

        self._en_hilo(tarea, "atenea-progreso-ui")

    def _mostrar_pasos(self, pasos: list[dict[str, Any]]) -> None:
        self.texto_progreso.delete("1.0", "end")
        for paso in pasos[-30:]:
            if not isinstance(paso, dict):
                continue
            verbo = str(paso.get("etapa") or paso.get("tipo") or "Paso")
            detalle = str(paso.get("detalle") or paso.get("texto") or "")
            self.texto_progreso.insert("end", f"· {verbo}: {detalle[:160]}\n")

    def detener(self) -> None:
        self._pid_actual = ""
        self._enviando = False
        self.boton_detener.pack_forget()
        self.boton_enviar.configure(state="normal")
        self.marco_progreso.pack_forget()

        def tarea() -> None:
            try:
                self.api.cancelar_progreso()
            except Exception:
                pass
            try:
                self.api.detener_voz()
            except Exception:
                pass

        self._en_hilo(tarea, "atenea-detener")

    def _respuesta_listo(self, respuesta: dict[str, Any]) -> None:
        self._pid_actual = ""
        self._enviando = False
        self.boton_detener.pack_forget()
        self.boton_enviar.configure(state="normal")
        self.marco_progreso.pack_forget()
        chat_id = str(respuesta.get("chat_id") or self._chat_actual or "")
        self._chat_actual = chat_id or None

        if str(respuesta.get("decision") or "") == "pendiente_confirmacion":
            pendiente = str(respuesta.get("id") or "")
            mensaje = str(respuesta.get("mensaje") or "¿Confirmas la acción?")
            self._mensaje_aviso(f"(nivel N{respuesta.get('nivel', '?')}) {mensaje}")
            if pendiente and self._confirmar("Confirmar acción", mensaje, "SÍ, confirmar"):

                def confirmar() -> None:
                    try:
                        self.api.confirmar(pendiente, "s")
                    except Exception as exc:
                        self._publicar(self._mensaje_aviso, f"No pude confirmar: {exc}")

                self._en_hilo(confirmar, "atenea-confirmar")
            return

        if chat_id:
            self._abrir_chat(chat_id)
        self._cargar_chats()
        if respuesta.get("audio_b64"):
            self._reproducir_audio(respuesta)

    def _reproducir_audio(self, respuesta: dict[str, Any]) -> None:
        """Reproduce el audio que ya generó la API; no sintetiza dos veces."""
        audio = str(respuesta.get("audio_b64") or "")
        if not audio:
            return

        def tarea() -> None:
            try:
                import base64
                import io
                import time

                import pygame

                pygame.mixer.init()
                pygame.mixer.music.load(io.BytesIO(base64.b64decode(audio)))
                pygame.mixer.music.play()
                while pygame.mixer.music.get_busy():
                    time.sleep(0.1)
            except Exception:
                pass

        self._en_hilo(tarea, "atenea-tts")

    def _respuesta_error(self, error: str) -> None:
        self._pid_actual = ""
        self._enviando = False
        self.boton_detener.pack_forget()
        self.boton_enviar.configure(state="normal")
        self.marco_progreso.pack_forget()
        self._mensaje_aviso(f"No pude responder: {error}")

    # --- Copiar / editar / borrar mensajes ------------------------------------------
    def _mensaje_en(self, indice: str) -> dict[str, Any] | None:
        for inicio, fin, _rol, mid in getattr(self, "_lineas_mensajes", []):
            try:
                if self.texto.compare(indice, ">=", inicio) and self.texto.compare(indice, "<", fin):
                    return next(
                        (m for m in self._mensajes_cache if str(m.get("id") or "") == mid), None
                    )
            except Exception:
                continue
        return None

    def _menu_mensaje(self, evento) -> None:
        tk = self._tk
        mensaje = self._mensaje_en(self.texto.index(f"@{evento.x},{evento.y}"))
        menu = tk.Menu(self.root, tearoff=0, bg=FONDO_TARJETA, fg=TEXTO)
        menu.add_command(label="Copiar", command=lambda: self._copiar_mensaje(mensaje))
        if mensaje is not None and "```" in str(mensaje.get("texto") or ""):
            menu.add_command(label="Copiar código", command=lambda: self._copiar_codigo(mensaje))
        if mensaje is not None and str(mensaje.get("rol") or "") == "user":
            menu.add_command(label="Editar y retroceder", command=lambda: self._editar_mensaje(mensaje))
        menu.add_command(label="Eliminar", command=lambda: self._borrar_mensaje(mensaje))
        try:
            menu.tk_popup(evento.x_root, evento.y_root)
        finally:
            menu.grab_release()

    def _toast(self, texto: str) -> None:
        tk = self._tk
        aviso = tk.Label(
            self.root, text=texto, bg=FONDO_TARJETA, fg=TEXTO,
            font=("Segoe UI", 9), relief="ridge",
        )
        aviso.place(relx=0.5, rely=0.94, anchor="center")
        self.root.after(3600, aviso.destroy)

    def _copiar_mensaje(self, mensaje: dict[str, Any] | None) -> None:
        if mensaje is None:
            return
        texto = str(mensaje.get("texto") or "")
        self.root.clipboard_clear()
        self.root.clipboard_append(texto)
        self.root.update_idletasks()
        self._toast("¡Copiado!")

    def _copiar_codigo(self, mensaje: dict[str, Any]) -> None:
        partes = str(mensaje.get("texto") or "").split("```")
        bloques = [parte.strip("\n") for parte in partes[1::2]]
        if not bloques:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append("\n\n".join(bloques))
        self.root.update_idletasks()
        self._toast("Código copiado")

    def _editar_mensaje(self, mensaje: dict[str, Any]) -> None:
        self.entrada.delete(0, "end")
        self.entrada.insert(0, str(mensaje.get("texto") or ""))
        self._retroceder(str(mensaje.get("id") or ""))

    def _borrar_mensaje(self, mensaje: dict[str, Any] | None) -> None:
        if mensaje is None:
            return
        mid = str(mensaje.get("id") or "")
        chat_id = self._chat_actual or ""
        if not mid or not chat_id:
            return

        def tarea() -> None:
            try:
                if mid:
                    self.api.borrar_mensaje(chat_id, mid)
                else:
                    self.api.retroceder(chat_id, mid)
            except Exception as exc:
                self._publicar(self._mensaje_aviso, f"No pude borrar el mensaje: {exc}")
            self._publicar(self._abrir_chat, chat_id)

        self._en_hilo(tarea, "atenea-borrar-mensaje")

    def _retroceder(self, mid: str) -> None:
        chat_id = self._chat_actual or ""
        if not chat_id or not mid:
            return

        def tarea() -> None:
            try:
                self.api.retroceder(chat_id, mid)
            except Exception as exc:
                self._publicar(self._mensaje_aviso, f"No pude retroceder: {exc}")
            self._publicar(self._abrir_chat, chat_id)
            self._publicar(self._cargar_chats, False)

        self._en_hilo(tarea, "atenea-retroceder")

    # --- Adjuntos -------------------------------------------------------------------
    def _limpiar_adjuntos(self) -> None:
        self._adjuntos.clear()
        for widget in list(self.visor_adjuntos.winfo_children()):
            widget.destroy()
        self.visor_adjuntos.pack_forget()

    def _anadir_adjunto(self, adjunto: dict[str, Any]) -> None:
        self._adjuntos.append(adjunto)
        self.visor_adjuntos.pack(fill="x")
        fila = self._tk.Frame(self.visor_adjuntos, bg=FONDO_PANEL)
        fila.pack(fill="x", padx=8, pady=2)
        self._tk.Label(
            fila, text=str(adjunto.get("nombre") or "adjunto")[:60],
            bg=FONDO_PANEL, fg=TEXTO_SUAVE, anchor="w",
        ).pack(side="left", fill="x", expand=True)
        self._boton(
            fila, "✕", lambda: self._quitar_adjunto(adjunto, fila)
        ).pack(side="right")

    def _quitar_adjunto(self, adjunto: dict[str, Any], fila) -> None:
        try:
            self._adjuntos.remove(adjunto)
        except ValueError:
            pass
        fila.destroy()
        if not self._adjuntos:
            self.visor_adjuntos.pack_forget()

    def _adjuntar_imagen(self) -> None:
        from tkinter import filedialog

        rutas = filedialog.askopenfilenames(
            title="Adjuntar imágenes",
            filetypes=[("Imágenes", "*.png *.jpg *.jpeg *.gif *.bmp *.webp")],
        )
        for ruta in rutas:
            try:
                import base64
                import mimetypes

                datos = Path(ruta).read_bytes()
                tipo = mimetypes.guess_type(ruta)[0] or "image/png"
                self._anadir_adjunto({
                    "tipo": "imagen",
                    "nombre": Path(ruta).name,
                    "dato": f"data:{tipo};base64,{base64.b64encode(datos).decode('ascii')}",
                })
            except Exception as exc:
                self._toast(f"No pude adjuntar: {exc}")

    def _adjuntar_documento(self) -> None:
        from tkinter import filedialog

        rutas = filedialog.askopenfilenames(title="Adjuntar documento")
        for ruta in rutas:
            self._procesar_documento(ruta)

    def _pegar_imagen(self, _evento) -> None:
        try:
            from PIL import ImageGrab

            imagen = ImageGrab.grabclipboard()
            if imagen is None or not hasattr(imagen, "save"):
                return
            import base64
            from io import BytesIO

            buffer = BytesIO()
            imagen.save(buffer, format="PNG")
            self._anadir_adjunto({
                "tipo": "imagen",
                "nombre": "imagen_portapapeles.png",
                "dato": "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii"),
            })
            self._toast("Imagen pegada")
        except Exception:
            pass

    def _al_soltar_archivos(self, evento) -> None:
        try:
            rutas = self.root.tk.splitlist(str(evento.data))
        except Exception:
            rutas = []
        for ruta in rutas:
            if str(ruta).lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")):
                self._anadir_adjunto({
                    "tipo": "imagen",
                    "nombre": Path(ruta).name,
                    "dato": "data:image/png;base64," + base64.b64encode(
                        Path(ruta).read_bytes()
                    ).decode("ascii"),
                })
            else:
                self._procesar_documento(str(ruta))

    def _procesar_documento(self, ruta: str) -> None:
        def tarea() -> None:
            try:
                datos = Path(ruta).read_bytes()
                if len(datos) < 10_000_000 and Path(ruta).suffix.lower() in {
                    ".txt", ".md", ".py", ".js", ".json", ".csv", ".html", ".xml", ".yaml", ".yml", ".sql"
                }:
                    adjunto = {
                        "tipo": "documento", "nombre": Path(ruta).name,
                        "formato": Path(ruta).suffix.lstrip("."), "tamano": len(datos),
                        "paginas": None, "texto": datos.decode("utf-8", errors="replace"),
                    }
                else:
                    extraido = self.api.extraer_archivo(Path(ruta).name, datos)
                    adjunto = {
                        "tipo": "documento", "nombre": str(extraido.get("nombre") or Path(ruta).name),
                        "formato": str(extraido.get("formato") or ""),
                        "tamano": int(extraido.get("tamano") or len(datos)),
                        "paginas": extraido.get("paginas"), "texto": str(extraido.get("texto") or ""),
                    }
                self._publicar(self._anadir_adjunto, adjunto)
            except Exception as exc:
                self._publicar(self._toast, f"No pude leer el documento: {exc}")

        self._en_hilo(tarea, "atenea-documento")

    # --- Micrófono local ------------------------------------------------------------
    def _alternar_microfono(self) -> None:
        if self._grabando:
            self._parar_grabacion()
            return

        def tarea() -> None:
            try:
                self.api.actividad_voz()
            except Exception:
                pass
            self._publicar(self._iniciar_grabacion)

        self._en_hilo(tarea, "atenea-mic-preparar")

    def _iniciar_grabacion(self) -> None:
        try:
            import sounddevice as sd

            self._grabando = True
            self._audio_bloques: list[bytes] = []
            self.boton_mic.configure(text="🛑", fg="#FF6B6B")
            self.etiqueta_escucha.pack(fill="x")

            def entrada(datos, _frames, _tiempo, _estado):
                if self._grabando:
                    self._audio_bloques.append(bytes(datos))

            stream = sd.InputStream(samplerate=16000, channels=1, dtype="int16", callback=entrada)
            stream.start()
            self._stream_mic = stream
            self._beep(440, 880)
        except Exception as exc:
            self._grabando = False
            self._toast(f"Micrófono no disponible: {exc}")

    def _parar_grabacion(self) -> None:
        self._grabando = False
        self.boton_mic.configure(text="🎤", fg=TEXTO_SUAVE)
        self.etiqueta_escucha.pack_forget()
        self._beep(660, 330)
        try:
            self._stream_mic.stop()
            self._stream_mic.close()
        except Exception:
            pass
        bloques = list(getattr(self, "_audio_bloques", []))
        if not bloques:
            return

        def tarea() -> None:
            try:
                import base64
                import wave
                from io import BytesIO

                buffer = BytesIO()
                with wave.open(buffer, "wb") as wav:
                    wav.setnchannels(1)
                    wav.setsampwidth(2)
                    wav.setframerate(16000)
                    wav.writeframes(b"".join(bloques))
                respuesta = self.api.transcribir(
                    base64.b64encode(buffer.getvalue()).decode("ascii"), "wav", "es"
                )
                texto = str(respuesta.get("texto") or "").strip()
                if texto:
                    self._publicar(self._transcripcion_lista, texto)
                else:
                    self._publicar(self._toast, "No se entendió el audio")
            except Exception as exc:
                self._publicar(self._toast, f"No pude transcribir: {exc}")

        self._en_hilo(tarea, "atenea-mic-transcribir")

    def _transcripcion_lista(self, texto: str) -> None:
        self.entrada.delete(0, "end")
        self.entrada.insert(0, texto)
        self._toast(f"Comando recibido: {texto[:60]}")
        self.enviar(origen_voz=True)

    def _beep(self, desde: int, hasta: int) -> None:
        def tarea() -> None:
            try:
                import winsound

                winsound.Beep(desde, 60)
                winsound.Beep(hasta, 60)
            except Exception:
                pass

        self._en_hilo(tarea, "atenea-ptt-beep")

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

    def _al_enter(self, evento: Any) -> str | None:
        if int(getattr(evento, "state", 0)) & 0x1:  # Mayús+Enter = salto de línea
            return None
        self.enviar()
        return "break"

    def _enlazar_atajo_mic(self, tecla: str) -> None:
        for secuencia in self._atajos_mic:
            try:
                self.root.unbind_all(secuencia)
            except Exception:
                pass
        mapeo = {
            "ctrl": "Control", "control": "Control", "alt": "Alt",
            "shift": "Shift", "win": "Super", "space": "space", "esc": "Escape",
        }
        partes = [mapeo.get(p.strip().lower(), p.strip()) for p in tecla.split("+") if p.strip()]
        if not partes:
            return
        secuencia = f"<{'-'.join(partes)}>" if len(partes) > 1 else f"<Key-{partes[0]}>"
        try:
            self.root.bind_all(secuencia, lambda _e: self._alternar_microfono())
            self._atajos_mic = [secuencia]
        except Exception:
            self._atajos_mic = []

    def _enviar_texto_chat(self, texto: str) -> None:
        """La configuración puede lanzar acciones por el mismo conductor del chat."""
        if self._enviando:
            self._toast("Espera a que termine la respuesta actual")
            return
        self.entrada.delete(0, "end")
        self.entrada.insert(0, texto)
        self.enviar()

    def _abrir_configuracion(self, seccion: str | None = None) -> None:
        """Abre el panel nativo solo cuando se pide; no se precarga al arrancar."""
        ventana = getattr(self, "_ventana_config", None)
        if ventana is not None and ventana.winfo_exists():
            ventana.lift()
            ventana.focus_force()
            return
        from app.native_config import PanelConfiguracion

        tk = self._tk
        ventana = tk.Toplevel(self.root)
        ventana.title("Atenea · Configuración")
        ventana.geometry("980x720")
        ventana.minsize(760, 520)
        ventana.configure(bg=FONDO)
        try:
            icono = RAIZ / "api" / "panel" / "icon.ico"
            if icono.exists():
                ventana.iconbitmap(str(icono))
        except Exception:
            pass
        self._ventana_config = ventana
        ventana.bind("<Destroy>", lambda _e: setattr(self, "_ventana_config", None))
        panel = PanelConfiguracion(
            ventana,
            self.api,
            confirmar=self._confirmar,
            avisar=self._toast,
            enviar_chat=self._enviar_texto_chat,
            salir_app=self._salir,
        )
        panel.pack(fill="both", expand=True)
        if seccion in panel._pestanas:
            panel.notebook.select(panel._pestanas[seccion])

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
