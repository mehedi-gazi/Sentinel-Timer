"""Sentinel-Timer · Standalone Test Runner.

Supports pytest-style test classes (no unittest.TestCase base)
and avoids the stdlib ``code`` module collision caused by the
CircuitPython entry-point ``code.py`` in the project root.

Usage::

    python run_tests.py          # run all
    python run_tests.py -v       # verbose
    python run_tests.py -k timer # filter by keyword
"""

import importlib
import importlib.util
import os
import sys
import time
import traceback
import types
from pathlib import Path
from unittest.mock import MagicMock

# ── 1. Remove project root from sys.path (avoids code.py) ───
PROJECT_ROOT = str(Path(__file__).resolve().parent)
sys.path = [
    p for p in sys.path
    if os.path.normcase(os.path.abspath(p))
    != os.path.normcase(PROJECT_ROOT)
]

# ── 2. Add lib/ so `import sentinel.*` works ────────────────
LIB_DIR = str(Path(__file__).resolve().parent / "lib")
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

# ── 3. Stub CircuitPython-only modules ──────────────────────

def _stub(name: str) -> types.ModuleType:
    mod = types.ModuleType(name)
    sys.modules[name] = mod
    return mod

board = _stub("board")
for pin in ("D5", "D6", "A0", "SCL", "SDA", "NEOPIXEL",
            "IO12", "IO13", "IO15", "IO18", "IO4", "IO5",
            "IO41", "IO42", "IO47", "IO48"):
    setattr(board, pin, pin)

digitalio = _stub("digitalio")
digitalio.DigitalInOut = MagicMock  # type: ignore[attr-defined]
digitalio.Direction = MagicMock()  # type: ignore[attr-defined]
digitalio.Direction.INPUT = 0  # type: ignore[attr-defined]
digitalio.Direction.OUTPUT = 1  # type: ignore[attr-defined]
digitalio.Pull = MagicMock()  # type: ignore[attr-defined]
digitalio.Pull.UP = 0  # type: ignore[attr-defined]

for name in ("pwmio", "busio", "neopixel", "storage", "microcontroller"):
    m = _stub(name)
    for attr in ("PWMOut", "I2C", "NeoPixel", "remount", "reset"):
        setattr(m, attr, MagicMock)

adafruit_motor = _stub("adafruit_motor")
adafruit_motor_servo = _stub("adafruit_motor.servo")
adafruit_motor.servo = adafruit_motor_servo  # type: ignore[attr-defined]
adafruit_motor_servo.Servo = MagicMock  # type: ignore[attr-defined]

ssd = _stub("adafruit_ssd1306")
ssd.SSD1306_I2C = MagicMock  # type: ignore[attr-defined]


# ── 4. Pytest-style test runner ──────────────────────────────

class _Result:
    """Accumulates test outcomes."""
    def __init__(self):
        self.passed = []
        self.failed = []
        self.errors = []

    @property
    def total(self):
        return len(self.passed) + len(self.failed) + len(self.errors)

    @property
    def ok(self):
        return not self.failed and not self.errors


def _collect_tests(mod):
    """Find all Test* classes and their test_ methods."""
    tests = []
    for cls_name in sorted(dir(mod)):
        if not cls_name.startswith("Test"):
            continue
        cls = getattr(mod, cls_name)
        if not isinstance(cls, type):
            continue
        for method_name in sorted(dir(cls)):
            if not method_name.startswith("test_"):
                continue
            fn = getattr(cls, method_name)
            if callable(fn):
                tests.append((cls_name, cls, method_name, fn))
    return tests


def _run_test(cls, method_name, fn, verbose):
    """Run one test. Returns ('pass', None) or ('fail'/'error', tb)."""
    instance = cls()
    setup = getattr(instance, "setup_method", None)
    try:
        if setup:
            setup()
        fn(instance)
    except AssertionError:
        return "fail", traceback.format_exc()
    except Exception:
        return "error", traceback.format_exc()
    finally:
        teardown = getattr(instance, "teardown_method", None)
        if teardown:
            try:
                teardown()
            except Exception:
                pass
    return "pass", None


def main():
    verbose = "-v" in sys.argv
    keyword = None
    for i, arg in enumerate(sys.argv):
        if arg == "-k" and i + 1 < len(sys.argv):
            keyword = sys.argv[i + 1]

    tests_dir = os.path.join(PROJECT_ROOT, "tests")
    test_files = sorted(Path(tests_dir).glob("test_*.py"))

    result = _Result()
    t0 = time.perf_counter()

    print()
    print("=" * 64)
    print("  Sentinel-Timer  |  Test Suite")
    print("  %d test module(s) discovered" % len(test_files))
    print("=" * 64)
    print()

    for tf in test_files:
        module_name = tf.stem
        if keyword and keyword.lower() not in module_name.lower():
            continue

        spec = importlib.util.spec_from_file_location(module_name, str(tf))
        mod = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(mod)
        except Exception:
            print("  X LOAD ERROR: %s" % module_name)
            traceback.print_exc()
            result.errors.append((module_name, traceback.format_exc()))
            continue

        tests = _collect_tests(mod)
        if verbose:
            print("  %s (%d tests)" % (module_name, len(tests)))

        for cls_name, cls, method_name, fn in tests:
            fqn = "%s::%s::%s" % (module_name, cls_name, method_name)
            outcome, tb = _run_test(cls, method_name, fn, verbose)

            if outcome == "pass":
                result.passed.append(fqn)
                if verbose:
                    print("    PASS  %s.%s" % (cls_name, method_name))
                else:
                    print(".", end="", flush=True)
            elif outcome == "fail":
                result.failed.append((fqn, tb))
                if verbose:
                    print("    FAIL  %s.%s" % (cls_name, method_name))
                else:
                    print("F", end="", flush=True)
            else:
                result.errors.append((fqn, tb))
                if verbose:
                    print("    ERR   %s.%s" % (cls_name, method_name))
                else:
                    print("E", end="", flush=True)

    elapsed = time.perf_counter() - t0
    if not verbose:
        print()

    if result.failed:
        print()
        print("-" * 64)
        print("  FAILURES:")
        for fqn, tb in result.failed:
            print()
            print("  >> %s" % fqn)
            for line in tb.strip().splitlines():
                print("    %s" % line)

    if result.errors:
        print()
        print("-" * 64)
        print("  ERRORS:")
        for fqn, tb in result.errors:
            print()
            print("  >> %s" % fqn)
            for line in tb.strip().splitlines():
                print("    %s" % line)

    p = len(result.passed)
    f = len(result.failed)
    e = len(result.errors)
    print()
    print("=" * 64)
    print("  %d passed  |  %d failed  |  %d errors  |  %d total  (%.2fs)" % (p, f, e, result.total, elapsed))
    if result.ok:
        print("  ALL %d TESTS PASSED" % result.total)
    else:
        print("  SOME TESTS FAILED")
    print("=" * 64)
    print()

    sys.exit(0 if result.ok else 1)


if __name__ == "__main__":
    main()
