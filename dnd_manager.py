"""Windows Focus Assist / Do Not Disturb management with fail-safe fallback."""

from __future__ import annotations

import logging
import subprocess
import sys
from abc import ABC, abstractmethod

logger = logging.getLogger("focus_timer.dnd")

_NOTIF_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings"
_TOAST_VALUE_NAME = "NOC_GLOBAL_SETTING_TOASTS_ENABLED"


class DndBackend(ABC):
    """Abstract backend for toggling Do Not Disturb state."""

    @abstractmethod
    def enable(self) -> bool:
        """Enable DND and save prior state. Return True if applied."""

    @abstractmethod
    def restore(self) -> bool:
        """Restore prior DND state. Return True if applied."""


class MockDndBackend(DndBackend):
    """In-memory DND backend for tests and headless simulation."""

    def __init__(self, initial_enabled: bool = False) -> None:
        self.dnd_enabled: bool = initial_enabled
        self._prior_enabled: bool | None = None
        self.enable_calls: int = 0
        self.restore_calls: int = 0

    def enable(self) -> bool:
        self.enable_calls += 1
        if self._prior_enabled is None:
            self._prior_enabled = self.dnd_enabled
        self.dnd_enabled = True
        return True

    def restore(self) -> bool:
        self.restore_calls += 1
        if self._prior_enabled is not None:
            self.dnd_enabled = self._prior_enabled
            self._prior_enabled = None
        else:
            self.dnd_enabled = False
        return True


class WindowsDndBackend(DndBackend):
    """Best-effort Windows 10/11 notification suppression via HKCU registry."""

    def __init__(self) -> None:
        self._has_saved_state: bool = False
        self._prior_existed: bool = False
        self._prior_value: int = 1
        self._prior_type: int = 4  # REG_DWORD

    def enable(self) -> bool:
        if sys.platform != "win32":
            return False
        try:
            import winreg

            key = winreg.CreateKeyEx(
                winreg.HKEY_CURRENT_USER,
                _NOTIF_REG_PATH,
                0,
                winreg.KEY_READ | winreg.KEY_WRITE,
            )
            try:
                if not self._has_saved_state:
                    try:
                        val, reg_type = winreg.QueryValueEx(key, _TOAST_VALUE_NAME)
                        self._prior_existed = True
                        self._prior_value = int(val)
                        self._prior_type = int(reg_type)
                    except FileNotFoundError:
                        self._prior_existed = False
                        self._prior_value = 1
                        self._prior_type = winreg.REG_DWORD
                    self._has_saved_state = True

                winreg.SetValueEx(key, _TOAST_VALUE_NAME, 0, winreg.REG_DWORD, 0)
            finally:
                winreg.CloseKey(key)
            return True
        except Exception as exc:
            logger.warning("Failed to enable Windows DND (%s); continuing safely.", exc)
            return False

    def restore(self) -> bool:
        if sys.platform != "win32" or not self._has_saved_state:
            return False
        try:
            import winreg

            key = winreg.CreateKeyEx(
                winreg.HKEY_CURRENT_USER,
                _NOTIF_REG_PATH,
                0,
                winreg.KEY_READ | winreg.KEY_WRITE,
            )
            try:
                if self._prior_existed:
                    winreg.SetValueEx(
                        key,
                        _TOAST_VALUE_NAME,
                        0,
                        self._prior_type,
                        self._prior_value,
                    )
                else:
                    try:
                        winreg.DeleteValue(key, _TOAST_VALUE_NAME)
                    except FileNotFoundError:
                        pass
            finally:
                winreg.CloseKey(key)
            self._has_saved_state = False
            return True
        except Exception as exc:
            logger.warning("Failed to restore Windows DND (%s); continuing safely.", exc)
            return False


class MacOSDndBackend(DndBackend):
    """Best-effort macOS Focus integration via Apple Shortcuts CLI."""

    def _run_shortcut(self, name: str) -> bool:
        try:
            res = subprocess.run(
                ["shortcuts", "run", name],
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
            if res.returncode == 0:
                return True
            logger.debug(
                "macOS Shortcut %r unavailable or failed (rc=%s); continuing safely.",
                name,
                res.returncode,
            )
            return False
        except Exception as exc:
            logger.debug("macOS Shortcut %r error (%s); continuing safely.", name, exc)
            return False

    def enable(self) -> bool:
        return self._run_shortcut("Fovea On")

    def restore(self) -> bool:
        return self._run_shortcut("Fovea Off")


def default_dnd_backend() -> DndBackend:
    if sys.platform == "win32":
        return WindowsDndBackend()
    if sys.platform == "darwin":
        return MacOSDndBackend()
    return MockDndBackend()


class DndManager:
    """High-level Do Not Disturb coordinator with idempotent enable/restore."""

    def __init__(self, backend: DndBackend | None = None) -> None:
        self.backend: DndBackend = backend or default_dnd_backend()
        self.active: bool = False

    def enable_dnd(self) -> None:
        """Enable DND if not already enabled by this session."""
        if self.active:
            return
        try:
            ok = self.backend.enable()
            self.active = True
            logger.info("DND enabled (applied=%s)", ok)
        except Exception as exc:
            logger.warning("DND enable exception: %s", exc)

    def restore_dnd(self) -> None:
        """Restore prior DND state if currently active."""
        if not self.active:
            return
        try:
            ok = self.backend.restore()
            self.active = False
            logger.info("DND restored (applied=%s)", ok)
        except Exception as exc:
            self.active = False
            logger.warning("DND restore exception: %s", exc)
