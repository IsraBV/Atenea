import { clamp, damp } from './util.js';

// Lip sync a partir de audio (sin tiempos de fonema).
// - Energía (RMS) -> apertura de boca
// - Centroide espectral -> qué vocal (ou/oh/aa/ee/ih)
// Es una aproximación: se afina con los sliders del panel (ganancia, umbral, centroide).
const VOWELS = [
  { n: 'ou', hz: 500 },
  { n: 'oh', hz: 750 },
  { n: 'aa', hz: 1000 },
  { n: 'ee', hz: 1450 },
  { n: 'ih', hz: 1900 },
];

export class LipSync {
  constructor(cfg) {
    this.cfg = cfg;
    this.ctx = null;
    this.analyser = null;
    this.src = null;
    this._resolve = null;
    this.speaking = false;
    this.open = 0;       // apertura suavizada 0..1 (la usan face y procedural)
    this.centroid = 1000;
    this.weights = {};
    this.onStart = null;
    this.onEnd = null;
    // Entrada en tiempo real desde el servidor local de Atenea (visemas españoles + RMS)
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
    if (this.ctx.state === 'suspended') this.ctx.resume(); // requiere gesto del usuario (clic)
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
    this.onStart?.();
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

    // 1. Si no hay audio local reproduciéndose en WebAudio, usar visemas + RMS en vivo del servidor Atenea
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

      this.open = damp(this.open, energy, energy > this.open ? 22 : 12, dt);
      if (this.open < 0.004) this.open = 0;
      const o = this.open < 0.05 ? 0 : Math.pow(this.open, 1.2); // ignora murmullos y suaviza lo bajito
      const lipMax = c.lipMax ?? 0.55;

      const w = { aa: 0, ee: 0, ih: 0, oh: 0, ou: 0, mouthClose: 0, mouthSmall: 0, mouthLarge: 0 };
      if (code === 'cl') {
        w.mouthClose = 0.80;
      } else if (code === 'fv') {
        w.mouthSmall = 0.40;
      } else if (code === 'cons') {
        w.mouthSmall = 0.16;
        if (o > 0.04) w[this.lastVowel] = Math.min(lipMax, o * 0.28);
      } else if (code in w && o > 0.02) {
        this.lastVowel = code;
        w[code] = Math.min(lipMax, o * lipMax * 1.15);
        w.mouthLarge = clamp((this.open - 0.85) * 1.5, 0, 0.12);
      }
      this.weights = w;
      return;
    }

    // 2. Modo WebAudio directo (atenea.speak(audioBuffer)): RMS + centroide espectral
    let rms = 0;
    if (this.speaking && this.analyser) {
      this.analyser.getFloatTimeDomainData(this._time);
      let s = 0;
      for (let i = 0; i < this._time.length; i++) s += this._time[i] * this._time[i];
      rms = Math.sqrt(s / this._time.length);

      this.analyser.getByteFrequencyData(this._freq);
      const binHz = this.ctx.sampleRate / this.analyser.fftSize;
      const lo = Math.floor(150 / binHz), hi = Math.floor(4000 / binHz);
      let num = 0, den = 0;
      for (let i = lo; i < hi; i++) { num += this._freq[i] * i * binHz; den += this._freq[i]; }
      if (den > 0) this.centroid = damp(this.centroid, num / den, 8, dt);
    }

    const energy = this.speaking ? clamp(((rms - c.lipGate) / c.lipRange) * c.lipGain, 0, 1) : 0;
    this.open = damp(this.open, energy, energy > this.open ? 22 : 12, dt); // abre rápido, cierra más lento
    const o = this.open < 0.05 ? 0 : Math.pow(this.open, 1.2); // ignora murmullos y suaviza lo bajito

    // Mezcla de vocales por cercanía del centroide
    const cz = this.centroid + c.centroidShift;
    const ws = VOWELS.map((v) => Math.max(0, 1 - Math.abs(cz - v.hz) / 450));
    let sum = ws.reduce((a, b) => a + b, 0);
    if (sum < 0.01) { // fuera de rango: la vocal más cercana
      let best = 0;
      VOWELS.forEach((v, i) => { if (Math.abs(cz - v.hz) < Math.abs(cz - VOWELS[best].hz)) best = i; });
      ws[best] = 1; sum = 1;
    }
    const w = {};
    VOWELS.forEach((v, i) => { w[v.n] = o * (c.lipMax ?? 0.55) * (ws[i] / sum); }); // tope = lipMax
    w.mouthLarge = clamp((this.open - 0.85) * 1.5, 0, 0.12);
    w.mouthSmall = 0;
    this.weights = w;
  }
}
