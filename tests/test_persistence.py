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
from stats_manager import (
    build_90_day_heatmap,
    build_receipt_data,
    compute_current_streak,
    compute_focus_out_ratio,
    intensity_level,
)
from stats_store import StatsStore


def test_config_defaults_presets_and_pill_coordinates(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    mgr = ConfigManager(cfg_path)

    cfg = mgr.load()
    assert cfg.active_preset == "Sprint"
    assert cfg.active_preset_index == 0
    assert [p.name for p in cfg.presets] == ["Sprint", "Deep Work", "Exam Prep"]
    assert BUILTIN_PRESETS["Sprint"].focus_minutes == 25
    assert BUILTIN_PRESETS["Deep Work"].focus_minutes == 50
    assert BUILTIN_PRESETS["Exam Prep"].focus_minutes == 90
    assert cfg.pill_theme == "Obsidian"
    assert cfg.pill_resting_opacity == 30
    assert cfg.ambient_mode == "Off"
    assert cfg.focus_mode == "normal"
    assert cfg.close_window_on_end is False
    assert cfg.strict_window_focus is False

    # Edit preset #2 and switch to it + configure pill theme, opacity, hotkey, ambient
    cfg.presets[1] = PresetConfig("Thesis", focus_minutes=60, short_break_minutes=12, long_break_minutes=25, cycles_before_long_break=3)
    cfg.active_preset_index = 1
    cfg.active_preset = "Thesis"
    cfg.pill_theme = "Frosted Glass"
    cfg.pill_resting_opacity = 45
    cfg.start_hotkey = "Ctrl+Shift+F"
    cfg.ambient_mode = "Brown Noise"
    cfg.ambient_volume = 60
    cfg.pill_x = 420
    cfg.pill_y = 24
    cfg.strict_window_focus = True
    cfg.close_window_on_end = True
    cfg.mute_sounds = True
    mgr.save(cfg)

    reloaded = mgr.load()
    assert reloaded.active_preset == "Thesis"
    assert reloaded.active_preset_index == 1
    assert reloaded.active_preset_config().focus_minutes == 60
    assert reloaded.active_preset_config().short_break_minutes == 12
    assert reloaded.pill_theme == "Frosted Glass"
    assert reloaded.pill_resting_opacity == 45
    assert reloaded.start_hotkey == "Ctrl+Shift+F"
    assert reloaded.ambient_mode == "Brown Noise"
    assert reloaded.ambient_volume == 60
    assert reloaded.pill_x == 420
    assert reloaded.pill_y == 24
    assert reloaded.strict_window_focus is True
    assert reloaded.focus_mode == "strict"
    assert reloaded.close_window_on_end is True
    assert reloaded.mute_sounds is True

    # Explicit lenient mode persists cleanly
    reloaded.set_focus_mode("lenient")
    mgr.save(reloaded)
    lenient_cfg = mgr.load()
    assert lenient_cfg.focus_mode == "lenient"
    assert lenient_cfg.strict_window_focus is False


def test_config_corrupt_json_recovery(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text("{corrupt json!!!", encoding="utf-8")
    mgr = ConfigManager(cfg_path)
    cfg = mgr.load()
    assert cfg.active_preset == "Sprint"
    assert cfg.show_floating_pill is True


def test_90_day_heatmap_streak_and_ratio_aggregation(tmp_path: Path) -> None:
    store = StatsStore(tmp_path / "stats.json")
    today = date(2026, 12, 1)

    store.record_completed_session(130 * 60, target_date=today)
    store.record_out_of_fullscreen(10 * 60, target_date=today)
    store.record_completed_session(45 * 60, target_date=today - timedelta(days=1))
    store.record_completed_session(15 * 60, target_date=today - timedelta(days=2))
    # Day -3 is empty -> breaks streak at 3
    store.record_completed_session(75 * 60, target_date=today - timedelta(days=4))

    assert intensity_level(0) == 0
    assert intensity_level(15) == 1
    assert intensity_level(45) == 2
    assert intensity_level(75) == 3
    assert intensity_level(130) == 4

    heatmap = build_90_day_heatmap(store, today=today)
    assert len(heatmap) == 90
    assert heatmap[0].day == today - timedelta(days=89)
    assert heatmap[-1].day == today
    assert heatmap[-1].level == 4
    assert heatmap[-2].level == 2
    assert heatmap[-3].level == 1
    assert heatmap[-4].level == 0
    assert heatmap[-5].level == 3

    assert compute_current_streak(store, today=today) == 3
    pct, label = compute_focus_out_ratio(store, target_date=today)
    assert round(pct) == 93
    assert label == "93% Focus"

    receipt = build_receipt_data(store, target_date=today)
    assert receipt.completed_sessions == 1
    assert receipt.total_focus_seconds == 130 * 60
    assert receipt.out_seconds == 10 * 60
    assert receipt.current_streak == 3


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
