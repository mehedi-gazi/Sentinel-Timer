"""Tests for sentinel.core.timer module.

Covers:
    - Initial state (IDLE, zero counters)
    - start() → WORK transition
    - _tick() countdown and auto-advance
    - Cycle logic: WORK → SHORT_BREAK → WORK → … → LONG_BREAK
    - pause() / resume()
    - skip() immediate advance
    - reset() back to IDLE
    - set_durations() / get_durations()
    - Properties: remaining_mm_ss, progress, state_changed,
      friendly_state, is_running
"""

import time
from unittest.mock import patch

from sentinel.core.timer import PomodoroTimer


class TestTimerInitialState:
    """Timer begins in IDLE with sensible defaults."""

    def test_state_is_idle(self):
        t = PomodoroTimer()
        assert t.state == PomodoroTimer.IDLE

    def test_session_count_zero(self):
        t = PomodoroTimer()
        assert t.session_count == 0

    def test_remaining_zero(self):
        t = PomodoroTimer()
        assert t.remaining_s == 0.0

    def test_progress_zero(self):
        t = PomodoroTimer()
        assert t.progress == 0.0

    def test_is_not_running(self):
        t = PomodoroTimer()
        assert not t.is_running

    def test_friendly_state(self):
        t = PomodoroTimer()
        assert t.friendly_state() == "IDLE"


class TestTimerStart:
    """Verify start() enters WORK with correct duration."""

    def test_start_enters_work(self):
        t = PomodoroTimer(work_min=1.0)
        t.start()
        assert t.state == PomodoroTimer.WORK

    def test_start_sets_remaining(self):
        t = PomodoroTimer(work_min=2.0)
        t.start()
        assert t.remaining_s == 120.0

    def test_start_is_running(self):
        t = PomodoroTimer(work_min=1.0)
        t.start()
        assert t.is_running

    def test_start_friendly_state(self):
        t = PomodoroTimer()
        t.start()
        assert t.friendly_state() == "FOCUSING"


class TestTimerTick:
    """Simulate time passing via _tick()."""

    def test_tick_decrements_remaining(self):
        t = PomodoroTimer(work_min=1.0)
        t.start()
        initial = t.remaining_s

        # Simulate 1 second passing
        t._last_tick = time.monotonic() - 1.0
        t._tick()
        assert t.remaining_s < initial
        assert abs(t.remaining_s - (initial - 1.0)) < 0.1

    def test_tick_does_nothing_when_idle(self):
        t = PomodoroTimer()
        t._last_tick = time.monotonic() - 5.0
        t._tick()
        assert t.remaining_s == 0.0
        assert t.state == PomodoroTimer.IDLE

    def test_tick_does_nothing_when_paused(self):
        t = PomodoroTimer(work_min=1.0)
        t.start()
        t.pause()
        remaining_before = t.remaining_s
        t._last_tick = time.monotonic() - 5.0
        t._tick()
        # Should NOT have decremented (paused)
        assert t.remaining_s == remaining_before

    def test_tick_auto_advances_when_expired(self):
        t = PomodoroTimer(work_min=1.0, short_break_min=0.5)
        t.start()
        assert t.state == PomodoroTimer.WORK

        # Force remaining to zero
        t._remaining_s = 0.01
        t._last_tick = time.monotonic() - 1.0
        t._tick()
        # Should have advanced to SHORT_BREAK
        assert t.state == PomodoroTimer.SHORT_BREAK


class TestTimerCycleLogic:
    """Verify the WORK → BREAK → WORK → … → LONG_BREAK cycle."""

    def _force_advance(self, timer: PomodoroTimer):
        """Force the timer to advance by expiring the segment."""
        timer._remaining_s = 0.01
        timer._last_tick = time.monotonic() - 1.0
        timer._tick()

    def test_work_to_short_break(self):
        t = PomodoroTimer(long_break_every=4)
        t.start()
        self._force_advance(t)  # WORK → SHORT_BREAK
        assert t.state == PomodoroTimer.SHORT_BREAK
        assert t.session_count == 1

    def test_short_break_to_work(self):
        t = PomodoroTimer(long_break_every=4)
        t.start()
        self._force_advance(t)  # WORK → SHORT_BREAK
        self._force_advance(t)  # SHORT_BREAK → WORK
        assert t.state == PomodoroTimer.WORK

    def test_long_break_after_n_sessions(self):
        t = PomodoroTimer(long_break_every=2)
        t.start()
        # Session 1: WORK → SHORT_BREAK
        self._force_advance(t)
        assert t.state == PomodoroTimer.SHORT_BREAK
        assert t.session_count == 1

        # SHORT_BREAK → WORK
        self._force_advance(t)
        assert t.state == PomodoroTimer.WORK

        # Session 2: WORK → LONG_BREAK (every 2)
        self._force_advance(t)
        assert t.state == PomodoroTimer.LONG_BREAK
        assert t.session_count == 2

    def test_full_cycle_with_default_4(self):
        """Run 4 WORK sessions and verify LONG_BREAK on 4th."""
        t = PomodoroTimer(long_break_every=4)
        t.start()
        for i in range(1, 5):
            self._force_advance(t)  # WORK → BREAK
            if i < 4:
                assert t.state == PomodoroTimer.SHORT_BREAK
            else:
                assert t.state == PomodoroTimer.LONG_BREAK
            assert t.session_count == i
            self._force_advance(t)  # BREAK → WORK
            assert t.state == PomodoroTimer.WORK


class TestTimerPauseResume:
    """Verify pause and resume behaviour."""

    def test_pause_changes_state(self):
        t = PomodoroTimer(work_min=1.0)
        t.start()
        t.pause()
        assert t.state == PomodoroTimer.PAUSED
        assert not t.is_running

    def test_resume_restores_state(self):
        t = PomodoroTimer(work_min=1.0)
        t.start()
        t.pause()
        t.resume()
        assert t.state == PomodoroTimer.WORK
        assert t.is_running

    def test_pause_noop_when_idle(self):
        t = PomodoroTimer()
        t.pause()
        assert t.state == PomodoroTimer.IDLE

    def test_pause_noop_when_already_paused(self):
        t = PomodoroTimer(work_min=1.0)
        t.start()
        t.pause()
        t.pause()  # Should be a no-op
        assert t.state == PomodoroTimer.PAUSED

    def test_friendly_state_paused(self):
        t = PomodoroTimer(work_min=1.0)
        t.start()
        t.pause()
        assert t.friendly_state() == "PAUSED"


class TestTimerSkip:
    """Verify skip() immediately advances."""

    def test_skip_work_goes_to_break(self):
        t = PomodoroTimer(long_break_every=4)
        t.start()
        t.skip()
        assert t.state == PomodoroTimer.SHORT_BREAK

    def test_skip_break_goes_to_work(self):
        t = PomodoroTimer(long_break_every=4)
        t.start()
        t.skip()  # WORK → SHORT_BREAK
        t.skip()  # SHORT_BREAK → WORK
        assert t.state == PomodoroTimer.WORK


class TestTimerReset:
    """Verify reset() returns to IDLE."""

    def test_reset_from_work(self):
        t = PomodoroTimer()
        t.start()
        t.reset()
        assert t.state == PomodoroTimer.IDLE
        assert t.session_count == 0
        assert t.remaining_s == 0.0
        assert not t.is_running


class TestTimerDurations:
    """Verify set_durations() and get_durations()."""

    def test_get_durations_returns_defaults(self):
        t = PomodoroTimer(work_min=25, short_break_min=5,
                          long_break_min=15)
        d = t.get_durations()
        assert d["WORK"] == 25 * 60
        assert d["SHORT_BREAK"] == 5 * 60
        assert d["LONG_BREAK"] == 15 * 60

    def test_set_durations_updates_work(self):
        t = PomodoroTimer()
        t.set_durations(work_s=20 * 60)
        assert t.get_durations()["WORK"] == 20 * 60

    def test_set_durations_selective(self):
        """Only update the fields that are provided."""
        t = PomodoroTimer(work_min=25, short_break_min=5)
        original = t.get_durations()
        t.set_durations(short_break_s=10 * 60)
        d = t.get_durations()
        assert d["WORK"] == original["WORK"]  # unchanged
        assert d["SHORT_BREAK"] == 10 * 60    # updated

    def test_new_duration_applies_to_next_segment(self):
        t = PomodoroTimer(work_min=1.0, short_break_min=0.5,
                          long_break_every=4)
        t.start()
        t.set_durations(short_break_s=120.0)
        t.skip()  # WORK → SHORT_BREAK
        assert t.remaining_s == 120.0


class TestTimerProperties:
    """Verify formatted/computed properties."""

    def test_remaining_mm_ss_format(self):
        t = PomodoroTimer(work_min=25.0)
        t.start()
        assert t.remaining_mm_ss == "25:00"

    def test_remaining_mm_ss_single_digit(self):
        t = PomodoroTimer(work_min=5.0)
        t.start()
        assert t.remaining_mm_ss == "05:00"

    def test_progress_at_start(self):
        t = PomodoroTimer(work_min=1.0)
        t.start()
        assert t.progress == 0.0

    def test_progress_after_half(self):
        t = PomodoroTimer(work_min=1.0)
        t.start()
        t._remaining_s = 30.0  # Half of 60s
        assert abs(t.progress - 0.5) < 0.01

    def test_state_changed_one_shot(self):
        t = PomodoroTimer()
        t.start()
        assert t.state_changed is True   # first read: True
        assert t.state_changed is False  # second read: False

    def test_segment_target_s(self):
        t = PomodoroTimer(work_min=10.0)
        t.start()
        assert t.segment_target_s == 600.0
