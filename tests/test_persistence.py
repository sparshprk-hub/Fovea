"""Tests for ConfigManager, StatsStore, DndManager, and SoundEngine."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
import plistlib
import subprocess
import sys

from config import (
    BUILTIN_PRESETS,
    AppConfig,
    ConfigManager,
    PresetConfig,
    get_bundle_dir,
    get_user_data_dir,
)
from dnd_manager import DndManager, MacOSDndBackend, MockDndBackend
from shortcut_manager import build_macos_launch_agent_plist
from sound_engine import MacOSSoundBackend, NullSoundBackend, SoundEngine
from stats_store import StatsStore


def test_config_defaults_presets_and_pill_coordinates(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    mgr = ConfigManager(cfg_path)

    cfg = mgr.load()
    assert cfg.active_preset == "Pomodoro"
    assert BUILTIN_PRESETS["Pomodoro"].focus_minutes == 25
    assert BUILTIN_PRESETS["Deep Work"].focus_minutes == 50
    assert cfg.close_window_on_end is False
    assert cfg.strict_window_focus is False

    cfg.active_preset = "Custom"
    cfg.custom_preset = PresetConfig("Custom", focus_minutes=999, short_break_minutes=0, long_break_minutes=20, cycles_before_long_break=3)
    cfg.pill_x = 420
    cfg.pill_y = 24
    cfg.strict_window_focus = True
    cfg.close_window_on_end = True
    cfg.mute_sounds = True
    mgr.save(cfg)

    reloaded = mgr.load()
    assert reloaded.active_preset == "Custom"
    assert reloaded.custom_preset.focus_minutes == 180  # clamped max
    assert reloaded.custom_preset.short_break_minutes == 1  # clamped min
    assert reloaded.pill_x == 420
    assert reloaded.pill_y == 24
    assert reloaded.strict_window_focus is True
    assert reloaded.close_window_on_end is True
    assert reloaded.mute_sounds is True


def test_config_corrupt_json_recovery(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text("{corrupt json!!!", encoding="utf-8")
    mgr = ConfigManager(cfg_path)
    cfg = mgr.load()
    assert cfg.active_preset == "Pomodoro"
    assert cfg.show_floating_pill is True


def test_stats_store_daily_aggregation_and_corrupt_recovery(tmp_path: Path) -> None:
    stats_path = tmp_path / "stats.json"
    store = StatsStore(stats_path)

    today = date.today()
    yesterday = today - timedelta(days=1)

    store.record_completed_session(25 * 60, target_date=today)
    store.record_completed_session(25 * 60, target_date=today)
    store.record_completed_session(25 * 60, target_date=today)
    store.record_out_of_fullscreen(125, target_date=today)
    store.record_skipped_break(target_date=today)
    store.record_completed_session(50 * 60, target_date=yesterday)

    summary = store.get_today_summary()
    assert summary.sessions == 3
    assert summary.focus_minutes == 75
    assert summary.out_minutes == 2
    assert summary.skipped_breaks == 1
    assert store.format_tray_summary() == "Today: 3 sessions \u2022 1h 15m \u2022 Out: 2m"

    # Reload from disk
    reloaded = StatsStore(stats_path)
    assert reloaded.get_today_summary().focus_seconds == 75 * 60
    assert reloaded.get_summary(yesterday).sessions == 1

    # Corrupt JSON recovery
    stats_path.write_text("not valid json [", encoding="utf-8")
    recovered = StatsStore(stats_path)
    assert recovered.get_today_summary().sessions == 0


def test_dnd_manager_and_sound_engine_mute() -> None:
    backend = MockDndBackend(initial_enabled=False)
    dnd = DndManager(backend=backend)

    dnd.enable_dnd()
    dnd.enable_dnd()  # idempotent
    assert backend.dnd_enabled is True
    assert backend.enable_calls == 1

    dnd.restore_dnd()
    assert backend.dnd_enabled is False
    assert backend.restore_calls == 1

    sound_backend = NullSoundBackend()
    sound = SoundEngine(backend=sound_backend, muted=False)
    sound.play_focus_start()
    sound.play_break_ready()
    assert sound_backend.played_cues == ["focus_start", "break_ready"]

    sound.set_muted(True)
    sound.play_break_start()
    assert sound_backend.played_cues == ["focus_start", "break_ready"]


def test_macos_dnd_and_sound_backends_are_fail_safe(monkeypatch) -> None:
    def failing_run(*_args, **_kwargs):
        raise FileNotFoundError("shortcuts CLI not found")

    monkeypatch.setattr(subprocess, "run", failing_run)
    dnd = DndManager(backend=MacOSDndBackend())
    dnd.enable_dnd()
    dnd.restore_dnd()

    spawned: list[list[str]] = []

    def fake_popen(cmd, **_kwargs):
        spawned.append(cmd)
        return None

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    sound = SoundEngine(backend=MacOSSoundBackend(), muted=False)
    sound.play_focus_start()
    assert len(spawned) == 1
    assert spawned[0][0] == "afplay"


def test_frozen_path_resolution_win32_and_darwin(monkeypatch, tmp_path: Path) -> None:
    home = tmp_path / "home"

    # Unfrozen keeps base_dir
    assert get_user_data_dir(tmp_path, frozen=False) == tmp_path.resolve()

    # Frozen Windows -> %APPDATA%\Fovea
    win_dir = get_user_data_dir(
        tmp_path,
        platform="win32",
        frozen=True,
        env={"APPDATA": str(tmp_path / "AppData" / "Roaming")},
        home=home,
    )
    assert win_dir == tmp_path / "AppData" / "Roaming" / "Fovea"

    # Frozen macOS -> ~/Library/Application Support/Fovea
    mac_dir = get_user_data_dir(
        tmp_path,
        platform="darwin",
        frozen=True,
        env={},
        home=home,
    )
    assert mac_dir == home / "Library" / "Application Support" / "Fovea"

    # Frozen _MEIPASS asset resolution
    meipass = tmp_path / "meipass"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(meipass), raising=False)
    assert get_bundle_dir(tmp_path) == meipass.resolve()

    # macOS LaunchAgent plist generation (frozen & unfrozen)
    frozen_plist = plistlib.loads(
        build_macos_launch_agent_plist(tmp_path, frozen=True, executable=tmp_path / "Fovea")
    )
    assert frozen_plist["Label"] == "com.fovea.app"
    assert frozen_plist["ProgramArguments"] == [str((tmp_path / "Fovea").resolve())]
    assert frozen_plist["RunAtLoad"] is True

    script_plist = plistlib.loads(
        build_macos_launch_agent_plist(tmp_path, frozen=False, executable=tmp_path / "python3")
    )
    assert script_plist["ProgramArguments"] == [
        str((tmp_path / "python3").resolve()),
        str((tmp_path / "main.py").resolve()),
    ]
