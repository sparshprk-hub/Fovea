"""Dark-themed Settings and Custom Timer modals with scroll area, pill switches, and preset editors."""

from __future__ import annotations

import sys

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QKeySequence, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from config import (
    AMBIENT_MODES,
    AppConfig,
    MAX_FOCUS_MINUTES,
    MAX_PILL_OPACITY,
    MAX_SHORT_BREAK_MINUTES,
    MIN_FOCUS_MINUTES,
    MIN_PILL_OPACITY,
    MIN_SHORT_BREAK_MINUTES,
    PILL_THEMES,
    PresetConfig,
    default_presets,
    default_start_hotkey,
)
from ui_theme import ACCENT_FOCUS, TEXT_MUTED, TEXT_PRIMARY, make_font, shared_qss

CHEVRON_COLOR = QColor("#9CA3AF")


def format_hotkey_for_display(raw: str) -> str:
    """Normalize a Qt/user shortcut string into clean OS-friendly display text."""
    text = raw.strip()
    if not text:
        return default_start_hotkey()
    if sys.platform == "darwin":
        text = text.replace("Meta+", "Cmd+").replace("Alt+", "Option+")
    return text


def hotkey_to_qkeysequence(hotkey_str: str) -> QKeySequence:
    """Convert stored hotkey text ('Ctrl+Alt+F' / 'Cmd+Option+F') into a non-empty QKeySequence."""
    text = (hotkey_str or "").strip() or default_start_hotkey()
    qt_seq = text.replace("Cmd+", "Ctrl+" if sys.platform == "darwin" else "Meta+").replace(
        "Option+", "Alt+"
    )
    seq = QKeySequence(qt_seq)
    if seq.isEmpty():
        seq = QKeySequence("Ctrl+Alt+F")
    return seq


class StyledComboBox(QComboBox):
    """QComboBox with crisp antialiased #9CA3AF dropdown chevron."""

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(CHEVRON_COLOR, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        cx = self.width() - 13.0
        cy = self.height() / 2.0 + 1.0
        painter.drawPolyline([QPointF(cx - 4.0, cy - 2.5), QPointF(cx, cy + 2.0), QPointF(cx + 4.0, cy - 2.5)])


class StyledSpinBox(QSpinBox):
    """QSpinBox with crisp antialiased #9CA3AF up/down chevrons."""

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(CHEVRON_COLOR, 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        cx = self.width() - 10.0
        mid_y = self.height() / 2.0
        # Up chevron
        painter.drawPolyline([QPointF(cx - 3.0, mid_y - 3.0), QPointF(cx, mid_y - 6.0), QPointF(cx + 3.0, mid_y - 3.0)])
        # Down chevron
        painter.drawPolyline([QPointF(cx - 3.0, mid_y + 3.0), QPointF(cx, mid_y + 6.0), QPointF(cx + 3.0, mid_y + 3.0)])


class ToggleSwitch(QCheckBox):
    """Pill-style toggle switch matching the dark obsidian UI."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(24)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        track_w, track_h = 38, 20
        track_y = (self.height() - track_h) / 2.0

        painter.setPen(Qt.PenStyle.NoPen)
        if self.isChecked():
            painter.setBrush(QColor(ACCENT_FOCUS))
        else:
            painter.setBrush(QColor(255, 255, 255, 36))
        painter.drawRoundedRect(0.0, track_y, track_w, track_h, track_h / 2.0, track_h / 2.0)

        knob_d = 14.0
        knob_x = (track_w - knob_d - 3.0) if self.isChecked() else 3.0
        knob_y = track_y + 3.0
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawEllipse(int(round(knob_x)), int(round(knob_y)), int(knob_d), int(knob_d))

        painter.setPen(QColor(TEXT_PRIMARY))
        painter.setFont(make_font(13, QFont.Weight.Normal))
        painter.drawText(
            track_w + 12,
            0,
            max(10, self.width() - track_w - 12),
            self.height(),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self.text(),
        )


def _make_divider(parent: QWidget) -> QFrame:
    div = QFrame(parent)
    div.setObjectName("SectionDivider")
    div.setFrameShape(QFrame.Shape.HLine)
    return div


class SettingsDialog(QDialog):
    """Scrollable dark-mode Settings modal with pinned header and Cancel/Save footer."""

    def __init__(self, config: AppConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Fovea Settings")
        self.setModal(True)
        self.setStyleSheet(shared_qss())

        screen = QGuiApplication.primaryScreen()
        avail_h = screen.availableGeometry().height() if screen is not None else 768
        target_h = min(620, max(440, avail_h - 120))
        self.setMinimumSize(480, min(460, target_h))
        self.resize(520, target_h)

        self._config = AppConfig.from_dict(config.to_dict())
        self._preset_rows: list[tuple[QLineEdit, StyledSpinBox, StyledSpinBox]] = []
        self._build_ui()
        self._load_from_config()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        # Pinned top header
        title = QLabel("Fovea Settings", self)
        title.setFont(make_font(18, QFont.Weight.DemiBold))
        root.addWidget(title)

        # Scrollable middle container
        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        self.scroll_content = QWidget(self.scroll_area)
        self.scroll_content.setStyleSheet("background: transparent;")
        content_layout = QVBoxLayout(self.scroll_content)
        content_layout.setContentsMargins(0, 0, 6, 4)
        content_layout.setSpacing(10)

        # Card 1: Quick Start Shortcut
        hotkey_group = QGroupBox("QUICK START SHORTCUT", self.scroll_content)
        hk_layout = QHBoxLayout(hotkey_group)
        hk_layout.setContentsMargins(10, 6, 10, 6)
        hk_layout.setSpacing(10)

        hk_hint = QLabel("Global Start / Pause:", hotkey_group)
        hk_hint.setStyleSheet(f"color: {TEXT_MUTED};")

        self.hotkey_edit = QKeySequenceEdit(hotkey_group)
        self.hotkey_edit.setMaximumSequenceLength(1)
        self._configure_hotkey_widget_palette()

        self.hotkey_reset_btn = QPushButton("Reset", hotkey_group)
        self.hotkey_reset_btn.clicked.connect(self._reset_hotkey)

        hk_layout.addWidget(hk_hint)
        hk_layout.addWidget(self.hotkey_edit, stretch=1)
        hk_layout.addWidget(self.hotkey_reset_btn)
        content_layout.addWidget(hotkey_group)

        # Card 2: 3 Editable Quick-Start Presets
        presets_group = QGroupBox("QUICK-START PRESETS", self.scroll_content)
        grid = QGridLayout(presets_group)
        grid.setContentsMargins(10, 6, 10, 6)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)

        for col, header in enumerate(("Name", "Focus", "Break")):
            lbl = QLabel(header, presets_group)
            lbl.setObjectName("MutedLabel")
            grid.addWidget(lbl, 0, col)

        for row in range(3):
            name_edit = QLineEdit(presets_group)
            name_edit.setMaxLength(32)
            focus_spin = StyledSpinBox(presets_group)
            focus_spin.setRange(MIN_FOCUS_MINUTES, MAX_FOCUS_MINUTES)
            focus_spin.setSuffix(" min")
            break_spin = StyledSpinBox(presets_group)
            break_spin.setRange(MIN_SHORT_BREAK_MINUTES, MAX_SHORT_BREAK_MINUTES)
            break_spin.setSuffix(" min")

            grid.addWidget(name_edit, row + 1, 0)
            grid.addWidget(focus_spin, row + 1, 1)
            grid.addWidget(break_spin, row + 1, 2)
            self._preset_rows.append((name_edit, focus_spin, break_spin))

        content_layout.addWidget(presets_group)

        # Card 3: Floating Pill & Ambient Sound
        visuals_group = QGroupBox("PILL APPEARANCE \u2022 AMBIENT SOUND", self.scroll_content)
        v_grid = QGridLayout(visuals_group)
        v_grid.setContentsMargins(10, 6, 10, 6)
        v_grid.setHorizontalSpacing(10)
        v_grid.setVerticalSpacing(8)

        v_grid.addWidget(QLabel("Pill Theme", visuals_group), 0, 0)
        self.pill_theme_combo = StyledComboBox(visuals_group)
        self.pill_theme_combo.addItems(list(PILL_THEMES))
        v_grid.addWidget(self.pill_theme_combo, 0, 1, 1, 2)

        v_grid.addWidget(QLabel("Resting Opacity", visuals_group), 1, 0)
        self.opacity_slider = QSlider(Qt.Orientation.Horizontal, visuals_group)
        self.opacity_slider.setRange(MIN_PILL_OPACITY, MAX_PILL_OPACITY)
        self.opacity_value_label = QLabel("30%", visuals_group)
        self.opacity_value_label.setMinimumWidth(38)
        self.opacity_slider.valueChanged.connect(
            lambda val: self.opacity_value_label.setText(f"{val}%")
        )
        v_grid.addWidget(self.opacity_slider, 1, 1)
        v_grid.addWidget(self.opacity_value_label, 1, 2)

        v_grid.addWidget(_make_divider(visuals_group), 2, 0, 1, 3)

        v_grid.addWidget(QLabel("Ambient Sound", visuals_group), 3, 0)
        self.ambient_combo = StyledComboBox(visuals_group)
        self.ambient_combo.addItems(list(AMBIENT_MODES))
        v_grid.addWidget(self.ambient_combo, 3, 1, 1, 2)

        v_grid.addWidget(QLabel("Ambient Volume", visuals_group), 4, 0)
        self.ambient_volume_slider = QSlider(Qt.Orientation.Horizontal, visuals_group)
        self.ambient_volume_slider.setRange(0, 100)
        self.ambient_volume_label = QLabel("35%", visuals_group)
        self.ambient_volume_label.setMinimumWidth(38)
        self.ambient_volume_slider.valueChanged.connect(
            lambda val: self.ambient_volume_label.setText(f"{val}%")
        )
        v_grid.addWidget(self.ambient_volume_slider, 4, 1)
        v_grid.addWidget(self.ambient_volume_label, 4, 2)

        content_layout.addWidget(visuals_group)

        # Card 4: Window & Focus Behavior (3-tier focus mode + pill toggle switches)
        behavior_group = QGroupBox("BEHAVIOR \u2022 AUDIO", self.scroll_content)
        b_layout = QVBoxLayout(behavior_group)
        b_layout.setContentsMargins(10, 6, 10, 6)
        b_layout.setSpacing(6)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Focus Mode", behavior_group))
        self.focus_mode_combo = StyledComboBox(behavior_group)
        self.focus_mode_combo.addItem("Strict — Fullscreen + Lockdown", "strict")
        self.focus_mode_combo.addItem("Normal — Fullscreen + Out Watchdog", "normal")
        self.focus_mode_combo.addItem("Lenient — Lightweight Floating Timer", "lenient")
        mode_row.addWidget(self.focus_mode_combo, stretch=1)
        b_layout.addLayout(mode_row)

        self.pill_checkbox = ToggleSwitch("Show Floating Pill", behavior_group)
        self.close_window_checkbox = ToggleSwitch(
            "Close target window when session ends", behavior_group
        )
        self.mute_checkbox = ToggleSwitch("Mute Chime Sounds", behavior_group)

        b_layout.addWidget(self.pill_checkbox)
        b_layout.addWidget(self.close_window_checkbox)
        b_layout.addWidget(self.mute_checkbox)
        content_layout.addWidget(behavior_group)
        content_layout.addStretch(1)

        self.scroll_area.setWidget(self.scroll_content)
        root.addWidget(self.scroll_area, stretch=1)

        # Pinned bottom footer outside scroll area
        root.addWidget(_make_divider(self))
        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 4, 0, 0)
        btn_row.addStretch(1)
        self.cancel_btn = QPushButton("Cancel", self)
        self.cancel_btn.clicked.connect(self.reject)

        self.save_btn = QPushButton("Save", self)
        self.save_btn.setObjectName("PrimaryButton")
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self.accept)

        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.save_btn)
        root.addLayout(btn_row)

    def _configure_hotkey_widget_palette(self) -> None:
        pal = self.hotkey_edit.palette()
        light_text = QColor("#F3F4F6")
        muted_ph = QColor("#8E96A4")
        dark_base = QColor("#14161B")
        pal.setColor(QPalette.ColorRole.Text, light_text)
        pal.setColor(QPalette.ColorRole.WindowText, light_text)
        pal.setColor(QPalette.ColorRole.PlaceholderText, muted_ph)
        pal.setColor(QPalette.ColorRole.Base, dark_base)
        self.hotkey_edit.setPalette(pal)

        inner_edit = self.hotkey_edit.findChild(QLineEdit)
        if inner_edit is not None:
            inner_edit.setPalette(pal)
            inner_edit.setPlaceholderText("Click & press keys...")

    def _reset_hotkey(self) -> None:
        self._set_hotkey_edit(default_start_hotkey())

    def _set_hotkey_edit(self, hotkey_str: str) -> None:
        self.hotkey_edit.setKeySequence(hotkey_to_qkeysequence(hotkey_str))

    def _load_from_config(self) -> None:
        self._set_hotkey_edit(self._config.start_hotkey)

        defaults = default_presets()
        for idx, (name_edit, focus_spin, break_spin) in enumerate(self._preset_rows):
            preset = (
                self._config.presets[idx] if idx < len(self._config.presets) else defaults[idx]
            ).clamped()
            name_edit.setText(preset.name)
            focus_spin.setValue(preset.focus_minutes)
            break_spin.setValue(preset.short_break_minutes)

        theme_idx = max(0, self.pill_theme_combo.findText(self._config.pill_theme))
        self.pill_theme_combo.setCurrentIndex(theme_idx)
        self.opacity_slider.setValue(self._config.pill_resting_opacity)

        amb_idx = max(0, self.ambient_combo.findText(self._config.ambient_mode))
        self.ambient_combo.setCurrentIndex(amb_idx)
        self.ambient_volume_slider.setValue(self._config.ambient_volume)

        mode = self._config.effective_focus_mode()
        mode_idx = max(0, self.focus_mode_combo.findData(mode))
        self.focus_mode_combo.setCurrentIndex(mode_idx)
        self.pill_checkbox.setChecked(self._config.show_floating_pill)
        self.close_window_checkbox.setChecked(self._config.close_window_on_end)
        self.mute_checkbox.setChecked(self._config.mute_sounds)

    def to_config(self) -> AppConfig:
        """Return an updated AppConfig reflecting current dialog inputs."""
        updated = AppConfig.from_dict(self._config.to_dict())

        seq_str = self.hotkey_edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
        updated.start_hotkey = format_hotkey_for_display(seq_str) if seq_str else self._config.start_hotkey

        defaults = default_presets()
        new_presets: list[PresetConfig] = []
        for idx, (name_edit, focus_spin, break_spin) in enumerate(self._preset_rows):
            orig = self._config.presets[idx] if idx < len(self._config.presets) else defaults[idx]
            name = name_edit.text().strip()[:32] or orig.name
            new_presets.append(
                PresetConfig(
                    name=name,
                    focus_minutes=focus_spin.value(),
                    short_break_minutes=break_spin.value(),
                    long_break_minutes=max(orig.long_break_minutes, break_spin.value()),
                    cycles_before_long_break=orig.cycles_before_long_break,
                ).clamped()
            )
        updated.presets = new_presets
        if 0 <= updated.active_preset_index < len(new_presets):
            updated.active_preset = new_presets[updated.active_preset_index].name

        updated.pill_theme = self.pill_theme_combo.currentText()
        updated.pill_resting_opacity = self.opacity_slider.value()
        updated.ambient_mode = self.ambient_combo.currentText()
        updated.ambient_volume = self.ambient_volume_slider.value()

        updated.show_floating_pill = self.pill_checkbox.isChecked()
        chosen_mode = str(self.focus_mode_combo.currentData() or "normal")
        updated.set_focus_mode(chosen_mode)
        updated.close_window_on_end = self.close_window_checkbox.isChecked()
        updated.mute_sounds = self.mute_checkbox.isChecked()
        return updated


def parse_custom_minutes(raw: object) -> int | None:
    """Parse an integer duration and clamp to [MIN_FOCUS_MINUTES, MAX_FOCUS_MINUTES]."""
    if raw is None or isinstance(raw, bool):
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        value = int(text)
    except ValueError:
        return None
    return max(MIN_FOCUS_MINUTES, min(MAX_FOCUS_MINUTES, value))


class CustomTimerDialog(QDialog):
    """Focused modal for starting a custom-length focus block safely."""

    def __init__(self, default_minutes: int = 25, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Fovea — Custom Timer")
        self.setMinimumWidth(340)
        self.setModal(True)
        self.setStyleSheet(shared_qss())

        clamped_default = max(MIN_FOCUS_MINUTES, min(MAX_FOCUS_MINUTES, int(default_minutes)))
        self.selected_minutes: int | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        heading = QLabel("Custom Focus Timer", self)
        heading.setFont(make_font(16, QFont.Weight.DemiBold))
        layout.addWidget(heading)

        subtitle = QLabel(
            f"Enter duration in minutes ({MIN_FOCUS_MINUTES}–{MAX_FOCUS_MINUTES}):",
            self,
        )
        subtitle.setObjectName("MutedLabel")
        layout.addWidget(subtitle)

        self.minutes_input = QLineEdit(str(clamped_default), self)
        self.minutes_input.setPlaceholderText("Minutes (e.g. 45)")
        self.minutes_input.selectAll()
        self.minutes_input.returnPressed.connect(self._on_start_clicked)
        layout.addWidget(self.minutes_input)

        self.error_label = QLabel("", self)
        self.error_label.setStyleSheet("color: #E06C75; font-size: 12px;")
        self.error_label.hide()
        layout.addWidget(self.error_label)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.cancel_btn = QPushButton("Cancel", self)
        self.cancel_btn.clicked.connect(self.reject)

        self.start_btn = QPushButton("Start Focus", self)
        self.start_btn.setObjectName("PrimaryButton")
        self.start_btn.setDefault(True)
        self.start_btn.clicked.connect(self._on_start_clicked)

        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.start_btn)
        layout.addLayout(btn_row)

    def _on_start_clicked(self) -> None:
        parsed = parse_custom_minutes(self.minutes_input.text())
        if parsed is None:
            self.error_label.setText(
                f"Enter a whole number ({MIN_FOCUS_MINUTES}–{MAX_FOCUS_MINUTES} min)."
            )
            self.error_label.show()
            return
        self.selected_minutes = parsed
        self.accept()
