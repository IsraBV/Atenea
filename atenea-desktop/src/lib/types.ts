export type SectionId =
  | "chat"
  | "obs"
  | "devices"
  | "reminders"
  | "routines"
  | "notes"
  | "config";

export interface OrbState {
  emocion: string;
  etiqueta?: string;
  color?: string;
  version?: number;
  duracion?: number;
  hablando?: boolean;
  escuchando?: boolean;
  fijado?: boolean;
  conectado?: boolean;
}

export interface ModelState {
  perfil?: string;
  perfil_nombre?: string;
  modo_juego?: boolean;
  servidor_listo?: boolean;
}

export interface BootLoadState {
  porcentaje: number;
  listo: boolean;
  mensaje: string;
}

export interface CrashNotice {
  hubo_cierre_inesperado: boolean;
  momento: string;
  fallos: string[];
}

export interface ChatPermissions {
  leer_archivos: boolean;
  editar_archivos: boolean;
  ejecutar_comandos: boolean;
  investigar_web: boolean;
}

export interface ChatSummary {
  id: string;
  titulo: string;
  proyecto_id?: string | null;
  actualizado?: string;
  creado?: string;
  es_seguidor?: boolean;
  origen?: string;
  meta?: Record<string, unknown>;
}

export interface ProjectItem {
  id: string;
  nombre: string;
  carpeta: string;
  chats?: ChatSummary[];
}

export interface PasoItem {
  texto?: string;
  estado?: string;
  detalle?: string;
  categoria?: string;
  recurso?: string;
  ms?: number;
  tipo?: string;
}

export interface ArchivoInfo {
  nombre: string;
  formato?: string;
  tamano?: number;
  paginas?: number;
  texto?: string;
  analisis_estatico?: string;
}

export interface ChatMessage {
  id?: string;
  rol?: string;
  role?: string;
  texto: string;
  creado?: string;
  meta?: {
    texto_usuario?: string;
    imagenes?: string[];
    archivos_info?: ArchivoInfo[];
    pasos?: PasoItem[];
    tps?: number;
    ruta_archivo?: string;
    archivo_3d?: string;
    archivo?: string;
    [key: string]: unknown;
  };
}

export interface ChatAttachment {
  id: string;
  tipo: "imagen" | "documento";
  nombre: string;
  dato?: string; // data URL for images
  texto?: string;
  info?: ArchivoInfo;
}

export interface ProgressEvent {
  tipo?: string;
  texto?: string;
  estado?: string;
  detalle?: string;
  categoria?: string;
  recurso?: string;
  ms?: number;
  audio_b64?: string;
}

export interface ChatResponse {
  chat_id?: string;
  respuesta?: string;
  mensaje?: string;
  historial_guardado?: boolean;
  decision?: string;
  id?: string;
  nivel?: number;
  audio_b64?: string;
  reparacion?: {
    plan_id: string;
    estado: string;
    archivos?: string[];
    resumen?: string;
  };
}

export interface ObsState {
  conectado?: boolean;
  escena_actual?: string;
  transmitiendo?: boolean;
  grabando?: boolean;
  escenas?: string[];
}

export interface OverlayStatus {
  proceso_activo?: boolean;
  activo?: boolean;
  visible?: boolean;
  avatar_escritorio?: boolean;
}

export interface StreamChatMessage {
  id?: number;
  usuario?: string;
  texto?: string;
  plataforma?: string;
  tipo?: string;
  color?: string;
  color_usuario?: string;
  timestamp?: number;
  hora?: string;
  meta?: {
    categoria?: string;
    item?: string;
    cantidad?: number;
    monedas?: number;
    valor?: string;
    [key: string]: unknown;
  };
}

export interface StreamChatState {
  mensajes?: StreamChatMessage[];
  alertas?: StreamChatMessage[];
  estados?: Record<string, string>;
  canales?: Record<string, string>;
}

export interface DeskLinkDevice {
  nombre: string;
  plataforma?: string;
  conectado?: boolean;
}

export interface DeskLinkNotification {
  hora?: string;
  titulo?: string;
  cuerpo?: string;
}

export interface DeskLinkFile {
  origen?: string;
  nombre: string;
  tamano_kb?: number;
}

export interface OjosState {
  activo?: boolean;
  fresco?: boolean;
  ancho?: number;
  alto?: number;
  fps?: number;
  dispositivo?: string;
  modo?: string;
}

export interface DeskLinkState {
  activo?: boolean;
  url?: string;
  pin?: string;
  url_qr?: string;
  permitir_control_remoto?: boolean;
  sync_portapapeles?: boolean;
  ojos?: OjosState;
  dispositivos?: DeskLinkDevice[];
  llamada_activa?: { titulo?: string; hora?: string } | null;
  notificaciones?: DeskLinkNotification[];
  recibidos?: DeskLinkFile[];
  compartidos?: DeskLinkFile[];
  carpeta_recibidos?: string;
}

export interface ReminderItem {
  id: string;
  titulo: string;
  instruccion?: string;
  proxima_ejecucion?: string;
  tipo?: string;
}

export interface LocalNote {
  id: string;
  titulo: string;
  contenido: string;
  actualizada?: string;
}

export interface RoutineItem {
  id: string;
  titulo: string;
  frase: string;
  descripcion: string;
  categoria: "stream" | "sistema" | "enfoque";
}

export const RUTINAS_PRESET: RoutineItem[] = [
  {
    id: "modo-juego",
    titulo: "Modo Juego / Game Mode",
    frase: "Activa el modo juego",
    descripcion: "Optimiza recursos del motor, baja animaciones y prepara Atenea para jugar.",
    categoria: "sistema",
  },
  {
    id: "modo-stream",
    titulo: "Modo Stream",
    frase: "Modo stream",
    descripcion: "Prepara OBS, chat multiplataforma y el overlay 3D para transmisión.",
    categoria: "stream",
  },
  {
    id: "iniciar-directo",
    titulo: "Iniciar Directo",
    frase: "Atenea, empezamos directo",
    descripcion: "Cambia a escena inicial y arranca tu flujo de stream en vivo.",
    categoria: "stream",
  },
  {
    id: "pausa-volvemos",
    titulo: "Pausa / Volvemos",
    frase: "Pausa de 5 minutos",
    descripcion: "Activa pausa temporal en OBS y programa aviso de regreso.",
    categoria: "stream",
  },
  {
    id: "cierre-directo",
    titulo: "Cierre de Directo",
    frase: "Terminamos directo",
    descripcion: "Pasa a escena final y cierra transmisión de forma ordenada.",
    categoria: "stream",
  },
  {
    id: "modo-normal",
    titulo: "Normal / Enfoque",
    frase: "Activa el modo normal",
    descripcion: "Restaura el perfil equilibrado de Qwen4 para trabajo diario.",
    categoria: "enfoque",
  },
  {
    id: "descanso-noche",
    titulo: "Descanso / Noche",
    frase: "Buenas noches Atenea",
    descripcion: "Cierre tranquilo de sesión y resumen del día.",
    categoria: "enfoque",
  },
  {
    id: "lectura-pantalla",
    titulo: "Lectura de Pantalla",
    frase: "Mira mi pantalla y dime qué ves",
    descripcion: "Captura pantalla actual y analiza el contenido visualmente.",
    categoria: "enfoque",
  },
  {
    id: "optimizar-recursos",
    titulo: "Optimizar Recursos",
    frase: "Limpia memoria y caché",
    descripcion: "Libera caché y verifica consumo de memoria local.",
    categoria: "sistema",
  },
  {
    id: "chat-seguidores",
    titulo: "Chat con Seguidores",
    frase: "Lee el chat de seguidores",
    descripcion: "Consulta los mensajes recientes de Twitch, Kick y TikTok.",
    categoria: "stream",
  },
];

export interface CerebroFieldDef {
  key: string;
  label: string;
  type: "float" | "int" | "bool" | "select";
  defaultValue: number | boolean | string;
  options?: string[];
  min?: number;
  max?: number;
  step?: number;
  requiresRestart: boolean;
  group: "generacion" | "razonamiento" | "motor";
  hint?: string;
}

export const CEREBRO_CAMPOS: CerebroFieldDef[] = [
  // Generación (en caliente — se aplican sin reiniciar llama-server)
  { key: "temperatura", label: "Temperatura", type: "float", defaultValue: 0.7, min: 0, max: 2, step: 0.05, requiresRestart: false, group: "generacion" },
  { key: "top_p", label: "Top P", type: "float", defaultValue: 0.8, min: 0, max: 1, step: 0.05, requiresRestart: false, group: "generacion" },
  { key: "top_k", label: "Top K", type: "int", defaultValue: 20, min: 0, max: 200, step: 1, requiresRestart: false, group: "generacion" },
  { key: "min_p", label: "Min P", type: "float", defaultValue: 0.0, min: 0, max: 1, step: 0.02, requiresRestart: false, group: "generacion" },
  { key: "typical_p", label: "Typical P", type: "float", defaultValue: 1.0, min: 0, max: 1, step: 0.05, requiresRestart: false, group: "generacion" },
  { key: "presence_penalty", label: "Presence Penalty", type: "float", defaultValue: 1.5, min: -2, max: 2, step: 0.1, requiresRestart: false, group: "generacion" },
  { key: "frequency_penalty", label: "Frequency Penalty", type: "float", defaultValue: 0.0, min: -2, max: 2, step: 0.1, requiresRestart: false, group: "generacion" },
  { key: "repeat_penalty", label: "Repeat Penalty", type: "float", defaultValue: 1.0, min: 0.5, max: 2, step: 0.05, requiresRestart: false, group: "generacion" },
  { key: "repeat_last_n", label: "Repeat Last N", type: "int", defaultValue: 64, min: -1, max: 2048, step: 8, requiresRestart: false, group: "generacion" },
  { key: "dynatemp_range", label: "Dynatemp Range", type: "float", defaultValue: 0.0, min: 0, max: 2, step: 0.05, requiresRestart: false, group: "generacion" },
  { key: "dry_multiplier", label: "DRY Multiplier", type: "float", defaultValue: 0.0, min: 0, max: 3, step: 0.1, requiresRestart: false, group: "generacion" },
  { key: "seed", label: "Seed (-1 aleatorio)", type: "int", defaultValue: -1, min: -1, max: 2147483647, step: 1, requiresRestart: false, group: "generacion" },
  { key: "max_tokens", label: "Máx. tokens (Chat)", type: "int", defaultValue: 3500, min: 64, max: 65536, step: 128, requiresRestart: false, group: "generacion" },
  { key: "max_tokens_voz", label: "Máx. tokens (Voz)", type: "int", defaultValue: 512, min: 64, max: 4096, step: 64, requiresRestart: false, group: "generacion" },
  { key: "max_historial", label: "Máx. turnos historial", type: "int", defaultValue: 12, min: 1, max: 100, step: 1, requiresRestart: false, group: "generacion" },
  { key: "timeout_segundos", label: "Timeout (s)", type: "float", defaultValue: 120.0, min: 10, max: 1800, step: 10, requiresRestart: false, group: "generacion" },

  // Razonamiento
  { key: "thinking_habilitado", label: "Razonamiento profundo (Thinking)", type: "bool", defaultValue: false, requiresRestart: true, group: "razonamiento" },
  { key: "thinking_en_voz", label: "Permitir Thinking en voz", type: "bool", defaultValue: false, requiresRestart: false, group: "razonamiento" },
  { key: "reasoning_budget", label: "Presupuesto de razonamiento", type: "int", defaultValue: 0, min: -1, max: 32768, step: 256, requiresRestart: true, group: "razonamiento" },

  // Motor llama-server (requieren reiniciar motor)
  { key: "ctx_size", label: "Contexto (ctx_size)", type: "int", defaultValue: 16384, min: 2048, max: 131072, step: 1024, requiresRestart: true, group: "motor" },
  { key: "ngl", label: "Capas en GPU (ngl)", type: "int", defaultValue: 99, min: 0, max: 200, step: 1, requiresRestart: true, group: "motor" },
  { key: "cpu_moe", label: "CPU MoE Offload", type: "bool", defaultValue: true, requiresRestart: true, group: "motor" },
  { key: "n_cpu_moe", label: "Capas MoE en CPU", type: "int", defaultValue: 0, min: 0, max: 128, step: 1, requiresRestart: true, group: "motor" },
  { key: "moe_cache_mib", label: "Caché MoE (MiB)", type: "int", defaultValue: 0, min: 0, max: 65536, step: 256, requiresRestart: true, group: "motor" },
  { key: "mmproj_offload", label: "Offload Visión (mmproj)", type: "bool", defaultValue: false, requiresRestart: true, group: "motor" },
  { key: "kv_offload", label: "KV Cache en GPU", type: "bool", defaultValue: true, requiresRestart: true, group: "motor" },
  { key: "fit_habilitado", label: "Auto-Fit VRAM", type: "bool", defaultValue: false, requiresRestart: true, group: "motor" },
  { key: "fit_target", label: "Fit Target (MiB)", type: "int", defaultValue: 4096, min: 512, max: 65536, step: 256, requiresRestart: true, group: "motor" },
  { key: "cache_type_k", label: "KV Cache K", type: "select", defaultValue: "q8_0", options: ["q4_0", "q8_0", "f16"], requiresRestart: true, group: "motor" },
  { key: "cache_type_v", label: "KV Cache V", type: "select", defaultValue: "q8_0", options: ["q4_0", "q8_0", "f16"], requiresRestart: true, group: "motor" },
  { key: "batch_size", label: "Batch Size", type: "int", defaultValue: 512, min: 32, max: 4096, step: 64, requiresRestart: true, group: "motor" },
  { key: "ubatch_size", label: "uBatch Size", type: "int", defaultValue: 128, min: 16, max: 2048, step: 32, requiresRestart: true, group: "motor" },
  { key: "flash_attn", label: "Flash Attention", type: "bool", defaultValue: true, requiresRestart: true, group: "motor" },
  { key: "threads", label: "Hilos CPU (threads)", type: "int", defaultValue: 8, min: 1, max: 64, step: 1, requiresRestart: true, group: "motor" },
  { key: "threads_batch", label: "Hilos Batch", type: "int", defaultValue: 16, min: 1, max: 64, step: 1, requiresRestart: true, group: "motor" },
  { key: "parallel", label: "Slots paralelos", type: "int", defaultValue: 1, min: 1, max: 8, step: 1, requiresRestart: true, group: "motor" },
  { key: "load_mode", label: "Modo de carga", type: "select", defaultValue: "auto", options: ["auto", "none", "mmap", "mlock", "mmap+mlock", "dio"], requiresRestart: true, group: "motor" },
];

export const PERFILES_CEREBRO_DEFAULT: Record<string, Record<string, unknown>> = {
  Normal: {
    perfil: "Normal",
    temperatura: 0.7,
    top_p: 0.8,
    top_k: 20,
    min_p: 0.0,
    presence_penalty: 1.5,
    thinking_habilitado: false,
    thinking_en_voz: false,
    reasoning_budget: 0,
    max_tokens: 3500,
    max_tokens_voz: 512,
    ctx_size: 16384,
    cpu_moe: true,
    ngl: 99,
    kv_offload: true,
    flash_attn: true,
    cache_type_k: "q8_0",
    cache_type_v: "q8_0",
  },
  "Modo Juego": {
    perfil: "Modo Juego",
    temperatura: 0.65,
    top_p: 0.8,
    top_k: 20,
    presence_penalty: 1.2,
    thinking_habilitado: false,
    thinking_en_voz: false,
    reasoning_budget: 0,
    max_tokens: 2048,
    max_tokens_voz: 420,
    ctx_size: 16384, // Alineado con desktop_app.py (8192 rompía capturas de pantalla)
    cpu_moe: true,
    ngl: 99,
    kv_offload: true,
    flash_attn: true,
    cache_type_k: "q4_0",
    cache_type_v: "q4_0",
  },
  "Razonamiento Máximo": {
    perfil: "Razonamiento Máximo",
    temperatura: 0.6,
    top_p: 0.95,
    top_k: 20,
    presence_penalty: 0.0,
    thinking_habilitado: true,
    thinking_en_voz: false,
    reasoning_budget: 8192,
    max_tokens: 6000,
    max_tokens_voz: 512,
    ctx_size: 24576,
    cpu_moe: true,
    ngl: 99,
    kv_offload: true,
    flash_attn: true,
    cache_type_k: "q8_0",
    cache_type_v: "q8_0",
  },
};

export interface ConfigSnapshot {
  apps?: Record<string, string>;
  lista_negra?: Record<string, string>;
  apps_bloqueadas?: Record<string, string>;
  propuestas?:
    | Array<Record<string, unknown> | string>
    | Record<string, unknown>;
  multimedia_sin_confirmacion?: boolean;
  spotify?: {
    habilitado?: boolean;
    conectado?: boolean;
    autorizado?: boolean;
    client_id_configurado?: boolean;
    usuario?: string;
    error?: string;
  };
  gmail?: {
    autorizado?: boolean;
    configurado?: boolean;
    correo?: string;
    error?: string;
  };
  voz?: {
    voz?: Record<string, unknown>;
    disponible?: Record<string, unknown>;
    [key: string]: unknown;
  };
  sistema?: {
    iniciar_con_windows?: boolean;
    minimizar_al_cerrar?: boolean;
    [key: string]: unknown;
  };
  cerebro?: Record<string, unknown>;
  perfiles_cerebro?: Record<string, Record<string, unknown>>;
}

export interface Visor3DSolicitud {
  id: string;
  ruta: string;
  t?: number;
}

export interface ToastMessage {
  id: number;
  text: string;
  level: "info" | "ok" | "warn" | "error";
}
