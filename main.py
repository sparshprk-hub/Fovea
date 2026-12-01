"""Focus Timer desktop application entry point, tray controller, and global hotkey wiring."""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes
import logging
import os
import sys
from pathlib import Path

from PySide6.QtCore import QAbstractNativeEventFilter, QRectF, QTimer, Qt
from PySide6.QtGui import QAction, QActionGroup, QColor, QCursor, QGuiApplication, QIcon, QPainter, QPen, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QStyle, QSystemTrayIcon

from config import (
    AppConfig,
    ConfigManager,
    ensure_user_data_dir,
    get_asset_path,
    get_bundle_dir,
    is_frozen,
)
from dnd_manager import DndManager
from shortcut_manager import (
    export_ico_from_renderer,
    is_startup_enabled,
    set_startup_enabled,
)
from sound_engine import SoundEngine
from stats_store import StatsStore
from timer_engine import TimerEngine, TimerState
from ui_break import BreakOverlay
from ui_pill import FloatingPill
from ui_settings import CustomTimerDialog, SettingsDialog, parse_custom_minutes
from ui_theme import (
    ACCENT_AMBER,
    ACCENT_BREAK,
    ACCENT_FOCUS,
    TEXT_MUTED,
    shared_qss,
)
from window_manager import WindowManager, ensure_macos_accessibility

logger = logging.getLogger("focus_timer")

APP_USER_MODEL_ID = "Sparsh.Fovea.App"
SINGLE_INSTANCE_SERVER_NAME = "Sparsh.Fovea.SingleInstance"

_EMERGENCY_HOTKEY_ID = 0xF0C5
_TOGGLE_FOCUS_HOTKEY_ID = 0xF0C6
_WM_HOTKEY = 0x0312
_MOD_ALT = 0x0001
_MOD_CONTROL = 0x0002
_MOD_SHIFT = 0x0004
_MOD_NOREPEAT = 0x4000
_VK_ESCAPE = 0x1B
_VK_F = 0x46


def configure_logging(log_path: Path, debug: bool = False) -> None:
    """Configure structured file (and optional debug console) logging."""
    level = logging.DEBUG if debug else logging.INFO
    root_logger = logging.getLogger("focus_timer")
    root_logger.setLevel(level)
    root_logger.handlers.clear()

    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setLevel(level)
    file_handler.setFormatter(fmt)
    root_logger.addHandler(file_handler)

    if debug:
        stream_handler = logging.StreamHandler(sys.stdout)
        stream_handler.setLevel(logging.DEBUG)
        stream_handler.setFormatter(fmt)
        root_logger.addHandler(stream_handler)


def _paint_tray_pixmap(size: int, state: TimerState, final_two_minutes: bool = False) -> QPixmap:
    """Paint a high-contrast dark-badge tray pixmap at the exact requested pixel size."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Solid dark circular badge for consistent contrast on light and dark trays
        badge_margin = max(0.5, size * 0.03)
        badge_rect = QRectF(
            badge_margin,
            badge_margin,
            size - 2.0 * badge_margin,
            size - 2.0 * badge_margin,
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#14161B"))
        painter.drawEllipse(badge_rect)

        # Bold bright white/blue outer ring (>= 20% of icon size)
        stroke = max(3.2, size * 0.24)
        ring_inset = badge_margin + stroke / 2.0 + size * 0.03
        ring_rect = QRectF(
            ring_inset,
            ring_inset,
            size - 2.0 * ring_inset,
            size - 2.0 * ring_inset,
        )

        if state == TimerState.FOCUS and not final_two_minutes:
            ring_color = QColor("#9BB8FF")
        else:
            ring_color = QColor("#FFFFFF")

        painter.setPen(QPen(ring_color, stroke, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(ring_rect)

        # Bright colored center dot for Focus / Paused / Break states
        dot_color: QColor | None = None
        if state == TimerState.FOCUS:
            dot_color = QColor("#FFB83D" if final_two_minutes else "#7B9BFF")
        elif state in (TimerState.PAUSED_MANUAL, TimerState.PAUSED_OUT_OF_FULLSCREEN):
            dot_color = QColor("#FFB83D")
        elif state in (TimerState.SHORT_BREAK, TimerState.LONG_BREAK, TimerState.BREAK_READY):
            dot_color = QColor("#5EEAD4")

        if dot_color is not None:
            dot_size = max(4.0, size * 0.30)
            dot_offset = (size - dot_size) / 2.0
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(dot_color)
            painter.drawEllipse(QRectF(dot_offset, dot_offset, dot_size, dot_size))
    finally:
        painter.end()

    return pixmap


def build_tray_icon(state: TimerState, final_two_minutes: bool = False) -> QIcon:
    """Build a multi-resolution QIcon (16, 24, 32, 48, 64) reflecting timer state."""
    icon = QIcon()
    for size in (16, 24, 32, 48, 64):
        icon.addPixmap(_paint_tray_pixmap(size, state, final_two_minutes))

    if icon.isNull():
        logger.warning("Painted tray icon was null; falling back to standard Qt icon.")
        app = QApplication.instance()
        if app is not None:
            icon = app.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay)
        if icon.isNull():
            fallback = QPixmap(16, 16)
            fallback.fill(QColor(ACCENT_FOCUS))
            icon = QIcon(fallback)
    return icon


def set_windows_app_user_model_id(app_id: str = APP_USER_MODEL_ID) -> None:
    """Set explicit Windows AppUserModelID so taskbar pinning uses our custom icon."""
    if sys.platform != "win32" or not hasattr(ctypes, "windll"):
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception as exc:
        logger.warning("Failed to set AppUserModelID (%s); continuing.", exc)


def notify_existing_instance(server_name: str = SINGLE_INSTANCE_SERVER_NAME) -> bool:
    """Return True if an already-running instance accepted a ping over QLocalSocket."""
    sock = QLocalSocket()
    sock.connectToServer(server_name)
    if sock.waitForConnected(250):
        sock.write(b"PING\n")
        sock.waitForBytesWritten(250)
        sock.disconnectFromServer()
        return True
    return False


class _GlobalHotkeyFilter(QAbstractNativeEventFilter):
    """Native Windows WM_HOTKEY listener for Ctrl+Alt+Shift+Esc and Ctrl+Alt+F."""

    def __init__(self, on_emergency_escape, on_toggle_focus) -> None:
        super().__init__()
        self._on_emergency_escape = on_emergency_escape
        self._on_toggle_focus = on_toggle_focus
        self._registered_ids: set[int] = set()

    def register(self) -> None:
        if sys.platform != "win32" or not hasattr(ctypes, "windll"):
            return
        hotkeys = (
            (
                _EMERGENCY_HOTKEY_ID,
                _MOD_CONTROL | _MOD_ALT | _MOD_SHIFT | _MOD_NOREPEAT,
                _VK_ESCAPE,
                "Ctrl+Alt+Shift+Esc",
            ),
            (
                _TOGGLE_FOCUS_HOTKEY_ID,
                _MOD_CONTROL | _MOD_ALT | _MOD_NOREPEAT,
                _VK_F,
                "Ctrl+Alt+F",
            ),
        )
        for hk_id, mods, vk, label in hotkeys:
            if hk_id in self._registered_ids:
                continue
            try:
                ok = ctypes.windll.user32.RegisterHotKey(None, hk_id, mods, vk)
                if ok:
                    self._registered_ids.add(hk_id)
                    logger.info("Registered global hotkey %s.", label)
                else:
                    logger.warning("RegisterHotKey(%s) returned 0; hotkey unavailable.", label)
            except Exception as exc:
                logger.warning("Failed to register global hotkey %s: %s", label, exc)

    def unregister(self) -> None:
        if sys.platform != "win32" or not hasattr(ctypes, "windll") or not self._registered_ids:
            return
        for hk_id in list(self._registered_ids):
            try:
                ctypes.windll.user32.UnregisterHotKey(None, hk_id)
            except Exception as exc:
                logger.warning("Failed to unregister hotkey id=%s: %s", hk_id, exc)
        self._registered_ids.clear()

    def nativeEventFilter(self, event_type, message):  # noqa: N802
        if sys.platform == "win32" and event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = ctypes.wintypes.MSG.from_address(int(message))
                if msg.message == _WM_HOTKEY:
                    if msg.wParam == _EMERGENCY_HOTKEY_ID:
                        self._on_emergency_escape()
                        return True, 0
                    if msg.wParam == _TOGGLE_FOCUS_HOTKEY_ID:
                        self._on_toggle_focus()
                        return True, 0
            except Exception:
                pass
        return False, 0


class FocusTimerController:
    """Coordinates engine, window manager, DND, audio, pill, break overlay, and tray."""

    def __init__(
        self,
        app: QApplication,
        base_dir: Path,
        server_name: str = SINGLE_INSTANCE_SERVER_NAME,
        bundle_dir: Path | None = None,
    ) -> None:
        self.app = app
        self.base_dir = Path(base_dir)
        self.data_dir = ensure_user_data_dir(self.base_dir)
        self.bundle_dir = get_bundle_dir(bundle_dir or self.base_dir)
        self._server_name = server_name
        self.config_mgr = ConfigManager(self.data_dir / "config.json")
        self.config: AppConfig = self.config_mgr.load()
        self.stats = StatsStore(self.data_dir / "stats.json")
        self.dnd = DndManager()
        self.sound = SoundEngine(muted=self.config.mute_sounds)

        self.pill = FloatingPill()
        self.break_overlay = BreakOverlay()

        self.window_manager = WindowManager(
            schedule_fn=QTimer.singleShot,
            on_reassert_pill_topmost=self._reassert_pill_topmost,
        )
        self._ensure_accessibility_fn = ensure_macos_accessibility
        self.engine = TimerEngine(self.config.active_preset_config())

        self._wire_engine()
        self._wire_ui()
        self._build_tray()
        self._setup_single_instance_server()
        self._setup_timers()

        self.hotkey_filter = _GlobalHotkeyFilter(
            on_emergency_escape=self.handle_emergency_escape,
            on_toggle_focus=self._on_tray_primary,
        )
        self.app.installNativeEventFilter(self.hotkey_filter)
        QTimer.singleShot(0, self.hotkey_filter.register)
        QTimer.singleShot(500, self._on_event_loop_ready)

        self.pill.set_persisted_position(self.config.pill_x, self.config.pill_y)
        self._sync_pill_visibility()
        self._refresh_all_views()

    def _wire_engine(self) -> None:
        self.engine.on_state_changed = self._on_state_changed
        self.engine.on_tick = self._refresh_all_views
        self.engine.on_final_two_minutes = self._refresh_all_views
        self.engine.on_out_of_fullscreen_logged = self._on_out_logged
        self.engine.on_focus_completed = self._on_focus_completed
        self.engine.on_break_started = self._on_break_started
        self.engine.on_break_finished = self._on_break_finished
        self.engine.on_break_skipped = self._on_break_skipped

    def _wire_ui(self) -> None:
        self.pill.pause_resume_clicked.connect(self._on_pill_pause_resume)
        self.pill.stop_clicked.connect(self.stop_focus)
        self.pill.clicked.connect(self._on_pill_clicked)
        self.pill.context_menu_requested.connect(self._show_quick_menu)
        self.pill.position_changed.connect(self._on_pill_moved)

        self.break_overlay.extend_requested.connect(lambda: self.engine.extend_break(5))
        self.break_overlay.skip_requested.connect(self.engine.skip_break)
        self.break_overlay.resume_requested.connect(self.resume_from_break)

    def _build_tray(self) -> None:
        ico_path = get_asset_path("assets/fovea.ico", self.bundle_dir)
        if not ico_path.exists() and not is_frozen():
            try:
                export_ico_from_renderer(
                    ico_path,
                    lambda size: _paint_tray_pixmap(size, TimerState.IDLE, final_two_minutes=False),
                )
            except Exception as exc:
                logger.warning("Could not export %s: %s", ico_path, exc)

        initial_icon = build_tray_icon(self.engine.state, self.engine.is_final_two_minutes)
        if initial_icon.isNull():
            initial_icon = self.app.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay)
        self._current_icon = initial_icon

        app_icon = QIcon(str(ico_path)) if ico_path.exists() else self._current_icon
        if app_icon.isNull():
            app_icon = self._current_icon
        self.app.setWindowIcon(app_icon)

        self.tray = QSystemTrayIcon(self._current_icon, self.app)
        self.tray_menu = QMenu()
        self.tray_menu.setStyleSheet(shared_qss())

        self.action_primary = QAction("Start Focus", self.tray_menu)
        self.action_primary.triggered.connect(self._on_tray_primary)
        self.tray_menu.addAction(self.action_primary)

        self.action_custom_timer = QAction("Custom Timer...", self.tray_menu)
        self.action_custom_timer.triggered.connect(self.open_custom_timer)
        self.tray_menu.addAction(self.action_custom_timer)

        self.action_stop = QAction("Stop Focus", self.tray_menu)
        self.action_stop.triggered.connect(self.stop_focus)
        self.tray_menu.addAction(self.action_stop)

        self.tray_menu.addSeparator()

        preset_menu = self.tray_menu.addMenu("Preset")
        self.preset_group = QActionGroup(preset_menu)
        self.preset_group.setExclusive(True)
        self.preset_actions: dict[str, QAction] = {}
        for name in ("Pomodoro", "Deep Work", "Custom"):
            act = QAction(name, preset_menu, checkable=True)
            act.setChecked(self.config.active_preset == name)
            act.triggered.connect(lambda checked, p=name: checked and self.select_preset(p))
            self.preset_group.addAction(act)
            preset_menu.addAction(act)
            self.preset_actions[name] = act

        self.tray_menu.addSeparator()

        self.action_pill = QAction("Show Floating Pill", self.tray_menu, checkable=True)
        self.action_pill.setChecked(self.config.show_floating_pill)
        self.action_pill.toggled.connect(self.toggle_floating_pill)
        self.tray_menu.addAction(self.action_pill)

        self.action_strict = QAction("Strict Window Focus", self.tray_menu, checkable=True)
        self.action_strict.setChecked(self.config.strict_window_focus)
        self.action_strict.toggled.connect(self.toggle_strict_focus)
        self.tray_menu.addAction(self.action_strict)

        self.action_close_end = QAction("Close Window on End", self.tray_menu, checkable=True)
        self.action_close_end.setChecked(self.config.close_window_on_end)
        self.action_close_end.toggled.connect(self.toggle_close_on_end)
        self.tray_menu.addAction(self.action_close_end)

        self.action_mute = QAction("Mute Sounds", self.tray_menu, checkable=True)
        self.action_mute.setChecked(self.config.mute_sounds)
        self.action_mute.toggled.connect(self.toggle_mute)
        self.tray_menu.addAction(self.action_mute)

        autostart_label = "Start at Login" if sys.platform == "darwin" else "Start with Windows"
        self.action_autostart = QAction(autostart_label, self.tray_menu, checkable=True)
        self.action_autostart.setChecked(is_startup_enabled())
        self.action_autostart.toggled.connect(self.toggle_start_with_windows)
        self.tray_menu.addAction(self.action_autostart)

        self.tray_menu.addSeparator()

        self.action_settings = QAction("Settings...", self.tray_menu)
        self.action_settings.triggered.connect(self.open_settings)
        self.tray_menu.addAction(self.action_settings)

        self.action_stats = QAction(self.stats.format_tray_summary(), self.tray_menu)
        self.action_stats.setEnabled(False)
        self.tray_menu.addAction(self.action_stats)

        self.tray_menu.addSeparator()

        self.action_quit = QAction("Quit", self.tray_menu)
        self.action_quit.triggered.connect(self.quit_app)
        self.tray_menu.addAction(self.action_quit)

        self.tray.setToolTip("Fovea \u2014 Idle")
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()
        logger.info(
            "System tray icon initialized (available=%s, visible=%s, non_null=%s)",
            QSystemTrayIcon.isSystemTrayAvailable(),
            self.tray.isVisible(),
            not self.tray.icon().isNull(),
        )

    def _on_event_loop_ready(self) -> None:
        logger.info(
            "Event loop active; tray visible=%s, geometry=%s",
            self.tray.isVisible(),
            self.tray.geometry(),
        )
        if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            self.tray.showMessage(
                "Fovea",
                "Ready in system tray \u2014 click the icon or press Ctrl+Alt+F to start.",
                QSystemTrayIcon.MessageIcon.Information,
                4000,
            )

    def _setup_single_instance_server(self) -> None:
        self.local_server = QLocalServer(self.app)
        QLocalServer.removeServer(self._server_name)
        if self.local_server.listen(self._server_name):
            self.local_server.newConnection.connect(self._on_second_instance_ping)
        else:
            logger.warning(
                "Single-instance server failed to listen on %r: %s",
                self._server_name,
                self.local_server.errorString(),
            )

    def _on_second_instance_ping(self) -> None:
        while self.local_server.hasPendingConnections():
            client = self.local_server.nextPendingConnection()
            if client is not None:
                client.readAll()
                client.disconnectFromServer()
                client.deleteLater()
        logger.info("Duplicate launch detected; notifying user via tray message.")
        if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            self.tray.showMessage(
                "Fovea",
                "Fovea is already running.",
                QSystemTrayIcon.MessageIcon.Information,
                3000,
            )

    def _setup_timers(self) -> None:
        self.tick_timer = QTimer(self.app)
        self.tick_timer.setInterval(1000)
        self.tick_timer.timeout.connect(lambda: self.engine.tick(1))
        self.tick_timer.start()

        self.poll_timer = QTimer(self.app)
        self.poll_timer.setInterval(500)
        self.poll_timer.timeout.connect(self._on_poll_timeout)
        self.poll_timer.start()

    def _reassert_pill_topmost(self) -> None:
        if self.config.show_floating_pill and self.pill.isVisible():
            self.pill.raise_()
            self.window_manager.reassert_topmost(int(self.pill.winId()))

    def _on_poll_timeout(self) -> None:
        if self.engine.state in (TimerState.IDLE, TimerState.BREAK_READY):
            self.window_manager.track_active_window()
        elif self.engine.state in (TimerState.FOCUS, TimerState.PAUSED_OUT_OF_FULLSCREEN):
            self.window_manager.poll_focus_state(
                is_focus_active=(self.engine.state == TimerState.FOCUS),
                is_paused_out=(self.engine.state == TimerState.PAUSED_OUT_OF_FULLSCREEN),
                strict_focus=self.config.strict_window_focus,
                on_manual_exit=self.engine.on_fullscreen_exited,
                on_fullscreen_restored=self.engine.on_fullscreen_restored,
            )

        if (
            self.engine.state in (TimerState.SHORT_BREAK, TimerState.LONG_BREAK, TimerState.BREAK_READY)
            and self.break_overlay.isVisible()
        ):
            break_hwnd = int(self.break_overlay.winId())
            if not self.window_manager.is_window_on_current_desktop(break_hwnd):
                logger.info("Break curtain off current virtual desktop; snapping to active desktop.")
                self.break_overlay.snap_to_current_desktop()

    def _check_macos_accessibility_before_focus(self) -> None:
        if sys.platform != "darwin":
            return
        try:
            trusted = self._ensure_accessibility_fn(True)
        except Exception as exc:
            logger.warning("macOS Accessibility check raised (%s); continuing timer.", exc)
            trusted = False
        if not trusted:
            logger.warning(
                "macOS Accessibility not granted; starting focus timer without auto-fullscreen."
            )
            if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
                self.tray.showMessage(
                    "Fovea",
                    "Timer started \u2014 enable Fovea in Accessibility for auto-fullscreen.",
                    QSystemTrayIcon.MessageIcon.Information,
                    5000,
                )

    def start_focus(self) -> None:
        self.break_overlay.hide_overlay()
        self._check_macos_accessibility_before_focus()
        try:
            self.window_manager.enter_focus_mode()
        except Exception as exc:
            logger.warning("enter_focus_mode failed (%s); continuing timer.", exc)
        self.dnd.enable_dnd()
        self.engine.start_focus(reset_cycle=True)
        self.sound.play_focus_start()

    def start_custom_focus(self, minutes: object) -> bool:
        """Validate/clamp minutes (1..180), reset prior state, and start a Custom focus block."""
        parsed = parse_custom_minutes(minutes)
        if parsed is None:
            logger.warning("Ignored invalid custom timer input: %r", minutes)
            return False

        self.break_overlay.hide_overlay()
        if self.engine.state != TimerState.IDLE:
            self.engine.stop()
            try:
                self.window_manager.exit_focus_mode(close_target_on_end=False)
            except Exception as exc:
                logger.warning("exit_focus_mode during custom reset failed: %s", exc)
            self.dnd.restore_dnd()

        self.config.custom_preset.focus_minutes = parsed
        self.config.active_preset = "Custom"
        self.config_mgr.save(self.config)
        self.engine.set_preset(self.config.active_preset_config())
        self._sync_tray_toggles()
        self.start_focus()
        self._refresh_all_views()
        return True

    def pause_focus(self) -> None:
        self.engine.pause()
        self.dnd.restore_dnd()

    def resume_focus(self) -> None:
        if self.engine.state == TimerState.PAUSED_OUT_OF_FULLSCREEN:
            self.window_manager.enter_focus_mode()
        self.dnd.enable_dnd()
        self.engine.resume()

    def resume_from_break(self) -> None:
        self.break_overlay.hide_overlay()
        self._check_macos_accessibility_before_focus()
        try:
            self.window_manager.enter_focus_mode()
        except Exception as exc:
            logger.warning("enter_focus_mode failed (%s); continuing timer.", exc)
        self.dnd.enable_dnd()
        self.engine.confirm_ready_to_resume()
        self.sound.play_focus_start()

    def stop_focus(self) -> None:
        self.break_overlay.hide_overlay()
        self.engine.stop()
        self.window_manager.exit_focus_mode(close_target_on_end=False)
        self.dnd.restore_dnd()

    def handle_emergency_escape(self) -> None:
        logger.warning("Emergency Escape triggered via global hotkey.")
        self.break_overlay.hide_overlay()
        self.engine.emergency_escape()
        self.window_manager.exit_focus_mode(close_target_on_end=False)
        self.dnd.restore_dnd()

    def _on_tray_primary(self) -> None:
        st = self.engine.state
        if st == TimerState.IDLE:
            self.start_focus()
        elif st == TimerState.FOCUS:
            self.pause_focus()
        elif st in (TimerState.PAUSED_MANUAL, TimerState.PAUSED_OUT_OF_FULLSCREEN):
            self.resume_focus()
        elif st == TimerState.BREAK_READY:
            self.resume_from_break()

    def _show_quick_menu(self) -> None:
        self.tray_menu.popup(QCursor.pos())
        self.tray_menu.activateWindow()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if sys.platform == "darwin":
            return
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.Context,
        ):
            self._show_quick_menu()
        elif reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self._on_tray_primary()

    def _on_pill_clicked(self) -> None:
        if self.engine.state == TimerState.IDLE:
            self._show_quick_menu()

    def _on_pill_pause_resume(self) -> None:
        st = self.engine.state
        if st == TimerState.FOCUS:
            self.pause_focus()
        elif st in (TimerState.PAUSED_MANUAL, TimerState.PAUSED_OUT_OF_FULLSCREEN):
            self.resume_focus()
        elif st == TimerState.IDLE:
            self.start_focus()

    def _on_pill_moved(self, x: int, y: int) -> None:
        self.config.pill_x = x
        self.config.pill_y = y
        self.config_mgr.save(self.config)

    def _on_state_changed(self, new_state: TimerState) -> None:
        if new_state == TimerState.PAUSED_OUT_OF_FULLSCREEN:
            self.dnd.restore_dnd()
        self._refresh_all_views()

    def _on_out_logged(self, seconds: int) -> None:
        self.stats.record_out_of_fullscreen(seconds)
        self._refresh_tray_stats()

    def _on_focus_completed(self, focus_seconds: int) -> None:
        self.stats.record_completed_session(focus_seconds)
        self.window_manager.exit_focus_mode(close_target_on_end=self.config.close_window_on_end)
        self.dnd.restore_dnd()
        self._refresh_tray_stats()

    def _on_break_started(self, break_state: TimerState) -> None:
        self.sound.play_break_start()
        self.break_overlay.show_break(
            break_state,
            self.engine.remaining_seconds,
            self.engine.progress_fraction,
        )

    def _on_break_finished(self) -> None:
        self.sound.play_break_ready()
        self._refresh_all_views()

    def _on_break_skipped(self) -> None:
        self.stats.record_skipped_break()
        self._refresh_tray_stats()

    def select_preset(self, name: str) -> None:
        self.config.active_preset = name
        self.config_mgr.save(self.config)
        self.engine.set_preset(self.config.active_preset_config())
        if name in self.preset_actions:
            self.preset_actions[name].setChecked(True)
        self._refresh_all_views()

    def toggle_floating_pill(self, checked: bool) -> None:
        self.config.show_floating_pill = bool(checked)
        self.config_mgr.save(self.config)
        self._sync_pill_visibility()

    def toggle_strict_focus(self, checked: bool) -> None:
        self.config.strict_window_focus = bool(checked)
        self.config_mgr.save(self.config)

    def toggle_close_on_end(self, checked: bool) -> None:
        self.config.close_window_on_end = bool(checked)
        self.config_mgr.save(self.config)

    def toggle_mute(self, checked: bool) -> None:
        self.config.mute_sounds = bool(checked)
        self.sound.set_muted(self.config.mute_sounds)
        self.config_mgr.save(self.config)

    def toggle_start_with_windows(self, checked: bool) -> None:
        try:
            set_startup_enabled(bool(checked), self.base_dir)
        except Exception as exc:
            logger.warning("Failed to update Start with Windows shortcut: %s", exc)
            self.action_autostart.blockSignals(True)
            self.action_autostart.setChecked(is_startup_enabled())
            self.action_autostart.blockSignals(False)

    def open_custom_timer(self) -> None:
        try:
            self.app.setQuitOnLastWindowClosed(False)
            dlg = CustomTimerDialog(self.config.custom_preset.focus_minutes)
            if dlg.exec() and dlg.selected_minutes is not None:
                self.start_custom_focus(dlg.selected_minutes)
        except Exception as exc:
            logger.exception("Custom timer dialog failed: %s", exc)

    def open_settings(self) -> None:
        try:
            self.app.setQuitOnLastWindowClosed(False)
            dlg = SettingsDialog(self.config)
            if dlg.exec():
                self.config = dlg.to_config()
                self.config_mgr.save(self.config)
                self.sound.set_muted(self.config.mute_sounds)
                self.engine.set_preset(self.config.active_preset_config())
                self._sync_tray_toggles()
                self._sync_pill_visibility()
                self._refresh_all_views()
        except Exception as exc:
            logger.exception("Settings dialog failed: %s", exc)

    def _sync_tray_toggles(self) -> None:
        self.action_pill.blockSignals(True)
        self.action_pill.setChecked(self.config.show_floating_pill)
        self.action_pill.blockSignals(False)

        self.action_strict.blockSignals(True)
        self.action_strict.setChecked(self.config.strict_window_focus)
        self.action_strict.blockSignals(False)

        self.action_close_end.blockSignals(True)
        self.action_close_end.setChecked(self.config.close_window_on_end)
        self.action_close_end.blockSignals(False)

        self.action_mute.blockSignals(True)
        self.action_mute.setChecked(self.config.mute_sounds)
        self.action_mute.blockSignals(False)

        if self.config.active_preset in self.preset_actions:
            self.preset_actions[self.config.active_preset].setChecked(True)

    def _sync_pill_visibility(self) -> None:
        if self.config.show_floating_pill and not self.engine.is_break_active and self.engine.state != TimerState.BREAK_READY:
            self.pill.show()
            self._reassert_pill_topmost()
        else:
            self.pill.hide()

    def _refresh_tray_stats(self) -> None:
        self.action_stats.setText(self.stats.format_tray_summary())

    def _refresh_all_views(self) -> None:
        st = self.engine.state
        self.pill.update_state(
            state=st,
            remaining_seconds=self.engine.remaining_seconds,
            progress=self.engine.progress_fraction,
            cycle=self.engine.current_cycle,
            total_cycles=self.engine.total_cycles,
            out_seconds=self.engine.current_out_seconds,
            final_two_minutes=self.engine.is_final_two_minutes,
            default_focus_minutes=self.engine.preset.focus_minutes,
        )
        self._sync_pill_visibility()

        if st in (TimerState.SHORT_BREAK, TimerState.LONG_BREAK, TimerState.BREAK_READY):
            self.break_overlay.update_state(
                st,
                self.engine.remaining_seconds,
                self.engine.progress_fraction,
            )

        self._current_icon = build_tray_icon(st, self.engine.is_final_two_minutes)
        self.tray.setIcon(self._current_icon)

        if st == TimerState.IDLE:
            self.action_primary.setText("Start Focus")
            self.action_primary.setEnabled(True)
            self.action_stop.setEnabled(False)
            self.tray.setToolTip("Fovea \u2014 Idle")
        elif st == TimerState.FOCUS:
            self.action_primary.setText("Pause Focus")
            self.action_primary.setEnabled(True)
            self.action_stop.setEnabled(True)
            mm, ss = divmod(self.engine.remaining_seconds, 60)
            self.tray.setToolTip(f"Fovea \u2014 {mm:02d}:{ss:02d} ({self.engine.current_cycle}/{self.engine.total_cycles})")
        elif st in (TimerState.PAUSED_MANUAL, TimerState.PAUSED_OUT_OF_FULLSCREEN):
            self.action_primary.setText("Resume Focus")
            self.action_primary.setEnabled(True)
            self.action_stop.setEnabled(True)
            self.tray.setToolTip("Fovea \u2014 Paused")
        elif st in (TimerState.SHORT_BREAK, TimerState.LONG_BREAK):
            self.action_primary.setText("On Break")
            self.action_primary.setEnabled(False)
            self.action_stop.setEnabled(True)
            self.tray.setToolTip("Fovea \u2014 Break")
        elif st == TimerState.BREAK_READY:
            self.action_primary.setText("Ready to Resume")
            self.action_primary.setEnabled(True)
            self.action_stop.setEnabled(True)
            self.tray.setToolTip("Fovea \u2014 Break Complete")

        self._refresh_tray_stats()

    def quit_app(self) -> None:
        self.hotkey_filter.unregister()
        if hasattr(self, "local_server") and self.local_server.isListening():
            self.local_server.close()
        QLocalServer.removeServer(self._server_name)
        self.dnd.restore_dnd()
        if self.engine.is_focus_phase:
            self.window_manager.exit_focus_mode(close_target_on_end=False)
        self.tray.hide()
        self.app.quit()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fovea — Lightweight Focus Timer")
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable verbose debug logging to focus_timer.log and stdout.",
    )
    args = parser.parse_args(argv)

    base_dir = Path(__file__).resolve().parent
    data_dir = ensure_user_data_dir(base_dir)
    bundle_dir = get_bundle_dir(base_dir)
    configure_logging(data_dir / "focus_timer.log", debug=args.debug)
    set_windows_app_user_model_id()

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("Fovea")

    if notify_existing_instance():
        logger.info("Fovea is already running; exiting duplicate instance.")
        return 0

    controller = FocusTimerController(app, base_dir, bundle_dir=bundle_dir)
    app._controller = controller  # keep strong reference for lifetime of QApplication
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
