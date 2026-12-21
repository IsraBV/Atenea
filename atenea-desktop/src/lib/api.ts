import { invoke } from "@tauri-apps/api/core";
import type {
  ArchivoInfo,
  BootLoadState,
  ChatMessage,
  ChatPermissions,
  ChatResponse,
  ChatSummary,
  ConfigSnapshot,
  CrashNotice,
  DeskLinkState,
  LocalNote,
  ModelState,
  ObsState,
  OrbState,
  OverlayStatus,
  ProgressEvent,
  ProjectItem,
  ReminderItem,
  StreamChatState,
  Visor3DSolicitud,
} from "./types";

interface BackendConfig {
  apiUrl: string;
  token: string;
}

let cachedConfig: BackendConfig = {
  apiUrl: "http://127.0.0.1:8765",
  token: "",
};

let initPromise: Promise<BackendConfig> | null = null;

export async function initApiConfig(): Promise<BackendConfig> {
  if (initPromise) return initPromise;
  initPromise = (async () => {
    try {
      const cfg = await invoke<BackendConfig>("get_backend_config");
      if (cfg?.apiUrl) cachedConfig.apiUrl = cfg.apiUrl.replace(/\/+$/, "");
      if (cfg?.token) cachedConfig.token = cfg.token;
    } catch {
      // Running in plain Vite browser preview fallback
      const envUrl = import.meta.env.VITE_ATENEA_API_URL;
      const envTok = import.meta.env.VITE_ATENEA_TOKEN;
      if (envUrl) cachedConfig.apiUrl = String(envUrl).replace(/\/+$/, "");
      if (envTok) cachedConfig.token = String(envTok);
    }
    return cachedConfig;
  })();
  return initPromise;
}

export function getApiBaseUrl(): string {
  return cachedConfig.apiUrl;
}

export function getApiToken(): string {
  return cachedConfig.token;
}

async function req<T = Record<string, unknown>>(
  path: string,
  options: {
    method?: string;
    body?: unknown;
    formData?: FormData;
    timeoutMs?: number;
    rawResponse?: boolean;
  } = {}
): Promise<T> {
  await initApiConfig();
  const controller = new AbortController();
  const timeout = setTimeout(
    () => controller.abort(),
    options.timeoutMs ?? 25000
  );

  const headers: Record<string, string> = {};
  if (cachedConfig.token) {
    headers["X-Atenea-Token"] = cachedConfig.token;
  }
  let body: BodyInit | undefined;
  if (options.formData) {
    body = options.formData;
  } else if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }

  try {
    const res = await fetch(`${cachedConfig.apiUrl}${path}`, {
      method: options.method || "GET",
      headers,
      body,
      signal: controller.signal,
    });
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const err = await res.json();
        detail = err?.detail || err?.mensaje || err?.error || detail;
      } catch {
        // ignore non-json error body
      }
      throw new Error(String(detail));
    }
    if (options.rawResponse) {
      return res as unknown as T;
    }
    return (await res.json()) as T;
  } finally {
    clearTimeout(timeout);
  }
}

export const api = {
  // Boot, orb, model, crash recovery
  estadoCarga: () => req<BootLoadState>("/app/estado_carga", { timeoutMs: 4000 }),
  cierreEstado: () => req<CrashNotice>("/cierre/estado", { timeoutMs: 4000 }),
  cierreDescartar: () => req("/cierre/descartar", { method: "POST" }),
  orbeEstado: () => req<OrbState>("/orbe/estado", { timeoutMs: 3000 }),
  setOrbeEstado: (emocion: string, duracion = 60) =>
    req<OrbState>("/orbe/estado", {
      method: "POST",
      body: { emocion, duracion },
    }),
  modeloEstado: () => req<ModelState>("/estado/modelo", { timeoutMs: 3000 }),
  salirServidor: () => req("/servidor/salir", { method: "POST", timeoutMs: 4000 }),
  abrirCarpeta: (ruta: string, seleccionar = false) =>
    req("/app/abrir-carpeta", {
      method: "POST",
      body: { ruta, seleccionar },
    }),

  // Chats & Projects
  listarChats: (proyectoId?: string) =>
    req<{ chats: ChatSummary[] }>(
      proyectoId ? `/chats?proyecto_id=${encodeURIComponent(proyectoId)}` : "/chats"
    ),
  crearChat: (titulo = "Nuevo chat", proyecto_id?: string) =>
    req<{ chat: ChatSummary }>("/chats", {
      method: "POST",
      body: proyecto_id ? { titulo, proyecto_id } : { titulo },
    }),
  obtenerChat: (chatId: string) =>
    req<{
      chat: ChatSummary;
      proyecto?: ProjectItem | null;
      mensajes: ChatMessage[];
      permisos?: ChatPermissions;
    }>(`/chats/${encodeURIComponent(chatId)}`),
  marcarChatActivo: (chatId: string) =>
    req("/chats/activo", { method: "POST", body: { chat_id: chatId } }),
  eliminarChat: (chatId: string) =>
    req(`/chats/${encodeURIComponent(chatId)}`, { method: "DELETE" }),
  eliminarTodosChats: (filtro: "mios" | "seguidores" | "todos" = "mios") =>
    req<{ ok?: boolean; eliminados?: number; filtro?: string }>(
      `/chats?filtro=${encodeURIComponent(filtro)}`,
      { method: "DELETE" }
    ),
  eliminarMensaje: (chatId: string, mensajeId: string) =>
    req(
      `/chats/${encodeURIComponent(chatId)}/mensajes/${encodeURIComponent(mensajeId)}`,
      { method: "DELETE" }
    ),
  retrocederChat: (chatId: string, mensajeId: string) =>
    req(`/chats/${encodeURIComponent(chatId)}/retroceder`, {
      method: "POST",
      body: {
        mensaje_id: mensajeId,
        incluir_mismo: true,
        revertir_archivos: false,
      },
    }),
  obtenerPermisosChat: (chatId: string) =>
    req<{ permisos: ChatPermissions }>(
      `/chats/${encodeURIComponent(chatId)}/permisos`
    ),
  guardarPermisosChat: (chatId: string, permisos: ChatPermissions) =>
    req<{ permisos: ChatPermissions }>(
      `/chats/${encodeURIComponent(chatId)}/permisos`,
      { method: "POST", body: { permisos } }
    ),
  enviarChat: (payload: {
    texto: string;
    imagenes?: string[];
    archivos_info?: ArchivoInfo[];
    origen_voz?: boolean;
    progreso_id: string;
    chat_id?: string;
    proyecto_id?: string;
    texto_usuario?: string;
  }) =>
    req<ChatResponse>("/chat", {
      method: "POST",
      body: payload,
      timeoutMs: 1800000,
    }),
  progresoChat: (pid: string, desde = 0) =>
    req<{
      siguiente?: number;
      eventos?: ProgressEvent[];
      pasos?: ProgressEvent[];
    }>(`/chat/progreso/${encodeURIComponent(pid)}?desde=${desde}`, {
      timeoutMs: 4000,
    }),
  cancelarProgreso: () => req("/progreso/cancelar", { method: "POST" }),
  extraerArchivo: (file: File) => {
    const fd = new FormData();
    fd.append("archivo", file, file.name);
    return req<ArchivoInfo>("/chat/archivos/extraer", {
      method: "POST",
      formData: fd,
      timeoutMs: 60000,
    });
  },
  confirmarAccion: (id: string, progresoId?: string) =>
    req<ChatResponse>("/confirmar", {
      method: "POST",
      body: progresoId
        ? { id, respuesta: "si", progreso_id: progresoId }
        : { id, respuesta: "si" },
      timeoutMs: 1800000,
    }),
  aprobarAutoreparacion: (plan_id: string, chat_id?: string) =>
    req<ChatResponse>("/autoreparacion/aprobar", {
      method: "POST",
      body: { plan_id, permiso_explicito: true, chat_id },
      timeoutMs: 180000,
    }),
  rechazarAutoreparacion: (plan_id: string, motivo = "Rechazado por el usuario") =>
    req("/autoreparacion/rechazar", {
      method: "POST",
      body: { plan_id, motivo },
    }),

  listarProyectos: () => req<{ proyectos: ProjectItem[] }>("/proyectos"),
  crearProyecto: (nombre: string, carpeta: string) =>
    req<{ proyecto: ProjectItem }>("/proyectos", {
      method: "POST",
      body: { nombre, carpeta },
    }),
  elegirCarpetaProyecto: () =>
    req<{ carpeta?: string }>("/proyectos/elegir-carpeta", {
      method: "POST",
      timeoutMs: 120000,
    }),
  eliminarProyecto: (proyectoId: string) =>
    req(`/proyectos/${encodeURIComponent(proyectoId)}`, { method: "DELETE" }),

  // Voice, Audio & Overlays
  vozActividad: () => req("/voz/actividad", { method: "POST" }),
  vozDetener: () => req("/voz/detener", { method: "POST" }),
  vozTranscribir: (audio_b64: string, forzar = true) =>
    req<{ ok?: boolean; texto?: string; mensaje?: string }>("/voz/transcribir", {
      method: "POST",
      body: { audio_b64, formato: "wav", idioma: "es", forzar },
      timeoutMs: 90000,
    }),
  vozHablar: (texto: string, voz?: string, velocidad?: number) =>
    req("/voz/hablar", {
      method: "POST",
      body: { texto, reproducir: true, voz, velocidad },
      timeoutMs: 60000,
    }),
  vozVoces: () => req<{ voces?: string[] }>("/voz/voces"),
  audioDispositivos: () =>
    req<{
      entradas?: Array<{ nombre?: string; name?: string } | string>;
      salidas?: Array<{ nombre?: string; name?: string } | string>;
      input?: Array<{ nombre?: string; name?: string } | string>;
      output?: Array<{ nombre?: string; name?: string } | string>;
    }>("/audio/dispositivos"),
  probarAudio: () => req("/audio/probar", { method: "POST" }),
  overlayEstado: () => req<OverlayStatus>("/voz/overlay"),
  overlayAbrir: () => req<{ mensaje?: string }>("/voz/overlay/abrir", { method: "POST" }),
  overlayCerrar: () => req<{ mensaje?: string }>("/voz/overlay/cerrar", { method: "POST" }),
  overlayDesktopToggle: () =>
    req<{ mensaje?: string; activo?: boolean }>("/voz/overlay/desktop/toggle", {
      method: "POST",
    }),

  // OBS & Stream Chat
  obsEstado: () => req<ObsState>("/obs/estado"),
  obsDirecto: () => req<{ mensaje?: string }>("/obs/directo", { method: "POST", body: {} }),
  obsGrabar: () => req<{ mensaje?: string }>("/obs/grabar", { method: "POST", body: {} }),
  obsEscena: (escena: string) =>
    req<{ mensaje?: string }>("/obs/escena", {
      method: "POST",
      body: { escena },
    }),
  capturarPantalla: () =>
    req<{ mensaje?: string }>("/ejecutar", {
      method: "POST",
      body: { accion: "capturar_pantalla", parametros: { motor: "pantalla" } },
    }),
  obsChatMensajes: (limite = 40) =>
    req<StreamChatState>(`/obs/chat/mensajes?limite=${limite}`),
  obsChatConectar: (twitch: string, kick: string, tiktok: string) =>
    req<{ mensaje?: string }>("/obs/chat/conectar", {
      method: "POST",
      body: { twitch, kick, tiktok },
    }),

  // DeskLink & Ojos
  dispositivosEstado: () => req<DeskLinkState>("/dispositivos/estado"),
  dispositivosIniciar: () =>
    req<DeskLinkState>("/dispositivos/iniciar", { method: "POST", body: {} }),
  dispositivosDetener: () =>
    req<DeskLinkState>("/dispositivos/detener", { method: "POST", body: {} }),
  dispositivosNuevoPin: () =>
    req<DeskLinkState>("/dispositivos/pin", { method: "POST", body: {} }),
  dispositivosPermisos: (permisos: {
    permitir_control_remoto?: boolean;
    sync_portapapeles?: boolean;
  }) =>
    req<DeskLinkState>("/dispositivos/permisos", {
      method: "POST",
      body: permisos,
    }),
  dispositivosCompartir: (ruta: string) =>
    req<{ archivo?: { nombre?: string } }>("/dispositivos/compartir", {
      method: "POST",
      body: { ruta },
    }),
  dispositivosPortapapeles: (texto: string) =>
    req<{ enviados?: number }>("/dispositivos/portapapeles", {
      method: "POST",
      body: { texto },
    }),
  dispositivosLlamada: (accion: "contestar" | "colgar") =>
    req<{ mensaje?: string }>("/dispositivos/llamada", {
      method: "POST",
      body: { accion },
    }),
  ojosCableIniciar: () =>
    req("/voz/ojos/cable/iniciar", { method: "POST", body: { serial: "" } }),
  ojosCableDetener: () =>
    req("/voz/ojos/cable/detener", { method: "POST", body: {} }),
  ojosFrameBlobUrl: async (): Promise<string | null> => {
    try {
      const res = await req<Response>(`/voz/ojos/frame.jpg?t=${Date.now()}`, {
        rawResponse: true,
        timeoutMs: 3000,
      });
      const blob = await res.blob();
      if (!blob.size) return null;
      return URL.createObjectURL(blob);
    } catch {
      return null;
    }
  },

  // Reminders & Notes
  listarRecordatorios: () =>
    req<{ recordatorios?: ReminderItem[] }>("/recordatorios"),
  crearRecordatorio: (payload: {
    titulo: string;
    instruccion?: string;
    fecha_hora?: string;
    hora_diaria?: string;
    en_minutos?: number;
  }) => req("/recordatorios", { method: "POST", body: payload }),
  eliminarRecordatorio: (id: string) =>
    req(`/recordatorios/${encodeURIComponent(id)}`, { method: "DELETE" }),

  listarNotas: () => req<{ notas?: LocalNote[] }>("/notas"),
  guardarNota: (nota: { id?: string; titulo: string; contenido: string }) =>
    req<{ nota: LocalNote; notas: LocalNote[] }>("/notas", {
      method: "POST",
      body: nota,
    }),
  eliminarNota: (id: string) =>
    req<{ notas: LocalNote[] }>(`/notas/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),

  // Configuration & Integrations
  obtenerConfiguracion: () => req<ConfigSnapshot>("/configuracion"),
  guardarMultimedia: (sin_confirmacion: boolean) =>
    req("/configuracion/multimedia", {
      method: "POST",
      body: { sin_confirmacion, confirmar: true },
    }),
  configurarApps: (payload: {
    app: string;
    ejecutable?: string;
    quitar?: boolean;
  }) =>
    req("/configuracion/apps", {
      method: "POST",
      body: { ...payload, confirmar: true },
    }),
  descartarPropuestaApp: (app: string) =>
    req("/configuracion/apps/descartar-propuesta", {
      method: "POST",
      body: { app },
    }),
  guardarVoz: (valores: Record<string, unknown>) =>
    req("/configuracion/voz", {
      method: "POST",
      body: { ...valores, confirmar: true },
    }),
  guardarCerebro: (valores: Record<string, unknown>) =>
    req<{
      perfiles_cerebro?: Record<string, Record<string, unknown>>;
      perfil_nombre?: string;
      servidor_listo?: boolean;
      servidor_reiniciado?: boolean;
    }>("/configuracion/cerebro", {
      method: "POST",
      body: { ...valores, confirmar: true },
      timeoutMs: 60000,
    }),
  guardarSistema: (valores: {
    iniciar_con_windows?: boolean;
    minimizar_al_cerrar?: boolean;
  }) =>
    req("/configuracion/sistema", {
      method: "POST",
      body: { ...valores, confirmar: true },
    }),
  olvidarTokenLocal: () =>
    req("/configuracion/token/olvidar", {
      method: "POST",
      body: { confirmar: true },
    }),

  spotifyAutorizar: () => req("/spotify/autorizar", { method: "POST", body: {} }),
  spotifyDesvincular: () => req("/spotify/desvincular", { method: "POST", body: {} }),
  spotifyPlaylists: () =>
    req<{ playlists?: Array<{ nombre?: string; name?: string; uri?: string }> }>(
      "/spotify/playlists"
    ),
  spotifyReproducir: (payload: { uri?: string; nombre?: string }) =>
    req("/spotify/reproducir", { method: "POST", body: payload }),
  gmailAutorizar: () =>
    req<{ abierto?: boolean; url?: string }>("/gmail/autorizar", {
      method: "POST",
      body: {},
    }),
  gmailDesvincular: () => req("/gmail/desvincular", { method: "POST", body: {} }),

  // 3D Viewer IPC
  visor3dSolicitud: () =>
    req<{ solicitud?: Visor3DSolicitud | null }>("/visor3d/solicitud", {
      timeoutMs: 2500,
    }),
  visor3dConfirmar: (id: string, ruta: string, ok = true) =>
    req("/visor3d/confirmar", { method: "POST", body: { id, ruta, ok } }),
  visor3dModeloBlobUrl: async (ruta: string): Promise<string> => {
    const res = await req<Response>(
      `/visor3d/modelo?ruta=${encodeURIComponent(ruta)}`,
      { rawResponse: true, timeoutMs: 30000 }
    );
    const blob = await res.blob();
    return URL.createObjectURL(blob);
  },

  // Top Dock controls (Volume, Discord, OBS Stream Overlays, Vision Monitors)
  vozVolumen: () => req<{ volumen?: number }>("/voz/volumen"),
  setVozVolumen: (volumen: number) =>
    req<{ volumen?: number }>("/voz/volumen", {
      method: "POST",
      body: { volumen },
    }),
  discordEstado: () =>
    req<{
      conectado?: boolean;
      en_canal?: boolean;
      canal?: string;
      servidor?: string;
    }>("/discord/estado"),
  discordDesconectar: () =>
    req("/discord/desconectar", { method: "POST", body: {} }),
  obsStreamOverlayEstado: () =>
    req<{ esfera?: boolean; chat?: boolean; esfera_activa?: boolean; chat_activo?: boolean }>(
      "/obs/stream_overlay/estado"
    ),
  obsStreamOverlayToggle: (tipo: "esfera" | "chat") =>
    req("/obs/stream_overlay/toggle", { method: "POST", body: { tipo } }),
  visionMonitores: () =>
    req<{
      ok?: boolean;
      monitores?: Array<{
        indice?: number;
        nombre?: string;
        ancho?: number;
        alto?: number;
        principal?: boolean;
      }>;
      visibles?: number[];
      modo_stream?: boolean;
      comentario_auto?: boolean;
    }>("/vision/monitores"),
  visionToggleMonitor: (indice: number) =>
    req<{
      monitores?: Array<{ indice?: number; nombre?: string; ancho?: number; alto?: number; principal?: boolean }>;
      visibles?: number[];
      activo?: boolean;
    }>("/vision/monitores/toggle", { method: "POST", body: { indice } }),
  visionMonitoresTodos: (visibles: boolean) =>
    req<{
      monitores?: Array<{ indice?: number; nombre?: string; ancho?: number; alto?: number; principal?: boolean }>;
      visibles?: number[];
    }>("/vision/monitores/todos", { method: "POST", body: { visibles } }),
  visionComentarPantalla: () =>
    req<{ ok?: boolean; mensaje?: string }>("/vision/comentar-pantalla", {
      method: "POST",
      body: {},
    }),
  visionChatLg: () =>
    req<{ ok?: boolean; mensaje?: string }>("/vision/chat-lg", {
      method: "POST",
      body: {},
    }),
};
