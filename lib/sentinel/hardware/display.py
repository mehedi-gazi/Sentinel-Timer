"""SSD1306 128×64 OLED display manager.

Screen modes: timer, status, deep-focus, system-error.
Errors are shown as a temporary banner overlay.

Pins:
    SCL → IO48
    SDA → IO47
"""

import board
import busio
import asyncio
import math
import time

from sentinel.core.error_observer import ErrorObserver, Severity

try:
    import adafruit_ssd1306
except ImportError:
    adafruit_ssd1306 = None
    print("[display] WARNING: adafruit_ssd1306 not installed.")

try:
    from adafruit_framebuf import FrameBuffer  # type: ignore
except ImportError:
    pass  # adafruit_ssd1306 bundles its own framebuf on CP ≥ 8


class DisplayManager:
    """Manages the SSD1306 OLED with async refresh and multiple screen modes."""

    WIDTH: int = 128
    HEIGHT: int = 64

    MODE_TIMER: int = 0
    MODE_STATUS: int = 1
    MODE_DEEP_FOCUS: int = 2
    DEEP_FOCUS_THRESHOLD_S: float = 900.0  # 15 min

    _BREATHE_SPEED: float = 1.57   # rad/s → ~4 s cycle
    _BREATHE_AMP: int = 2          # ±2 px vertical drift
    _PULSE_SPEED: float = 1.05     # rad/s → ~6 s cycle
    _PULSE_R_BASE: int = 22        # deep-focus circle radius
    _PULSE_R_AMP: int = 3          # ±3 px radius swing

    _BAR_SEGMENTS: int = 20
    _BAR_SEG_W: int = 5
    _BAR_GAP: int = 1
    _BAR_H: int = 6
    _BAR_Y: int = 36
    _BAR_X0: int = 4


    _ERROR_BANNER_DISPLAY_S: float = 5.0

    def __init__(
        self,
        scl_pin=None,
        sda_pin=None,
        i2c_addr: int = 0x3C,
        refresh_hz: int = 5,
        error_observer=None,
    ) -> None:
        self._refresh_s = 1.0 / refresh_hz
        self._mode = self.MODE_TIMER
        self._enabled = False
        self._observer = error_observer

        # Data slots (written by coordinator)
        self.timer_label: str = "IDLE"
        self.timer_mm_ss: str = "25:00"
        self.progress: float = 0.0
        self.session_count: int = 0
        self.distance_cm: float = -1.0
        self.presence: bool = False
        self.sensor_ok: bool = True
        self.status_line: str = ""
        self.arr_pct: float = -1.0
        self.continuous_presence_s: float = 0.0
        self.is_focus: bool = False
        self.system_error: bool = False
        self.error_message: str = ""

        # Animation state──
        self._deep_focus_active: bool = False
        self._error_banner_event = None
        self._error_banner_until: float = 0.0

        # I2C / Display init────
        if adafruit_ssd1306 is None:
            print("[display] Driver missing — display disabled.")
            return

        try:
            scl = scl_pin or board.IO48
            sda = sda_pin or board.IO47
            self._i2c = busio.I2C(scl, sda)
            self._oled = adafruit_ssd1306.SSD1306_I2C(
                self.WIDTH, self.HEIGHT, self._i2c, addr=i2c_addr,
            )
            # Explicitly enable the charge pump (some modules need this)
            self._oled.write_cmd(0x8D)  # Charge pump setting
            self._oled.write_cmd(0x14)  # Enable charge pump
            self._oled.write_cmd(0xAF)  # Display ON
            self._oled.fill(0)
            self._oled.show()
            self._enabled = True
            print(f"[display] SSD1306 ready @ 0x{i2c_addr:02X}")
        except Exception as exc:
            print(f"[display] Init failed: {exc}")
            self._oled = None
            if self._observer:
                self._observer.report(
                    "display", Severity.ERROR,
                    f"I2C init: {exc}",
                )

        # Subscribe to ErrorObserver for banner overlay
        if self._observer:
            self._observer.subscribe(self._on_error_event)

    def _on_error_event(self, event) -> None:
        """Store error event for temporary banner display."""
        if event.severity >= Severity.ERROR:
            self._error_banner_event = event
            self._error_banner_until = (
                time.monotonic() + self._ERROR_BANNER_DISPLAY_S
            )

    def set_mode(self, mode: int) -> None:
        """Set the active screen mode."""
        self._mode = mode

    def toggle_mode(self) -> None:
        """Cycle between timer and status screens."""
        self._mode = (self._mode + 1) % 2

    def _draw_timer_screen(self) -> None:
        """Draw the timer screen with label, countdown, progress bar, and stats."""
        oled = self._oled
        oled.fill(0)
        t = time.monotonic()

        # Row 0: Centred label with breathe drift
        label = self.timer_label
        lx = max(0, (self.WIDTH - len(label) * 6) // 2)
        ly = 2
        if self.is_focus:
            ly += int(
                math.sin(t * self._BREATHE_SPEED) * self._BREATHE_AMP
            )
        oled.text(label, lx, max(0, ly), 1)

        # Thin centred separator
        oled.hline(16, 13, self.WIDTH - 32, 1)

        # Row 1: Centred time readout────
        ts = self.timer_mm_ss
        tx = max(0, (self.WIDTH - len(ts) * 6) // 2)
        oled.text(ts, tx, 20, 1)

        # Row 2: Segmented progress bar────
        self._draw_segmented_bar(oled, t)

        # Row 3: Focus status — human-readable centred text
        focus_txt = "[ FOCUSED ]" if self.presence else "[  AWAY   ]"
        fx = max(0, (self.WIDTH - len(focus_txt) * 6) // 2)
        oled.text(focus_txt, fx, 48, 1)

        # Row 4: Session count (left) + ARR (right)
        oled.text(f"#{self.session_count}", 0, 56, 1)
        if self.arr_pct >= 0:
            arr_str = f"ARR:{self.arr_pct:.0f}%"
            ax = max(0, self.WIDTH - len(arr_str) * 6)
            oled.text(arr_str, ax, 56, 1)

    def _draw_status_screen(self) -> None:
        """Draw the diagnostic status screen."""
        oled = self._oled
        oled.fill(0)

        oled.text("-- STATUS --", 16, 0, 1)

        # Focus status (replaces raw distance)
        if self.presence:
            oled.text("Status: FOCUSED", 0, 14, 1)
        else:
            oled.text("Status: AWAY", 0, 14, 1)

        oled.text(f"Timer: {self.timer_mm_ss}", 0, 26, 1)
        oled.text(f"Session #{self.session_count}", 0, 38, 1)

        if self.status_line:
            oled.text(self.status_line[:21], 0, 50, 1)

    def _draw_segmented_bar(self, oled, t: float) -> None:
        """Draw a 20-segment progress bar with a leading cursor."""
        x0 = self._BAR_X0
        y0 = self._BAR_Y
        nseg = self._BAR_SEGMENTS
        sw = self._BAR_SEG_W
        gap = self._BAR_GAP
        h = self._BAR_H
        span = nseg * (sw + gap) - gap
        filled = int(self.progress * nseg)

        # Track line (thin baseline)
        oled.hline(x0, y0 + h // 2, span, 1)

        for i in range(nseg):
            sx = x0 + i * (sw + gap)
            if i < filled:
                oled.fill_rect(sx, y0, sw, h, 1)
            elif i == filled:
                frac = self.progress * nseg - filled
                pw = max(1, int(frac * sw))
                oled.fill_rect(sx, y0, pw, h, 1)

        # Leading-edge cursor
        if 0.0 < self.progress < 1.0:
            cx = x0 + int(self.progress * span)
            cx = max(x0, min(cx, x0 + span - 2))
            oled.fill_rect(cx, y0 - 2, 2, h + 4, 1)

    def _draw_circle_outline(
        self, cx: int, cy: int, r: int,
    ) -> None:
        """Draw a 1-px circle using Bresenham's algorithm."""
        oled = self._oled
        w, h = self.WIDTH, self.HEIGHT
        x, y, err = r, 0, 1 - r
        while x >= y:
            for px, py in (
                (cx + x, cy + y), (cx - x, cy + y),
                (cx + x, cy - y), (cx - x, cy - y),
                (cx + y, cy + x), (cx - y, cy + x),
                (cx + y, cy - x), (cx - y, cy - x),
            ):
                if 0 <= px < w and 0 <= py < h:
                    oled.pixel(px, py, 1)
            y += 1
            if err < 0:
                err += 2 * y + 1
            else:
                x -= 1
                err += 2 * (y - x) + 1

    def _draw_deep_focus_screen(self) -> None:
        """Pulsing circles screen after 15 min uninterrupted focus."""
        oled = self._oled
        oled.fill(0)
        t = time.monotonic()

        cx = self.WIDTH // 2
        cy = self.HEIGHT // 2 - 4

        # Outer circle — gentle radius pulse
        r_outer = self._PULSE_R_BASE + int(
            math.sin(t * self._PULSE_SPEED) * self._PULSE_R_AMP
        )
        self._draw_circle_outline(cx, cy, r_outer)

        # Inner circle — counter-phased
        r_inner = max(4, r_outer // 2 + int(
            math.sin(t * self._PULSE_SPEED + 3.14) * 2
        ))
        self._draw_circle_outline(cx, cy, r_inner)

        # Centre anchor dot (2×2 px)
        oled.fill_rect(cx - 1, cy - 1, 2, 2, 1)

        # Tiny time readout, bottom-right
        oled.text(self.timer_mm_ss, 88, 56, 1)

    def _draw_system_error_screen(self) -> None:
        """Full-screen error display for SYSTEM_ERROR state."""
        oled = self._oled
        oled.fill(0)

        oled.text("!! SYS ERROR !!", 8, 0, 1)
        oled.hline(0, 10, self.WIDTH, 1)

        # Error message (truncate to screen width)
        msg = self.error_message or "Unknown error"
        oled.text(msg[:21], 0, 16, 1)
        if len(msg) > 21:
            oled.text(msg[21:42], 0, 28, 1)

        # Observer stats
        if self._observer:
            oled.text(
                f"Errors: {self._observer.error_count}",
                0, 42, 1,
            )

        oled.text("Reset to recover", 0, 56, 1)

    def _draw_error_banner(self) -> None:
        """Overlay a temporary one-line error banner at the bottom."""
        if self._error_banner_event is None:
            return
        if time.monotonic() > self._error_banner_until:
            self._error_banner_event = None
            return

        oled = self._oled
        # Black background strip
        oled.fill_rect(0, 56, self.WIDTH, 8, 0)
        # Error text
        evt = self._error_banner_event
        txt = f"!{evt.source}: {evt.message}"
        oled.text(txt[:21], 0, 56, 1)

    @property
    def deep_focus_active(self) -> bool:
        return self._deep_focus_active

    def _render(self) -> None:
        """Draw the appropriate screen and push to the OLED."""
        if not self._enabled:
            return
        try:
            # System-Error screen takes priority
            if self.system_error:
                self._draw_system_error_screen()
                self._oled.show()
                return

            # Auto deep-focus: 15 min uninterrupted in FOCUS
            deep = (
                self.continuous_presence_s
                >= self.DEEP_FOCUS_THRESHOLD_S
                and self._mode == self.MODE_TIMER
                and self.is_focus
            )
            self._deep_focus_active = deep

            if deep:
                self._draw_deep_focus_screen()
            elif self._mode == self.MODE_TIMER:
                self._draw_timer_screen()
            else:
                self._draw_status_screen()

            # Error banner overlay (non-intrusive)
            self._draw_error_banner()

            self._oled.show()
        except OSError as exc:
            print(f"[display] Render OSError: {exc}")
            if self._observer:
                self._observer.report(
                    "display", Severity.WARNING,
                    f"I2C render: {exc}",
                )
        except Exception as exc:
            print(f"[display] Render error: {exc}")

    def self_test(self) -> bool:
        """Check that the OLED is accessible over I2C."""
        if not self._enabled:
            print("[display] self-test FAILED — not enabled")
            if self._observer:
                self._observer.report(
                    "display", Severity.ERROR,
                    "OLED not initialised",
                )
            return False
        try:
            self._oled.fill(0)
            self._oled.text("SENTINEL-TIMER", 8, 16, 1)
            self._oled.text("Booting...", 24, 36, 1)
            self._oled.show()
            print("[display] self-test PASSED")
            return True
        except Exception as exc:
            print(f"[display] self-test FAILED: {exc}")
            if self._observer:
                self._observer.report(
                    "display", Severity.ERROR,
                    f"Self-test write: {exc}",
                )
            return False

    async def run(self) -> None:
        """Refresh loop at the configured rate."""
        print("[display] Refresh task started.")
        while True:
            self._render()
            await asyncio.sleep(self._refresh_s)

    async def flash_message(
        self,
        line1: str,
        line2: str = "",
        duration_s: float = 2.0,
    ) -> None:
        """Briefly show a two-line message on the display."""
        if not self._enabled:
            return
        try:
            oled = self._oled
            oled.fill(0)
            oled.text(line1[:21], 0, 20, 1)
            if line2:
                oled.text(line2[:21], 0, 36, 1)
            oled.show()
        except Exception as exc:
            print(f"[display] Flash error: {exc}")
        await asyncio.sleep(duration_s)

    def deinit(self) -> None:
        """Clear screen and release I2C. Safe to call multiple times."""
        if self._enabled:
            try:
                self._oled.fill(0)
                self._oled.show()
            except Exception:
                pass
            try:
                self._i2c.deinit()
            except Exception:
                pass
        print("[display] Deinitialised.")
