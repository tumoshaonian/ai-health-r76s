"""Verify the Sherpa-ONNX streaming model with a real WAV file."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
import psutil
import sherpa_onnx
import soundfile as sf
from scipy.signal import resample_poly


ROOT = Path(__file__).resolve().parents[1]
MODEL_NAME = (
    "sherpa-onnx-x-asr-960ms-streaming-zipformer-transducer-"
    "zh-en-punct-int8-2026-06-05"
)
DEFAULT_MODEL_DIR = ROOT / "models" / "sherpa" / MODEL_NAME


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL_DIR)
    parser.add_argument("--wav", type=Path)
    parser.add_argument("--num-threads", type=int, default=2)
    parser.add_argument("--chunk-ms", type=int, default=100)
    parser.add_argument("--output", type=Path)
    return parser.parse_args()


def load_audio(path: Path) -> tuple[np.ndarray, int]:
    samples, sample_rate = sf.read(path, dtype="float32", always_2d=True)
    mono = samples.mean(axis=1, dtype=np.float32)
    if sample_rate != 16_000:
        mono = resample_poly(mono, 16_000, sample_rate).astype(np.float32)
        sample_rate = 16_000
    return np.ascontiguousarray(mono), sample_rate


def create_recognizer(model_dir: Path, num_threads: int) -> sherpa_onnx.OnlineRecognizer:
    required = {
        "tokens": model_dir / "tokens.txt",
        "encoder": model_dir / "encoder.int8.onnx",
        "decoder": model_dir / "decoder.onnx",
        "joiner": model_dir / "joiner.int8.onnx",
    }
    missing = [str(path) for path in required.values() if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Missing Sherpa model files: {missing}")
    return sherpa_onnx.OnlineRecognizer.from_transducer(
        tokens=str(required["tokens"]),
        encoder=str(required["encoder"]),
        decoder=str(required["decoder"]),
        joiner=str(required["joiner"]),
        num_threads=num_threads,
        sample_rate=16_000,
        feature_dim=80,
        decoding_method="greedy_search",
        model_type="zipformer2",
        enable_endpoint_detection=False,
        provider="cpu",
    )


def get_text(recognizer: sherpa_onnx.OnlineRecognizer, stream: object) -> str:
    result = recognizer.get_result(stream)
    if isinstance(result, str):
        return result.strip()
    return str(getattr(result, "text", "")).strip()


def main() -> int:
    args = parse_args()
    model_dir = args.model_dir.resolve()
    wav_path = (
        args.wav.resolve()
        if args.wav
        else model_dir / "test_wavs" / "0.wav"
    )
    if not wav_path.is_file():
        raise FileNotFoundError(wav_path)

    process = psutil.Process()
    rss_before_mb = process.memory_info().rss / (1024 * 1024)
    load_started = time.perf_counter()
    recognizer = create_recognizer(model_dir, args.num_threads)
    load_seconds = time.perf_counter() - load_started
    rss_loaded_mb = process.memory_info().rss / (1024 * 1024)

    samples, sample_rate = load_audio(wav_path)
    duration_seconds = samples.size / sample_rate
    chunk_samples = max(1, sample_rate * args.chunk_ms // 1000)
    stream = recognizer.create_stream()
    partials: list[str] = []

    decode_started = time.perf_counter()
    for start in range(0, samples.size, chunk_samples):
        stream.accept_waveform(sample_rate, samples[start : start + chunk_samples])
        while recognizer.is_ready(stream):
            recognizer.decode_stream(stream)
        text = get_text(recognizer, stream)
        if text and (not partials or partials[-1] != text):
            partials.append(text)

    # Give the transducer enough right context to emit its last tokens.
    stream.accept_waveform(sample_rate, np.zeros(sample_rate, dtype=np.float32))
    while recognizer.is_ready(stream):
        recognizer.decode_stream(stream)
    stream.input_finished()
    while recognizer.is_ready(stream):
        recognizer.decode_stream(stream)
    decode_seconds = time.perf_counter() - decode_started
    final_text = get_text(recognizer, stream)
    peak_rss_mb = process.memory_info().rss / (1024 * 1024)

    result = {
        "passed": bool(final_text and partials),
        "sherpa_onnx_version": sherpa_onnx.__version__,
        "model_dir": str(model_dir),
        "wav": str(wav_path),
        "sample_rate": sample_rate,
        "audio_seconds": round(duration_seconds, 6),
        "load_seconds": round(load_seconds, 6),
        "decode_seconds": round(decode_seconds, 6),
        "rtf": round(decode_seconds / duration_seconds, 6),
        "rss_before_mb": round(rss_before_mb, 3),
        "rss_after_load_mb": round(rss_loaded_mb, 3),
        "rss_after_decode_mb": round(peak_rss_mb, 3),
        "partial_count": len(partials),
        "partials": partials,
        "final_text": final_text,
    }
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    print(rendered)
    if args.output:
        output = args.output.resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(rendered + "\n", encoding="utf-8")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
