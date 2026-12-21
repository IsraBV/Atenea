import React, { useState } from "react";
import { Play, Zap } from "lucide-react";
import { RUTINAS_PRESET, type RoutineItem } from "../../lib/types";
import { spawnClickSpark } from "../ui/ClickSpark";
import { SpotlightCard } from "../ui/SpotlightCard";

interface RoutinesViewProps {
  onExecuteRoutine: (frase: string) => void;
}

export const RoutinesView: React.FC<RoutinesViewProps> = ({
  onExecuteRoutine,
}) => {
  const [cat, setCat] = useState<"todas" | RoutineItem["categoria"]>("todas");

  const list =
    cat === "todas"
      ? RUTINAS_PRESET
      : RUTINAS_PRESET.filter((r) => r.categoria === cat);

  return (
    <div className="h-full overflow-y-auto p-5 sm:p-6 space-y-5 animate-view-in">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold text-white">Rutinas rápidas</h1>
          <p className="text-xs text-[#9FB0CE]">
            Dispara cualquiera de las 10 rutinas de Atenea con un clic (equivalente a decírselo por voz).
          </p>
        </div>

        <div className="inline-flex rounded-xl bg-white/[0.05] border border-white/10 p-1 text-xs">
          {(
            [
              { id: "todas", label: "Todas (10)" },
              { id: "stream", label: "Stream" },
              { id: "enfoque", label: "Enfoque" },
              { id: "sistema", label: "Sistema" },
            ] as const
          ).map((c) => (
            <button
              key={c.id}
              type="button"
              onClick={() => setCat(c.id)}
              className={`px-3 py-1 rounded-lg cursor-pointer transition ${
                cat === c.id
                  ? "bg-sky-400/25 text-white border border-sky-300/35 font-medium"
                  : "text-[#9FB0CE] hover:text-white"
              }`}
            >
              {c.label}
            </button>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {list.map((r) => (
          <SpotlightCard
            key={r.id}
            className="p-5 flex flex-col justify-between gap-4"
          >
            <div className="space-y-2">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="w-8 h-8 rounded-xl bg-gradient-to-br from-sky-400/25 to-purple-500/25 border border-sky-300/30 flex items-center justify-center text-sky-200">
                    <Zap className="w-4 h-4" />
                  </span>
                  <h2 className="text-sm font-semibold text-white">{r.titulo}</h2>
                </div>
                <span className="px-2 py-0.5 rounded-full text-[10.5px] uppercase tracking-wider bg-white/[0.06] text-[#9FB0CE] border border-white/10">
                  {r.categoria}
                </span>
              </div>
              <p className="text-xs text-[#B9C6E0] leading-relaxed">
                {r.descripcion}
              </p>
              <div className="text-xs font-mono text-sky-300/90 bg-white/[0.04] px-2.5 py-1.5 rounded-lg border border-white/10">
                “{r.frase}”
              </div>
            </div>

            <div className="flex justify-end">
              <button
                type="button"
                onClick={(e) => {
                  spawnClickSpark(e.clientX, e.clientY);
                  onExecuteRoutine(r.frase);
                }}
                className="btn-primary-glass px-4 py-2 rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
              >
                <Play className="w-3.5 h-3.5" />
                Ejecutar ahora
              </button>
            </div>
          </SpotlightCard>
        ))}
      </div>
    </div>
  );
};
