import { clamp, damp } from './util.js';

// Lip sync v2.3:
// - Modo servidor Atenea (en vivo): usa visemas españoles (aa/ee/ih/oh/ou/cl/fv/cons) + RMS
// - Modo WebAudio (atenea.speak): RMS + centroide espectral + agudos (fricativas) + cierres
// - Conecta el hueso `jaw` (apertura real de mandíbula) + formas de labios (Funnel/Pucker/RollLower/Press).
const VOWELS = [
  { n: 'ou', hz: 500,  jaw: 0.40 },
  { n: 'oh', hz: 750,  jaw: 0.75 },
  { n: 'aa', hz: 1000, jaw: 1.00 },
  { n: 'ee', hz: 1450, jaw: 0.40 },
  { n: 'ih', hz: 1900, jaw: 0.35 },
];
const JAW_BY_VOWEL = Object.fromEntries(VOWELS.map((v) => [v.n, v.jaw]));

export class LipSync {
  constructor(cfg) {
    this.cfg = cfg;
    this.ctx = null;
    this.analyser = null;
    this.src = null;
    this._resolve = null;
    this.speaking = false;
    this.open = 0;        // apertura suavizada 0..1 (la usan face y procedural)
    this.jaw = 0;         // apertura de mandíbula 0..1 (se multiplica por cfg.jawMax)
    this.centroid = 1000;
    this.hf = 0;
    this.fric = 0;
    this.press = 0;
    this.peak = 0;
    this.weights = {};
    this.onStart = null;
    this.onEnd = null;

    // Entrada en tiempo real desde el servidor local de Atenea
    this.server = { mouth: 0, vocal: 'sil', speaking: false, demo: false };
    this.lastVowel = 'aa';
    this._t = 0;
  }

  setServerInput({ mouth = 0, vocal = 'sil', speaking = false, demo = false } = {}) {
    this.server.mouth = clamp(Number(mouth || 0), 0, 1);
    this.server.vocal = String(vocal || 'sil').toLowerCase();
    this.server.speaking = !!speaking;
    this.server.demo = !!demo;
  }

  _ensure() {
    if (!this.ctx) {
      this.ctx = new (window.AudioContext || window.webkitAudioContext)();
      this.analyser = this.ctx.createAnalyser();
      this.analyser.fftSize = 1024;
      this.analyser.smoothingTimeConstant = 0.5;
      this.analyser.connect(this.ctx.destination);
      this._time = new Float32Array(this.analyser.fftSize);
      this._freq = new Uint8Array(this.analyser.frequencyBinCount);
    }
    if (this.ctx.state === 'suspended') this.ctx.resume();
  }

  // data: ArrayBuffer | Blob | URL (string)
  async speak(data) {
    this._ensure();
    this.stop();
    if (typeof data === 'string') data = await (await fetch(data)).arrayBuffer();
    else if (data instanceof Blob) data = await data.arrayBuffer();
    const audio = await this.ctx.decodeAudioData(data.slice(0));
    const src = this.ctx.createBufferSource();
    src.buffer = audio;
    src.connect(this.analyser);
    this.src = src;
    this.speaking = true;
    this.onStart?.({ duration: audio.duration });
    return new Promise((resolve) => {
      this._resolve = resolve;
      src.onended = () => {
        if (this.src !== src) return;
        this.src = null;
        this.speaking = false;
        this._resolve = null;
        this.onEnd?.();
        resolve();
      };
      src.start();
    });
  }

  stop() {
    if (!this.src) return;
    const s = this.src;
    this.src = null;
    s.onended = null;
    try { s.stop(); } catch {}
    this.speaking = false;
    this.onEnd?.();
    this._resolve?.();
    this._resolve = null;
  }

  update(dt) {
    this._t += dt;
    const c = this.cfg;
    const lipMax = c.lipMax ?? 0.45;
    const k = c.consonantAmp ?? 1.0;

    // 1. Modo servidor local de Atenea (visemas españoles + RMS en tiempo real)
    if (!this.speaking) {
      const sv = this.server;
      let energy = clamp(sv.mouth * c.lipGain, 0, 1);
      let code = sv.vocal;

      if (sv.demo) {
        const burst = Math.sin(this._t * 1.2) > -0.3 ? 1 : 0;
        energy = burst * Math.abs(Math.sin(this._t * 9.5)) * 0.78;
        code = energy > 0.08 ? VOWELS[Math.floor((this._t * 4.5) % VOWELS.length)].n : 'sil';
      } else if (sv.speaking && energy <= 0.005 && code === 'sil') {
        energy = Math.abs(Math.sin(this._t * 10.2)) * 0.62;
        code = VOWELS[Math.floor((this._t * 4.6) % VOWELS.length)].n;
      }

      this.open = damp(this.open, energy, energy > this.open ? 28 : 15, dt);
      if (this.open < 0.004) this.open = 0;
      const o = this.open < 0.035 ? 0 : Math.pow(this.open, 1.05);

      const isFric = code === 'fv' ? 1 : 0;
      const isPress = code === 'cl' ? 1 : 0;
      this.fric = damp(this.fric, isFric, 22, dt);
      this.press = damp(this.press, isPress, isPress > this.press ? 34 : 20, dt);

      const w = {
        aa: 0, ee: 0, ih: 0, oh: 0, ou: 0,
        mouthClose: 0, mouthLarge: 0, mouthSmall: 0,
        mouthFunnel: 0, mouthPucker: 0, mouthRollLower: 0,
        mouthPressLeft: 0, mouthPressRight: 0, mouthSmileLeft: 0, mouthSmileRight: 0,
        browInnerUp: 0, browOuterUpLeft: 0, browOuterUpRight: 0,
      };

      let jawFactor = 0;
      if (code in JAW_BY_VOWEL && o > 0.02) {
        this.lastVowel = code;
        w[code] = o * lipMax;
        jawFactor = JAW_BY_VOWEL[code];
        if (code === 'ou') {
          w.mouthPucker = o * 0.55 * k;
          w.mouthFunnel = o * 0.42 * k;
        } else if (code === 'oh') {
          w.mouthFunnel = o * 0.42 * k;
        } else if (code === 'ee' || code === 'ih') {
          w.mouthSmileLeft = o * 0.30 * k;
          w.mouthSmileRight = o * 0.30 * k;
        }
        w.mouthLarge = clamp((this.open - 0.78) * 1.4, 0, 0.16);
        // Micro-énfasis de cejas en sílabas fuertes para que toda la cara hable
        const browPulse = clamp((this.open - 0.58) * 0.65, 0, 0.24);
        w.browInnerUp = browPulse;
        w.browOuterUpLeft = browPulse * 0.7;
        w.browOuterUpRight = browPulse * 0.7;
      } else if (code === 'cons' && o > 0.03) {
        w[this.lastVowel] = o * lipMax * 0.38;
        jawFactor = (JAW_BY_VOWEL[this.lastVowel] ?? 0.4) * 0.45;
      }

      w.mouthRollLower = this.fric * 0.65 * k;
      const pr = this.press * 0.72 * k;
      w.mouthPressLeft = pr;
      w.mouthPressRight = pr;
      w.mouthClose = this.press * 0.48 * k;

      this.weights = w;
      const tgtJaw = clamp(o * jawFactor * (1 - 0.5 * this.fric) * (1 - this.press), 0, 1);
      this.jaw = damp(this.jaw, tgtJaw, tgtJaw > this.jaw ? 26 : 16, dt);
      return;
    }

    // 2. Modo WebAudio directo (atenea.speak(audioBuffer))
    let rms = 0, hfRatio = 0;
    if (this.speaking && this.analyser) {
      this.analyser.getFloatTimeDomainData(this._time);
      let s = 0;
      for (let i = 0; i < this._time.length; i++) s += this._time[i] * this._time[i];
      rms = Math.sqrt(s / this._time.length);

      this.analyser.getByteFrequencyData(this._freq);
      const binHz = this.ctx.sampleRate / this.analyser.fftSize;
      const lo = Math.floor(150 / binHz), mid = Math.floor(4000 / binHz);
      const hi = Math.min(this._freq.length - 1, Math.floor(9000 / binHz));
      let num = 0, den = 0, hfSum = 0;
      for (let i = lo; i < mid; i++) { num += this._freq[i] * i * binHz; den += this._freq[i]; }
      for (let i = mid; i < hi; i++) hfSum += this._freq[i];
      if (den > 0) this.centroid = damp(this.centroid, num / den, 8, dt);
      hfRatio = den + hfSum > 0 ? hfSum / (den + hfSum) : 0;
    }
    this.hf = damp(this.hf, hfRatio, 15, dt);

    const energy = this.speaking ? clamp(((rms - c.lipGate) / c.lipRange) * c.lipGain, 0, 1) : 0;
    this.open = damp(this.open, energy, energy > this.open ? 22 : 12, dt);
    const o = this.open < 0.05 ? 0 : Math.pow(this.open, 1.2);

    const fricT = this.speaking && energy > 0.05 ? clamp((this.hf - 0.35) / 0.3, 0, 1) : 0;
    this.fric = damp(this.fric, fricT, 14, dt);

    this.peak = Math.max(energy, this.peak - dt * 3);
    const pressT = this.speaking && energy < 0.06 && this.peak > 0.35 ? 1 : 0;
    this.press = damp(this.press, pressT, pressT > this.press ? 30 : 18, dt);

    const cz = this.centroid + c.centroidShift;
    const ws = VOWELS.map((v) => Math.max(0, 1 - Math.abs(cz - v.hz) / 450));
    let sum = ws.reduce((a, b) => a + b, 0);
    if (sum < 0.01) {
      let best = 0;
      VOWELS.forEach((v, i) => { if (Math.abs(cz - v.hz) < Math.abs(cz - VOWELS[best].hz)) best = i; });
      ws[best] = 1; sum = 1;
    }
    const share = {};
    let jawFactor = 0;
    VOWELS.forEach((v, i) => { share[v.n] = ws[i] / sum; jawFactor += share[v.n] * v.jaw; });

    const w = {};
    for (const v of VOWELS) w[v.n] = o * lipMax * share[v.n];
    w.mouthLarge = clamp((this.open - 0.85) * 1.5, 0, 0.12);
    w.mouthSmall = 0;
    w.mouthPucker = o * 0.45 * share.ou * k;
    w.mouthFunnel = o * (0.35 * share.ou + 0.30 * share.oh) * k;
    const smile = o * 0.25 * (share.ee + share.ih) * k;
    w.mouthSmileLeft = smile;
    w.mouthSmileRight = smile;
    w.mouthRollLower = this.fric * 0.5 * k;
    const pr = this.press * 0.6 * k;
    w.mouthPressLeft = pr;
    w.mouthPressRight = pr;
    this.weights = w;

    this.jaw = clamp(o * jawFactor * (1 - 0.5 * this.fric) * (1 - this.press), 0, 1);
  }
}
