"""Type stub for adafruit_motor.servo."""


class Servo:
    angle: float | None
    def __init__(self, pwm_out, *, min_pulse: int = 750, max_pulse: int = 2250, actuation_range: int = 180) -> None: ...
