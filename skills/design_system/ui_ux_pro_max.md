# UI/UX Pro Max Skill para Atenea
Basado en: `https://github.com/nextlevelbuilder/ui-ux-pro-max-skill`

Guía maestra de diseño para que Atenea guíe la creación de interfaces modernas, accesibles y estéticamente atractivas (web, apps de escritorio, overlays y dashboards).

## 1. Principios Fundamentales de Diseño Visual
1. **Jerarquía Visual y Contraste**:
   - Títulos con escala modular definida (ej. $1.25$ ratio: 16px base, 20px md, 25px lg, 31px xl, 39px 2xl).
   - Contraste de texto mínimo WCAG AAA (7:1 para texto normal, 4.5:1 para texto grande).
2. **Espaciado y Retícula (8pt Grid System)**:
   - Todo espaciado de márgenes, padding y gaps debe ser múltiplo de 4 u 8 píxeles: `4px, 8px, 12px, 16px, 24px, 32px, 48px, 64px`.
3. **Psicología del Color y Paletas Adaptativas**:
   - **Dark Mode Moderno**: Fondo base `#0D0E15` / `#12131F`, superficie de tarjetas `#1A1B29`, bordes con baja opacidad `rgba(255, 255, 255, 0.08)`.
   - **Colores de Acento Atenea**:
     - Cian Neón (`#00F2FE`) para tecnología y serenidad.
     - Oro Solar (`#F7B731`) para éxito y vitalidad.
     - Violeta Cyberpunk (`#A55EEA`) para estado pensativo y creatividad.
     - Coral / Carmesí (`#FC5C65`) para alertas y estados críticos.

## 2. Anti-Patrones de UX a Evitar Absolutamente
- **Sobrecarga Cognitiva**: Mostrar más de 5 llamadas a la acción principales simultáneamente.
- **Mystery Meat Navigation**: Botones con iconos sin texto ni tooltip explicativo.
- **Baja Retroalimentación Táctil**: Botones o acciones asíncronas sin indicador de carga (spinner / barra de progreso).
- **Animaciones Rígidas o Excesivas**: Animaciones lineales sin `ease-out` o con duración superior a 400ms que retrasen el flujo del usuario.

## 3. Heurísticas de Usabilidad de Nielsen Aplicadas
1. **Visibilidad del estado del sistema**: Si Atenea está pensando o ejecutando una tarea pesada, reflejarlo visualmente en la esfera y la barra de estado.
2. **Correspondencia con el mundo real**: Términos coloquiales y familiares, no códigos numéricos de error opacos.
3. **Control y libertad del usuario**: Soporte para cancelar tareas y deshacer acciones cuando sea posible.
4. **Prevención de errores**: Confirmación en dos pasos antes de acciones destructivas (N3).
