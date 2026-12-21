import React, { useCallback, useEffect, useRef, useState } from "react";
import QRCode from "qrcode";
import {
  Camera,
  Clipboard,
  FolderOpen,
  Maximize2,
  PhoneCall,
  PhoneOff,
  RefreshCw,
  Send,
  Smartphone,
  Upload,
  Wifi,
  X,
} from "lucide-react";
import { api } from "../../lib/api";
import type { DeskLinkState } from "../../lib/types";
import { spawnClickSpark } from "../ui/ClickSpark";
import { SpotlightCard } from "../ui/SpotlightCard";
import { SquishSwitch } from "../ui/SquishSwitch";

interface DevicesViewProps {
  onToast: (text: string, level?: "info" | "ok" | "warn" | "error") => void;
}

export const DevicesView: React.FC<DevicesViewProps> = ({ onToast }) => {
  const [state, setState] = useState<DeskLinkState>({});
  const [qrUrl, setQrUrl] = useState<string>("");
  const [frameUrl, setFrameUrl] = useState<string | null>(null);
  const [enlargedCam, setEnlargedCam] = useState(false);
  const [clipText, setClipText] = useState("");
  const [sharePath, setSharePath] = useState("");
  const prevFrameRef = useRef<string | null>(null);

  const loadState = useCallback(async () => {
    try {
      const s = await api.dispositivosEstado();
      setState(s);
    } catch {
      // silent poll
    }
  }, []);

  // Poll DeskLink state every 3s
  useEffect(() => {
    loadState();
    const id = setInterval(loadState, 3000);
    return () => clearInterval(id);
  }, [loadState]);

  // Generate QR code whenever url_qr changes
  useEffect(() => {
    const raw = state.url_qr || state.url || "";
    if (!raw) {
      setQrUrl("");
      return;
    }
    QRCode.toDataURL(raw, {
      width: 164,
      margin: 1,
      color: { dark: "#090D1A", light: "#F8FAFC" },
    })
      .then(setQrUrl)
      .catch(() => setQrUrl(""));
  }, [state.url_qr, state.url]);

  // Poll Ojos camera frame (1200ms preview, 700ms enlarged)
  useEffect(() => {
    if (!state.ojos?.activo) return;
    let active = true;
    const intervalMs = enlargedCam ? 700 : 1200;

    const pull = async () => {
      const url = await api.ojosFrameBlobUrl();
      if (!active) {
        if (url) URL.revokeObjectURL(url);
        return;
      }
      if (url) {
        if (prevFrameRef.current) URL.revokeObjectURL(prevFrameRef.current);
        prevFrameRef.current = url;
        setFrameUrl(url);
      }
    };
    pull();
    const id = setInterval(pull, intervalMs);
    return () => {
      active = false;
      clearInterval(id);
    };
  }, [state.ojos?.activo, enlargedCam]);

  useEffect(() => {
    return () => {
      if (prevFrameRef.current) URL.revokeObjectURL(prevFrameRef.current);
    };
  }, []);

  const toggleDeskLink = async () => {
    try {
      const next = state.activo
        ? await api.dispositivosDetener()
        : await api.dispositivosIniciar();
      setState(next);
      onToast(
        next.activo ? "DeskLink iniciado en red local" : "DeskLink detenido",
        "ok"
      );
    } catch (err) {
      onToast((err as Error).message, "error");
    }
  };

  const updatePerm = async (
    key: "permitir_control_remoto" | "sync_portapapeles",
    val: boolean
  ) => {
    const prev = { ...state };
    setState((s) => ({ ...s, [key]: val }));
    try {
      const updated = await api.dispositivosPermisos({ [key]: val });
      setState(updated);
      onToast("Permiso de DeskLink guardado", "ok");
    } catch (err) {
      setState(prev);
      onToast((err as Error).message, "error");
    }
  };

  const handleCallAction = async (accion: "contestar" | "colgar") => {
    try {
      const res = await api.dispositivosLlamada(accion);
      onToast(res.mensaje || `Acción: ${accion}`, "ok");
      loadState();
    } catch (err) {
      onToast((err as Error).message, "error");
    }
  };

  const handleSendClipboard = async () => {
    const txt = clipText.trim();
    if (!txt) return;
    try {
      const res = await api.dispositivosPortapapeles(txt);
      setClipText("");
      onToast(
        `Portapapeles enviado (${res.enviados ?? 1} dispositivo(s))`,
        "ok"
      );
    } catch (err) {
      onToast((err as Error).message, "error");
    }
  };

  const handleSharePath = async (ruta: string) => {
    if (!ruta.trim()) return;
    try {
      const res = await api.dispositivosCompartir(ruta.trim());
      setSharePath("");
      onToast(`Archivo compartido: ${res.archivo?.nombre || ruta}`, "ok");
      loadState();
    } catch (err) {
      onToast((err as Error).message, "error");
    }
  };

  return (
    <div className="h-full overflow-y-auto p-5 sm:p-6 space-y-5 animate-view-in">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold text-white">
            Dispositivos · Atenea DeskLink
          </h1>
          <p className="text-xs text-[#9FB0CE]">
            Vincula tu teléfono por Wi-Fi o cable USB, comparte archivos, portapapeles y cámara en vivo.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span
            className={`px-3 py-1 rounded-full text-xs font-medium border ${
              state.activo
                ? "bg-emerald-400/15 text-emerald-300 border-emerald-400/30"
                : "bg-white/5 text-[#9FB0CE] border-white/10"
            }`}
          >
            {state.activo ? "Activo en LAN" : "Apagado"}
          </span>
          <button
            type="button"
            onClick={(e) => {
              spawnClickSpark(e.clientX, e.clientY);
              toggleDeskLink();
            }}
            className={`${
              state.activo ? "btn-danger-glass" : "btn-primary-glass"
            } px-4 py-2 rounded-xl text-xs font-semibold cursor-pointer`}
          >
            {state.activo ? "Detener DeskLink" : "Iniciar DeskLink"}
          </button>
        </div>
      </div>

      {/* Incoming Call Banner WITH real Contestar / Colgar controls */}
      {state.llamada_activa && (
        <div className="p-4 rounded-2xl bg-emerald-500/15 border border-emerald-400/40 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <span className="pulse-dot bg-emerald-400 text-emerald-400" />
            <div>
              <div className="text-sm font-semibold text-white">
                Llamada entrante: {state.llamada_activa.titulo || "Desconocido"}
              </div>
              {state.llamada_activa.hora && (
                <div className="text-xs text-emerald-200/80">
                  {state.llamada_activa.hora}
                </div>
              )}
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => handleCallAction("contestar")}
              className="btn-primary-glass px-3.5 py-2 rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
            >
              <PhoneCall className="w-3.5 h-3.5" />
              Contestar
            </button>
            <button
              type="button"
              onClick={() => handleCallAction("colgar")}
              className="btn-danger-glass px-3.5 py-2 rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
            >
              <PhoneOff className="w-3.5 h-3.5" />
              Colgar
            </button>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {/* Pairing & Permissions Card */}
        <SpotlightCard className="p-5 space-y-4">
          <div className="flex items-center gap-2">
            <Wifi className="w-4 h-4 text-sky-300" />
            <h2 className="text-sm font-semibold text-white">
              Emparejamiento local y permisos
            </h2>
          </div>

          <div className="flex flex-col sm:flex-row gap-4 items-center sm:items-start">
            <div className="w-36 h-36 rounded-2xl bg-white/95 p-2 flex items-center justify-center shrink-0">
              {qrUrl ? (
                <img src={qrUrl} alt="QR DeskLink" className="w-full h-full rounded-lg" />
              ) : (
                <span className="text-[11px] text-slate-600 text-center px-2">
                  Inicia DeskLink para generar el código QR
                </span>
              )}
            </div>

            <div className="flex-1 space-y-2.5 w-full min-w-0">
              <div className="p-2.5 rounded-xl bg-white/[0.04] border border-white/10">
                <div className="text-[11px] text-[#7C8DB0]">URL local</div>
                <div className="text-xs font-mono text-sky-200 select-text truncate">
                  {state.url || "No disponible"}
                </div>
              </div>

              <div className="flex items-center justify-between gap-2 p-2.5 rounded-xl bg-white/[0.04] border border-white/10">
                <div>
                  <div className="text-[11px] text-[#7C8DB0]">PIN de enlace</div>
                  <div className="text-base font-mono font-bold tracking-widest text-white select-text">
                    {state.pin || "------"}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={async () => {
                    try {
                      const s = await api.dispositivosNuevoPin();
                      setState(s);
                      onToast("PIN renovado", "ok");
                    } catch (err) {
                      onToast((err as Error).message, "error");
                    }
                  }}
                  className="btn-glass px-3 py-1.5 rounded-xl text-xs cursor-pointer"
                >
                  Nuevo PIN
                </button>
              </div>
            </div>
          </div>

          <div className="pt-2 border-t border-white/10 space-y-1">
            <SquishSwitch
              checked={Boolean(state.permitir_control_remoto)}
              onChange={(v) => updatePerm("permitir_control_remoto", v)}
              label="Permitir control remoto de esta PC"
              description="Mouse, teclado y pantalla desde tus dispositivos emparejados."
            />
            <SquishSwitch
              checked={state.sync_portapapeles !== false}
              onChange={(v) => updatePerm("sync_portapapeles", v)}
              label="Sincronizar portapapeles (PC ↔ Dispositivos)"
              description="Comparte texto copiado al instante en tu red local."
            />
          </div>
        </SpotlightCard>

        {/* Ojos de Atenea (USB Rear Camera) */}
        <SpotlightCard className="p-5 space-y-4">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Camera className="w-4 h-4 text-purple-300" />
              <h2 className="text-sm font-semibold text-white">
                Ojos de Atenea (Cámara por cable USB)
              </h2>
            </div>
            <span
              className={`px-2.5 py-0.5 rounded-full text-[11px] font-medium border ${
                state.ojos?.activo && state.ojos?.fresco
                  ? "bg-emerald-400/15 text-emerald-300 border-emerald-400/30"
                  : state.ojos?.activo
                  ? "bg-amber-400/15 text-amber-300 border-amber-400/30"
                  : "bg-white/5 text-[#9FB0CE] border-white/10"
              }`}
            >
              {state.ojos?.activo && state.ojos?.fresco
                ? "En vivo"
                : state.ojos?.activo
                ? "Esperando señal"
                : "Apagados"}
            </span>
          </div>

          <div
            onClick={() => frameUrl && setEnlargedCam(true)}
            className={`relative w-full aspect-video rounded-xl overflow-hidden bg-[#060A16] border border-white/12 flex items-center justify-center ${
              frameUrl ? "cursor-pointer group" : ""
            }`}
          >
            {frameUrl ? (
              <>
                <img
                  src={frameUrl}
                  alt="Vista de cámara de Atenea"
                  className="w-full h-full object-contain"
                />
                <div className="absolute top-2.5 right-2.5 p-1.5 rounded-lg bg-black/55 text-white opacity-0 group-hover:opacity-100 transition">
                  <Maximize2 className="w-3.5 h-3.5" />
                </div>
              </>
            ) : (
              <div className="text-xs text-[#7C8DB0] text-center px-6">
                Conecta tu teléfono por USB y pulsa <b>Ojos por cable</b> para ver la cámara en vivo aquí.
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs text-[#9FB0CE]">
              {state.ojos?.activo && state.ojos?.ancho
                ? `${state.ojos.ancho}×${state.ojos.alto} a ${state.ojos.fps ?? 0} fps · ${state.ojos.dispositivo || "USB"}`
                : "Sin transmisión activa"}
            </span>
            <button
              type="button"
              onClick={async () => {
                try {
                  if (state.ojos?.activo) {
                    await api.ojosCableDetener();
                    setFrameUrl(null);
                    onToast("Cámara USB apagada", "info");
                  } else {
                    await api.ojosCableIniciar();
                    onToast("Iniciando cámara por cable USB…", "ok");
                  }
                  loadState();
                } catch (err) {
                  onToast((err as Error).message, "error");
                }
              }}
              className={`${
                state.ojos?.activo ? "btn-danger-glass" : "btn-primary-glass"
              } px-3.5 py-2 rounded-xl text-xs font-semibold cursor-pointer`}
            >
              {state.ojos?.activo ? "Apagar cable" : "Ojos por cable"}
            </button>
          </div>
        </SpotlightCard>

        {/* Connected Devices & Notifications */}
        <SpotlightCard className="p-5 space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Smartphone className="w-4 h-4 text-sky-300" />
              <h2 className="text-sm font-semibold text-white">
                Dispositivos y notificaciones
              </h2>
            </div>
            <button
              type="button"
              onClick={loadState}
              className="btn-glass px-2.5 py-1.5 rounded-lg text-xs flex items-center gap-1 cursor-pointer"
            >
              <RefreshCw className="w-3 h-3" /> Refrescar
            </button>
          </div>

          <div className="space-y-2">
            {(state.dispositivos || []).length === 0 ? (
              <div className="text-xs text-[#7C8DB0] py-2">
                Ningún dispositivo conectado ahora.
              </div>
            ) : (
              (state.dispositivos || []).map((d, i) => (
                <div
                  key={i}
                  className="flex items-center justify-between px-3 py-2 rounded-xl bg-white/[0.04] border border-white/10 text-xs"
                >
                  <div>
                    <span className="font-medium text-white">{d.nombre}</span>
                    {d.plataforma && (
                      <span className="text-[#7C8DB0] ml-2">{d.plataforma}</span>
                    )}
                  </div>
                  <span
                    className={
                      d.conectado ? "text-emerald-300 font-medium" : "text-[#7C8DB0]"
                    }
                  >
                    {d.conectado ? "En línea" : "Emparejado"}
                  </span>
                </div>
              ))
            )}
          </div>

          <div className="pt-2 border-t border-white/10 space-y-2">
            <div className="text-[11px] uppercase tracking-wider font-semibold text-[#7C8DB0]">
              Últimas notificaciones
            </div>
            {(state.notificaciones || []).length === 0 ? (
              <div className="text-xs text-[#7C8DB0]">Sin notificaciones recientes.</div>
            ) : (
              (state.notificaciones || []).slice(0, 5).map((n, i) => (
                <div
                  key={i}
                  className="text-xs p-2.5 rounded-xl bg-white/[0.03] border border-white/10"
                >
                  <span className="text-[#7C8DB0] mr-1.5">[{n.hora || "--:--"}]</span>
                  <span className="font-semibold text-white">{n.titulo}: </span>
                  <span className="text-[#C8D5EC]">{n.cuerpo}</span>
                </div>
              ))
            )}
          </div>
        </SpotlightCard>

        {/* Files & Clipboard */}
        <SpotlightCard className="p-5 space-y-4">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Clipboard className="w-4 h-4 text-sky-300" />
              <h2 className="text-sm font-semibold text-white">
                Archivos y portapapeles
              </h2>
            </div>
            <button
              type="button"
              onClick={() =>
                api
                  .abrirCarpeta(state.carpeta_recibidos || "~/Downloads/Atenea_Recibidos")
                  .catch((err) => onToast((err as Error).message, "error"))
              }
              className="btn-glass px-3 py-1.5 rounded-xl text-xs flex items-center gap-1.5 cursor-pointer"
            >
              <FolderOpen className="w-3.5 h-3.5" />
              Carpeta recibidos
            </button>
          </div>

          {/* Push Clipboard */}
          <div className="flex gap-2">
            <input
              type="text"
              value={clipText}
              onChange={(e) => setClipText(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleSendClipboard()}
              placeholder="Enviar texto al portapapeles de tus dispositivos…"
              className="input-glass flex-1 px-3 py-2 text-xs"
            />
            <button
              type="button"
              onClick={handleSendClipboard}
              className="btn-primary-glass px-3.5 py-2 rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
            >
              <Send className="w-3.5 h-3.5" />
              Enviar
            </button>
          </div>

          {/* Share local file path */}
          <div className="flex gap-2">
            <input
              type="text"
              value={sharePath}
              onChange={(e) => setSharePath(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && handleSharePath(sharePath)}
              placeholder="Ruta de archivo local a compartir (ej. C:\Users\...)"
              className="input-glass flex-1 px-3 py-2 text-xs font-mono"
            />
            <button
              type="button"
              onClick={() => handleSharePath(sharePath)}
              className="btn-glass px-3.5 py-2 rounded-xl text-xs font-medium flex items-center gap-1.5 cursor-pointer"
            >
              <Upload className="w-3.5 h-3.5" />
              Compartir
            </button>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs pt-1">
            <div className="space-y-1.5">
              <div className="text-[11px] uppercase tracking-wider font-semibold text-[#7C8DB0]">
                Recibidos
              </div>
              {(state.recibidos || []).length === 0 ? (
                <div className="text-[#7C8DB0]">Ninguno</div>
              ) : (
                (state.recibidos || []).slice(0, 5).map((f, i) => (
                  <div
                    key={i}
                    className="px-2.5 py-1.5 rounded-lg bg-white/[0.04] truncate text-[#DCE7FB]"
                  >
                    ⬇ {f.nombre} ({f.tamano_kb ?? 0} KB)
                  </div>
                ))
              )}
            </div>
            <div className="space-y-1.5">
              <div className="text-[11px] uppercase tracking-wider font-semibold text-[#7C8DB0]">
                Compartidos
              </div>
              {(state.compartidos || []).length === 0 ? (
                <div className="text-[#7C8DB0]">Ninguno</div>
              ) : (
                (state.compartidos || []).slice(0, 5).map((f, i) => (
                  <div
                    key={i}
                    className="px-2.5 py-1.5 rounded-lg bg-white/[0.04] truncate text-[#DCE7FB]"
                  >
                    ⬆ {f.nombre} ({f.tamano_kb ?? 0} KB)
                  </div>
                ))
              )}
            </div>
          </div>
        </SpotlightCard>
      </div>

      {/* Enlarged Camera Live Modal */}
      {enlargedCam && frameUrl && (
        <div
          className="fixed inset-0 z-[200] bg-black/80 backdrop-blur-md flex items-center justify-center p-6"
          onClick={() => setEnlargedCam(false)}
        >
          <div
            className="glass-modal rounded-3xl w-full max-w-4xl overflow-hidden animate-view-in"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between px-5 py-3 border-b border-white/10">
              <span className="text-sm font-semibold text-white">
                Ojos de Atenea · Transmisión en vivo
              </span>
              <button
                type="button"
                onClick={() => setEnlargedCam(false)}
                className="p-1.5 rounded-lg hover:bg-white/10 text-[#9FB0CE] cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="bg-black aspect-video flex items-center justify-center">
              <img
                src={frameUrl}
                alt="Ojos en vivo"
                className="w-full h-full object-contain"
              />
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
