"""Módulo GSAP Skills: plataforma oficial de animación GreenSock y animaciones reactivas.

Inspirado en greensock/gsap-skills y Gzsun4/jarvis-ai-mod.
"""
from __future__ import annotations

INSTRUCCIONES_GSAP = """
[HABILIDAD OFICIAL GSAP & ANIMACIONES REACTIVAS]:
Cuando diseñes o programes animaciones, interfaces vivas, timelines o micro-interacciones:
1. RENDIMIENTO DE 60-120 FPS Y ACELERACIÓN POR GPU:
   - Anima SIEMPRE transformaciones (`x`, `y`, `scale`, `rotation`, `skewX`, `skewY`) y opacidad (`autoAlpha`).
   - PROHIBIDO animar propiedades de maquetación (`top`, `left`, `margin`, `width`, `height`) porque causan layout thrashing (reflujo del DOM).
2. USO DE AUTOALPHA EN LUGAR DE OPACITY:
   - Utiliza `autoAlpha: 0` o `autoAlpha: 1` para alternar visibilidad de forma óptima; combina `opacity` y `visibility: hidden` automáticamente evitando clicks fantasma en elementos transparentes.
3. TIMELINES Y SECUENCIACIÓN:
   - Agrupa secuencias con `gsap.timeline({ defaults: { ease: "power2.out", duration: 0.5 } })`.
   - Emplea posicionamiento relativo en timeline (`"<"`, `"<0.1"`, `"-=0.2"`) en lugar de retrasos fijos `delay` manuales.
4. LIMPIEZA DE CONTEXTO (gsap.context):
   - En frameworks reactivos (React, Vue, Svelte) o componentes modulares, envuelve las animaciones en `gsap.context()` y ejecuta `ctx.revert()` en la función de limpieza (unmount) para evitar fugas de memoria y animaciones huérfanas.
5. SCROLLTRIGGER Y EFECTOS INTERACTIVOS:
   - Configura ScrollTrigger limpiamente: define `trigger`, `start: "top 80%"`, `end: "bottom 20%"`, `toggleActions: "play none none reverse"`.
   - Limpia markers de depuración en código final (`markers: false`).
6. ESTILO VISUAL REACTIVO ESTILO ORBE / JARVIS MOD:
   - Orbes reactivos, ondas de pulso y resplandores: anima sutilmente gradientes (`background: radial-gradient(...)`), sombras resplandecientes (`box-shadow: 0 0 25px rgba(...)`) y escalas rítmicas (`scale: 1.05`, `yoyo: true`, `repeat: -1`, `ease: "sine.inOut"`).
"""
