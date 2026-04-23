"""Type stub for CircuitPython digitalio module."""

from typing import Any, Optional


class Direction:
    INPUT: "Direction"
    OUTPUT: "Direction"

class Pull:
    UP: "Pull"
    DOWN: "Pull"

class DigitalInOut:
    direction: Direction
    value: bool
    pull: Optional[Pull]
    def __init__(self, pin: Any) -> None: ...
    def deinit(self) -> None: ...
