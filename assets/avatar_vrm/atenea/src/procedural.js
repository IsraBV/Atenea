import * as THREE from 'three';
import { rand, damp, makeNoise } from './util.js';

// Movimiento procedural: postura, peso corporal (contrapposto), respiración,
// micro-movimiento, mirada, cabeceo, gestos suaves de brazos al hablar y
// desplazamiento autónomo por todo el espacio visible.
// Trabaja sobre los huesos NORMALIZADOS del VRM (reposo = T-pose, rotación identidad).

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
    if (this.b.leftUpperArm) this.b.leftUpperArm.rotation.order = 'ZYX';
    if (this.b.rightUpperArm) this.b.rightUpperArm.rotation.order = 'ZYX';

    this.fingers = [];
    for (const side of ['left', 'right']) {
      const sign = side === 'left' ? -1 : 1; // dirección de curvatura en Z
      for (const f of FINGERS) {
        const variation = rand(0.75, 1.25); // cada dedo un poco distinto
        for (const [seg, amt] of SEGS) {
          const node = h.getNormalizedBoneNode(`${side}${f}${seg}`);
          if (node) this.fingers.push({ node, sign, amt: amt * variation * (f === 'Index' ? 0.7 : f === 'Little' ? 1.2 : 1) });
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

    // Desplazamiento autónomo suave por todo el espacio (protegiendo SpringBones)
    this.roam = {
      x: 0, z: 0, vx: 0, vz: 0, yaw: 0,
      targetX: 0, targetZ: 0,
      waitTimer: 2.6,
      walkPhase: 0,
      wasSpeaking: false,
    };
  }

  forceGaze(mode, seconds = 3) {
    this.override = { mode, t: seconds };
  }

  _getSpaceBounds(camera, camDist) {
    if (!camera) return { minX: -0.55, maxX: 0.55, minZ: -0.45, maxZ: 0.28 };
    const vFov = THREE.MathUtils.degToRad(camera.fov);
    const halfH = Math.tan(vFov * 0.5) * camDist;
    const halfW = halfH * camera.aspect;
    const maxX = Math.max(0.32, halfW * 0.66);
    return { minX: -maxX, maxX, minZ: -0.46, maxZ: 0.28 };
  }

  _pickDestination(camera, camDist, preferFront = false) {
    const b = this._getSpaceBounds(camera, camDist);
    if (preferFront) {
      this.roam.targetX = rand(-b.maxX * 0.48, b.maxX * 0.48);
      this.roam.targetZ = rand(0.05, 0.22);
      return;
    }
    let nx = this.roam.x, nz = this.roam.z;
    for (let i = 0; i < 6; i++) {
      nx = rand(b.minX, b.maxX);
      nz = rand(b.minZ, b.maxZ);
      if (Math.hypot(nx - this.roam.x, nz - this.roam.z) > Math.min(0.45, b.maxX * 0.52)) break;
    }
    this.roam.targetX = nx;
    this.roam.targetZ = nz;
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

  update(dt, t, S, mouthOpen, ctx = {}) {
    const c = this.cfg, b = this.b, n = this.n;
    const { camera = null, camDist = 2.05, stateName = 'idle', gestureMask = 0 } = ctx;
    this._gaze(dt, S);

    // Desplazamiento autónomo suave por todo el espacio
    let walkWeight = 0;
    const roamSpeed = c.roamSpeed ?? 0.42;
    if (roamSpeed > 0.01) {
      const bounds = this._getSpaceBounds(camera, camDist);
      this.roam.targetX = Math.max(bounds.minX, Math.min(bounds.maxX, this.roam.targetX));
      this.roam.targetZ = Math.max(bounds.minZ, Math.min(bounds.maxZ, this.roam.targetZ));

      const isSpeaking = stateName === 'speaking';
      if (isSpeaking && !this.roam.wasSpeaking) {
        if (this.roam.z < -0.15 || Math.abs(this.roam.x) > bounds.maxX * 0.72) {
          this._pickDestination(camera, camDist, true);
          this.roam.waitTimer = 0;
        }
      }
      this.roam.wasSpeaking = isSpeaking;

      const dx = this.roam.targetX - this.roam.x;
      const dz = this.roam.targetZ - this.roam.z;
      const dist = Math.hypot(dx, dz);
      const maxSpd = roamSpeed * (isSpeaking ? 0.75 : stateName === 'thinking' ? 0.7 : 1.0);

      if (dist > 0.035) {
        const spd = Math.min(maxSpd, dist * 2.1);
        this.roam.vx = damp(this.roam.vx, (dx / dist) * spd, 4.2, dt);
        this.roam.vz = damp(this.roam.vz, (dz / dist) * spd, 4.2, dt);
      } else {
        this.roam.vx = damp(this.roam.vx, 0, 5.5, dt);
        this.roam.vz = damp(this.roam.vz, 0, 5.5, dt);
        this.roam.waitTimer -= dt;
        if (this.roam.waitTimer <= 0) {
          this._pickDestination(camera, camDist, isSpeaking && Math.random() < 0.65);
          this.roam.waitTimer = rand(3.2, 7.0);
        }
      }

      this.roam.x = Math.max(bounds.minX, Math.min(bounds.maxX, this.roam.x + this.roam.vx * dt));
      this.roam.z = Math.max(bounds.minZ, Math.min(bounds.maxZ, this.roam.z + this.roam.vz * dt));
      const speed = Math.hypot(this.roam.vx, this.roam.vz);
      walkWeight = Math.min(1, speed / 0.26);
      this.roam.walkPhase += dt * (2.5 + speed * 11.0);

      const stepBob = Math.abs(Math.sin(this.roam.walkPhase)) * 0.020 * walkWeight;
      this.vrm.scene.position.x = this.roam.x;
      this.vrm.scene.position.z = this.roam.z;
      this.vrm.scene.position.y = damp(this.vrm.scene.position.y, stepBob, 9.0, dt);

      const travelYaw = Math.atan2(this.roam.vx, Math.max(0.2, this.roam.vz + 0.45)) * 0.78;
      const idleYaw = Math.atan2(-this.roam.x * 0.52, Math.max(0.6, camDist - this.roam.z));
      const targetYaw = idleYaw * (1 - walkWeight * 0.75) + travelYaw * (walkWeight * 0.75);
      this.roam.yaw = damp(this.roam.yaw, targetYaw, 3.8, dt);
      this.vrm.scene.rotation.y = this.roam.yaw;
    }

    this.speakGain = damp(this.speakGain, mouthOpen > 0.03 ? 1.4 : 1, 3, dt);
    const na0 = c.noiseAmp;
    const na = na0 * this.speakGain;
    const A = c.breathAmp;
    const br = Math.sin(t * Math.PI * 2 * c.breathHz);

    // Peso corporal (contrapposto): cada 10-22 s pasa el peso de una pierna a la otra
    this.tShift -= dt;
    if (this.tShift <= 0) { this.shiftTarget = (Math.random() < 0.5 ? -1 : 1) * rand(0.5, 1); this.tShift = rand(10, 22); }
    this.shift = damp(this.shift, this.shiftTarget, 0.8, dt);
    const sh = this.shift * c.stance * (1 - walkWeight);

    // Cadera, columna y pecho
    b.hips.rotation.set(
      0,
      n[0](t) * 0.012 * na0 + 0.04 * sh + Math.cos(this.roam.walkPhase) * 0.055 * walkWeight,
      -0.04 * sh + n[1](t) * 0.010 * na0 + Math.sin(this.roam.walkPhase) * 0.038 * walkWeight,
    );
    b.spine.rotation.set(-br * 0.004 * A + walkWeight * 0.025, n[2](t) * 0.010 * na0, 0.03 * sh - n[1](t) * 0.008 * na0);
    b.chest.rotation.set(-br * 0.014 * A, -Math.cos(this.roam.walkPhase) * 0.032 * walkWeight, 0.02 * sh);
    b.upperChest?.rotation.set(-br * 0.010 * A, 0, 0);

    // Hombros relajados (un poco caídos) + respiración
    b.leftShoulder.rotation.set(0, 0, -0.05 + br * 0.008 * A);
    b.rightShoulder.rotation.set(0, 0, 0.05 - br * 0.008 * A);

    // Piernas: contrapposto en reposo mezclado suavemente con ciclo de caminata al desplazarse
    const uL = Math.max(0, this.shift) * c.stance * (1 - walkWeight);
    const uR = Math.max(0, -this.shift) * c.stance * (1 - walkWeight);
    const walkSwing = Math.sin(this.roam.walkPhase) * 0.25 * walkWeight;
    const walkKneeL = Math.max(0, -Math.cos(this.roam.walkPhase)) * 0.34 * walkWeight;
    const walkKneeR = Math.max(0, Math.cos(this.roam.walkPhase)) * 0.34 * walkWeight;
    const legs = (side, un, sgn, wSw, wKn) => {
      const ux = -(0.02 + 0.08 * un) * (1 - walkWeight) + wSw;
      const lx = (0.03 + 0.14 * un) * (1 - walkWeight) + wKn;
      b[`${side}UpperLeg`].rotation.set(ux, 0.07 * sgn * c.stance * (1 - walkWeight), (0.03 * sgn) * c.stance * (1 - walkWeight) + 0.04 * sh);
      b[`${side}LowerLeg`].rotation.set(lx, 0, 0);
      b[`${side}Foot`].rotation.set(-(ux + lx) * (1 - walkWeight * 0.6), 0, 0);
    };
    legs('left', uL, 1, walkSwing, walkKneeL);
    legs('right', uR, -1, -walkSwing, walkKneeR);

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
    const pitch = -this.head.y + n[3](t) * 0.026 * na + this.nodSpeech + this.listenNod;
    const yaw = this.head.x + n[4](t) * 0.026 * na;
    const roll = this.tiltCur - 0.03 * sh + n[5](t) * 0.010 * na;
    b.head.rotation.set(pitch * 0.6, yaw * 0.6, roll * 0.6);
    b.neck.rotation.set(pitch * 0.4, yaw * 0.4, roll * 0.4);

    // Brazos: relajados, con codo flexionado y asimetría. Al hablar se animan suavemente.
    this.gest = damp(this.gest, mouthOpen > 0.03 ? 1 : 0, 2.5, dt);
    const g = this.gest * c.gestureAmp;
    if (gestureMask < 0.95) {
      const walkArm = Math.sin(this.roam.walkPhase) * 0.16 * walkWeight;
      const arm = (side, sgn, k, ph, wArm) => {
        const w = 0.5 + 0.5 * n[ph](t * 0.7);          // 0..1 lento
        const w2 = 0.5 + 0.5 * n[ph + 1](t * 0.9);
        const drop = c.armDrop - g * 0.10 * w2 + n[ph + 2](t) * 0.012 * na0;
        const fwd = c.armFwd + g * 0.14 * w + wArm;
        const elbow = c.elbow * k + g * (0.25 + 0.35 * w);
        b[`${side}UpperArm`].rotation.set(n[ph + 3](t) * 0.03 * na0, -sgn * fwd, -sgn * drop);
        b[`${side}LowerArm`].rotation.set(0, -sgn * elbow, 0);
        b[`${side}Hand`]?.rotation.set(n[ph + 2](t * 1.3) * 0.05 * na0, 0, sgn * (-0.04 - 0.08 * g * w2));
      };
      arm('left', 1, 0.9, 6, -walkArm);
      arm('right', -1, 1.15, 8, walkArm);
    }

    const open = 1 - 0.35 * this.gest; // las manos se abren un poco al gesticular
    for (const f of this.fingers) f.node.rotation.z = f.sign * f.amt * c.fingerCurl * open;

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
