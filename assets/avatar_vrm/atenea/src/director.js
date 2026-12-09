// Traduce etiquetas del LLM a acciones. Ejemplo:
//   "[emocion:alegre:0.5] [mirada:camara] ¡Hola! Qué gusto verte."
const norm = (s) => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();

const EMOCIONES = {
  alegre: 'happy', feliz: 'happy', risa: 'laugh', sonrisa: 'smile_soft',
  triste: 'sad', enojada: 'angry', enojado: 'angry', enfadada: 'angry',
  molesta: 'annoyed', molesto: 'annoyed',
  sorpresa: 'surprised', sorprendida: 'surprised',
  relajada: 'relaxed', relajado: 'relaxed', serena: 'serena',
  duda: 'doubt', curiosa: 'curious', pensando: 'thinking', pensativa: 'thinking',
  orgullosa: 'proud', tierna: 'tender', nerviosa: 'nervous', neutral: 'neutral',
};
const ESTADOS = { idle: 'idle', reposo: 'idle', escuchando: 'listening', pensando: 'thinking', hablando: 'speaking' };
const MIRADAS = { camara: 'camera', lejos: 'away', arriba: 'away', divagar: 'wander' };

export function parseTags(text = '') {
  const actions = [];
  const clean = text
    .replace(/\[([^\]:\s]+):([^\]:]+)(?::([\d.]+))?\]/g, (_, type, value, amount) => {
      actions.push({ type: norm(type), value: norm(value), amount: amount !== undefined ? parseFloat(amount) : undefined });
      return '';
    })
    .replace(/\s{2,}/g, ' ')
    .trim();
  return { text: clean, actions };
}

export class Director {
  constructor({ face, states, procedural, gestures = null }) {
    Object.assign(this, { face, states, procedural, gestures });
    this.lastSeq = 0;
    this.lastFallback = null;
  }
  setEmotion(emo, intensity = 1) {
    const key = EMOCIONES[norm(String(emo || 'serena'))] ?? emo;
    this.face.setEmotion(key, intensity);
  }
  run(actions) {
    for (const a of actions) {
      switch (a.type) {
        case 'emocion':
          this.face.setEmotion(EMOCIONES[a.value] ?? a.value, a.amount ?? 1);
          break;
        case 'estado':
          this.states.set(ESTADOS[a.value] ?? a.value);
          break;
        case 'mirada':
          this.procedural.forceGaze(MIRADAS[a.value] ?? a.value, a.amount ?? 3);
          break;
        case 'gesto':
          this.gestures?.play(a.value, { force: true });
          break;
        default:
          console.warn('[director] etiqueta desconocida:', a);
      }
    }
  }
  applyServerDirective(dir, fallbackEmotion = 'serena') {
    const mapEmo = (e) => EMOCIONES[norm(String(e || 'serena'))] ?? 'serena';
    const fb = mapEmo(fallbackEmotion);
    if (dir && typeof dir === 'object') {
      const seq = Number(dir.seq || 0);
      if (seq > 0 && seq !== this.lastSeq) {
        this.lastSeq = seq;
        this.lastFallback = fb;
        this.face.setEmotion(mapEmo(dir.emocion || fallbackEmotion), Number(dir.intensidad || 0.85));
        if (dir.gesto) this.gestures?.play(norm(dir.gesto), { force: true });
        if (dir.mirada) this.procedural.forceGaze(MIRADAS[norm(dir.mirada)] ?? 'camera', 3);
        return;
      }
    }
    if (fb !== this.lastFallback) {
      this.lastFallback = fb;
      this.face.setEmotion(fb, 1);
    }
  }
}
