"""Offscreen PySide6 widget tests for FloatingPill, BreakOverlay, SettingsDialog, and Tray icon."""

from __future__ import annotations

import struct
import sys
import uuid

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QIcon, QImage, QKeySequence, QMouseEvent, QPalette
from PySide6.QtWidgets import QApplication, QDialog, QGroupBox, QSystemTrayIcon

from audio_engine import AmbientSoundEngine
from config import AMBIENT_MODES, PILL_THEMES, AppConfig
from main import (
    FocusTimerController,
    _GlobalHotkeyFilter,
    _paint_tray_pixmap,
    build_tray_icon,
    notify_existing_instance,
    parse_hotkey_win32,
)
from shortcut_manager import ICO_SIZES, export_ico_from_renderer
from stats_manager import ReceiptData
from stats_store import StatsStore
from timer_engine import TimerState
from ui_break import WELLNESS_PROMPTS, BreakOverlay
from ui_pill import HOVER_OPACITY, RESTING_OPACITY, FloatingPill
from ui_settings import CustomTimerDialog, SettingsDialog, parse_custom_minutes
from ui_stats import StatsWindow, render_study_receipt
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
    assert dlg.height() <= 620
    assert dlg.scroll_area.widgetResizable() is True
    assert dlg.scroll_area.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    assert dlg.save_btn.parent() is dlg
    assert dlg.cancel_btn.parent() is dlg
    assert not dlg.hotkey_edit.keySequence().isEmpty()
    assert dlg.hotkey_edit.palette().color(QPalette.ColorRole.Text).name().lower() == "#f3f4f6"
    for box in dlg.findChildren(QGroupBox):
        assert "&" not in box.title()

    dlg.hotkey_edit.setKeySequence(QKeySequence("Ctrl+Shift+P"))
    dlg._preset_rows[0][0].setText("Quick")
    dlg._preset_rows[0][1].setValue(35)
    dlg._preset_rows[0][2].setValue(7)
    dlg.pill_theme_combo.setCurrentText("Amber")
    dlg.opacity_slider.setValue(48)
    dlg.ambient_combo.setCurrentText("Soft Rain")
    dlg.ambient_volume_slider.setValue(55)
    strict_idx = dlg.focus_mode_combo.findData("strict")
    dlg.focus_mode_combo.setCurrentIndex(strict_idx)
    dlg.close_window_checkbox.setChecked(True)
    dlg.mute_checkbox.setChecked(True)

    updated = dlg.to_config()
    assert updated.presets[0].name == "Quick"
    assert updated.presets[0].focus_minutes == 35
    assert updated.presets[0].short_break_minutes == 7
    assert updated.pill_theme == "Amber"
    assert updated.pill_resting_opacity == 48
    assert updated.ambient_mode == "Soft Rain"
    assert updated.ambient_volume == 55
    assert updated.focus_mode == "strict"
    assert updated.strict_window_focus is True
    assert updated.close_window_on_end is True
    assert updated.mute_sounds is True
    dlg.close()

    # Pill theme & opacity updates
    pill = FloatingPill()
    for theme in PILL_THEMES:
        pill.set_appearance(theme, 45)
        assert pill.pill_theme == theme
        assert pill.resting_opacity_value == pytest.approx(0.45)
    pill.set_hotkey_label("Ctrl+Shift+P")
    pill.set_hovered(True, animate=False)
    assert "Press Ctrl+Shift+P" in pill.display_text()
    pill.close()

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
        hk = controller.config.start_hotkey
        assert controller.tray.toolTip() == f"Fovea \u2014 Idle ({hk})"
        assert controller.action_primary.text() == f"Start Focus ({hk})"
        assert [a.text() for a in controller.preset_actions] == [
            "Sprint (25 / 5)",
            "Deep Work (50 / 10)",
            "Exam Prep (90 / 15)",
        ]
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


def test_study_receipt_pixmap_stats_window_hotkeys_and_ambient_audio_fallback(
    qapp: QApplication, tmp_path, monkeypatch
) -> None:
    # Study receipt QPixmap generation is high-DPI & non-empty
    receipt = ReceiptData(
        date_str="Dec 01, 2026",
        total_focus_seconds=90 * 60,
        completed_sessions=3,
        out_seconds=120,
        current_streak=5,
        ratio_label="98% Focus",
    )
    pixmap = render_study_receipt(receipt)
    assert not pixmap.isNull()
    assert pixmap.width() > 600
    assert pixmap.height() > 300

    store = StatsStore(tmp_path / "stats.json")
    store.record_completed_session(50 * 60)
    win = StatsWindow(store)
    copied = win.copy_study_receipt()
    assert not copied.isNull()
    assert "copied" in win.toast_label.text().lower()
    win.close()

    # Global hotkey parsing & macOS offscreen safe fallback
    mods, vk = parse_hotkey_win32("Ctrl+Alt+F")
    assert vk == ord("F")
    assert mods != 0
    monkeypatch.setattr(sys, "platform", "darwin")
    hk_filter = _GlobalHotkeyFilter(lambda: None, lambda: None, "Cmd+Option+F")
    hk_filter.register()
    hk_filter.unregister()

    # AmbientSoundEngine synthesis & safe headless fallback
    engine = AmbientSoundEngine(mode="Brown Noise", volume=40)
    for mode in AMBIENT_MODES:
        buf = engine.get_pcm_buffer(mode)
        if mode == "Off":
            assert buf == b""
        else:
            assert len(buf) > 1000
    engine.start()
    assert engine.is_playing is True
    engine.fade_out()
    engine.stop_immediate()
    assert engine.is_playing is False


def test_three_tier_focus_modes_strict_normal_and_lenient(qapp: QApplication, tmp_path) -> None:
    server_name = f"FoveaModes_{uuid.uuid4().hex}"
    controller = FocusTimerController(qapp, tmp_path, server_name=server_name)
    mon = Rect(0, 0, 1920, 1080)
    win_a = WindowInfo(101, "Chrome", "Chrome_WidgetWin_1", 4001, Rect(100, 100, 1400, 900))
    win_b = WindowInfo(102, "Slack", "Chrome_WidgetWin_1", 4002, Rect(200, 200, 1200, 800))
    adapter = MockWin32Adapter(windows=[win_a, win_b], foreground_hwnd=101, monitor_rect=mon)
    controller.window_manager = WindowManager(
        adapter=adapter,
        schedule_fn=lambda _ms, cb: cb(),
    )
    try:
        # 1. Lenient Mode: skips F11 & minimize, never pauses on window/app/fullscreen change
        controller.select_focus_mode("lenient")
        controller.select_ambient_mode("Brown Noise")
        controller.start_focus()
        assert controller.engine.state == TimerState.FOCUS
        assert adapter.f11_sent_count == 0
        assert adapter.minimized_hwnds == []
        assert controller.ambient.is_playing is True
        assert controller.pill.isVisible() is True

        # Switch foreground to another non-fullscreen window and mark target off-desktop
        adapter.foreground_hwnd = 102
        adapter.off_desktop_hwnds.add(101)
        controller._on_poll_timeout()
        controller.engine.tick(30)
        assert controller.engine.state == TimerState.FOCUS
        assert controller.engine.current_out_seconds == 0

        # Completing session in lenient mode logs focus time & opens break curtain normally
        controller.engine.tick(controller.engine.remaining_seconds)
        assert controller.engine.state == TimerState.SHORT_BREAK
        assert controller.break_overlay.isVisible() is True
        assert controller.stats.get_today_summary().sessions == 1
        assert controller.stats.get_today_summary().out_seconds == 0

        # Reset for Strict & Normal checks
        controller.stop_focus()
        adapter.off_desktop_hwnds.clear()
        adapter.f11_sent_count = 0
        adapter.minimized_hwnds.clear()
        adapter.foreground_hwnd = 101
        win_a.rect = Rect(100, 100, 1400, 900)
        win_b.is_minimized = False

        # 2. Normal Mode: enters fullscreen, minimizes others, allows Alt+Tab, pauses on FS exit
        controller.select_focus_mode("normal")
        controller.start_focus()
        assert adapter.f11_sent_count == 1
        assert 102 in adapter.minimized_hwnds
        adapter.foreground_hwnd = 102
        controller._on_poll_timeout()
        assert adapter.foreground_hwnd == 102  # Alt+Tab allowed in normal mode
        win_a.rect = Rect(100, 100, 1400, 900)
        controller._on_poll_timeout()
        assert controller.engine.state == TimerState.PAUSED_OUT_OF_FULLSCREEN

        # 3. Strict Mode: restores target to foreground on switch & pauses on FS exit
        controller.stop_focus()
        win_a.rect = Rect(100, 100, 1400, 900)
        win_b.is_minimized = False
        adapter.foreground_hwnd = 101
        controller.select_focus_mode("strict")
        controller.start_focus()
        adapter.foreground_hwnd = 102
        controller._on_poll_timeout()
        assert adapter.foreground_hwnd == 101  # restored target window
        win_a.rect = Rect(100, 100, 1400, 900)
        controller._on_poll_timeout()
        assert controller.engine.state == TimerState.PAUSED_OUT_OF_FULLSCREEN
    finally:
        _cleanup_controller(controller)
