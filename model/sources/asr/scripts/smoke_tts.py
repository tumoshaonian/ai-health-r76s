"""Load the real MeloTTS asset and record synthesis performance without audio input."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import psutil


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tts.melo import TTS


MODEL = ROOT / "models" / "sherpa" / "vits-melo-tts-zh_en"
REPORT = ROOT / "reports" / "v3_tts_smoke.json"
PHRASES = [
    "没听清，请重说",
    "已取消",
    "妈妈血压一百二十比八十，对吗？",
    "爸爸血糖五点六，对吗？",
    "妈妈，该吃降压药了",
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--play", action="store_true", help="play one real readback phrase")
    args = parser.parse_args()
    process = psutil.Process()
    rss_before = process.memory_info().rss
    started = time.perf_counter()
    tts = TTS(MODEL, play=lambda samples, rate: None)
    load_seconds = time.perf_counter() - started
    results = []
    for phrase in PHRASES:
        started = time.perf_counter()
        samples, sample_rate = tts.synthesize(phrase)
        elapsed = time.perf_counter() - started
        duration = len(samples) / sample_rate
        results.append(
            {
                "text": phrase,
                "samples": len(samples),
                "sample_rate": sample_rate,
                "duration_seconds": duration,
                "synthesis_seconds": elapsed,
                "rtf": elapsed / duration if duration else None,
                "nonzero": bool(samples.size and abs(samples).max() > 0),
            }
        )
    rss_after = process.memory_info().rss
    if args.play:
        tts.speak(PHRASES[2])
    report = {
        "passed": all(item["nonzero"] and item["rtf"] < 0.8 for item in results),
        "model": "vits-melo-tts-zh_en-fp32",
        "load_seconds": load_seconds,
        "rss_delta_mib": (rss_after - rss_before) / (1024 * 1024),
        "max_rtf": max(item["rtf"] for item in results),
        "phrases": results,
        "audio_playback_tested": args.play,
    }
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
