"""Design tokens, typography helpers, and shared dark-mode QSS stylesheet."""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont

# Color Palette Tokens
SURFACE_OBSIDIAN = "#14161B"
SURFACE_CARD = "#1C1F26"
BORDER_SUBTLE_HEX = "#FFFFFF"
BORDER_SUBTLE_ALPHA = 20  # ~8% of 255
BORDER_SUBTLE_QSS = "rgba(255, 255, 255, 0.08)"
TEXT_PRIMARY = "#ECEFF4"
TEXT_MUTED = "#8E96A4"
ACCENT_FOCUS = "#6B8AFF"
ACCENT_AMBER = "#F5A623"
ACCENT_BREAK = "#4FD1C5"
ACCENT_DANGER = "#E06C75"
BREAK_BACKDROP_QCOLOR = QColor(11, 13, 18, int(255 * 0.93))

FONT_FAMILIES = ["Segoe UI Variable", "Segoe UI"]


def make_font(
    pixel_size: int,
    weight: QFont.Weight = QFont.Weight.Normal,
    tabular: bool = False,
) -> QFont:
    """Create a crisp antialiased font with Segoe UI Variable / Segoe UI fallback."""
    font = QFont()
    font.setFamilies(FONT_FAMILIES)
    font.setPixelSize(pixel_size)
    font.setWeight(weight)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    if tabular:
        font.setFixedPitch(False)
        font.setKerning(False)
    return font


def make_mono_digits_font(
    pixel_size: int,
    weight: QFont.Weight = QFont.Weight.Light,
) -> QFont:
    """Create a monospaced/tabular-numeral font so countdown digits never jitter."""
    font = QFont()
    font.setFamilies(["SF Mono", "Cascadia Mono", "Consolas", "Menlo", *FONT_FAMILIES])
    font.setPixelSize(pixel_size)
    font.setWeight(weight)
    font.setFixedPitch(True)
    font.setKerning(False)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return font


def shared_qss() -> str:
    """Return the shared distraction-free dark QSS stylesheet for dialogs and menus."""
    return f"""
    QDialog, QWidget#SettingsRoot {{
        background-color: {SURFACE_OBSIDIAN};
        color: {TEXT_PRIMARY};
        font-family: "Segoe UI Variable", "Segoe UI", sans-serif;
        font-size: 13px;
    }}
    QGroupBox {{
        background-color: {SURFACE_CARD};
        border: 1px solid {BORDER_SUBTLE_QSS};
        border-radius: 12px;
        margin-top: 14px;
        padding: 14px 12px 10px 12px;
        font-weight: 600;
        color: {TEXT_PRIMARY};
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        subcontrol-position: top left;
        left: 12px;
        top: 1px;
        padding: 0 6px;
        color: {TEXT_MUTED};
        font-size: 11px;
        letter-spacing: 0.6px;
    }}
    QLabel {{
        color: {TEXT_PRIMARY};
        background: transparent;
    }}
    QLabel#MutedLabel {{
        color: {TEXT_MUTED};
        font-size: 12px;
    }}
    QComboBox, QSpinBox, QLineEdit, QKeySequenceEdit {{
        background-color: {SURFACE_OBSIDIAN};
        color: #F3F4F6;
        border: 1px solid {BORDER_SUBTLE_QSS};
        border-radius: 8px;
        padding: 5px 10px;
        min-height: 20px;
    }}
    QKeySequenceEdit QLineEdit {{
        background-color: transparent;
        color: #F3F4F6;
        border: none;
        padding: 0px;
        selection-background-color: {ACCENT_FOCUS};
        selection-color: #FFFFFF;
    }}
    QComboBox:hover, QSpinBox:hover, QLineEdit:hover, QKeySequenceEdit:hover {{
        border: 1px solid rgba(255, 255, 255, 0.24);
        background-color: #181B22;
    }}
    QComboBox:focus, QSpinBox:focus, QLineEdit:focus, QKeySequenceEdit:focus {{
        border: 1px solid {ACCENT_FOCUS};
    }}
    QComboBox::drop-down {{
        border: none;
        width: 24px;
        background: transparent;
    }}
    QComboBox::down-arrow {{
        image: none;
        border: none;
    }}
    QSpinBox::up-button, QSpinBox::down-button {{
        background: transparent;
        border: none;
        width: 18px;
    }}
    QSpinBox::up-arrow, QSpinBox::down-arrow {{
        image: none;
        border: none;
    }}
    QScrollArea {{
        background: transparent;
        border: none;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 6px;
        margin: 4px 0px;
    }}
    QScrollBar::handle:vertical {{
        background: rgba(255, 255, 255, 0.20);
        border-radius: 3px;
        min-height: 28px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: rgba(255, 255, 255, 0.36);
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: transparent;
        height: 0px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {SURFACE_CARD};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_SUBTLE_QSS};
        selection-background-color: {ACCENT_FOCUS};
        selection-color: #FFFFFF;
    }}
    QCheckBox {{
        color: {TEXT_PRIMARY};
        spacing: 10px;
        padding: 4px 0px;
    }}
    QCheckBox::indicator {{
        width: 18px;
        height: 18px;
        border-radius: 5px;
        border: 1px solid rgba(255, 255, 255, 0.18);
        background-color: {SURFACE_OBSIDIAN};
    }}
    QCheckBox::indicator:checked {{
        background-color: {ACCENT_FOCUS};
        border-color: {ACCENT_FOCUS};
    }}
    QPushButton {{
        background-color: {SURFACE_CARD};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_SUBTLE_QSS};
        border-radius: 10px;
        padding: 8px 18px;
        font-weight: 600;
    }}
    QPushButton:hover {{
        background-color: #252933;
        border-color: rgba(255, 255, 255, 0.16);
    }}
    QPushButton#PrimaryButton {{
        background-color: {ACCENT_FOCUS};
        color: #FFFFFF;
        border: none;
    }}
    QPushButton#PrimaryButton:hover {{
        background-color: #7D98FF;
    }}
    QMenu {{
        background-color: {SURFACE_CARD};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_SUBTLE_QSS};
        border-radius: 10px;
        padding: 6px;
    }}
    QMenu::item {{
        padding: 7px 20px 7px 14px;
        border-radius: 6px;
    }}
    QMenu::item:selected {{
        background-color: rgba(107, 138, 255, 0.22);
    }}
    QMenu::item:disabled {{
        color: {TEXT_MUTED};
        background-color: transparent;
    }}
    QMenu::separator {{
        height: 1px;
        background: {BORDER_SUBTLE_QSS};
        margin: 5px 8px;
    }}
    QSlider::groove:horizontal {{
        height: 5px;
        border-radius: 2px;
        background: rgba(255, 255, 255, 0.12);
    }}
    QSlider::sub-page:horizontal {{
        height: 5px;
        border-radius: 2px;
        background: {ACCENT_FOCUS};
    }}
    QSlider::handle:horizontal {{
        width: 14px;
        height: 14px;
        margin: -5px 0px;
        border-radius: 7px;
        background: {TEXT_PRIMARY};
        border: 2px solid {ACCENT_FOCUS};
    }}
    QFrame#SectionDivider {{
        background-color: rgba(255, 255, 255, 0.08);
        max-height: 1px;
        min-height: 1px;
        border: none;
    }}
    """
