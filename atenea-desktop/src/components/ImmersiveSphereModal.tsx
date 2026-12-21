import React, { useEffect, useState } from "react";
import { ArrowLeft, Maximize2, Minimize2, MessageSquare, Sparkles } from "lucide-react";
import { getCurrentWindow } from "@tauri-apps/api/window";
import type { OrbState } from "../lib/types";
import { resolverPaletaEmocion } from "../lib/emotions";
import { AteneaOrb } from "./ui/AteneaOrb";
import { ChatView, type ChatViewHandle } from "./chat/ChatView";

interface ImmersiveSphereModalProps {
  open: boolean;
  orbState: OrbState;
  gameMode: boolean;
  listening: boolean;
  rms: number;
  chatAudioEnabled: boolean;
  onClose: () => void;
  onSelectEmotion: (emocion: string, duracion: number) => void;
  onToggleOverlay3D: () => void;
  onToast: (text: string, level?: "info" | "ok" | "warn" | "error") => void;
  onGeneratingChange: (g: boolean) => void;
  onListeningChange: (l: boolean, r: number) => void;
  onOpenVisor3D: (ruta: string) => void;
  chatRef: React.MutableRefObject<ChatViewHandle | null>;
}

export const ImmersiveSphereModal: React.FC<ImmersiveSphereModalProps> = ({
  open,
  orbState,
  gameMode,
  listening,
  rms,
  chatAudioEnabled,
  onClose,
  onSelectEmotion,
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

  if (!open) return null;
  const pal = resolverPaletaEmocion(
    listening ? "escuchando" : orbState.emocion,
    orbState.color
  );

  return (
    <div className="fixed inset-0 z-[170] bg-[#070B16]/95 backdrop-blur-3xl flex flex-col animate-view-in">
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
            className="btn-glass px-3 py-1.5 rounded-xl text-xs font-medium flex items-center gap-1.5 cursor-pointer"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            Volver
          </button>
          <span className="inline-flex items-center gap-2 px-3 py-1 rounded-full glass-panel text-xs">
            <span
              className="pulse-dot"
              style={{ background: pal.primary, color: pal.primary }}
            />
            <span className="font-medium text-white">
              {orbState.etiqueta || pal.label}
            </span>
          </span>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onToggleOverlay3D}
            className="btn-glass px-3 py-1.5 rounded-xl text-xs font-medium flex items-center gap-1.5 cursor-pointer"
          >
            <Sparkles className="w-3.5 h-3.5 text-sky-300" />
            Overlay 3D
          </button>
          <button
            type="button"
            onClick={() => setShowChat((v) => !v)}
            className={`px-3 py-1.5 rounded-xl text-xs font-medium flex items-center gap-1.5 cursor-pointer ${
              showChat ? "btn-primary-glass" : "btn-glass"
            }`}
          >
            <MessageSquare className="w-3.5 h-3.5" />
            Chat
          </button>
          <button
            type="button"
            onClick={toggleFullscreen}
            title="Pantalla completa (F11)"
            className="btn-glass p-2 rounded-xl cursor-pointer"
          >
            {fullscreen ? (
              <Minimize2 className="w-3.5 h-3.5" />
            ) : (
              <Maximize2 className="w-3.5 h-3.5" />
            )}
          </button>
        </div>
      </div>

      {/* Split Orb + Chat */}
      <div className="flex-1 flex min-h-0">
        <div
          className={`${
            showChat ? "w-80 lg:w-96 border-r border-white/10" : "flex-1"
          } flex flex-col items-center justify-center p-6 gap-5`}
        >
          <AteneaOrb
            size={showChat ? 176 : 240}
            emocion={orbState.emocion}
            colorOverride={orbState.color}
            hablando={orbState.hablando}
            escuchando={listening}
            rms={rms}
            gameMode={gameMode}
            onSelectEmotion={onSelectEmotion}
            onClick={() => chatRef.current?.toggleMic()}
            title="Clic: hablar · Clic derecho: cambiar emoción"
          />
          <div className="text-center space-y-1">
            <div className="text-lg font-semibold shiny-text">Atenea</div>
            <div className="text-xs text-[#9FB0CE]">
              {listening
                ? "Escuchando tu voz…"
                : orbState.hablando
                ? "Hablando…"
                : "Pulsa el orbe para hablar o escribe a la derecha"}
            </div>
          </div>
        </div>

        {showChat && (
          <div className="flex-1 min-w-0 min-h-0">
            <ChatView
              orbState={orbState}
              gameMode={gameMode}
              immersiveMode
              chatAudioEnabled={chatAudioEnabled}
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
