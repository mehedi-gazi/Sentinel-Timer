"""Singleton FSM orchestrator for the Smart Pomodoro Timer.

FSM: BOOTING → IDLE → FOCUS ⇌ BREAK (→ SYSTEM_ERROR on critical fault).
Owns all subsystems and runs them as async tasks.
"""

import time
import asyncio

from sentinel.core.error_observer  import ErrorObserver, Severity
from sentinel.core.timer           import PomodoroTimer
from sentinel.hardware.sensor      import UltrasonicSensor
from sentinel.hardware.servo_ctrl  import ServoController
from sentinel.hardware.display     import DisplayManager
from sentinel.hardware.led_ctrl    import LEDController
from sentinel.hardware.button_ctrl import ButtonHandler
from sentinel.intelligence.adaptive_engine import AdaptiveEngine
from sentinel.intelligence.ml_engine      import MLEngine
from sentinel.data.data_logger     import DataLogger
from sentinel.data.telemetry       import SessionTelemetry


class SmartPomodoro:
    """Singleton FSM orchestrator for the Sentinel-Timer system."""

    # FSM states
    BOOTING: str = "BOOTING"
    IDLE: str = "IDLE"
    FOCUS: str = "FOCUS"
    BREAK: str = "BREAK"
    SYSTEM_ERROR: str = "SYSTEM_ERROR"

    # Valid transitions {from: {to, …}}
    _TRANSITIONS = {
        BOOTING:      {IDLE, SYSTEM_ERROR},
        IDLE:         {FOCUS, SYSTEM_ERROR},
        FOCUS:        {BREAK, IDLE, SYSTEM_ERROR},
        BREAK:        {FOCUS, IDLE, SYSTEM_ERROR},
        SYSTEM_ERROR: {BOOTING, IDLE},
    }

    # Presence detection thresholds
    PRESENCE_NEAR_CM: float = 35.0
    PRESENCE_FAR_CM: float = 50.0
    PRESENCE_AWAY_PAUSE_S: float = 30.0

    # Pose mapping (timer state → servo pose, motion profile)
    _STATE_POSE_MAP = {
        PomodoroTimer.IDLE:        ("idle",        "gentle"),
        PomodoroTimer.WORK:        ("work",        "sinusoidal"),
        PomodoroTimer.SHORT_BREAK: ("short_break", "gentle"),
        PomodoroTimer.LONG_BREAK:  ("long_break",  "breathe"),
        PomodoroTimer.PAUSED:      ("idle",        "gentle"),
    }

    _instance = None
    _initialised: bool = False

    def __new__(cls, *args, **kwargs):
        """Ensure only one instance exists."""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self) -> None:
        if self._initialised:
            return
        self.__class__._initialised = True

        self._state: str = self.BOOTING

        # ErrorObserver (created first — everyone needs it)
        self.error_observer = ErrorObserver()

        # Subsystems
        self.sensor = None
        self.servos = None
        self.display = None
        self.timer = None
        self.logger = None
        self.telemetry = None
        self.engine = None
        self.ml_engine = None
        self.leds = None
        self.buttons = None

        # Coordinator state
        self._present: bool = False
        self._prev_present: bool = False
        self._away_since: float = 0.0
        self._auto_paused: bool = False
        self._prev_timer_state: str = PomodoroTimer.IDLE
        self._seg_start_time: float = 0.0
        self._seg_target_s: float = 0.0
        self._continuous_presence_start: float = 0.0
        self._scan_task = None

        print("[fsm] SmartPomodoro singleton created.")

    @property
    def state(self) -> str:
        return self._state

    def _transition(self, new_state: str) -> bool:
        """Attempt an FSM state transition."""
        allowed = self._TRANSITIONS.get(self._state, set())
        if new_state not in allowed:
            self.error_observer.report(
                "fsm", Severity.WARNING,
                f"Invalid: {self._state} -> {new_state}",
            )
            return False

        old = self._state
        self._state = new_state
        print(f"[fsm] {old} -> {new_state}")

        # Update display error flag
        if self.display:
            self.display.system_error = (
                new_state == self.SYSTEM_ERROR
            )

        return True

    def _boot_sequence(self) -> None:
        """Init and self-test all hardware. Transitions to IDLE or SYSTEM_ERROR."""
        print("[fsm] Boot sequence starting...")
        obs = self.error_observer
        all_ok = True

        # 1. Display (first — so errors can be shown)
        try:
            self.display = DisplayManager(error_observer=obs)
            if not self.display.self_test():
                obs.report("boot", Severity.WARNING,
                           "Display self-test failed — "
                           "running headless.")
                self.display = None
        except Exception as exc:
            obs.report("boot", Severity.WARNING,
                       f"Display init: {exc}")
            self.display = None

        # 2. Ultrasonic sensor
        try:
            self.sensor = UltrasonicSensor(error_observer=obs)
            if not self.sensor.self_test():
                # Sensor failure is non-critical (degrades UX)
                obs.report("boot", Severity.WARNING,
                           "Sensor self-test failed — "
                           "presence detection degraded.")
        except Exception as exc:
            obs.report("boot", Severity.ERROR,
                       f"Sensor init: {exc}")

        # 3. Servo controller
        try:
            self.servos = ServoController(error_observer=obs)
            if not self.servos.self_test():
                obs.report("boot", Severity.WARNING,
                           "Servo self-test failed — "
                           "physical feedback disabled.")
        except Exception as exc:
            obs.report("boot", Severity.ERROR,
                       f"Servo init: {exc}")

        # 4. Pomodoro timer
        self.timer = PomodoroTimer()

        # 5. Data logger
        self.logger = DataLogger(error_observer=obs)

        # 6. Session telemetry
        self.telemetry = SessionTelemetry(error_observer=obs)

        # 7. Adaptive engine
        dur = self.timer.get_durations()
        self.engine = AdaptiveEngine(
            base_work_s=dur[PomodoroTimer.WORK],
            base_short_break_s=dur[PomodoroTimer.SHORT_BREAK],
            base_long_break_s=dur[PomodoroTimer.LONG_BREAK],
        )

        # 8. ML inference engine
        self.ml_engine = MLEngine(error_observer=obs)
        self.ml_engine.self_test()

        # 9. LED controller
        try:
            self.leds = LEDController(error_observer=obs)
            self.leds.self_test()
        except Exception as exc:
            obs.report("boot", Severity.WARNING,
                       f"LED init: {exc}")

        # 10. Button handler
        try:
            self.buttons = ButtonHandler(error_observer=obs)
            self.buttons.self_test()
        except Exception as exc:
            obs.report("boot", Severity.WARNING,
                       f"Button init: {exc}")

        # Transition decision
        if all_ok:
            self._transition(self.IDLE)
            # Auto-start the first 25-min work session immediately
            self.timer.start()
            self._seg_start_time = self.timer.segment_start_time
            self._seg_target_s = self.timer.segment_target_s
            self._transition(self.FOCUS)
            print("[fsm] Boot sequence complete — timer auto-started.")
        else:
            if self.display and self.display._enabled:
                self.display.error_message = (
                    "Boot failed — check HW"
                )
            self._transition(self.SYSTEM_ERROR)
            print("[fsm] Boot sequence FAILED — entering "
                  "SYSTEM_ERROR.")

    async def _coordinator(self) -> None:
        """Main control loop (~10 Hz). Bridges subsystems and drives FSM transitions."""
        print("[fsm] Coordinator task started.")

        while True:
            now = time.monotonic()

            # Check for critical errors → SYSTEM_ERROR
            if (self.error_observer.has_critical()
                    and self._state != self.SYSTEM_ERROR):
                self._transition(self.SYSTEM_ERROR)
                if self.display:
                    events = self.error_observer.get_latest(1)
                    if events:
                        self.display.error_message = str(events[0])

            # SYSTEM_ERROR: hold — short-C clears errors and returns to IDLE
            if self._state == self.SYSTEM_ERROR:
                if self.buttons:
                    _err_evt = self.buttons.pop_event()
                    if _err_evt == ButtonHandler.EVT_SHORT_C:
                        self.error_observer.clear()
                        self.timer.reset()
                        self._auto_paused = False
                        self._transition(self.IDLE)
                        print("[fsm] Error cleared by button reset.")
                if self._state == self.SYSTEM_ERROR:
                    await asyncio.sleep(1.0)
                    continue

            # 1. Presence detection (hysteresis)
            dist = (
                self.sensor.filtered_distance_cm
                if self.sensor else -1
            )
            if dist >= 0:
                if dist < self.PRESENCE_NEAR_CM:
                    self._present = True
                    self._away_since = 0.0
                elif dist > self.PRESENCE_FAR_CM:
                    if self._present:
                        if self._away_since == 0.0:
                            self._away_since = now
                        away_dur = now - self._away_since
                        if away_dur >= self.PRESENCE_AWAY_PAUSE_S:
                            self._present = False

            # 2. Presence edge events
            if self._present != self._prev_present:
                self.logger.on_presence_change(self._present)
                if self._present:
                    self._continuous_presence_start = now
                else:
                    self._continuous_presence_start = 0.0
                self._prev_present = self._present

            # 2b. Button events — drain entire queue each tick
            if self.buttons:
                while True:
                    evt = self.buttons.pop_event()
                    if evt is None:
                        break
                    if evt == ButtonHandler.EVT_SHORT_A:
                        # Right button: start / resume
                        if self.timer.state == PomodoroTimer.PAUSED:
                            self.timer.resume()
                            self._auto_paused = False
                            ts = self.timer.state
                            if ts in (PomodoroTimer.SHORT_BREAK,
                                      PomodoroTimer.LONG_BREAK):
                                self._transition(self.BREAK)
                            else:
                                self._transition(self.FOCUS)
                        elif self.timer.state == PomodoroTimer.IDLE:
                            self.timer.start()
                            self._seg_start_time = (
                                self.timer.segment_start_time
                            )
                            self._seg_target_s = (
                                self.timer.segment_target_s
                            )
                            self._transition(self.FOCUS)
                    elif evt == ButtonHandler.EVT_LONG_A:
                        # Long right: skip to next segment
                        self.timer.skip()
                        print("[fsm] Button skip requested.")
                    elif evt == ButtonHandler.EVT_SHORT_B:
                        # Middle button: stop / pause
                        if self.timer.state in (
                            PomodoroTimer.WORK,
                            PomodoroTimer.SHORT_BREAK,
                            PomodoroTimer.LONG_BREAK,
                        ):
                            self.timer.pause()
                            self._auto_paused = False
                            self._transition(self.IDLE)
                            print("[fsm] Button pause requested.")
                    elif evt == ButtonHandler.EVT_SHORT_C:
                        # Left button: full reset
                        self.timer.reset()
                        self._auto_paused = False
                        self._transition(self.IDLE)
                        print("[fsm] Button reset requested.")

            # 3. FSM: Auto-pause / resume
            if self._state in (self.FOCUS, self.BREAK):
                if not self._present and not self._auto_paused:
                    # User left — auto-pause
                    if (self._away_since > 0 and
                            now - self._away_since
                            >= self.PRESENCE_AWAY_PAUSE_S):
                        self.timer.pause()
                        self._auto_paused = True
                        self._transition(self.IDLE)
                        print("[fsm] Auto-paused (user away).")

            if self._state == self.IDLE and self._auto_paused:
                if self._present:
                    # User returned — resume
                    self.timer.resume()
                    self._auto_paused = False
                    # Resume to the correct FSM state
                    ts = self.timer.state
                    if ts == PomodoroTimer.WORK:
                        self._transition(self.FOCUS)
                    elif ts in (PomodoroTimer.SHORT_BREAK,
                                PomodoroTimer.LONG_BREAK):
                        self._transition(self.BREAK)
                    else:
                        self._transition(self.FOCUS)
                    print("[fsm] Auto-resumed (user back).")

            # 4. Timer state-change handling
            if self.timer.state_changed:
                new_ts = self.timer.state
                prev = self._prev_timer_state

                # Update servo pose
                pose, profile = self._STATE_POSE_MAP.get(
                    new_ts, ("idle", "calm"),
                )
                if self.servos:
                    self.servos.set_pose(pose, profile=profile)

                # Log the segment that just ended
                if prev in (PomodoroTimer.WORK,
                            PomodoroTimer.SHORT_BREAK,
                            PomodoroTimer.LONG_BREAK):

                    # 4a. Snapshot accumulators
                    desk_s, away_s, breaks = self.logger.snapshot()

                    # 4a-i. Pull latest radar scan result into logger
                    if (self.servos
                            and self.servos.last_scan_result
                            and self.servos.last_scan_result[2] > 0):
                        sr = self.servos.last_scan_result
                        self.logger.scan_distance_cm = sr[2]
                        self.logger.scan_angle_deg = sr[0]

                    self.logger.on_session_end(
                        state=prev,
                        session_id=self.timer.session_count,
                    )

                    # 4b. Adaptive evaluation (WORK only)
                    if prev == PomodoroTimer.WORK:
                        rec = self.engine.evaluate(
                            desk_time_s=desk_s,
                            away_time_s=away_s,
                            micro_break_count=breaks,
                        )
                        self.timer.set_durations(
                            work_s=rec.work_s,
                            short_break_s=rec.short_break_s,
                            long_break_s=rec.long_break_s,
                        )
                        # 4b-ii. ML refinement
                        if (self.ml_engine
                                and self.ml_engine.is_ready):
                            total = desk_s + away_s
                            pct = (
                                (desk_s / total * 100)
                                if total > 0 else 0.0
                            )
                            ml_pred = self.ml_engine.predict(
                                desk_time_s=desk_s,
                                away_time_s=away_s,
                                micro_break_count=breaks,
                                presence_pct=pct,
                            )
                            if ml_pred:
                                bf = (
                                    self.ml_engine.blend_factor
                                )
                                rec.work_s = (
                                    (1 - bf) * rec.work_s
                                    + bf * ml_pred[0]
                                )
                                rec.short_break_s = (
                                    (1 - bf)
                                    * rec.short_break_s
                                    + bf * ml_pred[1]
                                )
                                print(
                                    f"[ml] Blended "
                                    f"bf={bf:.2f} -> "
                                    f"work="
                                    f"{rec.work_s/60:.1f}m "
                                    f"brk="
                                    f"{rec.short_break_s/60:.1f}m"
                                )

                        rec.applied = True

                        # 4b-iii. Log adaptation to telemetry.csv
                        self.telemetry.log_adaptation(
                            session_id=(
                                self.timer.session_count
                            ),
                            focus_density=(
                                rec.session_focus_density
                            ),
                            focus_ratio=rec.focus_density,
                            classification=(
                                rec.classification
                            ),
                            fatigue_slope=rec.fatigue_slope,
                            fatigue_detected=(
                                rec.fatigue_detected
                            ),
                            adapted_work_s=rec.work_s,
                            adapted_short_break_s=(
                                rec.short_break_s
                            ),
                            adapted_long_break_s=(
                                rec.long_break_s
                            ),
                        )

                    # 4c. Session telemetry
                    self.telemetry.log_session(
                        session_start_time=self._seg_start_time,
                        session_id=self.timer.session_count,
                        target_duration=self._seg_target_s,
                        actual_focus_time=desk_s,
                        interruption_count=breaks,
                        final_state=prev,
                    )

                # Capture metadata for the NEW segment
                self._seg_start_time = (
                    self.timer.segment_start_time
                )
                self._seg_target_s = self.timer.segment_target_s
                self._prev_timer_state = new_ts

                # Fire radar scan at the start of each new segment
                if (self.servos and self.sensor
                        and not self.servos._scanning):
                    self._scan_task = asyncio.create_task(
                        self.servos.radar_scan(
                            lambda: self.sensor.filtered_distance_cm
                        )
                    )

                # FSM transition based on new timer state
                if new_ts == PomodoroTimer.WORK:
                    if self._state != self.FOCUS:
                        self._transition(self.FOCUS)
                elif new_ts in (PomodoroTimer.SHORT_BREAK,
                                PomodoroTimer.LONG_BREAK):
                    if self._state != self.BREAK:
                        self._transition(self.BREAK)

            # 5. Feed live data to logger & display
            if self.sensor:
                self.logger.current_distance_cm = (
                    self.sensor.filtered_distance_cm
                )
            self.logger.current_state = self.timer.state
            self.logger.current_session_id = (
                self.timer.session_count
            )

            if self.display:
                self.display.timer_label = (
                    self.timer.friendly_state()
                )
                self.display.timer_mm_ss = (
                    self.timer.remaining_mm_ss
                )
                self.display.progress = self.timer.progress
                self.display.session_count = (
                    self.timer.session_count
                )
                self.display.distance_cm = (
                    self.sensor.filtered_distance_cm
                    if self.sensor else -1.0
                )
                self.display.presence = self._present
                self.display.is_focus = (
                    self._state == self.FOCUS
                )

                # Continuous presence for deep-focus trigger
                if (self._present
                        and self._continuous_presence_start > 0):
                    self.display.continuous_presence_s = (
                        now - self._continuous_presence_start
                    )
                else:
                    self.display.continuous_presence_s = 0.0

                self.display.sensor_ok = (
                    self.sensor is not None
                    and (self.sensor.error_count == 0
                         or self.sensor.reliability_pct > 80.0)
                )

                self.display.arr_pct = self.telemetry.arr_pct
                self.display.status_line = self.engine.summary

            # 6. LED state update
            if self.leds:
                if self._state == self.SYSTEM_ERROR:
                    self.leds.set_state("ERROR")
                elif self._state == self.FOCUS:
                    self.leds.set_state("FOCUS")
                elif self._state == self.BREAK:
                    self.leds.set_state("BREAK")
                elif self._state == self.IDLE:
                    if self._auto_paused:
                        self.leds.set_state("PAUSED")
                    else:
                        self.leds.set_state("IDLE")

            await asyncio.sleep(0.1)

    async def run(self) -> None:
        """Boot, then launch all subsystem tasks concurrently."""
        # Synchronous boot
        self._boot_sequence()

        if self._state == self.SYSTEM_ERROR:
            print("[fsm] System is in ERROR — running "
                  "display-only loop.")
            if self.display:
                await self.display.run()
            return

        # Build task list
        tasks = [self._coordinator()]

        if self.sensor:
            tasks.append(self.sensor.run())
        if self.servos:
            tasks.append(self.servos.run())
        if self.servos and self.sensor:
            tasks.append(self.servos.tracking_run(
                lambda: self.sensor.filtered_distance_cm
            ))
        if self.display:
            tasks.append(self.display.run())
        tasks.append(self.timer.run())
        tasks.append(self.logger.run())
        if self.leds:
            tasks.append(self.leds.run())
        if self.buttons:
            tasks.append(self.buttons.run())

        print(f"[fsm] Launching {len(tasks)} tasks...")

        try:
            await asyncio.gather(*tasks)
        except KeyboardInterrupt:
            print("\n[fsm] Interrupted.")
        except Exception as exc:
            print(f"[fsm] Fatal: {exc}")
            self.error_observer.report(
                "fsm", Severity.CRITICAL,
                f"Fatal loop error: {exc}",
            )
        finally:
            self._shutdown()

    def _shutdown(self) -> None:
        """Flush data, release hardware, and log shutdown."""
        print("[fsm] Shutting down...")
        if self.logger:
            self.logger.flush()
        if self.telemetry:
            self.telemetry.flush()
        if self.sensor:
            self.sensor.deinit()
        if self.servos:
            self.servos.deinit()
        if self.display:
            self.display.deinit()
        if self.leds:
            self.leds.deinit()
        if self.buttons:
            self.buttons.deinit()
        print("[fsm] Goodbye.")
