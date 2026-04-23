"""Tests for sentinel.intelligence.ml_engine module.

Covers:
    - Loading valid weight files
    - Graceful degradation when no weight file exists
    - Invalid weight file handling
    - predict() z-score normalization + linear combination
    - Safety clamps on predictions
    - blend_factor computation
    - model_info property
    - self_test() validation
"""

import json
import os
import tempfile

from sentinel.core.error_observer import ErrorObserver, Severity
from sentinel.intelligence.ml_engine import MLEngine


# ── Fixture: valid weight data ───────────────────────────────

_VALID_WEIGHTS = {
    "model": "linear_regression",
    "version": 1,
    "feature_names": [
        "desk_time_s", "away_time_s",
        "micro_breaks", "presence_pct",
    ],
    "scaler_mean": [600.0, 120.0, 2.0, 80.0],
    "scaler_std": [300.0, 100.0, 1.5, 15.0],
    "work_weights": [0.10, -0.20, -0.15, 0.30],
    "work_bias": 1500.0,
    "break_weights": [-0.05, 0.10, 0.08, -0.15],
    "break_bias": 300.0,
    "r2_score": 0.82,
    "trained_samples": 50,
    "trained_at": "2026-03-05",
}


def _write_weights(path: str, data: dict) -> None:
    """Write weight JSON to a temp file."""
    with open(path, "w") as f:
        json.dump(data, f)


# ═════════════════════════════════════════════════════════════
#  Weight loading
# ═════════════════════════════════════════════════════════════

class TestMLWeightLoading:
    """Verify weight file load / validation."""

    def test_loads_valid_weights(self):
        with tempfile.NamedTemporaryFile(
            suffix=".json", delete=False, mode="w"
        ) as f:
            json.dump(_VALID_WEIGHTS, f)
            path = f.name
        try:
            ml = MLEngine(weights_path=path)
            assert ml.is_ready is True
        finally:
            os.unlink(path)

    def test_graceful_when_file_missing(self):
        ml = MLEngine(weights_path="/nonexistent/weights.json")
        assert ml.is_ready is False
        assert ml.blend_factor == 0.0

    def test_invalid_json_does_not_crash(self):
        with tempfile.NamedTemporaryFile(
            suffix=".json", delete=False, mode="w"
        ) as f:
            f.write("{bad json!!")
            path = f.name
        try:
            ml = MLEngine(weights_path=path)
            assert ml.is_ready is False
        finally:
            os.unlink(path)

    def test_missing_key_reports_error(self):
        bad_weights = dict(_VALID_WEIGHTS)
        del bad_weights["work_bias"]
        with tempfile.NamedTemporaryFile(
            suffix=".json", delete=False, mode="w"
        ) as f:
            json.dump(bad_weights, f)
            path = f.name
        try:
            obs = ErrorObserver()
            ml = MLEngine(weights_path=path,
                          error_observer=obs)
            assert ml.is_ready is False
            assert obs.error_count == 0  # reported as WARNING
        finally:
            os.unlink(path)

    def test_dimension_mismatch(self):
        bad = dict(_VALID_WEIGHTS)
        bad["scaler_mean"] = [1.0, 2.0]  # wrong length
        with tempfile.NamedTemporaryFile(
            suffix=".json", delete=False, mode="w"
        ) as f:
            json.dump(bad, f)
            path = f.name
        try:
            ml = MLEngine(weights_path=path)
            assert ml.is_ready is False
        finally:
            os.unlink(path)


# ═════════════════════════════════════════════════════════════
#  predict()
# ═════════════════════════════════════════════════════════════

class TestMLPredict:
    """Verify prediction logic."""

    def _make_ml(self) -> MLEngine:
        with tempfile.NamedTemporaryFile(
            suffix=".json", delete=False, mode="w"
        ) as f:
            json.dump(_VALID_WEIGHTS, f)
            self._path = f.name
        return MLEngine(weights_path=self._path)

    def teardown_method(self):
        if hasattr(self, "_path") and os.path.exists(self._path):
            os.unlink(self._path)

    def test_predict_returns_tuple(self):
        ml = self._make_ml()
        result = ml.predict(600.0, 120.0, 2, 80.0)
        assert result is not None
        assert len(result) == 2

    def test_predict_returns_none_when_not_ready(self):
        ml = MLEngine(weights_path="/no/file.json")
        assert ml.predict(600, 120, 2, 80) is None

    def test_predict_clamped_to_safety_rails(self):
        ml = self._make_ml()
        result = ml.predict(600, 120, 2, 80)
        assert result is not None
        work_s, break_s = result  # type: ignore[misc]
        assert 15 * 60 <= work_s <= 45 * 60
        assert 3 * 60 <= break_s <= 15 * 60

    def test_predict_count_increments(self):
        ml = self._make_ml()
        assert ml.predict_count == 0
        ml.predict(600, 120, 2, 80)
        assert ml.predict_count == 1
        ml.predict(700, 100, 1, 90)
        assert ml.predict_count == 2

    def test_predict_with_extreme_values(self):
        ml = self._make_ml()
        # Very large values should still produce clamped output
        result = ml.predict(99999, 0, 0, 100)
        assert result is not None
        work_s, break_s = result  # type: ignore[misc]
        assert 15 * 60 <= work_s <= 45 * 60
        assert 3 * 60 <= break_s <= 15 * 60

    def test_predict_with_zero_std(self):
        """A std of 0 should not cause division-by-zero."""
        weights = dict(_VALID_WEIGHTS)
        weights["scaler_std"] = [0.0, 100.0, 1.5, 15.0]
        with tempfile.NamedTemporaryFile(
            suffix=".json", delete=False, mode="w"
        ) as f:
            json.dump(weights, f)
            path = f.name
        try:
            ml = MLEngine(weights_path=path)
            result = ml.predict(600, 120, 2, 80)
            assert result is not None
        finally:
            os.unlink(path)


# ═════════════════════════════════════════════════════════════
#  blend_factor
# ═════════════════════════════════════════════════════════════

class TestBlendFactor:
    """Verify blend_factor computation."""

    def test_blend_zero_when_not_ready(self):
        ml = MLEngine(weights_path="/no/file.json")
        assert ml.blend_factor == 0.0

    def test_blend_within_range(self):
        with tempfile.NamedTemporaryFile(
            suffix=".json", delete=False, mode="w"
        ) as f:
            json.dump(_VALID_WEIGHTS, f)
            path = f.name
        try:
            ml = MLEngine(weights_path=path)
            assert 0.0 <= ml.blend_factor <= 0.6
        finally:
            os.unlink(path)

    def test_blend_increases_with_samples(self):
        """More training samples → higher confidence."""
        low = dict(_VALID_WEIGHTS)
        low["trained_samples"] = 5
        high = dict(_VALID_WEIGHTS)
        high["trained_samples"] = 100

        with tempfile.NamedTemporaryFile(
            suffix=".json", delete=False, mode="w"
        ) as f1:
            json.dump(low, f1)
            p1 = f1.name
        with tempfile.NamedTemporaryFile(
            suffix=".json", delete=False, mode="w"
        ) as f2:
            json.dump(high, f2)
            p2 = f2.name
        try:
            ml_low = MLEngine(weights_path=p1)
            ml_high = MLEngine(weights_path=p2)
            assert ml_high.blend_factor >= ml_low.blend_factor
        finally:
            os.unlink(p1)
            os.unlink(p2)


# ═════════════════════════════════════════════════════════════
#  model_info & self_test
# ═════════════════════════════════════════════════════════════

class TestMLMetadata:
    """Verify model_info and self_test."""

    def test_model_info_fields(self):
        with tempfile.NamedTemporaryFile(
            suffix=".json", delete=False, mode="w"
        ) as f:
            json.dump(_VALID_WEIGHTS, f)
            path = f.name
        try:
            ml = MLEngine(weights_path=path)
            info = ml.model_info
            assert info["ready"] is True
            assert info["r2"] == 0.82
            assert info["samples"] == 50
            assert info["features"] == 4
        finally:
            os.unlink(path)

    def test_self_test_passes(self):
        with tempfile.NamedTemporaryFile(
            suffix=".json", delete=False, mode="w"
        ) as f:
            json.dump(_VALID_WEIGHTS, f)
            path = f.name
        try:
            ml = MLEngine(weights_path=path)
            assert ml.self_test() is True
        finally:
            os.unlink(path)

    def test_self_test_skips_when_not_ready(self):
        ml = MLEngine(weights_path="/no/file.json")
        assert ml.self_test() is True  # graceful skip

    def test_summary_ready(self):
        with tempfile.NamedTemporaryFile(
            suffix=".json", delete=False, mode="w"
        ) as f:
            json.dump(_VALID_WEIGHTS, f)
            path = f.name
        try:
            ml = MLEngine(weights_path=path)
            assert "ML:on" in ml.summary
        finally:
            os.unlink(path)

    def test_summary_not_ready(self):
        ml = MLEngine(weights_path="/no/file.json")
        assert "heuristic" in ml.summary
