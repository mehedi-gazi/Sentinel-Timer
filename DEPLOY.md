# Sentinel-Timer — Deployment Guide (Baguette S3)

A step-by-step beginner guide to getting the code running on your
**Unexpected Maker FeatherS3 / Baguette S3** (ESP32-S3) board.

---

## Step 0 — What You Need

| Item | Notes |
|------|-------|
| Baguette S3 board | ESP32-S3, USB-C |
| HC-SR04 ultrasonic sensor | 4-pin module (VCC, TRIG, ECHO, GND) |
| Breadboard + jumper wires | For connections |
| USB-C data cable | **Data** cable, not charge-only! |
| Computer with VS Code | Or Mu Editor |

---

## Step 1 — Install CircuitPython on the Board

> Skip this if CircuitPython is already installed (board shows up
> as a **CIRCUITPY** USB drive when plugged in).

1. Go to <https://circuitpython.org/downloads> and search for your
   exact board (e.g. "FeatherS3" or "BaguetteS3").
2. Download the latest **stable** `.uf2` file (9.x recommended).
3. Plug in your board while holding the **BOOT** button.
   - It appears as a **\*S3BOOT** or **UFTHRS3BOOT** USB drive.
4. Drag-and-drop the `.uf2` file onto that drive.
5. The board reboots and now shows up as **CIRCUITPY**.

---

## Step 2 — Wire the HC-SR04 Sensor

```
 HC-SR04 Sensor          Baguette S3
 ──────────────          ───────────
   VCC  ──────────────►  3.3 V  (or 5 V *)
   TRIG ──────────────►  IO5
   ECHO ──────────────►  IO4
   GND  ──────────────►  GND
```

> **\* IMPORTANT — VCC and ECHO voltage:**
> - Use **3.3 V for VCC** first.  Most HC-SR04 clones work at 3.3 V
>   and the ECHO signal will then be 3.3 V — safe for ESP32-S3 GPIO.
> - If you power VCC from **5 V**, the ECHO pin outputs **5 V**, which
>   the ESP32-S3 cannot read reliably without a voltage divider.
> - The **HC-SR04L / HC-SR04P** variants are designed for 3.3 V and
>   work directly without any level shifting.

### Quick wiring check

- **Only 4 wires** needed for this step.
- Double-check TRIG goes to **IO5** and ECHO goes to **IO4**.
- If your board labels them differently, look at the pinout diagram
  that came with your board.

---

## Step 3 — Install CircuitPython Libraries

The project needs a few Adafruit libraries in `CIRCUITPY/lib/`.

1. Go to <https://circuitpython.org/libraries> and download the
   **Bundle for Version 9.x** (match your CircuitPython version).
2. Unzip the bundle.  Inside you'll find a `lib/` folder.
3. Copy these from the bundle's `lib/` into `CIRCUITPY/lib/`:

   ```
   adafruit_bus_device/        (folder)
   adafruit_framebuf.mpy       (single file)
   adafruit_ssd1306.mpy        (single file)
   adafruit_motor/             (folder)
   asyncio/                    (folder — required for async/await)
   adafruit_ticks.mpy          (single file — asyncio dependency)
   ```

Your `CIRCUITPY/lib/` should look like:
```
CIRCUITPY/
└── lib/
    ├── adafruit_bus_device/
    ├── adafruit_framebuf.mpy
    ├── adafruit_motor/
    ├── adafruit_ssd1306.mpy
    ├── adafruit_ticks.mpy
    └── asyncio/
```

> **Tip:** You only need the items listed above.
> Don't copy the entire bundle — there isn't enough space.

---

## Step 4 — Test the Sensor First (sensor_test.py)

Before deploying the full system, let's make sure the sensor works.

1. Open the **CIRCUITPY** drive in File Explorer.
2. If there's an existing `code.py`, rename it to `code_backup.py`.
3. Copy `sensor_test.py` from this project onto **CIRCUITPY** and
   rename it to `code.py`.

   ```
   CIRCUITPY/
   ├── code.py          ← (was sensor_test.py)
   └── lib/
       └── ...
   ```

4. The board resets automatically.  Now open a **Serial Monitor**
   to see the output:

### Opening the Serial Monitor

**In VS Code:**
- Install the "Serial Monitor" extension if you haven't.
- Click the plug icon in the bottom status bar, or use
  `Ctrl+Shift+P` → "Serial Monitor: Focus on Serial Monitor View".
- Select the correct COM port (e.g. `COM3`, `COM5`).
- Set baud rate to **115200**.
- Click "Start Monitoring".

**In Mu Editor:**
- Click the **Serial** button at the top.

**What you should see:**
```
========================================
  Sentinel-Timer  |  Sensor Test
  TRIG = board.IO5  ECHO = board.IO4
========================================

  Sit at your desk normally.
  You should see distance readings below.
  Press Ctrl+C to stop.

#   1   45.3 cm  |  AT DESK
#   2   44.8 cm  |  AT DESK
#   3   46.1 cm  |  AT DESK
```

- **AT DESK** means you're within 80 cm of the sensor.
- **AWAY** means you're more than 80 cm away.
- Walk away from the desk — it should switch to AWAY.
- Come back — it should switch to AT DESK.

### Troubleshooting

| Problem | Fix |
|---------|-----|
| `--- no echo (check wiring!) ---` | TRIG/ECHO wires are swapped, or sensor not powered |
| Numbers jump wildly (500+) | Sensor isn't aimed at a solid surface; try 5V for VCC |
| Nothing prints at all | Wrong COM port, or cable is charge-only (no data) |
| `ImportError: no module named 'board'` | CircuitPython isn't installed — redo Step 1 |
| Distance always ~2–3 cm | Sensor is too close to an object, or echo wire is loose |

---

## Step 5 — Deploy the Full System

Once the sensor test works, you're ready for the real thing.

1. Delete (or rename) the test `code.py` on CIRCUITPY.

2. Copy these files from this project folder to **CIRCUITPY**:

   ```
   boot.py     →  CIRCUITPY/boot.py
   code.py     →  CIRCUITPY/code.py
   ```

3. Copy the entire `lib/sentinel/` folder:

   ```
   lib/sentinel/  →  CIRCUITPY/lib/sentinel/
   ```

   Your CIRCUITPY should look like:

   ```
   CIRCUITPY/
   ├── boot.py
   ├── code.py
   └── lib/
       ├── adafruit_bus_device/
       ├── adafruit_framebuf.mpy
       ├── adafruit_motor/
       ├── adafruit_ssd1306.mpy
       └── sentinel/
           ├── __init__.py
           ├── app.py
           ├── core/
           │   ├── __init__.py
           │   ├── error_observer.py
           │   └── timer.py
           ├── data/
           │   ├── __init__.py
           │   ├── data_logger.py
           │   └── telemetry.py
           ├── hardware/
           │   ├── __init__.py
           │   ├── button_ctrl.py
           │   ├── display.py
           │   ├── led_ctrl.py
           │   ├── sensor.py
           │   └── servo_ctrl.py
           └── intelligence/
               ├── __init__.py
               ├── adaptive_engine.py
               └── ml_engine.py
   ```

4. The board resets.  Open Serial Monitor again.

### What happens on boot (without extras)

Since you're skipping the NeoPixel ring, buttons, and likely the
OLED display for now, the boot sequence will print something like:

```
[boot] Filesystem remounted read-write.
[fsm] Boot sequence starting …
[display] WARNING: ...          ← display skipped (headless mode)
[sensor] HC-SR04 ready.         ← sensor online ✓
[servo] ...                     ← servos init (if wired)
[fsm] Boot complete — entering IDLE.
```

The system runs in **headless mode** — the sensor detects your
presence, the timer works, and data is logged, but there's no
screen output.  All status still prints to Serial Monitor.

---

## Step 6 — (Optional) Wire More Components Later

### OLED Display (SSD1306 128×64 I2C)

```
 Display Pin       Baguette S3
 ───────────       ───────────
   VCC  ─────────►  3.3 V
   GND  ─────────►  GND
   SCL  ─────────►  SCL  (board default I2C clock)
   SDA  ─────────►  SDA  (board default I2C data)
```

### Servos (SG90 or similar)

```
 Servo              Baguette S3
 ─────              ───────────
 Base servo signal  ─────────►  IO41
 Holder servo signal ────────►  IO42
 Servo VCC (red)    ─────────►  5 V  (or external supply)
 Servo GND (brown)  ─────────►  GND
```

> **Important:** Servos draw a lot of current.  If powering from
> USB, one small SG90 is usually fine.  Two servos under load may
> need an external 5 V supply with shared GND.

---

## Pin Summary

| Component | Pin | GPIO |
|-----------|-----|------|
| HC-SR04 TRIG | IO5 | GPIO 5 |
| HC-SR04 ECHO | IO4 | GPIO 4 |
| Base Servo | IO41 | GPIO 41 |
| Holder Servo | IO42 | GPIO 42 |
| OLED SCL | SCL | Board default |
| OLED SDA | SDA | Board default |
| NeoPixel (later) | Check code | See led_ctrl.py |
| Button A (later) | Check code | See button_ctrl.py |
| Button B (later) | Check code | See button_ctrl.py |

---

## Important Notes

### boot.py makes the drive read-only to your PC

`boot.py` contains `storage.remount("/", readonly=False)` which
lets CircuitPython write CSV data files.  **Side effect:** your PC
sees CIRCUITPY as read-only while the board is running.

**To update files later:**
- Hold the board's reset button, or
- Temporarily comment out `storage.remount(...)` in `boot.py`, or
- Some boards: hold a button during boot to skip `boot.py`.

### Changing pin assignments

If your specific board variant uses different pins, edit:
- `sensor_test.py` → `TRIG_PIN` and `ECHO_PIN` at the top
- `lib/sentinel/hardware/sensor.py` → constructor defaults
- `lib/sentinel/hardware/servo_ctrl.py` → constructor defaults

---

## Quick Reference

```
Sensor test only:     Copy sensor_test.py → CIRCUITPY/code.py
Full system:          Copy boot.py + code.py + lib/sentinel/ → CIRCUITPY
Watch serial output:  VS Code Serial Monitor, 115200 baud
Reset the board:      Press the physical reset button
Update files:         Comment out storage.remount in boot.py first
```
