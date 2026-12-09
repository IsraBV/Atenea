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
  surprised:  { surprised: 0.5, eyeWideLeft: 0.5, eyeWideRight: 0.5, browInnerUp: 0.3, mouthLarge: 0.2 },
  worried:    { browInnerUp: 0.7, browSorrow: 0.2 },
  focused:    { browDownLeft: 0.3, browDownRight: 0.3, eyeSquintLeft: 0.15, eyeSquintRight: 0.15 },
  smirk:      { mouthSmileLeft: 0.5, browOuterUpLeft: 0.3, eyeSquintLeft: 0.15 },
  doubt:      { browSurprised: 0.4, mouthSmall: 0.2 },
  thinking:   { browSorrow: 0.3, eyeFun: 0.1 },
  curious:    { browSurprised: 0.32, browInnerUp: 0.2, mouthSmile: 0.15 },
  proud:      { happy: 0.42, mouthSmile: 0.25, browJoy: 0.25 },
  tender:     { mouthSmile: 0.35, browJoy: 0.25, eyeJoy: 0.25 },
  nervous:    { browInnerUp: 0.55, browSorrow: 0.25, mouthSmall: 0.18 },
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
  'mouthSmileLeft', 'mouthSmileRight',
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

    const names = new Set(LIP_NAMES);
    for (const r of Object.values(RECIPES)) for (const k of Object.keys(r)) names.add(k);
    this.missing = [...names, 'blink'].filter((n) => !this.em.getExpression(n));
    this.all = [...names].filter((n) => this.em.getExpression(n));
    if (this.missing.length) console.warn('[face] expresiones que faltan en el modelo:', this.missing);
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
