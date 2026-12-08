// Estados de comportamiento de Atenea.
// gaze: 'wander' (divaga) | 'camera' (mira a cámara) | 'away' (mira a un lado) | 'camera_drift' (cámara con desvíos breves)
// blink: [min, max] segundos entre parpadeos
// headFollow: cuánto sigue la cabeza a la mirada (0..1)
// tilt: inclinación de cabeza en radianes
// emotion: receta de face.js que se activa al entrar (null = conservar la actual)
export const STATES = {
  idle:      { gaze: 'wander',       blink: [2, 6],     headFollow: 0.35, tilt: 0,    emotion: 'neutral' },
  listening: { gaze: 'camera',       blink: [2.5, 5],   headFollow: 0.2,  tilt: 0.03, emotion: 'listening', nod: true },
  thinking:  { gaze: 'away',         blink: [3, 7],     headFollow: 0.4,  tilt: 0.07, emotion: 'thinking', awayX: 0.45, awayY: 0.25 },
  speaking:  { gaze: 'camera_drift', blink: [2, 5],     headFollow: 0.3,  tilt: 0,    emotion: null },
};

export class States {
  constructor() {
    this.name = 'idle';
    this.cfg = STATES.idle;
    this.onChange = null;
  }
  set(name) {
    if (!STATES[name]) { console.warn('[states] estado desconocido:', name); return; }
    if (name === this.name) return;
    this.name = name;
    this.cfg = STATES[name];
    this.onChange?.(name, this.cfg);
  }
}
