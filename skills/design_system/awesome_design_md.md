# Awesome DESIGN.md Systems para Atenea
Basado en: `https://github.com/VoltAgent/awesome-design-md`

Biblioteca de sistemas de diseño completos (`DESIGN.md`) listos para inspirar o generar proyectos web, SaaS, dashboards y apps de escritorio con coherencia profesional.

## 1. Sistemas de Referencia (Tokens Exactos)

### A. Linear — *Near-Black Software Craft* (Ideal para apps dev, IA y productividad)
- **Superficies**: Canvas `#08090A`, Surface-1 `#0F1012`, Surface-2 `#141518`, Surface-3 `#1A1B1F`
- **Bordes**: Hairline `#23252A`, Strong `#34363D`
- **Tinta**: Primary `#F7F8F8`, Muted `#D0D6E0`, Subtle `#8A8F98`, Tertiary `#62666D`
- **Acento único**: Indigo-Lavanda `#5E6AD2` (hover `#7B86E8`)
- **Radios**: `sm 6px`, `md 8px`, `lg 12px`, `xl 16px`, `pill 9999px`
- **Carácter**: Denso, técnico, silenciosamente lujoso; el acento solo vive en marca, foco y CTAs primarios.

### B. Raycast — *Monochrome Command Palette* (Ideal para herramientas desktop, launchers, overlays)
- **Superficies**: Canvas `#07080A`, Surface `#0D0D0D`, Elevated `#101111`, Card `#121212`
- **Bordes**: Hairline `#242728`, Soft `rgba(255,255,255,0.08)`, Strong `rgba(255,255,255,0.16)`
- **Tinta**: Primary `#F4F4F6`, Body `#CDCDCD`, Mute `#9C9C9D`, Ash `#6A6B6C`
- **CTA Primario**: Blanco sólido `#FFFFFF` con texto `#000000` (o acento semántico reservado por categoría).
- **Carácter**: Monocromático profundo, radios ajustados `6–10px`, atajos de teclado visibles, cero ruido.

### C. Vercel / Geist — *Editorial High-Contrast* (Ideal para SaaS, docs y landing pages)
- **Superficies**: `#000000` / `#0A0A0A` / `#111111` (o Light `#FFFFFF` / `#FAFAFA`)
- **Bordes**: `1px solid #262626` (dark) / `#EAEAEA` (light)
- **Tipografía**: Sans geométrica limpia con `letter-spacing: -0.04em` en hero + Mono para datos y código.

### D. Claude / Anthropic — *Warm Editorial AI* (Ideal para escritura, lectura y asistentes conversacionales)
- **Superficies**: Dark `#1C1B18` / `#252420` | Light `#FAF9F5` / `#F0EEE6`
- **Acento**: Terracota cálido `#D97757`
- **Carácter**: Conversación sin burbujas pesadas, lectura cómoda con ancho máximo `65–72ch`, tono humano.

### E. Stripe — *Crisp Fintech & Data* (Ideal para dashboards financieros, pagos y analítica)
- **Acento**: `#635BFF`, Éxito `#00D4B6`, Superficie clara `#F6F9FC`, Texto `#0A2540`.

### F. Supabase — *Dark Developer Platform*
- **Superficies**: `#121212` / `#1C1C1C` / `#232323`, Borde `#2E2E2E`, Acento Esmeralda `#3ECF8E`.

## 2. Cómo usar `DESIGN.md` en cada proyecto nuevo
Al programar una app o web, Atenea define primero sus tokens en un bloque `DESIGN.md` o variables CSS (`:root` / Tailwind `@theme`):
1. Escalera de 4 superficies (`canvas`, `surface-1`, `surface-2`, `surface-3`).
2. 4 niveles de tinta (`ink`, `ink-muted`, `ink-subtle`, `ink-tertiary`).
3. 1 acento principal + 3 semánticos (`success`, `warning`, `danger`).
4. Escala tipográfica, radios y espaciado múltiplo de 4/8px.
