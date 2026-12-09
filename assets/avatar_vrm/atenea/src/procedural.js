import * as THREE from 'three';
import { rand, damp, makeNoise, lerp, clamp, Spring } from './util.js';

// Movimiento procedural: postura, peso corporal (contrapposto), respiración,
// micro-movimiento, mirada, cabeceo, gestos suaves de brazos al hablar y
// desplazamiento autónomo por todo el espacio visible.
// Trabaja sobre los huesos NORMALIZADOS del VRM (reposo = T-pose, rotación identidad).

const FINGERS = ['Index', 'Middle', 'Ring', 'Little'];
const SEGS = [['Proximal', 0.25], ['Intermediate', 0.35], ['Distal', 0.2]];
// Curvatura escalonada (índice más recto, meñique más cerrado) y abanico de los dedos
const FINGER_CURL = { Index: 0.72, Middle: 1.0, Ring: 1.12, Little: 1.25 };
const FINGER_SPREAD = { Index: 0.07, Middle: 0.015, Ring: -0.035, Little: -0.09 };
// Parámetros por brazo (radianes):
//  drop  = bajar desde la T-pose   fwd  = llevar adelante   elbow = flexión del codo
//  twist = giro del húmero          lift = elevar hombro
//  roll  = pronación/supinación (palma arriba)  flex = flexión de muñeca  dev = desviación lateral
const ARM_KEYS = ['drop', 'fwd', 'elbow', 'twist', 'lift', 'roll', 'flex', 'dev'];
const WRIST_KEYS = new Set(['roll', 'flex', 'dev']);
const BONES = [
  'hips', 'spine', 'chest', 'upperChest', 'neck', 'head',
  'leftShoulder', 'rightShoulder', 'leftUpperArm', 'rightUpperArm', 'leftLowerArm', 'rightLowerArm',
  'leftHand', 'rightHand',
  'leftUpperLeg', 'rightUpperLeg', 'leftLowerLeg', 'rightLowerLeg', 'leftFoot', 'rightFoot',
  'leftToes', 'rightToes',
];

/** Curva gaussiana en fase circular [0, 2π) para eventos biomecánicos de la marcha. */
function phaseBell(phase, center, width) {
  let d = ((phase - center + Math.PI) % (Math.PI * 2) + Math.PI * 2) % (Math.PI * 2) - Math.PI;
  const r = d / width;
  return Math.exp(-r * r);
}

export class Procedural {
  constructor(vrm, scene, cfg) {
    this.vrm = vrm;
    this.cfg = cfg;
    const h = vrm.humanoid;
    this.b = {};
    for (const n of BONES) this.b[n] = h.getNormalizedBoneNode(n);
    // Brazos: primero giro propio, luego adelante/atrás, al final bajar (orden ZYX)

    for (const side of ['left', 'right']) {
      const ua = this.b[`${side}UpperArm`];
      if (ua) ua.rotation.order = 'ZYX';
    }

    this.fingers = [];
    this.thumbs = [];
    for (const side of ['left', 'right']) {
      const sign = side === 'left' ? -1 : 1; // dirección de curvatura en Z
      const key = side === 'left' ? 'l' : 'r';
      for (const f of FINGERS) {
        const variation = rand(0.9, 1.1); // cada dedo un poco distinto
        const phase = rand(0, 100);
        for (const [seg, amt] of SEGS) {
          const node = h.getNormalizedBoneNode(`${side}${f}${seg}`);
          if (node) this.fingers.push({ node, sign, key, f, seg, phase, amt: amt * variation * FINGER_CURL[f] });
        }
      }
      for (const seg of ['Metacarpal', 'Proximal', 'Distal']) {
        const node = h.getNormalizedBoneNode(`${side}Thumb${seg}`);
        if (node) this.thumbs.push({ node, sign, key, seg });
      }
    }

    this.n = Array.from({ length: 24 }, makeNoise);

    // Resortes por parámetro de brazo: dan inercia, rebote y retraso de la muñeca.
    const rest = this._restArm(cfg, 1);
    this.springs = {};
    for (const k of ['l', 'r']) {
      this.springs[k] = {};
      for (const p of ARM_KEYS) {
        const [f, z] = WRIST_KEYS.has(p) ? [1.7, 0.6] : p === 'elbow' ? [2.3, 0.62] : [2.0, 0.72];
        this.springs[k][p] = new Spring(rest[p], f, z);
      }
    }
    this.armOut = { l: { ...rest }, r: { ...rest } };
    this.handOpen = { l: 0, r: 0 };
    this.handPoint = { l: 0, r: 0 };
    this.headBeat = new Spring(0, 3, 0.5);
    this.beat = { armed: true, cool: 0 };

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

  /** Postura de reposo relajada: codo suelto, brazo separado del abrigo, palmas hacia los muslos. */
  _restArm(c, k) {
    return {
      drop: c.armDrop, fwd: c.armFwd, elbow: c.elbow * k, twist: 0, lift: 0,
      roll: 0.02, flex: 0.1, dev: 0.04,
    };
  }

  forceGaze(mode, seconds = 3) {
    this.override = { mode, t: seconds };
  }

  _getSpaceBounds(camera, camDist) {
    if (!camera) return { minX: -0.55, maxX: 0.55, minZ: -0.25, maxZ: 0.22 };
    const vFov = THREE.MathUtils.degToRad(camera.fov);
    const halfH = Math.tan(vFov * 0.5) * camDist;
    const halfW = halfH * camera.aspect;
    const maxX = Math.max(0.32, halfW * 0.62);
    return { minX: -maxX, maxX, minZ: -0.22, maxZ: 0.22 };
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

  _gaze(dt, S, mouse = {}) {
    const mode = this.override.t > 0 ? this.override.mode : S.gaze;
    this.override.t -= dt;
    if (mode !== this.lastMode) { this.lastMode = mode; this.tGaze = 0; this.glancing = false; }
    this.tGaze -= dt;
    if (this.tGaze <= 0) this._pick(mode, S);

    this.tMicro -= dt;
    if (this.tMicro <= 0) { this.micro = { x: rand(-0.03, 0.03), y: rand(-0.02, 0.02) }; this.tMicro = rand(0.4, 2.5); }

    // Seguimiento interactivo al cursor del usuario cuando se mueve (ojos primero, cabeza sigue)
    const gx = mouse.active ? mouse.x * 0.36 : this.goal.x;
    const gy = mouse.active ? -mouse.y * 0.22 : this.goal.y;

    this.eye.x = damp(this.eye.x, gx + this.micro.x, 22, dt);
    this.eye.y = damp(this.eye.y, gy + this.micro.y, 22, dt);
    this.head.x = damp(this.head.x, gx * S.headFollow, 4.5, dt);
    this.head.y = damp(this.head.y, gy * S.headFollow, 4.5, dt);
  }

  /** Golpes de énfasis (beats) sincronizados con los picos de la voz. */
  _beats(dt, mouthOpen, speaking) {
    const bt = this.beat;
    bt.cool -= dt;
    if (mouthOpen < 0.28) bt.armed = true;
    if (!speaking || !bt.armed || mouthOpen < 0.5 || bt.cool > 0) return;
    bt.armed = false;
    bt.cool = rand(0.35, 0.75);
    if (Math.random() > 0.7) return;
    const amp = this.cfg.gestureAmp * this.gest;
    const k = Math.random() < 0.7 ? 'r' : 'l'; // mano dominante: derecha
    const s = this.springs[k];
    s.elbow.kick(-1.5 * amp);  // golpe descendente del antebrazo
    s.flex.kick(1.6 * amp);    // la muñeca acompaña con retraso
    s.fwd.kick(0.5 * amp);
    this.headBeat.kick(0.45 * amp);
  }

  /** Calcula los parámetros de cada brazo: reposo -> espacio de gesto al hablar -> gesto discreto -> resortes. */
  _arms(dt, t, mouthOpen, gw, gp, walkWeight, wp) {
    const c = this.cfg, n = this.n, na0 = c.noiseAmp;
    const talkW = clamp(this.gest * c.gestureAmp, 0, 1.4);
    for (const [k, kE, nb, dom, walkPh] of [['l', 0.9, 15, 0.65, wp + Math.PI], ['r', 1.1, 19, 1.0, wp]]) {
      const rest = this._restArm(c, kE);
      // Variación lenta y asimétrica en reposo (nunca queda congelada)
      rest.drop += n[nb](t * 0.4) * 0.03 * na0;
      rest.fwd += n[nb + 1](t * 0.45) * 0.035 * na0;
      rest.elbow += n[nb + 2](t * 0.5) * 0.06 * na0;
      rest.flex += n[nb + 3](t * 0.6) * 0.06 * na0;

      // "Espacio de gesto" al hablar: manos a la altura de la cintura, palmas hacia arriba/adentro.
      const w = 0.5 + 0.5 * n[nb](t * 0.85);
      const w2 = 0.5 + 0.5 * n[nb + 1](t * 1.05);
      const talk = {
        drop: 1.2 - 0.08 * w * dom,
        fwd: 0.12 + 0.22 * w * dom,
        elbow: 0.7 + 0.65 * w * dom,
        twist: 0,
        lift: 0.02 * dom,
        roll: 0.35 + 0.5 * w2 * dom,
        flex: -0.04 + 0.1 * n[nb + 3](t * 1.3),
        dev: 0.06 + 0.06 * w,
      };

      const gk = gp?.[k];
      const gwk = gk ? gw * (gk.w ?? 1) : 0;
      const out = this.armOut[k];
      for (const p of ARM_KEYS) {
        let v = lerp(rest[p], talk[p], talkW);
        if (gk && gk[p] !== undefined) v = lerp(v, gk[p], gwk);
        out[p] = this.springs[k][p].step(v, dt);
      }
      // Capas directas (no pasan por el resorte): saludo con la mano y balanceo al caminar
      if (gk?.add) for (const p in gk.add) out[p] += gk.add[p] * gwk;
      const swing = Math.cos(walkPh) * 0.28 * walkWeight;
      out.fwd = out.fwd * (1 - walkWeight * 0.6) + swing;
      out.drop -= Math.abs(swing) * 0.08;
      out.elbow = clamp(out.elbow + Math.max(0, swing) * 0.85, 0.03, 2.5);
      out.dev += Math.cos(walkPh - 0.45) * 0.12 * walkWeight;

      this.handOpen[k] = damp(this.handOpen[k], clamp(0.45 * talkW + (gk?.open ?? 0) * gwk, 0, 1), 6, dt);
      this.handPoint[k] = damp(this.handPoint[k], (gk?.point ?? 0) * gwk, 8, dt);
    }
    return this.armOut;
  }

  /** Dedos con curvatura escalonada, abanico, pulgar y micro-movimiento propio. */
  _fingers(t) {
    const c = this.cfg, n = this.n;
    for (const f of this.fingers) {
      const open = this.handOpen[f.key], point = this.handPoint[f.key];
      let curl = c.fingerCurl * (1 - 0.55 * open) * (1 + 0.12 * n[23](t * 0.4 + f.phase));
      if (point > 0.001) curl = lerp(curl, f.f === 'Index' ? 0.05 : 4.0 * c.fingerCurl, point);
      f.node.rotation.z = f.sign * f.amt * curl;
      if (f.seg === 'Proximal') f.node.rotation.y = f.sign * FINGER_SPREAD[f.f] * (1 + 0.8 * open) * (1 - point);
    }
    for (const th of this.thumbs) {
      const open = this.handOpen[th.key], point = this.handPoint[th.key];
      const tc = c.fingerCurl * (1 - 0.5 * open) + point * 0.8;
      const s = th.sign;
      if (th.seg === 'Metacarpal') th.node.rotation.set(0, -s * 0.22 * tc, s * 0.08 * tc);
      else if (th.seg === 'Proximal') th.node.rotation.set(0, -s * 0.1 * tc, s * 0.22 * tc);
      else th.node.rotation.set(0, 0, s * 0.28 * tc);
    }
  }

  update(dt, t, S, mouthOpen, ctx = {}) {
    const c = this.cfg, b = this.b, n = this.n;
    const {
      camera = null, camDist = 1.72, stateName = 'idle',
      mouseX = 0, mouseY = 0, mouseActive = false, gesture = null,
    } = ctx;
    this._gaze(dt, S, { x: mouseX, y: mouseY, active: mouseActive });

    // Desplazamiento opcional (0 = quieta y centrada en postura contrapposto)
    let walkWeight = 0;
    const roamSpeed = c.roamSpeed ?? 0;
    if (roamSpeed <= 0.01) {
      this.roam.x = damp(this.roam.x, 0, 5, dt);
      this.roam.z = damp(this.roam.z, 0, 5, dt);
      this.roam.yaw = damp(this.roam.yaw, 0, 5, dt);
      this.vrm.scene.position.set(this.roam.x, damp(this.vrm.scene.position.y, 0, 8, dt), this.roam.z);
      this.vrm.scene.rotation.y = this.roam.yaw;
    } else {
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
      const maxSpd = roamSpeed * (isSpeaking ? 0.65 : stateName === 'thinking' ? 0.65 : 1.0);

      // Orientación elegante en 3/4 (hasta ±48°) para no dar la espalda a cámara
      const desiredTravelYaw = dist > 0.06
        ? Math.max(-0.85, Math.min(0.85, Math.atan2(dx, Math.max(0.28, dz + 0.45))))
        : 0;
      const idleYaw = Math.atan2(-this.roam.x * 0.42, Math.max(0.9, camDist - this.roam.z));
      const yawErr = dist > 0.05 ? Math.abs(desiredTravelYaw - this.roam.yaw) : 0;
      const turnBrake = Math.max(0.35, 1 - yawErr * 0.55);

      if (dist > 0.04) {
        const spd = Math.min(maxSpd, dist * 1.6) * turnBrake;
        this.roam.vx = damp(this.roam.vx, (dx / dist) * spd, 4.0, dt);
        this.roam.vz = damp(this.roam.vz, (dz / dist) * spd, 4.0, dt);
      } else {
        this.roam.vx = damp(this.roam.vx, 0, 5.5, dt);
        this.roam.vz = damp(this.roam.vz, 0, 5.5, dt);
        this.roam.waitTimer -= dt;
        if (this.roam.waitTimer <= 0) {
          this._pickDestination(camera, camDist, isSpeaking && Math.random() < 0.65);
          this.roam.waitTimer = rand(4.5, 9.0);
        }
      }

      this.roam.x = Math.max(bounds.minX, Math.min(bounds.maxX, this.roam.x + this.roam.vx * dt));
      this.roam.z = Math.max(bounds.minZ, Math.min(bounds.maxZ, this.roam.z + this.roam.vz * dt));
      const speed = Math.hypot(this.roam.vx, this.roam.vz);
      walkWeight = Math.min(1, speed / 0.18);

      // Fase de zancada sincronizada a la velocidad real (stride ≈ 0.52 m por ciclo completo)
      const strideLen = 0.52;
      this.roam.walkPhase = (this.roam.walkPhase + dt * (speed / strideLen) * Math.PI * 2) % (Math.PI * 2);

      // Bob vertical biomecánico: más bajo en contacto de talón (0, π), más alto en apoyo medio (π/2, 3π/2)
      const stepBob = (-0.5 * Math.cos(this.roam.walkPhase * 2) + 0.5) * 0.022 * walkWeight;
      this.vrm.scene.position.x = this.roam.x;
      this.vrm.scene.position.z = this.roam.z;
      this.vrm.scene.position.y = damp(this.vrm.scene.position.y, stepBob - 0.010 * walkWeight, 12.0, dt);

      const targetYaw = dist > 0.05
        ? idleYaw * (1 - walkWeight) + desiredTravelYaw * walkWeight
        : idleYaw;
      this.roam.yaw = damp(this.roam.yaw, targetYaw, 4.5, dt);
      this.vrm.scene.rotation.y = this.roam.yaw;
    }

    this.speakGain = damp(this.speakGain, mouthOpen > 0.03 ? 1.4 : 1, 3, dt);
    const na0 = c.noiseAmp;
    const na = na0 * this.speakGain;
    const A = c.breathAmp;
    const br = Math.sin(t * Math.PI * 2 * c.breathHz);

    // Peso corporal (contrapposto): cada 6-14 s pasa el peso de una pierna a la otra
    this.tShift -= dt;
    if (this.tShift <= 0) { this.shiftTarget = (Math.random() < 0.5 ? -1 : 1) * rand(0.5, 1); this.tShift = rand(6, 14); }
    this.shift = damp(this.shift, this.shiftTarget, 0.9, dt);
    const sh = this.shift * c.stance * (1 - walkWeight);
    const wp = this.roam.walkPhase;

    // Inclinación atenta hacia el usuario al hablar o escuchar
    const engage = stateName === 'speaking' ? 1.0 : stateName === 'listening' ? 0.65 : 0.0;
    const speakLean = damp(this._lean || 0, engage * 0.035, 3.5, dt);
    this._lean = speakLean;

    // Gestos discretos (gestures.js) y brazos al hablar: se calculan antes del torso
    // para que pecho y hombros acompañen al brazo activo.
    this.gest = damp(this.gest, (stateName === 'speaking' || mouthOpen > 0.03) ? 1 : 0, 2.4, dt);
    const gw = gesture?.w ?? 0;
    const gp = gesture?.pose ?? null;
    this._beats(dt, mouthOpen, stateName === 'speaking');
    const arms = this._arms(dt, t, mouthOpen, gw, gp, walkWeight, wp);
    const reach = (arms.r.fwd - arms.l.fwd);
    const gChest = gp ? gw : 0;

    // Curva S pélvica natural + balanceo lento del cuerpo + interacción de torso al hablar
    const hipTwist = Math.cos(wp) * 0.085 * walkWeight;
    const hipList = -Math.sin(wp) * 0.052 * walkWeight;
    const talkSway = this.gest * 0.04 * n[7](t * 0.85);
    const sway = n[12](t * 0.35) * 0.022 * na0; // vaivén lateral muy lento
    b.hips.rotation.set(
      0.025 * walkWeight + n[13](t * 0.5) * 0.01 * na0,
      n[0](t * 0.6) * 0.03 * na0 + 0.04 * sh + hipTwist + talkSway * 0.6,
      -0.04 * sh + n[1](t * 0.6) * 0.02 * na0 + sway + hipList,
    );
    b.spine.rotation.set(
      -br * 0.006 * A + 0.03 * walkWeight + speakLean + n[14](t * 0.5) * 0.012 * na0,
      n[2](t * 0.7) * 0.02 * na0 - hipTwist * 0.45 + talkSway + reach * 0.04,
      0.03 * sh - n[1](t * 0.6) * 0.012 * na0 - sway * 0.7 - hipList * 0.55 + this.gest * 0.022 * n[8](t * 0.7),
    );
    b.chest.rotation.set(
      -br * 0.022 * A + speakLean * 0.6 + (gp?.chestPitch ?? 0) * gChest,
      -hipTwist * 0.65 + talkSway * 0.8 + reach * 0.05 + (gp?.chestYaw ?? 0) * gChest,
      0.02 * sh - sway * 0.4 - hipList * 0.45 + (gp?.chestRoll ?? 0) * gChest,
    );
    b.upperChest?.rotation.set(-br * 0.016 * A + mouthOpen * 0.018, -hipTwist * 0.30 + reach * 0.03, 0);

    // Hombros: respiración, énfasis al hablar y elevación/protracción cuando el brazo sube o va al frente
    const shTalk = mouthOpen * 0.014 * this.gest;
    for (const [side, k, sgn, wph] of [['left', 'l', 1, wp], ['right', 'r', -1, wp]]) {
      const a = arms[k];
      const autoLift = Math.max(0, 1.05 - a.drop) * 0.28;
      const protract = Math.max(0, a.fwd) * 0.12;
      b[`${side}Shoulder`].rotation.set(
        0,
        -sgn * (protract + Math.cos(wph) * 0.04 * walkWeight),
        sgn * (-0.06 + br * 0.018 * A + shTalk + a.lift + autoLift),
      );
    }

    // Piernas: curva biomecánica real (Winter's gait) con doble flexión de rodilla y despegue de dedos
    // En VRM normalizado: UpperLeg.x < 0 = muslo adelante; LowerLeg.x > 0 = rodilla flexionada atrás
    const uL = Math.max(0, this.shift) * c.stance * (1 - walkWeight);
    const uR = Math.max(0, -this.shift) * c.stance * (1 - walkWeight);
    const legWalk = (phase) => {
      // Muslo: adelante en contacto de talón (0), empuje firme hacia atrás en despegue (π)
      const thigh = (-0.34 * Math.cos(phase) - 0.05 * Math.cos(2 * phase - 0.35) - 0.03) * walkWeight;
      // Rodilla: ligera absorción tras contacto (0.45 rad) + flexión amplia al avanzar la pierna (4.05 rad)
      const knee = (0.06 + 0.14 * phaseBell(phase, 0.45, 0.48) + 0.72 * phaseBell(phase, 4.05, 0.78)) * walkWeight;
      // Tobillo: talón al apoyar (0), plano en apoyo, extensión al despegar (3.1 rad)
      const ankle = (-0.10 * phaseBell(phase, 0.05, 0.40) + 0.24 * phaseBell(phase, 3.05, 0.55) - (thigh + knee) * 0.35) * walkWeight;
      // Dedos del pie: se flexionan al despegar del suelo
      const toes = -0.32 * phaseBell(phase, 2.85, 0.55) * walkWeight;
      return { thigh, knee, ankle, toes };
    };
    const wL = legWalk(wp);
    const wR = legWalk((wp + Math.PI) % (Math.PI * 2));
    const legs = (side, un, sgn, wl) => {
      const ux = -(0.02 + 0.08 * un) * (1 - walkWeight) + wl.thigh;
      const lx = (0.03 + 0.14 * un) * (1 - walkWeight) + wl.knee;
      const fx = -(ux + lx) * (1 - walkWeight) + wl.ankle;
      b[`${side}UpperLeg`].rotation.set(ux, 0.06 * sgn * c.stance * (1 - walkWeight), (0.025 * sgn) * c.stance * (1 - walkWeight) + 0.04 * sh);
      b[`${side}LowerLeg`].rotation.set(lx, 0, 0);
      b[`${side}Foot`].rotation.set(fx, 0, 0);
      b[`${side}Toes`]?.rotation.set(wl.toes, 0, 0);
    };
    legs('left', uL, 1, wL);
    legs('right', uR, -1, wR);

    // Cabeceo: leve acople con la boca + asentimientos cortos sólo en los golpes de énfasis
    this.nodSpeech = damp(this.nodSpeech, mouthOpen * 0.014, 8, dt);
    const hb = this.headBeat.step(0, dt);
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
    this.tiltCur = damp(this.tiltCur, (S.tilt ?? 0) + this.gest * 0.055 * n[9](t * 0.6), 3, dt);

    // Cabeza y cuello (60% / 40%), compensando la inclinación de la cadera
    const pitch = -this.head.y + n[3](t) * 0.034 * na + this.nodSpeech + this.listenNod + hb + (gp?.headPitch ?? 0) * gw;
    const yaw = this.head.x + n[4](t) * 0.034 * na + (gp?.headYaw ?? 0) * gw;
    const roll = this.tiltCur - 0.03 * sh + n[5](t) * 0.016 * na + (gp?.headRoll ?? 0) * gw;
    b.head.rotation.set(pitch * 0.6, yaw * 0.6, roll * 0.6);
    b.neck.rotation.set(pitch * 0.4, yaw * 0.4, roll * 0.4);

    // Brazos: un único escritor por hueso (sin peleas entre capas => sin saltos)
    for (const [side, k, sgn, nb] of [['left', 'l', 1, 15], ['right', 'r', -1, 19]]) {
      const a = arms[k];
      b[`${side}UpperArm`].rotation.set(-sgn * a.twist + n[nb + 3](t * 0.7) * 0.03 * na0, -sgn * a.fwd, -sgn * a.drop);
      b[`${side}LowerArm`].rotation.set(0, -sgn * a.elbow, 0);
      // roll = giro del antebrazo (los huesos LowerArm_Twist lo reparten por restricción)
      b[`${side}Hand`]?.rotation.set(-sgn * a.roll, -sgn * a.dev, -sgn * a.flex);
    }

    this._fingers(t);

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
