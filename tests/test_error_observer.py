"""Tests for sentinel.core.error_observer module.

Covers:
    - Severity constants and label() lookup
    - ErrorEvent creation and __str__() formatting
    - ErrorObserver: report, ring buffer, subscriber dispatch,
      counters, has_errors/has_critical, get_latest, clear
"""

from sentinel.core.error_observer import (
    ErrorEvent,
    ErrorObserver,
    Severity,
)


# ═════════════════════════════════════════════════════════════
#  Severity
# ═════════════════════════════════════════════════════════════

class TestSeverity:
    """Verify severity level constants and label mapping."""

    def test_level_ordering(self):
        assert Severity.INFO < Severity.WARNING
        assert Severity.WARNING < Severity.ERROR
        assert Severity.ERROR < Severity.CRITICAL

    def test_label_known_levels(self):
        assert Severity.label(Severity.INFO) == "INFO"
        assert Severity.label(Severity.WARNING) == "WARN"
        assert Severity.label(Severity.ERROR) == "ERROR"
        assert Severity.label(Severity.CRITICAL) == "CRIT"

    def test_label_unknown_level(self):
        assert Severity.label(99) == "???"


# ═════════════════════════════════════════════════════════════
#  ErrorEvent
# ═════════════════════════════════════════════════════════════

class TestErrorEvent:
    """Verify ErrorEvent value object."""

    def test_slots_assigned(self):
        ev = ErrorEvent(1.0, "sensor", Severity.ERROR, "timeout")
        assert ev.timestamp == 1.0
        assert ev.source == "sensor"
        assert ev.severity == Severity.ERROR
        assert ev.message == "timeout"

    def test_str_format(self):
        ev = ErrorEvent(0.0, "servo", Severity.WARNING, "stall")
        text = str(ev)
        assert "[WARN]" in text
        assert "servo" in text
        assert "stall" in text


# ═════════════════════════════════════════════════════════════
#  ErrorObserver
# ═════════════════════════════════════════════════════════════

class TestErrorObserver:
    """Verify observer hub behaviour."""

    def test_initial_state(self):
        obs = ErrorObserver()
        assert obs.error_count == 0
        assert obs.critical_count == 0
        assert not obs.has_errors()
        assert not obs.has_critical()
        assert obs.get_latest() == []

    def test_report_info_does_not_count_as_error(self):
        obs = ErrorObserver()
        obs.report("test", Severity.INFO, "hello")
        assert obs.error_count == 0
        assert not obs.has_errors()

    def test_report_warning_does_not_count_as_error(self):
        obs = ErrorObserver()
        obs.report("test", Severity.WARNING, "watch out")
        assert obs.error_count == 0
        assert not obs.has_errors()

    def test_report_error_increments_counter(self):
        obs = ErrorObserver()
        obs.report("sensor", Severity.ERROR, "fail")
        assert obs.error_count == 1
        assert obs.has_errors()
        assert not obs.has_critical()

    def test_report_critical_increments_both_counters(self):
        obs = ErrorObserver()
        obs.report("bus", Severity.CRITICAL, "dead")
        assert obs.error_count == 1
        assert obs.critical_count == 1
        assert obs.has_errors()
        assert obs.has_critical()

    def test_get_latest_returns_most_recent(self):
        obs = ErrorObserver()
        obs.report("a", Severity.INFO, "first")
        obs.report("b", Severity.WARNING, "second")
        obs.report("c", Severity.ERROR, "third")
        latest = obs.get_latest(2)
        assert len(latest) == 2
        assert latest[0].source == "b"
        assert latest[1].source == "c"

    def test_ring_buffer_caps_at_max_history(self):
        obs = ErrorObserver()
        for i in range(15):
            obs.report("src", Severity.INFO, f"msg-{i}")
        # Ring buffer should cap at _MAX_HISTORY = 10
        all_events = obs.get_latest(20)
        assert len(all_events) == 10
        # Oldest kept should be msg-5 (items 0-4 were evicted)
        assert all_events[0].message == "msg-5"

    def test_subscriber_receives_events(self):
        obs = ErrorObserver()
        received: list[ErrorEvent] = []
        obs.subscribe(received.append)
        obs.report("test", Severity.ERROR, "boom")
        assert len(received) == 1
        assert received[0].message == "boom"

    def test_multiple_subscribers(self):
        obs = ErrorObserver()
        a: list[ErrorEvent] = []
        b: list[ErrorEvent] = []
        obs.subscribe(a.append)
        obs.subscribe(b.append)
        obs.report("x", Severity.INFO, "hi")
        assert len(a) == 1
        assert len(b) == 1

    def test_broken_subscriber_does_not_crash(self):
        """A subscriber that raises should not break others."""
        obs = ErrorObserver()
        received: list[ErrorEvent] = []

        def bad_callback(_event):
            raise RuntimeError("subscriber fail")

        obs.subscribe(bad_callback)
        obs.subscribe(received.append)
        obs.report("x", Severity.INFO, "test")
        # Second subscriber still receives the event
        assert len(received) == 1

    def test_clear_resets_everything(self):
        obs = ErrorObserver()
        obs.report("a", Severity.ERROR, "e1")
        obs.report("b", Severity.CRITICAL, "c1")
        obs.clear()
        assert obs.error_count == 0
        assert obs.critical_count == 0
        assert not obs.has_errors()
        assert not obs.has_critical()
        assert obs.get_latest() == []
