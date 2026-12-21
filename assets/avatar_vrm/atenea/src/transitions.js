/**
 * Grafo Biomecánico de Transiciones de Postura v2 para Atenea.
 *
 * Secuencias humanas asimétricas con apoyo real de manos, peso corporal y cero poses simétricas robóticas:
 *  - De pie -> Sentarse: giro sutil de cadera + mano derecha busca apoyo abajo amortiguando el descenso + asienta + acomoda manos en muslos (y recarga pierna si es sit_crossed).
 *  - De pie -> Acostarse: baja primero en media-rodilla asimétrica (mano izq en muslo) -> gira suave apoyando palma der y luego izq a 4 puntos -> baja codos uno por uno -> se recuesta boca abajo.
 *  - Acostada -> Sentada: recoge palmas bajo hombros y empuja pecho -> peso atrás a 4 puntos -> pivota cadera de costado apoyando mano derecha en la barra -> desliza piernas al frente y se sienta.
 *  - Acostada -> De pie / Caminar: apoya palmas -> 4 puntos -> adelanta pie izquierdo plano (media-rodilla) con mano en muslo -> empuja arriba con piernas -> asienta erguida.
 *  - Sentada -> De pie / Caminar: descruza/endereza -> postura de pies escalonada + inclina torso al frente apoyando mano para impulsarse -> empuja arriba con piernas -> asienta de pie.
 *  - Sentada -> Acostada / Entre variantes sentadas: siempre con pasos intermedios orgánicos sin atravesar muslos ni brazos.
 */

function smoothstep(a, b, x) {
  const u = Math.max(0, Math.min(1, (x - a) / Math.max(1e-5, b - a)));
  return u * u * (3 - 2 * u);
}

function easeInOutCubic(u) {
  const t = Math.max(0, Math.min(1, u));
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
}

function lerp(a, b, t) { return a + (b - a) * t; }
function lerp3(a, b, t) { return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t]; }

export function stateToPostureFamily(stateName) {
  switch (stateName) {
    case 'lie_down': return 'lie';
    case 'sit_taskbar':
    case 'perch':
    case 'ledge':
    case 'doze': return 'sit_taskbar';
    case 'sit_crossed': return 'sit_crossed';
    case 'sit_knees': return 'sit_knees';
    case 'sit_chill': return 'sit_chill';
    case 'grabbed':
    case 'fall':
    case 'helicopter': return 'air';
    default: return 'stand';
  }
}

export function isSitFamily(fam) {
  return fam === 'sit_taskbar' || fam === 'sit_crossed' || fam === 'sit_knees' || fam === 'sit_chill';
}

// Poses clave biomecánicas asimétricas y naturales (radianes en huesos normalizados VRM 1.0)
const KEY_POSES = {
  // De pie relajada lista para moverse o asentarse
  stand_ready: {
    hipsY: 0.0, hipsX: 0.0, yaw: 0.0,
    hips: [0.02, 0.02, 0], spine: [0.02, -0.01, 0], chest: [0.01, 0, 0], upperChest: [0, 0, 0],
    neck: [0, 0, 0], head: [0, 0, 0],
    lSh: [0, 0, -0.04], rSh: [0, 0, 0.04],
    lUpA: [-0.14, -0.10, -1.22], rUpA: [-0.14, 0.10, 1.22],
    lLoA: [0.22, -0.44, 0],      rLoA: [0.22, 0.44, 0],
    lHa:  [0.24, 0, -0.10],      rHa:  [0.24, 0, 0.10],
    lUpL: [-0.03, 0.05, 0.03],   rUpL: [-0.03, -0.05, -0.03],
    lLoL: [0.06, 0, 0],          rLoL: [0.06, 0, 0],
    lFt:  [-0.03, 0, 0],         rFt:  [-0.03, 0, 0],
    lToe: [0, 0, 0],             rToe: [0, 0, 0],
    fingerCurl: 0.92, thumbOpen: 0.0,
  },

  // Inicio de bajada / subida asimétrica (peso ligeramente en pierna izquierda, mano derecha buscando soporte abajo)
  stand_bend_asym: {
    hipsY: -0.13, hipsX: -0.02, yaw: 0.08,
    hips: [0.18, -0.06, -0.03], spine: [0.16, 0.04, 0.03], chest: [0.10, 0.03, 0.02], upperChest: [0.03, 0, 0],
    neck: [-0.08, -0.02, 0], head: [-0.10, -0.03, 0.02],
    lSh: [0, -0.06, -0.03], rSh: [0, 0.10, -0.04],
    lUpA: [0.02, -0.32, -1.12], rUpA: [0.08, 0.24, 1.02],
    lLoA: [0.26, -0.66, 0],     rLoA: [0.14, 0.36, 0],
    lHa:  [0.22, -0.06, -0.04], rHa:  [0.14, 0.04, -0.42],
    lUpL: [-0.66, 0.06, 0.06],  rUpL: [-0.52, -0.08, -0.06],
    lLoL: [0.84, 0, 0],         rLoL: [0.74, 0, 0],
    lFt:  [-0.18, 0, 0],        rFt:  [-0.20, 0, 0],
    lToe: [-0.08, 0, 0],        rToe: [-0.10, 0, 0],
    fingerCurl: 0.62, thumbOpen: 0.35,
  },

  // Apoyo con mano derecha en la barra/piso mientras baja o se impulsa desde sentada (mano izquierda en muslo)
  sit_hand_brace: {
    hipsY: -0.23, hipsX: -0.03, yaw: 0.12,
    hips: [0.22, -0.08, -0.05], spine: [0.18, 0.06, 0.04], chest: [0.12, 0.04, 0.03], upperChest: [0.04, 0, 0],
    neck: [-0.10, -0.04, 0], head: [-0.12, -0.05, 0.03],
    lSh: [0, -0.10, -0.03], rSh: [0, 0.08, -0.05],
    lUpA: [0.10, -0.34, -1.14], rUpA: [0.14, -0.08, 0.96],
    lLoA: [0.34, -0.94, 0],     rLoA: [0.10, 0.22, 0],
    lHa:  [0.22, -0.06, 0.04],  rHa:  [0.14, 0.08, -1.04],
    lUpL: [-1.24, 0.06, 0.08],  rUpL: [-1.14, -0.08, -0.08],
    lLoL: [1.34, 0, 0],         rLoL: [1.32, 0, 0],
    lFt:  [-0.10, 0, 0],        rFt:  [-0.14, 0, 0],
    lToe: [-0.08, 0, 0],        rToe: [-0.12, 0, 0],
    fingerCurl: 0.34, thumbOpen: 0.70,
  },

  // Sentada neutra natural: espalda relajada, manos descansando con suavidad sobre los muslos
  sit_neutral: {
    hipsY: -0.25, hipsX: 0.0, yaw: 0.0,
    hips: [0.05, 0, 0], spine: [0.02, 0, 0], chest: [0.01, 0, 0], upperChest: [0, 0, 0],
    neck: [0, 0, 0], head: [0, 0, 0],
    lSh: [0, -0.08, -0.03], rSh: [0, 0.08, 0.03],
    lUpA: [0.10, -0.24, -1.24], rUpA: [0.10, 0.24, 1.24],
    lLoA: [0.34, -0.96, 0],     rLoA: [0.34, 0.96, 0],
    lHa:  [0.22, 0.04, -0.08],  rHa:  [0.22, -0.04, 0.08],
    lUpL: [-1.36, 0.04, 0.07],  rUpL: [-1.36, -0.04, -0.07],
    lLoL: [1.36, 0, 0],         rLoL: [1.36, 0, 0],
    lFt:  [0.0, 0, 0],          rFt:  [0.0, 0, 0],
    lToe: [0, 0, 0],            rToe: [0, 0, 0],
    fingerCurl: 0.44, thumbOpen: 0.14,
  },

  // Arco natural para cruzar/descruzar pierna derecha (peso a cadera izq, eleva suave justo lo necesario para pasar encima)
  sit_cross_arc: {
    hipsY: -0.26, hipsX: 0.022, yaw: 0.05,
    hips: [-0.02, 0.05, -0.04], spine: [-0.01, -0.04, 0.04], chest: [0, -0.03, 0.03], upperChest: [0, 0, 0],
    neck: [0, 0, 0], head: [0.02, 0, -0.04],
    lSh: [0, -0.08, -0.03], rSh: [0, 0.08, 0.03],
    lUpA: [0.12, -0.24, -1.20], rUpA: [0.12, 0.26, 1.18],
    lLoA: [0.36, -0.98, 0],     rLoA: [0.38, 1.02, 0],
    lHa:  [0.24, 0.04, -0.06],  rHa:  [0.24, -0.04, 0.06],
    lUpL: [-1.30, 0.02, -0.04], rUpL: [-1.58, -0.10, 0.10],
    lLoL: [1.34, 0, 0],         rLoL: [1.46, 0, 0],
    lFt:  [0.0, 0, 0],          rFt:  [0.18, 0, 0],
    lToe: [0, 0, 0],            rToe: [0.06, 0, 0],
    fingerCurl: 0.46, thumbOpen: 0.10,
  },

  // Pose final sentada con pierna derecha RECARGADA sobre el muslo izquierdo y manos relajadas juntas encima
  sit_crossed_settled: {
    hipsY: -0.27, hipsX: 0.01, yaw: 0.0,
    hips: [-0.05, 0.10, -0.03], spine: [0.02, -0.04, 0.03], chest: [0.01, -0.03, 0.02], upperChest: [0, 0, 0],
    neck: [0, 0, 0], head: [0.01, 0, -0.05],
    lSh: [0, -0.08, -0.03], rSh: [0, 0.08, 0.03],
    lUpA: [0.14, -0.24, -1.20], rUpA: [0.14, 0.28, 1.18],
    lLoA: [0.40, -1.00, 0],     rLoA: [0.42, 1.06, 0],
    lHa:  [0.24, 0.04, -0.06],  rHa:  [0.24, -0.06, 0.06],
    lUpL: [-1.30, 0.03, -0.05], rUpL: [-1.46, -0.18, 0.34],
    lLoL: [1.34, 0, 0],         rLoL: [1.56, 0, 0],
    lFt:  [0.02, 0, 0],         rFt:  [0.20, 0, 0],
    lToe: [0, 0, 0],            rToe: [0.05, 0, 0],
    fingerCurl: 0.46, thumbOpen: 0.10,
  },

  // Intermedia sit_chill (apoya manos atrás y reclina/endereza suavemente)
  sit_chill_mid: {
    hipsY: -0.48, hipsX: 0.0, yaw: 0.18,
    hips: [-0.14, 0.20, -0.03], spine: [-0.06, -0.06, 0.02], chest: [-0.04, -0.06, 0.02], upperChest: [0, 0, 0],
    neck: [0.05, 0, 0], head: [0.08, 0, -0.06],
    lSh: [0, 0.06, -0.05], rSh: [0, -0.06, 0.05],
    lUpA: [0.14, 0.20, -1.06], rUpA: [0.16, -0.14, 1.00],
    lLoA: [0.12, -0.32, 0],    rLoA: [0.12, 0.28, 0],
    lHa:  [0.16, 0.08, 0.88],  rHa:  [0.16, -0.08, -0.88],
    lUpL: [-1.36, 0.14, 0.20], rUpL: [-1.68, -0.08, -0.10],
    lLoL: [0.84, 0, 0],        rLoL: [1.38, 0, 0],
    lFt:  [0.10, 0, 0],        rFt:  [0.14, 0, 0],
    lToe: [0, 0, 0],           rToe: [0, 0, 0],
    fingerCurl: 0.24, thumbOpen: 0.78,
  },

  // Intermedia sit_knees (suelta/abraza rodillas con apoyo de mano)
  sit_knees_mid: {
    hipsY: -0.56, hipsX: 0.02, yaw: -0.34,
    hips: [-0.16, 0.0, -0.03], spine: [0.14, 0, 0.03], chest: [0.12, 0, 0.02], upperChest: [0.04, 0, 0],
    neck: [-0.05, 0.10, 0], head: [-0.08, 0.16, 0.03],
    lSh: [0, -0.14, 0.02], rSh: [0, 0.14, -0.02],
    lUpA: [0.14, -0.82, -0.68], rUpA: [0.14, 0.82, 0.68],
    lLoA: [0.30, -0.54, -0.12], rLoA: [0.30, 0.54, 0.12],
    lHa:  [0.20, -0.06, 0.30],  rHa:  [0.20, 0.06, -0.30],
    lUpL: [-1.92, 0.04, 0.06],  rUpL: [-1.88, -0.04, -0.06],
    lLoL: [1.74, 0, 0],         rLoL: [1.70, 0, 0],
    lFt:  [0.12, 0, 0],         rFt:  [0.12, 0, 0],
    lToe: [-0.08, 0, 0],        rToe: [-0.08, 0, 0],
    fingerCurl: 0.42, thumbOpen: 0.45,
  },

  // --- BLOQUE ACOSTADA (apoyo progresivo real, media rodilla -> 4 puntos -> codos -> boca abajo) ---
  // Media rodilla natural (rodilla derecha abajo, pie izquierdo plano al frente, mano izquierda apoyada en muslo)
  half_kneel_plant: {
    hipsY: -0.44, hipsX: 0.02, yaw: 0.36,
    hips: [0.38, -0.08, 0.04], spine: [0.14, 0.06, -0.04], chest: [0.09, 0.04, -0.03], upperChest: [0.03, 0, 0],
    neck: [-0.08, -0.05, 0], head: [-0.14, -0.08, 0],
    lSh: [0, -0.10, 0.01], rSh: [0, 0.12, -0.04],
    lUpA: [0.08, -0.56, -0.94], rUpA: [0.08, 0.86, 0.62],
    lLoA: [0.22, -0.74, 0],     rLoA: [0.10, 0.32, 0],
    lHa:  [0.20, -0.06, 0.32],  rHa:  [0.08, 0, -1.04],
    lUpL: [-1.62, 0.05, 0.08],  rUpL: [-0.34, -0.05, -0.07],
    lLoL: [1.64, 0, 0],         rLoL: [1.72, 0, 0],
    lFt:  [-0.02, 0, 0],        rFt:  [0.22, 0, 0],
    lToe: [-0.04, 0, 0],        rToe: [-0.34, 0, 0],
    fingerCurl: 0.32, thumbOpen: 0.68,
  },

  // 4 puntos con peso equilibrado (palmas bajo los hombros, rodillas firmes en la barra)
  all_fours: {
    hipsY: -0.56, hipsX: -0.02, yaw: 0.72,
    hips: [1.00, -0.05, -0.04], spine: [0.12, 0.04, 0.03], chest: [0.08, 0.03, 0.02], upperChest: [0.03, 0, 0],
    neck: [-0.14, -0.08, 0], head: [-0.22, -0.12, 0],
    lSh: [0, -0.14, 0.09], rSh: [0, 0.14, -0.09],
    lUpA: [0.06, -1.34, -0.20], rUpA: [0.06, 1.34, 0.20],
    lLoA: [0.04, -0.20, 0],     rLoA: [0.04, 0.20, 0],
    lHa:  [0.02, 0, 1.24],      rHa:  [0.02, 0, -1.24],
    lUpL: [-0.94, 0.04, 0.07],  rUpL: [-0.92, -0.04, -0.07],
    lLoL: [1.64, 0, 0],         rLoL: [1.64, 0, 0],
    lFt:  [0.20, 0, 0],         rFt:  [0.20, 0, 0],
    lToe: [-0.32, 0, 0],        rToe: [-0.32, 0, 0],
    fingerCurl: 0.18, thumbOpen: 0.90,
  },

  // Descenso / empuje sobre codos con transferencia lateral de peso hacia la derecha
  lie_elbows_shift: {
    hipsY: -0.66, hipsX: -0.06, yaw: 0.84,
    hips: [1.28, -0.10, -0.12], spine: [-0.16, 0.08, 0.08], chest: [-0.26, 0.06, 0.06], upperChest: [-0.14, 0, 0],
    neck: [-0.22, -0.10, 0], head: [-0.30, -0.14, 0],
    lSh: [0, -0.16, 0.10], rSh: [0, 0.16, -0.10],
    lUpA: [0.14, -1.28, -0.32], rUpA: [0.16, 1.26, 0.36],
    lLoA: [0.12, -1.10, 0.04],  rLoA: [0.14, 1.48, -0.08],
    lHa:  [0.34, -0.08, 0.86],  rHa:  [0.42, 0.10, -0.72],
    lUpL: [-0.24, 0.04, 0.06],  rUpL: [-0.28, -0.04, -0.06],
    lLoL: [1.34, 0, 0],         rLoL: [1.38, 0, 0],
    lFt:  [0.24, 0, 0],         rFt:  [0.24, 0, 0],
    lToe: [-0.22, 0, 0],        rToe: [-0.22, 0, 0],
    fingerCurl: 0.30, thumbOpen: 0.72,
  },

  // Boca abajo asentada (match exacto con procedural.js lie_down final)
  lie_settled: {
    hipsY: -0.72, hipsX: -0.08, yaw: 0.88,
    hips: [1.44, 0, 0], spine: [-0.26, 0, 0], chest: [-0.34, 0, 0], upperChest: [-0.22, 0, 0],
    neck: [-0.23, 0, 0], head: [-0.35, 0, 0],
    lSh: [0, -0.12, 0.07], rSh: [0, 0.12, -0.07],
    lUpA: [0.18, -1.24, -0.44], rUpA: [0.18, 1.24, 0.44],
    lLoA: [0.12, -2.12, -0.18], rLoA: [0.12, 2.12, 0.18],
    lHa:  [0.42, -0.24, 0.62],  rHa:  [0.42, 0.24, -0.62],
    lUpL: [0.06, 0.04, 0.07],   rUpL: [0.06, -0.04, -0.07],
    lLoL: [1.36, 0, 0],         rLoL: [1.36, 0, 0],
    lFt:  [0.26, 0, 0],         rFt:  [0.26, 0, 0],
    lToe: [0.0, 0, 0],          rToe: [0.0, 0, 0],
    fingerCurl: 0.72, thumbOpen: 0.10,
  },

  // Pivote lateral de rodillas <-> sentada apoyando mano derecha en la barra
  kneel_pivot_sit: {
    hipsY: -0.44, hipsX: -0.05, yaw: 0.36,
    hips: [0.32, 0.18, -0.14], spine: [-0.08, -0.10, 0.10], chest: [-0.06, -0.08, 0.07], upperChest: [0, 0, 0],
    neck: [0.02, -0.06, 0], head: [0.04, -0.10, 0.04],
    lSh: [0, -0.08, -0.03], rSh: [0, 0.14, -0.06],
    lUpA: [0.08, -0.32, -1.06], rUpA: [0.12, 0.50, 0.86],
    lLoA: [0.24, -0.76, 0],     rLoA: [0.08, 0.24, 0],
    lHa:  [0.20, -0.06, -0.08], rHa:  [0.10, 0, -1.06],
    lUpL: [-1.18, 0.14, 0.16],  rUpL: [-1.06, -0.18, -0.12],
    lLoL: [1.54, 0, 0],         rLoL: [1.62, 0, 0],
    lFt:  [0.14, 0, 0],         rFt:  [0.18, 0, 0],
    lToe: [-0.14, 0, 0],        rToe: [-0.16, 0, 0],
    fingerCurl: 0.34, thumbOpen: 0.65,
  },
};

function lerpPose(A, B, t) {
  const s = easeInOutCubic(t);
  return {
    hipsY: lerp(A.hipsY, B.hipsY, s),
    hipsX: lerp(A.hipsX, B.hipsX, s),
    yaw:   lerp(A.yaw,   B.yaw,   s),
    hips:       lerp3(A.hips,       B.hips,       s),
    spine:      lerp3(A.spine,      B.spine,      s),
    chest:      lerp3(A.chest,      B.chest,      s),
    upperChest: lerp3(A.upperChest, B.upperChest, s),
    neck:       lerp3(A.neck,       B.neck,       s),
    head:       lerp3(A.head,       B.head,       s),
    lSh:  lerp3(A.lSh,  B.lSh,  s),
    rSh:  lerp3(A.rSh,  B.rSh,  s),
    lUpA: lerp3(A.lUpA, B.lUpA, s),
    rUpA: lerp3(A.rUpA, B.rUpA, s),
    lLoA: lerp3(A.lLoA, B.lLoA, s),
    rLoA: lerp3(A.rLoA, B.rLoA, s),
    lHa:  lerp3(A.lHa,  B.lHa,  s),
    rHa:  lerp3(A.rHa,  B.rHa,  s),
    lUpL: lerp3(A.lUpL, B.lUpL, s),
    rUpL: lerp3(A.rUpL, B.rUpL, s),
    lLoL: lerp3(A.lLoL, B.lLoL, s),
    rLoL: lerp3(A.rLoL, B.rLoL, s),
    lFt:  lerp3(A.lFt,  B.lFt,  s),
    rFt:  lerp3(A.rFt,  B.rFt,  s),
    lToe: lerp3(A.lToe, B.lToe, s),
    rToe: lerp3(A.rToe, B.rToe, s),
    fingerCurl: lerp(A.fingerCurl, B.fingerCurl, s),
    thumbOpen:  lerp(A.thumbOpen,  B.thumbOpen,  s),
  };
}

function buildTransitionPlan(fromFam, toFam) {
  if (fromFam === toFam) return [];
  if (fromFam === 'air' || toFam === 'air') return [];

  const steps = [];
  const pushSeq = (seq) => {
    for (let i = 0; i < seq.length - 1; i++) {
      steps.push({ from: seq[i][0], to: seq[i + 1][0], dur: seq[i + 1][1] });
    }
  };

  // 1) DE PIE -> ACOSTADA (media rodilla natural -> 4 puntos -> codos con peso -> boca abajo)
  if (fromFam === 'stand' && toFam === 'lie') {
    pushSeq([
      ['stand_ready', 0.0],
      ['stand_bend_asym', 0.34],
      ['half_kneel_plant', 0.44],
      ['all_fours', 0.46],
      ['lie_elbows_shift', 0.48],
      ['lie_settled', 0.44],
    ]);
    return steps;
  }

  // 2) ACOSTADA -> SENTADA (cualquier variante): palmas/codos -> 4 puntos -> pivota cadera apoyando mano der -> sentada -> variante
  if (fromFam === 'lie' && isSitFamily(toFam)) {
    const seq = [
      ['lie_settled', 0.0],
      ['lie_elbows_shift', 0.38],
      ['all_fours', 0.44],
      ['kneel_pivot_sit', 0.48],
      ['sit_neutral', 0.42],
    ];
    if (toFam === 'sit_crossed') seq.push(['sit_cross_arc', 0.32], ['sit_crossed_settled', 0.32]);
    else if (toFam === 'sit_chill') seq.push(['sit_chill_mid', 0.38]);
    else if (toFam === 'sit_knees') seq.push(['sit_knees_mid', 0.38]);
    pushSeq(seq);
    return steps;
  }

  // 3) ACOSTADA -> DE PIE / CAMINAR: empuja pecho -> 4 puntos -> media rodilla con pie izquierdo -> empuje asimétrico -> erguida
  if (fromFam === 'lie' && toFam === 'stand') {
    pushSeq([
      ['lie_settled', 0.0],
      ['lie_elbows_shift', 0.36],
      ['all_fours', 0.42],
      ['half_kneel_plant', 0.46],
      ['stand_bend_asym', 0.40],
      ['stand_ready', 0.34],
    ]);
    return steps;
  }

  // 4) SENTADA -> ACOSTADA: descruza/endereza -> pivota apoyando mano der -> 4 puntos -> codos -> boca abajo
  if (isSitFamily(fromFam) && toFam === 'lie') {
    const seq = [];
    if (fromFam === 'sit_crossed') seq.push(['sit_crossed_settled', 0.0], ['sit_cross_arc', 0.30], ['sit_neutral', 0.32]);
    else if (fromFam === 'sit_chill') seq.push(['sit_chill_mid', 0.0], ['sit_neutral', 0.36]);
    else if (fromFam === 'sit_knees') seq.push(['sit_knees_mid', 0.0], ['sit_neutral', 0.36]);
    else seq.push(['sit_neutral', 0.0]);
    seq.push(['kneel_pivot_sit', 0.44], ['all_fours', 0.44], ['lie_elbows_shift', 0.44], ['lie_settled', 0.42]);
    pushSeq(seq);
    return steps;
  }

  // 5) SENTADA -> DE PIE / CAMINAR: descruza/endereza -> apoyo de mano derecha e inclinación -> empuje asimétrico arriba -> de pie
  if (isSitFamily(fromFam) && toFam === 'stand') {
    const seq = [];
    if (fromFam === 'sit_crossed') seq.push(['sit_crossed_settled', 0.0], ['sit_cross_arc', 0.28], ['sit_neutral', 0.30]);
    else if (fromFam === 'sit_chill') seq.push(['sit_chill_mid', 0.0], ['sit_neutral', 0.34]);
    else if (fromFam === 'sit_knees') seq.push(['sit_knees_mid', 0.0], ['sit_hand_brace', 0.36]);
    else seq.push(['sit_neutral', 0.0]);

    if (fromFam === 'sit_knees') {
      seq.push(['stand_bend_asym', 0.36], ['stand_ready', 0.32]);
    } else {
      seq.push(['sit_hand_brace', 0.36], ['stand_bend_asym', 0.34], ['stand_ready', 0.30]);
    }
    pushSeq(seq);
    return steps;
  }

  // 6) DE PIE -> SENTADA: flexión asimétrica con mano derecha buscando apoyo -> apoya mano amortiguando -> asienta -> variante destino
  if (fromFam === 'stand' && isSitFamily(toFam)) {
    const seq = [
      ['stand_ready', 0.0],
      ['stand_bend_asym', 0.34],
      ['sit_hand_brace', 0.38],
      ['sit_neutral', 0.34],
    ];
    if (toFam === 'sit_crossed') seq.push(['sit_cross_arc', 0.32], ['sit_crossed_settled', 0.32]);
    else if (toFam === 'sit_chill') seq.push(['sit_chill_mid', 0.38]);
    else if (toFam === 'sit_knees') seq.push(['sit_knees_mid', 0.38]);
    pushSeq(seq);
    return steps;
  }

  // 7) ENTRE VARIANTES DE SENTADA
  if (isSitFamily(fromFam) && isSitFamily(toFam)) {
    const seq = [];
    if (fromFam === 'sit_crossed') seq.push(['sit_crossed_settled', 0.0], ['sit_cross_arc', 0.28], ['sit_neutral', 0.30]);
    else if (fromFam === 'sit_chill') seq.push(['sit_chill_mid', 0.0], ['sit_neutral', 0.34]);
    else if (fromFam === 'sit_knees') seq.push(['sit_knees_mid', 0.0], ['sit_neutral', 0.34]);
    else seq.push(['sit_neutral', 0.0]);

    if (toFam === 'sit_crossed') seq.push(['sit_cross_arc', 0.32], ['sit_crossed_settled', 0.32]);
    else if (toFam === 'sit_chill') seq.push(['sit_chill_mid', 0.36]);
    else if (toFam === 'sit_knees') seq.push(['sit_knees_mid', 0.36]);
    if (seq.length >= 2) pushSeq(seq);
    return steps;
  }

  return [];
}

export class PostureTransitionController {
  constructor() {
    this.active = false;
    this.fromFamily = 'stand';
    this.toFamily = 'stand';
    this.targetState = 'idle';
    this.plan = [];
    this.stepIdx = 0;
    this.stepT = 0;
    this.totalT = 0;
    this.totalDur = 0;
    this.currentPose = null;
    this.blendWeight = 0;
    this.onCompleted = null;
  }

  get isTransitioning() { return this.active; }
  get isRisingToStand() { return this.active && this.toFamily === 'stand'; }

  cancel() {
    this.active = false;
    this.plan = [];
    this.stepIdx = 0;
    this.stepT = 0;
    this.blendWeight = 0;
    this.currentPose = null;
  }

  requestTransition(curState, nextState) {
    const fromFam = this.active ? this.toFamily : stateToPostureFamily(curState);
    const toFam = stateToPostureFamily(nextState);
    if (toFam === 'air') {
      this.cancel();
      return false;
    }
    if (fromFam === toFam) return false;

    const plan = buildTransitionPlan(fromFam, toFam);
    if (!plan.length) return false;

    this.active = true;
    this.fromFamily = fromFam;
    this.toFamily = toFam;
    this.targetState = nextState;
    this.plan = plan;
    this.stepIdx = 0;
    this.stepT = 0;
    this.totalT = 0;
    this.totalDur = plan.reduce((acc, s) => acc + s.dur, 0);
    this.blendWeight = 0;
    this.currentPose = KEY_POSES[plan[0].from];
    return true;
  }

  update(dt) {
    if (!this.active || !this.plan.length) {
      this.blendWeight = Math.max(0, this.blendWeight - dt * 5.0);
      return null;
    }

    this.totalT += dt;
    this.stepT += dt;
    while (this.stepIdx < this.plan.length && this.stepT >= this.plan[this.stepIdx].dur) {
      this.stepT -= this.plan[this.stepIdx].dur;
      this.stepIdx++;
    }

    if (this.stepIdx >= this.plan.length) {
      const doneState = this.targetState;
      const doneFam = this.toFamily;
      this.active = false;
      this.plan = [];
      this.blendWeight = 0;
      this.currentPose = null;
      this.onCompleted?.(doneState, doneFam);
      return null;
    }

    const st = this.plan[this.stepIdx];
    const u = st.dur > 1e-4 ? Math.min(1, this.stepT / st.dur) : 1;
    this.currentPose = lerpPose(KEY_POSES[st.from], KEY_POSES[st.to], u);

    // Envolvente limpia: entra rápido al 100% (0.16s) para evitar peleas con procedural y sale suave (0.18s) apoyado en PoseInertializer
    const fadeIn = smoothstep(0, 0.16, this.totalT);
    const rem = Math.max(0, this.totalDur - this.totalT);
    const fadeOut = smoothstep(0, 0.18, rem);
    this.blendWeight = Math.min(fadeIn, fadeOut);

    return {
      pose: this.currentPose,
      weight: this.blendWeight,
      progress: Math.min(1, this.totalT / Math.max(0.05, this.totalDur)),
      fromFamily: this.fromFamily,
      toFamily: this.toFamily,
      targetState: this.targetState,
    };
  }
}
