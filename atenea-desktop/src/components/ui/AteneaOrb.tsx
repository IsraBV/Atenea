import React, { useEffect, useRef, useState } from "react";
import { MENU_EMOCIONES, resolverPaletaEmocion } from "../../lib/emotions";
import { spawnClickSpark } from "./ClickSpark";

interface AteneaOrbProps {
  size?: number;
  emocion?: string;
  colorOverride?: string;
  hablando?: boolean;
  escuchando?: boolean;
  rms?: number;
  gameMode?: boolean;
  interactive?: boolean;
  onClick?: () => void;
  onSelectEmotion?: (emocion: string, duracion: number) => void;
  title?: string;
}

function hexToRgb(hex: string): [number, number, number] {
  const clean = hex.replace("#", "");
  const full =
    clean.length === 3
      ? clean
          .split("")
          .map((c) => c + c)
          .join("")
      : clean;
  const num = parseInt(full, 16);
  return [(num >> 16) & 255, (num >> 8) & 255, num & 255];
}

function rgba(rgb: [number, number, number], a: number): string {
  return `rgba(${Math.round(rgb[0])}, ${Math.round(rgb[1])}, ${Math.round(rgb[2])}, ${a})`;
}

export const AteneaOrb: React.FC<AteneaOrbProps> = ({
  size = 38,
  emocion = "serena",
  colorOverride = "",
  hablando = false,
  escuchando = false,
  rms = 0,
  gameMode = false,
  interactive = true,
  onClick,
  onSelectEmotion,
  title = "Clic: Modo Esfera Inmersivo · Clic derecho: cambiar emoción",
}) => {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [menuPos, setMenuPos] = useState<{ x: number; y: number } | null>(null);

  const stateRef = useRef({
    emocion,
    colorOverride,
    hablando,
    escuchando,
    rms,
    gameMode,
  });
  stateRef.current = {
    emocion,
    colorOverride,
    hablando,
    escuchando,
    rms,
    gameMode,
  };

  useEffect(() => {
    const close = () => setMenuPos(null);
    if (menuPos) {
      window.addEventListener("click", close);
      window.addEventListener("contextmenu", close);
    }
    return () => {
      window.removeEventListener("click", close);
      window.removeEventListener("contextmenu", close);
    };
  }, [menuPos]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = size * dpr;
    canvas.height = size * dpr;

    let raf = 0;
    let t = 0;
    let lastDraw = 0;
    let curP: [number, number, number] = hexToRgb("#38BDF8");
    let curS: [number, number, number] = hexToRgb("#6E7BF2");

    const draw = (now: number) => {
      raf = requestAnimationFrame(draw);
      const st = stateRef.current;
      const minInterval = st.gameMode ? 66 : size >= 72 ? 22 : 30;
      if (now - lastDraw < minInterval) return;
      lastDraw = now;

      const pal = resolverPaletaEmocion(
        st.escuchando ? "escuchando" : st.emocion,
        st.colorOverride
      );
      const targetP = hexToRgb(pal.primary);
      const targetS = hexToRgb(pal.secondary);
      for (let i = 0; i < 3; i++) {
        curP[i] += (targetP[i] - curP[i]) * 0.1;
        curS[i] += (targetS[i] - curS[i]) * 0.1;
      }

      const speed = st.hablando ? 0.085 : st.escuchando ? 0.07 : 0.04;
      t += speed;

      ctx.save();
      ctx.scale(dpr, dpr);
      ctx.clearRect(0, 0, size, size);

      const cx = size / 2;
      const cy = size / 2;
      const baseR = size * 0.31;
      const audioBoost = st.hablando
        ? 0.11 + Math.abs(Math.sin(t * 2.4)) * 0.08
        : st.escuchando
        ? Math.min(0.24, st.rms * 0.35 + 0.05)
        : 0;
      const breath = Math.sin(t * 1.1) * (size * 0.015);
      const r = baseR * (1 + audioBoost) + breath;

      // Ambient outer glow
      const glow = ctx.createRadialGradient(cx, cy, r * 0.25, cx, cy, size * 0.49);
      glow.addColorStop(0, rgba(curP, 0.58));
      glow.addColorStop(0.55, rgba(curS, 0.22));
      glow.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = glow;
      ctx.beginPath();
      ctx.arc(cx, cy, size * 0.49, 0, Math.PI * 2);
      ctx.fill();

      // Speaking harmonic ripples
      if (st.hablando || st.escuchando) {
        for (let k = 0; k < 2; k++) {
          const phase = ((t * 0.45 + k * 0.5) % 1);
          const rr = st.escuchando
            ? baseR * (1.75 - phase * 0.75)
            : baseR * (1.08 + phase * 0.65);
          ctx.strokeStyle = rgba(curP, (1 - phase) * 0.55);
          ctx.lineWidth = Math.max(1.2, size * 0.02);
          ctx.beginPath();
          ctx.arc(cx, cy, rr, 0, Math.PI * 2);
          ctx.stroke();
        }
      }

      // Pattern-driven organic harmonic corona
      const pts = size >= 72 ? 72 : 42;
      ctx.strokeStyle = rgba(curP, 0.85);
      ctx.lineWidth = Math.max(1.4, size * 0.028);
      ctx.beginPath();
      for (let i = 0; i <= pts; i++) {
        const a = (i / pts) * Math.PI * 2;
        let mod = Math.sin(a * 3 + t * 1.6) * 0.07 + Math.cos(a * 2 - t) * 0.04;
        if (pal.pattern === "gyro") {
          mod = Math.sin(a * 4 + t * 2.2) * 0.09;
        } else if (pal.pattern === "spark" || pal.pattern === "flare") {
          mod = Math.sin(a * 6 + t * 2.8) * 0.1;
        } else if (pal.pattern === "jitter") {
          mod = Math.sin(a * 9 + t * 5.0) * 0.07;
        } else if (pal.pattern === "ripple" || pal.pattern === "voice") {
          mod = Math.sin(a * 5 - t * 3.1) * (0.08 + audioBoost * 0.45);
        }
        const rr = r * (1.18 + mod);
        const x = cx + Math.cos(a) * rr;
        const y = cy + Math.sin(a) * rr;
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.closePath();
      ctx.stroke();

      // Secondary tilted orbital ring for larger orbs
      if (size >= 64) {
        ctx.save();
        ctx.translate(cx, cy);
        ctx.rotate(t * 0.42);
        ctx.scale(1, 0.42);
        ctx.strokeStyle = rgba(curS, 0.5);
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.arc(0, 0, r * 1.45, 0, Math.PI * 2);
        ctx.stroke();
        ctx.restore();

        // Orbital starlight particles
        const particleCount = 12;
        for (let i = 0; i < particleCount; i++) {
          const ang = (i / particleCount) * Math.PI * 2 + t * (0.45 + (i % 3) * 0.14);
          const dist = r * (1.28 + Math.sin(t + i) * 0.16);
          const px = cx + Math.cos(ang) * dist;
          const py = cy + Math.sin(ang) * dist;
          ctx.fillStyle = rgba(i % 2 === 0 ? curP : [255, 255, 255], 0.72);
          ctx.beginPath();
          ctx.arc(px, py, size * 0.014, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      // Luminous inner core sphere
      const core = ctx.createRadialGradient(
        cx - r * 0.3,
        cy - r * 0.3,
        r * 0.08,
        cx,
        cy,
        r
      );
      core.addColorStop(0, "#FFFFFF");
      core.addColorStop(0.38, rgba(curP, 0.98));
      core.addColorStop(0.95, rgba(curS, 0.92));
      core.addColorStop(1, rgba(curS, 0.3));
      ctx.fillStyle = core;
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.fill();

      ctx.restore();
    };

    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [size]);

  const handleContextMenu = (e: React.MouseEvent) => {
    if (!interactive || !onSelectEmotion) return;
    e.preventDefault();
    e.stopPropagation();
    setMenuPos({
      x: Math.min(e.clientX, window.innerWidth - 210),
      y: Math.min(e.clientY, window.innerHeight - 360),
    });
  };

  return (
    <>
      <button
        type="button"
        title={interactive ? title : undefined}
        onClick={(e) => {
          if (!interactive) return;
          spawnClickSpark(e.clientX, e.clientY);
          onClick?.();
        }}
        onContextMenu={handleContextMenu}
        className={`relative inline-flex items-center justify-center rounded-full shrink-0 ${
          interactive
            ? "cursor-pointer transition-transform duration-150 hover:scale-105 active:scale-95"
            : "cursor-default"
        }`}
        style={{ width: size, height: size }}
      >
        <canvas
          ref={canvasRef}
          style={{ width: size, height: size }}
          className="block"
        />
      </button>

      {menuPos && onSelectEmotion && (
        <div
          className="fixed z-[200] w-52 rounded-2xl glass-modal p-1.5 text-xs shadow-2xl"
          style={{ left: menuPos.x, top: menuPos.y }}
          onClick={(e) => e.stopPropagation()}
        >
          <div className="px-2.5 py-1.5 text-[11px] font-semibold text-[#7C8DB0] uppercase tracking-wider">
            Emoción del Orbe
          </div>
          <button
            type="button"
            onClick={() => {
              onSelectEmotion("serena", 0);
              setMenuPos(null);
            }}
            className="w-full text-left px-2.5 py-1.5 rounded-lg hover:bg-white/10 text-[#F8FAFC] flex items-center gap-2 cursor-pointer"
          >
            <span className="w-2.5 h-2.5 rounded-full bg-gradient-to-tr from-sky-400 to-purple-400" />
            <span>Automático (según emoción)</span>
          </button>
          <div className="my-1 border-t border-white/10" />
          {MENU_EMOCIONES.map((em) => (
            <button
              key={em.key}
              type="button"
              onClick={() => {
                onSelectEmotion(em.key, 60);
                setMenuPos(null);
              }}
              className="w-full text-left px-2.5 py-1.5 rounded-lg hover:bg-white/10 text-[#E2ECFF] flex items-center gap-2 cursor-pointer"
            >
              <span
                className="w-2.5 h-2.5 rounded-full shrink-0"
                style={{
                  background: em.primary,
                  boxShadow: `0 0 8px ${em.primary}`,
                }}
              />
              <span>{em.label}</span>
            </button>
          ))}
        </div>
      )}
    </>
  );
};
