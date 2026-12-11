import { clamp, rand, damp, smoothstep } from './util.js';

// Catálogo de emociones. Cada receta mezcla expresiones del modelo (pesos 0..1) y puede llevar
// metadatos con guion bajo:  _head [pitch,yaw,roll] sesgo de cabeza · _gaze modo de mirada · _ttl segundos
// tras los cuales vuelve sola a neutral. Se usan cejas/ojos/boca por separado (Atenea_v2_4).
export const RECIPES = {
  neutral:    {},
  listening:  { browSurprised: 0.15 },
  smile_soft: { mouthSmile: 0.3, browJoy: 0.2 },
  happy:      { happy: 0.5 },
  laugh:      { happy: 0.5, eyeJoy: 0.4, eyeSquintLeft: 0.3, eyeSquintRight: 0.3 },
  excited:    { happy: 0.55, browOuterUpLeft: 0.35, browOuterUpRight: 0.35, eyeWideLeft: 0.25, eyeWideRight: 0.25, _head: [-0.04, 0, 0] },
  proud:      { mouthSmileLeft: 0.35, mouthSmileRight: 0.35, browOuterUpLeft: 0.2, browOuterUpRight: 0.2, eyeSquintLeft: 0.12, eyeSquintRight: 0.12, _head: [-0.07, 0, 0] },
  shy:        { mouthSmile: 0.22, browInnerUp: 0.35, eyeSquintLeft: 0.1, eyeSquintRight: 0.1, _head: [0.08, 0, 0.10], _gaze: 'down' },
  love:       { happy: 0.45, eyeJoy: 0.25, browJoy: 0.25, _head: [0.03, 0, 0.08] },
  relaxed:    { relaxed: 0.5 },
  smirk:      { mouthSmileLeft: 0.5, browOuterUpLeft: 0.3, eyeSquintLeft: 0.15 },
  sad:        { sad: 0.5, _head: [0.06, 0, 0.04], _gaze: 'down' },
  worried:    { browInnerUp: 0.7, browSorrow: 0.2 },
  scared:     { eyeWideLeft: 0.7, eyeWideRight: 0.7, browInnerUp: 0.8, mouthSmall: 0.25, _head: [-0.05, 0, 0] },
  tired:      { eyeSquintLeft: 0.35, eyeSquintRight: 0.35, browSorrow: 0.2, browInnerUp: 0.1, _head: [0.06, 0, 0.05], _gaze: 'down' },
  bored:      { eyeSquintLeft: 0.25, eyeSquintRight: 0.25, browSorrow: 0.1, _head: [0.03, 0, 0.10] },
  angry:      { angry: 0.5 },
  annoyed:    { browAngry: 0.4, mouthAngry: 0.2 },
  determined: { browDownLeft: 0.45, browDownRight: 0.45, mouthPressLeft: 0.4, mouthPressRight: 0.4, eyeSquintLeft: 0.15, eyeSquintRight: 0.15 },
  disgusted:  { browDownLeft: 0.4, browDownRight: 0.4, mouthAngry: 0.35, eyeSquintLeft: 0.25, eyeSquintRight: 0.25, _head: [-0.03, 0, 0.06] },
  focused:    { browDownLeft: 0.3, browDownRight: 0.3, eyeSquintLeft: 0.15, eyeSquintRight: 0.15 },
  surprised:  { surprised: 0.5, eyeWideLeft: 0.5, eyeWideRight: 0.5, browInnerUp: 0.3, mouthLarge: 0.2 },
  doubt:      { browSurprised: 0.4, mouthSmall: 0.2 },
  confused:   { browInnerUp: 0.35, browDownLeft: 0.35, browOuterUpRight: 0.25, mouthSmall: 0.2, _head: [0, 0, 0.12] },
  thinking:   { browSorrow: 0.3, eyeFun: 0.1 },
  wink:       { blinkLeft: 1, mouthSmileLeft: 0.2, mouthSmileRight: 0.4, browOuterUpRight: 0.2, _ttl: 0.8 },
};
export const EMOTION_NAMES = Object.keys(RECIPES);

// Expresiones con forma de boca propia: se atenúan mientras habla para no sumarse a los visemas.
const MOUTHY = new Set([
  'happy', 'angry', 'sad', 'relaxed', 'surprised',
  'mouthSmile', 'mouthFun', 'mouthSorrow', 'mouthAngry', 'mouthSurprised', 'mouthSmileLeft', 'mouthSmileRight',
]);
const LIP_NAMES = [
  'aa', 'ih', 'ou', 'ee', 'oh', 'mouthLarge', 'mouthSmall',
  'mouthFunnel', 'mouthPucker', 'mouthRollLower', 'mouthPressLeft', 'mouthPressRight', 'mouthSmileLeft', 'mouthSmileRight',
];

export class Face {
  constructor(vrm) {
    this.em = vrm.expressionManager;
    this.target = {};
    this.cur = {};
    this.lip = {};
    this.mouthOpen = 0;
    this.blinkValue = 0;
    this.blinkT = -1;
    this.queueDouble = false;
    this.blinkRange = [2, 6];
    this.nextBlink = rand(1, 3);
    this.current = 'neutral';
    this.ttl = null;
    this.headTarget = [0, 0, 0];
    this.headBias = [0, 0, 0];   // sesgo de cabeza suavizado (lo lee procedural.js)

    const names = new Set(LIP_NAMES);
    for (const r of Object.values(RECIPES)) for (const k of Object.keys(r)) if (!k.startsWith('_')) names.add(k);
    this.missing = [...names, 'blink'].filter((n) => !this.em.getExpression(n));
    this.all = [...names].filter((n) => this.em.getExpression(n));
    if (this.missing.length) console.warn('[face] expresiones que faltan en el modelo:', this.missing);
  }

  // opts.ttl: segundos hasta volver a neutral. Devuelve la receta (o null si no existe).
  setEmotion(name, intensity = 1, opts = {}) {
    const r = RECIPES[name];
    if (!r) { console.warn('[face] emoción desconocida:', name); return null; }
    const k = clamp(intensity, 0, 1.2);
    this.target = {};
    for (const [key, w] of Object.entries(r)) if (!key.startsWith('_')) this.target[key] = w * k;
    this.headTarget = r._head ? r._head.map((v) => v * k) : [0, 0, 0];
    this.ttl = opts.ttl ?? r._ttl ?? null;
    this.current = name;
    return r;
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
    this.blinkValue = p < 0.4 ? smoothstep(p / 0.4) : smoothstep(1 - (p - 0.4) / 0.6); // cierra rápido, abre más lento
  }

  update(dt, S) {
    this.blinkRange = S?.blink ?? [2, 6];
    this._blink(dt);
    if (this.ttl !== null) {
      this.ttl -= dt;
      if (this.ttl <= 0) { this.ttl = null; this.target = {}; this.headTarget = [0, 0, 0]; this.current = 'neutral'; }
    }
    for (let i = 0; i < 3; i++) this.headBias[i] = damp(this.headBias[i], this.headTarget[i], 3, dt);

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
