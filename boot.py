"""Sentinel-Timer · boot.py — Pre-boot filesystem configuration.

Executes **once** before ``code.py`` on every power cycle.

Behaviour:
    * **Default (development):** USB keeps write access so you
      can sync files from your PC with CircuitPythonSync.
      CircuitPython code CANNOT write CSV / telemetry files.
    * **Data-logging mode:** Set ``ENABLE_CP_WRITE = True``
      below.  CircuitPython gets write access but **the PC
      sees CIRCUITPY as read-only** — the sync extension
      will time out until you set it back to ``False``.

Reference:
    https://learn.adafruit.com/circuitpython-essentials/
    circuitpython-storage
"""

import storage

# ── Toggle this flag ─────────────────────────────────────────
# False = PC can write (development / sync mode)
# True  = CircuitPython can write (data-logging mode)
ENABLE_CP_WRITE = False


def configure_filesystem() -> None:
    """Optionally remount the filesystem for CircuitPython writes.

    Only remounts when ``ENABLE_CP_WRITE`` is ``True``.
    """
    if not ENABLE_CP_WRITE:
        print("[boot] USB write access kept (dev mode).")
        return

    try:
        storage.remount("/", readonly=False)
        print("[boot] Filesystem remounted read-write for CP.")
    except RuntimeError as exc:
        print(f"[boot] WARNING: Could not remount: {exc}")


configure_filesystem()
