# Fovea

*Fovea — One window in razor-sharp focus, everything else out of sight.*

A calm, distraction-free desktop focus timer for **Windows 10/11** and **macOS**. Click **Start Focus** from the system tray (or press `Ctrl+Alt+F` on Windows) to minimize distractions, bring your target app into fullscreen, silence notifications, and stay on track with a subtle floating capsule pill.

## Key Features
- **Global Quick-Start Hotkey:** Launch or pause focus from anywhere (`Ctrl+Alt+F` on Windows, `Cmd+Option+F` on macOS — customizable in Settings and surfaced in the tray menu and pill).
- **Minimal Floating Pill:** Translucent capsule with 4 themes (**Obsidian**, **Frosted Glass**, **Amber**, **Minimal Text-Only**), adjustable resting opacity (`15%–60%`), soft shadow, and `150ms` hover reveal.
- **Fullscreen & Virtual Desktop Watchdog:** Auto-pauses if you exit fullscreen or switch virtual desktops, counting away time (`Paused • Out 1m`) until you return.
- **Calm Break Curtain:** Radial-vignette overlay with tabular numerals, rotating wellness prompts, `+5 min Break` extension, tactile amber `Hold 3s to Skip`, and `Ready to Resume` gating.
- **3 Editable Quick-Start Presets:** `Sprint (25 / 5)`, `Deep Work (50 / 10)`, and `Exam Prep (90 / 15)` (editable in Settings) plus an ad-hoc **Custom Timer...**.
- **Built-In Ambient Soundscapes:** Procedural in-memory **Brown Noise**, **White Noise**, and **Soft Rain** loops with smooth fades and zero external audio bloat.
- **Stats Window & Study Receipt:** 90-day GitHub-style contribution heatmap, streak & focus-to-out ratio cards, and one-click **Copy Study Receipt** PNG card to clipboard.
- **Emergency Escape:** Press `Ctrl+Alt+Shift+Esc` anytime on Windows to dismiss the break overlay, exit fullscreen, restore DND, and reset to idle.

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
