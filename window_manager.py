"""Window tracking, focus fullscreen management, and isolated Win32 adapter."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable

logger = logging.getLogger("focus_timer.window")

IGNORED_WINDOW_CLASSES: frozenset[str] = frozenset(
    {
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "Progman",
        "WorkerW",
    }
)


@dataclass(frozen=True)
class Rect:
    """Screen-space rectangle in physical pixels."""

    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    def matches(self, other: Rect, tolerance: int = 4) -> bool:
        """Compare two rects within a small pixel tolerance to prevent double-F11 toggles."""
        return (
            abs(self.left - other.left) <= tolerance
            and abs(self.top - other.top) <= tolerance
            and abs(self.right - other.right) <= tolerance
            and abs(self.bottom - other.bottom) <= tolerance
        )


@dataclass
class WindowInfo:
    """Snapshot of a top-level desktop window."""

    hwnd: int
    title: str
    class_name: str
    pid: int
    rect: Rect
    is_visible: bool = True
    is_minimized: bool = False


class Win32Adapter(ABC):
    """Thin abstraction isolating all pywin32 calls from application logic and tests."""

    @abstractmethod
    def get_current_pid(self) -> int:
        """Return the current process ID."""

    @abstractmethod
    def get_foreground_window(self) -> WindowInfo | None:
        """Return info for the current foreground window, or None."""

    @abstractmethod
    def enum_normal_windows(self) -> list[WindowInfo]:
        """Enumerate visible top-level normal application windows."""

    @abstractmethod
    def get_window_rect(self, hwnd: int) -> Rect | None:
        """Return the bounding rectangle for hwnd."""

    @abstractmethod
    def get_monitor_rect(self, hwnd: int) -> Rect | None:
        """Return the full monitor rectangle containing hwnd."""

    @abstractmethod
    def is_window_valid(self, hwnd: int) -> bool:
        """Return True if hwnd still exists and is visible."""

    @abstractmethod
    def is_window_minimized(self, hwnd: int) -> bool:
        """Return True if hwnd is currently minimized."""

    @abstractmethod
    def set_foreground_window(self, hwnd: int) -> bool:
        """Bring hwnd to the foreground."""

    @abstractmethod
    def minimize_window(self, hwnd: int) -> bool:
        """Minimize hwnd without destroying it."""

    @abstractmethod
    def send_f11(self, hwnd: int) -> bool:
        """Send an F11 keypress to toggle fullscreen on the foreground target window."""

    @abstractmethod
    def send_wm_close(self, hwnd: int) -> bool:
        """Post a polite WM_CLOSE message to hwnd."""

    @abstractmethod
    def set_window_topmost(self, hwnd: int) -> bool:
        """Re-assert HWND_TOPMOST z-order on a window (e.g., floating pill)."""

    def is_window_on_current_desktop(self, hwnd: int) -> bool:
        """Return True if hwnd is on the currently active virtual desktop."""
        return True


class PyWin32Adapter(Win32Adapter):
    """Production Windows implementation isolating all pywin32 imports inside this class."""

    _CLSID_VDM = "{AA509086-5CA9-4C25-8F95-589D3C07B48A}"
    _IID_VDM = "{A5CD92FF-29BE-454C-8D04-D82879FB3F1B}"

    def __init__(self) -> None:
        self._vdm_ptr = None
        self._vdm_init_failed = False

    def get_current_pid(self) -> int:
        return os.getpid()

    def _build_window_info(self, hwnd: int) -> WindowInfo | None:
        try:
            import win32gui
            import win32process

            if not hwnd or not win32gui.IsWindow(hwnd):
                return None
            visible = bool(win32gui.IsWindowVisible(hwnd))
            title = win32gui.GetWindowText(hwnd) or ""
            class_name = win32gui.GetClassName(hwnd) or ""
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            minimized = bool(win32gui.IsIconic(hwnd))
            return WindowInfo(
                hwnd=int(hwnd),
                title=title,
                class_name=class_name,
                pid=int(pid),
                rect=Rect(left, top, right, bottom),
                is_visible=visible,
                is_minimized=minimized,
            )
        except Exception as exc:
            logger.debug("Failed to inspect hwnd=%s: %s", hwnd, exc)
            return None

    def _is_cloaked(self, hwnd: int) -> bool:
        try:
            import ctypes

            dwmapi = ctypes.windll.dwmapi
            cloaked = ctypes.c_int(0)
            DWMWA_CLOAKED = 14
            res = dwmapi.DwmGetWindowAttribute(
                ctypes.c_void_p(hwnd),
                ctypes.c_uint(DWMWA_CLOAKED),
                ctypes.byref(cloaked),
                ctypes.sizeof(cloaked),
            )
            return res == 0 and cloaked.value != 0
        except Exception:
            return False

    def get_foreground_window(self) -> WindowInfo | None:
        try:
            import win32gui

            hwnd = win32gui.GetForegroundWindow()
            return self._build_window_info(hwnd)
        except Exception as exc:
            logger.warning("get_foreground_window failed: %s", exc)
            return None

    def enum_normal_windows(self) -> list[WindowInfo]:
        results: list[WindowInfo] = []
        try:
            import win32con
            import win32gui

            def _cb(hwnd: int, _extra: object) -> bool:
                if not win32gui.IsWindowVisible(hwnd):
                    return True
                style = win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE)
                ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
                if style & win32con.WS_CHILD:
                    return True
                if (ex_style & win32con.WS_EX_TOOLWINDOW) and not (
                    ex_style & win32con.WS_EX_APPWINDOW
                ):
                    return True
                if self._is_cloaked(hwnd):
                    return True
                info = self._build_window_info(hwnd)
                if info and info.title.strip():
                    results.append(info)
                return True

            win32gui.EnumWindows(_cb, None)
        except Exception as exc:
            logger.warning("enum_normal_windows failed: %s", exc)
        return results

    def get_window_rect(self, hwnd: int) -> Rect | None:
        try:
            import win32gui

            if not win32gui.IsWindow(hwnd):
                return None
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            return Rect(left, top, right, bottom)
        except Exception:
            return None

    def get_monitor_rect(self, hwnd: int) -> Rect | None:
        try:
            import win32api
            import win32con

            hmon = win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST)
            info = win32api.GetMonitorInfo(hmon)
            left, top, right, bottom = info["Monitor"]
            return Rect(left, top, right, bottom)
        except Exception as exc:
            logger.warning("get_monitor_rect failed for hwnd=%s: %s", hwnd, exc)
            return None

    def is_window_valid(self, hwnd: int) -> bool:
        try:
            import win32gui

            return bool(hwnd and win32gui.IsWindow(hwnd) and win32gui.IsWindowVisible(hwnd))
        except Exception:
            return False

    def is_window_minimized(self, hwnd: int) -> bool:
        try:
            import win32gui

            return bool(hwnd and win32gui.IsWindow(hwnd) and win32gui.IsIconic(hwnd))
        except Exception:
            return False

    def set_foreground_window(self, hwnd: int) -> bool:
        try:
            import win32con
            import win32gui

            if not win32gui.IsWindow(hwnd):
                return False
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(hwnd)
            return True
        except Exception as exc:
            logger.warning("set_foreground_window(%s) failed: %s", hwnd, exc)
            return False

    def minimize_window(self, hwnd: int) -> bool:
        try:
            import win32con
            import win32gui

            if not win32gui.IsWindow(hwnd) or win32gui.IsIconic(hwnd):
                return False
            win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
            return True
        except Exception as exc:
            logger.debug("minimize_window(%s) failed: %s", hwnd, exc)
            return False

    def send_f11(self, hwnd: int) -> bool:
        try:
            import win32api
            import win32con
            import win32gui

            if not win32gui.IsWindow(hwnd):
                return False
            if win32gui.GetForegroundWindow() != hwnd:
                win32gui.SetForegroundWindow(hwnd)
            win32api.keybd_event(win32con.VK_F11, 0, 0, 0)
            win32api.keybd_event(win32con.VK_F11, 0, win32con.KEYEVENTF_KEYUP, 0)
            return True
        except Exception as exc:
            logger.warning("send_f11(%s) failed: %s", hwnd, exc)
            return False

    def send_wm_close(self, hwnd: int) -> bool:
        try:
            import win32con
            import win32gui

            if not win32gui.IsWindow(hwnd):
                return False
            win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
            return True
        except Exception as exc:
            logger.warning("send_wm_close(%s) failed: %s", hwnd, exc)
            return False

    def set_window_topmost(self, hwnd: int) -> bool:
        try:
            import win32con
            import win32gui

            if not hwnd or not win32gui.IsWindow(hwnd):
                return False
            win32gui.SetWindowPos(
                hwnd,
                win32con.HWND_TOPMOST,
                0,
                0,
                0,
                0,
                win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE,
            )
            return True
        except Exception as exc:
            logger.debug("set_window_topmost(%s) failed: %s", hwnd, exc)
            return False

    def _get_virtual_desktop_manager(self):
        if self._vdm_ptr is not None:
            return self._vdm_ptr
        if self._vdm_init_failed or sys.platform != "win32":
            return None
        try:
            import ctypes
            import ctypes.wintypes as wt

            class _GUID(ctypes.Structure):
                _fields_ = [
                    ("Data1", wt.DWORD),
                    ("Data2", wt.WORD),
                    ("Data3", wt.WORD),
                    ("Data4", ctypes.c_ubyte * 8),
                ]

            ole32 = ctypes.windll.ole32
            try:
                ole32.CoInitialize(None)
            except Exception:
                pass
            clsid, iid = _GUID(), _GUID()
            ole32.CLSIDFromString(self._CLSID_VDM, ctypes.byref(clsid))
            ole32.CLSIDFromString(self._IID_VDM, ctypes.byref(iid))
            ptr = ctypes.c_void_p()
            hr = ole32.CoCreateInstance(
                ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(ptr)
            )
            if hr == 0 and ptr.value:
                self._vdm_ptr = ptr
                return self._vdm_ptr
            self._vdm_init_failed = True
            return None
        except Exception as exc:
            self._vdm_init_failed = True
            logger.debug("IVirtualDesktopManager unavailable (%s); degrading safely.", exc)
            return None

    def is_window_on_current_desktop(self, hwnd: int) -> bool:
        if not hwnd:
            return True
        ptr = self._get_virtual_desktop_manager()
        if ptr is None:
            return True
        try:
            import ctypes
            import ctypes.wintypes as wt

            vtable = ctypes.cast(
                ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))[0],
                ctypes.POINTER(ctypes.c_void_p),
            )
            fn = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, wt.HWND, ctypes.POINTER(wt.BOOL)
            )(vtable[3])
            on_current = wt.BOOL()
            hr = fn(ptr, wt.HWND(int(hwnd)), ctypes.byref(on_current))
            if hr != 0:
                return True
            return bool(on_current.value)
        except Exception as exc:
            logger.debug("IsWindowOnCurrentVirtualDesktop(%s) failed: %s", hwnd, exc)
            return True


class MacOSAdapter(Win32Adapter):
    """macOS implementation using osascript / System Events with AXFullScreen."""

    _FULLSCREEN_RECT = Rect(0, 0, 1920, 1080)
    _WINDOWED_RECT = Rect(100, 100, 1300, 820)

    def __init__(self) -> None:
        self._pid_to_name: dict[int, str] = {}

    def _run_osascript(self, script: str) -> tuple[bool, str]:
        try:
            res = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                timeout=2.5,
                check=False,
            )
            return res.returncode == 0, (res.stdout or "").strip()
        except Exception as exc:
            logger.debug("osascript failed: %s", exc)
            return False, ""

    def _query_ax_fullscreen(self, pid: int) -> bool | None:
        script = (
            'tell application "System Events"\n'
            f'  tell (first process whose unix id is {int(pid)})\n'
            '    get value of attribute "AXFullScreen" of window 1\n'
            "  end tell\n"
            "end tell"
        )
        ok, out = self._run_osascript(script)
        if not ok:
            return None
        val = out.lower()
        if val == "true":
            return True
        if val == "false":
            return False
        return None

    def get_current_pid(self) -> int:
        return os.getpid()

    def get_foreground_window(self) -> WindowInfo | None:
        script = (
            'tell application "System Events"\n'
            "  set p to first process whose frontmost is true\n"
            "  set appName to name of p\n"
            "  set appPid to unix id of p\n"
            "  set winTitle to appName\n"
            "  try\n"
            "    set winTitle to name of front window of p\n"
            "  end try\n"
            '  return (appPid as text) & "||" & appName & "||" & winTitle\n'
            "end tell"
        )
        ok, out = self._run_osascript(script)
        if not ok or "||" not in out:
            return None
        parts = out.split("||", 2)
        try:
            pid = int(parts[0].strip())
        except ValueError:
            return None
        app_name = parts[1].strip()
        title = parts[2].strip() if len(parts) > 2 else app_name
        self._pid_to_name[pid] = app_name
        is_fs = self._query_ax_fullscreen(pid) is True
        return WindowInfo(
            hwnd=pid,
            title=title or app_name,
            class_name=app_name,
            pid=pid,
            rect=self._FULLSCREEN_RECT if is_fs else self._WINDOWED_RECT,
            is_visible=True,
            is_minimized=False,
        )

    def enum_normal_windows(self) -> list[WindowInfo]:
        script = (
            'tell application "System Events"\n'
            "  set outLines to {}\n"
            "  repeat with p in (every process whose visible is true and background only is false)\n"
            '    set end of outLines to ((unix id of p as text) & "||" & (name of p))\n'
            "  end repeat\n"
            "  set AppleScript's text item delimiters to linefeed\n"
            "  return outLines as text\n"
            "end tell"
        )
        ok, out = self._run_osascript(script)
        if not ok or not out:
            return []
        results: list[WindowInfo] = []
        for line in out.splitlines():
            if "||" not in line:
                continue
            pid_str, name = line.split("||", 1)
            try:
                pid = int(pid_str.strip())
            except ValueError:
                continue
            app_name = name.strip()
            self._pid_to_name[pid] = app_name
            results.append(
                WindowInfo(
                    hwnd=pid,
                    title=app_name,
                    class_name=app_name,
                    pid=pid,
                    rect=self._WINDOWED_RECT,
                    is_visible=True,
                    is_minimized=False,
                )
            )
        return results

    def get_window_rect(self, hwnd: int) -> Rect | None:
        is_fs = self._query_ax_fullscreen(hwnd)
        if is_fs is True:
            return self._FULLSCREEN_RECT
        return self._WINDOWED_RECT

    def get_monitor_rect(self, hwnd: int) -> Rect | None:
        return self._FULLSCREEN_RECT

    def is_window_valid(self, hwnd: int) -> bool:
        script = (
            'tell application "System Events"\n'
            f"  return exists (first process whose unix id is {int(hwnd)})\n"
            "end tell"
        )
        ok, out = self._run_osascript(script)
        return ok and out.lower() == "true"

    def is_window_minimized(self, hwnd: int) -> bool:
        script = (
            'tell application "System Events"\n'
            f"  return visible of (first process whose unix id is {int(hwnd)})\n"
            "end tell"
        )
        ok, out = self._run_osascript(script)
        return ok and out.lower() == "false"

    def set_foreground_window(self, hwnd: int) -> bool:
        script = (
            'tell application "System Events"\n'
            f"  set frontmost of (first process whose unix id is {int(hwnd)}) to true\n"
            "end tell"
        )
        ok, _ = self._run_osascript(script)
        return ok

    def minimize_window(self, hwnd: int) -> bool:
        script = (
            'tell application "System Events"\n'
            f"  set visible of (first process whose unix id is {int(hwnd)}) to false\n"
            "end tell"
        )
        ok, _ = self._run_osascript(script)
        return ok

    def send_f11(self, hwnd: int) -> bool:
        script = (
            'tell application "System Events"\n'
            f"  tell (first process whose unix id is {int(hwnd)})\n"
            '    set cur to value of attribute "AXFullScreen" of window 1\n'
            '    set value of attribute "AXFullScreen" of window 1 to (not cur)\n'
            "  end tell\n"
            "end tell"
        )
        ok, _ = self._run_osascript(script)
        if not ok:
            logger.debug("macOS AXFullScreen toggle unavailable for pid=%s", hwnd)
        return ok

    def send_wm_close(self, hwnd: int) -> bool:
        script = (
            'tell application "System Events"\n'
            f"  tell (first process whose unix id is {int(hwnd)})\n"
            '    click (first button of window 1 whose subrole is "AXCloseButton")\n'
            "  end tell\n"
            "end tell"
        )
        ok, _ = self._run_osascript(script)
        return ok

    def set_window_topmost(self, hwnd: int) -> bool:
        return True


def apply_macos_fullscreen_overlay_behavior(widget) -> bool:
    """Allow floating pill and break overlay to appear over macOS fullscreen Spaces."""
    if sys.platform != "darwin":
        return False
    try:
        from PySide6.QtGui import QGuiApplication

        if QGuiApplication.platformName() != "cocoa":
            return False

        view_ptr = int(widget.winId())
        if view_ptr == 0:
            return False

        import AppKit
        import objc

        ns_view = objc.objc_object(c_void_p=view_ptr)
        if ns_view is None:
            return False
        ns_window = ns_view.window()
        if ns_window is None:
            return False
        behavior = (
            AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
            | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
        )
        ns_window.setCollectionBehavior_(behavior)
        return True
    except Exception as exc:
        logger.debug("macOS NSWindow collection behavior skipped: %s", exc)
        return False


def ensure_macos_accessibility(prompt: bool = True) -> bool:
    """Check macOS Accessibility permission and optionally open the native system prompt."""
    if sys.platform != "darwin":
        return True
    try:
        from PySide6.QtGui import QGuiApplication

        if QGuiApplication.platformName() != "cocoa":
            return True

        import ctypes

        app_services = ctypes.CDLL(
            "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"
        )
        core_foundation = ctypes.CDLL(
            "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
        )

        if not prompt:
            app_services.AXIsProcessTrusted.restype = ctypes.c_bool
            return bool(app_services.AXIsProcessTrusted())

        # Build CFDictionary { kAXTrustedCheckOptionPrompt: kCFBooleanTrue }
        cf_key = ctypes.c_void_p.in_dll(app_services, "kAXTrustedCheckOptionPrompt")
        cf_true = ctypes.c_void_p.in_dll(core_foundation, "kCFBooleanTrue")
        key_cb = ctypes.c_void_p.in_dll(core_foundation, "kCFTypeDictionaryKeyCallBacks")
        val_cb = ctypes.c_void_p.in_dll(core_foundation, "kCFTypeDictionaryValueCallBacks")

        core_foundation.CFDictionaryCreate.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_long,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        core_foundation.CFDictionaryCreate.restype = ctypes.c_void_p
        core_foundation.CFRelease.argtypes = [ctypes.c_void_p]

        keys = (ctypes.c_void_p * 1)(cf_key)
        vals = (ctypes.c_void_p * 1)(cf_true)
        opts = core_foundation.CFDictionaryCreate(
            None, keys, vals, 1, ctypes.byref(key_cb), ctypes.byref(val_cb)
        )
        try:
            app_services.AXIsProcessTrustedWithOptions.argtypes = [ctypes.c_void_p]
            app_services.AXIsProcessTrustedWithOptions.restype = ctypes.c_bool
            return bool(app_services.AXIsProcessTrustedWithOptions(opts))
        finally:
            if opts:
                core_foundation.CFRelease(opts)
    except Exception as exc:
        logger.debug("macOS Accessibility check skipped (%s); continuing.", exc)
        return True


def default_window_adapter() -> Win32Adapter:
    """Return the appropriate platform WindowAdapter."""
    if sys.platform == "win32":
        return PyWin32Adapter()
    if sys.platform == "darwin":
        return MacOSAdapter()
    return MockWin32Adapter(windows=[])


class MockWin32Adapter(Win32Adapter):
    """Deterministic in-memory Win32Adapter for unit tests and simulations."""

    def __init__(
        self,
        windows: list[WindowInfo] | None = None,
        foreground_hwnd: int | None = None,
        monitor_rect: Rect | None = None,
        current_pid: int = 9999,
        ignores_f11_hwnds: set[int] | None = None,
    ) -> None:
        self._windows: dict[int, WindowInfo] = {w.hwnd: w for w in (windows or [])}
        self._saved_rects: dict[int, Rect] = {w.hwnd: w.rect for w in (windows or [])}
        self.foreground_hwnd: int | None = foreground_hwnd
        self.monitor_rect: Rect = monitor_rect or Rect(0, 0, 1920, 1080)
        self._current_pid: int = current_pid
        self.ignores_f11_hwnds: set[int] = set(ignores_f11_hwnds or set())

        # Inspection counters for assertions
        self.f11_sent_count: int = 0
        self.foreground_calls: list[int] = []
        self.minimized_hwnds: list[int] = []
        self.wm_close_hwnds: list[int] = []
        self.topmost_hwnds: list[int] = []
        self.off_desktop_hwnds: set[int] = set()

    def add_window(self, info: WindowInfo) -> None:
        self._windows[info.hwnd] = info
        self._saved_rects[info.hwnd] = info.rect

    def set_window_rect(self, hwnd: int, rect: Rect) -> None:
        if hwnd in self._windows:
            self._windows[hwnd].rect = rect

    def get_current_pid(self) -> int:
        return self._current_pid

    def get_foreground_window(self) -> WindowInfo | None:
        if self.foreground_hwnd is None:
            return None
        return self._windows.get(self.foreground_hwnd)

    def enum_normal_windows(self) -> list[WindowInfo]:
        return [w for w in self._windows.values() if w.is_visible and w.title.strip()]

    def get_window_rect(self, hwnd: int) -> Rect | None:
        win = self._windows.get(hwnd)
        return win.rect if win else None

    def get_monitor_rect(self, hwnd: int) -> Rect | None:
        return self.monitor_rect if hwnd in self._windows else None

    def is_window_valid(self, hwnd: int) -> bool:
        win = self._windows.get(hwnd)
        return bool(win and win.is_visible)

    def is_window_minimized(self, hwnd: int) -> bool:
        win = self._windows.get(hwnd)
        return bool(win and win.is_minimized)

    def set_foreground_window(self, hwnd: int) -> bool:
        if hwnd not in self._windows:
            return False
        self._windows[hwnd].is_minimized = False
        self.foreground_hwnd = hwnd
        self.foreground_calls.append(hwnd)
        return True

    def minimize_window(self, hwnd: int) -> bool:
        win = self._windows.get(hwnd)
        if not win or win.is_minimized:
            return False
        win.is_minimized = True
        self.minimized_hwnds.append(hwnd)
        return True

    def send_f11(self, hwnd: int) -> bool:
        win = self._windows.get(hwnd)
        if not win:
            return False
        self.f11_sent_count += 1
        if hwnd in self.ignores_f11_hwnds:
            return True
        if win.rect.matches(self.monitor_rect):
            # Exit fullscreen back to saved windowed rect
            saved = self._saved_rects.get(hwnd, Rect(100, 100, 1400, 900))
            if saved.matches(self.monitor_rect):
                saved = Rect(100, 100, 1400, 900)
            win.rect = saved
        else:
            self._saved_rects[hwnd] = win.rect
            win.rect = self.monitor_rect
        return True

    def send_wm_close(self, hwnd: int) -> bool:
        if hwnd not in self._windows:
            return False
        self.wm_close_hwnds.append(hwnd)
        return True

    def set_window_topmost(self, hwnd: int) -> bool:
        self.topmost_hwnds.append(hwnd)
        return True

    def is_window_on_current_desktop(self, hwnd: int) -> bool:
        return hwnd not in self.off_desktop_hwnds


class WindowManager:
    """Manages active target tracking, focus fullscreen mode, and fullscreen exit detection."""

    def __init__(
        self,
        adapter: Win32Adapter | None = None,
        schedule_fn: Callable[[int, Callable[[], None]], None] | None = None,
        on_reassert_pill_topmost: Callable[[], None] | None = None,
    ) -> None:
        self.adapter: Win32Adapter = adapter or default_window_adapter()
        self._schedule_fn = schedule_fn or (lambda _ms, cb: cb())
        self.on_reassert_pill_topmost = on_reassert_pill_topmost

        self.last_active_hwnd: int | None = None
        self.last_active_title: str = ""
        self.target_hwnd: int | None = None
        self.target_entered_fullscreen: bool = False
        self._paused_off_desktop: bool = False
        self._focus_session_seq: int = 0

    def is_window_on_current_desktop(self, hwnd: int) -> bool:
        """Fail-safe virtual desktop check for any hwnd."""
        if not hwnd:
            return True
        try:
            return bool(self.adapter.is_window_on_current_desktop(hwnd))
        except Exception as exc:
            logger.debug("is_window_on_current_desktop(%s) failed: %s", hwnd, exc)
            return True

    def _is_eligible_window(self, win: WindowInfo | None) -> bool:
        if win is None or not win.is_visible or win.is_minimized:
            return False
        if not win.title.strip():
            return False
        if win.class_name in IGNORED_WINDOW_CLASSES:
            return False
        if win.pid == self.adapter.get_current_pid():
            return False
        return True

    def track_active_window(self) -> int | None:
        """Record the foreground window if it is an eligible normal application window."""
        fg = self.adapter.get_foreground_window()
        if self._is_eligible_window(fg):
            assert fg is not None
            if fg.hwnd != self.last_active_hwnd:
                logger.debug(
                    "Tracked active window: hwnd=%s title=%r class=%s pid=%s",
                    fg.hwnd,
                    fg.title,
                    fg.class_name,
                    fg.pid,
                )
            self.last_active_hwnd = fg.hwnd
            self.last_active_title = fg.title
        return self.last_active_hwnd

    def enter_focus_mode(self) -> int | None:
        """Bring target window forward, minimize others, and enter F11 fullscreen if needed."""
        try:
            return self._enter_focus_mode_impl()
        except Exception as exc:
            logger.warning("enter_focus_mode failed (%s); continuing timer.", exc)
            return None

    def _enter_focus_mode_impl(self) -> int | None:
        self.track_active_window()
        target = self.last_active_hwnd
        if target is None or not self.adapter.is_window_valid(target):
            # Fallback: pick first eligible visible normal window
            for win in self.adapter.enum_normal_windows():
                if self._is_eligible_window(win):
                    target = win.hwnd
                    self.last_active_hwnd = target
                    self.last_active_title = win.title
                    break

        self.target_hwnd = target
        self.target_entered_fullscreen = False
        self._paused_off_desktop = False
        self._focus_session_seq += 1
        seq = self._focus_session_seq

        if target is None:
            logger.info("No eligible target window found for focus mode.")
            return None

        current_pid = self.adapter.get_current_pid()
        for win in self.adapter.enum_normal_windows():
            if win.hwnd == target:
                continue
            if win.pid == current_pid or win.class_name in IGNORED_WINDOW_CLASSES:
                continue
            if not win.is_minimized:
                self.adapter.minimize_window(win.hwnd)

        self.adapter.set_foreground_window(target)
        logger.info("Focus target hwnd=%s (%r) brought to foreground.", target, self.last_active_title)

        def _after_foreground() -> None:
            if seq != self._focus_session_seq or self.target_hwnd != target:
                return
            win_rect = self.adapter.get_window_rect(target)
            mon_rect = self.adapter.get_monitor_rect(target)
            logger.debug("Pre-F11 rect check hwnd=%s win=%s mon=%s", target, win_rect, mon_rect)

            if win_rect and mon_rect and win_rect.matches(mon_rect):
                self.target_entered_fullscreen = True
                logger.info("Target hwnd=%s already matches monitor rect; skipping F11.", target)
                if self.on_reassert_pill_topmost:
                    self.on_reassert_pill_topmost()
                return

            self.adapter.send_f11(target)
            logger.info("Sent F11 to hwnd=%s to enter fullscreen.", target)

            def _verify_f11() -> None:
                if seq != self._focus_session_seq or self.target_hwnd != target:
                    return
                new_rect = self.adapter.get_window_rect(target)
                new_mon = self.adapter.get_monitor_rect(target)
                logger.debug("Post-F11 rect check hwnd=%s win=%s mon=%s", target, new_rect, new_mon)
                if new_rect and new_mon and new_rect.matches(new_mon):
                    self.target_entered_fullscreen = True
                else:
                    self.target_entered_fullscreen = False
                    logger.info(
                        "Target hwnd=%s ignored F11 (bounds unchanged/non-fullscreen); leaving as-is.",
                        target,
                    )
                if self.on_reassert_pill_topmost:
                    self.on_reassert_pill_topmost()

            self._schedule_fn(250, _verify_f11)

        self._schedule_fn(200, _after_foreground)
        return target

    def poll_focus_state(
        self,
        is_focus_active: bool,
        is_paused_out: bool,
        strict_focus: bool,
        on_manual_exit: Callable[[], None] | None = None,
        on_fullscreen_restored: Callable[[], None] | None = None,
    ) -> None:
        """Poll target window bounds and foreground status during focus/paused-out states."""
        target = self.target_hwnd
        if target is None or not self.adapter.is_window_valid(target):
            return

        # 0. Virtual desktop check: switching away to another virtual desktop pauses focus
        on_current_desktop = self.is_window_on_current_desktop(target)
        if is_focus_active and not is_paused_out and not on_current_desktop:
            self._paused_off_desktop = True
            logger.info(
                "Target hwnd=%s is off the current virtual desktop; pausing focus.",
                target,
            )
            if on_manual_exit:
                on_manual_exit()
            return

        if is_paused_out and not on_current_desktop:
            return

        # 1. Strict Window Focus enforcement (only while actively focusing, not paused)
        if strict_focus and is_focus_active and not is_paused_out:
            fg = self.adapter.get_foreground_window()
            if fg and fg.hwnd != target and fg.pid != self.adapter.get_current_pid():
                logger.info(
                    "Strict Window Focus: restoring target hwnd=%s over hwnd=%s (%r)",
                    target,
                    fg.hwnd,
                    fg.title,
                )
                self.adapter.set_foreground_window(target)
                if self.on_reassert_pill_topmost:
                    self.on_reassert_pill_topmost()

        # If paused due to virtual desktop switch with a non-fullscreen app, resume on return
        if is_paused_out and on_current_desktop and self._paused_off_desktop and not self.target_entered_fullscreen:
            self._paused_off_desktop = False
            logger.info("Target hwnd=%s returned to current virtual desktop; resuming focus.", target)
            if on_fullscreen_restored:
                on_fullscreen_restored()
            return

        # 2. Manual Fullscreen Exit detection (only if target successfully entered fullscreen)
        if not self.target_entered_fullscreen:
            return

        win_rect = self.adapter.get_window_rect(target)
        mon_rect = self.adapter.get_monitor_rect(target)
        if not win_rect or not mon_rect:
            return

        is_currently_fullscreen = (
            not self.adapter.is_window_minimized(target) and win_rect.matches(mon_rect)
        )

        if is_focus_active and not is_paused_out and not is_currently_fullscreen:
            logger.info(
                "Manual fullscreen exit detected for hwnd=%s (win=%s mon=%s).",
                target,
                win_rect,
                mon_rect,
            )
            if on_manual_exit:
                on_manual_exit()
        elif is_paused_out and is_currently_fullscreen:
            self._paused_off_desktop = False
            logger.info("Fullscreen restored for hwnd=%s; resuming focus.", target)
            if on_fullscreen_restored:
                on_fullscreen_restored()
            if self.on_reassert_pill_topmost:
                self.on_reassert_pill_topmost()

    def exit_focus_mode(self, close_target_on_end: bool = False) -> None:
        """Exit fullscreen safely (checking bounds first) and optionally send WM_CLOSE."""
        self._focus_session_seq += 1
        target = self.target_hwnd
        if target is None or not self.adapter.is_window_valid(target):
            self.target_entered_fullscreen = False
            return

        win_rect = self.adapter.get_window_rect(target)
        mon_rect = self.adapter.get_monitor_rect(target)
        was_fullscreen = bool(win_rect and mon_rect and win_rect.matches(mon_rect))

        if was_fullscreen:
            self.adapter.set_foreground_window(target)
            self.adapter.send_f11(target)
            logger.info("Sent F11 to exit fullscreen on hwnd=%s.", target)
        else:
            logger.debug("Target hwnd=%s not fullscreen on exit; skipping F11.", target)

        self.target_entered_fullscreen = False

        if close_target_on_end:
            def _close_target() -> None:
                if self.adapter.is_window_valid(target):
                    self.adapter.send_wm_close(target)
                    logger.info("Sent polite WM_CLOSE to hwnd=%s.", target)

            if was_fullscreen:
                self._schedule_fn(150, _close_target)
            else:
                _close_target()

    def reassert_topmost(self, widget_hwnd: int) -> None:
        """Ensure the floating pill stays above fullscreen applications."""
        if widget_hwnd:
            self.adapter.set_window_topmost(widget_hwnd)
