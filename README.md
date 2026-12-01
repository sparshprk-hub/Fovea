<div align="center">

# Fovea

**A 100% local-first, minimalist desktop focus timer built for deep work.**  
No accounts. No subscriptions. No cloud tracking.

[![Latest Release](https://img.shields.io/github/v/release/sparshprk-hub/Fovea?style=flat-square&color=6366f1)](https://github.com/sparshprk-hub/Fovea/releases/latest)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20(beta)-1f2937?style=flat-square)](https://github.com/sparshprk-hub/Fovea/releases)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)

[**Download Latest Release**](https://github.com/sparshprk-hub/Fovea/releases/latest) · [**Report a Bug**](https://github.com/sparshprk-hub/Fovea/issues) · [**Request a Feature**](https://github.com/sparshprk-hub/Fovea/issues)

<br />

<img src="assets/screenshots/break-curtain.png" alt="Fovea Enforced Break Curtain" width="85%" />

</div>

---

## Why Fovea?

Most focus timers live in a browser tab you immediately ignore, lock basic features behind a subscription, or let you `Alt+Tab` into distractions without caring.

**Fovea** sits quietly in your system tray until you hit `Ctrl+Alt+F`—then locks in your active window, silences distractions, tracks genuine focus time locally, and makes sure you actually take your breaks.

---

## Key Features

- **3-Tier Focus Modes**
  - **Strict:** Auto-fullscreens your active window, minimizes clutter, enables Do Not Disturb, and monitors exits—even switching Windows virtual desktops (via `IVirtualDesktopManager`) pauses the timer and logs `"Out"` time.
  - **Normal:** Auto-fullscreens your workspace and pauses when you leave.
  - **Lenient:** Pure minimalist floating timer with zero fullscreen enforcement.
- **Minimalist Floating Pill:** Translucent, draggable pill that stays out of your way and reveals controls only on hover.
- **Enforced Break Curtain:** Full-screen translucent overlay with rotating break prompts, a **+5 min Break** option, and a **Hold 3s to Skip** friction gate—plus a *Ready to Resume* wait state so it never ambushes you back into work.
- **Procedural Ambient Audio:** Built-in **brown noise**, **white noise**, and **soft rain** generated mathematically in memory (zero bloated audio files). Auto-starts when you lock in and gently fades out during breaks.
- **90-Day GitHub-Style Heatmap:** Visualizes daily focus minutes, active streaks, and your focus-to-out ratio from a local JSON store.
- **One-Click Study Receipts:** Exports a dark-mode session summary PNG directly to your clipboard so you can share daily focus logs in group chats with zero backend servers.
- **Global Hotkey (`Ctrl+Alt+F`):** Start or pause a session from anywhere without touching the system tray.

---

## Screenshots

| Active Floating Pill | Focus Analytics & 90-Day Heatmap |
| :---: | :---: |
| ![Active Floating Pill](assets/screenshots/pill-active.png) | ![Focus Analytics Heatmap](assets/screenshots/stats-heatmap.png) |

<!-- Optional: uncomment below if you add assets/screenshots/study-receipt.png
<p align="center">
  <img src="assets/screenshots/study-receipt.png" alt="Fovea Study Receipt" width="55%" />
</p>
-->

---

## Download & Install

### Windows
1. Go to [**Releases**](https://github.com/sparshprk-hub/Fovea/releases/latest) and download **`Fovea-Windows.zip`**.
2. Extract the zip folder anywhere on your PC.
3. Run **`Fovea.exe`** (it lives in your system tray—press `Ctrl+Alt+F` anytime to start).

> [!NOTE]
> **Windows SmartScreen Popup:** Because Fovea is an independent open-source release without a paid code-signing certificate, Windows Defender may show *"Windows protected your PC"* on first launch. Click **More info → Run anyway** to start the app, or audit and run it from source below.

### macOS *(Final Testing)*
1. Download **`Fovea-macOS.dmg`** from [**Releases**](https://github.com/sparshprk-hub/Fovea/releases) once available and drag **Fovea** to Applications.
2. On first launch, right-click the app → **Open** (or allow it in *System Settings → Privacy & Security*).

---

## Shortcuts

| Shortcut | Action |
| :--- | :--- |
| `Ctrl + Alt + F` *(customizable)* | Global Start / Pause focus session |
| `Ctrl + Alt + Shift + Esc` | Emergency Escape (dismisses break curtain immediately) |

---

## Run from Source

```bash
git clone [https://github.com/sparshprk-hub/Fovea.git](https://github.com/sparshprk-hub/Fovea.git)
cd Fovea

python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
python main.py