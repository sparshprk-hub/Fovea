"""Non-distracting frameless floating capsule pill widget with theme and opacity polish."""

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

from config import MAX_PILL_OPACITY, MIN_PILL_OPACITY, PILL_THEMES, default_start_hotkey
from timer_engine import TimerState
from ui_theme import (
    ACCENT_AMBER,
    ACCENT_BREAK,
    ACCENT_FOCUS,
    SURFACE_OBSIDIAN,
    TEXT_MUTED,
    TEXT_PRIMARY,
    make_font,
)
from window_manager import apply_macos_fullscreen_overlay_behavior

RESTING_OPACITY = 0.30
HOVER_OPACITY = 0.90
PILL_CORNER_RADIUS = 18
SHADOW_PAD = 6
CAPSULE_HEIGHT = 36
HOVER_ANIM_MS = 150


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
            painter.setBrush(QColor(255, 255, 255, 32))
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
        self._out_seconds: int = 0
        self._cycle: int = 1
        self._total_cycles: int = 4
        self._default_focus_minutes: int = 25
        self._final_two_minutes: bool = False
        self._progress: float = 0.0

        self._theme: str = "Obsidian"
        self._resting_opacity: float = RESTING_OPACITY
        self._hotkey_label: str = default_start_hotkey()

        self._hovered: bool = False
        self._pill_opacity: float = self._resting_opacity
        self._pill_width: int = 128 + 2 * SHADOW_PAD
        self._drag_active: bool = False
        self._drag_moved: bool = False
        self._drag_offset: QPoint = QPoint()

        self._opacity_anim = QPropertyAnimation(self, b"pill_opacity", self)
        self._opacity_anim.setDuration(HOVER_ANIM_MS)
        self._opacity_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._width_anim = QPropertyAnimation(self, b"pill_width", self)
        self._width_anim.setDuration(HOVER_ANIM_MS)
        self._width_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self.pause_resume_btn = _PillIconButton("pause", self)
        self.stop_btn = _PillIconButton("stop", self)
        self.pause_resume_btn.clicked.connect(self.pause_resume_clicked.emit)
        self.stop_btn.clicked.connect(self.stop_clicked.emit)
        self.pause_resume_btn.hide()
        self.stop_btn.hide()

        self.setFixedSize(self._pill_width, CAPSULE_HEIGHT + 2 * SHADOW_PAD)
        self._layout_buttons()
        self._refresh_tooltip()

    def _get_pill_opacity(self) -> float:
        return self._pill_opacity

    def _set_pill_opacity(self, value: float) -> None:
        self._pill_opacity = max(0.0, min(1.0, float(value)))
        self.update()

    pill_opacity = Property(float, _get_pill_opacity, _set_pill_opacity)

    def _get_pill_width(self) -> int:
        return self._pill_width

    def _set_pill_width(self, value: int) -> None:
        w = max(116 + 2 * SHADOW_PAD, int(value))
        self._pill_width = w
        self.setFixedSize(w, CAPSULE_HEIGHT + 2 * SHADOW_PAD)
        self._layout_buttons()
        self.clamp_to_screen()
        self.update()

    pill_width = Property(int, _get_pill_width, _set_pill_width)

    @property
    def is_hovered(self) -> bool:
        return self._hovered

    @property
    def pill_theme(self) -> str:
        return self._theme

    @property
    def resting_opacity_value(self) -> float:
        return self._resting_opacity

    @property
    def accent_color_hex(self) -> str:
        if self._state in (TimerState.PAUSED_OUT_OF_FULLSCREEN, TimerState.PAUSED_MANUAL):
            return ACCENT_AMBER
        if self._state == TimerState.FOCUS and self._final_two_minutes:
            return ACCENT_AMBER
        if self._state in (TimerState.SHORT_BREAK, TimerState.LONG_BREAK, TimerState.BREAK_READY):
            return ACCENT_BREAK
        if self._theme == "Amber":
            return ACCENT_AMBER
        if self._state == TimerState.FOCUS:
            return ACCENT_FOCUS
        return TEXT_MUTED

    def set_appearance(self, theme: str, resting_opacity_pct: int) -> None:
        """Apply selectable pill theme and resting opacity percentage (15..60)."""
        self._theme = theme if theme in PILL_THEMES else "Obsidian"
        clamped_pct = max(MIN_PILL_OPACITY, min(MAX_PILL_OPACITY, int(resting_opacity_pct)))
        self._resting_opacity = clamped_pct / 100.0
        if not self._hovered:
            self._opacity_anim.stop()
            self._set_pill_opacity(self._resting_opacity)
        self.update()

    def set_hotkey_label(self, hotkey: str) -> None:
        """Update the shortcut hint shown on idle tooltip and hover state."""
        self._hotkey_label = hotkey.strip() or default_start_hotkey()
        self._refresh_tooltip()
        self._resize_for_state(animate=False)
        self.update()

    def _refresh_tooltip(self) -> None:
        if self._state == TimerState.IDLE:
            self.setToolTip(
                f"Ready \u2022 {self._default_focus_minutes}m \u2014 Press {self._hotkey_label}"
            )
        elif self._state == TimerState.FOCUS:
            self.setToolTip(f"Fovea \u2014 Cycle {self._cycle}/{self._total_cycles}")
        elif self._state == TimerState.PAUSED_OUT_OF_FULLSCREEN:
            self.setToolTip("Fovea \u2014 Paused (Exited Fullscreen)")
        else:
            self.setToolTip("Fovea")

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

        if self._state in (
            TimerState.PAUSED_MANUAL,
            TimerState.PAUSED_OUT_OF_FULLSCREEN,
            TimerState.IDLE,
        ):
            self.pause_resume_btn.set_kind("resume")
        else:
            self.pause_resume_btn.set_kind("pause")

        self._refresh_tooltip()
        self._resize_for_state(animate=False)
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
                return f"Ready \u2022 {self._default_focus_minutes}m \u2014 Press {self._hotkey_label}"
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

    def _desired_width(self) -> int:
        text = self.display_text()
        base_capsule_w = max(116, len(text) * 7 + 40)
        if self._hovered:
            btn_pad = 30 if self._state == TimerState.IDLE else 54
            capsule_w = base_capsule_w + btn_pad
        else:
            capsule_w = base_capsule_w
        return capsule_w + 2 * SHADOW_PAD

    def _resize_for_state(self, animate: bool = False) -> None:
        target_w = self._desired_width()
        if target_w == self._pill_width:
            return
        self._width_anim.stop()
        if animate:
            self._width_anim.setStartValue(self._pill_width)
            self._width_anim.setEndValue(target_w)
            self._width_anim.start()
        else:
            self._set_pill_width(target_w)

    def _layout_buttons(self) -> None:
        y = SHADOW_PAD + (CAPSULE_HEIGHT - 22) // 2 - 1
        right_edge = self.width() - SHADOW_PAD
        if self._state == TimerState.IDLE:
            self.pause_resume_btn.move(right_edge - 30, y)
            self.stop_btn.move(right_edge - 30, y)
        else:
            self.stop_btn.move(right_edge - 30, y)
            self.pause_resume_btn.move(right_edge - 54, y)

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
        """Transition between resting opacity and hover opacity/width over 150ms."""
        if self._hovered == hovered:
            return
        self._hovered = hovered
        target_opacity = HOVER_OPACITY if hovered else self._resting_opacity
        self._opacity_anim.stop()
        if animate:
            self._opacity_anim.setStartValue(self._pill_opacity)
            self._opacity_anim.setEndValue(target_opacity)
            self._opacity_anim.start()
        else:
            self._set_pill_opacity(target_opacity)

        self._resize_for_state(animate=animate)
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
            default_y = geom.top() + 10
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

    def _theme_palette(self) -> tuple[QColor, QColor, QColor]:
        """Return (surface_fill, inner_border, text_color) for the active pill theme."""
        if self._theme == "Frosted Glass":
            return (
                QColor(36, 42, 58, 208),
                QColor(255, 255, 255, 56),
                QColor("#F5F7FA"),
            )
        if self._theme == "Amber":
            return (
                QColor(30, 23, 16, 242),
                QColor(245, 166, 35, 68),
                QColor("#FFE6BD"),
            )
        if self._theme == "Minimal Text-Only":
            fill = QColor(18, 20, 26, 175) if self._hovered else QColor(18, 20, 26, 48)
            border = QColor(255, 255, 255, 36) if self._hovered else QColor(255, 255, 255, 22)
            return fill, border, QColor(TEXT_PRIMARY)

        # Default: Obsidian
        return (
            QColor(SURFACE_OBSIDIAN),
            QColor(255, 255, 255, 36),  # ~rgba(255, 255, 255, 0.14)
            QColor(TEXT_PRIMARY),
        )

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(self._pill_opacity)

        capsule_rect = QRectF(
            SHADOW_PAD + 0.5,
            SHADOW_PAD + 0.5,
            self.width() - 2.0 * SHADOW_PAD - 1.0,
            CAPSULE_HEIGHT - 1.0,
        )

        # Soft drop shadow passes so the pill stays crisp over light-mode windows
        if self._theme != "Minimal Text-Only" or self._hovered:
            for spread, alpha in ((4.0, 20), (2.5, 34), (1.2, 48)):
                srect = capsule_rect.adjusted(-spread, -spread + 1.0, spread, spread + 1.5)
                spath = QPainterPath()
                spath.addRoundedRect(srect, PILL_CORNER_RADIUS + spread, PILL_CORNER_RADIUS + spread)
                painter.fillPath(spath, QColor(0, 0, 0, alpha))

        pill_path = QPainterPath()
        pill_path.addRoundedRect(capsule_rect, PILL_CORNER_RADIUS, PILL_CORNER_RADIUS)

        surface_color, border_color, theme_text_color = self._theme_palette()
        painter.fillPath(pill_path, surface_color)
        painter.setPen(QPen(border_color, 1.0))
        painter.drawPath(pill_path)

        accent = QColor(self.accent_color_hex)

        # Status dot
        dot_x = SHADOW_PAD + 14.0
        dot_y = SHADOW_PAD + CAPSULE_HEIGHT / 2.0 - 1.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent)
        painter.drawEllipse(QRectF(dot_x - 3.5, dot_y - 3.5, 7.0, 7.0))

        # Text
        if (
            self._state == TimerState.FOCUS and self._final_two_minutes
        ) or self._state == TimerState.PAUSED_OUT_OF_FULLSCREEN:
            text_color = QColor(ACCENT_AMBER)
        else:
            text_color = theme_text_color

        painter.setPen(text_color)
        painter.setFont(make_font(12, QFont.Weight.DemiBold, tabular=True))

        if self._hovered and self.pause_resume_btn.isVisible():
            right_pad = 34.0 if self._state == TimerState.IDLE else 58.0
        else:
            right_pad = 14.0

        text_x = SHADOW_PAD + 24.0
        text_w = max(20.0, capsule_rect.width() - 24.0 - right_pad)
        text_rect = QRectF(text_x, SHADOW_PAD, text_w, CAPSULE_HEIGHT - 3.0)
        painter.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self.display_text(),
        )

        # 2px hairline progress bar along the bottom edge
        painter.save()
        painter.setClipPath(pill_path)
        track_margin = 14.0
        track_w = max(10.0, capsule_rect.width() - 2.0 * track_margin)
        track_y = capsule_rect.bottom() - 3.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 28))
        painter.drawRoundedRect(QRectF(capsule_rect.left() + track_margin, track_y, track_w, 2.0), 1.0, 1.0)
        if self._progress > 0.0:
            painter.setBrush(accent)
            painter.drawRoundedRect(
                QRectF(capsule_rect.left() + track_margin, track_y, track_w * self._progress, 2.0),
                1.0,
                1.0,
            )
        painter.restore()
