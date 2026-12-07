# React Bits Component Catalog para Atenea
Basado en: `https://github.com/DavidHDev/react-bits` (223 componentes animados para React + Tailwind / CSS)

Cuando Atenea programe interfaces en React, Next.js o Vite, puede instalar o implementar componentes de React Bits con:
`npx jsrepo@latest add https://reactbits.dev/ts/tailwind/<NombreComponente>`

## 1. TextAnimations (33)
- **Hero / Títulos**: `SplitText`, `BlurText`, `MaskedHeading`, `GradientText`, `ShinyText`, `TrueFocus`, `VariableProximity`
- **Efectos tech / código**: `DecryptedText`, `ScrambledText`, `GlitchText`, `TextType`, `SplitFlapText`, `CountUp`, `RotatingText`, `TextLoop`, `ScrollReveal`, `ScrollFloat`

## 2. Components (48)
- **Tarjetas interactivas**: `SpotlightCard` (brillo sutil que sigue al cursor), `TiltedCard`, `ReflectiveCard`, `HoloCard`, `MagicBento`, `BorderGlow`, `GlassSurface`, `ProfileCard`, `DecayCard`
- **Navegación & Docks**: `Dock` (estilo macOS/Bloom con magnificación suave), `PillNav`, `LineSidebar`, `CardNav`, `GooeyNav`, `StaggeredMenu`, `FlowingMenu`, `BubbleMenu`
- **Listas & Controles**: `AnimatedList`, `ElasticSlider`, `MorphSlider`, `SpecularButton`, `CurvedInput`, `Stepper`, `Counter`, `Carousel`, `Masonry`, `ModelViewer`, `Folder`, `Stack`

## 3. Backgrounds (68)
- **Sutiles / Premium para dark mode**: `Aurora`, `SoftAurora`, `Silk`, `DarkVeil`, `Orb`, `DotGrid`, `DotField`, `Threads`, `Particles`, `Beams`, `LightRays`, `Grainient`, `Topography`, `Waves`, `FloatingLines`, `Dither`
- **Hero de alto impacto**: `Galaxy`, `Prism`, `Iridescence`, `LiquidEther`, `Plasma`, `GridScan`, `Hyperspeed`, `LetterGlitch`, `FaultyTerminal`

## 4. Animations (39)
- `AnimatedContent`, `FadeContent`, `GlareHover`, `Magnet`, `ClickSpark`, `StarBorder`, `ElectricBorder`, `GradualBlur`, `LogoLoop`, `Noise`, `ShapeBlur`, `SplashCursor`, `PixelTransition`, `ScrollExpand`

## 5. Micro-interacciones (35)
- **Especiales para apps de IA y Chat**: `PromptBar`, `VoicePill`, `ThoughtLine`, `CallChip`, `LatticeLoader`, `StatusMark`, `CodeSlots`, `RubberSegment`, `SpringCheck`, `SquishSwitch`, `GlideSelect`, `WakeSlider`, `WarmTooltip`, `SwipeToast`, `HoldButton`

## 6. Regla de Oro al usar React Bits (combinado con Impeccable)
- **Menos es más**: elige **1 fondo sutil** (ej. `Aurora` o `DotGrid`), **1 animación de entrada de título** (`BlurText` o `SplitText`) y **1–2 componentes interactivos** (`SpotlightCard`, `Dock`, `MagicBento`). Nunca apiles 6 animaciones pesadas en la misma pantalla.
- Respeta siempre `prefers-reduced-motion: reduce`.
