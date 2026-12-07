"""Design Studio de Atenea: integra Impeccable, Awesome DESIGN.md, React Bits y UI/UX Pro Max.

Provee:
- Detección automática de tareas de diseño/programación UI para inyectar directrices
  compactas y accionables en el prompt de Qwen (`obtener_contexto_diseno_para_prompt`).
- Generador de archivos `DESIGN.md` basados en sistemas reales (Linear, Raycast, Vercel,
  Claude, Stripe, Supabase).
- Buscador del catálogo de componentes animados de React Bits.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

_DESIGN_DIR = Path(__file__).resolve().parent / "design_system"

_PATRON_DISENO_UI = re.compile(
    r"\b("
    r"dise[ñn]o|dise[ñn]a|redise[ñn]|remodela|maqueta|mockup|wireframe|"
    r"interfaz|ui|ux|frontend|front-end|p[aá]gina\s+web|sitio\s+web|landing|"
    r"dashboard|panel\s+web|webapp|web\s+app|app\s+web|aplicaci[oó]n\s+web|"
    r"react|next\.?js|vite|tailwind|css|html|shadcn|framer|pyside|pyqt|qss|"
    r"impeccable|design\.md|react[\s-]?bits|bento|componente[s]?\s+animad|"
    r"paleta|tipograf[ií]a|dark\s+mode|modo\s+oscuro|estilo\s+linear|estilo\s+raycast"
    r")\b",
    re.IGNORECASE,
)

SISTEMAS_DESIGN_MD: dict[str, dict[str, Any]] = {
    "linear": {
        "nombre": "Linear — Near-Black Software Craft",
        "uso": "Apps de desarrollo, IA, productividad y paneles técnicos",
        "tokens": {
            "canvas": "#08090A",
            "surface_1": "#0F1012",
            "surface_2": "#141518",
            "surface_3": "#1A1B1F",
            "hairline": "#23252A",
            "hairline_strong": "#34363D",
            "ink": "#F7F8F8",
            "ink_muted": "#D0D6E0",
            "ink_subtle": "#8A8F98",
            "ink_tertiary": "#62666D",
            "accent": "#5E6AD2",
            "accent_hover": "#7B86E8",
        },
        "react_bits": ["BlurText", "SpotlightCard", "Dock", "DotGrid", "PromptBar", "ThoughtLine"],
    },
    "raycast": {
        "nombre": "Raycast — Monochrome Command Palette",
        "uso": "Herramientas desktop, launchers, overlays y command palettes",
        "tokens": {
            "canvas": "#07080A",
            "surface_1": "#0D0D0D",
            "surface_2": "#111214",
            "surface_3": "#18191B",
            "hairline": "#242728",
            "hairline_strong": "#363A3D",
            "ink": "#F4F4F6",
            "ink_muted": "#CDCDCD",
            "ink_subtle": "#9C9C9D",
            "ink_tertiary": "#6A6B6C",
            "accent": "#FFFFFF",
            "accent_hover": "#E8E8E8",
        },
        "react_bits": ["SplitText", "BorderGlow", "AnimatedList", "DarkVeil", "VoicePill"],
    },
    "vercel": {
        "nombre": "Vercel / Geist — High-Contrast Editorial",
        "uso": "SaaS, landing pages modernas y documentación técnica",
        "tokens": {
            "canvas": "#000000",
            "surface_1": "#0A0A0A",
            "surface_2": "#111111",
            "surface_3": "#1A1A1A",
            "hairline": "#262626",
            "hairline_strong": "#3F3F46",
            "ink": "#FAFAFA",
            "ink_muted": "#D4D4D8",
            "ink_subtle": "#A1A1AA",
            "ink_tertiary": "#71717A",
            "accent": "#FFFFFF",
            "accent_hover": "#E4E4E7",
        },
        "react_bits": ["MaskedHeading", "MagicBento", "Beams", "GlareHover", "SpecularButton"],
    },
    "claude": {
        "nombre": "Claude — Warm Editorial Conversational",
        "uso": "Asistentes de chat, escritura y lectura prolongada",
        "tokens": {
            "canvas": "#191816",
            "surface_1": "#22211E",
            "surface_2": "#2A2925",
            "surface_3": "#33312C",
            "hairline": "#3A3832",
            "hairline_strong": "#4D4A42",
            "ink": "#F4F2EC",
            "ink_muted": "#D2CEC4",
            "ink_subtle": "#9A958B",
            "ink_tertiary": "#6E6A62",
            "accent": "#D97757",
            "accent_hover": "#E58B6D",
        },
        "react_bits": ["FadeContent", "PromptBar", "WarmTooltip", "SoftAurora", "ThoughtLine"],
    },
    "supabase": {
        "nombre": "Supabase — Dark Developer Platform",
        "uso": "Plataformas backend, bases de datos y paneles cloud",
        "tokens": {
            "canvas": "#121212",
            "surface_1": "#181818",
            "surface_2": "#1F1F1F",
            "surface_3": "#282828",
            "hairline": "#2E2E2E",
            "hairline_strong": "#3E3E3E",
            "ink": "#EDEDED",
            "ink_muted": "#B4B4B4",
            "ink_subtle": "#898989",
            "ink_tertiary": "#5E5E5E",
            "accent": "#3ECF8E",
            "accent_hover": "#52E0A0",
        },
        "react_bits": ["DecryptedText", "SpotlightCard", "GridScan", "CodeSlots", "StatusMark"],
    },
}

REACT_BITS_CATALOGO: dict[str, list[str]] = {
    "text": [
        "SplitText", "BlurText", "MaskedHeading", "GradientText", "ShinyText",
        "TrueFocus", "DecryptedText", "ScrambledText", "TextType", "CountUp",
        "RotatingText", "ScrollReveal", "VariableProximity",
    ],
    "components": [
        "SpotlightCard", "TiltedCard", "MagicBento", "BorderGlow", "GlassSurface",
        "Dock", "PillNav", "LineSidebar", "CardNav", "AnimatedList",
        "ElasticSlider", "SpecularButton", "CurvedInput", "Stepper", "Masonry", "ModelViewer",
    ],
    "backgrounds": [
        "Aurora", "SoftAurora", "Silk", "DarkVeil", "Orb", "DotGrid",
        "Threads", "Particles", "Beams", "LightRays", "Grainient", "Topography", "GridScan",
    ],
    "animations": [
        "AnimatedContent", "FadeContent", "GlareHover", "Magnet", "ClickSpark",
        "StarBorder", "GradualBlur", "LogoLoop", "Noise", "ScrollExpand",
    ],
    "micro": [
        "PromptBar", "VoicePill", "ThoughtLine", "CallChip", "LatticeLoader",
        "StatusMark", "CodeSlots", "RubberSegment", "SpringCheck", "SquishSwitch",
        "GlideSelect", "WakeSlider", "WarmTooltip", "SwipeToast", "HoldButton",
    ],
}


def es_tarea_de_diseno(texto: str) -> bool:
    """Devuelve True si el mensaje pide crear, programar o mejorar una UI/web/diseño."""
    return bool(_PATRON_DISENO_UI.search(str(texto or "")))


def obtener_contexto_diseno_para_prompt(mensaje: str) -> str:
    """Devuelve un bloque compacto con las reglas de Impeccable + DESIGN.md + React Bits + UI/UX Pro Max.

    Solo se inyecta cuando el mensaje del usuario trata de diseño, web, frontend o UI
    para no gastar tokens innecesarios en charla normal.
    """
    if not es_tarea_de_diseno(mensaje):
        return ""
    return (
        "\nARSENAL DE DISEÑO ACTIVO (Impeccable + Awesome DESIGN.md + React Bits + UI/UX Pro Max):\n"
        "1. IMPECCABLE (Anti-Slop obligatorio):\n"
        "   - PROHIBIDO estética genérica de IA: nada de gradientes morado-a-cian neón por defecto, "
        "ni bordes gruesos de 4-5px a la izquierda de cada card, ni tarjetas anidadas dentro de tarjetas.\n"
        "   - Usa 1 solo acento cromático disciplinado (CTAs primarios, foco, activo), bordes hairline 1px "
        "(rgba(255,255,255,0.08) o #23252A), contraste WCAG AA/AAA y espaciado en múltiplos de 4/8px.\n"
        "   - Incluye siempre estados hover, focus-visible, loading, empty y error; respeta prefers-reduced-motion.\n"
        "2. AWESOME DESIGN.MD (elige el sistema que mejor encaje y define tokens CSS/:root o DESIGN.md):\n"
        "   - Linear (Near-Black Craft: #08090A / #0F1012 / #141518, borde #23252A, ink #F7F8F8, acento #5E6AD2).\n"
        "   - Raycast (Monochrome Command: #07080A / #0D0D0D / #121212, borde #242728, CTA blanco #FFFFFF).\n"
        "   - Vercel/Geist (High-Contrast: #000000 / #0A0A0A, borde #262626, display tight tracking).\n"
        "   - Claude (Warm Editorial: #191816 / #22211E, acento terracota #D97757, lectura 65-72ch).\n"
        "   - Supabase (Dark Dev: #121212 / #1C1C1C, acento esmeralda #3ECF8E).\n"
        "3. REACT BITS (para proyectos React/Next/Vite + Tailwind):\n"
        "   - Instala vía `npx jsrepo@latest add https://reactbits.dev/ts/tailwind/<Componente>` o impleméntalo limpio.\n"
        "   - Destacados: Text (`BlurText`, `SplitText`, `ShinyText`, `DecryptedText`, `CountUp`), "
        "Components (`SpotlightCard`, `MagicBento`, `Dock`, `TiltedCard`, `BorderGlow`, `AnimatedList`, `SpecularButton`), "
        "Backgrounds (`Aurora`, `Silk`, `DotGrid`, `DarkVeil`, `Orb`, `Beams`), "
        "Micro (`PromptBar`, `VoicePill`, `ThoughtLine`, `StatusMark`, `SpringCheck`).\n"
        "   - Regla: máximo 1 fondo sutil + 1 animación de título + 1-2 componentes interactivos por vista.\n"
    )


def generar_design_md(estilo: str = "linear", nombre_proyecto: str = "Proyecto") -> str:
    """Genera un archivo DESIGN.md estructurado basado en Awesome DESIGN.md + Impeccable."""
    clave = str(estilo or "linear").strip().lower()
    sistema = SISTEMAS_DESIGN_MD.get(clave, SISTEMAS_DESIGN_MD["linear"])
    t = sistema["tokens"]
    rb = ", ".join(sistema["react_bits"])
    return (
        f"# DESIGN.md — {nombre_proyecto}\n\n"
        f"> Base visual: **{sistema['nombre']}** ({sistema['uso']})\n"
        f"> Estándar de calidad: **Impeccable Anti-Slop** + **React Bits**\n\n"
        "## 1. Tokens de Color\n"
        "```css\n:root {\n"
        f"  --canvas: {t['canvas']};\n"
        f"  --surface-1: {t['surface_1']};\n"
        f"  --surface-2: {t['surface_2']};\n"
        f"  --surface-3: {t['surface_3']};\n"
        f"  --border-hairline: {t['hairline']};\n"
        f"  --border-strong: {t['hairline_strong']};\n"
        f"  --ink: {t['ink']};\n"
        f"  --ink-muted: {t['ink_muted']};\n"
        f"  --ink-subtle: {t['ink_subtle']};\n"
        f"  --ink-tertiary: {t['ink_tertiary']};\n"
        f"  --accent: {t['accent']};\n"
        f"  --accent-hover: {t['accent_hover']};\n"
        "}\n```\n\n"
        "## 2. Tipografía y Espaciado\n"
        "- Escala 4/8pt: `4px, 8px, 12px, 16px, 24px, 32px, 48px, 64px`.\n"
        "- Display con `letter-spacing: -0.03em`; cuerpo `14-16px` con `line-height: 1.55`.\n"
        "- Radios coherentes: `sm 6px`, `md 8px`, `lg 12px`, `xl 16px`, `pill 9999px`.\n\n"
        "## 3. Componentes React Bits Sugeridos\n"
        f"- `{rb}`\n"
    )


def listar_sistemas_diseno() -> list[dict[str, Any]]:
    """Lista los sistemas DESIGN.md disponibles en el Design Studio de Atenea."""
    return [
        {"id": k, "nombre": v["nombre"], "uso": v["uso"], "accent": v["tokens"]["accent"]}
        for k, v in SISTEMAS_DESIGN_MD.items()
    ]


def buscar_componentes_react_bits(categoria: str = "") -> dict[str, list[str]]:
    """Devuelve el catálogo de React Bits filtrado por categoría (o completo)."""
    cat = str(categoria or "").strip().lower()
    if cat and cat in REACT_BITS_CATALOGO:
        return {cat: list(REACT_BITS_CATALOGO[cat])}
    return {k: list(v) for k, v in REACT_BITS_CATALOGO.items()}
