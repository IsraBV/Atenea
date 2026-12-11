import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { VRMLoaderPlugin } from '@pixiv/three-vrm';
import { Procedural } from './procedural.js';
import { Face } from './face.js';
import { LipSync } from './lipsync.js';
import { States } from './states.js';
import { Gestures } from './gestures.js';
import { Director } from './director.js';
import { parseTags, SentenceStream } from './text.js';
import { buildSystemPrompt, QWEN_PARAMS, emotionList, gestureList } from './qwen.js';
import { initDebug } from './debug.js';

const params = new URLSearchParams(location.search);
const isTransparent = params.get('transparent') === '1';
if (isTransparent) document.body.classList.add('transparent');
if (params.get('embed') === '1') document.body.classList.add('embed');

const MODEL = '/overlay/vrm/modelo';

// Valores ajustables (tecla H o ?debug=1 para abrir el panel de ajuste)
export const cfg = {
  armDrop: 1.32, armFwd: 0.10, elbow: 0.45, fingerCurl: 1, gestureAmp: 0.8, stance: 1,
  breathHz: 0.25, breathAmp: 1, noiseAmp: 1,
  lipGain: 1.05, lipGate: 0.02, lipRange: 0.18, lipMax: 0.45, centroidShift: 0,
  jawMax: 0.18, consonantAmp: 1,
  autoGesture: true, autoGestureChance: 0.8, gestureMinGap: 3.5, gestureEmotion: true,
};
export const DEFAULT_CFG = { ...cfg };

const CFG_STORAGE_KEY = 'atenea_vrm_cfg';
const CFG_ENDPOINT = '/overlay/vrm/config';

function applyCfgPatch(patch) {
  if (!patch || typeof patch !== 'object') return;
  for (const k of Object.keys(cfg)) {
    const v = patch[k];
    if (typeof cfg[k] === 'boolean' && typeof v === 'boolean') cfg[k] = v;
    else if (typeof v === 'number' && Number.isFinite(v)) cfg[k] = v;
  }
}

async function loadSavedCfg() {
  try {
    const local = localStorage.getItem(CFG_STORAGE_KEY);
    if (local) applyCfgPatch(JSON.parse(local));
  } catch (_) {}
  try {
    const r = await fetch(CFG_ENDPOINT, { cache: 'no-store' });
    if (r.ok) {
      const data = await r.json();
      if (data && typeof data === 'object' && Object.keys(data).length) {
        applyCfgPatch(data);
        try { localStorage.setItem(CFG_STORAGE_KEY, JSON.stringify(cfg)); } catch (_) {}
      }
    }
  } catch (_) {}
}

export async function saveCfg() {
  let localOk = false;
  let serverOk = false;
  try {
    localStorage.setItem(CFG_STORAGE_KEY, JSON.stringify(cfg));
    localOk = true;
  } catch (_) {}
  try {
    const r = await fetch(CFG_ENDPOINT, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(cfg),
    });
    serverOk = r.ok;
  } catch (_) {}
  return { ok: serverOk || localOk, server: serverOk };
}

const canvas = document.getElementById('c');
const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true, powerPreference: 'high-performance' });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.outputColorSpace = THREE.SRGBColorSpace;

const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(28, 1, 0.1, 20);

const camState = { yaw: 0, pitch: 0.02, dist: 1.85, targetY: 1.30 };
function updateCamera() {
  const x = Math.sin(camState.yaw) * Math.cos(camState.pitch) * camState.dist;
  const y = camState.targetY + Math.sin(camState.pitch) * camState.dist;
  const z = Math.cos(camState.yaw) * Math.cos(camState.pitch) * camState.dist;
  camera.position.set(x, y, z);
  camera.lookAt(0, camState.targetY, 0);
}
updateCamera();

let dragging = false, lastX = 0, lastY = 0;
canvas.addEventListener('pointerdown', (e) => { dragging = true; lastX = e.clientX; lastY = e.clientY; });
window.addEventListener('pointerup', () => { dragging = false; });
window.addEventListener('pointermove', (e) => {
  if (!dragging) return;
  camState.yaw -= (e.clientX - lastX) * 0.006;
  camState.pitch = Math.max(-0.4, Math.min(0.45, camState.pitch + (e.clientY - lastY) * 0.005));
  lastX = e.clientX; lastY = e.clientY;
  updateCamera();
});
canvas.addEventListener('wheel', (e) => {
  e.preventDefault();
  camState.dist = Math.max(1.15, Math.min(3.6, camState.dist + e.deltaY * 0.0012));
  updateCamera();
}, { passive: false });

const keyLight = new THREE.DirectionalLight(0xfff5f8, 1.85);
keyLight.position.set(1.1, 1.8, 2.2);
scene.add(keyLight);
const rimLight = new THREE.DirectionalLight(0xf472b6, 0.65);
rimLight.position.set(-1.6, 1.7, -1.5);
scene.add(rimLight);
const fillLight = new THREE.HemisphereLight(0xe9d5ff, 0x1e1b2e, 0.85);
scene.add(fillLight);

function resize() {
  const w = Math.max(1, canvas.clientWidth || window.innerWidth);
  const h = Math.max(1, canvas.clientHeight || window.innerHeight);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
window.addEventListener('resize', resize);
if (typeof ResizeObserver !== 'undefined') {
  new ResizeObserver(resize).observe(canvas);
}
resize();

const status = document.getElementById('status');
const loader = new GLTFLoader();
loader.register((parser) => new VRMLoaderPlugin(parser));
const gltf = await loader.loadAsync(MODEL, (e) => {
  if (e.total && status) status.textContent = `Cargando Atenea v2.4… ${Math.round((e.loaded / e.total) * 100)}%`;
});
const vrm = gltf.userData.vrm;
const maxAniso = renderer.capabilities.getMaxAnisotropy();
vrm.scene.traverse((o) => {
  o.frustumCulled = false;
  const mats = Array.isArray(o.material) ? o.material : o.material ? [o.material] : [];
  for (const m of mats) {
    for (const key of ['map', 'shadeMultiplyTexture', 'normalMap', 'emissiveMap', 'rimMultiplyTexture', 'matcapTexture']) {
      const tex = m[key];
      if (tex && tex.isTexture) {
        tex.generateMipmaps = true;
        tex.minFilter = THREE.LinearMipmapLinearFilter;
        tex.magFilter = THREE.LinearFilter;
        tex.anisotropy = maxAniso;
        tex.needsUpdate = true;
      }
    }
  }
});
scene.add(vrm.scene);

// Cargar configuración guardada antes de inicializar los módulos y el panel
await loadSavedCfg();

// Módulos v2.4
const states = new States();
const lip = new LipSync(cfg);
const procedural = new Procedural(vrm, scene, cfg);
const face = new Face(vrm);
const jawBone = vrm.humanoid?.getNormalizedBoneNode('jaw') || null;
const gestures = new Gestures();
const director = new Director({ face, states, procedural, gestures, cfg });
procedural.onGazeShift = () => face.triggerBlink();
states.onChange = (name, s) => {
  if (s.emotion) face.setEmotion(s.emotion, 1);
  if (status) status.textContent = `Atenea v2.4 · ${name}`;
};
lip.onStart = (info) => director.begin(info?.duration ?? 0);
lip.onEnd = () => director.end();

// API pública v2.4
async function speak(audio, raw = '') {
  director.prepare(raw);
  await lip.speak(audio);
}
const queue = []; let pumping = false;
function enqueue(raw, tts) {
  const clean = parseTags(raw).text;
  queue.push({ raw, audio: clean ? Promise.resolve(tts(clean)) : Promise.resolve(null) });
  pump();
}
async function pump() {
  if (pumping) return; pumping = true;
  while (queue.length) {
    const job = queue.shift();
    try { const audio = await job.audio; if (audio) { director.prepare(job.raw); await lip.speak(audio); } }
    catch (e) { console.error('[atenea] error en TTS/audio:', e); }
  }
  pumping = false;
}
async function stream(chunks, tts) {
  const ss = new SentenceStream();
  for await (const c of chunks) for (const s of ss.push(c)) enqueue(s, tts);
  for (const s of ss.flush()) enqueue(s, tts);
}
const atenea = {
  speak,
  say: enqueue,
  stream,
  stop: () => { queue.length = 0; lip.stop(); director.next = null; },
  listen: () => states.set('listening'),
  think: () => states.set('thinking'),
  idle: () => states.set('idle'),
  state: (n) => states.set(n),
  emotion: (n, i = 1) => face.setEmotion(n, i),
  gesture: (n, o) => gestures.play(n, o),
  rehearse: (t, s) => director.rehearse(t, s),
  prompt: buildSystemPrompt,
  params: QWEN_PARAMS,
  vocab: { gestures: gestureList(), emotions: emotionList() },
  log: () => director.log,
  parseTags,
};
window.atenea = atenea;
window.setAteneaEmotion = (emo, intensity = 1) => director.setEmotion(emo, intensity);
window.setAteneaDemo = (on) => lip.setServerInput({ ...lip.server, demo: !!on });

if (status) {
  status.textContent = !jawBone ? '⚠ El modelo no tiene hueso jaw' : face.missing.length
    ? `⚠ Faltan expresiones: ${face.missing.join(', ')}`
    : 'Atenea v2.4 · Lista';
}
initDebug({ atenea, cfg, defaults: DEFAULT_CFG, saveCfg, lip, states });
const panelEl = document.getElementById('panel');
if (panelEl) panelEl.hidden = params.get('debug') !== '1';

// Polling autónomo 30 Hz hacia el servidor local de Atenea
let lastServerState = null;
async function pollAtenea() {
  try {
    const r = await fetch('/overlay/avatar/estado', { cache: 'no-store' });
    if (!r.ok) return;
    const d = await r.json();
    const hablando = !!d.hablando;
    const pensando = !!d.pensando;
    const escuchando = !!d.escuchando;

    if (!lip.speaking) {
      lip.setServerInput({
        mouth: Number(d.boca || 0),
        vocal: String(d.vocal || 'sil'),
        speaking: hablando,
        demo: lip.server.demo,
      });
      const nextState = hablando ? 'speaking' : pensando ? 'thinking' : escuchando ? 'listening' : 'idle';
      if (nextState !== lastServerState) {
        lastServerState = nextState;
        states.set(nextState);
      }
    }
    director.applyServerDirective(d.director, d.emocion || 'neutral');
  } catch (_) {}
}
setInterval(pollAtenea, 33);

// Bucle principal v2.4. El orden importa.
const clock = new THREE.Clock();
let t = 0;
renderer.setAnimationLoop(() => {
  const dt = Math.min(clock.getDelta(), 1 / 30); // evita saltos en spring bones
  t += dt;
  lip.update(dt);
  face.setLipsync(lip.weights, lip.open);
  director.update(dt);
  procedural.update(dt, t, states.cfg, lip.open, gestures.update(dt), face.headBias);
  face.update(dt, states.cfg);
  if (jawBone) jawBone.rotation.x = lip.jaw * cfg.jawMax; // + = abre la boca
  vrm.update(dt); // aplica huesos, mirada, expresiones y spring bones
  renderer.render(scene, camera);
});
