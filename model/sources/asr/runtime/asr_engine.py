"""Thread-safe Sherpa-ONNX streaming inference for 16 kHz PCM audio."""

from __future__ import annotations

import threading
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import sherpa_onnx


ROOT = Path(__file__).resolve().parents[1]
MODEL_NAME = (
    "sherpa-onnx-x-asr-960ms-streaming-zipformer-transducer-"
    "zh-en-punct-int8-2026-06-05"
)
DEFAULT_MODEL = ROOT / "models" / "sherpa" / MODEL_NAME
SAMPLE_RATE = 16_000
CHUNK_SAMPLES = 1_600  # 100 ms microphone blocks; the model buffers internally.
FINAL_PADDING_SAMPLES = SAMPLE_RATE


@dataclass(frozen=True)
class EndpointProfile:
    """Sherpa endpoint settings for a measurement or short confirmation."""

    trailing_silence_seconds: float
    min_utterance_seconds: float = 20.0

    def __post_init__(self) -> None:
        if self.trailing_silence_seconds <= 0:
            raise ValueError("trailing_silence_seconds must be positive")


MEASUREMENT_ENDPOINT = EndpointProfile(trailing_silence_seconds=1.0)
CONFIRMATION_ENDPOINT = EndpointProfile(trailing_silence_seconds=0.5)


def normalize_text(text: str) -> str:
    value = unicodedata.normalize("NFKC", text).strip()
    return "".join(char for char in value if not char.isspace())


def extract_text(result: Any) -> str:
    if isinstance(result, list) and result:
        result = result[0]
    if isinstance(result, dict):
        for key in ("text", "value", "sentence"):
            if isinstance(result.get(key), str):
                return result[key].strip()
    if isinstance(result, str):
        return result.strip()
    return ""


class StreamingModel:
    """Own one recognizer while each client owns an independent online stream."""

    results_are_cumulative = True

    def __init__(
        self,
        model_dir: Path | str = DEFAULT_MODEL,
        device: str = "cpu",
        endpoint_profile: EndpointProfile | None = None,
    ) -> None:
        path = Path(model_dir)
        path = path if path.is_absolute() else ROOT / path
        self.model_dir = path.resolve()
        self.model_dir.relative_to(ROOT.resolve())
        if device != "cpu":
            raise ValueError("V2 runtime supports CPU inference only")
        self.device = device
        self.endpoint_profile = endpoint_profile
        required = {
            "tokens": self.model_dir / "tokens.txt",
            "encoder": self.model_dir / "encoder.int8.onnx",
            "decoder": self.model_dir / "decoder.onnx",
            "joiner": self.model_dir / "joiner.int8.onnx",
        }
        missing = [str(path) for path in required.values() if not path.is_file()]
        if missing:
            raise FileNotFoundError(f"Missing Sherpa model files: {missing}")
        self._recognizer = sherpa_onnx.OnlineRecognizer.from_transducer(
            tokens=str(required["tokens"]),
            encoder=str(required["encoder"]),
            decoder=str(required["decoder"]),
            joiner=str(required["joiner"]),
            num_threads=2,
            sample_rate=SAMPLE_RATE,
            feature_dim=80,
            decoding_method="greedy_search",
            model_type="zipformer2",
            enable_endpoint_detection=endpoint_profile is not None,
            rule1_min_trailing_silence=(
                endpoint_profile.trailing_silence_seconds if endpoint_profile else 2.4
            ),
            rule2_min_trailing_silence=(
                endpoint_profile.trailing_silence_seconds if endpoint_profile else 1.2
            ),
            rule3_min_utterance_length=(
                endpoint_profile.min_utterance_seconds if endpoint_profile else 20.0
            ),
            provider="cpu",
        )
        self._inference_lock = threading.Lock()

    def create_session(self) -> "StreamingSession":
        return StreamingSession(owner=self)

    def generate(self, samples: np.ndarray, cache: dict[str, Any], is_final: bool) -> str:
        with self._inference_lock:
            stream = cache.get("stream")
            if stream is None:
                stream = self._recognizer.create_stream()
                cache["stream"] = stream
            if samples.size:
                stream.accept_waveform(SAMPLE_RATE, np.ascontiguousarray(samples))
            while self._recognizer.is_ready(stream):
                self._recognizer.decode_stream(stream)
            if is_final:
                stream.accept_waveform(
                    SAMPLE_RATE, np.zeros(FINAL_PADDING_SAMPLES, dtype=np.float32)
                )
                while self._recognizer.is_ready(stream):
                    self._recognizer.decode_stream(stream)
                stream.input_finished()
                while self._recognizer.is_ready(stream):
                    self._recognizer.decode_stream(stream)
            return extract_text(self._recognizer.get_result(stream))


@dataclass
class StreamingSession:
    owner: Any
    cache: dict[str, Any] = field(default_factory=dict)
    _pending: np.ndarray = field(
        default_factory=lambda: np.empty(0, dtype=np.float32), repr=False
    )
    _pieces: list[str] = field(default_factory=list, repr=False)
    _current_text: str = field(default="", repr=False)
    _closed: bool = False

    @property
    def text_raw(self) -> str:
        if getattr(self.owner, "results_are_cumulative", False):
            return self._current_text
        return "".join(self._pieces)

    def _apply_result(self, result: str) -> None:
        if getattr(self.owner, "results_are_cumulative", False):
            self._current_text = result or self._current_text
        elif result:
            self._pieces.append(result)

    def accept_pcm16(self, payload: bytes) -> list[dict[str, str]]:
        if self._closed:
            raise RuntimeError("streaming session is closed")
        if len(payload) % 2:
            raise ValueError("PCM16 payload length must be even")
        if not payload:
            return []
        samples = np.frombuffer(payload, dtype="<i2").astype(np.float32) / 32768.0
        self._pending = np.concatenate((self._pending, samples))
        events: list[dict[str, str]] = []
        while self._pending.size >= CHUNK_SAMPLES:
            chunk = self._pending[:CHUNK_SAMPLES]
            self._pending = self._pending[CHUNK_SAMPLES:]
            self._apply_result(self.owner.generate(chunk, self.cache, is_final=False))
            events.append(self.partial_event())
        return events

    def partial_event(self) -> dict[str, str]:
        raw = self.text_raw
        return {"type": "partial", "text_raw": raw, "text_normalized": normalize_text(raw)}

    def finish(self) -> dict[str, str]:
        if self._closed:
            raise RuntimeError("streaming session is closed")
        final_chunk = self._pending
        self._pending = np.empty(0, dtype=np.float32)
        self._apply_result(self.owner.generate(final_chunk, self.cache, is_final=True))
        raw = self.text_raw
        event = {"type": "final", "text_raw": raw, "text_normalized": normalize_text(raw)}
        self._closed = True
        self.cache.clear()
        return event

    def cancel(self) -> dict[str, str]:
        self.cache.clear()
        self._pending = np.empty(0, dtype=np.float32)
        self._pieces.clear()
        self._current_text = ""
        self._closed = True
        return {"type": "cancelled", "text_raw": "", "text_normalized": ""}
