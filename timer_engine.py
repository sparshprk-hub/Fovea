"""Pure focus timer state machine with zero Qt or Win32 dependencies."""

from __future__ import annotations

import logging
from enum import Enum
from typing import Callable

from config import PresetConfig

logger = logging.getLogger("focus_timer.engine")

FINAL_WARNING_SECONDS = 120


class TimerState(str, Enum):
    """Lifecycle states of the focus timer."""

    IDLE = "idle"
    FOCUS = "focus"
    PAUSED_MANUAL = "paused_manual"
    PAUSED_OUT_OF_FULLSCREEN = "paused_out_of_fullscreen"
    SHORT_BREAK = "short_break"
    LONG_BREAK = "long_break"
    BREAK_READY = "break_ready"


class TimerEngine:
    """Deterministic state machine driving focus cycles, breaks, and out-of-fullscreen tracking."""

    def __init__(self, preset: PresetConfig) -> None:
        self.preset = preset.clamped()
        self.state: TimerState = TimerState.IDLE
        self.current_cycle: int = 1
        self.remaining_seconds: int = 0
        self.total_phase_seconds: int = 0
        self.current_out_seconds: int = 0
        self.is_final_two_minutes: bool = False
        self._final_warning_fired: bool = False
        self._last_break_type: TimerState = TimerState.SHORT_BREAK

        # Optional lifecycle callbacks
        self.on_state_changed: Callable[[TimerState], None] | None = None
        self.on_tick: Callable[[], None] | None = None
        self.on_final_two_minutes: Callable[[], None] | None = None
        self.on_focus_completed: Callable[[int], None] | None = None
        self.on_break_started: Callable[[TimerState], None] | None = None
        self.on_break_finished: Callable[[], None] | None = None
        self.on_break_skipped: Callable[[], None] | None = None
        self.on_out_of_fullscreen_logged: Callable[[int], None] | None = None

    @property
    def total_cycles(self) -> int:
        return self.preset.cycles_before_long_break

    @property
    def is_break_active(self) -> bool:
        return self.state in (TimerState.SHORT_BREAK, TimerState.LONG_BREAK)

    @property
    def is_focus_phase(self) -> bool:
        return self.state in (
            TimerState.FOCUS,
            TimerState.PAUSED_MANUAL,
            TimerState.PAUSED_OUT_OF_FULLSCREEN,
        )

    @property
    def progress_fraction(self) -> float:
        """Return completion ratio in [0.0, 1.0] for the current phase."""
        if self.total_phase_seconds <= 0:
            return 0.0
        elapsed = max(0, self.total_phase_seconds - self.remaining_seconds)
        return min(1.0, max(0.0, elapsed / self.total_phase_seconds))

    def set_preset(self, preset: PresetConfig) -> None:
        """Update active preset; takes full effect on the next started phase."""
        self.preset = preset.clamped()
        if self.current_cycle > self.preset.cycles_before_long_break:
            self.current_cycle = self.preset.cycles_before_long_break
        logger.debug("Preset updated to %s", self.preset)

    def _set_state(self, new_state: TimerState) -> None:
        old_state = self.state
        self.state = new_state
        if old_state != new_state:
            logger.info("Timer state transition: %s -> %s (cycle %d/%d)",
                        old_state.value, new_state.value, self.current_cycle, self.total_cycles)
            if self.on_state_changed:
                self.on_state_changed(new_state)

    def _check_final_two_minutes(self) -> None:
        if self.state == TimerState.FOCUS and 0 < self.remaining_seconds <= FINAL_WARNING_SECONDS:
            self.is_final_two_minutes = True
            if not self._final_warning_fired:
                self._final_warning_fired = True
                logger.info("Final 2-minute focus warning triggered (%ds remaining)", self.remaining_seconds)
                if self.on_final_two_minutes:
                    self.on_final_two_minutes()

    def start_focus(self, reset_cycle: bool = True) -> None:
        """Start a focus block from IDLE or BREAK_READY."""
        if reset_cycle or self.state == TimerState.IDLE:
            self.current_cycle = 1
        focus_secs = self.preset.focus_minutes * 60
        self.remaining_seconds = focus_secs
        self.total_phase_seconds = focus_secs
        self.current_out_seconds = 0
        self.is_final_two_minutes = False
        self._final_warning_fired = False
        self._set_state(TimerState.FOCUS)
        self._check_final_two_minutes()
        if self.on_tick:
            self.on_tick()

    def pause(self) -> None:
        """Manually pause an active focus session."""
        if self.state == TimerState.FOCUS:
            self._set_state(TimerState.PAUSED_MANUAL)
            if self.on_tick:
                self.on_tick()

    def resume(self) -> None:
        """Resume focus from manual pause or out-of-fullscreen pause."""
        if self.state == TimerState.PAUSED_MANUAL:
            self._set_state(TimerState.FOCUS)
            self._check_final_two_minutes()
            if self.on_tick:
                self.on_tick()
        elif self.state == TimerState.PAUSED_OUT_OF_FULLSCREEN:
            out_secs = self.current_out_seconds
            self.current_out_seconds = 0
            if out_secs > 0 and self.on_out_of_fullscreen_logged:
                self.on_out_of_fullscreen_logged(out_secs)
            self._set_state(TimerState.FOCUS)
            self._check_final_two_minutes()
            if self.on_tick:
                self.on_tick()

    def on_fullscreen_exited(self) -> None:
        """Auto-pause focus when the target window exits fullscreen manually."""
        if self.state == TimerState.FOCUS:
            self.current_out_seconds = 0
            self._set_state(TimerState.PAUSED_OUT_OF_FULLSCREEN)
            if self.on_tick:
                self.on_tick()

    def on_fullscreen_restored(self) -> None:
        """Log out-of-fullscreen duration and resume focus when fullscreen is restored."""
        if self.state == TimerState.PAUSED_OUT_OF_FULLSCREEN:
            self.resume()

    def extend_break(self, minutes: int = 5) -> None:
        """Add extra minutes to an active short or long break."""
        if self.is_break_active and minutes > 0:
            extra = minutes * 60
            self.remaining_seconds += extra
            self.total_phase_seconds += extra
            logger.info("Extended break by %d min (%ds remaining)", minutes, self.remaining_seconds)
            if self.on_tick:
                self.on_tick()

    def skip_break(self) -> None:
        """Skip the active break and transition to BREAK_READY."""
        if self.is_break_active:
            self._last_break_type = self.state
            self.remaining_seconds = 0
            logger.info("Break skipped during %s", self.state.value)
            if self.on_break_skipped:
                self.on_break_skipped()
            self._set_state(TimerState.BREAK_READY)
            if self.on_tick:
                self.on_tick()

    def confirm_ready_to_resume(self) -> None:
        """Start the next focus block after user clicks 'Ready to Resume'."""
        if self.state != TimerState.BREAK_READY:
            return
        if self._last_break_type == TimerState.LONG_BREAK:
            self.current_cycle = 1
        else:
            self.current_cycle = (self.current_cycle % self.total_cycles) + 1
        self.start_focus(reset_cycle=False)

    def stop(self) -> None:
        """Stop the current session and return to IDLE."""
        if self.state == TimerState.PAUSED_OUT_OF_FULLSCREEN and self.current_out_seconds > 0:
            if self.on_out_of_fullscreen_logged:
                self.on_out_of_fullscreen_logged(self.current_out_seconds)
        self.current_cycle = 1
        self.remaining_seconds = 0
        self.total_phase_seconds = 0
        self.current_out_seconds = 0
        self.is_final_two_minutes = False
        self._final_warning_fired = False
        self._set_state(TimerState.IDLE)
        if self.on_tick:
            self.on_tick()

    def emergency_escape(self) -> None:
        """Immediately cancel any active phase/overlay and reset to IDLE."""
        logger.warning("Emergency escape invoked from state %s", self.state.value)
        self.stop()

    def _enter_break(self) -> None:
        is_long = self.current_cycle >= self.total_cycles
        break_state = TimerState.LONG_BREAK if is_long else TimerState.SHORT_BREAK
        break_minutes = (
            self.preset.long_break_minutes if is_long else self.preset.short_break_minutes
        )
        break_secs = break_minutes * 60
        self._last_break_type = break_state
        self.remaining_seconds = break_secs
        self.total_phase_seconds = break_secs
        self.is_final_two_minutes = False
        self._final_warning_fired = False
        self._set_state(break_state)
        if self.on_break_started:
            self.on_break_started(break_state)

    def tick(self, seconds: int = 1) -> None:
        """Advance the timer state machine by `seconds`."""
        step = max(0, int(seconds))
        if step == 0:
            return

        if self.state == TimerState.FOCUS:
            self.remaining_seconds = max(0, self.remaining_seconds - step)
            self._check_final_two_minutes()
            if self.remaining_seconds == 0:
                completed_secs = self.total_phase_seconds
                if self.on_focus_completed:
                    self.on_focus_completed(completed_secs)
                self._enter_break()
            if self.on_tick:
                self.on_tick()

        elif self.state == TimerState.PAUSED_OUT_OF_FULLSCREEN:
            self.current_out_seconds += step
            if self.on_tick:
                self.on_tick()

        elif self.is_break_active:
            self.remaining_seconds = max(0, self.remaining_seconds - step)
            if self.remaining_seconds == 0:
                self._last_break_type = self.state
                self._set_state(TimerState.BREAK_READY)
                if self.on_break_finished:
                    self.on_break_finished()
            if self.on_tick:
                self.on_tick()
