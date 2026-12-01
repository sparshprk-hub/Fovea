"""Deterministic 3-gate verification harness for Focus Timer."""

from __future__ import annotations

import ast
import json
import logging
import os
import py_compile
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_WIN32_MODULES = {"win32gui", "win32api", "win32con", "win32process"}
FORBIDDEN_MACOS_MODULES = {"AppKit", "objc"}
APP_MODULES = {
    "main.py",
    "timer_engine.py",
    "window_manager.py",
    "dnd_manager.py",
    "sound_engine.py",
    "audio_engine.py",
    "shortcut_manager.py",
    "config.py",
    "stats_store.py",
    "stats_manager.py",
    "ui_theme.py",
    "ui_pill.py",
    "ui_break.py",
    "ui_settings.py",
    "ui_stats.py",
}


def _iter_python_files() -> list[Path]:
    files: list[Path] = []
    for path in ROOT.rglob("*.py"):
        parts = set(path.relative_to(ROOT).parts)
        if parts & {".venv", "__pycache__", ".pytest_cache", "build", "dist"}:
            continue
        files.append(path)
    return sorted(files)


def _check_time_sleep(tree: ast.AST, rel_path: str) -> list[str]:
    errors: list[str] = []
    sleep_aliases: set[str] = set()
    time_aliases: set[str] = {"time"}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "time":
                    time_aliases.add(alias.asname or "time")
        elif isinstance(node, ast.ImportFrom) and node.module == "time":
            for alias in node.names:
                if alias.name == "sleep":
                    sleep_aliases.add(alias.asname or "sleep")

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "sleep":
                if isinstance(func.value, ast.Name) and func.value.id in time_aliases:
                    errors.append(f"{rel_path}:{node.lineno}: forbidden time.sleep() call")
            elif isinstance(func, ast.Name) and func.id in sleep_aliases:
                errors.append(f"{rel_path}:{node.lineno}: forbidden sleep() call")
    return errors


def _check_os_imports(tree: ast.AST, rel_path: str) -> list[str]:
    errors: list[str] = []
    if rel_path == "scripts/verify.py":
        return errors

    forbidden_all = FORBIDDEN_WIN32_MODULES | FORBIDDEN_MACOS_MODULES

    if rel_path != "window_manager.py":
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in forbidden_all:
                        errors.append(
                            f"{rel_path}:{node.lineno}: OS import '{alias.name}' outside window_manager adapter"
                        )
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                if top in forbidden_all:
                    errors.append(
                        f"{rel_path}:{node.lineno}: OS import '{node.module}' outside window_manager adapter"
                    )
        return errors

    # Inside window_manager.py: win32 imports must live inside PyWin32Adapter,
    # and AppKit/objc imports must live inside MacOSAdapter or apply_macos_fullscreen_overlay_behavior.
    win32_lines: set[int] = set()
    macos_lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "PyWin32Adapter":
            win32_lines.update(range(node.lineno, getattr(node, "end_lineno", node.lineno) + 1))
        elif (
            isinstance(node, (ast.ClassDef, ast.FunctionDef))
            and node.name in {"MacOSAdapter", "apply_macos_fullscreen_overlay_behavior"}
        ):
            macos_lines.update(range(node.lineno, getattr(node, "end_lineno", node.lineno) + 1))

    for node in ast.walk(tree):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module.split(".")[0]]
        if any(n in FORBIDDEN_WIN32_MODULES for n in names) and node.lineno not in win32_lines:
            errors.append(
                f"{rel_path}:{node.lineno}: unguarded win32 import outside PyWin32Adapter"
            )
        if any(n in FORBIDDEN_MACOS_MODULES for n in names) and node.lineno not in macos_lines:
            errors.append(
                f"{rel_path}:{node.lineno}: unguarded macOS import outside macOS adapter/helper"
            )
    return errors


def run_gate_1() -> bool:
    print("=== Gate 1: Syntax & Static Check ===")
    py_files = _iter_python_files()
    if not py_files:
        print("FAIL: No Python files found.")
        return False

    errors: list[str] = []
    for path in py_files:
        rel_path = path.relative_to(ROOT).as_posix()
        try:
            py_compile.compile(str(path), doraise=True)
        except py_compile.PyCompileError as exc:
            errors.append(f"{rel_path}: syntax error: {exc}")
            continue

        source = path.read_text(encoding="utf-8")
        try:
            tree = ast.parse(source, filename=rel_path)
        except SyntaxError as exc:
            errors.append(f"{rel_path}: AST parse error: {exc}")
            continue

        if rel_path in APP_MODULES:
            errors.extend(_check_time_sleep(tree, rel_path))
        errors.extend(_check_os_imports(tree, rel_path))

    if errors:
        for err in errors:
            print(f"  ERROR: {err}")
        print(f"Gate 1 FAILED ({len(errors)} issue(s)).")
        return False

    print(f"Gate 1 PASSED ({len(py_files)} files compiled and checked).")
    return True


def run_gate_2() -> bool:
    print("\n=== Gate 2: Unit & Offscreen UI Tests ===")
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    cmd = [sys.executable, "-m", "pytest", "-v", "-W", "error", "--tb=short"]
    result = subprocess.run(
        cmd,
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    print(result.stdout)
    if result.stderr:
        print(result.stderr)
    if result.returncode != 0:
        print(f"Gate 2 FAILED (exit code {result.returncode}).")
        return False
    print("Gate 2 PASSED (zero failures, zero warnings).")
    return True


def run_gate_3() -> bool:
    print("\n=== Gate 3: Accelerated End-to-End Simulation ===")
    sys.path.insert(0, str(ROOT))

    from config import AppConfig, ConfigManager, PresetConfig
    from dnd_manager import DndManager, MockDndBackend
    from sound_engine import NullSoundBackend, SoundEngine
    from stats_store import StatsStore
    from timer_engine import TimerEngine, TimerState
    from window_manager import MockWin32Adapter, Rect, WindowInfo, WindowManager

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp = Path(tmp_dir)
        config_path = tmp / "config.json"
        stats_path = tmp / "stats.json"
        log_path = tmp / "focus_timer.log"

        # Configure file logging for validation
        sim_logger = logging.getLogger("focus_timer")
        sim_logger.setLevel(logging.DEBUG)
        sim_logger.handlers.clear()
        fh = logging.FileHandler(log_path, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
        sim_logger.addHandler(fh)

        try:
            cfg_mgr = ConfigManager(config_path)
            cfg = cfg_mgr.load()
            cfg.active_preset = "Custom"
            cfg.custom_preset = PresetConfig(
                name="Custom",
                focus_minutes=5,
                short_break_minutes=2,
                long_break_minutes=3,
                cycles_before_long_break=2,
            )
            cfg.pill_x = 120
            cfg.pill_y = 48
            cfg_mgr.save(cfg)

            stats = StatsStore(stats_path)
            dnd_backend = MockDndBackend()
            dnd = DndManager(backend=dnd_backend)
            sound = SoundEngine(backend=NullSoundBackend())

            monitor_rect = Rect(0, 0, 1920, 1080)
            chrome_win = WindowInfo(
                hwnd=101,
                title="NotebookLM - Google Chrome",
                class_name="Chrome_WidgetWin_1",
                pid=4001,
                rect=Rect(100, 100, 1500, 900),
                is_visible=True,
                is_minimized=False,
            )
            bg_win = WindowInfo(
                hwnd=102,
                title="Explorer",
                class_name="CabinetWClass",
                pid=4002,
                rect=Rect(200, 200, 1000, 800),
                is_visible=True,
                is_minimized=False,
            )
            adapter = MockWin32Adapter(
                windows=[chrome_win, bg_win],
                foreground_hwnd=101,
                monitor_rect=monitor_rect,
                current_pid=9999,
            )

            # Synchronous scheduler for deterministic simulation
            def sync_schedule(_ms: int, cb) -> None:
                cb()

            pill_reassert_count = 0

            def on_reassert() -> None:
                nonlocal pill_reassert_count
                pill_reassert_count += 1

            wm = WindowManager(
                adapter=adapter,
                schedule_fn=sync_schedule,
                on_reassert_pill_topmost=on_reassert,
            )

            engine = TimerEngine(cfg.active_preset_config())
            events: list[str] = []

            engine.on_final_two_minutes = lambda: events.append("final_2m_warning")
            engine.on_out_of_fullscreen_logged = lambda secs: (
                stats.record_out_of_fullscreen(secs),
                events.append(f"out_logged:{secs}"),
            )
            engine.on_focus_completed = lambda secs: (
                stats.record_completed_session(secs),
                events.append(f"focus_done:{secs}"),
            )
            engine.on_break_skipped = lambda: (
                stats.record_skipped_break(),
                events.append("break_skipped"),
            )
            engine.on_break_finished = lambda: (
                sound.play_break_ready(),
                events.append("break_ready"),
            )

            # 1. Idle -> Focus
            assert engine.state == TimerState.IDLE
            wm.track_active_window()
            wm.enter_focus_mode()
            dnd.enable_dnd()
            engine.start_focus()
            sound.play_focus_start()
            assert engine.state == TimerState.FOCUS
            assert adapter.is_window_minimized(102)
            assert adapter.f11_sent_count == 1
            assert pill_reassert_count >= 1
            assert dnd_backend.dnd_enabled is True

            # 2. Manual Fullscreen Exit -> Out Stopwatch -> Resume
            adapter.set_window_rect(101, Rect(100, 100, 1500, 900))
            wm.poll_focus_state(
                is_focus_active=True,
                is_paused_out=False,
                strict_focus=False,
                on_manual_exit=engine.on_fullscreen_exited,
                on_fullscreen_restored=engine.on_fullscreen_restored,
            )
            dnd.restore_dnd()
            assert engine.state == TimerState.PAUSED_OUT_OF_FULLSCREEN
            assert dnd_backend.dnd_enabled is False

            for _ in range(65):
                engine.tick(1)
            assert engine.current_out_seconds == 65

            # Re-enter fullscreen & resume
            adapter.set_window_rect(101, monitor_rect)
            wm.poll_focus_state(
                is_focus_active=False,
                is_paused_out=True,
                strict_focus=False,
                on_manual_exit=engine.on_fullscreen_exited,
                on_fullscreen_restored=engine.on_fullscreen_restored,
            )
            dnd.enable_dnd()
            assert engine.state == TimerState.FOCUS
            assert "out_logged:65" in events

            # 3. Advance to Final 2m Warning (5m = 300s -> 180 ticks to hit 120s)
            for _ in range(180):
                engine.tick(1)
            assert engine.remaining_seconds == 120
            assert engine.is_final_two_minutes is True
            assert "final_2m_warning" in events

            # 4. Complete Cycle 1 -> Short Break
            for _ in range(120):
                engine.tick(1)
            assert engine.state == TimerState.SHORT_BREAK
            wm.exit_focus_mode(close_target_on_end=False)
            dnd.restore_dnd()
            sound.play_break_start()
            assert adapter.get_window_rect(101) != monitor_rect

            # 5. +5m Extend
            before_extend = engine.remaining_seconds
            engine.extend_break(5)
            assert engine.remaining_seconds == before_extend + 300

            # 6. Hold 3s Skip -> Ready to Resume
            engine.skip_break()
            assert engine.state == TimerState.BREAK_READY
            assert "break_skipped" in events

            # 7. Ready to Resume -> Cycle 2 Focus -> Long Break
            engine.confirm_ready_to_resume()
            assert engine.state == TimerState.FOCUS
            assert engine.current_cycle == 2
            wm.enter_focus_mode()
            dnd.enable_dnd()

            for _ in range(300):
                engine.tick(1)
            assert engine.state == TimerState.LONG_BREAK

            # 8. Emergency Escape
            engine.emergency_escape()
            wm.exit_focus_mode(close_target_on_end=False)
            dnd.restore_dnd()
            assert engine.state == TimerState.IDLE
            assert dnd_backend.dnd_enabled is False

            # Flush logger and validate files
            for handler in list(sim_logger.handlers):
                handler.flush()
                handler.close()
                sim_logger.removeHandler(handler)

            assert config_path.exists(), "config.json not generated"
            assert stats_path.exists(), "stats.json not generated"
            assert log_path.exists(), "focus_timer.log not generated"

            loaded_cfg = json.loads(config_path.read_text(encoding="utf-8"))
            assert loaded_cfg["pill_x"] == 120
            assert loaded_cfg["pill_y"] == 48
            assert loaded_cfg["active_preset"] == "Custom"

            loaded_stats = json.loads(stats_path.read_text(encoding="utf-8"))
            summary = stats.get_today_summary()
            assert summary.sessions == 2, f"Expected 2 sessions, got {summary.sessions}"
            assert summary.skipped_breaks == 1, f"Expected 1 skip, got {summary.skipped_breaks}"
            assert summary.out_seconds == 65, f"Expected 65s out, got {summary.out_seconds}"
            assert summary.focus_seconds == 600, f"Expected 600s focus, got {summary.focus_seconds}"
            assert loaded_stats["days"], "stats.json missing daily entries"

            log_text = log_path.read_text(encoding="utf-8")
            assert len(log_text.strip()) > 0, "focus_timer.log is empty"
            assert "F11" in log_text, "focus_timer.log missing F11 trace"
            assert "DND" in log_text, "focus_timer.log missing DND trace"
            assert "Timer" in log_text or "State" in log_text, "focus_timer.log missing state transitions"

            print(
                "Gate 3 PASSED: Full lifecycle simulated "
                f"(sessions={summary.sessions}, focus={summary.focus_seconds}s, "
                f"out={summary.out_seconds}s, skips={summary.skipped_breaks}, "
                f"events={len(events)})."
            )
            return True
        except Exception as exc:
            for handler in list(sim_logger.handlers):
                handler.close()
                sim_logger.removeHandler(handler)
            print(f"Gate 3 FAILED: {exc}")
            raise


def main() -> int:
    ok1 = run_gate_1()
    if not ok1:
        return 1
    ok2 = run_gate_2()
    if not ok2:
        return 1
    ok3 = run_gate_3()
    if not ok3:
        return 1
    print("\nALL 3 VERIFICATION GATES PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
