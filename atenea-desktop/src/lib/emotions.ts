export interface EmotionPalette {
  key: string;
  primary: string;
  secondary: string;
  glow: string;
  label: string;
  pattern:
    | "orbital"
    | "gyro"
    | "spark"
    | "rain"
    | "flare"
    | "ripple"
    | "radar"
    | "crown"
    | "bloom"
    | "jitter"
    | "voice";
}

export const EMOCIONES_ORBE: Record<string, EmotionPalette> = {
  serena: {
    key: "serena",
    primary: "#38BDF8",
    secondary: "#6E7BF2",
    glow: "#7DD3FC",
    label: "Serena",
    pattern: "orbital",
  },
  pensativa: {
    key: "pensativa",
    primary: "#EC4899",
    secondary: "#38BDF8",
    glow: "#F472B6",
    label: "Pensativa",
    pattern: "gyro",
  },
  alegre: {
    key: "alegre",
    primary: "#FBBF24",
    secondary: "#FB7185",
    glow: "#FDE047",
    label: "Entusiasta",
    pattern: "spark",
  },
  triste: {
    key: "triste",
    primary: "#60A5FA",
    secondary: "#312E81",
    glow: "#93C5FD",
    label: "Melancólica",
    pattern: "rain",
  },
  enojada: {
    key: "enojada",
    primary: "#EF4444",
    secondary: "#F97316",
    glow: "#F87171",
    label: "Firme",
    pattern: "flare",
  },
  sorpresa: {
    key: "sorpresa",
    primary: "#22D3EE",
    secondary: "#FACC15",
    glow: "#67E8F9",
    label: "Sorprendida",
    pattern: "ripple",
  },
  curiosa: {
    key: "curiosa",
    primary: "#34D399",
    secondary: "#38BDF8",
    glow: "#6EE7B7",
    label: "Curiosa",
    pattern: "radar",
  },
  orgullosa: {
    key: "orgullosa",
    primary: "#A78BFA",
    secondary: "#F59E0B",
    glow: "#C4B5FD",
    label: "Orgullosa",
    pattern: "crown",
  },
  tierna: {
    key: "tierna",
    primary: "#FB7185",
    secondary: "#C084FC",
    glow: "#FDA4AF",
    label: "Tierna",
    pattern: "bloom",
  },
  nerviosa: {
    key: "nerviosa",
    primary: "#FB923C",
    secondary: "#F43F5E",
    glow: "#FDBA74",
    label: "Nerviosa",
    pattern: "jitter",
  },
  escuchando: {
    key: "escuchando",
    primary: "#EF4444",
    secondary: "#6E7BF2",
    glow: "#FCA5A5",
    label: "Escuchando",
    pattern: "voice",
  },
  generando: {
    key: "generando",
    primary: "#8E99FF",
    secondary: "#38BDF8",
    glow: "#C7D2FE",
    label: "Pensando",
    pattern: "gyro",
  },
};

export const MENU_EMOCIONES: EmotionPalette[] = [
  EMOCIONES_ORBE.serena,
  EMOCIONES_ORBE.alegre,
  EMOCIONES_ORBE.curiosa,
  EMOCIONES_ORBE.pensativa,
  EMOCIONES_ORBE.orgullosa,
  EMOCIONES_ORBE.tierna,
  EMOCIONES_ORBE.sorpresa,
  EMOCIONES_ORBE.triste,
  EMOCIONES_ORBE.nerviosa,
  EMOCIONES_ORBE.enojada,
];

const ALIAS: Record<string, string> = {
  entusiasta: "alegre",
  "melancólica": "triste",
  melancolica: "triste",
  firme: "enojada",
  sorprendida: "sorpresa",
  pensando: "generando",
};

export function resolverPaletaEmocion(
  emocion?: string,
  colorOverride?: string
): EmotionPalette {
  const raw = (emocion || "serena").trim().toLowerCase();
  const key = ALIAS[raw] || raw;
  const base = EMOCIONES_ORBE[key] || EMOCIONES_ORBE.serena;
  if (
    colorOverride &&
    colorOverride.startsWith("#") &&
    (colorOverride.length === 4 || colorOverride.length === 7)
  ) {
    return { ...base, primary: colorOverride };
  }
  return base;
}
