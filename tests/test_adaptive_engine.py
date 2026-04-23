"""Tests for sentinel.intelligence.adaptive_engine module.

Covers:
    - _Recommendation defaults
    - Per-segment classification (HIGH / MODERATE / LOW)
    - Cross-session Cognitive Fatigue detection
    - EMA smoothing
    - Safety clamps on all three durations
    - Reset to baseline
    - Summary property
"""

from sentinel.intelligence.adaptive_engine import (
    AdaptiveEngine,
    _Recommendation,
)


# ═════════════════════════════════════════════════════════════
#  _Recommendation value object
# ═════════════════════════════════════════════════════════════

class TestRecommendation:
    """Verify default values of _Recommendation."""

    def test_defaults(self):
        r = _Recommendation()
        assert r.work_s == 0.0
        assert r.short_break_s == 0.0
        assert r.long_break_s == 0.0
        assert r.classification == "MODERATE"
        assert r.focus_density == 1.0
        assert r.micro_breaks == 0
        assert r.applied is False
        assert r.fatigue_detected is False
        assert r.fatigue_slope == 0.0


# ═════════════════════════════════════════════════════════════
#  AdaptiveEngine — initial state
# ═════════════════════════════════════════════════════════════

class TestAdaptiveEngineInit:
    """Verify initial state after construction."""

    def test_default_baselines(self):
        e = AdaptiveEngine()
        assert e.eval_count == 0
        assert e.classification == "MODERATE"
        assert not e.fatigue_detected

    def test_custom_baselines(self):
        e = AdaptiveEngine(
            base_work_s=20 * 60,
            base_short_break_s=3 * 60,
            base_long_break_s=10 * 60,
        )
        assert e.eval_count == 0


# ═════════════════════════════════════════════════════════════
#  Layer 1 — Per-segment classification
# ═════════════════════════════════════════════════════════════

class TestLayer1Classification:
    """Verify HIGH / MODERATE / LOW classification rules."""

    def test_high_classification_many_breaks(self):
        """micro_breaks > 3 → HIGH."""
        e = AdaptiveEngine()
        rec = e.evaluate(
            desk_time_s=500, away_time_s=100,
            micro_break_count=5,
        )
        assert rec.classification == "HIGH"

    def test_high_classification_low_ratio(self):
        """focus_ratio < 0.65 → HIGH."""
        e = AdaptiveEngine()
        rec = e.evaluate(
            desk_time_s=300, away_time_s=300,
            micro_break_count=1,
        )
        # ratio = 0.5 < 0.65 → HIGH
        assert rec.classification == "HIGH"

    def test_low_classification(self):
        """micro_breaks ≤ 1 AND ratio ≥ 0.85 → LOW."""
        e = AdaptiveEngine()
        rec = e.evaluate(
            desk_time_s=900, away_time_s=100,
            micro_break_count=0,
        )
        # ratio = 0.9 ≥ 0.85, breaks = 0 ≤ 1 → LOW
        assert rec.classification == "LOW"

    def test_moderate_classification(self):
        """Everything else → MODERATE."""
        e = AdaptiveEngine()
        rec = e.evaluate(
            desk_time_s=750, away_time_s=250,
            micro_break_count=2,
        )
        # ratio = 0.75, breaks = 2 → MODERATE
        assert rec.classification == "MODERATE"


# ═════════════════════════════════════════════════════════════
#  Layer 2 — Cross-session Cognitive Fatigue
# ═════════════════════════════════════════════════════════════

class TestCognitiveFatigue:
    """Verify 3-session sliding window fatigue detection."""

    def test_fatigue_detection_declining_density(self):
        """Three declining FD values below threshold → FATIGUE."""
        e = AdaptiveEngine()
        # Session 1: FD = 500 / (0+1) = 500 < 600 threshold
        e.evaluate(desk_time_s=400, away_time_s=100,
                   micro_break_count=0)
        # Session 2: FD = 400 / (0+1) = 400
        e.evaluate(desk_time_s=300, away_time_s=100,
                   micro_break_count=0)
        # Session 3: FD = 300 / (0+1) = 300  → slope < 0
        rec = e.evaluate(desk_time_s=200, away_time_s=100,
                         micro_break_count=0)
        assert rec.classification == "COGNITIVE_FATIGUE"
        assert rec.fatigue_detected is True
        assert rec.fatigue_slope < 0

    def test_no_fatigue_if_density_above_threshold(self):
        """High FD values should not trigger fatigue."""
        e = AdaptiveEngine()
        # FD = 1500 / 1 = 1500 > 600 threshold
        e.evaluate(desk_time_s=1200, away_time_s=300,
                   micro_break_count=0)
        e.evaluate(desk_time_s=1100, away_time_s=300,
                   micro_break_count=0)
        rec = e.evaluate(desk_time_s=1000, away_time_s=300,
                         micro_break_count=0)
        # Even though slope is negative, FD > 600 → no fatigue
        assert rec.classification != "COGNITIVE_FATIGUE"
        assert rec.fatigue_detected is False

    def test_no_fatigue_before_window_full(self):
        """Fewer than 3 sessions → no fatigue possible."""
        e = AdaptiveEngine()
        rec1 = e.evaluate(desk_time_s=200, away_time_s=100,
                          micro_break_count=0)
        assert rec1.fatigue_detected is False
        rec2 = e.evaluate(desk_time_s=150, away_time_s=100,
                          micro_break_count=0)
        assert rec2.fatigue_detected is False

    def test_fatigue_applies_break_multiplier(self):
        """When fatigued, breaks should increase by 1.5×."""
        e = AdaptiveEngine(
            base_short_break_s=300,  # 5 min
            base_long_break_s=900,   # 15 min
        )
        # Build a declining density history below threshold
        e.evaluate(desk_time_s=400, away_time_s=100,
                   micro_break_count=0)
        e.evaluate(desk_time_s=300, away_time_s=100,
                   micro_break_count=0)
        rec = e.evaluate(desk_time_s=200, away_time_s=100,
                         micro_break_count=0)
        assert rec.fatigue_detected is True
        # Short break should have increased (EMA-smoothed)
        assert rec.short_break_s > 300


# ═════════════════════════════════════════════════════════════
#  EMA smoothing
# ═════════════════════════════════════════════════════════════

class TestEMASmoothing:
    """Verify that recommendations are smoothed via EMA."""

    def test_gradual_adjustment(self):
        """Repeated HIGH should gradually reduce work time."""
        e = AdaptiveEngine(base_work_s=25 * 60)
        recs = []
        for _ in range(3):
            rec = e.evaluate(
                desk_time_s=300, away_time_s=300,
                micro_break_count=5,
            )
            recs.append(rec.work_s)
        # Each should be lower (or equal due to clamp) than prev
        assert recs[-1] <= recs[0]


# ═════════════════════════════════════════════════════════════
#  Safety clamps
# ═════════════════════════════════════════════════════════════

class TestSafetyClamps:
    """Verify durations are clamped within safe ranges."""

    def test_work_never_below_15_min(self):
        e = AdaptiveEngine(base_work_s=15 * 60)
        # Repeated HIGH should reduce, but never below 15 min
        for _ in range(20):
            rec = e.evaluate(
                desk_time_s=200, away_time_s=400,
                micro_break_count=10,
            )
        assert rec.work_s >= 15 * 60

    def test_work_never_above_45_min(self):
        e = AdaptiveEngine(base_work_s=45 * 60)
        # Repeated LOW should increase, but never above 45 min
        for _ in range(20):
            rec = e.evaluate(
                desk_time_s=1400, away_time_s=100,
                micro_break_count=0,
            )
        assert rec.work_s <= 45 * 60

    def test_short_break_clamps(self):
        e = AdaptiveEngine()
        for _ in range(20):
            rec = e.evaluate(
                desk_time_s=200, away_time_s=400,
                micro_break_count=10,
            )
        assert 3 * 60 <= rec.short_break_s <= 15 * 60

    def test_long_break_clamps(self):
        e = AdaptiveEngine()
        for _ in range(20):
            rec = e.evaluate(
                desk_time_s=200, away_time_s=400,
                micro_break_count=10,
            )
        assert 5 * 60 <= rec.long_break_s <= 25 * 60


# ═════════════════════════════════════════════════════════════
#  Reset
# ═════════════════════════════════════════════════════════════

class TestAdaptiveReset:
    """Verify reset() restores baseline."""

    def test_reset_restores_eval_count(self):
        e = AdaptiveEngine()
        e.evaluate(300, 100, 2)
        e.evaluate(300, 100, 2)
        assert e.eval_count == 2
        e.reset()
        assert e.eval_count == 0

    def test_reset_restores_durations(self):
        e = AdaptiveEngine(
            base_work_s=25 * 60,
            base_short_break_s=5 * 60,
        )
        # Push durations away from baseline
        for _ in range(5):
            e.evaluate(200, 400, 10)
        e.reset()
        # After reset, next eval should start from baseline
        rec = e.evaluate(750, 250, 2)
        # MODERATE classification drifts toward baseline (10%)
        # so the value should be very close to baseline
        assert abs(rec.work_s - 25 * 60) < 25 * 60 * 0.15


# ═════════════════════════════════════════════════════════════
#  Summary
# ═════════════════════════════════════════════════════════════

class TestAdaptiveSummary:
    """Verify summary property returns a string."""

    def test_summary_contains_classification(self):
        e = AdaptiveEngine()
        e.evaluate(750, 250, 2)
        assert "MODERATE" in e.summary

    def test_summary_contains_fatigue_flag(self):
        e = AdaptiveEngine()
        e.evaluate(400, 100, 0)
        e.evaluate(300, 100, 0)
        e.evaluate(200, 100, 0)
        if e.fatigue_detected:
            assert "FAT" in e.summary


# ═════════════════════════════════════════════════════════════
#  Edge cases
# ═════════════════════════════════════════════════════════════

class TestAdaptiveEdgeCases:
    """Boundary and edge case scenarios."""

    def test_zero_total_time(self):
        """desk + away = 0 should not crash."""
        e = AdaptiveEngine()
        rec = e.evaluate(0, 0, 0)
        assert rec.classification in (
            "HIGH", "MODERATE", "LOW", "COGNITIVE_FATIGUE"
        )

    def test_all_desk_no_away(self):
        e = AdaptiveEngine()
        rec = e.evaluate(1000, 0, 0)
        assert rec.classification == "LOW"

    def test_all_away_no_desk(self):
        e = AdaptiveEngine()
        rec = e.evaluate(0, 1000, 0)
        assert rec.classification == "HIGH"

    def test_clamp_static_method(self):
        assert AdaptiveEngine._clamp(5, 0, 10) == 5
        assert AdaptiveEngine._clamp(-1, 0, 10) == 0
        assert AdaptiveEngine._clamp(15, 0, 10) == 10
