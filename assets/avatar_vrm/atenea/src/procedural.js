import * as THREE from 'three';
import { rand, damp, makeNoise } from './util.js';

// Interpolación periódica Catmull-Rom sobre u ∈ [0, 1) para curvas biomecánicas reales de marcha
// (Winter/Perry gait kinematics: doble pico de rodilla, rockers de tobillo, cadera asimétrica).
function samplePeriodic(keys, u) {
  const n = keys.length;
  const t = ((u % 1) + 1) % 1;
  let i = 0;
  while (i < n - 1 && t >= keys[i + 1][0]) i++;
  const k0 = keys[(i - 1 + n) % n];
  const k1 = keys[i];
  const k2 = keys[(i + 1) % n];
  const k3 = keys[(i + 2) % n];
  const t1 = k1[0];
  const t2 = i + 1 < n ? k2[0] : k2[0] + 1;
  const span = Math.max(1e-5, t2 - t1);
  const s = (t - t1) / span;
  const s2 = s * s, s3 = s2 * s;
  // Catmull-Rom suave (tensión 0.5)
  const v0 = k0[1], v1 = k1[1], v2 = k2[1], v3 = k3[1];
  return 0.5 * (
    (2 * v1) +
    (-v0 + v2) * s +
    (2 * v0 - 5 * v1 + 4 * v2 - v3) * s2 +
    (-v0 + 3 * v1 - 3 * v2 + v3) * s3
  );
}

function smoothstep(a, b, x) {
  const u = Math.max(0, Math.min(1, (x - a) / Math.max(1e-5, b - a)));
  return u * u * (3 - 2 * u);
}

// Curvas biomecánicas de marcha femenina natural (en radianes, u=0: contacto talón -> u=0.52: despegue -> u=1: contacto)
// GAIT_FOOT_WORLD_X define el ángulo del pie en ESPACIO MUNDO (0 = planta 100% plana sobre la barra de tareas):
//   u=0.00 (heel strike): -0.14 rad (talón entra suave)
//   u=0.08..0.44 (apoyo): 0.00 rad (pie 100% plano y firme en la barra, sin flotar ni inclinarse)
//   u=0.52..0.58 (push-off): +0.16 rad (despegue suave sin clavar la punta debajo del pie de apoyo)
//   u=0.66..0.90 (swing): -0.07 rad (punta ligeramente arriba para despegar limpio sobre la barra sin arrastrar)
const GAIT_HIP_X = [
  [0.00, -0.34], [0.12, -0.22], [0.30, 0.02], [0.48, 0.21], [0.60, 0.10], [0.74, -0.22], [0.88, -0.36],
];
const GAIT_KNEE_X = [
  [0.00, 0.08], [0.12, 0.20], [0.32, 0.06], [0.48, 0.14], [0.60, 0.48], [0.72, 0.80], [0.86, 0.34], [0.95, 0.08],
];
const GAIT_FOOT_WORLD_X = [
  [0.00, -0.13], [0.08, 0.00], [0.26, 0.00], [0.44, 0.00], [0.54, 0.16], [0.64, 0.06], [0.76, -0.08], [0.90, -0.08],
];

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
  'leftToes', 'rightToes',
];

export class Procedural {
  constructor(vrm, scene, cfg, camera = null) {
    this.vrm = vrm;
    this.cfg = cfg;
    this.camera = camera;
    const h = vrm.humanoid;
    this.b = {};
    for (const n of BONES) this.b[n] = h.getNormalizedBoneNode(n);
    // Brazos: primero giro propio, luego adelante/atrás, al final bajar (orden ZYX)
    this.b.leftUpperArm.rotation.order = 'ZYX';
    this.b.rightUpperArm.rotation.order = 'ZYX';

    this.fingers = [];
    this.thumbs = [];
    for (const side of ['left', 'right']) {
      const sign = side === 'left' ? -1 : 1; // dirección de curvatura en Z
      for (const f of FINGERS) {
        const variation = rand(0.75, 1.25); // cada dedo un poco distinto
        for (const [seg, amt] of SEGS) {
          const node = h.getNormalizedBoneNode(`${side}${f}${seg}`);
          if (node) this.fingers.push({ node, sign, side, fi: FINGERS.indexOf(f), amt: amt * variation * (f === 'Index' ? 0.7 : f === 'Little' ? 1.2 : 1) });
        }
      }
      // Pulgares (dedos gordos): normalmente recogidos cerca de la palma, abiertos al apoyar manos al acostarse
      const tm = h.getNormalizedBoneNode(`${side}ThumbMetacarpal`);
      const tp = h.getNormalizedBoneNode(`${side}ThumbProximal`);
      const td = h.getNormalizedBoneNode(`${side}ThumbDistal`);
      if (tm || tp || td) this.thumbs.push({ side, sgn: side === 'left' ? 1 : -1, tm, tp, td });
    }

    this.n = Array.from({ length: 12 }, makeNoise);

    // Mirada: los ojos siguen a este objeto (VRM lookAt)
    this.gazeTarget = new THREE.Object3D();
    scene.add(this.gazeTarget);
    if (vrm.lookAt) vrm.lookAt.target = this.gazeTarget;
    this._headPos = new THREE.Vector3();
    this._headQuat = new THREE.Quaternion();
    this._headFwd = new THREE.Vector3();
    this._toCam = new THREE.Vector3();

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

    // --- Kyndred-style additions ---
    this.hipsRestX = this.b.hips?.position?.x ?? 0;
    this.hipsRestY = this.b.hips?.position?.y ?? 0;
    this.fallActive = false;
    this.fallVelocity = 0;
    this.fallGravity = 12.0;
    this.fallOffset = 0;
    this.lookAtTarget = null;
    this.lookAtDuration = 0;
    this.lookAtTimer = 0;
    this.attention = { x: 0, y: 0, t: 0, headGain: 0.82 };
    this.stateBlend = {};
    this._springPos = {};
    this._springVel = {};
    this._addEuler = new THREE.Euler(0, 0, 0, 'XYZ');
    this._addQuat = new THREE.Quaternion();
    this._slerpMap = new Map();
    this.lieProg = 0; // 0 = de pie -> half-kneel -> mano der -> mano izq -> 4 puntos -> codos -> 1.0 boca abajo pataleando
    this.lieRestTimer = 0; // tiempo acostada -> tras unos segundos recarga la cabeza en los brazos con Z z z
    this.lieNap = 0;       // 0 = despierta pataleando, 1 = cabeza suavemente recargada en sus brazos durmiendo
    this.walkPhase = 0;
    this.moveSpeedPx = 0;
    this.speedControlled = false;
    this.lastMovePing = 0;
    this.widgetHeightPx = 460;
    this.grabVelX = 0;
    this.grabSwingCur = 0;
    // Física de gravedad para la caída natural de los brazos y absorción de impacto según altura
    this.armAirPos = 0;   // 1 = brazos arriba en el aire, 0 = caídos relajados a los costados
    this.armAirVel = 0;
    this.armWristLag = 0;
    this.fallSpeedNorm = 0;
    this.landImpact = 0.35;  // 0.15 (caída baja) .. 1.0 (caída desde arriba de la pantalla)
    this.landPulse = 0;      // curva rápida de absorción de impacto -> recuperación suave
    this.landPulseVel = 0;
    this.landHoldT = 0;      // pausa breve abajo en caídas altas antes de incorporarse despacio
    // Micro-animaciones emocionales: temblor (enojo/susto) y saltito de alegría
    this.emotionMotion = null;
    this.hopT = -1;
    this.hopAmp = 0.065;
  }

  setEmotionMotion(motion) {
    this.emotionMotion = motion || null;
    if (motion === 'hop') this.triggerHop(0.065);
  }

  triggerHop(amp = 0.065) {
    this.hopT = 0;
    this.hopAmp = amp;
  }

  setMoveSpeed(pxPerSec = 0, widgetHeightPx = 460) {
    this.speedControlled = true;
    const spd = Math.max(0, Number(pxPerSec) || 0);
    this.moveSpeedPx = spd;
    this.lastMovePing = spd > 6.0 ? performance.now() : 0;
    if (Number.isFinite(widgetHeightPx) && widgetHeightPx > 100) {
      this.widgetHeightPx = widgetHeightPx;
    }
  }

  setGrabVelocity(vx = 0) {
    this.grabVelX = Math.max(-1.0, Math.min(1.0, Number(vx) || 0));
  }

  setFallSpeed(normSpeed = 0) {
    this.fallSpeedNorm = Math.max(0, Math.min(1, Number(normSpeed) || 0));
  }

  triggerLandImpact(intensity = 0.4) {
    const imp = Math.max(0.15, Math.min(1.0, Number(intensity) || 0.4));
    this.landImpact = imp;
    this.landPulse = Math.max(this.landPulse, imp * 0.48);
    this.landPulseVel = 7.6 * imp; // compresión rápida al tocar el piso
    this.landHoldT = 0.06 + 0.36 * imp * imp; // en caídas altas se queda un instante abajo absorbiendo el golpe
    this.fallSpeedNorm = 0;
  }

  forceGaze(mode, seconds = 3) {
    this.override = { mode, t: seconds };
  }

  setAttentionTarget(yaw, pitch, duration = 0.6, headGain = 0.82) {
    this.attention.x = Math.max(-0.88, Math.min(0.88, Number(yaw) || 0));
    this.attention.y = Math.max(-0.48, Math.min(0.48, Number(pitch) || 0));
    this.attention.t = Math.max(0.1, Number(duration) || 0.6);
    this.attention.headGain = Math.max(0.4, Math.min(0.95, Number(headGain) || 0.82));
  }

  // Look at world position (for doze face user, perch, etc)
  lookAt(worldPos, duration = 1.0) {
    this.lookAtTarget = worldPos.clone();
    this.lookAtDuration = Math.max(0.1, duration);
    this.lookAtTimer = 0;
  }

  // Start fall physics (ledge drop) — positive Y is UP in Three.js, never sinks below hipsRestY
  startFall(liftPx = 80, gravity = 9.8) {
    this.fallActive = true;
    this.fallOffset = 0.02;
    this.fallVelocity = Math.min(2.2, Math.max(0.4, Math.abs(liftPx) / 140.0));
    this.fallGravity = Math.max(4.0, Math.abs(gravity));
  }

  _updateFall(dt) {
    if (!this.fallActive) return;
    this.fallVelocity -= this.fallGravity * dt;
    this.fallOffset += this.fallVelocity * dt;
    if (this.fallOffset <= 0) {
      this.fallOffset = 0;
      this.fallVelocity = 0;
      this.fallActive = false;
    }
    if (this.b.hips) {
      this.b.hips.position.y = this.hipsRestY + this.fallOffset;
    }
  }

  _updateLookAt(dt) {
    if (!this.lookAtTarget) return;
    this.lookAtTimer += dt;
    const progress = Math.min(1, this.lookAtTimer / this.lookAtDuration);
    // Smooth transition to look at target
    if (this.gazeTarget) {
      this.gazeTarget.position.lerp(this.lookAtTarget, Math.min(1, progress * 2));
    }
    if (progress >= 1) {
      this.lookAtTarget = null;
    }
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
    if (this.attention.t > 0) {
      this.attention.t -= dt;
      this.eye.x = damp(this.eye.x, this.attention.x, 18, dt);
      this.eye.y = damp(this.eye.y, this.attention.y, 18, dt);
      this.head.x = damp(this.head.x, this.attention.x * this.attention.headGain, 7.5, dt);
      this.head.y = damp(this.head.y, this.attention.y * this.attention.headGain, 7.5, dt);
      return;
    }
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

    // --- Movimiento y estados estilo Kyndred ---
    const posture = S.posture || 'stand';
    // Seguro estricto anti-caminar-en-el-sitio: si la ventana no reportó avance real en los últimos 650 ms, NO caminar
    const recentMove = !this.speedControlled || ((performance.now() - this.lastMovePing) < 650 && this.moveSpeedPx > 5.0);
    const isMoving = S.moving === true && recentMove;
    const walkSpeed = S.walkSpeed ?? 1.0;
    const blend = (key, target, rate = 6) => {
      const cur = this.stateBlend[key] ?? 0;
      const next = damp(cur, target, rate, dt);
      this.stateBlend[key] = next;
      return next;
    };
    // Resorte amortiguado de 2.º orden (peso físico, leve anticipación y asentamiento suave)
    const springBlend = (key, target, omega = 6.4, zeta = 0.88) => {
      let x = this._springPos[key] ?? 0;
      let v = this._springVel[key] ?? 0;
      const acc = omega * omega * (target - x) - 2 * zeta * omega * v;
      v += acc * dt;
      x += v * dt;
      if (Math.abs(target - x) < 0.001 && Math.abs(v) < 0.002) { x = target; v = 0; }
      this._springPos[key] = x;
      this._springVel[key] = v;
      return Math.max(0, Math.min(1.06, x));
    };
    const wMove = springBlend('move', isMoving ? 1 : 0, 7.2, 0.94);
    const noLie = 1 - smoothstep(0.02, 0.14, this.lieProg); // nunca mezclar piernas de sentada/estirar mientras se está levantando de acostada
    const wSitLedge = springBlend('sitLedge', (posture === 'sit_ledge' || posture === 'perch' || posture === 'ledge') ? 1 : 0, 5.4, 0.92) * noLie;
    const wSitFloor = springBlend('sitFloor', posture === 'sit_taskbar' ? 1 : 0, 5.0, 0.90) * noLie;
    const wSitCrossed = springBlend('sitCrossed', posture === 'sit_crossed' ? 1 : 0, 4.8, 0.90) * noLie;
    // Overlapping action: torso y brazos asientan ~120ms después que cadera/piernas
    const wSitCrossedTorso = springBlend('sitCrossedTorso', posture === 'sit_crossed' ? 1 : 0, 4.2, 0.92) * noLie;
    const wSitCrossedArms = springBlend('sitCrossedArms', posture === 'sit_crossed' ? 1 : 0, 3.8, 0.94) * noLie;
    const wSitKnees = springBlend('sitKnees', posture === 'sit_knees' ? 1 : 0, 4.8, 0.90) * noLie;
    const wSitKneesTorso = springBlend('sitKneesTorso', posture === 'sit_knees' ? 1 : 0, 4.2, 0.92) * noLie;
    const wSitKneesArms = springBlend('sitKneesArms', posture === 'sit_knees' ? 1 : 0, 3.7, 0.94) * noLie;
    const wSitChill = springBlend('sitChill', posture === 'sit_chill' ? 1 : 0, 4.6, 0.90) * noLie;
    const wSway = springBlend('idleSway', posture === 'idle_sway' ? 1 : 0, 4.0, 0.94) * noLie;
    const wGrab = blend('grab', posture === 'grabbed' ? 1 : 0, 10);
    const wHeli = blend('heli', posture === 'helicopter' ? 1 : 0, 7.5);
    const wDoze = springBlend('doze', posture === 'doze' ? 1 : 0, 3.2, 0.96) * noLie;
    const wFall = blend('fall', posture === 'fall' ? 1 : 0, 9.5);
    const landRate = posture === 'landing' ? 14 : Math.max(2.2, 9.5 - 7.2 * this.landImpact);
    const wLand = blend('land', posture === 'landing' ? 1 : 0, landRate);
    const wStretch = springBlend('stretch', posture === 'stretch' ? 1 : 0, 4.8, 0.90) * noLie;
    const wPat = springBlend('pat', posture === 'pat' ? 1 : 0, 6.2, 0.92);

    // Física de gravedad para brazos tras caer/aterrizar: en el aire suben, al soltar/aterrizar caen por gravedad
    // con aceleración natural, leve rebote suave al costado y retardo de muñeca (follow-through).
    const airArmTarget = Math.min(1, wGrab + wFall + wHeli);
    if (airArmTarget > 0.15) {
      this.armAirPos = damp(this.armAirPos, airArmTarget, 11, dt);
      this.armAirVel = 0;
    } else if (this.armAirPos > 0.001 || Math.abs(this.armAirVel) > 0.001) {
      // Resorte sub-amortiguado con gravedad: acelera hacia 0 y frena suavemente con mínimo balanceo natural
      const kSpring = 34.0;
      const cDamp = 9.2;
      const accel = -kSpring * this.armAirPos - cDamp * this.armAirVel;
      this.armAirVel += accel * dt;
      this.armAirPos += this.armAirVel * dt;
      if (this.armAirPos < -0.07) { this.armAirPos = -0.07; this.armAirVel *= -0.25; }
      if (Math.abs(this.armAirPos) < 0.002 && Math.abs(this.armAirVel) < 0.005) {
        this.armAirPos = 0; this.armAirVel = 0;
      }
    }
    this.armWristLag = damp(this.armWristLag, Math.max(-0.45, Math.min(0.45, -this.armAirVel * 0.16)), 14, dt);

    // Curva de compresión por impacto al aterrizar: baja rápido con el golpe, pausa breve abajo y sube LENTO si la caída fue alta
    if (posture !== 'fall') {
      this.fallSpeedNorm = damp(this.fallSpeedNorm, 0, 10, dt);
    }
    if (this.landPulse > 0.001 || Math.abs(this.landPulseVel) > 0.001) {
      if (this.landPulseVel > 0) {
        // Fase de bajada (absorción del golpe)
        const accDown = -16.0 * this.landPulse - 8.5 * this.landPulseVel;
        this.landPulseVel += accDown * dt;
        this.landPulse = Math.max(0, Math.min(1.12, this.landPulse + this.landPulseVel * dt));
      } else if (this.landHoldT > 0) {
        // Breve pausa abajo sintiendo el peso antes de levantarse
        this.landHoldT -= dt;
        this.landPulseVel = 0;
      } else {
        // Fase de levantamiento: mucho más lenta y controlada en caídas máximas
        const riseRate = Math.max(1.8, 7.2 - 5.2 * this.landImpact);
        this.landPulse = damp(this.landPulse, 0, riseRate, dt);
        this.landPulseVel = 0;
        if (this.landPulse < 0.004) this.landPulse = 0;
      }
    }
    const wLandImp = Math.max(wLand * this.landImpact, this.landPulse);

    // Secuencia lenta con GRAVEDAD, CAMBIOS DE PESO Y BRAZOS UNO POR UNO (~3.6 s bajar / ~3.6 s subir en reversa):
    //   1) 0.00-0.18 (lieSquat): peso a ambos pies, baja suave en cuclillas
    //   2) 0.14-0.32 (lieKneelR): baja PRIMERA rodilla (derecha) a la barra con transferencia de peso
    //   3) 0.28-0.46 (liePlantR): torso inclina hacia la derecha y mete PRIMER brazo (mano derecha) apoyando palma EN la barra
    //   4) 0.42-0.58 (lieKneelL): recoge SEGUNDA rodilla (izquierda) a la barra
    //   5) 0.48-0.64 (liePlantL): mete SEGUNDO brazo (mano izquierda) apoyando palma EN la barra -> 4 puntos sólidos
    //   6) 0.60-0.76 (lieElbowR): baja PRIMER codo (derecho) con peso inclinando el torso a la derecha
    //   7) 0.72-0.88 (lieElbowL + lieProne): baja SEGUNDO codo (izquierdo) y asienta cadera/muslos boca abajo
    //   8) 0.84-1.00 (lieChinR -> lieChinL + lieSettle): sube mano derecha, luego izquierda y empieza pataleo alternado
    // Cuando PostureTransitionController controla el cambio de postura (ej. acostarse/levantarse),
    // sincronizar lieProg externamente en vez de avanzar en paralelo para evitar doble movimiento.
    const inAir = posture === 'grabbed' || posture === 'fall' || posture === 'helicopter';
    if (!this.transitionActive) {
      const lieTarget = posture === 'lie_down' ? 1 : 0;
      const lieStep = inAir ? (dt / 0.16) : (lieTarget > this.lieProg ? (dt / 3.20) : (dt / 2.40));
      if (this.lieProg < lieTarget) this.lieProg = Math.min(lieTarget, this.lieProg + lieStep);
      else if (this.lieProg > lieTarget) this.lieProg = Math.max(lieTarget, this.lieProg - lieStep);
    }
    const airCancel = Math.max(0, 1 - Math.min(1, wGrab + wFall + wHeli));
    const lp = this.lieProg;
    const lieSquat    = smoothstep(0.00, 0.18, lp) * (1 - smoothstep(0.22, 0.42, lp)) * airCancel;
    const lieKneelR   = smoothstep(0.14, 0.32, lp) * airCancel; // 1ra rodilla (derecha)
    const liePlantR   = smoothstep(0.28, 0.46, lp) * (1 - smoothstep(0.62, 0.76, lp)) * airCancel; // 1ra mano (derecha) en la barra
    const lieKneelL   = smoothstep(0.42, 0.58, lp) * airCancel; // 2da rodilla (izquierda)
    const liePlantL   = smoothstep(0.48, 0.64, lp) * (1 - smoothstep(0.74, 0.88, lp)) * airCancel; // 2da mano (izquierda) en la barra
    const lieElbowR   = smoothstep(0.60, 0.76, lp) * (1 - smoothstep(0.84, 0.94, lp)) * airCancel; // 1er codo (derecho) baja primero
    const lieElbowL   = smoothstep(0.72, 0.88, lp) * (1 - smoothstep(0.89, 0.98, lp)) * airCancel; // 2do codo (izquierdo) baja después
    const lieProne    = smoothstep(0.64, 0.88, lp) * airCancel; // cadera y muslos bajan por gravedad boca abajo
    const lieChinR    = smoothstep(0.84, 0.94, lp) * airCancel; // 1ra mano sube a la mejilla
    const lieChinL    = smoothstep(0.89, 0.99, lp) * airCancel; // 2da mano sube a la mejilla
    const lieSettle   = smoothstep(0.90, 1.00, lp) * airCancel; // pataleo relajado boca abajo
    // Tras ~2.6s acostada tranquila (sin cursor/click llamándola), recarga suavemente su cabeza sobre los brazos y se queda dormidita (Z z z)
    if (posture === 'lie_down' && !this.transitionActive && lp > 0.96 && airCancel > 0.9 && this.attention.t <= 0.15) {
      this.lieRestTimer += dt;
    } else if (posture === 'lie_down' && !this.transitionActive && lp > 0.96 && this.attention.t > 0.15) {
      this.lieRestTimer = Math.max(0, this.lieRestTimer - dt * 3.0);
    } else {
      this.lieRestTimer = 0;
    }
    const napTarget = (posture === 'lie_down' && !this.transitionActive && this.lieRestTimer >= 2.6) ? 1 : 0;
    this.lieNap = damp(this.lieNap, napTarget, napTarget > 0.5 ? 0.85 : 3.6, dt) * lieSettle;
    const lieNap = smoothstep(0.0, 1.0, this.lieNap);
    const lieAny      = smoothstep(0.00, 0.14, lp) * airCancel;
    const lieAllFours = lieKneelL * (1 - lieProne);
    const liePlantAny = Math.max(liePlantR, liePlantL);
    const wLie = lieAny;
    const wSit = Math.min(1, wSitLedge + wSitFloor + wSitCrossed + wSitKnees + wSitChill);

    // Suavizado de inercia al arrastrar (péndulo estilo Kyndred)
    this.grabVelX = damp(this.grabVelX, 0, 6, dt);
    this.grabSwingCur = damp(this.grabSwingCur, this.grabVelX * 0.42, 10, dt);

    // Cadencia sincronizada EXACTAMENTE a la velocidad real de desplazamiento en pantalla (cero patinaje)
    const strideScale = Math.min(1.15, 0.78 + 0.14 * walkSpeed);
    if (wMove > 0.01 && (!this.speedControlled || this.moveSpeedPx > 4.0)) {
      const stridePx = Math.max(120, this.widgetHeightPx * 0.44 * strideScale);
      const effectiveSpeed = this.speedControlled ? this.moveSpeedPx : (110 * walkSpeed);
      const cadenceHz = Math.max(0.22, Math.min(1.6, effectiveSpeed / stridePx));
      this.walkPhase += dt * Math.PI * 2 * cadenceHz;
    }
    const stepPhase = this.walkPhase;
    const gaitU = ((stepPhase / (Math.PI * 2)) % 1 + 1) % 1; // 0..1 ciclo completo (pie izquierdo apoya en u=0..0.5)

    // --- TRANSFERENCIA DE PESO BIOMECÁNICA REAL ---
    // Curva tipo tanh: el peso se transfiere rápido en doble apoyo (u=0, 0.5) y SE ASIENTA sobre el pie de apoyo
    // durante todo el apoyo monopodal (u=0.15..0.45 izq, u=0.65..0.95 der).
    const weightTransfer = Math.tanh(Math.sin(stepPhase) * 1.95) / Math.tanh(1.95);
    // Hundimiento suave de amortiguación al recibir el peso (u≈0.08, 0.58) + elevación al pasar sobre la pierna (u≈0.28, 0.78)
    const comWave = -Math.cos(stepPhase * 2 - 0.35);
    const comBob = (comWave * 0.018 + 0.004) * strideScale * wMove;
    const lateralShift = weightTransfer * 0.046 * wMove;                     // transferencia lateral clara sobre el pie de apoyo
    const pelvicYaw = Math.cos(stepPhase) * 0.082 * strideScale * wMove;     // pelvis gira hacia la pierna en swing
    const pelvicDrop = -weightTransfer * 0.092 * strideScale * wMove;        // cadera de apoyo sube, cadera libre baja (oblicuidad pélvica)

    // Saltito de alegría y temblor de enojo/susto
    let hopY = 0;
    if (this.hopT >= 0) {
      this.hopT += dt;
      const dur = 0.42;
      if (this.hopT >= dur) { this.hopT = -1; }
      else {
        const u = this.hopT / dur;
        hopY = Math.sin(u * Math.PI) * this.hopAmp;
      }
    }
    const isTremble = this.emotionMotion === 'tremble';
    const trembleX = isTremble ? Math.sin(t * 46.0) * 0.0055 : 0;
    const trembleRot = isTremble ? Math.sin(t * 42.0) * 0.018 : 0;

    // Peso corporal (contrapposto vivo y natural): cambia suavemente de lado cada 7-14 s para nunca verse tiesa
    this.tShift -= dt;
    if (this.tShift <= 0) { this.shiftTarget = (Math.random() < 0.5 ? -1 : 1) * rand(0.65, 1.0); this.tShift = rand(7, 14); }
    this.shift = damp(this.shift, this.shiftTarget, 1.1, dt);
    const standFactor = Math.max(0, 1 - wMove - wSit - wLie - wDoze - wGrab - wHeli - wLand);
    const sh = this.shift * c.stance * standFactor * (1 - wSway * 0.72);

    // Balanceo natural de pie (estilo video de referencia: cadera se desliza suave izq<->der con follow-through en torso, cabeza y brazos)
    const swayPh = t * 2.15;
    const swayWave = Math.sin(swayPh) * wSway * standFactor;
    const swayLag1 = Math.sin(swayPh - 0.42) * wSway * standFactor;
    const swayLag2 = Math.sin(swayPh - 0.78) * wSway * standFactor;
    const swayBob  = -Math.abs(Math.sin(swayPh)) * 0.012 * wSway * standFactor;

    // Mantener caderas siempre ancladas a hipsRestY (nunca se hunde bajo el suelo)
    if (b.hips && !this.fallActive) {
      // Descenso con peso real: cuclillas (-0.42) -> rodilla der (-0.50) -> 1ra mano baja pecho (-0.55) -> 4 puntos (-0.58) -> codo der (-0.66) -> boca abajo (-0.72)
      const wKneelOnlyR_H = lieKneelR * (1 - lieKneelL);
      const wOneElbow = lieElbowR * (1 - lieElbowL);
      const lieDrop = -0.42 * lieSquat - 0.50 * wKneelOnlyR_H - 0.05 * liePlantR * (1 - liePlantL) - 0.58 * lieAllFours - 0.08 * wOneElbow - 0.72 * lieProne;
      const sitDrop = -0.26 * wSitLedge - 0.25 * wSitFloor - 0.27 * wSitCrossed - 0.74 * wSitKnees - 0.66 * wSitChill - 0.22 * wDoze + Math.max(-0.74, lieDrop);
      // Amortiguación proporcional a la altura de caída: 0.025m en caída corta hasta 0.26m en sentadilla profunda desde arriba
      const landThighAng = 0.22 + 0.82 * this.landImpact;
      const landKneeAng  = 0.42 + 1.40 * this.landImpact;
      const landGeomDrop = 0.39 * (1 - Math.cos(landThighAng)) + 0.39 * (1 - Math.cos(Math.max(0, landKneeAng - landThighAng)));
      const landSquash = -landGeomDrop * wLandImp;
      const stretchLift = 0.025 * wStretch;
      // En balanceo natural (idle_sway) o contrapposto de pie, la cadera traslada suavemente sobre la pierna de apoyo
      const lieWeightX = -0.07 * (liePlantR - liePlantL) - 0.06 * wOneElbow - 0.08 * lieProne;
      const standShiftX = -sh * 0.024;
      const swayHipX = swayWave * 0.026;
      b.hips.position.x = this.hipsRestX + lateralShift + lieWeightX + standShiftX + swayHipX;
      b.hips.position.y = this.hipsRestY + comBob + swayBob + hopY + sitDrop + landSquash + stretchLift;
    }

    // Fase acumulada suave para piernas/brazos en el aire (evita saltos/temblor cuando cambia la velocidad de caída)
    const airActiveAny = Math.min(1, wGrab + wFall);
    if (airActiveAny > 0.01) {
      const airRate = (3.4 * wGrab + 2.2 * wFall) / Math.max(0.01, wGrab + wFall);
      this.airPhase = (this.airPhase ?? 0) + dt * airRate;
    }

    // Cadera, columna y pecho: en reposo y emociones (como caricia/alegre/temblor), los PIES NO SE MUEVEN (balanceo solo de cintura para arriba!)
    const heliSpin = wHeli > 0.01 ? Math.sin(t * 9.5) * 0.16 * wHeli : 0;
    const grabSwing = wGrab > 0.01 ? (Math.sin(this.airPhase ?? 0) * 0.042 + this.grabSwingCur) * wGrab : 0;
    const patSway = wPat > 0.01 ? Math.sin(t * 4.2) * 0.075 * wPat : 0;
    const dozeLean = 0.12 * wDoze;
    const sitLean = -0.08 * wSitLedge + 0.06 * wSitFloor - 0.06 * wSitCrossedTorso - 0.28 * wSitKneesTorso - 0.22 * wSitChill;
    const sitChillYaw = 0.36 * wSitChill + 0.12 * wSitCrossedTorso;
    const sitChillRoll = -0.05 * wSitChill - 0.04 * wSitCrossedTorso + Math.sin(t * 1.05) * 0.016 * wSitKneesTorso;
    const walkLean = 0.055 * strideScale * wMove;
    const landLean = (0.10 + 0.28 * this.landImpact) * wLandImp;
    const stretchArch = -0.14 * wStretch;

    // Gravedad y cambios de peso marcados al acostarse/levantarse:
    // - Cuando apoya la mano derecha (antes de la izquierda), inclina el torso abajo y a la derecha para llegar al piso real
    // - Cuando baja el codo derecho (antes del izquierdo), el peso cae notablemente hacia el lado derecho
    const wKneelOnlyR_R = lieKneelR * (1 - lieKneelL);
    const wRightArmOnly = liePlantR * (1 - liePlantL);
    const wRightElbowOnly = lieElbowR * (1 - lieElbowL);
    const lieProneX = 0.36 * lieSquat + 0.56 * wKneelOnlyR_R + 0.34 * wRightArmOnly + 1.06 * lieAllFours + 1.44 * lieProne;
    const lieAsymY  = -0.22 * wRightArmOnly - 0.16 * wRightElbowOnly;
    const lieAsymZ  = -0.20 * wRightArmOnly - 0.24 * wRightElbowOnly; // caída real de peso al lado que apoya primero
    const lieBreath = Math.sin(t * (1.35 - 0.35 * lieNap)) * (0.012 - 0.004 * lieNap) * lieSettle;
    const lieSpineFlex = 0.22 * lieSquat + 0.24 * wRightArmOnly + 0.16 * lieAllFours;
    const lieNapRestSpine = 0.16 * lieNap; // relaja espalda plana sobre la barra al dormirse
    const lieNapRestChest = 0.22 * lieNap; // baja suavemente el pecho para apoyar la mejilla sobre los brazos doblados
    const lieNapRestUpper = 0.10 * lieNap;

    // Hips: contrapposto natural femenino (cadera ladeada hacia la pierna de apoyo, cintura viva y curva en S orgánica)
    const hipRollStand = -0.068 * sh - swayWave * 0.052;
    b.hips.rotation.set(
      comBob * 0.35 + sitLean + dozeLean + walkLean * 0.4 + landLean * 0.65 - (0.10 + 0.12 * this.fallSpeedNorm) * wFall + stretchArch * 0.3 + lieProneX + 0.015 * standFactor,
      0.085 * sh + swayWave * 0.055 + pelvicYaw + heliSpin + lieAsymY * 0.35 + sitChillYaw,
      hipRollStand + pelvicDrop + grabSwing + lieAsymZ * 0.45 + sitChillRoll
    );
    // Cintura para arriba (spine, chest, upperChest): compensa contrapposto en S suave, respiración viva y micro-balanceo
    const idleAliveSway = (Math.sin(t * 0.85) * 0.024 + Math.sin(t * 0.39) * 0.014) * standFactor * (1 - wSway * 0.5);
    const idleAliveYaw = Math.sin(t * 0.52) * 0.024 * standFactor;
    const idleBreathPitch = br * 0.015 * A * standFactor;
    const kneesBreath = Math.sin(t * 1.15) * 0.014 * wSitKneesTorso;
    b.spine.rotation.set(
      -br * 0.006 * A - idleBreathPitch * 0.5 + walkLean * 0.35 + dozeLean * 0.6 + landLean * 0.75 + stretchArch * 0.5 + lieSpineFlex - 0.26 * lieProne + lieNapRestSpine - lieBreath - 0.12 * wSitChill + (0.22 + kneesBreath) * wSitKneesTorso + 0.020 * standFactor,
      n[2](t) * 0.018 * na0 + idleAliveYaw - 0.040 * sh - swayLag1 * 0.042 - pelvicYaw * 0.55 + lieAsymY * 0.55 + trembleRot * 0.35 - 0.08 * wSitChill,
      0.062 * sh + idleAliveSway + swayLag1 * 0.055 + n[1](t) * 0.014 * na0 - pelvicDrop * 0.55 + grabSwing * 0.45 + patSway * 0.75 + trembleRot * 0.65 + lieAsymZ * 0.55 + 0.03 * wSitChill
    );
    b.chest.rotation.set(
      -br * 0.020 * A - idleBreathPitch + walkLean * 0.25 + dozeLean * 0.4 + landLean * 0.55 + stretchArch * 0.6 + lieSpineFlex * 0.8 - 0.34 * lieProne + lieNapRestChest - lieBreath - 0.08 * wSitChill + (0.20 + kneesBreath) * wSitKneesTorso,
      -0.045 * sh + idleAliveYaw * 0.7 - swayLag1 * 0.035 - pelvicYaw * 0.65 + lieAsymY * 0.45 + trembleRot * 0.25 - 0.12 * wSitChill,
      0.044 * sh + idleAliveSway * 0.75 + swayLag1 * 0.046 - pelvicDrop * 0.45 + patSway * 0.60 + trembleRot * 0.65 + lieAsymZ * 0.40 + 0.04 * wSitChill
    );
    b.upperChest?.rotation.set(
      -br * 0.014 * A + landLean * 0.25 + stretchArch * 0.3 + 0.10 * lieSquat - 0.22 * lieProne + lieNapRestUpper + 0.06 * wSitKneesTorso,
      -pelvicYaw * 0.35 + lieAsymY * 0.25 - swayLag2 * 0.025,
      -pelvicDrop * 0.22 + swayLag2 * 0.032 + patSway * 0.35 + trembleRot * 0.40
    );
    if (gp) { // torso de los gestos: se reparte entre columna, pecho y parte alta
      const share = [0.4, 0.35, 0.25];
      [b.spine, b.chest, b.upperChest].forEach((bn, i) => {
        if (!bn) return;
        bn.rotation.x += gp.torso[0] * share[i]; bn.rotation.y += gp.torso[1] * share[i]; bn.rotation.z += gp.torso[2] * share[i];
      });
    }

    // Hombros relajados + respiración + balanceo sutil en marcha + estiramiento
    const shz = (side, base) => {
      let v = base;
      for (const L of gp?.arms[side] ?? []) v += (L.shz - v) * L.w;
      return v + (gp ? (side === 'left' ? gp.shrug : -gp.shrug) : 0);
    };
    const shLift = 0.18 * (wGrab + wHeli + wFall) + 0.20 * wStretch;
    const walkShoulder = Math.sin(stepPhase) * 0.028 * wMove;
    // Hombros activos al acostarse/levantarse: protracción hacia adelante al alcanzar la barra y carga de peso al apoyarse
    const lieShL_Y = -0.18 * Math.min(1, liePlantL + lieChinL * 0.7);
    const lieShR_Y =  0.18 * Math.min(1, liePlantR + lieChinR * 0.7);
    const lieShL_Z =  0.12 * Math.min(1, liePlantL + lieElbowL + lieChinL * 0.6);
    const lieShR_Z = -0.12 * Math.min(1, liePlantR + lieElbowR + lieChinR * 0.6);
    // Hombros ligeramente relajados hacia adelante al sentarse en muslos o abrazar rodillas, o hacia atrás en sit_chill
    const wSitLap = Math.min(1, wSitFloor + wDoze + wSitLedge * 0.5);
    const sitShL_Y = -0.11 * wSitLap - 0.20 * wSitKneesArms + 0.14 * wSitChill;
    const sitShR_Y =  0.11 * wSitLap + 0.20 * wSitKneesArms - 0.14 * wSitChill;
    const sitShL_Z = -0.04 * wSitLap + 0.04 * wSitKneesArms - 0.06 * wSitChill + swayLag1 * 0.03;
    const sitShR_Z =  0.04 * wSitLap - 0.04 * wSitKneesArms + 0.06 * wSitChill + swayLag1 * 0.03;
    // Hombros relajados y naturales (sin hundir los brazos hacia la cadera) + respiración + balanceo
    b.leftShoulder.rotation.set(0, -pelvicYaw * 0.25 + lieShL_Y + sitShL_Y - 0.02 * standFactor, shz('left', -0.055 + br * 0.010 * A + shLift - walkShoulder + lieShL_Z + sitShL_Z));
    b.rightShoulder.rotation.set(0, -pelvicYaw * 0.25 + lieShR_Y + sitShR_Y + 0.02 * standFactor, shz('right', 0.055 - br * 0.010 * A - shLift - walkShoulder + lieShR_Z + sitShR_Z));

    // Piernas: contrapposto + marcha biomecánica con doble pico de rodilla + sentada + aterrizaje + pataleo
    const uL = Math.max(0, this.shift) * c.stance * standFactor;
    const uR = Math.max(0, -this.shift) * c.stance * standFactor;
    const wSitAny = Math.min(1, wSit + wDoze);
    const legs = (side, un, sgn, cycleOffset) => {
      const u = (gaitU + cycleOffset) % 1;
      const walkThigh = samplePeriodic(GAIT_HIP_X, u) * strideScale * wMove;
      const walkKnee = Math.max(0, samplePeriodic(GAIT_KNEE_X, u)) * strideScale * wMove;
      const walkFootWorld = samplePeriodic(GAIT_FOOT_WORLD_X, u) * wMove;
      // Mantener separación natural entre botas al cruzarse en mitad del paso (evita que las botas se atraviesen entre sí)
      const walkAdduct = (0.012 * sgn - pelvicDrop * 0.22) * wMove;
      const walkFootYaw = (0.03 * sgn) * wMove;

      // Sentada estilo Kyndred:
      // - En borde de ventana (ledge): piernas colgando y balanceándose libremente
      // - En barra de tareas (sit_taskbar / doze): pies apoyados planos sobre la barra sin hundirse
      const phaseRad = cycleOffset * Math.PI * 2;
      const swingSpeed = wDoze > 0.5 ? 0.8 : 2.3;
      const swingAmp = wDoze > 0.5 ? 0.04 : 0.24;
      const sitSwing = Math.sin(t * swingSpeed + phaseRad) * swingAmp * wSitAny;
      // Pies 100% firmes y tranquilos al sentarse en la barra (sin golpeteo/temblor de tobillos)
      // En sit_chill (pose de la imagen 2): pierna derecha doblada arriba al frente + pierna izquierda estirada en diagonal
      const isLeftLeg = side === 'left';
      const chillSway = Math.sin(t * 1.35) * 0.028 * wSitChill;
      const chillThigh = (isLeftLeg ? -1.34 : -1.92) * wSitChill;
      const chillKnee  = (isLeftLeg ? (0.34 + chillSway) : 1.36) * wSitChill;
      const chillSpread = (isLeftLeg ? 0.30 : -0.14) * wSitChill;
      const chillYaw   = (isLeftLeg ? 0.20 : -0.10) * wSitChill;
      const chillFootPoint = (isLeftLeg ? (0.16 + chillSway * 0.6) : 0.24) * wSitChill;

      // En sit_crossed: muslo derecho RECARGADO suavemente directamente sobre el muslo izquierdo (sin flotar arriba)
      // Ángulo relativo entre muslos ~10° (-1.30 vs -1.46 rad) = contacto físico natural muslo sobre muslo
      const crossFootSway = Math.sin(t * 1.45) * 0.036 * wSitCrossed;
      const crossThigh = (isLeftLeg ? -1.30 : -1.46) * wSitCrossed;
      const crossKnee  = (isLeftLeg ? 1.34 : (1.56 + crossFootSway)) * wSitCrossed;
      const crossSpread = (isLeftLeg ? -0.05 : 0.34) * wSitCrossed;
      const crossYaw   = (isLeftLeg ? 0.03 : -0.18) * wSitCrossed;
      const crossFootPoint = (isLeftLeg ? 0.02 : (0.20 + crossFootSway * 0.55)) * wSitCrossed;

      // En sit_knees (pose exacta del video: sentada plana en el piso con glúteos y suelas al MISMO nivel, rodillas altas pegadas al pecho)
      const kneesThigh = (isLeftLeg ? -2.42 : -2.36) * wSitKnees;
      const kneesKnee  = (isLeftLeg ? 2.04 : 1.98) * wSitKnees;
      const kneesSpread = (isLeftLeg ? 0.04 : -0.04) * wSitKnees;
      const kneesYaw   = (isLeftLeg ? 0.03 : -0.03) * wSitKnees;

      const sitThigh = -1.42 * wSitLedge - 1.38 * wSitFloor - 1.35 * wDoze + chillThigh + crossThigh + kneesThigh;
      const sitKnee = (1.18 + sitSwing) * wSitLedge + 1.38 * wSitFloor + (1.34 + sitSwing * 0.10) * wDoze + chillKnee + crossKnee + kneesKnee;
      const sitSpread = 0.08 * sgn * Math.min(1, wSitLedge + wSitFloor + wDoze) + chillSpread + crossSpread + kneesSpread;

      // Aterrizaje escalado por altura de caída: caída corta = ligera flexión, caída alta = sentadilla profunda absorbiendo impacto
      const landThigh = -(0.22 + 0.82 * this.landImpact) * wLandImp;
      const landKnee = (0.42 + 1.40 * this.landImpact) * wLandImp;

      // Colgando por gravedad al elevarla (balanceo suave) o cayendo (pose natural de caída con resistencia del aire, SIN temblor rápido)
      const airPh = (this.airPhase ?? 0) + phaseRad;
      const grabLegSwing = Math.sin(airPh) * 0.14 * wGrab;
      const fallAirDrift = Math.sin(airPh) * 0.035 * wFall;
      const fallTuck = this.fallSpeedNorm * 0.32 * wFall;
      const kick = (-0.06 * wGrab + grabLegSwing) + (-0.12 - fallTuck + fallAirDrift) * wFall;
      const grabKnee = (0.26 + Math.max(0, Math.sin(airPh - 0.65)) * 0.22) * wGrab
        + (0.34 + fallTuck * 1.12 + Math.max(0, Math.sin(airPh - 0.65)) * 0.05) * wFall;
      const grabFootPoint = (0.30 + Math.sin(airPh - 1.1) * 0.06) * wGrab
        + (0.36 + fallTuck * 0.22) * wFall;
      const heliLegs = Math.sin(t * 7.0 + phaseRad) * 0.18 * wHeli;
      const dragLegRoll = this.grabSwingCur * 0.55 * wGrab;

      // Piernas naturales en 4 etapas (siempre apoyadas sobre la barra, sin levantar un pie al aire):
      // 1) Cuclillas bajas (lieSquat): AMBOS pies apoyados, pie der un paso corto atrás, ambas rodillas dobladas bajando la cadera
      // 2) Rodilla der baja primero (lieKneelR), luego rodilla izq (lieKneelL) -> 4 puntos bajos sobre la barra
      // 3) Se estiran los muslos atrás boca abajo (lieProne) y al final patalean alternadas (lieSettle)
      const isLeft = side === 'left';
      // Al quedarse dormidita (lieNap) el pataleo se calma suavemente hasta reposar
      const lieKick = Math.sin(t * 2.4 + (isLeft ? 0 : Math.PI)) * 0.28 * lieSettle * (1 - lieNap * 0.92);
      const wKneelOnlyR = lieKneelR * (1 - lieKneelL);
      let lieThigh = 0;
      let lieKnee = 0;
      let lieFlatFoot = 0;
      if (isLeft) {
        // Izquierda: pie izquierdo plano sobre la barra al MISMO nivel vertical que la rodilla derecha (cero pierna flotando)
        lieThigh = -1.62 * lieSquat - 1.78 * wKneelOnlyR - 0.92 * lieAllFours + 0.06 * lieProne;
        lieKnee  =  1.96 * lieSquat + 1.72 * wKneelOnlyR + 1.65 * lieAllFours + (1.36 + lieKick) * lieProne;
        lieFlatFoot = Math.min(1, lieSquat + wKneelOnlyR);
      } else {
        // Derecha: rodilla derecha baja directo a la barra nivelada exactamente con el pie izquierdo
        lieThigh = -1.30 * lieSquat - 0.32 * wKneelOnlyR - 0.88 * lieAllFours + 0.06 * lieProne;
        lieKnee  =  1.86 * lieSquat + 1.78 * wKneelOnlyR + 1.65 * lieAllFours + (1.36 + lieKick) * lieProne;
        lieFlatFoot = lieSquat * 0.7;
      }
      const lieSpread = 0.07 * sgn * lieAny;
      const lieBob = lieKick;

      // Compensar el roll de cadera (hipRollStand) y el desplazamiento de contrapposto para pies 100% firmes y naturales
      const swayUnweight = Math.max(0, isLeftLeg ? -swayWave : swayWave);
      const swayLegX = -0.055 * swayUnweight;
      const swayKneeX = 0.11 * swayUnweight;
      const swayLegZ = -swayWave * 0.032;
      const ux = -(0.015 + 0.16 * un) * standFactor + swayLegX + walkThigh + sitThigh + landThigh + kick + heliLegs + lieThigh;
      const lx = (0.03 + 0.26 * un) * standFactor + swayKneeX + walkKnee + sitKnee + landKnee + grabKnee + lieKnee;
      const uz = (0.022 * sgn + 0.032 * sgn * un) * c.stance * standFactor - hipRollStand * standFactor + swayLegZ + walkAdduct + sitSpread + dragLegRoll + lieSpread;
      const uy = (0.05 + 0.09 * un) * sgn * c.stance * standFactor + walkFootYaw + chillYaw + crossYaw + kneesYaw;
      b[`${side}UpperLeg`].rotation.set(ux, uy, uz);
      b[`${side}LowerLeg`].rotation.set(lx, 0, 0);
      const flatFootWeight = Math.min(1, standFactor + wMove + wSitFloor + wSitKnees + wDoze + lieFlatFoot + wLandImp + (isLeftLeg ? wSitCrossed : 0));
      const ledgeFootPoint = (0.26 + sitSwing * 0.3) * wSitLedge;
      const lieFootPoint = (0.26 + lieBob * 0.32) * lieProne + 0.22 * lieAllFours;
      // Compensar leve inclinación lateral del tobillo al caminar o balancearse para que las suelas queden planas en el piso
      const walkFootRoll = -(pelvicDrop + uz) * wMove * 0.65 - (hipRollStand + uz) * wSway * standFactor * 0.72;
      const footPitch = Math.max(-0.46, Math.min(0.46, -(ux + lx) * flatFootWeight + walkFootWorld + ledgeFootPoint + lieFootPoint + grabFootPoint + chillFootPoint + crossFootPoint));
      b[`${side}Foot`].rotation.set(footPitch, 0, walkFootRoll);
      // Articulación real de dedos del pie (Toe-Roll en push-off al caminar + apoyo al agacharse/arrodillarse)
      const toeNode = b[`${side}Toes`];
      if (toeNode) {
        const pushOffToe = smoothstep(0.44, 0.56, u) * (1 - smoothstep(0.56, 0.70, u)) * -0.44 * wMove;
        const kneelToe = -0.32 * Math.min(1, lieAllFours + lieSquat * 0.6);
        toeNode.rotation.set(pushOffToe + kneelToe, 0, 0);
      }
    };
    legs('left', uL, 1, 0);
    legs('right', uR, -1, 0.5);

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

    // Cabeza y cuello (60% / 40%), estabilizando ligeramente la mirada durante la caminata
    const gh = gp ? gp.head : [0, 0, 0];
    const dozeNod = wDoze > 0.01 ? (0.18 + Math.sin(t * 0.85) * 0.07) * wDoze : 0;
    const patHeadRoll = wPat > 0.01 ? Math.sin(t * 4.2) * 0.14 * wPat : 0;
    const patHeadPitch = -0.08 * wPat;
    const walkHeadStabYaw = pelvicYaw * 0.45;
    const walkHeadStabPitch = -walkLean * 0.55;
    const walkHeadStabRoll = pelvicDrop * 0.28;
    // Al agacharse mira hacia el suelo; acostada levanta la vista y al dormirse (lieNap) recarga su mejilla de lado SOBRE sus antebrazos doblados (como almohada)
    const lieHeadPitch = -0.12 * lieSquat - 0.34 * lieAllFours - 0.58 * lieProne + 0.54 * lieNap;
    const lieNapHeadYaw = -0.52 * lieNap;
    const lieNapHeadRoll = 0.38 * lieNap;
    const landHeadDip = -0.18 * this.landImpact * wLandImp;
    const stretchHeadPitch = -0.16 * wStretch;
    const sitChillHeadPitch = 0.18 * wSitChill; // mirada tierna y natural hacia el usuario estando recargada atrás
    const sitKneesHeadPitch = -0.14 * wSitKneesTorso;
    const sitKneesHeadYaw = 0.34 * wSitKneesTorso; // voltea suavemente hacia la cámara desde su perfil 3/4
    const swayHeadRoll = swayLag2 * 0.075;
    const swayHeadYaw = -swayLag2 * 0.048;
    const napAttnFade = 1 - lieNap * 0.85;
    const pitch = -this.head.y * napAttnFade + n[3](t) * 0.024 * na * napAttnFade + this.nodSpeech + this.listenNod + dozeNod + patHeadPitch + walkHeadStabPitch + lieHeadPitch + landHeadDip + stretchHeadPitch + sitChillHeadPitch + sitKneesHeadPitch + bias[0] * napAttnFade + gh[0];
    const yaw = this.head.x * napAttnFade + n[4](t) * 0.024 * na * napAttnFade + walkHeadStabYaw + lieNapHeadYaw + sitKneesHeadYaw + swayHeadYaw + bias[1] * napAttnFade + gh[1];
    const roll = this.tiltCur * napAttnFade - 0.03 * sh + swayHeadRoll + n[5](t) * 0.010 * na * napAttnFade + patHeadRoll + walkHeadStabRoll + lieNapHeadRoll + bias[2] * napAttnFade + gh[2];
    b.head.rotation.set(pitch * 0.6, yaw * 0.6, roll * 0.6);
    b.neck.rotation.set(pitch * 0.4, yaw * 0.4, roll * 0.4);

    // Brazos: relajados, con codo flexionado y retardo de fase (follow-through) al caminar
    this.gest = damp(this.gest, mouthOpen > 0.03 ? 1 : 0, 2.5, dt);
    const g = this.gest * c.gestureAmp;

    const arm = (side, sgn, k, ph) => {
      const w = 0.5 + 0.5 * n[ph](t * 0.7);
      const w2 = 0.5 + 0.5 * n[ph + 1](t * 0.9);
      // Postura de pie relajada, femenina y con holgura limpia fuera de caderas/muslos:
      // Cuando la cadera se desplaza hacia un lado (contrapposto), el brazo de ESE lado se abre ligeramente para rodearla sin hundirse!
      const hipOutwardClear = (side === 'left' ? Math.max(0, -sh) : Math.max(0, sh)) * 0.095;
      const idleArmWave = Math.sin(t * 0.72 + ph) * 0.018 * standFactor;
      const idleElbWave = Math.sin(t * 0.58 + ph * 1.3) * 0.028 * standFactor;
      const baseDrop = Math.max(1.18, Math.min(c.armDrop, 1.24));
      const swayArmDrop = -sgn * swayLag2 * 0.040;
      const swayArmFwd = (side === 'left' ? swayLag2 : -swayLag2) * 0.035;
      const swayArmElb = Math.abs(swayLag2) * 0.035;
      let drop = baseDrop - hipOutwardClear + (side === 'left' ? -0.01 : 0.01) * standFactor + swayArmDrop + idleArmWave * 0.35 - g * 0.12 * w2 + n[ph + 2](t) * 0.012 * na0;
      let fwd = Math.max(0.06, c.armFwd) + (side === 'left' ? 0.02 : 0.06) * standFactor + hipOutwardClear * 0.35 + swayArmFwd + idleArmWave + g * 0.16 * w;
      let elbow = Math.max(0.20, Math.min(0.36, c.elbow * k)) + (side === 'left' ? 0.0 : 0.06) * standFactor + swayArmElb + idleElbWave + g * (0.25 + 0.35 * w);

      // Al caminar: brazos con holgura natural fuera de la chaqueta entallada (dedos nunca rozan ni atraviesan el faldón)
      let wristLag = 0;
      if (wMove > 0.01) {
        const armPhase = stepPhase + (side === 'left' ? Math.PI : 0);
        const swingFwd = Math.cos(armPhase); // +1 adelante, -1 atrás
        const hipClear = (1 - Math.abs(swingFwd) * 0.5) * 0.075;
        const walkDrop = 1.08 - hipClear;
        const walkFwd = 0.09 + swingFwd * (0.24 * strideScale);
        const walkElbow = 0.28 + Math.max(0, Math.cos(armPhase - 0.45)) * 0.22;
        drop = drop * (1 - wMove) + walkDrop * wMove;
        fwd = fwd * (1 - wMove) + walkFwd * wMove;
        elbow = elbow * (1 - wMove) + walkElbow * wMove;
        wristLag = Math.cos(armPhase - 0.85) * 0.07 * wMove;
      }

      // Posturas Kyndred para brazos
      if (wSitLedge > 0.01) {
        drop = drop * (1 - wSitLedge) + 1.08 * wSitLedge;
        fwd = fwd * (1 - wSitLedge) - 0.10 * wSitLedge;
        elbow = elbow * (1 - wSitLedge) + 0.34 * wSitLedge;
      }
      if (wStretch > 0.01) {
        // Estiramiento real hacia arriba con codos suavemente doblados (manos 100% dentro del marco superior, nunca T-pose)
        drop = drop * (1 - wStretch) + (-0.86) * wStretch;
        fwd = fwd * (1 - wStretch) + 0.24 * wStretch;
        elbow = elbow * (1 - wStretch) + 1.18 * wStretch;
      }
      if (wHeli > 0.01) {
        drop = drop * (1 - wHeli) + 0.08 * wHeli;
        elbow = elbow * (1 - wHeli) + 0.12 * wHeli;
      }
      if (wLandImp > 0.01) {
        // Al aterrizar de una caída alta: brazos al frente hacia rodillas/suelo amortiguando el golpe (nunca A-pose tiesa)
        const wL = Math.min(1, wLandImp);
        const impDrop = 1.06 - 0.08 * this.landImpact;
        const impFwd  = 0.52 + 0.44 * this.landImpact;
        const impElb  = 0.52 + 0.46 * this.landImpact;
        drop = drop * (1 - wL) + impDrop * wL;
        fwd = fwd * (1 - wL) + impFwd * wL;
        elbow = elbow * (1 - wL) + impElb * wL;
      }
      let airArmRoll = 0;
      let airWristFlex = 0;
      if (Math.abs(this.armAirPos) > 0.002) {
        // Al elevarla o caer: brazos reaccionando con suavidad y gravedad (sin aleteo rápido ni temblor)
        const wUp = Math.max(0, Math.min(1, this.armAirPos));
        const armAirPh = (this.airPhase ?? 0) + (side === 'left' ? 0 : Math.PI);
        const grabArmWave = Math.sin(armAirPh) * 0.045 * wGrab;
        const fallArmDrift = Math.sin(armAirPh) * 0.028 * wFall;
        const fallLift = 0.14 * this.fallSpeedNorm * wFall;
        const airDrop = 0.72 - fallLift + grabArmWave + fallArmDrift;
        const airFwd  = 0.30 + 0.06 * wFall + Math.cos(armAirPh) * (0.04 * wGrab + 0.02 * wFall);
        const gravOvershoot = this.armAirPos < 0 ? (-this.armAirPos * 0.70) : 0;
        drop = drop * (1 - wUp) + airDrop * wUp + gravOvershoot;
        fwd = fwd * (1 - wUp) + airFwd * wUp;
        const airElb = 0.88 - 0.12 * this.fallSpeedNorm * wFall + Math.sin(armAirPh + 0.4) * (0.06 * wGrab + 0.03 * wFall);
        elbow = elbow * (1 - wUp) + airElb * wUp;
        airArmRoll = -0.22 * wUp;
        airWristFlex = 0.22 * wUp;
      }
      // En reposo de pie: rotación suave hacia los muslos (palmas mirando naturalmente hacia adentro y muñecas sueltas)
      const stretchRoll = -0.45 * wStretch;
      const idleArmRoll = -0.06 * standFactor - 0.08 * wMove + airArmRoll + stretchRoll;
      const idleForearmRoll = 0.08 * standFactor + 0.14 * wMove + 0.24 * Math.max(0, this.armAirPos);
      const idleWristPron = 0.12 * standFactor + 0.14 * wMove;
      const idleWristDroop = -0.08 * standFactor - 0.06 * wMove + airWristFlex;
      let up = [n[ph + 3](t) * 0.03 * na0 + idleArmRoll, -sgn * fwd, -sgn * drop];
      let lo = [idleForearmRoll, -sgn * elbow, 0];
      let ha = [n[ph + 2](t * 1.3) * 0.05 * na0 + idleWristPron, -sgn * wristLag, sgn * (-0.04 + idleWristDroop - 0.08 * g * w2 + this.armWristLag)];
      // Al sentarse (barra de tareas / dormitando): brazos relajados a los costados y manos reposando suaves sobre los muslos/regazo
      const wLap = Math.min(1, wSitFloor + wDoze);
      if (wLap > 0.01) {
        const lapSway = Math.sin(t * 1.1 + ph) * 0.007;
        const lapUp = [0.10 + lapSway, -sgn * 0.24, -sgn * 1.24];
        const lapLo = [0.34, -sgn * 0.96, 0.0];
        const lapHa = [0.22, -sgn * (-0.04), -sgn * 0.08];
        up = up.map((v, i) => v + (lapUp[i] - v) * wLap);
        lo = lo.map((v, i) => v + (lapLo[i] - v) * wLap);
        ha = ha.map((v, i) => v + (lapHa[i] - v) * wLap);
      }
      // En sit_crossed: codos relajados al costado y ambas manos reposando con naturalidad juntas sobre el muslo superior recargado
      if (wSitCrossedArms > 0.01) {
        const isRight = side === 'right';
        const cSway = Math.sin(t * 1.05 + ph) * 0.007;
        const cUp = isRight
          ? [0.14 + cSway, -sgn * 0.28, -sgn * 1.18]
          : [0.14 + cSway, -sgn * 0.24, -sgn * 1.20];
        const cLo = isRight
          ? [0.42, -sgn * 1.06, 0.0]
          : [0.40, -sgn * 1.00, 0.0];
        const cHa = isRight
          ? [0.24, -sgn * (-0.06), -sgn * 0.06]
          : [0.24, -sgn * (-0.04), -sgn * 0.06];
        up = up.map((v, i) => v + (cUp[i] - v) * wSitCrossedArms);
        lo = lo.map((v, i) => v + (cLo[i] - v) * wSitCrossedArms);
        ha = ha.map((v, i) => v + (cHa[i] - v) * wSitCrossedArms);
      }
      // Pose sentada del video (sit_knees): brazos en diagonal natural descansando sobre las rodillas con antebrazos y manos cayendo suaves al frente
      if (wSitKneesArms > 0.01) {
        const isRight = side === 'right';
        const kSway = Math.sin(t * 1.15 + ph) * 0.010;
        const kUp = [0.22 + kSway + (isRight ? 0.03 : 0.0), -sgn * (isRight ? 1.44 : 1.48), -sgn * (isRight ? 0.18 : 0.16)];
        const kLo = [0.46, -sgn * (isRight ? 0.24 : 0.28), -sgn * 0.28];
        const kHa = [0.24, -sgn * 0.08, -sgn * 0.44];
        up = up.map((v, i) => v + (kUp[i] - v) * wSitKneesArms);
        lo = lo.map((v, i) => v + (kLo[i] - v) * wSitKneesArms);
        ha = ha.map((v, i) => v + (kHa[i] - v) * wSitKneesArms);
      }
      // Pose sentada relajada (imagen 2): recargada hacia atrás apoyando ambas palmas planas detrás/al lado de las caderas
      if (wSitChill > 0.01) {
        const isRight = side === 'right';
        const chillBreath = Math.sin(t * 1.2 + ph) * 0.008;
        const chillUp = isRight
          ? [0.22 + chillBreath, -sgn * (-0.22), -sgn * 0.90]
          : [0.20 + chillBreath, -sgn * (-0.42), -sgn * 0.98];
        const chillLo = isRight
          ? [0.08, -sgn * 0.10, 0.0]
          : [0.08, -sgn * 0.14, 0.0];
        const chillHa = isRight
          ? [0.16, -sgn * (-0.12), sgn * 1.18]
          : [0.16, -sgn * (-0.16), sgn * 1.20];
        up = up.map((v, i) => v + (chillUp[i] - v) * wSitChill);
        lo = lo.map((v, i) => v + (chillLo[i] - v) * wSitChill);
        ha = ha.map((v, i) => v + (chillHa[i] - v) * wSitChill);
      }
      if (lp > 0.005 && airCancel > 0.01) {
        // Brazos naturales al agacharse -> apoyar palma der luego izq al frente (SIN cruzar el pecho) -> bajar codos -> mejillas
        const isRight = side === 'right';
        const wSquatArm = lieSquat;
        const wPlant = isRight ? liePlantR : liePlantL;
        const wElbow = isRight ? lieElbowR : lieElbowL;
        const wChin  = isRight ? lieChinR  : lieChinL;
        const sumW = wSquatArm + wPlant + wElbow + wChin;
        if (sumW > 1e-4) {
          // 1) Cuclillas: brazos bajando naturalmente hacia el piso
          const squatUp = [0.04, -sgn * 0.42, -sgn * 1.12];
          const squatLo = [0.10, -sgn * 0.42, 0.0];
          const squatHa = [0.65, 0.0, sgn * 0.45];

          // 2) Apoyo de palma DIRECTO EN LA BARRA debajo de los hombros (con torso horizontal, +Z local = recto hacia abajo al piso!)
          //    fwd=1.38 + drop=0.16 apunta el brazo recto desde el hombro a la barra; ha.z = +sgn*1.32 deja la palma 100% plana hacia adelante
          const plantUp = [0.06, -sgn * 1.38, -sgn * 0.16];
          const plantLo = [0.04, -sgn * 0.18, 0.0];
          const plantHa = [0.0, 0.0, sgn * 1.32];

          // 3) Bajar a codos UNO POR UNO (primero codo derecho con peso al lado derecho, luego codo izquierdo)
          const elbowUp = [0.16, -sgn * 1.26, -sgn * 0.36];
          const elbowLo = [0.14, -sgn * 1.46, sgn * 0.08];
          const elbowHa = [0.42, -sgn * 0.10, sgn * 0.72];

          // 4) Boca abajo final despierta: codos apoyados y antebrazos al frente
          const chinUp  = [0.18, -sgn * 1.24, -sgn * 0.44];
          const chinLo  = [0.12, -sgn * 2.12, -sgn * 0.18];
          const chinHa  = [0.42, -sgn * 0.24, sgn * 0.62];

          // 5) Dormida (lieNap): partiendo de codos en la barra (chinUp), desliza ambos antebrazos suavemente al frente sobre el piso justo bajo su mejilla
          const napUp   = isRight
            ? [0.16, -sgn * 1.12, sgn * 0.18]
            : [0.14, -sgn * 1.18, sgn * 0.24];
          const napLo   = isRight
            ? [0.18, -sgn * 1.96, sgn * 0.34]
            : [0.16, -sgn * 1.88, sgn * 0.28];
          const napHa   = [0.28, -sgn * 0.16, sgn * 0.24];

          const chinUpMix = chinUp.map((v, i) => v + (napUp[i] - v) * lieNap);
          const chinLoMix = chinLo.map((v, i) => v + (napLo[i] - v) * lieNap);
          const chinHaMix = chinHa.map((v, i) => v + (napHa[i] - v) * lieNap);

          const inv = 1 / sumW;
          const nS = wSquatArm * inv, nP = wPlant * inv, nE = wElbow * inv, nC = wChin * inv;
          const wTotal = Math.min(1, sumW);
          const blend4 = (a, b, c, d) => [0, 1, 2].map((i) => a[i] * nS + b[i] * nP + c[i] * nE + d[i] * nC);
          const tgtUp = blend4(squatUp, plantUp, elbowUp, chinUpMix);
          const tgtLo = blend4(squatLo, plantLo, elbowLo, chinLoMix);
          const tgtHa = blend4(squatHa, plantHa, elbowHa, chinHaMix);
          up = up.map((v, i) => v + (tgtUp[i] - v) * wTotal);
          lo = lo.map((v, i) => v + (tgtLo[i] - v) * wTotal);
          ha = ha.map((v, i) => v + (tgtHa[i] - v) * wTotal);
        }
      }
      for (const L of gp?.arms[side] ?? []) {
        const mix = (a, tgt) => a.map((v, i) => v + (tgt[i] - v) * L.w);
        up = mix(up, L.u); lo = mix(lo, L.l); ha = mix(ha, L.h);
      }
      b[`${side}UpperArm`].rotation.set(...up);
      b[`${side}LowerArm`].rotation.set(...lo);
      b[`${side}Hand`].rotation.set(...ha);
    };
    arm('left', 1, 0.9, 6);
    arm('right', -1, 1.15, 8);

    const wLapFingers = Math.min(1, wSitFloor + wSitCrossedArms + wDoze);
    const wChinFingers = Math.max(lieChinR, lieChinL);
    const open = 1 - 0.35 * this.gest - 0.65 * liePlantAny - 0.45 * wStretch; // abre las palmas al apoyar manos en la barra o estirarse
    for (const f of this.fingers) {
      let k = Math.max(0.12, c.fingerCurl * open);                    // curvatura de reposo
      if (standFactor > 0.05) {
        // Dedos naturalmente relajados y ligeramente curvos al estar de pie (nunca dedos tiesos abiertos)
        const idleCurl = 1.05 + f.fi * 0.14;
        k = k * (1 - standFactor) + idleCurl * standFactor;
      }
      if (wMove > 0.05) {
        // Dedos suavemente flexionados al caminar (aspecto natural sin dedos tiesos)
        const walkCurl = 0.90 + f.fi * 0.12;
        k = k * (1 - wMove) + walkCurl * wMove;
      }
      if (wLapFingers > 0.01) {
        // Dedos suavemente apoyados siguiendo la curva superior del muslo
        const thighCurve = (f.fi === 0 ? 0.36 : 0.46) + f.fi * 0.06;
        k = k * (1 - wLapFingers) + thighCurve * wLapFingers;
      }
      if (wSitChill > 0.01) {
        // Dedos abiertos con delicadeza apoyando las palmas sobre el suelo/superficie
        const chillCurl = 0.16 + f.fi * 0.04;
        k = k * (1 - wSitChill) + chillCurl * wSitChill;
      }
      if (wChinFingers > 0.01) {
        // Dedos suavemente curvados acunando las mejillas/barbilla al estar acostada
        const chinCurl = 0.72 + f.fi * 0.10;
        k = k * (1 - wChinFingers) + chinCurl * wChinFingers;
      }
      for (const L of gp?.arms[f.side] ?? []) k += (L.curl[f.fi] - k) * L.w; // los gestos abren o cierran la mano
      f.node.rotation.z = f.sign * f.amt * k;
    }

    // Pulgares (dedos gordos): normalmente cerrados/recogidos pegados a la palma;
    // SOLO se abren naturalmente durante el proceso de acostarse (apoyo de palmas en la barra) o estirarse.
    const thumbOpen = Math.min(1, Math.max(liePlantAny, lieSquat * 0.75, lieAllFours * 0.9, wStretch * 0.5, wSitChill * 0.92));
    const thumbClose = 1 - thumbOpen;
    for (const th of this.thumbs) {
      const s = th.sgn; // +1 izq, -1 der
      if (th.tm) th.tm.rotation.set(0.24 * thumbClose, s * (0.48 * thumbClose - 0.10 * thumbOpen), -s * 0.16 * thumbClose);
      if (th.tp) th.tp.rotation.set(0.10 * thumbClose, s * 0.28 * thumbClose, -s * 0.18 * thumbClose);
      if (th.td) th.td.rotation.set(0.06 * thumbClose, s * 0.24 * thumbClose, -s * 0.14 * thumbClose);
    }

    // Objetivo de la mirada ORGÁNICO: combina dirección cámara/frente + sacadas oculares reales (this.eye.x/y)
    // y atención al cursor para eliminar la mirada fija congelada de maniquí.
    this._applyNaturalGazeTarget();

    // Kyndred-style: fall physics & lookAt transitions
    this._updateFall(dt);
    this._updateLookAt(dt);
  }

  /**
   * Calcula un objetivo 3D natural para `vrm.lookAt` combinando la posición de la cámara (o frente de la cabeza)
   * con las sacadas oculares/cursor (`this.eye.x`, `this.eye.y`) para que los ojos se muevan vivos y orgánicos.
   */
  _applyNaturalGazeTarget() {
    const rawHead = this.vrm.humanoid?.getRawBoneNode('head') || this.b.head;
    rawHead.getWorldPosition(this._headPos);
    rawHead.getWorldQuaternion(this._headQuat);
    this._headFwd.set(0, 0, 1).applyQuaternion(this._headQuat).normalize();

    if (this.lookAtTarget) {
      this.gazeTarget.position.copy(this.lookAtTarget);
      return;
    }

    // Dirección base: hacia cámara si está en el hemisferio frontal, si no recto hacia adelante
    let baseDir;
    let dist = 2.0;
    if (this.camera) {
      this._toCam.subVectors(this.camera.position, this._headPos);
      dist = Math.max(0.8, this._toCam.length());
      const camDir = this._toCam.clone().divideScalar(Math.max(1e-4, dist));
      const inFront = this._headFwd.dot(camDir);
      baseDir = inFront > 0.12 ? camDir : this._headFwd.clone();
    } else {
      baseDir = this._headFwd.clone();
    }

    // Aplicar offset angular real de ojos (sacadas + atención al cursor + desvío sutil en reposo)
    const eyeYaw = Math.max(-0.55, Math.min(0.55, this.eye.x * 0.72));
    const eyePitch = Math.max(-0.36, Math.min(0.36, this.eye.y * 0.65));
    if (Math.abs(eyeYaw) > 1e-3 || Math.abs(eyePitch) > 1e-3) {
      const up = new THREE.Vector3(0, 1, 0);
      const right = new THREE.Vector3().crossVectors(up, baseDir);
      if (right.lengthSq() > 1e-5) {
        right.normalize();
        const trueUp = new THREE.Vector3().crossVectors(baseDir, right).normalize();
        baseDir.addScaledVector(right, Math.sin(eyeYaw) * 0.92);
        baseDir.addScaledVector(trueUp, Math.sin(eyePitch) * 0.85);
        baseDir.normalize();
      }
    }
    this.gazeTarget.position.copy(this._headPos).addScaledVector(baseDir, dist);
  }

  /**
   * Aplica una pose biomecánica de transición (`PostureTransitionController`) mezclando suavemente
   * sobre todos los huesos normalizados (incluyendo clavículas, pies, puntas y dedos) sin saltos.
   */
  applyTransitionPose(tr, t = 0) {
    if (!tr || !tr.pose || tr.weight <= 0.002) return;
    const p = tr.pose;
    const w = Math.max(0, Math.min(1, tr.weight));
    const b = this.b;
    const mixEuler = (node, arr) => {
      if (!node || !arr) return;
      node.rotation.x += (arr[0] - node.rotation.x) * w;
      node.rotation.y += (arr[1] - node.rotation.y) * w;
      node.rotation.z += (arr[2] - node.rotation.z) * w;
    };
    if (b.hips) {
      const tgtX = this.hipsRestX + p.hipsX;
      const tgtY = this.hipsRestY + p.hipsY;
      b.hips.position.x += (tgtX - b.hips.position.x) * w;
      b.hips.position.y += (tgtY - b.hips.position.y) * w;
    }
    mixEuler(b.hips, p.hips);
    mixEuler(b.spine, p.spine);
    mixEuler(b.chest, p.chest);
    mixEuler(b.upperChest, p.upperChest);
    mixEuler(b.neck, p.neck);
    mixEuler(b.head, p.head);
    mixEuler(b.leftShoulder, p.lSh);
    mixEuler(b.rightShoulder, p.rSh);
    mixEuler(b.leftUpperArm, p.lUpA);
    mixEuler(b.rightUpperArm, p.rUpA);
    mixEuler(b.leftLowerArm, p.lLoA);
    mixEuler(b.rightLowerArm, p.rLoA);
    mixEuler(b.leftHand, p.lHa);
    mixEuler(b.rightHand, p.rHa);
    mixEuler(b.leftUpperLeg, p.lUpL);
    mixEuler(b.rightUpperLeg, p.rUpL);
    mixEuler(b.leftLowerLeg, p.lLoL);
    mixEuler(b.rightLowerLeg, p.rLoL);
    mixEuler(b.leftFoot, p.lFt);
    mixEuler(b.rightFoot, p.rFt);
    mixEuler(b.leftToes, p.lToe);
    mixEuler(b.rightToes, p.rToe);

    // Dedos y pulgares coherentes con apoyo de palmas o empuje durante la transición
    const fc = p.fingerCurl ?? 0.6;
    for (const f of this.fingers) {
      const targetZ = f.sign * f.amt * (fc + f.fi * 0.08 + Math.sin(t * 2.1 + f.fi) * 0.02);
      f.node.rotation.z += (targetZ - f.node.rotation.z) * w;
    }
    const thumbOpen = p.thumbOpen ?? 0.2;
    const thumbClose = 1 - thumbOpen;
    for (const th of this.thumbs) {
      const s = th.sgn;
      if (th.tm) {
        th.tm.rotation.x += (0.24 * thumbClose - th.tm.rotation.x) * w;
        th.tm.rotation.y += (s * (0.48 * thumbClose - 0.10 * thumbOpen) - th.tm.rotation.y) * w;
        th.tm.rotation.z += (-s * 0.16 * thumbClose - th.tm.rotation.z) * w;
      }
      if (th.tp) {
        th.tp.rotation.x += (0.10 * thumbClose - th.tp.rotation.x) * w;
        th.tp.rotation.y += (s * 0.28 * thumbClose - th.tp.rotation.y) * w;
        th.tp.rotation.z += (-s * 0.18 * thumbClose - th.tp.rotation.z) * w;
      }
      if (th.td) {
        th.td.rotation.x += (0.06 * thumbClose - th.td.rotation.x) * w;
        th.td.rotation.y += (s * 0.24 * thumbClose - th.td.rotation.y) * w;
        th.td.rotation.z += (-s * 0.14 * thumbClose - th.td.rotation.z) * w;
      }
    }
  }

  /** Restaura los huesos aditivos antes de mixer.update(dt) para evitar acumulación exponencial durante fadeIn/crossFade. */
  restoreAdditiveBase() {
    if (!this._addSaved) return;
    for (const [bn, q] of this._addSaved) bn.quaternion.copy(q);
    this._addSaved = null;
  }

  /**
   * Capa 2 Aditiva: aplica respiración sutil, mirada a cámara, cabeceo al hablar y
   * micro-movimiento de cabeza ENCIMA de un clip .vrma activo sin sobrescribir la pose base.
   */
  applyAdditiveLayer(dt, t, S, mouthOpen, gp = null, bias = [0, 0, 0], weight = 1.0) {
    const c = this.cfg, b = this.b, n = this.n;
    const w = Math.max(0, Math.min(1, weight));
    this._gaze(dt, S);

    // Guardar cuaterniones limpios del mixer antes de multiplicar el delta aditivo de este frame
    const saved = [];
    for (const bn of [b.chest, b.upperChest, b.leftShoulder, b.rightShoulder, b.neck, b.head]) {
      if (bn) saved.push([bn, bn.quaternion.clone()]);
    }
    this._addSaved = saved;

    const A = c.breathAmp * w;
    const br = Math.sin(t * Math.PI * 2 * c.breathHz);
    this.nodSpeech = damp(this.nodSpeech, mouthOpen * 0.03, 10, dt);
    this.tiltCur = damp(this.tiltCur, S.tilt ?? 0, 3, dt);

    const mulDelta = (bone, rx, ry, rz) => {
      if (!bone) return;
      this._addEuler.set(rx, ry, rz, 'XYZ');
      this._addQuat.setFromEuler(this._addEuler);
      bone.quaternion.multiply(this._addQuat);
    };

    // Respiración suave aditiva en pecho y elevación sutil de clavículas
    mulDelta(b.chest, -br * 0.016 * A, 0, 0);
    mulDelta(b.upperChest, -br * 0.011 * A, 0, 0);
    mulDelta(b.leftShoulder, 0, 0, br * 0.010 * A);
    mulDelta(b.rightShoulder, 0, 0, -br * 0.010 * A);

    // Mirada y seguimiento suave de cabeza (cuello 40% / cabeza 60%)
    const gh = gp ? gp.head : [0, 0, 0];
    const pitch = (-this.head.y + this.nodSpeech + bias[0] + gh[0] + n[3](t) * 0.012 * c.noiseAmp) * w;
    const yaw = (this.head.x + bias[1] + gh[1] + n[4](t) * 0.012 * c.noiseAmp) * w;
    const roll = (this.tiltCur + bias[2] + gh[2] + n[5](t) * 0.006 * c.noiseAmp) * w;
    mulDelta(b.neck, pitch * 0.4, yaw * 0.4, roll * 0.4);
    mulDelta(b.head, pitch * 0.6, yaw * 0.6, roll * 0.6);

    // Mantener manos y dedos relajados y vivos incluso durante clips .vrma (los .vrma mocap no animan los 30 huesos de dedos)
    const isMovingNow = S.moving === true;
    for (const f of this.fingers) {
      const micro = Math.sin(t * (1.4 + f.fi * 0.25) + (f.side === 'left' ? 0 : 1.7)) * 0.06;
      const baseCurl = (isMovingNow ? 0.84 : 0.92) + f.fi * 0.13 + micro;
      f.node.rotation.z = f.sign * f.amt * baseCurl;
    }
    for (const th of this.thumbs) {
      const s = th.sgn;
      if (th.tm) th.tm.rotation.set(0.22, s * 0.44, -s * 0.15);
      if (th.tp) th.tp.rotation.set(0.09, s * 0.24, -s * 0.16);
      if (th.td) th.td.rotation.set(0.05, s * 0.20, -s * 0.12);
    }

    // Mirada orgánica con sacadas y cursor en espacio mundo
    this._applyNaturalGazeTarget();
    this._updateLookAt(dt);
  }

  /** Captura cuaterniones actuales de todos los huesos normalizados (para mezcla SLERP con .vrma). */
  snapshotPose() {
    for (const name of BONES) {
      const bn = this.b[name];
      if (!bn) continue;
      let snap = this._slerpMap.get(name);
      if (!snap) {
        snap = { q: new THREE.Quaternion(), p: new THREE.Vector3() };
        this._slerpMap.set(name, snap);
      }
      snap.q.copy(bn.quaternion);
      if (name === 'hips') snap.p.copy(bn.position);
    }
  }

  /** Mezcla por SLERP desde el snapshot (procedural) hacia la pose actual (clip .vrma) según t ∈ [0,1]. */
  slerpFromSnapshot(blendToCurrent) {
    const t = Math.max(0, Math.min(1, blendToCurrent));
    for (const name of BONES) {
      const bn = this.b[name];
      const snap = this._slerpMap.get(name);
      if (!bn || !snap) continue;
      bn.quaternion.copy(snap.q).slerp(bn.quaternion, t);
      if (name === 'hips') {
        bn.position.copy(snap.p).lerp(bn.position, t);
      }
    }
  }
}
