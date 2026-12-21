import React, { useCallback, useEffect, useRef, useState } from "react";
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import {
  AppWindow,
  Camera,
  ChevronDown,
  ChevronRight,
  Eye,
  EyeOff,
  Gamepad2,
  Headphones,
  Lock,
  MessageSquare,
  Mic,
  MicOff,
  Monitor,
  Palette,
  PhoneCall,
  PhoneOff,
  Pin,
  PinOff,
  Radio,
  RefreshCw,
  Settings,
  Sliders,
  Sparkles,
  Square,
  Tv,
  Video,
  Volume2,
  VolumeX,
} from "lucide-react";
import { api, initApiConfig } from "../../lib/api";
import { resolverPaletaEmocion } from "../../lib/emotions";
import type { ModelState, ObsState, OrbState } from "../../lib/types";
import { AteneaOrb } from "../ui/AteneaOrb";

type DockTheme = "spatial" | "bloom" | "morado";
type SubpanelId = "none" | "vision" | "obs" | "ajustes" | "overlay_cfg";

interface MonitorInfo {
  indice?: number;
  nombre?: string;
  ancho?: number;
  alto?: number;
  principal?: boolean;
}

const VoiceWave9: React.FC<{ active: boolean; recording: boolean; gameMode: boolean }> = ({
  active,
  recording,
  gameMode,
}) => {
  const [phase, setPhase] = useState(0);

  useEffect(() => {
    const shouldRun = active || recording || !gameMode;
    if (!shouldRun) return;
    const ms = active || recording ? 45 : 140;
    const id = setInterval(() => setPhase((p) => p + 0.35), ms);
    return () => clearInterval(id);
  }, [active, recording, gameMode]);

  const bars = 9;
  return (
    <div className="flex items-center gap-[3px] h-5 px-1" aria-hidden="true">
      {Array.from({ length: bars }).map((_, i) => {
        const h =
          active || recording
            ? 5 +
              15 *
                Math.abs(
                  Math.sin(phase * 1.9 + i * 0.85) * 0.65 +
                    Math.cos(phase * 1.1 + i * 1.2) * 0.35
                )
            : 4 + 4 * Math.abs(Math.sin(phase * 0.6 + i * 0.5));
        const bg = recording
          ? "linear-gradient(180deg, #FDA4AF, #EF4444)"
          : active
          ? "linear-gradient(180deg, #7DD3FC, #34D399)"
          : "linear-gradient(180deg, #818CF8, #38BDF8)";
        return (
          <span
            key={i}
            style={{
              width: "3.5px",
              height: `${Math.round(h)}px`,
              background: bg,
              borderRadius: "99px",
              transition: "height 60ms linear",
            }}
          />
        );
      })}
    </div>
  );
};

/* Liquid Dynamic Island Accordion (smooth height + scale + blur-in) */
const LiquidCollapse: React.FC<{
  open: boolean;
  children: React.ReactNode;
}> = ({ open, children }) => (
  <div
    style={{
      display: "grid",
      gridTemplateRows: open ? "1fr" : "0fr",
      transition: open
        ? "grid-template-rows 300ms cubic-bezier(0.16, 1, 0.3, 1)"
        : "grid-template-rows 210ms cubic-bezier(0.4, 0, 0.2, 1)",
    }}
  >
    <div className="overflow-hidden">
      <div
        style={{
          opacity: open ? 1 : 0,
          transform: open
            ? "translate3d(0, 0, 0) scale(1)"
            : "translate3d(0, -10px, 0) scale(0.96)",
          filter: open ? "blur(0px)" : "blur(5px)",
          transition: open
            ? "opacity 240ms ease-out 40ms, transform 300ms cubic-bezier(0.16, 1, 0.3, 1), filter 240ms ease-out"
            : "opacity 140ms ease-in, transform 180ms ease-in, filter 140ms ease-in",
          transformOrigin: "50% 0%",
          pointerEvents: open ? "auto" : "none",
        }}
      >
        {children}
      </div>
    </div>
  </div>
);

export const TopDockView: React.FC = () => {
  const containerRef = useRef<HTMLDivElement>(null);

  const [dockVisible, setDockVisible] = useState(true);
  const [pttLive, setPttLive] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [subpanel, setSubpanel] = useState<SubpanelId>("none");
  const [dockTheme, setDockTheme] = useState<DockTheme>(() => {
    try {
      const saved = localStorage.getItem("atenea_dock_theme") as DockTheme | null;
      return saved && ["spatial", "bloom", "morado"].includes(saved)
        ? saved
        : "spatial";
    } catch {
      return "spatial";
    }
  });

  // Live states
  const [orb, setOrb] = useState<OrbState>({ emocion: "serena", etiqueta: "Serena" });
  const [model, setModel] = useState<ModelState>({ perfil_nombre: "Normal", modo_juego: false });
  const [pttEnabled, setPttEnabled] = useState(true);
  const [volumen, setVolumen] = useState(100);
  const [lastNonZeroVol, setLastNonZeroVol] = useState(80);
  const [velocidadVoz, setVelocidadVoz] = useState(0);

  // Overlay cfg
  const [autoHide, setAutoHide] = useState(true);
  const [transparency, setTransparency] = useState(12); // 0..80%
  const [sensitivity, setSensitivity] = useState(6);
  const [blockGames, setBlockGames] = useState(true);

  // Subpanel states
  const [monitores, setMonitores] = useState<MonitorInfo[]>([]);
  const [visibles, setVisibles] = useState<number[]>([]);
  const [modoStream, setModoStream] = useState(false);
  const [comentarioAuto, setComentarioAuto] = useState(true);
  const [obs, setObs] = useState<ObsState>({});
  const [obsEsferaActiva, setObsEsferaActiva] = useState(false);
  const [obsChatActivo, setObsChatActivo] = useState(false);
  const [discord, setDiscord] = useState<{ conectado?: boolean; en_canal?: boolean; canal?: string }>({});
  const [incomingCall, setIncomingCall] = useState<{ titulo?: string; hora?: string } | null>(null);
  const [statusFlash, setStatusFlash] = useState<string>("");

  const flash = useCallback((msg: string) => {
    setStatusFlash(msg);
    setTimeout(() => setStatusFlash((cur) => (cur === msg ? "" : cur)), 2400);
  }, []);

  // Make document strictly transparent for the floating dock window + listen for smooth Rust slide open/close & PTT
  useEffect(() => {
    document.documentElement.style.background = "transparent";
    document.body.style.background = "transparent";
    document.documentElement.style.fontSize = "14px";

    const unlisteners: Array<() => void> = [];
    let pttHoldTimer: ReturnType<typeof setTimeout> | null = null;

    listen<boolean>("dock-visibility", (ev) => {
      const show = Boolean(ev.payload);
      if (show) {
        setDockVisible(false);
        requestAnimationFrame(() => {
          requestAnimationFrame(() => setDockVisible(true));
        });
      } else {
        setDockVisible(false);
      }
    })
      .then((fn) => unlisteners.push(fn))
      .catch(() => {});

    listen<boolean>("dock-ptt-state", (ev) => {
      const pressed = Boolean(ev.payload);
      if (pressed) {
        if (pttHoldTimer) clearTimeout(pttHoldTimer);
        setPttLive(true);
        setDockVisible(true);
      } else {
        // Mantener visible un momento tras soltar para ver la transcripción/respuesta
        if (pttHoldTimer) clearTimeout(pttHoldTimer);
        pttHoldTimer = setTimeout(() => setPttLive(false), 1800);
      }
    })
      .then((fn) => unlisteners.push(fn))
      .catch(() => {});

    return () => {
      if (pttHoldTimer) clearTimeout(pttHoldTimer);
      unlisteners.forEach((u) => u());
    };
  }, []);

  // Load initial config + poll live state
  const refreshAll = useCallback(async () => {
    await initApiConfig();
    try {
      const [cfg, volRes, monRes, obsRes, ovRes, discRes, devRes] = await Promise.all([
        api.obtenerConfiguracion().catch(() => null),
        api.vozVolumen().catch(() => null),
        api.visionMonitores().catch(() => null),
        api.obsEstado().catch(() => null),
        api.obsStreamOverlayEstado().catch(() => null),
        api.discordEstado().catch(() => null),
        api.dispositivosEstado().catch(() => null),
      ]);
      if (cfg) {
        const voz = (cfg.voz?.voz || cfg.voz || {}) as Record<string, unknown>;
        setPttEnabled(voz.push_to_talk !== false);
        setVelocidadVoz(Number(voz.tts_velocidad ?? 0));
        setAutoHide(voz.overlay_dock_auto_ocultar !== false);
        setSensitivity(Number(voz.overlay_sensibilidad ?? 6));
        setBlockGames(voz.overlay_bloquear_juegos !== false);
        if (typeof voz.overlay_dock_opacidad === "number") {
          setTransparency(Math.round((1 - voz.overlay_dock_opacidad) * 100));
        }
      }
      if (volRes && typeof volRes.volumen === "number") {
        setVolumen(volRes.volumen);
        if (volRes.volumen > 0) setLastNonZeroVol(volRes.volumen);
      }
      if (monRes) {
        setMonitores(monRes.monitores || []);
        setVisibles(monRes.visibles || []);
        setModoStream(Boolean(monRes.modo_stream));
        setComentarioAuto(monRes.comentario_auto !== false);
      }
      if (obsRes) setObs(obsRes);
      if (ovRes) {
        setObsEsferaActiva(Boolean(ovRes.esfera ?? ovRes.esfera_activa));
        setObsChatActivo(Boolean(ovRes.chat ?? ovRes.chat_activo));
      }
      if (discRes) setDiscord(discRes);
      if (devRes) setIncomingCall(devRes.llamada_activa || null);
    } catch {
      // silent
    }
  }, []);

  useEffect(() => {
    refreshAll();
    const slowId = setInterval(refreshAll, 4000);
    const fastId = setInterval(async () => {
      try {
        const [o, m] = await Promise.all([api.orbeEstado(), api.modeloEstado()]);
        setOrb({ ...o, conectado: true });
        setModel(m);
      } catch {
        // silent
      }
    }, 300);
    return () => {
      clearInterval(slowId);
      clearInterval(fastId);
    };
  }, [refreshAll]);

  const isListening = Boolean(orb.escuchando) || pttLive;

  // Sync Rust auto-hide behavior whenever dock state changes (including PTT/voice listening!)
  useEffect(() => {
    const keepOpen =
      expanded ||
      subpanel !== "none" ||
      Boolean(orb.hablando) ||
      isListening ||
      Boolean(incomingCall);
    invoke("dock_set_behavior", {
      enabled: true,
      autoHide,
      sensitivityPx: sensitivity,
      blockGames,
      keepOpen,
    }).catch(() => {});
  }, [expanded, subpanel, orb.hablando, isListening, incomingCall, autoHide, sensitivity, blockGames]);

  // Auto-resize the transparent Tauri dock window to match exact DOM capsule height
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const updateSize = () => {
      const rect = el.getBoundingClientRect();
      const w = expanded || subpanel !== "none" ? 448 : 420;
      const h = Math.max(58, Math.ceil(rect.height) + 12);
      invoke("dock_set_size", { width: w, height: h }).catch(() => {});
    };
    updateSize();
    const ro = new ResizeObserver(updateSize);
    ro.observe(el);
    return () => ro.disconnect();
  }, [expanded, subpanel, incomingCall, monitores.length, obs.escenas?.length, statusFlash]);

  const cycleTheme = () => {
    const order: DockTheme[] = ["spatial", "bloom", "morado"];
    const next = order[(order.indexOf(dockTheme) + 1) % order.length];
    setDockTheme(next);
    try {
      localStorage.setItem("atenea_dock_theme", next);
    } catch {
      // ignore
    }
    flash(
      next === "spatial"
        ? "Tema: Spatial Glass"
        : next === "bloom"
        ? "Tema: Negro Bloom"
        : "Tema: Morado Atenea"
    );
  };

  const handleVolumeChange = (v: number) => {
    const clamped = Math.max(0, Math.min(100, Math.round(v)));
    setVolumen(clamped);
    if (clamped > 0) setLastNonZeroVol(clamped);
    api.setVozVolumen(clamped).catch(() => {});
  };

  const toggleMute = () => {
    handleVolumeChange(volumen > 0 ? 0 : Math.max(25, lastNonZeroVol));
  };

  const handleSpeedDelta = (delta: number) => {
    const next = Math.max(-5, Math.min(5, velocidadVoz + delta));
    setVelocidadVoz(next);
    api.guardarVoz({ tts_velocidad: next }).then(() => flash(`Velocidad: ${next}`)).catch(() => {});
  };

  const toggleSub = (id: SubpanelId) => {
    setExpanded(true);
    setSubpanel((cur) => (cur === id ? "none" : id));
  };

  const alpha = Math.max(0.22, Math.min(0.96, 1 - transparency / 100));
  const capsuleStyle: React.CSSProperties =
    dockTheme === "bloom"
      ? {
          background: `rgba(11, 12, 16, ${alpha})`,
          border: "1px solid rgba(255, 255, 255, 0.14)",
          boxShadow: "0 14px 40px rgba(0,0,0,0.62), inset 0 1px 0 rgba(255,255,255,0.12)",
        }
      : dockTheme === "morado"
      ? {
          background: `rgba(22, 15, 42, ${alpha})`,
          border: "1px solid rgba(167, 139, 250, 0.36)",
          boxShadow: "0 14px 40px rgba(30,14,68,0.62), inset 0 1px 0 rgba(216,180,254,0.22)",
        }
      : {
          background: `rgba(11, 18, 38, ${alpha})`,
          border: "1px solid rgba(125, 211, 252, 0.28)",
          boxShadow: "0 16px 44px rgba(3,8,24,0.68), inset 0 1px 0 rgba(255,255,255,0.20)",
        };

  const pal = resolverPaletaEmocion(orb.emocion, orb.color);
  const gameMode = Boolean(model.modo_juego);
  const scenes = obs.escenas && obs.escenas.length ? obs.escenas.slice(0, 6) : ["Charla / Cámara", "Juego / Pantalla", "Pausa / BRB"];

  return (
    <div className="w-full pt-1.5 px-2 pb-2 select-none bg-transparent overflow-hidden">
      <div
        ref={containerRef}
        style={{
          ...capsuleStyle,
          borderColor: isListening
            ? "rgba(248, 113, 113, 0.72)"
            : (capsuleStyle.border as string | undefined),
          boxShadow: isListening
            ? "0 16px 44px rgba(239, 68, 68, 0.34), inset 0 1px 0 rgba(254, 202, 202, 0.35)"
            : capsuleStyle.boxShadow,
          transform: dockVisible
            ? "translate3d(0, 0, 0) scale(1)"
            : "translate3d(0, -112%, 0) scale(0.95)",
          opacity: dockVisible ? 1 : 0,
          transition: dockVisible
            ? "transform 240ms cubic-bezier(0.16, 1, 0.3, 1), opacity 190ms ease-out, box-shadow 220ms ease"
            : "transform 185ms cubic-bezier(0.4, 0, 0.2, 1), opacity 160ms ease-in",
          transformOrigin: "50% 0%",
          willChange: "transform, opacity",
        }}
        className="w-full rounded-b-[22px] rounded-t-[14px] backdrop-blur-2xl text-[#F8FAFC] px-3 py-2"
      >
        {/* TOP COMPACT CAPSULE STRIP */}
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <AteneaOrb
              size={30}
              emocion={isListening ? "escuchando" : orb.emocion}
              colorOverride={orb.color}
              hablando={orb.hablando}
              escuchando={isListening}
              gameMode={gameMode}
              onClick={() => invoke("dock_open_main_window", { section: "chat" }).catch(() => {})}
              onSelectEmotion={(em, dur) => {
                api.setOrbeEstado(em, dur).catch(() => {});
                flash(dur === 0 ? "Orbe automático" : `Emoción: ${em}`);
              }}
              title="Clic: abrir Atenea · Clic derecho: cambiar emoción"
            />
            <VoiceWave9 active={Boolean(orb.hablando)} recording={isListening} gameMode={gameMode} />
            <div className="min-w-0">
              <div className="text-xs font-semibold text-white truncate">
                {statusFlash ||
                  (isListening
                    ? "Escuchando…"
                    : orb.hablando
                    ? "Atenea hablando…"
                    : model.perfil_nombre || "Atenea")}
              </div>
              <div className="text-[10px] text-[#9FB0CE] truncate">
                {isListening
                  ? "Habla ahora con Atenea"
                  : visibles.length > 0
                  ? `Viendo ${visibles.length} monitor(es)`
                  : pal.label}
              </div>
            </div>
          </div>

          <div className="flex items-center gap-1 shrink-0">
            <button
              type="button"
              onClick={cycleTheme}
              title="Cambiar tema: Spatial Glass / Negro Bloom / Morado"
              className="w-7 h-7 rounded-full hover:bg-white/12 flex items-center justify-center text-[#C8D5EC] cursor-pointer transition active:scale-90"
            >
              <Palette className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              onClick={() => toggleSub("ajustes")}
              title="Ajustes rápidos de Atenea"
              className={`w-7 h-7 rounded-full flex items-center justify-center cursor-pointer transition active:scale-90 ${
                subpanel === "ajustes"
                  ? "bg-sky-400/25 text-white"
                  : "hover:bg-white/12 text-[#C8D5EC]"
              }`}
            >
              <Settings
                className="w-3.5 h-3.5"
                style={{
                  transform: subpanel === "ajustes" ? "rotate(60deg)" : "rotate(0deg)",
                  transition: "transform 280ms cubic-bezier(0.34, 1.56, 0.64, 1)",
                }}
              />
            </button>
            <button
              type="button"
              onClick={() => {
                setExpanded((v) => {
                  if (v) setSubpanel("none");
                  return !v;
                });
              }}
              title={expanded ? "Contraer dock" : "Expandir centro de control"}
              className={`w-7 h-7 rounded-full flex items-center justify-center cursor-pointer transition active:scale-90 ${
                expanded ? "bg-sky-400/22 text-sky-200" : "hover:bg-white/12 text-white"
              }`}
            >
              <ChevronDown
                className="w-4 h-4"
                style={{
                  transform: expanded ? "rotate(180deg)" : "rotate(0deg)",
                  transition: "transform 320ms cubic-bezier(0.34, 1.56, 0.64, 1)",
                }}
              />
            </button>
          </div>
        </div>

        {/* INCOMING CALL DYNAMIC BANNER */}
        {incomingCall && (
          <div className="flex items-center justify-between gap-2 px-3 py-1.5 rounded-2xl bg-emerald-500/20 border border-emerald-400/45 text-xs">
            <span className="font-semibold text-emerald-100 truncate">
              📞 {incomingCall.titulo || "Llamada entrante"}
            </span>
            <div className="flex items-center gap-1.5 shrink-0">
              <button
                type="button"
                onClick={() => {
                  api.dispositivosLlamada("contestar").catch(() => {});
                  setIncomingCall(null);
                  flash("Contestando llamada");
                }}
                className="px-2.5 py-1 rounded-xl bg-emerald-400 text-slate-950 font-semibold text-[11px] flex items-center gap-1 cursor-pointer"
              >
                <PhoneCall className="w-3 h-3" /> Contestar
              </button>
              <button
                type="button"
                onClick={() => {
                  api.dispositivosLlamada("colgar").catch(() => {});
                  setIncomingCall(null);
                  flash("Llamada colgada");
                }}
                className="px-2.5 py-1 rounded-xl bg-rose-500 text-white font-semibold text-[11px] flex items-center gap-1 cursor-pointer"
              >
                <PhoneOff className="w-3 h-3" /> Colgar
              </button>
            </div>
          </div>
        )}

        {/* EXPANDED CONTROL CENTER (Liquid Dynamic Island unfold) */}
        <LiquidCollapse open={expanded}>
          <div className="space-y-2.5 pt-2">
            {/* 2x2 Control Tiles */}
            <div className="grid grid-cols-2 gap-2">
              {/* Micrófono */}
              <button
                type="button"
                onClick={() => {
                  const next = !pttEnabled;
                  setPttEnabled(next);
                  api
                    .guardarVoz({ push_to_talk: next })
                    .then(() =>
                      flash(next ? "Micrófono en modo PTT" : "Micrófono abierto")
                    )
                    .catch(() => {});
                }}
                className={`flex items-center gap-2 px-2.5 py-2 rounded-2xl text-left cursor-pointer transition border ${
                  !pttEnabled
                    ? "bg-sky-400/25 border-sky-300/45 text-white"
                    : "bg-white/[0.06] border-white/10 text-[#E2ECFF] hover:bg-white/[0.11]"
                }`}
              >
                <span className="w-7 h-7 rounded-full bg-white/10 flex items-center justify-center shrink-0">
                  {pttEnabled ? <Mic className="w-3.5 h-3.5 text-sky-300" /> : <MicOff className="w-3.5 h-3.5 text-emerald-300" />}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="text-[11.5px] font-semibold leading-tight">Micrófono</div>
                  <div className="text-[10px] text-[#9FB0CE] truncate">
                    {pttEnabled ? "Modo tecla (PTT)" : "Escucha abierta"}
                  </div>
                </div>
              </button>

              {/* Visión */}
              <button
                type="button"
                onClick={() => toggleSub("vision")}
                className={`flex items-center gap-2 px-2.5 py-2 rounded-2xl text-left cursor-pointer transition border ${
                  visibles.length > 0 || subpanel === "vision"
                    ? "bg-emerald-400/20 border-emerald-300/45 text-white"
                    : "bg-white/[0.06] border-white/10 text-[#E2ECFF] hover:bg-white/[0.11]"
                }`}
              >
                <span className="w-7 h-7 rounded-full bg-white/10 flex items-center justify-center shrink-0">
                  {visibles.length > 0 ? (
                    <Eye className="w-3.5 h-3.5 text-emerald-300" />
                  ) : (
                    <EyeOff className="w-3.5 h-3.5 text-rose-300" />
                  )}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="text-[11.5px] font-semibold leading-tight">Visión</div>
                  <div className="text-[10px] text-[#9FB0CE] truncate">
                    {visibles.length > 0 ? `Verde (${visibles.length})` : "Oculto · Privado"}
                  </div>
                </div>
                <ChevronRight className="w-3.5 h-3.5 text-[#9FB0CE] shrink-0" />
              </button>

              {/* OBS Studio */}
              <button
                type="button"
                onClick={() => toggleSub("obs")}
                className={`flex items-center gap-2 px-2.5 py-2 rounded-2xl text-left cursor-pointer transition border ${
                  obs.conectado || subpanel === "obs"
                    ? "bg-purple-400/22 border-purple-300/45 text-white"
                    : "bg-white/[0.06] border-white/10 text-[#E2ECFF] hover:bg-white/[0.11]"
                }`}
              >
                <span className="w-7 h-7 rounded-full bg-white/10 flex items-center justify-center shrink-0">
                  <Tv className="w-3.5 h-3.5 text-purple-300" />
                </span>
                <div className="min-w-0 flex-1">
                  <div className="text-[11.5px] font-semibold leading-tight">OBS Studio</div>
                  <div className="text-[10px] text-[#9FB0CE] truncate">
                    {obs.conectado ? obs.escena_actual || "Conectado" : "Escenas y directo"}
                  </div>
                </div>
                <ChevronRight className="w-3.5 h-3.5 text-[#9FB0CE] shrink-0" />
              </button>

              {/* Discord */}
              <button
                type="button"
                onClick={() => {
                  if (discord.conectado || discord.en_canal) {
                    api
                      .discordDesconectar()
                      .then(() => {
                        setDiscord({ conectado: false, en_canal: false });
                        flash("Discord desconectado");
                      })
                      .catch(() => {});
                  } else {
                    flash("Dile por voz «métete al voice chat»");
                  }
                }}
                className={`flex items-center gap-2 px-2.5 py-2 rounded-2xl text-left cursor-pointer transition border ${
                  discord.conectado || discord.en_canal
                    ? "bg-indigo-400/25 border-indigo-300/45 text-white"
                    : "bg-white/[0.06] border-white/10 text-[#E2ECFF] hover:bg-white/[0.11]"
                }`}
              >
                <span className="w-7 h-7 rounded-full bg-white/10 flex items-center justify-center shrink-0">
                  <Headphones className="w-3.5 h-3.5 text-indigo-300" />
                </span>
                <div className="min-w-0 flex-1">
                  <div className="text-[11.5px] font-semibold leading-tight">Discord</div>
                  <div className="text-[10px] text-[#9FB0CE] truncate">
                    {discord.en_canal
                      ? discord.canal || "En canal de voz"
                      : discord.conectado
                      ? "Conectada"
                      : "Desconectada"}
                  </div>
                </div>
              </button>
            </div>

            {/* Voice Volume Slider (Bloom style) */}
            <div className="flex items-center gap-2.5 px-3 py-1.5 rounded-2xl bg-white/[0.06] border border-white/10">
              <button
                type="button"
                onClick={toggleMute}
                title="Silenciar / activar voz de Atenea"
                className="text-sky-300 hover:text-white cursor-pointer"
              >
                {volumen === 0 ? (
                  <VolumeX className="w-4 h-4 text-rose-300" />
                ) : (
                  <Volume2 className="w-4 h-4" />
                )}
              </button>
              <input
                type="range"
                min={0}
                max={100}
                value={volumen}
                onChange={(e) => handleVolumeChange(Number(e.target.value))}
                className="flex-1 accent-sky-400 h-1.5 cursor-pointer"
              />
              <span className="w-9 text-right text-[11px] font-mono tabular-nums text-white/90">
                {volumen}%
              </span>
            </div>

            {/* Bottom Circular Action Row */}
            <div className="flex items-center justify-between gap-2 px-1">
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => toggleSub("overlay_cfg")}
                  title="Configuración del overlay (transparencia, borde, fijar)"
                  className={`w-8 h-8 rounded-full flex items-center justify-center cursor-pointer transition border ${
                    subpanel === "overlay_cfg"
                      ? "bg-sky-400/25 border-sky-300/45 text-white"
                      : "bg-white/[0.07] border-white/10 text-[#C8D5EC] hover:bg-white/15"
                  }`}
                >
                  <Sliders className="w-3.5 h-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() =>
                    api
                      .visionComentarPantalla()
                      .then((r) => flash(r.mensaje || "Comentando pantalla…"))
                      .catch(() => flash("Error comentando pantalla"))
                  }
                  title="Comentar pantalla / partida ahora"
                  className="w-8 h-8 rounded-full bg-white/[0.07] border border-white/10 text-emerald-300 hover:bg-white/15 flex items-center justify-center cursor-pointer transition"
                >
                  <Sparkles className="w-3.5 h-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => invoke("dock_open_main_window", { section: "chat" }).catch(() => {})}
                  title="Abrir ventana principal de Atenea"
                  className="w-8 h-8 rounded-full bg-white/[0.07] border border-white/10 text-sky-300 hover:bg-white/15 flex items-center justify-center cursor-pointer transition"
                >
                  <AppWindow className="w-3.5 h-3.5" />
                </button>
              </div>

              <span className="text-[10.5px] text-white/45">Voz Atenea</span>

              <button
                type="button"
                onClick={() => {
                  Promise.allSettled([api.vozDetener(), api.cancelarProgreso()]).then(() =>
                    flash("Voz detenida")
                  );
                }}
                title="Parar / silenciar voz ahora"
                className="w-8 h-8 rounded-full bg-rose-500/20 border border-rose-400/40 text-rose-300 hover:bg-rose-500/35 flex items-center justify-center cursor-pointer transition"
              >
                <Square className="w-3.5 h-3.5 fill-current" />
              </button>
            </div>
          </div>
        </LiquidCollapse>

        {/* SUBPANEL 1: VISIÓN (MONITORES) */}
        <LiquidCollapse open={subpanel === "vision"}>
          <div className="mt-2 p-2.5 rounded-2xl bg-white/[0.05] border border-white/10 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-white">
                <Monitor className="w-3.5 h-3.5 text-sky-300" />
                <span>Monitores</span>
                <span
                  className={`px-2 py-0.5 rounded-full text-[10px] ${
                    visibles.length > 0
                      ? "bg-emerald-400/20 text-emerald-300"
                      : "bg-rose-400/20 text-rose-300"
                  }`}
                >
                  {visibles.length > 0 ? `Verde (${visibles.length})` : "Privado (0)"}
                </span>
              </div>
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={() =>
                    api
                      .visionMonitoresTodos(true)
                      .then((r) => {
                        setMonitores(r.monitores || monitores);
                        setVisibles(r.visibles || []);
                        flash("Todos los monitores en VERDE");
                      })
                      .catch(() => {})
                  }
                  className="px-2 py-1 rounded-lg bg-emerald-400/18 text-emerald-200 text-[10.5px] font-medium cursor-pointer hover:bg-emerald-400/30"
                >
                  Ver todos
                </button>
                <button
                  type="button"
                  onClick={() =>
                    api
                      .visionMonitoresTodos(false)
                      .then((r) => {
                        setMonitores(r.monitores || monitores);
                        setVisibles(r.visibles || []);
                        flash("Monitores en ROJO (Privado)");
                      })
                      .catch(() => {})
                  }
                  className="px-2 py-1 rounded-lg bg-rose-400/18 text-rose-200 text-[10.5px] font-medium flex items-center gap-1 cursor-pointer hover:bg-rose-400/30"
                >
                  <Lock className="w-3 h-3" /> Ocultar
                </button>
              </div>
            </div>

            <div className="flex flex-wrap gap-1.5">
              {(monitores.length ? monitores : [{ indice: 0, nombre: "Monitor 1" }]).map(
                (m, idx) => {
                  const id = m.indice ?? idx;
                  const on = visibles.includes(id);
                  return (
                    <button
                      key={id}
                      type="button"
                      onClick={() =>
                        api
                          .visionToggleMonitor(id)
                          .then((r) => {
                            setVisibles(r.visibles || []);
                            flash(
                              r.activo
                                ? `Monitor ${id + 1} en VERDE`
                                : `Monitor ${id + 1} en ROJO`
                            );
                          })
                          .catch(() => {})
                      }
                      className={`flex-1 min-w-[100px] px-2.5 py-1.5 rounded-xl text-left text-[11px] cursor-pointer transition border ${
                        on
                          ? "bg-emerald-400/20 border-emerald-400/45 text-emerald-100"
                          : "bg-rose-500/12 border-rose-400/30 text-rose-200"
                      }`}
                    >
                      <div className="font-semibold truncate">
                        Monitor {id + 1} {on ? "●" : "○"}
                      </div>
                      {m.ancho && m.alto && (
                        <div className="text-[10px] opacity-75">
                          {m.ancho}×{m.alto}
                        </div>
                      )}
                    </button>
                  );
                }
              )}
            </div>

            <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
              <button
                type="button"
                onClick={refreshAll}
                className="px-2 py-1 rounded-lg bg-white/8 hover:bg-white/15 text-[10.5px] flex items-center gap-1 cursor-pointer"
              >
                <RefreshCw className="w-3 h-3" /> Refrescar
              </button>
              <button
                type="button"
                onClick={() => {
                  const next = !modoStream;
                  setModoStream(next);
                  api.guardarVoz({ vision_modo_stream: next }).catch(() => {});
                  flash(next ? "Modo: En vivo" : "Modo: Captura");
                }}
                className="px-2 py-1 rounded-lg bg-white/8 hover:bg-white/15 text-[10.5px] flex items-center gap-1 cursor-pointer"
              >
                <Camera className="w-3 h-3 text-sky-300" />
                {modoStream ? "Modo: En vivo" : "Modo: Captura"}
              </button>
              <button
                type="button"
                onClick={() => {
                  const next = !comentarioAuto;
                  setComentarioAuto(next);
                  api.guardarVoz({ comentario_pantalla_habilitado: next }).catch(() => {});
                  flash(next ? "Auto-comentario ON" : "Auto-comentario OFF");
                }}
                className={`px-2 py-1 rounded-lg text-[10.5px] flex items-center gap-1 cursor-pointer ${
                  comentarioAuto
                    ? "bg-emerald-400/20 text-emerald-200"
                    : "bg-white/8 text-[#9FB0CE]"
                }`}
              >
                <Sparkles className="w-3 h-3" /> Auto: {comentarioAuto ? "ON" : "OFF"}
              </button>
              <button
                type="button"
                onClick={() =>
                  api
                    .visionChatLg()
                    .then((r) => flash(r.mensaje || "Leyendo Chat LG…"))
                    .catch(() => {})
                }
                className="px-2 py-1 rounded-lg bg-white/8 hover:bg-white/15 text-[10.5px] flex items-center gap-1 cursor-pointer"
              >
                <MessageSquare className="w-3 h-3 text-sky-300" /> Chat LG
              </button>
              <button
                type="button"
                onClick={() =>
                  api
                    .visionComentarPantalla()
                    .then((r) => flash(r.mensaje || "Comentando…"))
                    .catch(() => {})
                }
                className="px-2.5 py-1 rounded-lg bg-sky-400/30 hover:bg-sky-400/45 text-white font-semibold text-[10.5px] cursor-pointer"
              >
                Comentar
              </button>
            </div>
          </div>
        </LiquidCollapse>

        {/* SUBPANEL 2: OBS STUDIO */}
        <LiquidCollapse open={subpanel === "obs"}>
          <div className="mt-2 p-2.5 rounded-2xl bg-white/[0.05] border border-white/10 space-y-2">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-xs font-semibold text-white mr-1">OBS</span>
              <button
                type="button"
                onClick={() => api.obsDirecto().then((r) => flash(r.mensaje || "Directo")).catch(() => flash("OBS desconectado"))}
                className="px-2 py-1 rounded-lg bg-rose-500/20 hover:bg-rose-500/35 text-rose-200 text-[10.5px] flex items-center gap-1 cursor-pointer"
              >
                <Radio className="w-3 h-3" /> Directo
              </button>
              <button
                type="button"
                onClick={() => api.obsGrabar().then((r) => flash(r.mensaje || "Grabación")).catch(() => flash("OBS desconectado"))}
                className="px-2 py-1 rounded-lg bg-purple-400/20 hover:bg-purple-400/35 text-purple-200 text-[10.5px] flex items-center gap-1 cursor-pointer"
              >
                <Video className="w-3 h-3" /> Grabar
              </button>
              <button
                type="button"
                onClick={() => api.capturarPantalla().then((r) => flash(r.mensaje || "Captura lista")).catch(() => {})}
                className="px-2 py-1 rounded-lg bg-sky-400/20 hover:bg-sky-400/35 text-sky-200 text-[10.5px] flex items-center gap-1 cursor-pointer"
              >
                <Camera className="w-3 h-3" /> Captura
              </button>
              <button
                type="button"
                onClick={() => api.visionComentarPantalla().then((r) => flash(r.mensaje || "Comentando…")).catch(() => {})}
                className="px-2 py-1 rounded-lg bg-emerald-400/20 hover:bg-emerald-400/35 text-emerald-200 text-[10.5px] flex items-center gap-1 cursor-pointer"
              >
                <Gamepad2 className="w-3 h-3" /> Comentar
              </button>
            </div>

            <div className="flex flex-wrap gap-1.5">
              {scenes.map((sc) => (
                <button
                  key={sc}
                  type="button"
                  onClick={() =>
                    api
                      .obsEscena(sc)
                      .then(() => {
                        setObs((prev) => ({ ...prev, escena_actual: sc }));
                        flash(`Escena: ${sc}`);
                      })
                      .catch(() => flash("OBS desconectado"))
                  }
                  className={`px-2 py-1 rounded-lg text-[10.5px] cursor-pointer transition border ${
                    obs.escena_actual === sc
                      ? "bg-sky-400/25 border-sky-300/45 text-white"
                      : "bg-white/[0.06] border-white/10 text-[#C8D5EC] hover:bg-white/12"
                  }`}
                >
                  {sc}
                </button>
              ))}
            </div>

            <div className="flex items-center gap-1.5 pt-0.5 text-[10.5px]">
              <span className="text-[#9FB0CE]">Overlays:</span>
              <button
                type="button"
                onClick={() =>
                  api
                    .obsStreamOverlayToggle("esfera")
                    .then(() => {
                      setObsEsferaActiva((v) => !v);
                      flash("Esfera OBS alternada");
                    })
                    .catch(() => {})
                }
                className={`px-2.5 py-1 rounded-lg cursor-pointer ${
                  obsEsferaActiva
                    ? "bg-emerald-400/20 text-emerald-200"
                    : "bg-white/8 text-[#9FB0CE]"
                }`}
              >
                {obsEsferaActiva ? "● Esfera · Activa" : "○ Esfera · Inactiva"}
              </button>
              <button
                type="button"
                onClick={() =>
                  api
                    .obsStreamOverlayToggle("chat")
                    .then(() => {
                      setObsChatActivo((v) => !v);
                      flash("Chat OBS alternado");
                    })
                    .catch(() => {})
                }
                className={`px-2.5 py-1 rounded-lg cursor-pointer ${
                  obsChatActivo
                    ? "bg-emerald-400/20 text-emerald-200"
                    : "bg-white/8 text-[#9FB0CE]"
                }`}
              >
                {obsChatActivo ? "● Chat · Activo" : "○ Chat · Inactivo"}
              </button>
            </div>
          </div>
        </LiquidCollapse>

        {/* SUBPANEL 3: AJUSTES RÁPIDOS */}
        <LiquidCollapse open={subpanel === "ajustes"}>
          <div className="mt-2 p-2.5 rounded-2xl bg-white/[0.05] border border-white/10 space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-white">
                Ajustes rápidos de Atenea
              </span>
              <button
                type="button"
                onClick={() => invoke("dock_open_main_window", { section: "config" }).catch(() => {})}
                className="px-2.5 py-1 rounded-lg bg-white/10 hover:bg-white/20 text-[10.5px] text-white cursor-pointer"
              >
                Abrir Config
              </button>
            </div>

            <div className="flex items-center justify-between text-xs">
              <span className="text-[#C8D5EC]">Velocidad de voz:</span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => handleSpeedDelta(-1)}
                  className="w-6 h-6 rounded-full bg-white/10 hover:bg-white/20 font-bold cursor-pointer"
                >
                  −
                </button>
                <span className="w-20 text-center font-mono text-[11px]">
                  {velocidadVoz === 0 ? "0 (Natural)" : `${velocidadVoz > 0 ? "+" : ""}${velocidadVoz}`}
                </span>
                <button
                  type="button"
                  onClick={() => handleSpeedDelta(1)}
                  className="w-6 h-6 rounded-full bg-white/10 hover:bg-white/20 font-bold cursor-pointer"
                >
                  +
                </button>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => {
                  const target = gameMode ? "Normal" : "Modo Juego";
                  flash(`Cambiando a ${target}…`);
                  api
                    .guardarCerebro({ perfil: target })
                    .then(() => flash(`Perfil: ${target}`))
                    .catch(() => flash("Error cambiando perfil"));
                }}
                className="px-2.5 py-1.5 rounded-xl bg-white/10 hover:bg-white/18 text-xs font-medium flex items-center justify-center gap-1.5 cursor-pointer"
              >
                <Gamepad2 className="w-3.5 h-3.5 text-emerald-300" />
                {gameMode ? "Modo Juego" : "Normal"}
              </button>
              <button
                type="button"
                onClick={cycleTheme}
                className="px-2.5 py-1.5 rounded-xl bg-white/10 hover:bg-white/18 text-xs font-medium flex items-center justify-center gap-1.5 cursor-pointer"
              >
                <Palette className="w-3.5 h-3.5 text-sky-300" />
                {dockTheme === "spatial"
                  ? "Tema: Glass"
                  : dockTheme === "bloom"
                  ? "Tema: Negro"
                  : "Tema: Morado"}
              </button>
            </div>
          </div>
        </LiquidCollapse>

        {/* SUBPANEL 4: CONFIGURACIÓN DEL OVERLAY */}
        <LiquidCollapse open={subpanel === "overlay_cfg"}>
          <div className="mt-2 p-2.5 rounded-2xl bg-white/[0.05] border border-white/10 space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-white">
                Configuración del Dock
              </span>
              <button
                type="button"
                onClick={() => {
                  const next = !autoHide;
                  setAutoHide(next);
                  api.guardarVoz({ overlay_dock_auto_ocultar: next }).catch(() => {});
                  flash(next ? "Auto-ocultar activado" : "Dock fijado arriba");
                }}
                className={`px-2.5 py-1 rounded-lg text-[10.5px] font-medium flex items-center gap-1 cursor-pointer ${
                  !autoHide
                    ? "bg-sky-400/25 text-white"
                    : "bg-white/10 text-[#C8D5EC]"
                }`}
              >
                {autoHide ? <PinOff className="w-3 h-3" /> : <Pin className="w-3 h-3" />}
                {autoHide ? "Auto-ocultar" : "Fijado"}
              </button>
            </div>

            <div className="flex items-center gap-2 text-xs">
              <span className="text-[#C8D5EC]">Transparencia:</span>
              <input
                type="range"
                min={0}
                max={75}
                value={transparency}
                onChange={(e) => {
                  const v = Number(e.target.value);
                  setTransparency(v);
                  api
                    .guardarVoz({
                      overlay_dock_opacidad: Number((1 - v / 100).toFixed(2)),
                    })
                    .catch(() => {});
                }}
                className="flex-1 accent-sky-400 h-1.5 cursor-pointer"
              />
              <span className="w-8 text-right font-mono text-[11px]">{transparency}%</span>
            </div>

            <div className="flex items-center justify-between text-xs">
              <span className="text-[#C8D5EC]">Sensibilidad borde:</span>
              <div className="flex items-center gap-1">
                {[3, 5, 10].map((px) => (
                  <button
                    key={px}
                    type="button"
                    onClick={() => {
                      setSensitivity(px);
                      api.guardarVoz({ overlay_sensibilidad: px }).catch(() => {});
                      flash(`Sensibilidad: ${px} px`);
                    }}
                    className={`px-2.5 py-1 rounded-lg text-[10.5px] cursor-pointer ${
                      sensitivity === px
                        ? "bg-sky-400/30 text-white font-semibold"
                        : "bg-white/8 text-[#9FB0CE] hover:bg-white/15"
                    }`}
                  >
                    {px} px
                  </button>
                ))}
              </div>
            </div>
          </div>
        </LiquidCollapse>
      </div>
    </div>
  );
};
