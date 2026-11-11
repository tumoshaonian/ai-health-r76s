"""Physical-button abstraction with a cross-platform keyboard simulator."""

from __future__ import annotations

import abc
import os
import select
import sys
import time


class Button(abc.ABC):
    @abc.abstractmethod
    def wait_press(self, timeout: float | None = None) -> bool: ...

    @abc.abstractmethod
    def is_pressed(self) -> bool: ...


class KeyboardButton(Button):
    """Enter-key simulator that supports polling on Windows and Linux."""

    def is_pressed(self) -> bool:
        if os.name == "nt":
            import msvcrt

            if not msvcrt.kbhit():
                return False
            key = msvcrt.getwch()
            return key in {"\r", "\n"}
        readable, _, _ = select.select([sys.stdin], [], [], 0)
        if not readable:
            return False
        sys.stdin.readline()
        return True

    def wait_press(self, timeout: float | None = None) -> bool:
        started = time.monotonic()
        while timeout is None or time.monotonic() - started < timeout:
            if self.is_pressed():
                return True
            time.sleep(0.05)
        return False


class GPIOButton(Button):
    """Adapter for an injected GPIO implementation; pin selection stays in config."""

    def __init__(self, gpio: object, pin: int, active_high: bool = True) -> None:
        self.gpio = gpio
        self.pin = pin
        self.active_high = active_high

    def is_pressed(self) -> bool:
        value = bool(self.gpio.input(self.pin))
        return value if self.active_high else not value

    def wait_press(self, timeout: float | None = None) -> bool:
        started = time.monotonic()
        while timeout is None or time.monotonic() - started < timeout:
            if self.is_pressed():
                time.sleep(0.03)  # debounce
                if self.is_pressed():
                    return True
            time.sleep(0.01)
        return False
