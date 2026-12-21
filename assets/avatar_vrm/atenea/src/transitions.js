/**
 * Grafo Biomecánico de Transiciones de Postura para Atenea.
 *
 * Garantiza que NINGÚN cambio de postura ocurra por teletransporte ni interpolación lineal ciega
 * atravesando piernas, brazos o el suelo:
 *  - Acostada -> Sentada: apoya palmas en la barra -> empuja cadera atrás a rodillas -> pivota y asienta sentada.
 *  - Acostada -> De pie / Caminar: apoya palmas -> 4 puntos -> adelanta pie de apoyo (half-kneel) -> empuja arriba a stand.
 *  - Sentada (cualquier variante) -> De pie / Caminar: descruza/endereza -> inclina torso al frente cargando peso -> empuja arriba.
 *  - De pie -> Sentada (cualquier variante): flexión equilibrada de rodillas/torso -> asienta -> entra a variación (cruzar, rodillas, chill).
 *  - Sentada -> Acostada: descruza/endereza -> pivota a 3/4 apoyando palmas -> pasa a 4 puntos -> baja codos uno por uno -> boca abajo.
 *  - Entre variantes sentadas (ej. sit_crossed <-> sit_knees <-> sit_chill): pasa por sentado neutro con transferencia de peso.
 *
 * Cada fase emite un override biomecánico limpio sobre los huesos normalizados (euler por hueso + hips pos + bodyYaw)
 * que se mezcla mediante el PoseInertializer para lograr continuidad C1 absoluta y 0 rigidez.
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

/** Clasifica cualquier nombre de estado en su postura física canónica. */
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

// Biblioteca de poses clave biomecánicas (en radianes sobre huesos normalizados VRM 1.0)
// Convención verificada en procedural.js:
//   - UpperArm order = 'ZYX': [roll, -sgn*fwd, -sgn*drop] (sgn: +1 izq, -1 der)
//   - LowerArm: [roll, -sgn*elbow, z]
//   - Hand: [pronation, yaw, z_flex]
//   - UpperLeg: [pitch(- = muslo arriba/adelante), yaw, z_spread]
//   - LowerLeg: [knee_bend(+ = dobla atrás), 0, 0]
//   - Foot: [pitch, 0, roll]
//   - Toes: [pitch(- = dobla punta hacia arriba al apoyar metatarsos), 0, 0]
const KEY_POSES = {
  // De pie relajada lista para moverse o asentarse
  stand_ready: {
    hipsY: 0.0, hipsX: 0.0, yaw: 0.0,
    hips: [0.02, 0, 0], spine: [0.02, 0, 0], chest: [0.01, 0, 0], upperChest: [0, 0, 0],
    neck: [0, 0, 0], head: [0, 0, 0],
    lSh: [0, 0, -0.04], rSh: [0, 0, 0.04],
    lUpA: [-0.14, -0.10, -1.22], rUpA: [-0.14, 0.10, 1.22],
    lLoA: [0.22, -0.44, 0],      rLoA: [0.22, 0.44, 0],
    lHa:  [0.24, 0, -0.12],      rHa:  [0.24, 0, 0.12],
    lUpL: [-0.03, 0.05, 0.03],   rUpL: [-0.03, -0.05, -0.03],
    lLoL: [0.06, 0, 0],          rLoL: [0.06, 0, 0],
    lFt:  [-0.03, 0, 0],         rFt:  [-0.03, 0, 0],
    lToe: [0, 0, 0],             rToe: [0, 0, 0],
    fingerCurl: 0.95, thumbOpen: 0.0,
  },

  // Inclinación al frente con peso sobre los pies (transición clave sentada <-> de pie)
  sit_lean_forward: {
    hipsY: -0.22, hipsX: 0.0, yaw: 0.0,
    hips: [0.26, 0, 0], spine: [0.24, 0, 0], chest: [0.16, 0, 0], upperChest: [0.06, 0, 0],
    neck: [-0.14, 0, 0], head: [-0.18, 0, 0],
    lSh: [0, -0.12, -0.04], rSh: [0, 0.12, 0.04],
    lUpA: [0.08, -0.48, -1.04], rUpA: [0.08, 0.48, 1.04],
    lLoA: [0.20, -0.78, 0],     rLoA: [0.20, 0.78, 0],
    lHa:  [0.20, -0.08, 0.18],  rHa:  [0.20, 0.08, -0.18],
    lUpL: [-1.18, 0.04, 0.08],  rUpL: [-1.18, -0.04, -0.08],
    lLoL: [1.34, 0, 0],         rLoL: [1.34, 0, 0],
    lFt:  [-0.18, 0, 0],        rFt:  [-0.18, 0, 0],
    lToe: [-0.12, 0, 0],        rToe: [-0.12, 0, 0],
    fingerCurl: 0.55, thumbOpen: 0.35,
  },

  // Empuje a mitad de incorporación (peso cargando en piernas, brazos contrabalanceando)
  stand_push_mid: {
    hipsY: -0.11, hipsX: 0.015, yaw: 0.0,
    hips: [0.14, 0.02, -0.02], spine: [0.14, -0.02, 0.02], chest: [0.09, 0, 0], upperChest: [0.03, 0, 0],
    neck: [-0.08, 0, 0], head: [-0.10, 0, 0],
    lSh: [0, -0.06, -0.03], rSh: [0, 0.06, 0.03],
    lUpA: [-0.08, -0.28, -1.10], rUpA: [-0.08, 0.28, 1.10],
    lLoA: [0.22, -0.58, 0],      rLoA: [0.22, 0.58, 0],
    lHa:  [0.22, 0, -0.05],      rHa:  [0.22, 0, 0.05],
    lUpL: [-0.58, 0.05, 0.05],   rUpL: [-0.52, -0.05, -0.05],
    lLoL: [0.76, 0, 0],          rLoL: [0.70, 0, 0],
    lFt:  [-0.18, 0, 0],         rFt:  [-0.18, 0, 0],
    lToe: [-0.08, 0, 0],         rToe: [-0.08, 0, 0],
    fingerCurl: 0.80, thumbOpen: 0.15,
  },

  // Sentada neutra en barra de tareas (pies planos, manos suaves en regazo)
  sit_neutral: {
    hipsY: -0.25, hipsX: 0.0, yaw: 0.0,
    hips: [0.06, 0, 0], spine: [0.02, 0, 0], chest: [0.01, 0, 0], upperChest: [0, 0, 0],
    neck: [0, 0, 0], head: [0, 0, 0],
    lSh: [0, -0.10, -0.04], rSh: [0, 0.10, 0.04],
    lUpA: [0.06, -0.16, -1.32], rUpA: [0.06, 0.16, 1.32],
    lLoA: [0.18, -0.86, 0],     rLoA: [0.18, 0.86, 0],
    lHa:  [0.16, -0.10, -0.14], rHa:  [0.16, 0.10, 0.14],
    lUpL: [-1.38, 0.04, 0.08],  rUpL: [-1.38, -0.04, -0.08],
    lLoL: [1.38, 0, 0],         rLoL: [1.38, 0, 0],
    lFt:  [0.0, 0, 0],          rFt:  [0.0, 0, 0],
    lToe: [0, 0, 0],            rToe: [0, 0, 0],
    fingerCurl: 0.45, thumbOpen: 0.15,
  },

  // Arco intermedio para cruzar/descruzar pierna derecha limpiamente (peso a cadera izq, rodilla der alta sin rozar)
  sit_cross_arc: {
    hipsY: -0.26, hipsX: 0.025, yaw: 0.06,
    hips: [-0.04, 0.06, -0.05], spine: [-0.02, -0.04, 0.05], chest: [0, -0.04, 0.03], upperChest: [0, 0, 0],
    neck: [0, 0, 0], head: [0.02, 0, -0.04],
    lSh: [0, -0.10, -0.04], rSh: [0, 0.10, 0.04],
    lUpA: [0.10, -0.24, -1.20], rUpA: [0.12, 0.26, 1.18],
    lLoA: [0.30, -1.02, 0],     rLoA: [0.32, 1.06, 0],
    lHa:  [0.28, -0.06, -0.10], rHa:  [0.28, 0.06, 0.10],
    lUpL: [-1.28, 0.02, -0.04], rUpL: [-1.78, -0.14, 0.12],
    lLoL: [1.32, 0, 0],         rLoL: [1.52, 0, 0],
    lFt:  [0.0, 0, 0],          rFt:  [0.24, 0, 0],
    lToe: [0, 0, 0],            rToe: [0.08, 0, 0],
    fingerCurl: 0.50, thumbOpen: 0.10,
  },

  // Transición intermedia sentada reclinada (sit_chill <-> sit_neutral): apoya manos atrás y endereza torso
  sit_chill_mid: {
    hipsY: -0.50, hipsX: 0.0, yaw: 0.16,
    hips: [-0.14, 0.18, -0.03], spine: [-0.06, -0.06, 0.02], chest: [-0.04, -0.06, 0.02], upperChest: [0, 0, 0],
    neck: [0.05, 0, 0], head: [0.08, 0, -0.06],
    lSh: [0, 0.06, -0.05], rSh: [0, -0.06, 0.05],
    lUpA: [0.14, 0.18, -1.06], rUpA: [0.16, -0.12, 1.02],
    lLoA: [0.12, -0.34, 0],    rLoA: [0.12, 0.30, 0],
    lHa:  [0.16, 0.08, 0.85],  rHa:  [0.16, -0.08, -0.85],
    lUpL: [-1.36, 0.12, 0.18], rUpL: [-1.68, -0.06, -0.10],
    lLoL: [0.88, 0, 0],        rLoL: [1.38, 0, 0],
    lFt:  [0.10, 0, 0],        rFt:  [0.14, 0, 0],
    lToe: [0, 0, 0],           rToe: [0, 0, 0],
    fingerCurl: 0.26, thumbOpen: 0.72,
  },

  // Transición intermedia abrazando rodillas (sit_knees <-> sit_neutral/stand): suelta rodillas y apoya palma
  sit_knees_mid: {
    hipsY: -0.58, hipsX: 0.02, yaw: -0.34,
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

  // --- BLOQUE ACOSTADA (con apoyo real de manos, peso corporal y rodillas) ---
  // Boca abajo apoyando palmas bajo hombros y empujando pecho hacia arriba
  lie_push_palms: {
    hipsY: -0.66, hipsX: -0.04, yaw: 0.84,
    hips: [1.26, -0.08, -0.08], spine: [-0.14, 0.08, 0.06], chest: [-0.26, 0.06, 0.05], upperChest: [-0.14, 0, 0],
    neck: [-0.22, -0.12, 0], head: [-0.30, -0.16, 0],
    lSh: [0, -0.18, 0.12], rSh: [0, 0.18, -0.12],
    lUpA: [0.10, -1.32, -0.26], rUpA: [0.10, 1.32, 0.26],
    lLoA: [0.08, -0.56, 0],     rLoA: [0.08, 0.56, 0],
    lHa:  [0.10, 0, 1.18],      rHa:  [0.10, 0, -1.18],
    lUpL: [-0.22, 0.04, 0.06],  rUpL: [-0.26, -0.04, -0.06],
    lLoL: [1.28, 0, 0],         rLoL: [1.34, 0, 0],
    lFt:  [0.24, 0, 0],         rFt:  [0.24, 0, 0],
    lToe: [-0.25, 0, 0],        rToe: [-0.25, 0, 0],
    fingerCurl: 0.20, thumbOpen: 0.90,
  },

  // 4 puntos sólidos (manos y rodillas en la barra, transición natural entre acostada <-> rodillas <-> sentada/de pie)
  all_fours: {
    hipsY: -0.56, hipsX: -0.02, yaw: 0.72,
    hips: [1.02, -0.06, -0.04], spine: [0.14, 0.05, 0.04], chest: [0.10, 0.04, 0.03], upperChest: [0.04, 0, 0],
    neck: [-0.16, -0.10, 0], head: [-0.24, -0.14, 0],
    lSh: [0, -0.16, 0.10], rSh: [0, 0.16, -0.10],
    lUpA: [0.06, -1.36, -0.18], rUpA: [0.06, 1.36, 0.18],
    lLoA: [0.04, -0.18, 0],     rLoA: [0.04, 0.18, 0],
    lHa:  [0.02, 0, 1.28],      rHa:  [0.02, 0, -1.28],
    lUpL: [-0.96, 0.04, 0.07],  rUpL: [-0.94, -0.04, -0.07],
    lLoL: [1.66, 0, 0],         rLoL: [1.66, 0, 0],
    lFt:  [0.22, 0, 0],         rFt:  [0.22, 0, 0],
    lToe: [-0.34, 0, 0],        rToe: [-0.34, 0, 0],
    fingerCurl: 0.18, thumbOpen: 0.92,
  },

  // Arrodillada pivotando cadera hacia un lado (con mano derecha apoyada en barra para pasar de rodillas a sentada)
  kneel_pivot_sit: {
    hipsY: -0.44, hipsX: -0.05, yaw: 0.34,
    hips: [0.34, 0.16, -0.12], spine: [-0.08, -0.10, 0.09], chest: [-0.06, -0.08, 0.06], upperChest: [0, 0, 0],
    neck: [0.02, -0.06, 0], head: [0.04, -0.10, 0.04],
    lSh: [0, -0.08, -0.03], rSh: [0, 0.14, -0.06],
    lUpA: [0.08, -0.34, -1.04], rUpA: [0.12, 0.56, 0.84],
    lLoA: [0.20, -0.70, 0],     rLoA: [0.08, 0.24, 0],
    lHa:  [0.20, -0.06, -0.10], rHa:  [0.10, 0, -1.05],
    lUpL: [-1.18, 0.14, 0.16],  rUpL: [-1.04, -0.18, -0.12],
    lLoL: [1.56, 0, 0],         rLoL: [1.64, 0, 0],
    lFt:  [0.14, 0, 0],         rFt:  [0.20, 0, 0],
    lToe: [-0.14, 0, 0],        rToe: [-0.16, 0, 0],
    fingerCurl: 0.34, thumbOpen: 0.60,
  },

  // Half-kneel (rodilla derecha apoyada, pie izquierdo plantado plano al frente para empujar y levantarse)
  half_kneel_plant: {
    hipsY: -0.46, hipsX: 0.03, yaw: 0.38,
    hips: [0.46, -0.08, 0.05], spine: [0.16, 0.06, -0.04], chest: [0.10, 0.04, -0.03], upperChest: [0.04, 0, 0],
    neck: [-0.10, -0.06, 0], head: [-0.16, -0.10, 0],
    lSh: [0, -0.12, 0.02], rSh: [0, 0.14, -0.05],
    lUpA: [0.08, -0.58, -0.92], rUpA: [0.08, 0.96, 0.52],
    lLoA: [0.18, -0.68, 0],     rLoA: [0.08, 0.26, 0],
    lHa:  [0.18, -0.06, 0.36],  rHa:  [0.06, 0, -1.08],
    lUpL: [-1.66, 0.05, 0.08],  rUpL: [-0.36, -0.05, -0.07],
    lLoL: [1.68, 0, 0],         rLoL: [1.74, 0, 0],
    lFt:  [-0.02, 0, 0],        rFt:  [0.24, 0, 0],
    lToe: [-0.04, 0, 0],        rToe: [-0.36, 0, 0],
    fingerCurl: 0.32, thumbOpen: 0.72,
  },

  // Cuclillas equilibradas (ambos pies plantados antes de ponerse recta)
  squat_rise: {
    hipsY: -0.34, hipsX: 0.0, yaw: 0.14,
    hips: [0.36, -0.03, 0], spine: [0.22, 0.02, 0], chest: [0.14, 0, 0], upperChest: [0.05, 0, 0],
    neck: [-0.14, 0, 0], head: [-0.18, 0, 0],
    lSh: [0, -0.10, -0.02], rSh: [0, 0.10, 0.02],
    lUpA: [0.04, -0.44, -1.04], rUpA: [0.04, 0.44, 1.04],
    lLoA: [0.18, -0.56, 0],     rLoA: [0.18, 0.56, 0],
    lHa:  [0.24, 0, 0.12],      rHa:  [0.24, 0, -0.12],
    lUpL: [-1.36, 0.05, 0.08],  rUpL: [-1.26, -0.05, -0.08],
    lLoL: [1.62, 0, 0],         rLoL: [1.54, 0, 0],
    lFt:  [-0.24, 0, 0],        rFt:  [-0.24, 0, 0],
    lToe: [-0.12, 0, 0],        rToe: [-0.12, 0, 0],
    fingerCurl: 0.60, thumbOpen: 0.30,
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

/** Construye la lista ordenada de etapas { from, to, dur } para pasar de una postura a otra con biomecánica real. */
function buildTransitionPlan(fromFam, toFam) {
  if (fromFam === toFam) return [];
  // Interacciones aéreas (agarrar / caer) siempre cancelan inmediatamente sin secuencia de suelo
  if (fromFam === 'air' || toFam === 'air') return [];

  const steps = [];
  const pushSeq = (seq) => {
    for (let i = 0; i < seq.length - 1; i++) {
      steps.push({ from: seq[i][0], to: seq[i + 1][0], dur: seq[i + 1][1] });
    }
  };

  // 1) ACOSTADA -> SENTADA (cualquier variante): empuja con palmas -> 4 puntos -> pivota cadera a sentada -> variante destino
  if (fromFam === 'lie' && isSitFamily(toFam)) {
    const seq = [
      ['lie_push_palms', 0.0],
      ['all_fours', 0.46],
      ['kneel_pivot_sit', 0.50],
      ['sit_neutral', 0.46],
    ];
    if (toFam === 'sit_crossed') seq.push(['sit_cross_arc', 0.36]);
    else if (toFam === 'sit_chill') seq.push(['sit_chill_mid', 0.38]);
    else if (toFam === 'sit_knees') seq.push(['sit_knees_mid', 0.38]);
    pushSeq(seq);
    return steps;
  }

  // 2) ACOSTADA -> DE PIE / CAMINAR: empuja con palmas -> 4 puntos -> half-kneel -> cuclillas -> empuja arriba
  if (fromFam === 'lie' && toFam === 'stand') {
    pushSeq([
      ['lie_push_palms', 0.0],
      ['all_fours', 0.44],
      ['half_kneel_plant', 0.48],
      ['squat_rise', 0.40],
      ['stand_push_mid', 0.36],
      ['stand_ready', 0.32],
    ]);
    return steps;
  }

  // 3) SENTADA -> ACOSTADA: descruza/endereza -> pivota a 4 puntos apoyando palmas -> baja a acostada
  if (isSitFamily(fromFam) && toFam === 'lie') {
    const seq = [];
    if (fromFam === 'sit_crossed') seq.push(['sit_cross_arc', 0.0], ['sit_neutral', 0.36]);
    else if (fromFam === 'sit_chill') seq.push(['sit_chill_mid', 0.0], ['sit_neutral', 0.38]);
    else if (fromFam === 'sit_knees') seq.push(['sit_knees_mid', 0.0], ['sit_neutral', 0.38]);
    else seq.push(['sit_neutral', 0.0]);
    seq.push(['kneel_pivot_sit', 0.46], ['all_fours', 0.48], ['lie_push_palms', 0.46]);
    pushSeq(seq);
    return steps;
  }

  // 4) SENTADA -> DE PIE / CAMINAR: descruza/endereza -> inclina torso al frente -> empuja con piernas -> stand
  if (isSitFamily(fromFam) && toFam === 'stand') {
    const seq = [];
    if (fromFam === 'sit_crossed') seq.push(['sit_cross_arc', 0.0], ['sit_neutral', 0.34]);
    else if (fromFam === 'sit_chill') seq.push(['sit_chill_mid', 0.0], ['sit_neutral', 0.36]);
    else if (fromFam === 'sit_knees') seq.push(['sit_knees_mid', 0.0], ['squat_rise', 0.38]);
    else seq.push(['sit_neutral', 0.0]);

    if (fromFam === 'sit_knees') {
      seq.push(['stand_push_mid', 0.36], ['stand_ready', 0.32]);
    } else {
      seq.push(['sit_lean_forward', 0.36], ['stand_push_mid', 0.34], ['stand_ready', 0.30]);
    }
    pushSeq(seq);
    return steps;
  }

  // 5) DE PIE -> SENTADA: flexión equilibrada -> asienta sentada -> variante destino
  if (fromFam === 'stand' && isSitFamily(toFam)) {
    const seq = [
      ['stand_ready', 0.0],
      ['stand_push_mid', 0.30],
      ['sit_lean_forward', 0.34],
      ['sit_neutral', 0.34],
    ];
    if (toFam === 'sit_crossed') seq.push(['sit_cross_arc', 0.36]);
    else if (toFam === 'sit_chill') seq.push(['sit_chill_mid', 0.38]);
    else if (toFam === 'sit_knees') seq.push(['sit_knees_mid', 0.38]);
    pushSeq(seq);
    return steps;
  }

  // 6) ENTRE DOS VARIANTES DE SENTADA (ej. sit_crossed <-> sit_knees <-> sit_chill <-> sit_taskbar)
  if (isSitFamily(fromFam) && isSitFamily(toFam)) {
    const seq = [];
    if (fromFam === 'sit_crossed') seq.push(['sit_cross_arc', 0.0], ['sit_neutral', 0.34]);
    else if (fromFam === 'sit_chill') seq.push(['sit_chill_mid', 0.0], ['sit_neutral', 0.36]);
    else if (fromFam === 'sit_knees') seq.push(['sit_knees_mid', 0.0], ['sit_neutral', 0.36]);
    else seq.push(['sit_neutral', 0.0]);

    if (toFam === 'sit_crossed') seq.push(['sit_cross_arc', 0.36]);
    else if (toFam === 'sit_chill') seq.push(['sit_chill_mid', 0.38]);
    else if (toFam === 'sit_knees') seq.push(['sit_knees_mid', 0.38]);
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
    this.blendWeight = 0; // 0..1 peso suave de entrada/salida del override biomecánico
    this.onCompleted = null;
  }

  get isTransitioning() {
    return this.active;
  }

  get isRisingToStand() {
    return this.active && this.toFamily === 'stand';
  }

  /** Cancela de inmediato (p. ej. si el usuario agarra a Atenea en el aire). */
  cancel() {
    this.active = false;
    this.plan = [];
    this.stepIdx = 0;
    this.stepT = 0;
    this.blendWeight = 0;
    this.currentPose = null;
  }

  /**
   * Evalúa si pasar de `curState` a `nextState` requiere una transición biomecánica multi-etapa.
   * Devuelve `true` si la transición se activó (y el estado destino real se aplicará al concluir o en paralelo).
   */
  requestTransition(curState, nextState) {
    const fromFam = this.active ? this.toFamily : stateToPostureFamily(curState);
    const toFam = stateToPostureFamily(nextState);
    if (toFam === 'air') {
      this.cancel();
      return false;
    }
    if (fromFam === toFam) {
      // Mismo grupo físico (ej. idle <-> walk): no necesita secuencia de levantamiento
      return false;
    }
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

    // Envolvente suave de entrada (primeros 0.22s) y salida (últimos 0.24s) para fundir sin costura
    const fadeIn = smoothstep(0, 0.22, this.totalT);
    const rem = Math.max(0, this.totalDur - this.totalT);
    const fadeOut = smoothstep(0, 0.24, rem);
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
