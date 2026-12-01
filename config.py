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
        return PresetConfig(
            name=str(self.name),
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


BUILTIN_PRESETS: dict[str, PresetConfig] = {
    "Pomodoro": PresetConfig(
        name="Pomodoro",
        focus_minutes=25,
        short_break_minutes=5,
        long_break_minutes=15,
        cycles_before_long_break=4,
    ),
    "Deep Work": PresetConfig(
        name="Deep Work",
        focus_minutes=50,
        short_break_minutes=10,
        long_break_minutes=20,
        cycles_before_long_break=3,
    ),
}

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

    active_preset: str = "Pomodoro"
    custom_preset: PresetConfig = field(default_factory=lambda: PresetConfig(**asdict(DEFAULT_CUSTOM_PRESET)))
    show_floating_pill: bool = True
    strict_window_focus: bool = False
    close_window_on_end: bool = False
    mute_sounds: bool = False
    pill_x: int | None = None
    pill_y: int | None = None

    def active_preset_config(self) -> PresetConfig:
        """Return the resolved PresetConfig for the currently selected preset."""
        if self.active_preset in BUILTIN_PRESETS:
            return BUILTIN_PRESETS[self.active_preset]
        if self.active_preset == "Custom":
            return self.custom_preset.clamped()
        return BUILTIN_PRESETS["Pomodoro"]

    def to_dict(self) -> dict[str, Any]:
        """Serialize configuration to a JSON-compatible dictionary."""
        custom = self.custom_preset.clamped()
        return {
            "active_preset": self.active_preset,
            "custom_preset": asdict(custom),
            "show_floating_pill": bool(self.show_floating_pill),
            "strict_window_focus": bool(self.strict_window_focus),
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

        preset_name = str(data.get("active_preset", "Pomodoro"))
        if preset_name not in (*BUILTIN_PRESETS.keys(), "Custom"):
            preset_name = "Pomodoro"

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

        return cls(
            active_preset=preset_name,
            custom_preset=custom,
            show_floating_pill=bool(data.get("show_floating_pill", True)),
            strict_window_focus=bool(data.get("strict_window_focus", False)),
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
