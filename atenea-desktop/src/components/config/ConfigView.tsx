import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Brain,
  Check,
  Cpu,
  Gamepad2,
  KeyRound,
  Keyboard,
  Mail,
  Mic,
  Music,
  Play,
  Power,
  RefreshCw,
  RotateCcw,
  Shield,
  Sliders,
  Trash2,
  Volume2,
  X,
} from "lucide-react";
import { api } from "../../lib/api";
import { WavMicRecorder } from "../../lib/audio";
import {
  getSavedPermission,
  requestAppPermission,
  setSavedPermission,
} from "../../lib/permissions";
import {
  CEREBRO_CAMPOS,
  PERFILES_CEREBRO_DEFAULT,
  type ConfigSnapshot,
} from "../../lib/types";
import { spawnClickSpark } from "../ui/ClickSpark";
import { ConfirmModal } from "../ui/Modals";
import { SpotlightCard } from "../ui/SpotlightCard";
import { SquishSwitch } from "../ui/SquishSwitch";
import { WheelSafeNumberInput, WheelSafeSelect } from "../ui/WheelSafeInputs";

type ConfigTab =
  | "permisos"
  | "apps"
  | "integraciones"
  | "voz"
  | "juego"
  | "cerebro"
  | "inicio";

interface ConfigViewProps {
  onToast: (text: string, level?: "info" | "ok" | "warn" | "error") => void;
  onPttHotkeyChanged: (hotkey: string) => void;
  onChatAudioChanged: (enabled: boolean) => void;
  onApplyBrainProfile: (
    profileName: string,
    values: Record<string, unknown>
  ) => Promise<void>;
  onQuitApp: (freeMemory: boolean) => void;
}

/** Converts a KeyboardEvent reliably to Atenea hotkey string (NO Ctrl control chars!) */
function formatHotkeyFromEvent(e: KeyboardEvent): string | null {
  const mods: string[] = [];
  if (e.ctrlKey) mods.push("ctrl");
  if (e.altKey) mods.push("alt");
  if (e.shiftKey) mods.push("shift");

  const code = e.code || "";
  let key = "";
  if (code === "Space") key = "space";
  else if (code.startsWith("Key")) key = code.slice(3).toLowerCase();
  else if (code.startsWith("Digit")) key = code.slice(5);
  else if (/^F([1-9]|1[0-2])$/.test(code)) key = code.toLowerCase();
  else if (
    ["Tab", "Enter", "Backspace", "Insert", "Delete", "Home", "End"].includes(
      code
    )
  ) {
    key = code.toLowerCase();
  } else if (
    code.includes("Control") ||
    code.includes("Shift") ||
    code.includes("Alt") ||
    code.includes("Meta")
  ) {
    return null; // wait for non-modifier key
  }

  if (!key) return null;
  return [...mods, key].join("+");
}

function normalizeDevices(
  list?: Array<{ nombre?: string; name?: string } | string>
): string[] {
  if (!Array.isArray(list)) return [];
  const names: string[] = [];
  for (const item of list) {
    const n =
      typeof item === "string"
        ? item
        : String(item?.nombre || item?.name || "").trim();
    if (n && !names.includes(n)) names.push(n);
  }
  return names;
}

export const ConfigView: React.FC<ConfigViewProps> = ({
  onToast,
  onPttHotkeyChanged,
  onChatAudioChanged,
  onApplyBrainProfile,
  onQuitApp,
}) => {
  const [tab, setTab] = useState<ConfigTab>("voz");
  const [cfg, setCfg] = useState<ConfigSnapshot>({});
  const [voces, setVoces] = useState<string[]>(["VoiceLab-atenea_natural"]);
  const [entradas, setEntradas] = useState<string[]>([]);
  const [salidas, setSalidas] = useState<string[]>([]);
  const [playlists, setPlaylists] = useState<
    Array<{ nombre?: string; name?: string; uri?: string }>
  >([]);
  const [savedIndicator, setSavedIndicator] = useState(false);

  // Apps form
  const [newAppId, setNewAppId] = useState("");
  const [newAppExe, setNewAppExe] = useState("");
  const [newAppConfirm, setNewAppConfirm] = useState(false);

  // Hotkey recorder modal
  const [recordingHotkey, setRecordingHotkey] = useState(false);
  const [testingMic, setTestingMic] = useState(false);
  const [testMicRms, setTestMicRms] = useState(0);
  const [micPermGranted, setMicPermGranted] = useState(
    () => getSavedPermission("microphone") === "granted"
  );
  const [uiScale, setUiScale] = useState<string>(() => {
    try {
      return localStorage.getItem("atenea_ui_scale") || "auto";
    } catch {
      return "auto";
    }
  });

  const applyUiScale = (val: string) => {
    setUiScale(val);
    try {
      localStorage.setItem("atenea_ui_scale", val);
    } catch {
      // ignore
    }
    if (val === "auto") {
      document.documentElement.removeAttribute("data-ui-scale");
    } else {
      document.documentElement.setAttribute("data-ui-scale", val);
    }
    flashSaved();
  };

  // Cerebro draft state (distinguishes hot fields vs motor-restart fields)
  const [brainDraft, setBrainDraft] = useState<Record<string, unknown>>({});
  const [brainPerfil, setBrainPerfil] = useState<string>("Normal");
  const [motorDirty, setMotorDirty] = useState(false);
  const hotSaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const [confirmState, setConfirmState] = useState<{
    open: boolean;
    title: string;
    body: string;
    danger?: boolean;
    confirmLabel?: string;
    onConfirm: () => void;
  } | null>(null);

  const flashSaved = () => {
    setSavedIndicator(true);
    setTimeout(() => setSavedIndicator(false), 1800);
  };

  const getVozObj = (snapshot: ConfigSnapshot): Record<string, unknown> => {
    const raw = snapshot.voz;
    if (!raw) return {};
    if (raw.voz && typeof raw.voz === "object") {
      return raw.voz as Record<string, unknown>;
    }
    return raw as Record<string, unknown>;
  };

  const loadAll = useCallback(async () => {
    try {
      const [c, vRes, aRes] = await Promise.all([
        api.obtenerConfiguracion(),
        api.vozVoces().catch(() => ({ voces: ["VoiceLab-atenea_natural"] })),
        api.audioDispositivos().catch(() => ({})),
      ]);
      setCfg(c);
      const voiceList =
        vRes.voces && vRes.voces.length > 0
          ? vRes.voces
          : ["VoiceLab-atenea_natural"];
      setVoces(voiceList);
      const a = aRes as {
        entradas?: Array<{ nombre?: string; name?: string } | string>;
        salidas?: Array<{ nombre?: string; name?: string } | string>;
        input?: Array<{ nombre?: string; name?: string } | string>;
        output?: Array<{ nombre?: string; name?: string } | string>;
      };
      setEntradas(normalizeDevices(a.entradas || a.input));
      setSalidas(normalizeDevices(a.salidas || a.output));

      // Initialize Brain draft
      const llm = c.cerebro || {};
      const merged: Record<string, unknown> = {};
      for (const f of CEREBRO_CAMPOS) {
        merged[f.key] = llm[f.key] !== undefined ? llm[f.key] : f.defaultValue;
      }
      setBrainDraft(merged);
      setBrainPerfil(String(llm.perfil || "Normal"));
      setMotorDirty(false);

      if (c.spotify?.conectado || c.spotify?.autorizado) {
        api
          .spotifyPlaylists()
          .then((p) => setPlaylists(p.playlists || []))
          .catch(() => {});
      }
    } catch (err) {
      onToast(`No se pudo cargar configuración: ${(err as Error).message}`, "error");
    }
  }, [onToast]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  // Hotkey listener
  useEffect(() => {
    if (!recordingHotkey) return;
    const onKey = (e: KeyboardEvent) => {
      e.preventDefault();
      e.stopPropagation();
      if (e.code === "Escape") {
        setRecordingHotkey(false);
        return;
      }
      const combo = formatHotkeyFromEvent(e);
      if (combo) {
        setRecordingHotkey(false);
        saveVozPatch({ push_to_talk_tecla: combo });
        onPttHotkeyChanged(combo);
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [recordingHotkey]);

  const voz = getVozObj(cfg);
  const sistema = cfg.sistema || {};
  const rawBloqueadas = cfg.lista_negra || cfg.apps_bloqueadas;
  const bloqueadas: Record<string, string> =
    rawBloqueadas && typeof rawBloqueadas === "object" && !Array.isArray(rawBloqueadas)
      ? (rawBloqueadas as Record<string, string>)
      : {};
  const propuestas: Array<Record<string, unknown> | string> = Array.isArray(
    cfg.propuestas
  )
    ? cfg.propuestas
    : cfg.propuestas && typeof cfg.propuestas === "object"
    ? Object.entries(cfg.propuestas).map(([app, val]) =>
        typeof val === "object" && val !== null
          ? { app, ...(val as Record<string, unknown>) }
          : { app, ejecutable: String(val || "") }
      )
    : [];

  // Auto-save Voz / Modo Juego patch immediately
  const saveVozPatch = async (patch: Record<string, unknown>) => {
    const nextVoz = { ...voz, ...patch };
    setCfg((prev) => ({
      ...prev,
      voz: prev.voz?.voz ? { ...prev.voz, voz: nextVoz } : nextVoz,
    }));
    if ("chat_reproducir_audio" in patch) {
      onChatAudioChanged(Boolean(patch.chat_reproducir_audio));
    }
    try {
      await api.guardarVoz(patch);
      flashSaved();
    } catch (err) {
      onToast(`Error guardando ajuste: ${(err as Error).message}`, "error");
      loadAll();
    }
  };

  // Auto-save Sistema immediately
  const saveSistemaPatch = async (patch: {
    iniciar_con_windows?: boolean;
    minimizar_al_cerrar?: boolean;
  }) => {
    setCfg((prev) => ({ ...prev, sistema: { ...(prev.sistema || {}), ...patch } }));
    try {
      await api.guardarSistema(patch);
      flashSaved();
    } catch (err) {
      onToast((err as Error).message, "error");
      loadAll();
    }
  };

  // Auto-save Multimedia immediately
  const saveMultimedia = async (val: boolean) => {
    setCfg((prev) => ({ ...prev, multimedia_sin_confirmacion: val }));
    try {
      await api.guardarMultimedia(val);
      flashSaved();
    } catch (err) {
      onToast((err as Error).message, "error");
      loadAll();
    }
  };

  // Brain field change: hot fields auto-save cleanly, motor fields mark restart pending
  const handleBrainFieldChange = (
    key: string,
    value: number | boolean | string,
    requiresRestart: boolean
  ) => {
    const next = { ...brainDraft, [key]: value };
    setBrainDraft(next);

    if (requiresRestart) {
      setMotorDirty(true);
      return;
    }

    // Hot field: debounced auto-save without restarting llama-server
    if (hotSaveTimerRef.current) clearTimeout(hotSaveTimerRef.current);
    hotSaveTimerRef.current = setTimeout(async () => {
      try {
        await api.guardarCerebro({ [key]: value, perfil: brainPerfil });
        flashSaved();
      } catch (err) {
        onToast(`Error guardando ${key}: ${(err as Error).message}`, "error");
      }
    }, 550);
  };

  const selectBrainProfile = (name: string) => {
    const base = PERFILES_CEREBRO_DEFAULT[name] || {};
    const saved = cfg.perfiles_cerebro?.[name] || {};
    const merged: Record<string, unknown> = { ...brainDraft, ...base, ...saved };
    setBrainDraft(merged);
    setBrainPerfil(name);
    setMotorDirty(true);
  };

  const applyBrainToMotor = async () => {
    await onApplyBrainProfile(brainPerfil, { ...brainDraft, perfil: brainPerfil });
    setMotorDirty(false);
    await loadAll();
  };

  const runMicTest = async () => {
    if (testingMic) return;
    const allowed = await requestAppPermission("microphone");
    setMicPermGranted(getSavedPermission("microphone") === "granted");
    if (!allowed) {
      onToast("Permiso de micrófono denegado", "warn");
      return;
    }
    setTestingMic(true);
    setTestMicRms(0);
    try {
      const rec = new WavMicRecorder();
      await rec.start((rms) => setTestMicRms(rms));
      setTimeout(async () => {
        await rec.stop();
        setTestingMic(false);
        setTestMicRms(0);
        onToast("Prueba de micrófono completada", "ok");
      }, 2200);
    } catch (err) {
      setTestingMic(false);
      onToast(`No se pudo acceder al micrófono: ${(err as Error).message}`, "error");
    }
  };

  const pollIntegrationAuth = (
    kind: "spotify" | "gmail",
    maxAttempts: number,
    intervalMs: number
  ) => {
    let n = 0;
    const id = setInterval(async () => {
      n++;
      try {
        const snap = await api.obtenerConfiguracion();
        const ok =
          kind === "spotify"
            ? Boolean(snap.spotify?.conectado || snap.spotify?.autorizado)
            : Boolean(snap.gmail?.autorizado);
        if (ok || n >= maxAttempts) {
          clearInterval(id);
          await loadAll();
          if (ok) {
            onToast(
              `${kind === "spotify" ? "Spotify" : "Gmail"} conectado correctamente`,
              "ok"
            );
          }
        }
      } catch {
        if (n >= maxAttempts) clearInterval(id);
      }
    }, intervalMs);
  };

  const TABS: Array<{ id: ConfigTab; label: string; Icon: React.FC<{ className?: string }> }> = [
    { id: "voz", label: "Voz y Audio", Icon: Mic },
    { id: "juego", label: "Modo juego", Icon: Gamepad2 },
    { id: "cerebro", label: "Cerebro", Icon: Brain },
    { id: "permisos", label: "Permisos", Icon: Shield },
    { id: "apps", label: "Apps", Icon: Sliders },
    { id: "integraciones", label: "Integraciones", Icon: Music },
    { id: "inicio", label: "Inicio", Icon: Power },
  ];

  return (
    <div className="h-full flex flex-col min-h-0 animate-view-in relative">
      {/* Header + Sub-tabs */}
      <div className="px-5 sm:px-6 pt-5 pb-3 border-b border-white/10 space-y-3 bg-white/[0.015]">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h1 className="text-lg font-semibold text-white">Configuración</h1>
            <p className="text-xs text-[#9FB0CE]">
              Todos los cambios se guardan automáticamente. La ruedita del mouse nunca altera valores.
            </p>
          </div>
          <div className="flex items-center gap-2">
            {savedIndicator && (
              <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-medium bg-emerald-400/15 text-emerald-300 border border-emerald-400/30 animate-view-in">
                <Check className="w-3.5 h-3.5" /> Guardado
              </span>
            )}
            <button
              type="button"
              onClick={loadAll}
              className="btn-glass px-3 py-1.5 rounded-xl text-xs flex items-center gap-1.5 cursor-pointer"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              Recargar
            </button>
          </div>
        </div>

        <div className="flex flex-wrap gap-1.5">
          {TABS.map(({ id, label, Icon }) => {
            const active = tab === id;
            return (
              <button
                key={id}
                type="button"
                onClick={() => setTab(id)}
                className={`px-3 py-1.5 rounded-xl text-xs font-medium flex items-center gap-1.5 cursor-pointer transition border ${
                  active
                    ? "bg-gradient-to-r from-sky-400/25 to-purple-500/22 text-white border-sky-300/40 shadow-[inset_0_1px_0_rgba(255,255,255,0.28)]"
                    : "bg-white/[0.04] text-[#9FB0CE] border-white/10 hover:text-white hover:bg-white/[0.08]"
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                {label}
              </button>
            );
          })}
        </div>
      </div>

      {/* Scrollable Tab Content */}
      <div className="flex-1 overflow-y-auto p-5 sm:p-6 pb-24">
        <div className="max-w-5xl mx-auto space-y-4">
          {/* TAB 1: PERMISOS */}
          {tab === "permisos" && (
            <SpotlightCard className="p-5 space-y-3">
              <h2 className="text-sm font-semibold text-white">
                Permisos de ejecución y dispositivos
              </h2>
              <SquishSwitch
                checked={Boolean(cfg.multimedia_sin_confirmacion)}
                onChange={saveMultimedia}
                label="Permitir control multimedia (N1) sin pedir confirmación"
                description="Reproducir, pausar, cambiar canción o volumen directamente sin diálogo previo."
              />
              <SquishSwitch
                checked={micPermGranted}
                onChange={(v) => {
                  setSavedPermission("microphone", v ? "granted" : "ask");
                  setMicPermGranted(v);
                  flashSaved();
                }}
                label="Permitir acceso al micrófono sin preguntar cada vez"
                description="Controla el aviso de micrófono propio de Atenea (procesamiento 100 % local)."
              />
            </SpotlightCard>
          )}

          {/* TAB 2: APPS */}
          {tab === "apps" && (
            <>
              <SpotlightCard className="p-5 space-y-3">
                <h2 className="text-sm font-semibold text-white">
                  Lista negra de aplicaciones ({Object.keys(bloqueadas).length})
                </h2>
                {Object.keys(bloqueadas).length === 0 ? (
                  <p className="text-xs text-[#7C8DB0]">
                    No hay aplicaciones bloqueadas.
                  </p>
                ) : (
                  <div className="space-y-2">
                    {Object.entries(bloqueadas).map(([idApp, exe]) => (
                      <div
                        key={idApp}
                        className="flex items-center justify-between gap-3 px-3.5 py-2.5 rounded-xl bg-white/[0.04] border border-white/10 text-xs"
                      >
                        <div className="min-w-0">
                          <span className="font-semibold text-white">{idApp}</span>
                          <span className="text-[#7C8DB0] font-mono ml-2">
                            {exe}
                          </span>
                        </div>
                        <button
                          type="button"
                          onClick={() =>
                            setConfirmState({
                              open: true,
                              title: `Desbloquear ${idApp}`,
                              body: `¿Retirar "${idApp}" de la lista negra?`,
                              confirmLabel: "Desbloquear",
                              onConfirm: async () => {
                                setConfirmState(null);
                                try {
                                  await api.configurarApps({ app: idApp, quitar: true });
                                  await loadAll();
                                  onToast(`${idApp} desbloqueada`, "ok");
                                } catch (err) {
                                  onToast((err as Error).message, "error");
                                }
                              },
                            })
                          }
                          className="btn-glass px-3 py-1 rounded-lg text-xs cursor-pointer"
                        >
                          Desbloquear
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </SpotlightCard>

              <SpotlightCard className="p-5 space-y-3">
                <h2 className="text-sm font-semibold text-white">
                  Bloquear aplicación
                </h2>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="text-xs text-[#9FB0CE] block mb-1">
                      Identificador
                    </label>
                    <input
                      type="text"
                      value={newAppId}
                      onChange={(e) => setNewAppId(e.target.value)}
                      placeholder="Ej. steam"
                      className="input-glass w-full px-3 py-2 text-xs"
                    />
                  </div>
                  <div>
                    <label className="text-xs text-[#9FB0CE] block mb-1">
                      Ejecutable
                    </label>
                    <input
                      type="text"
                      value={newAppExe}
                      onChange={(e) => setNewAppExe(e.target.value)}
                      placeholder="Ej. steam.exe"
                      className="input-glass w-full px-3 py-2 text-xs font-mono"
                    />
                  </div>
                </div>
                <SquishSwitch
                  checked={newAppConfirm}
                  onChange={setNewAppConfirm}
                  label="Confirmo bloquear esta aplicación"
                />
                <div className="flex justify-end">
                  <button
                    type="button"
                    disabled={!newAppConfirm || !newAppId.trim() || !newAppExe.trim()}
                    onClick={() =>
                      setConfirmState({
                        open: true,
                        title: `Bloquear ${newAppId.trim()}`,
                        body: `Atenea no podrá abrir "${newAppId.trim()}" (${newAppExe.trim()}).`,
                        danger: true,
                        confirmLabel: "Bloquear",
                        onConfirm: async () => {
                          setConfirmState(null);
                          try {
                            await api.configurarApps({
                              app: newAppId.trim(),
                              ejecutable: newAppExe.trim(),
                            });
                            setNewAppId("");
                            setNewAppExe("");
                            setNewAppConfirm(false);
                            await loadAll();
                            onToast("Aplicación añadida a la lista negra", "ok");
                          } catch (err) {
                            onToast((err as Error).message, "error");
                          }
                        },
                      })
                    }
                    className="btn-danger-glass px-4 py-2 rounded-xl text-xs font-semibold cursor-pointer disabled:opacity-40"
                  >
                    Bloquear en lista negra
                  </button>
                </div>
              </SpotlightCard>

              <SpotlightCard className="p-5 space-y-3">
                <h2 className="text-sm font-semibold text-white">
                  Propuestas pendientes de Atenea ({propuestas.length})
                </h2>
                {propuestas.length === 0 ? (
                  <p className="text-xs text-[#7C8DB0]">
                    No hay propuestas pendientes.
                  </p>
                ) : (
                  <div className="space-y-2">
                    {propuestas.map((pr, idx) => {
                      const appId =
                        typeof pr === "string"
                          ? pr
                          : String(pr.app || pr.id || pr.nombre || `app_${idx}`);
                      const exe =
                        typeof pr === "string"
                          ? ""
                          : String(pr.ejecutable || pr.ruta || "");
                      return (
                        <div
                          key={idx}
                          className="flex items-center justify-between gap-3 px-3.5 py-2.5 rounded-xl bg-white/[0.04] border border-white/10 text-xs"
                        >
                          <div className="min-w-0">
                            <span className="font-semibold text-white">{appId}</span>
                            {exe && (
                              <span className="text-[#7C8DB0] font-mono ml-2">
                                {exe}
                              </span>
                            )}
                          </div>
                          <div className="flex items-center gap-2 shrink-0">
                            {exe && (
                              <button
                                type="button"
                                onClick={async () => {
                                  try {
                                    await api.configurarApps({ app: appId, ejecutable: exe });
                                    await loadAll();
                                    onToast(`Propuesta ${appId} aprobada`, "ok");
                                  } catch (err) {
                                    onToast((err as Error).message, "error");
                                  }
                                }}
                                className="btn-primary-glass px-2.5 py-1 rounded-lg text-xs cursor-pointer"
                              >
                                Aprobar
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={async () => {
                                try {
                                  await api.descartarPropuestaApp(appId);
                                  await loadAll();
                                  onToast("Propuesta descartada", "info");
                                } catch (err) {
                                  onToast((err as Error).message, "error");
                                }
                              }}
                              className="btn-glass px-2.5 py-1 rounded-lg text-xs cursor-pointer"
                            >
                              Descartar
                            </button>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </SpotlightCard>
            </>
          )}

          {/* TAB 3: INTEGRACIONES */}
          {tab === "integraciones" && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              {/* Spotify */}
              <SpotlightCard className="p-5 space-y-4">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Music className="w-4 h-4 text-emerald-400" />
                    <h2 className="text-sm font-semibold text-white">Spotify</h2>
                  </div>
                  <span
                    className={`px-2.5 py-0.5 rounded-full text-[11px] font-medium border ${
                      cfg.spotify?.conectado || cfg.spotify?.autorizado
                        ? "bg-emerald-400/15 text-emerald-300 border-emerald-400/30"
                        : "bg-white/5 text-[#9FB0CE] border-white/10"
                    }`}
                  >
                    {cfg.spotify?.conectado || cfg.spotify?.autorizado
                      ? "Conectado"
                      : "Desconectado"}
                  </span>
                </div>

                <div className="flex flex-wrap gap-2">
                  {!(cfg.spotify?.conectado || cfg.spotify?.autorizado) ? (
                    <button
                      type="button"
                      onClick={async () => {
                        try {
                          await api.spotifyAutorizar();
                          onToast("Completa la autorización de Spotify en el navegador", "info");
                          pollIntegrationAuth("spotify", 40, 1500);
                        } catch (err) {
                          onToast((err as Error).message, "error");
                        }
                      }}
                      className="btn-primary-glass px-3.5 py-2 rounded-xl text-xs font-semibold cursor-pointer"
                    >
                      Conectar Spotify
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={() =>
                        setConfirmState({
                          open: true,
                          title: "Desvincular Spotify",
                          body: "¿Desconectar tu cuenta de Spotify de Atenea?",
                          danger: true,
                          confirmLabel: "Desvincular",
                          onConfirm: async () => {
                            setConfirmState(null);
                            await api.spotifyDesvincular().catch(() => {});
                            setPlaylists([]);
                            await loadAll();
                            onToast("Spotify desvinculado", "info");
                          },
                        })
                      }
                      className="btn-glass px-3.5 py-2 rounded-xl text-xs cursor-pointer"
                    >
                      Desvincular
                    </button>
                  )}
                </div>

                <div className="space-y-1.5">
                  <div className="text-[11px] uppercase tracking-wider font-semibold text-[#7C8DB0]">
                    Playlists disponibles ({playlists.length})
                  </div>
                  <div className="max-h-52 overflow-y-auto space-y-1.5 pr-1">
                    {playlists.length === 0 ? (
                      <div className="text-xs text-[#7C8DB0] py-3">
                        Conecta Spotify para ver y reproducir tus playlists.
                      </div>
                    ) : (
                      playlists.map((pl, i) => {
                        const name = pl.nombre || pl.name || `Playlist ${i + 1}`;
                        return (
                          <div
                            key={i}
                            className="flex items-center justify-between gap-2 px-3 py-2 rounded-xl bg-white/[0.04] border border-white/10 text-xs"
                          >
                            <span className="truncate text-[#E6EFFC]">{name}</span>
                            <button
                              type="button"
                              onClick={async () => {
                                try {
                                  await api.spotifyReproducir({
                                    uri: pl.uri,
                                    nombre: name,
                                  });
                                  onToast(`Reproduciendo "${name}"`, "ok");
                                } catch (err) {
                                  onToast((err as Error).message, "error");
                                }
                              }}
                              className="btn-glass px-2.5 py-1 rounded-lg text-[11px] flex items-center gap-1 cursor-pointer shrink-0"
                            >
                              <Play className="w-3 h-3" />
                              Reproducir
                            </button>
                          </div>
                        );
                      })
                    )}
                  </div>
                </div>
              </SpotlightCard>

              {/* Gmail */}
              <SpotlightCard className="p-5 space-y-4">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Mail className="w-4 h-4 text-rose-300" />
                    <h2 className="text-sm font-semibold text-white">Gmail</h2>
                  </div>
                  <span
                    title={cfg.gmail?.error || ""}
                    className={`px-2.5 py-0.5 rounded-full text-[11px] font-medium border ${
                      cfg.gmail?.autorizado
                        ? "bg-emerald-400/15 text-emerald-300 border-emerald-400/30"
                        : cfg.gmail?.error
                        ? "bg-rose-400/15 text-rose-300 border-rose-400/30"
                        : "bg-white/5 text-[#9FB0CE] border-white/10"
                    }`}
                  >
                    {cfg.gmail?.autorizado
                      ? "Conectado"
                      : cfg.gmail?.configurado === false
                      ? "Falta Client ID"
                      : cfg.gmail?.error
                      ? "Error local"
                      : "Desconectado"}
                  </span>
                </div>

                <p className="text-xs text-[#9FB0CE] leading-relaxed">
                  Las credenciales OAuth se leen desde{" "}
                  <code className="px-1.5 py-0.5 rounded bg-white/10 text-sky-200">
                    %LOCALAPPDATA%\Atenea\gmail.env
                  </code>
                  . Atenea siempre pide confirmación antes de enviar correos.
                </p>

                {cfg.gmail?.error && (
                  <div className="text-xs text-rose-300 bg-rose-500/10 border border-rose-400/25 rounded-xl p-3">
                    {cfg.gmail.error}
                  </div>
                )}

                <div className="flex flex-wrap gap-2">
                  {!cfg.gmail?.autorizado ? (
                    <button
                      type="button"
                      onClick={async () => {
                        try {
                          await api.gmailAutorizar();
                          onToast("Completa el inicio de sesión de Gmail en el navegador", "info");
                          pollIntegrationAuth("gmail", 60, 1000);
                        } catch (err) {
                          onToast((err as Error).message, "error");
                        }
                      }}
                      className="btn-primary-glass px-3.5 py-2 rounded-xl text-xs font-semibold cursor-pointer"
                    >
                      Conectar Gmail
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={() =>
                        setConfirmState({
                          open: true,
                          title: "Desvincular Gmail",
                          body: "¿Desconectar tu cuenta de Gmail de Atenea?",
                          danger: true,
                          confirmLabel: "Desvincular",
                          onConfirm: async () => {
                            setConfirmState(null);
                            await api.gmailDesvincular().catch(() => {});
                            await loadAll();
                            onToast("Gmail desvinculado", "info");
                          },
                        })
                      }
                      className="btn-glass px-3.5 py-2 rounded-xl text-xs cursor-pointer"
                    >
                      Desvincular
                    </button>
                  )}
                </div>
              </SpotlightCard>
            </div>
          )}

          {/* TAB 4: VOZ Y AUDIO */}
          {tab === "voz" && (
            <>
              <SpotlightCard className="p-5 space-y-1">
                <h2 className="text-sm font-semibold text-white mb-2">
                  Funciones de voz y escucha
                </h2>
                <SquishSwitch
                  checked={Boolean(voz.stt_habilitado)}
                  onChange={(v) => saveVozPatch({ stt_habilitado: v })}
                  label="Transcripción de voz (STT)"
                />
                <SquishSwitch
                  checked={Boolean(voz.tts_habilitado)}
                  onChange={(v) => saveVozPatch({ tts_habilitado: v })}
                  label="Síntesis de voz (TTS · VoiceLab-atenea_natural)"
                />
                <SquishSwitch
                  checked={Boolean(voz.chat_reproducir_audio)}
                  onChange={(v) => saveVozPatch({ chat_reproducir_audio: v })}
                  label="Reproducir audio automáticamente en el chat"
                />
                <SquishSwitch
                  checked={Boolean(voz.overlay_habilitado)}
                  onChange={(v) => saveVozPatch({ overlay_habilitado: v })}
                  label="Overlay 3D en escritorio al arrancar"
                />
                <SquishSwitch
                  checked={Boolean(voz.push_to_talk)}
                  onChange={(v) => saveVozPatch({ push_to_talk: v })}
                  label="Activar Push-to-Talk"
                />
                <SquishSwitch
                  checked={Boolean(voz.ocr_habilitado)}
                  onChange={(v) => saveVozPatch({ ocr_habilitado: v })}
                  label="Lectura OCR local de pantalla"
                />
                <SquishSwitch
                  checked={Boolean(voz.n1_sin_confirmacion)}
                  onChange={(v) => saveVozPatch({ n1_sin_confirmacion: v })}
                  label="Permitir acciones N1 por voz sin confirmación"
                />
                <SquishSwitch
                  checked={Boolean(voz.push_to_talk_sonido)}
                  onChange={(v) => saveVozPatch({ push_to_talk_sonido: v })}
                  label="Sonido de feedback Push-to-Talk"
                />
                <SquishSwitch
                  checked={Boolean(voz.push_to_talk_indicador)}
                  onChange={(v) => saveVozPatch({ push_to_talk_indicador: v })}
                  label="Indicador visual del micrófono"
                />
              </SpotlightCard>

              <SpotlightCard className="p-5 space-y-4">
                <h2 className="text-sm font-semibold text-white">
                  Voz, atajo Push-to-Talk y dispositivos de audio
                </h2>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div>
                    <label className="text-xs text-[#9FB0CE] block mb-1">
                      Voz activa de Atenea
                    </label>
                    <WheelSafeSelect
                      value={String(
                        voz.tts_voz ||
                          (voces[0] || "VoiceLab-atenea_natural").split(" (")[0].trim()
                      )}
                      onChange={(v) => saveVozPatch({ tts_voz: v })}
                      options={voces.map((v) => ({
                        value: v.split(" (")[0].trim(),
                        label: v,
                      }))}
                    />
                  </div>

                  <div>
                    <label className="text-xs text-[#9FB0CE] block mb-1">
                      Velocidad de voz (-5 a +5)
                    </label>
                    <WheelSafeNumberInput
                      value={Number(voz.tts_velocidad ?? 0)}
                      onChange={(v) => saveVozPatch({ tts_velocidad: v })}
                      min={-5}
                      max={5}
                      step={1}
                    />
                  </div>

                  <div>
                    <label className="text-xs text-[#9FB0CE] block mb-1">
                      Modo Push-to-Talk
                    </label>
                    <WheelSafeSelect
                      value={String(voz.push_to_talk_modo || "hold")}
                      onChange={(v) => saveVozPatch({ push_to_talk_modo: v })}
                      options={[
                        { value: "hold", label: "Mantener pulsado (hold)" },
                        { value: "toggle", label: "Pulsar para alternar (toggle)" },
                        { value: "overlay_btn", label: "Solo botón en overlay" },
                      ]}
                    />
                  </div>

                  <div>
                    <label className="text-xs text-[#9FB0CE] block mb-1">
                      Atajo Push-to-Talk
                    </label>
                    <div className="flex gap-2">
                      <input
                        type="text"
                        readOnly
                        value={String(voz.push_to_talk_tecla || "ctrl+space")}
                        className="input-glass flex-1 px-3 py-2 text-xs font-mono"
                      />
                      <button
                        type="button"
                        onClick={() => setRecordingHotkey(true)}
                        className="btn-primary-glass px-3 py-2 rounded-xl text-xs font-medium flex items-center gap-1 cursor-pointer shrink-0"
                      >
                        <Keyboard className="w-3.5 h-3.5" />
                        Grabar
                      </button>
                      <button
                        type="button"
                        title="Restablecer a ctrl+space"
                        onClick={() => {
                          saveVozPatch({ push_to_talk_tecla: "ctrl+space" });
                          onPttHotkeyChanged("ctrl+space");
                        }}
                        className="btn-glass p-2 rounded-xl cursor-pointer shrink-0"
                      >
                        <RotateCcw className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </div>

                  <div>
                    <label className="text-xs text-[#9FB0CE] block mb-1">
                      Micrófono (entrada)
                    </label>
                    <WheelSafeSelect
                      value={String(voz.dispositivo_entrada || "")}
                      onChange={(v) => saveVozPatch({ dispositivo_entrada: v })}
                      options={[
                        { value: "", label: "Predeterminado del sistema" },
                        ...entradas.map((d) => ({ value: d, label: d })),
                      ]}
                    />
                  </div>

                  <div>
                    <label className="text-xs text-[#9FB0CE] block mb-1">
                      Altavoces / Audífonos (salida)
                    </label>
                    <WheelSafeSelect
                      value={String(voz.dispositivo_salida || "")}
                      onChange={(v) => saveVozPatch({ dispositivo_salida: v })}
                      options={[
                        { value: "", label: "Predeterminado del sistema" },
                        ...salidas.map((d) => ({ value: d, label: d })),
                      ]}
                    />
                  </div>
                </div>

                {testingMic && (
                  <div className="space-y-1">
                    <div className="text-xs text-sky-300">
                      Probando micrófono… habla ahora
                    </div>
                    <div className="w-full h-2.5 rounded-full bg-white/10 overflow-hidden">
                      <div
                        className="h-full bg-gradient-to-r from-sky-400 to-emerald-400 transition-all duration-75"
                        style={{ width: `${Math.round(testMicRms * 100)}%` }}
                      />
                    </div>
                  </div>
                )}

                <div className="flex flex-wrap gap-2 pt-2 border-t border-white/10">
                  <button
                    type="button"
                    onClick={async () => {
                      try {
                        await api.vozHablar(
                          "Hola Israel, soy Atenea con mi voz natural lista.",
                          String(voz.tts_voz || "VoiceLab-atenea_natural"),
                          Number(voz.tts_velocidad ?? 0)
                        );
                        onToast("Reproduciendo prueba de voz", "ok");
                      } catch (err) {
                        onToast((err as Error).message, "error");
                      }
                    }}
                    className="btn-primary-glass px-3.5 py-2 rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
                  >
                    <Volume2 className="w-3.5 h-3.5" />
                    Probar voz
                  </button>
                  <button
                    type="button"
                    onClick={runMicTest}
                    className="btn-glass px-3.5 py-2 rounded-xl text-xs flex items-center gap-1.5 cursor-pointer"
                  >
                    <Mic className="w-3.5 h-3.5" />
                    Probar micrófono
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      api
                        .probarAudio()
                        .then(() => onToast("Tono de prueba enviado", "ok"))
                        .catch((err) => onToast((err as Error).message, "error"))
                    }
                    className="btn-glass px-3.5 py-2 rounded-xl text-xs cursor-pointer"
                  >
                    Probar audio
                  </button>
                </div>
              </SpotlightCard>
            </>
          )}

          {/* TAB 5: MODO JUEGO */}
          {tab === "juego" && (
            <SpotlightCard className="p-5 space-y-4">
              <h2 className="text-sm font-semibold text-white">
                Asistente en juegos y pantalla completa
              </h2>

              <SquishSwitch
                checked={Boolean(voz.overlay_dock_habilitado)}
                onChange={(v) => saveVozPatch({ overlay_dock_habilitado: v })}
                label="Habilitar asistente flotante"
                description="Ahora se guarda de forma real e instantánea en settings.toml."
              />

              <SquishSwitch
                checked={voz.overlay_bloquear_juegos !== false}
                onChange={(v) => saveVozPatch({ overlay_bloquear_juegos: v })}
                label="Bloquear apertura si hay juego o cursor capturado"
                description="Evita robar foco cuando estás dentro de un juego a pantalla completa."
              />

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-2">
                <div>
                  <label className="text-xs text-[#9FB0CE] block mb-1">
                    Posición del overlay
                  </label>
                  <WheelSafeSelect
                    value={String(voz.overlay_posicion || "top-center")}
                    onChange={(v) => saveVozPatch({ overlay_posicion: v })}
                    options={[
                      { value: "top-center", label: "Arriba centro (top-center)" },
                      { value: "bottom-right", label: "Abajo derecha (bottom-right)" },
                      { value: "bottom-center", label: "Abajo centro (bottom-center)" },
                      { value: "bottom-left", label: "Abajo izquierda (bottom-left)" },
                    ]}
                  />
                </div>

                <div>
                  <label className="text-xs text-[#9FB0CE] block mb-1">
                    Sensibilidad de borde (px)
                  </label>
                  <WheelSafeSelect
                    value={String(voz.overlay_sensibilidad ?? 10)}
                    onChange={(v) =>
                      saveVozPatch({ overlay_sensibilidad: parseInt(v, 10) })
                    }
                    options={[
                      { value: "3", label: "3 px (muy preciso)" },
                      { value: "5", label: "5 px (preciso)" },
                      { value: "10", label: "10 px (equilibrado)" },
                      { value: "16", label: "16 px (amplio)" },
                    ]}
                  />
                </div>
              </div>
            </SpotlightCard>
          )}

          {/* TAB 6: CEREBRO (ALL 37 FIELDS) */}
          {tab === "cerebro" && (
            <>
              <SpotlightCard className="p-5 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h2 className="text-sm font-semibold text-white">
                      Perfiles rápidos · Qwen4 35B
                    </h2>
                    <p className="text-xs text-[#9FB0CE]">
                      Los ajustes de generación se guardan en caliente; los del motor se aplican juntos al pulsar «Aplicar al motor».
                    </p>
                  </div>
                </div>
                <div className="flex flex-wrap gap-2">
                  {["Normal", "Modo Juego", "Razonamiento Máximo"].map((name) => {
                    const active = brainPerfil === name;
                    return (
                      <button
                        key={name}
                        type="button"
                        onClick={(e) => {
                          spawnClickSpark(e.clientX, e.clientY);
                          selectBrainProfile(name);
                        }}
                        className={`px-4 py-2 rounded-xl text-xs font-semibold cursor-pointer transition border ${
                          active
                            ? "btn-primary-glass"
                            : "bg-white/[0.05] text-[#C8D5EC] border-white/10 hover:bg-white/[0.1]"
                        }`}
                      >
                        {name}
                      </button>
                    );
                  })}
                </div>
              </SpotlightCard>

              {(
                [
                  {
                    group: "generacion",
                    title: "Generación (autoguardado en caliente · sin reiniciar motor)",
                  },
                  {
                    group: "razonamiento",
                    title: "Razonamiento (Thinking)",
                  },
                  {
                    group: "motor",
                    title: "Motor llama-server (requiere aplicar al motor)",
                  },
                ] as const
              ).map(({ group, title }) => {
                const fields = CEREBRO_CAMPOS.filter((f) => f.group === group);
                return (
                  <SpotlightCard key={group} className="p-5 space-y-4">
                    <div className="flex items-center gap-2">
                      <Cpu className="w-4 h-4 text-sky-300" />
                      <h3 className="text-sm font-semibold text-white">{title}</h3>
                    </div>

                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                      {fields.map((f) => {
                        const rawVal =
                          brainDraft[f.key] !== undefined
                            ? brainDraft[f.key]
                            : f.defaultValue;

                        if (f.type === "bool") {
                          return (
                            <div
                              key={f.key}
                              className="px-3.5 py-2 rounded-xl bg-white/[0.03] border border-white/10"
                            >
                              <SquishSwitch
                                checked={Boolean(rawVal)}
                                onChange={(v) =>
                                  handleBrainFieldChange(
                                    f.key,
                                    v,
                                    f.requiresRestart
                                  )
                                }
                                label={f.label}
                              />
                            </div>
                          );
                        }

                        if (f.type === "select" && f.options) {
                          return (
                            <div key={f.key}>
                              <label className="text-xs text-[#9FB0CE] block mb-1">
                                {f.label}
                              </label>
                              <WheelSafeSelect
                                value={String(rawVal)}
                                onChange={(v) =>
                                  handleBrainFieldChange(
                                    f.key,
                                    v,
                                    f.requiresRestart
                                  )
                                }
                                options={f.options.map((o) => ({
                                  value: o,
                                  label: o,
                                }))}
                              />
                            </div>
                          );
                        }

                        return (
                          <div key={f.key}>
                            <label className="text-xs text-[#9FB0CE] block mb-1">
                              {f.label}
                            </label>
                            <WheelSafeNumberInput
                              value={Number(rawVal)}
                              onChange={(v) =>
                                handleBrainFieldChange(
                                  f.key,
                                  v,
                                  f.requiresRestart
                                )
                              }
                              min={f.min}
                              max={f.max}
                              step={f.step}
                              isFloat={f.type === "float"}
                            />
                          </div>
                        );
                      })}
                    </div>
                  </SpotlightCard>
                );
              })}
            </>
          )}

          {/* TAB 7: INICIO */}
          {tab === "inicio" && (
            <>
              <SpotlightCard className="p-5 space-y-4">
                <h2 className="text-sm font-semibold text-white">
                  Arranque y cierre de ventana
                </h2>

                <SquishSwitch
                  checked={Boolean(sistema.iniciar_con_windows)}
                  onChange={(v) => saveSistemaPatch({ iniciar_con_windows: v })}
                  label="Iniciar Atenea automáticamente al encender Windows"
                />

                <div className="pt-3 border-t border-white/10 space-y-2">
                  <div className="text-xs font-medium text-[#C8D5EC]">
                    Tamaño / escala de la interfaz
                  </div>
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                    {(
                      [
                        { id: "auto", label: "Automática", sub: "Se adapta a cada monitor" },
                        { id: "compact", label: "Compacta", sub: "Más contenido" },
                        { id: "normal", label: "Normal", sub: "Equilibrada" },
                        { id: "large", label: "Grande", sub: "Máxima legibilidad" },
                      ] as const
                    ).map((opt) => (
                      <button
                        key={opt.id}
                        type="button"
                        onClick={() => applyUiScale(opt.id)}
                        className={`p-2.5 rounded-xl text-left text-xs cursor-pointer transition border ${
                          uiScale === opt.id
                            ? "bg-sky-400/20 border-sky-300/45 text-white"
                            : "bg-white/[0.04] border-white/10 text-[#9FB0CE]"
                        }`}
                      >
                        <div className="font-semibold">{opt.label}</div>
                        <div className="text-[11px] opacity-80 mt-0.5">{opt.sub}</div>
                      </button>
                    ))}
                  </div>
                </div>

                <div className="pt-3 border-t border-white/10 space-y-2">
                  <div className="text-xs font-medium text-[#C8D5EC]">
                    Comportamiento al cerrar la ventana (X)
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                    <button
                      type="button"
                      onClick={() =>
                        saveSistemaPatch({ minimizar_al_cerrar: true })
                      }
                      className={`p-3 rounded-xl text-left text-xs cursor-pointer transition border ${
                        sistema.minimizar_al_cerrar !== false
                          ? "bg-sky-400/20 border-sky-300/45 text-white"
                          : "bg-white/[0.04] border-white/10 text-[#9FB0CE]"
                      }`}
                    >
                      <div className="font-semibold">
                        Mantener en segundo plano
                      </div>
                      <div className="text-[11px] opacity-80 mt-0.5">
                        Minimiza a la bandeja del sistema (arranque instantáneo).
                      </div>
                    </button>

                    <button
                      type="button"
                      onClick={() =>
                        saveSistemaPatch({ minimizar_al_cerrar: false })
                      }
                      className={`p-3 rounded-xl text-left text-xs cursor-pointer transition border ${
                        sistema.minimizar_al_cerrar === false
                          ? "bg-sky-400/20 border-sky-300/45 text-white"
                          : "bg-white/[0.04] border-white/10 text-[#9FB0CE]"
                      }`}
                    >
                      <div className="font-semibold">Cerrar definitivamente</div>
                      <div className="text-[11px] opacity-80 mt-0.5">
                        Sale de la app al pulsar la X.
                      </div>
                    </button>
                  </div>
                </div>
              </SpotlightCard>

              <SpotlightCard className="p-5 space-y-3">
                <h2 className="text-sm font-semibold text-white">
                  Seguridad y apagado
                </h2>
                <div className="flex flex-wrap gap-2.5">
                  <button
                    type="button"
                    onClick={() =>
                      setConfirmState({
                        open: true,
                        title: "Olvidar clave local",
                        body: "Se borrará el token local de sesión; en el próximo arranque se regenerará automáticamente.",
                        danger: true,
                        confirmLabel: "Olvidar clave",
                        onConfirm: async () => {
                          setConfirmState(null);
                          await api.olvidarTokenLocal().catch(() => {});
                          onToast("Clave local olvidada", "info");
                        },
                      })
                    }
                    className="btn-glass px-4 py-2 rounded-xl text-xs flex items-center gap-1.5 cursor-pointer"
                  >
                    <KeyRound className="w-3.5 h-3.5" />
                    Olvidar clave local
                  </button>

                  <button
                    type="button"
                    onClick={() => onQuitApp(false)}
                    className="btn-danger-glass px-4 py-2 rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
                  >
                    <Power className="w-3.5 h-3.5" />
                    Cerrar Atenea
                  </button>

                  <button
                    type="button"
                    onClick={() => onQuitApp(true)}
                    className="btn-danger-glass px-4 py-2 rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                    Cerrar y liberar memoria (VRAM/RAM)
                  </button>
                </div>
              </SpotlightCard>
            </>
          )}
        </div>
      </div>

      {/* Floating Apply-to-Motor Bar when Cerebro motor params have unsaved changes */}
      {tab === "cerebro" && motorDirty && (
        <div className="fixed bottom-5 left-1/2 -translate-x-1/2 z-[140] glass-modal px-5 py-3 rounded-2xl flex flex-wrap items-center gap-3 animate-view-in">
          <span className="text-xs text-[#E2ECFF]">
            Tienes cambios del motor pendientes (<b>{brainPerfil}</b>)
          </span>
          <button
            type="button"
            onClick={() => loadAll()}
            className="btn-glass px-3 py-1.5 rounded-xl text-xs cursor-pointer"
          >
            Descartar
          </button>
          <button
            type="button"
            onClick={(e) => {
              spawnClickSpark(e.clientX, e.clientY);
              applyBrainToMotor();
            }}
            className="btn-primary-glass px-4 py-1.5 rounded-xl text-xs font-semibold cursor-pointer"
          >
            Aplicar y reiniciar motor
          </button>
        </div>
      )}

      {/* Hotkey Recorder Modal */}
      {recordingHotkey && (
        <div
          className="fixed inset-0 z-[200] bg-black/70 backdrop-blur-md flex items-center justify-center p-4"
          onClick={() => setRecordingHotkey(false)}
        >
          <div
            className="glass-modal rounded-3xl w-full max-w-sm p-6 text-center space-y-4 animate-view-in"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => setRecordingHotkey(false)}
                className="p-1 rounded-lg hover:bg-white/10 text-[#9FB0CE] cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <Keyboard className="w-10 h-10 text-sky-300 mx-auto" />
            <h3 className="text-sm font-semibold text-white">
              Pulsa tu combinación de teclas
            </h3>
            <p className="text-xs text-[#9FB0CE]">
              Ejemplo: <code className="px-1.5 py-0.5 rounded bg-white/10 text-sky-200">Ctrl + Space</code>,{" "}
              <code className="px-1.5 py-0.5 rounded bg-white/10 text-sky-200">Alt + V</code>. Pulsa <b>Esc</b> para cancelar.
            </p>
          </div>
        </div>
      )}

      {confirmState && (
        <ConfirmModal
          open={confirmState.open}
          title={confirmState.title}
          body={confirmState.body}
          danger={confirmState.danger}
          confirmLabel={confirmState.confirmLabel}
          onConfirm={confirmState.onConfirm}
          onCancel={() => setConfirmState(null)}
        />
      )}
    </div>
  );
};
