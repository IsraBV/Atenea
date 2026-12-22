import React, { useCallback, useEffect, useState } from "react";
import {
  Camera,
  Copy,
  ExternalLink,
  Layers,
  Play,
  Radio,
  RefreshCw,
  Sparkles,
  Square,
  Tv,
  Video,
} from "lucide-react";
import { api, getApiBaseUrl } from "../../lib/api";
import type { ObsState, OrbState, OverlayStatus, StreamChatState } from "../../lib/types";
import { AteneaOrb } from "../ui/AteneaOrb";
import { spawnClickSpark } from "../ui/ClickSpark";
import { SpotlightCard } from "../ui/SpotlightCard";

const ESCENAS_FALLBACK = [
  "Charla / Cámara",
  "Juego / Pantalla",
  "Pausa / BRB",
  "Starting Soon",
  "Fin de Stream",
];

interface ObsViewProps {
  orbState: OrbState;
  gameMode: boolean;
  onSelectEmotion: (emocion: string, duracion: number) => void;
  onToast: (text: string, level?: "info" | "ok" | "warn" | "error") => void;
}

export const ObsView: React.FC<ObsViewProps> = ({
  orbState,
  gameMode,
  onSelectEmotion,
  onToast,
}) => {
  const [obs, setObs] = useState<ObsState>({});
  const [overlay, setOverlay] = useState<OverlayStatus>({});
  const [chatState, setChatState] = useState<StreamChatState>({});
  const [twitch, setTwitch] = useState("");
  const [kick, setKick] = useState("");
  const [tiktok, setTiktok] = useState("");
  const [loading, setLoading] = useState(false);

  const reload = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const [o, ov, ch] = await Promise.all([
        api.obsEstado().catch(() => ({} as ObsState)),
        api.overlayEstado().catch(() => ({} as OverlayStatus)),
        api.obsChatMensajes(40).catch(() => ({} as StreamChatState)),
      ]);
      setObs(o);
      setOverlay(ov);
      setChatState(ch);
      if (ch.canales) {
        setTwitch((prev) => prev || ch.canales?.twitch || "");
        setKick((prev) => prev || ch.canales?.kick || "");
        setTiktok((prev) => prev || ch.canales?.tiktok || "");
      }
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    reload();
    const id = setInterval(() => reload(true), 4000);
    return () => clearInterval(id);
  }, [reload]);

  const baseUrl = getApiBaseUrl();
  const urlEsfera = `${baseUrl}/overlay`;
  const urlChatObs = `${baseUrl}/overlay/chat`;
  const escenas =
    obs.escenas && obs.escenas.length > 0
      ? obs.escenas.slice(0, 12)
      : ESCENAS_FALLBACK;

  const copyText = (txt: string, label: string) => {
    navigator.clipboard.writeText(txt).catch(() => {});
    onToast(`${label} copiado al portapapeles`, "ok");
  };

  const runObsAction = async (fn: () => Promise<{ mensaje?: string }>, fallback: string) => {
    try {
      const res = await fn();
      onToast(res.mensaje || fallback, "ok");
      reload(true);
    } catch (err) {
      onToast((err as Error).message, "error");
    }
  };

  const platBadge = (name: string, color: string, statusRaw?: string) => {
    const st = (statusRaw || "offline").toLowerCase();
    const live = st.includes("vivo") || st.includes("conectado") || st === "ok";
    return (
      <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full glass-panel text-xs">
        <span
          className="w-2 h-2 rounded-full"
          style={{
            background: live ? color : "#64748B",
            boxShadow: live ? `0 0 8px ${color}` : undefined,
          }}
        />
        <span className="font-medium text-white">{name}</span>
        <span className="text-[#9FB0CE]">{statusRaw || "Offline"}</span>
      </div>
    );
  };

  return (
    <div className="h-full overflow-y-auto p-5 sm:p-6 space-y-5 animate-view-in">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold text-white">Overlays y OBS Studio</h1>
          <p className="text-xs text-[#9FB0CE]">
            Control en vivo de escenas, overlay 3D nativo en escritorio y chat multiplataforma.
          </p>
        </div>
        <button
          type="button"
          onClick={() => reload()}
          className="btn-glass px-3.5 py-2 rounded-xl text-xs font-medium flex items-center gap-1.5 cursor-pointer"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          Actualizar
        </button>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {/* OBS Studio Control */}
        <SpotlightCard className="p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Tv className="w-4 h-4 text-sky-300" />
              <h2 className="text-sm font-semibold text-white">OBS Studio</h2>
            </div>
            <span
              className={`px-2.5 py-1 rounded-full text-[11px] font-medium border ${
                obs.conectado
                  ? "bg-emerald-400/15 text-emerald-300 border-emerald-400/30"
                  : "bg-white/5 text-[#9FB0CE] border-white/10"
              }`}
            >
              {obs.conectado ? "Conectado" : "Desconectado"}
              {obs.escena_actual ? ` · ${obs.escena_actual}` : ""}
              {" · "}
              {obs.transmitiendo ? "En vivo" : "Inactivo"}
              {" · "}
              {obs.grabando ? "Grabando" : "Sin grabar"}
            </span>
          </div>

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={(e) => {
                spawnClickSpark(e.clientX, e.clientY);
                runObsAction(api.obsDirecto, "Estado de directo actualizado");
              }}
              className="btn-primary-glass px-3.5 py-2 rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
            >
              <Radio className="w-3.5 h-3.5" />
              {obs.transmitiendo ? "Detener directo" : "Iniciar directo"}
            </button>
            <button
              type="button"
              onClick={() => runObsAction(api.obsGrabar, "Estado de grabación actualizado")}
              className="btn-glass px-3.5 py-2 rounded-xl text-xs font-medium flex items-center gap-1.5 cursor-pointer"
            >
              <Video className="w-3.5 h-3.5" />
              {obs.grabando ? "Detener grabación" : "Grabar"}
            </button>
            <button
              type="button"
              onClick={() =>
                runObsAction(api.capturarPantalla, "Captura de pantalla lista")
              }
              className="btn-glass px-3.5 py-2 rounded-xl text-xs font-medium flex items-center gap-1.5 cursor-pointer"
            >
              <Camera className="w-3.5 h-3.5" />
              Capturar pantalla
            </button>
          </div>

          <div className="space-y-2">
            <div className="text-[11px] uppercase tracking-wider font-semibold text-[#7C8DB0]">
              Escenas
            </div>
            <div className="flex flex-wrap gap-2">
              {escenas.map((esc) => {
                const isCurrent = obs.escena_actual === esc;
                return (
                  <button
                    key={esc}
                    type="button"
                    onClick={() =>
                      runObsAction(() => api.obsEscena(esc), `Escena: ${esc}`)
                    }
                    className={`px-3 py-1.5 rounded-xl text-xs font-medium cursor-pointer transition border ${
                      isCurrent
                        ? "bg-sky-400/22 text-white border-sky-300/45"
                        : "bg-white/[0.04] text-[#C8D5EC] border-white/10 hover:bg-white/[0.09]"
                    }`}
                  >
                    {esc}
                  </button>
                );
              })}
            </div>
          </div>
        </SpotlightCard>

        {/* Native 3D Desktop Overlay Control */}
        <SpotlightCard className="p-5 space-y-4">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-purple-300" />
              <h2 className="text-sm font-semibold text-white">
                Overlay 3D de escritorio
              </h2>
            </div>
            <div className="flex items-center gap-1.5 text-[11px]">
              <span
                className={`px-2.5 py-0.5 rounded-full border ${
                  overlay.avatar_escritorio
                    ? "bg-emerald-400/15 text-emerald-300 border-emerald-400/30"
                    : "bg-white/5 text-[#9FB0CE] border-white/10"
                }`}
              >
                Avatar 3D: {overlay.avatar_escritorio ? "Activo" : "Retirado"}
              </span>
              <span
                className={`px-2.5 py-0.5 rounded-full border ${
                  overlay.proceso_activo
                    ? "bg-sky-400/15 text-sky-300 border-sky-400/30"
                    : "bg-white/5 text-[#9FB0CE] border-white/10"
                }`}
              >
                Voz BG: {overlay.proceso_activo ? "Activa" : "Detenida"}
              </span>
            </div>
          </div>

          <p className="text-xs text-[#9FB0CE] leading-relaxed">
            Atenea utiliza <b>atenea-overlay.exe</b> (motor nativo 3D VRM con física de cabello y atajo global <code className="px-1.5 py-0.5 rounded bg-white/10 text-sky-200">Ctrl+Shift+A</code>) junto a la escucha de micrófono en segundo plano.
          </p>

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={(e) => {
                spawnClickSpark(e.clientX, e.clientY);
                runObsAction(api.overlayDesktopToggle, "Estado del avatar 3D actualizado");
              }}
              className="btn-primary-glass px-3.5 py-2 rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
            >
              <Play className="w-3.5 h-3.5" />
              {overlay.avatar_escritorio ? "Retirar avatar 3D" : "Llamar a Atenea al escritorio"}
            </button>
            <button
              type="button"
              onClick={() =>
                runObsAction(api.overlayAbrir, "Escucha de voz iniciada en segundo plano")
              }
              className="btn-glass px-3.5 py-2 rounded-xl text-xs font-medium cursor-pointer"
            >
              Activar escucha de voz
            </button>
            <button
              type="button"
              onClick={() =>
                runObsAction(api.overlayCerrar, "Overlay y escucha detenidos")
              }
              className="btn-danger-glass px-3.5 py-2 rounded-xl text-xs font-medium flex items-center gap-1.5 cursor-pointer"
            >
              <Square className="w-3.5 h-3.5" />
              Detener todo
            </button>
          </div>
        </SpotlightCard>

        {/* Browser Source para OBS */}
        <SpotlightCard className="p-5 space-y-4">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Layers className="w-4 h-4 text-sky-300" />
              <h2 className="text-sm font-semibold text-white">
                Fuente de navegador para OBS
              </h2>
            </div>
            <AteneaOrb
              size={44}
              emocion={orbState.emocion}
              colorOverride={orbState.color}
              hablando={orbState.hablando}
              gameMode={gameMode}
              onSelectEmotion={onSelectEmotion}
              title="Clic derecho: probar emoción del orbe en OBS"
            />
          </div>

          <div className="space-y-3">
            <div>
              <label className="text-xs text-[#9FB0CE] block mb-1">
                URL de Esfera (Browser Source)
              </label>
              <div className="flex gap-2">
                <input
                  type="text"
                  readOnly
                  value={urlEsfera}
                  className="input-glass flex-1 px-3 py-2 text-xs font-mono select-text"
                />
                <button
                  type="button"
                  onClick={() => copyText(urlEsfera, "URL de Esfera")}
                  className="btn-glass px-3 py-2 rounded-xl text-xs flex items-center gap-1.5 cursor-pointer"
                >
                  <Copy className="w-3.5 h-3.5" />
                  Copiar
                </button>
              </div>
            </div>

            <div className="p-3 rounded-xl bg-white/[0.04] border border-white/10 text-xs text-[#B9C6E0]">
              Para capturar el avatar 3D en OBS usa <b>Captura de ventana / juego</b> apuntando a <span className="font-mono text-sky-200">atenea-overlay.exe</span> (con transparencia habilitada).
            </div>
          </div>
        </SpotlightCard>

        {/* Multi-platform Stream Chat */}
        <SpotlightCard className="p-5 space-y-4">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-white">
              Chat Multiplataforma (Twitch · Kick · TikTok)
            </h2>
          </div>

          <div className="flex flex-wrap gap-2">
            {platBadge("Twitch", "#9146FF", chatState.estados?.twitch)}
            {platBadge("Kick", "#53FC18", chatState.estados?.kick)}
            {platBadge("TikTok", "#FE2C55", chatState.estados?.tiktok)}
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
            <input
              type="text"
              value={twitch}
              onChange={(e) => setTwitch(e.target.value)}
              placeholder="Twitch (sin #)"
              className="input-glass px-3 py-2 text-xs"
            />
            <input
              type="text"
              value={kick}
              onChange={(e) => setKick(e.target.value)}
              placeholder="Usuario Kick"
              className="input-glass px-3 py-2 text-xs"
            />
            <input
              type="text"
              value={tiktok}
              onChange={(e) => setTiktok(e.target.value)}
              placeholder="TikTok (sin @)"
              className="input-glass px-3 py-2 text-xs"
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2">
            <button
              type="button"
              onClick={() =>
                runObsAction(
                  () => api.obsChatConectar(twitch.trim(), kick.trim(), tiktok.trim()),
                  "Canales de chat conectados"
                )
              }
              className="btn-primary-glass px-4 py-2 rounded-xl text-xs font-semibold cursor-pointer"
            >
              Conectar canales
            </button>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => copyText(urlChatObs, "Link chat OBS")}
                className="btn-glass px-3 py-1.5 rounded-xl text-xs flex items-center gap-1.5 cursor-pointer"
              >
                <Copy className="w-3.5 h-3.5" />
                Copiar link OBS
              </button>
              <a
                href={urlChatObs}
                target="_blank"
                rel="noreferrer"
                className="btn-glass px-3 py-1.5 rounded-xl text-xs flex items-center gap-1.5"
              >
                <ExternalLink className="w-3.5 h-3.5" />
                Vista previa
              </a>
            </div>
          </div>

          {/* Historial fijo de seguidores y donaciones para que nunca se pierdan */}
          {chatState.alertas && chatState.alertas.length > 0 && (
            <div className="rounded-xl bg-amber-500/[0.07] border border-amber-400/25 p-3 space-y-1.5">
              <div className="text-[11px] uppercase tracking-wider font-bold text-amber-300 flex items-center justify-between">
                <span>Seguidores y Donaciones recientes</span>
                <span className="text-[10px] font-medium text-amber-200/80">
                  {chatState.alertas.length}
                </span>
              </div>
              <div className="max-h-36 overflow-y-auto space-y-1.5">
                {chatState.alertas
                  .slice(-10)
                  .reverse()
                  .map((a, idx) => {
                    const isFollow = (a.tipo || "").toLowerCase() === "seguidor";
                    const hora = a.timestamp
                      ? new Date(a.timestamp * 1000).toLocaleTimeString([], {
                          hour: "2-digit",
                          minute: "2-digit",
                        })
                      : "";
                    return (
                      <div
                        key={a.id ?? idx}
                        className={`text-xs rounded-lg px-2.5 py-1.5 border flex items-center justify-between gap-2 ${
                          isFollow
                            ? "bg-emerald-500/15 border-emerald-400/35 text-emerald-100"
                            : "bg-amber-500/18 border-amber-400/45 text-amber-50"
                        }`}
                      >
                        <div className="min-w-0">
                          <span className="uppercase text-[10px] font-bold px-1.5 py-0.5 rounded bg-black/30 mr-1.5">
                            {a.plataforma || "chat"}
                          </span>
                          <span className="font-bold text-white mr-1">
                            {a.usuario || "Usuario"}
                          </span>
                          <span className="text-white/90">{a.texto}</span>
                        </div>
                        <div className="flex items-center gap-1.5 shrink-0">
                          {a.meta?.valor && (
                            <span className="text-[10px] font-bold px-1.5 py-0.5 rounded-full bg-black/35 text-amber-200">
                              {a.meta.valor}
                            </span>
                          )}
                          {hora && (
                            <span className="text-[10px] text-white/55">{hora}</span>
                          )}
                        </div>
                      </div>
                    );
                  })}
              </div>
            </div>
          )}

          {/* Live messages feed (fixed dead data from Qt UI!) */}
          <div className="rounded-xl bg-[#060A16]/70 border border-white/10 p-3 max-h-48 overflow-y-auto space-y-1.5">
            {(() => {
              const visibles = (chatState.mensajes || []).filter(
                (m) => (m.tipo || "mensaje").toLowerCase() !== "entrada"
              );
              if (visibles.length === 0) {
                return (
                  <div className="text-xs text-[#7C8DB0] text-center py-4">
                    Sin mensajes en vivo todavía
                  </div>
                );
              }
              return visibles.slice(-25).map((m, i) => {
                const tipo = (m.tipo || "mensaje").toLowerCase();
                const isFollow = tipo === "seguidor";
                const isDon = tipo === "donacion" || tipo === "regalo";
                if (isFollow || isDon) {
                  return (
                    <div
                      key={m.id ?? i}
                      className={`text-xs leading-snug select-text rounded-lg px-2.5 py-1.5 border ${
                        isFollow
                          ? "bg-emerald-500/15 border-emerald-400/40 text-emerald-100"
                          : "bg-amber-500/18 border-amber-400/50 text-amber-50"
                      }`}
                    >
                      <span className="uppercase text-[10px] font-bold px-1.5 py-0.5 rounded bg-black/30 mr-1.5">
                        {m.plataforma || "chat"} · {isFollow ? "SEGUIDOR" : "DONACIÓN"}
                      </span>
                      <span className="font-bold text-white mr-1">
                        {m.usuario || "usuario"}
                      </span>
                      <span>{m.texto}</span>
                    </div>
                  );
                }
                return (
                  <div key={m.id ?? i} className="text-xs leading-snug select-text">
                    <span className="uppercase text-[10px] font-semibold px-1.5 py-0.5 rounded bg-white/10 text-sky-300 mr-1.5">
                      {m.plataforma || "chat"}
                    </span>
                    <span className="font-semibold text-white mr-1.5">
                      {m.usuario || "usuario"}:
                    </span>
                    <span className="text-[#D5E1F6]">{m.texto}</span>
                  </div>
                );
              });
            })()}
          </div>
        </SpotlightCard>
      </div>
    </div>
  );
};
