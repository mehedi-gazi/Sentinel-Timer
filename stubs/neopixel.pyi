"""Type stub for the CircuitPython neopixel module."""

from typing import Any, Optional, Tuple


class NeoPixel:
    """WS2812B / SK6812 addressable LED driver."""

    def __init__(
        self,
        pin: Any,
        n: int,
        *,
        bpp: int = ...,
        brightness: float = ...,
        auto_write: bool = ...,
        pixel_order: Optional[str] = ...,
    ) -> None: ...
    def fill(self, color: Tuple[int, int, int]) -> None: ...
    def show(self) -> None: ...
    def deinit(self) -> None: ...
    def __setitem__(
        self, index: int, value: Tuple[int, int, int]
    ) -> None: ...
    def __getitem__(self, index: int) -> Tuple[int, int, int]: ...
    def __len__(self) -> int: ...
    @property
    def brightness(self) -> float: ...
    @brightness.setter
    def brightness(self, value: float) -> None: ...
