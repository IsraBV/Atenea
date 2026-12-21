import React, { useState } from "react";
import { ChevronDown, ChevronRight, Check, AlertCircle, Loader2, ShieldAlert } from "lucide-react";
import type { PasoItem } from "../../lib/types";

interface ReasoningAccordionProps {
  pasos: PasoItem[];
  active?: boolean;
  defaultOpen?: boolean;
}

function formatMs(ms?: number): string {
  if (!ms || ms <= 0) return "";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(2)} s`;
}

export const ReasoningAccordion: React.FC<ReasoningAccordionProps> = ({
  pasos,
  active = false,
  defaultOpen = false,
}) => {
  const [open, setOpen] = useState(defaultOpen);
  if (!pasos.length && !active) return null;

  const totalMs = pasos.reduce((acc, p) => acc + (Number(p.ms) || 0), 0);
  const lastStep = pasos[pasos.length - 1];
  const hasError = pasos.some((p) => (p.estado || "").toLowerCase() === "error");
  const hasPerm = pasos.some((p) => (p.estado || "").toLowerCase().includes("permiso"));

  const statusLabel = active
    ? "En curso"
    : hasError
    ? "Error"
    : hasPerm
    ? "Permiso"
    : "Listo";

  const statusClasses = active
    ? "bg-sky-400/20 text-sky-300 border-sky-400/30"
    : hasError
    ? "bg-rose-400/20 text-rose-300 border-rose-400/30"
    : hasPerm
    ? "bg-amber-400/20 text-amber-300 border-amber-400/30"
    : "bg-emerald-400/15 text-emerald-300 border-emerald-400/25";

  const headline = active
    ? lastStep?.texto || "Procesando solicitud..."
    : `${pasos.length} ${pasos.length === 1 ? "paso" : "pasos"}${
        lastStep?.texto ? ` · ${lastStep.texto}` : ""
      }`;

  return (
    <div className="max-w-lg rounded-2xl glass-panel overflow-hidden">
      {active && <div className="thought-line" />}
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full px-3.5 py-2 flex items-center justify-between gap-2.5 text-left hover:bg-white/[0.04] transition cursor-pointer"
      >
        <div className="flex items-center gap-2 min-w-0">
          {active ? (
            <Loader2 className="w-3.5 h-3.5 text-sky-300 animate-spin shrink-0" />
          ) : hasError ? (
            <AlertCircle className="w-3.5 h-3.5 text-rose-400 shrink-0" />
          ) : (
            <Check className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
          )}
          <span className="text-xs text-[#D5E1F6] truncate">{headline}</span>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          {totalMs > 0 && (
            <span className="text-[11px] font-mono tabular-nums text-[#7C8DB0]">
              {formatMs(totalMs)}
            </span>
          )}
          <span className={`px-2 py-0.5 rounded-full text-[10.5px] font-medium border ${statusClasses}`}>
            {statusLabel}
          </span>
          {open ? (
            <ChevronDown className="w-3.5 h-3.5 text-[#7C8DB0]" />
          ) : (
            <ChevronRight className="w-3.5 h-3.5 text-[#7C8DB0]" />
          )}
        </div>
      </button>

      {open && (
        <div className="px-3.5 pb-3 pt-1 border-t border-white/10 max-h-64 overflow-y-auto space-y-2">
          {pasos.map((p, idx) => {
            const st = (p.estado || "").toLowerCase();
            const icon =
              st === "error" ? (
                <AlertCircle className="w-3.5 h-3.5 text-rose-400 shrink-0 mt-0.5" />
              ) : st.includes("permiso") ? (
                <ShieldAlert className="w-3.5 h-3.5 text-amber-400 shrink-0 mt-0.5" />
              ) : st === "en_curso" || st === "activo" ? (
                <Loader2 className="w-3.5 h-3.5 text-sky-300 animate-spin shrink-0 mt-0.5" />
              ) : (
                <Check className="w-3.5 h-3.5 text-emerald-400 shrink-0 mt-0.5" />
              );

            return (
              <div
                key={idx}
                className="flex items-start gap-2.5 text-xs border-l border-white/10 pl-2.5 ml-1"
              >
                {icon}
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[#E6EFFC] font-medium">
                      {p.texto || p.categoria || "Paso"}
                    </span>
                    {p.ms ? (
                      <span className="text-[10.5px] font-mono text-[#7C8DB0] shrink-0">
                        {formatMs(p.ms)}
                      </span>
                    ) : null}
                  </div>
                  {p.recurso && (
                    <div className="text-[11px] font-mono text-sky-300/85 truncate mt-0.5">
                      {p.recurso}
                    </div>
                  )}
                  {p.detalle && (
                    <div className="text-[11px] text-[#9FB0CE] mt-0.5 whitespace-pre-wrap">
                      {p.detalle}
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
