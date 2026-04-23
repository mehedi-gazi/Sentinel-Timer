"""Pomodoro segment timer.

Cycle: IDLE → WORK → SHORT_BREAK → WORK → … → LONG_BREAK.
Ticks async, exposes properties for display and coordinator.
Does NOT handle the system-level FSM (that's in app.py).
"""

import time
import asyncio


class PomodoroTimer:
    """Async Pomodoro state machine with configurable durations."""

    IDLE: str = "IDLE"
    WORK: str = "WORK"
    SHORT_BREAK: str = "SHORT_BREAK"
    LONG_BREAK: str = "LONG_BREAK"
    PAUSED: str = "PAUSED"

    def __init__(
        self,
        work_min: float = 25.0,
        short_break_min: float = 5.0,
        long_break_min: float = 15.0,
        long_break_every: int = 4,
        tick_interval_s: float = 0.25,
    ) -> None:
        """Initialise durations and runtime state."""
        # Durations (seconds)
        self._durations = {
            self.WORK:        work_min * 60.0,
            self.SHORT_BREAK: short_break_min * 60.0,
            self.LONG_BREAK:  long_break_min * 60.0,
        }
        self._long_every = long_break_every
        self._tick_s = tick_interval_s

        # Runtime state
        self._state: str = self.IDLE
        self._prev_state: str = self.IDLE
        self._remaining_s: float = 0.0
        self._segment_total: float = 0.0
        self._segment_start: float = 0.0
        self._session_count: int = 0
        self._paused: bool = False
        self._state_changed: bool = False
        self._last_tick: float = time.monotonic()

        self.on_state_change = None

    @property
    def state(self) -> str:
        return self._state

    @property
    def remaining_s(self) -> float:
        return max(0.0, self._remaining_s)

    @property
    def remaining_mm_ss(self) -> str:
        """Formatted MM:SS countdown.  When IDLE shows the upcoming work duration."""
        if self._state == self.IDLE:
            r = int(self._durations[self.WORK])
        elif self._state == self.PAUSED:
            r = int(self._remaining_s)
        else:
            r = int(self.remaining_s)
        return f"{r // 60:02d}:{r % 60:02d}"

    @property
    def progress(self) -> float:
        """Fraction of the segment elapsed (0.0 → 1.0)."""
        if self._segment_total <= 0:
            return 0.0
        return 1.0 - (self._remaining_s / self._segment_total)

    @property
    def session_count(self) -> int:
        return self._session_count

    @property
    def segment_start_time(self) -> float:
        return self._segment_start

    @property
    def segment_target_s(self) -> float:
        return self._segment_total

    @property
    def is_running(self) -> bool:
        return (
            self._state in (self.WORK, self.SHORT_BREAK,
                            self.LONG_BREAK)
            and not self._paused
        )

    @property
    def state_changed(self) -> bool:
        """One-shot flag, True after each state transition. Resets on read."""
        if self._state_changed:
            self._state_changed = False
            return True
        return False

    def start(self) -> None:
        """Begin the first WORK session (or restart from IDLE)."""
        if self._state == self.IDLE:
            self._session_count = 0
        self._enter_state(self.WORK)

    def pause(self) -> None:
        """Pause the current segment."""
        if not self._paused and self._state != self.IDLE:
            self._paused = True
            self._prev_state = self._state
            self._set_state(self.PAUSED)

    def resume(self) -> None:
        """Resume from paused state."""
        if self._paused:
            self._paused = False
            self._set_state(self._prev_state)

    def skip(self) -> None:
        """Skip the current segment and advance to the next."""
        self._advance()

    def reset(self) -> None:
        """Full reset back to IDLE with zero sessions."""
        self._session_count = 0
        self._remaining_s = 0.0
        self._segment_total = 0.0
        self._paused = False
        self._set_state(self.IDLE)

    def set_durations(
        self,
        work_s=None,
        short_break_s=None,
        long_break_s=None,
    ) -> None:
        """Update durations for the next cycle (doesn't touch current segment)."""
        if work_s is not None:
            self._durations[self.WORK] = work_s
        if short_break_s is not None:
            self._durations[self.SHORT_BREAK] = short_break_s
        if long_break_s is not None:
            self._durations[self.LONG_BREAK] = long_break_s
        print(
            f"[timer] Durations updated  "
            f"W={self._durations[self.WORK] / 60:.1f}m  "
            f"SB={self._durations[self.SHORT_BREAK] / 60:.1f}m  "
            f"LB={self._durations[self.LONG_BREAK] / 60:.1f}m"
        )

    def get_durations(self) -> dict[str, float]:
        """Return a copy of the current duration table."""
        return dict(self._durations)

    def _set_state(self, new: str) -> None:
        """Transition to a new state and set the change flag."""
        old = self._state
        self._state = new
        if old != new:
            self._state_changed = True
            print(f"[timer] {old} -> {new}")

    def _enter_state(self, state: str) -> None:
        """Load duration and start counting down."""
        self._remaining_s = self._durations.get(state, 0.0)
        self._segment_total = self._remaining_s
        self._segment_start = time.monotonic()
        self._paused = False
        self._set_state(state)

    def _advance(self) -> None:
        """Move to the next Pomodoro segment."""
        if self._state == self.WORK:
            self._session_count += 1
            if self._session_count % self._long_every == 0:
                self._enter_state(self.LONG_BREAK)
            else:
                self._enter_state(self.SHORT_BREAK)
        elif self._state in (self.SHORT_BREAK, self.LONG_BREAK):
            self._enter_state(self.WORK)
        else:
            self._enter_state(self.WORK)

    def _tick(self) -> None:
        """Decrement countdown by elapsed time. Auto-advances at zero."""
        now = time.monotonic()
        dt = now - self._last_tick
        self._last_tick = now

        if self._paused or self._state == self.IDLE:
            return

        self._remaining_s -= dt
        if self._remaining_s <= 0:
            self._remaining_s = 0
            self._advance()

    async def run(self) -> None:
        """Tick the timer continuously."""
        print("[timer] Pomodoro task started.")
        self._last_tick = time.monotonic()
        while True:
            self._tick()
            await asyncio.sleep(self._tick_s)

    def friendly_state(self) -> str:
        """Human-readable label for the current state."""
        return {
            self.IDLE:        "IDLE",
            self.WORK:        "FOCUSING",
            self.SHORT_BREAK: "SHORT BRK",
            self.LONG_BREAK:  "LONG BRK",
            self.PAUSED:      "PAUSED",
        }.get(self._state, self._state)
