/**
 * gestures.js — Gestos expresivos con máscara de torso (spine, chest, upperChest,
 * hombros, brazos y manos) + soporte de AnimationMixer para clips .vrma / retargeteados.
 * Nunca pelea con la respiración ni la cabeza procedurales.
 * Enfriamiento natural de 3-6 s entre gestos espontáneos.
 */
import * as THREE from "three";

const GESTURE_DURATIONS = {
  saludo:      1.9,
  asentir:     1.1,
  negar:       1.2,
  encoger:     1.5,
  menton:      2.4,
  senalar:     1.6,
  explicar:    2.0,
  enfasis_izq: 1.2,
  enfasis_der: 1.2,
};

function expSmooth(cur, tgt, k, dt) {
  return cur + (tgt - cur) * (1 - Math.exp(-k * dt));
}

export class GestureController {
  constructor() {
    this.mixer = null;
    this.activeGesture = null;
    this.elapsed = 0;
    this.duration = 0;
    this.cooldown = 0;
    this.maskWeight = 0;
    this.lastEmphasisSide = "der";
    this.params = {
      cooldownMin: 3.0,
      cooldownMax: 6.0,
      enabled: true,
    };
  }

  bindVrm(vrm) {
    this.mixer = vrm?.scene ? new THREE.AnimationMixer(vrm.scene) : null;
  }

  play(name, { force = false } = {}) {
    if (!this.params.enabled) return false;
    const key = String(name || "").toLowerCase();
    if (!(key in GESTURE_DURATIONS)) return false;
    if (!force && (this.activeGesture || this.cooldown > 0)) return false;
    this.activeGesture = key;
    this.elapsed = 0;
    this.duration = GESTURE_DURATIONS[key];
    return true;
  }

  /** Dispara gestos de énfasis al ritmo de sílabas acentuadas si pasó el cooldown. */
  maybeTriggerEmphasis(speechEnergy, isSpeaking) {
    if (!this.params.enabled || !isSpeaking || this.activeGesture || this.cooldown > 0) return;
    if (speechEnergy > 0.66) {
      this.lastEmphasisSide = this.lastEmphasisSide === "der" ? "izq" : "der";
      const pick = Math.random() < 0.35 ? "explicar" : `enfasis_${this.lastEmphasisSide}`;
      this.play(pick, { force: true });
    }
  }

  /**
   * Actualiza AnimationMixer (si hay clips) y devuelve el peso de máscara de brazos [0..1]
   * para aplicarlo tras la postura base o durante el paso de clips.
   */
  updateMixer(dt) {
    if (this.mixer) {
      this.mixer.update(dt);
    }
    if (this.cooldown > 0) {
      this.cooldown = Math.max(0, this.cooldown - dt);
    }
    if (this.activeGesture) {
      this.elapsed += dt;
      if (this.elapsed >= this.duration) {
        this.activeGesture = null;
        this.elapsed = 0;
        const span = Math.max(0.5, this.params.cooldownMax - this.params.cooldownMin);
        this.cooldown = this.params.cooldownMin + Math.random() * span;
      }
    }
    const targetMask = this.activeGesture ? this._envelope() : 0;
    this.maskWeight = expSmooth(this.maskWeight, targetMask, 10, dt);
    if (this.maskWeight < 0.004) this.maskWeight = 0;
    return this.maskWeight;
  }

  /** Aplica el gesto activo exclusivamente sobre la máscara de torso/brazos/manos. */
  applyTorsoOverlay(vrm, dt) {
    if (!this.activeGesture || this.maskWeight < 0.01) return;
    const hum = vrm?.humanoid;
    if (!hum) return;

    const env = this.maskWeight;
    const p = this.duration > 0 ? this.elapsed / this.duration : 0;
    const lArm = hum.getNormalizedBoneNode("leftUpperArm");
    const rArm = hum.getNormalizedBoneNode("rightUpperArm");
    const lFore = hum.getNormalizedBoneNode("leftLowerArm");
    const rFore = hum.getNormalizedBoneNode("rightLowerArm");
    const lHand = hum.getNormalizedBoneNode("leftHand");
    const rHand = hum.getNormalizedBoneNode("rightHand");
    const lSh = hum.getNormalizedBoneNode("leftShoulder");
    const rSh = hum.getNormalizedBoneNode("rightShoulder");
    const head = hum.getNormalizedBoneNode("head");

    const blendRot = (bone, axis, val, k = 12) => {
      if (!bone) return;
      bone.rotation[axis] = expSmooth(bone.rotation[axis], val, k, dt);
    };

    switch (this.activeGesture) {
      case "saludo": {
        const wave = Math.sin(p * Math.PI * 6) * 0.28;
        blendRot(rArm, "z", 1.24 - 0.95 * env);
        blendRot(rArm, "x", 0.55 * env);
        blendRot(rFore, "y", -0.85 * env);
        blendRot(rFore, "z", 0.55 * env);
        blendRot(rHand, "z", wave * env, 18);
        break;
      }
      case "asentir": {
        if (head) head.rotation.x += Math.sin(p * Math.PI * 4) * 0.12 * env;
        break;
      }
      case "negar": {
        if (head) head.rotation.y += Math.sin(p * Math.PI * 4) * 0.16 * env;
        break;
      }
      case "encoger": {
        blendRot(lSh, "z", 0.16 * env);
        blendRot(rSh, "z", -0.16 * env);
        blendRot(lArm, "z", -1.24 + 0.35 * env);
        blendRot(rArm, "z", 1.24 - 0.35 * env);
        blendRot(lFore, "y", 0.65 * env);
        blendRot(rFore, "y", -0.65 * env);
        break;
      }
      case "menton": {
        blendRot(rArm, "z", 1.24 - 0.55 * env);
        blendRot(rArm, "x", 0.72 * env);
        blendRot(rFore, "y", -1.15 * env);
        blendRot(rFore, "z", 0.35 * env);
        break;
      }
      case "senalar": {
        blendRot(rArm, "z", 1.24 - 0.62 * env);
        blendRot(rArm, "x", 0.78 * env);
        blendRot(rFore, "y", -0.35 * env);
        break;
      }
      case "explicar": {
        const pulse = Math.sin(p * Math.PI * 2) * 0.12;
        blendRot(lArm, "z", -1.24 + (0.38 + pulse) * env);
        blendRot(rArm, "z", 1.24 - (0.38 + pulse) * env);
        blendRot(lArm, "x", 0.42 * env);
        blendRot(rArm, "x", 0.42 * env);
        blendRot(lFore, "y", 0.62 * env);
        blendRot(rFore, "y", -0.62 * env);
        break;
      }
      case "enfasis_izq": {
        const beat = Math.sin(p * Math.PI * 2) * 0.18;
        blendRot(lArm, "z", -1.24 + 0.42 * env);
        blendRot(lArm, "x", (0.48 + beat) * env);
        blendRot(lFore, "y", 0.68 * env);
        break;
      }
      case "enfasis_der": {
        const beat = Math.sin(p * Math.PI * 2) * 0.18;
        blendRot(rArm, "z", 1.24 - 0.42 * env);
        blendRot(rArm, "x", (0.48 + beat) * env);
        blendRot(rFore, "y", -0.68 * env);
        break;
      }
    }
  }

  _envelope() {
    if (!this.duration) return 0;
    const p = Math.max(0, Math.min(1, this.elapsed / this.duration));
    if (p < 0.22) return p / 0.22;
    if (p > 0.75) return (1 - p) / 0.25;
    return 1;
  }
}
