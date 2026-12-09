import { RECIPES } from './face.js';

// Panel de pruebas y ajuste. Tecla H para ocultar/mostrar.
// Cada slider tiene un botón ↺ que lo regresa a su valor inicial.
export function initDebug({ atenea, cfg, defaults = null, saveCfg = null, lip, states }) {
  const p = document.getElementById('panel');
  if (!p) return;
  const resetters = [];
  let markDirty = () => {};

  const section = (title) => {
    const h = document.createElement('h4'); h.textContent = title; p.appendChild(h);
    const d = document.createElement('div'); d.className = 'row'; p.appendChild(d); return d;
  };
  const button = (parent, label, fn) => {
    const b = document.createElement('button'); b.textContent = label; b.onclick = fn; parent.appendChild(b); return b;
  };

  const slider = (parent, label, obj, key, min, max, step) => {
    const initial = (obj === cfg && defaults && key in defaults) ? defaults[key] : obj[key];
    const w = document.createElement('div'); w.className = 'sl';
    const head = document.createElement('div'); head.className = 'sl-head';
    const name = document.createElement('b'); name.textContent = label;
    const val = document.createElement('span');
    const reset = document.createElement('button');
    reset.className = 'reset'; reset.textContent = '↺'; reset.title = `Restablecer (${initial})`;
    const input = document.createElement('input');
    Object.assign(input, { type: 'range', min, max, step });
    const set = (v, dirty = false) => {
      obj[key] = v; input.value = v; val.textContent = +v.toFixed(3);
      if (dirty && obj === cfg) markDirty();
    };
    input.oninput = () => set(parseFloat(input.value), true);
    reset.onclick = () => set(initial, true);
    resetters.push(() => set(initial, true));
    set(obj[key], false);
    head.append(name, val, reset);
    w.append(head, input);
    parent.appendChild(w);
  };

  const s1 = section('Estado');
  for (const s of ['idle', 'listening', 'thinking', 'speaking']) button(s1, s, () => atenea.state(s));

  const emo = { intensity: 1 };
  const s2 = section('Emoción');
  slider(s2, 'Intensidad', emo, 'intensity', 0, 1, 0.05);
  for (const e of Object.keys(RECIPES)) button(s2, e, () => atenea.emotion(e, emo.intensity));

  const sg = section('Gestos');
  for (const g of ['saludo', 'explicar', 'enfasis_der', 'enfasis_izq', 'encoger', 'senalar', 'menton', 'asentir', 'negar']) {
    button(sg, g, () => atenea.gesture(g));
  }

  const s3 = section('Audio (prueba de lip sync)');
  const tags = document.createElement('input');
  tags.type = 'text'; tags.placeholder = '[emocion:alegre:0.5]'; tags.value = '[emocion:alegre:0.5]';
  s3.appendChild(tags);
  const file = document.createElement('input');
  file.type = 'file'; file.accept = 'audio/*';
  file.onchange = async () => { if (file.files[0]) atenea.speak(await file.files[0].arrayBuffer(), tags.value); };
  s3.appendChild(file);
  button(s3, 'Detener', () => atenea.stop());
  const meter = document.createElement('div'); meter.className = 'meter';
  const bar = document.createElement('div'); meter.appendChild(bar); s3.appendChild(meter);

  const s4 = section('Ajustes');
  if (saveCfg) {
    const saveBtn = button(s4, '💾 Guardar configuración', async () => {
      saveBtn.disabled = true;
      saveBtn.classList.remove('saved', 'dirty');
      saveBtn.textContent = 'Guardando…';
      const res = await saveCfg();
      saveBtn.disabled = false;
      if (res?.ok) {
        saveBtn.classList.add('saved');
        saveBtn.textContent = res.server ? '✓ Guardado' : '✓ Guardado (local)';
        setTimeout(() => {
          saveBtn.classList.remove('saved');
          if (!saveBtn.classList.contains('dirty')) saveBtn.textContent = '💾 Guardar configuración';
        }, 2000);
      } else {
        saveBtn.textContent = '⚠ Error al guardar';
        setTimeout(() => { saveBtn.textContent = '💾 Guardar configuración'; }, 2500);
      }
    });
    saveBtn.className = 'save-cfg';
    markDirty = () => {
      saveBtn.classList.remove('saved');
      saveBtn.classList.add('dirty');
      saveBtn.textContent = '💾 Guardar configuración *';
    };
  }
  button(s4, '↺ Restablecer todo', () => resetters.forEach((fn) => fn())).className = 'reset-all';
  slider(s4, 'Brazos abajo', cfg, 'armDrop', 0.6, 1.5, 0.01);
  slider(s4, 'Brazos adelante', cfg, 'armFwd', -0.2, 0.5, 0.01);
  slider(s4, 'Codo', cfg, 'elbow', 0, 1, 0.01);
  slider(s4, 'Dedos', cfg, 'fingerCurl', 0, 2, 0.05);
  slider(s4, 'Gestos al hablar', cfg, 'gestureAmp', 0, 2, 0.05);
  slider(s4, 'Peso / contrapposto', cfg, 'stance', 0, 2, 0.05);
  slider(s4, 'Velocidad caminata', cfg, 'roamSpeed', 0, 0.9, 0.05);
  slider(s4, 'Respiración', cfg, 'breathAmp', 0, 3, 0.1);
  slider(s4, 'Micro-movimiento', cfg, 'noiseAmp', 0, 3, 0.1);
  slider(s4, 'Boca: apertura máx.', cfg, 'lipMax', 0.1, 0.9, 0.01);
  slider(s4, 'Mandíbula: apertura', cfg, 'jawMax', 0, 0.5, 0.01);
  slider(s4, 'Consonantes (labios)', cfg, 'consonantAmp', 0, 2, 0.05);
  slider(s4, 'Lip sync: ganancia', cfg, 'lipGain', 0.3, 4, 0.05);
  slider(s4, 'Lip sync: umbral', cfg, 'lipGate', 0, 0.08, 0.001);
  slider(s4, 'Lip sync: rango', cfg, 'lipRange', 0.03, 0.5, 0.005);
  slider(s4, 'Vocales: sesgo (Hz)', cfg, 'centroidShift', -800, 800, 10);

  const tick = () => { bar.style.width = `${Math.round(lip.open * 100)}%`; requestAnimationFrame(tick); };
  tick();
  window.addEventListener('keydown', (e) => { if (e.key.toLowerCase() === 'h' && e.target.tagName !== 'INPUT') p.hidden = !p.hidden; });
}
