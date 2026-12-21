import * as THREE from 'three';

/**
 * Motor de Inercialización (Dead Blending en Cuaterniones) + Overlapping Action + Clavículas Dinámicas.
 *
 * Inspirado en la formulación de resortes críticamente amortiguados de Daniel Holden (Unreal Engine 5 / Orange Duck):
 * 1. Inercialización de transición: al cambiar de postura, estado o clip .vrma, captura la diferencia angular
 *    en espacio tangente (eje-ángulo) y la velocidad angular real de cada hueso, y las hace decaer a cero con
 *    continuidad C1 (cero saltos, cero frenazos secos).
 * 2. Overlapping action jerárquico: cada eslabón (cadera -> espina -> pecho -> clavículas -> brazos -> muñecas -> cabeza)
 *    usa un half-life progresivo para propagar el impulso como una onda orgánica y nunca como "robot sobre rieles".
 * 3. Acoplamiento automático de clavículas: eleva y protrae suavemente leftShoulder/rightShoulder cuando los brazos
 *    se elevan o cruzan al frente (corrige clips .vrma que tienen clavículas en 0°).
 * 4. Inclinación dinámica por aceleración/giro de escritorio (acceleration lean & turn bank).
 */

const CORE_BONES = [
  'hips', 'spine', 'chest', 'upperChest', 'neck', 'head',
  'leftShoulder', 'rightShoulder',
  'leftUpperArm', 'rightUpperArm', 'leftLowerArm', 'rightLowerArm',
  'leftHand', 'rightHand',
  'leftUpperLeg', 'rightUpperLeg', 'leftLowerLeg', 'rightLowerLeg',
  'leftFoot', 'rightFoot', 'leftToes', 'rightToes',
];

// Half-life base (segundos) de seguimiento orgánico por jerarquía (overlapping action)
// Piernas firmes para no retrasar pisadas; torso/clavículas/muñecas/cabeza con retardo progresivo natural.
const CASCADE_HALFLIFE = {
  hips:           0.042,
  spine:          0.056,
  chest:          0.070,
  upperChest:     0.084,
  neck:           0.078,
  head:           0.095,
  leftShoulder:   0.082,
  rightShoulder:  0.082,
  leftUpperArm:   0.058,
  rightUpperArm:  0.058,
  leftLowerArm:   0.072,
  rightLowerArm:  0.072,
  leftHand:       0.102,
  rightHand:      0.102,
  leftUpperLeg:   0.036,
  rightUpperLeg:  0.036,
  leftLowerLeg:   0.038,
  rightLowerLeg:  0.038,
  leftFoot:       0.040,
  rightFoot:      0.040,
  leftToes:       0.046,
  rightToes:      0.046,
};

const _qTmp1 = new THREE.Quaternion();
const _qTmp2 = new THREE.Quaternion();
const _qInv = new THREE.Quaternion();
const _vTmp1 = new THREE.Vector3();
const _vTmp2 = new THREE.Vector3();
const _eTmp = new THREE.Euler(0, 0, 0, 'XYZ');

/** Convierte un cuaternión de rotación relativa (camino más corto, w >= 0) a vector rotación eje*ángulo (rad). */
function quatToRotVec(q, out) {
  let x = q.x, y = q.y, z = q.z, w = q.w;
  if (w < 0) { x = -x; y = -y; z = -z; w = -w; }
  const sinHalf = Math.hypot(x, y, z);
  if (sinHalf < 1e-6) {
    out.set(2 * x, 2 * y, 2 * z);
    return out;
  }
  const angle = 2 * Math.atan2(sinHalf, Math.min(1, w));
  const s = angle / sinHalf;
  out.set(x * s, y * s, z * s);
  return out;
}

/** Convierte un vector eje*ángulo (rad) a cuaternión unitario. */
function rotVecToQuat(v, out) {
  const angle = v.length();
  if (angle < 1e-6) {
    out.set(v.x * 0.5, v.y * 0.5, v.z * 0.5, 1).normalize();
    return out;
  }
  const half = angle * 0.5;
  const s = Math.sin(half) / angle;
  out.set(v.x * s, v.y * s, v.z * s, Math.cos(half));
  return out;
}

/**
 * Resorte críticamente amortiguado exacto (Daniel Holden) en 3D hacia 0.
 * Incondicionalmente estable a cualquier dt, con continuidad C1 de posición y velocidad.
 */
function decaySpringVec3(x, v, halfLife, dt) {
  if (halfLife < 1e-4) {
    x.set(0, 0, 0);
    v.set(0, 0, 0);
    return;
  }
  const y = (0.69314718056 * 2.0) / halfLife; // damping = 2*ln(2)/halfLife
  const eydt = Math.exp(-y * dt);
  // j0 = x, j1 = v + x*y
  const j1x = v.x + x.x * y;
  const j1y = v.y + x.y * y;
  const j1z = v.z + x.z * y;
  x.x = eydt * (x.x + j1x * dt);
  x.y = eydt * (x.y + j1y * dt);
  x.z = eydt * (x.z + j1z * dt);
  v.x = eydt * (v.x - j1x * y * dt);
  v.y = eydt * (v.y - j1y * y * dt);
  v.z = eydt * (v.z - j1z * y * dt);
  if (x.lengthSq() < 1e-9 && v.lengthSq() < 1e-8) {
    x.set(0, 0, 0);
    v.set(0, 0, 0);
  }
}

/**
 * Resorte críticamente amortiguado exacto que persigue un objetivo escalar.
 */
function springTrackScalar(cur, vel, target, halfLife, dt) {
  if (halfLife < 1e-4) return [target, 0];
  const y = (0.69314718056 * 2.0) / halfLife;
  const j0 = cur - target;
  const j1 = vel + j0 * y;
  const eydt = Math.exp(-y * dt);
  const nextX = eydt * (j0 + j1 * dt) + target;
  const nextV = eydt * (vel - j1 * y * dt);
  return [nextX, nextV];
}

export class PoseInertializer {
  constructor(vrm) {
    this.vrm = vrm;
    this.bones = {};
    this.state = new Map();
    const h = vrm?.humanoid;
    if (h) {
      for (const name of CORE_BONES) {
        const node = h.getNormalizedBoneNode(name);
        if (!node) continue;
        this.bones[name] = node;
        this.state.set(name, {
          node,
          initialized: false,
          // Pose suavizada emitida el frame anterior
          outQ: new THREE.Quaternion(),
          // Velocidad angular estimada (rad/s) en espacio tangente
          angVel: new THREE.Vector3(),
          // Offset inercial de transición (eje-ángulo) y su derivada
          offX: new THREE.Vector3(),
          offV: new THREE.Vector3(),
          // Pose raw recibida del frame anterior (para detectar saltos automáticos)
          rawPrevQ: new THREE.Quaternion(),
        });
      }
    }
    this.hipsPosInit = false;
    this.hipsOutP = new THREE.Vector3();
    this.hipsVelP = new THREE.Vector3();
    this.hipsOffP = new THREE.Vector3();
    this.hipsOffV = new THREE.Vector3();
    this.hipsRawPrevP = new THREE.Vector3();

    this.transitionHalfLife = 0.16;
    this.transitionBoost = 0; // segundos restantes de halfLife extendido tras un cambio de estado/clip
    this.enabled = true;

    // Estado de inercia física del escritorio (velocidad/aceleración de ventana y giro)
    this.extVelX = 0;
    this.extVelY = 0;
    this.extAccelX = 0;
    this.extAccelY = 0;
    this.extYawVel = 0;
    this._leanX = 0; this._leanXV = 0;
    this._leanZ = 0; this._leanZV = 0;
    this._twistY = 0; this._twistYV = 0;
  }

  /** Alimenta velocidad y aceleración de la ventana de escritorio (normalizadas) para lean/bank corporal. */
  setExternalMotion({ velX = 0, velY = 0, accelX = 0, accelY = 0, yawVel = 0 } = {}) {
    this.extVelX = Math.max(-2.5, Math.min(2.5, Number(velX) || 0));
    this.extVelY = Math.max(-2.5, Math.min(2.5, Number(velY) || 0));
    this.extAccelX = Math.max(-3.0, Math.min(3.0, Number(accelX) || 0));
    this.extAccelY = Math.max(-3.0, Math.min(3.0, Number(accelY) || 0));
    this.extYawVel = Math.max(-6.0, Math.min(6.0, Number(yawVel) || 0));
  }

  /**
   * Dispara una transición inercial explícita (ej. cambio de estado, inicio/fin de clip .vrma, cambio de postura).
   * En el siguiente `apply(dt)` se absorberá el salto entre la pose anterior y la nueva sin ningún pop.
   */
  triggerTransition(durationSec = 0.22) {
    const hl = Math.max(0.06, Math.min(0.45, Number(durationSec) || 0.22));
    this.transitionHalfLife = hl;
    this.transitionBoost = Math.max(this.transitionBoost, hl * 2.4);
    this._captureNextFrame = true;
  }

  /**
   * Restaura la pose limpia (raw) antes de que procedural/mixer escriban el frame actual,
   * evitando que el offset inercial se acumule cuando un clip .vrma o additive layer lee el hueso.
   */
  restoreRaw() {
    if (!this.enabled) return;
    for (const st of this.state.values()) {
      if (st.initialized) st.node.quaternion.copy(st.rawPrevQ);
    }
    if (this.hipsPosInit && this.bones.hips) {
      this.bones.hips.position.copy(this.hipsRawPrevP);
    }
  }

  /**
   * Aplica inercialización + overlapping action + acoplamiento de clavículas + lean por aceleración.
   * Llamar DESPUÉS de `animator.update()` y `procedural.update()`, ANTES de `vrm.humanoid.update()`.
   */
  apply(dt, { isVrmaActive = false, stateName = 'idle', overlayYaw = 0 } = {}) {
    if (!this.enabled || dt <= 0) return;
    const safeDt = Math.min(dt, 1 / 24);

    // 1. Acoplamiento biomecánico automático de clavículas (cuando un .vrma o gesto mueve el brazo con hombro tieso)
    this._applyClavicleCoupling(isVrmaActive);

    // 2. Lean y giro dinámico de torso por aceleración/giro del avatar en el escritorio
    this._applyDynamicBodyInertia(safeDt, stateName, overlayYaw);

    const inBoost = this.transitionBoost > 0;
    if (inBoost) this.transitionBoost = Math.max(0, this.transitionBoost - safeDt);

    const forceCapture = !!this._captureNextFrame;
    this._captureNextFrame = false;

    // 3. Inercialización + filtro en cascada por hueso
    for (const [name, st] of this.state.entries()) {
      const targetQ = st.node.quaternion;

      if (!st.initialized) {
        st.outQ.copy(targetQ);
        st.rawPrevQ.copy(targetQ);
        st.angVel.set(0, 0, 0);
        st.offX.set(0, 0, 0);
        st.offV.set(0, 0, 0);
        st.initialized = true;
        continue;
      }

      // Detectar si hubo un salto súbito en la pose fuente (ej. fin de one-shot o cambio de clip sin trigger explícito)
      const dotRaw = Math.abs(st.rawPrevQ.dot(targetQ));
      const jumpAngle = 2 * Math.acos(Math.min(1, dotRaw));
      st.rawPrevQ.copy(targetQ);

      if (forceCapture || jumpAngle > 0.20) {
        // offset = outQ * inv(targetQ) -> al multiplicar offset * targetQ empezamos EXACTAMENTE en outQ!
        _qInv.copy(targetQ).invert();
        _qTmp1.copy(st.outQ).multiply(_qInv);
        quatToRotVec(_qTmp1, _vTmp1);
        // Limitar offset extremo (< 2.6 rad) para evitar vueltas raras
        const len = _vTmp1.length();
        if (len > 2.6) _vTmp1.multiplyScalar(2.6 / len);
        st.offX.copy(_vTmp1);
        // Conservar velocidad angular previa (clamp para estabilidad)
        st.offV.copy(st.angVel).clampLength(0, 12.0);
      }

      // Decaer offset inercial con resorte críticamente amortiguado
      const baseHL = CASCADE_HALFLIFE[name] ?? 0.06;
      const decayHL = inBoost ? Math.max(baseHL, this.transitionHalfLife * (0.75 + baseHL * 4.5)) : Math.max(baseHL * 1.4, 0.08);
      if (st.offX.lengthSq() > 1e-9 || st.offV.lengthSq() > 1e-8) {
        decaySpringVec3(st.offX, st.offV, decayHL, safeDt);
      }

      // Pose deseada con offset inercial aplicado: desiredQ = exp(offX) * targetQ
      rotVecToQuat(st.offX, _qTmp1);
      _qTmp2.copy(_qTmp1).multiply(targetQ).normalize();

      // Suavizado jerárquico en cascada (overlapping action) hacia desiredQ
      // Factor exponencial exacto: 1 - 2^(-dt / halfLife)
      const alpha = 1 - Math.pow(0.5, safeDt / baseHL);
      // Guardar outQ previo para estimar velocidad angular real emitida
      _qTmp1.copy(st.outQ);
      // Camino más corto garantizado por THREE.Quaternion.slerp
      st.outQ.slerp(_qTmp2, alpha);

      // Actualizar velocidad angular estimada (suavizada para evitar ruido de alta frecuencia)
      _qInv.copy(_qTmp1).invert();
      _qTmp1.copy(st.outQ).multiply(_qInv);
      quatToRotVec(_qTmp1, _vTmp2);
      _vTmp2.divideScalar(Math.max(1e-3, safeDt));
      st.angVel.lerp(_vTmp2, 0.35);

      st.node.quaternion.copy(st.outQ);
    }

    // 4. Inercialización de posición de cadera (`hips.position`)
    if (this.bones.hips) {
      const hp = this.bones.hips.position;
      if (!this.hipsPosInit) {
        this.hipsOutP.copy(hp);
        this.hipsRawPrevP.copy(hp);
        this.hipsPosInit = true;
      } else {
        const jumpDist = this.hipsRawPrevP.distanceTo(hp);
        this.hipsRawPrevP.copy(hp);
        if (forceCapture || jumpDist > 0.06) {
          this.hipsOffP.subVectors(this.hipsOutP, hp).clampLength(0, 0.85);
          this.hipsOffV.copy(this.hipsVelP).clampLength(0, 4.0);
        }
        const posHL = inBoost ? Math.max(0.08, this.transitionHalfLife * 0.95) : 0.065;
        if (this.hipsOffP.lengthSq() > 1e-8 || this.hipsOffV.lengthSq() > 1e-7) {
          decaySpringVec3(this.hipsOffP, this.hipsOffV, posHL, safeDt);
        }
        _vTmp1.copy(hp).add(this.hipsOffP);
        const alphaP = 1 - Math.pow(0.5, safeDt / 0.038);
        _vTmp2.copy(this.hipsOutP);
        this.hipsOutP.lerp(_vTmp1, alphaP);
        this.hipsVelP.subVectors(this.hipsOutP, _vTmp2).divideScalar(Math.max(1e-3, safeDt));
        hp.copy(this.hipsOutP);
      }
    }
  }

  /**
   * Acopla sutilmente las clavículas al movimiento de los brazos (especialmente cuando un clip .vrma
   * no anima leftShoulder/rightShoulder o lo hace de forma muy débil).
   */
  _applyClavicleCoupling(isVrmaActive) {
    const gain = isVrmaActive ? 0.24 : 0.14;
    for (const [side, sgn] of [['left', 1], ['right', -1]]) {
      const sh = this.bones[`${side}Shoulder`];
      const ua = this.bones[`${side}UpperArm`];
      if (!sh || !ua) continue;
      // Medir cuánto se elevó el brazo por encima de la postura relajada (~1.1 rad abajo)
      _eTmp.setFromQuaternion(ua.quaternion, 'ZYX');
      // En VRM normalizado: brazo izq abajo es z ≈ -1.15; elevarlo aumenta z hacia 0 o +
      // Brazo der abajo es z ≈ +1.15; elevarlo reduce z hacia 0 o -
      const armElev = Math.max(0, 1.05 - Math.abs(_eTmp.z));
      const armFwd = -sgn * _eTmp.y; // > 0 cuando el brazo va hacia adelante
      const shLiftZ = sgn * armElev * gain;
      const shProtractY = -sgn * Math.max(-0.25, Math.min(0.6, armFwd)) * (gain * 0.55);
      if (Math.abs(shLiftZ) > 0.002 || Math.abs(shProtractY) > 0.002) {
        _eTmp.set(0, shProtractY, shLiftZ, 'XYZ');
        _qTmp1.setFromEuler(_eTmp);
        sh.quaternion.multiply(_qTmp1);
      }
    }
  }

  /**
   * Inyecta inclinación corporal natural por aceleración horizontal (arranque/frenado),
   * caída vertical y torsión de anticipación/lag al girar.
   */
  _applyDynamicBodyInertia(dt, stateName, overlayYaw) {
    // Proyectar aceleración horizontal del escritorio sobre el eje local del cuerpo (frente y lateral)
    const cosY = Math.cos(overlayYaw);
    const sinY = Math.sin(overlayYaw);
    // En pantalla +X es derecha (+X mundo); el frente del avatar mira hacia (sinY, 0, cosY)
    const fwdAccel = this.extAccelX * sinY;
    const latAccel = this.extAccelX * cosY;
    const isSeatedOrLying = stateName === 'lie_down' || stateName.startsWith('sit_');
    const scale = isSeatedOrLying ? 0.15 : 1.0;

    // Al acelerar adelante: ligera inclinación hacia adelante; al frenar: cabeceo inercial
    const targetLeanX = Math.max(-0.14, Math.min(0.14, fwdAccel * 0.065 * scale));
    const targetLeanZ = Math.max(-0.12, Math.min(0.12, -latAccel * 0.055 * scale));
    // Al girar: la parte superior del torso tiene un lag sutil respecto a las caderas (overlapping turn)
    const targetTwistY = Math.max(-0.18, Math.min(0.18, -this.extYawVel * 0.045 * scale));

    [this._leanX, this._leanXV] = springTrackScalar(this._leanX, this._leanXV, targetLeanX, 0.13, dt);
    [this._leanZ, this._leanZV] = springTrackScalar(this._leanZ, this._leanZV, targetLeanZ, 0.14, dt);
    [this._twistY, this._twistYV] = springTrackScalar(this._twistY, this._twistYV, targetTwistY, 0.12, dt);

    if (Math.abs(this._leanX) < 1e-4 && Math.abs(this._leanZ) < 1e-4 && Math.abs(this._twistY) < 1e-4) return;

    const weights = [
      ['spine', 0.42],
      ['chest', 0.36],
      ['upperChest', 0.22],
    ];
    for (const [bn, w] of weights) {
      const node = this.bones[bn];
      if (!node) continue;
      _eTmp.set(this._leanX * w, this._twistY * w, this._leanZ * w, 'XYZ');
      _qTmp1.setFromEuler(_eTmp);
      node.quaternion.multiply(_qTmp1);
    }
    // Cabeza anticipa suavemente el giro (mira hacia donde gira antes de que termine el torso!)
    if (this.bones.head && Math.abs(this._twistY) > 0.005) {
      _eTmp.set(0, -this._twistY * 0.65, this._leanZ * 0.25, 'XYZ');
      _qTmp1.setFromEuler(_eTmp);
      this.bones.head.quaternion.multiply(_qTmp1);
    }
  }
}
