"""hw_test.py -- Hardware bringup test.
Tests in sequence: OLED -> Servo -> HC-SR04 sensor.
Deploy as code.py on CIRCUITPY.
"""

import time
import board
import busio
import digitalio
import pwmio

# ════════════════════════════════════════════
# PHASE 1 — OLED
# ════════════════════════════════════════════
print("\n[1] OLED...")
oled = None
try:
    import adafruit_ssd1306
    i2c = busio.I2C(board.IO48, board.IO47)
    # wait for I2C ready
    timeout = time.monotonic() + 3
    while not i2c.try_lock():
        if time.monotonic() > timeout:
            break
    addrs = i2c.scan()
    i2c.unlock()
    print("    I2C devices found:", [hex(a) for a in addrs])

    oled = adafruit_ssd1306.SSD1306_I2C(128, 64, i2c)
    oled.fill(0)

    # Draw border
    for x in range(128):
        oled.pixel(x, 0, 1)
        oled.pixel(x, 63, 1)
    for y in range(64):
        oled.pixel(0, y, 1)
        oled.pixel(127, y, 1)

    oled.text("Sentinel-Timer", 8, 10, 1)
    oled.text("HW Test v1", 18, 24, 1)
    oled.text("OLED  OK!", 28, 40, 1)
    oled.show()
    print("    OLED OK - you should see text on screen")
except Exception as e:
    print("    OLED FAIL:", e)

time.sleep(2)

# ════════════════════════════════════════════
# PHASE 2 — SERVOS
# ════════════════════════════════════════════
print("[2] Servos (IO41=base, IO42=holder)...")

if oled:
    oled.fill(0)
    oled.text("SERVO TEST", 22, 10, 1)
    oled.text("Watch them move!", 4, 28, 1)
    oled.show()

try:
    from adafruit_motor import servo as servo_mod

    pwm41 = pwmio.PWMOut(board.IO41, duty_cycle=0, frequency=50)
    pwm42 = pwmio.PWMOut(board.IO42, duty_cycle=0, frequency=50)
    base   = servo_mod.Servo(pwm41, min_pulse=500, max_pulse=2500)
    holder = servo_mod.Servo(pwm42, min_pulse=500, max_pulse=2500)

    # Sweep 0 -> 90 -> 180 -> 90 -> 0
    steps = list(range(0, 181, 5)) + list(range(180, -1, -5))
    print("    Sweeping 0->180->0 on both servos ...")
    for angle in steps:
        base.angle   = angle
        holder.angle = angle
        time.sleep(0.02)

    base.angle   = 90
    holder.angle = 90
    time.sleep(0.5)
    pwm41.deinit()
    pwm42.deinit()
    print("    Servos OK")

    if oled:
        oled.fill(0)
        oled.text("SERVO  OK!", 22, 28, 1)
        oled.show()
    time.sleep(1)

except Exception as e:
    print("    Servo FAIL:", e)

# ════════════════════════════════════════════
# PHASE 3 — HC-SR04 (IO35=TRIG, IO36=ECHO)
# ════════════════════════════════════════════
print("[3] Sensor (TRIG=IO5, ECHO=IO4)...")
print("    If no echo: move VCC to 3.3V pin (not 5V)")

if oled:
    oled.fill(0)
    oled.text("SENSOR TEST", 16, 5, 1)
    oled.text("TRIG=IO5", 16, 22, 1)
    oled.text("ECHO=IO4", 16, 32, 1)
    oled.text("VCC->3.3V if fail", 0, 48, 1)
    oled.show()

time.sleep(1)

trig = digitalio.DigitalInOut(board.IO5)
trig.direction = digitalio.Direction.OUTPUT
trig.value = False

echo = digitalio.DigitalInOut(board.IO4)
echo.direction = digitalio.Direction.INPUT

# Diagnostic: check echo idle state
idle = echo.value
print("    Echo idle (should be False):", idle)
if idle:
    print("    *** Echo pin HIGH at rest -- possible 5V signal or short")
    if oled:
        oled.fill(0)
        oled.text("ECHO=HIGH idle", 4, 10, 1)
        oled.text("5V->3.3V on VCC", 2, 28, 1)
        oled.show()
    time.sleep(2)

TIMEOUT_NS = 30_000_000

def measure():
    trig.value = True
    time.sleep(0.00001)
    trig.value = False
    t0 = time.monotonic_ns()
    while not echo.value:
        if time.monotonic_ns() - t0 > TIMEOUT_NS:
            return -1
    t1 = time.monotonic_ns()
    while echo.value:
        if time.monotonic_ns() - t1 > TIMEOUT_NS:
            return -2
    return (time.monotonic_ns() - t1) / 1000 * 0.0343 / 2.0

print("    Reading... (Ctrl+C to stop)")
print()
fail_streak = 0
n = 0
while True:
    n += 1
    d = measure()
    if d > 0:
        fail_streak = 0
        status = "AT DESK" if d < 80 else "AWAY"
        print("#{:4d}  {:6.1f} cm  {}".format(n, d, status))
        if oled:
            oled.fill(0)
            oled.text("SENSOR LIVE", 16, 5, 1)
            oled.text("{:.1f} cm".format(d), 32, 24, 1)
            oled.text(status, 38, 44, 1)
            oled.show()
    else:
        fail_streak += 1
        err = "no-HIGH" if d == -1 else "no-LOW"
        print("#{:4d}  --- echo {} ---".format(n, err))
        if oled:
            oled.fill(0)
            if fail_streak < 5:
                oled.text("no echo yet", 16, 10, 1)
                oled.text("(" + err + ")", 20, 28, 1)
            else:
                oled.text("Move VCC to", 16, 10, 1)
                oled.text("3.3V pin!", 26, 28, 1)
            oled.show()
    time.sleep(0.5)
