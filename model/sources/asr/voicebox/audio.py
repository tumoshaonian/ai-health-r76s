"""One-utterance microphone adapter; PCM remains memory-only."""

from __future__ import annotations

import queue
import time
from typing import Callable, Protocol

from app.microphone import MicrophoneConfig, MicrophoneTranscriber
from runtime.asr_engine import StreamingModel


class SpeechInput(Protocol):
    def listen(
        self,
        silence_seconds: float,
        timeout: float,
        cancel_check: Callable[[], bool],
    ) -> str | None: ...


class MicrophoneSpeechInput:
    def __init__(self, model: StreamingModel, device: int | None = None) -> None:
        self.model = model
        self.device = device

    def listen(
        self,
        silence_seconds: float,
        timeout: float,
        cancel_check: Callable[[], bool],
    ) -> str | None:
        events: queue.Queue[dict[str, object]] = queue.Queue()
        transcriber = MicrophoneTranscriber(
            self.model,
            events.put,
            MicrophoneConfig(device=self.device, silence_seconds=silence_seconds),
        )
        transcriber.start()
        deadline = time.monotonic() + timeout
        try:
            while time.monotonic() < deadline:
                if cancel_check():
                    transcriber.cancel()
                    return None
                try:
                    event = events.get(timeout=0.05)
                except queue.Empty:
                    continue
                event_type = event.get("type")
                if event_type == "final":
                    return str(event.get("text_raw") or "").strip() or None
                if event_type == "error":
                    raise RuntimeError(str(event.get("message") or "ASR failed"))
            return None
        finally:
            if transcriber.running:
                transcriber.stop()
