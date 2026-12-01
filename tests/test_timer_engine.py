"""Unit tests for TimerEngine state machine, warnings, breaks, and cycle math."""

from __future__ import annotations

from config import PresetConfig
from timer_engine import FINAL_WARNING_SECONDS, TimerEngine, TimerState


def _make_preset(focus: int = 5, short_b: int = 2, long_b: int = 4, cycles: int = 3) -> PresetConfig:
    return PresetConfig(
        name="Test",
        focus_minutes=focus,
        short_break_minutes=short_b,
        long_break_minutes=long_b,
        cycles_before_long_break=cycles,
    )


def test_focus_to_final_two_minute_warning_fires_once() -> None:
    engine = TimerEngine(_make_preset(focus=5))
    warnings: list[str] = []
    engine.on_final_two_minutes = lambda: warnings.append("warn")

    engine.start_focus()
    assert engine.state == TimerState.FOCUS
    assert engine.remaining_seconds == 300
    assert engine.is_final_two_minutes is False

    # Tick down to 121s -> not yet final 2 minutes
    engine.tick(179)
    assert engine.remaining_seconds == 121
    assert engine.is_final_two_minutes is False
    assert warnings == []

    # Tick 1s -> hits 120s
    engine.tick(1)
    assert engine.remaining_seconds == FINAL_WARNING_SECONDS
    assert engine.is_final_two_minutes is True
    assert len(warnings) == 1

    # Subsequent ticks do not re-fire
    engine.tick(30)
    assert engine.is_final_two_minutes is True
    assert len(warnings) == 1


def test_out_of_fullscreen_stopwatch_and_resume_logging() -> None:
    engine = TimerEngine(_make_preset(focus=5))
    logged_out: list[int] = []
    engine.on_out_of_fullscreen_logged = logged_out.append

    engine.start_focus()
    engine.tick(60)
    assert engine.remaining_seconds == 240

    engine.on_fullscreen_exited()
    assert engine.state == TimerState.PAUSED_OUT_OF_FULLSCREEN
    assert engine.current_out_seconds == 0

    # Ticks accumulate out stopwatch instead of decrementing focus remaining
    engine.tick(75)
    assert engine.current_out_seconds == 75
    assert engine.remaining_seconds == 240

    # Restoring fullscreen logs out duration and resumes focus
    engine.on_fullscreen_restored()
    assert engine.state == TimerState.FOCUS
    assert engine.current_out_seconds == 0
    assert logged_out == [75]

    # Manual resume from out-of-fullscreen also logs out duration
    engine.on_fullscreen_exited()
    engine.tick(20)
    engine.resume()
    assert engine.state == TimerState.FOCUS
    assert logged_out == [75, 20]


def test_manual_pause_and_resume() -> None:
    engine = TimerEngine(_make_preset(focus=5))
    engine.start_focus()
    engine.tick(10)
    engine.pause()
    assert engine.state == TimerState.PAUSED_MANUAL
    engine.tick(50)
    assert engine.remaining_seconds == 290
    engine.resume()
    assert engine.state == TimerState.FOCUS
    assert engine.remaining_seconds == 290


def test_break_extend_ready_to_resume_and_long_break_cycle_math() -> None:
    engine = TimerEngine(_make_preset(focus=1, short_b=1, long_b=3, cycles=2))
    completed: list[int] = []
    break_done: list[bool] = []
    engine.on_focus_completed = completed.append
    engine.on_break_finished = lambda: break_done.append(True)

    # Cycle 1/2
    engine.start_focus()
    assert engine.current_cycle == 1
    engine.tick(60)
    assert completed == [60]
    assert engine.state == TimerState.SHORT_BREAK
    assert engine.remaining_seconds == 60

    # +5 min Break extension
    engine.extend_break(5)
    assert engine.remaining_seconds == 360

    # Complete break -> must gate on BREAK_READY without auto-starting focus
    engine.tick(360)
    assert engine.state == TimerState.BREAK_READY
    assert break_done == [True]
    engine.tick(30)
    assert engine.state == TimerState.BREAK_READY

    # Ready to Resume -> advances to Cycle 2/2
    engine.confirm_ready_to_resume()
    assert engine.state == TimerState.FOCUS
    assert engine.current_cycle == 2

    # Completing Cycle 2/2 enters LONG_BREAK
    engine.tick(60)
    assert engine.state == TimerState.LONG_BREAK
    assert engine.remaining_seconds == 180

    # Completing LONG_BREAK -> BREAK_READY -> Ready to Resume resets cycle to 1
    engine.tick(180)
    assert engine.state == TimerState.BREAK_READY
    engine.confirm_ready_to_resume()
    assert engine.state == TimerState.FOCUS
    assert engine.current_cycle == 1


def test_skip_break_and_emergency_escape() -> None:
    engine = TimerEngine(_make_preset(focus=1, short_b=2, long_b=4, cycles=2))
    skips: list[bool] = []
    engine.on_break_skipped = lambda: skips.append(True)

    engine.start_focus()
    engine.tick(60)
    assert engine.state == TimerState.SHORT_BREAK

    engine.skip_break()
    assert skips == [True]
    assert engine.state == TimerState.BREAK_READY

    engine.confirm_ready_to_resume()
    assert engine.state == TimerState.FOCUS
    assert engine.current_cycle == 2

    engine.emergency_escape()
    assert engine.state == TimerState.IDLE
    assert engine.current_cycle == 1
    assert engine.remaining_seconds == 0
