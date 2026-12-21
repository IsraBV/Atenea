import React, { useCallback, useEffect, useRef, useState } from "react";
import { Check, FileText, Plus, Search, Trash2 } from "lucide-react";
import { api } from "../../lib/api";
import type { LocalNote } from "../../lib/types";
import { spawnClickSpark } from "../ui/ClickSpark";

interface NotesViewProps {
  onToast: (text: string, level?: "info" | "ok" | "warn" | "error") => void;
}

export const NotesView: React.FC<NotesViewProps> = ({ onToast }) => {
  const [notes, setNotes] = useState<LocalNote[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [titulo, setTitulo] = useState("");
  const [contenido, setContenido] = useState("");
  const [search, setSearch] = useState("");
  const [savedFlag, setSavedFlag] = useState(false);
  const saveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const loadNotes = useCallback(async () => {
    try {
      const res = await api.listarNotas();
      const list = res.notas || [];
      setNotes(list);
      if (list.length > 0 && !activeId) {
        setActiveId(list[0].id);
        setTitulo(list[0].titulo);
        setContenido(list[0].contenido);
      }
    } catch {
      // silent
    }
  }, [activeId]);

  useEffect(() => {
    loadNotes();
  }, [loadNotes]);

  const persistNote = useCallback(
    async (id: string | null, t: string, c: string, silent = false) => {
      try {
        const res = await api.guardarNota({
          id: id || undefined,
          titulo: t.trim() || "Nota sin título",
          contenido: c,
        });
        setNotes(res.notas || []);
        if (res.nota?.id) setActiveId(res.nota.id);
        setSavedFlag(true);
        setTimeout(() => setSavedFlag(false), 1600);
        if (!silent) onToast("Nota guardada", "ok");
      } catch (err) {
        onToast((err as Error).message, "error");
      }
    },
    [onToast]
  );

  // Debounced auto-save whenever user edits an open note
  const scheduleAutoSave = (id: string | null, t: string, c: string) => {
    if (saveTimerRef.current) clearTimeout(saveTimerRef.current);
    saveTimerRef.current = setTimeout(() => {
      if (t.trim() || c.trim()) {
        persistNote(id, t, c, true);
      }
    }, 650);
  };

  const handleNew = async () => {
    const res = await api
      .guardarNota({ titulo: "Nueva nota", contenido: "" })
      .catch(() => null);
    if (res) {
      setNotes(res.notas || []);
      setActiveId(res.nota.id);
      setTitulo(res.nota.titulo);
      setContenido("");
    }
  };

  const handleDelete = async (id: string) => {
    try {
      const res = await api.eliminarNota(id);
      const nextList = res.notas || [];
      setNotes(nextList);
      if (activeId === id) {
        if (nextList.length > 0) {
          setActiveId(nextList[0].id);
          setTitulo(nextList[0].titulo);
          setContenido(nextList[0].contenido);
        } else {
          setActiveId(null);
          setTitulo("");
          setContenido("");
        }
      }
      onToast("Nota eliminada", "ok");
    } catch (err) {
      onToast((err as Error).message, "error");
    }
  };

  const filtered = notes.filter(
    (n) =>
      !search.trim() ||
      n.titulo.toLowerCase().includes(search.toLowerCase()) ||
      n.contenido.toLowerCase().includes(search.toLowerCase())
  );

  return (
    <div className="h-full flex min-h-0 animate-view-in">
      {/* Left Notes List */}
      <aside className="w-64 shrink-0 glass-subpanel flex flex-col p-3 gap-2.5">
        <div className="flex items-center justify-between gap-2">
          <span className="text-sm font-semibold text-white">Notas locales</span>
          <button
            type="button"
            onClick={(e) => {
              spawnClickSpark(e.clientX, e.clientY);
              handleNew();
            }}
            className="btn-primary-glass p-1.5 rounded-lg cursor-pointer"
            title="Nueva nota"
          >
            <Plus className="w-4 h-4" />
          </button>
        </div>

        <div className="relative">
          <Search className="w-3.5 h-3.5 text-[#7C8DB0] absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Buscar notas…"
            className="input-glass w-full pl-8 pr-3 py-1.5 text-xs"
          />
        </div>

        <div className="flex-1 overflow-y-auto space-y-1">
          {filtered.length === 0 ? (
            <div className="text-xs text-[#7C8DB0] text-center py-8">
              Crea tu primera nota
            </div>
          ) : (
            filtered.map((n) => (
              <div
                key={n.id}
                onClick={() => {
                  setActiveId(n.id);
                  setTitulo(n.titulo);
                  setContenido(n.contenido);
                }}
                className={`group flex items-center justify-between gap-2 px-3 py-2 rounded-xl cursor-pointer transition ${
                  activeId === n.id
                    ? "bg-gradient-to-r from-sky-400/20 to-purple-500/18 border border-sky-300/30 text-white"
                    : "hover:bg-white/[0.06] border border-transparent text-[#C8D5EC]"
                }`}
              >
                <div className="min-w-0 flex-1">
                  <div className="text-xs font-medium truncate">{n.titulo}</div>
                  <div className="text-[10.5px] text-[#7C8DB0] truncate">
                    {n.actualizada || "Local"}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    handleDelete(n.id);
                  }}
                  className="opacity-0 group-hover:opacity-100 p-1 rounded hover:bg-rose-500/20 text-[#9FB0CE] hover:text-rose-300 cursor-pointer"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
            ))
          )}
        </div>
      </aside>

      {/* Right Editor */}
      <div className="flex-1 flex flex-col min-w-0 p-5 sm:p-6 gap-3">
        {!activeId && notes.length === 0 ? (
          <div className="flex-1 flex flex-col items-center justify-center gap-3 text-center">
            <FileText className="w-10 h-10 text-sky-300/60" />
            <p className="text-sm text-[#B9C6E0]">
              Tus notas se guardan automáticamente en disco local.
            </p>
            <button
              type="button"
              onClick={handleNew}
              className="btn-primary-glass px-4 py-2 rounded-xl text-xs font-semibold cursor-pointer"
            >
              Crear primera nota
            </button>
          </div>
        ) : (
          <>
            <div className="flex items-center justify-between gap-3">
              <input
                type="text"
                value={titulo}
                onChange={(e) => {
                  setTitulo(e.target.value);
                  scheduleAutoSave(activeId, e.target.value, contenido);
                }}
                placeholder="Título de la nota…"
                className="flex-1 bg-transparent text-lg font-semibold text-white outline-none placeholder:text-[#7C8DB0] select-text"
              />
              <div className="flex items-center gap-2 text-xs">
                {savedFlag && (
                  <span className="inline-flex items-center gap-1 text-emerald-300">
                    <Check className="w-3.5 h-3.5" /> Guardado
                  </span>
                )}
                {activeId && (
                  <button
                    type="button"
                    onClick={() => handleDelete(activeId)}
                    className="btn-danger-glass px-3 py-1.5 rounded-xl text-xs flex items-center gap-1 cursor-pointer"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                    Borrar
                  </button>
                )}
              </div>
            </div>

            <textarea
              value={contenido}
              onChange={(e) => {
                setContenido(e.target.value);
                scheduleAutoSave(activeId, titulo, e.target.value);
              }}
              placeholder="Escribe aquí tus apuntes, ideas o comandos…"
              className="flex-1 input-glass p-4 text-[13.5px] leading-relaxed resize-none select-text"
            />
          </>
        )}
      </div>
    </div>
  );
};
