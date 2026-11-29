"""Sistema visual de Lorkhan WattScope (identidad «Lorkhan Editorial Tech»).

Centraliza aquí todos los tokens —color, tipografía, espaciado, radios y
medidas de control— y genera la hoja de estilos QSS de la aplicación. Nada de
estos valores debe estar disperso en los widgets: si hay que ajustar el
aspecto, se ajusta en este módulo.
"""

from __future__ import annotations

from PySide6.QtGui import QFontDatabase

# --- Tokens de color (tema oscuro, predeterminado) ----------------------------

COLORS: dict[str, str] = {
    "bg": "#151816",
    "surface": "#1D221F",
    "surface_raised": "#252B27",
    "surface_subtle": "#202622",
    "border": "#343C36",
    # Borde de controles (campos/botones): exige ≥3:1 contra el fondo para
    # que el límite del control sea perceptible (WCAG 1.4.11).
    "border_control": "#6A766E",
    "border_control_hover": "#8B978F",
    "border_hover": "#465049",
    "text_primary": "#E8ECE8",
    "text_secondary": "#A5AEA7",
    "text_muted": "#78837B",
    "accent": "#789681",
    "accent_hover": "#8BA995",
    "accent_pressed": "#607D69",
    "on_accent": "#151816",
    "selection": "#34473A",
    "danger": "#C87979",
    "success": "#83A98A",
    "warning": "#C6A36D",
}

# --- Tokens de espaciado (múltiplos de 4 px) ---------------------------------

SPACING: dict[str, int] = {
    "xs": 4,
    "sm": 8,
    "md": 12,
    "lg": 16,
    "xl": 24,
    "xxl": 32,
    "page": 36,
}

# --- Tokens de forma ---------------------------------------------------------

RADII: dict[str, int] = {
    "sm": 4,
    "control": 8,
    "panel": 10,
}

# --- Escala tipográfica (px) -------------------------------------------------

TYPE_SCALE: dict[str, int] = {
    "caption": 11,
    "meta": 12,
    "body": 13,
    "highlight": 16,
    "subtitle": 20,
    "title": 24,
}

# Preferencia de tipografía de interfaz; se recorre la lista buscando la
# primera familia realmente instalada (nunca dependemos de una fuente ajena).
FONT_PREFERENCES = ("Inter", "Noto Sans", "Liberation Sans", "DejaVu Sans")
FONT_MONO_PREFERENCES = ("JetBrains Mono", "Cascadia Mono", "DejaVu Sans Mono")


def pick_font_family(
    preferences: tuple[str, ...] = FONT_PREFERENCES, fallback: str = "Sans Serif"
) -> str:
    """Devuelve la primera familia disponible o la familia de respaldo."""
    available = set(QFontDatabase.families())
    for name in preferences:
        if name in available:
            return name
    return fallback


# --- Estado semántico de los controles ---------------------------------------


def repolish(widget) -> None:
    """Fuerza el repintado de un widget tras cambiar una propiedad de estilo."""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def apply_tone(widget, tone: str | None) -> None:
    """Asigna la propiedad ``tone`` y fuerza el repintado del widget.

    Los tonos disponibles son: ``idle``, ``busy``, ``ok``, ``error``,
    ``muted``.
    """
    widget.setProperty("tone", tone)
    repolish(widget)


def build_stylesheet() -> str:
    """Genera la hoja de estilos QSS completa a partir de los tokens."""
    c = COLORS
    t = TYPE_SCALE
    r = RADII
    font = pick_font_family()
    mono = pick_font_family(FONT_MONO_PREFERENCES, fallback="Monospace")

    return f"""
* {{
    font-family: "{font}";
    outline: none;
}}
QMainWindow {{
    background: {c['bg']};
}}
QWidget#root {{
    background: {c['bg']};
    color: {c['text_primary']};
}}
QLabel {{
    background: transparent;
    color: {c['text_primary']};
}}
QLabel#accentRule {{
    background: {c['accent']};
    border: none;
    border-radius: 1px;
}}
QLabel#pageTitle {{
    font-size: {t['title']}px;
    font-weight: 600;
}}
QLabel#pageSubtitle,
QLabel#hintLabel {{
    color: {c['text_muted']};
    font-size: {t['meta']}px;
}}
QLabel#fieldLabel,
QLabel#sectionLabel {{
    color: {c['text_secondary']};
    font-size: {t['meta']}px;
}}
QLabel#storyTitle {{
    font-size: {t['subtitle']}px;
    font-weight: 600;
    color: {c['text_primary']};
}}
QLabel#storyAuthor {{
    color: {c['text_secondary']};
    font-size: {t['body']}px;
}}
QLabel#errorMessage {{
    color: {c['danger']};
    font-size: {t['body']}px;
}}
QLabel#statLabel {{
    color: {c['text_muted']};
    font-size: {t['caption']}px;
}}
QLabel#statValue {{
    color: {c['text_primary']};
    font-size: {t['highlight']}px;
}}
QLabel#statValue[tone="muted"] {{
    color: {c['text_muted']};
    font-size: {t['body']}px;
}}
QLabel#coverFrame {{
    background: {c['surface_subtle']};
    border: 1px dashed {c['border']};
    border-radius: {r['panel']}px;
    color: {c['text_secondary']};
    font-size: {t['meta']}px;
}}
QLabel#coverFrame[hasimage="true"] {{
    background: {c['surface']};
    border: 1px solid {c['border']};
}}
QLabel#statusLabel {{
    font-size: {t['meta']}px;
    color: {c['text_muted']};
}}
QLabel#statusLabel[tone="busy"] {{
    color: {c['warning']};
}}
QLabel#statusLabel[tone="ok"] {{
    color: {c['success']};
}}
QLabel#statusLabel[tone="error"] {{
    color: {c['danger']};
}}
QLineEdit {{
    background: {c['surface']};
    border: 1px solid {c['border_control']};
    border-radius: {r['control']}px;
    padding: 9px 12px;
    color: {c['text_primary']};
    font-family: "{mono}";
    font-size: {t['body']}px;
    selection-background-color: {c['selection']};
    selection-color: {c['text_primary']};
}}
QLineEdit:hover {{
    border-color: {c['border_control_hover']};
}}
QLineEdit:focus {{
    border-color: {c['accent']};
}}
QLineEdit:disabled {{
    background: {c['surface_subtle']};
    color: {c['text_muted']};
}}
QLineEdit QToolButton#qt_clearbutton {{
    background: transparent;
    border: none;
    border-radius: {r['sm']}px;
    margin: 2px;
}}
QLineEdit QToolButton#qt_clearbutton:hover {{
    background: {c['surface_raised']};
}}
QPushButton {{
    background: {c['surface']};
    color: {c['text_secondary']};
    border: 1px solid {c['border_control']};
    border-radius: {r['control']}px;
    padding: 9px 16px;
    font-size: {t['body']}px;
}}
QPushButton:hover {{
    background: {c['surface_raised']};
    color: {c['text_primary']};
    border-color: {c['border_control_hover']};
}}
QPushButton:pressed {{
    background: {c['surface_subtle']};
}}
QPushButton:disabled {{
    color: {c['text_muted']};
    background: {c['surface_subtle']};
    border-color: {c['border']};
}}
QPushButton#primaryButton {{
    background: {c['accent']};
    color: {c['on_accent']};
    border: 1px solid {c['accent']};
    font-weight: 600;
    padding: 9px 20px;
}}
QPushButton#primaryButton:hover {{
    background: {c['accent_hover']};
    border-color: {c['accent_hover']};
}}
QPushButton#primaryButton:pressed {{
    background: {c['accent_pressed']};
    border-color: {c['accent_pressed']};
}}
QPushButton#primaryButton:disabled {{
    background: {c['surface_subtle']};
    border-color: {c['border']};
    color: {c['text_muted']};
}}
QFrame#separator {{
    background: {c['border']};
    max-height: 1px;
    min-height: 1px;
    border: none;
}}
QScrollArea {{
    background: transparent;
    border: none;
}}
QScrollArea > QWidget > QWidget {{
    background: transparent;
}}
QScrollBar:vertical {{
    background: {c['bg']};
    width: 12px;
    margin: 0;
    border: none;
}}
QScrollBar::handle:vertical {{
    background: {c['border']};
    min-height: 28px;
    border-radius: 4px;
    margin: 3px;
}}
QScrollBar::handle:vertical:hover {{
    background: {c['border_hover']};
}}
QScrollBar:horizontal {{
    background: {c['bg']};
    height: 12px;
    margin: 0;
    border: none;
}}
QScrollBar::handle:horizontal {{
    background: {c['border']};
    min-width: 28px;
    border-radius: 4px;
    margin: 3px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {c['border_hover']};
}}
QScrollBar::add-line,
QScrollBar::sub-line {{
    width: 0;
    height: 0;
    background: transparent;
    border: none;
}}
QScrollBar::add-page,
QScrollBar::sub-page {{
    background: transparent;
}}
QScrollBar::corner {{
    background: transparent;
}}
QStatusBar {{
    background: {c['surface_subtle']};
    color: {c['text_secondary']};
    border-top: 1px solid {c['border']};
    font-size: {t['meta']}px;
    padding: 5px 12px;
}}
QStatusBar::item {{
    border: none;
}}
QToolTip {{
    background: {c['surface_raised']};
    color: {c['text_primary']};
    border: 1px solid {c['border']};
    padding: 6px 8px;
    font-size: {t['meta']}px;
}}
"""
