import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { VRMLoaderPlugin } from '@pixiv/three-vrm';
import { Procedural } from './procedural.js?v=19';
import { Face } from './face.js?v=8';
import { LipSync } from './lipsync.js';
import { States } from './states.js?v=3';
import { Gestures } from './gestures.js';
import { Effects } from './effects.js';
import { Physics } from './physics.js?v=2';
import { Director } from './director.js?v=6';
import { parseTags, SentenceStream } from './text.js?v=3';
import { buildSystemPrompt, QWEN_PARAMS, emotionList, gestureList } from './qwen.js';
import { initDebug } from './debug.js';
import { WardrobeManager } from './wardrobe.js?v=20';
import { AvatarAnimator } from './animator.js?v=6';
import { PoseInertializer } from './inertializer.js?v=1';
import { PostureTransitionController, stateToPostureFamily } from './transitions.js?v=2';

const params = new URLSearchParams(location.search);
const isTransparent = params.get('transparent') === '1';
const isDesktopMode = params.get('desktop') === '1';
const isImmersiveMode = params.get('immersive') === '1' || (!isDesktopMode && !isTransparent);
if (isTransparent) {
  document.body.classList.add('transparent');
  document.documentElement.classList.add('transparent');
}
if (params.get('embed') === '1') document.body.classList.add('embed');

const MODEL = `/overlay/vrm/modelo?v=${Date.now()}`;

// Valores ajustables (tecla H o ?debug=1 para abrir el panel de ajuste)
export const cfg = {
  armDrop: 1.32, armFwd: 0.10, elbow: 0.45, fingerCurl: 1, gestureAmp: 0.8, stance: 1,
  breathHz: 0.25, breathAmp: 1, noiseAmp: 1,
  lipGain: 1.05, lipGate: 0.02, lipRange: 0.18, lipMax: 0.45, centroidShift: 0,
  jawMax: 0.18, consonantAmp: 1,
  autoGesture: true, autoGestureChance: 0.8, gestureMinGap: 3.5, gestureEmotion: true,
  fxEnabled: true, fxScale: 1.0,
  physHair: 1.0, physCoat: 1.0, physSleeve: 1.0, physHood: 1.0, physGravity: 1.0, physWind: 0.0,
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
const renderer = new THREE.WebGLRenderer({
  canvas,
  alpha: true,
  antialias: true,
  premultipliedAlpha: true,
  preserveDrawingBuffer: false,
  powerPreference: 'high-performance',
});
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.setClearColor(0x000000, 0);
renderer.autoClear = true;
// Nota: ANGLE D3D11 (FXC) se bloquea >10s compilando PCFSoftShadowMap sobre 13 shaders MToon;
// las sombras anime de nariz, rostro y ropa vienen nativamente de VRMC_materials_mtoon + keyLight lateral.
renderer.shadowMap.enabled = false;

canvas.addEventListener('webglcontextlost', (e) => {
  e.preventDefault();
  console.warn('[atenea] Contexto WebGL perdido (p. ej. cambio de VRAM); esperando recuperación…');
});
canvas.addEventListener('webglcontextrestored', () => {
  console.info('[atenea] Contexto WebGL recuperado');
  renderer.setClearColor(0x000000, 0);
  renderer.autoClear = true;
  resize();
});

const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(28, 1, 0.08, 20);

const camState = { yaw: 0, pitch: 0.02, dist: 1.85, targetX: 0, targetY: 1.24, targetZ: 0 };
const CAM_DEFAULT = { yaw: 0, pitch: 0.02, dist: 1.85, targetX: 0, targetY: 1.24, targetZ: 0 };
let userManualCam = false;
let lastAutoCamPosture = 'stand';
const _camForward = new THREE.Vector3();
const _camRight = new THREE.Vector3();
const _camUp = new THREE.Vector3();
const _camHeadPos = new THREE.Vector3();
const _camChestPos = new THREE.Vector3();
function updateCamera() {
  camera.position.set(
    camState.targetX + Math.sin(camState.yaw) * Math.cos(camState.pitch) * camState.dist,
    camState.targetY + Math.sin(camState.pitch) * camState.dist,
    camState.targetZ + Math.cos(camState.yaw) * Math.cos(camState.pitch) * camState.dist,
  );
  camera.lookAt(camState.targetX, camState.targetY, camState.targetZ);
}
updateCamera();

// En modo escritorio NO rotar la cámara con el mouse: arrastrar sirve para CARGAR a Atenea.
// En Modo Inmersivo / Esfera: controles completos estilo VRoid Studio + auto-enfoque inteligente al acostarse/sentarse.
if (isImmersiveMode) {
  let dragMode = null; // 'orbit' | 'pan'
  let lastX = 0, lastY = 0;
  canvas.addEventListener('contextmenu', (e) => e.preventDefault());
  canvas.addEventListener('pointerdown', (e) => {
    if (e.button === 1 || (e.shiftKey && (e.button === 0 || e.button === 2))) {
      dragMode = 'pan';
      e.preventDefault();
    } else if (e.button === 0 || e.button === 2) {
      dragMode = 'orbit';
      e.preventDefault();
    } else {
      return;
    }
    lastX = e.clientX;
    lastY = e.clientY;
    userManualCam = true;
    window._ateneaDragging = true;
    try { canvas.setPointerCapture(e.pointerId); } catch (_) {}
  });
  const endDrag = () => { dragMode = null; window._ateneaDragging = false; };
  window.addEventListener('pointerup', endDrag);
  window.addEventListener('pointercancel', endDrag);
  window.addEventListener('pointermove', (e) => {
    if (!dragMode) return;
    const dx = e.clientX - lastX;
    const dy = e.clientY - lastY;
    lastX = e.clientX;
    lastY = e.clientY;
    if (dragMode === 'orbit') {
      camState.yaw -= dx * 0.0065;
      camState.pitch = Math.max(-0.65, Math.min(0.75, camState.pitch + dy * 0.0055));
    } else if (dragMode === 'pan') {
      const panScale = camState.dist * 0.0014;
      camera.getWorldDirection(_camForward);
      _camRight.crossVectors(_camForward, camera.up).normalize();
      _camUp.crossVectors(_camRight, _camForward).normalize();
      camState.targetX = Math.max(-1.2, Math.min(1.2, camState.targetX - _camRight.x * dx * panScale + _camUp.x * dy * panScale));
      camState.targetY = Math.max(0.05, Math.min(1.85, camState.targetY - _camRight.y * dx * panScale + _camUp.y * dy * panScale));
      camState.targetZ = Math.max(-1.2, Math.min(1.2, camState.targetZ - _camRight.z * dx * panScale + _camUp.z * dy * panScale));
    }
    updateCamera();
  });
  canvas.addEventListener('wheel', (e) => {
    e.preventDefault();
    userManualCam = true;
    const step = Math.max(0.04, camState.dist * 0.08);
    camState.dist = Math.max(0.45, Math.min(4.2, camState.dist + Math.sign(e.deltaY) * step));
    updateCamera();
  }, { passive: false });
  canvas.addEventListener('dblclick', () => {
    userManualCam = false;
    Object.assign(camState, CAM_DEFAULT);
    updateCamera();
  });
  window.addEventListener('keydown', (e) => {
    if (e.target && ['INPUT', 'TEXTAREA'].includes(e.target.tagName)) return;
    if (e.key === 'r' || e.key === 'R') {
      userManualCam = false;
      Object.assign(camState, CAM_DEFAULT);
      updateCamera();
    }
  });
}

// Iluminación calibrada estilo VRoid Studio para preservar 100% las sombras MToon exportadas en el VRM
// (shadeColorFactor rosado en nariz/rostro/piel y lavanda en ropa blanca) + shadowMap real de flequillo/cuello/ropa.
// Nota: Face_00_SKIN tiene shadingShiftFactor=+0.164, por lo que requiere luz lateral-frontal estilo VRoid Studio
// para esculpir limpiamente la sombra de la nariz y la mejilla sin lavar el sombreado cel.
const keyLight = new THREE.DirectionalLight(0xffffff, 2.40);
keyLight.position.set(-2.45, 1.95, 0.45);
keyLight.target.position.set(0, 0.85, 0);
scene.add(keyLight);
scene.add(keyLight.target);

const fillLight = new THREE.HemisphereLight(0xf8f3ff, 0x3b2c54, 0.30);
scene.add(fillLight);

// Sombra de contacto suave bajo los pies en Modo Esfera (sin shadowMap costoso en D3D11, no aparece en escritorio)
if (!isTransparent && !isDesktopMode) {
  const sc = document.createElement('canvas');
  sc.width = 128; sc.height = 128;
  const sctx = sc.getContext('2d');
  const sg = sctx.createRadialGradient(64, 64, 8, 64, 64, 62);
  sg.addColorStop(0, 'rgba(0, 0, 0, 0.42)');
  sg.addColorStop(0.55, 'rgba(0, 0, 0, 0.18)');
  sg.addColorStop(1, 'rgba(0, 0, 0, 0.0)');
  sctx.fillStyle = sg;
  sctx.fillRect(0, 0, 128, 128);
  const sTex = new THREE.CanvasTexture(sc);
  const shadowFloor = new THREE.Mesh(
    new THREE.CircleGeometry(0.58, 36),
    new THREE.MeshBasicMaterial({ map: sTex, transparent: true, depthWrite: false }),
  );
  shadowFloor.rotation.x = -Math.PI / 2;
  shadowFloor.position.y = 0.001;
  scene.add(shadowFloor);
}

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
let gltf;
try {
  gltf = await loader.loadAsync(MODEL, (e) => {
    if (e.total && status) status.textContent = `Cargando Atenea… ${Math.round((e.loaded / e.total) * 100)}%`;
  });
} catch (err) {
  console.error('[atenea] Error al cargar VRM:', err);
  if (status) status.textContent = `Error al cargar avatar: ${err?.message || err}`;
  throw err;
}
const vrm = gltf.userData.vrm;
const maxAniso = renderer.capabilities.getMaxAnisotropy();
vrm.scene.traverse((o) => {
  o.frustumCulled = false;
  const mats = Array.isArray(o.material) ? o.material : o.material ? [o.material] : [];
  for (const m of mats) {
    // Orden de capas de ropa/piel vía polygonOffset: evita que la piel traspase las mallas/medias
    // o que la capa interior se filtre por encima de la túnica gris y la chaqueta
    const mName = String(m.name || '').toLowerCase();
    if (mName.includes('body_00_skin')) {
      m.polygonOffset = true; m.polygonOffsetFactor = 2.5; m.polygonOffsetUnits = 2.5;
    } else if (mName.includes('bottoms_01_cloth')) {
      m.polygonOffset = true; m.polygonOffsetFactor = 1.4; m.polygonOffsetUnits = 1.4;
    } else if (mName.includes('onepiece_00_cloth')) {
      m.polygonOffset = true; m.polygonOffsetFactor = 0.6; m.polygonOffsetUnits = 0.6;
    } else if (mName.includes('002_04_tops_01_cloth') || mName.includes('005_01_tops_01_cloth')) {
      m.polygonOffset = true; m.polygonOffsetFactor = -1.2; m.polygonOffsetUnits = -1.2;
    } else if (mName.includes('tops_01_cloth')) {
      m.polygonOffset = true; m.polygonOffsetFactor = -2.2; m.polygonOffsetUnits = -2.2;
    }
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

// Referencia de altura del suelo medida en pose de pie real (huesos raw tras updateMatrixWorld)
// para evitar que botas o puntas se hundan bajo la barra de tareas al sentarse, agacharse o aterrizar.
const _footTmp = new THREE.Vector3();
const _rawFeet = [
  vrm.humanoid?.getRawBoneNode('leftFoot'),
  vrm.humanoid?.getRawBoneNode('rightFoot'),
].filter(Boolean);
const _rawToes = [
  vrm.humanoid?.getRawBoneNode('leftToes'),
  vrm.humanoid?.getRawBoneNode('rightToes'),
].filter(Boolean);
const _rawLieSupport = [
  vrm.humanoid?.getRawBoneNode('hips'),
  vrm.humanoid?.getRawBoneNode('spine'),
  vrm.humanoid?.getRawBoneNode('chest'),
  vrm.humanoid?.getRawBoneNode('leftUpperLeg'),
  vrm.humanoid?.getRawBoneNode('rightUpperLeg'),
  vrm.humanoid?.getRawBoneNode('leftLowerLeg'),
  vrm.humanoid?.getRawBoneNode('rightLowerLeg'),
  vrm.humanoid?.getRawBoneNode('leftLowerArm'),
  vrm.humanoid?.getRawBoneNode('rightLowerArm'),
].filter(Boolean);
const _rawHands = [
  vrm.humanoid?.getRawBoneNode('leftHand'),
  vrm.humanoid?.getRawBoneNode('rightHand'),
].filter(Boolean);
const _rawElbows = [
  vrm.humanoid?.getRawBoneNode('leftLowerArm'),
  vrm.humanoid?.getRawBoneNode('rightLowerArm'),
].filter(Boolean);
const _rawFingers = [
  vrm.humanoid?.getRawBoneNode('leftMiddleDistal'),
  vrm.humanoid?.getRawBoneNode('rightMiddleDistal'),
  vrm.humanoid?.getRawBoneNode('leftIndexDistal'),
  vrm.humanoid?.getRawBoneNode('rightIndexDistal'),
  vrm.humanoid?.getRawBoneNode('leftThumbDistal'),
  vrm.humanoid?.getRawBoneNode('rightThumbDistal'),
].filter(Boolean);
const _rawKnees = [
  vrm.humanoid?.getRawBoneNode('leftLowerLeg'),
  vrm.humanoid?.getRawBoneNode('rightLowerLeg'),
  vrm.humanoid?.getRawBoneNode('leftUpperLeg'),
  vrm.humanoid?.getRawBoneNode('rightUpperLeg'),
].filter(Boolean);
const _rawTorso = [
  vrm.humanoid?.getRawBoneNode('hips'),
  vrm.humanoid?.getRawBoneNode('spine'),
  vrm.humanoid?.getRawBoneNode('chest'),
].filter(Boolean);

// Collider analítico de muslos (cápsula 3D) para que al sentarse las manos se apoyen SOBRE el muslo y jamás se claven dentro
const _thighPair = [
  {
    sgn: 1,
    upLeg: vrm.humanoid?.getRawBoneNode('leftUpperLeg'),
    loLeg: vrm.humanoid?.getRawBoneNode('leftLowerLeg'),
    hand: vrm.humanoid?.getRawBoneNode('leftHand'),
    mid: vrm.humanoid?.getRawBoneNode('leftMiddleProximal'),
    upArmNorm: vrm.humanoid?.getNormalizedBoneNode('leftUpperArm'),
    loArmNorm: vrm.humanoid?.getNormalizedBoneNode('leftLowerArm'),
  },
  {
    sgn: -1,
    upLeg: vrm.humanoid?.getRawBoneNode('rightUpperLeg'),
    loLeg: vrm.humanoid?.getRawBoneNode('rightLowerLeg'),
    hand: vrm.humanoid?.getRawBoneNode('rightHand'),
    mid: vrm.humanoid?.getRawBoneNode('rightMiddleProximal'),
    upArmNorm: vrm.humanoid?.getNormalizedBoneNode('rightUpperArm'),
    loArmNorm: vrm.humanoid?.getNormalizedBoneNode('rightLowerArm'),
  },
];
const _vA = new THREE.Vector3();
const _vB = new THREE.Vector3();
const _vP = new THREE.Vector3();
const _vAB = new THREE.Vector3();
const _vClosest = new THREE.Vector3();

function resolveSittingHandThighCollision() {
  if (states.name !== 'sit_taskbar' && states.name !== 'sit_crossed' && states.name !== 'doze') return;
  if (transitions.isTransitioning || (procedural.lieProg ?? 0) > 0.04) return;
  vrm.scene.updateMatrixWorld(true);
  const thighRadius = states.name === 'sit_crossed' ? 0.048 : 0.044;
  const handRadius = 0.008;
  const minClear = thighRadius + handRadius;
  let adjusted = false;
  for (const side of _thighPair) {
    if (!side.hand || !side.upArmNorm || !side.loArmNorm) continue;
    const thighsToCheck = states.name === 'sit_crossed' ? _thighPair : [side];
    let maxPen = 0;
    for (const leg of thighsToCheck) {
      if (!leg.upLeg || !leg.loLeg) continue;
      leg.upLeg.getWorldPosition(_vA);
      leg.loLeg.getWorldPosition(_vB);
      _vAB.subVectors(_vB, _vA);
      const lenSq = Math.max(1e-5, _vAB.lengthSq());
      for (const ptBone of [side.hand, side.mid]) {
        if (!ptBone) continue;
        ptBone.getWorldPosition(_vP);
        const tProj = Math.max(0.15, Math.min(0.96, _vP.clone().sub(_vA).dot(_vAB) / lenSq));
        _vClosest.copy(_vA).addScaledVector(_vAB, tProj);
        const horizDist = Math.hypot(_vP.x - _vClosest.x, _vP.z - _vClosest.z);
        if (horizDist < thighRadius * 1.55) {
          const pen = (_vClosest.y + minClear) - _vP.y;
          if (pen > maxPen) maxPen = pen;
        }
      }
    }
    if (maxPen > 0.003) {
      const liftRad = Math.min(0.32, Math.asin(Math.min(0.80, maxPen / 0.28)));
      side.upArmNorm.rotation.z += side.sgn * liftRad * 0.36;
      side.upArmNorm.rotation.x -= liftRad * 0.16;
      adjusted = true;
    }
  }
  if (adjusted) vrm.humanoid.update();
}

// Barrera física de pie / balanceo / caminata: impide que muñecas, manos o mangas se hundan en las caderas/muslos
const _hipsRawNode = vrm.humanoid?.getRawBoneNode('hips') || null;
const _vHipPos = new THREE.Vector3();
const _vHipRight = new THREE.Vector3();
const _vRel = new THREE.Vector3();
const _qHipWorld = new THREE.Quaternion();

function resolveStandingArmHipCollision() {
  if (_AIR_STATES.has(states.name) || transitions.isTransitioning) return;
  if (states.name === 'lie_down' || states.name.startsWith('sit_') || states.name === 'doze' || (procedural.lieProg ?? 0) > 0.04) return;
  if (!_hipsRawNode) return;
  vrm.scene.updateMatrixWorld(true);
  _hipsRawNode.getWorldPosition(_vHipPos);
  _hipsRawNode.getWorldQuaternion(_qHipWorld);
  // Eje +X local de hips apunta hacia la izquierda del avatar en mundo
  _vHipRight.set(1, 0, 0).applyQuaternion(_qHipWorld).normalize();

  const hipHalfWidth = 0.165; // semiancho real cadera/muslo + manga puffer + palma
  let adjusted = false;

  for (const side of _thighPair) {
    if (!side.hand || !side.upArmNorm || !side.upLeg || !side.loLeg) continue;
    let maxPen = 0;
    // 1. Comprobar distancia lateral respecto al centro de caderas y cápsula del muslo del mismo lado
    side.upLeg.getWorldPosition(_vA);
    side.loLeg.getWorldPosition(_vB);
    _vAB.subVectors(_vB, _vA);
    const lenSq = Math.max(1e-5, _vAB.lengthSq());

    for (const ptBone of [side.hand, side.mid]) {
      if (!ptBone) continue;
      ptBone.getWorldPosition(_vP);
      // Solo actuar si la mano está a la altura de cadera/muslos (no cuando saluda arriba)
      if (_vP.y > _vHipPos.y + 0.12 || _vP.y < _vHipPos.y - 0.42) continue;

      // Distancia al muslo (cápsula 3D real)
      const tProj = Math.max(0.0, Math.min(0.85, _vP.clone().sub(_vA).dot(_vAB) / lenSq));
      _vClosest.copy(_vA).addScaledVector(_vAB, tProj);
      const distThigh = _vP.distanceTo(_vClosest);
      const minThighClear = 0.118; // radio muslo (~0.078) + manga/mano (~0.040)
      if (distThigh < minThighClear) {
        maxPen = Math.max(maxPen, minThighClear - distThigh);
      }

      // Comprobación extra contra el volumen lateral de la cadera en la altura de pelvis
      if (Math.abs(_vP.y - _vHipPos.y) < 0.11) {
        _vRel.subVectors(_vP, _vHipPos);
        const lateral = _vRel.dot(_vHipRight) * side.sgn; // >0 = lado exterior correcto del brazo
        const depth = Math.hypot(_vRel.x - _vHipRight.x * (_vRel.dot(_vHipRight)), _vRel.z - _vHipRight.z * (_vRel.dot(_vHipRight)));
        if (depth < 0.13 && lateral < hipHalfWidth) {
          maxPen = Math.max(maxPen, hipHalfWidth - lateral);
        }
      }
    }

    if (maxPen > 0.002) {
      // Abrir el hombro hacia afuera lo mínimo necesario (en el eje Z del brazo normalizado)
      const pushRad = Math.min(0.45, Math.asin(Math.min(0.85, maxPen / 0.44)));
      side.upArmNorm.rotation.z += side.sgn * pushRad;
      adjusted = true;
    }
  }
  if (adjusted) vrm.humanoid.update();
}
vrm.scene.updateMatrixWorld(true);
let _floorRefFootY = Infinity;
for (const bn of _rawFeet) { bn.getWorldPosition(_footTmp); _floorRefFootY = Math.min(_floorRefFootY, _footTmp.y); }
let _floorRefToeY = Infinity;
for (const bn of _rawToes) { bn.getWorldPosition(_footTmp); _floorRefToeY = Math.min(_floorRefToeY, _footTmp.y); }
const _hasFloorRef = Number.isFinite(_floorRefFootY);
const _AIR_STATES = new Set(['ledge', 'perch', 'grabbed', 'fall', 'helicopter']);
let _floorLiftY = 0;
const _ndcTmp = new THREE.Vector3();

// Cargar configuración guardada antes de inicializar los módulos y el panel
await loadSavedCfg();

// Módulos v2.5 (Blender 3D eyes/blush + CoatTail physics + anime FX)
const states = new States();
const lip = new LipSync(cfg);
const procedural = new Procedural(vrm, scene, cfg, camera);
if (isDesktopMode) {
  // En overlay de escritorio nunca caminar sin recibir avance real desde overlay_desktop.py
  procedural.speedControlled = true;
  procedural.moveSpeedPx = 0;
  procedural.lastMovePing = 0;
}
const face = new Face(vrm);
const jawBone = vrm.humanoid?.getNormalizedBoneNode('jaw') || null;
const gestures = new Gestures();
const effects = new Effects(vrm, scene, cfg);
const physics = new Physics(vrm, cfg);
const bubbleEl = document.getElementById('speech-bubble');
const _headBoneForBubble = vrm.humanoid?.getRawBoneNode('head') || null;
const _bubbleWorld = new THREE.Vector3();
const _bubbleState = {
  chunks: [],
  chunkIdx: 0,
  chunkDurs: [],
  fullText: '',
  shownChars: 0,
  lastRenderedChars: 0,
  charRate: 42,
  nextChunkAt: 0,
  hideAt: 0,
  visible: false,
  fromTts: false,
  lastTtsSubSeq: -1,
  lastTtsSubAt: 0,
  smoothX: null,
  smoothTop: null,
  cachedW: 180,
  cachedH: 40,
  sizeDirty: true,
  lastTx: -9999,
  lastTy: -9999,
};

function _splitSubtitleChunks(clean, maxChars = 132) {
  if (clean.length <= maxChars) return [clean];
  // Primero dividir en oraciones completas (. ! ? …), luego agrupar o cortar por comas/palabras sin truncar nada
  const rawSents = clean.split(/(?<=[.!?…])\s+/).map((s) => s.trim()).filter(Boolean);
  const out = [];
  let buf = '';
  const flushBuf = () => {
    if (buf) {
      out.push(buf);
      buf = '';
    }
  };
  for (const sent of rawSents) {
    if (sent.length <= maxChars) {
      if (!buf) {
        buf = sent;
      } else if ((buf.length + 1 + sent.length) <= maxChars) {
        buf = `${buf} ${sent}`;
      } else {
        flushBuf();
        buf = sent;
      }
      continue;
    }
    flushBuf();
    // Oración larga: partir en cláusulas (, ; :) o por palabras para mostrar 100% del contenido
    const clauses = sent.split(/(?<=[,;:])\s+/).map((c) => c.trim()).filter(Boolean);
    for (const cl of clauses) {
      if (cl.length <= maxChars) {
        if (!buf) buf = cl;
        else if ((buf.length + 1 + cl.length) <= maxChars) buf = `${buf} ${cl}`;
        else {
          flushBuf();
          buf = cl;
        }
      } else {
        flushBuf();
        const words = cl.split(/\s+/);
        for (const wd of words) {
          if (!buf) buf = wd;
          else if ((buf.length + 1 + wd.length) <= maxChars) buf = `${buf} ${wd}`;
          else {
            flushBuf();
            buf = wd;
          }
        }
        flushBuf();
      }
    }
    flushBuf();
  }
  flushBuf();
  return out.length ? out : [clean];
}

function _activateBubbleChunk(idx, now) {
  const txt = _bubbleState.chunks[idx] || '';
  const durSec = _bubbleState.chunkDurs[idx] || 3.2;
  _bubbleState.chunkIdx = idx;
  _bubbleState.fullText = txt;
  _bubbleState.shownChars = Math.min(txt.length, 2);
  _bubbleState.lastRenderedChars = Math.ceil(_bubbleState.shownChars);
  // Revelar suavemente durante ~55% de la duración del chunk para lectura cómoda en tiempo real
  _bubbleState.charRate = Math.max(26, Math.min(72, txt.length / Math.max(0.45, durSec * 0.55)));
  const isLast = idx >= _bubbleState.chunks.length - 1;
  _bubbleState.nextChunkAt = isLast ? 0 : (now + durSec * 1000);
  _bubbleState.hideAt = now + (durSec + (isLast ? 1.4 : 0.6)) * 1000;
  _bubbleState.visible = true;
  _bubbleState.sizeDirty = true;
  if (bubbleEl) {
    bubbleEl.textContent = txt.slice(0, _bubbleState.lastRenderedChars);
    bubbleEl.classList.add('visible');
  }
}

function showSpeechBubble(text, durationSec = 0, opts = {}) {
  const clean = String(text || '').replace(/\[[^\]]*\]/g, ' ').replace(/\s+/g, ' ').trim();
  if (!bubbleEl || !clean) return;
  const now = performance.now();
  const fromTts = !!(opts && opts.fromTts);
  // Si ya están llegando subtítulos sincronizados oración por oración desde el TTS,
  // evitar que el bloque completo de director.texto pise la oración viva actual.
  if (!fromTts && _bubbleState.fromTts && (now - _bubbleState.lastTtsSubAt) < 2800) {
    return;
  }
  const chunks = _splitSubtitleChunks(clean, isDesktopMode ? 128 : 152);
  const totalChars = chunks.reduce((acc, s) => acc + s.length, 0) || 1;
  const totalDur = durationSec > 0
    ? Math.max(2.0, durationSec)
    : Math.max(2.6, Math.min(48.0, totalChars / 14.5 + 0.9 * chunks.length));
  const chunkDurs = chunks.map((s) => Math.max(1.8, totalDur * (s.length / totalChars)));
  _bubbleState.chunks = chunks;
  _bubbleState.chunkDurs = chunkDurs;
  _bubbleState.fromTts = fromTts;
  if (fromTts) _bubbleState.lastTtsSubAt = now;
  _activateBubbleChunk(0, now);
}

function hideSpeechBubble() {
  _bubbleState.visible = false;
  _bubbleState.chunks = [];
  _bubbleState.chunkIdx = 0;
  _bubbleState.nextChunkAt = 0;
  _bubbleState.fromTts = false;
  if (bubbleEl) bubbleEl.classList.remove('visible');
}

function updateSpeechBubble(dt) {
  if (!_bubbleState.visible || !bubbleEl) return;
  const now = performance.now();
  // Avanzar al siguiente bloque de subtítulos sin cortar nada de lo que dice Atenea
  if (_bubbleState.nextChunkAt > 0 && now >= _bubbleState.nextChunkAt) {
    const nextIdx = _bubbleState.chunkIdx + 1;
    if (nextIdx < _bubbleState.chunks.length) {
      _activateBubbleChunk(nextIdx, now);
    }
  }
  // Si sigue hablando por TTS, extender suavemente la visibilidad del globo hasta poco después de callarse
  if (voiceActive && _bubbleState.chunkIdx >= _bubbleState.chunks.length - 1 && now > _bubbleState.hideAt - 700) {
    _bubbleState.hideAt = now + 1350;
  }
  if (now >= _bubbleState.hideAt) {
    hideSpeechBubble();
    return;
  }
  // Leer dimensiones ANTES de cualquier escritura DOM en este frame (evita forced synchronous reflow a 60 FPS)
  if (_bubbleState.sizeDirty) {
    _bubbleState.cachedH = bubbleEl.offsetHeight || 40;
    _bubbleState.cachedW = bubbleEl.offsetWidth || 180;
    _bubbleState.sizeDirty = false;
  }
  if (_bubbleState.shownChars < _bubbleState.fullText.length) {
    _bubbleState.shownChars = Math.min(
      _bubbleState.fullText.length,
      _bubbleState.shownChars + dt * _bubbleState.charRate,
    );
    const nextChars = Math.ceil(_bubbleState.shownChars);
    if (nextChars !== _bubbleState.lastRenderedChars) {
      _bubbleState.lastRenderedChars = nextChars;
      bubbleEl.textContent = _bubbleState.fullText.slice(0, nextChars);
      _bubbleState.sizeDirty = true;
    }
  }
  if (_headBoneForBubble) {
    _headBoneForBubble.getWorldPosition(_bubbleWorld);
    _bubbleWorld.y += isDesktopMode ? 0.27 : 0.30;
    _bubbleWorld.project(camera);
    const w = window.innerWidth || 380;
    const h = window.innerHeight || 540;
    const px = (_bubbleWorld.x * 0.5 + 0.5) * w;
    const py = (-_bubbleWorld.y * 0.5 + 0.5) * h;
    const bh = _bubbleState.cachedH;
    const bw = _bubbleState.cachedW;
    const targetX = Math.max(bw * 0.5 + 9, Math.min(w - bw * 0.5 - 9, px));
    const targetTop = Math.max(8, Math.min(h - bh - 24, py - bh - 12));
    if (_bubbleState.smoothX === null || _bubbleState.smoothTop === null) {
      _bubbleState.smoothX = targetX;
      _bubbleState.smoothTop = targetTop;
    } else {
      const a = 1 - Math.exp(-11 * dt);
      _bubbleState.smoothX += (targetX - _bubbleState.smoothX) * a;
      _bubbleState.smoothTop += (targetTop - _bubbleState.smoothTop) * a;
    }
    const tx = Math.round(_bubbleState.smoothX * 2) / 2;
    const ty = Math.round(_bubbleState.smoothTop * 2) / 2;
    if (tx !== _bubbleState.lastTx || ty !== _bubbleState.lastTy) {
      _bubbleState.lastTx = tx;
      _bubbleState.lastTy = ty;
      bubbleEl.style.transform = `translate3d(${tx}px, ${ty}px, 0) translateX(-50%)`;
    }
  }
}

window.ateneaSayBubble = showSpeechBubble;
window.ateneaHideBubble = hideSpeechBubble;

// Caricia en la cabeza también en Modo Esfera (alterna enamorada <-> ruborizada tímida "déjame en paz" + voz + globo)
if (!isDesktopMode && !isTransparent) {
  const PAT_LOVE_LINES = [
    'Mmm… qué lindo, sigue así.',
    'Jeje, me gusta cuando haces eso.',
    'Ay… qué suave.',
  ];
  const PAT_SHY_LINES = [
    'Oye… ya déjame en paz, me vas a despeinar.',
    '¡B-basta ya! Déjame tranquila…',
    '¡Oye! No me toques tanto, déjame en paz…',
    'Mmm… ya estuvo bueno, ¿no? Déjame en paz.',
  ];
  let patLastX = null;
  let patAccum = 0;
  let patAlt = 0;
  let patCooldownUntil = 0;
  const _patHeadProj = new THREE.Vector3();

  canvas.addEventListener('pointermove', (e) => {
    if (window._ateneaDragging || e.buttons !== 0 || !_headBoneForBubble) {
      patLastX = null;
      return;
    }
    const now = performance.now();
    _headBoneForBubble.getWorldPosition(_patHeadProj);
    _patHeadProj.y += 0.08;
    _patHeadProj.project(camera);
    const w = window.innerWidth || 600;
    const h = window.innerHeight || 600;
    const hx = (_patHeadProj.x * 0.5 + 0.5) * w;
    const hy = (-_patHeadProj.y * 0.5 + 0.5) * h;
    const nearHead = Math.abs(e.clientX - hx) <= 95 && Math.abs(e.clientY - hy) <= 95;
    if (!nearHead) {
      patLastX = null;
      patAccum = Math.max(0, patAccum - 8);
      return;
    }
    if (patLastX !== null) {
      const dx = Math.abs(e.clientX - patLastX);
      if (dx >= 2 && dx <= 65) {
        patAccum += dx;
        if (patAccum >= 110 && now >= patCooldownUntil) {
          patAccum = 0;
          patCooldownUntil = now + 3800;
          const shyTurn = (patAlt % 2) === 1;
          patAlt += 1;
          const texto = shyTurn
            ? PAT_SHY_LINES[Math.floor(Math.random() * PAT_SHY_LINES.length)]
            : PAT_LOVE_LINES[Math.floor(Math.random() * PAT_LOVE_LINES.length)];
          if (shyTurn) {
            face.setEmotion('shy_pout', 0.95, { ttl: 3.4 });
            gestures.play('negar');
          } else {
            face.setEmotion('love', 0.90, { ttl: 3.0 });
          }
          showSpeechBubble(texto, 3.4);
          fetch('/overlay/avatar/reaccion', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              texto,
              emocion: shyTurn ? 'shy_pout' : 'alegre',
              hablar: true,
              solo_overlay: true,
            }),
          }).catch(() => {});
        }
      }
    }
    patLastX = e.clientX;
  });
}

const director = new Director({
  face, states, procedural, gestures, effects, physics, cfg,
  onSpeakText: (txt, dur) => showSpeechBubble(txt, dur),
});
face.onEmotionMeta = ({ fx, motion }) => {
  effects.setEmotionEffect(fx);
  procedural.setEmotionMotion(motion);
};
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
  effect: (n, d = 3.5) => {
    if (n === 'viento') physics.triggerWind(1.15, d);
    else if (n === 'salto') { procedural.triggerHop(0.075); return; }
    else if (n === 'temblor') { procedural.setEmotionMotion('tremble'); return; }
    effects.trigger(n, d);
  },
  wind: (strength = 1.15, dur = 3.6) => { physics.triggerWind(strength, dur); effects.trigger('viento', dur); },
  blush: (amount = 0.8) => face.setBlush(amount),
  physicsPreset: (name) => physics.applyPreset(name),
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

// --- API extendida para overlay desktop estilo Kyndred ---
window.ateneaScene = vrm.scene;

// Spring bones toggle (cabello, cola, faldas)
window.ateneaSpringBones = (enabled) => {
  if (vrm && vrm.springBoneManager) {
    vrm.springBoneManager.enabled = !!enabled;
  } else if (vrm && vrm.scene) {
    vrm.scene.traverse((obj) => {
      if (obj.isVRMSpringBone || (obj.userData && obj.userData.isSpringBone)) {
        obj.enabled = !!enabled;
      }
    });
  }
};

// Camera framing
window.ateneaCamera = (opts = {}) => {
  if (Number.isFinite(opts.dist)) camState.dist = opts.dist;
  if (Number.isFinite(opts.pitch)) camState.pitch = opts.pitch;
  if (Number.isFinite(opts.yaw)) camState.yaw = opts.yaw;
  if (Number.isFinite(opts.targetX)) camState.targetX = opts.targetX;
  if (Number.isFinite(opts.targetY)) camState.targetY = opts.targetY;
  if (Number.isFinite(opts.targetZ)) camState.targetZ = opts.targetZ;
  updateCamera();
};

// Smooth facing rotation for walking (perfil real ~83° al caminar horizontalmente sobre la barra de tareas)
let overlayYaw = 0;
let overlayYawPrev = 0;
let overlayYawVel = 0;
let overlayYawTarget = 0;
let lastWalkDir = 1;
let desktopLocomotionState = 'idle';
let voiceActive = false;
let voiceReleaseUntil = 0;
let currentWalkSpeedPx = 0;
let currentWalkWidgetH = 440;
let _lastWalkClip = 'caminando1';
let _deferredClipAfterRise = null;
let _idleWalkClipTimer = 0;

// Velocidad real (m/s) medida en los BVH originales de Bandai Namco para sincronizar zancadas 1:1 sin patinaje
const WALK_CLIP_MPS = {
  caminando1: 0.916,
  caminando2: 1.424,
  caminando_normal: 1.281,
  caminando_activa: 1.478,
};
const WALK_CLIP_IDS = new Set(Object.keys(WALK_CLIP_MPS));

function isWalkClipActive() {
  return !!(animator && animator.activeBaseId && WALK_CLIP_IDS.has(animator.activeBaseId));
}

function stopWalkClipIfPlaying(fade = 0.22) {
  if (isWalkClipActive()) {
    animator.stopBaseClip(fade);
  }
  currentWalkSpeedPx = 0;
  if (procedural && procedural.setMoveSpeed) {
    procedural.setMoveSpeed(0, currentWalkWidgetH);
  }
}

const inertializer = new PoseInertializer(vrm);
const transitions = new PostureTransitionController();
window.ateneaInertializer = inertializer;
window.ateneaTransitions = transitions;
window.__ateneaTransitioning = false;
window.ateneaIsTransitioning = () => transitions.isTransitioning;

// Elegir el clip mocap real (Bandai Namco) adecuado según estado de ánimo y velocidad
function pickWalkMocapClip(state) {
  if (state === 'trot') return 'caminando_activa';
  const emo = face?.current || 'neutral';
  if (['happy', 'excited', 'laugh', 'love', 'nikkori', 'kiki'].includes(emo)) return 'caminando2';
  // Alternar equilibradamente entre caminata femenina erguida y caminata natural relajada
  const pick = Math.random() < 0.52 ? 'caminando1' : 'caminando_normal';
  _lastWalkClip = pick;
  return pick;
}

window.ateneaFacing = (dir) => {
  const d = Number(dir) || 0;
  if (Math.abs(d) > 0.1) lastWalkDir = d > 0 ? 1 : -1;
  // Mientras habla/piensa/escucha, mantener la vista al frente hacia el usuario en vez de voltear de perfil
  if (voiceActive && Math.abs(d) > 0.1) {
    overlayYawTarget = 0;
    return;
  }
  overlayYawTarget = Math.max(-1.46, Math.min(1.46, d * 1.44));
};

window.ateneaIsVoiceActive = () => voiceActive;

// Velocidad de arrastre para balanceo de péndulo al agarrar a Atenea
window.ateneaGrabVelocity = (vx = 0) => {
  if (procedural && procedural.setGrabVelocity) {
    procedural.setGrabVelocity(vx);
  }
};

// Inercia física real de la ventana del escritorio (vel/accel normalizados -> torso lean + SpringBone cabello/falda)
window.ateneaExternalMotion = (velX = 0, velY = 0, accelX = 0, accelY = 0) => {
  const payload = {
    velX: Number(velX) || 0,
    velY: Number(velY) || 0,
    accelX: Number(accelX) || 0,
    accelY: Number(accelY) || 0,
    yawVel: (overlayYaw - overlayYawPrev) * 30,
  };
  inertializer.setExternalMotion(payload);
  physics.setExternalInertia(payload);
};

// Velocidad real de desplazamiento en píxeles/s para sincronizar zancadas mocap y procedural sin patinar
// dirSign (-1 izq, 0 detenido, +1 der) bloquea el giro del avatar exactamente a la dirección real de la ventana (0 moonwalk)
window.ateneaMoveSpeed = (pxPerSec = 0, widgetHeightPx = 460, dirSign = 0) => {
  currentWalkSpeedPx = Math.max(0, Number(pxPerSec) || 0);
  if (Number.isFinite(widgetHeightPx) && widgetHeightPx > 100) {
    currentWalkWidgetH = widgetHeightPx;
  }
  const d = Number(dirSign) || 0;
  if (currentWalkSpeedPx > 4.0 && Math.abs(d) > 0.1 && !voiceActive) {
    lastWalkDir = d > 0 ? 1 : -1;
    overlayYawTarget = lastWalkDir * 1.44;
  }
  if (procedural && procedural.setMoveSpeed) {
    procedural.setMoveSpeed(voiceActive ? 0 : currentWalkSpeedPx, currentWalkWidgetH);
  }
};

// Alias seguros por si cualquier consumidor antiguo manda nombres cortos ('grab', 'sit', 'lie')
const STATE_ALIASES = {
  grab: 'grabbed',
  sit: 'sit_taskbar',
  lie: 'lie_down',
};

function applyStateDirect(state, blendDuration = 0.3) {
  if (state === 'walk' || state === 'trot') {
    states.set(state);
    if (animator) {
      const clipId = pickWalkMocapClip(state);
      if (animator.activeBaseId !== clipId) {
        animator.play(clipId, { force: true, fade: Math.max(0.24, blendDuration) }).catch(() => {});
      }
    }
    inertializer.triggerTransition(Math.max(0.16, blendDuration * 0.7));
    return;
  }
  if (animator && ['idle', 'idle_sway', 'grabbed', 'helicopter', 'fall', 'landing', 'perch', 'ledge', 'sit_taskbar', 'sit_crossed', 'sit_knees', 'sit_chill', 'lie_down', 'pat', 'boop', 'doze'].includes(state)) {
    animator.stopBaseClip(Math.min(0.36, Math.max(0.16, blendDuration)));
  }
  if (states && states.set) {
    states.set(state);
  }
  inertializer.triggerTransition(Math.max(0.14, blendDuration * 0.75));
}

transitions.onCompleted = (doneState, doneFam) => {
  window.__ateneaTransitioning = false;
  // Sincronizar lieProg para que al terminar una transición hacia/desde lie_down no haya tirones
  if (doneFam === 'lie') {
    procedural.lieProg = 1.0;
  } else {
    procedural.lieProg = 0.0;
  }
  applyStateDirect(doneState, 0.24);
  if (doneFam === 'stand' && _deferredClipAfterRise && animator) {
    const pending = _deferredClipAfterRise;
    _deferredClipAfterRise = null;
    animator.play(pending.id, { force: true, fade: pending.fade }).catch(() => {});
  }
};

// State con grafo biomecánico de transiciones + inercialización (nunca teletransporta entre posturas incompatibles)
window.ateneaSetState = (rawState, blendDuration = 0.3) => {
  const state = STATE_ALIASES[rawState] || rawState;
  desktopLocomotionState = state;
  // Si Atenea está hablando/escuchando/pensando, priorizar la voz salvo en interacciones físicas directas
  if (voiceActive && !['grabbed', 'helicopter', 'fall', 'pat', 'boop'].includes(state)) {
    // Aunque la voz tenga prioridad, si el motor de escritorio ya dejó de caminar, cortar el clip de caminata de inmediato
    if (state !== 'walk' && state !== 'trot') {
      stopWalkClipIfPlaying(0.22);
    }
    return;
  }

  // Interacciones aéreas (agarrar / caer / helicóptero) cancelan de inmediato cualquier transición de suelo
  const destFam = stateToPostureFamily(state);
  if (destFam === 'air') {
    transitions.cancel();
    window.__ateneaTransitioning = false;
    procedural.lieProg = 0;
    applyStateDirect(state, Math.min(0.16, blendDuration));
    return;
  }

  // Si estamos pasando entre dos familias físicas incompatibles (ej. acostada -> sentada, sentada -> caminar, acostada -> caminar),
  // ejecutar la secuencia biomecánica completa (apoyar manos, empujar peso, descruzar, levantarse) antes de activar el destino!
  const startedTransition = transitions.requestTransition(states.name, state);
  if (startedTransition) {
    window.__ateneaTransitioning = true;
    if (animator) animator.stopBaseClip(0.22);
    // Pre-posicionar el estado destino en `states` solo si NO es walk/trot (caminar empieza cuando ya está de pie)
    if (state !== 'walk' && state !== 'trot') {
      states.set(state);
    } else {
      states.set('idle');
    }
    inertializer.triggerTransition(0.24);
    return;
  }

  applyStateDirect(state, blendDuration);
};

// One-shot gestures (incluye mapeo de reacciones estilo Kyndred a gestos/emociones reales)
const KYNDRED_GESTURE_MAP = {
  perch:        { gesture: 'curiosa',    emotion: ['curious', 0.7] },
  weight_shift: { gesture: 'curiosa',    emotion: ['smile_soft', 0.4] },
  landing:      { gesture: 'asentir',    emotion: ['relieved', 0.7] },
  doze:         { gesture: 'suspiro',    emotion: ['sleepy', 0.9] },
  wake:         { gesture: 'saludo',     emotion: ['surprised', 0.6] },
  ledge_fall:   { gesture: null,         emotion: ['surprised', 0.9] },
  grab_protest: { gesture: 'negar',      emotion: ['concerned', 0.85] },
  helicopter:   { gesture: null,         emotion: ['excited', 1.0] },
  drop_again:   { gesture: null,         emotion: ['shy', 0.65] },
  heli_landed:  { gesture: 'reir',       emotion: ['laugh', 0.9] },
  boop:         { gesture: 'risita',     emotion: ['blush', 0.85] },
  pat:          { gesture: null,         emotion: ['love', 0.85] },
  pat_love:     { gesture: null,         emotion: ['love', 0.90] },
  pat_shy:      { gesture: 'negar',      emotion: ['shy_pout', 0.95] },
  stretch:      { gesture: 'suspiro',    emotion: ['relaxed', 0.75] },
};
window.ateneaGesture = (name) => {
  if (name === 'stretch' && animator) {
    const pick = Math.random() < 0.5 ? 'estirarse' : 'estirarse2';
    animator.play(pick, { force: true }).catch(() => {});
    return;
  }
  const mapped = KYNDRED_GESTURE_MAP[name];
  if (mapped) {
    if (mapped.emotion && face) face.setEmotion(mapped.emotion[0], mapped.emotion[1], { ttl: 2.5 });
    if (mapped.gesture && gestures && gestures.play) gestures.play(mapped.gesture);
    return;
  }
  if (gestures && gestures.play) {
    gestures.play(name);
  }
};

// Look at target (world coordinates)
window.ateneaLookAt = (x, y, z, duration = 1.0) => {
  if (procedural && procedural.lookAt) {
    procedural.lookAt(new THREE.Vector3(x, y, z), duration);
  }
};

// Gaze mode control (camera, wander, away, camera_drift)
window.ateneaGazeMode = (mode, duration = 2.0) => {
  if (procedural && procedural.forceGaze) {
    procedural.forceGaze(mode, duration);
  }
};

// Look at screen position (normalized -1 to 1)
window.ateneaLookAtScreen = (normX, normY, duration = 1.0) => {
  if (procedural) {
    // Compensar el giro actual del cuerpo (p. ej. acostada en 3/4) para voltear la cara hacia la dirección real en pantalla
    const relYaw = Math.max(-0.85, Math.min(0.85, Number(normX || 0) * 0.72 - overlayYaw * 0.55));
    const relPitch = Math.max(-0.45, Math.min(0.45, -Number(normY || 0) * 0.45));
    if (procedural.setAttentionTarget) {
      procedural.setAttentionTarget(relYaw, relPitch, duration, 0.84);
    } else {
      procedural.forceGaze('camera', duration);
      procedural.goal = { x: relYaw, y: relPitch };
      procedural.tGaze = duration;
      procedural.override = { mode: 'camera', t: duration };
    }
  }
};

// Facial expressions with weight and fade/ttl (acepta número o { ttl })
window.ateneaExpression = (name, weight = 1.0, fadeOrOpts = null) => {
  if (face && face.setEmotion) {
    const opts = (fadeOrOpts && typeof fadeOrOpts === 'object') ? fadeOrOpts : {};
    face.setEmotion(name, weight, opts);
  }
};

// Fall physics & drop-height impact scaling (más alto = flexión y amortiguación mucho más marcada)
window.ateneaFallPhysics = (liftPx, gravity = 9.8) => {
  if (procedural && procedural.startFall) {
    procedural.startFall(liftPx, gravity);
  }
};
window.ateneaFallSpeed = (normSpeed = 0) => {
  if (procedural && procedural.setFallSpeed) {
    procedural.setFallSpeed(normSpeed);
  }
};
window.ateneaLandImpact = (intensity = 0.4) => {
  if (procedural && procedural.triggerLandImpact) {
    procedural.triggerLandImpact(intensity);
  }
};

if (status) {
  status.textContent = face.missing.length
    ? `⚠ Faltan expresiones: ${face.missing.join(', ')}`
    : 'Atenea · Lista';
}

// Activar spring bones por defecto (cabello, cola, faldas)
if (vrm && vrm.springBoneManager) {
  vrm.springBoneManager.enabled = true;
  console.log('[atenea] Spring bones activados');
} else if (vrm && vrm.scene) {
  vrm.scene.traverse((obj) => {
    if (obj.isVRMSpringBone || (obj.userData && obj.userData.isSpringBone)) {
      obj.enabled = true;
    }
  });
  console.log('[atenea] Spring bones activados (fallback)');
}

initDebug({ atenea, cfg, defaults: DEFAULT_CFG, saveCfg, lip, states, effects, physics, face });
const panelEl = document.getElementById('panel');
if (panelEl) panelEl.hidden = params.get('debug') !== '1';

// Armario modular 3D (botón visible en Modo Esfera; en Overlay de escritorio sincroniza la ropa equipada sin mostrar UI)
const wardrobe = new WardrobeManager({
  scene,
  vrm,
  loader,
  showUi: !isDesktopMode && !isTransparent,
});
window.ateneaWardrobe = wardrobe;
wardrobe.init();

// Motor de animaciones híbrido en 3 capas (.vrma + expresiones sincronizadas + inercialización + fallback procedural)
const animator = new AvatarAnimator({
  vrm,
  states,
  gestures,
  face,
  onRequestState: (st, fade) => window.ateneaSetState(st, fade),
});
animator.onDeferClipAfterRise = (id, fade) => {
  _deferredClipAfterRise = { id, fade };
};
animator.onTransition = (fadeSec) => inertializer.triggerTransition(fadeSec);
director.animator = animator;
director.onRequestState = (st, fade) => window.ateneaSetState(st, fade);
director.isDesktopMode = isDesktopMode;
window.ateneaAnimator = animator;
window.ateneaPlayAnim = (name, opts = {}) => animator.play(name, { force: true, ...(opts || {}) });
window.ateneaStopAnim = (fade = 0.4) => animator.stopBaseClip(fade);
await animator.init();
// Precargar clips de caminata en segundo plano tras arrancar para evitar tirones al iniciar el primer paso
setTimeout(() => {
  for (const cid of ['caminando1', 'caminando_normal', 'caminando2']) {
    const meta = animator.manifest?.clips?.[cid];
    if (meta?.file) animator.loadVrmaClip(meta.file, { upperBodyOnly: false }).catch(() => {});
  }
}, 2400);
// En Modo Esfera, saludar alegre al iniciar con la animación "Saluda al iniciar"
if (!isDesktopMode && !isTransparent && params.get('noPoll') !== '1') {
  setTimeout(() => {
    if (!voiceActive && states.name === 'idle') {
      animator.play('saluda_iniciar', { force: true }).catch(() => {});
    }
  }, 900);
}

// Polling autónomo hacia el servidor local de Atenea
// - ?noPoll=1 desactiva polling totalmente
// - ?desktop=1 (overlay de escritorio) mantiene lip-sync, emociones y gestos sincronizados con la voz,
//   y cede el estado de locomoción al overlay cuando no está hablando/pensando/escuchando.
const noPoll = params.get('noPoll') === '1';
let lastServerState = null;
let pollInFlight = false;
const PRESERVE_POSTURE_ON_VOICE = new Set([
  'grabbed', 'helicopter', 'fall', 'landing', 'perch', 'ledge',
  'sit_taskbar', 'sit_crossed', 'sit_knees', 'sit_chill', 'lie_down',
]);
async function pollAtenea() {
  if (pollInFlight) return;
  pollInFlight = true;
  try {
    const r = await fetch('/overlay/avatar/estado', { cache: 'no-store' });
    if (!r.ok) return;
    const d = await r.json();
    const hablando = !!d.hablando;
    const pensando = !!d.pensando;
    const escuchando = !!d.escuchando;
    const rawVoice = hablando || pensando || escuchando;
    const nowMs = performance.now();
    if (rawVoice) {
      voiceReleaseUntil = nowMs + 340;
    }
    const prevVoiceActive = voiceActive;
    voiceActive = rawVoice || (nowMs < voiceReleaseUntil);

    if (!lip.speaking) {
      lip.setServerInput({
        mouth: Number(d.boca || 0),
        vocal: String(d.vocal || 'sil'),
        speaking: hablando,
        demo: lip.server.demo,
      });

      if (voiceActive) {
        // Al empezar a responder/pensar/escuchar: detener cualquier caminata activa y girar suavemente al usuario
        if (states.name === 'walk' || states.name === 'trot' || isWalkClipActive()) {
          stopWalkClipIfPlaying(0.22);
          overlayYawTarget = 0;
          if (desktopLocomotionState === 'walk' || desktopLocomotionState === 'trot') {
            desktopLocomotionState = 'idle';
          }
        }
        const voiceState = hablando ? 'speaking' : pensando ? 'thinking' : escuchando ? 'listening' : (lastServerState || 'speaking');
        if (voiceState !== lastServerState) {
          lastServerState = voiceState;
          if (!transitions.isTransitioning && !PRESERVE_POSTURE_ON_VOICE.has(states.name)) {
            states.set(voiceState);
          }
        }
      } else if (prevVoiceActive || lastServerState === 'speaking' || lastServerState === 'thinking' || lastServerState === 'listening') {
        // Al terminar de responder: restaurar limpiamente el estado de escritorio (sin dejar walk trabado ni quedarse en speaking)
        let restore = isDesktopMode ? desktopLocomotionState : 'idle';
        if ((restore === 'walk' || restore === 'trot') && currentWalkSpeedPx <= 4.0) {
          restore = 'idle';
          desktopLocomotionState = 'idle';
        }
        lastServerState = restore;
        if (!transitions.isTransitioning) {
          if (restore === 'walk' || restore === 'trot') {
            applyStateDirect(restore, 0.26);
          } else {
            stopWalkClipIfPlaying(0.24);
            states.set(restore);
          }
        }
      }
    }
    // Subtítulo vivo sincronizado oración por oración con lo que Atenea está diciendo por TTS
    if (d.subtitulo && typeof d.subtitulo === 'object') {
      const sSeq = Number(d.subtitulo.seq || 0);
      if (_bubbleState.lastTtsSubSeq < 0) {
        // Al conectar por primera vez, solo mostrar si está hablando activamente ahora mismo
        _bubbleState.lastTtsSubSeq = sSeq;
        if (!hablando && !d.subtitulo.activo && d.director && Number(d.director.seq || 0) > 0) {
          director.lastSeq = Number(d.director.seq);
        }
        if (d.subtitulo.activo && d.subtitulo.texto) {
          showSpeechBubble(d.subtitulo.texto, Number(d.subtitulo.duracion || 0), { fromTts: true });
        }
      } else if (sSeq !== _bubbleState.lastTtsSubSeq) {
        _bubbleState.lastTtsSubSeq = sSeq;
        const sTxt = String(d.subtitulo.texto || '').trim();
        if (sTxt) {
          showSpeechBubble(sTxt, Number(d.subtitulo.duracion || 0), { fromTts: true });
        } else {
          hideSpeechBubble();
        }
      }
    }
    director.applyServerDirective(d.director, d.emocion || 'neutral');
    if (d.director?.animacion && animator) animator.syncFromServer(d.director.animacion);
    if (d.wardrobe && wardrobe) wardrobe.syncFromServer(d.wardrobe);
  } catch (_) {
  } finally {
    pollInFlight = false;
  }
}
if (!noPoll) {
  const pollMs = Math.max(40, Math.min(500, Number(params.get('poll')) || 50));
  setInterval(pollAtenea, pollMs);
} else {
  console.log('[atenea] Polling desactivado (noPoll=1)');
}

// Bucle principal v3.0 (Mocap real + Grafo Biomecánico + Inercialización Dead Blending + Floor-Clamp pre-SpringBones).
const clock = new THREE.Clock();
let t = 0;
let accum = 0;
const fpsCap = Math.max(0, Math.min(120, Number(params.get('fps')) || 0));
const frameInterval = fpsCap > 0 ? 1 / fpsCap : 0;

function applySolidFloorBeforePhysics(dt, lieProg) {
  if (!_hasFloorRef || (!isDesktopMode && camState.dist < 2.2)) return;
  if (_AIR_STATES.has(states.name)) {
    _floorLiftY += (0 - _floorLiftY) * Math.min(1, dt * 10);
    vrm.scene.position.y = _floorLiftY;
    return;
  }
  vrm.scene.position.y = 0;
  vrm.scene.updateMatrixWorld(true);
  camera.updateMatrixWorld();
  const halfTan = Math.tan(THREE.MathUtils.degToRad(camera.fov * 0.5));
  const floorNdc = isDesktopMode ? -0.962 : -0.96;
  const worldFloorY = 0.0;
  let liftNeeded = 0;
  let lowestOuterNdc = Infinity;
  let lowestOuterDepth = camera.position.z;

  const enforceSolidFloor = (bn, meshRadiusM, refWorldY = worldFloorY) => {
    bn.getWorldPosition(_footTmp);
    _footTmp.y -= meshRadiusM;
    if (_footTmp.y < refWorldY) {
      liftNeeded = Math.max(liftNeeded, refWorldY - _footTmp.y);
    }
    _ndcTmp.copy(_footTmp).project(camera);
    if (_ndcTmp.y < lowestOuterNdc) {
      lowestOuterNdc = _ndcTmp.y;
      lowestOuterDepth = Math.max(0.5, camera.position.z - _footTmp.z);
    }
    if (_ndcTmp.y < floorNdc) {
      const depth = Math.max(0.5, camera.position.z - _footTmp.z);
      liftNeeded = Math.max(liftNeeded, (floorNdc - _ndcTmp.y) * (depth * halfTan));
    }
  };

  for (const bn of _rawFeet) enforceSolidFloor(bn, 0.076, Math.max(worldFloorY, _floorRefFootY - 0.076));
  if (Number.isFinite(_floorRefToeY)) {
    for (const bn of _rawToes) enforceSolidFloor(bn, 0.042, Math.max(worldFloorY, _floorRefToeY - 0.042));
  }
  for (const bn of _rawHands) enforceSolidFloor(bn, 0.046);
  for (const bn of _rawFingers) enforceSolidFloor(bn, 0.022);
  for (const bn of _rawElbows) enforceSolidFloor(bn, 0.068);
  const lowBodyActive = lieProg > 0.01 || transitions.isTransitioning || states.name === 'sit_chill' || states.name === 'sit_knees';
  if (lowBodyActive) {
    for (const bn of _rawKnees) enforceSolidFloor(bn, 0.056);
    for (const bn of _rawTorso) enforceSolidFloor(bn, (states.name === 'sit_chill' || states.name === 'sit_knees') ? 0.095 : 0.078);
  }

  let targetLift = liftNeeded;
  if ((lieProg > 0.04 || transitions.isTransitioning || states.name === 'sit_chill' || states.name === 'sit_knees') && Number.isFinite(lowestOuterNdc)) {
    const flushDelta = (floorNdc - lowestOuterNdc) * (lowestOuterDepth * halfTan);
    const wFlush = (states.name === 'sit_chill' || states.name === 'sit_knees' || transitions.isTransitioning)
      ? 0.92
      : Math.min(1, (lieProg - 0.04) / 0.16);
    targetLift = liftNeeded * (1 - wFlush) + flushDelta * wFlush;
    if (targetLift < liftNeeded) targetLift = liftNeeded;
  }

  const liftDiff = targetLift - _floorLiftY;
  const lieSettled = states.name === 'lie_down' && lieProg > 0.80 && !transitions.isTransitioning;
  const isCalmState = !transitions.isTransitioning && (lieSettled || states.name === 'idle' || states.name === 'idle_sway' || states.name === 'sit_taskbar' || states.name === 'sit_crossed' || states.name === 'sit_knees' || states.name === 'sit_chill' || states.name === 'doze');
  const deadband = lieSettled ? 0.009 : 0.0022;
  if (!isCalmState || Math.abs(liftDiff) > deadband) {
    const floorRate = lieSettled ? 4.2 : (targetLift >= _floorLiftY ? 16 : 11);
    _floorLiftY += liftDiff * Math.min(1, dt * floorRate);
  }
  vrm.scene.position.y = _floorLiftY;
  vrm.scene.updateMatrixWorld(true);
}

renderer.setAnimationLoop(() => {
  accum += clock.getDelta();
  if (frameInterval > 0 && accum < frameInterval) return;
  const dt = Math.min(accum, 1 / 30); // evita saltos en spring bones
  accum = 0;
  t += dt;
  lip.update(dt);
  face.setLipsync(lip.weights, lip.open);
  director.update(dt);
  const gpNow = gestures.update(dt);

  // 1. Restaurar pose limpia previa al filtro inercial y a la capa aditiva
  inertializer.restoreRaw();
  procedural.restoreAdditiveBase();

  // Seguro estricto anti-moonwalk / anti-caminar-en-el-sitio:
  // Si hay un clip de caminata activo pero ya no estamos caminando (voz activa, estado distinto o velocidad 0), cortarlo de inmediato
  if (isWalkClipActive()) {
    if (voiceActive || (states.name !== 'walk' && states.name !== 'trot')) {
      _idleWalkClipTimer = 0;
      animator.stopBaseClip(0.22);
    } else if (isDesktopMode && currentWalkSpeedPx <= 2.5 && !transitions.isTransitioning) {
      _idleWalkClipTimer += dt;
      if (_idleWalkClipTimer > 0.35) {
        _idleWalkClipTimer = 0;
        animator.stopBaseClip(0.24);
        desktopLocomotionState = 'idle';
        states.set('idle');
        overlayYawTarget = 0;
      }
    } else {
      _idleWalkClipTimer = 0;
    }
  } else {
    _idleWalkClipTimer = 0;
  }

  // Sincronizar velocidad del clip mocap de caminata 1:1 con la velocidad real en píxeles/s (geometría exacta de cámara!)
  if ((states.name === 'walk' || states.name === 'trot') && animator.hasActiveBaseClip && !transitions.isTransitioning) {
    const halfTan = Math.tan(THREE.MathUtils.degToRad(camera.fov * 0.5));
    const visHeightM = Math.max(0.5, 2 * camState.dist * halfTan);
    const pxPerMeter = currentWalkWidgetH / visHeightM;
    const clipMps = WALK_CLIP_MPS[animator.activeBaseId] ?? 1.05;
    const refPxPerSec = Math.max(120, clipMps * pxPerMeter);
    const scale = currentWalkSpeedPx > 3 ? (currentWalkSpeedPx / refPxPerSec) : 0.12;
    animator.setActiveTimeScale(scale);
  }

  // 2. Evaluar capa base (.vrma mocap) + capa procedural / aditiva
  const vrmaBlend = animator.baseBlend;
  if (vrmaBlend >= 0.98) {
    animator.update(dt);
    procedural.applyAdditiveLayer(dt, t, states.cfg, lip.open, gpNow, face.headBias, 1.0);
  } else if (vrmaBlend > 0.02) {
    procedural.update(dt, t, states.cfg, lip.open, gpNow, face.headBias);
    procedural.snapshotPose();
    animator.update(dt);
    procedural.slerpFromSnapshot(vrmaBlend);
    procedural.applyAdditiveLayer(dt, t, states.cfg, lip.open, gpNow, face.headBias, vrmaBlend);
  } else {
    procedural.update(dt, t, states.cfg, lip.open, gpNow, face.headBias);
    animator.update(dt);
  }

  // 3. Evaluar Grafo Biomecánico de Transiciones de Postura (sincronizando lieProg para 0 peleas de poses)
  procedural.transitionActive = transitions.isTransitioning;
  const trNow = transitions.update(dt);
  if (trNow) {
    if (trNow.toFamily === 'lie') procedural.lieProg = trNow.progress;
    else if (trNow.fromFamily === 'lie') procedural.lieProg = 1 - trNow.progress;
    procedural.applyTransitionPose(trNow, t);
  }

  // 4. Orientación suave del cuerpo (yaw) con velocidad angular para inercia de torso y cabello
  const lieProg = procedural.lieProg ?? 0;
  let effectiveYawTarget = overlayYawTarget;
  if (trNow && trNow.pose) {
    effectiveYawTarget = trNow.pose.yaw ?? 0;
  } else if (_AIR_STATES.has(states.name)) {
    effectiveYawTarget = 0;
  } else if (states.name === 'walk' || states.name === 'trot') {
    effectiveYawTarget = lastWalkDir * 1.44;
  } else if (lieProg > 0.02) {
    const yawU = Math.max(0, Math.min(1, lieProg / 0.34));
    effectiveYawTarget = 0.88 * yawU * yawU * (3 - 2 * yawU);
  } else if (states.name === 'sit_knees') {
    effectiveYawTarget = -0.64;
  } else if (
    states.name === 'idle' || states.name === 'idle_sway'
    || states.name === 'speaking' || states.name === 'thinking' || states.name === 'listening'
    || states.name === 'sit_taskbar' || states.name === 'sit_crossed' || states.name === 'sit_chill'
  ) {
    effectiveYawTarget = 0;
  }
  overlayYawPrev = overlayYaw;
  // Resorte críticamente amortiguado con velocidad angular acotada (giro humano suave ~0.55-0.65s, nunca latigazo brusco)
  const yawHalfLife = (states.name === 'walk' || states.name === 'trot') ? 0.24 : 0.28;
  const yawGamma = (0.69314718056 * 2.0) / yawHalfLife;
  const yawJ0 = overlayYaw - effectiveYawTarget;
  const yawJ1 = overlayYawVel + yawJ0 * yawGamma;
  const yawExp = Math.exp(-yawGamma * dt);
  const nextYaw = yawExp * (yawJ0 + yawJ1 * dt) + effectiveYawTarget;
  const maxStep = 2.9 * dt; // máx ~166°/s
  const stepDelta = Math.max(-maxStep, Math.min(maxStep, nextYaw - overlayYaw));
  overlayYaw += stepDelta;
  overlayYawVel = Math.max(-2.9, Math.min(2.9, yawExp * (overlayYawVel - yawJ1 * yawGamma * dt)));
  vrm.scene.rotation.y = overlayYaw;

  // 5. Inercialización (Dead Blending en cuaterniones) + Overlapping Action + Clavículas + Dynamic Body Lean
  inertializer.apply(dt, {
    isVrmaActive: vrmaBlend > 0.25,
    stateName: states.name,
    overlayYaw,
  });

  // Cuando se queda acostada y recarga su cabeza en los brazos (lieNap), cerrar ojos suavemente y activar Z z z
  const lieNapNow = !transitions.isTransitioning && (procedural.lieNap ?? 0) > 0.45 && !voiceActive;
  if (lieNapNow) {
    if (!window._ateneaLieNapActive || face.current !== 'sleepy' || effects.continuous !== 'zzz') {
      window._ateneaLieNapActive = true;
      face.setEmotion('sleepy', 1.0);
      effects.setEmotionEffect('zzz');
    }
  } else if (window._ateneaLieNapActive) {
    window._ateneaLieNapActive = false;
    if (face.current === 'sleepy') face.setEmotion(states.cfg?.emotion || 'relaxed', 1.0);
    if (effects.continuous === 'zzz') effects.setEmotionEffect(null);
  }
  face.update(dt, states.cfg);
  if (jawBone) jawBone.rotation.x = lip.jaw * cfg.jawMax;

  // 6. Aplicar huesos -> resolver contacto brazos/piernas -> aplicar PISO SÓLIDO ANTES de SpringBones (0 lag de 1 frame!)
  vrm.humanoid?.update();
  resolveSittingHandThighCollision();
  resolveStandingArmHipCollision();
  applySolidFloorBeforePhysics(dt, lieProg);

  // 7. Física SpringBone viva (gravedad real + inercia de ventana + micro-brisa) y update VRM final
  physics.update(dt, lieProg);
  vrm.update(dt);
  face.applyPostUpdate();

  // 8. Auto-enfoque cinemático suave en Modo Inmersivo: sigue a Atenea cuando se acuesta, se sienta o se levanta
  if (isImmersiveMode && !window._ateneaDragging) {
    const curFam = stateToPostureFamily(states.name);
    if (curFam !== lastAutoCamPosture) {
      lastAutoCamPosture = curFam;
      // Al cambiar de postura (p. ej. acostarse o levantarse), reactivar seguimiento automático para nunca perderla de vista
      userManualCam = false;
    }
    if (!userManualCam) {
      const rawHead = vrm.humanoid?.getRawBoneNode('head');
      const rawChest = vrm.humanoid?.getRawBoneNode('chest') || vrm.humanoid?.getRawBoneNode('hips');
      let wantTargetY = 1.24;
      let wantTargetX = 0.0;
      let wantDist = 1.85;
      let wantPitch = 0.02;

      if (rawHead && rawChest) {
        rawHead.getWorldPosition(_camHeadPos);
        rawChest.getWorldPosition(_camChestPos);
        const focusY = _camHeadPos.y * 0.58 + _camChestPos.y * 0.42;
        const focusX = _camHeadPos.x * 0.50 + _camChestPos.x * 0.50;
        const isLow = curFam === 'lie' || curFam === 'sit_knees' || curFam === 'sit_chill' || lieProg > 0.12 || focusY < 1.05;
        if (curFam === 'lie' || lieProg > 0.35) {
          wantTargetY = Math.max(0.24, Math.min(1.24, focusY - 0.04));
          wantTargetX = Math.max(-0.32, Math.min(0.32, focusX * 0.65));
          wantDist = 2.45;
          wantPitch = 0.16;
        } else if (curFam === 'sit_knees' || curFam === 'sit_chill') {
          wantTargetY = Math.max(0.42, Math.min(1.20, focusY - 0.02));
          wantTargetX = Math.max(-0.22, Math.min(0.22, focusX * 0.5));
          wantDist = 2.22;
          wantPitch = 0.11;
        } else if (curFam === 'sit_taskbar' || curFam === 'sit_crossed') {
          wantTargetY = Math.max(0.76, Math.min(1.22, focusY));
          wantTargetX = 0;
          wantDist = 2.02;
          wantPitch = 0.06;
        } else if (isLow || transitions.isTransitioning) {
          wantTargetY = Math.max(0.32, Math.min(1.26, focusY));
          wantTargetX = Math.max(-0.25, Math.min(0.25, focusX * 0.5));
          wantDist = 2.25;
          wantPitch = 0.10;
        } else {
          wantTargetY = 1.24;
          wantTargetX = 0;
          wantDist = 1.85;
          wantPitch = 0.02;
        }
      }

      const camAlpha = 1 - Math.exp(-3.6 * dt);
      camState.targetX += (wantTargetX - camState.targetX) * camAlpha;
      camState.targetY += (wantTargetY - camState.targetY) * camAlpha;
      camState.dist += (wantDist - camState.dist) * camAlpha;
      camState.pitch += (wantPitch - camState.pitch) * camAlpha;
      camState.yaw += (0 - camState.yaw) * camAlpha;
      updateCamera();
    }
  }

  effects.update(dt);
  wardrobe.update(dt);
  updateSpeechBubble(dt);
  if (isTransparent) {
    renderer.setClearColor(0x000000, 0);
  }
  renderer.render(scene, camera);
});
