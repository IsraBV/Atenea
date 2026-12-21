import * as THREE from 'three';

// Controlador de física SpringBone en vivo v2:
// - Clasifica cadenas por familia (pelo, chaqueta/CoatTail/Skirt, mangas, capucha, busto)
// - Corrige modelos VRM 1.0 exportados con gravityPower = 0 (como Atenea_def.vrm) asignando gravedad y drag orgánicos
// - Inyecta inercia real de la ventana de escritorio (velocidad, aceleración, giro y caída) en gravityDir/gravityPower
//   para que pelo, falda y mangas reaccionen al caminar, frenar, girar, ser sujetada y aterrizar
// - Micro-brisa ambiental sutil + ráfagas de viento ([efecto:viento])

export const PHYSICS_PRESETS = {
  ligera: { physHair: 0.72, physCoat: 0.65, physSleeve: 0.70, physHood: 0.72, physGravity: 1.15 },
  normal: { physHair: 1.00, physCoat: 1.00, physSleeve: 1.00, physHood: 1.00, physGravity: 1.00 },
  pesada: { physHair: 1.25, physCoat: 1.20, physSleeve: 1.25, physHood: 1.30, physGravity: 1.65 },
  rigida: { physHair: 1.65, physCoat: 1.85, physSleeve: 1.75, physHood: 1.80, physGravity: 0.45 },
};

// Pisos mínimos físicos cuando el VRM viene con gravityPower=0 o drag casi nulo
const FAMILY_DEFAULTS = {
  pelo:     { minGrav: 0.28, minDrag: 0.34, inertiaGain: 0.85, breezeGain: 0.085 },
  chaqueta: { minGrav: 0.42, minDrag: 0.28, inertiaGain: 0.95, breezeGain: 0.065 },
  mangas:   { minGrav: 0.26, minDrag: 0.24, inertiaGain: 0.65, breezeGain: 0.045 },
  capucha:  { minGrav: 0.30, minDrag: 0.30, inertiaGain: 0.55, breezeGain: 0.040 },
  busto:    { minGrav: 0.10, minDrag: 0.36, inertiaGain: 0.18, breezeGain: 0.000 },
};

function classifyJoint(joint) {
  const name = String(joint?.bone?.name || '').toLowerCase();
  if (name.includes('hair')) return 'pelo';
  if (name.includes('coattail') || name.includes('coatskirt') || name.includes('skirt')) return 'chaqueta';
  if (name.includes('sleeve')) return 'mangas';
  if (name.includes('hood')) return 'capucha';
  if (name.includes('bust')) return 'busto';
  return 'chaqueta';
}

export class Physics {
  constructor(vrm, cfg) {
    this.vrm = vrm;
    this.cfg = cfg;
    this.entries = [];
    this.legCols = [];
    this.windBurst = 0;
    this.windDir = new THREE.Vector3(1, -0.25, 0.2).normalize();
    this._t = 0;

    // Inercia externa inyectada desde el movimiento de ventana de escritorio (suavizada)
    this.inertiaVec = new THREE.Vector3(0, 0, 0);
    this._inertiaTarget = new THREE.Vector3(0, 0, 0);

    const mgr = vrm?.springBoneManager;
    if (mgr && mgr.joints) {
      const boostedCols = new Set();
      for (const j of mgr.joints) {
        const s = j.settings;
        if (!s) continue;
        const family = classifyJoint(j);
        const def = FAMILY_DEFAULTS[family] || FAMILY_DEFAULTS.chaqueta;
        const isCoat = family === 'chaqueta';

        if (j.colliderGroups) {
          for (const cg of j.colliderGroups) {
            for (const col of cg?.colliders || []) {
              if (!col || boostedCols.has(col)) continue;
              boostedCols.add(col);
              const pName = String(col.parent?.name || col.name || '').toLowerCase();
              const shape = col.shape;
              if (!shape || typeof shape.radius !== 'number') continue;
              if (pName.includes('lowerarm')) {
                shape.radius = Math.max(shape.radius, 0.044);
              } else if (pName.includes('hand')) {
                shape.radius = Math.max(shape.radius, 0.056);
              } else if (pName.includes('upperleg')) {
                this.legCols.push({ shape, standR: shape.radius, proneR: Math.max(0.054, shape.radius * 0.90) });
              } else if (pName.includes('lowerleg')) {
                this.legCols.push({ shape, standR: shape.radius, proneR: Math.max(0.046, shape.radius * 0.90) });
              } else if (pName.includes('hips')) {
                this.legCols.push({ shape, standR: shape.radius, proneR: Math.max(0.094, shape.radius * 0.92) });
              }
            }
          }
        }
        const jName = String(j?.bone?.name || '').toLowerCase();
        // Corregir bug histórico: `0 ?? 0.2` devolvía 0. Si gravityPower <= 0.01 usar piso orgánico real.
        const rawGrav = Number(s.gravityPower);
        const baseGrav = (Number.isFinite(rawGrav) && rawGrav > 0.01) ? rawGrav : def.minGrav;
        const rawDrag = Number(s.dragForce);
        const baseDrag = (Number.isFinite(rawDrag) && rawDrag > 0.01) ? Math.max(rawDrag, def.minDrag) : def.minDrag;
        const rawStiff = Number(s.stiffness);
        const baseStiff = Number.isFinite(rawStiff) && rawStiff > 0.01 ? rawStiff : (isCoat ? 0.42 : 0.55);

        this.entries.push({
          joint: j,
          family,
          def,
          isCoatFront: jName.includes('coattailfront') || jName.includes('coatskirtfront') || jName.includes('skirtfront'),
          isCoatSide: jName.includes('coattailside') || jName.includes('coatskirtside') || jName.includes('skirtside'),
          baseStiffness: baseStiff,
          baseGravityPower: baseGrav,
          baseDragForce: baseDrag,
          baseGravityDir: (s.gravityDir && s.gravityDir.lengthSq() > 1e-4)
            ? s.gravityDir.clone().normalize()
            : new THREE.Vector3(0, -1, 0),
        });
      }
      console.log('[physics] SpringBone v2 calibrados:', this.summary(), 'colliders:', boostedCols.size);
    }
  }

  summary() {
    const out = {};
    for (const e of this.entries) out[e.family] = (out[e.family] || 0) + 1;
    return out;
  }

  applyPreset(name) {
    const p = PHYSICS_PRESETS[name];
    if (!p) return false;
    Object.assign(this.cfg, p);
    return true;
  }

  triggerWind(strength = 1.0, duration = 3.6) {
    this.windBurst = Math.max(this.windBurst, duration);
    this._burstStrength = Math.max(0.2, Math.min(2.0, strength));
  }

  /**
   * Inyecta fuerzas inerciales de la ventana del escritorio en espacio mundo Three.js:
   * - Cuando camina a la derecha (+velX), el aire relativo empuja cabello/falda hacia la izquierda (-X).
   * - Cuando cae (+velY hacia abajo en pantalla), el aire relativo levanta cabello/falda hacia arriba (+Y).
   * - Cuando acelera o frena (accelX/accelY), la fuerza ficticia (-a) da latigazo suave y natural.
   */
  setExternalInertia({ velX = 0, velY = 0, accelX = 0, accelY = 0, yawVel = 0 } = {}) {
    // velX normalizado (~1.0 = caminata normal ~120px/s), velY > 0 = cayendo hacia abajo
    const fx = Math.max(-1.6, Math.min(1.6, -velX * 0.42 - accelX * 0.55));
    const fy = Math.max(-1.2, Math.min(1.8, velY * 0.68 + accelY * 0.35));
    // Al girar, leve fuerza centrífuga/tangencial hacia atrás (+Z/-Z)
    const fz = Math.max(-0.9, Math.min(0.9, -Math.abs(velX) * 0.14 - yawVel * 0.18));
    this._inertiaTarget.set(fx, fy, fz);
  }

  update(dt, lieProg = 0) {
    if (!this.entries.length) return;
    this._t += dt;
    if (this.windBurst > 0) this.windBurst = Math.max(0, this.windBurst - dt);

    // Suavizado rápido de inercia externa (evita tirones bruscos en la tela/cabello)
    const ia = 1 - Math.exp(-14 * dt);
    this.inertiaVec.lerp(this._inertiaTarget, ia);

    const proneW = Math.max(0, Math.min(1, (lieProg - 0.35) / 0.45));
    for (const lc of this.legCols) {
      lc.shape.radius = lc.standR + (lc.proneR - lc.standR) * proneW;
    }

    const c = this.cfg;
    const mulByFamily = {
      pelo: c.physHair ?? 1.0,
      chaqueta: c.physCoat ?? 1.0,
      mangas: c.physSleeve ?? 1.0,
      capucha: c.physHood ?? 1.0,
      busto: 1.0,
    };
    const gravMul = c.physGravity ?? 1.0;

    // Ráfaga orgánica de viento + micro-brisa ambiental muy sutil para que el pelo jamás esté 100% congelado
    const burstEnv = this.windBurst > 0 ? Math.min(1, this.windBurst / 0.6) * (this._burstStrength ?? 1.0) : 0;
    const windBase = (c.physWind ?? 0) + burstEnv;
    const gust = windBase > 0.005
      ? windBase * (0.65 + 0.35 * Math.sin(this._t * 3.1) + 0.20 * Math.sin(this._t * 7.4))
      : 0;
    const breezeX = Math.sin(this._t * 1.15) * 0.65 + Math.sin(this._t * 2.63 + 1.2) * 0.35;
    const breezeZ = Math.cos(this._t * 0.87 + 0.5) * 0.55;

    const hasInertia = this.inertiaVec.lengthSq() > 1e-4;

    for (const e of this.entries) {
      const s = e.joint.settings;
      if (!s) continue;
      const fm = mulByFamily[e.family] ?? 1.0;
      const def = e.def;

      let proneStiffMul = 1.0;
      let proneGravScale = 1.0;
      let proneGravAdd = 0;
      if (e.family === 'chaqueta' && proneW > 0.001) {
        if (e.isCoatFront || e.isCoatSide) {
          proneStiffMul = 1 + 0.45 * proneW;
          proneGravScale = 1 - 0.88 * proneW;
        } else {
          proneStiffMul = 1 - 0.16 * proneW;
          proneGravAdd = 0.18 * proneW;
        }
      }

      // Al estar en movimiento rápido o viento fuerte, aflojar un poquito stiffness para mayor fluidez
      const motionSoften = hasInertia ? Math.max(0.76, 1 - Math.min(0.24, this.inertiaVec.length() * 0.16)) : 1.0;
      s.stiffness = Math.max(0.10, Math.min(3.2, e.baseStiffness * fm * proneStiffMul * motionSoften));
      s.dragForce = Math.max(0.12, Math.min(0.92, e.baseDragForce + (e.family === 'chaqueta' ? 0.12 * proneW : 0)));

      const gPow = Math.max(0.02, e.baseGravityPower * gravMul * proneGravScale + proneGravAdd);
      let gx = e.baseGravityDir.x * gPow;
      let gy = e.baseGravityDir.y * gPow;
      let gz = e.baseGravityDir.z * gPow;

      // Micro-brisa ambiental continua (pelo y falda siempre con vida sutil)
      if (def.breezeGain > 0 && proneW < 0.5) {
        const bg = def.breezeGain * (1 - proneW);
        gx += breezeX * bg;
        gz += breezeZ * bg;
      }

      // Inercia real del movimiento de ventana / arrastre / caída
      if (hasInertia && def.inertiaGain > 0) {
        gx += this.inertiaVec.x * def.inertiaGain;
        gy += this.inertiaVec.y * def.inertiaGain;
        gz += this.inertiaVec.z * def.inertiaGain;
      }

      // Viento manual / ráfaga [efecto:viento]
      if (gust > 0.005 && e.family !== 'busto') {
        const wf = e.family === 'pelo' ? 0.55 : e.family === 'chaqueta' ? 0.72 : 0.45;
        gx += this.windDir.x * gust * wf;
        gy += this.windDir.y * gust * wf * 0.25;
        gz += this.windDir.z * gust * wf;
      }

      const mag = Math.hypot(gx, gy, gz);
      if (mag > 1e-4) {
        s.gravityDir.set(gx / mag, gy / mag, gz / mag);
        s.gravityPower = Math.min(2.6, mag);
      } else {
        s.gravityDir.copy(e.baseGravityDir);
        s.gravityPower = Math.min(2.0, gPow);
      }
    }
  }
}
