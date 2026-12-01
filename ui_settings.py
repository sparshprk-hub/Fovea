"""Dark-themed Settings dialog for presets, custom durations, window behavior, and audio."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from config import (
    AppConfig,
    BUILTIN_PRESETS,
    MAX_CYCLES,
    MAX_FOCUS_MINUTES,
    MAX_LONG_BREAK_MINUTES,
    MAX_SHORT_BREAK_MINUTES,
    MIN_CYCLES,
    MIN_FOCUS_MINUTES,
    MIN_LONG_BREAK_MINUTES,
    MIN_SHORT_BREAK_MINUTES,
    PresetConfig,
)
from ui_theme import make_font, shared_qss


class SettingsDialog(QDialog):
    """Settings modal styled with the shared dark obsidian theme."""

    def __init__(self, config: AppConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Fovea Settings")
        self.setMinimumWidth(430)
        self.setModal(True)
        self.setStyleSheet(shared_qss())

        self._config = AppConfig.from_dict(config.to_dict())
        self._build_ui()
        self._load_from_config()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        title = QLabel("Fovea Settings", self)
        title.setFont(make_font(18, QFont.Weight.DemiBold))
        layout.addWidget(title)

        # Group 1: Preset & Custom Durations
        preset_group = QGroupBox("PRESET & CUSTOM DURATIONS", self)
        preset_form = QFormLayout(preset_group)
        preset_form.setSpacing(10)

        self.preset_combo = QComboBox(preset_group)
        self.preset_combo.addItems(["Pomodoro", "Deep Work", "Custom"])
        self.preset_combo.currentTextChanged.connect(self._on_preset_changed)
        preset_form.addRow("Active Preset", self.preset_combo)

        self.preset_summary_label = QLabel("", preset_group)
        self.preset_summary_label.setObjectName("MutedLabel")
        preset_form.addRow("", self.preset_summary_label)

        self.focus_spin = QSpinBox(preset_group)
        self.focus_spin.setRange(MIN_FOCUS_MINUTES, MAX_FOCUS_MINUTES)
        self.focus_spin.setSuffix(" min")

        self.short_break_spin = QSpinBox(preset_group)
        self.short_break_spin.setRange(MIN_SHORT_BREAK_MINUTES, MAX_SHORT_BREAK_MINUTES)
        self.short_break_spin.setSuffix(" min")

        self.long_break_spin = QSpinBox(preset_group)
        self.long_break_spin.setRange(MIN_LONG_BREAK_MINUTES, MAX_LONG_BREAK_MINUTES)
        self.long_break_spin.setSuffix(" min")

        self.cycles_spin = QSpinBox(preset_group)
        self.cycles_spin.setRange(MIN_CYCLES, MAX_CYCLES)
        self.cycles_spin.setSuffix(" cycles")

        preset_form.addRow("Custom Focus", self.focus_spin)
        preset_form.addRow("Custom Short Break", self.short_break_spin)
        preset_form.addRow("Custom Long Break", self.long_break_spin)
        preset_form.addRow("Custom Cycles", self.cycles_spin)
        layout.addWidget(preset_group)

        # Group 2: Window & Focus Behavior
        behavior_group = QGroupBox("WINDOW & FOCUS BEHAVIOR", self)
        behavior_layout = QVBoxLayout(behavior_group)
        behavior_layout.setSpacing(8)

        self.pill_checkbox = QCheckBox("Show Floating Pill", behavior_group)
        self.strict_focus_checkbox = QCheckBox(
            "Strict Window Focus (keep target window in foreground)", behavior_group
        )
        self.close_window_checkbox = QCheckBox(
            "Close target window when session ends", behavior_group
        )
        behavior_layout.addWidget(self.pill_checkbox)
        behavior_layout.addWidget(self.strict_focus_checkbox)
        behavior_layout.addWidget(self.close_window_checkbox)
        layout.addWidget(behavior_group)

        # Group 3: Audio
        audio_group = QGroupBox("AUDIO", self)
        audio_layout = QVBoxLayout(audio_group)
        self.mute_checkbox = QCheckBox("Mute Sounds", audio_group)
        audio_layout.addWidget(self.mute_checkbox)
        layout.addWidget(audio_group)

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.cancel_btn = QPushButton("Cancel", self)
        self.cancel_btn.clicked.connect(self.reject)

        self.save_btn = QPushButton("Save", self)
        self.save_btn.setObjectName("PrimaryButton")
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self.accept)

        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.save_btn)
        layout.addLayout(btn_row)

    def _on_preset_changed(self, name: str) -> None:
        if name in BUILTIN_PRESETS:
            p = BUILTIN_PRESETS[name]
            self.preset_summary_label.setText(
                f"{p.focus_minutes}m focus / {p.short_break_minutes}m short / "
                f"{p.long_break_minutes}m long ({p.cycles_before_long_break} cycles)"
            )
        else:
            self.preset_summary_label.setText("Uses the custom durations configured below")

    def _load_from_config(self) -> None:
        idx = self.preset_combo.findText(self._config.active_preset)
        self.preset_combo.setCurrentIndex(max(0, idx))
        self._on_preset_changed(self.preset_combo.currentText())

        custom = self._config.custom_preset.clamped()
        self.focus_spin.setValue(custom.focus_minutes)
        self.short_break_spin.setValue(custom.short_break_minutes)
        self.long_break_spin.setValue(custom.long_break_minutes)
        self.cycles_spin.setValue(custom.cycles_before_long_break)

        self.pill_checkbox.setChecked(self._config.show_floating_pill)
        self.strict_focus_checkbox.setChecked(self._config.strict_window_focus)
        self.close_window_checkbox.setChecked(self._config.close_window_on_end)
        self.mute_checkbox.setChecked(self._config.mute_sounds)

    def to_config(self) -> AppConfig:
        """Return an updated AppConfig reflecting current dialog inputs."""
        updated = AppConfig.from_dict(self._config.to_dict())
        updated.active_preset = self.preset_combo.currentText()
        updated.custom_preset = PresetConfig(
            name="Custom",
            focus_minutes=self.focus_spin.value(),
            short_break_minutes=self.short_break_spin.value(),
            long_break_minutes=self.long_break_spin.value(),
            cycles_before_long_break=self.cycles_spin.value(),
        ).clamped()
        updated.show_floating_pill = self.pill_checkbox.isChecked()
        updated.strict_window_focus = self.strict_focus_checkbox.isChecked()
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
