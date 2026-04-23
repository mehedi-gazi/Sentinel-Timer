"""Sentinel-Timer · code.py — CircuitPython entry point.

Executed automatically by the ESP32-S3 (Baguette S3) after
``boot.py`` completes.  Instantiates the ``SmartPomodoro``
singleton and hands control to the ``asyncio`` event loop.

Required CircuitPython libraries in ``lib/``:
    * adafruit_ssd1306
    * adafruit_motor
    * adafruit_framebuf  (dependency of adafruit_ssd1306)
    * adafruit_bus_device (dependency of adafruit_ssd1306)
"""

import asyncio

from sentinel.app import SmartPomodoro


def main() -> None:
    """Create the SmartPomodoro singleton and run the event loop.

    Returns:
        None.  Blocks indefinitely under normal operation; the
        board must be power-cycled or reset to exit.
    """
    pomodoro = SmartPomodoro()
    asyncio.run(pomodoro.run())


# CircuitPython executes code.py as __main__; on desktop Python
# this file may be imported by stdlib (pdb → import code) so we
# guard with the standard __name__ check.  Also guard with a
# try/except so import errors surface on the serial console.
try:
    if __name__ in ("__main__", "code", ""):
        main()
except Exception as _boot_exc:
    print("BOOT ERROR:", _boot_exc)
    import traceback
    traceback.print_exception(type(_boot_exc), _boot_exc, _boot_exc.__traceback__)
    raise
