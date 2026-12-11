import { smoothstep } from './util.js';
import { GESTURES } from './gestures_data.js';
import { GESTURE_ALIASES, buildIndex, resolve } from './vocab.js';

// Motor de gestos: animaciones por claves con interpolación monotónica (PCHIP, sin rebotes ni
// atravesar el cuerpo), capas que se mezclan y se ceden el brazo con un fundido suave.
// Los datos (gestures_data.js) los generó la herramienta de cinemática inversa contra la malla de Atenea.
const TAU = Math.PI * 2;
const NEG = [1, 2, 4, 5, 7, 8];            // posiciones (en u0..h2) que cambian de signo al espejar
const FADE = 0.18, YIELD = 0.25;
export const GESTURE_NAMES = Object.keys(GESTURES);
export const gestureIndex = buildIndex(GESTURE_ALIASES, GESTURE_NAMES);

// ---------- spline PCHIP (idéntica a la usada en la validación) ----------
function makeSpline(rows) {
  const n = rows.length, m = rows[0].length - 1, ts = rows.map((r) => r[0]);
  const h = [], dl = [];
  for (let i = 0; i < n - 1; i++) { h.push(ts[i + 1] - ts[i]); dl.push(Array.from({ length: m }, (_, c) => (rows[i + 1][c + 1] - rows[i][c + 1]) / h[i])); }
  const tan = rows.map(() => new Array(m).fill(0));
  if (n === 2) { for (let c = 0; c < m; c++) tan[0][c] = tan[1][c] = dl[0][c]; }
  else if (n > 2) {
    for (let i = 1; i < n - 1; i++) for (let c = 0; c < m; c++) {
      const a = dl[i - 1][c], b = dl[i][c];
      if (a * b <= 0) tan[i][c] = 0;
      else { const w1 = 2 * h[i] + h[i - 1], w2 = h[i] + 2 * h[i - 1]; tan[i][c] = (w1 + w2) / (w1 / a + w2 / b); }
    }
    const end = (d0, d1, h0, h1) => { let v = ((2 * h0 + h1) * d0 - h0 * d1) / (h0 + h1);
      if (Math.sign(v) !== Math.sign(d0)) v = 0; else if (Math.sign(d0) !== Math.sign(d1) && Math.abs(v) > Math.abs(3 * d0)) v = 3 * d0; return v; };
    for (let c = 0; c < m; c++) {
      tan[0][c] = end(dl[0][c], dl[1][c], h[0], h[1]);
      tan[n - 1][c] = end(dl[n - 2][c], dl[n - 3][c], h[n - 2], h[n - 3]);
    }
  }
  return (t, out = new Array(m)) => {
    if (t <= ts[0]) { for (let c = 0; c < m; c++) out[c] = rows[0][c + 1]; return out; }
    if (t >= ts[n - 1]) { for (let c = 0; c < m; c++) out[c] = rows[n - 1][c + 1]; return out; }
    let i = 0; while (t > ts[i + 1]) i++;
    const x = (t - ts[i]) / h[i], h00 = 2 * x ** 3 - 3 * x ** 2 + 1, h10 = x ** 3 - 2 * x ** 2 + x, h01 = -2 * x ** 3 + 3 * x ** 2, h11 = x ** 3 - x ** 2;
    for (let c = 0; c < m; c++) out[c] = h00 * rows[i][c + 1] + h10 * h[i] * tan[i][c] + h01 * rows[i + 1][c + 1] + h11 * h[i] * tan[i + 1][c];
    return out;
  };
}

// ---------- espejo (versión "_izq") ----------
function mirrorArm(rows) { return rows.map((r) => r.map((v, i) => (i >= 1 && i <= 9 && NEG.includes(i - 1)) || i === 10 ? -v : v)); }
const mirrorHT = (rows) => rows.map(([t, p, y, r]) => [t, p, -y, -r]);
function mirrorOsc(o) {
  let ch = o.ch, amp = o.amp;
  const m = /^([RL])\.([ulh])([0-2])$/.exec(ch);
  if (m) { ch = `${m[1] === 'R' ? 'L' : 'R'}.${m[2]}${m[3]}`; if (m[3] !== '0') amp = -amp; }
  else if (/^[TH]\.[yr]$/.test(ch)) amp = -amp;
  return { ...o, ch, amp };
}
function mirrorDef(d) {
  const o = { ...d };
  if (d.arms) { o.arms = {}; if (d.arms.right) o.arms.left = mirrorArm(d.arms.right); if (d.arms.left) o.arms.right = mirrorArm(d.arms.left); }
  if (d.head) o.head = mirrorHT(d.head);
  if (d.torso) o.torso = mirrorHT(d.torso);
  if (d.osc) o.osc = d.osc.map(mirrorOsc);
  return o;
}
const cache = new Map();
function compiled(name, mirror) {
  const key = name + (mirror ? ':m' : '');
  if (cache.has(key)) return cache.get(key);
  const def = mirror ? mirrorDef(GESTURES[name]) : GESTURES[name];
  const c = { def, name, arms: {}, head: def.head && makeSpline(def.head), torso: def.torso && makeSpline(def.torso), shrug: def.shrug && makeSpline(def.shrug) };
  for (const s of ['left', 'right']) if (def.arms?.[s]) c.arms[s] = makeSpline(def.arms[s]);
  cache.set(key, c); return c;
}

export class Gestures {
  constructor() { this.active = []; this.history = []; }
  has(name) { return GESTURE_NAMES.includes(name); }
  list() { return GESTURE_NAMES.map((n) => ({ name: n, dur: GESTURES[n].dur, desc: GESTURES[n].desc, triggers: GESTURES[n].triggers, arms: Object.keys(GESTURES[n].arms ?? {}) })); }
  info(name) { return GESTURES[name]; }
  // name: nombre, alias o con sufijo _izq/_der. opts.mirror fuerza espejo. Devuelve la definición o null.
  play(name, opts = {}) {
    let n = String(name ?? ''), mirror = !!opts.mirror;
    const m = /^(.*?)[_\s]*(izq|izquierda|izquierdo|left|der|derecha|derecho|right)$/i.exec(n);
    if (m && resolve(m[1], gestureIndex)) { n = m[1]; mirror = mirror || /^(izq|izquierd|left)/i.test(m[2]); }
    const canon = resolve(n, gestureIndex);
    if (!canon) { console.warn('[gestures] gesto desconocido:', name); return null; }
    const c = compiled(canon, mirror);
    const used = new Set([...Object.keys(c.arms), ...(c.head ? ['head'] : []), ...(c.torso ? ['torso'] : []), ...(c.shrug ? ['shrug'] : [])]);
    for (const a of this.active) for (const ch of used) if (a.yield[ch] === undefined && a.uses.has(ch)) a.yield[ch] = 0; // el gesto anterior cede ese canal
    this.active.push({ c, t: 0, uses: used, yield: {}, speed: opts.speed ?? 1 });
    this.history.push({ name: canon, at: performance?.now?.() ?? Date.now() });
    return c.def;
  }
  stop() { for (const a of this.active) for (const ch of a.uses) if (a.yield[ch] === undefined) a.yield[ch] = 0; }
  get busy() { return this.active.length > 0; }
  _osc(c, t, vecs) {
    for (const o of c.def.osc ?? []) {
      if (t < o.t0 || t > o.t1) continue;
      let r = Math.max(0, Math.min(1, Math.min((t - o.t0) / o.ramp, (o.t1 - t) / o.ramp))); r = r * r * (3 - 2 * r);
      const v = o.amp * r * Math.sin(TAU * o.hz * (t - o.t0) + o.ph);
      let m;
      if ((m = /^([RL])\.([ulh])([0-2])$/.exec(o.ch))) { const side = m[1] === 'R' ? 'right' : 'left'; const idx = { u: 0, l: 3, h: 6 }[m[2]] + +m[3]; if (vecs.arms[side]) vecs.arms[side][idx] += v; }
      else if ((m = /^([TH])\.([pyr])$/.exec(o.ch))) vecs[m[1] === 'T' ? 'torso' : 'head'][{ p: 0, y: 1, r: 2 }[m[2]]] += v;
      else if (o.ch === 'S') vecs.shrug += v;
    }
  }
  // Devuelve null si no hay gestos; si no: { arms:{left:[capas],right:[capas]}, head:[p,y,r], torso:[p,y,r], shrug }
  update(dt) {
    if (!this.active.length) return null;
    const out = { arms: { left: [], right: [] }, head: [0, 0, 0], torso: [0, 0, 0], shrug: 0 };
    this.active = this.active.filter((a) => {
      a.t += dt * a.speed;
      const dur = a.c.def.dur;
      for (const ch of Object.keys(a.yield)) a.yield[ch] += dt;
      if (a.t >= dur) return false;
      if (Object.keys(a.yield).length === a.uses.size && Object.values(a.yield).every((y) => y >= YIELD)) return false;
      const env = smoothstep(a.t / FADE) * smoothstep((dur - a.t) / FADE);
      const vecs = { arms: {}, head: [0, 0, 0], torso: [0, 0, 0], shrug: 0 };
      for (const s of ['left', 'right']) if (a.c.arms[s]) vecs.arms[s] = a.c.arms[s](a.t);
      if (a.c.head) a.c.head(a.t).forEach((v, i) => (vecs.head[i] = v));
      if (a.c.torso) a.c.torso(a.t).forEach((v, i) => (vecs.torso[i] = v));
      if (a.c.shrug) vecs.shrug = a.c.shrug(a.t)[0];
      this._osc(a.c, a.t, vecs);
      const ym = (ch) => (a.yield[ch] === undefined ? 1 : 1 - smoothstep(a.yield[ch] / YIELD));
      for (const s of ['left', 'right']) {
        const v = vecs.arms[s]; if (!v) continue;
        out.arms[s].push({ u: v.slice(0, 3), l: v.slice(3, 6), h: v.slice(6, 9), shz: v[9], curl: v.slice(10, 14), w: env * ym(s) });
      }
      const wh = env * ym('head'), wt = env * ym('torso'), ws = env * ym('shrug');
      for (let i = 0; i < 3; i++) { out.head[i] += vecs.head[i] * wh; out.torso[i] += vecs.torso[i] * wt; }
      out.shrug += vecs.shrug * ws;
      return true;
    });
    return out;
  }
}
