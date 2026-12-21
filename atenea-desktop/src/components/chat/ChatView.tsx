import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  CheckSquare,
  ChevronDown,
  ChevronRight,
  Copy,
  FileText,
  Folder,
  FolderOpen,
  FolderPlus,
  Image as ImageIcon,
  Mic,
  MicOff,
  PanelLeftClose,
  PanelLeftOpen,
  Paperclip,
  Pencil,
  Plus,
  RotateCw,
  Search,
  Send,
  Square,
  Trash2,
  X,
  Zap,
  Globe,
  Terminal,
  FileEdit,
  Eye,
} from "lucide-react";
import { api } from "../../lib/api";
import { playSoftChime, ttsAudioQueue, WavMicRecorder } from "../../lib/audio";
import { requestAppPermission } from "../../lib/permissions";
import type {
  ArchivoInfo,
  ChatAttachment,
  ChatMessage,
  ChatPermissions,
  ChatResponse,
  ChatSummary,
  OrbState,
  PasoItem,
  ProjectItem,
} from "../../lib/types";
import { AteneaOrb } from "../ui/AteneaOrb";
import { spawnClickSpark } from "../ui/ClickSpark";
import { ConfirmModal } from "../ui/Modals";
import { SpotlightCard } from "../ui/SpotlightCard";
import { MarkdownBlock } from "./MarkdownBlock";
import { ReasoningAccordion } from "./ReasoningAccordion";

const DEFAULT_PERMS: ChatPermissions = {
  leer_archivos: true,
  editar_archivos: false,
  ejecutar_comandos: false,
  investigar_web: true,
};

const TEXT_EXTS = new Set([
  "txt",
  "md",
  "py",
  "js",
  "ts",
  "tsx",
  "jsx",
  "json",
  "toml",
  "yaml",
  "yml",
  "html",
  "css",
  "rs",
  "sql",
  "csv",
  "log",
  "xml",
  "ini",
  "cfg",
  "sh",
  "ps1",
]);

function relativeTime(iso?: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 16);
  const diffSec = Math.floor((Date.now() - d.getTime()) / 1000);
  if (diffSec < 60) return "ahora";
  if (diffSec < 3600) return `hace ${Math.floor(diffSec / 60)}m`;
  if (diffSec < 86400) return `hace ${Math.floor(diffSec / 3600)}h`;
  return d.toLocaleDateString("es-MX", { day: "2-digit", month: "short" });
}

const FOLLOWER_PREFIXES = new Set(["twitch", "kick", "tiktok", "panel", "youtube", "seguidor"]);

function isFollowerChat(c: ChatSummary): boolean {
  if (c.es_seguidor) return true;
  const orig = String(c.origen || c.meta?.origen || "").toLowerCase();
  if (
    orig.includes("seguidor") ||
    orig.includes("stream") ||
    orig.includes("twitch") ||
    orig.includes("kick") ||
    orig.includes("tiktok")
  ) {
    return true;
  }
  const title = (c.titulo || "").trim().toLowerCase();
  if (title.includes("·")) {
    const prefix = title.split("·", 1)[0].trim();
    if (FOLLOWER_PREFIXES.has(prefix)) return true;
  }
  if (title.includes(" - ")) {
    const prefix = title.split(" - ", 1)[0].trim();
    if (FOLLOWER_PREFIXES.has(prefix)) return true;
  }
  return (
    title.startsWith("tiktok") ||
    title.startsWith("twitch") ||
    title.startsWith("kick") ||
    title.startsWith("seguidor") ||
    title.startsWith("chat seguidor")
  );
}

function compressImageFile(file: File | Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error("No se pudo leer la imagen"));
    reader.onload = () => {
      const src = String(reader.result || "");
      const img = new Image();
      img.onerror = () => resolve(src);
      img.onload = () => {
        const maxSide = 1800;
        let w = img.width;
        let h = img.height;
        if (w > maxSide || h > maxSide) {
          const ratio = Math.min(maxSide / w, maxSide / h);
          w = Math.round(w * ratio);
          h = Math.round(h * ratio);
        }
        const canvas = document.createElement("canvas");
        canvas.width = w;
        canvas.height = h;
        const ctx = canvas.getContext("2d");
        if (!ctx) return resolve(src);
        ctx.drawImage(img, 0, 0, w, h);
        for (const q of [0.88, 0.76, 0.62, 0.5]) {
          const out = canvas.toDataURL("image/jpeg", q);
          if (out.length < 5_500_000 || q === 0.5) return resolve(out);
        }
        resolve(src);
      };
      img.src = src;
    };
    reader.readAsDataURL(file);
  });
}

function detect3DModelPath(msg: ChatMessage): string | null {
  const meta = msg.meta || {};
  const direct = String(
    meta.ruta_archivo || meta.archivo_3d || meta.archivo || ""
  ).trim();
  if (direct && /\.(glb|gltf)$/i.test(direct)) return direct;
  const match = (msg.texto || "").match(
    /([A-Za-z]:\\[^\s"'`<>]+\.(?:glb|gltf)|\/[^\s"'`<>]+\.(?:glb|gltf))/i
  );
  if (match) return match[1];
  return null;
}

export interface ChatViewHandle {
  toggleMic: () => void;
  onPttPress: () => void;
  onPttRelease: () => void;
  sendPrompt: (text: string, opts?: { origenVoz?: boolean }) => void;
  exitMultiSelect: () => void;
  focusInput: () => void;
}

interface ChatViewProps {
  orbState: OrbState;
  gameMode: boolean;
  immersiveMode?: boolean;
  chatAudioEnabled: boolean;
  pttMode?: "hold" | "toggle";
  pendingPrompt?: string | null;
  onPendingPromptConsumed?: () => void;
  onToast: (text: string, level?: "info" | "ok" | "warn" | "error") => void;
  onGeneratingChange?: (generating: boolean) => void;
  onListeningChange?: (listening: boolean, rms: number) => void;
  onOpenVisor3D: (ruta: string) => void;
  viewRef?: React.MutableRefObject<ChatViewHandle | null>;
}

export const ChatView: React.FC<ChatViewProps> = ({
  orbState,
  gameMode,
  immersiveMode = false,
  chatAudioEnabled,
  pttMode = "hold",
  pendingPrompt,
  onPendingPromptConsumed,
  onToast,
  onGeneratingChange,
  onListeningChange,
  onOpenVisor3D,
  viewRef,
}) => {
  const [subpanelOpen, setSubpanelOpen] = useState(true);
  const [subTab, setSubTab] = useState<"chats" | "proyectos">("chats");
  const [ownerFilter, setOwnerFilter] = useState<"mios" | "seguidores" | "todos">("mios");
  const [search, setSearch] = useState("");
  const [multiSelect, setMultiSelect] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());

  const [chats, setChats] = useState<ChatSummary[]>([]);
  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [expandedProjects, setExpandedProjects] = useState<Set<string>>(new Set());

  const [activeChatId, setActiveChatId] = useState<string | null>(null);
  const [activeProjectId, setActiveProjectId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [perms, setPerms] = useState<ChatPermissions>(DEFAULT_PERMS);

  const [input, setInput] = useState("");
  const [attachments, setAttachments] = useState<ChatAttachment[]>([]);
  const [rewindMsgId, setRewindMsgId] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [liveSteps, setLiveSteps] = useState<PasoItem[]>([]);
  const [isDragging, setIsDragging] = useState(false);

  // Mic recording
  const [recording, setRecording] = useState(false);
  const [micRms, setMicRms] = useState(0);
  const recorderRef = useRef<WavMicRecorder | null>(null);
  const recordingRef = useRef(false);
  const micStartingRef = useRef(false);
  const pttPressedRef = useRef(false);
  const stopAfterStartRef = useRef(false);
  const pttModeRef = useRef<"hold" | "toggle">(pttMode);
  recordingRef.current = recording;
  pttModeRef.current = pttMode;

  // Modals
  const [lightboxSrc, setLightboxSrc] = useState<string | null>(null);
  const [newProjectOpen, setNewProjectOpen] = useState(false);
  const [projName, setProjName] = useState("");
  const [projFolder, setProjFolder] = useState("");
  const [confirmState, setConfirmState] = useState<{
    open: boolean;
    title: string;
    body: string;
    confirmLabel?: string;
    danger?: boolean;
    onConfirm: () => void;
    onCancel?: () => void;
  } | null>(null);

  // Refs for scrolling, polling & input
  const scrollRef = useRef<HTMLDivElement>(null);
  const stickBottomRef = useRef(true);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const imgInputRef = useRef<HTMLInputElement>(null);
  const docInputRef = useRef<HTMLInputElement>(null);
  const pollStopRef = useRef(false);
  const sendingRef = useRef(false);
  sendingRef.current = sending;

  const scrollToBottom = useCallback((smooth = false) => {
    const el = scrollRef.current;
    if (!el) return;
    el.scrollTo({
      top: el.scrollHeight,
      behavior: smooth ? "smooth" : "auto",
    });
  }, []);

  const loadSidebar = useCallback(async () => {
    try {
      const [cRes, pRes] = await Promise.all([
        api.listarChats(),
        api.listarProyectos(),
      ]);
      setChats(cRes.chats || []);
      setProjects(pRes.proyectos || []);
    } catch {
      // backend may still be starting
    }
  }, []);

  const openChat = useCallback(
    async (chatId: string) => {
      try {
        const data = await api.obtenerChat(chatId);
        setActiveChatId(chatId);
        setActiveProjectId(data.proyecto?.id || data.chat?.proyecto_id || null);
        setMessages(data.mensajes || []);
        setPerms(data.permisos ? { ...DEFAULT_PERMS, ...data.permisos } : DEFAULT_PERMS);
        setRewindMsgId(null);
        stickBottomRef.current = true;
        api.marcarChatActivo(chatId).catch(() => {});
        requestAnimationFrame(() => scrollToBottom(false));
      } catch (err) {
        onToast(`No se pudo abrir el chat: ${(err as Error).message}`, "error");
      }
    },
    [onToast, scrollToBottom]
  );

  // Initial load
  useEffect(() => {
    loadSidebar();
  }, [loadSidebar]);

  // Background sync timer (1800ms when idle)
  useEffect(() => {
    const timer = setInterval(async () => {
      if (sendingRef.current) return;
      try {
        const cRes = await api.listarChats();
        setChats(cRes.chats || []);
        if (activeChatId) {
          const data = await api.obtenerChat(activeChatId);
          setMessages((prev) => {
            const incoming = data.mensajes || [];
            if (
              prev.length === incoming.length &&
              prev[prev.length - 1]?.texto === incoming[incoming.length - 1]?.texto
            ) {
              return prev;
            }
            if (stickBottomRef.current) {
              requestAnimationFrame(() => scrollToBottom(false));
            }
            return incoming;
          });
        }
      } catch {
        // silent poll failure
      }
    }, 1800);
    return () => clearInterval(timer);
  }, [activeChatId, scrollToBottom]);

  // Auto-resize textarea
  useEffect(() => {
    const ta = textareaRef.current;
    if (!ta) return;
    ta.style.height = "auto";
    ta.style.height = `${Math.min(240, Math.max(40, ta.scrollHeight))}px`;
  }, [input]);

  const handleNewChat = async (projectId?: string) => {
    try {
      const res = await api.crearChat("Nuevo chat", projectId);
      const id = res.chat?.id;
      await loadSidebar();
      if (id) {
        await openChat(id);
      } else {
        setActiveChatId(null);
        setActiveProjectId(projectId || null);
        setMessages([]);
      }
      textareaRef.current?.focus();
    } catch (err) {
      onToast(`Error creando chat: ${(err as Error).message}`, "error");
    }
  };

  const togglePermission = async (key: keyof ChatPermissions) => {
    if (!activeChatId) return;
    const prev = { ...perms };
    const next = { ...perms, [key]: !perms[key] };
    setPerms(next);
    try {
      const res = await api.guardarPermisosChat(activeChatId, next);
      if (res.permisos) setPerms({ ...DEFAULT_PERMS, ...res.permisos });
      onToast("Permiso del chat guardado", "ok");
    } catch (err) {
      setPerms(prev);
      onToast(`No se pudo guardar el permiso: ${(err as Error).message}`, "error");
    }
  };

  const startProgressPolling = (pid: string) => {
    pollStopRef.current = false;
    let cursor = 0;

    const tick = async () => {
      if (pollStopRef.current) return;
      try {
        const res = await api.progresoChat(pid, cursor);
        if (typeof res.siguiente === "number") cursor = res.siguiente;
        const events = res.eventos || res.pasos || [];
        if (events.length) {
          const visible: PasoItem[] = [];
          for (const ev of events) {
            if (ev.tipo === "audio" && ev.audio_b64) {
              if (chatAudioEnabled) ttsAudioQueue.enqueue(ev.audio_b64);
              continue;
            }
            if (ev.texto || ev.detalle || ev.recurso) {
              visible.push(ev);
            }
          }
          if (visible.length) {
            setLiveSteps((prev) => [...prev, ...visible]);
          }
        }
      } catch {
        // ignore transient poll error
      }
      if (!pollStopRef.current) {
        setTimeout(tick, 220);
      }
    };
    setTimeout(tick, 220);
  };

  const handleResponseSideEffects = async (
    res: ChatResponse,
    targetChatId: string | null
  ) => {
    const cid = res.chat_id || targetChatId;
    if (res.audio_b64 && chatAudioEnabled) {
      ttsAudioQueue.enqueue(res.audio_b64);
    }

    // Modo Seguro self-repair confirmation
    if (res.reparacion && res.reparacion.estado === "pendiente_permiso") {
      const planId = res.reparacion.plan_id;
      const files = (res.reparacion.archivos || []).join("\n• ");
      setConfirmState({
        open: true,
        title: "Plan de Modo Seguro",
        body: `${
          res.reparacion.resumen || "Atenea propone aplicar cambios de autorreparación."
        }${files ? `\n\nArchivos:\n• ${files}` : ""}`,
        confirmLabel: "Aprobar y aplicar",
        onConfirm: async () => {
          setConfirmState(null);
          try {
            const ap = await api.aprobarAutoreparacion(planId, cid || undefined);
            if (ap.audio_b64 && chatAudioEnabled) ttsAudioQueue.enqueue(ap.audio_b64);
            onToast("Plan de Modo Seguro aplicado", "ok");
            if (cid) await openChat(cid);
          } catch (err) {
            onToast(`Error aplicando plan: ${(err as Error).message}`, "error");
          }
        },
        onCancel: async () => {
          setConfirmState(null);
          await api.rechazarAutoreparacion(planId).catch(() => {});
          onToast("Plan rechazado", "info");
        },
      });
    } else if (res.decision === "pendiente_confirmacion" && res.id) {
      const reqId = res.id;
      setConfirmState({
        open: true,
        title: `Confirmación requerida (N${res.nivel ?? 2})`,
        body: res.mensaje || "¿Confirmas ejecutar esta acción?",
        confirmLabel: "Sí, ejecutar",
        onConfirm: async () => {
          setConfirmState(null);
          const pid = `cnf_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
          setSending(true);
          onGeneratingChange?.(true);
          setLiveSteps([]);
          startProgressPolling(pid);
          try {
            const confRes = await api.confirmarAccion(reqId, pid);
            if (confRes.audio_b64 && chatAudioEnabled) {
              ttsAudioQueue.enqueue(confRes.audio_b64);
            }
            if (cid) await openChat(cid);
            await loadSidebar();
          } catch (err) {
            onToast(`Error al confirmar: ${(err as Error).message}`, "error");
          } finally {
            pollStopRef.current = true;
            setSending(false);
            onGeneratingChange?.(false);
          }
        },
        onCancel: () => setConfirmState(null),
      });
    }

    if (cid) {
      await openChat(cid);
    }
    await loadSidebar();
  };

  const sendPrompt = useCallback(
    async (explicitText?: string, opts?: { origenVoz?: boolean }) => {
      const userText = (explicitText !== undefined ? explicitText : input).trim();
      if (!userText && attachments.length === 0) return;
      if (sendingRef.current) return;

      // Rewind if user was editing a previous message
      if (rewindMsgId && activeChatId) {
        try {
          await api.retrocederChat(activeChatId, rewindMsgId);
        } catch (err) {
          onToast(`No se pudo retroceder el mensaje: ${(err as Error).message}`, "warn");
        }
        setRewindMsgId(null);
      }

      const imgs = attachments
        .filter((a) => a.tipo === "imagen" && a.dato)
        .map((a) => a.dato as string);
      const docs = attachments.filter((a) => a.tipo === "documento");
      const archivosInfo: ArchivoInfo[] = docs.map((d) => ({
        nombre: d.nombre,
        formato: d.info?.formato,
        tamano: d.info?.tamano,
        paginas: d.info?.paginas,
        analisis_estatico: d.info?.analisis_estatico,
      }));

      let fullPrompt = userText;
      if (docs.length > 0) {
        const docBlocks = docs
          .map((d) => `\n\n--- Archivo adjunto: ${d.nombre} ---\n${(d.texto || "").slice(0, 120000)}`)
          .join("");
        fullPrompt = (userText || "Analiza los archivos adjuntos.") + docBlocks;
      }

      const optimisticMsg: ChatMessage = {
        rol: "user",
        texto: userText || (imgs.length ? "[Imagen adjunta]" : "[Documento adjunto]"),
        creado: new Date().toISOString(),
        meta: {
          texto_usuario: userText,
          imagenes: imgs,
          archivos_info: archivosInfo,
        },
      };

      setMessages((prev) => [...prev, optimisticMsg]);
      if (explicitText === undefined) setInput("");
      setAttachments([]);
      stickBottomRef.current = true;
      requestAnimationFrame(() => scrollToBottom(true));

      const pid = `p_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
      setSending(true);
      onGeneratingChange?.(true);
      setLiveSteps([]);
      startProgressPolling(pid);

      try {
        const res = await api.enviarChat({
          texto: fullPrompt,
          texto_usuario: userText,
          imagenes: imgs,
          archivos_info: archivosInfo,
          origen_voz: Boolean(opts?.origenVoz),
          progreso_id: pid,
          chat_id: activeChatId || undefined,
          proyecto_id: activeProjectId || undefined,
        });
        await handleResponseSideEffects(res, activeChatId);
      } catch (err) {
        onToast(`Error enviando mensaje: ${(err as Error).message}`, "error");
      } finally {
        pollStopRef.current = true;
        setSending(false);
        onGeneratingChange?.(false);
        setLiveSteps([]);
      }
    },
    [
      activeChatId,
      activeProjectId,
      attachments,
      chatAudioEnabled,
      input,
      onGeneratingChange,
      onToast,
      rewindMsgId,
      scrollToBottom,
    ]
  );

  // Consume external prompt (e.g. from Routines view)
  useEffect(() => {
    if (pendingPrompt) {
      const txt = pendingPrompt;
      onPendingPromptConsumed?.();
      sendPrompt(txt, { origenVoz: true });
    }
  }, [pendingPrompt, onPendingPromptConsumed, sendPrompt]);

  const stopGeneration = async () => {
    pollStopRef.current = true;
    ttsAudioQueue.clear();
    setSending(false);
    onGeneratingChange?.(false);
    setLiveSteps([]);
    await Promise.allSettled([api.cancelarProgreso(), api.vozDetener()]);
    onToast("Generación detenida", "info");
  };

  const stopMicAndTranscribe = useCallback(async () => {
    stopAfterStartRef.current = false;
    if (!recordingRef.current) return;
    recordingRef.current = false;
    setRecording(false);
    setMicRms(0);
    onListeningChange?.(false, 0);
    playSoftChime("stop");
    try {
      const wavB64 = (await recorderRef.current?.stop()) || "";
      recorderRef.current = null;
      if (!wavB64) {
        onToast("No se capturó audio del micrófono", "warn");
        return;
      }
      onToast("Transcribiendo audio…", "info");
      const res = await api.vozTranscribir(wavB64, true);
      if (res && res.ok === false) {
        onToast(res.mensaje || "No se pudo transcribir el audio", "error");
        return;
      }
      const text = (res?.texto || "").trim();
      if (text) {
        await sendPrompt(text, { origenVoz: true });
      } else {
        onToast("No se detectó voz clara", "warn");
      }
    } catch (err) {
      onToast(`Error transcribiendo: ${(err as Error).message}`, "error");
    }
  }, [onListeningChange, onToast, sendPrompt]);

  // Microphone start/stop + transcription (soporta clic toggle Y PTT mantener-y-soltar sin cuelgues)
  const startMic = useCallback(
    async (fromPtt = false) => {
      if (recordingRef.current || micStartingRef.current) return;
      micStartingRef.current = true;
      stopAfterStartRef.current = false;
      try {
        const allowed = await requestAppPermission("microphone");
        if (!allowed) {
          onToast("Permiso de micrófono denegado", "warn");
          return;
        }
        // Si el usuario ya soltó la tecla en modo mantener pulsado mientras pedía permiso, abortar sin colgar
        if (fromPtt && pttModeRef.current === "hold" && !pttPressedRef.current) {
          return;
        }

        api.vozActividad().catch(() => {});
        const rec = new WavMicRecorder();
        recorderRef.current = rec;
        await rec.start((rms) => {
          setMicRms(rms);
          onListeningChange?.(true, rms);
        });
        recordingRef.current = true;
        setRecording(true);
        onListeningChange?.(true, 0.05);
        playSoftChime("start");

        // Si soltó la tecla justo mientras se inicializaba el micrófono, detener y transcribir enseguida
        if (
          stopAfterStartRef.current ||
          (fromPtt && pttModeRef.current === "hold" && !pttPressedRef.current)
        ) {
          stopAfterStartRef.current = false;
          setTimeout(() => {
            if (recordingRef.current) stopMicAndTranscribe();
          }, 90);
        }
      } catch (err) {
        recorderRef.current = null;
        recordingRef.current = false;
        setRecording(false);
        onToast(`No se pudo abrir el micrófono: ${(err as Error).message}`, "error");
      } finally {
        micStartingRef.current = false;
      }
    },
    [onListeningChange, onToast, stopMicAndTranscribe]
  );

  const toggleMic = useCallback(async () => {
    if (recordingRef.current) {
      await stopMicAndTranscribe();
    } else {
      await startMic(false);
    }
  }, [startMic, stopMicAndTranscribe]);

  const onPttPress = useCallback(() => {
    pttPressedRef.current = true;
    if (pttModeRef.current === "toggle") {
      if (recordingRef.current) {
        stopMicAndTranscribe();
      } else {
        startMic(true);
      }
      return;
    }
    // Modo mantener pulsado ("hold"): empezar a escuchar mientras siga sostenida
    stopAfterStartRef.current = false;
    if (!recordingRef.current && !micStartingRef.current) {
      startMic(true);
    }
  }, [startMic, stopMicAndTranscribe]);

  const onPttRelease = useCallback(() => {
    pttPressedRef.current = false;
    if (pttModeRef.current !== "hold") return;
    if (recordingRef.current) {
      stopMicAndTranscribe();
    } else if (micStartingRef.current) {
      stopAfterStartRef.current = true;
    }
  }, [stopMicAndTranscribe]);

  // Expose handle to parent (global PTT shortcut, Esc, etc.)
  useEffect(() => {
    if (!viewRef) return;
    viewRef.current = {
      toggleMic: () => {
        toggleMic();
      },
      onPttPress: () => {
        onPttPress();
      },
      onPttRelease: () => {
        onPttRelease();
      },
      sendPrompt: (t, o) => {
        sendPrompt(t, o);
      },
      exitMultiSelect: () => {
        setMultiSelect(false);
        setSelectedIds(new Set());
      },
      focusInput: () => textareaRef.current?.focus(),
    };
  }, [onPttPress, onPttRelease, sendPrompt, toggleMic, viewRef]);

  // File & image attachment helpers
  const addImageFiles = async (files: FileList | File[]) => {
    const arr = Array.from(files);
    for (const f of arr) {
      if (!f.type.startsWith("image/") && !/\.(png|jpe?g|gif|bmp|webp)$/i.test(f.name)) {
        continue;
      }
      try {
        const dataUrl = await compressImageFile(f);
        setAttachments((prev) => [
          ...prev,
          {
            id: `${Date.now()}_${Math.random()}`,
            tipo: "imagen",
            nombre: f.name || "imagen.jpg",
            dato: dataUrl,
          },
        ]);
      } catch (err) {
        onToast(`No se pudo adjuntar imagen: ${(err as Error).message}`, "error");
      }
    }
  };

  const addDocumentFiles = async (files: FileList | File[]) => {
    const arr = Array.from(files);
    for (const f of arr) {
      if (f.type.startsWith("image/")) {
        await addImageFiles([f]);
        continue;
      }
      const ext = (f.name.split(".").pop() || "").toLowerCase();
      try {
        if (TEXT_EXTS.has(ext) && f.size < 10_000_000) {
          const text = await f.text();
          setAttachments((prev) => [
            ...prev,
            {
              id: `${Date.now()}_${Math.random()}`,
              tipo: "documento",
              nombre: f.name,
              texto: text.slice(0, 120000),
              info: { nombre: f.name, formato: ext, tamano: f.size },
            },
          ]);
        } else {
          onToast(`Extrayendo texto de ${f.name}…`, "info");
          const extracted = await api.extraerArchivo(f);
          setAttachments((prev) => [
            ...prev,
            {
              id: `${Date.now()}_${Math.random()}`,
              tipo: "documento",
              nombre: extracted.nombre || f.name,
              texto: (extracted.texto || "").slice(0, 120000),
              info: extracted,
            },
          ]);
        }
      } catch (err) {
        onToast(`No se pudo adjuntar ${f.name}: ${(err as Error).message}`, "error");
      }
    }
  };

  const handlePaste = async (e: React.ClipboardEvent) => {
    const items = e.clipboardData?.items;
    if (!items) return;
    const imgs: File[] = [];
    for (const item of Array.from(items)) {
      if (item.kind === "file" && item.type.startsWith("image/")) {
        const f = item.getAsFile();
        if (f) imgs.push(f);
      }
    }
    if (imgs.length) {
      e.preventDefault();
      await addImageFiles(imgs);
    }
  };

  const handleEditMessage = (msg: ChatMessage) => {
    if (!msg.id) return;
    if (sending) stopGeneration();
    ttsAudioQueue.clear();
    const rawUserText = String(msg.meta?.texto_usuario ?? msg.texto ?? "");
    setInput(rawUserText);
    // FIXED bug from Qt UI: preserve images with key `dato`
    const imgs = (msg.meta?.imagenes || []).filter(Boolean);
    setAttachments(
      imgs.map((imgUrl, idx) => ({
        id: `edit_${idx}_${Date.now()}`,
        tipo: "imagen",
        nombre: `imagen_${idx + 1}.jpg`,
        dato: imgUrl,
      }))
    );
    setRewindMsgId(msg.id);
    textareaRef.current?.focus();
    onToast("Editando mensaje: al enviar se retrocederá desde este punto", "info");
  };

  const handleDeleteMessage = async (msgId: string) => {
    if (!activeChatId) return;
    try {
      await api.eliminarMensaje(activeChatId, msgId);
      setMessages((prev) => prev.filter((m) => m.id !== msgId));
      onToast("Mensaje eliminado", "ok");
    } catch (err) {
      onToast(`No se pudo eliminar: ${(err as Error).message}`, "error");
    }
  };

  const handleDeleteAllChats = () => {
    const count = filteredChats.length;
    if (count === 0) return;
    const scopeLabel =
      ownerFilter === "mios"
        ? "todos tus chats (Míos)"
        : ownerFilter === "seguidores"
        ? "todos los chats de Seguidores"
        : "TODOS los chats";
    setConfirmState({
      open: true,
      title: `Eliminar ${scopeLabel}`,
      body: `¿Seguro que quieres eliminar ${count} chat(s) en esta vista? Esta acción no se puede deshacer.`,
      confirmLabel: `Eliminar todos (${count})`,
      danger: true,
      onConfirm: async () => {
        setConfirmState(null);
        try {
          const res = await api.eliminarTodosChats(ownerFilter);
          const deletedIds = new Set(filteredChats.map((c) => c.id));
          if (activeChatId && deletedIds.has(activeChatId)) {
            setActiveChatId(null);
            setMessages([]);
          }
          setSelectedIds(new Set());
          setMultiSelect(false);
          await loadSidebar();
          onToast(`Se eliminaron ${res.eliminados ?? count} chat(s)`, "ok");
        } catch (err) {
          onToast(`Error al eliminar chats: ${(err as Error).message}`, "error");
        }
      },
    });
  };

  const handleBulkDelete = () => {
    const ids = Array.from(selectedIds);
    if (!ids.length) return;
    const isProj = subTab === "proyectos";
    setConfirmState({
      open: true,
      title: `Eliminar ${ids.length} ${isProj ? "proyecto(s)" : "chat(s)"}`,
      body: "¿Seguro que quieres eliminar los elementos seleccionados? Esta acción no se puede deshacer.",
      confirmLabel: "Eliminar",
      danger: true,
      onConfirm: async () => {
        setConfirmState(null);
        for (const id of ids) {
          try {
            if (isProj) await api.eliminarProyecto(id);
            else await api.eliminarChat(id);
            if (!isProj && activeChatId === id) {
              setActiveChatId(null);
              setMessages([]);
            }
          } catch {
            // continue deleting remaining items
          }
        }
        setSelectedIds(new Set());
        setMultiSelect(false);
        await loadSidebar();
        onToast("Elementos eliminados", "ok");
      },
    });
  };

  const handleCreateProject = async () => {
    if (!projName.trim() || !projFolder.trim()) {
      onToast("Indica nombre y carpeta del proyecto", "warn");
      return;
    }
    try {
      const res = await api.crearProyecto(projName.trim(), projFolder.trim());
      setNewProjectOpen(false);
      setProjName("");
      setProjFolder("");
      await loadSidebar();
      if (res.proyecto?.id) {
        setExpandedProjects((prev) => new Set(prev).add(res.proyecto.id));
      }
      onToast("Proyecto creado", "ok");
    } catch (err) {
      onToast(`Error creando proyecto: ${(err as Error).message}`, "error");
    }
  };

  const filteredChats = useMemo(() => {
    const q = search.trim().toLowerCase();
    return chats.filter((c) => {
      if (c.proyecto_id) return false;
      const follower = isFollowerChat(c);
      if (ownerFilter === "mios" && follower) return false;
      if (ownerFilter === "seguidores" && !follower) return false;
      if (q && !(c.titulo || "").toLowerCase().includes(q)) return false;
      return true;
    });
  }, [chats, ownerFilter, search]);

  const filteredProjects = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return projects;
    return projects.filter(
      (p) =>
        (p.nombre || "").toLowerCase().includes(q) ||
        (p.carpeta || "").toLowerCase().includes(q)
    );
  }, [projects, search]);

  return (
    <div
      className="flex h-full w-full min-h-0 min-w-0 relative"
      onDragOver={(e) => {
        e.preventDefault();
        setIsDragging(true);
      }}
      onDragLeave={(e) => {
        if (e.currentTarget === e.target) setIsDragging(false);
      }}
      onDrop={async (e) => {
        e.preventDefault();
        setIsDragging(false);
        if (e.dataTransfer?.files?.length) {
          await addDocumentFiles(e.dataTransfer.files);
        }
      }}
    >
      {/* Drag overlay */}
      {isDragging && (
        <div className="absolute inset-0 z-50 flex items-center justify-center bg-sky-500/15 backdrop-blur-md border-2 border-dashed border-sky-400 rounded-2xl m-3 pointer-events-none">
          <div className="glass-modal px-6 py-4 rounded-2xl text-sm font-medium text-sky-200">
            Suelta imágenes o documentos para adjuntarlos al chat
          </div>
        </div>
      )}

      {/* Left Chats / Projects Subpanel */}
      {!immersiveMode && subpanelOpen && (
        <aside className="w-[17.5rem] shrink-0 glass-subpanel flex flex-col min-h-0 p-3.5 gap-3">
          {/* Segmented Chats | Proyectos */}
          <div className="grid grid-cols-2 p-1 rounded-xl bg-white/[0.05] border border-white/10 text-xs font-medium">
            <button
              type="button"
              onClick={() => {
                setSubTab("chats");
                setSelectedIds(new Set());
              }}
              className={`py-1.5 rounded-lg cursor-pointer transition ${
                subTab === "chats"
                  ? "bg-gradient-to-r from-sky-400/25 to-purple-500/25 text-white border border-sky-300/30"
                  : "text-[#9FB0CE] hover:text-white"
              }`}
            >
              Chats
            </button>
            <button
              type="button"
              onClick={() => {
                setSubTab("proyectos");
                setSelectedIds(new Set());
              }}
              className={`py-1.5 rounded-lg cursor-pointer transition ${
                subTab === "proyectos"
                  ? "bg-gradient-to-r from-sky-400/25 to-purple-500/25 text-white border border-sky-300/30"
                  : "text-[#9FB0CE] hover:text-white"
              }`}
            >
              Proyectos
            </button>
          </div>

          {/* Search + Multi-select */}
          <div className="flex items-center gap-1.5">
            <div className="relative flex-1">
              <Search className="w-3.5 h-3.5 text-[#7C8DB0] absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder={subTab === "chats" ? "Buscar chats…" : "Buscar proyectos…"}
                className="input-glass w-full pl-8 pr-7 py-1.5 text-xs"
              />
              {search && (
                <button
                  type="button"
                  onClick={() => setSearch("")}
                  className="absolute right-2 top-1/2 -translate-y-1/2 text-[#7C8DB0] hover:text-white cursor-pointer"
                >
                  <X className="w-3 h-3" />
                </button>
              )}
            </div>
            <button
              type="button"
              title="Selección múltiple"
              onClick={() => {
                setMultiSelect((v) => !v);
                setSelectedIds(new Set());
              }}
              className={`p-1.5 rounded-lg cursor-pointer transition ${
                multiSelect ? "btn-primary-glass" : "btn-glass text-[#9FB0CE]"
              }`}
            >
              <CheckSquare className="w-3.5 h-3.5" />
            </button>
            {subTab === "chats" && filteredChats.length > 0 && (
              <button
                type="button"
                title={`Eliminar todos (${filteredChats.length})`}
                onClick={handleDeleteAllChats}
                className="p-1.5 rounded-lg btn-glass text-[#9FB0CE] hover:text-rose-300 hover:bg-rose-500/20 cursor-pointer transition"
              >
                <Trash2 className="w-3.5 h-3.5" />
              </button>
            )}
          </div>

          {/* Owner filter (Míos | Seguidores | Todos) */}
          {subTab === "chats" && (
            <div className="flex items-center gap-1 text-[11px]">
              {(["mios", "seguidores", "todos"] as const).map((f) => (
                <button
                  key={f}
                  type="button"
                  onClick={() => setOwnerFilter(f)}
                  className={`flex-1 py-1 rounded-lg capitalize cursor-pointer transition ${
                    ownerFilter === f
                      ? "bg-sky-400/20 text-sky-200 border border-sky-300/30 font-medium"
                      : "text-[#7C8DB0] hover:text-[#D5E1F6] hover:bg-white/5"
                  }`}
                >
                  {f === "mios" ? "Míos" : f === "seguidores" ? "Seguidores" : "Todos"}
                </button>
              ))}
            </div>
          )}

          {/* Multi-select action bar */}
          {multiSelect && (
            <div className="flex items-center justify-between gap-1.5 px-2 py-1.5 rounded-xl bg-white/[0.06] border border-white/10 text-[11px]">
              <button
                type="button"
                onClick={() => {
                  const pool =
                    subTab === "chats"
                      ? filteredChats.map((c) => c.id)
                      : filteredProjects.map((p) => p.id);
                  if (selectedIds.size === pool.length) setSelectedIds(new Set());
                  else setSelectedIds(new Set(pool));
                }}
                className="text-sky-300 hover:underline cursor-pointer"
              >
                {selectedIds.size > 0 ? "Deseleccionar" : "Todos"}
              </button>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={selectedIds.size === 0}
                  onClick={handleBulkDelete}
                  className="btn-danger-glass px-2 py-0.5 rounded-lg font-medium cursor-pointer disabled:opacity-40"
                >
                  Eliminar ({selectedIds.size})
                </button>
                {subTab === "chats" && filteredChats.length > 0 && (
                  <button
                    type="button"
                    onClick={handleDeleteAllChats}
                    className="px-2 py-0.5 rounded-lg bg-rose-500/25 hover:bg-rose-500/35 text-rose-200 border border-rose-400/30 font-medium cursor-pointer transition"
                  >
                    Todos
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => {
                    setMultiSelect(false);
                    setSelectedIds(new Set());
                  }}
                  className="text-[#9FB0CE] hover:text-white cursor-pointer"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>
          )}

          {/* List */}
          <div className="flex-1 overflow-y-auto space-y-1 pr-0.5">
            {subTab === "chats" ? (
              filteredChats.length === 0 ? (
                <div className="text-xs text-[#7C8DB0] text-center py-8">
                  No hay chats aquí todavía
                </div>
              ) : (
                filteredChats.map((c) => {
                  const active = activeChatId === c.id;
                  const checked = selectedIds.has(c.id);
                  return (
                    <div
                      key={c.id}
                      onClick={() => {
                        if (multiSelect) {
                          const next = new Set(selectedIds);
                          if (next.has(c.id)) next.delete(c.id);
                          else next.add(c.id);
                          setSelectedIds(next);
                        } else {
                          openChat(c.id);
                        }
                      }}
                      className={`group flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl cursor-pointer transition ${
                        active
                          ? "bg-gradient-to-r from-sky-400/20 to-purple-500/18 border border-sky-300/30 text-white"
                          : "hover:bg-white/[0.06] border border-transparent text-[#C8D5EC]"
                      }`}
                    >
                      <div className="flex items-center gap-2 min-w-0 flex-1">
                        {multiSelect && (
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => {}}
                            className="accent-sky-400 shrink-0"
                          />
                        )}
                        <div className="min-w-0 flex-1">
                          <div className="text-xs font-medium truncate">
                            {c.titulo || "Chat sin título"}
                          </div>
                          <div className="text-[10.5px] text-[#7C8DB0] truncate">
                            {isFollowerChat(c) ? "Seguidor · " : ""}
                            {relativeTime(c.actualizado || c.creado)}
                          </div>
                        </div>
                      </div>
                      {!multiSelect && (
                        <button
                          type="button"
                          title="Eliminar chat"
                          onClick={(e) => {
                            e.stopPropagation();
                            setMultiSelect(true);
                            setSelectedIds(new Set([c.id]));
                          }}
                          className="opacity-0 group-hover:opacity-100 p-1 rounded-lg hover:bg-rose-500/20 text-[#9FB0CE] hover:text-rose-300 transition cursor-pointer"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>
                  );
                })
              )
            ) : filteredProjects.length === 0 ? (
              <div className="text-xs text-[#7C8DB0] text-center py-8">
                Sin proyectos creados
              </div>
            ) : (
              filteredProjects.map((p) => {
                const expanded = expandedProjects.has(p.id);
                const projChats =
                  p.chats || chats.filter((c) => c.proyecto_id === p.id);
                return (
                  <div key={p.id} className="space-y-1">
                    <div
                      onClick={() => {
                        if (multiSelect) {
                          const next = new Set(selectedIds);
                          if (next.has(p.id)) next.delete(p.id);
                          else next.add(p.id);
                          setSelectedIds(next);
                          return;
                        }
                        setExpandedProjects((prev) => {
                          const next = new Set(prev);
                          if (next.has(p.id)) next.delete(p.id);
                          else next.add(p.id);
                          return next;
                        });
                      }}
                      className="group flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl hover:bg-white/[0.06] cursor-pointer text-[#DCE7FB]"
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        {multiSelect ? (
                          <input
                            type="checkbox"
                            checked={selectedIds.has(p.id)}
                            onChange={() => {}}
                            className="accent-sky-400"
                          />
                        ) : expanded ? (
                          <ChevronDown className="w-3.5 h-3.5 text-[#7C8DB0] shrink-0" />
                        ) : (
                          <ChevronRight className="w-3.5 h-3.5 text-[#7C8DB0] shrink-0" />
                        )}
                        <Folder className="w-3.5 h-3.5 text-sky-300 shrink-0" />
                        <div className="min-w-0">
                          <div className="text-xs font-medium truncate">
                            {p.nombre}
                          </div>
                          <div className="text-[10px] text-[#7C8DB0] truncate">
                            {projChats.length} chats · {p.carpeta}
                          </div>
                        </div>
                      </div>
                    </div>

                    {expanded && (
                      <div className="pl-5 space-y-1">
                        <button
                          type="button"
                          onClick={() => handleNewChat(p.id)}
                          className="w-full text-left px-2.5 py-1.5 rounded-lg text-[11.5px] text-sky-300 hover:bg-sky-400/15 flex items-center gap-1.5 cursor-pointer"
                        >
                          <Plus className="w-3 h-3" />
                          Nuevo chat en proyecto
                        </button>
                        {projChats.map((pc) => (
                          <div
                            key={pc.id}
                            onClick={() => openChat(pc.id)}
                            className={`px-2.5 py-1.5 rounded-lg text-xs truncate cursor-pointer ${
                              activeChatId === pc.id
                                ? "bg-sky-400/20 text-white"
                                : "text-[#B9C6E0] hover:bg-white/5"
                            }`}
                          >
                            {pc.titulo || "Chat"}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>

          {/* Bottom primary CTA */}
          <button
            type="button"
            onClick={(e) => {
              spawnClickSpark(e.clientX, e.clientY);
              if (subTab === "chats") handleNewChat();
              else setNewProjectOpen(true);
            }}
            className="btn-primary-glass w-full py-2 rounded-xl text-xs font-semibold flex items-center justify-center gap-1.5 cursor-pointer"
          >
            {subTab === "chats" ? (
              <>
                <Plus className="w-3.5 h-3.5" /> Nuevo chat
              </>
            ) : (
              <>
                <FolderPlus className="w-3.5 h-3.5" /> Nuevo proyecto
              </>
            )}
          </button>
        </aside>
      )}

      {/* Main Conversation Column */}
      <div className="flex-1 flex flex-col min-w-0 min-h-0">
        {/* Subheader + Per-Chat Permissions Bar */}
        <div className="px-4 py-2.5 border-b border-white/10 flex flex-wrap items-center justify-between gap-2 bg-white/[0.02]">
          <div className="flex items-center gap-2">
            {!immersiveMode && (
              <button
                type="button"
                onClick={() => setSubpanelOpen((v) => !v)}
                title={subpanelOpen ? "Ocultar lista de chats" : "Mostrar lista de chats"}
                className="btn-glass p-1.5 rounded-lg text-[#B9C6E0] cursor-pointer"
              >
                {subpanelOpen ? (
                  <PanelLeftClose className="w-4 h-4" />
                ) : (
                  <PanelLeftOpen className="w-4 h-4" />
                )}
              </button>
            )}
            {activeChatId ? (
              <div className="flex flex-wrap items-center gap-1.5 text-xs">
                <span className="text-[#7C8DB0] mr-1 hidden md:inline">
                  Permisos:
                </span>
                {(
                  [
                    { k: "leer_archivos", label: "Leer archivos", Icon: Eye },
                    { k: "editar_archivos", label: "Editar archivos", Icon: FileEdit },
                    { k: "ejecutar_comandos", label: "Comandos", Icon: Terminal },
                    { k: "investigar_web", label: "Internet", Icon: Globe },
                  ] as const
                ).map(({ k, label, Icon }) => {
                  const on = perms[k];
                  return (
                    <button
                      key={k}
                      type="button"
                      onClick={(e) => {
                        spawnClickSpark(e.clientX, e.clientY);
                        togglePermission(k);
                      }}
                      className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11.5px] font-medium cursor-pointer transition border ${
                        on
                          ? "bg-sky-400/18 text-sky-200 border-sky-300/35"
                          : "bg-white/[0.04] text-[#7C8DB0] border-white/10 hover:text-[#C8D5EC]"
                      }`}
                    >
                      <Icon className="w-3 h-3" />
                      <span>{label}</span>
                    </button>
                  );
                })}
              </div>
            ) : (
              <span className="text-xs text-[#7C8DB0]">Nueva conversación</span>
            )}
          </div>
        </div>

        {/* Messages Viewport */}
        <div
          ref={scrollRef}
          onScroll={() => {
            const el = scrollRef.current;
            if (!el) return;
            const nearBottom =
              el.scrollHeight - el.scrollTop - el.clientHeight < 90;
            stickBottomRef.current = nearBottom;
          }}
          className="flex-1 overflow-y-auto px-4 sm:px-6 py-5 space-y-4"
        >
          {messages.length === 0 ? (
            <div className="h-full flex items-center justify-center">
              <SpotlightCard className="max-w-2xl w-full p-9 text-center flex flex-col items-center gap-5">
                <AteneaOrb
                  size={84}
                  emocion={orbState.emocion}
                  colorOverride={orbState.color}
                  hablando={orbState.hablando}
                  gameMode={gameMode}
                  interactive={false}
                />
                <div className="space-y-2">
                  <h2 className="text-2xl font-semibold tracking-tight shiny-text">
                    ¿En qué trabajamos hoy, Israel?
                  </h2>
                  <p className="text-sm text-[#9FB0CE]">
                    Escribe, arrastra imágenes o documentos, o pulsa tu atajo de voz para hablar con Atenea.
                  </p>
                </div>
              </SpotlightCard>
            </div>
          ) : (
            <div className="max-w-5xl w-full mx-auto space-y-4">
              {messages.map((msg, idx) => {
                const role = (msg.rol || msg.role || "assistant").toLowerCase();
                const isUser = role === "user" || role === "usuario";
                const isSystem = role === "system" || role === "sistema";
                const imgs = msg.meta?.imagenes || [];
                const docs = msg.meta?.archivos_info || [];
                const pasos = msg.meta?.pasos || [];
                const model3d = !isUser ? detect3DModelPath(msg) : null;

                return (
                  <div
                    key={msg.id || idx}
                    className={`flex flex-col gap-1.5 ${
                      isUser ? "items-end" : "items-start"
                    }`}
                  >
                    {!isUser && pasos.length > 0 && (
                      <ReasoningAccordion pasos={pasos} />
                    )}

                    <div
                      className={`group relative max-w-[92%] xl:max-w-[54rem] rounded-2xl px-4.5 py-3.5 border backdrop-blur-xl ${
                        isUser
                          ? "bg-[var(--bg-user-bubble)] border-sky-300/25"
                          : isSystem
                          ? "bg-[var(--bg-system-bubble)] border-amber-400/30"
                          : "bg-[var(--bg-ai-bubble)] border-white/12"
                      }`}
                    >
                      {/* Header */}
                      <div className="flex items-center justify-between gap-4 mb-1.5 text-[11px]">
                        <div className="flex items-center gap-2">
                          <span
                            className={`font-semibold ${
                              isUser
                                ? "text-sky-200"
                                : isSystem
                                ? "text-amber-300"
                                : "text-purple-200"
                            }`}
                          >
                            {isUser ? "Tú" : isSystem ? "Sistema" : "Atenea"}
                          </span>
                          <span className="text-[#7C8DB0]">
                            {relativeTime(msg.creado)}
                          </span>
                          {msg.meta?.tps ? (
                            <span className="inline-flex items-center gap-0.5 text-sky-300/80 font-mono">
                              <Zap className="w-3 h-3" />
                              {Number(msg.meta.tps).toFixed(1)} tok/s
                            </span>
                          ) : null}
                        </div>

                        <div className="flex items-center gap-1 opacity-0 group-hover:opacity-100 transition">
                          <button
                            type="button"
                            title="Copiar mensaje"
                            onClick={() => {
                              navigator.clipboard
                                .writeText(msg.texto || "")
                                .catch(() => {});
                              onToast("Mensaje copiado", "ok");
                            }}
                            className="p-1 rounded-md hover:bg-white/10 text-[#9FB0CE] hover:text-white cursor-pointer"
                          >
                            <Copy className="w-3.5 h-3.5" />
                          </button>
                          {isUser && msg.id && (
                            <button
                              type="button"
                              title="Editar y retroceder"
                              onClick={() => handleEditMessage(msg)}
                              className="p-1 rounded-md hover:bg-white/10 text-[#9FB0CE] hover:text-sky-300 cursor-pointer"
                            >
                              <Pencil className="w-3.5 h-3.5" />
                            </button>
                          )}
                          {msg.id && (
                            <button
                              type="button"
                              title="Eliminar mensaje"
                              onClick={() => handleDeleteMessage(msg.id!)}
                              className="p-1 rounded-md hover:bg-rose-500/20 text-[#9FB0CE] hover:text-rose-300 cursor-pointer"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          )}
                        </div>
                      </div>

                      {/* Image thumbnails */}
                      {imgs.length > 0 && (
                        <div className="flex flex-wrap gap-2 mb-2.5">
                          {imgs.slice(0, 4).map((src, i) => (
                            <img
                              key={i}
                              src={src}
                              alt="Adjunto"
                              onClick={() => setLightboxSrc(src)}
                              className="max-w-[260px] max-h-[180px] rounded-xl border border-white/15 object-cover cursor-zoom-in hover:brightness-110 transition"
                            />
                          ))}
                        </div>
                      )}

                      {/* Document chips */}
                      {docs.length > 0 && (
                        <div className="flex flex-wrap gap-1.5 mb-2">
                          {docs.map((d, i) => (
                            <span
                              key={i}
                              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-white/[0.08] border border-white/12 text-[11px] text-[#DCE7FB]"
                            >
                              <FileText className="w-3 h-3 text-sky-300" />
                              {d.nombre}
                            </span>
                          ))}
                        </div>
                      )}

                      {/* Body Markdown */}
                      <MarkdownBlock
                        text={
                          isUser && msg.meta?.texto_usuario
                            ? String(msg.meta.texto_usuario)
                            : msg.texto
                        }
                        isAssistant={!isUser && !isSystem}
                        pasos={pasos}
                      />

                      {/* 3D Model Card */}
                      {model3d && (
                        <div className="mt-3 p-3 rounded-xl bg-sky-400/10 border border-sky-300/30 flex flex-wrap items-center justify-between gap-2">
                          <div className="text-xs text-sky-100 font-medium truncate">
                            Modelo 3D: {model3d.split(/[\\/]/).pop()}
                          </div>
                          <div className="flex items-center gap-2">
                            <button
                              type="button"
                              onClick={() => onOpenVisor3D(model3d)}
                              className="btn-primary-glass px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
                            >
                              <RotateCw className="w-3.5 h-3.5" />
                              Girar en Visor 3D
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                api.abrirCarpeta(model3d, true).catch(() => {})
                              }
                              className="btn-glass px-2.5 py-1.5 rounded-lg text-xs flex items-center gap-1.5 cursor-pointer"
                            >
                              <FolderOpen className="w-3.5 h-3.5" />
                              Abrir carpeta
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}

              {/* Live streaming progress */}
              {sending && (
                <div className="flex flex-col items-start gap-2">
                  <ReasoningAccordion pasos={liveSteps} active defaultOpen={false} />
                </div>
              )}
            </div>
          )}
        </div>

        {/* Bottom Composer Dock */}
        <div className="px-5 sm:px-8 pb-5 pt-2 max-w-5xl w-full mx-auto space-y-2">
          {/* Active Mic Banner */}
          {recording && (
            <div className="flex items-center justify-between gap-3 px-4 py-2 rounded-xl bg-rose-500/20 border border-rose-400/40 text-xs text-rose-100">
              <div className="flex items-center gap-2">
                <span className="pulse-dot bg-rose-400 text-rose-400" />
                <span>Escuchando… habla ahora (pulsa de nuevo para enviar)</span>
              </div>
              <div className="w-28 h-2 rounded-full bg-black/30 overflow-hidden">
                <div
                  className="h-full bg-gradient-to-r from-rose-400 to-amber-300 transition-all duration-75"
                  style={{ width: `${Math.round(micRms * 100)}%` }}
                />
              </div>
            </div>
          )}

          {/* Rewind edit banner */}
          {rewindMsgId && (
            <div className="flex items-center justify-between px-3.5 py-1.5 rounded-xl bg-sky-400/15 border border-sky-300/30 text-xs text-sky-200">
              <span>Editando mensaje anterior — al enviar se reemplazará desde ahí.</span>
              <button
                type="button"
                onClick={() => {
                  setRewindMsgId(null);
                  setInput("");
                  setAttachments([]);
                }}
                className="hover:text-white cursor-pointer"
              >
                Cancelar
              </button>
            </div>
          )}

          {/* Queued attachments strip */}
          {attachments.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {attachments.map((att) => (
                <div
                  key={att.id}
                  className="flex items-center gap-2 pl-1.5 pr-2 py-1 rounded-xl glass-panel text-xs text-[#E2ECFF]"
                >
                  {att.tipo === "imagen" && att.dato ? (
                    <img
                      src={att.dato}
                      alt={att.nombre}
                      onClick={() => setLightboxSrc(att.dato!)}
                      className="w-7 h-7 rounded-lg object-cover cursor-zoom-in"
                    />
                  ) : (
                    <FileText className="w-4 h-4 text-sky-300 ml-1" />
                  )}
                  <span className="max-w-[140px] truncate">{att.nombre}</span>
                  <button
                    type="button"
                    onClick={() =>
                      setAttachments((prev) => prev.filter((x) => x.id !== att.id))
                    }
                    className="p-0.5 rounded hover:bg-white/10 text-[#9FB0CE] hover:text-white cursor-pointer"
                  >
                    <X className="w-3 h-3" />
                  </button>
                </div>
              ))}
            </div>
          )}

          {/* Hidden file pickers */}
          <input
            ref={imgInputRef}
            type="file"
            accept="image/*"
            multiple
            className="hidden"
            onChange={(e) => {
              if (e.target.files) addImageFiles(e.target.files);
              e.target.value = "";
            }}
          />
          <input
            ref={docInputRef}
            type="file"
            multiple
            className="hidden"
            onChange={(e) => {
              if (e.target.files) addDocumentFiles(e.target.files);
              e.target.value = "";
            }}
          />

          {/* Animated PromptBar */}
          <div className={`prompt-bar-shell ${sending ? "is-thinking" : ""}`}>
            <div className="prompt-bar-inner">
              {sending && <div className="thought-line" />}
              <div className="flex items-end gap-2 px-3 py-2.5">
                <div className="flex items-center gap-1 pb-0.5">
                  <button
                    type="button"
                    title="Adjuntar imagen"
                    onClick={() => imgInputRef.current?.click()}
                    className="p-2 rounded-xl hover:bg-white/10 text-[#9FB0CE] hover:text-sky-300 transition cursor-pointer"
                  >
                    <ImageIcon className="w-4 h-4" />
                  </button>
                  <button
                    type="button"
                    title="Adjuntar archivo o documento"
                    onClick={() => docInputRef.current?.click()}
                    className="p-2 rounded-xl hover:bg-white/10 text-[#9FB0CE] hover:text-sky-300 transition cursor-pointer"
                  >
                    <Paperclip className="w-4 h-4" />
                  </button>
                </div>

                <textarea
                  ref={textareaRef}
                  rows={1}
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onPaste={handlePaste}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      sendPrompt();
                    }
                  }}
                  placeholder="Escribe a Atenea"
                  className="flex-1 bg-transparent resize-none outline-none text-sm text-white placeholder:text-[#7C8DB0] py-2 max-h-60 select-text"
                />

                <div className="flex items-center gap-1.5 pb-0.5">
                  <button
                    type="button"
                    title={recording ? "Detener y enviar voz" : "Hablar por micrófono"}
                    onClick={toggleMic}
                    className={`p-2 rounded-xl transition cursor-pointer ${
                      recording
                        ? "bg-rose-500/30 text-rose-200 border border-rose-400/50"
                        : "hover:bg-white/10 text-[#9FB0CE] hover:text-white"
                    }`}
                  >
                    {recording ? (
                      <MicOff className="w-4 h-4" />
                    ) : (
                      <Mic className="w-4 h-4" />
                    )}
                  </button>

                  {sending ? (
                    <button
                      type="button"
                      onClick={stopGeneration}
                      className="btn-danger-glass px-3.5 py-2 rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
                    >
                      <Square className="w-3.5 h-3.5 fill-current" />
                      Detener
                    </button>
                  ) : (
                    <button
                      type="button"
                      disabled={!input.trim() && attachments.length === 0}
                      onClick={(e) => {
                        spawnClickSpark(e.clientX, e.clientY);
                        sendPrompt();
                      }}
                      className="btn-primary-glass px-3.5 py-2 rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
                    >
                      <Send className="w-3.5 h-3.5" />
                      Enviar
                    </button>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Image Lightbox Modal */}
      {lightboxSrc && (
        <div
          className="fixed inset-0 z-[200] bg-black/80 backdrop-blur-md flex items-center justify-center p-6"
          onClick={() => setLightboxSrc(null)}
        >
          <img
            src={lightboxSrc}
            alt="Vista completa"
            className="max-w-full max-h-full rounded-2xl border border-white/20 shadow-2xl"
          />
        </div>
      )}

      {/* New Project Modal */}
      {newProjectOpen && (
        <div
          className="fixed inset-0 z-[190] bg-black/60 backdrop-blur-sm flex items-center justify-center p-4"
          onClick={() => setNewProjectOpen(false)}
        >
          <div
            className="glass-modal rounded-2xl w-full max-w-md p-5 space-y-4 animate-view-in"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between">
              <h3 className="text-base font-semibold text-white">Nuevo proyecto</h3>
              <button
                type="button"
                onClick={() => setNewProjectOpen(false)}
                className="p-1 rounded-lg hover:bg-white/10 text-[#9FB0CE] cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="space-y-3">
              <div>
                <label className="text-xs text-[#9FB0CE] block mb-1">
                  Nombre del proyecto
                </label>
                <input
                  type="text"
                  value={projName}
                  onChange={(e) => setProjName(e.target.value)}
                  placeholder="Ej. Atenea, Mi Juego, Web..."
                  className="input-glass w-full px-3 py-2 text-xs"
                />
              </div>
              <div>
                <label className="text-xs text-[#9FB0CE] block mb-1">
                  Carpeta de trabajo
                </label>
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={projFolder}
                    onChange={(e) => setProjFolder(e.target.value)}
                    placeholder="C:\Users\..."
                    className="input-glass flex-1 px-3 py-2 text-xs font-mono"
                  />
                  <button
                    type="button"
                    onClick={async () => {
                      try {
                        const r = await api.elegirCarpetaProyecto();
                        if (r.carpeta) setProjFolder(r.carpeta);
                      } catch (err) {
                        onToast(`Error eligiendo carpeta: ${(err as Error).message}`, "error");
                      }
                    }}
                    className="btn-glass px-3 py-2 rounded-xl text-xs cursor-pointer"
                  >
                    Examinar…
                  </button>
                </div>
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setNewProjectOpen(false)}
                className="btn-glass px-4 py-2 rounded-xl text-xs cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleCreateProject}
                className="btn-primary-glass px-4 py-2 rounded-xl text-xs font-semibold cursor-pointer"
              >
                Crear proyecto
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Dynamic Confirm Modal */}
      {confirmState && (
        <ConfirmModal
          open={confirmState.open}
          title={confirmState.title}
          body={confirmState.body}
          confirmLabel={confirmState.confirmLabel}
          danger={confirmState.danger}
          onConfirm={confirmState.onConfirm}
          onCancel={() => {
            confirmState.onCancel?.();
            setConfirmState(null);
          }}
        />
      )}
    </div>
  );
};
