"""Non-distracting frameless floating capsule pill widget."""

from __future__ import annotations

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPropertyAnimation,
    QRect,
    QRectF,
    Qt,
    Property,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QGuiApplication, QMouseEvent, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QPushButton, QWidget

from timer_engine import TimerState
from window_manager import apply_macos_fullscreen_overlay_behavior
from ui_theme import (
    ACCENT_AMBER,
    ACCENT_BREAK,
    ACCENT_FOCUS,
    SURFACE_OBSIDIAN,
    TEXT_MUTED,
    TEXT_PRIMARY,
    make_font,
)

RESTING_OPACITY = 0.30
HOVER_OPACITY = 0.88
PILL_CORNER_RADIUS = 18


class _PillIconButton(QPushButton):
    """Minimal vector icon button revealed on pill hover."""

    def __init__(self, kind: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.kind = kind  # "pause", "resume", "stop"
        self.setFixedSize(22, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._hovered = False

    def set_kind(self, kind: str) -> None:
        if self.kind != kind:
            self.kind = kind
            self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        if self._hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 28))
            painter.drawEllipse(self.rect().adjusted(1, 1, -1, -1))

        fg = QColor(TEXT_PRIMARY)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fg)

        cx = self.width() / 2.0
        cy = self.height() / 2.0

        if self.kind == "pause":
            painter.drawRoundedRect(QRectF(cx - 4.0, cy - 4.5, 2.8, 9.0), 1.0, 1.0)
            painter.drawRoundedRect(QRectF(cx + 1.2, cy - 4.5, 2.8, 9.0), 1.0, 1.0)
        elif self.kind == "resume":
            path = QPainterPath()
            path.moveTo(cx - 3.5, cy - 5.0)
            path.lineTo(cx + 5.0, cy)
            path.lineTo(cx - 3.5, cy + 5.0)
            path.closeSubpath()
            painter.drawPath(path)
        elif self.kind == "stop":
            painter.drawRoundedRect(QRectF(cx - 4.2, cy - 4.2, 8.4, 8.4), 1.8, 1.8)


class FloatingPill(QWidget):
    """Always-on-top compact floating capsule displaying timer status."""

    pause_resume_clicked = Signal()
    stop_clicked = Signal()
    clicked = Signal()
    context_menu_requested = Signal()
    position_changed = Signal(int, int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)

        self._state: TimerState = TimerState.IDLE
        self._remaining_seconds: int = 25 * 60
        self._total_seconds: int = 25 * 60
        self._out_seconds: int = 0
        self._cycle: int = 1
        self._total_cycles: int = 4
        self._default_focus_minutes: int = 25
        self._final_two_minutes: bool = False
        self._progress: float = 0.0

        self._hovered: bool = False
        self._pill_opacity: float = RESTING_OPACITY
        self._drag_active: bool = False
        self._drag_offset: QPoint = QPoint()
        self._drag_moved: bool = False

        self._opacity_anim = QPropertyAnimation(self, b"pill_opacity", self)
        self._opacity_anim.setDuration(180)
        self._opacity_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self.pause_resume_btn = _PillIconButton("pause", self)
        self.stop_btn = _PillIconButton("stop", self)
        self.pause_resume_btn.clicked.connect(self.pause_resume_clicked.emit)
        self.stop_btn.clicked.connect(self.stop_clicked.emit)
        self.pause_resume_btn.hide()
        self.stop_btn.hide()

        self.setFixedSize(128, 36)
        self._layout_buttons()

    def _get_pill_opacity(self) -> float:
        return self._pill_opacity

    def _set_pill_opacity(self, value: float) -> None:
        self._pill_opacity = max(0.0, min(1.0, float(value)))
        self.update()

    pill_opacity = Property(float, _get_pill_opacity, _set_pill_opacity)

    @property
    def is_hovered(self) -> bool:
        return self._hovered

    @property
    def accent_color_hex(self) -> str:
        if self._state == TimerState.PAUSED_OUT_OF_FULLSCREEN:
            return ACCENT_AMBER
        if self._state == TimerState.PAUSED_MANUAL:
            return ACCENT_AMBER
        if self._state == TimerState.FOCUS and self._final_two_minutes:
            return ACCENT_AMBER
        if self._state in (TimerState.SHORT_BREAK, TimerState.LONG_BREAK, TimerState.BREAK_READY):
            return ACCENT_BREAK
        if self._state == TimerState.FOCUS:
            return ACCENT_FOCUS
        return TEXT_MUTED

    def update_state(
        self,
        state: TimerState,
        remaining_seconds: int,
        progress: float,
        cycle: int,
        total_cycles: int,
        out_seconds: int = 0,
        final_two_minutes: bool = False,
        default_focus_minutes: int = 25,
    ) -> None:
        """Update displayed timer metrics and refresh visual state."""
        self._state = state
        self._remaining_seconds = max(0, int(remaining_seconds))
        self._progress = max(0.0, min(1.0, float(progress)))
        self._cycle = max(1, int(cycle))
        self._total_cycles = max(1, int(total_cycles))
        self._out_seconds = max(0, int(out_seconds))
        self._final_two_minutes = bool(final_two_minutes)
        self._default_focus_minutes = max(1, int(default_focus_minutes))

        if self._state in (TimerState.PAUSED_MANUAL, TimerState.PAUSED_OUT_OF_FULLSCREEN, TimerState.IDLE):
            self.pause_resume_btn.set_kind("resume")
        else:
            self.pause_resume_btn.set_kind("pause")

        self._resize_for_state()
        self._sync_button_visibility()
        self.update()

    def _format_resting_minutes(self, seconds: int) -> str:
        if 0 < seconds < 60:
            return "<1m"
        return f"{seconds // 60}m"

    def display_text(self) -> str:
        """Return the text string rendered inside the pill for the current hover/state."""
        if self._state == TimerState.IDLE:
            if self._hovered:
                return f"Ready \u2022 {self._default_focus_minutes:02d}:00"
            return f"Ready \u2022 {self._default_focus_minutes}m"

        if self._state == TimerState.PAUSED_OUT_OF_FULLSCREEN:
            if self._hovered:
                mm, ss = divmod(self._out_seconds, 60)
                return f"Paused \u2022 Out {mm:02d}:{ss:02d}"
            out_m = self._out_seconds // 60
            return f"Paused \u2022 Out {out_m}m"

        if self._state == TimerState.PAUSED_MANUAL:
            if self._hovered:
                mm, ss = divmod(self._remaining_seconds, 60)
                return f"Paused \u2022 {mm:02d}:{ss:02d}"
            return f"Paused \u2022 {self._format_resting_minutes(self._remaining_seconds)}"

        if self._state in (TimerState.SHORT_BREAK, TimerState.LONG_BREAK):
            if self._hovered:
                mm, ss = divmod(self._remaining_seconds, 60)
                return f"Break \u2022 {mm:02d}:{ss:02d}"
            return f"Break \u2022 {self._format_resting_minutes(self._remaining_seconds)}"

        if self._state == TimerState.BREAK_READY:
            return "Break Ready"

        # FOCUS
        if self._hovered:
            mm, ss = divmod(self._remaining_seconds, 60)
            return f"{mm:02d}:{ss:02d} \u2022 {self._cycle}/{self._total_cycles}"
        mins_label = self._format_resting_minutes(self._remaining_seconds)
        return f"{mins_label} \u2022 {self._cycle}/{self._total_cycles}"

    def _resize_for_state(self) -> None:
        text = self.display_text()
        base_width = max(116, len(text) * 8 + 34)
        if self._hovered:
            target_width = base_width + 52
        else:
            target_width = base_width
        if self.width() != target_width:
            self.setFixedSize(target_width, 36)
            self._layout_buttons()
            self.clamp_to_screen()

    def _layout_buttons(self) -> None:
        y = (self.height() - 22) // 2 - 1
        if self._state == TimerState.IDLE:
            self.pause_resume_btn.move(self.width() - 30, y)
            self.stop_btn.move(self.width() - 30, y)
        else:
            self.stop_btn.move(self.width() - 30, y)
            self.pause_resume_btn.move(self.width() - 54, y)

    def _sync_button_visibility(self) -> None:
        show_both = self._hovered and self._state in (
            TimerState.FOCUS,
            TimerState.PAUSED_MANUAL,
            TimerState.PAUSED_OUT_OF_FULLSCREEN,
        )
        show_idle_play = self._hovered and self._state == TimerState.IDLE
        self.pause_resume_btn.setVisible(show_both or show_idle_play)
        self.stop_btn.setVisible(show_both)

    def set_hovered(self, hovered: bool, animate: bool = True) -> None:
        """Transition between resting (~30% opacity) and hover (~88% opacity) states."""
        if self._hovered == hovered:
            return
        self._hovered = hovered
        target_opacity = HOVER_OPACITY if hovered else RESTING_OPACITY
        self._opacity_anim.stop()
        if animate:
            self._opacity_anim.setStartValue(self._pill_opacity)
            self._opacity_anim.setEndValue(target_opacity)
            self._opacity_anim.start()
        else:
            self._set_pill_opacity(target_opacity)

        self._resize_for_state()
        self._sync_button_visibility()
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        self.set_hovered(True, animate=True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self.set_hovered(False, animate=True)
        super().leaveEvent(event)

    def clamp_to_screen(self) -> None:
        """Keep the pill fully inside the primary screen's available geometry."""
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        geom: QRect = screen.availableGeometry()
        max_x = max(geom.left(), geom.right() - self.width() + 1)
        max_y = max(geom.top(), geom.bottom() - self.height() + 1)
        clamped_x = max(geom.left(), min(max_x, self.x()))
        clamped_y = max(geom.top(), min(max_y, self.y()))
        if clamped_x != self.x() or clamped_y != self.y():
            self.move(clamped_x, clamped_y)

    def set_persisted_position(self, x: int | None, y: int | None) -> None:
        """Restore saved coordinates or place at a calm default top-center position."""
        screen = QGuiApplication.primaryScreen()
        if x is not None and y is not None:
            self.move(x, y)
            self.clamp_to_screen()
            return
        if screen is not None:
            geom = screen.availableGeometry()
            default_x = geom.left() + (geom.width() - self.width()) // 2
            default_y = geom.top() + 16
            self.move(default_x, default_y)
            self.clamp_to_screen()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        apply_macos_fullscreen_overlay_behavior(self)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_active = True
            self._drag_moved = False
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        if event.button() == Qt.MouseButton.RightButton:
            self.context_menu_requested.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_active and (event.buttons() & Qt.MouseButton.LeftButton):
            new_pos = event.globalPosition().toPoint() - self._drag_offset
            self.move(new_pos)
            self.clamp_to_screen()
            self._drag_moved = True
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_active and event.button() == Qt.MouseButton.LeftButton:
            self._drag_active = False
            if self._drag_moved:
                self.clamp_to_screen()
                self.position_changed.emit(self.x(), self.y())
            else:
                self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(self._pill_opacity)

        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        pill_path = QPainterPath()
        pill_path.addRoundedRect(rect, PILL_CORNER_RADIUS, PILL_CORNER_RADIUS)

        # Surface fill & subtle border
        painter.fillPath(pill_path, QColor(SURFACE_OBSIDIAN))
        painter.setPen(QPen(QColor(255, 255, 255, 22), 1.0))
        painter.drawPath(pill_path)

        accent = QColor(self.accent_color_hex)

        # Status dot
        dot_x = 14.0
        dot_y = self.height() / 2.0 - 1.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent)
        painter.drawEllipse(QRectF(dot_x - 3.5, dot_y - 3.5, 7.0, 7.0))

        # Text
        if self._state == TimerState.FOCUS and self._final_two_minutes:
            text_color = QColor(ACCENT_AMBER)
        elif self._state == TimerState.PAUSED_OUT_OF_FULLSCREEN:
            text_color = QColor(ACCENT_AMBER)
        else:
            text_color = QColor(TEXT_PRIMARY)

        painter.setPen(text_color)
        painter.setFont(make_font(12, QFont.Weight.DemiBold, tabular=True))

        right_pad = 60.0 if (self._hovered and self.pause_resume_btn.isVisible()) else 14.0
        text_rect = QRectF(24.0, 0.0, max(20.0, self.width() - 24.0 - right_pad), self.height() - 3.0)
        painter.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self.display_text(),
        )

        # Subtle 2px rounded progress track along the bottom
        painter.save()
        painter.setClipPath(pill_path)
        track_margin = 14.0
        track_w = max(10.0, self.width() - 2.0 * track_margin)
        track_y = self.height() - 4.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 26))
        painter.drawRoundedRect(QRectF(track_margin, track_y, track_w, 2.0), 1.0, 1.0)
        if self._progress > 0.0:
            painter.setBrush(accent)
            painter.drawRoundedRect(
                QRectF(track_margin, track_y, track_w * self._progress, 2.0),
                1.0,
                1.0,
            )
        painter.restore()
