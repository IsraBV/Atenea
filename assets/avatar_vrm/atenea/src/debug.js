import { RECIPES } from './face.js';
import { EFFECT_NAMES } from './effects.js';
import { PHYSICS_PRESETS } from './physics.js';

// Panel de pruebas y ajuste v2.5. Tecla H para ocultar/mostrar.
// Incluye 24 gestos IK (+ espejo), emociones + ojos 3D Blender, efectos anime, física por familia y viento.
export function initDebug({ atenea, cfg, defaults = null, saveCfg = null, lip, states, effects = null, physics = null, face = null }) {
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

  const sg = section('Gestos (24)');
  const mirrorBox = document.createElement('label'); mirrorBox.className = 'chk';
  const mirrorIn = document.createElement('input'); mirrorIn.type = 'checkbox';
  mirrorBox.append(mirrorIn, ' Espejo (lado izquierdo)');
  sg.appendChild(mirrorBox);
  for (const g of atenea.vocab.gestures) {
    const b = button(sg, g.tag, () => atenea.gesture(g.tag, { mirror: mirrorIn.checked }));
    b.title = `${g.help} · ${g.when}`;
  }

  const emo = { intensity: 1 };
  const s2 = section('Emoción (25)');
  slider(s2, 'Intensidad', emo, 'intensity', 0, 1, 0.05);
  for (const e of Object.keys(RECIPES)) button(s2, e, () => atenea.emotion(e, emo.intensity));

  const sr = section('Ensayo de texto (sin audio)');
  const ta = document.createElement('textarea'); ta.rows = 4;
  ta.value = '[emocion:alegre:0.6] [gesto:saludo] ¡Hola! Qué gusto verte. [gesto:explicar] Hoy te voy a contar algo. [emocion:sorpresa] [gesto:sorpresa] ¡No te lo vas a creer!';
  sr.appendChild(ta);
  const dur = { s: 8 }; slider(sr, 'Duración simulada (s)', dur, 's', 2, 20, 0.5);
  button(sr, '▶ Ensayar', () => atenea.rehearse(ta.value, dur.s));
  const logEl = document.createElement('div'); logEl.className = 'log'; sr.appendChild(logEl);
  setInterval(() => { logEl.textContent = atenea.log().slice(-5).join(' → '); }, 400);

  const s3 = section('Audio (prueba de lip sync)');
  const tags = document.createElement('input');
  tags.type = 'text'; tags.placeholder = '[emocion:alegre:0.5]'; tags.value = '[emocion:alegre:0.5]';
  s3.appendChild(tags);
  const file = document.createElement('input');
  file.type = 'file'; file.accept = 'audio/*';
  file.onchange = async () => { if (file.files[0]) atenea.speak(await file.files[0].arrayBuffer(), tags.value); };
  s3.appendChild(file);
  button(s3, 'Detener', () => atenea.stop());
  let demoOn = false;
  const demoBtn = button(s3, 'Demo Voz', () => {
    demoOn = !demoOn;
    window.setAteneaDemo?.(demoOn);
    demoBtn.textContent = demoOn ? 'Demo Voz ●' : 'Demo Voz';
    demoBtn.style.background = demoOn ? '#db2777' : '';
    demoBtn.style.color = demoOn ? '#fff' : '';
  });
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
  slider(s4, 'Gestos al hablar (balanceo)', cfg, 'gestureAmp', 0, 2, 0.05);
  slider(s4, 'Gestos automáticos: probabilidad', cfg, 'autoGestureChance', 0, 1, 0.05);
  slider(s4, 'Gestos: pausa mínima (s)', cfg, 'gestureMinGap', 0, 10, 0.5);
  slider(s4, 'Peso / contrapposto', cfg, 'stance', 0, 2, 0.05);
  slider(s4, 'Respiración', cfg, 'breathAmp', 0, 3, 0.1);
  slider(s4, 'Micro-movimiento', cfg, 'noiseAmp', 0, 3, 0.1);
  slider(s4, 'Boca: apertura máx.', cfg, 'lipMax', 0.1, 0.9, 0.01);
  slider(s4, 'Mandíbula: apertura', cfg, 'jawMax', 0, 0.5, 0.01);
  slider(s4, 'Consonantes (labios)', cfg, 'consonantAmp', 0, 2, 0.05);
  slider(s4, 'Lip sync: ganancia', cfg, 'lipGain', 0.3, 4, 0.05);
  slider(s4, 'Lip sync: umbral', cfg, 'lipGate', 0, 0.08, 0.001);
  slider(s4, 'Lip sync: rango', cfg, 'lipRange', 0.03, 0.5, 0.005);
  slider(s4, 'Vocales: sesgo (Hz)', cfg, 'centroidShift', -800, 800, 10);

  // --- Efectos Anime & Rubor 3D ---
  const sfx = section('Efectos Anime & Rubor');
  for (const fx of [...EFFECT_NAMES, 'salto', 'temblor']) {
    button(sfx, fx, () => atenea.effect(fx, 3.5));
  }
  const blushState = { val: 0 };
  if (face) {
    const bw = document.createElement('div'); bw.className = 'sl';
    const bhead = document.createElement('div'); bhead.className = 'sl-head';
    const bname = document.createElement('b'); bname.textContent = 'Rubor mejillas 3D';
    const bval = document.createElement('span'); bval.textContent = '0';
    const binp = document.createElement('input');
    Object.assign(binp, { type: 'range', min: 0, max: 1, step: 0.05, value: 0 });
    binp.oninput = () => {
      blushState.val = parseFloat(binp.value);
      bval.textContent = blushState.val.toFixed(2);
      face.setBlush(blushState.val);
    };
    bhead.append(bname, bval); bw.append(bhead, binp); sfx.appendChild(bw);
  }
  slider(sfx, 'Tamaño efectos', cfg, 'fxScale', 0.4, 2.0, 0.05);

  // --- Física Ropa & Pelo (SpringBones + Viento) ---
  const sp = section('Física Ropa / Pelo & Viento');
  for (const pname of Object.keys(PHYSICS_PRESETS)) {
    button(sp, pname, () => { physics?.applyPreset(pname); markDirty(); });
  }
  button(sp, '🌬 Ráfaga viento', () => atenea.wind(1.25, 3.8));
  slider(sp, 'Rigidez pelo', cfg, 'physHair', 0.3, 2.2, 0.05);
  slider(sp, 'Rigidez chaqueta', cfg, 'physCoat', 0.3, 2.2, 0.05);
  slider(sp, 'Rigidez mangas', cfg, 'physSleeve', 0.3, 2.2, 0.05);
  slider(sp, 'Rigidez capucha', cfg, 'physHood', 0.3, 2.2, 0.05);
  slider(sp, 'Gravedad ropa/pelo', cfg, 'physGravity', 0.0, 2.5, 0.05);
  slider(sp, 'Viento continuo', cfg, 'physWind', 0.0, 2.0, 0.05);

  const tick = () => { bar.style.width = `${Math.round(lip.open * 100)}%`; requestAnimationFrame(tick); };
  tick();
  window.addEventListener('keydown', (e) => {
    if (e.key.toLowerCase() === 'h' && e.target.tagName !== 'INPUT' && e.target.tagName !== 'TEXTAREA') {
      p.hidden = !p.hidden;
    }
  });
}
