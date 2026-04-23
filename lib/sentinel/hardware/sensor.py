"""HC-SR04 ultrasonic sensor driver with timeout and filtering.

Pins:
    Trig → IO5
    Echo → IO4

Filtering: median-of-5 pre-filter, 10-sample circular buffer
with IQR outlier rejection. Errors go through ErrorObserver.
"""

import time
import board
import digitalio
import asyncio

from sentinel.core.error_observer import ErrorObserver, Severity


class UltrasonicSensor:
    """Non-blocking HC-SR04 driver with median + IQR filtering."""

    _CM_PER_US: float = 0.0343 / 2.0       # ≈ 0.01715 cm/µs
    _DEFAULT_TIMEOUT_US: int = 30_000       # 30 ms ≈ 515 cm
    _DEFAULT_POLL_MS: int = 100             # 10 Hz
    _DEFAULT_AVG_WINDOW: int = 5            # median-of-5
    _DSP_WINDOW_SIZE: int = 10              # circular buffer depth
    _MAX_VALID_CM: float = 400.0            # HC-SR04 max range
    _MIN_VALID_CM: float = 2.0              # HC-SR04 min range

    def __init__(
        self,
        trig_pin=board.IO5,
        echo_pin=board.IO4,
        timeout_us: int = _DEFAULT_TIMEOUT_US,
        poll_interval_ms: int = _DEFAULT_POLL_MS,
        avg_window: int = _DEFAULT_AVG_WINDOW,
        error_observer=None,
    ) -> None:
        self._observer = error_observer

        # GPIO setup
        self._trig = digitalio.DigitalInOut(trig_pin)
        self._trig.direction = digitalio.Direction.OUTPUT
        self._trig.value = False

        self._echo = digitalio.DigitalInOut(echo_pin)
        self._echo.direction = digitalio.Direction.INPUT

        self._timeout_us = timeout_us
        self._poll_interval_s = poll_interval_ms / 1000.0
        self._avg_window = avg_window

        self._buffer = []
        self._distance_cm: float = -1.0
        self._filtered_cm: float = -1.0

        # DSP circular buffer for moving average
        self._dsp_buffer = (
            [0.0] * self._DSP_WINDOW_SIZE
        )
        self._dsp_head: int = 0
        self._dsp_count: int = 0

        self._error_count: int = 0
        self._total_reads: int = 0
        self._last_error: str = ""

        print("[sensor] HC-SR04 initialised  "
              f"trig={trig_pin}  echo={echo_pin}")

    @property
    def distance_cm(self) -> float:
        """Latest median-filtered distance in cm (−1 if unavailable)."""
        return self._distance_cm

    @property
    def filtered_distance_cm(self) -> float:
        """IQR-filtered distance from the circular buffer."""
        return self._filtered_cm

    @property
    def is_valid(self) -> bool:
        """``True`` when the sensor has at least one good reading."""
        return self._distance_cm >= 0

    @property
    def error_count(self) -> int:
        """Lifetime count of failed readings."""
        return self._error_count

    @property
    def last_error(self) -> str:
        """Description of the most recent failure."""
        return self._last_error

    @property
    def reliability_pct(self) -> float:
        """Percentage of successful reads (0–100)."""
        if self._total_reads == 0:
            return 0.0
        return (
            (self._total_reads - self._error_count)
            / self._total_reads
        ) * 100.0

    def _measure_pulse_us(self) -> float:
        """Send trigger pulse and time the echo. Returns µs or -1."""
        trig = self._trig
        echo = self._echo
        timeout_ns = self._timeout_us * 1000

        # 1. Settle trigger LOW for 5 µs
        trig.value = False
        time.sleep(0.000005)

        # 2. Send 10 µs trigger pulse
        trig.value = True
        time.sleep(0.000010)
        trig.value = False

        # 3. Wait for echo HIGH (start of return pulse)
        start_wait = time.monotonic_ns()
        while not echo.value:
            if (time.monotonic_ns() - start_wait) > timeout_ns:
                return -1.0

        # 4. Measure HIGH duration
        pulse_start = time.monotonic_ns()
        while echo.value:
            if (time.monotonic_ns() - pulse_start) > timeout_ns:
                return -1.0

        pulse_end = time.monotonic_ns()
        return (pulse_end - pulse_start) / 1000.0

    def _read_once(self) -> float:
        """One measurement, validated to [2, 400] cm. Returns -1 on fail."""
        pulse_us = self._measure_pulse_us()
        if pulse_us < 0:
            return -1.0

        cm = pulse_us * self._CM_PER_US
        if cm < self._MIN_VALID_CM or cm > self._MAX_VALID_CM:
            return -1.0
        return cm

    def _push_and_filter(self, value: float) -> float:
        """Add a reading and return the window median."""
        buf = self._buffer
        buf.append(value)
        if len(buf) > self._avg_window:
            buf.pop(0)

        s = sorted(buf)
        mid = len(s) // 2
        if len(s) % 2 == 0:
            return (s[mid - 1] + s[mid]) / 2.0
        return s[mid]

    def _push_sample(self, value: float) -> None:
        """Write a reading into the DSP circular buffer."""
        self._dsp_buffer[self._dsp_head] = value
        self._dsp_head = (
            (self._dsp_head + 1) % self._DSP_WINDOW_SIZE
        )
        if self._dsp_count < self._DSP_WINDOW_SIZE:
            self._dsp_count += 1

    def _get_filtered_distance(self) -> float:
        """Mean distance with IQR outlier rejection. Returns -1 if empty."""
        n = self._dsp_count
        if n == 0:
            return -1.0

        # Collect valid samples from ring buffer
        if n < self._DSP_WINDOW_SIZE:
            samples = sorted(
                self._dsp_buffer[i] for i in range(n)
            )
        else:
            samples = sorted(self._dsp_buffer)

        # Fewer than 4 → IQR undefined, use mean
        if n < 4:
            return sum(samples) / n

        # Quartiles & IQR──
        q1 = samples[n // 4]
        q3 = samples[(3 * n) // 4]
        iqr = q3 - q1

        lower_fence = q1 - 1.5 * iqr
        upper_fence = q3 + 1.5 * iqr

        # Reject outliers, compute inlier mean
        total = 0.0
        count = 0
        for v in samples:
            if lower_fence <= v <= upper_fence:
                total += v
                count += 1

        # Fallback to median if all rejected
        if count == 0:
            return samples[n // 2]

        return total / count

    def read(self) -> float:
        """One sensor read, returns filtered distance. Safe on error."""
        self._total_reads += 1
        try:
            raw = self._read_once()
            if raw < 0:
                self._error_count += 1
                self._last_error = "pulse_timeout"
                if self._observer and self._error_count % 500 == 0:
                    self._observer.report(
                        "sensor", Severity.WARNING,
                        f"pulse timeout (x{self._error_count})",
                    )
                return self._distance_cm
            self._distance_cm = self._push_and_filter(raw)
            self._push_sample(raw)
            self._filtered_cm = self._get_filtered_distance()
            return self._distance_cm
        except Exception as exc:
            self._error_count += 1
            self._last_error = str(exc)
            if self._observer:
                self._observer.report(
                    "sensor", Severity.ERROR, str(exc),
                )
            return self._distance_cm

    def self_test(self) -> bool:
        """Try 3 reads, return True if at least one is valid."""
        for _ in range(3):
            raw = self._read_once()
            if raw >= 0:
                print("[sensor] self-test PASSED")
                return True
            time.sleep(0.05)
        print("[sensor] self-test FAILED — no valid echo")
        if self._observer:
            self._observer.report(
                "sensor", Severity.ERROR,
                "Self-test failed: no valid echo in 3 attempts",
            )
        return False

    async def run(self) -> None:
        """Poll the sensor continuously at the configured rate."""
        print("[sensor] Ultrasonic task started.")
        while True:
            self.read()
            await asyncio.sleep(self._poll_interval_s)

    def deinit(self) -> None:
        """Release GPIO pins. Safe to call multiple times."""
        try:
            self._trig.deinit()
        except Exception:
            pass
        try:
            self._echo.deinit()
        except Exception:
            pass
        print("[sensor] Deinitialised.")
