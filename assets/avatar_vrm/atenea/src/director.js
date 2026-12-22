import { parseTags, autoActions } from './text.js?v=3';

// El director convierte el texto del LLM en una línea de tiempo de acciones sobre la voz:
//   prepare(textoCrudo) -> devuelve el texto LIMPIO para el TTS y deja las acciones listas
//   begin(duraciónAudio) -> al empezar el audio; cada acción cae en proporción a su posición en la frase
//   update(dt)           -> se llama en cada cuadro
// Si el modelo no puso gestos, elige uno por palabras clave (con probabilidad y tiempo mínimo entre gestos).
export class Director {
  constructor({ face, states, procedural, gestures, effects = null, physics = null, animator = null, isDesktopMode = false, onSpeakText = null, cfg }) {
    Object.assign(this, { face, states, procedural, gestures, effects, physics, animator, isDesktopMode, onSpeakText, cfg });
    this.now = 0; this.next = null; this.playing = null; this.rehearsing = null;
    this.idleIn = null; this.spoke = false;
    this.lastAny = -99; this.lastByName = {};
    this.lastSeq = 0; this.lastFallback = null;
    this._autoPostureTimer = 26 + Math.random() * 14;
    this._manualPostureUntil = 0;
    this.log = [];     // últimas acciones ejecutadas (para depurar)
  }

  prepare(raw) {
    const r = parseTags(raw);
    let actions = r.actions.slice();
    if (this.cfg.autoGesture !== false) {
      const hasG = actions.some((a) => a.type === 'gesto'), hasE = actions.some((a) => a.type === 'emocion');
      for (const a of autoActions(r.text, { first: !this.spoke })) {
        if (a.type === 'gesto' && hasG) continue;
        if (a.type === 'emocion' && hasE) continue;
        if (a.type === 'gesto') {
          const chance = a.value === 'saludo' && !this.spoke ? 1 : (this.cfg.autoGestureChance ?? 0.8);
          if (Math.random() > chance) continue;
        }
        actions.push(a);
      }
    }
    actions.sort((x, y) => x.frac - y.frac);
    this.next = { text: r.text, actions, hasEmotion: actions.some((a) => a.type === 'emocion') };
    this.warnings = r.warnings;
    return r.text;
  }

  _time(frac, dur) { return frac <= 0.001 ? 0 : Math.min(Math.max(0, dur - 0.4), 0.12 + frac * 0.86 * dur); }

  begin(duration = 0) {
    const n = this.next ?? { actions: [], hasEmotion: false }; this.next = null;
    this.idleIn = null; this.spoke = true;
    // Si estaba caminando al empezar a hablar, detener el clip de caminata para no caminar en el sitio
    if (this.states.name === 'walk' || this.states.name === 'trot') {
      this.animator?.stopBaseClip?.(0.22);
    }
    // Si está sentada o acostada, conservar su postura física al hablar en vez de pararla bruscamente
    const keepPosture = ['sit_taskbar', 'sit_crossed', 'sit_knees', 'sit_chill', 'lie_down', 'grabbed', 'fall', 'landing'].includes(this.states.name);
    if (!keepPosture) this.states.set('speaking');
    this.playing = { events: n.actions.map((a) => ({ ...a, t: this._time(a.frac, duration) })), clock: 0, hasEmotion: n.hasEmotion, i: 0 };
    this._runDue();
  }
  end() { this.playing = null; this.idleIn = 1.2; }   // un respiro entre frases: no vuelve a neutral al instante
  rehearse(raw, seconds = 6) { this.prepare(raw); this.begin(seconds); this.rehearsing = seconds + 0.3; }

  update(dt) {
    this.now += dt;
    if (this.playing) { this.playing.clock += dt; this._runDue(); }
    if (this.rehearsing !== null) { this.rehearsing -= dt; if (this.rehearsing <= 0) { this.rehearsing = null; this.end(); } }
    if (this.idleIn !== null) {
      this.idleIn -= dt;
      if (this.idleIn <= 0) {
        this.idleIn = null;
        // No interrumpir posturas de descanso, caminata ni físicas aéreas al vencer idleIn
        const keepPosture = ['sit_taskbar', 'sit_crossed', 'sit_knees', 'sit_chill', 'lie_down', 'idle_sway', 'walk', 'trot', 'grabbed', 'fall', 'landing', 'perch', 'ledge'].includes(this.states.name);
        if (!keepPosture) this.states.set('idle');
      }
    }

    // Coreografía autónoma suave en Modo Esfera (alterna los 5 balanceos naturales, sentadas y poses con gestos faciales)
    if (this.animator && !this.isDesktopMode && !this.playing && this.now >= this._manualPostureUntil) {
      this._autoPostureTimer -= dt;
      if (this._autoPostureTimer <= 0) {
        this._autoPostureTimer = 22 + Math.random() * 16;
        const pool = [
          'balanceo1', 'balanceo2', 'balanceo3', 'balanceo4', 'balanceo5',
          'idle_sway', 'sit_knees', 'sit_crossed_legs', 'posando', 'sonrisa_timida',
        ];
        const cur = this.animator.activeBaseId || (this.states.name === 'sit_crossed' ? 'sit_crossed_legs' : this.states.name);
        const cands = pool.filter((id) => id !== cur);
        const pick = cands[Math.floor(Math.random() * cands.length)];
        this.animator.play(pick, { force: false }).catch(() => {});
      }
    }
  }

  _runDue() {
    const p = this.playing; if (!p) return;
    while (p.i < p.events.length && p.events[p.i].t <= p.clock) this._run(p.events[p.i++], p);
  }

  _run(a, p) {
    const gap = this.cfg.gestureMinGap ?? 3.5;
    switch (a.type) {
      case 'gesto': {
        if (a.auto && (this.now - this.lastAny < gap || this.now - (this.lastByName[a.value] ?? -99) < 10)) return; // no gesticular de más
        // Si existe clip .vrma para este gesto (tren superior o acción expresiva como reir/saludo), reproducirlo con su cara sincronizada
        if (this.animator) {
          const entry = this.animator.resolveClipEntry(a.value);
          if (entry && (entry.meta?.layer === 'upper_body_gesture' || (entry.meta?.layer === 'full_body_action' && !['sit_taskbar', 'sit_crossed', 'sit_knees', 'sit_chill', 'lie_down'].includes(this.states.name)))) {
            this.animator.play(entry.id, { force: true }).catch(() => {});
            this.lastAny = this.now; this.lastByName[a.value] = this.now;
            break;
          }
        }
        const def = this.gestures.play(a.value, { mirror: a.side === 'izq' });
        if (!def) return;
        this.lastAny = this.now; this.lastByName[a.value] = this.now;
        if (def.emo && !p.hasEmotion && this.cfg.gestureEmotion !== false) this.face.setEmotion(def.emo[0], def.emo[1], { ttl: def.dur });
        if (def.gaze) this.procedural.forceGaze(def.gaze[0], def.gaze[1]);
        break;
      }
      case 'anim': {
        if (this.animator) {
          this._manualPostureUntil = this.now + 45;
          this.animator.play(a.value, { force: true }).catch(() => {});
        }
        break;
      }
      case 'emocion': {
        const r = this.face.setEmotion(a.value, a.amount ?? 1, { ttl: a.ttl });
        if (r?._gaze) this.procedural.forceGaze(r._gaze, 3.5);
        break;
      }
      case 'estado':
        if (this.onRequestState) this.onRequestState(a.value, 0.32);
        else this.states.set(a.value);
        break;
      case 'mirada': this.procedural.forceGaze(a.value, a.amount ?? 3); break;
      case 'efecto': {
        const dur = a.amount ?? 3.5;
        if (a.value === 'viento') {
          this.physics?.triggerWind(1.15, dur);
          this.effects?.trigger('viento', dur);
        } else if (a.value === 'salto') {
          this.procedural?.triggerHop(0.075);
        } else if (a.value === 'temblor') {
          this.procedural?.setEmotionMotion('tremble');
          setTimeout(() => { if (this.face?.activeMotion !== 'tremble') this.procedural?.setEmotionMotion(null); }, dur * 1000);
        } else {
          this.effects?.trigger(a.value, dur);
        }
        break;
      }
    }
    this.log.push(`${a.auto ? '(auto) ' : ''}${a.type}:${a.value}`); if (this.log.length > 12) this.log.shift();
  }

  /** Aplica una emoción aceptando alias en español/inglés (ej. 'alegre', 'serena', 'picara'). */
  setEmotion(emo, intensity = 1) {
    const name = String(emo || 'neutral').trim();
    const r = parseTags(`[emocion:${name}:${intensity}]`);
    const act = r.actions.find((a) => a.type === 'emocion');
    if (act) {
      const res = this.face.setEmotion(act.value, act.amount ?? intensity, { ttl: act.ttl });
      if (res?._gaze) this.procedural.forceGaze(res._gaze, 3.5);
    } else {
      this.face.setEmotion(name, intensity);
    }
  }

  /** Aplica directivas en tiempo real del servidor local (/overlay/avatar/estado) sin pisar clics manuales. */
  applyServerDirective(dir, fallbackEmotion = 'neutral') {
    const fb = String(fallbackEmotion || 'neutral').toLowerCase().trim();
    if (dir && typeof dir === 'object') {
      const seq = Number(dir.seq || 0);
      if (seq > 0 && seq !== this.lastSeq) {
        this.lastSeq = seq;
        this.lastFallback = fb;
        const rawText = String(dir.texto || '').trim();
        if (rawText) {
          const clean = this.prepare(rawText);
          const estDur = Math.max(2.4, Math.min(18, (clean.length || 20) / 13.5 + 1.0));
          if (clean) this.onSpeakText?.(clean, estDur);
          this.begin(estDur);
          return;
        }
        const tags = [];
        if (dir.emocion) tags.push(`[emocion:${dir.emocion}:${Number(dir.intensidad || 0.75)}]`);
        if (dir.gesto) tags.push(`[gesto:${dir.gesto}]`);
        if (dir.animacion) tags.push(`[anim:${dir.animacion}]`);
        if (dir.mirada) tags.push(`[mirada:${dir.mirada}]`);
        if (dir.efecto) tags.push(`[efecto:${dir.efecto}]`);
        if (tags.length) {
          this.prepare(tags.join(' '));
          this.begin(2.5);
        }
        return;
      }
    }
    if (fb && fb !== this.lastFallback) {
      this.lastFallback = fb;
      this.setEmotion(fb, 1);
    }
  }
}
