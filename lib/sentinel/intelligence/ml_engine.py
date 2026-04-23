"""Micro linear-regression inference engine.

Loads pre-trained weights from /ml_weights.json and predicts optimal
Pomodoro durations using z-score normalisation + linear combination.
No numpy/scipy — pure arithmetic for CircuitPython.

The companion dashboard trains the model offline with scikit-learn
and exports weights to the CIRCUITPY drive.
"""

import json

from sentinel.core.error_observer import ErrorObserver, Severity

# Paths & constants
_WEIGHTS_PATH: str = "/ml_weights.json"

# Safety clamps (same limits as AdaptiveEngine)
_WORK_MIN_S: float = 15.0 * 60
_WORK_MAX_S: float = 45.0 * 60
_BREAK_MIN_S: float = 3.0 * 60
_BREAK_MAX_S: float = 15.0 * 60

# Minimum training samples before ML is trusted
_MIN_SAMPLES: int = 10
# Maximum blend weight (ML never > 60 % of final answer)
_MAX_BLEND: float = 0.6


class MLEngine:
    """Micro linear-regression inference engine for ESP32-S3."""

    def __init__(
        self,
        weights_path: str = _WEIGHTS_PATH,
        error_observer=None,
    ) -> None:
        self._path = weights_path
        self._observer = error_observer

        # Weight storage
        self._feature_names: list = []
        self._scaler_mean: list = []
        self._scaler_std: list = []
        self._work_weights: list = []
        self._work_bias: float = 0.0
        self._break_weights: list = []
        self._break_bias: float = 0.0
        self._r2: float = 0.0
        self._samples: int = 0
        self._ready: bool = False

        # Prediction counter
        self._predict_count: int = 0

        self._load_weights()

    def _load_weights(self) -> None:
        """Load and validate the weight JSON. Stays not-ready on failure."""
        try:
            with open(self._path, "r") as f:
                data = json.load(f)

            # Validate required keys
            required = [
                "feature_names", "scaler_mean", "scaler_std",
                "work_weights", "work_bias",
                "break_weights", "break_bias",
            ]
            for key in required:
                if key not in data:
                    raise KeyError(f"Missing key: {key}")

            n = len(data["feature_names"])
            if (len(data["scaler_mean"]) != n
                    or len(data["scaler_std"]) != n
                    or len(data["work_weights"]) != n
                    or len(data["break_weights"]) != n):
                raise ValueError(
                    f"Dimension mismatch: expected {n} features"
                )

            self._feature_names = data["feature_names"]
            self._scaler_mean = data["scaler_mean"]
            self._scaler_std = data["scaler_std"]
            self._work_weights = data["work_weights"]
            self._work_bias = float(data["work_bias"])
            self._break_weights = data["break_weights"]
            self._break_bias = float(data["break_bias"])
            self._r2 = float(data.get("r2_score", 0.0))
            self._samples = int(
                data.get("trained_samples", 0)
            )
            self._ready = True

            print(
                f"[ml] Weights loaded  features={n}  "
                f"R²={self._r2:.3f}  "
                f"samples={self._samples}  "
                f"blend={self.blend_factor:.2f}"
            )

        except OSError:
            print(
                "[ml] No weights file found — "
                "heuristic-only mode."
            )
        except (KeyError, ValueError, TypeError) as exc:
            print(f"[ml] Invalid weights file: {exc}")
            if self._observer:
                self._observer.report(
                    "ml", Severity.WARNING,
                    f"Weight load failed: {exc}",
                )
        except Exception as exc:
            print(f"[ml] Weight load error: {exc}")

    @property
    def is_ready(self) -> bool:
        return self._ready

    @property
    def blend_factor(self) -> float:
        """How much to weight ML vs heuristic [0.0, 0.6]."""
        if not self._ready:
            return 0.0
        sample_conf = min(1.0, self._samples / 30.0)
        r2_conf = max(0.0, self._r2)
        return min(_MAX_BLEND, sample_conf * r2_conf * _MAX_BLEND)

    @property
    def model_info(self) -> dict:
        """Metadata about the loaded model."""
        return {
            "ready": self._ready,
            "r2": self._r2,
            "samples": self._samples,
            "blend": self.blend_factor,
            "features": len(self._feature_names),
            "predictions": self._predict_count,
        }

    @property
    def predict_count(self) -> int:
        return self._predict_count

    def predict(
        self,
        desk_time_s: float,
        away_time_s: float,
        micro_break_count: int,
        presence_pct: float,
    ):
        """Predict optimal WORK and BREAK durations."""
        if not self._ready:
            return None

        # Build feature vector (order must match training)
        x_raw = [
            desk_time_s,
            away_time_s,
            float(micro_break_count),
            presence_pct,
        ]

        # Z-score normalisation: x_scaled = (x − μ) / σ
        x_scaled = []
        for i, val in enumerate(x_raw):
            std = self._scaler_std[i]
            if std == 0:
                std = 1.0  # avoid division by zero
            x_scaled.append(
                (val - self._scaler_mean[i]) / std
            )

        # Linear prediction: ŷ = Σ(wᵢ · xᵢ) + b
        work_pred = self._work_bias
        break_pred = self._break_bias
        for i in range(len(x_scaled)):
            work_pred += self._work_weights[i] * x_scaled[i]
            break_pred += self._break_weights[i] * x_scaled[i]

        # Clamp to safety rails
        work_pred = max(_WORK_MIN_S, min(_WORK_MAX_S, work_pred))
        break_pred = max(
            _BREAK_MIN_S, min(_BREAK_MAX_S, break_pred)
        )

        self._predict_count += 1
        print(
            f"[ml] Predict #{self._predict_count}  "
            f"work={work_pred / 60:.1f}m  "
            f"break={break_pred / 60:.1f}m  "
            f"(blend={self.blend_factor:.2f})"
        )

        return (work_pred, break_pred)

    def self_test(self) -> bool:
        """Validate inference with dummy input."""
        if not self._ready:
            print("[ml] Self-test: no weights — skipped (OK).")
            return True

        try:
            result = self.predict(600.0, 120.0, 2, 80.0)
            ok = result is not None and len(result) == 2
            status = "PASS" if ok else "FAIL"
            print(f"[ml] Self-test: {status}")
            return ok
        except Exception as exc:
            print(f"[ml] Self-test FAIL: {exc}")
            return False

    @property
    def summary(self) -> str:
        """One-line status for serial or OLED."""
        if not self._ready:
            return "ML:off(heuristic)"
        return (
            f"ML:on R²={self._r2:.2f} "
            f"blend={self.blend_factor:.0%} "
            f"pred={self._predict_count}"
        )
