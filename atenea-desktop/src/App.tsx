import React, { useCallback, useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import {
  AlertTriangle,
  Bell,
  FileText,
  MessageSquare,
  Monitor,
  PanelLeftClose,
  PanelLeftOpen,
  Power,
  Settings,
  Smartphone,
  Sparkles,
  X,
  Zap,
} from "lucide-react";
import { api, initApiConfig } from "./lib/api";
import { resolverPaletaEmocion } from "./lib/emotions";
import {
  PERFILES_CEREBRO_DEFAULT,
  type BootLoadState,
  type CrashNotice,
  type ModelState,
  type OrbState,
  type SectionId,
  type ToastMessage,
} from "./lib/types";
import { ChatView, type ChatViewHandle } from "./components/chat/ChatView";
import { ConfigView } from "./components/config/ConfigView";
import { ImmersiveSphereModal } from "./components/ImmersiveSphereModal";
import { AteneaOrb } from "./components/ui/AteneaOrb";
import { spawnClickSpark } from "./components/ui/ClickSpark";
import { ErrorBoundary } from "./components/ui/ErrorBoundary";
import {
  AteneaPermissionModal,
  ModeSwitchModal,
  SplashOverlay,
  ToastStack,
  Visor3DModal,
  type ModeSwitchState,
} from "./components/ui/Modals";
import { WheelSafeSelect } from "./components/ui/WheelSafeInputs";
import { DevicesView } from "./components/views/DevicesView";
import { NotesView } from "./components/views/NotesView";
import { ObsView } from "./components/views/ObsView";
import { RemindersView } from "./components/views/RemindersView";
import { RoutinesView } from "./components/views/RoutinesView";

const NAV_ITEMS: Array<{
  id: SectionId;
  label: string;
  Icon: React.FC<{ className?: string }>;
}> = [
  { id: "chat", label: "Chat", Icon: MessageSquare },
  { id: "obs", label: "Overlays / OBS", Icon: Monitor },
  { id: "devices", label: "Dispositivos", Icon: Smartphone },
  { id: "reminders", label: "Recordatorios", Icon: Bell },
  { id: "routines", label: "Rutinas", Icon: Zap },
  { id: "notes", label: "Notas", Icon: FileText },
  { id: "config", label: "Configuración", Icon: Settings },
];

export default function App() {
  const [section, setSection] = useState<SectionId>("chat");
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);

  // Live backend states
  const [orbState, setOrbState] = useState<OrbState>({
    emocion: "serena",
    etiqueta: "Serena",
    conectado: false,
  });
  const [modelState, setModelState] = useState<ModelState>({
    perfil_nombre: "Normal",
    modo_juego: false,
    servidor_listo: true,
  });
  const [generating, setGenerating] = useState(false);
  const [listening, setListening] = useState(false);
  const [micRms, setMicRms] = useState(0);
  const [chatAudioEnabled, setChatAudioEnabled] = useState(false);
  const [pttMode, setPttMode] = useState<"hold" | "toggle">("hold");
  const [minimizeOnClose, setMinimizeOnClose] = useState(true);

  // Splash & Crash notice
  const [splashVisible, setSplashVisible] = useState(true);
  const [bootState, setBootState] = useState<BootLoadState>({
    porcentaje: 15,
    listo: false,
    mensaje: "Conectando con Atenea…",
  });
  const [crashNotice, setCrashNotice] = useState<CrashNotice | null>(null);

  // Global modals & overlays
  const [immersiveOpen, setImmersiveOpen] = useState(false);
  const [visor3D, setVisor3D] = useState<{ ruta: string; id?: string } | null>(null);
  const [modeSwitch, setModeSwitch] = useState<ModeSwitchState>({
    open: false,
    targetMode: "Normal",
    progress: 10,
    status: "Aplicando perfil…",
  });
  const [pendingPrompt, setPendingPrompt] = useState<string | null>(null);
  const [toasts, setToasts] = useState<ToastMessage[]>([]);

  const chatRef = useRef<ChatViewHandle | null>(null);
  const immersiveChatRef = useRef<ChatViewHandle | null>(null);
  const immersiveOpenRef = useRef(false);
  immersiveOpenRef.current = immersiveOpen;
  const lastPttRef = useRef<string>("");
  const lastVisorIdRef = useRef<string>("");
  const minimizeOnCloseRef = useRef(true);
  minimizeOnCloseRef.current = minimizeOnClose;

  const pushToast = useCallback(
    (text: string, level: "info" | "ok" | "warn" | "error" = "info") => {
      const id = Date.now() + Math.random();
      setToasts((prev) => [...prev.slice(-3), { id, text, level }]);
      setTimeout(() => {
        setToasts((prev) => prev.filter((t) => t.id !== id));
      }, 3400);
    },
    []
  );

  const [uiReady, setUiReady] = useState(false);

  // Reveal native Tauri window ONLY after first dark Spatial Glass frame paints (zero white flash)
  useEffect(() => {
    const raf1 = requestAnimationFrame(() => {
      setUiReady(true);
      requestAnimationFrame(() => {
        invoke("main_window_ready").catch(() => {});
      });
    });
    return () => cancelAnimationFrame(raf1);
  }, []);

  // Apply saved UI scale preference (auto / compact / normal / large)
  useEffect(() => {
    try {
      const saved = localStorage.getItem("atenea_ui_scale") || "auto";
      if (saved === "auto") {
        document.documentElement.removeAttribute("data-ui-scale");
      } else {
        document.documentElement.setAttribute("data-ui-scale", saved);
      }
    } catch {
      // ignore
    }
  }, []);

  // Toggle body.game-mode class for reduced motion
  const gameMode = Boolean(modelState.modo_juego);
  useEffect(() => {
    document.body.classList.toggle("game-mode", gameMode);
  }, [gameMode]);

  // Emotion-reactive Ambient Aurora colors
  const activeEmotion = listening
    ? "escuchando"
    : generating
    ? "generando"
    : orbState.emocion;
  const pal = resolverPaletaEmocion(activeEmotion, orbState.color);

  useEffect(() => {
    document.documentElement.style.setProperty(
      "--aurora-primary",
      `${pal.primary}40`
    );
    document.documentElement.style.setProperty(
      "--aurora-secondary",
      `${pal.secondary}38`
    );
  }, [pal.primary, pal.secondary]);

  // Register PTT shortcut in Tauri Rust layer
  const syncPttShortcut = useCallback(async (hotkey: string) => {
    const clean = (hotkey || "ctrl+space").trim();
    if (!clean || clean === lastPttRef.current) return;
    lastPttRef.current = clean;
    try {
      await invoke("register_ptt_shortcut", { hotkey: clean });
    } catch {
      // ignore if outside Tauri or hotkey conflict
    }
  }, []);

  // Quit app helper
  const quitApp = useCallback(async (freeMemory = false) => {
    try {
      await api.vozDetener().catch(() => {});
      await api.salirServidor().catch(() => {});
      await invoke("quit_app", { freeMemory });
    } catch {
      window.close();
    }
  }, []);

  // Boot splash polling + crash recovery notice check
  useEffect(() => {
    let alive = true;
    let attempts = 0;

    const bootPoll = async () => {
      await initApiConfig();
      while (alive && attempts < 180) {
        attempts++;
        try {
          const st = await api.estadoCarga();
          if (!alive) return;
          const capped = st.listo ? 100 : Math.min(88, Math.max(15, st.porcentaje || 30));
          setBootState({
            porcentaje: capped,
            listo: Boolean(st.listo),
            mensaje: st.mensaje || "Cargando Atenea…",
          });
          if (st.listo && (st.porcentaje ?? 100) >= 100) {
            setTimeout(() => {
              if (alive) setSplashVisible(false);
            }, 220);
            break;
          }
        } catch {
          // Backend still starting up
        }
        await new Promise((r) => setTimeout(r, 450));
      }
      if (alive) setSplashVisible(false);

      // Check crash notice once ready — show it ONCE and consume immediately so it never repeats
      try {
        const cn = await api.cierreEstado();
        if (alive && cn.hubo_cierre_inesperado) {
          setCrashNotice(cn);
          api.cierreDescartar().catch(() => {});
        }
      } catch {
        // ignore
      }

      // Sync initial config (PTT, audio in chat, close-to-tray)
      try {
        const cfg = await api.obtenerConfiguracion();
        const voz = (cfg.voz?.voz || cfg.voz || {}) as Record<string, unknown>;
        if (voz.push_to_talk_tecla) syncPttShortcut(String(voz.push_to_talk_tecla));
        if (voz.push_to_talk_modo === "toggle" || voz.push_to_talk_modo === "hold") {
          setPttMode(voz.push_to_talk_modo);
        }
        setChatAudioEnabled(Boolean(voz.chat_reproducir_audio));
        setMinimizeOnClose(cfg.sistema?.minimizar_al_cerrar !== false);
      } catch {
        // ignore
      }
    };

    bootPoll();
    return () => {
      alive = false;
    };
  }, [syncPttShortcut]);

  // Listen to Tauri Rust events (PTT hotkey, close-to-tray, tray actions)
  useEffect(() => {
    const unlisteners: Array<() => void> = [];
    (async () => {
      try {
        unlisteners.push(
          await listen<boolean>("ptt-state", (ev) => {
            const pressed = Boolean(ev.payload);
            const activeHandle = immersiveOpenRef.current
              ? immersiveChatRef.current || chatRef.current
              : chatRef.current;
            if (pressed) {
              activeHandle?.onPttPress();
            } else {
              activeHandle?.onPttRelease();
            }
          })
        );
        unlisteners.push(
          await listen("ptt-triggered", () => {
            const activeHandle = immersiveOpenRef.current
              ? immersiveChatRef.current || chatRef.current
              : chatRef.current;
            activeHandle?.toggleMic();
          })
        );
        unlisteners.push(
          await listen("window-close-requested", async () => {
            await api.vozDetener().catch(() => {});
            if (minimizeOnCloseRef.current) {
              await invoke("hide_to_tray").catch(() => {});
            } else {
              await quitApp(false);
            }
          })
        );
        unlisteners.push(
          await listen<boolean>("tray-quit-requested", (ev) => {
            quitApp(Boolean(ev.payload));
          })
        );
        unlisteners.push(
          await listen("tray-toggle-overlay", () => {
            api
              .overlayDesktopToggle()
              .then((r) => pushToast(r.mensaje || "Overlay 3D actualizado", "ok"))
              .catch(() => {});
          })
        );
        unlisteners.push(
          await listen<string>("navigate-section", (ev) => {
            const target = ev.payload as SectionId;
            if (NAV_ITEMS.some((i) => i.id === target)) {
              setSection(target);
            }
          })
        );
      } catch {
        // Not running inside Tauri shell (plain Vite dev)
      }
    })();

    return () => {
      unlisteners.forEach((u) => u());
    };
  }, [pushToast, quitApp]);

  // Main 600ms live status poller (Orb + Model + every 8th tick Config sync)
  useEffect(() => {
    let tickCount = 0;
    const id = setInterval(async () => {
      tickCount++;
      try {
        const [orb, mod] = await Promise.all([
          api.orbeEstado(),
          api.modeloEstado(),
        ]);
        setOrbState({ ...orb, conectado: true });
        setModelState(mod);
      } catch {
        setOrbState((prev) => ({ ...prev, conectado: false }));
      }

      if (tickCount % 8 === 0) {
        try {
          const cfg = await api.obtenerConfiguracion();
          const voz = (cfg.voz?.voz || cfg.voz || {}) as Record<string, unknown>;
          if (voz.push_to_talk_tecla) syncPttShortcut(String(voz.push_to_talk_tecla));
          setChatAudioEnabled(Boolean(voz.chat_reproducir_audio));
          setMinimizeOnClose(cfg.sistema?.minimizar_al_cerrar !== false);
        } catch {
          // ignore
        }
      }
    }, 600);
    return () => clearInterval(id);
  }, [syncPttShortcut]);

  // 700ms 3D Viewer cross-process IPC poller
  useEffect(() => {
    const id = setInterval(async () => {
      try {
        const res = await api.visor3dSolicitud();
        const sol = res.solicitud;
        if (sol && sol.id && sol.ruta && sol.id !== lastVisorIdRef.current) {
          lastVisorIdRef.current = sol.id;
          setVisor3D({ ruta: sol.ruta, id: sol.id });
        }
      } catch {
        // ignore
      }
    }, 700);
    return () => clearInterval(id);
  }, []);

  // Keyboard shortcuts (Esc)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        if (visor3D) setVisor3D(null);
        else if (!immersiveOpen) chatRef.current?.exitMultiSelect();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [immersiveOpen, visor3D]);

  const handleSelectEmotion = async (emocion: string, duracion: number) => {
    try {
      const updated = await api.setOrbeEstado(emocion, duracion);
      setOrbState({ ...updated, conectado: true });
      pushToast(
        duracion === 0
          ? "Emoción del Orbe en automático"
          : `Emoción fijada: ${resolverPaletaEmocion(emocion).label}`,
        "ok"
      );
    } catch (err) {
      pushToast((err as Error).message, "error");
    }
  };

  // Switch Qwen4 brain profile cleanly with live progress modal
  const applyBrainProfile = async (
    profileName: string,
    explicitValues?: Record<string, unknown>
  ) => {
    setModeSwitch({
      open: true,
      targetMode: profileName,
      progress: 18,
      status: "Guardando perfil y preparando motor…",
    });

    try {
      let payload = explicitValues;
      if (!payload) {
        const cfg = await api.obtenerConfiguracion();
        const saved = cfg.perfiles_cerebro?.[profileName] || {};
        const defaults = PERFILES_CEREBRO_DEFAULT[profileName] || {};
        payload = { ...(cfg.cerebro || {}), ...defaults, ...saved, perfil: profileName };
      }

      const res = await api.guardarCerebro(payload);
      if (!res.servidor_listo) {
        for (let i = 0; i < 90; i++) {
          await new Promise((r) => setTimeout(r, 400));
          const st = await api.estadoCarga().catch(() => null);
          const pct = Math.min(88, Math.max(25, st?.porcentaje || 25 + i));
          setModeSwitch({
            open: true,
            targetMode: profileName,
            progress: pct,
            status: st?.mensaje || "Reiniciando motor Qwen4…",
          });
          if (st?.listo) break;
        }
      }

      setModeSwitch({
        open: true,
        targetMode: profileName,
        progress: 100,
        status:
          profileName === "Razonamiento Máximo"
            ? "Modo activo (solo chat, voz pausada)"
            : "Motor listo para responder",
        done: true,
      });
      pushToast(
        profileName === "Razonamiento Máximo"
          ? `Perfil cambiado a ${profileName} (solo chat, voz pausada)`
          : `Perfil cambiado a ${profileName}`,
        "ok"
      );
      setTimeout(() => {
        setModeSwitch((m) => ({ ...m, open: false }));
      }, 1300);
    } catch (err) {
      setModeSwitch({
        open: true,
        targetMode: profileName,
        progress: 100,
        status: (err as Error).message,
        error: true,
      });
      setTimeout(() => {
        setModeSwitch((m) => ({ ...m, open: false }));
      }, 2200);
    }
  };

  const activeNavIdx = Math.max(
    0,
    NAV_ITEMS.findIndex((i) => i.id === section)
  );
  const currentSectionLabel =
    NAV_ITEMS.find((i) => i.id === section)?.label || "Atenea";

  return (
    <div
      style={{
        opacity: uiReady ? 1 : 0,
        transform: uiReady ? "scale(1)" : "scale(0.988)",
        transition: "opacity 280ms cubic-bezier(0.16, 1, 0.3, 1), transform 300ms cubic-bezier(0.16, 1, 0.3, 1)",
      }}
      className="w-full h-full flex flex-col relative overflow-hidden bg-[#070B16] text-[#F8FAFC]"
    >
      {/* Emotion-Reactive Spatial Glass Ambient Aurora & DotGrid */}
      <div className="aurora-stage">
        <div className="aurora-blob aurora-blob-a" />
        <div className="aurora-blob aurora-blob-b" />
        <div className="aurora-blob aurora-blob-c" />
      </div>
      <div className="dot-grid-bg" />

      {/* Topbar */}
      <header className="relative z-20 h-[3.6rem] shrink-0 glass-topbar px-4 flex items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <button
            type="button"
            onClick={() => setSidebarCollapsed((v) => !v)}
            title={sidebarCollapsed ? "Expandir menú" : "Compactar menú"}
            className="btn-glass p-2 rounded-xl text-[#B9C6E0] cursor-pointer"
          >
            {sidebarCollapsed ? (
              <PanelLeftOpen className="w-4 h-4" />
            ) : (
              <PanelLeftClose className="w-4 h-4" />
            )}
          </button>

          <AteneaOrb
            size={40}
            emocion={activeEmotion}
            colorOverride={orbState.color}
            hablando={orbState.hablando}
            escuchando={listening}
            rms={micRms}
            gameMode={gameMode}
            onClick={() => setImmersiveOpen(true)}
            onSelectEmotion={handleSelectEmotion}
          />

          <div className="flex items-center gap-2.5 min-w-0">
            <span className="font-semibold text-base text-white truncate">
              {currentSectionLabel}
            </span>
            <span
              className="hidden sm:inline-flex items-center gap-1.5 px-3 py-1 rounded-full glass-panel text-xs text-[#DCE7FB]"
              title="Estado emocional actual de Atenea"
            >
              <span
                className="pulse-dot"
                style={{
                  background: orbState.conectado ? pal.primary : "#64748B",
                  color: orbState.conectado ? pal.primary : "#64748B",
                }}
              />
              <span>
                {!orbState.conectado
                  ? "Orbe: sin conexión"
                  : generating
                  ? "Pensando…"
                  : orbState.etiqueta || pal.label}
              </span>
            </span>
          </div>
        </div>

        <div className="flex items-center gap-2.5">
          {/* Model Profile Switcher (wheel-safe!) */}
          <div className="w-52 hidden md:block">
            <WheelSafeSelect
              value={modelState.perfil_nombre || "Normal"}
              onChange={(val) => applyBrainProfile(val)}
              options={[
                { value: "Normal", label: "Normal" },
                { value: "Modo Juego", label: "Modo Juego" },
                { value: "Razonamiento Máximo", label: "Razonamiento Máximo" },
              ]}
              className="!py-1.5 !text-xs"
            />
          </div>

          {/* Native 3D Overlay Toggle */}
          <button
            type="button"
            onClick={async (e) => {
              spawnClickSpark(e.clientX, e.clientY);
              try {
                const res = await api.overlayDesktopToggle();
                pushToast(res.mensaje || "Overlay 3D actualizado", "ok");
              } catch (err) {
                pushToast((err as Error).message, "error");
              }
            }}
            className="btn-glass px-3.5 py-2 rounded-xl text-xs font-medium flex items-center gap-1.5 text-sky-200 border-sky-300/25 cursor-pointer"
            title="Mostrar u ocultar overlay 3D en el escritorio (Ctrl+Shift+A)"
          >
            <Sparkles className="w-4 h-4 text-sky-300" />
            <span className="hidden sm:inline">Overlay 3D</span>
          </button>

          {/* Quit button */}
          <button
            type="button"
            onClick={() => quitApp(false)}
            title="Salir de Atenea"
            className="btn-glass px-3 py-2 rounded-xl text-xs text-[#9FB0CE] hover:text-rose-300 flex items-center gap-1.5 cursor-pointer"
          >
            <Power className="w-4 h-4" />
            <span className="hidden lg:inline">Salir</span>
          </button>
        </div>
      </header>

      {/* Crash Recovery Banner (if previous session ended unexpectedly) */}
      {crashNotice && (
        <div className="relative z-20 px-5 py-2.5 bg-amber-500/15 border-b border-amber-400/35 flex flex-wrap items-center justify-between gap-3 text-xs text-amber-100">
          <div className="flex items-center gap-2 min-w-0">
            <AlertTriangle className="w-4 h-4 text-amber-300 shrink-0" />
            <span className="truncate">
              Se detectó un cierre inesperado anterior
              {crashNotice.momento ? ` (${crashNotice.momento})` : ""}.
              {crashNotice.fallos?.[0] ? ` Último registro: ${crashNotice.fallos[0]}` : ""}
            </span>
          </div>
          <button
            type="button"
            onClick={() => {
              setCrashNotice(null);
              api.cierreDescartar().catch(() => {});
            }}
            className="p-1 rounded-lg hover:bg-white/10 text-amber-200 cursor-pointer"
            title="Descartar aviso"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {/* Main Shell: Sidebar (Style 4 Degradado Aurora 3D) + Active View */}
      <div className="relative z-10 flex-1 flex min-h-0">
        <aside
          className={`${
            sidebarCollapsed ? "w-[4.5rem]" : "w-[14.5rem]"
          } shrink-0 glass-sidebar p-3 flex flex-col justify-between transition-[width] duration-200`}
        >
          {/* Navigation List with Style 4 Gliding Aurora 3D pill */}
          <nav className="relative space-y-1.5">
            <div
              className="nav-glider-aurora"
              style={{ transform: `translateY(calc(${activeNavIdx} * 3.025rem))` }}
            />
            {NAV_ITEMS.map(({ id, label, Icon }) => {
              const active = section === id;
              return (
                <button
                  key={id}
                  type="button"
                  title={sidebarCollapsed ? label : undefined}
                  onClick={(e) => {
                    spawnClickSpark(e.clientX, e.clientY);
                    setSection(id);
                  }}
                  className={`nav-item-aurora w-full flex items-center ${
                    sidebarCollapsed ? "justify-center px-0" : "gap-3 px-3.5"
                  } text-sm cursor-pointer ${active ? "is-active" : ""}`}
                >
                  <Icon className="w-[1.1rem] h-[1.1rem] shrink-0" />
                  {!sidebarCollapsed && <span className="truncate">{label}</span>}
                </button>
              );
            })}
          </nav>

          {/* Clean User Footer (NO technical jargon!) */}
          <div
            className={`flex items-center ${
              sidebarCollapsed ? "justify-center p-2" : "gap-2.5 px-3 py-2.5"
            } rounded-2xl bg-white/[0.05] border border-white/10`}
          >
            <div className="w-8 h-8 rounded-full flex items-center justify-center text-xs font-semibold text-white bg-gradient-to-br from-sky-400/40 to-purple-500/40 border border-white/25 shrink-0">
              IS
            </div>
            {!sidebarCollapsed && (
              <div className="min-w-0 flex-1">
                <div className="text-xs font-semibold text-white truncate">
                  Israel
                </div>
                <div className="flex items-center gap-1.5 text-[11px] text-[#9FB0CE]">
                  <span
                    className={`w-1.5 h-1.5 rounded-full ${
                      orbState.conectado
                        ? "bg-emerald-400 shadow-[0_0_6px_#34D399]"
                        : "bg-slate-500"
                    }`}
                  />
                  <span>{orbState.conectado ? "En línea" : "Conectando…"}</span>
                </div>
              </div>
            )}
          </div>
        </aside>

        {/* Active Section Viewport (Chat kept mounted to preserve live generation & mic!) */}
        <main className="flex-1 min-w-0 min-h-0 relative">
          <ErrorBoundary resetKey={section}>
            <div className={section === "chat" ? "h-full" : "hidden"}>
              <ChatView
                orbState={orbState}
                gameMode={gameMode}
                chatAudioEnabled={chatAudioEnabled}
                pttMode={pttMode}
                pendingPrompt={pendingPrompt}
                onPendingPromptConsumed={() => setPendingPrompt(null)}
                onToast={pushToast}
                onGeneratingChange={setGenerating}
                onListeningChange={(l, r) => {
                  setListening(l);
                  setMicRms(r);
                }}
                onOpenVisor3D={(ruta) => setVisor3D({ ruta })}
                viewRef={chatRef}
              />
            </div>

            {section === "obs" && (
              <ObsView
                orbState={orbState}
                gameMode={gameMode}
                onSelectEmotion={handleSelectEmotion}
                onToast={pushToast}
              />
            )}

            {section === "devices" && <DevicesView onToast={pushToast} />}

            {section === "reminders" && <RemindersView onToast={pushToast} />}

            {section === "routines" && (
              <RoutinesView
                onExecuteRoutine={(frase) => {
                  setSection("chat");
                  setPendingPrompt(frase);
                }}
              />
            )}

            {section === "notes" && <NotesView onToast={pushToast} />}

            {section === "config" && (
              <ConfigView
                onToast={pushToast}
                onPttHotkeyChanged={syncPttShortcut}
                onChatAudioChanged={setChatAudioEnabled}
                onApplyBrainProfile={applyBrainProfile}
                onQuitApp={quitApp}
              />
            )}
          </ErrorBoundary>
        </main>
      </div>

      {/* Global Modals & Overlays */}
      <ImmersiveSphereModal
        open={immersiveOpen}
        orbState={orbState}
        gameMode={gameMode}
        listening={listening}
        rms={micRms}
        chatAudioEnabled={chatAudioEnabled}
        pttMode={pttMode}
        onClose={() => setImmersiveOpen(false)}
        onSelectEmotion={handleSelectEmotion}
        onToggleOverlay3D={async () => {
          try {
            const res = await api.overlayDesktopToggle();
            pushToast(res.mensaje || "Overlay 3D actualizado", "ok");
          } catch (err) {
            pushToast((err as Error).message, "error");
          }
        }}
        onToast={pushToast}
        onGeneratingChange={setGenerating}
        onListeningChange={(l, r) => {
          setListening(l);
          setMicRms(r);
        }}
        onOpenVisor3D={(ruta) => setVisor3D({ ruta })}
        chatRef={immersiveChatRef}
      />

      <Visor3DModal
        ruta={visor3D?.ruta || null}
        solicitudId={visor3D?.id || null}
        onClose={() => setVisor3D(null)}
      />

      <ModeSwitchModal state={modeSwitch} />
      <AteneaPermissionModal />
      <SplashOverlay state={bootState} visible={splashVisible} />
      <ToastStack
        toasts={toasts}
        onDismiss={(id) => setToasts((prev) => prev.filter((t) => t.id !== id))}
      />
    </div>
  );
}
