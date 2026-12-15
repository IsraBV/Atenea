import { norm, resolve, buildIndex, EMOTION_ALIASES, STATE_ALIASES, GAZE_ALIASES, GESTURE_ALIASES, EFFECT_ALIASES } from './vocab.js?v=2';
import { GESTURE_NAMES } from './gestures.js';
import { EMOTION_NAMES } from './face.js?v=8';
import { EFFECT_NAMES } from './effects.js';

// Limpieza y lectura del texto que produce el LLM (probado con salidas desordenadas de modelos chicos).
//  - Quita bloques <think>…</think> de Qwen3 y marcas /no_think.
//  - Entiende [gesto:saludo] [emocion:alegre:0.6] [efecto:corazones] y también (gesto: saludo), <gesto=saludo>,
//    acciones entre asteriscos (*sonríe*) y emojis (😊 👋 🤔 …).
//  - Devuelve el texto limpio para el TTS y las acciones con su posición relativa (0..1) dentro de la frase.
export const gestureIdx = buildIndex(GESTURE_ALIASES, GESTURE_NAMES);
export const emotionIdx = buildIndex(EMOTION_ALIASES, EMOTION_NAMES);
export const effectIdx = buildIndex(EFFECT_ALIASES, [...EFFECT_NAMES, 'salto', 'temblor']);
const STATES = ['idle', 'listening', 'thinking', 'speaking'];
export const stateIdx = buildIndex(STATE_ALIASES, STATES);
export const gazeIdx = buildIndex(GAZE_ALIASES, ['camera', 'away', 'wander', 'down']);

const EMOJI = [
  [/[😊🙂☺😌]/u, ['emocion', 'smile_soft']], [/[😄😁😀😃]/u, ['emocion', 'happy']], [/[😂🤣😆]/u, ['gesto', 'reir']],
  [/[😢😭🥲😔]/u, ['emocion', 'sad']], [/[😡😠🤬]/u, ['emocion', 'angry']], [/[😮😲😯]/u, ['emocion', 'surprised']],
  [/😱|😨|😰/u, ['emocion', 'scared']], [/😉|😜|😏/u, ['emocion', 'wink']], [/[🥺😳🙈]/u, ['emocion', 'shy']],
  [/[😍🥰😘]/u, ['emocion', 'love']], [/🤔/u, ['gesto', 'pensar']], [/[😴🥱]/u, ['emocion', 'tired']], [/🙄/u, ['emocion', 'bored']],
  [/😅/u, ['emocion', 'shy']], [/🤢|🤮/u, ['emocion', 'disgusted']], [/😕|😟/u, ['emocion', 'confused']],
  [/👋/u, ['gesto', 'saludo']], [/👏/u, ['gesto', 'aplaudir']], [/🤷/u, ['gesto', 'encoger']], [/🙏/u, ['gesto', 'reverencia']],
  [/🤫/u, ['gesto', 'shh']], [/🤦/u, ['gesto', 'facepalm']], [/[💪✊]/u, ['gesto', 'animo']], [/👍/u, ['gesto', 'asentir']],
  [/👆|☝/u, ['gesto', 'senalar_tu']], [/👉|👈/u, ['gesto', 'senalar_lado']],
];
const SIDE = /^(izq|izquierda|izquierdo|left|der|derecha|derecho|right|espejo)$/i;
const TYPE_ALIAS = { emocion: 'emocion', emotion: 'emocion', animo: 'emocion', gesto: 'gesto', gesture: 'gesto', accion: 'gesto', estado: 'estado', state: 'estado', mirada: 'mirada', gaze: 'mirada', efecto: 'efecto', effect: 'efecto', fx: 'efecto', cuarto: 'cuarto', room: 'cuarto', escenario: 'cuarto', mueble: 'cuarto', anim: 'anim', animacion: 'anim', postura: 'anim', pose: 'anim' };

function toAction(type, value, extra) {
  const a = { type, value: null, amount: undefined, side: undefined };
  if (extra !== undefined && extra !== '') {
    if (/^\d*\.?\d+$/.test(extra)) a.amount = parseFloat(extra);
    else if (SIDE.test(norm(extra))) a.side = /^(izq|left|espejo)/i.test(norm(extra)) ? 'izq' : 'der';
  }
  if (type === 'emocion') a.value = resolve(value, emotionIdx);
  else if (type === 'gesto') a.value = resolve(value, gestureIdx);
  else if (type === 'estado') a.value = resolve(value, stateIdx);
  else if (type === 'mirada') a.value = resolve(value, gazeIdx);
  else if (type === 'efecto') a.value = resolve(value, effectIdx);
  else if (type === 'cuarto') a.value = String(value || '').trim().slice(0, 80) || null;
  else if (type === 'anim') a.value = String(value || '').trim().slice(0, 80) || null;
  return a.value ? a : null;
}
// "[...]": "gesto:saludo" · "emocion:alegre:0.6" · "emocion: alegre 0.6" · "saludo" (sin tipo)
function interpret(inner) {
  const parts = inner.split(/[:=]/).map((s) => s.trim()).filter(Boolean);
  if (!parts.length) return null;
  const t = TYPE_ALIAS[norm(parts[0])];
  if (t && parts.length >= 2) {
    let value = parts[1], extra = parts[2];
    const m = /^(.+?)\s+(\d*\.?\d+)$/.exec(value); if (m && extra === undefined) { value = m[1]; extra = m[2]; }
    return toAction(t, value, extra);
  }
  const v = parts[0];
  return toAction('gesto', v) || toAction('emocion', v) || null;
}
const RX = new RegExp([
  '\\[([^\\[\\]\\n]{1,80})\\]',                                                                       // 1 [ ... ]
  '\\(\\s*(emoci[oó]n|emotion|gesto|gesture|estado|mirada|acci[oó]n|efecto|effect|fx|cuarto|room|escenario|anim|animaci[oó]n|postura|pose)\\s*[:=]\\s*([^()\\n]{1,60})\\)', // 2,3
  '<\\s*(emoci[oó]n|emotion|gesto|gesture|estado|mirada|acci[oó]n|efecto|effect|fx|cuarto|room|escenario|anim|animaci[oó]n|postura|pose)\\s*[:=]\\s*([^<>\\n]{1,60})>',     // 4,5
  '(?<!\\*)\\*(?!\\*)([^*\\n]{2,40}?)(?<!\\*)\\*(?!\\*)',                                            // 6 *acción*
  '(\\p{Extended_Pictographic}\\uFE0F?)',                                                            // 7 emoji
].join('|'), 'giu');
const ACTION_WORDS = [ // *se ríe* / *sonríe* → algo que sí existe
  [/sonr[ií]e|sonri[eé]ndo/, ['emocion', 'smile_soft']], [/r[ií]e|carcajea/, ['gesto', 'reir']], [/suspira/, ['gesto', 'suspiro']],
  [/asiente/, ['gesto', 'asentir']], [/niega/, ['gesto', 'negar']], [/piensa/, ['gesto', 'pensar']], [/aplaude/, ['gesto', 'aplaudir']],
  [/saluda/, ['gesto', 'saludo']], [/se despide/, ['gesto', 'despedida']], [/encoge/, ['gesto', 'encoger']], [/gui[nñ]a/, ['emocion', 'wink']],
  [/se sonroja|sonroja/, ['emocion', 'shy']], [/llora/, ['emocion', 'sad']], [/ladea/, ['gesto', 'curiosa']], [/se inclina|reverencia/, ['gesto', 'reverencia']],
];
const strip = (s) => s
  .replace(/<think>[\s\S]*?<\/think>/gi, '').replace(/<think>[\s\S]*$/i, '').replace(/<\/?think>/gi, '')
  .replace(/\/(no_)?think\b/gi, '')
  .replace(/\[([^\]]+)\]\((?:https?:|www\.)[^)]*\)/g, '$1');                        // enlaces markdown

export function parseTags(raw = '') {
  const s = strip(String(raw));
  const actions = [], warnings = [];
  let clean = '', last = 0, m;
  RX.lastIndex = 0;
  const push = (a) => { if (a) actions.push({ ...a, frac: clean.length }); };
  while ((m = RX.exec(s))) {
    clean += s.slice(last, m.index); last = m.index + m[0].length;
    if (m[1] !== undefined) { const a = interpret(m[1]); if (a) push(a); else warnings.push(m[0]); }
    else if (m[2] !== undefined) { const a = toAction(TYPE_ALIAS[norm(m[2])] ?? 'gesto', m[3].split(':')[0].trim(), m[3].split(':')[1]?.trim()); if (a) push(a); else warnings.push(m[0]); }
    else if (m[4] !== undefined) { const a = toAction(TYPE_ALIAS[norm(m[4])] ?? 'gesto', m[5].split(':')[0].trim(), m[5].split(':')[1]?.trim()); if (a) push(a); else warnings.push(m[0]); }
    else if (m[6] !== undefined) {
      const w = m[6].toLowerCase(); const hit = ACTION_WORDS.find(([re]) => re.test(w));
      if (hit) push(toAction(hit[1][0], hit[1][1])); // si no se reconoce, se descarta en silencio (no se lee en voz alta)
    } else if (m[7] !== undefined) {
      const hit = EMOJI.find(([re]) => re.test(m[7])); if (hit) push(toAction(hit[1][0], hit[1][1]));
    }
  }
  clean += s.slice(last);
  const lead = clean.length - clean.trimStart().length, total = Math.max(1, clean.trim().length);
  for (const a of actions) a.frac = Math.max(0, Math.min(1, (a.frac - lead) / total));
  const text = clean
    .replace(/\*\*([^*]+)\*\*/g, '$1').replace(/__([^_]+)__/g, '$1').replace(/`([^`]*)`/g, '$1')
    .replace(/^\s{0,3}#{1,6}\s+/gm, '').replace(/^\s*[-*•]\s+/gm, '')
    .replace(/[ \t]+/g, ' ').replace(/\s+([,.;:!?)])/g, '$1').replace(/([¡¿(])\s+/g, '$1').replace(/\n{2,}/g, '\n').trim();
  return { text, actions, warnings };
}

// ---- Gestos automáticos por palabras clave (respaldo cuando el modelo no puso etiquetas) ----
const RULES = [
  { re: /\b(hola|buen(?:os|as)\s+(?:d[ií]as|tardes|noches)|hey|qu[eé] tal|bienvenid[oa]s?)\b/i, g: 'saludo', first: true },
  { re: /\b(adi[oó]s|hasta\s+(?:luego|pronto|ma[nñ]ana)|nos vemos|chao|cu[ií]date)\b/i, g: 'despedida' },
  { re: /\b(mucho gusto|encantad[ao]|perd[oó]n|disculpa|lo siento mucho)\b/i, g: 'reverencia' },
  { re: /\b(gracias|te lo agradezco|de coraz[oó]n|sinceramente)\b/i, g: 'mano_pecho' },
  { re: /\b(?:(?:ja){2,}|(?:je){2,}|(?:ji){2,}|ja ja)\b/i, g: 'reir' },
  { re: /\bno s[eé]\b|\bquiz[aá]s?\b|\btal vez\b|\bni idea\b|\bpuede ser\b/i, g: 'encoger' },
  { re: /\b(m[aá]s o menos|as[ií] as[ií]|regular|depende)\b/i, g: 'asi_asi' },
  { re: /\b(s[ií],? claro|claro que s[ií]|por supuesto|exacto|correcto|efectivamente|de acuerdo|desde luego)\b/i, g: 'asentir' },
  { re: /\b(nunca|jam[aá]s|para nada|de ninguna manera|imposible)\b|^\s*no[,.!]/i, g: 'negar' },
  { re: /\b(hmm+|d[eé]jame pensar|veamos|a ver|vamos a ver)\b/i, g: 'pensar' },
  { re: /\b(felicidades|bravo|enhorabuena|lo lograste|qu[eé] gran trabajo)\b/i, g: 'aplaudir' },
  { re: /\b(t[uú] puedes|[aá]nimo|lo lograr[aá]s|vamos con todo|a por ello)\b/i, g: 'animo' },
  { re: /\b(wow|incre[ií]ble|no puede ser|sorprendente|qu[eé] sorpresa)\b/i, g: 'sorpresa' },
  { re: /\b(ay no|qu[eé] desastre|lo olvid[eé]|qu[eé] vergüenza ajena)\b/i, g: 'facepalm' },
  { re: /\b(secreto|shh+|entre nosotros)\b/i, g: 'shh' },
  { re: /\b(pasa|adelante|mira lo que tengo)\b/i, g: 'bienvenida' },
  { re: /\b(importante|ojo|f[ií]jate|atenci[oó]n|muy importante)\b/i, g: 'enfasis' },
  { re: /\b(uf|suspiro|qu[eé] cansancio|qu[eé] pena)\b/i, g: 'suspiro' },
  { re: /\b(ji ji|qu[eé] pena me da|me da pena|qu[eé] lindo)\b/i, g: 'risita' },
  { re: /\b(por all[aá]|all[aá]|mira eso)\b/i, g: 'senalar_lado' },
  { re: /\b(t[uú] eres|te lo digo a ti|usted)\b/i, g: 'senalar_tu' },
  { re: /\b(porque|es decir|o sea|imagina|d[eé]jame explicarte|por ejemplo)\b/i, g: 'explicar' },
];
const MOODS = [
  { re: /\b(me encanta|genial|excelente|qu[eé] bien|fant[aá]stic[oa]|feliz|maravillos[oa])\b/i, e: 'happy' },
  { re: /\b(lo siento|triste|lamentablemente|qu[eé] l[aá]stima|extra[ñn]o)\b/i, e: 'sad' },
  { re: /\b(preocupad[ao]|cuidado|peligro)\b/i, e: 'worried' },
  { re: /\b(me da miedo|asust)/i, e: 'scared' },
];
export function autoActions(text, { first = false } = {}) {
  const out = []; const t = String(text ?? '');
  for (const r of RULES) {
    if (r.first && !first) continue;
    const m = r.re.exec(t); if (m) { out.push({ type: 'gesto', value: r.g, frac: r.first ? 0 : m.index / Math.max(1, t.length), auto: true }); break; }
  }
  for (const r of MOODS) { const m = r.re.exec(t); if (m) { out.push({ type: 'emocion', value: r.e, amount: 0.7, frac: 0, auto: true }); break; } }
  if (!out.length && /\?\s*$/.test(t) && t.length > 12) out.push({ type: 'emocion', value: 'doubt', amount: 0.4, frac: 0, auto: true });
  return out;
}

// ---- Cortador de frases para streaming (no corta dentro de [etiquetas] ni de <think>) ----
export class SentenceStream {
  constructor({ minLen = 24 } = {}) { this.buf = ''; this.minLen = minLen; this.pend = ''; }
  push(chunk) { this.buf += chunk; return this._drain(false); }
  flush() { return this._drain(true); }
  _drain(final) {
    const out = []; let i = 0, start = 0, depth = 0;
    const b = this.buf;
    while (i < b.length) {
      if (b.startsWith('<think>', i)) { const e = b.indexOf('</think>', i); if (e === -1) { break; } i = e + 8; start = Math.max(start, i); this.pendDrop = true; continue; }
      const c = b[i];
      if (c === '[') depth++; else if (c === ']') depth = Math.max(0, depth - 1);
      if (depth === 0 && (/[.!?…]/.test(c) || c === '\n')) {
        let j = i + 1; while (j < b.length && /[.!?…"'»)\]]/.test(b[j])) j++;
        if (j >= b.length && !final) break;                      // aún puede venir más puntuación
        if (j >= b.length || /\s/.test(b[j]) || c === '\n') {
          const sent = (this.pend + b.slice(start, j)).trim(); this.pend = '';
          if (sent) { if (parseTags(sent).text.length < this.minLen && !final) this.pend = sent + ' '; else out.push(sent); }
          start = j; i = j; continue;
        }
      }
      i++;
    }
    this.buf = b.slice(start);
    if (final) { const rest = (this.pend + this.buf).trim(); this.buf = ''; this.pend = ''; if (parseTags(rest).text) out.push(rest); }
    return out;
  }
}
