"""Configuration models, presets, and atomic JSON persistence."""

from __future__ import annotations

import json
import logging
import os
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger("focus_timer.config")


def is_frozen() -> bool:
    """Return True when running from a PyInstaller frozen bundle."""
    return bool(getattr(sys, "frozen", False))


def get_bundle_dir(base_dir: Path | None = None) -> Path:
    """Return the read-only bundle directory for packaged assets."""
    if is_frozen() and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS")).resolve()
    if base_dir is not None:
        return Path(base_dir).resolve()
    return Path(__file__).resolve().parent


def get_asset_path(rel_path: str | Path, base_dir: Path | None = None) -> Path:
    """Resolve an asset path inside the repo or PyInstaller _MEIPASS bundle."""
    return get_bundle_dir(base_dir) / rel_path


def get_user_data_dir(
    base_dir: Path | None = None,
    *,
    platform: str | None = None,
    frozen: bool | None = None,
    env: dict[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    """Return writable directory for config.json, stats.json, and focus_timer.log."""
    use_frozen = is_frozen() if frozen is None else frozen
    if not use_frozen:
        if base_dir is not None:
            return Path(base_dir).resolve()
        return Path(__file__).resolve().parent

    plat = sys.platform if platform is None else platform
    environ = os.environ if env is None else env
    home_dir = Path.home() if home is None else Path(home)

    if plat == "win32":
        appdata = environ.get("APPDATA")
        root = Path(appdata) if appdata else (home_dir / "AppData" / "Roaming")
        return root / "Fovea"
    if plat == "darwin":
        return home_dir / "Library" / "Application Support" / "Fovea"
    return home_dir / ".local" / "share" / "Fovea"


def ensure_user_data_dir(base_dir: Path | None = None) -> Path:
    """Ensure and return the user data directory."""
    data_dir = get_user_data_dir(base_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir

MIN_FOCUS_MINUTES = 1
MAX_FOCUS_MINUTES = 180
MIN_SHORT_BREAK_MINUTES = 1
MAX_SHORT_BREAK_MINUTES = 60
MIN_LONG_BREAK_MINUTES = 1
MAX_LONG_BREAK_MINUTES = 90
MIN_CYCLES = 1
MAX_CYCLES = 12
MIN_PILL_OPACITY = 15
MAX_PILL_OPACITY = 60

PILL_THEMES: tuple[str, ...] = ("Obsidian", "Frosted Glass", "Amber", "Minimal Text-Only")
AMBIENT_MODES: tuple[str, ...] = ("Off", "Brown Noise", "White Noise", "Soft Rain")
FOCUS_MODES: tuple[str, ...] = ("strict", "normal", "lenient")


def default_start_hotkey(platform: str | None = None) -> str:
    """Return the platform-appropriate default global Start/Pause hotkey label."""
    plat = sys.platform if platform is None else platform
    return "Cmd+Option+F" if plat == "darwin" else "Ctrl+Alt+F"


def _clamp_int(value: Any, low: int, high: int, default: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, parsed))


@dataclass
class PresetConfig:
    """Duration and cycle configuration for a focus preset."""

    name: str
    focus_minutes: int
    short_break_minutes: int
    long_break_minutes: int
    cycles_before_long_break: int

    def clamped(self) -> PresetConfig:
        """Return a copy with durations clamped within safe min/max bounds."""
        clean_name = str(self.name).strip()[:32] or "Preset"
        return PresetConfig(
            name=clean_name,
            focus_minutes=_clamp_int(self.focus_minutes, MIN_FOCUS_MINUTES, MAX_FOCUS_MINUTES, 25),
            short_break_minutes=_clamp_int(
                self.short_break_minutes, MIN_SHORT_BREAK_MINUTES, MAX_SHORT_BREAK_MINUTES, 5
            ),
            long_break_minutes=_clamp_int(
                self.long_break_minutes, MIN_LONG_BREAK_MINUTES, MAX_LONG_BREAK_MINUTES, 15
            ),
            cycles_before_long_break=_clamp_int(
                self.cycles_before_long_break, MIN_CYCLES, MAX_CYCLES, 4
            ),
        )

    def tray_label(self) -> str:
        """Format preset for display in the tray menu, e.g. 'Sprint (25 / 5)'."""
        return f"{self.name} ({self.focus_minutes} / {self.short_break_minutes})"


def default_presets() -> list[PresetConfig]:
    """Return the 3 default editable quick-start presets."""
    return [
        PresetConfig(
            name="Sprint",
            focus_minutes=25,
            short_break_minutes=5,
            long_break_minutes=15,
            cycles_before_long_break=4,
        ),
        PresetConfig(
            name="Deep Work",
            focus_minutes=50,
            short_break_minutes=10,
            long_break_minutes=20,
            cycles_before_long_break=3,
        ),
        PresetConfig(
            name="Exam Prep",
            focus_minutes=90,
            short_break_minutes=15,
            long_break_minutes=30,
            cycles_before_long_break=2,
        ),
    ]


BUILTIN_PRESETS: dict[str, PresetConfig] = {p.name: p for p in default_presets()}

DEFAULT_CUSTOM_PRESET = PresetConfig(
    name="Custom",
    focus_minutes=30,
    short_break_minutes=5,
    long_break_minutes=15,
    cycles_before_long_break=4,
)


@dataclass
class AppConfig:
    """Application settings and persisted UI state."""

    presets: list[PresetConfig] = field(default_factory=default_presets)
    active_preset_index: int = 0
    active_preset: str = "Sprint"
    custom_preset: PresetConfig = field(
        default_factory=lambda: PresetConfig(**asdict(DEFAULT_CUSTOM_PRESET))
    )
    start_hotkey: str = field(default_factory=default_start_hotkey)
    pill_theme: str = "Obsidian"
    pill_resting_opacity: int = 30
    ambient_mode: str = "Off"
    ambient_volume: int = 35
    show_floating_pill: bool = True
    focus_mode: str = "normal"
    strict_window_focus: bool = False
    close_window_on_end: bool = False
    mute_sounds: bool = False
    pill_x: int | None = None
    pill_y: int | None = None

    def active_preset_config(self) -> PresetConfig:
        """Return the resolved PresetConfig for the currently selected preset."""
        if self.active_preset == "Custom":
            return self.custom_preset.clamped()
        if 0 <= self.active_preset_index < len(self.presets):
            return self.presets[self.active_preset_index].clamped()
        for preset in self.presets:
            if preset.name == self.active_preset:
                return preset.clamped()
        return (self.presets[0] if self.presets else default_presets()[0]).clamped()

    def set_focus_mode(self, mode: str) -> None:
        """Set 3-tier focus mode ('strict', 'normal', 'lenient') and sync strict flag."""
        clean = mode if mode in FOCUS_MODES else "normal"
        self.focus_mode = clean
        self.strict_window_focus = clean == "strict"

    def effective_focus_mode(self) -> str:
        """Return normalized focus_mode respecting legacy strict_window_focus mutations."""
        mode = self.focus_mode if self.focus_mode in FOCUS_MODES else "normal"
        if self.strict_window_focus and mode != "strict":
            return "strict"
        return mode

    def to_dict(self) -> dict[str, Any]:
        """Serialize configuration to a JSON-compatible dictionary."""
        custom = self.custom_preset.clamped()
        presets_list = [p.clamped() for p in (self.presets or default_presets())[:3]]
        while len(presets_list) < 3:
            presets_list.append(default_presets()[len(presets_list)])
        mode = self.effective_focus_mode()
        return {
            "presets": [asdict(p) for p in presets_list],
            "active_preset_index": self.active_preset_index,
            "active_preset": self.active_preset,
            "custom_preset": asdict(custom),
            "start_hotkey": self.start_hotkey,
            "pill_theme": self.pill_theme,
            "pill_resting_opacity": _clamp_int(
                self.pill_resting_opacity, MIN_PILL_OPACITY, MAX_PILL_OPACITY, 30
            ),
            "ambient_mode": self.ambient_mode,
            "ambient_volume": _clamp_int(self.ambient_volume, 0, 100, 35),
            "show_floating_pill": bool(self.show_floating_pill),
            "focus_mode": mode,
            "strict_window_focus": mode == "strict",
            "close_window_on_end": bool(self.close_window_on_end),
            "mute_sounds": bool(self.mute_sounds),
            "pill_x": self.pill_x,
            "pill_y": self.pill_y,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AppConfig:
        """Deserialize configuration safely with fallback defaults."""
        if not isinstance(data, dict):
            return cls()

        defaults = default_presets()
        raw_presets = data.get("presets")
        presets: list[PresetConfig] = []
        if isinstance(raw_presets, list):
            for idx, item in enumerate(raw_presets[:3]):
                fb = defaults[idx]
                if isinstance(item, dict):
                    presets.append(
                        PresetConfig(
                            name=str(item.get("name") or fb.name).strip()[:32] or fb.name,
                            focus_minutes=_clamp_int(
                                item.get("focus_minutes"),
                                MIN_FOCUS_MINUTES,
                                MAX_FOCUS_MINUTES,
                                fb.focus_minutes,
                            ),
                            short_break_minutes=_clamp_int(
                                item.get("short_break_minutes"),
                                MIN_SHORT_BREAK_MINUTES,
                                MAX_SHORT_BREAK_MINUTES,
                                fb.short_break_minutes,
                            ),
                            long_break_minutes=_clamp_int(
                                item.get("long_break_minutes"),
                                MIN_LONG_BREAK_MINUTES,
                                MAX_LONG_BREAK_MINUTES,
                                fb.long_break_minutes,
                            ),
                            cycles_before_long_break=_clamp_int(
                                item.get("cycles_before_long_break"),
                                MIN_CYCLES,
                                MAX_CYCLES,
                                fb.cycles_before_long_break,
                            ),
                        )
                    )
        while len(presets) < 3:
            presets.append(defaults[len(presets)])

        raw_custom = data.get("custom_preset", {})
        if not isinstance(raw_custom, dict):
            raw_custom = {}

        custom = PresetConfig(
            name="Custom",
            focus_minutes=_clamp_int(
                raw_custom.get("focus_minutes"),
                MIN_FOCUS_MINUTES,
                MAX_FOCUS_MINUTES,
                DEFAULT_CUSTOM_PRESET.focus_minutes,
            ),
            short_break_minutes=_clamp_int(
                raw_custom.get("short_break_minutes"),
                MIN_SHORT_BREAK_MINUTES,
                MAX_SHORT_BREAK_MINUTES,
                DEFAULT_CUSTOM_PRESET.short_break_minutes,
            ),
            long_break_minutes=_clamp_int(
                raw_custom.get("long_break_minutes"),
                MIN_LONG_BREAK_MINUTES,
                MAX_LONG_BREAK_MINUTES,
                DEFAULT_CUSTOM_PRESET.long_break_minutes,
            ),
            cycles_before_long_break=_clamp_int(
                raw_custom.get("cycles_before_long_break"),
                MIN_CYCLES,
                MAX_CYCLES,
                DEFAULT_CUSTOM_PRESET.cycles_before_long_break,
            ),
        )

        # Resolve active_preset and active_preset_index cleanly (including legacy "Pomodoro")
        raw_name = str(data.get("active_preset", presets[0].name))
        if raw_name == "Pomodoro":
            raw_name = presets[0].name
        raw_idx = data.get("active_preset_index")
        if raw_name == "Custom":
            active_idx = -1
            preset_name = "Custom"
        else:
            matched_idx = next(
                (i for i, p in enumerate(presets) if p.name == raw_name),
                None,
            )
            if matched_idx is not None:
                active_idx = matched_idx
                preset_name = presets[matched_idx].name
            elif isinstance(raw_idx, int) and 0 <= raw_idx < len(presets):
                active_idx = raw_idx
                preset_name = presets[raw_idx].name
            else:
                active_idx = 0
                preset_name = presets[0].name

        raw_hotkey = str(data.get("start_hotkey") or "").strip()
        start_hotkey = raw_hotkey if raw_hotkey else default_start_hotkey()

        pill_theme = str(data.get("pill_theme", "Obsidian"))
        if pill_theme not in PILL_THEMES:
            pill_theme = "Obsidian"

        ambient_mode = str(data.get("ambient_mode", "Off"))
        if ambient_mode not in AMBIENT_MODES:
            ambient_mode = "Off"

        pill_x_raw = data.get("pill_x")
        pill_y_raw = data.get("pill_y")
        try:
            pill_x = int(pill_x_raw) if pill_x_raw is not None else None
        except (TypeError, ValueError):
            pill_x = None
        try:
            pill_y = int(pill_y_raw) if pill_y_raw is not None else None
        except (TypeError, ValueError):
            pill_y = None

        raw_mode = str(data.get("focus_mode", "")).strip().lower()
        legacy_strict = bool(data.get("strict_window_focus", False))
        if raw_mode in FOCUS_MODES:
            focus_mode = raw_mode
        elif legacy_strict:
            focus_mode = "strict"
        else:
            focus_mode = "normal"

        return cls(
            presets=presets,
            active_preset_index=active_idx,
            active_preset=preset_name,
            custom_preset=custom,
            start_hotkey=start_hotkey,
            pill_theme=pill_theme,
            pill_resting_opacity=_clamp_int(
                data.get("pill_resting_opacity"), MIN_PILL_OPACITY, MAX_PILL_OPACITY, 30
            ),
            ambient_mode=ambient_mode,
            ambient_volume=_clamp_int(data.get("ambient_volume"), 0, 100, 35),
            show_floating_pill=bool(data.get("show_floating_pill", True)),
            focus_mode=focus_mode,
            strict_window_focus=(focus_mode == "strict"),
            close_window_on_end=bool(data.get("close_window_on_end", False)),
            mute_sounds=bool(data.get("mute_sounds", False)),
            pill_x=pill_x,
            pill_y=pill_y,
        )


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    """Write JSON atomically via a temporary file in the same directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


class ConfigManager:
    """Loads and atomically saves AppConfig to config.json."""

    def __init__(self, path: Path | str = "config.json") -> None:
        self.path = Path(path)

    def load(self) -> AppConfig:
        """Load config from disk, recovering gracefully from missing or corrupt JSON."""
        if not self.path.exists():
            return AppConfig()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            return AppConfig.from_dict(raw)
        except (OSError, json.JSONDecodeError, ValueError, TypeError) as exc:
            logger.warning("Failed to parse %s (%s); using default config.", self.path, exc)
            return AppConfig()

    def save(self, config: AppConfig) -> None:
        """Atomically persist config to disk."""
        atomic_write_json(self.path, config.to_dict())
