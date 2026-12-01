"""Offscreen PySide6 widget tests for FloatingPill, BreakOverlay, SettingsDialog, and Tray icon."""

from __future__ import annotations

import struct
import sys
import uuid

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QIcon, QImage, QMouseEvent
from PySide6.QtWidgets import QApplication, QDialog, QSystemTrayIcon

from config import AppConfig
from main import (
    FocusTimerController,
    _paint_tray_pixmap,
    build_tray_icon,
    notify_existing_instance,
)
from shortcut_manager import ICO_SIZES, export_ico_from_renderer
from timer_engine import TimerState
from ui_break import WELLNESS_PROMPTS, BreakOverlay
from ui_pill import HOVER_OPACITY, RESTING_OPACITY, FloatingPill
from ui_settings import CustomTimerDialog, SettingsDialog, parse_custom_minutes
from ui_theme import ACCENT_AMBER, ACCENT_FOCUS
from window_manager import MockWin32Adapter, Rect, WindowInfo, WindowManager, apply_macos_fullscreen_overlay_behavior


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_floating_pill_resting_amber_paused_and_hover_states(qapp: QApplication) -> None:
    pill = FloatingPill()

    # Resting focus state: 24m • 2/4
    pill.update_state(
        state=TimerState.FOCUS,
        remaining_seconds=24 * 60 + 15,
        progress=0.05,
        cycle=2,
        total_cycles=4,
        final_two_minutes=False,
    )
    assert pill.display_text() == "24m \u2022 2/4"
    assert pill.accent_color_hex == ACCENT_FOCUS
    assert pill.pill_opacity == pytest.approx(RESTING_OPACITY)
    assert pill.pause_resume_btn.isVisible() is False
    assert pill.stop_btn.isVisible() is False

    # Final 2 minutes turns amber
    pill.update_state(
        state=TimerState.FOCUS,
        remaining_seconds=95,
        progress=0.92,
        cycle=2,
        total_cycles=4,
        final_two_minutes=True,
    )
    assert pill.accent_color_hex == ACCENT_AMBER

    # Hover reveals exact MM:SS and Pause/Stop buttons
    pill.set_hovered(True, animate=False)
    assert pill.pill_opacity == pytest.approx(HOVER_OPACITY)
    assert pill.display_text() == "01:35 \u2022 2/4"
    assert pill.pause_resume_btn.isVisibleTo(pill) is True
    assert pill.stop_btn.isVisibleTo(pill) is True

    # Leave returns to resting state
    pill.set_hovered(False, animate=False)
    assert pill.pill_opacity == pytest.approx(RESTING_OPACITY)
    assert pill.pause_resume_btn.isVisibleTo(pill) is False

    # Paused / Out-of-Fullscreen state shows "Paused • Out 1m"
    pill.update_state(
        state=TimerState.PAUSED_OUT_OF_FULLSCREEN,
        remaining_seconds=1200,
        progress=0.2,
        cycle=1,
        total_cycles=4,
        out_seconds=70,
    )
    assert pill.accent_color_hex == ACCENT_AMBER
    assert pill.display_text() == "Paused \u2022 Out 1m"
    pill.close()


def test_break_overlay_prompts_extend_hold_to_skip_and_ready_transition(qapp: QApplication) -> None:
    overlay = BreakOverlay()
    assert overlay.brand_label.text() == "FOVEA"
    overlay.update_state(TimerState.SHORT_BREAK, 300, 0.0)

    # Rotating prompts
    first_prompt = overlay.prompt_label.text()
    second_prompt = overlay.rotate_prompt()
    assert second_prompt != first_prompt
    assert second_prompt in WELLNESS_PROMPTS

    # +5 min Break button signal
    extended: list[bool] = []
    overlay.extend_requested.connect(lambda: extended.append(True))
    overlay.extend_btn.click()
    assert extended == [True]

    # Partial 3s hold + release cancels skip
    skips: list[bool] = []
    overlay.skip_requested.connect(lambda: skips.append(True))
    overlay.skip_btn.begin_hold()
    overlay.skip_btn.advance_hold_ms(1500)
    assert overlay.skip_btn.progress == pytest.approx(0.5)
    overlay.skip_btn.cancel_hold(immediate=True)
    assert overlay.skip_btn.progress == 0.0
    assert skips == []

    # Full 3000ms hold completes skip
    overlay.skip_btn.begin_hold()
    overlay.skip_btn.advance_hold_ms(3000)
    assert skips == [True]

    # Break completion transitions cleanly to Ready to Resume
    resumed: list[bool] = []
    overlay.resume_requested.connect(lambda: resumed.append(True))
    overlay.update_state(TimerState.BREAK_READY, 0, 1.0)
    assert overlay.controls_stack.currentIndex() == 1
    assert overlay.ready_btn.text() == "Ready to Resume"
    overlay.ready_btn.click()
    assert resumed == [True]
    overlay.close()


def test_settings_dialog_and_tray_icon_rendering(qapp: QApplication) -> None:
    cfg = AppConfig()
    dlg = SettingsDialog(cfg)
    assert dlg.windowTitle() == "Fovea Settings"
    dlg.preset_combo.setCurrentText("Deep Work")
    dlg.focus_spin.setValue(45)
    dlg.strict_focus_checkbox.setChecked(True)
    dlg.close_window_checkbox.setChecked(True)
    dlg.mute_checkbox.setChecked(True)

    updated = dlg.to_config()
    assert updated.active_preset == "Deep Work"
    assert updated.custom_preset.focus_minutes == 45
    assert updated.strict_window_focus is True
    assert updated.close_window_on_end is True
    assert updated.mute_sounds is True
    dlg.close()

    for state in TimerState:
        icon = build_tray_icon(state)
        assert not icon.isNull()
        pixmap_16 = icon.pixmap(16, 16)
        assert not pixmap_16.isNull()

        img = pixmap_16.toImage().convertToFormat(QImage.Format.Format_ARGB32)
        total_pixels = img.width() * img.height()
        bright_opaque = 0
        for y in range(img.height()):
            for x in range(img.width()):
                c = img.pixelColor(x, y)
                luminance = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
                if c.alpha() >= 180 and luminance > 150:
                    bright_opaque += 1
        assert bright_opaque / total_pixels >= 0.20, (
            f"16x16 icon for {state} lacks bright contrast ({bright_opaque}/{total_pixels})"
        )


def test_tray_icon_is_set_before_show_in_controller(qapp: QApplication, tmp_path) -> None:
    server_name = f"FoveaTest_{uuid.uuid4().hex}"
    controller = FocusTimerController(qapp, tmp_path, server_name=server_name)
    try:
        assert isinstance(controller.tray, QSystemTrayIcon)
        assert controller.tray.parent() is qapp
        assert not controller.tray.icon().isNull()
        assert controller.tray.isVisible() is True
        assert controller.tray.toolTip() == "Fovea \u2014 Idle"
        expected_autostart = "Start at Login" if sys.platform == "darwin" else "Start with Windows"
        assert controller.action_autostart.text() == expected_autostart
        assert controller.action_autostart.isCheckable() is True
        controller._on_event_loop_ready()

        # Single-instance socket responds True while controller is listening
        assert notify_existing_instance(server_name) is True
        qapp.processEvents()

        # Idle pill shows Play control on hover so app is usable even if tray is hidden
        controller.pill.set_hovered(True, animate=False)
        assert controller.pill.pause_resume_btn.isVisibleTo(controller.pill) is True
        assert controller.pill.stop_btn.isVisibleTo(controller.pill) is False
    finally:
        controller.tick_timer.stop()
        controller.poll_timer.stop()
        controller.hotkey_filter.unregister()
        if controller.local_server.isListening():
            controller.local_server.close()
        controller.tray.hide()
        controller.pill.close()
        controller.break_overlay.close()

    assert notify_existing_instance(server_name) is False


def test_multi_size_ico_export_and_load(qapp: QApplication, tmp_path) -> None:
    ico_path = tmp_path / "assets" / "fovea.ico"
    export_ico_from_renderer(
        ico_path,
        lambda size: _paint_tray_pixmap(size, TimerState.IDLE, final_two_minutes=False),
    )
    data = ico_path.read_bytes()
    reserved, ico_type, count = struct.unpack("<HHH", data[:6])
    assert (reserved, ico_type, count) == (0, 1, len(ICO_SIZES))

    loaded = QIcon(str(ico_path))
    assert not loaded.isNull()
    assert not loaded.pixmap(256, 256).isNull()


def test_macos_overlay_behavior_skips_offscreen_without_winid(qapp: QApplication, monkeypatch) -> None:
    class _GuardWidget:
        def winId(self):
            raise AssertionError("winId() must not be called when platformName != 'cocoa'")

    monkeypatch.setattr(sys, "platform", "darwin")
    assert apply_macos_fullscreen_overlay_behavior(_GuardWidget()) is False


def _cleanup_controller(controller: FocusTimerController) -> None:
    controller.tick_timer.stop()
    controller.poll_timer.stop()
    controller.hotkey_filter.unregister()
    if controller.local_server.isListening():
        controller.local_server.close()
    controller.tray.hide()
    controller.pill.close()
    controller.break_overlay.close()


def test_custom_timer_flow_validation_cancel_and_pill_update(
    qapp: QApplication, tmp_path, monkeypatch
) -> None:
    # Unit validation & clamping
    assert parse_custom_minutes("") is None
    assert parse_custom_minutes("   ") is None
    assert parse_custom_minutes("abc") is None
    assert parse_custom_minutes("0") == 1
    assert parse_custom_minutes("1") == 1
    assert parse_custom_minutes("45") == 45
    assert parse_custom_minutes("999") == 180

    # Dialog empty-input handling & cancel safety
    dlg = CustomTimerDialog(25)
    dlg.minutes_input.setText("")
    dlg._on_start_clicked()
    assert dlg.selected_minutes is None
    assert dlg.error_label.isHidden() is False
    dlg.minutes_input.setText("1")
    dlg._on_start_clicked()
    assert dlg.selected_minutes == 1
    dlg.close()

    server_name = f"FoveaCustom_{uuid.uuid4().hex}"
    controller = FocusTimerController(qapp, tmp_path, server_name=server_name)
    controller.window_manager = WindowManager(
        adapter=MockWin32Adapter(windows=[]),
        schedule_fn=lambda _ms, cb: cb(),
    )
    try:
        # Canceled dialog does not start timer or kill app
        monkeypatch.setattr(CustomTimerDialog, "exec", lambda self: QDialog.DialogCode.Rejected)
        controller.open_custom_timer()
        assert controller.engine.state == TimerState.IDLE
        assert qapp.quitOnLastWindowClosed() is False

        # Valid 45m custom dialog starts timer & updates pill immediately
        def accept_45(self):
            self.selected_minutes = 45
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(CustomTimerDialog, "exec", accept_45)
        controller.open_custom_timer()
        assert controller.engine.state == TimerState.FOCUS
        assert controller.engine.remaining_seconds == 45 * 60
        assert controller.pill.display_text() == "45m \u2022 1/4"

        # 1-minute edge case resets prior active/paused state cleanly
        controller.pause_focus()
        assert controller.engine.state == TimerState.PAUSED_MANUAL
        assert controller.start_custom_focus(1) is True
        assert controller.engine.state == TimerState.FOCUS
        assert controller.engine.remaining_seconds == 60
        assert controller.pill.display_text() == "1m \u2022 1/4"
    finally:
        _cleanup_controller(controller)


def test_virtual_desktop_loophole_and_macos_missing_permission_fallback(
    qapp: QApplication, tmp_path, monkeypatch
) -> None:
    server_name = f"FoveaVDM_{uuid.uuid4().hex}"
    controller = FocusTimerController(qapp, tmp_path, server_name=server_name)
    mon = Rect(0, 0, 1920, 1080)
    chrome = WindowInfo(101, "Chrome", "Chrome_WidgetWin_1", 4001, Rect(100, 100, 1400, 900))
    adapter = MockWin32Adapter(windows=[chrome], foreground_hwnd=101, monitor_rect=mon)
    controller.window_manager = WindowManager(
        adapter=adapter,
        schedule_fn=lambda _ms, cb: cb(),
    )
    try:
        # Click on idle pill triggers quick menu without dragging
        opened: list[bool] = []
        monkeypatch.setattr(controller, "_show_quick_menu", lambda: opened.append(True))
        press = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            QPointF(10, 10),
            QPointF(10, 10),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        release = QMouseEvent(
            QMouseEvent.Type.MouseButtonRelease,
            QPointF(10, 10),
            QPointF(10, 10),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        controller.pill.mousePressEvent(press)
        controller.pill.mouseReleaseEvent(release)
        assert opened == [True]

        # Start focus, then simulate switching virtual desktop away from target window
        controller.start_focus()
        assert controller.engine.state == TimerState.FOCUS
        adapter.off_desktop_hwnds.add(101)
        controller._on_poll_timeout()
        assert controller.engine.state == TimerState.PAUSED_OUT_OF_FULLSCREEN
        controller.engine.tick(10)
        assert controller.engine.current_out_seconds == 10

        # Break curtain off current virtual desktop triggers snap_to_current_desktop
        controller.engine.stop()
        controller.engine.start_focus()
        controller.engine.tick(controller.engine.remaining_seconds)
        assert controller.engine.state == TimerState.SHORT_BREAK
        assert controller.break_overlay.isVisible() is True

        snapped: list[bool] = []
        monkeypatch.setattr(
            controller.break_overlay,
            "snap_to_current_desktop",
            lambda: snapped.append(True),
        )
        break_hwnd = int(controller.break_overlay.winId())
        adapter.off_desktop_hwnds.add(break_hwnd)
        controller._on_poll_timeout()
        assert snapped == [True]

        # Missing macOS Accessibility permission + raising adapter must NOT block start_focus
        controller.stop_focus()
        monkeypatch.setattr(sys, "platform", "darwin")
        controller._ensure_accessibility_fn = lambda _prompt=True: False

        def boom():
            raise RuntimeError("osascript Accessibility denied")

        monkeypatch.setattr(controller.window_manager, "enter_focus_mode", boom)
        controller.start_focus()
        assert controller.engine.state == TimerState.FOCUS
        assert controller.pill.isVisible() is True
    finally:
        _cleanup_controller(controller)
