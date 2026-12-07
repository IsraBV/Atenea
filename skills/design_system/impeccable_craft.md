# Impeccable Design Craft & Anti-Slop Skill para Atenea
Basado en: `https://github.com/pbakaus/impeccable`

Estándar de ingeniería visual que Atenea aplica automáticamente al crear o auditar interfaces web, React, Tailwind, HTML/CSS y aplicaciones de escritorio.

## 1. Reglas Anti-Slop (Qué evitar SIEMPRE)
- **Cero estética genérica de IA**: nada de gradientes morado-a-azul/cian neón por defecto, ni bordes laterales gruesos de 4–5px en cada tarjeta o burbuja.
- **Sin tarjetas anidadas dentro de tarjetas**: usa jerarquía tipográfica, espacio negativo y divisores finos (`1px`) en lugar de encerrar todo en cajas.
- **Contraste impecable**: nunca texto gris apagado sobre fondos coloreados; mínimo WCAG AA (4.5:1) y preferible AAA (7:1) en cuerpo de lectura.
- **Sin íconos en cuadritos redondeados arriba de cada título**: reserva íconos para navegación, estado y acciones claras.
- **Tipografía con intención**: escala modular clara, `letter-spacing` negativo en display (`-0.02em` a `-0.04em`), `line-height` generoso en lectura (`1.5–1.6`) y `tabular-nums` en métricas/tablas.
- **Un solo acento cromático disciplinado**: el color de marca vive en CTAs primarios, estados de foco y marcadores activos — nunca decorando todo el lienzo.
- **Micro-interacciones con física natural**: curvas `cubic-bezier(0.22, 1, 0.36, 1)` (`ease-out`), duración `140–240ms`, feedback inmediato en hover/active/focus.

## 2. Comandos de Dirección de Diseño (Impeccable Playbook)
Cuando el usuario pida mejorar o crear una UI, Atenea puede aplicar estas directivas precisas:
- **Dirección visual**: `bolder` (amplifica jerarquía y carácter), `quieter` (reduce ruido visual), `distill` (elimina elementos sobrantes), `colorize` (introduce acento con criterio), `typeset` (corrige fuentes, pesos y escala), `layout` (ajusta retícula, ritmo y aire), `animate` (transiciones y feedback táctil), `delight` (detalles memorables), `overdrive` (shaders/canvas/efectos avanzados con moderación).
- **Auditoría y acabado**: `critique` (evaluación heurística priorizada), `audit` (accesibilidad, contraste, responsive, rendimiento de P0 a P3), `polish` (pasada final antes de entregar), `harden` (estados vacíos, error, carga, overflow y bordes), `clarify` (microcopy claro y humano), `adapt` (móvil/tablet/desktop).
- **Documentación**: `init` (`PRODUCT.md`), `document` (`DESIGN.md`), `extract` (tokens y componentes reutilizables).

## 3. Lista de Verificación antes de Entregar Código UI
1. ¿El foco visual recae en el contenido real y no en el marco/borde?
2. ¿Existen estados explícitos para `hover`, `focus-visible`, `disabled`, `loading` y `empty`?
3. ¿El espaciado sigue una escala consistente (`4, 8, 12, 16, 24, 32, 48px`)?
4. ¿Hay como máximo 1 botón primario visible por región de pantalla?
