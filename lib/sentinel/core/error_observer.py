"""Error observer for hardware failure handling.

Subsystems report errors through a shared ErrorObserver instead of crashing.
Maintains a ring buffer of recent events and notifies subscribers.
Severity: INFO (0) → WARNING (1) → ERROR (2) → CRITICAL (3).
"""

import time


class Severity:
    """Integer-comparable severity levels."""

    INFO: int = 0
    WARNING: int = 1
    ERROR: int = 2
    CRITICAL: int = 3

    _LABELS = {
        0: "INFO",
        1: "WARN",
        2: "ERROR",
        3: "CRIT",
    }

    @classmethod
    def label(cls, level: int) -> str:
        """Return a short tag for a severity level."""
        return cls._LABELS.get(level, "???")


class ErrorEvent:
    """Immutable record of a single error occurrence."""

    __slots__ = ("timestamp", "source", "severity", "message")

    def __init__(
        self,
        timestamp: float,
        source: str,
        severity: int,
        message: str,
    ) -> None:
        self.timestamp = timestamp
        self.source = source
        self.severity = severity
        self.message = message

    def __str__(self) -> str:
        """Format for serial logging."""
        return (
            f"[{Severity.label(self.severity)}] "
            f"{self.source}: {self.message}"
        )


class ErrorObserver:
    """Central error collection and subscriber dispatch hub."""

    _MAX_HISTORY: int = 10

    def __init__(self) -> None:
        self._history = []
        self._subscribers: list = []
        self._error_count: int = 0
        self._critical_count: int = 0
        print("[error_observer] Initialised.")

    def subscribe(self, callback) -> None:
        """Register a callback to receive error events."""
        self._subscribers.append(callback)

    def report(
        self,
        source: str,
        severity: int,
        message: str,
    ) -> None:
        """Record an error event and notify all subscribers."""
        event = ErrorEvent(
            timestamp=time.monotonic(),
            source=source,
            severity=severity,
            message=message,
        )

        # Ring buffer
        self._history.append(event)
        if len(self._history) > self._MAX_HISTORY:
            self._history.pop(0)

        # Counters
        if severity >= Severity.ERROR:
            self._error_count += 1
        if severity >= Severity.CRITICAL:
            self._critical_count += 1

        # Serial console
        print(f"[error_observer] {event}")

        # Notify subscribers (never propagate callback failures)
        for cb in self._subscribers:
            try:
                cb(event)
            except Exception:
                pass

    def get_latest(self, count: int = 1) -> list[ErrorEvent]:
        """Return the most recent error events."""
        return self._history[-count:]

    def has_errors(self) -> bool:
        """True if any ERROR or CRITICAL events have been recorded."""
        return self._error_count > 0

    def has_critical(self) -> bool:
        """True if any CRITICAL events have been recorded."""
        return self._critical_count > 0

    @property
    def error_count(self) -> int:
        """Total number of ERROR + CRITICAL events recorded."""
        return self._error_count

    @property
    def critical_count(self) -> int:
        """Total number of CRITICAL events recorded."""
        return self._critical_count

    def clear(self) -> None:
        """Reset all counters and discard the event history."""
        self._history.clear()
        self._error_count = 0
        self._critical_count = 0
        print("[error_observer] History cleared.")
