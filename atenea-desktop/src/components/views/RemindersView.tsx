import React, { useCallback, useEffect, useState } from "react";
import { Bell, CalendarClock, Plus, Trash2 } from "lucide-react";
import { api } from "../../lib/api";
import type { ReminderItem } from "../../lib/types";
import { spawnClickSpark } from "../ui/ClickSpark";
import { SpotlightCard } from "../ui/SpotlightCard";
import { WheelSafeNumberInput } from "../ui/WheelSafeInputs";

interface RemindersViewProps {
  onToast: (text: string, level?: "info" | "ok" | "warn" | "error") => void;
}

function defaultLocalDateTime(): string {
  const d = new Date(Date.now() + 60 * 60 * 1000);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(
    d.getHours()
  )}:${pad(d.getMinutes())}`;
}

export const RemindersView: React.FC<RemindersViewProps> = ({ onToast }) => {
  const [items, setItems] = useState<ReminderItem[]>([]);
  const [mode, setMode] = useState<"fecha" | "minutos" | "diario">("fecha");
  const [titulo, setTitulo] = useState("");
  const [instruccion, setInstruccion] = useState("");
  const [fechaHora, setFechaHora] = useState(defaultLocalDateTime);
  const [enMinutos, setEnMinutos] = useState(15);
  const [horaDiaria, setHoraDiaria] = useState("09:00");

  const reload = useCallback(async () => {
    try {
      const res = await api.listarRecordatorios();
      setItems(res.recordatorios || []);
    } catch {
      // silent
    }
  }, []);

  useEffect(() => {
    reload();
  }, [reload]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!titulo.trim()) {
      onToast("Escribe un título para el recordatorio", "warn");
      return;
    }
    try {
      const payload: {
        titulo: string;
        instruccion?: string;
        fecha_hora?: string;
        hora_diaria?: string;
        en_minutos?: number;
      } = {
        titulo: titulo.trim(),
        instruccion: instruccion.trim() || titulo.trim(),
      };
      if (mode === "fecha") {
        payload.fecha_hora = fechaHora.replace("T", " ");
      } else if (mode === "minutos") {
        payload.en_minutos = Math.max(1, enMinutos);
      } else {
        payload.hora_diaria = horaDiaria;
      }

      await api.crearRecordatorio(payload);
      setTitulo("");
      setInstruccion("");
      setFechaHora(defaultLocalDateTime());
      await reload();
      onToast("Recordatorio programado", "ok");
    } catch (err) {
      onToast((err as Error).message, "error");
    }
  };

  const handleDelete = async (id: string) => {
    try {
      await api.eliminarRecordatorio(id);
      setItems((prev) => prev.filter((x) => x.id !== id));
      onToast("Recordatorio eliminado", "ok");
    } catch (err) {
      onToast((err as Error).message, "error");
    }
  };

  return (
    <div className="h-full overflow-y-auto p-5 sm:p-6 space-y-5 animate-view-in max-w-4xl mx-auto w-full">
      <div>
        <h1 className="text-lg font-semibold text-white">Recordatorios</h1>
        <p className="text-xs text-[#9FB0CE]">
          Programa avisos puntuales, temporizadores rápidos o rutinas diarias con Atenea.
        </p>
      </div>

      {/* Create Form */}
      <SpotlightCard className="p-5">
        <form onSubmit={handleCreate} className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-sm font-semibold text-white">
              Nuevo recordatorio
            </span>
            <div className="inline-flex rounded-xl bg-white/[0.05] border border-white/10 p-1 text-xs">
              {(
                [
                  { id: "fecha", label: "Fecha y hora" },
                  { id: "minutos", label: "En X minutos" },
                  { id: "diario", label: "Diario" },
                ] as const
              ).map((m) => (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => setMode(m.id)}
                  className={`px-3 py-1 rounded-lg cursor-pointer transition ${
                    mode === m.id
                      ? "bg-sky-400/25 text-white border border-sky-300/35 font-medium"
                      : "text-[#9FB0CE] hover:text-white"
                  }`}
                >
                  {m.label}
                </button>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <div>
              <label className="text-xs text-[#9FB0CE] block mb-1">Título</label>
              <input
                type="text"
                value={titulo}
                onChange={(e) => setTitulo(e.target.value)}
                placeholder="Ej. Tomar descanso, Revisar stream…"
                className="input-glass w-full px-3 py-2 text-xs"
              />
            </div>

            {mode === "fecha" && (
              <div>
                <label className="text-xs text-[#9FB0CE] block mb-1">
                  Fecha y hora
                </label>
                <input
                  type="datetime-local"
                  value={fechaHora}
                  onChange={(e) => setFechaHora(e.target.value)}
                  className="input-glass w-full px-3 py-2 text-xs font-mono"
                />
              </div>
            )}

            {mode === "minutos" && (
              <div>
                <label className="text-xs text-[#9FB0CE] block mb-1">
                  Avisar dentro de (minutos)
                </label>
                <WheelSafeNumberInput
                  value={enMinutos}
                  onChange={setEnMinutos}
                  min={1}
                  max={1440}
                  step={5}
                />
              </div>
            )}

            {mode === "diario" && (
              <div>
                <label className="text-xs text-[#9FB0CE] block mb-1">
                  Hora diaria (24h)
                </label>
                <input
                  type="time"
                  value={horaDiaria}
                  onChange={(e) => setHoraDiaria(e.target.value)}
                  className="input-glass w-full px-3 py-2 text-xs font-mono"
                />
              </div>
            )}
          </div>

          <div>
            <label className="text-xs text-[#9FB0CE] block mb-1">
              Instrucción o mensaje adicional (opcional)
            </label>
            <input
              type="text"
              value={instruccion}
              onChange={(e) => setInstruccion(e.target.value)}
              placeholder="Qué debe decirte o hacer Atenea al llegar la hora…"
              className="input-glass w-full px-3 py-2 text-xs"
            />
          </div>

          <div className="flex justify-end">
            <button
              type="submit"
              onClick={(e) => spawnClickSpark(e.clientX, e.clientY)}
              className="btn-primary-glass px-4 py-2 rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
            >
              <Plus className="w-3.5 h-3.5" />
              Programar recordatorio
            </button>
          </div>
        </form>
      </SpotlightCard>

      {/* Active Reminders */}
      <div className="space-y-2.5">
        <h2 className="text-xs uppercase tracking-wider font-semibold text-[#7C8DB0]">
          Activos ({items.length})
        </h2>
        {items.length === 0 ? (
          <SpotlightCard className="p-8 text-center text-xs text-[#7C8DB0]">
            No tienes recordatorios programados todavía.
          </SpotlightCard>
        ) : (
          items.map((item) => (
            <SpotlightCard
              key={item.id}
              className="p-4 flex items-center justify-between gap-4"
            >
              <div className="flex items-start gap-3 min-w-0">
                <div className="w-9 h-9 rounded-xl bg-sky-400/18 border border-sky-300/30 flex items-center justify-center text-sky-300 shrink-0">
                  <Bell className="w-4 h-4" />
                </div>
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-white truncate">
                    {item.titulo}
                  </div>
                  <div className="text-xs text-[#9FB0CE] flex items-center gap-1.5 mt-0.5">
                    <CalendarClock className="w-3.5 h-3.5 text-sky-300 shrink-0" />
                    <span>
                      Programado para: {item.proxima_ejecucion || "Próximamente"}
                    </span>
                  </div>
                </div>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                {item.tipo && (
                  <span className="px-2.5 py-1 rounded-full text-[11px] bg-white/[0.06] border border-white/10 text-[#C8D5EC]">
                    {item.tipo}
                  </span>
                )}
                <button
                  type="button"
                  onClick={() => handleDelete(item.id)}
                  className="btn-danger-glass px-3 py-1.5 rounded-xl text-xs flex items-center gap-1 cursor-pointer"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  Eliminar
                </button>
              </div>
            </SpotlightCard>
          ))
        )}
      </div>
    </div>
  );
};
