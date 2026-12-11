// Utilidades compartidas
export const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
export const rand = (a, b) => a + Math.random() * (b - a);

// Suavizado exponencial independiente del framerate.
// lambda alto = reacciona rápido, lambda bajo = reacciona lento.
export const damp = (cur, target, lambda, dt) =>
  cur + (target - cur) * (1 - Math.exp(-lambda * dt));

export const smoothstep = (x) => {
  x = clamp(x, 0, 1);
  return x * x * (3 - 2 * x);
};

// Ruido suave en [-1, 1] (suma de senos con frecuencias no múltiplos entre sí)
export function makeNoise() {
  const f = [0.9, 2.1, 3.7]; // rad/s (~0.14, 0.33, 0.59 Hz)
  const p = f.map(() => rand(0, Math.PI * 2));
  return (t) =>
    0.6 * Math.sin(t * f[0] + p[0]) +
    0.3 * Math.sin(t * f[1] + p[1]) +
    0.1 * Math.sin(t * f[2] + p[2]);
}
