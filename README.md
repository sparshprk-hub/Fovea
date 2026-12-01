# Fovea

*Fovea — One window in razor-sharp focus, everything else out of sight.*

A calm, distraction-free desktop focus timer for **Windows 10/11** and **macOS**. Click **Start Focus** from the system tray (or press `Ctrl+Alt+F` on Windows) to minimize distractions, bring your target app into fullscreen, silence notifications, and stay on track with a subtle floating capsule pill.

## Key Features
- **Minimal Floating Pill:** Translucent dark capsule (`30%` resting opacity) displaying minutes remaining and cycle count (`24m • 2/4`). Hover to reveal exact `MM:SS` and Pause/Stop controls; smoothly shifts to amber in the final 2 minutes.
- **Fullscreen Auto-Pause & Out Stopwatch:** Manually exiting fullscreen automatically pauses the countdown and tracks how long you stay out (`Paused • Out 1m`), logging away time when you return or resume.
- **Calm Full-Screen Break Overlay:** Dark overlay with rotating wellness prompts, `+5 min Break` extension, tactile `Hold 3s to Skip` button (no snooze), and `Ready to Resume` completion gating.
- **Presets & Local Stats:** Built-in **Pomodoro** (`25m / 5m / 15m × 4`) and **Deep Work** (`50m / 10m / 20m × 3`) presets plus an editable **Custom** preset, Do Not Disturb integration, synthesized sine-wave chimes, and local daily totals in the tray menu.
- **Emergency Escape:** Press `Ctrl+Alt+Shift+Esc` anytime on Windows to immediately dismiss the break overlay, exit fullscreen, restore DND, and reset to idle.

---

## Download & Run (Windows)
1. Download `Fovea-Windows.zip` from the latest GitHub Release and extract it.
2. Open the extracted `Fovea` folder and run **`Fovea.exe`**.
3. If Windows Defender SmartScreen appears on first launch, click **More info → Run anyway**.

*(Settings, stats, and logs are saved in `%APPDATA%\Fovea`.)*

---

## Download & Run (macOS)
1. Download `Fovea-macOS.dmg` from the latest GitHub Release and open it.
2. Drag **`Fovea.app`** into the **Applications** shortcut inside the installer window.
3. If macOS Gatekeeper blocks the unsigned app on first launch, run:
   ```bash
   xattr -cr /Applications/Fovea.app
   ```
4. When prompted on your first focus session, grant Accessibility permission in **System Settings → Privacy & Security → Accessibility** so Fovea can manage window focus and fullscreen state (the timer still runs gracefully if skipped).

*(Settings, stats, and logs are saved in `~/Library/Application Support/Fovea`.)*

---

## Run from Source
```bash
python -m venv .venv
# Windows:
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe main.py

# macOS:
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py
```

### Windows Shortcuts & Local `.exe` Build
```powershell
# Install Desktop and Start Menu shortcuts (Fovea.lnk via pythonw.exe)
.venv\Scripts\python.exe scripts/install_shortcuts.py

# Build standalone dist\Fovea\Fovea.exe and dist\Fovea-Windows.zip
.venv\Scripts\python.exe scripts/build_exe.py
```

### Verification Harness
Run all 3 automated gates (static checks, offscreen unit + widget tests, and headless E2E simulation):
```bash
python scripts/verify.py
```
