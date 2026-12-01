# CLAUDE.md — Fovea Project Memory

## Overview
Cross-platform lightweight desktop focus timer (**Fovea**) for Windows 10/11 and macOS built with Python 3.12, PySide6, and platform-isolated OS adapters (`pywin32` on Windows, `osascript` / `pyobjc-framework-Cocoa` on macOS).

## Module Boundaries
- `timer_engine.py`: Pure state machine (`Idle`, `Focus`, `PausedManual`, `PausedOutOfFullscreen`, `ShortBreak`, `LongBreak`, `BreakReady`). No Qt or OS dependencies.
- `window_manager.py`: Focus window tracking, fullscreen entry/exit with bounds comparison, strict focus enforcement, and polite close. All `pywin32` calls are strictly isolated inside `PyWin32Adapter`; all `AppKit`/`objc` calls are strictly isolated inside `apply_macos_fullscreen_overlay_behavior`; `MacOSAdapter` drives `osascript` / `System Events`.
- `dnd_manager.py`: Windows Focus Assist (`WindowsDndBackend`) and macOS Shortcuts (`MacOSDndBackend`) toggle/restore, wrapped in `try/except` with fail-safe logging.
- `sound_engine.py`: Pure-Python harmonic sine-wave chime synthesis (`winsound` on `win32`, `afplay` on `darwin`), respecting mute state.
- `shortcut_manager.py`: Multi-size `.ico` export (`assets/fovea.ico`), Windows `.lnk` shortcuts (`Fovea.lnk` via `WScript.Shell`), and macOS `LaunchAgents` (`com.fovea.app.plist`) auto-start.
- `config.py`: Presets (`Pomodoro`, `Deep Work`, `Custom`), frozen-safe user data/bundle path resolution (`%APPDATA%\Fovea` on Windows, `~/Library/Application Support/Fovea` on macOS), and atomic JSON persistence (`config.json`).
- `stats_store.py`: Atomic JSON persistence (`stats.json`) for completed sessions, focus time, skipped breaks, and out-of-fullscreen seconds.
- `ui_theme.py`: Dark obsidian palette tokens, typography helpers, and shared QSS stylesheet.
- `ui_pill.py`: Frameless topmost floating capsule (`FloatingPill`) with resting/hover animations, final-2m amber cue, out-of-fullscreen indicator, and macOS Space/fullscreen auxiliary behavior.
- `ui_break.py`: Full-screen break overlay (`BreakOverlay`) with rotating wellness prompts, `+5 min Break`, 60fps `Hold 3s to Skip` button, `Ready to Resume` transition, and macOS Space/fullscreen auxiliary behavior.
- `ui_settings.py`: Dark-themed settings dialog (`SettingsDialog`) with duration validation.
- `main.py`: Application bootstrap, `--debug` logging, `SetCurrentProcessExplicitAppUserModelID("Sparsh.Fovea.App")` (guarded), `QLocalServer`/`QLocalSocket` single-instance lock, `QSystemTrayIcon`, global hotkeys (guarded on `win32`), and event wiring.
- `scripts/build_exe.py`: Builds `dist/Fovea/Fovea.exe` and `dist/Fovea-Windows.zip` with PyInstaller.
- `.github/workflows/release.yml`: Tag-triggered (`v*`) CI workflow building and releasing `Fovea-Windows.zip` and `Fovea-macOS.dmg`.

## Strict Engineering Guardrails
1. **Never block the Qt event loop:** Use `QTimer.singleShot` (or injected scheduler in `WindowManager`), never `time.sleep()` in application/UI modules.
2. **Prevent double-toggles:** Always compare target rect / `AXFullScreen` state before toggling fullscreen on enter or exit.
3. **Keep overlays above fullscreen apps:** Re-assert `pill.raise_()` + `HWND_TOPMOST` on Windows, and `NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary` on macOS.
4. **Ignore system and self windows:** Exclude `Shell_TrayWnd`, `Progman`, `WorkerW`, and the current process PID.
5. **Fail-safe DND, Hotkeys & OS APIs:** Wrap Windows/macOS OS integrations and `ctypes.windll` calls behind platform guards and `try/except`.
6. **OS Adapter Isolation:** Never import `win32gui`/`win32api`/`win32con`/`win32process` outside `PyWin32Adapter` or `AppKit`/`objc` outside `apply_macos_fullscreen_overlay_behavior` in `window_manager.py`.

## Verification & Build Commands
```powershell
.venv\Scripts\python.exe scripts/verify.py
.venv\Scripts\python.exe scripts/build_exe.py
```
