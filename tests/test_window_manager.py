"""Unit tests for WindowManager using MockWin32Adapter and mocked MacOSAdapter."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

from window_manager import MacOSAdapter, MockWin32Adapter, Rect, WindowInfo, WindowManager

MONITOR = Rect(0, 0, 1920, 1080)
WINDOWED = Rect(100, 100, 1500, 900)


def _sync_sched(_ms: int, cb) -> None:
    cb()


def test_ignores_system_windows_and_self_pid() -> None:
    tray = WindowInfo(1, "Taskbar", "Shell_TrayWnd", 100, MONITOR)
    progman = WindowInfo(2, "Program Manager", "Progman", 101, MONITOR)
    worker = WindowInfo(3, "Worker", "WorkerW", 102, MONITOR)
    self_win = WindowInfo(4, "Focus Pill", "Qt6Window", 9999, Rect(10, 10, 140, 50))
    chrome = WindowInfo(5, "NotebookLM - Chrome", "Chrome_WidgetWin_1", 2001, WINDOWED)

    adapter = MockWin32Adapter(
        windows=[chrome, tray, progman, worker, self_win],
        foreground_hwnd=5,
        monitor_rect=MONITOR,
        current_pid=9999,
    )
    wm = WindowManager(adapter=adapter, schedule_fn=_sync_sched)

    assert wm.track_active_window() == 5

    # Switching foreground to system or self windows must NOT overwrite last_active_hwnd
    for bad_hwnd in (1, 2, 3, 4):
        adapter.foreground_hwnd = bad_hwnd
        assert wm.track_active_window() == 5


def test_prevent_double_f11_on_enter_and_exit() -> None:
    already_fs = WindowInfo(10, "Chrome Fullscreen", "Chrome_WidgetWin_1", 2001, MONITOR)
    adapter = MockWin32Adapter(
        windows=[already_fs],
        foreground_hwnd=10,
        monitor_rect=MONITOR,
    )
    reasserts: list[bool] = []
    wm = WindowManager(
        adapter=adapter,
        schedule_fn=_sync_sched,
        on_reassert_pill_topmost=lambda: reasserts.append(True),
    )

    wm.enter_focus_mode()
    assert adapter.f11_sent_count == 0
    assert wm.target_entered_fullscreen is True
    assert len(reasserts) == 1

    # On exit, if user already exited fullscreen manually, do NOT send F11 backward
    adapter.set_window_rect(10, WINDOWED)
    wm.exit_focus_mode(close_target_on_end=False)
    assert adapter.f11_sent_count == 0


def test_non_f11_app_is_left_alone_and_no_false_exit() -> None:
    notepad = WindowInfo(20, "Notes - App", "CustomApp", 3001, WINDOWED)
    adapter = MockWin32Adapter(
        windows=[notepad],
        foreground_hwnd=20,
        monitor_rect=MONITOR,
        ignores_f11_hwnds={20},
    )
    wm = WindowManager(adapter=adapter, schedule_fn=_sync_sched)

    wm.enter_focus_mode()
    assert adapter.f11_sent_count == 1
    assert wm.target_entered_fullscreen is False
    assert adapter.get_window_rect(20) == WINDOWED

    exits: list[bool] = []
    wm.poll_focus_state(
        is_focus_active=True,
        is_paused_out=False,
        strict_focus=False,
        on_manual_exit=lambda: exits.append(True),
    )
    assert exits == []


def test_strict_window_focus_toggle_and_wm_close() -> None:
    chrome = WindowInfo(10, "NotebookLM", "Chrome_WidgetWin_1", 2001, WINDOWED)
    slack = WindowInfo(11, "Slack", "Chrome_WidgetWin_1", 2002, WINDOWED)
    adapter = MockWin32Adapter(
        windows=[chrome, slack],
        foreground_hwnd=10,
        monitor_rect=MONITOR,
    )
    wm = WindowManager(adapter=adapter, schedule_fn=_sync_sched)
    wm.enter_focus_mode()
    assert adapter.is_window_minimized(11)
    assert adapter.f11_sent_count == 1

    # User Alt+Tabs to Slack with strict_focus=False -> allowed
    adapter.foreground_hwnd = 11
    wm.poll_focus_state(is_focus_active=True, is_paused_out=False, strict_focus=False)
    assert adapter.foreground_hwnd == 11

    # With strict_focus=True -> gently restores target Chrome window
    wm.poll_focus_state(is_focus_active=True, is_paused_out=False, strict_focus=True)
    assert adapter.foreground_hwnd == 10

    # Exit with close_target_on_end=False does NOT send WM_CLOSE
    wm.exit_focus_mode(close_target_on_end=False)
    assert adapter.wm_close_hwnds == []

    # Re-enter and exit with close_target_on_end=True DOES send WM_CLOSE
    wm.enter_focus_mode()
    wm.exit_focus_mode(close_target_on_end=True)
    assert adapter.wm_close_hwnds == [10]


def test_manual_fullscreen_exit_and_restore_detection() -> None:
    chrome = WindowInfo(10, "NotebookLM", "Chrome_WidgetWin_1", 2001, WINDOWED)
    adapter = MockWin32Adapter(windows=[chrome], foreground_hwnd=10, monitor_rect=MONITOR)
    wm = WindowManager(adapter=adapter, schedule_fn=_sync_sched)

    wm.enter_focus_mode()
    assert wm.target_entered_fullscreen is True

    exits: list[bool] = []
    restores: list[bool] = []

    # Shrink rect (simulating user pressing F11/Esc)
    adapter.set_window_rect(10, WINDOWED)
    wm.poll_focus_state(
        is_focus_active=True,
        is_paused_out=False,
        strict_focus=False,
        on_manual_exit=lambda: exits.append(True),
        on_fullscreen_restored=lambda: restores.append(True),
    )
    assert exits == [True]
    assert restores == []

    # Restore fullscreen rect
    adapter.set_window_rect(10, MONITOR)
    wm.poll_focus_state(
        is_focus_active=False,
        is_paused_out=True,
        strict_focus=False,
        on_manual_exit=lambda: exits.append(True),
        on_fullscreen_restored=lambda: restores.append(True),
    )
    assert restores == [True]


def test_macos_adapter_ax_fullscreen_non_fullscreen_and_polite_close(monkeypatch) -> None:
    state = {
        "front_pid": 501,
        "apps": {
            501: {"name": "Google Chrome", "title": "NotebookLM", "visible": True, "ax_fs": False},
            502: {"name": "Slack", "title": "Slack", "visible": True, "ax_fs": None},
        },
        "closed": [],
    }

    def fake_run(cmd, **_kwargs):
        assert cmd[0] == "osascript"
        script = cmd[2]
        if "frontmost is true" in script:
            pid = state["front_pid"]
            app = state["apps"][pid]
            return SimpleNamespace(returncode=0, stdout=f"{pid}||{app['name']}||{app['title']}\n")
        if "every process whose visible is true" in script:
            lines = [
                f"{pid}||{info['name']}"
                for pid, info in state["apps"].items()
                if info["visible"]
            ]
            return SimpleNamespace(returncode=0, stdout="\n".join(lines) + "\n")
        if 'get value of attribute "AXFullScreen"' in script:
            pid = 501 if "501" in script else 502
            fs = state["apps"][pid]["ax_fs"]
            if fs is None:
                return SimpleNamespace(returncode=1, stdout="")
            return SimpleNamespace(returncode=0, stdout=("true" if fs else "false") + "\n")
        if 'set value of attribute "AXFullScreen"' in script:
            pid = 501 if "501" in script else 502
            if state["apps"][pid]["ax_fs"] is None:
                return SimpleNamespace(returncode=1, stdout="")
            state["apps"][pid]["ax_fs"] = not state["apps"][pid]["ax_fs"]
            return SimpleNamespace(returncode=0, stdout="")
        if "set visible of" in script and "to false" in script:
            pid = 501 if "501" in script else 502
            state["apps"][pid]["visible"] = False
            return SimpleNamespace(returncode=0, stdout="")
        if "set frontmost of" in script:
            state["front_pid"] = 501 if "501" in script else 502
            return SimpleNamespace(returncode=0, stdout="")
        if "return exists" in script:
            return SimpleNamespace(returncode=0, stdout="true\n")
        if "return visible of" in script:
            pid = 501 if "501" in script else 502
            return SimpleNamespace(returncode=0, stdout=("true" if state["apps"][pid]["visible"] else "false") + "\n")
        if 'subrole is "AXCloseButton"' in script:
            pid = 501 if "501" in script else 502
            state["closed"].append(pid)
            return SimpleNamespace(returncode=0, stdout="")
        return SimpleNamespace(returncode=1, stdout="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    mac = MacOSAdapter()
    wm = WindowManager(adapter=mac, schedule_fn=_sync_sched)

    # Track foreground Chrome (501), enter focus -> hides Slack (502) & enables AXFullScreen
    assert wm.track_active_window() == 501
    wm.enter_focus_mode()
    assert state["apps"][502]["visible"] is False
    assert state["apps"][501]["ax_fs"] is True
    assert wm.target_entered_fullscreen is True

    # Already AXFullScreen -> re-entering does NOT double-toggle
    wm.enter_focus_mode()
    assert state["apps"][501]["ax_fs"] is True

    # Manual fullscreen exit detection via AXFullScreen flipping to False
    exits: list[bool] = []
    state["apps"][501]["ax_fs"] = False
    wm.poll_focus_state(
        is_focus_active=True,
        is_paused_out=False,
        strict_focus=False,
        on_manual_exit=lambda: exits.append(True),
    )
    assert exits == [True]

    # Polite close sends AXCloseButton click only when close_target_on_end=True
    wm.exit_focus_mode(close_target_on_end=False)
    assert state["closed"] == []
    wm.exit_focus_mode(close_target_on_end=True)
    assert state["closed"] == [501]

    # App without AXFullScreen (502) is left alone cleanly
    state["front_pid"] = 502
    state["apps"][502]["visible"] = True
    wm.track_active_window()
    wm.enter_focus_mode()
    assert wm.target_entered_fullscreen is False


def test_virtual_desktop_switch_pauses_focus_and_resumes_on_return() -> None:
    chrome = WindowInfo(10, "NotebookLM", "Chrome_WidgetWin_1", 2001, WINDOWED)
    adapter = MockWin32Adapter(windows=[chrome], foreground_hwnd=10, monitor_rect=MONITOR)
    wm = WindowManager(adapter=adapter, schedule_fn=_sync_sched)

    wm.enter_focus_mode()
    assert wm.target_entered_fullscreen is True

    exits: list[bool] = []
    restores: list[bool] = []

    # User switches to a different virtual desktop (window stays fullscreen on old desktop)
    adapter.off_desktop_hwnds.add(10)
    wm.poll_focus_state(
        is_focus_active=True,
        is_paused_out=False,
        strict_focus=True,
        on_manual_exit=lambda: exits.append(True),
        on_fullscreen_restored=lambda: restores.append(True),
    )
    assert exits == [True]
    assert restores == []

    # While still on another virtual desktop, paused_out must NOT resume prematurely
    wm.poll_focus_state(
        is_focus_active=False,
        is_paused_out=True,
        strict_focus=True,
        on_manual_exit=lambda: exits.append(True),
        on_fullscreen_restored=lambda: restores.append(True),
    )
    assert restores == []

    # User switches back to the focus virtual desktop -> resumes
    adapter.off_desktop_hwnds.remove(10)
    wm.poll_focus_state(
        is_focus_active=False,
        is_paused_out=True,
        strict_focus=True,
        on_manual_exit=lambda: exits.append(True),
        on_fullscreen_restored=lambda: restores.append(True),
    )
    assert restores == [True]
