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
  mouthSmile:       [['Fcl_MTH_Joy', 0.65], ['Fcl_MTH_Fun', 0.42]],
  mouthSmileLeft:   [['Fcl_MTH_Joy', 0.36], ['Fcl_MTH_Up', 0.28]],
  mouthSmileRight:  [['Fcl_MTH_Joy', 0.36], ['Fcl_MTH_Up', 0.28]],
  mouthFun:         [['Fcl_MTH_Fun', 1.0]],
  mouthSorrow:      [['Fcl_MTH_Sorrow', 1.0]],
  mouthAngry:       [['Fcl_MTH_Angry', 1.0]],
  mouthSurprised:   [['Fcl_MTH_Surprised', 1.0]],
  mouthDown:        [['Fcl_MTH_Down', 1.0]],
  mouthUp:          [['Fcl_MTH_Up', 1.0]],
  mouthSmall:       [['Fcl_MTH_Small', 1.0]],
  mouthLarge:       [['Fcl_MTH_Large', 1.0]],
  mouthClose:       [['Fcl_MTH_Close', 1.0]],
  mouthPucker:      [['Fcl_MTH_Small', 0.60], ['Fcl_MTH_U', 0.45]],
  mouthFunnel:      [['Fcl_MTH_O', 0.55], ['Fcl_MTH_Small', 0.35]],
  mouthRollLower:   [['Fcl_MTH_Close', 0.55]],
  mouthPressLeft:   [['Fcl_MTH_Close', 0.45]],
  mouthPressRight:  [['Fcl_MTH_Close', 0.45]],
  // Ojos especiales cuando el VRM no trae geometría Blender dedicada: se complementan con overlays 3D procedurales
  eyeXD:            [['Fcl_EYE_Close', 0.96], ['Fcl_EYE_Joy', 0.45]],
  eyeHeart:         [['Fcl_EYE_Surprised', 0.35]],
  eyeStar:          [['Fcl_EYE_Surprised', 0.38]],
  eyeSpiral:        [['Fcl_EYE_Close', 0.92]],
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
  neutral:    { eyeWideLeft: 0.22, eyeWideRight: 0.22, mouthSmileLeft: 0.26, mouthSmileRight: 0.26, browJoy: 0.14, _blush: 0.24 },
  listening:  { eyeWideLeft: 0.34, eyeWideRight: 0.34, browSurprised: 0.22, mouthSmileLeft: 0.20, mouthSmileRight: 0.20, _blush: 0.24 },
  smile_soft: { mouthSmile: 0.52, eyeSquintLeft: 0.28, eyeSquintRight: 0.28, browJoy: 0.38, _blush: 0.48, _head: [0.02, 0, 0.06] },
  happy:      { eyeJoy: 0.94, mouthSmile: 0.78, mouthFun: 0.18, browJoy: 0.65, _blush: 0.78, _head: [0.03, 0, 0.11] },
  laugh:      { eyeXD: 1.0, mouthFun: 0.65, mouthSmile: 0.55, browJoy: 0.72, _blush: 0.76, _fx: 'estrellas', _head: [-0.03, 0, 0.08] },
  excited:    { eyeStar: 1.0, mouthFun: 0.55, mouthSmile: 0.45, browOuterUpLeft: 0.45, browOuterUpRight: 0.45, _head: [-0.04, 0, 0.05], _blush: 0.58, _fx: 'estrellas', _motion: 'hop' },
  proud:      { mouthSmileLeft: 0.42, mouthSmileRight: 0.42, browOuterUpLeft: 0.28, browOuterUpRight: 0.28, eyeSquintLeft: 0.18, eyeSquintRight: 0.18, _blush: 0.30, _head: [-0.07, 0, 0.04] },
  shy:        { mouthSmile: 0.28, browInnerUp: 0.40, eyeSquintLeft: 0.16, eyeSquintRight: 0.16, _head: [0.08, 0, 0.10], _gaze: 'down', _blush: 1.0, _tint: [1.0, 0.91, 0.91], _fx: 'sudor' },
  love:       { eyeHeart: 1.0, mouthSmile: 0.62, browJoy: 0.42, _head: [0.03, 0, 0.10], _blush: 0.95, _tint: [1.0, 0.93, 0.94], _fx: 'corazones' },
  relaxed:    { eyeWideLeft: 0.12, eyeWideRight: 0.12, mouthSmile: 0.26, browJoy: 0.20, _blush: 0.28 },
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
};
export const EMOTION_NAMES = Object.keys(RECIPES);

// Expresiones con forma de boca propia: se atenúan mientras habla para no sumarse a los visemas.
const MOUTHY = new Set([
  'happy', 'angry', 'sad', 'relaxed', 'surprised',
  'mouthSmile', 'mouthFun', 'mouthSorrow', 'mouthAngry', 'mouthSurprised', 'mouthSmileLeft', 'mouthSmileRight',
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
    const eyeZ = Math.max(pL.z, pR.z) + 0.056; // claramente delante de párpados y pestañas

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
      const geo = new THREE.PlaneGeometry(eyeSpacing * 0.58, eyeSpacing * 0.38);
      const mL = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ map: mkEyeChevron(true), transparent: true, depthWrite: false, depthTest: false }));
      mL.position.set(pL.x * 1.18, pL.y - 0.014, eyeZ);
      mL.rotation.y = 0.14;
      mL.renderOrder = 8;
      const mR = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ map: mkEyeChevron(false), transparent: true, depthWrite: false, depthTest: false }));
      mR.position.set(pR.x * 1.18, pR.y - 0.014, eyeZ);
      mR.rotation.y = -0.14;
      mR.renderOrder = 8;
      grp.add(mL, mR);
      headBone.add(grp);
      this.eyeOverlays.eyeXD = grp;
    }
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
            { expr: { mouthSmile: 0.34, eyeSquintLeft: 0.24, eyeSquintRight: 0.24, browJoy: 0.26 }, blush: 0.22, head: [0.02, 0, 0.06], dur: rand(2.0, 3.0) },
            { expr: { eyeJoy: 0.78, mouthSmile: 0.50, browJoy: 0.42 }, blush: 0.38, head: [0.02, 0, -0.08], dur: rand(1.6, 2.3) },
            { expr: { eyeWideLeft: 0.34, eyeWideRight: 0.34, browSurprised: 0.32, oh: 0.20 }, blush: 0.14, head: [-0.02, 0, 0.07], dur: rand(1.4, 2.1) },
            { expr: { mouthDown: 0.26, mouthPucker: 0.20, browInnerUp: 0.18 }, blush: 0.18, head: [0.02, 0, -0.05], dur: rand(1.5, 2.2) },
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

    const speakFactor = 1 - 0.7 * this.mouthOpen;
    const out = {};
    const microExpr = this._micro?.expr;
    for (const n of this.all) {
      if (n === 'cheekBlush') { out[n] = blushShow; continue; }
      const baseTgt = this.target[n] ?? 0;
      const microAdd = microExpr ? (microExpr[n] ?? 0) : 0;
      const tgt = clamp(baseTgt + microAdd, 0, 1);
      const c = this.cur[n] ?? 0;
      // Expresiones binarias de ojos 3D (eyeXD/Heart/Star/Spiral) entran limpias sin quedar a medias
      const isBinaryEye = n === 'eyeXD' || n === 'eyeHeart' || n === 'eyeStar' || n === 'eyeSpiral';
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

    // Mostrar overlay >< cuando eyeXD está activo en modelos VRoid sin Fcl_EYE_XD
    if (this.eyeOverlays.eyeXD) {
      this.eyeOverlays.eyeXD.visible = (out.eyeXD ?? 0) >= 0.45;
    }

    // No parpadear encima de eyeXD ni eyeJoy (^^ ya cierra los ojos con arco feliz); respetar blink de recetas (p. ej. sleepy)
    const suppressAutoBlink = (out.eyeXD ?? 0) >= 0.45 || (out.eyeJoy ?? 0) > 0.55;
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
