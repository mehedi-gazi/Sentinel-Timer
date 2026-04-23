"""NeoPixel LED controller for state-driven visual feedback.

Pin: NeoPixel DIN → IO18

Colours: IDLE=blue, FOCUS=green, BREAK=amber, PAUSED=purple,
         ERROR=red, OFF=black.
"""

import time
import math
import asyncio

from sentinel.core.error_observer import ErrorObserver, Severity

try:
    import board              # type: ignore
    import neopixel           # type: ignore
except ImportError:
    board = None
    neopixel = None


_DEFAULT_PIN: str = "IO18"
_DEFAULT_NUM_PIXELS: int = 1
_DEFAULT_BRIGHTNESS: float = 0.3
_UPDATE_HZ: float = 30.0

_COLOURS: dict = {
    "IDLE":   (0,   0,   80),
    "FOCUS":  (0,   200, 0),
    "BREAK":  (200, 150, 0),
    "PAUSED": (80,  0,   160),
    "ERROR":  (255, 0,   0),
    "OFF":    (0,   0,   0),
}

_PERIODS: dict = {
    "IDLE":   4.0,
    "FOCUS":  0.0,   # steady — no animation
    "BREAK":  3.0,
    "PAUSED": 5.0,
    "ERROR":  0.5,
}


class LEDController:
    """Async NeoPixel controller with breathing/pulsing animations."""

    def __init__(
        self,
        pin_name: str = _DEFAULT_PIN,
        num_pixels: int = _DEFAULT_NUM_PIXELS,
        brightness: float = _DEFAULT_BRIGHTNESS,
        error_observer=None,
    ) -> None:
        self._observer = error_observer
        self._num_pixels = num_pixels
        self._brightness = brightness
        self._pixels = None
        self._enabled: bool = False
        self._state: str = "OFF"


        if neopixel is not None and board is not None:
            try:
                pin = getattr(board, pin_name, None)
                if pin is None:
                    raise ValueError(
                        f"Pin {pin_name} not found on board"
                    )
                self._pixels = neopixel.NeoPixel(
                    pin,
                    num_pixels,
                    brightness=brightness,
                    auto_write=False,
                )
                self._enabled = True
                self._pixels.fill((0, 0, 0))
                self._pixels.show()
                print(
                    f"[led] NeoPixel on {pin_name} "
                    f"x{num_pixels}"
                )
            except Exception as exc:
                print(f"[led] Init failed: {exc}")
                if self._observer:
                    self._observer.report(
                        "led", Severity.WARNING,
                        f"NeoPixel init: {exc}",
                    )
        else:
            print("[led] NeoPixel library not available — "
                  "LED feedback disabled.")

    def set_state(self, state: str) -> None:
        """Change the LED animation state."""
        if state in _COLOURS and state != self._state:
            self._state = state
            print(f"[led] -> {state}")

    @property
    def state(self) -> str:
        """Current LED animation state string."""
        return self._state

    def _compute_colour(self) -> tuple:
        """Compute RGB based on state and time (breathing/flashing)."""
        base = _COLOURS.get(self._state, (0, 0, 0))
        period = _PERIODS.get(self._state, 0.0)

        if period <= 0 or self._state == "OFF":
            return base

        t = time.monotonic()

        if self._state == "ERROR":
            # Square-wave flash: on / off
            phase = (t % period) / period
            factor = 1.0 if phase < 0.5 else 0.0
        else:
            # Smooth breathe: sin²(π · t / T)
            phase = math.sin(math.pi * t / period)
            factor = phase * phase
            # Keep minimum brightness at 15 %
            factor = 0.15 + factor * 0.85

        return (
            int(base[0] * factor),
            int(base[1] * factor),
            int(base[2] * factor),
        )

    def self_test(self) -> bool:
        """Flash a brief green pulse. Returns True if OK."""
        if not self._enabled:
            print("[led] Self-test: disabled (OK).")
            return True

        try:
            # Brief green flash
            self._pixels.fill((0, 50, 0))
            self._pixels.show()
            time.sleep(0.15)
            self._pixels.fill((0, 0, 0))
            self._pixels.show()
            print("[led] Self-test: PASS")
            return True
        except Exception as exc:
            print(f"[led] Self-test FAIL: {exc}")
            return False

    async def run(self) -> None:
        """Animation loop at ~30 Hz."""
        print("[led] Animation task started.")
        interval = 1.0 / _UPDATE_HZ

        while True:
            if self._enabled:
                try:
                    colour = self._compute_colour()
                    self._pixels.fill(colour)
                    self._pixels.show()
                except Exception:
                    pass
            await asyncio.sleep(interval)

    def deinit(self) -> None:
        """Turn off LEDs and release the GPIO pin."""
        if self._enabled and self._pixels:
            try:
                self._pixels.fill((0, 0, 0))
                self._pixels.show()
                self._pixels.deinit()
            except Exception:
                pass
        print("[led] Deinitialised.")

    @property
    def summary(self) -> str:
        return f"LED:{self._state} en={self._enabled}"
