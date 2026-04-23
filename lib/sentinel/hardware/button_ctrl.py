"""Debounced 3-button handler with short/long press detection.

Pins:
    Right  (A) -> IO12  (start / resume)
    Middle (B) -> IO15  (stop / pause)
    Left   (C) -> IO18  (reset)

Uses internal pull-ups, 50 ms debounce, FIFO event queue (max 4).
"""

import time
import asyncio

from sentinel.core.error_observer import ErrorObserver, Severity

try:
    import board              # type: ignore
    import digitalio          # type: ignore
except ImportError:
    board = None
    digitalio = None


_PIN_A: str = "IO12"
_PIN_B: str = "IO15"
_PIN_C: str = "IO18"
_DEBOUNCE_S: float = 0.05
_LONG_PRESS_S: float = 1.5
_POLL_HZ: float = 50.0


class ButtonHandler:
    """Debounced 3-button handler with event queue."""

    EVT_SHORT_A: str = "SHORT_A"
    EVT_LONG_A: str = "LONG_A"
    EVT_SHORT_B: str = "SHORT_B"
    EVT_LONG_B: str = "LONG_B"
    EVT_SHORT_C: str = "SHORT_C"
    EVT_LONG_C: str = "LONG_C"

    def __init__(
        self,
        pin_a: str = _PIN_A,
        pin_b: str = _PIN_B,
        pin_c: str = _PIN_C,
        error_observer=None,
    ) -> None:
        self._observer = error_observer
        self._enabled: bool = False
        self._btn_a = None
        self._btn_b = None
        self._btn_c = None

        # True = not pressed (pull-up idles HIGH)
        self._a_stable: bool = True
        self._a_last_change: float = 0.0
        self._a_press_start: float = 0.0

        self._b_stable: bool = True
        self._b_last_change: float = 0.0
        self._b_press_start: float = 0.0

        self._c_stable: bool = True
        self._c_last_change: float = 0.0
        self._c_press_start: float = 0.0

        self._events: list = []
        self._max_events: int = 4

        self._init_pins(pin_a, pin_b, pin_c)

    def _init_pins(self, pin_a: str, pin_b: str, pin_c: str) -> None:
        """Configure GPIO pins with internal pull-ups."""
        if digitalio is None or board is None:
            print("[btn] digitalio not available — "
                  "buttons disabled.")
            return

        try:
            pa = getattr(board, pin_a, None)
            pb = getattr(board, pin_b, None)
            pc = getattr(board, pin_c, None)

            if pa:
                self._btn_a = digitalio.DigitalInOut(pa)
                self._btn_a.direction = (
                    digitalio.Direction.INPUT
                )
                self._btn_a.pull = digitalio.Pull.UP

            if pb:
                self._btn_b = digitalio.DigitalInOut(pb)
                self._btn_b.direction = (
                    digitalio.Direction.INPUT
                )
                self._btn_b.pull = digitalio.Pull.UP

            if pc:
                self._btn_c = digitalio.DigitalInOut(pc)
                self._btn_c.direction = (
                    digitalio.Direction.INPUT
                )
                self._btn_c.pull = digitalio.Pull.UP

            self._enabled = (
                self._btn_a is not None
                or self._btn_b is not None
                or self._btn_c is not None
            )

            pins = []
            if self._btn_a:
                pins.append(pin_a)
            if self._btn_b:
                pins.append(pin_b)
            if self._btn_c:
                pins.append(pin_c)
            print(
                f"[btn] Initialised: {', '.join(pins)}"
            )

        except Exception as exc:
            print(f"[btn] Init failed: {exc}")
            if self._observer:
                self._observer.report(
                    "btn", Severity.WARNING,
                    f"Button init: {exc}",
                )

    def pop_event(self):
        """Remove and return the oldest event, or None."""
        if self._events:
            return self._events.pop(0)
        return None

    def _push_event(self, event: str) -> None:
        if len(self._events) < self._max_events:
            self._events.append(event)
        print(f"[btn] Event: {event}")

    def _process_button(
        self,
        btn,
        stable: bool,
        last_change: float,
        press_start: float,
        short_evt: str,
        long_evt: str,
    ) -> tuple:
        """Debounce one button and detect short/long press."""
        if btn is None:
            return (stable, last_change, press_start)

        now = time.monotonic()
        raw = btn.value  # True = not pressed (pull-up)

        if raw != stable:
            # Pin changed — start debounce timer
            if last_change == 0:
                last_change = now

            if now - last_change >= _DEBOUNCE_S:
                # State has been stable long enough — accept
                old_stable = stable
                stable = raw
                last_change = 0.0

                if not stable and old_stable:
                    # Rising edge → Pressed (HIGH → LOW)
                    press_start = now

                elif stable and not old_stable:
                    # Falling edge → Released (LOW → HIGH)
                    if press_start > 0:
                        hold = now - press_start
                        if hold >= _LONG_PRESS_S:
                            self._push_event(long_evt)
                        else:
                            self._push_event(short_evt)
                    press_start = 0.0
        else:
            # No change — reset debounce timer
            last_change = 0.0

        return (stable, last_change, press_start)

    def self_test(self) -> bool:
        """Check that button pins are readable."""
        if not self._enabled:
            print("[btn] Self-test: disabled (OK).")
            return True

        try:
            if self._btn_a:
                _ = self._btn_a.value
            if self._btn_b:
                _ = self._btn_b.value
            if self._btn_c:
                _ = self._btn_c.value
            print("[btn] Self-test: PASS")
            return True
        except Exception as exc:
            print(f"[btn] Self-test FAIL: {exc}")
            return False

    async def run(self) -> None:
        """Polling loop at ~50 Hz."""
        print("[btn] Polling task started.")
        interval = 1.0 / _POLL_HZ

        while True:
            if self._enabled:
                (self._a_stable,
                 self._a_last_change,
                 self._a_press_start) = self._process_button(
                    self._btn_a,
                    self._a_stable,
                    self._a_last_change,
                    self._a_press_start,
                    self.EVT_SHORT_A,
                    self.EVT_LONG_A,
                )
                (self._b_stable,
                 self._b_last_change,
                 self._b_press_start) = self._process_button(
                    self._btn_b,
                    self._b_stable,
                    self._b_last_change,
                    self._b_press_start,
                    self.EVT_SHORT_B,
                    self.EVT_LONG_B,
                )
                (self._c_stable,
                 self._c_last_change,
                 self._c_press_start) = self._process_button(
                    self._btn_c,
                    self._c_stable,
                    self._c_last_change,
                    self._c_press_start,
                    self.EVT_SHORT_C,
                    self.EVT_LONG_C,
                )
            await asyncio.sleep(interval)

    def deinit(self) -> None:
        """Release GPIO pins."""
        try:
            if self._btn_a:
                self._btn_a.deinit()
            if self._btn_b:
                self._btn_b.deinit()
            if self._btn_c:
                self._btn_c.deinit()
        except Exception:
            pass
        print("[btn] Deinitialised.")

    @property
    def summary(self) -> str:
        return (
            f"BTN en={self._enabled} "
            f"queue={len(self._events)}"
        )
