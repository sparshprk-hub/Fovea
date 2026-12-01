"""Full-screen calm break overlay with rotating prompts and 3-second hold-to-skip."""

from __future__ import annotations

from PySide6.QtCore import (
    QEasingCurve,
    QElapsedTimer,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QTimer,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from timer_engine import TimerState
from window_manager import apply_macos_fullscreen_overlay_behavior
from ui_theme import (
    ACCENT_AMBER,
    ACCENT_BREAK,
    ACCENT_DANGER,
    ACCENT_FOCUS,
    BREAK_BACKDROP_QCOLOR,
    SURFACE_CARD,
    TEXT_MUTED,
    TEXT_PRIMARY,
    make_font,
    make_mono_digits_font,
    shared_qss,
)

HOLD_SKIP_DURATION_MS = 3000
HOLD_FRAME_INTERVAL_MS = 16  # ~60fps

WELLNESS_PROMPTS: tuple[str, ...] = (
    "Look 20 feet away for 20 seconds",
    "Drink some water",
    "Roll your shoulders back",
    "Stand up and stretch",
)


class HoldToSkipButton(QWidget):
    """Tactile pill button with a 60fps left-to-right danger fill over 3 seconds."""

    skip_confirmed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(176, 42)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._holding: bool = False
        self._progress: float = 0.0
        self._elapsed_timer = QElapsedTimer()
        self._completed: bool = False

        self._hold_timer = QTimer(self)
        self._hold_timer.setInterval(HOLD_FRAME_INTERVAL_MS)
        self._hold_timer.timeout.connect(self._on_hold_frame)

        self._reset_timer = QTimer(self)
        self._reset_timer.setInterval(HOLD_FRAME_INTERVAL_MS)
        self._reset_timer.timeout.connect(self._on_reset_frame)

    @property
    def progress(self) -> float:
        return self._progress

    @property
    def is_holding(self) -> bool:
        return self._holding

    def begin_hold(self) -> None:
        """Start holding the skip button."""
        self._reset_timer.stop()
        self._holding = True
        self._completed = False
        self._elapsed_timer.start()
        self._hold_timer.start()
        self.update()

    def advance_hold_ms(self, elapsed_ms: int) -> None:
        """Advance hold progress deterministically (used by timer ticks and tests)."""
        if not self._holding or self._completed:
            return
        self._progress = min(1.0, max(0.0, elapsed_ms / HOLD_SKIP_DURATION_MS))
        self.update()
        if elapsed_ms >= HOLD_SKIP_DURATION_MS:
            self._completed = True
            self._holding = False
            self._hold_timer.stop()
            self._progress = 0.0
            self.update()
            self.skip_confirmed.emit()

    def cancel_hold(self, immediate: bool = False) -> None:
        """Release before 3 seconds: cancel skip and smoothly reset fill."""
        if not self._holding and self._progress <= 0.0:
            return
        self._holding = False
        self._hold_timer.stop()
        if immediate or self._progress <= 0.0:
            self._progress = 0.0
            self._reset_timer.stop()
            self.update()
        else:
            self._reset_timer.start()

    def _on_hold_frame(self) -> None:
        if self._holding:
            self.advance_hold_ms(int(self._elapsed_timer.elapsed()))

    def _on_reset_frame(self) -> None:
        self._progress = max(0.0, self._progress - 0.08)
        self.update()
        if self._progress <= 0.0:
            self._reset_timer.stop()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.begin_hold()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            if not self._completed:
                self.cancel_hold(immediate=False)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        path = QPainterPath()
        path.addRoundedRect(rect, 21.0, 21.0)

        painter.fillPath(path, QColor(SURFACE_CARD))

        if self._progress > 0.0:
            painter.save()
            painter.setClipPath(path)
            fill_w = self.width() * self._progress
            painter.fillRect(QRectF(0.0, 0.0, fill_w, self.height()), QColor(217, 155, 38, 195))
            painter.restore()

        border_color = QColor(ACCENT_AMBER) if self._holding else QColor(255, 255, 255, 26)
        painter.setPen(QPen(border_color, 1.0))
        painter.drawPath(path)

        painter.setPen(QColor(TEXT_PRIMARY))
        painter.setFont(make_font(13, QFont.Weight.DemiBold))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "Hold 3s to Skip")


class _BreakProgressTrack(QWidget):
    """Subtle centered linear progress bar for the break overlay."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(320, 6)
        self._progress: float = 0.0

    def set_progress(self, value: float) -> None:
        self._progress = max(0.0, min(1.0, float(value)))
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        track = QRectF(0.0, 1.0, self.width(), 4.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 26))
        painter.drawRoundedRect(track, 2.0, 2.0)

        if self._progress > 0.0:
            fill = QRectF(0.0, 1.0, self.width() * self._progress, 4.0)
            painter.setBrush(QColor(ACCENT_BREAK))
            painter.drawRoundedRect(fill, 2.0, 2.0)


class BreakOverlay(QWidget):
    """Always-on-top full-screen calm break experience."""

    extend_requested = Signal()
    skip_requested = Signal()
    resume_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet(shared_qss())

        self._prompt_index: int = 0
        self._fade_anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade_anim.setDuration(240)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._prompt_timer = QTimer(self)
        self._prompt_timer.setInterval(20000)
        self._prompt_timer.timeout.connect(self.rotate_prompt)

        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(48, 48, 48, 48)
        root.addStretch(1)

        center = QVBoxLayout()
        center.setSpacing(24)
        center.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        self.brand_label = QLabel("FOVEA", self)
        self.brand_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.brand_label.setFont(make_font(11, QFont.Weight.DemiBold))
        self.brand_label.setStyleSheet(f"color: {TEXT_MUTED}; letter-spacing: 3.0px;")
        center.addWidget(self.brand_label, alignment=Qt.AlignmentFlag.AlignHCenter)

        self.badge_label = QLabel("SHORT BREAK", self)
        self.badge_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge_label.setFont(make_font(12, QFont.Weight.DemiBold))
        self.badge_label.setStyleSheet(
            f"color: {ACCENT_BREAK}; background-color: rgba(79, 209, 197, 0.12);"
            "border: 1px solid rgba(79, 209, 197, 0.28); border-radius: 12px;"
            "padding: 6px 16px; letter-spacing: 1.5px;"
        )
        center.addWidget(self.badge_label, alignment=Qt.AlignmentFlag.AlignHCenter)

        self.countdown_label = QLabel("05:00", self)
        self.countdown_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.countdown_label.setFont(make_mono_digits_font(56, QFont.Weight.Light))
        self.countdown_label.setStyleSheet(f"color: {TEXT_PRIMARY};")
        center.addWidget(self.countdown_label, alignment=Qt.AlignmentFlag.AlignHCenter)

        self.progress_track = _BreakProgressTrack(self)
        center.addWidget(self.progress_track, alignment=Qt.AlignmentFlag.AlignHCenter)

        self.prompt_label = QLabel(WELLNESS_PROMPTS[0], self)
        self.prompt_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.prompt_label.setFont(make_font(17, QFont.Weight.Normal))
        self.prompt_label.setStyleSheet(f"color: {TEXT_MUTED}; margin-top: 8px;")
        center.addWidget(self.prompt_label, alignment=Qt.AlignmentFlag.AlignHCenter)

        # Controls stack: page 0 = active break (+5 min & Hold 3s to Skip), page 1 = Ready to Resume
        self.controls_stack = QStackedWidget(self)
        self.controls_stack.setFixedHeight(58)

        active_page = QWidget(self)
        active_layout = QHBoxLayout(active_page)
        active_layout.setContentsMargins(0, 8, 0, 0)
        active_layout.setSpacing(16)
        active_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.extend_btn = QPushButton("+5 min Break", active_page)
        self.extend_btn.setFixedHeight(42)
        self.extend_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.extend_btn.setFont(make_font(13, QFont.Weight.DemiBold))
        self.extend_btn.setStyleSheet(
            f"QPushButton {{ background-color: {SURFACE_CARD}; color: {TEXT_PRIMARY};"
            "border: 1px solid rgba(255, 255, 255, 0.10); border-radius: 21px;"
            "padding: 0 22px; }"
            "QPushButton:hover { background-color: #252933; }"
        )
        self.extend_btn.clicked.connect(self.extend_requested.emit)

        self.skip_btn = HoldToSkipButton(active_page)
        self.skip_btn.skip_confirmed.connect(self.skip_requested.emit)

        active_layout.addWidget(self.extend_btn)
        active_layout.addWidget(self.skip_btn)
        self.controls_stack.addWidget(active_page)

        ready_page = QWidget(self)
        ready_layout = QHBoxLayout(ready_page)
        ready_layout.setContentsMargins(0, 8, 0, 0)
        ready_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.ready_btn = QPushButton("Ready to Resume", ready_page)
        self.ready_btn.setFixedHeight(44)
        self.ready_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ready_btn.setFont(make_font(14, QFont.Weight.DemiBold))
        self.ready_btn.setStyleSheet(
            f"QPushButton {{ background-color: {ACCENT_FOCUS}; color: #FFFFFF;"
            "border: none; border-radius: 22px; padding: 0 32px; }"
            "QPushButton:hover { background-color: #7D98FF; }"
        )
        self.ready_btn.clicked.connect(self.resume_requested.emit)
        ready_layout.addWidget(self.ready_btn)
        self.controls_stack.addWidget(ready_page)

        center.addWidget(self.controls_stack, alignment=Qt.AlignmentFlag.AlignHCenter)

        root.addLayout(center)
        root.addStretch(1)

    def rotate_prompt(self) -> str:
        """Advance to the next calm wellness prompt."""
        self._prompt_index = (self._prompt_index + 1) % len(WELLNESS_PROMPTS)
        text = WELLNESS_PROMPTS[self._prompt_index]
        self.prompt_label.setText(text)
        return text

    def show_break(self, state: TimerState, remaining_seconds: int, progress: float) -> None:
        """Show the full-screen overlay with a gentle fade-in."""
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            self.setGeometry(screen.geometry())
        self.rotate_prompt()
        self.update_state(state, remaining_seconds, progress)
        if not self.isVisible():
            self.setWindowOpacity(0.0)
            self.show()
            apply_macos_fullscreen_overlay_behavior(self)
            self.raise_()
            self._fade_anim.stop()
            self._fade_anim.setStartValue(0.0)
            self._fade_anim.setEndValue(1.0)
            self._fade_anim.start()
        else:
            self.raise_()
        if not self._prompt_timer.isActive():
            self._prompt_timer.start()

    def hide_overlay(self) -> None:
        """Hide the break overlay and stop prompt rotation."""
        self._prompt_timer.stop()
        self.skip_btn.cancel_hold(immediate=True)
        self.hide()

    def snap_to_current_desktop(self) -> None:
        """Hide, re-show, and activate the curtain so Windows moves it to the active desktop."""
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            self.setGeometry(screen.geometry())
        self.hide()
        self.show()
        apply_macos_fullscreen_overlay_behavior(self)
        self.raise_()
        self.activateWindow()

    def update_state(self, state: TimerState, remaining_seconds: int, progress: float) -> None:
        """Sync badge, countdown text, progress track, and active vs ready controls."""
        if state == TimerState.LONG_BREAK:
            self.badge_label.setText("LONG BREAK")
        elif state == TimerState.SHORT_BREAK:
            self.badge_label.setText("SHORT BREAK")

        mm, ss = divmod(max(0, int(remaining_seconds)), 60)
        self.countdown_label.setText(f"{mm:02d}:{ss:02d}")
        self.progress_track.set_progress(1.0 if state == TimerState.BREAK_READY else progress)

        if state == TimerState.BREAK_READY:
            self.skip_btn.cancel_hold(immediate=True)
            self.controls_stack.setCurrentIndex(1)
            self.prompt_label.setText("Break complete \u2014 resume when you are ready")
        else:
            self.controls_stack.setCurrentIndex(0)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        center = QPointF(self.width() / 2.0, self.height() / 2.0)
        radius = max(1.0, max(self.width(), self.height()) * 0.65)
        grad = QRadialGradient(center, radius)
        grad.setColorAt(0.0, QColor(22, 26, 36, 228))
        grad.setColorAt(0.65, QColor(12, 14, 20, 240))
        grad.setColorAt(1.0, QColor(7, 8, 12, 248))
        painter.fillRect(self.rect(), grad)
