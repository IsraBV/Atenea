import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { VRMAnimationLoaderPlugin, createVRMAnimationClip } from '@pixiv/three-vrm-animation';
import { damp } from './util.js';

const ANIM_BASE_URL = '/overlay/vrm/animations';
const MANIFEST_URL = `${ANIM_BASE_URL}/animations_manifest.json`;

// Huesos permitidos en Capa 1 (gestos de tren superior): nunca mueven caderas ni piernas
const UPPER_BODY_HUMANOID_BONES = [
  'spine', 'chest', 'upperChest', 'neck', 'head',
  'leftShoulder', 'rightShoulder',
  'leftUpperArm', 'rightUpperArm',
  'leftLowerArm', 'rightLowerArm',
  'leftHand', 'rightHand',
  'leftThumbMetacarpal', 'leftThumbProximal', 'leftThumbDistal',
  'leftIndexProximal', 'leftIndexIntermediate', 'leftIndexDistal',
  'leftMiddleProximal', 'leftMiddleIntermediate', 'leftMiddleDistal',
  'leftRingProximal', 'leftRingIntermediate', 'leftRingDistal',
  'leftLittleProximal', 'leftLittleIntermediate', 'leftLittleDistal',
  'rightThumbMetacarpal', 'rightThumbProximal', 'rightThumbDistal',
  'rightIndexProximal', 'rightIndexIntermediate', 'rightIndexDistal',
  'rightMiddleProximal', 'rightMiddleIntermediate', 'rightMiddleDistal',
  'rightRingProximal', 'rightRingIntermediate', 'rightRingDistal',
  'rightLittleProximal', 'rightLittleIntermediate', 'rightLittleDistal',
];

function normText(s) {
  return String(s || '')
    .trim()
    .toLowerCase()
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '');
}

/**
 * Motor de animación híbrido en 3 capas para Atenea VRM:
 * - Capa 0 (Postura Base): AnimationMixer sobre clips .vrma (XR Animator) con crossFadeTo SLERP y grafo de transiciones.
 * - Capa 1 (Gestos Tren Superior): Clips .vrma enmascarados de cintura para arriba (permite gesticular sentada/cruzada/acostada).
 * - Capa 2 (Vida Aditiva): cede suavemente el control a procedural.js cuando no hay clip .vrma o aplica vida aditiva encima.
 */
export class AvatarAnimator {
  constructor({ vrm, states, gestures, face = null, onRequestState = null }) {
    this.vrm = vrm;
    this.states = states;
    this.gestures = gestures;
    this.face = face;
    this.onRequestState = onRequestState;

    this.mixer = new THREE.AnimationMixer(vrm.scene);
    this.loader = new GLTFLoader();
    this.loader.register((parser) => new VRMAnimationLoaderPlugin(parser));

    this.manifest = { defaultFade: 0.48, postureCooldownSec: 1.6, clips: {} };
    this.clipCache = new Map();       // file -> THREE.AnimationClip | null (null = no existe en disco todavía)
    this.upperClipCache = new Map();  // file -> THREE.AnimationClip (enmascarado solo tren superior)
    this._upperNodeNames = this._collectUpperBodyNodeNames();

    this.currentPosture = 'stand';
    this.activeBaseId = null;
    this.activeBaseAction = null;
    this.activeUpperAction = null;
    this._activeOneShot = false;
    this._returnToBaseId = null;
    this._queue = [];                 // secuencia de transición [ { id, clip, fade, loop, onDone } ]
    this._lastPostureChangeAt = 0;
    this._lastServerAnim = '';
    this.baseBlend = 0;               // 0 = procedural pleno, 1 = clip .vrma domina Capa 0
    this.onTransition = null;         // callback (fadeSec) -> dispara PoseInertializer
    this._onFinished = (e) => this._handleActionFinished(e);
    this.mixer.addEventListener('finished', this._onFinished);
  }

  _collectUpperBodyNodeNames() {
    const names = new Set();
    const h = this.vrm.humanoid;
    if (!h) return names;
    for (const bn of UPPER_BODY_HUMANOID_BONES) {
      const normNode = h.getNormalizedBoneNode(bn);
      if (normNode?.name) names.add(normNode.name);
      const rawNode = h.getRawBoneNode(bn);
      if (rawNode?.name) names.add(rawNode.name);
    }
    return names;
  }

  async init() {
    try {
      const r = await fetch(`${MANIFEST_URL}?v=${Date.now()}`, { cache: 'no-store' });
      if (r.ok) {
        const data = await r.json();
        if (data && typeof data === 'object') {
          this.manifest = {
            defaultFade: Number(data.defaultFade) || 0.48,
            postureCooldownSec: Number(data.postureCooldownSec) || 1.6,
            clips: data.clips || {},
          };
        }
      }
    } catch (err) {
      console.warn('[animator] No se pudo cargar animations_manifest.json:', err);
    }
  }

  get hasActiveBaseClip() {
    return this.baseBlend > 0.02;
  }

  listCatalog() {
    return Object.entries(this.manifest.clips || {}).map(([id, meta]) => ({
      id,
      file: meta.file,
      layer: meta.layer,
      posture: meta.posture || null,
      loop: !!meta.loop,
      fallbackState: meta.fallbackState || null,
      tags: meta.tags || [],
    }));
  }

  /** Resuelve un ID exacto, archivo .vrma o frase natural ("cruzar piernas", "sentarse") al clip del manifiesto. */
  resolveClipEntry(query) {
    const raw = String(query || '').trim();
    if (!raw) return null;
    const clips = this.manifest.clips || {};
    if (clips[raw]) return { id: raw, meta: clips[raw] };

    const q = normText(raw);
    const stem = normText(raw.replace(/\.(vrma|bvh|vmd)$/i, ''));
    if (clips[stem]) return { id: stem, meta: clips[stem] };

    // Coincidencia por archivo o tags
    let best = null;
    let bestScore = 0;
    for (const [id, meta] of Object.entries(clips)) {
      const idN = normText(id);
      const fileN = normText(meta.file || '');
      if (idN === q || fileN === q) return { id, meta };
      let score = 0;
      if (q.includes(idN) || idN.includes(q)) score += 60;
      for (const tag of meta.tags || []) {
        const tn = normText(tag);
        if (!tn) continue;
        if (q === tn) score += 100;
        else if (q.includes(tn) || tn.includes(q)) score += 40;
      }
      if (score > bestScore) {
        bestScore = score;
        best = { id, meta };
      }
    }
    if (best && bestScore >= 40) return best;

    // Archivo .vrma personalizado importado con XR Animator que aún no está en el manifest
    if (raw.toLowerCase().endsWith('.vrma')) {
      return {
        id: stem || raw,
        meta: {
          file: raw,
          layer: 'base_posture',
          posture: 'custom',
          loop: true,
          fade: this.manifest.defaultFade,
        },
      };
    }
    return null;
  }

  /** Carga y convierte un archivo .vrma en THREE.AnimationClip compatible con el VRM actual. */
  async loadVrmaClip(file, { upperBodyOnly = false } = {}) {
    if (!file || !file.toLowerCase().endsWith('.vrma')) return null;
    const cache = upperBodyOnly ? this.upperClipCache : this.clipCache;
    if (cache.has(file)) return cache.get(file);

    let baseClip = this.clipCache.get(file);
    if (baseClip === undefined) {
      try {
        const url = `${ANIM_BASE_URL}/${encodeURIComponent(file)}?v=${this.manifest.version || 1}`;
        const gltf = await this.loader.loadAsync(url);
        const vrmAnims = gltf.userData?.vrmAnimations;
        if (!vrmAnims || !vrmAnims.length) {
          this.clipCache.set(file, null);
          return null;
        }
        baseClip = createVRMAnimationClip(vrmAnims[0], this.vrm);
        baseClip.name = file;
        this.clipCache.set(file, baseClip);
      } catch (_) {
        // Archivo .vrma aún no capturado en XR Animator -> usar fallback procedural limpio
        this.clipCache.set(file, null);
        return null;
      }
    }
    if (!baseClip) return null;
    if (!upperBodyOnly) return baseClip;

    // Filtrar tracks a solo tren superior (Capa 1)
    const maskedTracks = baseClip.tracks.filter((tr) => {
      const nodeName = String(tr.name || '').split('.')[0];
      return this._upperNodeNames.has(nodeName);
    });
    const upperClip = new THREE.AnimationClip(`${file}#upper`, baseClip.duration, maskedTracks);
    this.upperClipCache.set(file, upperClip);
    return upperClip;
  }

  /** Busca el camino más corto en el grafo de transiciones (ej. lie -> stand -> sit -> sit_crossed). */
  _findTransitionPath(fromPosture, toPosture) {
    if (!fromPosture || !toPosture || fromPosture === toPosture) return [];
    const transitions = Object.entries(this.manifest.clips || {})
      .filter(([, m]) => m.layer === 'transition' && m.fromPosture && m.toPosture)
      .map(([id, meta]) => ({ id, meta }));

    const queue = [[fromPosture, []]];
    const visited = new Set([fromPosture]);
    while (queue.length) {
      const [cur, path] = queue.shift();
      for (const tr of transitions) {
        if (tr.meta.fromPosture !== cur) continue;
        const nextP = tr.meta.toPosture;
        const nextPath = [...path, tr];
        if (nextP === toPosture) return nextPath;
        if (!visited.has(nextP)) {
          visited.add(nextP);
          queue.push([nextP, nextPath]);
        }
      }
    }
    return [];
  }

  _applyPairedEmotion(meta, clipDuration = 3.5, isLoop = false) {
    if (!this.face || !meta?.emotion) return;
    const emo = String(meta.emotion).trim();
    if (!emo) return;
    const intensity = Number.isFinite(meta.emotionIntensity) ? meta.emotionIntensity : 0.95;
    const ttl = isLoop ? 8.0 : Math.max(2.2, (clipDuration || 3.2) + 0.55);
    this.face.setEmotion(emo, intensity, { ttl });
  }

  _startBaseAction(id, clip, { fade = 0.48, loop = true, oneShot = false, meta = null, timeScale = 1 } = {}) {
    const nextAction = this.mixer.clipAction(clip);
    nextAction.reset();
    nextAction.setLoop(loop ? THREE.LoopRepeat : THREE.LoopOnce, loop ? Infinity : 1);
    // Siempre clampWhenFinished en clips no-loop para evitar pop instantáneo a T-pose antes del fadeOut
    nextAction.clampWhenFinished = !loop;
    nextAction.enabled = true;
    nextAction.setEffectiveTimeScale(Math.max(0.25, Math.min(2.2, Number(timeScale) || 1)));
    nextAction.setEffectiveWeight(1);
    nextAction.play();

    const safeFade = Math.max(0.16, fade);
    if (this.activeBaseAction && this.activeBaseAction !== nextAction) {
      this.activeBaseAction.crossFadeTo(nextAction, safeFade, false);
    } else if (fade > 0.05) {
      nextAction.fadeIn(safeFade);
    }
    this.activeBaseAction = nextAction;
    this.activeBaseId = id;
    this._activeOneShot = !!oneShot;
    this.onTransition?.(Math.min(0.28, safeFade * 0.65));
    if (meta) this._applyPairedEmotion(meta, clip.duration, loop);
  }

  /** Ajusta suavemente la velocidad de reproducción del clip activo (p. ej. sincronizar caminata mocap con px/s reales). */
  setActiveTimeScale(scale = 1.0) {
    if (!this.activeBaseAction) return;
    const clamped = Math.max(0.10, Math.min(1.65, Number(scale) || 1.0));
    this.activeBaseAction.setEffectiveTimeScale(clamped);
  }

  _handleActionFinished(e) {
    const finished = e?.action;
    if (finished && finished === this.activeUpperAction) {
      finished.fadeOut(0.24);
      this.activeUpperAction = null;
      return;
    }
    if (finished && finished === this.activeBaseAction) {
      if (this._queue.length > 0) {
        const next = this._queue.shift();
        this._startBaseAction(next.id, next.clip, { fade: next.fade, loop: next.loop, oneShot: !!next.oneShot, meta: next.meta });
        if (next.posture) this.currentPosture = next.posture;
        return;
      }
      if (this._activeOneShot) {
        this._activeOneShot = false;
        const retId = this._returnToBaseId;
        this._returnToBaseId = null;
        if (retId && retId !== this.activeBaseId) {
          this.play(retId, { force: true, fade: 0.45 }).catch(() => this.stopBaseClip(0.42));
        } else {
          this.stopBaseClip(0.42);
        }
      }
    }
  }

  /**
   * Reproduce una postura, transición o gesto (por ID, archivo .vrma o lenguaje natural).
   * Si el .vrma existe, ejecuta mezcla SLERP con grafo de transiciones; si aún no existe,
   * activa automáticamente su postura/gesto procedural mejorado sin errores.
   */
  async play(query, { force = false, fade = null } = {}) {
    const entry = this.resolveClipEntry(query);
    if (!entry) return { ok: false, reason: 'not_found', query };

    const { id, meta } = entry;
    const fadeSec = fade ?? meta.fade ?? this.manifest.defaultFade;

    // Capa 1: Gesto de tren superior (se superpone encima de cualquier postura)
    if (meta.layer === 'upper_body_gesture') {
      const upperClip = await this.loadVrmaClip(meta.file, { upperBodyOnly: true });
      if (upperClip && upperClip.tracks.length > 0) {
        const act = this.mixer.clipAction(upperClip);
        act.reset();
        act.setLoop(THREE.LoopOnce, 1);
        act.clampWhenFinished = false;
        act.enabled = true;
        act.setEffectiveWeight(1);
        act.play();
        if (this.activeUpperAction && this.activeUpperAction !== act) {
          this.activeUpperAction.crossFadeTo(act, Math.max(0.15, fadeSec), false);
        } else {
          act.fadeIn(Math.max(0.15, fadeSec));
        }
        this.activeUpperAction = act;
        return { ok: true, mode: 'vrma_upper', id };
      }
      // Fallback limpio al motor de gestos PCHIP / estado procedural
      if (meta.fallbackGesture && this.gestures) {
        this.gestures.play(meta.fallbackGesture);
        return { ok: true, mode: 'procedural_gesture', id, fallback: meta.fallbackGesture };
      }
      if (meta.fallbackState && this.states) {
        this.states.set(meta.fallbackState);
        return { ok: true, mode: 'procedural_state', id, fallback: meta.fallbackState };
      }
      return { ok: false, reason: 'clip_missing_no_fallback', id };
    }

    // Acción expresiva de cuerpo completo (one-shot .vrma con emoción facial sincronizada y retorno suave)
    if (meta.layer === 'full_body_action') {
      // Si el clip requiere estar de pie y Atenea está sentada/acostada, primero levantarse biomecánicamente!
      const curSt = this.states?.name || 'idle';
      const isLow = curSt === 'lie_down' || curSt.startsWith('sit_');
      if (isLow && meta.posture === 'stand' && this.onRequestState && this.onDeferClipAfterRise) {
        this.onDeferClipAfterRise(id, fadeSec);
        this.onRequestState('idle', 0.30);
        return { ok: true, mode: 'deferred_after_rise', id };
      }
      const actClip = await this.loadVrmaClip(meta.file, { upperBodyOnly: false });
      if (actClip) {
        if (!this._activeOneShot && this.activeBaseId) {
          const prevMeta = this.manifest.clips?.[this.activeBaseId];
          // Nunca restaurar un clip de caminata al terminar una acción expresiva one-shot (evita caminar en el lugar)
          this._returnToBaseId = (prevMeta && prevMeta.loop && prevMeta.posture !== 'walk') ? this.activeBaseId : null;
        }
        this._queue = [];
        this._startBaseAction(id, actClip, { fade: fadeSec, loop: false, oneShot: true, meta });
        return { ok: true, mode: 'vrma_action', id, duration: actClip.duration, emotion: meta.emotion || null };
      }
    }

    // Capa 0: Postura base con protección de cooldown para autonomía de la IA
    const now = performance.now() / 1000;
    if (!force && (now - this._lastPostureChangeAt) < this.manifest.postureCooldownSec && this.activeBaseId === id) {
      return { ok: true, mode: 'cooldown_keep', id };
    }
    this._lastPostureChangeAt = now;

    const targetClip = await this.loadVrmaClip(meta.file, { upperBodyOnly: false });
    if (targetClip) {
      // Construir cola de transición automática (solo los clips intermedios que existan en disco)
      const path = this._findTransitionPath(this.currentPosture, meta.posture);
      const chain = [];
      for (const step of path) {
        const trClip = await this.loadVrmaClip(step.meta.file, { upperBodyOnly: false });
        if (trClip) {
          chain.push({
            id: step.id,
            clip: trClip,
            fade: step.meta.fade ?? 0.28,
            loop: false,
            posture: step.meta.toPosture,
          });
        }
      }
      chain.push({
        id,
        clip: targetClip,
        fade: fadeSec,
        loop: meta.loop !== false,
        oneShot: meta.loop === false,
        posture: meta.posture || this.currentPosture,
        meta,
      });

      this._queue = chain.slice(1);
      const first = chain[0];
      this._startBaseAction(first.id, first.clip, { fade: first.fade, loop: first.loop, oneShot: !!first.oneShot, meta: first.meta });
      if (first.posture) this.currentPosture = first.posture;
      return { ok: true, mode: 'vrma_base', id, steps: chain.map((s) => s.id), emotion: meta.emotion || null };
    }

    // Fallback transparente al estado procedural mejorado (usando el grafo biomecánico de transiciones si existe)
    this.stopBaseClip(fadeSec);
    if (meta.posture) this.currentPosture = meta.posture;
    if (meta.fallbackState) {
      if (this.onRequestState) {
        this.onRequestState(meta.fallbackState, fadeSec);
      } else if (this.states) {
        this.states.set(meta.fallbackState);
      }
      return { ok: true, mode: 'procedural_fallback', id, state: meta.fallbackState };
    }
    return { ok: false, reason: 'clip_missing', id };
  }

  stopBaseClip(fade = 0.42) {
    this._queue = [];
    this._activeOneShot = false;
    this._returnToBaseId = null;
    if (this.activeBaseAction) {
      const f = Math.max(0.14, fade);
      this.activeBaseAction.fadeOut(f);
      this.activeBaseAction = null;
      this.activeBaseId = null;
      this.onTransition?.(Math.min(0.24, f * 0.6));
    }
  }

  /** Sincroniza comandos de animación enviados por control_avatar / xr_animator desde /overlay/vrm/estado. */
  syncFromServer(animName) {
    const clean = String(animName || '').trim();
    if (!clean || clean === this._lastServerAnim) return;
    this._lastServerAnim = clean;
    this.play(clean, { force: true }).catch(() => {});
  }

  update(dt) {
    const wantBlend = this.activeBaseAction ? 1 : 0;
    this.baseBlend = damp(this.baseBlend, wantBlend, wantBlend > this.baseBlend ? 5.5 : 4.2, dt);
    if (this.baseBlend < 0.002) this.baseBlend = 0;
    if (this.baseBlend > 0.001 || this.activeUpperAction) {
      this.mixer.update(dt);
    }
  }
}
