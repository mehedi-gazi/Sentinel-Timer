"""Tests for sentinel.data.data_logger and sentinel.data.telemetry.

Covers:
    DataLogger:
        - Snapshot returns accumulators
        - on_presence_change micro-break detection
        - on_session_end writes CSV rows
        - flush() partial data
        - summary property

    SessionTelemetry:
        - ARR computation (rolling mean of focus_density)
        - log_session writes rows and updates ARR
        - log_adaptation writes adaptation CSV
        - summary property
"""

import os
import time
import tempfile

from sentinel.core.error_observer import ErrorObserver
from sentinel.data.data_logger import DataLogger
from sentinel.data.telemetry import SessionTelemetry


# ═════════════════════════════════════════════════════════════
#  DataLogger
# ═════════════════════════════════════════════════════════════

class TestDataLoggerSnapshot:
    """Verify snapshot() returns accumulated values."""

    def test_initial_snapshot(self):
        with tempfile.NamedTemporaryFile(
            suffix=".csv", delete=False
        ) as f:
            path = f.name
        try:
            dl = DataLogger(csv_path=path)
            desk, away, breaks = dl.snapshot()
            assert desk == 0.0
            assert away == 0.0
            assert breaks == 0
        finally:
            os.unlink(path)

    def test_snapshot_after_manual_accumulation(self):
        with tempfile.NamedTemporaryFile(
            suffix=".csv", delete=False
        ) as f:
            path = f.name
        try:
            dl = DataLogger(csv_path=path)
            # Manually set accumulators (simulating accumulation)
            dl._desk_time_s = 100.0
            dl._away_time_s = 50.0
            dl._micro_break_count = 3
            desk, away, breaks = dl.snapshot()
            assert desk == 100.0
            assert away == 50.0
            assert breaks == 3
        finally:
            os.unlink(path)


class TestDataLoggerMicroBreaks:
    """Verify micro-break detection via on_presence_change."""

    def test_short_absence_counts_as_micro_break(self):
        with tempfile.NamedTemporaryFile(
            suffix=".csv", delete=False
        ) as f:
            path = f.name
        try:
            dl = DataLogger(csv_path=path)
            # User sits down
            dl.on_presence_change(True)
            # User leaves (start away timer)
            dl.on_presence_change(False)
            # Simulate passage of time for micro-break
            dl._away_start = time.monotonic() - 10.0
            # User returns — 10s absence = micro break
            dl.on_presence_change(True)
            assert dl._micro_break_count == 1
        finally:
            os.unlink(path)

    def test_very_short_absence_not_micro_break(self):
        """Absence < 3s should NOT be a micro-break."""
        with tempfile.NamedTemporaryFile(
            suffix=".csv", delete=False
        ) as f:
            path = f.name
        try:
            dl = DataLogger(csv_path=path)
            dl.on_presence_change(True)
            dl.on_presence_change(False)
            dl._away_start = time.monotonic() - 1.0
            dl.on_presence_change(True)
            assert dl._micro_break_count == 0
        finally:
            os.unlink(path)

    def test_long_absence_not_micro_break(self):
        """Absence > 120s should NOT be a micro-break."""
        with tempfile.NamedTemporaryFile(
            suffix=".csv", delete=False
        ) as f:
            path = f.name
        try:
            dl = DataLogger(csv_path=path)
            dl.on_presence_change(True)
            dl.on_presence_change(False)
            dl._away_start = time.monotonic() - 200.0
            dl.on_presence_change(True)
            assert dl._micro_break_count == 0
        finally:
            os.unlink(path)


class TestDataLoggerSessionEnd:
    """Verify on_session_end writes CSV and resets."""

    def test_writes_csv_row(self):
        with tempfile.NamedTemporaryFile(
            suffix=".csv", delete=False
        ) as f:
            path = f.name
        try:
            dl = DataLogger(csv_path=path)
            dl._desk_time_s = 500.0
            dl._away_time_s = 100.0
            dl._micro_break_count = 2
            dl.on_session_end("WORK", session_id=1)

            with open(path, "r") as f:
                content = f.read()
            assert "WORK" in content
            assert "500.0" in content
        finally:
            os.unlink(path)

    def test_resets_after_session_end(self):
        with tempfile.NamedTemporaryFile(
            suffix=".csv", delete=False
        ) as f:
            path = f.name
        try:
            dl = DataLogger(csv_path=path)
            dl._desk_time_s = 500.0
            dl._away_time_s = 100.0
            dl.on_session_end("WORK", session_id=1)
            desk, away, breaks = dl.snapshot()
            assert desk == 0.0
            assert away == 0.0
            assert breaks == 0
        finally:
            os.unlink(path)


class TestDataLoggerSummary:
    """Verify summary property."""

    def test_summary_format(self):
        with tempfile.NamedTemporaryFile(
            suffix=".csv", delete=False
        ) as f:
            path = f.name
        try:
            dl = DataLogger(csv_path=path)
            dl._desk_time_s = 600.0
            dl._away_time_s = 200.0
            s = dl.summary
            assert "desk=" in s
            assert "away=" in s
            assert "focus=" in s
        finally:
            os.unlink(path)


# ═════════════════════════════════════════════════════════════
#  SessionTelemetry
# ═════════════════════════════════════════════════════════════

class TestSessionTelemetryARR:
    """Verify Attention Retention Rate computation."""

    def test_arr_starts_at_zero(self):
        with tempfile.NamedTemporaryFile(
            suffix=".csv", delete=False
        ) as f:
            path = f.name
        try:
            st = SessionTelemetry(csv_path=path)
            assert st.arr_pct == 0.0
            assert st.arr_session_count == 0
        finally:
            os.unlink(path)

    def test_arr_after_one_session(self):
        with tempfile.NamedTemporaryFile(
            suffix=".csv", delete=False
        ) as f:
            path = f.name
        try:
            st = SessionTelemetry(csv_path=path)
            # 100% focus density → ARR = 100%
            st.log_session(
                session_start_time=0.0, session_id=1,
                target_duration=1500, actual_focus_time=1500,
                interruption_count=0, final_state="WORK",
            )
            assert abs(st.arr_pct - 100.0) < 0.1
            assert st.arr_session_count == 1
        finally:
            os.unlink(path)

    def test_arr_rolling_window(self):
        with tempfile.NamedTemporaryFile(
            suffix=".csv", delete=False
        ) as f:
            path = f.name
        try:
            st = SessionTelemetry(csv_path=path)
            # 5 sessions at 80% focus
            for i in range(5):
                st.log_session(
                    session_start_time=float(i),
                    session_id=i + 1,
                    target_duration=1000,
                    actual_focus_time=800,
                    interruption_count=1,
                    final_state="WORK",
                )
            assert abs(st.arr_pct - 80.0) < 0.5
            assert st.arr_session_count == 5
        finally:
            os.unlink(path)

    def test_arr_window_evicts_old(self):
        """Window size is 5; 6th session evicts the first."""
        with tempfile.NamedTemporaryFile(
            suffix=".csv", delete=False
        ) as f:
            path = f.name
        try:
            st = SessionTelemetry(csv_path=path)
            # 5 sessions at 100% then 1 at 50%
            for i in range(5):
                st.log_session(
                    session_start_time=float(i),
                    session_id=i + 1,
                    target_duration=1000,
                    actual_focus_time=1000,
                    interruption_count=0,
                    final_state="WORK",
                )
            st.log_session(
                session_start_time=5.0, session_id=6,
                target_duration=1000, actual_focus_time=500,
                interruption_count=2, final_state="WORK",
            )
            # Window now has 4×100% + 1×50% = 450/5 = 90%
            assert st.arr_session_count == 5
            assert abs(st.arr_pct - 90.0) < 0.5
        finally:
            os.unlink(path)


class TestSessionTelemetryLog:
    """Verify log_session writes to CSV."""

    def test_csv_contains_session_data(self):
        with tempfile.NamedTemporaryFile(
            suffix=".csv", delete=False
        ) as f:
            path = f.name
        try:
            st = SessionTelemetry(csv_path=path)
            st.log_session(
                session_start_time=100.0, session_id=3,
                target_duration=1500, actual_focus_time=1200,
                interruption_count=2, final_state="WORK",
            )
            with open(path, "r") as f:
                content = f.read()
            assert "WORK" in content
            assert "1500.0" in content
        finally:
            os.unlink(path)


class TestSessionTelemetryAdaptation:
    """Verify log_adaptation writes adaptation CSV."""

    def test_adaptation_csv_written(self):
        with tempfile.NamedTemporaryFile(
            suffix=".csv", delete=False
        ) as f:
            session_path = f.name
        with tempfile.NamedTemporaryFile(
            suffix=".csv", delete=False
        ) as f:
            adapt_path = f.name
        try:
            st = SessionTelemetry(csv_path=session_path)
            st._adapt_path = adapt_path
            st._writable = True
            # Ensure header
            st._ensure_adapt_header()
            st.log_adaptation(
                session_id=1,
                focus_density=800.0,
                focus_ratio=0.85,
                classification="MODERATE",
                fatigue_slope=0.0,
                fatigue_detected=False,
                adapted_work_s=1500.0,
                adapted_short_break_s=300.0,
                adapted_long_break_s=900.0,
            )
            with open(adapt_path, "r") as f:
                content = f.read()
            assert "MODERATE" in content
        finally:
            os.unlink(session_path)
            if os.path.exists(adapt_path):
                os.unlink(adapt_path)


class TestSessionTelemetrySummary:
    """Verify summary property."""

    def test_summary_format(self):
        with tempfile.NamedTemporaryFile(
            suffix=".csv", delete=False
        ) as f:
            path = f.name
        try:
            st = SessionTelemetry(csv_path=path)
            s = st.summary
            assert "ARR=" in s
            assert "rows=" in s
        finally:
            os.unlink(path)
