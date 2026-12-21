import React, { useEffect, useRef, useState } from "react";
import { CheckCircle2, AlertTriangle, Info, XCircle, X, RotateCw, Crosshair, FolderOpen, Mic, Camera, Clipboard, ShieldCheck } from "lucide-react";
import type { BootLoadState, ToastMessage } from "../../lib/types";
import {
  setPermissionListener,
  setSavedPermission,
  type PermissionRequestPayload,
} from "../../lib/permissions";
import { AteneaOrb } from "./AteneaOrb";
import { api } from "../../lib/api";

/* --- Toast Stack (SwipeToast) --- */
export const ToastStack: React.FC<{ toasts: ToastMessage[]; onDismiss: (id: number) => void }> = ({
  toasts,
  onDismiss,
}) => {
  if (!toasts.length) return null;
  return (
    <div className="fixed bottom-5 left-1/2 -translate-x-1/2 z-[180] flex flex-col items-center gap-2 pointer-events-none">
      {toasts.map((t) => {
        const icon =
          t.level === "ok" ? (
            <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
          ) : t.level === "warn" ? (
            <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0" />
          ) : t.level === "error" ? (
            <XCircle className="w-4 h-4 text-rose-400 shrink-0" />
          ) : (
            <Info className="w-4 h-4 text-sky-400 shrink-0" />
          );
        return (
          <div
            key={t.id}
            onClick={() => onDismiss(t.id)}
            className="pointer-events-auto cursor-pointer glass-modal px-4 py-2 rounded-full text-xs font-medium text-[#F8FAFC] flex items-center gap-2.5 animate-view-in max-w-md"
          >
            {icon}
            <span className="truncate">{t.text}</span>
          </div>
        );
      })}
    </div>
  );
};

/* --- Confirm Modal --- */
interface ConfirmModalProps {
  open: boolean;
  title: string;
  body: string;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

export const ConfirmModal: React.FC<ConfirmModalProps> = ({
  open,
  title,
  body,
  confirmLabel = "Confirmar",
  cancelLabel = "Cancelar",
  danger = false,
  onConfirm,
  onCancel,
}) => {
  if (!open) return null;
  return (
    <div
      className="fixed inset-0 z-[190] flex items-center justify-center bg-black/60 backdrop-blur-sm p-4"
      onClick={onCancel}
    >
      <div
        className="glass-modal rounded-2xl w-full max-w-md p-5 space-y-4 animate-view-in"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3">
          <h3 className="text-base font-semibold text-white">{title}</h3>
          <button
            type="button"
            onClick={onCancel}
            className="p-1 rounded-lg hover:bg-white/10 text-[#9FB0CE] cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
        <p className="text-[13px] text-[#B9C6E0] whitespace-pre-wrap leading-relaxed max-h-64 overflow-y-auto">
          {body}
        </p>
        <div className="flex items-center justify-end gap-2.5 pt-1">
          <button
            type="button"
            onClick={onCancel}
            className="btn-glass px-4 py-2 rounded-xl text-xs font-medium cursor-pointer"
          >
            {cancelLabel}
          </button>
          <button
            type="button"
            onClick={onConfirm}
            className={`${
              danger ? "btn-danger-glass" : "btn-primary-glass"
            } px-4 py-2 rounded-xl text-xs font-semibold cursor-pointer`}
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
};

/* --- Splash Boot Screen (smooth fade-out transition) --- */
export const SplashOverlay: React.FC<{
  state: BootLoadState;
  visible: boolean;
}> = ({ state, visible }) => {
  const [mounted, setMounted] = useState(visible);

  useEffect(() => {
    if (visible) {
      setMounted(true);
    } else {
      const id = setTimeout(() => setMounted(false), 360);
      return () => clearTimeout(id);
    }
  }, [visible]);

  if (!mounted) return null;
  const pct = Math.max(0, Math.min(100, Math.round(state.porcentaje)));
  return (
    <div
      style={{
        opacity: visible ? 1 : 0,
        transform: visible ? "scale(1)" : "scale(1.03)",
        transition: "opacity 320ms cubic-bezier(0.16, 1, 0.3, 1), transform 320ms cubic-bezier(0.16, 1, 0.3, 1)",
        pointerEvents: visible ? "auto" : "none",
      }}
      className="fixed inset-0 z-[220] flex items-center justify-center bg-[#070B16]/95 backdrop-blur-2xl"
    >
      <div className="glass-modal rounded-3xl w-full max-w-md p-8 flex flex-col items-center text-center gap-5">
        <AteneaOrb size={108} emocion="serena" interactive={false} />
        <div className="space-y-1">
          <div className="text-xl font-semibold tracking-[0.28em] shiny-text">
            ATENEA
          </div>
          <p className="text-xs text-[#9FB0CE]">
            {state.mensaje || "Preparando asistente local..."}
          </p>
        </div>
        <div className="w-full space-y-1.5">
          <div className="h-2 w-full rounded-full bg-white/10 overflow-hidden">
            <div
              className="h-full rounded-full bg-gradient-to-r from-sky-400 via-indigo-400 to-purple-400 transition-all duration-300"
              style={{ width: `${pct}%` }}
            />
          </div>
          <div className="text-right text-[11px] font-mono tabular-nums text-[#7C8DB0]">
            {pct}%
          </div>
        </div>
      </div>
    </div>
  );
};

/* --- Mode Switch Progress Modal --- */
export interface ModeSwitchState {
  open: boolean;
  targetMode: string;
  progress: number;
  status: string;
  done?: boolean;
  error?: boolean;
}

export const ModeSwitchModal: React.FC<{ state: ModeSwitchState }> = ({
  state,
}) => {
  if (!state.open) return null;
  const orbEmotion = state.error
    ? "enojada"
    : state.done
    ? "alegre"
    : state.targetMode === "Modo Juego"
    ? "curiosa"
    : state.targetMode === "Razonamiento Máximo"
    ? "pensativa"
    : "serena";

  return (
    <div className="fixed inset-0 z-[210] flex items-center justify-center bg-black/55 backdrop-blur-md p-4">
      <div className="glass-modal rounded-3xl w-full max-w-sm p-6 flex flex-col items-center text-center gap-4 animate-view-in">
        <AteneaOrb size={74} emocion={orbEmotion} interactive={false} />
        <div>
          <h3 className="text-sm font-semibold text-white">
            {state.done
              ? `¡Lista! ${state.targetMode}`
              : state.error
              ? "Error cambiando de modo"
              : `Cambiando a ${state.targetMode}...`}
          </h3>
          <p className="text-xs text-[#9FB0CE] mt-1">{state.status}</p>
        </div>
        <div className="w-full h-2 rounded-full bg-white/10 overflow-hidden">
          <div
            className={`h-full rounded-full transition-all duration-300 ${
              state.error
                ? "bg-rose-400"
                : state.done
                ? "bg-emerald-400"
                : "bg-gradient-to-r from-sky-400 to-purple-400"
            }`}
            style={{ width: `${Math.min(100, Math.max(5, state.progress))}%` }}
          />
        </div>
      </div>
    </div>
  );
};

/* --- Integrated 3D Model Viewer Modal (<model-viewer> offline) --- */
export const Visor3DModal: React.FC<{
  ruta: string | null;
  solicitudId?: string | null;
  onClose: () => void;
}> = ({ ruta, solicitudId, onClose }) => {
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [error, setError] = useState<string>("");
  const [autoRotate, setAutoRotate] = useState(true);
  const viewerRef = useRef<HTMLElement | null>(null);
  const scriptLoadedRef = useRef(false);

  useEffect(() => {
    if (!ruta) return;
    if (!scriptLoadedRef.current && !customElements.get("model-viewer")) {
      const s = document.createElement("script");
      s.type = "module";
      s.src = "/vendor/model-viewer.min.js";
      document.head.appendChild(s);
      scriptLoadedRef.current = true;
    }

    let cancelled = false;
    let createdUrl: string | null = null;
    setError("");
    setBlobUrl(null);

    api
      .visor3dModeloBlobUrl(ruta)
      .then((url) => {
        if (cancelled) {
          URL.revokeObjectURL(url);
          return;
        }
        createdUrl = url;
        setBlobUrl(url);
        api.visor3dConfirmar(solicitudId || "", ruta, true).catch(() => {});
      })
      .catch((err) => {
        if (!cancelled) {
          setError(String(err?.message || "No se pudo cargar el modelo 3D"));
          api.visor3dConfirmar(solicitudId || "", ruta, false).catch(() => {});
        }
      });

    return () => {
      cancelled = true;
      if (createdUrl) URL.revokeObjectURL(createdUrl);
    };
  }, [ruta, solicitudId]);

  if (!ruta) return null;
  const fileName = ruta.split(/[\\/]/).pop() || "modelo.glb";

  return (
    <div
      className="fixed inset-0 z-[195] flex items-center justify-center bg-black/65 backdrop-blur-md p-4"
      onClick={onClose}
    >
      <div
        className="glass-modal rounded-3xl w-full max-w-2xl h-[620px] flex flex-col overflow-hidden animate-view-in"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-white/10">
          <div className="flex items-center gap-2.5 min-w-0">
            <span className="px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-sky-400/20 text-sky-300 border border-sky-300/30">
              Orbit 360°
            </span>
            <span className="text-sm font-medium text-white truncate">
              {fileName}
            </span>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-xl hover:bg-white/10 text-[#9FB0CE] cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex-1 relative bg-[#060913]/80 flex items-center justify-center">
          {error ? (
            <div className="text-xs text-rose-300 px-6 text-center">{error}</div>
          ) : !blobUrl ? (
            <div className="text-xs text-[#9FB0CE]">Cargando modelo 3D…</div>
          ) : (
            React.createElement("model-viewer", {
              ref: (el: HTMLElement | null) => {
                viewerRef.current = el;
              },
              src: blobUrl,
              "camera-controls": true,
              "auto-rotate": autoRotate ? true : undefined,
              "shadow-intensity": "1",
              exposure: "1.05",
              style: { width: "100%", height: "100%", outline: "none" },
            })
          )}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3 border-t border-white/10">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setAutoRotate((v) => !v)}
              className={`px-3 py-1.5 rounded-xl text-xs font-medium flex items-center gap-1.5 cursor-pointer ${
                autoRotate ? "btn-primary-glass" : "btn-glass"
              }`}
            >
              <RotateCw className="w-3.5 h-3.5" />
              Auto-Girar
            </button>
            <button
              type="button"
              onClick={() => {
                const mv = viewerRef.current as unknown as {
                  cameraOrbit?: string;
                  cameraTarget?: string;
                };
                if (mv) {
                  mv.cameraOrbit = "auto auto auto";
                  mv.cameraTarget = "auto auto auto";
                }
              }}
              className="btn-glass px-3 py-1.5 rounded-xl text-xs font-medium flex items-center gap-1.5 cursor-pointer"
            >
              <Crosshair className="w-3.5 h-3.5" />
              Centrar
            </button>
          </div>
          <button
            type="button"
            onClick={() => api.abrirCarpeta(ruta, true).catch(() => {})}
            className="btn-glass px-3 py-1.5 rounded-xl text-xs font-medium flex items-center gap-1.5 cursor-pointer"
          >
            <FolderOpen className="w-3.5 h-3.5" />
            Abrir en carpeta
          </button>
        </div>
      </div>
    </div>
  );
};

/* --- Atenea Native Spatial Glass Permission Dialog (Replaces WebView2 browser popups) --- */
const PERM_COPY = {
  microphone: {
    title: "Atenea solicita acceso al micrófono",
    body: "El audio se procesa de forma 100 % local para escucharte y transcribir tu voz en el chat.",
    Icon: Mic,
  },
  camera: {
    title: "Atenea solicita acceso a la cámara",
    body: "La señal de video permanece únicamente en tu equipo para visión local.",
    Icon: Camera,
  },
  clipboard: {
    title: "Atenea solicita acceso al portapapeles",
    body: "Permite pegar imágenes o compartir texto con tus dispositivos vinculados.",
    Icon: Clipboard,
  },
} as const;

export const AteneaPermissionModal: React.FC = () => {
  const [req, setReq] = useState<PermissionRequestPayload | null>(null);

  useEffect(() => {
    setPermissionListener((incoming) => setReq(incoming));
    return () => setPermissionListener(null);
  }, []);

  if (!req) return null;
  const info = PERM_COPY[req.kind];
  const Icon = info.Icon;

  const decide = (allowed: boolean, remember: boolean) => {
    if (allowed && remember) {
      setSavedPermission(req.kind, "granted");
    }
    const resolve = req.resolve;
    setReq(null);
    resolve(allowed);
  };

  return (
    <div
      className="fixed inset-0 z-[230] flex items-center justify-center bg-black/65 backdrop-blur-md p-4"
      onClick={() => decide(false, false)}
    >
      <div
        className="glass-modal rounded-3xl w-full max-w-md p-6 space-y-5 animate-view-in"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start gap-4">
          <div className="w-12 h-12 rounded-2xl bg-gradient-to-br from-sky-400/30 to-purple-500/30 border border-sky-300/40 flex items-center justify-center text-sky-200 shrink-0 shadow-[0_0_24px_rgba(56,189,248,0.28)]">
            <Icon className="w-6 h-6" />
          </div>
          <div className="min-w-0 flex-1">
            <div className="inline-flex items-center gap-1.5 text-[11px] font-medium text-sky-300 mb-1">
              <ShieldCheck className="w-3.5 h-3.5" />
              Permiso de Atenea
            </div>
            <h3 className="text-base font-semibold text-white leading-snug">
              {info.title}
            </h3>
            <p className="text-xs text-[#B9C6E0] mt-1.5 leading-relaxed">
              {info.body}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2 pt-1 border-t border-white/10">
          <button
            type="button"
            onClick={() => decide(false, false)}
            className="btn-glass px-3.5 py-2 rounded-xl text-xs font-medium text-[#B9C6E0] cursor-pointer"
          >
            Denegar
          </button>
          <button
            type="button"
            onClick={() => decide(true, false)}
            className="btn-glass px-3.5 py-2 rounded-xl text-xs font-medium text-white cursor-pointer"
          >
            Solo esta vez
          </button>
          <button
            type="button"
            onClick={() => decide(true, true)}
            className="btn-primary-glass px-4 py-2 rounded-xl text-xs font-semibold cursor-pointer"
          >
            Permitir siempre
          </button>
        </div>
      </div>
    </div>
  );
};
