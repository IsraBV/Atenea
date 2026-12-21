import React, { useEffect, useState } from "react";
import { ArrowLeft, Maximize2, Minimize2, MessageSquare, Mic, MicOff, Sparkles } from "lucide-react";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { getApiBaseUrl } from "../lib/api";
import type { OrbState } from "../lib/types";
import { resolverPaletaEmocion } from "../lib/emotions";
import { ChatView, type ChatViewHandle } from "./chat/ChatView";

interface ImmersiveSphereModalProps {
  open: boolean;
  orbState: OrbState;
  gameMode: boolean;
  listening: boolean;
  rms: number;
  chatAudioEnabled: boolean;
  pttMode?: "hold" | "toggle";
  onClose: () => void;
  onSelectEmotion: (emocion: string, duracion: number) => void;
  onToggleOverlay3D: () => void;
  onToast: (text: string, level?: "info" | "ok" | "warn" | "error") => void;
  onGeneratingChange: (g: boolean) => void;
  onListeningChange: (l: boolean, r: number) => void;
  onOpenVisor3D: (ruta: string) => void;
  chatRef: React.MutableRefObject<ChatViewHandle | null>;
}

/**
 * Modo Inmersivo 3D con el avatar VRM real de Atenea (Atenea_def.vrm).
 * Cuando `open === false`, el iframe WebGL se desmonta completamente (0 % GPU/CPU).
 */
export const ImmersiveSphereModal: React.FC<ImmersiveSphereModalProps> = ({
  open,
  orbState,
  gameMode,
  listening,
  chatAudioEnabled,
  pttMode = "hold",
  onClose,
  onToggleOverlay3D,
  onToast,
  onGeneratingChange,
  onListeningChange,
  onOpenVisor3D,
  chatRef,
}) => {
  const [showChat, setShowChat] = useState(true);
  const [fullscreen, setFullscreen] = useState(false);

  const toggleFullscreen = async () => {
    try {
      const win = getCurrentWindow();
      const next = !fullscreen;
      await win.setFullscreen(next);
      setFullscreen(next);
    } catch {
      setFullscreen((v) => !v);
    }
  };

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "F11") {
        e.preventDefault();
        toggleFullscreen();
      } else if (e.key === "Escape") {
        if (fullscreen) {
          toggleFullscreen();
        } else {
          onClose();
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, fullscreen, onClose]);

  // Desmontaje total cuando está cerrado -> 0 % render WebGL en segundo plano
  if (!open) return null;

  const pal = resolverPaletaEmocion(
    listening ? "escuchando" : orbState.emocion,
    orbState.color
  );
  const vrmSrc = `${getApiBaseUrl()}/overlay/vrm?transparent=1&embed=1&immersive=1`;

  return (
    <div className="fixed inset-0 z-[170] bg-[#070B16]/96 backdrop-blur-3xl flex flex-col animate-view-in">
      {/* Top immersive bar */}
      <div className="h-14 px-5 border-b border-white/10 flex items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={async () => {
              if (fullscreen) {
                try {
                  await getCurrentWindow().setFullscreen(false);
                } catch {
                  // ignore
                }
                setFullscreen(false);
              }
              onClose();
            }}
            className="btn-glass px-3.5 py-2 rounded-xl text-xs font-medium flex items-center gap-1.5 cursor-pointer"
          >
            <ArrowLeft className="w-4 h-4" />
            Volver
          </button>
          <span className="inline-flex items-center gap-2 px-3 py-1 rounded-full glass-panel text-xs">
            <span
              className="pulse-dot"
              style={{ background: pal.primary, color: pal.primary }}
            />
            <span className="font-medium text-white">
              Atenea 3D · {orbState.etiqueta || pal.label}
            </span>
          </span>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => chatRef.current?.toggleMic()}
            className={`px-3.5 py-2 rounded-xl text-xs font-medium flex items-center gap-1.5 cursor-pointer ${
              listening ? "btn-danger-glass" : "btn-glass"
            }`}
          >
            {listening ? <MicOff className="w-4 h-4" /> : <Mic className="w-4 h-4 text-sky-300" />}
            {listening ? "Detener voz" : "Hablar"}
          </button>
          <button
            type="button"
            onClick={onToggleOverlay3D}
            className="btn-glass px-3.5 py-2 rounded-xl text-xs font-medium flex items-center gap-1.5 cursor-pointer"
          >
            <Sparkles className="w-4 h-4 text-sky-300" />
            Sacar al escritorio
          </button>
          <button
            type="button"
            onClick={() => setShowChat((v) => !v)}
            className={`px-3.5 py-2 rounded-xl text-xs font-medium flex items-center gap-1.5 cursor-pointer ${
              showChat ? "btn-primary-glass" : "btn-glass"
            }`}
          >
            <MessageSquare className="w-4 h-4" />
            Chat
          </button>
          <button
            type="button"
            onClick={toggleFullscreen}
            title="Pantalla completa (F11)"
            className="btn-glass p-2 rounded-xl cursor-pointer"
          >
            {fullscreen ? (
              <Minimize2 className="w-4 h-4" />
            ) : (
              <Maximize2 className="w-4 h-4" />
            )}
          </button>
        </div>
      </div>

      {/* Split Real 3D VRM Avatar + Chat */}
      <div className="flex-1 flex min-h-0">
        <div
          className={`${
            showChat ? "w-[42%] min-w-[360px] max-w-[640px] border-r border-white/10" : "flex-1"
          } relative flex flex-col items-center justify-center overflow-hidden bg-gradient-to-b from-sky-500/[0.06] via-transparent to-purple-500/[0.08]`}
        >
          <iframe
            src={vrmSrc}
            title="Atenea 3D VRM"
            className="w-full h-full border-0 bg-transparent"
            allow="autoplay"
          />
          <div className="absolute bottom-4 left-1/2 -translate-x-1/2 px-3.5 py-1.5 rounded-full glass-panel text-xs text-[#C8D5EC] pointer-events-none">
            {listening
              ? "Escuchando tu voz…"
              : orbState.hablando
              ? "Atenea está hablando…"
              : "Avatar 3D activo solo mientras estás en esta vista"}
          </div>
        </div>

        {showChat && (
          <div className="flex-1 min-w-0 min-h-0">
            <ChatView
              orbState={orbState}
              gameMode={gameMode}
              immersiveMode
              chatAudioEnabled={chatAudioEnabled}
              pttMode={pttMode}
              onToast={onToast}
              onGeneratingChange={onGeneratingChange}
              onListeningChange={onListeningChange}
              onOpenVisor3D={onOpenVisor3D}
              viewRef={chatRef}
            />
          </div>
        )}
      </div>
    </div>
  );
};
