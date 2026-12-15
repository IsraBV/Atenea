import * as THREE from 'three';
import { clamp, rand, damp, smoothstep } from './util.js';

// Puente automático de expresiones personalizadas -> morph targets VRoid (Fcl_*) para cualquier VRM 1.0 exportado de VRoid Studio
const VROID_MORPH_MAP = {
  browJoy:          [['Fcl_BRW_Joy', 1.0]],
  browFun:          [['Fcl_BRW_Fun', 1.0]],
  browAngry:        [['Fcl_BRW_Angry', 1.0]],
  browSorrow:       [['Fcl_BRW_Sorrow', 1.0]],
  browSurprised:    [['Fcl_BRW_Surprised', 1.0]],
  browInnerUp:      [['Fcl_BRW_Sorrow', 0.65], ['Fcl_BRW_Surprised', 0.35]],
  browDownLeft:     [['Fcl_BRW_Angry', 0.55]],
  browDownRight:    [['Fcl_BRW_Angry', 0.55]],
  browOuterUpLeft:  [['Fcl_BRW_Surprised', 0.45]],
  browOuterUpRight: [['Fcl_BRW_Surprised', 0.45]],
  eyeJoy:           [['Fcl_EYE_Joy', 1.0]],
  eyeJoyL:          [['Fcl_EYE_Joy_L', 1.0]],
  eyeJoyR:          [['Fcl_EYE_Joy_R', 1.0]],
  eyeFun:           [['Fcl_EYE_Fun', 1.0]],
  eyeAngry:         [['Fcl_EYE_Angry', 1.0]],
  eyeSorrow:        [['Fcl_EYE_Sorrow', 1.0]],
  eyeSurprised:     [['Fcl_EYE_Surprised', 1.0]],
  eyeSpread:        [['Fcl_EYE_Spread', 1.0]],
  eyeWideLeft:      [['Fcl_EYE_Surprised', 0.40], ['Fcl_EYE_Spread', 0.25]],
  eyeWideRight:     [['Fcl_EYE_Surprised', 0.40], ['Fcl_EYE_Spread', 0.25]],
  eyeSquintLeft:    [['Fcl_EYE_Fun', 0.48], ['Fcl_EYE_Close_L', 0.20]],
  eyeSquintRight:   [['Fcl_EYE_Fun', 0.48], ['Fcl_EYE_Close_R', 0.20]],
  mouthSmile:       [['Fcl_MTH_Up', 0.72], ['Fcl_MTH_Close', 0.28]],
  mouthSmileLeft:   [['Fcl_MTH_Up', 0.42], ['Fcl_MTH_Close', 0.18]],
  mouthSmileRight:  [['Fcl_MTH_Up', 0.42], ['Fcl_MTH_Close', 0.18]],
  mouthFun:         [['Fcl_MTH_Fun', 0.85], ['Fcl_MTH_Joy', 0.35]],
  mouthSorrow:      [['Fcl_MTH_Sorrow', 1.0]],
  mouthAngry:       [['Fcl_MTH_Angry', 1.0]],
  mouthSurprised:   [['Fcl_MTH_Surprised', 1.0]],
  mouthDown:        [['Fcl_MTH_Down', 0.85], ['Fcl_MTH_Close', 0.35]],
  mouthUp:          [['Fcl_MTH_Up', 1.0], ['Fcl_MTH_Close', 0.22]],
  mouthSmall:       [['Fcl_MTH_Small', 0.75], ['Fcl_MTH_Close', 0.40]],
  mouthLarge:       [['Fcl_MTH_Large', 1.0]],
  mouthClose:       [['Fcl_MTH_Close', 1.0]],
  mouthPucker:      [['Fcl_MTH_Small', 0.55], ['Fcl_MTH_Close', 0.45]],
  mouthFunnel:      [['Fcl_MTH_O', 0.55], ['Fcl_MTH_Small', 0.35]],
  mouthRollLower:   [['Fcl_MTH_Close', 0.55]],
  mouthPressLeft:   [['Fcl_MTH_Close', 0.45]],
  mouthPressRight:  [['Fcl_MTH_Close', 0.45]],
  // Ojos especiales cuando el VRM no trae geometría Blender dedicada: se complementan con overlays 3D procedurales
  eyeXD:            [['Fcl_EYE_Close', 0.96], ['Fcl_EYE_Joy', 0.45]],
  eyeHeart:         [['Fcl_EYE_Surprised', 0.35]],
  eyeStar:          [['Fcl_EYE_Surprised', 0.38]],
  eyeSpiral:        [['Fcl_EYE_Close', 0.92]],
  eyeBlank:         [['Fcl_EYE_Surprised', 0.72], ['Fcl_EYE_Spread', 0.55]],
  tongueOut:        [['Fcl_MTH_Small', 0.42]],
};

function makeFaceOverlayTex(drawFn, size = 128) {
  const c = document.createElement('canvas');
  c.width = size; c.height = size;
  const ctx = c.getContext('2d');
  ctx.clearRect(0, 0, size, size);
  drawFn(ctx, size);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  return tex;
}

// Catálogo de emociones. Cada receta mezcla expresiones del modelo (pesos 0..1) y puede llevar
// metadatos con guion bajo:
//   _head [pitch,yaw,roll] sesgo de cabeza · _gaze modo de mirada · _ttl segundos
//   _tint [r,g,b] tinte uniforme de piel (cara + cuello + cuerpo)
//   _fx efecto anime 2D/3D asociado · _motion micro-movimiento emocional ('tremble' | 'hop')
//   _blush opacidad suave del rubor 3D en mejillas (0..1)
export const RECIPES = {
  neutral:    { eyeWideLeft: 0.16, eyeWideRight: 0.16, mouthClose: 0.85, mouthUp: 0.28, browJoy: 0.12, _blush: 0.24 },
  listening:  { eyeWideLeft: 0.28, eyeWideRight: 0.28, browSurprised: 0.18, mouthClose: 0.80, mouthUp: 0.24, _blush: 0.24 },
  smile_soft: { mouthClose: 0.72, mouthUp: 0.68, eyeSquintLeft: 0.28, eyeSquintRight: 0.28, browJoy: 0.38, _blush: 0.48, _head: [0.02, 0, 0.06] },
  happy:      { eyeJoy: 0.94, mouthSmile: 0.78, mouthFun: 0.24, browJoy: 0.65, _blush: 0.78, _head: [0.03, 0, 0.11] },
  laugh:      { eyeXD: 1.0, mouthFun: 0.72, mouthSmile: 0.55, browJoy: 0.72, _blush: 0.76, _fx: 'estrellas', _head: [-0.03, 0, 0.08] },
  excited:    { eyeStar: 1.0, mouthFun: 0.55, mouthSmile: 0.45, browOuterUpLeft: 0.45, browOuterUpRight: 0.45, _head: [-0.04, 0, 0.05], _blush: 0.58, _fx: 'estrellas', _motion: 'hop' },
  proud:      { mouthClose: 0.72, mouthUp: 0.52, browOuterUpLeft: 0.28, browOuterUpRight: 0.28, eyeSquintLeft: 0.18, eyeSquintRight: 0.18, _blush: 0.30, _head: [-0.07, 0, 0.04] },
  shy:        { mouthClose: 0.78, mouthUp: 0.36, browInnerUp: 0.40, eyeSquintLeft: 0.16, eyeSquintRight: 0.16, _head: [0.08, 0, 0.10], _gaze: 'down', _blush: 1.0, _tint: [1.0, 0.91, 0.91], _fx: 'sudor' },
  shy_pout:   { browInnerUp: 0.36, browAngry: 0.34, eyeSquintLeft: 0.22, eyeSquintRight: 0.22, mouthDown: 0.46, mouthPucker: 0.32, mouthClose: 0.65, _head: [0.05, -0.14, 0.09], _gaze: 'away', _blush: 1.0, _tint: [1.0, 0.88, 0.89], _fx: 'sudor' },
  love:       { eyeHeart: 1.0, mouthClose: 0.68, mouthUp: 0.62, browJoy: 0.42, _head: [0.03, 0, 0.10], _blush: 0.95, _tint: [1.0, 0.93, 0.94], _fx: 'corazones' },
  relaxed:    { eyeWideLeft: 0.10, eyeWideRight: 0.10, mouthClose: 0.82, mouthUp: 0.34, browJoy: 0.20, _blush: 0.28 },
  smirk:      { mouthSmileLeft: 0.56, browOuterUpLeft: 0.35, eyeSquintLeft: 0.20, _blush: 0.24 },
  sad:        { sad: 0.58, browInnerUp: 0.45, _head: [0.06, 0, 0.05], _gaze: 'down', _blush: 0.22, _fx: 'lagrimas' },
  worried:    { browInnerUp: 0.72, browSorrow: 0.26, mouthSmall: 0.18, _blush: 0.20, _fx: 'sudor' },
  scared:     { eyeWideLeft: 0.78, eyeWideRight: 0.78, browInnerUp: 0.82, oh: 0.30, _head: [-0.05, 0, 0], _tint: [0.84, 0.89, 1.0], _fx: 'sudor', _motion: 'tremble' },
  tired:      { eyeSquintLeft: 0.40, eyeSquintRight: 0.40, browSorrow: 0.24, browInnerUp: 0.15, _head: [0.06, 0, 0.05], _gaze: 'down', _blush: 0.18 },
  bored:      { eyeSquintLeft: 0.30, eyeSquintRight: 0.30, mouthDown: 0.28, browSorrow: 0.12, _head: [0.03, 0, 0.10], _blush: 0.18 },
  angry:      { angry: 0.62, browAngry: 0.55, _tint: [1.0, 0.78, 0.76], _blush: 0.55, _fx: 'vena', _motion: 'tremble' },
  annoyed:    { browAngry: 0.48, mouthDown: 0.52, mouthPucker: 0.24, _tint: [1.0, 0.90, 0.90], _blush: 0.40, _head: [0.02, 0, -0.06] },
  pout:       { browAngry: 0.35, browInnerUp: 0.25, mouthDown: 0.55, mouthPucker: 0.36, _blush: 0.52, _head: [0.03, 0, 0.08] },
  determined: { browDownLeft: 0.48, browDownRight: 0.48, mouthPressLeft: 0.42, mouthPressRight: 0.42, eyeSquintLeft: 0.18, eyeSquintRight: 0.18, _blush: 0.22 },
  disgusted:  { browDownLeft: 0.42, browDownRight: 0.42, mouthAngry: 0.38, eyeSquintLeft: 0.28, eyeSquintRight: 0.28, _head: [-0.03, 0, 0.06] },
  focused:    { browDownLeft: 0.32, browDownRight: 0.32, eyeSquintLeft: 0.16, eyeSquintRight: 0.16, _blush: 0.18 },
  surprised:  { eyeWideLeft: 0.84, eyeWideRight: 0.84, browSurprised: 0.72, browOuterUpLeft: 0.35, browOuterUpRight: 0.35, oh: 0.46, mouthSurprised: 0.32, _blush: 0.32, _fx: 'exclamacion' },
  doubt:      { browSurprised: 0.44, mouthDown: 0.26, mouthSmall: 0.18, _blush: 0.22, _head: [0, 0, 0.09], _fx: 'pregunta' },
  confused:   { browInnerUp: 0.38, browDownLeft: 0.38, browOuterUpRight: 0.28, mouthSmall: 0.24, _blush: 0.24, _head: [0, 0, 0.12], _fx: 'pregunta' },
  thinking:   { browSorrow: 0.32, eyeFun: 0.14, mouthPucker: 0.16, _blush: 0.20 },
  wink:       { blinkLeft: 1, eyeJoyR: 0.35, mouthSmile: 0.48, browOuterUpRight: 0.26, _blush: 0.45, _head: [0.02, 0, 0.08], _ttl: 0.9 },
  // --- Expresiones 3D dedicadas (Blender) y estilo anime expresivo ---
  xd:         { eyeXD: 1.0, mouthFun: 0.60, mouthSmile: 0.50, _blush: 0.65, _fx: 'estrellas' },
  heart_eyes: { eyeHeart: 1.0, mouthSmile: 0.55, _blush: 0.92, _fx: 'corazones' },
  star_eyes:  { eyeStar: 1.0, mouthSmile: 0.55, _blush: 0.48, _fx: 'estrellas' },
  dizzy:      { eyeSpiral: 1.0, oh: 0.26, _blush: 0.32, _head: [0, 0, 0.14], _fx: 'pregunta' },
  blush:      { mouthSmile: 0.42, eyeSquintLeft: 0.20, eyeSquintRight: 0.20, browInnerUp: 0.22, _blush: 1.0, _tint: [1.0, 0.91, 0.92], _head: [0.04, 0, 0.07] },
  curious:    { eyeWideLeft: 0.48, eyeWideRight: 0.48, browSurprised: 0.44, browOuterUpRight: 0.32, mouthSmile: 0.24, _blush: 0.30, _head: [-0.02, 0, 0.12], _fx: 'pregunta' },
  concerned:  { browInnerUp: 0.68, browSorrow: 0.28, mouthSmall: 0.20, _blush: 0.22, _head: [0.03, 0, 0.04], _fx: 'sudor' },
  sleepy:     { blink: 0.96, relaxed: 0.35, _blush: 0.32, _head: [0.06, 0, 0.06], _gaze: 'down', _fx: 'zzz' },
  relieved:   { eyeJoy: 0.76, mouthSmile: 0.52, browJoy: 0.42, _blush: 0.48, _head: [0.02, 0, 0.06] },
  // --- Biblioteca anime 35+ (inspirada en set expresivo: 喜・怒・驚き・恥ずかし・ジト・てへぺろ) ---
  tehepero:     { eyeXD: 1.0, tongueOut: 1.0, browJoy: 0.52, _blush: 0.90, _fx: 'estrellas', _head: [0.02, 0, 0.14] },
  ninyari:      { eyeSquintLeft: 0.58, eyeSquintRight: 0.58, mouthUp: 0.74, mouthClose: 0.68, browFun: 0.45, _blush: 0.52, _head: [0.04, 0, 0.08] },
  wink_right:   { blinkRight: 1.0, eyeJoyL: 0.35, mouthUp: 0.65, mouthClose: 0.65, browOuterUpLeft: 0.30, _blush: 0.52, _head: [0.02, 0, -0.09], _ttl: 1.1 },
  wink_left:    { blinkLeft: 1.0, eyeJoyR: 0.35, mouthUp: 0.65, mouthClose: 0.65, browOuterUpRight: 0.30, _blush: 0.52, _head: [0.02, 0, 0.09], _ttl: 1.1 },
  niko:         { eyeJoy: 0.92, mouthUp: 0.62, mouthClose: 0.78, browJoy: 0.45, _blush: 0.52, _head: [0.02, 0, 0.06] },
  nikkori:      { eyeJoy: 1.0, mouthSmile: 0.88, mouthFun: 0.35, browJoy: 0.75, _blush: 0.84, _fx: 'estrellas', _head: [0.03, 0, 0.10] },
  kiki:         { eyeWideLeft: 0.32, eyeWideRight: 0.32, eyeStar: 1.0, mouthFun: 0.72, mouthSmile: 0.65, browJoy: 0.65, _blush: 0.74, _fx: 'estrellas', _head: [-0.03, 0, 0.07] },
  oooh:         { eyeWideLeft: 0.56, eyeWideRight: 0.56, browSurprised: 0.52, oh: 0.58, mouthSmall: 0.45, _blush: 0.52, _head: [-0.03, 0, 0.05] },
  jito:         { eyeSquintLeft: 0.78, eyeSquintRight: 0.78, browDownLeft: 0.25, browDownRight: 0.25, mouthClose: 0.90, mouthDown: 0.22, _blush: 0.22, _head: [0.03, 0, -0.04] },
  buchigire:    { eyeSquintLeft: 0.68, eyeSquintRight: 0.68, browAngry: 0.94, mouthDown: 0.68, mouthAngry: 0.52, _gloom: 0.92, _blush: 0.45, _tint: [0.96, 0.82, 0.82], _fx: 'vena', _motion: 'tremble', _head: [0.06, 0, 0] },
  fuman:        { eyeSquintLeft: 0.34, eyeSquintRight: 0.34, browAngry: 0.52, browInnerUp: 0.22, mouthDown: 0.60, mouthPucker: 0.35, _blush: 0.36, _head: [0.02, -0.06, -0.05] },
  smug_intense: { eyeSquintLeft: 0.62, eyeSquintRight: 0.62, browAngry: 0.55, mouthFun: 0.58, mouthSmile: 0.72, _blush: 0.45, _head: [-0.04, 0, 0.08] },
  akanbe:       { eyeJoy: 0.96, tongueOut: 1.0, browFun: 0.48, _blush: 0.68, _head: [0.02, 0, 0.13] },
  shock_blank:  { eyeBlank: 1.0, browSurprised: 0.96, oh: 0.56, mouthSurprised: 0.50, _blush: 0.32, _fx: 'exclamacion', _motion: 'tremble', _head: [-0.06, 0, 0] },
  hazukashi:    { eyeSquintLeft: 0.54, eyeSquintRight: 0.54, browInnerUp: 0.58, browSorrow: 0.28, mouthDown: 0.28, mouthSmall: 0.32, mouthClose: 0.72, _blush: 1.0, _tint: [1.0, 0.87, 0.88], _gaze: 'down', _fx: 'sudor', _head: [0.10, -0.06, 0.09] },
  iyaso:        { eyeSquintLeft: 0.56, eyeSquintRight: 0.56, browSorrow: 0.48, browDownLeft: 0.42, browDownRight: 0.42, mouthAngry: 0.45, mouthDown: 0.52, _blush: 0.22, _fx: 'sudor', _head: [-0.04, -0.10, -0.08] },
  gloom:        { eyeSquintLeft: 0.64, eyeSquintRight: 0.64, browSorrow: 0.80, mouthDown: 0.62, mouthClose: 0.80, _gloom: 0.95, _tint: [0.88, 0.89, 0.96], _gaze: 'down', _head: [0.10, 0, 0.04] },
  deadpan_eh:   { eyeSquintLeft: 0.65, eyeSquintRight: 0.65, browSorrow: 0.22, oh: 0.28, mouthSmall: 0.30, _blush: 0.22, _head: [0.02, 0, -0.06] },
};
export const EMOTION_NAMES = Object.keys(RECIPES);

// Expresiones con forma de boca propia: se atenúan mientras habla para no sumarse a los visemas.
const MOUTHY = new Set([
  'happy', 'angry', 'sad', 'relaxed', 'surprised',
  'mouthSmile', 'mouthFun', 'mouthSorrow', 'mouthAngry', 'mouthSurprised',
  'mouthSmileLeft', 'mouthSmileRight', 'mouthClose', 'mouthUp', 'mouthDown',
]);
const LIP_NAMES = [
  'aa', 'ih', 'ou', 'ee', 'oh', 'mouthLarge', 'mouthSmall',
  'mouthFunnel', 'mouthPucker', 'mouthRollLower', 'mouthPressLeft', 'mouthPressRight', 'mouthSmileLeft', 'mouthSmileRight',
];

export class Face {
  constructor(vrm) {
    this.vrm = vrm;
    this.em = vrm.expressionManager;
    this.hasJawBone = !!vrm.humanoid?.getNormalizedBoneNode('jaw');
    this.target = {};
    this.cur = {};
    this.lip = {};
    this.mouthOpen = 0;
    this.blinkValue = 0;
    this.blinkT = -1;
    this.queueDouble = false;
    this.blinkRange = [2, 6];
    this.nextBlink = rand(1, 3);
    this.current = 'neutral';
    this.ttl = null;
    this.headTarget = [0, 0, 0];
    this.headBias = [0, 0, 0];   // sesgo de cabeza suavizado (lo lee procedural.js)

    // Tinte de piel uniforme (cara + cuello + cuerpo), rubor 3D suave y morph targets directos VRoid
    this.skinMats = [];
    this.blushMats = [];
    this.morphMeshes = [];
    vrm.scene.traverse((o) => {
      if (o.isMesh && o.morphTargetDictionary && o.morphTargetInfluences) {
        this.morphMeshes.push(o);
      }
      const mats = Array.isArray(o.material) ? o.material : o.material ? [o.material] : [];
      for (const m of mats) {
        const mn = String(m?.name || '');
        if (mn.includes('_SKIN') && m.color) {
          this.skinMats.push({ mat: m, base: m.color.clone(), baseShade: m.shadeColorFactor ? m.shadeColorFactor.clone() : null });
        } else if (mn.includes('Atenea_CheekBlush')) {
          m.transparent = true;
          this.blushMats.push({ mat: m, baseOpacity: m.opacity ?? 0.92 });
        }
      }
    });
    this.tintTarget = [1, 1, 1];
    this.tintCur = [1, 1, 1];
    this.blushTarget = 0;
    this.blushCur = 0;
    this.manualBlush = 0;
    this.gloomTarget = 0;
    this.gloomCur = 0;
    this.gloomMat = null;
    this.activeFx = null;
    this.activeMotion = null;
    this.onEmotionMeta = null;

    // Micro-expresiones vivas espontáneas en reposo (sonrisitas ^^, curiosidad, mini puchero)
    this._microTimer = rand(3.2, 6.2);
    this._microRem = 0;
    this._micro = null;

    // Construir puentes directos a morph targets VRoid (Fcl_*) para expresiones que el VRM 1.0 no declare como custom
    this.virtualMorphs = new Map(); // exprName -> Array<{ mesh, idx, scale }>
    this.eyeOverlays = {};          // procedural 3D > < / ♥ / ★ / 🌀 cuando el VRM no los trae
    this._buildVirtualBindings();

    const names = new Set(LIP_NAMES);
    names.add('cheekBlush');
    for (const r of Object.values(RECIPES)) for (const k of Object.keys(r)) if (!k.startsWith('_')) names.add(k);
    const hasAny = (n) => !!this.em.getExpression(n) || this.virtualMorphs.has(n) || n === 'cheekBlush';
    this.missing = [...names, 'blink'].filter((n) => !hasAny(n));
    this.all = [...names].filter((n) => hasAny(n));
    if (this.missing.length) console.warn('[face] expresiones que faltan en el modelo:', this.missing);

    // Iniciar con cara viva y cálida (ojos luminosos abiertos + leve sonrisa + rubor suave)
    this.setEmotion('neutral', 1.0);
  }

  _buildVirtualBindings() {
    // 1) Mapear cualquier expresión faltante a morph targets Fcl_* del VRM
    for (const [exprName, pairs] of Object.entries(VROID_MORPH_MAP)) {
      if (this.em.getExpression(exprName)) continue;
      const binds = [];
      for (const [morphName, scale] of pairs) {
        for (const mesh of this.morphMeshes) {
          const idx = mesh.morphTargetDictionary[morphName];
          if (idx !== undefined) binds.push({ mesh, idx, scale });
        }
      }
      if (binds.length) this.virtualMorphs.set(exprName, binds);
    }

    // 2) Overlays 3D ligeros anclados al hueso head para rubor suave y ojos >< / ♥ / ★ / 🌀 si el VRM no los trae horneados
    const headBone = this.vrm.humanoid?.getRawBoneNode('head');
    const lEye = this.vrm.humanoid?.getRawBoneNode('leftEye');
    const rEye = this.vrm.humanoid?.getRawBoneNode('rightEye');
    if (!headBone || !lEye || !rEye) return;

    this.vrm.scene.updateMatrixWorld(true);
    const invHead = new THREE.Matrix4().copy(headBone.matrixWorld).invert();
    const pL = new THREE.Vector3(); lEye.getWorldPosition(pL).applyMatrix4(invHead);
    const pR = new THREE.Vector3(); rEye.getWorldPosition(pR).applyMatrix4(invHead);
    const eyeSpacing = Math.max(0.04, Math.abs(pL.x - pR.x));
    const eyeMidY = (pL.y + pR.y) * 0.5;
    const eyeZ = Math.max(pL.z, pR.z) + 0.058; // claramente delante de iris y pestañas sin clipping

    // Rubor anime suave en ambas mejillas si no existe Atenea_CheekBlush
    if (!this.blushMats.length) {
      const blushTex = makeFaceOverlayTex((ctx, s) => {
        const g = ctx.createRadialGradient(s / 2, s / 2, s * 0.06, s / 2, s / 2, s * 0.46);
        g.addColorStop(0, 'rgba(255, 118, 152, 0.65)');
        g.addColorStop(0.55, 'rgba(255, 130, 165, 0.28)');
        g.addColorStop(1, 'rgba(255, 130, 165, 0.0)');
        ctx.fillStyle = g;
        ctx.fillRect(0, 0, s, s);
      });
      const bMat = new THREE.MeshBasicMaterial({ map: blushTex, transparent: true, opacity: 0, depthWrite: false });
      const bGeo = new THREE.PlaneGeometry(eyeSpacing * 0.54, eyeSpacing * 0.30);
      for (const sgn of [-1, 1]) {
        const mesh = new THREE.Mesh(bGeo, bMat);
        mesh.position.set(sgn * eyeSpacing * 0.56, eyeMidY - eyeSpacing * 0.42, eyeZ - 0.008);
        mesh.rotation.y = sgn * 0.24;
        mesh.renderOrder = 3;
        headBone.add(mesh);
      }
      this.blushMats.push({ mat: bMat, baseOpacity: 0.48 });
    }

    // Ojos >< (eyeXD) cuando el VRM no tiene Fcl_EYE_XD nativo
    if (!this.em.getExpression('eyeXD')) {
      const mkEyeChevron = (isLeft) => makeFaceOverlayTex((ctx, s) => {
        ctx.strokeStyle = '#2a1844';
        ctx.lineWidth = 14;
        ctx.lineCap = 'round';
        ctx.lineJoin = 'round';
        ctx.beginPath();
        if (isLeft) {
          // Ojo izquierdo del avatar (derecha en pantalla): '<'
          ctx.moveTo(s * 0.80, s * 0.22);
          ctx.lineTo(s * 0.22, s * 0.50);
          ctx.lineTo(s * 0.80, s * 0.78);
        } else {
          // Ojo derecho del avatar (izquierda en pantalla): '>'
          ctx.moveTo(s * 0.20, s * 0.22);
          ctx.lineTo(s * 0.78, s * 0.50);
          ctx.lineTo(s * 0.20, s * 0.78);
        }
        ctx.stroke();
      });
      const grp = new THREE.Group();
      grp.visible = false;
      const geo = new THREE.PlaneGeometry(eyeSpacing * 0.72, eyeSpacing * 0.44);
      const mL = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ map: mkEyeChevron(true), transparent: true, depthWrite: false, depthTest: false }));
      mL.position.set(pL.x * 1.92, pL.y - 0.008, eyeZ);
      mL.rotation.y = 0.20;
      mL.renderOrder = 999;
      const mR = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ map: mkEyeChevron(false), transparent: true, depthWrite: false, depthTest: false }));
      mR.position.set(pR.x * 1.92, pR.y - 0.008, eyeZ);
      mR.rotation.y = -0.20;
      mR.renderOrder = 999;
      grp.add(mL, mR);
      headBone.add(grp);
      this.eyeOverlays.eyeXD = grp;
    }

    // Helper para overlays binarios centrados exactamente sobre ambos iris (O_O shock, corazones, estrellas, espirales)
    const addDualEyeOverlay = (key, tex, wScale = 0.72, hScale = 0.62, yOff = -0.006) => {
      if (this.em.getExpression(key)) return;
      const grp = new THREE.Group();
      grp.visible = false;
      const geo = new THREE.PlaneGeometry(eyeSpacing * wScale, eyeSpacing * hScale);
      const mat = new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false, depthTest: false });
      const mL = new THREE.Mesh(geo, mat);
      mL.position.set(pL.x * 1.92, pL.y + yOff, eyeZ + 0.002);
      mL.rotation.y = 0.20; mL.renderOrder = 999;
      const mR = new THREE.Mesh(geo, mat);
      mR.position.set(pR.x * 1.92, pR.y + yOff, eyeZ + 0.002);
      mR.rotation.y = -0.20; mR.renderOrder = 999;
      grp.add(mL, mR);
      headBone.add(grp);
      this.eyeOverlays[key] = grp;
    };

    // Ojos blancos en shock O_O (驚き) cubriendo completamente el iris
    addDualEyeOverlay('eyeBlank', makeFaceOverlayTex((ctx, s) => {
      ctx.fillStyle = '#ffffff';
      ctx.strokeStyle = '#251a33';
      ctx.lineWidth = 10;
      ctx.beginPath();
      ctx.arc(s * 0.5, s * 0.5, s * 0.42, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
    }), 0.86, 0.86, -0.006);

    // Ojos con corazones ♥
    addDualEyeOverlay('eyeHeart', makeFaceOverlayTex((ctx, s) => {
      ctx.fillStyle = '#ff4d8d';
      ctx.beginPath();
      ctx.moveTo(s * 0.5, s * 0.78);
      ctx.bezierCurveTo(s * 0.14, s * 0.52, s * 0.16, s * 0.22, s * 0.36, s * 0.24);
      ctx.bezierCurveTo(s * 0.46, s * 0.25, s * 0.5, s * 0.35, s * 0.5, s * 0.38);
      ctx.bezierCurveTo(s * 0.5, s * 0.35, s * 0.54, s * 0.25, s * 0.64, s * 0.24);
      ctx.bezierCurveTo(s * 0.84, s * 0.22, s * 0.86, s * 0.52, s * 0.5, s * 0.78);
      ctx.fill();
      ctx.fillStyle = 'rgba(255,255,255,0.75)';
      ctx.beginPath();
      ctx.arc(s * 0.38, s * 0.38, s * 0.07, 0, Math.PI * 2);
      ctx.fill();
    }), 0.44, 0.44, -0.008);

    // Ojos con estrellitas ★
    addDualEyeOverlay('eyeStar', makeFaceOverlayTex((ctx, s) => {
      ctx.fillStyle = '#ffe566';
      ctx.strokeStyle = '#ff9f1c';
      ctx.lineWidth = 4;
      ctx.beginPath();
      const cx = s * 0.5, cy = s * 0.5, r1 = s * 0.38, r2 = s * 0.13;
      for (let i = 0; i < 8; i++) {
        const a = (i * Math.PI) / 4;
        const r = i % 2 === 0 ? r1 : r2;
        const x = cx + Math.cos(a) * r, y = cy + Math.sin(a) * r;
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      ctx.closePath(); ctx.fill(); ctx.stroke();
    }), 0.46, 0.46, -0.008);

    // Ojos espiral mareada 🌀
    addDualEyeOverlay('eyeSpiral', makeFaceOverlayTex((ctx, s) => {
      ctx.strokeStyle = '#3b2459';
      ctx.lineWidth = 9;
      ctx.lineCap = 'round';
      ctx.beginPath();
      for (let a = 0; a < Math.PI * 4.5; a += 0.18) {
        const r = (a / (Math.PI * 4.5)) * s * 0.38;
        const x = s * 0.5 + Math.cos(a) * r;
        const y = s * 0.5 + Math.sin(a) * r;
        if (a === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      ctx.stroke();
    }), 0.68, 0.68, -0.006);

    // Sombra sombría anime difuminada sobre frente, ojos y puente nasal (sin bordes duros)
    const gloomTex = makeFaceOverlayTex((ctx, s) => {
      const g = ctx.createRadialGradient(s * 0.5, s * 0.36, s * 0.08, s * 0.5, s * 0.46, s * 0.48);
      g.addColorStop(0, 'rgba(26, 16, 48, 0.78)');
      g.addColorStop(0.55, 'rgba(34, 20, 58, 0.48)');
      g.addColorStop(1, 'rgba(34, 20, 58, 0.0)');
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, s, s);
    });
    this.gloomMat = new THREE.MeshBasicMaterial({ map: gloomTex, transparent: true, opacity: 0, depthWrite: false, depthTest: false });
    const gMesh = new THREE.Mesh(new THREE.PlaneGeometry(eyeSpacing * 3.1, eyeSpacing * 1.55), this.gloomMat);
    gMesh.position.set(0, eyeMidY + eyeSpacing * 0.06, eyeZ - 0.002);
    gMesh.renderOrder = 7;
    headBone.add(gMesh);

    // Lengüita anime traviesa centrada exactamente en la boca (para tehepero / akanbe)
    const tongueTex = makeFaceOverlayTex((ctx, s) => {
      ctx.fillStyle = '#ff7b9c';
      ctx.strokeStyle = '#b83c5e';
      ctx.lineWidth = 7;
      ctx.beginPath();
      ctx.moveTo(s * 0.22, s * 0.18);
      ctx.quadraticCurveTo(s * 0.5, s * 0.96, s * 0.78, s * 0.18);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
    });
    const tMesh = new THREE.Mesh(
      new THREE.PlaneGeometry(eyeSpacing * 0.36, eyeSpacing * 0.34),
      new THREE.MeshBasicMaterial({ map: tongueTex, transparent: true, depthWrite: false, depthTest: false }),
    );
    tMesh.position.set(0, eyeMidY - eyeSpacing * 1.46, eyeZ + 0.004);
    tMesh.renderOrder = 9;
    tMesh.visible = false;
    headBone.add(tMesh);
    this.eyeOverlays.tongueOut = tMesh;
  }

  setBlush(amount = 0) {
    this.manualBlush = clamp(Number(amount) || 0, 0, 1);
  }

  // opts.ttl: segundos hasta volver a neutral. Devuelve la receta (o null si no existe).
  setEmotion(name, intensity = 1, opts = {}) {
    const r = RECIPES[name];
    if (!r) { console.warn('[face] emoción desconocida:', name); return null; }
    const k = clamp(intensity, 0, 1.2);
    this.target = {};
    for (const [key, w] of Object.entries(r)) if (!key.startsWith('_')) this.target[key] = w * k;
    this.headTarget = r._head ? r._head.map((v) => v * k) : [0, 0, 0];
    this.tintTarget = r._tint ? r._tint.map((v) => 1 + (v - 1) * Math.min(1, k)) : [1, 1, 1];
    this.blushTarget = r._blush ? clamp(r._blush * k, 0, 1) : 0;
    this.gloomTarget = r._gloom ? clamp(r._gloom * k, 0, 1) : 0;
    this.activeFx = r._fx ?? null;
    this.activeMotion = r._motion ?? null;
    this.ttl = opts.ttl ?? r._ttl ?? null;
    this.current = name;
    this.onEmotionMeta?.({ name, fx: this.activeFx, motion: this.activeMotion, intensity: k });
    return r;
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
    this.blinkValue = p < 0.4 ? smoothstep(p / 0.4) : smoothstep(1 - (p - 0.4) / 0.6); // cierra rápido, abre más lento
  }

  update(dt, S) {
    this.blinkRange = S?.blink ?? [2, 6];
    this._blink(dt);
    if (this.ttl !== null) {
      this.ttl -= dt;
      if (this.ttl <= 0) {
        this.setEmotion('neutral', 1.0);
      }
    }

    // Micro-expresiones vivas cuando está tranquila en neutral/relaxed (cara animada, nunca congelada)
    const calmIdle = (this.current === 'neutral' || this.current === 'relaxed') && this.mouthOpen < 0.05 && (S?.posture !== 'doze');
    if (calmIdle) {
      if (this._microRem > 0) {
        this._microRem -= dt;
        if (this._microRem <= 0) this._micro = null;
      } else {
        this._microTimer -= dt;
        if (this._microTimer <= 0) {
          const pool = [
            { expr: { mouthUp: 0.42, mouthClose: 0.75, eyeSquintLeft: 0.22, eyeSquintRight: 0.22, browJoy: 0.26 }, blush: 0.22, head: [0.02, 0, 0.06], dur: rand(2.0, 3.0) },
            { expr: { eyeJoy: 0.72, mouthUp: 0.55, mouthClose: 0.72, browJoy: 0.40 }, blush: 0.36, head: [0.02, 0, -0.08], dur: rand(1.6, 2.3) },
            { expr: { eyeWideLeft: 0.30, eyeWideRight: 0.30, browSurprised: 0.28, mouthClose: 0.85 }, blush: 0.14, head: [-0.02, 0, 0.07], dur: rand(1.4, 2.1) },
            { expr: { mouthDown: 0.22, mouthClose: 0.85, browInnerUp: 0.16 }, blush: 0.18, head: [0.02, 0, -0.05], dur: rand(1.5, 2.2) },
          ];
          this._micro = pool[Math.floor(Math.random() * pool.length)];
          this._microRem = this._micro.dur;
          this._microTimer = rand(4.5, 8.8);
        }
      }
    } else {
      this._micro = null;
      this._microRem = 0;
    }

    const mh = this._micro?.head ?? [0, 0, 0];
    for (let i = 0; i < 3; i++) {
      this.headBias[i] = damp(this.headBias[i], this.headTarget[i] + mh[i], 3.5, dt);
      this.tintCur[i] = damp(this.tintCur[i], this.tintTarget[i], 4, dt);
    }

    // Aplicar tinte uniforme de piel a cara + cuello + cuerpo (sin cortes)
    for (const s of this.skinMats) {
      s.mat.color.setRGB(
        s.base.r * this.tintCur[0],
        s.base.g * this.tintCur[1],
        s.base.b * this.tintCur[2]
      );
      if (s.baseShade && s.mat.shadeColorFactor) {
        s.mat.shadeColorFactor.setRGB(
          s.baseShade.r * this.tintCur[0],
          s.baseShade.g * this.tintCur[1],
          s.baseShade.b * this.tintCur[2]
        );
      }
    }

    // Rubor 3D en mejillas: shape key visible al >0.02 + opacidad suavizada para fade orgánico
    const blushGoal = clamp(Math.max(this.blushTarget + (this._micro?.blush ?? 0), this.manualBlush), 0, 1);
    this.blushCur = damp(this.blushCur, blushGoal, blushGoal > this.blushCur ? 6 : 3.5, dt);
    const blushShow = this.blushCur > 0.015 ? 1 : 0;
    for (const bm of this.blushMats) {
      bm.mat.opacity = bm.baseOpacity * this.blushCur;
      if (bm.mat.uniforms?.litFactor) bm.mat.uniforms.litFactor.value.w = bm.baseOpacity * this.blushCur;
    }
    this.gloomCur = damp(this.gloomCur, this.gloomTarget, this.gloomTarget > this.gloomCur ? 6 : 3.5, dt);
    if (this.gloomMat) this.gloomMat.opacity = this.gloomCur * 0.85;

    const speakFactor = 1 - 0.7 * this.mouthOpen;
    const out = {};
    const microExpr = this._micro?.expr;
    for (const n of this.all) {
      if (n === 'cheekBlush') { out[n] = blushShow; continue; }
      const baseTgt = this.target[n] ?? 0;
      const microAdd = microExpr ? (microExpr[n] ?? 0) : 0;
      const tgt = clamp(baseTgt + microAdd, 0, 1);
      const c = this.cur[n] ?? 0;
      // Expresiones binarias de ojos/lengua 3D (eyeXD/Heart/Star/Spiral/Blank/tongueOut) entran limpias sin quedar a medias
      const isBinaryEye = n === 'eyeXD' || n === 'eyeHeart' || n === 'eyeStar' || n === 'eyeSpiral' || n === 'eyeBlank' || n === 'tongueOut';
      let v = isBinaryEye ? (tgt >= 0.45 ? 1 : 0) : damp(c, tgt, tgt > c ? 8.5 : 4.5, dt);
      if (tgt === 0 && v < 0.001) v = 0;
      this.cur[n] = v;
      out[n] = v * (MOUTHY.has(n) ? speakFactor : 1);
    }
    const lipBoost = this.hasJawBone ? 1.0 : 1.22;
    for (const [n, w] of Object.entries(this.lip)) out[n] = (out[n] ?? 0) + w * lipBoost;

    // Acumular morph targets virtuales (Fcl_*) sin pisar los gestionados por VRM ExpressionManager
    const virtAccum = new Map(); // mesh -> Map(idx -> maxWeight)
    for (const [n, w] of Object.entries(out)) {
      const cw = clamp(w, 0, 1);
      if (this.em.getExpression(n)) {
        this.em.setValue(n, cw);
      } else if (this.virtualMorphs.has(n)) {
        for (const b of this.virtualMorphs.get(n)) {
          let mMap = virtAccum.get(b.mesh);
          if (!mMap) { mMap = new Map(); virtAccum.set(b.mesh, mMap); }
          const prev = mMap.get(b.idx) ?? 0;
          const val = clamp(cw * b.scale, 0, 1);
          if (val > prev) mMap.set(b.idx, val);
        }
      }
    }
    this._virtAccum = virtAccum;

    // Mostrar overlays procedurales 3D (eyeXD, eyeBlank, eyeHeart, eyeStar, eyeSpiral, tongueOut)
    for (const [k, obj] of Object.entries(this.eyeOverlays)) {
      if (obj) obj.visible = (out[k] ?? 0) >= 0.45 && (k !== 'tongueOut' || this.mouthOpen < 0.12);
    }

    // No parpadear encima de eyeXD, eyeBlank ni eyeJoy; respetar blink de recetas (p. ej. sleepy)
    const suppressAutoBlink = (out.eyeXD ?? 0) >= 0.45 || (out.eyeBlank ?? 0) >= 0.45 || (out.eyeJoy ?? 0) > 0.55;
    this.em.setValue('blink', suppressAutoBlink ? 0 : clamp(Math.max(out.blink ?? 0, this.blinkValue), 0, 1));
  }

  /** Aplica los morph targets virtuales Fcl_* DESPUÉS de vrm.update(dt) para que ExpressionManager no los borre a 0. */
  applyPostUpdate() {
    if (!this._virtAccum || !this._virtAccum.size) return;
    for (const [mesh, mMap] of this._virtAccum.entries()) {
      const inf = mesh.morphTargetInfluences;
      for (const [idx, val] of mMap.entries()) {
        if (val > (inf[idx] ?? 0)) inf[idx] = val;
      }
    }
  }
}
