"""Sentinel-Timer · Test Configuration.

Adds ``lib/`` to ``sys.path`` so pytest can import the
``sentinel`` package, and stubs out CircuitPython-only modules
that don't exist on a desktop Python installation.
"""

import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

# ── Add lib/ to the import path ──────────────────────────────
_LIB_DIR = str(Path(__file__).resolve().parent.parent / "lib")
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)

# ── Stub CircuitPython-only modules ──────────────────────────
# These modules only exist on the ESP32-S3 board.  We create
# lightweight fakes so that `import board` etc. don't crash.

_STUBS: dict[str, types.ModuleType] = {}


def _stub(name: str) -> types.ModuleType:
    """Create and register a fake module."""
    mod = types.ModuleType(name)
    _STUBS[name] = mod
    sys.modules[name] = mod
    return mod


# board — pin constants (must cover every board.XXX used in hardware/)
board = _stub("board")
board.D5 = "D5"  # type: ignore[attr-defined]
board.D6 = "D6"  # type: ignore[attr-defined]
board.A0 = "A0"  # type: ignore[attr-defined]
board.SCL = "SCL"  # type: ignore[attr-defined]
board.SDA = "SDA"  # type: ignore[attr-defined]
board.NEOPIXEL = "NEOPIXEL"  # type: ignore[attr-defined]
board.IO5 = "IO5"  # type: ignore[attr-defined]
board.IO4 = "IO4"  # type: ignore[attr-defined]
board.IO41 = "IO41"  # type: ignore[attr-defined]
board.IO42 = "IO42"  # type: ignore[attr-defined]
board.IO12 = "IO12"  # type: ignore[attr-defined]
board.IO15 = "IO15"  # type: ignore[attr-defined]
board.IO18 = "IO18"  # type: ignore[attr-defined]
board.IO47 = "IO47"  # type: ignore[attr-defined]
board.IO48 = "IO48"  # type: ignore[attr-defined]

# digitalio
digitalio = _stub("digitalio")
digitalio.DigitalInOut = MagicMock  # type: ignore[attr-defined]
digitalio.Direction = MagicMock()  # type: ignore[attr-defined]
digitalio.Direction.INPUT = 0  # type: ignore[attr-defined]
digitalio.Direction.OUTPUT = 1  # type: ignore[attr-defined]
digitalio.Pull = MagicMock()  # type: ignore[attr-defined]
digitalio.Pull.UP = 0  # type: ignore[attr-defined]

# pwmio
pwmio = _stub("pwmio")
pwmio.PWMOut = MagicMock  # type: ignore[attr-defined]

# busio
busio = _stub("busio")
busio.I2C = MagicMock  # type: ignore[attr-defined]

# neopixel
neopixel = _stub("neopixel")
neopixel.NeoPixel = MagicMock  # type: ignore[attr-defined]

# adafruit_motor
adafruit_motor = _stub("adafruit_motor")
adafruit_motor_servo = _stub("adafruit_motor.servo")
adafruit_motor.servo = adafruit_motor_servo  # type: ignore[attr-defined]
adafruit_motor_servo.Servo = MagicMock  # type: ignore[attr-defined]

# adafruit_ssd1306
adafruit_ssd1306 = _stub("adafruit_ssd1306")
adafruit_ssd1306.SSD1306_I2C = MagicMock  # type: ignore[attr-defined]

# microcontroller
microcontroller = _stub("microcontroller")
microcontroller.reset = MagicMock()  # type: ignore[attr-defined]

# storage
storage = _stub("storage")
storage.remount = MagicMock()  # type: ignore[attr-defined]
