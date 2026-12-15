// Estados de comportamiento de Atenea.
// gaze: 'wander' (divaga) | 'camera' (mira a cámara) | 'away' (mira a un lado) | 'camera_drift' (cámara con desvíos breves)
// blink: [min, max] segundos entre parpadeos
// headFollow: cuánto sigue la cabeza a la mirada (0..1)
// tilt: inclinación de cabeza en radianes
// emotion: receta de face.js que se activa al entrar (null = conservar la actual)
// moving: true = añade balanceo corporal, balanceo de brazos, sway de caderas
export const STATES = {
  idle:        { gaze: 'camera',       blink: [2, 6],     headFollow: 0.25, tilt: 0,     emotion: 'neutral', moving: false },
  idle_sway:   { gaze: 'camera_drift', blink: [2.5, 6],   headFollow: 0.30, tilt: 0,     emotion: 'smile_soft', moving: false, posture: 'idle_sway' },
  listening:   { gaze: 'camera',       blink: [2.5, 5],   headFollow: 0.2,  tilt: 0.03,  emotion: 'listening', nod: true, moving: false },
  thinking:    { gaze: 'camera',       blink: [3, 7],     headFollow: 0.3,  tilt: 0.07,  emotion: 'thinking', moving: false },
  speaking:    { gaze: 'camera',       blink: [2, 5],     headFollow: 0.25, tilt: 0,     emotion: null, moving: false },

  // --- Movimiento (Kyndred-style) ---
  walk:        { gaze: 'camera',       blink: [3, 7],     headFollow: 0.2,  tilt: 0,     emotion: 'neutral',    moving: true,  walkSpeed: 1.0, posture: 'stand' },
  trot:        { gaze: 'camera',       blink: [2, 5],     headFollow: 0.2,  tilt: 0,     emotion: 'smile_soft', moving: true,  walkSpeed: 1.65, posture: 'stand' },

  // --- Kyndred-style desktop states ---
  perch:       { gaze: 'camera',       blink: [3, 6],     headFollow: 0.4,  tilt: -0.06, emotion: 'curious',    moving: false, posture: 'sit_ledge' },
  ledge:       { gaze: 'camera',       blink: [4, 8],     headFollow: 0.35, tilt: 0.08,  emotion: 'relaxed',    moving: false, posture: 'sit_ledge' },
  sit_taskbar: { gaze: 'camera',       blink: [4, 8],     headFollow: 0.35, tilt: 0.05,  emotion: 'smile_soft', moving: false, posture: 'sit_taskbar' },
  sit_crossed: { gaze: 'camera',       blink: [3.5, 7],   headFollow: 0.38, tilt: -0.07, emotion: 'smile_soft', moving: false, posture: 'sit_crossed' },
  sit_knees:   { gaze: 'camera',       blink: [3.5, 7.5], headFollow: 0.48, tilt: 0.06,  emotion: 'relaxed',    moving: false, posture: 'sit_knees' },
  sit_chill:   { gaze: 'camera',       blink: [3.5, 7],   headFollow: 0.4,  tilt: -0.16, emotion: 'smile_soft', moving: false, posture: 'sit_chill' },
  lie_down:    { gaze: 'camera',       blink: [4, 9],     headFollow: 0.3,  tilt: 0,     emotion: 'relaxed',    moving: false, posture: 'lie_down' },
  fall:        { gaze: 'away',         blink: [0.5, 1.5], headFollow: 0.1,  tilt: 0.18,  emotion: 'surprised',  awayX: -0.1, awayY: -0.3, moving: false, posture: 'fall' },
  landing:     { gaze: 'camera',       blink: [1.5, 3],   headFollow: 0.3,  tilt: 0,     emotion: 'relieved',   moving: false, posture: 'landing' },
  grabbed:     { gaze: 'camera',       blink: [1, 3],     headFollow: 0.65, tilt: 0.14,  emotion: 'concerned',  moving: false, posture: 'grabbed' },
  helicopter:  { gaze: 'camera',       blink: [0.4, 1.2], headFollow: 0.2,  tilt: -0.1,  emotion: 'excited',    moving: false, posture: 'helicopter' },
  doze:        { gaze: 'away',         blink: [8, 20],    headFollow: 0.1,  tilt: 0.15,  emotion: 'sleepy',     awayX: 0.1, awayY: 0.2, moving: false, posture: 'doze' },
  wake:        { gaze: 'camera',       blink: [1, 3],     headFollow: 0.4,  tilt: -0.05, emotion: 'surprised',  moving: false, posture: 'stretch' },
  stretch:     { gaze: 'away',         blink: [2, 5],     headFollow: 0.2,  tilt: -0.06, emotion: 'relaxed',    awayX: 0, awayY: 0.25, moving: false, posture: 'stretch' },
  pat:         { gaze: 'camera',       blink: [5, 10],    headFollow: 0.5,  tilt: 0.14,  emotion: 'love',       moving: false, posture: 'pat' },
  boop:        { gaze: 'camera',       blink: [0.8, 2],   headFollow: 0.6,  tilt: -0.1,  emotion: 'shy',        moving: false, posture: 'stand' },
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
