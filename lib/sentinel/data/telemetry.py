"""Session-level research telemetry.

Logs completed segments to /session_log.csv and adaptation events to /telemetry.csv.
Computes rolling Attention Retention Rate (ARR).
Safe-write: open → write → flush → close. Degrades to serial-only if read-only.
Requires boot.py to remount "/" read-write.
"""

import time

from sentinel.core.error_observer import ErrorObserver, Severity

try:
    import os as _os
except ImportError:
    _os = None

try:
    import microcontroller as _mcu  # type: ignore
except ImportError:
    _mcu = None

# Paths & constants
_SESSION_CSV: str = "/session_log.csv"
_CSV_HEADER: str = (
    "session_start_time,session_id,target_duration,"
    "actual_focus_time,interruption_count,final_state,"
    "focus_density\n"
)
_ARR_WINDOW: int = 5

# Adaptation telemetry CSV
_ADAPT_CSV: str = "/telemetry.csv"
_ADAPT_HEADER: str = (
    "timestamp,session_id,focus_density,focus_ratio,"
    "classification,fatigue_slope,fatigue_detected,"
    "adapted_work_s,adapted_short_break_s,"
    "adapted_long_break_s\n"
)


class SessionTelemetry:
    """Logs session-level research data and computes ARR."""

    def __init__(
        self,
        csv_path: str = _SESSION_CSV,
        error_observer=None,
    ) -> None:
        self._csv_path = csv_path
        self._observer = error_observer
        self._writable = self._probe_filesystem()

        # Adaptation CSV path
        self._adapt_path = _ADAPT_CSV

        # ARR ring buffer
        self._arr_buffer = []
        self._arr_value: float = 0.0

        # Counters
        self._rows_written: int = 0
        self._adapt_rows: int = 0
        self._write_errors: int = 0

        if self._writable:
            self._ensure_header()
            self._ensure_adapt_header()

        print(
            f"[telemetry] Ready  csv={csv_path}  "
            f"writable={self._writable}"
        )

    def _probe_filesystem(self) -> bool:
        """Check if the CSV path is writable."""
        try:
            with open(self._csv_path, "a"):
                pass
            return True
        except OSError as exc:
            msg = f"FS read-only ({exc})"
            print(f"[telemetry] {msg} — serial only.")
            if self._observer:
                self._observer.report(
                    "telemetry", Severity.WARNING, msg,
                )
            return False

    def _ensure_header(self) -> None:
        """Write the CSV header if the file is empty or new."""
        try:
            size = 0
            if _os is not None:
                try:
                    size = _os.stat(self._csv_path)[6]
                except OSError:
                    pass
            if size == 0:
                self._safe_write(
                    self._csv_path, _CSV_HEADER, mode="w",
                )
                print("[telemetry] CSV header written.")
        except Exception as exc:
            print(f"[telemetry] Header error: {exc}")

    def _ensure_adapt_header(self) -> None:
        """Write the adaptation CSV header if the file is empty."""
        try:
            size = 0
            if _os is not None:
                try:
                    size = _os.stat(self._adapt_path)[6]
                except OSError:
                    pass
            if size == 0:
                self._safe_write(
                    self._adapt_path, _ADAPT_HEADER, mode="w",
                )
                print("[telemetry] Adaptation CSV header written.")
        except Exception as exc:
            print(f"[telemetry] Adapt header error: {exc}")

    def _safe_write(
        self,
        path: str,
        data: str,
        mode: str = "a",
    ) -> bool:
        """Open → write → flush → close in a minimal critical section."""
        try:
            with open(path, mode) as f:
                f.write(data)
                f.flush()

            if _os is not None and hasattr(_os, "sync"):
                try:
                    _os.sync()  # type: ignore[attr-defined]
                except Exception:
                    pass

            return True

        except OSError as exc:
            self._write_errors += 1
            msg = f"Write failed ({exc}) x{self._write_errors}"
            print(f"[telemetry] {msg}")
            if self._observer:
                self._observer.report(
                    "telemetry", Severity.ERROR, msg,
                )
            if self._write_errors >= 5 and _mcu is not None:
                print("[telemetry] Too many errors — soft reset.")
                try:
                    _mcu.reset()
                except Exception:
                    pass
            return False


    def log_session(
        self,
        session_start_time: float,
        session_id: int,
        target_duration: float,
        actual_focus_time: float,
        interruption_count: int,
        final_state: str,
    ) -> None:
        """Append one row to session_log.csv and update ARR."""
        focus_density = (
            (actual_focus_time / target_duration)
            if target_duration > 0 else 0.0
        )
        focus_density = max(0.0, min(1.0, focus_density))

        row = (
            f"{session_start_time:.1f},"
            f"{session_id},"
            f"{target_duration:.1f},"
            f"{actual_focus_time:.1f},"
            f"{interruption_count},"
            f"{final_state},"
            f"{focus_density:.4f}\n"
        )

        if self._writable:
            ok = self._safe_write(self._csv_path, row)
            if ok:
                self._rows_written += 1
                print(
                    f"[telemetry] Logged  id={session_id}  "
                    f"state={final_state}  "
                    f"focus={focus_density:.2%}  "
                    f"interrupts={interruption_count}"
                )
        else:
            print(f"[telemetry] (serial) {row.strip()}")

        self._push_arr(focus_density)

    def log_adaptation(
        self,
        session_id: int,
        focus_density: float,
        focus_ratio: float,
        classification: str,
        fatigue_slope: float,
        fatigue_detected: bool,
        adapted_work_s: float,
        adapted_short_break_s: float,
        adapted_long_break_s: float,
    ) -> None:
        """Append one adaptation event to telemetry.csv."""
        timestamp = 0.0
        try:
            import time
            timestamp = time.monotonic()
        except Exception:
            pass

        row = (
            f"{timestamp:.1f},"
            f"{session_id},"
            f"{focus_density:.2f},"
            f"{focus_ratio:.4f},"
            f"{classification},"
            f"{fatigue_slope:.4f},"
            f"{1 if fatigue_detected else 0},"
            f"{adapted_work_s:.1f},"
            f"{adapted_short_break_s:.1f},"
            f"{adapted_long_break_s:.1f}\n"
        )

        if self._writable:
            ok = self._safe_write(self._adapt_path, row)
            if ok:
                self._adapt_rows += 1
                print(
                    f"[telemetry] Adaptation logged  "
                    f"id={session_id}  "
                    f"class={classification}  "
                    f"fatigue={fatigue_detected}  "
                    f"FD={focus_density:.1f}  "
                    f"slope={fatigue_slope:.3f}"
                )
        else:
            print(f"[telemetry] (serial-adapt) {row.strip()}")

    def _push_arr(self, focus_density: float) -> None:
        """Add a sample and recompute the rolling ARR."""
        buf = self._arr_buffer
        buf.append(focus_density)
        if len(buf) > _ARR_WINDOW:
            buf.pop(0)

        self._arr_value = sum(buf) / len(buf) * 100.0
        print(
            f"[telemetry] ARR={self._arr_value:.1f}%  "
            f"(over {len(buf)} session(s))"
        )

    @property
    def arr_pct(self) -> float:
        """Attention Retention Rate as a percentage (0–100)."""
        return self._arr_value

    @property
    def arr_session_count(self) -> int:
        """Number of sessions currently in the ARR window."""
        return len(self._arr_buffer)

    def flush(self) -> None:
        """Force os.sync() to push buffered data to flash."""
        if _os is not None and hasattr(_os, "sync"):
            try:
                _os.sync()  # type: ignore[attr-defined]
                print("[telemetry] Flushed to flash.")
            except Exception as exc:
                print(f"[telemetry] Flush error: {exc}")

    @property
    def summary(self) -> str:
        """One-line summary for serial or OLED."""
        return (
            f"ARR={self._arr_value:.0f}%  "
            f"rows={self._rows_written}  "
            f"adapt={self._adapt_rows}  "
            f"errs={self._write_errors}"
        )
