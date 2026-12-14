import * as THREE from 'three';

// Efectos anime procedurales trazados en Canvas (sin imágenes externas) anclados en 3D a la cabeza de Atenea.
// Soporta: estrellas, corazones, notas, sudor, vena (💢), lagrimas, pregunta (?), exclamacion (!), zzz, viento.

function makeCanvasTex(drawFn, size = 128) {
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

function createTextures() {
  return {
    star: makeCanvasTex((ctx, s) => {
      const m = s / 2;
      ctx.save();
      ctx.translate(m, m);
      // Glow
      const g = ctx.createRadialGradient(0, 0, 2, 0, 0, m * 0.85);
      g.addColorStop(0, 'rgba(255,245,160,0.95)');
      g.addColorStop(0.5, 'rgba(255,220,70,0.45)');
      g.addColorStop(1, 'rgba(255,220,70,0)');
      ctx.fillStyle = g;
      ctx.beginPath(); ctx.arc(0, 0, m * 0.85, 0, Math.PI * 2); ctx.fill();
      // 4-point anime sparkle
      ctx.fillStyle = '#fff59d';
      ctx.strokeStyle = '#f59e0b';
      ctx.lineWidth = 4;
      ctx.beginPath();
      for (let i = 0; i < 8; i++) {
        const ang = (i * Math.PI) / 4;
        const r = i % 2 === 0 ? m * 0.72 : m * 0.20;
        const x = Math.cos(ang) * r, y = Math.sin(ang) * r;
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      ctx.closePath(); ctx.fill(); ctx.stroke();
      ctx.restore();
    }),

    heart: makeCanvasTex((ctx, s) => {
      const m = s / 2;
      ctx.save();
      ctx.translate(m, m * 1.06);
      const sc = s * 0.026;
      ctx.beginPath();
      for (let i = 0; i <= 40; i++) {
        const t = (i / 40) * Math.PI * 2;
        const x = 16 * Math.pow(Math.sin(t), 3) * sc;
        const y = -(13 * Math.cos(t) - 5 * Math.cos(2 * t) - 2 * Math.cos(3 * t) - Math.cos(4 * t)) * sc;
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      ctx.closePath();
      const grad = ctx.createLinearGradient(0, -m * 0.6, 0, m * 0.6);
      grad.addColorStop(0, '#ff7eb6');
      grad.addColorStop(1, '#ec4899');
      ctx.fillStyle = grad;
      ctx.fill();
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 4;
      ctx.stroke();
      // Highlight
      ctx.fillStyle = 'rgba(255,255,255,0.65)';
      ctx.beginPath(); ctx.ellipse(-m * 0.22, -m * 0.22, 8, 5, -0.5, 0, Math.PI * 2); ctx.fill();
      ctx.restore();
    }),

    note: makeCanvasTex((ctx, s) => {
      ctx.save();
      ctx.font = `bold ${Math.round(s * 0.72)}px "Segoe UI Symbol", sans-serif`;
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.lineWidth = 8; ctx.strokeStyle = '#ffffff';
      ctx.strokeText('♪', s / 2, s / 2);
      ctx.fillStyle = '#c084fc';
      ctx.fillText('♪', s / 2, s / 2);
      ctx.restore();
    }),

    sweat: makeCanvasTex((ctx, s) => {
      const m = s / 2;
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(m, s * 0.12);
      ctx.bezierCurveTo(s * 0.78, s * 0.52, s * 0.80, s * 0.86, m, s * 0.88);
      ctx.bezierCurveTo(s * 0.20, s * 0.86, s * 0.22, s * 0.52, m, s * 0.12);
      ctx.closePath();
      const g = ctx.createLinearGradient(m, s * 0.12, m, s * 0.88);
      g.addColorStop(0, '#e0f2fe');
      g.addColorStop(1, '#38bdf8');
      ctx.fillStyle = g;
      ctx.fill();
      ctx.strokeStyle = '#0284c7';
      ctx.lineWidth = 4;
      ctx.stroke();
      ctx.fillStyle = 'rgba(255,255,255,0.85)';
      ctx.beginPath(); ctx.ellipse(m - 10, s * 0.62, 6, 13, 0.2, 0, Math.PI * 2); ctx.fill();
      ctx.restore();
    }),

    vein: makeCanvasTex((ctx, s) => {
      const m = s / 2;
      ctx.save();
      ctx.translate(m, m);
      ctx.lineCap = 'round';
      // 4 curved anime anger arcs (💢)
      const drawArc = (rot) => {
        ctx.save();
        ctx.rotate(rot);
        ctx.beginPath();
        ctx.moveTo(10, -34);
        ctx.quadraticCurveTo(10, -10, 34, -10);
        ctx.strokeStyle = '#ffffff'; ctx.lineWidth = 14; ctx.stroke();
        ctx.strokeStyle = '#ef4444'; ctx.lineWidth = 8; ctx.stroke();
        ctx.restore();
      };
      for (let i = 0; i < 4; i++) drawArc((i * Math.PI) / 2);
      ctx.restore();
    }),

    tear: makeCanvasTex((ctx, s) => {
      const m = s / 2;
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(m, s * 0.18);
      ctx.bezierCurveTo(s * 0.74, s * 0.56, s * 0.74, s * 0.86, m, s * 0.86);
      ctx.bezierCurveTo(s * 0.26, s * 0.86, s * 0.26, s * 0.56, m, s * 0.18);
      ctx.closePath();
      ctx.fillStyle = 'rgba(125, 211, 252, 0.92)';
      ctx.fill();
      ctx.strokeStyle = '#ffffff'; ctx.lineWidth = 4; ctx.stroke();
      ctx.restore();
    }),

    question: makeCanvasTex((ctx, s) => {
      ctx.save();
      ctx.font = `900 ${Math.round(s * 0.76)}px "Segoe UI", system-ui, sans-serif`;
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.lineWidth = 10; ctx.strokeStyle = '#ffffff';
      ctx.strokeText('?', s / 2, s / 2 + 4);
      ctx.fillStyle = '#a78bfa';
      ctx.fillText('?', s / 2, s / 2 + 4);
      ctx.restore();
    }),

    exclamation: makeCanvasTex((ctx, s) => {
      ctx.save();
      ctx.font = `900 ${Math.round(s * 0.78)}px "Segoe UI", system-ui, sans-serif`;
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.lineWidth = 10; ctx.strokeStyle = '#ffffff';
      ctx.strokeText('!', s / 2, s / 2 + 4);
      ctx.fillStyle = '#f43f5e';
      ctx.fillText('!', s / 2, s / 2 + 4);
      ctx.restore();
    }),

    zzz: makeCanvasTex((ctx, s) => {
      ctx.save();
      ctx.font = `900 ${Math.round(s * 0.66)}px "Segoe UI", system-ui, sans-serif`;
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.lineWidth = 10; ctx.strokeStyle = '#1e293b';
      ctx.strokeText('Z', s / 2, s / 2);
      ctx.fillStyle = '#bae6fd';
      ctx.fillText('Z', s / 2, s / 2);
      ctx.restore();
    }),

    wind: makeCanvasTex((ctx, s) => {
      ctx.save();
      const g = ctx.createLinearGradient(0, s / 2, s, s / 2);
      g.addColorStop(0, 'rgba(255,255,255,0)');
      g.addColorStop(0.5, 'rgba(224,242,254,0.75)');
      g.addColorStop(1, 'rgba(255,255,255,0)');
      ctx.strokeStyle = g;
      ctx.lineWidth = 7;
      ctx.lineCap = 'round';
      ctx.beginPath();
      ctx.moveTo(8, s * 0.55);
      ctx.bezierCurveTo(s * 0.35, s * 0.35, s * 0.65, s * 0.68, s - 8, s * 0.45);
      ctx.stroke();
      ctx.restore();
    }),
  };
}

export const EFFECT_NAMES = [
  'estrellas', 'corazones', 'notas', 'sudor', 'vena',
  'lagrimas', 'pregunta', 'exclamacion', 'zzz', 'viento',
];

export class Effects {
  constructor(vrm, scene, cfg) {
    this.vrm = vrm;
    this.scene = scene;
    this.cfg = cfg;
    this.headBone = vrm.humanoid?.getRawBoneNode('head') || vrm.humanoid?.getNormalizedBoneNode('head') || null;
    this.textures = createTextures();
    this.group = new THREE.Group();
    this.group.renderOrder = 20;
    scene.add(this.group);

    this.particles = [];
    this.continuous = null;  // efecto ligado a la emoción actual
    this.burst = null;       // { name, ttl } disparado manualmente o por [efecto:...]
    this.spawnAccum = 0;
    this._headPos = new THREE.Vector3(0, 1.46, 0);
  }

  setEmotionEffect(name) {
    const next = name && EFFECT_NAMES.includes(name) ? name : null;
    if (next && next !== this.continuous) {
      this.spawnAccum = 0.55; // respuesta rápida al iniciar el efecto continuo (p. ej. Z z z)
    }
    this.continuous = next;
  }

  trigger(name, duration = 3.2) {
    const n = String(name || '').toLowerCase().trim();
    if (!EFFECT_NAMES.includes(n)) return false;
    this.burst = { name: n, ttl: duration };
    // Emisión inmediata para respuesta instantánea
    this._spawnBatch(n, true);
    return true;
  }

  clear() {
    this.continuous = null;
    this.burst = null;
  }

  _addSprite(texKey, { pos, vel, scale, life, spin = 0, pulse = 0, sway = 0, gravity = 0, aspect = 1, grow = 0 }) {
    const mat = new THREE.SpriteMaterial({
      map: this.textures[texKey],
      transparent: true,
      depthTest: false,
      depthWrite: false,
      opacity: 0,
    });
    const sp = new THREE.Sprite(mat);
    sp.position.copy(pos);
    sp.scale.set(scale * aspect, scale, 1);
    sp.renderOrder = 25;
    this.group.add(sp);
    this.particles.push({
      sp, mat, vel, baseScale: scale, aspect, life, age: 0, spin, pulse, sway, gravity, grow, phase: Math.random() * 6.28,
    });
  }

  _spawnBatch(name, immediate = false) {
    if (this.headBone) this.headBone.getWorldPosition(this._headPos);
    const H = this._headPos;
    const sc = this.cfg.fxScale ?? 1.0;

    switch (name) {
      case 'estrellas': {
        const count = immediate ? 4 : 1;
        for (let i = 0; i < count; i++) {
          const side = Math.random() < 0.5 ? -1 : 1;
          this._addSprite('star', {
            pos: new THREE.Vector3(H.x + side * (0.11 + Math.random() * 0.11), H.y + 0.02 + Math.random() * 0.14, H.z + 0.08),
            vel: new THREE.Vector3(side * 0.03, 0.07 + Math.random() * 0.05, 0),
            scale: (0.048 + Math.random() * 0.032) * sc,
            life: 1.0 + Math.random() * 0.5,
            spin: (Math.random() - 0.5) * 2.5,
            pulse: 6.0,
          });
        }
        break;
      }
      case 'corazones': {
        const count = immediate ? 3 : 1;
        for (let i = 0; i < count; i++) {
          this._addSprite('heart', {
            pos: new THREE.Vector3(H.x + (Math.random() - 0.5) * 0.24, H.y + 0.04 + Math.random() * 0.10, H.z + 0.08),
            vel: new THREE.Vector3((Math.random() - 0.5) * 0.02, 0.09 + Math.random() * 0.04, 0),
            scale: (0.055 + Math.random() * 0.028) * sc,
            life: 1.5 + Math.random() * 0.5,
            sway: 0.05,
            pulse: 3.0,
          });
        }
        break;
      }
      case 'notas': {
        this._addSprite('note', {
          pos: new THREE.Vector3(H.x + (Math.random() < 0.5 ? -1 : 1) * (0.12 + Math.random() * 0.08), H.y + 0.06, H.z + 0.08),
          vel: new THREE.Vector3(0.02 * (Math.random() - 0.5), 0.09, 0),
          scale: 0.065 * sc,
          life: 1.4,
          sway: 0.06,
        });
        break;
      }
      case 'sudor': {
        this._addSprite('sweat', {
          pos: new THREE.Vector3(H.x + 0.098, H.y + 0.095, H.z + 0.085),
          vel: new THREE.Vector3(0.004, -0.055, 0),
          scale: 0.052 * sc,
          life: 1.05,
          gravity: 0.05,
        });
        break;
      }
      case 'vena': {
        // Vena 💢 pulsando en la sien izquierda/superior
        if (this.particles.filter((p) => p.mat.map === this.textures.vein).length < 1) {
          this._addSprite('vein', {
            pos: new THREE.Vector3(H.x - 0.088, H.y + 0.115, H.z + 0.095),
            vel: new THREE.Vector3(0, 0.002, 0),
            scale: 0.068 * sc,
            life: 1.35,
            pulse: 11.0,
          });
        }
        break;
      }
      case 'lagrimas': {
        for (const sgn of [-1, 1]) {
          this._addSprite('tear', {
            pos: new THREE.Vector3(H.x + sgn * 0.044, H.y + 0.036, H.z + 0.095),
            vel: new THREE.Vector3(sgn * 0.012, -0.04, 0),
            scale: 0.034 * sc,
            life: 0.95,
            gravity: 0.22,
          });
        }
        break;
      }
      case 'pregunta': {
        if (this.particles.filter((p) => p.mat.map === this.textures.question).length < 1) {
          this._addSprite('question', {
            pos: new THREE.Vector3(H.x + 0.115, H.y + 0.165, H.z + 0.06),
            vel: new THREE.Vector3(0, 0.025, 0),
            scale: 0.085 * sc,
            life: 1.35,
            pulse: 5.0,
          });
        }
        break;
      }
      case 'exclamacion': {
        if (this.particles.filter((p) => p.mat.map === this.textures.exclamation).length < 1) {
          this._addSprite('exclamation', {
            pos: new THREE.Vector3(H.x + 0.105, H.y + 0.175, H.z + 0.06),
            vel: new THREE.Vector3(0, 0.04, 0),
            scale: 0.095 * sc,
            life: 1.05,
            pulse: 9.0,
          });
        }
        break;
      }
      case 'zzz': {
        // Si la cabeza está desplazada a la derecha (acostada en 3/4), flotar hacia arriba-izquierda para quedar siempre dentro del marco
        const driftX = H.x > 0.10 ? -0.028 : 0.024;
        const offX = H.x > 0.10 ? -0.035 : 0.055;
        this._addSprite('zzz', {
          pos: new THREE.Vector3(H.x + offX + (Math.random() - 0.5) * 0.035, H.y + 0.15, H.z + 0.09),
          vel: new THREE.Vector3(driftX, 0.095, 0),
          scale: (0.068 + Math.random() * 0.016) * sc,
          life: 2.35,
          sway: 0.034,
          grow: 0.72,
        });
        break;
      }
      case 'viento': {
        const count = immediate ? 4 : 1;
        for (let i = 0; i < count; i++) {
          this._addSprite('wind', {
            pos: new THREE.Vector3(H.x - 0.55, 0.55 + Math.random() * 1.05, H.z + 0.15),
            vel: new THREE.Vector3(1.15 + Math.random() * 0.45, (Math.random() - 0.5) * 0.08, 0),
            scale: 0.09 * sc,
            aspect: 3.2,
            life: 0.95,
          });
        }
        break;
      }
    }
  }

  update(dt) {
    if (this.cfg.fxEnabled === false) {
      this.group.visible = false;
      return;
    }
    this.group.visible = true;

    if (this.burst) {
      this.burst.ttl -= dt;
      if (this.burst.ttl <= 0) this.burst = null;
    }

    const active = this.burst?.name || this.continuous;
    if (active) {
      const rates = {
        estrellas: 0.28, corazones: 0.38, notas: 0.48, sudor: 0.95,
        vena: 0.65, lagrimas: 0.42, pregunta: 1.15, exclamacion: 1.1,
        zzz: 0.62, viento: 0.22,
      };
      this.spawnAccum += dt;
      const interval = rates[active] ?? 0.45;
      if (this.spawnAccum >= interval) {
        this.spawnAccum = 0;
        this._spawnBatch(active, false);
      }
    }

    for (let i = this.particles.length - 1; i >= 0; i--) {
      const p = this.particles[i];
      p.age += dt;
      if (p.age >= p.life) {
        this.group.remove(p.sp);
        p.mat.dispose();
        this.particles.splice(i, 1);
        continue;
      }
      const u = p.age / p.life;
      p.vel.y -= p.gravity * dt;
      p.sp.position.x += (p.vel.x + Math.sin(p.age * 4.5 + p.phase) * p.sway) * dt;
      p.sp.position.y += p.vel.y * dt;
      p.sp.position.z += p.vel.z * dt;

      // Fade in rápido (15%) y fade out suave (último 30%)
      const fadeIn = Math.min(1, u / 0.15);
      const fadeOut = u > 0.7 ? Math.max(0, 1 - (u - 0.7) / 0.3) : 1;
      p.mat.opacity = fadeIn * fadeOut * 0.95;

      const pulseMul = p.pulse ? (1 + Math.sin(p.age * p.pulse) * 0.16) : 1;
      const growMul = p.grow ? (0.65 + p.grow * u) : 1;
      const popScale = p.baseScale * (0.6 + 0.4 * fadeIn) * pulseMul * growMul;
      p.sp.scale.set(popScale * p.aspect, popScale, 1);
      if (p.spin) p.mat.rotation += p.spin * dt;
    }
  }
}
