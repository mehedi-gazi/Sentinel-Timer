"""Heuristic fatigue adapter for Pomodoro durations.

Two-layer classification:
  Layer 1 — Per-segment cognitive load (HIGH / MODERATE / LOW).
  Layer 2 — Cross-session cognitive fatigue via Focus Density slope.

Safety rails clamp work to [15, 45] min, short break [3, 15] min,
long break [5, 25] min. EMA smoothing (α = 0.6) prevents wild swings.
"""


class _Recommendation:
    """Value object returned by AdaptiveEngine.evaluate()."""

    __slots__ = (
        "work_s", "short_break_s", "long_break_s",
        "classification", "focus_density",
        "micro_breaks", "applied",
        "session_focus_density", "fatigue_detected",
        "fatigue_slope",
    )

    def __init__(self) -> None:
        self.work_s: float = 0.0
        self.short_break_s: float = 0.0
        self.long_break_s: float = 0.0
        self.classification: str = "MODERATE"
        self.focus_density: float = 1.0
        self.micro_breaks: int = 0
        self.applied: bool = False
        self.session_focus_density: float = 0.0
        self.fatigue_detected: bool = False
        self.fatigue_slope: float = 0.0


class AdaptiveEngine:
    """Heuristic engine that recommends Pomodoro duration adjustments."""

    # Classification thresholds
    MICRO_BREAK_HIGH_THRESHOLD: int = 3
    FOCUS_DENSITY_LOW_THRESHOLD: float = 0.65
    FOCUS_DENSITY_HI_THRESHOLD: float = 0.85

    # Cognitive Fatigue detection (cross-session)
    FATIGUE_WINDOW: int = 3
    FATIGUE_DENSITY_THRESHOLD: float = 600.0
    FATIGUE_BREAK_MULT: float = 1.50
    FATIGUE_WORK_CAP_S: float = 25.0 * 60

    # Adjustment multipliers
    HIGH_BREAK_MULT: float = 1.20
    HIGH_WORK_MULT: float = 0.90
    LOW_BREAK_MULT: float = 0.90
    LOW_WORK_MULT: float = 1.05

    # Hard clamps (seconds)
    WORK_MIN_S: float = 15.0 * 60
    WORK_MAX_S: float = 45.0 * 60
    SHORT_BREAK_MIN_S: float = 3.0 * 60
    SHORT_BREAK_MAX_S: float = 15.0 * 60
    LONG_BREAK_MIN_S: float = 5.0 * 60
    LONG_BREAK_MAX_S: float = 25.0 * 60

    # EMA weight
    EMA_ALPHA: float = 0.6

    def __init__(
        self,
        base_work_s: float = 25.0 * 60,
        base_short_break_s: float = 5.0 * 60,
        base_long_break_s: float = 15.0 * 60,
    ) -> None:
        self._base_work = base_work_s
        self._base_short = base_short_break_s
        self._base_long = base_long_break_s

        self._cur_work = base_work_s
        self._cur_short = base_short_break_s
        self._cur_long = base_long_break_s

        self._last_rec = _Recommendation()
        self._eval_count = 0

        # Cognitive Fatigue history ring
        self._density_history = []
        self._fatigue_active: bool = False

        print(
            f"[adaptive] Initialised  "
            f"work={base_work_s / 60:.0f}m  "
            f"short={base_short_break_s / 60:.0f}m  "
            f"long={base_long_break_s / 60:.0f}m"
        )

    @property
    def last_recommendation(self) -> _Recommendation:
        return self._last_rec

    @property
    def classification(self) -> str:
        return self._last_rec.classification

    @property
    def focus_density(self) -> float:
        return self._last_rec.focus_density

    @property
    def eval_count(self) -> int:
        return self._eval_count

    @property
    def fatigue_detected(self) -> bool:
        return self._fatigue_active


    def evaluate(
        self,
        desk_time_s: float,
        away_time_s: float,
        micro_break_count: int,
    ) -> _Recommendation:
        """Classify cognitive load and compute adapted durations."""
        self._eval_count += 1

        # Layer 1: Per-segment cognitive load

        # 1a. Focus ratio (per-segment)
        total = desk_time_s + away_time_s
        focus_ratio = (desk_time_s / total) if total > 0 else 1.0

        # 1b. Focus Density (cross-session metric)
        #     FD = TotalSessionTime / (InterruptionCount + 1)
        session_fd = total / (micro_break_count + 1)

        # 1c. Push to 3-session history ring
        hist = self._density_history
        hist.append(session_fd)
        if len(hist) > self.FATIGUE_WINDOW:
            hist.pop(0)

        # 2. Per-segment classification
        if (micro_break_count > self.MICRO_BREAK_HIGH_THRESHOLD
                or focus_ratio < self.FOCUS_DENSITY_LOW_THRESHOLD):
            classification = "HIGH"
        elif (micro_break_count <= 1
              and focus_ratio >= self.FOCUS_DENSITY_HI_THRESHOLD):
            classification = "LOW"
        else:
            classification = "MODERATE"

        # Layer 2: Cross-session Cognitive Fatigue detection
        fatigue_slope = 0.0
        fatigue_triggered = False

        if len(hist) >= self.FATIGUE_WINDOW:
            # Linear-regression-inspired slope = mean(Δd)
            deltas = [
                hist[i + 1] - hist[i]
                for i in range(len(hist) - 1)
            ]
            fatigue_slope = sum(deltas) / len(deltas)

            all_below = all(
                d < self.FATIGUE_DENSITY_THRESHOLD
                for d in hist
            )

            if fatigue_slope < 0 and all_below:
                fatigue_triggered = True
                classification = "COGNITIVE_FATIGUE"
                print(
                    f"[adaptive] WARNING: COGNITIVE FATIGUE detected  "
                    f"slope={fatigue_slope:.1f}  "
                    f"history={[round(d, 1) for d in hist]}"
                )

        self._fatigue_active = fatigue_triggered

        # 3. Raw multiplier targets
        if classification == "COGNITIVE_FATIGUE":
            # Response: break ×1.5, work capped to 25 min
            raw_work = min(
                self._cur_work, self.FATIGUE_WORK_CAP_S,
            )
            raw_short = (
                self._cur_short * self.FATIGUE_BREAK_MULT
            )
            raw_long = (
                self._cur_long * self.FATIGUE_BREAK_MULT
            )
        elif classification == "HIGH":
            raw_work = self._cur_work * self.HIGH_WORK_MULT
            raw_short = self._cur_short * self.HIGH_BREAK_MULT
            raw_long = self._cur_long * self.HIGH_BREAK_MULT
        elif classification == "LOW":
            raw_work = self._cur_work * self.LOW_WORK_MULT
            raw_short = self._cur_short * self.LOW_BREAK_MULT
            raw_long = self._cur_long * self.LOW_BREAK_MULT
        else:
            raw_work = (
                self._cur_work
                + (self._base_work - self._cur_work) * 0.1
            )
            raw_short = (
                self._cur_short
                + (self._base_short - self._cur_short) * 0.1
            )
            raw_long = (
                self._cur_long
                + (self._base_long - self._cur_long) * 0.1
            )

        # 4. EMA smoothing
        a = self.EMA_ALPHA
        smooth_work = a * raw_work + (1 - a) * self._cur_work
        smooth_short = a * raw_short + (1 - a) * self._cur_short
        smooth_long = a * raw_long + (1 - a) * self._cur_long

        # 5. Clamp to safety rails
        work_cap = (
            self.FATIGUE_WORK_CAP_S
            if fatigue_triggered
            else self.WORK_MAX_S
        )
        self._cur_work = self._clamp(
            smooth_work, self.WORK_MIN_S, work_cap,
        )
        self._cur_short = self._clamp(
            smooth_short, self.SHORT_BREAK_MIN_S,
            self.SHORT_BREAK_MAX_S,
        )
        self._cur_long = self._clamp(
            smooth_long, self.LONG_BREAK_MIN_S,
            self.LONG_BREAK_MAX_S,
        )

        # 6. Build recommendation
        rec = _Recommendation()
        rec.work_s = self._cur_work
        rec.short_break_s = self._cur_short
        rec.long_break_s = self._cur_long
        rec.classification = classification
        rec.focus_density = focus_ratio
        rec.micro_breaks = micro_break_count
        rec.applied = False
        rec.session_focus_density = session_fd
        rec.fatigue_detected = fatigue_triggered
        rec.fatigue_slope = fatigue_slope

        self._last_rec = rec

        print(
            f"[adaptive] #{self._eval_count}  "
            f"ratio={focus_ratio:.2f}  "
            f"FD={session_fd:.1f}  "
            f"breaks={micro_break_count}  "
            f"-> {classification}  "
            f"work={self._cur_work / 60:.1f}m  "
            f"brk={self._cur_short / 60:.1f}m/"
            f"{self._cur_long / 60:.1f}m"
        )

        return rec

    def reset(self) -> None:
        """Return all durations to the original baseline."""
        self._cur_work = self._base_work
        self._cur_short = self._base_short
        self._cur_long = self._base_long
        self._eval_count = 0
        print("[adaptive] Reset to baseline.")

    @staticmethod
    def _clamp(value: float, lo: float, hi: float) -> float:
        """Clamp value to [lo, hi]."""
        return max(lo, min(hi, value))

    @property
    def summary(self) -> str:
        """One-line status for the OLED debug screen."""
        r = self._last_rec
        fatigue = " !FAT" if self._fatigue_active else ""
        return (
            f"{r.classification} "
            f"W{self._cur_work / 60:.0f} "
            f"B{self._cur_short / 60:.0f}/"
            f"{self._cur_long / 60:.0f}"
            f"{fatigue}"
        )
