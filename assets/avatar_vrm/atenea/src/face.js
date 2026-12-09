import { clamp, rand, damp, smoothstep } from './util.js';

// Recetas de emoción v2.3 (cejas / ojos / boca separados L/R).
export const RECIPES = {
  neutral:    {},
  serena:     { relaxed: 0.22 },
  listening:  { browSurprised: 0.15 },
  smile_soft: { mouthSmile: 0.3, browJoy: 0.2 },
  happy:      { happy: 0.5 },
  laugh:      { happy: 0.5, eyeJoy: 0.4, eyeSquintLeft: 0.3, eyeSquintRight: 0.3 },
  sad:        { sad: 0.5 },
  angry:      { angry: 0.5 },
  annoyed:    { browAngry: 0.4, mouthAngry: 0.2 },
  relaxed:    { relaxed: 0.5 },
  surprised:  { surprised: 0.48, eyeWideLeft: 0.45, eyeWideRight: 0.45, mouthLarge: 0.18 },
  worried:    { browInnerUp: 0.7, browSorrow: 0.25 },
  focused:    { browDownLeft: 0.35, browDownRight: 0.35, eyeSquintLeft: 0.15, eyeSquintRight: 0.15 },
  smirk:      { mouthSmileLeft: 0.5, browOuterUpLeft: 0.35, eyeSquintLeft: 0.15 },
  doubt:      { browSurprised: 0.38, mouthSmall: 0.2 },
  thinking:   { browSorrow: 0.3, eyeFun: 0.1 },
  curious:    { browSurprised: 0.28, browInnerUp: 0.25, mouthSmile: 0.15 },
  proud:      { happy: 0.42, mouthSmile: 0.2 },
  tender:     { mouthSmile: 0.35, browJoy: 0.25, eyeJoy: 0.25 },
  nervous:    { browInnerUp: 0.6, browSorrow: 0.2, mouthSmall: 0.18 },
};

// Expresiones que traen forma de boca propia: se atenúan mientras habla
// para que no se sumen con los visemas y deformen la boca.
const MOUTHY = new Set([
  'happy', 'angry', 'sad', 'relaxed', 'surprised',
  'mouthSmile', 'mouthFun', 'mouthSorrow', 'mouthAngry', 'mouthSurprised',
  'mouthSmileLeft', 'mouthSmileRight',
]);
const LIP_NAMES = [
  'aa', 'ih', 'ou', 'ee', 'oh', 'mouthClose', 'mouthLarge', 'mouthSmall',
  'mouthFunnel', 'mouthPucker', 'mouthRollLower', 'mouthPressLeft', 'mouthPressRight',
  'mouthSmileLeft', 'mouthSmileRight', 'browInnerUp', 'browOuterUpLeft', 'browOuterUpRight',
];

export class Face {
  constructor(vrm) {
    this.em = vrm.expressionManager;
    this._fixBrowMorphs(vrm);
    this.target = {};
    this.cur = {};
    this.lip = {};
    this.mouthOpen = 0;
    this.blinkValue = 0;
    this.blinkT = -1;
    this.queueDouble = false;
    this.blinkRange = [2, 6];
    this.nextBlink = rand(1, 3);

    const names = new Set(LIP_NAMES);
    for (const r of Object.values(RECIPES)) for (const k of Object.keys(r)) names.add(k);
    this.missing = [...names, 'blink'].filter((n) => !this.em.getExpression(n));
    this.all = [...names].filter((n) => this.em.getExpression(n));
    if (this.missing.length) console.warn('[face] expresiones que faltan en el modelo:', this.missing);
  }

  /**
   * Corrige los morph targets de las cejas (FaceBrow) al cargar el VRM:
   *  1) Reconstruye `browInnerUp` (en el VRM original bajaba las cejas y las hundía -3mm en la frente).
   *  2) Suaviza las bajadas extremas de cejas (angry/sad/browDown) y asegura que ningún vértice
   *     se hunda detrás de la malla de piel de la frente (`Face_00_SKIN`).
   */
  _fixBrowMorphs(vrm) {
    let browMesh = null;
    let skinMesh = null;
    vrm?.scene?.traverse((o) => {
      if (!o.isMesh) return;
      const mn = o.material?.name || '';
      if (!browMesh && /FaceBrow/i.test(mn) && o.geometry?.morphAttributes?.position) browMesh = o;
      if (!skinMesh && /Face.*SKIN/i.test(mn) && o.geometry?.attributes?.position) skinMesh = o;
    });
    if (!browMesh || !skinMesh) return;

    const browPos = browMesh.geometry.attributes.position;
    const skinPos = skinMesh.geometry.attributes.position;
    const skinIdx = skinMesh.geometry.index;
    const dict = browMesh.morphTargetDictionary || browMesh.geometry.morphTargetDictionary || {};
    const morphs = browMesh.geometry.morphAttributes.position;

    // Triángulos frontales de la frente/ojos en Face_00_SKIN para intersección exacta en Z
    const tris = [];
    const triCount = skinIdx ? skinIdx.count : skinPos.count;
    for (let i = 0; i < triCount; i += 3) {
      const a = skinIdx ? skinIdx.getX(i) : i;
      const b = skinIdx ? skinIdx.getX(i + 1) : i + 1;
      const c = skinIdx ? skinIdx.getX(i + 2) : i + 2;
      const z0 = skinPos.getZ(a), z1 = skinPos.getZ(b), z2 = skinPos.getZ(c);
      if (Math.max(z0, z1, z2) < 0.04) continue;
      const y0 = skinPos.getY(a), y1 = skinPos.getY(b), y2 = skinPos.getY(c);
      if (Math.max(y0, y1, y2) < 1.44 || Math.min(y0, y1, y2) > 1.54) continue;
      tris.push(
        skinPos.getX(a), y0, z0,
        skinPos.getX(b), y1, z1,
        skinPos.getX(c), y2, z2,
      );
    }

    // Profundidad Z exacta de la superficie de la piel en (x, y) por coordenadas baricéntricas
    const skinZAt = (x, y) => {
      let bestZ = -Infinity;
      let nearD = Infinity, nearZ = -Infinity;
      for (let i = 0; i < tris.length; i += 9) {
        const x0 = tris[i], y0 = tris[i + 1], z0 = tris[i + 2];
        const x1 = tris[i + 3], y1 = tris[i + 4], z1 = tris[i + 5];
        const x2 = tris[i + 6], y2 = tris[i + 7], z2 = tris[i + 8];
        const denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2);
        if (Math.abs(denom) > 1e-12) {
          const u = ((y1 - y2) * (x - x2) + (x2 - x1) * (y - y2)) / denom;
          const v = ((y2 - y0) * (x - x2) + (x0 - x2) * (y - y2)) / denom;
          const w = 1 - u - v;
          if (u >= -1e-3 && v >= -1e-3 && w >= -1e-3) {
            const z = u * z0 + v * z1 + w * z2;
            if (z > bestZ) bestZ = z;
          }
        }
        const cx = (x0 + x1 + x2) / 3 - x, cy = (y0 + y1 + y2) / 3 - y;
        const d = cx * cx + cy * cy;
        if (d < nearD) { nearD = d; nearZ = Math.max(z0, z1, z2); }
      }
      return bestZ > -Infinity ? bestZ : nearZ;
    };

    // 0) Asegurar que la malla base de las cejas nunca arranque pegada (< 2.4 mm) a la piel
    const BASE_CLEARANCE = 0.0024;
    let baseChanged = false;
    for (let i = 0; i < browPos.count; i++) {
      const bx = browPos.getX(i), by = browPos.getY(i), bz = browPos.getZ(i);
      const minZ = skinZAt(bx, by) + BASE_CLEARANCE;
      if (bz < minZ) {
        browPos.setZ(i, minZ);
        baseChanged = true;
      }
    }
    if (baseChanged) browPos.needsUpdate = true;

    // 1) Reconstruir browInnerUp para que realmente suba el borde interno sin hundirse
    const innerIdx = dict.browInnerUp;
    if (innerIdx !== undefined && morphs[innerIdx]) {
      const attr = morphs[innerIdx];
      let minAbsX = Infinity, maxAbsX = -Infinity;
      for (let i = 0; i < browPos.count; i++) {
        const ax = Math.abs(browPos.getX(i));
        if (ax < minAbsX) minAbsX = ax;
        if (ax > maxAbsX) maxAbsX = ax;
      }
      const span = Math.max(0.01, maxAbsX - minAbsX);
      for (let i = 0; i < browPos.count; i++) {
        const t = clamp(1 - (Math.abs(browPos.getX(i)) - minAbsX) / (span * 0.7), 0, 1);
        const w = smoothstep(t);
        attr.setXYZ(i, 0, 0.0065 * w, 0.0018 * w);
      }
      attr.needsUpdate = true;
    }

    // 2) En todos los morphs que mueven cejas, limitar caídas excesivas y asegurar holgura
    //    tanto a peso 0.5 como a peso 1.0 sobre la curvatura real de la frente
    const CLEARANCE = 0.0032; // 3.2 mm por delante de la superficie de la piel
    for (const [name, idx] of Object.entries(dict)) {
      if (!/(BRW|brow|ALL_Angry|ALL_Sorrow|ALL_Surprised|ALL_Joy|ALL_Fun)/i.test(name)) continue;
      const attr = morphs[idx];
      if (!attr) continue;
      let anyChanged = false;
      for (let i = 0; i < browPos.count; i++) {
        let dx = attr.getX(i), dy = attr.getY(i), dz = attr.getZ(i);
        if (dx * dx + dy * dy + dz * dz < 1e-10) continue;

        let vChanged = false;
        if (dy < -0.003) {
          dy = -0.003 + (dy + 0.003) * 0.4;
          vChanged = true;
        }
        const bx = browPos.getX(i), by = browPos.getY(i), bz = browPos.getZ(i);
        const need1 = skinZAt(bx + dx, by + dy) + CLEARANCE - bz;
        const needHalf = (skinZAt(bx + dx * 0.5, by + dy * 0.5) + CLEARANCE - bz) * 2;
        const minDz = Math.max(need1, needHalf);
        if (dz < minDz) {
          dz = minDz;
          vChanged = true;
        }
        if (vChanged) {
          attr.setXYZ(i, dx, dy, dz);
          anyChanged = true;
        }
      }
      if (anyChanged) attr.needsUpdate = true;
    }

    // 3) Pequeño polygonOffset en el material de cejas para eliminar cualquier z-fighting con la frente
    const mats = Array.isArray(browMesh.material) ? browMesh.material : [browMesh.material];
    for (const m of mats) {
      if (!m) continue;
      m.polygonOffset = true;
      m.polygonOffsetFactor = -2;
      m.polygonOffsetUnits = -2;
      m.needsUpdate = true;
    }
  }

  setEmotion(name, intensity = 1) {
    const r = RECIPES[name];
    if (!r) { console.warn('[face] emoción desconocida:', name); return; }
    this.target = {};
    for (const [k, w] of Object.entries(r)) this.target[k] = w * intensity;
  }

  setLipsync(weights, open) {
    this.lip = weights;
    this.mouthOpen = open;
  }

  triggerBlink() {
    if (this.blinkT < 0 && Math.random() < 0.6) this._startBlink(false);
  }

  _startBlink(scheduleNext = true) {
    this.blinkT = 0;
    if (scheduleNext) {
      this.nextBlink = rand(this.blinkRange[0], this.blinkRange[1]);
      this.queueDouble = Math.random() < 0.15;
    }
  }

  _blink(dt) {
    if (this.blinkT < 0) {
      this.nextBlink -= dt;
      if (this.nextBlink <= 0) this._startBlink(true);
      this.blinkValue = 0;
      return;
    }
    this.blinkT += dt;
    const p = this.blinkT / 0.16; // 160 ms
    if (p >= 1) {
      this.blinkT = -1;
      this.blinkValue = 0;
      if (this.queueDouble) { this.queueDouble = false; this.nextBlink = 0.12; }
      return;
    }
    // cierra en el 40% inicial, abre en el 60% restante
    this.blinkValue = p < 0.4 ? smoothstep(p / 0.4) : smoothstep(1 - (p - 0.4) / 0.6);
  }

  update(dt, S) {
    this.blinkRange = S?.blink ?? [2, 6];
    this._blink(dt);

    const speakFactor = 1 - 0.7 * this.mouthOpen;
    const out = {};
    for (const n of this.all) {
      const tgt = this.target[n] ?? 0;
      const c = this.cur[n] ?? 0;
      let v = damp(c, tgt, tgt > c ? 8 : 4, dt); // entra en ~0.4 s, sale en ~0.8 s
      if (tgt === 0 && v < 0.001) v = 0;
      this.cur[n] = v;
      out[n] = v * (MOUTHY.has(n) ? speakFactor : 1);
    }
    for (const [n, w] of Object.entries(this.lip)) out[n] = (out[n] ?? 0) + w;
    for (const [n, w] of Object.entries(out)) this.em.setValue(n, clamp(w, 0, 1));
    this.em.setValue('blink', this.blinkValue);
  }
}
