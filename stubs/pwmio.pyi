"""Type stub for CircuitPython pwmio module."""

class PWMOut:
    duty_cycle: int
    frequency: int
    def __init__(self, pin, *, frequency: int = 500, duty_cycle: int = 0) -> None: ...
    def deinit(self) -> None: ...
