"""Sistema de diseño Obsidian Cyber-Arcane y paletas emocionales de Atenea."""
from __future__ import annotations

BG_VOID = "#08070F"
BG_BASE = "#0B0A14"
BG_SURFACE = "#12101F"
BG_ELEVATED = "#1A172C"
BG_HOVER = "#231E3A"
BG_INPUT = "#151225"
BG_CODE = "#0E0C1A"

BORDER_SUBTLE = "#262240"
BORDER_HOVER = "#3D3566"
ACCENT = "#7C5CFF"
ACCENT_BRIGHT = "#A38BFF"
ACCENT_SOFT = "rgba(124, 92, 255, 0.16)"
CYAN = "#00E5FF"

TEXT_PRIMARY = "#F3F1FC"
TEXT_SECONDARY = "#A09BB8"
TEXT_MUTED = "#656080"

SUCCESS = "#35D07F"
WARNING = "#F5B84B"
DANGER = "#FF5370"

# 11 estados emocionales del Orbe alineados con core/estado_orbe.py + estados vivos.
EMOCIONES_ORBE: dict[str, dict[str, str]] = {
    "serena": {
        "primary": "#00E5FF",
        "secondary": "#7C5CFF",
        "glow": "#38BDF8",
        "label": "Serena",
        "pattern": "orbital",
    },
    "pensativa": {
        "primary": "#EC4899",
        "secondary": "#00E5FF",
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
        "primary": "#FF1744",
        "secondary": "#F97316",
        "glow": "#FF5252",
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
        "secondary": "#00E5FF",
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
        "primary": "#FF5370",
        "secondary": "#7C5CFF",
        "glow": "#FF869A",
        "label": "Escuchando",
        "pattern": "voice",
    },
    "generando": {
        "primary": "#A38BFF",
        "secondary": "#00E5FF",
        "glow": "#C4B5FD",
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
    """Devuelve la hoja de estilos QSS Obsidian Cyber-Arcane."""
    return f"""
    QMainWindow, QDialog {{
        background-color: {BG_BASE};
        color: {TEXT_PRIMARY};
        font-family: "Segoe UI Variable", "Segoe UI", system-ui, sans-serif;
        font-size: 13px;
    }}
    QWidget {{
        color: {TEXT_PRIMARY};
        font-family: "Segoe UI Variable", "Segoe UI", system-ui, sans-serif;
    }}
    QLabel {{
        border: none;
        background: transparent;
    }}
    QWidget#SidebarRoot {{
        background-color: {BG_VOID};
        border-right: 1px solid {BORDER_SUBTLE};
    }}
    QWidget#TopbarRoot {{
        background-color: {BG_SURFACE};
        border-bottom: 1px solid {BORDER_SUBTLE};
    }}
    QWidget#SubpanelChats {{
        background-color: {BG_SURFACE};
        border-right: 1px solid {BORDER_SUBTLE};
    }}
    QFrame#Card {{
        background-color: {BG_SURFACE};
        border: 1px solid {BORDER_SUBTLE};
        border-radius: 14px;
    }}
    QFrame#CardElevated {{
        background-color: {BG_ELEVATED};
        border: 1px solid {BORDER_SUBTLE};
        border-radius: 14px;
    }}
    QFrame#CodeBlock {{
        background-color: {BG_CODE};
        border: 1px solid {BORDER_SUBTLE};
        border-radius: 10px;
    }}
    QFrame#UserBubble {{
        background-color: #0E223D;
        border: 1px solid #1E5182;
        border-left: 5px solid #00E5FF;
        border-radius: 16px;
    }}
    QFrame#AssistantBubble {{
        background-color: #24163E;
        border: 1px solid #5833A2;
        border-left: 5px solid #A38BFF;
        border-radius: 16px;
    }}
    QFrame#SystemBubble {{
        background-color: #1A1624;
        border: 1px solid #4A3920;
        border-left: 5px solid #F5B84B;
        border-radius: 12px;
    }}
    QFrame#ComposerBox {{
        background-color: {BG_INPUT};
        border: 1px solid {BORDER_HOVER};
        border-radius: 16px;
    }}
    QFrame#ComposerBox[focused="true"] {{
        border: 1px solid {ACCENT};
    }}
    QFrame#PillBadge {{
        background-color: {BG_ELEVATED};
        border: 1px solid {BORDER_SUBTLE};
        border-radius: 12px;
    }}

    /* Botones */
    QPushButton {{
        background-color: {BG_ELEVATED};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_SUBTLE};
        border-radius: 10px;
        padding: 7px 14px;
        font-weight: 500;
    }}
    QPushButton:hover {{
        background-color: {BG_HOVER};
        border-color: {BORDER_HOVER};
    }}
    QPushButton:pressed {{
        background-color: #2A2447;
    }}
    QPushButton:disabled {{
        color: {TEXT_MUTED};
        background-color: #131120;
        border-color: #1D1A2E;
    }}
    QPushButton[variant="primary"] {{
        background-color: {ACCENT};
        color: #FFFFFF;
        border: 1px solid {ACCENT_BRIGHT};
        font-weight: 600;
    }}
    QPushButton[variant="primary"]:hover {{
        background-color: #8B6EFF;
        border-color: {CYAN};
    }}
    QPushButton[variant="danger"] {{
        background-color: rgba(255, 83, 112, 0.14);
        color: #FF8AA0;
        border: 1px solid rgba(255, 83, 112, 0.45);
    }}
    QPushButton[variant="danger"]:hover {{
        background-color: rgba(255, 83, 112, 0.25);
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
    QPushButton[variant="nav"] {{
        background-color: transparent;
        border: 1px solid transparent;
        border-radius: 10px;
        color: {TEXT_SECONDARY};
        text-align: left;
        padding: 9px 12px;
        font-size: 13px;
        font-weight: 500;
    }}
    QPushButton[variant="nav"]:hover {{
        background-color: {BG_SURFACE};
        color: {TEXT_PRIMARY};
    }}
    QPushButton[variant="nav"][active="true"] {{
        background-color: rgba(124, 92, 255, 0.16);
        border: 1px solid rgba(124, 92, 255, 0.45);
        color: {TEXT_PRIMARY};
        font-weight: 600;
    }}
    QPushButton[variant="seg"] {{
        background-color: transparent;
        border: 1px solid transparent;
        border-radius: 8px;
        color: {TEXT_SECONDARY};
        padding: 6px 10px;
        font-weight: 600;
    }}
    QPushButton[variant="seg"]:hover {{
        color: {TEXT_PRIMARY};
    }}
    QPushButton[variant="seg"][active="true"] {{
        background-color: {ACCENT};
        color: #FFFFFF;
        border-color: {ACCENT_BRIGHT};
    }}

    /* Inputs y selects */
    QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
        background-color: {BG_INPUT};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_SUBTLE};
        border-radius: 10px;
        padding: 7px 11px;
        selection-background-color: {ACCENT};
        selection-color: #FFFFFF;
    }}
    QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus,
    QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
        border-color: {ACCENT};
    }}
    QComboBox::drop-down {{
        border: none;
        width: 24px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {BG_ELEVATED};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_HOVER};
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
        border-radius: 10px;
        padding: 8px 10px;
        margin: 2px 0px;
    }}
    QListWidget::item:hover {{
        background-color: {BG_ELEVATED};
        color: {TEXT_PRIMARY};
    }}
    QListWidget::item:selected {{
        background-color: rgba(124, 92, 255, 0.22);
        color: {TEXT_PRIMARY};
        border: 1px solid rgba(124, 92, 255, 0.5);
    }}

    /* ScrollArea y Scrollbars */
    QScrollArea {{
        background-color: transparent;
        border: none;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 7px;
        margin: 2px;
    }}
    QScrollBar::handle:vertical {{
        background: #2E294D;
        border-radius: 3px;
        min-height: 28px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: {ACCENT};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: none;
        height: 0px;
    }}
    QScrollBar:horizontal {{
        background: transparent;
        height: 7px;
        margin: 2px;
    }}
    QScrollBar::handle:horizontal {{
        background: #2E294D;
        border-radius: 3px;
        min-width: 28px;
    }}
    QScrollBar::handle:horizontal:hover {{
        background: {ACCENT};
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
        padding: 6px;
    }}
    QMenu::item {{
        padding: 6px 16px;
        border-radius: 6px;
    }}
    QMenu::item:selected {{
        background-color: {ACCENT};
        color: #FFFFFF;
    }}
    QToolTip {{
        background-color: {BG_ELEVATED};
        color: {TEXT_PRIMARY};
        border: 1px solid {ACCENT};
        border-radius: 8px;
        padding: 5px 9px;
        font-size: 12px;
    }}
    """
