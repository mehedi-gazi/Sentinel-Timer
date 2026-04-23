"""CSV logger for per-session behavioural features.

Appends rows to /data.csv for the focus-prediction ML pipeline.
File is never held open (open → append → close) to prevent corruption.
Requires boot.py to remount "/" as writable.
"""

import time
import asyncio

from sentinel.core.error_observer import ErrorObserver, Severity

try:
    import microcontroller  # type: ignore
except ImportError:
    microcontroller = None

# Paths & constants
_CSV_PATH: str = "/data.csv"

_CSV_HEADER: str = (
    "timestamp_s,session_id,pomodoro_state,"
    "desk_time_s,away_time_s,micro_break_count,"
    "avg_distance_cm,presence_pct,"
    "scan_distance_cm,scan_angle_deg\n"
)

_DESK_THRESHOLD_CM: float = 60.0
_MICRO_BREAK_MIN_S: float = 3.0
_MICRO_BREAK_MAX_S: float = 120.0


class DataLogger:
    """Event-driven CSV logger for focus-prediction features."""

    def __init__(
        self,
        csv_path: str = _CSV_PATH,
        accumulate_hz: float = 2.0,
        error_observer=None,
    ) -> None:
        self._csv_path = csv_path
        self._acc_interval = 1.0 / accumulate_hz
        self._observer = error_observer

        # Accumulated metrics
        self._desk_time_s: float = 0.0
        self._away_time_s: float = 0.0
        self._micro_break_count: int = 0
        self._distance_sum: float = 0.0
        self._distance_samples: int = 0

        # Presence state for micro-break detection
        self._at_desk: bool = False
        self._away_start: float = 0.0
        self._last_tick: float = time.monotonic()

        # External data slots (fed by coordinator)――
        self.current_distance_cm: float = -1.0
        self.current_state: str = "IDLE"
        self.current_session_id: int = 0
        # Radar scan result for this segment
        self.scan_distance_cm: float = -1.0
        self.scan_angle_deg: float = -1.0

        # Filesystem
        self._writable = self._check_writable()
        if self._writable:
            self._ensure_header()

    def _check_writable(self) -> bool:
        """Check if the CSV path is writable."""
        try:
            with open(self._csv_path, "a"):
                pass
            print("[logger] Filesystem writable.")
            return True
        except OSError as exc:
            msg = f"Filesystem read-only ({exc})"
            print(f"[logger] {msg} — logging disabled.")
            if self._observer:
                self._observer.report(
                    "logger", Severity.WARNING, msg,
                )
            return False

    def _ensure_header(self) -> None:
        """Write the CSV header if the file is empty or new."""
        try:
            size = 0
            try:
                import os
                size = os.stat(self._csv_path)[6]
            except (OSError, ImportError):
                pass
            if size == 0:
                with open(self._csv_path, "w") as f:
                    f.write(_CSV_HEADER)
                print("[logger] CSV header written.")
        except OSError as exc:
            print(f"[logger] Header write failed: {exc}")
            if self._observer:
                self._observer.report(
                    "logger", Severity.ERROR,
                    f"Header write: {exc}",
                )

    def on_presence_change(self, now_present: bool) -> None:
        """Notify the logger that the user arrived or left."""
        now = time.monotonic()

        if now_present and not self._at_desk:
            if self._away_start > 0:
                away_dur = now - self._away_start
                if _MICRO_BREAK_MIN_S <= away_dur <= _MICRO_BREAK_MAX_S:
                    self._micro_break_count += 1
                    print(f"[logger] Micro-break ({away_dur:.1f}s)")
            self._away_start = 0.0
            self._at_desk = True

        elif not now_present and self._at_desk:
            self._away_start = now
            self._at_desk = False

    def on_session_end(
        self,
        state: str,
        session_id: int,
    ) -> None:
        """Flush one feature row to CSV and reset accumulators."""
        total_time = self._desk_time_s + self._away_time_s
        presence_pct = (
            (self._desk_time_s / total_time * 100.0)
            if total_time > 0 else 0.0
        )
        avg_dist = (
            (self._distance_sum / self._distance_samples)
            if self._distance_samples > 0 else -1.0
        )

        row = (
            f"{time.monotonic():.1f},"
            f"{session_id},"
            f"{state},"
            f"{self._desk_time_s:.1f},"
            f"{self._away_time_s:.1f},"
            f"{self._micro_break_count},"
            f"{avg_dist:.1f},"
            f"{presence_pct:.1f},"
            f"{self.scan_distance_cm:.1f},"
            f"{self.scan_angle_deg:.1f}\n"
        )

        if self._writable:
            try:
                with open(self._csv_path, "a") as f:
                    f.write(row)
                print(
                    f"[logger] Row written  session={session_id}  "
                    f"state={state}  desk={self._desk_time_s:.0f}s  "
                    f"breaks={self._micro_break_count}"
                )
            except OSError as exc:
                print(f"[logger] CSV write failed: {exc}")
                if self._observer:
                    self._observer.report(
                        "logger", Severity.ERROR,
                        f"CSV write: {exc}",
                    )
        else:
            print(f"[logger] (dry) {row.strip()}")

        self._reset_accumulators()

    def flush(self) -> None:
        """Write any partial accumulation to CSV (called on shutdown)."""
        if self._desk_time_s > 0 or self._away_time_s > 0:
            self.on_session_end(
                self.current_state,
                self.current_session_id,
            )
            print("[logger] Flushed partial session.")

    def _accumulate(self) -> None:
        """Bucket desk/away time and collect distance samples (~2 Hz)."""
        now = time.monotonic()
        dt = now - self._last_tick
        self._last_tick = now

        dist = self.current_distance_cm

        if dist >= 0:
            self._distance_sum += dist
            self._distance_samples += 1
            if dist < _DESK_THRESHOLD_CM:
                self._desk_time_s += dt
            else:
                self._away_time_s += dt
        else:
            self._away_time_s += dt

    def _reset_accumulators(self) -> None:
        """Zero all per-segment accumulators."""
        self._desk_time_s = 0.0
        self._away_time_s = 0.0
        self._micro_break_count = 0
        self._distance_sum = 0.0
        self._distance_samples = 0

    def snapshot(self) -> tuple:
        """Return current accumulator values (desk_s, away_s, micro_breaks)."""
        return (
            self._desk_time_s,
            self._away_time_s,
            self._micro_break_count,
        )

    @property
    def summary(self) -> str:
        """One-line status for serial or OLED."""
        total = self._desk_time_s + self._away_time_s
        pct = (self._desk_time_s / total * 100) if total > 0 else 0
        return (
            f"desk={self._desk_time_s:.0f}s  "
            f"away={self._away_time_s:.0f}s  "
            f"breaks={self._micro_break_count}  "
            f"focus={pct:.0f}%"
        )

    async def run(self) -> None:
        """Periodically accumulate metrics. Never raises."""
        print("[logger] Data collection task started.")
        self._last_tick = time.monotonic()
        while True:
            self._accumulate()
            await asyncio.sleep(self._acc_interval)
