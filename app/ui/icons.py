"""Iconografía vectorial SVG original Cyber-Arcane (sin dependencias externas)."""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from app.ui.theme import TEXT_PRIMARY

_SVG_PATHS: dict[str, str] = {
    "atenea": (
        '<rect x="3" y="3" width="18" height="18" rx="5" stroke="currentColor" stroke-width="1.7"/>'
        '<circle cx="12" cy="11.5" r="4.8" fill="currentColor" fill-opacity="0.18"/>'
        '<path d="M12 6.2L16.8 17.2H14.5L12 11.2L9.5 17.2H7.2L12 6.2Z" fill="currentColor"/>'
        '<circle cx="12" cy="18.3" r="1.1" fill="#00E5FF"/>'
    ),
    "chat": (
        '<path d="M4 6.5C4 5.1 5.1 4 6.5 4H17.5C18.9 4 20 5.1 20 6.5V14.5C20 15.9 18.9 17 17.5 17H9.2L5 20V6.5Z" '
        'stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>'
        '<path d="M8.5 9.5H15.5M8.5 12.8H13" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "obs": (
        '<rect x="3" y="5" width="13" height="14" rx="2.5" stroke="currentColor" stroke-width="1.8"/>'
        '<path d="M16 10L21 7V17L16 14V10Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>'
        '<circle cx="9.5" cy="12" r="2.2" fill="currentColor"/>'
    ),
    "rutinas": (
        '<path d="M13 2L4.5 13.5H11.5L10.5 22L19.5 10.5H12.5L13 2Z" '
        'stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>'
    ),
    "notas": (
        '<path d="M6 3.5H15.5L19 7V19.5C19 20.3 18.3 21 17.5 21H6.5C5.7 21 5 20.3 5 19.5V4.5C5 3.9 5.4 3.5 6 3.5Z" '
        'stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>'
        '<path d="M15 3.5V7.5H19M8.5 12H15.5M8.5 15.5H13.5" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>'
    ),
    "recordatorios": (
        '<path d="M12 4C8.7 4 6 6.7 6 10V14.5L4.5 17H19.5L18 14.5V10C18 6.7 15.3 4 12 4Z" '
        'stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>'
        '<path d="M10 19.5C10.5 20.4 11.2 21 12 21C12.8 21 13.5 20.4 14 19.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "integraciones": (
        '<circle cx="6.5" cy="6.5" r="2.5" stroke="currentColor" stroke-width="1.8"/>'
        '<circle cx="17.5" cy="6.5" r="2.5" stroke="currentColor" stroke-width="1.8"/>'
        '<circle cx="12" cy="17.5" r="2.5" stroke="currentColor" stroke-width="1.8"/>'
        '<path d="M8.7 7.8L15.3 7.8M7.8 8.7L10.8 15.2M16.2 8.7L13.2 15.2" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>'
    ),
    "configuracion": (
        '<circle cx="12" cy="12" r="3" stroke="currentColor" stroke-width="1.8"/>'
        '<path d="M12 3V5.2M12 18.8V21M3 12H5.2M18.8 12H21M5.6 5.6L7.2 7.2M16.8 16.8L18.4 18.4M18.4 5.6L16.8 7.2M7.2 16.8L5.6 18.4" '
        'stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "menu_collapse": (
        '<rect x="3" y="4" width="18" height="16" rx="2.5" stroke="currentColor" stroke-width="1.7"/>'
        '<path d="M9 4V20M14.5 9.5L12 12L14.5 14.5" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "send": (
        '<path d="M4 12L20 4L15.5 20L11.8 13.8L4 12Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>'
        '<path d="M20 4L11.8 13.8" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "mail": (
        '<rect x="3.5" y="5" width="17" height="14" rx="2.2" stroke="currentColor" stroke-width="1.8"/>'
        '<path d="M4.5 7L12 12.5L19.5 7" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "stop": (
        '<rect x="6" y="6" width="12" height="12" rx="2.5" fill="currentColor"/>'
    ),
    "mic": (
        '<rect x="9" y="3.5" width="6" height="10" rx="3" stroke="currentColor" stroke-width="1.8"/>'
        '<path d="M5.5 11.5C5.5 15.1 8.4 18 12 18C15.6 18 18.5 15.1 18.5 11.5M12 18V21M9 21H15" '
        'stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "mic_off": (
        '<rect x="9" y="3.5" width="6" height="10" rx="3" stroke="currentColor" stroke-width="1.8"/>'
        '<path d="M4 4L20 20M12 18V21M9 21H15" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "image": (
        '<rect x="3.5" y="4.5" width="17" height="15" rx="2.5" stroke="currentColor" stroke-width="1.8"/>'
        '<circle cx="8.5" cy="9.5" r="1.5" fill="currentColor"/>'
        '<path d="M5.5 17L10.5 12L14 15.5L16.5 13L19 16.5" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "document": (
        '<path d="M7.5 13.5L14.3 6.7C15.5 5.5 17.5 5.5 18.7 6.7C19.9 7.9 19.9 9.9 18.7 11.1L10.5 19.3C8.7 21.1 5.8 21.1 4 19.3C2.2 17.5 2.2 14.6 4 12.8L11.5 5.3" '
        'stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "sphere": (
        '<circle cx="12" cy="12" r="8.5" stroke="currentColor" stroke-width="1.8"/>'
        '<ellipse cx="12" cy="12" rx="8.5" ry="3.3" stroke="currentColor" stroke-width="1.4"/>'
        '<circle cx="12" cy="12" r="2.1" fill="currentColor"/>'
    ),
    "plus": (
        '<path d="M12 5V19M5 12H19" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>'
    ),
    "folder": (
        '<path d="M3.5 6.5C3.5 5.4 4.4 4.5 5.5 4.5H9.5L11.5 6.5H18.5C19.6 6.5 20.5 7.4 20.5 8.5V17.5C20.5 18.6 19.6 19.5 18.5 19.5H5.5C4.4 19.5 3.5 18.6 3.5 17.5V6.5Z" '
        'stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>'
    ),
    "search": (
        '<circle cx="10.5" cy="10.5" r="6" stroke="currentColor" stroke-width="1.8"/>'
        '<path d="M15.2 15.2L20 20" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "trash": (
        '<path d="M4.5 6.5H19.5M9 4H15M7 6.5L8 19.5H16L17 6.5M10 10V16M14 10V16" '
        'stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "edit": (
        '<path d="M4 16.5L15.5 5L19 8.5L7.5 20H4V16.5Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>'
    ),
    "copy": (
        '<rect x="8.5" y="8.5" width="11" height="11" rx="2" stroke="currentColor" stroke-width="1.7"/>'
        '<path d="M5.5 15.5H4.8C4 15.5 3.5 15 3.5 14.2V4.8C3.5 4 4 3.5 4.8 3.5H14.2C15 3.5 15.5 4 15.5 4.8V5.5" '
        'stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>'
    ),
    "check": (
        '<path d="M5 12.5L9.5 17L19 7" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "sparkles": (
        '<path d="M12 3L13.8 8.2L19 10L13.8 11.8L12 17L10.2 11.8L5 10L10.2 8.2L12 3Z" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/>'
        '<path d="M18.5 16L19.3 18.2L21.5 19L19.3 19.8L18.5 22L17.7 19.8L15.5 19L17.7 18.2L18.5 16Z" fill="currentColor"/>'
    ),
    "chevron_down": (
        '<path d="M6 9L12 15L18 9" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "chevron_up": (
        '<path d="M6 15L12 9L18 15" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "chevron_right": (
        '<path d="M9 6L15 12L9 18" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "moon": (
        '<path d="M20.5 14.2A8.5 8.5 0 0 1 9.8 3.5a8.5 8.5 0 1 0 10.7 10.7Z" '
        'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "sliders": (
        '<path d="M4 6H20M4 12H20M4 18H20" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>'
        '<circle cx="9" cy="6" r="2.1" fill="currentColor"/>'
        '<circle cx="15" cy="12" r="2.1" fill="currentColor"/>'
        '<circle cx="10" cy="18" r="2.1" fill="currentColor"/>'
    ),
    "devices": (
        '<rect x="2.5" y="4.5" width="13" height="10" rx="2" stroke="currentColor" stroke-width="1.7"/>'
        '<path d="M6.5 17.5H11.5M9 14.5V17.5" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>'
        '<rect x="15.5" y="8.5" width="6" height="11" rx="1.5" stroke="currentColor" stroke-width="1.7"/>'
        '<circle cx="18.5" cy="17.3" r="0.7" fill="currentColor"/>'
    ),
    "gear": (
        '<circle cx="12" cy="12" r="3" stroke="currentColor" stroke-width="1.8"/>'
        '<path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 '
        '1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06 '
        'a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06 '
        'a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.01a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 '
        '1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.01a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09 '
        'a1.65 1.65 0 0 0-1.51 1Z" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "close": (
        '<path d="M6 6L18 18M18 6L6 18" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/>'
    ),
    "select_multi": (
        '<rect x="4" y="4" width="6.5" height="6.5" rx="1.5" stroke="currentColor" stroke-width="1.7"/>'
        '<path d="M5.5 7.3L6.8 8.6L9.2 6" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>'
        '<path d="M13.5 7H20M13.5 12H20M4 17H20M4 12H9.5" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>'
    ),
    "volume": (
        '<path d="M4.5 9.5H8.5L13.5 5.5V18.5L8.5 14.5H4.5V9.5Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>'
        '<path d="M16.5 9C17.8 10.5 17.8 13.5 16.5 15M19 6.8C21.3 9.7 21.3 14.3 19 17.2" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>'
    ),
    "broadcast": (
        '<circle cx="12" cy="12" r="2.2" fill="currentColor"/>'
        '<path d="M7.8 7.8C5.5 10.1 5.5 13.9 7.8 16.2M16.2 7.8C18.5 10.1 18.5 13.9 16.2 16.2M4.8 4.8C1 8.8 1 15.2 4.8 19.2M19.2 4.8C23 8.8 23 15.2 19.2 19.2" '
        'stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>'
    ),
    "record": (
        '<circle cx="12" cy="12" r="8" stroke="currentColor" stroke-width="1.8"/>'
        '<circle cx="12" cy="12" r="4" fill="currentColor"/>'
    ),
    "camera": (
        '<path d="M4 8.5C4 7.4 4.9 6.5 6 6.5H8.2L9.6 4.5H14.4L15.8 6.5H18C19.1 6.5 20 7.4 20 8.5V17.5C20 18.6 19.1 19.5 18 19.5H6C4.9 19.5 4 18.6 4 17.5V8.5Z" '
        'stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>'
        '<circle cx="12" cy="13" r="3.2" stroke="currentColor" stroke-width="1.7"/>'
    ),
    "overlay": (
        '<rect x="3" y="4" width="18" height="16" rx="2.5" stroke="currentColor" stroke-width="1.8"/>'
        '<rect x="6.5" y="7" width="11" height="3.2" rx="1.6" fill="currentColor"/>'
    ),
    "spotify": (
        '<circle cx="12" cy="12" r="8.5" stroke="currentColor" stroke-width="1.8"/>'
        '<path d="M7.5 9.8C10.5 8.8 14 9 16.8 10.5M8.2 12.8C10.7 12 13.7 12.2 16 13.5M9 15.6C11 15 13.3 15.2 15 16.2" '
        'stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>'
    ),
    "shield": (
        '<path d="M12 3L19 6V11.5C19 16.2 15.9 19.8 12 21C8.1 19.8 5 16.2 5 11.5V6L12 3Z" '
        'stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>'
        '<path d="M9.2 12.2L11.2 14.2L15 10" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "ban": (
        '<circle cx="12" cy="12" r="8.5" stroke="currentColor" stroke-width="1.8"/>'
        '<path d="M6.2 6.2L17.8 17.8" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "brain": (
        '<path d="M9.5 4.5C7.2 4.5 5.5 6.2 5.5 8.4C4.5 9 4 10.1 4 11.3C4 12.9 5 14.2 6.4 14.6C6.4 17 8.1 19 10.5 19H11.5V4.5H9.5Z" '
        'stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/>'
        '<path d="M14.5 4.5C16.8 4.5 18.5 6.2 18.5 8.4C19.5 9 20 10.1 20 11.3C20 12.9 19 14.2 17.6 14.6C17.6 17 15.9 19 13.5 19H12.5V4.5H14.5Z" '
        'stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/>'
    ),
    "gamepad": (
        '<rect x="3.5" y="7" width="17" height="10" rx="5" stroke="currentColor" stroke-width="1.8"/>'
        '<path d="M8.5 10V14M6.5 12H10.5" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>'
        '<circle cx="15.2" cy="11" r="0.9" fill="currentColor"/><circle cx="17.2" cy="13" r="0.9" fill="currentColor"/>'
    ),
    "power": (
        '<path d="M12 3.5V11M7.3 6.3C5.3 7.8 4 10.2 4 13C4 17.4 7.6 21 12 21C16.4 21 20 17.4 20 13C20 10.2 18.7 7.8 16.7 6.3" '
        'stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "refresh": (
        '<path d="M19 8.5A7.5 7.5 0 0 0 6.5 6.8M5 15.5A7.5 7.5 0 0 0 17.5 17.2" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>'
        '<path d="M19.5 4.5V9H15M4.5 19.5V15H9" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "link": (
        '<path d="M10 14L14 10M8.5 16.5L6.5 18.5C5.1 19.9 2.9 19.9 1.5 18.5M15.5 7.5L17.5 5.5C18.9 4.1 21.1 4.1 22.5 5.5" '
        'stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>'
        '<path d="M9.5 14.5L7.5 16.5C6.1 17.9 6.1 20.1 7.5 21.5M14.5 9.5L16.5 7.5C17.9 6.1 17.9 3.9 16.5 2.5" '
        'stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>'
    ),
    "keyboard": (
        '<rect x="3" y="6" width="18" height="12" rx="2.5" stroke="currentColor" stroke-width="1.8"/>'
        '<path d="M6.5 10H8M10.5 10H12M14.5 10H17.5M7 14.5H17" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>'
    ),
    "user": (
        '<circle cx="12" cy="8.5" r="3.5" stroke="currentColor" stroke-width="1.8"/>'
        '<path d="M5 19.5C5.5 16 8.3 14.5 12 14.5C15.7 14.5 18.5 16 19 19.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "clock": (
        '<circle cx="12" cy="12" r="8.5" stroke="currentColor" stroke-width="1.8"/>'
        '<path d="M12 7.5V12.5L15.5 14.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "bell": (
        '<path d="M12 4C8.7 4 6 6.7 6 10V14.5L4.5 17H19.5L18 14.5V10C18 6.7 15.3 4 12 4Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>'
    ),
    "discord": (
        '<rect x="4" y="6" width="16" height="12" rx="4" stroke="currentColor" stroke-width="1.8"/>'
        '<circle cx="9.5" cy="12" r="1.2" fill="currentColor"/><circle cx="14.5" cy="12" r="1.2" fill="currentColor"/>'
    ),
    "telegram": (
        '<path d="M20.5 4.5L3.5 11.2L9.5 13.5L17.5 7.5L11.5 14.8L16.8 18.5L20.5 4.5Z" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/>'
    ),
    "rocket": (
        '<path d="M14.5 4.5C17.5 4.5 19.5 6.5 19.5 9.5C19.5 12.5 14.5 17.5 10.5 18.5L5.5 13.5C6.5 9.5 11.5 4.5 14.5 4.5Z" stroke="currentColor" stroke-width="1.8"/>'
        '<circle cx="14" cy="10" r="1.4" fill="currentColor"/>'
    ),
    "coffee": (
        '<path d="M4.5 8.5H16V14.5C16 17 14 19 11.5 19H9C6.5 19 4.5 17 4.5 14.5V8.5Z" stroke="currentColor" stroke-width="1.8"/>'
        '<path d="M16 9.5H18C19.1 9.5 20 10.4 20 11.5C20 12.6 19.1 13.5 18 13.5H16" stroke="currentColor" stroke-width="1.7"/>'
    ),
    "flag": (
        '<path d="M6 20V4.5H17.5L15 8.5L17.5 12.5H6" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "play": (
        '<path d="M7.5 5.5L18.5 12L7.5 18.5V5.5Z" fill="currentColor"/>'
    ),
    "eye": (
        '<path d="M2.5 12C4.8 7.5 8.1 5.5 12 5.5C15.9 5.5 19.2 7.5 21.5 12C19.2 16.5 15.9 18.5 12 18.5C8.1 18.5 4.8 16.5 2.5 12Z" '
        'stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>'
        '<circle cx="12" cy="12" r="2.8" fill="currentColor"/>'
    ),
    "eye_off": (
        '<path d="M2.5 12C4.8 7.5 8.1 5.5 12 5.5C15.9 5.5 19.2 7.5 21.5 12C20.2 14.5 18.5 16.3 16.5 17.4M7.5 17.4C5.5 16.3 3.8 14.5 2.5 12" '
        'stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>'
        '<path d="M4 4L20 20" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "lock": (
        '<rect x="5" y="10.5" width="14" height="9.5" rx="2.2" stroke="currentColor" stroke-width="1.8"/>'
        '<path d="M8.5 10.5V7.5C8.5 5.6 10.1 4 12 4C13.9 4 15.5 5.6 15.5 7.5V10.5" '
        'stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>'
        '<circle cx="12" cy="15.2" r="1.2" fill="currentColor"/>'
    ),
    "monitor": (
        '<rect x="3" y="4.5" width="18" height="12" rx="2" stroke="currentColor" stroke-width="1.8"/>'
        '<path d="M8.5 20H15.5M12 16.5V20" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "volume_mute": (
        '<path d="M4.5 9.5H8.5L13.5 5.5V18.5L8.5 14.5H4.5V9.5Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>'
        '<path d="M16.5 9.5L20.5 14.5M20.5 9.5L16.5 14.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "minus": (
        '<path d="M6 12H18" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>'
    ),
}

_CACHE_ICONOS: dict[tuple[str, str, int], QIcon] = {}
_CACHE_PIXMAPS: dict[tuple[str, str, int], QPixmap] = {}


def svg_pixmap(nombre: str, color: str = TEXT_PRIMARY, size: int = 18) -> QPixmap:
    """Renderiza un ícono SVG vectorial nítido con caché en memoria."""
    clave = (nombre, color, int(size))
    if clave in _CACHE_PIXMAPS:
        return _CACHE_PIXMAPS[clave]
    cuerpo = _SVG_PATHS.get(nombre, _SVG_PATHS["sparkles"]).replace("currentColor", color)
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">'
        f"{cuerpo}</svg>"
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()
    _CACHE_PIXMAPS[clave] = pixmap
    return pixmap


def svg_icon(nombre: str, color: str = TEXT_PRIMARY, size: int = 18) -> QIcon:
    """Devuelve un QIcon cacheado para el ícono vectorial pedido."""
    clave = (nombre, color, int(size))
    if clave not in _CACHE_ICONOS:
        _CACHE_ICONOS[clave] = QIcon(svg_pixmap(nombre, color, size))
    return _CACHE_ICONOS[clave]
