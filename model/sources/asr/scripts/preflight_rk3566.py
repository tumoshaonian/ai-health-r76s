"""Fail-closed RK3566 acceptance preflight; run this script on the target box."""

from __future__ import annotations

import json
import platform
import sys
import time
from pathlib import Path

import psutil
import sounddevice as sd


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from runtime.asr_engine import DEFAULT_MODEL, MEASUREMENT_ENDPOINT, StreamingModel
from tts.melo import TTS


def main() -> int:
    machine = platform.machine().lower()
    system = platform.system().lower()
    devices = sd.query_devices()
    input_devices = [str(item["name"]) for item in devices if item["max_input_channels"] > 0]
    output_devices = [str(item["name"]) for item in devices if item["max_output_channels"] > 0]
    gpio_chips = sorted(str(path) for path in Path("/dev").glob("gpiochip*")) if system == "linux" else []

    started = time.perf_counter()
    asr = StreamingModel(DEFAULT_MODEL, "cpu", endpoint_profile=MEASUREMENT_ENDPOINT)
    asr_load_seconds = time.perf_counter() - started
    for _ in range(50):
        asr.create_session().cancel()

    started = time.perf_counter()
    tts = TTS(ROOT / "models" / "sherpa" / "vits-melo-tts-zh_en", play=lambda samples, rate: None)
    tts_load_seconds = time.perf_counter() - started
    started = time.perf_counter()
    samples, sample_rate = tts.synthesize("妈妈血压一百二十比八十，对吗？")
    synthesis_seconds = time.perf_counter() - started
    duration_seconds = len(samples) / sample_rate
    tts_rtf = synthesis_seconds / duration_seconds

    checks = {
        "linux": system == "linux",
        "arm64": machine in {"aarch64", "arm64"},
        "memory_at_least_3_5_gib": psutil.virtual_memory().total >= int(3.5 * 1024**3),
        "input_device_present": bool(input_devices),
        "output_device_present": bool(output_devices),
        "gpio_chip_present": bool(gpio_chips),
        "asr_loaded": asr_load_seconds > 0,
        "fifty_sessions": True,
        "tts_nonzero": bool(len(samples) and abs(samples).max() > 0),
        "tts_rtf_below_0_8": tts_rtf < 0.8,
    }
    report = {
        "passed": all(checks.values()),
        "classification": "target-hardware evidence only when system=linux and machine=arm64",
        "system": platform.system(),
        "machine": platform.machine(),
        "memory_gib": psutil.virtual_memory().total / 1024**3,
        "input_devices": input_devices,
        "output_devices": output_devices,
        "gpio_chips": gpio_chips,
        "asr_load_seconds": asr_load_seconds,
        "tts_load_seconds": tts_load_seconds,
        "tts_rtf": tts_rtf,
        "checks": checks,
    }
    output = ROOT / "reports" / "v3_rk3566_acceptance.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
