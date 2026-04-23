"""Servo controller with smooth eased motion.

Pins (ESP32-S3 Baguette):
    Base servo   → IO41
    Holder servo → IO42

All transitions use LERP with easing so servos don't snap.
Async yields between steps keep the event loop responsive.
"""

import math
import time
import board
import pwmio
import asyncio

from sentinel.core.error_observer import ErrorObserver, Severity

try:
    from adafruit_motor import servo as _servo_mod
except ImportError:
    _servo_mod = None
    print("[servo] WARNING: adafruit_motor not installed — "
          "servos disabled.")



def _lerp(a: float, b: float, t: float) -> float:
    """Linear interpolation from a to b, t in [0, 1]."""
    return a + (b - a) * t


def ease_in_out_cubic(t: float) -> float:
    """Cubic ease-in-out. Slow start, fast middle, slow end."""
    if t < 0.5:
        return 4.0 * t * t * t
    p = 2.0 * t - 2.0
    return 0.5 * p * p * p + 1.0


def ease_out_expo(t: float) -> float:
    """Exponential ease-out. Fast start, slow finish."""
    return 1.0 if t >= 1.0 else 1.0 - math.pow(2.0, -10.0 * t)


def ease_in_out_sine(t: float) -> float:
    """Sine ease-in-out."""
    return 0.5 * (1.0 - math.cos(math.pi * t))


def ease_out_sine(t: float) -> float:
    """Sine ease-out: y = sin(t * π/2)."""
    return math.sin(t * math.pi / 2.0)



class Servo:
    """Wraps one PWM servo with angle clamping and smooth moves."""

    def __init__(
        self,
        pin,
        min_angle: float = 0.0,
        max_angle: float = 180.0,
        start_angle: float = 90.0,
        min_pulse: int = 500,
        max_pulse: int = 2500,
        pwm_freq: int = 50,
        error_observer=None,
    ) -> None:
        self._min = min_angle
        self._max = max_angle
        self._current: float = start_angle
        self._observer = error_observer
        self._enabled = _servo_mod is not None

        if self._enabled:
            pwm = pwmio.PWMOut(pin, frequency=pwm_freq, duty_cycle=0)
            self._servo = _servo_mod.Servo(
                pwm,
                min_pulse=min_pulse,
                max_pulse=max_pulse,
                actuation_range=int(max_angle - min_angle),
            )
            self._servo.angle = start_angle
        else:
            self._servo = None

    @property
    def angle(self) -> float:
        """Current servo angle in degrees."""
        return self._current

    @angle.setter
    def angle(self, value: float) -> None:
        """Set angle, clamped to [min, max]."""
        clamped = max(self._min, min(self._max, value))
        self._current = clamped
        if self._servo is not None:
            try:
                self._servo.angle = clamped
            except Exception as exc:
                if self._observer:
                    self._observer.report(
                        "servo", Severity.ERROR,
                        f"PWM write: {exc}",
                    )

    async def move_to(
        self,
        target: float,
        duration_s: float = 1.0,
        steps: int = 50,
        easing=None,
    ) -> None:
        """Smoothly animate to target angle over duration_s using LERP."""
        if easing is None:
            easing = ease_in_out_cubic

        target = max(self._min, min(self._max, target))
        start = self._current

        if abs(start - target) < 0.5:
            return

        step_delay = duration_s / steps

        for i in range(1, steps + 1):
            t = i / steps
            eased_t = easing(t)
            self.angle = _lerp(start, target, eased_t)
            await asyncio.sleep(step_delay)

        self.angle = target

    def deinit(self) -> None:
        """Release PWM. Safe to call multiple times."""
        if self._servo is not None:
            try:
                self._servo.angle = None
            except Exception:
                pass



class ServoController:
    """Manages base + holder servos with named poses and smooth transitions."""

    POSES = {
        "idle":        (90.0,  45.0),
        "work":        (90.0,  30.0),
        "short_break": (90.0,  45.0),
        "long_break":  (90.0,  60.0),
        "alert":       (0.0,   20.0),
    }

    MOTION_PROFILES = {
        "calm":    (1.5,  60, ease_in_out_cubic),
        "gentle":  (2.0,  80, ease_in_out_sine),
        "swift":   (0.8,  40, ease_out_expo),
        "breathe": (3.0, 100, ease_in_out_sine),
        "sinusoidal": (2.5, 100, ease_out_sine),
    }

    def __init__(
        self,
        base_pin=board.IO41,
        holder_pin=board.IO42,
        error_observer=None,
    ) -> None:
        self._observer = error_observer

        self.base = Servo(
            base_pin, start_angle=90.0,
            error_observer=error_observer,
        )
        self.holder = Servo(
            holder_pin, start_angle=45.0,
            error_observer=error_observer,
        )

        self._target_pose: str = "idle"
        self._current_pose: str = "idle"
        self._pose_changed: bool = False
        self._motion_profile: str = "calm"
        self._animating: bool = False
        self._base_tracking: bool = False
        # Last radar scan result: (base_deg, tilt_deg, dist_cm) or None
        self.last_scan_result = None
        self._scanning: bool = False
        self._tilt_tracking: bool = False  # True when locked — suppresses pose holder moves

        print("[servo] Controller initialised  "
              f"base={base_pin}  holder={holder_pin}")

    @property
    def current_pose(self) -> str:
        return self._current_pose

    @property
    def is_animating(self) -> bool:
        return self._animating

    def set_pose(self, name: str, profile: str = "calm") -> None:
        """Queue a pose change. Non-blocking; run() handles animation."""
        if name not in self.POSES:
            if self._observer:
                self._observer.report(
                    "servo", Severity.WARNING,
                    f"Unknown pose '{name}' — ignored",
                )
            return
        if name != self._target_pose:
            self._target_pose = name
            self._motion_profile = (
                profile if profile in self.MOTION_PROFILES
                else "calm"
            )
            self._pose_changed = True

    async def physical_feedback(
        self,
        pose_name: str,
        profile: str = "calm",
    ) -> None:
        """Move both servos to the given pose concurrently."""
        if pose_name not in self.POSES:
            return

        base_target, holder_target = self.POSES[pose_name]
        dur, steps, easing = self.MOTION_PROFILES.get(
            profile, self.MOTION_PROFILES["calm"],
        )

        self._animating = True
        print(f"[servo] -> '{pose_name}' ({profile})  "
              f"base->{base_target} deg  holder->{holder_target} deg  "
              f"{dur}s/{steps}steps")

        try:
            if self._base_tracking and self._tilt_tracking:
                # Tracking owns both axes — skip pose feedback entirely
                self._current_pose = pose_name
                return
            if self._base_tracking:
                # Tracker owns the base — only animate the holder
                await self.holder.move_to(
                    holder_target,
                    duration_s=dur,
                    steps=steps,
                    easing=easing,
                )
            else:
                await asyncio.gather(
                    self.base.move_to(
                        base_target,
                        duration_s=dur,
                        steps=steps,
                        easing=easing,
                    ),
                    self.holder.move_to(
                        holder_target,
                        duration_s=dur,
                        steps=steps,
                        easing=easing,
                    ),
                )
            self._current_pose = pose_name
        except Exception as exc:
            if self._observer:
                self._observer.report(
                    "servo", Severity.ERROR,
                    f"Feedback failed: {exc}",
                )
        finally:
            self._animating = False

    async def _smooth_servo_move(
        self,
        target_angle: float = 90.0,
        start_angle: float = 0.0,
        duration_s: float = 2.5,
        steps: int = 100,
    ) -> None:
        """Sine-eased base servo move. Non-blocking."""
        self.base.angle = start_angle
        step_delay = duration_s / steps

        for i in range(1, steps + 1):
            t = i / steps
            eased = math.sin(t * math.pi / 2.0)
            angle = start_angle + (
                (target_angle - start_angle) * eased
            )
            self.base.angle = angle
            await asyncio.sleep(step_delay)

        self.base.angle = target_angle

    def self_test(self) -> bool:
        """Check that both servos are available. Returns True if OK."""
        if not self.base._enabled or not self.holder._enabled:
            print("[servo] self-test FAILED — driver missing")
            if self._observer:
                self._observer.report(
                    "servo", Severity.ERROR,
                    "adafruit_motor not installed",
                )
            return False
        print("[servo] self-test PASSED")
        return True

    async def run(self) -> None:
        """Main loop — watches for pose changes and animates."""
        print("[servo] Controller task started.")
        while True:
            if self._pose_changed:
                self._pose_changed = False
                await self.physical_feedback(
                    self._target_pose,
                    profile=self._motion_profile,
                )
            await asyncio.sleep(0.05)

    async def tracking_run(self, get_distance_cm) -> None:
        """Sentry: base ALWAYS sweeps 30-150 deg; lock triggers hold then tilt scan."""
        SWEEP_MIN      = 30.0
        SWEEP_MAX      = 150.0
        BASE_DEG_PER_S = 50.0   # base always sweeps at this speed
        TICK_S         = 0.02   # 50 Hz
        LOCK_CM        = 35.0
        UNLOCK_CM      = 50.0
        HOLD_S         = 10.0   # tilt frozen for 10 s after lock
        TILT_MIN       = 20.0
        TILT_MAX       = 65.0
        TILT_CENTRE    = 45.0
        TILT_DEG_PER_S = 12.0   # smooth tilt speed

        PHASE_SWEEP = 0   # base sweeping, tilt centred
        PHASE_HOLD  = 1   # base sweeping, tilt frozen, 10 s timer
        PHASE_TILT  = 2   # base sweeping, tilt oscillating

        self._base_tracking = True
        self._tilt_tracking = False

        phase      = PHASE_SWEEP
        base_angle = 90.0
        base_dir   = 1.0
        tilt_angle = TILT_CENTRE
        tilt_dir   = 1.0
        hold_end   = 0.0
        prev_now   = time.monotonic()

        self.base.angle   = base_angle
        self.holder.angle = TILT_CENTRE
        print("[servo] Sentry started -- base sweeping 30-150 deg.")

        while True:
            now = time.monotonic()
            dt  = min(now - prev_now, 0.1)
            prev_now = now

            # Base ALWAYS sweeps -- independent of phase
            base_angle += base_dir * BASE_DEG_PER_S * dt
            if base_angle >= SWEEP_MAX:
                base_angle = SWEEP_MAX
                base_dir   = -1.0
            elif base_angle <= SWEEP_MIN:
                base_angle = SWEEP_MIN
                base_dir   = 1.0
            self.base.angle = base_angle

            dist = get_distance_cm()

            # SWEEP: tilt centred, waiting for detection
            if phase == PHASE_SWEEP:
                self.holder.angle = TILT_CENTRE
                if 0.0 < dist < LOCK_CM:
                    phase    = PHASE_HOLD
                    hold_end = now + HOLD_S
                    self._tilt_tracking = True
                    print(
                        "[servo] Locked @ base={:.0f}deg "
                        "dist={:.1f}cm -- holding {:.0f}s".format(
                            base_angle, dist, HOLD_S)
                    )

            # HOLD: tilt frozen for 10 s
            elif phase == PHASE_HOLD:
                self.holder.angle = TILT_CENTRE
                if dist < 0 or dist > UNLOCK_CM:
                    phase = PHASE_SWEEP
                    self._tilt_tracking = False
                    tilt_angle = TILT_CENTRE
                    print("[servo] Lost during hold -- back to sweep.")
                elif now >= hold_end:
                    phase      = PHASE_TILT
                    tilt_angle = TILT_CENTRE
                    tilt_dir   = 1.0
                    print("[servo] Hold done -- tilt scan starting.")

            # TILT: base sweeps + tilt oscillates
            elif phase == PHASE_TILT:
                if dist < 0 or dist > UNLOCK_CM:
                    phase = PHASE_SWEEP
                    self._tilt_tracking = False
                    self.holder.angle = TILT_CENTRE
                    tilt_angle = TILT_CENTRE
                    print("[servo] Lost during tilt -- back to sweep.")
                else:
                    tilt_angle += tilt_dir * TILT_DEG_PER_S * dt
                    if tilt_angle >= TILT_MAX:
                        tilt_angle = TILT_MAX
                        tilt_dir   = -1.0
                    elif tilt_angle <= TILT_MIN:
                        tilt_angle = TILT_MIN
                        tilt_dir   = 1.0
                    self.holder.angle = tilt_angle

            await asyncio.sleep(TICK_S)

    async def radar_scan(self, get_distance_cm) -> tuple:
        """Full 2-D radar sweep: 3 tilt angles × base 45–135°.

        Moves the holder through 3 tilt rows (20°, 40°, 60°) and sweeps
        the base across 45–135° (9 steps of 11.25°) at each row, taking
        3 readings per position and keeping the median.

        Returns the best detection as (base_deg, tilt_deg, dist_cm), or
        (-1, -1, -1) if nothing was detected.  Stores the result in
        self.last_scan_result.  Resumes previous holder angle when done.
        """
        BASE_POSITIONS = [45.0, 56.0, 67.0, 79.0, 90.0,
                          101.0, 112.0, 124.0, 135.0]
        TILT_ROWS = [20.0, 40.0, 60.0]
        READS_PER_POS = 3
        SETTLE_S = 0.08   # wait after moving before reading
        MAX_VALID_CM = 80.0

        self._scanning = True
        prev_tilt = self.holder.angle
        best = (-1.0, -1.0, -1.0)
        best_dist = MAX_VALID_CM + 1.0

        print("[servo] Radar scan starting...")

        for tilt in TILT_ROWS:
            self.holder.angle = tilt
            await asyncio.sleep(0.15)

            for base_ang in BASE_POSITIONS:
                self.base.angle = base_ang
                await asyncio.sleep(SETTLE_S)

                # Take READS_PER_POS readings, keep median
                readings = []
                for _ in range(READS_PER_POS):
                    d = get_distance_cm()
                    if 2.0 <= d <= MAX_VALID_CM:
                        readings.append(d)
                    await asyncio.sleep(0.03)

                if readings:
                    readings.sort()
                    median = readings[len(readings) // 2]
                    if median < best_dist:
                        best_dist = median
                        best = (base_ang, tilt, median)

        # Return to previous tilt, park base at 90°
        self.holder.angle = prev_tilt
        self.base.angle = 90.0
        self._scanning = False

        self.last_scan_result = best
        if best[2] > 0:
            print(
                f"[servo] Radar: best detection  "
                f"base={best[0]:.0f}deg  "
                f"tilt={best[1]:.0f}deg  "
                f"dist={best[2]:.1f}cm"
            )
        else:
            print("[servo] Radar: no detection in range.")

        return best

    def deinit(self) -> None:
        """Release both servos. Safe to call multiple times."""
        self.base.deinit()
        self.holder.deinit()
        print("[servo] Deinitialised.")
