"""Panel de configuración nativo de Atenea (Tkinter, sin navegador embebido).

Repite las 7 pestañas del panel web usando la misma API local. No guarda nada
por su cuenta: todas las escrituras pasan por ``/configuracion/...`` con la
confirmación explícita que exige el backend.
"""
from __future__ import annotations

import threading
from typing import Any, Callable

from tkinter import ttk

FONDO = "#0D0B14"
FONDO_PANEL = "#151221"
FONDO_TARJETA = "#1E1A2E"
TEXTO = "#EDE9F6"
TEXTO_SUAVE = "#A9A2C0"
ACENTO = "#7C6CF2"

# Parámetros del cerebro expuestos en el panel web. 'ruta_modelo' se omite:
# el GGUF oficial se mantiene fijo a propósito.
CEREBRO_CAMPOS: tuple[tuple[str, str, Any], ...] = (
    ("temperatura", "Temperatura", 0.70),
    ("top_p", "Top_p", 0.80),
    ("top_k", "Top_k", 20),
    ("min_p", "Min_p", 0.0),
    ("typical_p", "Typical_p", 1.0),
    ("presence_penalty", "Presence penalty", 1.5),
    ("frequency_penalty", "Frequency penalty", 0.0),
    ("repeat_penalty", "Repeat penalty", 1.0),
    ("repeat_last_n", "Repeat last N", 64),
    ("dynatemp_range", "Dynatemp range", 0.0),
    ("dry_multiplier", "DRY multiplier", 0.0),
    ("seed", "Seed", -1),
    ("thinking_habilitado", "Thinking activo", False),
    ("thinking_en_voz", "Thinking en voz", False),
    ("reasoning_budget", "Budget de razonamiento", 0),
    ("max_tokens", "Máx. tokens texto", 3500),
    ("max_tokens_voz", "Máx. tokens voz", 512),
    ("max_historial", "Turnos de historial", 12),
    ("timeout_segundos", "Timeout (s)", 120.0),
    ("cpu_moe", "CPU-MoE", True),
    ("n_cpu_moe", "Threads CPU-MoE", 0),
    ("moe_cache_mib", "Caché MoE (MiB)", 0),
    ("ngl", "Capas en GPU (ngl)", 99),
    ("mmproj_offload", "mmproj en GPU", False),
    ("kv_offload", "K/V offload", True),
    ("fit_habilitado", "Fit automático", False),
    ("fit_target", "Fit target", 4096),
    ("ctx_size", "Contexto", 8192),
    ("cache_type_k", "Caché K", "q8_0"),
    ("cache_type_v", "Caché V", "q8_0"),
    ("batch_size", "Batch", 512),
    ("ubatch_size", "Ubatch", 128),
    ("flash_attn", "Flash attention", True),
    ("threads", "Threads", 8),
    ("threads_batch", "Threads batch", 16),
    ("parallel", "Slots (-np)", 1),
    ("load_mode", "Modo de carga", "auto"),
)

PERFILES_CEREBRO: dict[str, dict[str, Any]] = {
    "RAM 64GB + Juegos": {
        "temperatura": 0.70, "top_p": 0.80, "presence_penalty": 1.50,
        "cpu_moe": True, "ngl": 99, "ctx_size": 8192, "batch_size": 512,
        "ubatch_size": 128, "cache_type_k": "q8_0", "cache_type_v": "q8_0",
        "flash_attn": True, "thinking_habilitado": False, "reasoning_budget": 0,
        "max_tokens": 3500, "kv_offload": True, "moe_cache_mib": 0,
    },
    "Ultra Mínima VRAM": {
        "temperatura": 0.70, "top_p": 0.80, "presence_penalty": 1.50,
        "cpu_moe": True, "ngl": 99, "ctx_size": 8192, "batch_size": 512,
        "ubatch_size": 128, "cache_type_k": "q4_0", "cache_type_v": "q4_0",
        "flash_attn": True, "thinking_habilitado": False, "reasoning_budget": 0,
        "max_tokens": 3500, "kv_offload": False, "moe_cache_mib": 0,
    },
    "Razonamiento Máximo": {
        "temperatura": 0.60, "top_p": 0.95, "presence_penalty": 0.50,
        "cpu_moe": True, "ngl": 99, "ctx_size": 16384, "batch_size": 1024,
        "ubatch_size": 256, "cache_type_k": "q8_0", "cache_type_v": "q8_0",
        "flash_attn": True, "thinking_habilitado": True, "reasoning_budget": 4096,
        "max_tokens": 6000, "kv_offload": True, "moe_cache_mib": 0,
    },
}


class PanelConfiguracion(ttk.Frame):
    """Pestañas de configuración; ``api`` es el mismo cliente de la ventana."""

    def __init__(
        self,
        master,
        api,
        *,
        confirmar: Callable[[str, str, str], bool],
        avisar: Callable[[str], None],
        enviar_chat: Callable[[str], None],
        salir_app: Callable[[], None],
    ) -> None:
        super().__init__(master)
        self.api = api
        self._confirmar = confirmar
        self._avisar = avisar
        self._enviar_chat = enviar_chat
        self._salir_app = salir_app
        self._config: dict[str, Any] = {}
        self._vars: dict[str, Any] = {}
        self._cerebro_vars: dict[str, Any] = {}

        self._estilo = ttk.Style()
        self._estilo.configure("Atenea.TNotebook.Tab", padding=(10, 4))

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=6, pady=6)
        self._pestanas: dict[str, ttk.Frame] = {}
        for nombre in (
            "Permisos", "Apps", "Spotify", "Voz y Audio", "Modo juego", "Cerebro", "Inicio"
        ):
            self._pestanas[nombre] = ttk.Frame(self.notebook)
            self.notebook.add(self._pestanas[nombre], text=nombre)

        self._construir_permisos()
        self._construir_apps()
        self._construir_spotify()
        self._construir_voz()
        self._construir_juego()
        self._construir_cerebro()
        self._construir_inicio()
        self.recargar()

    def _boton(self, madre, texto: str, comando):
        return ttk.Button(madre, text=texto, command=comando)

    def _fila(self, madre, texto: str):
        fila = ttk.Frame(madre)
        fila.pack(fill="x", padx=10, pady=3)
        ttk.Label(fila, text=texto, width=32, anchor="w").pack(side="left")
        return fila

    def _check(self, madre, clave: str, texto: str):
        variable = self._tk_var(madre, bool)
        ttk.Checkbutton(madre, text=texto, variable=variable).pack(anchor="w", padx=12, pady=2)
        self._vars[clave] = variable
        return variable

    def _tk_var(self, madre, tipo):
        from tkinter import BooleanVar, DoubleVar, IntVar, StringVar

        return {bool: BooleanVar, int: IntVar, float: DoubleVar, str: StringVar}.get(
            tipo, StringVar
        )(master=madre)

    # ---------------------------------------------------------------- Permisos
    def _construir_permisos(self) -> None:
        madre = self._pestanas["Permisos"]
        ttk.Label(
            madre, text="Controlar multimedia sin pedir confirmación (N1)",
            font=("Segoe UI", 11, "bold"),
        ).pack(anchor="w", padx=12, pady=(14, 4))
        self._check(madre, "multimedia_sin_confirmacion", "Permitir multimedia sin confirmar")
        ttk.Label(
            madre, text="Los niveles N2/N3 siguen pidiendo confirmación y quedan auditados.",
            foreground=TEXTO_SUAVE,
        ).pack(anchor="w", padx=12, pady=(2, 8))
        self._boton(
            madre, "Guardar", lambda: self._guardar(
                "multimedia",
                {"sin_confirmacion": bool(self._vars["multimedia_sin_confirmacion"].get()),
                 "confirmar": True},
            )
        ).pack(anchor="w", padx=12)

    # -------------------------------------------------------------------- Apps
    def _construir_apps(self) -> None:
        madre = self._pestanas["Apps"]
        ttk.Label(madre, text="Lista negra de aplicaciones", font=("Segoe UI", 11, "bold")).pack(
            anchor="w", padx=12, pady=(12, 4)
        )
        self.lista_apps = tk_listbox(madre, height=6)
        ttk.Button(madre, text="Desbloquear", command=self._desbloquear_app).pack(
            anchor="w", padx=12, pady=4
        )
        ttk.Label(madre, text="Bloquear aplicación", font=("Segoe UI", 10, "bold")).pack(
            anchor="w", padx=12, pady=(10, 2)
        )
        fila = self._fila(madre, "Identificador")
        self._vars["app_id"] = ttk.Entry(fila, width=28)
        self._vars["app_id"].pack(side="left", fill="x", expand=True)
        fila = self._fila(madre, "Ejecutable")
        self._vars["app_ejecutable"] = ttk.Entry(fila, width=28)
        self._vars["app_ejecutable"].pack(side="left", fill="x", expand=True)
        self._vars["app_confirmo"] = self._tk_var(madre, bool)
        ttk.Checkbutton(
            madre, text="Confirmo bloquear", variable=self._vars["app_confirmo"]
        ).pack(anchor="w", padx=12, pady=4)
        ttk.Button(madre, text="🚫 Bloquear en lista negra", command=self._bloquear_app).pack(
            anchor="w", padx=12, pady=2
        )
        ttk.Label(madre, text="Propuestas de Atenea", font=("Segoe UI", 10, "bold")).pack(
            anchor="w", padx=12, pady=(12, 2)
        )
        self.lista_propuestas = tk_listbox(madre, height=4)

    def _bloquear_app(self) -> None:
        app = str(self._vars["app_id"].get()).strip()
        ejecutable = str(self._vars["app_ejecutable"].get()).strip()
        if not app or not ejecutable:
            self._avisar("Faltan identificador o ejecutable")
            return
        if not bool(self._vars["app_confirmo"].get()):
            self._avisar("Marca la confirmación para bloquear")
            return
        if not self._confirmar("Bloquear aplicación", f"¿Bloquear {app} ({ejecutable})?", "Bloquear"):
            return
        self._guardar(
            "apps",
            {"app": app, "ejecutable": ejecutable, "confirmar": True},
        )

    def _desbloquear_app(self) -> None:
        seleccion = self.lista_apps.curselection()
        if not seleccion:
            return
        app = str(self.lista_apps.get(int(seleccion[0]))).split(" ")[0]
        if not self._confirmar("Desbloquear aplicación", f"¿Quitar {app} de la lista negra?", "Quitar"):
            return
        self._guardar("apps", {"app": app, "quitar": True, "confirmar": True})

    # ------------------------------------------------------------------ Spotify
    def _construir_spotify(self) -> None:
        madre = self._pestanas["Spotify"]
        self.etiqueta_spotify = ttk.Label(
            madre, text="Desconectado", font=("Segoe UI", 11, "bold")
        )
        self.etiqueta_spotify.pack(anchor="w", padx=12, pady=12)
        botones = ttk.Frame(madre)
        botones.pack(anchor="w", padx=12)
        ttk.Button(botones, text="Conectar Spotify", command=self._conectar_spotify).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(botones, text="Desvincular cuenta", command=self._desvincular_spotify).pack(
            side="left"
        )
        ttk.Label(madre, text="Playlists", font=("Segoe UI", 10, "bold")).pack(
            anchor="w", padx=12, pady=(14, 2)
        )
        self.lista_playlists = tk_listbox(madre, height=6)
        ttk.Button(madre, text="Poner", command=self._poner_playlist).pack(
            anchor="w", padx=12, pady=4
        )

    def _conectar_spotify(self) -> None:
        def tarea() -> None:
            try:
                # El propio endpoint /spotify/autorizar abre el navegador una vez.
                self.api.spotify("autorizar", {})
                self._publicar(self._avisar, "Esperando confirmación en el navegador…")
                for _ in range(40):
                    configuracion = self.api.configuracion()
                    spotify = configuracion.get("spotify") or {}
                    if spotify.get("conectado") or spotify.get("autorizado"):
                        self._publicar(self._aplicar_config, configuracion)
                        return
                    import time

                    time.sleep(1.5)
            except Exception as exc:
                self._publicar(self._avisar, f"No pude conectar Spotify: {exc}")

        self._en_hilo(tarea, "atenea-spotify-conectar")

    def _desvincular_spotify(self) -> None:
        if not self._confirmar(
            "Desvincular Spotify", "Se perderá la autorización guardada.", "Desvincular"
        ):
            return
        self._guardar_spotify("desvincular", {})

    def _poner_playlist(self) -> None:
        seleccion = self.lista_playlists.curselection()
        if not seleccion:
            return
        nombre = str(self.lista_playlists.get(int(seleccion[0])))
        self._enviar_chat(f"pon la playlist {nombre}")

    def _publicar(self, funcion, *args) -> None:
        self.after(0, lambda: funcion(*args))

    def _en_hilo(self, objetivo, nombre: str) -> None:
        threading.Thread(target=objetivo, daemon=True, name=nombre).start()

    def _guardar_spotify(self, accion: str, datos: dict[str, Any]) -> None:
        def tarea() -> None:
            try:
                self.api.spotify(accion, datos)
                self._publicar(self.recargar)
            except Exception as exc:
                self._publicar(self._avisar, f"No pude guardar Spotify: {exc}")

        self._en_hilo(tarea, "atenea-spotify-guardar")

    # --------------------------------------------------------------- Voz y audio
    def _construir_voz(self) -> None:
        madre = self._pestanas["Voz y Audio"]
        ttk.Label(madre, text="Voz y audio locales", font=("Segoe UI", 11, "bold")).pack(
            anchor="w", padx=12, pady=(10, 4)
        )
        for clave, texto in (
            ("stt_habilitado", "Transcripción (STT)"),
            ("tts_habilitado", "Síntesis (TTS)"),
            ("overlay_habilitado", "Overlay flotante"),
            ("push_to_talk", "Push-to-talk"),
            ("ocr_habilitado", "OCR"),
            ("n1_sin_confirmacion", "Permitir N1 por voz sin confirmación"),
            ("push_to_talk_sonido", "Sonido de feedback PTT"),
            ("push_to_talk_indicador", "Indicador visual del micrófono"),
        ):
            self._check(madre, clave, texto)

        fila = self._fila(madre, "Voz neuronal")
        self._vars["tts_voz"] = ttk.Combobox(fila, width=26, state="readonly")
        self._vars["tts_voz"].pack(side="left", fill="x", expand=True)
        fila = self._fila(madre, "Velocidad (-5..+5)")
        self._vars["tts_velocidad"] = ttk.Spinbox(fila, from_=-5, to=5, width=8)
        self._vars["tts_velocidad"].pack(side="left")
        ttk.Button(madre, text="🔊 Probar voz", command=self._probar_voz).pack(
            anchor="w", padx=12, pady=4
        )
        fila = self._fila(madre, "Modo de activación")
        self._vars["push_to_talk_modo"] = ttk.Combobox(
            fila, values=("hold", "toggle", "overlay_btn"), width=18, state="readonly"
        )
        self._vars["push_to_talk_modo"].pack(side="left")
        self._vars["push_to_talk_modo"].bind("<<ComboboxSelected>>", self._guardar_voz)
        fila = self._fila(madre, "Atajo del micrófono")
        self._vars["push_to_talk_tecla"] = ttk.Entry(fila, width=18)
        self._vars["push_to_talk_tecla"].pack(side="left")
        ttk.Button(fila, text="⌨️ Grabar tecla", command=self._capturar_atajo).pack(side="left", padx=4)
        ttk.Button(fila, text="✕ Restablecer", command=self._restablecer_atajo).pack(side="left")
        fila = self._fila(madre, "Entrada de audio")
        self._vars["dispositivo_entrada"] = ttk.Combobox(fila, width=26, state="readonly")
        self._vars["dispositivo_entrada"].pack(side="left", fill="x", expand=True)
        fila = self._fila(madre, "Salida de audio")
        self._vars["dispositivo_salida"] = ttk.Combobox(fila, width=26, state="readonly")
        self._vars["dispositivo_salida"].pack(side="left", fill="x", expand=True)
        botones = ttk.Frame(madre)
        botones.pack(anchor="w", padx=12, pady=6)
        ttk.Button(botones, text="🔄 Actualizar dispositivos", command=self.recargar).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(botones, text="🎙️ Probar micrófono", command=self._probar_microfono).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(botones, text="🔊 Probar audio", command=self._probar_audio).pack(side="left")
        ttk.Button(madre, text="Guardar voz", command=self._guardar_voz).pack(
            anchor="w", padx=12, pady=8
        )

    def _valores_voz(self) -> dict[str, Any]:
        claves = (
            "stt_habilitado", "tts_habilitado", "overlay_habilitado", "push_to_talk",
            "ocr_habilitado", "n1_sin_confirmacion", "push_to_talk_sonido",
            "push_to_talk_indicador", "push_to_talk_modo", "push_to_talk_tecla",
            "tts_voz", "tts_velocidad", "dispositivo_entrada", "dispositivo_salida",
            "overlay_posicion", "overlay_sensibilidad", "overlay_bloquear_juegos",
        )
        return {
            clave: self._vars[clave].get()
            for clave in claves
            if clave in self._vars
        }

    def _guardar_voz(self, *_evento) -> None:
        datos = self._valores_voz()
        datos["confirmar"] = True

        def tarea() -> None:
            try:
                self.api.guardar_configuracion("voz", datos)
                self._publicar(self._avisar, "Configuración de voz guardada")
            except Exception as exc:
                self._publicar(self._avisar, f"No pude guardar la voz: {exc}")

        self._en_hilo(tarea, "atenea-voz-guardar")

    def _probar_voz(self) -> None:
        def tarea() -> None:
            try:
                self.api.hablar(
                    "Hola, soy Atenea. Tu asistente local está funcionando.",
                    voz=str(self._vars["tts_voz"].get()),
                    velocidad=int(self._vars["tts_velocidad"].get() or 0),
                    reproducir=True,
                )
            except Exception as exc:
                self._publicar(self._avisar, f"No pude probar la voz: {exc}")

        self._en_hilo(tarea, "atenea-probar-voz")

    def _capturar_atajo(self) -> None:
        """Captura la combinación con Tk puro (sin dependencia de ``keyboard``)."""
        import tkinter as tk

        variable = self._vars["push_to_talk_tecla"]
        ventana = tk.Toplevel(self.winfo_toplevel())
        ventana.title("Pulsar combinación")
        ventana.geometry("360x120")
        ventana.transient(self.winfo_toplevel())
        ventana.resizable(False, False)
        tk.Label(
            ventana, text="Pulsa la combinación (por ejemplo Ctrl+Espacio)…",
            font=("Segoe UI", 10),
        ).pack(pady=(18, 6))
        etiqueta = tk.Label(ventana, text="…", font=("Segoe UI", 11, "bold"))
        etiqueta.pack()

        def guardar(combinacion: str) -> None:
            variable.set(combinacion)
            ventana.destroy()
            self._guardar_voz()
            self._avisar(f"Atajo de micrófono guardado: {combinacion}")

        def capturar(evento) -> None:
            tecla = str(evento.keysym).lower()
            if tecla in {
                "control_l", "control_r", "shift_l", "shift_r",
                "alt_l", "alt_r", "meta_l", "meta_r",
            }:
                return
            modificadores: list[str] = []
            if evento.state & 0x1:
                modificadores.append("shift")
            if evento.state & 0x4:
                modificadores.append("ctrl")
            if evento.state & 0x8:
                modificadores.append("alt")
            if evento.state & 0x80000:
                modificadores.append("win")
            nombre = {"space": "space", "escape": "esc"}.get(tecla, tecla)
            combinacion = "+".join(modificadores + [nombre])
            etiqueta.configure(text=combinacion)
            ventana.after(300, lambda: guardar(combinacion))

        ventana.bind("<KeyPress>", capturar)
        ventana.grab_set()
        ventana.focus_set()

    def _restablecer_atajo(self) -> None:
        self._vars["push_to_talk_tecla"].set("ctrl+space")
        self._guardar_voz()
        self._avisar("Atajo restablecido: ctrl+space")

    def _probar_microfono(self) -> None:
        def tarea() -> None:
            try:
                import sounddevice as sd

                with sd.InputStream(samplerate=16000, channels=1) as _stream:
                    import time

                    time.sleep(2)
                self._publicar(self._avisar, "Micrófono respondiendo")
            except Exception as exc:
                self._publicar(self._avisar, f"Micrófono no disponible: {exc}")

        self._en_hilo(tarea, "atenea-probar-mic")

    def _probar_audio(self) -> None:
        def tarea() -> None:
            try:
                import winsound

                for frecuencia in (523, 659, 784, 1046):
                    winsound.Beep(frecuencia, 140)
            except Exception:
                pass

        self._en_hilo(tarea, "atenea-probar-audio")

    # --------------------------------------------------------------- Modo juego
    def _construir_juego(self) -> None:
        madre = self._pestanas["Modo juego"]
        ttk.Label(madre, text="Asistente flotante", font=("Segoe UI", 11, "bold")).pack(
            anchor="w", padx=12, pady=(12, 4)
        )
        self._vars["overlay_dock_habilitado"] = self._tk_var(madre, bool)
        ttk.Checkbutton(
            madre, text="Habilitar asistente flotante",
            variable=self._vars["overlay_dock_habilitado"],
        ).pack(anchor="w", padx=12)
        for clave, texto, valores in (
            ("overlay_posicion", "Posición", ("top-center", "bottom-right", "bottom-center", "bottom-left")),
            ("overlay_sensibilidad", "Sensibilidad (px)", (5, 10, 16)),
        ):
            fila = self._fila(madre, texto)
            self._vars[clave] = ttk.Combobox(fila, values=valores, width=18, state="readonly")
            self._vars[clave].pack(side="left")
        self._vars["overlay_bloquear_juegos"] = self._tk_var(madre, bool)
        ttk.Checkbutton(
            madre, text="Bloquear apertura si hay juego o cursor capturado",
            variable=self._vars["overlay_bloquear_juegos"],
        ).pack(anchor="w", padx=12, pady=4)
        ttk.Button(madre, text="Guardar ajustes del asistente", command=self._guardar_voz).pack(
            anchor="w", padx=12, pady=8
        )
        ttk.Label(
            madre,
            text="Detección H10: perfiles automáticos RAM/VRAM con modelo ligero en juego.",
            foreground=TEXTO_SUAVE,
        ).pack(anchor="w", padx=12, pady=10)

    # ------------------------------------------------------------------ Cerebro
    def _construir_cerebro(self) -> None:
        madre = self._pestanas["Cerebro"]
        ttk.Label(madre, text="Qwen 3.6 35B · perfiles rápidos", font=("Segoe UI", 11, "bold")).pack(
            anchor="w", padx=10, pady=(10, 4)
        )
        perfiles = ttk.Frame(madre)
        perfiles.pack(fill="x", padx=10)
        for nombre, valores in PERFILES_CEREBRO.items():
            ttk.Button(
                perfiles, text=nombre,
                command=lambda v=valores: self._aplicar_perfil(v),
            ).pack(side="left", padx=(0, 6))

        lienzo = tk_canvas(madre)
        interior = ttk.Frame(lienzo)
        lienzo.create_window((0, 0), window=interior, anchor="nw")
        interior.bind("<Configure>", lambda _e: lienzo.configure(scrollregion=lienzo.bbox("all")))
        for clave, etiqueta, defecto in CEREBRO_CAMPOS:
            fila = self._fila(interior, etiqueta)
            if isinstance(defecto, bool):
                variable = self._tk_var(interior, bool)
                ttk.Checkbutton(fila, variable=variable).pack(side="left")
            elif isinstance(defecto, float):
                variable = self._tk_var(interior, float)
                ttk.Entry(fila, textvariable=variable, width=12).pack(side="left")
            elif isinstance(defecto, int):
                variable = self._tk_var(interior, int)
                ttk.Entry(fila, textvariable=variable, width=12).pack(side="left")
            else:
                variable = self._tk_var(interior, str)
                opciones = (
                    ("q4_0", "q8_0", "f16")
                    if clave.startswith("cache_type")
                    else ("auto", "none", "mmap", "mlock", "mmap+mlock", "dio")
                    if clave == "load_mode"
                    else None
                )
                control = (
                    ttk.Combobox(fila, values=opciones, width=16, state="readonly")
                    if opciones else ttk.Entry(fila, textvariable=variable, width=18)
                )
                control.pack(side="left")
                if opciones:
                    control.set(str(defecto))
                    variable = control
            self._cerebro_vars[clave] = variable
        ttk.Button(madre, text="💾 Guardar y aplicar", command=self._guardar_cerebro).pack(
            anchor="w", padx=10, pady=8
        )

    def _aplicar_perfil(self, valores: dict[str, Any]) -> None:
        for clave, valor in valores.items():
            variable = self._cerebro_vars.get(clave)
            if variable is None:
                continue
            try:
                variable.set(valor)
            except Exception:
                pass
        self._avisar("Perfil cargado. Pulsa Guardar y aplicar.")

    def _guardar_cerebro(self) -> None:
        datos: dict[str, Any] = {}
        for clave, variable in self._cerebro_vars.items():
            try:
                datos[clave] = variable.get()
            except Exception:
                continue
        datos["confirmar"] = True

        def tarea() -> None:
            try:
                respuesta = self.api.guardar_configuracion("cerebro", datos)
                mensaje = "Cerebro guardado"
                if respuesta.get("servidor_reiniciado") or respuesta.get("servidor_listo"):
                    mensaje += " y motor reiniciado"
                self._publicar(self._avisar, mensaje)
            except Exception as exc:
                self._publicar(self._avisar, f"No pude guardar el cerebro: {exc}")

        self._en_hilo(tarea, "atenea-cerebro-guardar")

    # ------------------------------------------------------------------- Inicio
    def _construir_inicio(self) -> None:
        madre = self._pestanas["Inicio"]
        self._vars["iniciar_con_windows"] = self._tk_var(madre, bool)
        ttk.Checkbutton(
            madre, text="Iniciar Atenea automáticamente al encender Windows",
            variable=self._vars["iniciar_con_windows"],
        ).pack(anchor="w", padx=12, pady=(14, 4))
        ttk.Button(madre, text="Guardar inicio con Windows", command=self._guardar_sistema).pack(
            anchor="w", padx=12
        )
        ttk.Label(madre, text="Al cerrar la ventana", font=("Segoe UI", 10, "bold")).pack(
            anchor="w", padx=12, pady=(16, 2)
        )
        self._vars["minimizar_al_cerrar"] = self._tk_var(madre, bool)
        ttk.Radiobutton(
            madre, text="Mantener en segundo plano", variable=self._vars["minimizar_al_cerrar"],
            value=True, command=self._guardar_sistema,
        ).pack(anchor="w", padx=16)
        ttk.Radiobutton(
            madre, text="Cerrar definitivamente", variable=self._vars["minimizar_al_cerrar"],
            value=False, command=self._guardar_sistema,
        ).pack(anchor="w", padx=16)
        ttk.Button(madre, text="Olvidar clave", command=self._olvidar_clave).pack(
            anchor="w", padx=12, pady=(16, 4)
        )
        ttk.Button(madre, text="Cerrar Atenea definitivamente", command=self._salir_app).pack(
            anchor="w", padx=12, pady=4
        )

    def _guardar_sistema(self) -> None:
        datos = {
            "iniciar_con_windows": bool(self._vars["iniciar_con_windows"].get()),
            "minimizar_al_cerrar": bool(self._vars["minimizar_al_cerrar"].get()),
            "confirmar": True,
        }
        self._guardar("sistema", datos)

    def _olvidar_clave(self) -> None:
        try:
            from core.config_panel import borrar_token_local

            borrar_token_local()
            self._avisar("Clave olvidada. Reinicia Atenea para volver a introducirla.")
        except Exception as exc:
            self._avisar(f"No pude olvidar la clave: {exc}")

    def _guardar(self, seccion: str, datos: dict[str, Any]) -> None:
        def tarea() -> None:
            try:
                self.api.guardar_configuracion(seccion, datos)
                self._publicar(self._avisar, f"{seccion}: guardado")
                self._publicar(self.recargar)
            except Exception as exc:
                self._publicar(self._avisar, f"No pude guardar {seccion}: {exc}")

        self._en_hilo(tarea, f"atenea-config-{seccion}")

    # --------------------------------------------------------------- Recarga
    def recargar(self) -> None:
        def tarea() -> None:
            try:
                configuracion = self.api.configuracion()
            except Exception:
                configuracion = {}
            dispositivos: dict[str, Any] = {}
            try:
                dispositivos = self.api.audio_dispositivos()
            except Exception:
                pass
            voces: list[str] = []
            try:
                voces = self.api.voces()
            except Exception:
                pass
            playlists: list[dict[str, Any]] = []
            try:
                valores = self.api.spotify_playlists().get("playlists")
                playlists = [p for p in valores if isinstance(p, dict)] if isinstance(valores, list) else []
            except Exception:
                pass
            self._publicar(self._aplicar_config, configuracion, dispositivos, voces)
            self._publicar(self._aplicar_playlists, playlists)

        self._en_hilo(tarea, "atenea-config-recargar")

    def _aplicar_config(
        self,
        configuracion: dict[str, Any],
        dispositivos: dict[str, Any] | None = None,
        voces: list[str] | None = None,
    ) -> None:
        self._config = configuracion or {}
        voz = dict(self._config.get("voz") or {})
        if "voz" in voz and isinstance(voz["voz"], dict):
            voz = voz["voz"]
        sistema = dict(self._config.get("sistema") or {})
        cerebro = dict(self._config.get("cerebro") or {})
        self._asignar("multimedia_sin_confirmacion", bool(self._config.get("multimedia_sin_confirmacion")))
        for clave, valor in voz.items():
            self._asignar(clave, valor)
        self._asignar("iniciar_con_windows", bool(sistema.get("iniciar_con_windows")))
        self._asignar("minimizar_al_cerrar", bool(sistema.get("minimizar_al_cerrar", True)))
        for clave, valor in cerebro.items():
            if clave in self._cerebro_vars:
                try:
                    self._cerebro_vars[clave].set(valor)
                except Exception:
                    pass

        bloqueadas = self._config.get("lista_negra") or self._config.get("apps_bloqueadas") or {}
        self.lista_apps.delete(0, "end")
        if isinstance(bloqueadas, dict):
            for app in bloqueadas:
                self.lista_apps.insert("end", str(app))
        propuestas = self._config.get("propuestas") or []
        self.lista_propuestas.delete(0, "end")
        if isinstance(propuestas, list):
            for propuesta in propuestas:
                self.lista_propuestas.insert("end", str(propuesta.get("app") or propuesta))

        spotify = dict(self._config.get("spotify") or {})
        conectado = bool(spotify.get("conectado") or spotify.get("autorizado"))
        self.etiqueta_spotify.configure(
            text="🟢 Conectado" if conectado else "🔴 Desconectado"
        )

        if voces:
            control = self._vars.get("tts_voz")
            control["values"] = voces
            actual = str(voz.get("tts_voz") or "")
            if actual and actual in voces:
                control.set(actual)
        elif voz.get("tts_voz"):
            self._vars["tts_voz"].set(str(voz["tts_voz"]))

        if dispositivos:
            entradas = dispositivos.get("entradas") or dispositivos.get("input") or []
            salidas = dispositivos.get("salidas") or dispositivos.get("output") or []
            for clave, valores in (("dispositivo_entrada", entradas), ("dispositivo_salida", salidas)):
                control = self._vars.get(clave)
                nombres: list[str] = []
                for dispositivo in valores:
                    if isinstance(dispositivo, dict):
                        nombres.append(str(dispositivo.get("nombre") or dispositivo.get("name") or ""))
                    else:
                        nombres.append(str(dispositivo))
                nombres = [n for n in nombres if n]
                if nombres:
                    control["values"] = nombres
                    actual = str(voz.get(clave) or "")
                    control.set(actual if actual in nombres else nombres[0])

    def _aplicar_playlists(self, playlists: list[dict[str, Any]]) -> None:
        self.lista_playlists.delete(0, "end")
        for playlist in playlists:
            nombre = str(playlist.get("nombre") or playlist.get("name") or "")
            if nombre:
                self.lista_playlists.insert("end", nombre)

    def _asignar(self, clave: str, valor: Any) -> None:
        variable = self._vars.get(clave)
        if variable is None:
            return
        try:
            variable.set(valor)
        except Exception:
            pass


def tk_listbox(madre, height: int = 6):
    from tkinter import Listbox

    lista = Listbox(madre, height=height, bg=FONDO_TARJETA, fg=TEXTO, relief="flat")
    lista.pack(fill="x", expand=True, padx=12, pady=2)
    return lista


def tk_canvas(madre):
    from tkinter import Canvas

    lienzo = Canvas(madre, bg=FONDO, highlightthickness=0)
    lienzo.pack(fill="both", expand=True, padx=10, pady=4)
    return lienzo
