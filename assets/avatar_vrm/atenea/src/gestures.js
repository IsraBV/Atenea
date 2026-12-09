/**
 * gestures.js — Gestos expresivos como POSES OBJETIVO por brazo.
 *
 * No toca huesos directamente: devuelve una pose (parámetros de brazo, pecho y
 * cabeza) y un peso suavizado. procedural.js la mezcla con su postura base y la
 * pasa por resortes, así no hay dos capas peleando por el mismo hueso (eso
 * causaba que los gestos aparecieran "de golpe").
 *
 * Parámetros de brazo (radianes, mismos que procedural.js):
 *   drop, fwd, elbow, twist, lift, roll (palma arriba), flex (muñeca), dev
 *   open (0..1 abrir mano), point (0..1 señalar con el índice)
 *   w    (peso propio del brazo; permite que el brazo secundario llegue tarde)
 *   add  (capa directa sin resorte, p. ej. el vaivén del saludo)
 *
 * Mantiene AnimationMixer para clips .vrma / retargeteados.
 */
import * as THREE from "three";

const smooth = (x) => { x = Math.min(1, Math.max(0, x)); return x * x * (3 - 2 * x); };
/** Envolvente con entrada/salida suaves. a = fracción de entrada, r = fracción de salida. */
const env = (p, a = 0.22, r = 0.28) => (p < a ? smooth(p / a) : p > 1 - r ? smooth((1 - p) / r) : 1);
/** Envolvente desplazada en el tiempo (el brazo secundario llega y se va un poco después). */
const envLag = (p, lag, a, r) => env(Math.max(0, p - lag) / (1 - lag), a, r);

// Cada gesto: duración (s) y pose(p, side) con p en [0,1].
const GESTURES = {
  saludo: {
    dur: 2.3,
    pose: (p) => ({
      r: {
        twist: 1.35, drop: 0.7, fwd: 0.3, elbow: 1.85, roll: 0, flex: -0.1, lift: 0.1, open: 1,
        add: { dev: Math.sin(p * Math.PI * 7) * 0.32 * env(p, 0.3, 0.3) },
      },
      l: { w: 0.35, fwd: 0.15, elbow: 0.55 },
      chestRoll: 0.025, headRoll: 0.07, headPitch: -0.02,
    }),
  },
  asentir: {
    dur: 1.1,
    pose: (p) => ({ headPitch: Math.sin(p * Math.PI * 4) * 0.09 * env(p, 0.15, 0.25) + 0.02 }),
  },
  negar: {
    dur: 1.2,
    pose: (p) => ({ headYaw: Math.sin(p * Math.PI * 4) * 0.14 * env(p, 0.15, 0.25), headPitch: 0.02 }),
  },
  encoger: {
    dur: 1.6,
    pose: (p) => {
      const arm = { drop: 1.15, fwd: 0.22, elbow: 1.15, roll: 1.15, flex: -0.25, dev: 0.12, lift: 0.32, open: 1 };
      return {
        r: arm,
        l: { ...arm, w: envLag(p, 0.05, 0.25, 0.3) / Math.max(0.01, env(p, 0.25, 0.3)) },
        headRoll: 0.08, chestPitch: -0.02, headPitch: -0.02,
      };
    },
  },
  menton: {
    dur: 2.6,
    pose: () => ({
      r: { drop: 1.18, fwd: 0.7, elbow: 2.3, twist: 0.25, roll: 0.35, flex: 0.35, dev: -0.1, lift: 0.08 },
      l: { drop: 1.3, fwd: 0.35, elbow: 1.35, roll: 0.25, flex: 0.1, w: 0.8 },
      headPitch: 0.06, headRoll: 0.08, chestPitch: 0.02,
    }),
  },
  senalar: {
    dur: 1.7,
    pose: () => ({
      r: { drop: 0.6, fwd: 0.95, elbow: 0.35, roll: 0.25, flex: -0.12, lift: 0.08, point: 1 },
      l: { w: 0.3, elbow: 0.5 },
      chestYaw: 0.06, headYaw: -0.04,
    }),
  },
  explicar: {
    dur: 2.3,
    pose: (p) => {
      const beat = Math.sin(p * Math.PI * 4) * 0.12;
      return {
        r: { drop: 1.2, fwd: 0.35, elbow: 1.4 + beat, roll: 1.05, flex: -0.2 - beat, dev: 0.12, open: 1 },
        l: {
          drop: 1.26, fwd: 0.25, elbow: 1.2 - beat * 0.6, roll: 0.9, flex: -0.12, dev: 0.1, open: 0.8,
          w: envLag(p, 0.08, 0.25, 0.3) / Math.max(0.01, env(p, 0.25, 0.3)),
        },
        chestYaw: 0.03, headRoll: 0.03,
      };
    },
  },
  enfasis_der: {
    dur: 1.2,
    pose: (p) => {
      // anticipación (sube un poco) -> golpe descendente -> recuperación
      const chop = p < 0.35 ? -0.18 * smooth(p / 0.35) : 0.22 * Math.sin(Math.min(1, (p - 0.35) / 0.3) * Math.PI);
      return {
        r: { drop: 1.18, fwd: 0.32, elbow: 1.35 - chop, roll: 0.75, flex: chop * 1.2, dev: 0.08, open: 0.8 },
        chestYaw: 0.035, headPitch: Math.max(0, chop) * 0.15,
      };
    },
  },
  enfasis_izq: {
    dur: 1.2,
    pose: (p) => {
      const chop = p < 0.35 ? -0.18 * smooth(p / 0.35) : 0.22 * Math.sin(Math.min(1, (p - 0.35) / 0.3) * Math.PI);
      return {
        l: { drop: 1.18, fwd: 0.32, elbow: 1.35 - chop, roll: 0.75, flex: chop * 1.2, dev: 0.08, open: 0.8 },
        chestYaw: -0.035, headPitch: Math.max(0, chop) * 0.15,
      };
    },
  },
};

export class GestureController {
  constructor() {
    this.mixer = null;
    this.activeGesture = null;
    this.elapsed = 0;
    this.duration = 0;
    this.cooldown = 0;
    this.maskWeight = 0;
    this.pose = null;
    this.lastEmphasisSide = "der";
    this.params = {
      cooldownMin: 4.0,
      cooldownMax: 9.0,
      emphasisChance: 0.35,
      enabled: true,
    };
  }

  bindVrm(vrm) {
    this.mixer = vrm?.scene ? new THREE.AnimationMixer(vrm.scene) : null;
  }

  play(name, { force = false } = {}) {
    if (!this.params.enabled) return false;
    const key = String(name || "").toLowerCase();
    if (!(key in GESTURES)) return false;
    if (!force && (this.activeGesture || this.cooldown > 0)) return false;
    this.activeGesture = key;
    this.elapsed = 0;
    this.duration = GESTURES[key].dur;
    return true;
  }

  /** Gestos de énfasis ocasionales en sílabas fuertes (los beats pequeños los hace procedural.js). */
  maybeTriggerEmphasis(speechEnergy, isSpeaking) {
    if (!this.params.enabled || !isSpeaking || this.activeGesture || this.cooldown > 0) return;
    if (speechEnergy > 0.66) {
      if (Math.random() > this.params.emphasisChance) { this.cooldown = 1.5; return; }
      this.lastEmphasisSide = this.lastEmphasisSide === "der" ? "izq" : "der";
      const r = Math.random();
      const pick = r < 0.4 ? "explicar" : r < 0.5 ? "encoger" : `enfasis_${Math.random() < 0.7 ? "der" : this.lastEmphasisSide}`;
      this.play(pick, { force: true });
    }
  }

  /**
   * Avanza el tiempo del gesto y del AnimationMixer.
   * Devuelve el peso [0..1] con el que procedural.js mezcla la pose del gesto.
   */
  updateMixer(dt) {
    if (this.mixer) this.mixer.update(dt);
    if (this.cooldown > 0) this.cooldown = Math.max(0, this.cooldown - dt);

    if (this.activeGesture) {
      this.elapsed += dt;
      if (this.elapsed >= this.duration) {
        this.activeGesture = null;
        this.elapsed = 0;
        const span = Math.max(0.5, this.params.cooldownMax - this.params.cooldownMin);
        this.cooldown = this.params.cooldownMin + Math.random() * span;
      }
    }
    if (this.activeGesture) {
      const p = this.elapsed / this.duration;
      this.pose = GESTURES[this.activeGesture].pose(p);
      this.maskWeight = env(p);
    } else {
      this.maskWeight = 0;
    }
    if (this.maskWeight <= 0) this.pose = null;
    return this.maskWeight;
  }

  /** Pose actual para procedural.js: { w, pose } o null. */
  current() {
    return this.pose ? { w: this.maskWeight, pose: this.pose } : null;
  }

  /** Compatibilidad: los gestos ya no escriben huesos aquí (los aplica procedural.js). */
  applyTorsoOverlay() {}
}
