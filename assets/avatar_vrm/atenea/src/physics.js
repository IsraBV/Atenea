import * as THREE from 'three';

// Controlador de física SpringBone en vivo:
// - Clasifica cadenas por familia (pelo, chaqueta/CoatTail, mangas, capucha, busto)
// - Sliders de suavidad/rigidez por familia y presets (ligera, normal, pesada, rigida)
// - Ráfagas de viento real sobre las cadenas ([efecto:viento] o slider continuo)

export const PHYSICS_PRESETS = {
  ligera: { physHair: 0.72, physCoat: 0.65, physSleeve: 0.70, physHood: 0.72, physGravity: 1.15 },
  normal: { physHair: 1.00, physCoat: 1.00, physSleeve: 1.00, physHood: 1.00, physGravity: 1.00 },
  pesada: { physHair: 1.25, physCoat: 1.20, physSleeve: 1.25, physHood: 1.30, physGravity: 1.65 },
  rigida: { physHair: 1.65, physCoat: 1.85, physSleeve: 1.75, physHood: 1.80, physGravity: 0.45 },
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

    const mgr = vrm?.springBoneManager;
    if (mgr && mgr.joints) {
      // Reforzar colliders de antebrazos (mangas puffer), manos y muslos para que SIEMPRE empujen la ropa al pasar
      const boostedCols = new Set();
      for (const j of mgr.joints) {
        const s = j.settings;
        if (!s) continue;
        const family = classifyJoint(j);
        const isCoat = family === 'chaqueta';
        // Respetar los radios calibrados del VRM (cero penetración en reposo = cero dobleces bruscos en cadera)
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
        this.entries.push({
          joint: j,
          family,
          isCoatFront: jName.includes('coattailfront') || jName.includes('coatskirtfront'),
          isCoatSide: jName.includes('coattailside') || jName.includes('coatskirtside'),
          baseStiffness: isCoat ? (s.stiffness ?? 0.35) : (s.stiffness ?? 0.5),
          baseGravityPower: s.gravityPower ?? 0.2,
          baseDragForce: s.dragForce ?? 0.35,
          baseGravityDir: s.gravityDir ? s.gravityDir.clone() : new THREE.Vector3(0, -1, 0),
        });
      }
      console.log('[physics] SpringBone joints clasificados:', this.summary(), 'colliders reforzados:', boostedCols.size);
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

  update(dt, lieProg = 0) {
    if (!this.entries.length) return;
    this._t += dt;
    if (this.windBurst > 0) this.windBurst = Math.max(0, this.windBurst - dt);

    // Al estar acostada boca abajo: suavizar la chaqueta y aumentar gravedad hacia abajo
    // para que el faldón caiga pegado sobre la espalda/cadera/muslos en lugar de quedar levantado en el aire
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

    // Ráfaga orgánica de viento (suma slider continuo + ráfaga temporal [efecto:viento])
    const burstEnv = this.windBurst > 0 ? Math.min(1, this.windBurst / 0.6) * (this._burstStrength ?? 1.0) : 0;
    const windBase = (c.physWind ?? 0) + burstEnv;
    const gust = windBase > 0.005
      ? windBase * (0.65 + 0.35 * Math.sin(this._t * 3.1) + 0.20 * Math.sin(this._t * 7.4))
      : 0;

    for (const e of this.entries) {
      const s = e.joint.settings;
      if (!s) continue;
      const fm = mulByFamily[e.family] ?? 1.0;
      // Al acostarse:
      // - CoatTailFront (solapas delanteras) mantiene firmeza y reduce gravedad hacia abajo para NO colgar atravesando el abdomen/barra
      // - CoatTailBack / Side cae suavemente sobre espalda y caderas sin quiebres bruscos
      let proneStiffMul = 1.0;
      let proneGravScale = 1.0;
      let proneGravAdd = 0;
      if (e.family === 'chaqueta' && proneW > 0.001) {
        if (e.isCoatFront || e.isCoatSide) {
          proneStiffMul = 1 + 0.45 * proneW;
          proneGravScale = 1 - 0.92 * proneW;
          proneGravAdd = 0;
        } else {
          proneStiffMul = 1 - 0.18 * proneW;
          proneGravAdd = 0.16 * proneW;
        }
      }
      s.stiffness = Math.max(0.08, Math.min(3.5, e.baseStiffness * fm * proneStiffMul));
      s.dragForce = Math.max(0.05, Math.min(0.95, e.baseDragForce + (e.family === 'chaqueta' ? 0.14 * proneW : 0)));

      if (gust > 0.005 && e.family !== 'busto') {
        const wf = e.family === 'pelo' ? 0.55 : e.family === 'chaqueta' ? 0.72 : 0.45;
        const gPow = e.baseGravityPower * gravMul * proneGravScale + proneGravAdd;
        const gx = e.baseGravityDir.x * gPow + this.windDir.x * gust * wf;
        const gy = e.baseGravityDir.y * gPow + this.windDir.y * gust * wf * 0.25;
        const gz = e.baseGravityDir.z * gPow + this.windDir.z * gust * wf;
        const mag = Math.hypot(gx, gy, gz);
        if (mag > 1e-4) {
          s.gravityDir.set(gx / mag, gy / mag, gz / mag);
          s.gravityPower = Math.min(2.5, mag);
        }
      } else {
        s.gravityDir.copy(e.baseGravityDir);
        s.gravityPower = Math.max(0, Math.min(2.0, e.baseGravityPower * gravMul * proneGravScale + proneGravAdd));
      }
    }
  }
}
