import * as THREE from 'three';
import { rand, damp, makeNoise } from './util.js';

// Movimiento procedural: postura, peso corporal, respiración, micro-movimiento, mirada,
// cabeceo y gestos suaves de brazos al hablar.
// Trabaja sobre los huesos NORMALIZADOS del VRM (reposo = T-pose, rotación identidad).
// Cuando agregues clips de animación (fase 4), esto pasa a aplicarse encima de ellos.

const FINGERS = ['Index', 'Middle', 'Ring', 'Little'];
const SEGS = [['Proximal', 0.25], ['Intermediate', 0.35], ['Distal', 0.2]];
const BONES = [
  'hips', 'spine', 'chest', 'upperChest', 'neck', 'head',
  'leftShoulder', 'rightShoulder', 'leftUpperArm', 'rightUpperArm', 'leftLowerArm', 'rightLowerArm',
  'leftHand', 'rightHand',
  'leftUpperLeg', 'rightUpperLeg', 'leftLowerLeg', 'rightLowerLeg', 'leftFoot', 'rightFoot',
];

export class Procedural {
  constructor(vrm, scene, cfg) {
    this.vrm = vrm;
    this.cfg = cfg;
    const h = vrm.humanoid;
    this.b = {};
    for (const n of BONES) this.b[n] = h.getNormalizedBoneNode(n);
    // Brazos: primero giro propio, luego adelante/atrás, al final bajar (orden ZYX)
    this.b.leftUpperArm.rotation.order = 'ZYX';
    this.b.rightUpperArm.rotation.order = 'ZYX';

    this.fingers = [];
    for (const side of ['left', 'right']) {
      const sign = side === 'left' ? -1 : 1; // dirección de curvatura en Z
      for (const f of FINGERS) {
        const variation = rand(0.75, 1.25); // cada dedo un poco distinto
        for (const [seg, amt] of SEGS) {
          const node = h.getNormalizedBoneNode(`${side}${f}${seg}`);
          if (node) this.fingers.push({ node, sign, side, fi: FINGERS.indexOf(f), amt: amt * variation * (f === 'Index' ? 0.7 : f === 'Little' ? 1.2 : 1) });
        }
      }
    }

    this.n = Array.from({ length: 12 }, makeNoise);

    // Mirada: los ojos siguen a este objeto (VRM lookAt)
    this.gazeTarget = new THREE.Object3D();
    scene.add(this.gazeTarget);
    if (vrm.lookAt) vrm.lookAt.target = this.gazeTarget;
    this._headPos = new THREE.Vector3();

    this.goal = { x: 0, y: 0 };
    this.eye = { x: 0, y: 0 };
    this.head = { x: 0, y: 0 };
    this.micro = { x: 0, y: 0 };
    this.tGaze = 0;
    this.tMicro = 0;
    this.glancing = false;
    this.lastMode = null;
    this.override = { mode: null, t: 0 };
    this.onGazeShift = null;

    this.tiltCur = 0;
    this.nodSpeech = 0;
    this.nodT = -1;
    this.nodTimer = rand(3, 6);
    this.listenNod = 0;
    this.speakGain = 1;

    this.shift = 0;               // peso corporal: -1 (pierna izq.) .. 1 (pierna der.)
    this.shiftTarget = 0.6;
    this.tShift = rand(8, 14);
    this.gest = 0;                // gestos de brazos al hablar (0..1)
  }

  forceGaze(mode, seconds = 3) {
    this.override = { mode, t: seconds };
  }

  _pick(mode, S) {
    const prev = { ...this.goal };
    switch (mode) {
      case 'camera':
        this.goal = { x: 0, y: 0 };
        this.tGaze = rand(2, 4);
        break;
      case 'away':
        this.goal = { x: S.awayX ?? 0.4, y: S.awayY ?? 0.25 };
        this.tGaze = rand(2, 4);
        break;
      case 'camera_drift':
        if (this.glancing) { this.goal = { x: 0, y: 0 }; this.tGaze = rand(3, 6); this.glancing = false; }
        else { this.goal = { x: rand(-0.25, 0.25), y: rand(-0.1, 0.2) }; this.tGaze = rand(0.6, 1.2); this.glancing = true; }
        break;
      case 'wander':
      default:
        this.goal = { x: rand(-0.3, 0.3), y: rand(-0.15, 0.2) };
        this.tGaze = rand(2, 5);
    }
    if (Math.hypot(this.goal.x - prev.x, this.goal.y - prev.y) > 0.12) this.onGazeShift?.();
  }

  _gaze(dt, S) {
    const mode = this.override.t > 0 ? this.override.mode : S.gaze;
    this.override.t -= dt;
    if (mode !== this.lastMode) { this.lastMode = mode; this.tGaze = 0; this.glancing = false; }
    this.tGaze -= dt;
    if (this.tGaze <= 0) this._pick(mode, S);

    this.tMicro -= dt;
    if (this.tMicro <= 0) { this.micro = { x: rand(-0.03, 0.03), y: rand(-0.02, 0.02) }; this.tMicro = rand(0.4, 2.5); }

    // Los ojos se mueven rápido (sacadas) y la cabeza los sigue más lento y a medias
    this.eye.x = damp(this.eye.x, this.goal.x + this.micro.x, 22, dt);
    this.eye.y = damp(this.eye.y, this.goal.y + this.micro.y, 22, dt);
    this.head.x = damp(this.head.x, this.goal.x * S.headFollow, 4, dt);
    this.head.y = damp(this.head.y, this.goal.y * S.headFollow, 4, dt);
  }

  // gp = salida de Gestures.update() (capas de brazos, cabeza, torso, hombros) · bias = sesgo de cabeza de la emoción [p,y,r]
  update(dt, t, S, mouthOpen, gp = null, bias = [0, 0, 0]) {
    const c = this.cfg, b = this.b, n = this.n;
    this._gaze(dt, S);

    this.speakGain = damp(this.speakGain, mouthOpen > 0.03 ? 1.4 : 1, 3, dt);
    const na0 = c.noiseAmp;
    const na = na0 * this.speakGain;
    const A = c.breathAmp;
    const br = Math.sin(t * Math.PI * 2 * c.breathHz);

    // Peso corporal (contrapposto): cada 10-22 s pasa el peso de una pierna a la otra
    this.tShift -= dt;
    if (this.tShift <= 0) { this.shiftTarget = (Math.random() < 0.5 ? -1 : 1) * rand(0.5, 1); this.tShift = rand(10, 22); }
    this.shift = damp(this.shift, this.shiftTarget, 0.8, dt);
    const sh = this.shift * c.stance;

    // Cadera, columna y pecho
    b.hips.rotation.set(0, n[0](t) * 0.012 * na0 + 0.04 * sh, -0.04 * sh + n[1](t) * 0.010 * na0);
    b.spine.rotation.set(-br * 0.004 * A, n[2](t) * 0.010 * na0, 0.03 * sh - n[1](t) * 0.008 * na0);
    b.chest.rotation.set(-br * 0.014 * A, 0, 0.02 * sh);
    b.upperChest?.rotation.set(-br * 0.010 * A, 0, 0);
    if (gp) { // torso de los gestos: se reparte entre columna, pecho y parte alta
      const share = [0.4, 0.35, 0.25];
      [b.spine, b.chest, b.upperChest].forEach((bn, i) => {
        if (!bn) return;
        bn.rotation.x += gp.torso[0] * share[i]; bn.rotation.y += gp.torso[1] * share[i]; bn.rotation.z += gp.torso[2] * share[i];
      });
    }

    // Hombros relajados (un poco caídos) + respiración
    const shz = (side, base) => {
      let v = base;
      for (const L of gp?.arms[side] ?? []) v += (L.shz - v) * L.w;           // hombro de cada gesto
      return v + (gp ? (side === 'left' ? gp.shrug : -gp.shrug) : 0);         // encogerse de hombros (ambos suben)
    };
    b.leftShoulder.rotation.set(0, 0, shz('left', -0.05 + br * 0.008 * A));
    b.rightShoulder.rotation.set(0, 0, shz('right', 0.05 - br * 0.008 * A));

    // Piernas: la pierna sin peso se adelanta y flexiona; pies ligeramente hacia afuera
    const uL = Math.max(0, this.shift) * c.stance;   // izquierda descargada
    const uR = Math.max(0, -this.shift) * c.stance;  // derecha descargada
    const legs = (side, un, sgn) => {
      const ux = -(0.02 + 0.08 * un), lx = 0.03 + 0.14 * un;
      b[`${side}UpperLeg`].rotation.set(ux, 0.07 * sgn * c.stance, (0.03 * sgn) * c.stance + 0.04 * sh);
      b[`${side}LowerLeg`].rotation.set(lx, 0, 0);
      b[`${side}Foot`].rotation.set(-(ux + lx), 0, 0);
    };
    legs('left', uL, 1);
    legs('right', uR, -1);

    // Cabeceo al hablar y asentimientos al escuchar
    this.nodSpeech = damp(this.nodSpeech, mouthOpen * 0.03, 10, dt);
    if (S.nod) {
      this.nodTimer -= dt;
      if (this.nodTimer <= 0) { this.nodT = 0; this.nodTimer = rand(4, 8); }
    }
    if (this.nodT >= 0) {
      this.nodT += dt;
      const p = this.nodT / 0.7;
      if (p >= 1) { this.nodT = -1; this.listenNod = 0; }
      else this.listenNod = Math.sin(Math.PI * p) * 0.06;
    }
    this.tiltCur = damp(this.tiltCur, S.tilt ?? 0, 3, dt);

    // Cabeza y cuello (60% / 40%), compensando la inclinación de la cadera
    const gh = gp ? gp.head : [0, 0, 0];
    const pitch = -this.head.y + n[3](t) * 0.026 * na + this.nodSpeech + this.listenNod + bias[0] + gh[0];
    const yaw = this.head.x + n[4](t) * 0.026 * na + bias[1] + gh[1];
    const roll = this.tiltCur - 0.03 * sh + n[5](t) * 0.010 * na + bias[2] + gh[2];
    b.head.rotation.set(pitch * 0.6, yaw * 0.6, roll * 0.6);
    b.neck.rotation.set(pitch * 0.4, yaw * 0.4, roll * 0.4);

    // Brazos: relajados, con codo flexionado y asimetría. Al hablar se animan suavemente.
    this.gest = damp(this.gest, mouthOpen > 0.03 ? 1 : 0, 2.5, dt);
    const g = this.gest * c.gestureAmp;
    const arm = (side, sgn, k, ph) => {
      const w = 0.5 + 0.5 * n[ph](t * 0.7);          // 0..1 lento
      const w2 = 0.5 + 0.5 * n[ph + 1](t * 0.9);
      const drop = c.armDrop - g * 0.10 * w2 + n[ph + 2](t) * 0.012 * na0;
      const fwd = c.armFwd + g * 0.14 * w;
      const elbow = c.elbow * k + g * (0.25 + 0.35 * w);
      let up = [n[ph + 3](t) * 0.03 * na0, -sgn * fwd, -sgn * drop];
      let lo = [0, -sgn * elbow, 0];
      let ha = [n[ph + 2](t * 1.3) * 0.05 * na0, 0, sgn * (-0.04 - 0.08 * g * w2)];
      for (const L of gp?.arms[side] ?? []) { // cada gesto activo en este brazo se mezcla encima, en orden de llegada
        const mix = (a, tgt) => a.map((v, i) => v + (tgt[i] - v) * L.w);
        up = mix(up, L.u); lo = mix(lo, L.l); ha = mix(ha, L.h);
      }
      b[`${side}UpperArm`].rotation.set(...up);
      b[`${side}LowerArm`].rotation.set(...lo);
      b[`${side}Hand`].rotation.set(...ha);
    };
    arm('left', 1, 0.9, 6);
    arm('right', -1, 1.15, 8);

    const open = 1 - 0.35 * this.gest; // las manos se abren un poco al gesticular
    for (const f of this.fingers) {
      let k = c.fingerCurl * open;                                    // curvatura de reposo
      for (const L of gp?.arms[f.side] ?? []) k += (L.curl[f.fi] - k) * L.w; // los gestos abren o cierran la mano
      f.node.rotation.z = f.sign * f.amt * k;
    }

    // Objetivo de la mirada (los ojos lo siguen en vrm.update)
    b.head.getWorldPosition(this._headPos);
    const ex = this.eye.x, ey = this.eye.y, d = 2;
    this.gazeTarget.position.set(
      this._headPos.x + Math.sin(ex) * Math.cos(ey) * d,
      this._headPos.y + 0.06 + Math.sin(ey) * d,
      this._headPos.z + Math.cos(ex) * Math.cos(ey) * d,
    );
  }
}
