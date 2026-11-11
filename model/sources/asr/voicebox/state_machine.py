"""Thread-safe V3 no-screen voice-entry state machine."""

from __future__ import annotations

import enum
import logging
import threading
import time
from pathlib import Path
from typing import Callable

from extraction import build_v3_records, extract
from voicebox.audio import SpeechInput
from voicebox.button import Button
from voicebox.confirm import TIMEOUT_SECONDS, match
from voicebox.led import LED
from voicebox.reminder import ReminderItem, ReminderScheduler


logger = logging.getLogger(__name__)
StorageCallback = Callable[[dict], bool]
TTS_PHRASES = {
    "no_result": "没听清，请重说",
    "please_retry": "请重说",
    "cancelled": "已取消",
    "stored": "已录入",
    "error": "出错了",
}


class State(enum.Enum):
    IDLE = "idle"
    LISTENING = "listening"
    EXTRACTING = "extracting"
    CONFIRMING = "confirming"
    STORING = "storing"


_CN_DIGITS = "零一二三四五六七八九"


def number_to_chinese(value: float) -> str:
    """Render V3 measurement values as TTS-safe spoken Chinese."""

    numeric = float(value)
    integer = int(numeric)
    if integer < 0 or integer > 999:
        raise ValueError("V3 spoken measurement is outside supported range")
    if integer < 10:
        integer_text = _CN_DIGITS[integer]
    elif integer < 20:
        integer_text = "十" + (_CN_DIGITS[integer % 10] if integer % 10 else "")
    elif integer < 100:
        integer_text = _CN_DIGITS[integer // 10] + "十"
        if integer % 10:
            integer_text += _CN_DIGITS[integer % 10]
    else:
        integer_text = _CN_DIGITS[integer // 100] + "百"
        remainder = integer % 100
        if 0 < remainder < 10:
            integer_text += "零" + _CN_DIGITS[remainder]
        elif remainder:
            integer_text += number_to_chinese(float(remainder))
    decimal = f"{numeric:.4f}".rstrip("0").rstrip(".").partition(".")[2]
    if decimal:
        return integer_text + "点" + "".join(_CN_DIGITS[int(digit)] for digit in decimal)
    return integer_text


def build_readback(payload: dict) -> str:
    owner = str(payload.get("owner") or "本人")
    parts: list[str] = []
    for item in payload.get("measurements") or []:
        if item.get("metric") == "blood_pressure":
            parts.append(
                f"血压{number_to_chinese(item['value'])}比"
                f"{number_to_chinese(item['value_secondary'])}"
            )
        elif item.get("metric") == "blood_glucose":
            parts.append(f"血糖{number_to_chinese(item['value'])}")
    return f"{owner}{'，'.join(parts)}，对吗？"


class VoiceStateMachine:
    def __init__(
        self,
        speech_input: SpeechInput,
        storage_callback: StorageCallback,
        button: Button,
        led: LED,
        tts: object,
        reminder_path: Path,
    ) -> None:
        self.speech_input = speech_input
        self._storage = storage_callback
        self.button = button
        self.led = led
        self.tts = tts
        self._state = State.IDLE
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.reminder = ReminderScheduler(reminder_path, self._on_reminder)

    @property
    def state(self) -> State:
        with self._lock:
            return self._state

    def _set_state(self, value: State) -> None:
        with self._lock:
            self._state = value

    def attach_thread(self, thread: threading.Thread) -> None:
        self._thread = thread

    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def status(self) -> dict[str, str]:
        return {"status": self.state.value}

    def reload_reminders(self) -> None:
        self.reminder.reload()

    def shutdown(self) -> None:
        self._stop.set()
        self.led.off()

    def _cancelled(self) -> bool:
        return self._stop.is_set() or self.button.is_pressed()

    def _speak_safely(self, phrase: str) -> None:
        try:
            self.tts.speak(phrase)
        except Exception:
            logger.exception("TTS failed")

    def _on_reminder(self, item: ReminderItem) -> None:
        self.tts.speak(f"{item.member}，{item.message}")

    def run(self) -> None:
        while not self._stop.is_set():
            try:
                self._set_state(State.IDLE)
                deadline = time.monotonic() + 30.0
                pressed = False
                while not self._stop.is_set() and time.monotonic() < deadline:
                    if self.button.wait_press(timeout=0.1):
                        pressed = True
                        break
                if self._stop.is_set():
                    break
                if not pressed:
                    self.reminder.tick()
                    continue
                self._run_interaction()
            except Exception:
                logger.exception("voice state machine failed")
                self.led.off()
                self._speak_safely(TTS_PHRASES["error"])
                self._set_state(State.IDLE)
        self.led.off()
        self._set_state(State.IDLE)

    def _listen(self, silence_seconds: float, timeout: float) -> str | None:
        self.led.on()
        try:
            return self.speech_input.listen(silence_seconds, timeout, self._cancelled)
        finally:
            self.led.off()

    def _run_interaction(self) -> None:
        while not self._stop.is_set():
            self._set_state(State.LISTENING)
            text = self._listen(1.0, 30.0)
            if text is None:
                self._speak_safely(TTS_PHRASES["cancelled"])
                return

            self._set_state(State.EXTRACTING)
            payload = extract(text)
            records = build_v3_records(payload)
            if not records:
                self._speak_safely(TTS_PHRASES["no_result"])
                continue

            readback = build_readback(payload)
            try:
                self.tts.speak(readback)
            except Exception:
                try:
                    self.tts.speak(readback)
                except Exception:
                    self._speak_safely(TTS_PHRASES["error"])
                    return

            self._set_state(State.CONFIRMING)
            confirmation = self._listen(0.5, TIMEOUT_SECONDS)
            decision = match(confirmation)
            if decision.action == "deny":
                self._speak_safely(TTS_PHRASES["please_retry"])
                continue
            if decision.action != "confirm":
                self._speak_safely(TTS_PHRASES["cancelled"])
                return

            self._set_state(State.STORING)
            try:
                if not all(self._storage(record) for record in records):
                    raise RuntimeError("storage callback returned False")
            except Exception:
                logger.exception("voice record storage failed")
                self._speak_safely(TTS_PHRASES["error"])
                return
            self._speak_safely(TTS_PHRASES["stored"])
            return
