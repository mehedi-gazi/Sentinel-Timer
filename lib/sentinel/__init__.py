"""Sentinel-Timer — Smart Pomodoro for ESP32-S3 (Baguette S3).

Package layout::

    sentinel/
    ├── app.py               # Singleton FSM orchestrator
    ├── core/                # Foundational infrastructure
    │   ├── error_observer   #   Observer-pattern error hub
    │   └── timer            #   Pomodoro segment timer
    ├── hardware/            # Physical I/O drivers
    │   ├── sensor           #   HC-SR04 ultrasonic + DSP
    │   ├── servo_ctrl       #   Dual-servo LERP controller
    │   ├── display          #   SSD1306 OLED manager
    │   ├── led_ctrl         #   NeoPixel LED controller
    │   └── button_ctrl      #   Tactile button handler
    ├── intelligence/        # ML & adaptive algorithms
    │   ├── adaptive_engine  #   Heuristic fatigue engine
    │   └── ml_engine        #   Linear-regression inference
    └── data/                # Logging & telemetry
        ├── data_logger      #   Behavioural CSV logger
        └── telemetry        #   Session & adaptation CSV

Architecture:
    * Singleton FSM (``SmartPomodoro``) orchestrates subsystems.
    * ErrorObserver pattern routes hardware faults to the OLED.
    * ``asyncio``-based concurrency for non-blocking hardware I/O.
"""

__version__ = "3.0.0"
__author__ = "Sentinel-Timer Team"
