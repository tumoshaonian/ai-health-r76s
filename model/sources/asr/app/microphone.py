"""Continuous local microphone capture with silence-delimited final events."""

from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass
from typing import Callable

import numpy as np
import sounddevice as sd

from runtime.asr_engine import CHUNK_SAMPLES, SAMPLE_RATE, StreamingModel


EventCallback = Callable[[dict[str, object]], None]


def list_input_devices() -> list[dict[str, object]]:
    devices: list[dict[str, object]] = []
    for index, info in enumerate(sd.query_devices()):
        channels = int(info.get("max_input_channels", 0))
        if channels > 0:
            devices.append(
                {
                    "index": index,
                    "name": str(info.get("name", f"Input {index}")),
                    "max_input_channels": channels,
                    "default_sample_rate": float(info.get("default_samplerate", 0.0)),
                }
            )
    return devices


@dataclass(frozen=True)
class MicrophoneConfig:
    device: int | None = None
    silence_seconds: float = 1.0
    speech_rms_threshold: float = 0.008


class MicrophoneTranscriber:
    def __init__(
        self,
        model: StreamingModel,
        callback: EventCallback,
        config: MicrophoneConfig | None = None,
    ) -> None:
        self.model = model
        self.callback = callback
        self.config = config or MicrophoneConfig()
        self._audio_queue: queue.Queue[bytes | None] = queue.Queue(maxsize=100)
        self._stop = threading.Event()
        self._cancel = threading.Event()
        self._worker: threading.Thread | None = None
        self._stream: sd.RawInputStream | None = None

    @property
    def running(self) -> bool:
        return self._worker is not None and self._worker.is_alive()

    def start(self) -> None:
        if self.running:
            raise RuntimeError("microphone transcriber is already running")
        while True:
            try:
                self._audio_queue.get_nowait()
            except queue.Empty:
                break
        self._stop.clear()
        self._cancel.clear()
        self._worker = threading.Thread(target=self._run, name="asr-microphone", daemon=True)
        self._stream = sd.RawInputStream(
            samplerate=SAMPLE_RATE,
            blocksize=CHUNK_SAMPLES,
            device=self.config.device,
            channels=1,
            dtype="int16",
            callback=self._audio_callback,
        )
        self._stream.start()
        self._worker.start()
        self.callback({"type": "started", "sample_rate": SAMPLE_RATE})

    def stop(self) -> None:
        self._stop.set()
        self._close_stream()
        self._audio_queue.put(None)
        if self._worker is not None:
            self._worker.join(timeout=30)
        self._worker = None

    def cancel(self) -> None:
        self._cancel.set()
        while True:
            try:
                self._audio_queue.get_nowait()
            except queue.Empty:
                break
        self.stop()

    def _close_stream(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
            finally:
                self._stream.close()
                self._stream = None

    def _audio_callback(self, indata: bytes, frames: int, timing: object, status: object) -> None:
        del frames, timing
        if status:
            self.callback({"type": "warning", "message": str(status)})
        try:
            self._audio_queue.put_nowait(bytes(indata))
        except queue.Full:
            self.callback({"type": "warning", "message": "audio queue overflow"})

    def _run(self) -> None:
        session = self.model.create_session()
        speech_seen = False
        silence_started: float | None = None
        try:
            while True:
                payload = self._audio_queue.get()
                if payload is None:
                    break
                samples = np.frombuffer(payload, dtype="<i2").astype(np.float32) / 32768.0
                rms = float(np.sqrt(np.mean(np.square(samples)))) if samples.size else 0.0
                now = time.monotonic()
                if rms >= self.config.speech_rms_threshold:
                    speech_seen = True
                    silence_started = None
                elif speech_seen and silence_started is None:
                    silence_started = now
                for event in session.accept_pcm16(payload):
                    if speech_seen:
                        self.callback(event)
                if (
                    speech_seen
                    and silence_started is not None
                    and now - silence_started >= self.config.silence_seconds
                ):
                    self.callback(session.finish())
                    session = self.model.create_session()
                    speech_seen = False
                    silence_started = None
            if self._cancel.is_set():
                self.callback(session.cancel())
            elif speech_seen:
                self.callback(session.finish())
            else:
                session.cancel()
        except Exception as exc:
            self.callback({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
        finally:
            self.callback({"type": "stopped"})
