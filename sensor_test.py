"""Sentinel-Timer -- sensor_test.py  (pin-scanner edition)

Scans EVERY available GPIO to find which pin is actually
receiving the HC-SR04 echo, in case ECHO is wired to a
different pin than expected.
---------------
Standard HC-SR04 powered at 5V outputs a 5V ECHO signal.
ESP32-S3 GPIO is 3.3V only -- a direct connection often
produces NO readings.  Add a voltage divider on the ECHO wire:

    ECHO (5V) ---[10k]---+---[20k]--- GND
                         |
                    IO36 (3.3V max)

Or use an HC-SR04L / HC-SR04+ (3.3V version) instead.
"""

import time
import board
import digitalio

# ── CONFIG ────────────────────────────────────────────────────
TRIG_PIN     = board.IO5
ECHO_PIN     = board.IO4
THRESHOLD_CM = 80.0
TIMEOUT_NS   = 30_000_000   # 30 ms in nanoseconds

# ── GPIO setup ────────────────────────────────────────────────
trig = digitalio.DigitalInOut(TRIG_PIN)
trig.direction = digitalio.Direction.OUTPUT
trig.value = False

echo = digitalio.DigitalInOut(ECHO_PIN)
echo.direction = digitalio.Direction.INPUT

print()
print("=" * 44)
print("  Sentinel-Timer  |  Sensor Diagnostic")
print("  TRIG=IO5  ECHO=IO4")
print("=" * 44)

# ── Phase 0: Check echo at rest ───────────────────────────────
idle = echo.value
print("[0] Echo idle:", idle, "(should be False/LOW)")
if idle:
    print("    *** Echo is HIGH at rest -- possible 5V damage or short")

# ── Phase 1: 5 manual pulses, check echo toggles ─────────────
print("[1] 5 test triggers -- watching echo pin ...")
rose = []
for i in range(5):
    trig.value = True
    time.sleep(0.00001)
    trig.value = False
    t0 = time.monotonic_ns()
    went_high = False
    while time.monotonic_ns() - t0 < TIMEOUT_NS:
        if echo.value:
            went_high = True
            break
    rose.append(went_high)
    time.sleep(0.06)

high_count = sum(rose)
print("    Echo went HIGH:", high_count, "/ 5 times  ->", rose)

if high_count == 0:
    print()
    print(" *** ECHO NEVER WENT HIGH ***")
    print("     Most likely causes:")
    print("     A) HC-SR04 powered from 5V -- ECHO is 5V logic.")
    print("        ESP32-S3 GPIO is 3.3V only.  Use a voltage")
    print("        divider (10k+20k) or an HC-SR04L.")
    print("     B) TRIG/ECHO wires swapped at the sensor.")
    print("     C) Sensor VCC not connected / sensor faulty.")
    print()

# ── Phase 2: software-timed measurement (3 readings) ─────────
print("[2] Attempting 3 distance reads (software timing) ...")

def measure_sw():
    """Returns (distance_cm, error_code).
    error_code: 0=ok, 1=high-timeout, 2=low-timeout
    """
    trig.value = True
    time.sleep(0.00001)
    trig.value = False

    t0 = time.monotonic_ns()
    while not echo.value:
        if time.monotonic_ns() - t0 > TIMEOUT_NS:
            return -1.0, 1          # echo never went HIGH

    t1 = time.monotonic_ns()
    while echo.value:
        if time.monotonic_ns() - t1 > TIMEOUT_NS:
            return -1.0, 2          # echo never went LOW

    t2 = time.monotonic_ns()
    pulse_us = (t2 - t1) / 1000.0
    dist = pulse_us * 0.0343 / 2.0
    if dist < 2.0 or dist > 400.0:
        return -1.0, 3              # out of range
    return dist, 0

error_labels = {0: "ok", 1: "echo-never-HIGH", 2: "echo-never-LOW", 3: "out-of-range"}
for i in range(3):
    d, err = measure_sw()
    if err == 0:
        print("    Read {:d}: {:.1f} cm".format(i + 1, d))
    else:
        print("    Read {:d}: FAIL -- {}".format(i + 1, error_labels[err]))
    time.sleep(0.1)

# ── Phase 3: pulseio attempt ──────────────────────────────────
print("[3] Attempting pulseio.PulseIn ...")
try:
    import pulseio
    ep = pulseio.PulseIn(ECHO_PIN, maxlen=4, idle_state=False)
    ep.pause()
    trig.value = True
    time.sleep(0.00001)
    trig.value = False
    ep.resume()
    deadline = time.monotonic() + 0.06
    while len(ep) == 0:
        if time.monotonic() > deadline:
            break
    ep.pause()
    if len(ep) > 0:
        raw_us = ep[0]
        dist = raw_us * 0.0343 / 2.0
        print("    pulseio raw_us={:d}  dist={:.1f} cm".format(raw_us, dist))
    else:
        print("    pulseio timeout -- nothing captured")
    ep.deinit()
except Exception as ex:
    print("    pulseio ERROR:", ex)

print()
print("=" * 44)
print("  Continuous reads (Ctrl+C to stop)")
print("=" * 44)
print()

# ── Main loop ─────────────────────────────────────────────────
reading_num = 0
while True:
    reading_num += 1
    samples = []
    for _ in range(3):
        d, err = measure_sw()
        if err == 0:
            samples.append(d)
        time.sleep(0.02)

    if samples:
        samples.sort()
        median = samples[len(samples) // 2]
        status = "AT DESK" if median < THRESHOLD_CM else "AWAY"
        print("#{:4d}  {:6.1f} cm  |  {}".format(reading_num, median, status))
    else:
        print("#{:4d}  --- no echo ---".format(reading_num))

    time.sleep(0.5)


Upload this to the Baguette S3 as ``code.py`` (temporarily
replacing the real one) to verify the HC-SR04 ultrasonic
sensor is wired correctly and detecting your presence.

Wiring:
    HC-SR04 Pin     Baguette S3 Pin
    ───────────     ───────────────
    VCC             3.3 V  (or 5 V if your sensor needs it)
    GND             GND
    TRIG            IO35
    ECHO            IO36

What it does:
    1. Reads the sensor every 0.5 seconds.
    2. Prints the distance to the serial console (REPL).
    3. Tells you if you're "AT DESK" or "AWAY" based on
       whether you're within 80 cm.

How to watch the output:
    - In VS Code: open the Serial Monitor (select the COM port)
    - Or use: Mu Editor → Serial panel
    - Or use: PuTTY / screen / minicom on the COM port
"""

import time
import board
import digitalio
import pulseio

# ── CONFIG -- change these if your wiring is different ───────
TRIG_PIN = board.IO35
ECHO_PIN = board.IO36
THRESHOLD_CM = 80.0        # closer than this = "at desk"

# ── GPIO setup ───────────────────────────────────────────────
trig = digitalio.DigitalInOut(TRIG_PIN)
trig.direction = digitalio.Direction.OUTPUT
trig.value = False

# Hardware-timed pulse measurement (NOT software-polled)
echo_pulses = pulseio.PulseIn(ECHO_PIN, maxlen=4, idle_state=False)
echo_pulses.pause()

print()
print("=" * 40)
print("  Sentinel-Timer  |  Sensor Test")
print("  TRIG=IO35  ECHO=IO36  (pulseio)")
print("=" * 40)
print()

# ── Phase 1: Echo-pin idle check (3 s) ───────────────────────
# If the echo pin is floating or shorted HIGH, warn the user.
raw_echo = digitalio.DigitalInOut(ECHO_PIN)
raw_echo.direction = digitalio.Direction.INPUT
print("[diag] Echo pin idle state:", raw_echo.value,
      " (should be False/LOW)")
if raw_echo.value:
    print("[WARN] Echo pin is HIGH at rest -- check wiring!")
raw_echo.deinit()

# ── Phase 2: Watch for any echo activity (5 triggers) ────────
print("[diag] Firing 5 test pulses and checking echo pin ...")
echo_seen = False
diag_echo = digitalio.DigitalInOut(ECHO_PIN)
diag_echo.direction = digitalio.Direction.INPUT
for i in range(5):
    trig.value = True
    time.sleep(0.00001)
    trig.value = False
    # Poll for 50 ms to see if echo goes HIGH at all
    t0 = time.monotonic()
    while time.monotonic() - t0 < 0.05:
        if diag_echo.value:
            echo_seen = True
            break
    time.sleep(0.06)
diag_echo.deinit()

if echo_seen:
    print("[diag] Echo pin DID go HIGH -- sensor is alive!")
else:
    print("[WARN] Echo pin NEVER went HIGH after 5 triggers.")
    print("       Check: 1) VCC wired to 5V (not 3.3V)")
    print("              2) TRIG/ECHO wires not swapped")
    print("              3) GND connected")
    print("       Continuing anyway ...")
print()
print("  Sit at your desk normally.")
print("  Press Ctrl+C to stop.")
print()


def measure_once():
    """Fire one ultrasonic pulse and measure echo via PulseIn.

    Returns:
        Distance in cm, or -1.0 on timeout.
    """
    echo_pulses.clear()
    echo_pulses.resume()
    time.sleep(0.001)          # 1 ms settle before trigger

    trig.value = True
    time.sleep(0.00001)        # 10 us trigger
    trig.value = False

    # Wait up to 60 ms for hardware to capture the pulse
    deadline = time.monotonic() + 0.06
    while len(echo_pulses) == 0:
        if time.monotonic() > deadline:
            echo_pulses.pause()
            return -1.0

    echo_pulses.pause()
    pulse_us = echo_pulses[0]

    distance_cm = pulse_us * 0.0343 / 2.0
    if distance_cm < 2.0 or distance_cm > 400.0:
        return -1.0
    return distance_cm


# ── Main loop ────────────────────────────────────────────────
reading_num = 0

while True:
    reading_num += 1

    # Take 3 readings and use the median (reduces noise)
    samples = []
    for _ in range(3):
        d = measure_once()
        if d > 0:
            samples.append(d)
        time.sleep(0.02)

    if samples:
        samples.sort()
        median = samples[len(samples) // 2]

        if median < THRESHOLD_CM:
            status = "AT DESK"
        else:
            status = "AWAY"

        print(
            "#{:4d}  {:6.1f} cm  |  {}".format(
                reading_num, median, status
            )
        )
    else:
        print(
            "#{:4d}  --- no echo (check wiring!) ---".format(
                reading_num
            )
        )

    time.sleep(0.5)
