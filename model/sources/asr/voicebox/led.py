"""Recording LED abstraction."""

from __future__ import annotations

import abc


class LED(abc.ABC):
    @abc.abstractmethod
    def on(self) -> None: ...

    @abc.abstractmethod
    def off(self) -> None: ...


class MockLED(LED):
    def __init__(self) -> None:
        self.lit = False

    def on(self) -> None:
        self.lit = True

    def off(self) -> None:
        self.lit = False


class GPIOLED(LED):
    def __init__(self, gpio: object, pin: int, active_high: bool = True) -> None:
        self.gpio = gpio
        self.pin = pin
        self.active_high = active_high

    def on(self) -> None:
        self.gpio.output(self.pin, self.active_high)

    def off(self) -> None:
        self.gpio.output(self.pin, not self.active_high)
