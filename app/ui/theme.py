"""Sistema de diseño Atenea Craft (Linear × Raycast × Impeccable Anti-Slop).

Principios aplicados:
- Escalera monocromática profunda (#07080A → #0B0C0E → #111215 → #17181C) sin ruido visual.
- Bordes hairline de 1px (#23252A / #343740) y tipografía de alto contraste (#F7F8F8).
- Un solo acento cromático disciplinado (#6E7BF2) reservado para foco, CTAs y estado activo.
- Burbujas editoriales limpias sin franjas laterales neón ni cajas anidadas redundantes.
"""
from __future__ import annotations

BG_VOID = "#07080A"
BG_BASE = "#0B0C0E"
BG_SURFACE = "#111215"
BG_ELEVATED = "#17181C"
BG_HOVER = "#1F2127"
BG_INPUT = "#121317"
BG_CODE = "#0D0E11"

BORDER_SUBTLE = "#23252A"
BORDER_HOVER = "#343740"
ACCENT = "#6E7BF2"
ACCENT_BRIGHT = "#8E99FF"
ACCENT_SOFT = "rgba(110, 123, 242, 0.14)"
CYAN = "#38BDF8"

TEXT_PRIMARY = "#F7F8F8"
TEXT_SECONDARY = "#9EA4B0"
TEXT_MUTED = "#62666D"

SUCCESS = "#2ECC71"
WARNING = "#F5A623"
DANGER = "#EF4444"

# 12 estados emocionales del Orbe alineados con core/estado_orbe.py + estados vivos.
EMOCIONES_ORBE: dict[str, dict[str, str]] = {
    "serena": {
        "primary": "#38BDF8",
        "secondary": "#6E7BF2",
        "glow": "#7DD3FC",
        "label": "Serena",
        "pattern": "orbital",
    },
    "pensativa": {
        "primary": "#EC4899",
        "secondary": "#38BDF8",
        "glow": "#F472B6",
        "label": "Pensativa",
        "pattern": "gyro",
    },
    "alegre": {
        "primary": "#FBBF24",
        "secondary": "#FB7185",
        "glow": "#FDE047",
        "label": "Entusiasta",
        "pattern": "spark",
    },
    "triste": {
        "primary": "#60A5FA",
        "secondary": "#312E81",
        "glow": "#93C5FD",
        "label": "Melancólica",
        "pattern": "rain",
    },
    "enojada": {
        "primary": "#EF4444",
        "secondary": "#F97316",
        "glow": "#F87171",
        "label": "Firme",
        "pattern": "flare",
    },
    "sorpresa": {
        "primary": "#22D3EE",
        "secondary": "#FACC15",
        "glow": "#67E8F9",
        "label": "Sorprendida",
        "pattern": "ripple",
    },
    "curiosa": {
        "primary": "#34D399",
        "secondary": "#38BDF8",
        "glow": "#6EE7B7",
        "label": "Curiosa",
        "pattern": "radar",
    },
    "orgullosa": {
        "primary": "#A78BFA",
        "secondary": "#F59E0B",
        "glow": "#C4B5FD",
        "label": "Orgullosa",
        "pattern": "crown",
    },
    "tierna": {
        "primary": "#FB7185",
        "secondary": "#C084FC",
        "glow": "#FDA4AF",
        "label": "Tierna",
        "pattern": "bloom",
    },
    "nerviosa": {
        "primary": "#FB923C",
        "secondary": "#F43F5E",
        "glow": "#FDBA74",
        "label": "Nerviosa",
        "pattern": "jitter",
    },
    "escuchando": {
        "primary": "#EF4444",
        "secondary": "#6E7BF2",
        "glow": "#FCA5A5",
        "label": "Escuchando",
        "pattern": "voice",
    },
    "generando": {
        "primary": "#8E99FF",
        "secondary": "#38BDF8",
        "glow": "#C7D2FE",
        "label": "Pensando",
        "pattern": "gyro",
    },
}


def resolver_paleta_emocion(emocion: str, color_override: str = "") -> dict[str, str]:
    clave = str(emocion or "serena").strip().lower()
    alias = {
        "entusiasta": "alegre",
        "melancólica": "triste",
        "melancolica": "triste",
        "firme": "enojada",
        "sorprendida": "sorpresa",
    }
    clave = alias.get(clave, clave)
    base = dict(EMOCIONES_ORBE.get(clave, EMOCIONES_ORBE["serena"]))
    if color_override and color_override.startswith("#") and len(color_override) in (4, 7):
        base["primary"] = color_override
    return base


def construir_qss() -> str:
    """Devuelve la hoja de estilos QSS Atenea Craft (Linear × Raycast × Impeccable)."""
    return f"""
    QMainWindow, QDialog {{
        background-color: {BG_BASE};
        color: {TEXT_PRIMARY};
        font-family: "Segoe UI Variable Text", "Segoe UI Variable", "Inter", "Segoe UI", sans-serif;
        font-size: 13px;
    }}
    QWidget {{
        color: {TEXT_PRIMARY};
        font-family: "Segoe UI Variable Text", "Segoe UI Variable", "Inter", "Segoe UI", sans-serif;
    }}
    QLabel {{
        border: none;
        background: transparent;
    }}

    /* Regiones estructurales (hairline 1px, sin ruido cromático) */
    QWidget#SidebarRoot {{
        background-color: {BG_VOID};
        border-right: 1px solid {BORDER_SUBTLE};
    }}
    QWidget#TopbarRoot {{
        background-color: {BG_BASE};
        border-bottom: 1px solid {BORDER_SUBTLE};
    }}
    QWidget#SubpanelChats {{
        background-color: {BG_VOID};
        border-right: 1px solid {BORDER_SUBTLE};
    }}

    /* Superficies y tarjetas */
    QFrame#Card {{
        background-color: {BG_SURFACE};
        border: 1px solid {BORDER_SUBTLE};
        border-radius: 12px;
    }}
    QFrame#CardElevated {{
        background-color: {BG_ELEVATED};
        border: 1px solid {BORDER_SUBTLE};
        border-radius: 12px;
    }}
    QFrame#CodeBlock {{
        background-color: {BG_CODE};
        border: 1px solid {BORDER_SUBTLE};
        border-radius: 10px;
    }}

    /* Burbujas editoriales limpias (sin franjas laterales neón) */
    QFrame#UserBubble {{
        background-color: #181A22;
        border: 1px solid #2A2E3B;
        border-radius: 14px;
    }}
    QFrame#AssistantBubble {{
        background-color: {BG_SURFACE};
        border: 1px solid {BORDER_SUBTLE};
        border-radius: 14px;
    }}
    QFrame#SystemBubble {{
        background-color: rgba(245, 166, 35, 0.08);
        border: 1px solid rgba(245, 166, 35, 0.28);
        border-radius: 10px;
    }}

    /* Command Composer estilo PromptBar / Raycast */
    QFrame#ComposerBox {{
        background-color: {BG_INPUT};
        border: 1px solid {BORDER_HOVER};
        border-radius: 14px;
    }}
    QFrame#ComposerBox[focused="true"] {{
        background-color: #15171D;
        border: 1px solid {ACCENT};
    }}
    QFrame#PillBadge {{
        background-color: {BG_SURFACE};
        border: 1px solid {BORDER_SUBTLE};
        border-radius: 12px;
    }}

    /* Botones */
    QPushButton {{
        background-color: {BG_ELEVATED};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_SUBTLE};
        border-radius: 9px;
        padding: 7px 14px;
        font-weight: 500;
    }}
    QPushButton:hover {{
        background-color: {BG_HOVER};
        border-color: {BORDER_HOVER};
    }}
    QPushButton:pressed {{
        background-color: #262932;
    }}
    QPushButton:disabled {{
        color: {TEXT_MUTED};
        background-color: #101114;
        border-color: #1C1E23;
    }}
    QPushButton[variant="primary"] {{
        background-color: {ACCENT};
        color: #FFFFFF;
        border: 1px solid {ACCENT_BRIGHT};
        font-weight: 600;
    }}
    QPushButton[variant="primary"]:hover {{
        background-color: #7D89F7;
        border-color: #A5AEFF;
    }}
    QPushButton[variant="primary"]:pressed {{
        background-color: #5C68DF;
    }}
    QPushButton[variant="danger"] {{
        background-color: rgba(239, 68, 68, 0.10);
        color: #FCA5A5;
        border: 1px solid rgba(239, 68, 68, 0.30);
    }}
    QPushButton[variant="danger"]:hover {{
        background-color: rgba(239, 68, 68, 0.22);
        border-color: {DANGER};
        color: #FFFFFF;
    }}
    QPushButton[variant="ghost"] {{
        background-color: transparent;
        border: 1px solid transparent;
        color: {TEXT_SECONDARY};
        padding: 6px 10px;
    }}
    QPushButton[variant="ghost"]:hover {{
        background-color: {BG_ELEVATED};
        color: {TEXT_PRIMARY};
        border-color: {BORDER_SUBTLE};
    }}

    /* Navegación lateral estilo Linear / LineSidebar */
    QPushButton[variant="nav"] {{
        background-color: transparent;
        border: 1px solid transparent;
        border-left: 2px solid transparent;
        border-radius: 8px;
        color: {TEXT_SECONDARY};
        text-align: left;
        padding: 8px 11px;
        font-size: 13px;
        font-weight: 500;
    }}
    QPushButton[variant="nav"]:hover {{
        background-color: {BG_SURFACE};
        color: {TEXT_PRIMARY};
    }}
    QPushButton[variant="nav"][active="true"] {{
        background-color: {BG_ELEVATED};
        border: 1px solid {BORDER_SUBTLE};
        border-left: 2px solid {ACCENT};
        color: {TEXT_PRIMARY};
        font-weight: 600;
    }}
    QPushButton[variant="seg"] {{
        background-color: transparent;
        border: 1px solid transparent;
        border-radius: 7px;
        color: {TEXT_SECONDARY};
        padding: 6px 10px;
        font-weight: 500;
    }}
    QPushButton[variant="seg"]:hover {{
        color: {TEXT_PRIMARY};
    }}
    QPushButton[variant="seg"][active="true"] {{
        background-color: {BG_HOVER};
        color: {TEXT_PRIMARY};
        border-color: {BORDER_HOVER};
        font-weight: 600;
    }}

    /* Inputs y selects */
    QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
        background-color: {BG_INPUT};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_SUBTLE};
        border-radius: 9px;
        padding: 7px 11px;
        selection-background-color: {ACCENT};
        selection-color: #FFFFFF;
    }}
    QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus,
    QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
        border-color: {ACCENT};
        background-color: #15171D;
    }}
    QComboBox::drop-down {{
        border: none;
        width: 24px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {BG_ELEVATED};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_HOVER};
        border-radius: 8px;
        selection-background-color: {ACCENT};
        outline: none;
    }}

    /* Listas */
    QListWidget {{
        background-color: transparent;
        border: none;
        outline: none;
    }}
    QListWidget::item {{
        background-color: transparent;
        color: {TEXT_SECONDARY};
        border-radius: 8px;
        padding: 8px 10px;
        margin: 1px 0px;
    }}
    QListWidget::item:hover {{
        background-color: {BG_SURFACE};
        color: {TEXT_PRIMARY};
    }}
    QListWidget::item:selected {{
        background-color: {BG_ELEVATED};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_HOVER};
    }}

    /* ScrollArea y Scrollbars ultra-discretos */
    QScrollArea {{
        background-color: transparent;
        border: none;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 6px;
        margin: 2px;
    }}
    QScrollBar::handle:vertical {{
        background: #2A2D35;
        border-radius: 3px;
        min-height: 28px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: #4A4F5E;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: none;
        height: 0px;
    }}
    QScrollBar:horizontal {{
        background: transparent;
        height: 6px;
        margin: 2px;
    }}
    QScrollBar::handle:horizontal {{
        background: #2A2D35;
        border-radius: 3px;
        min-width: 28px;
    }}
    QScrollBar::handle:horizontal:hover {{
        background: #4A4F5E;
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
        background: none;
        width: 0px;
    }}

    /* Menús contextuales y ToolTips */
    QMenu {{
        background-color: {BG_ELEVATED};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_HOVER};
        border-radius: 10px;
        padding: 5px;
    }}
    QMenu::item {{
        padding: 6px 14px;
        border-radius: 6px;
    }}
    QMenu::item:selected {{
        background-color: {ACCENT};
        color: #FFFFFF;
    }}
    QToolTip {{
        background-color: {BG_ELEVATED};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_HOVER};
        border-radius: 7px;
        padding: 5px 9px;
        font-size: 12px;
    }}
    """
