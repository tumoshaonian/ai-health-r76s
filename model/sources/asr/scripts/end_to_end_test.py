"""Exercise public audio and the confirmed health-record pipeline without persistent test data."""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from extraction import extract
from runtime.asr_engine import CHUNK_SAMPLES, StreamingModel
from storage import insert_record, query_records


DEFAULT_MANIFEST = ROOT / "data" / "eval" / "gigaspeechbench_med_ch" / "subset_manifest.jsonl"
CONFIRMATION_CASES = [
    "我今天血压120/80",
    "爸爸昨天高压130低压85",
    "妈妈今天血糖6.5",
    "爷爷今天心率72",
    "奶奶今天体温36.5度",
    "我今天体重65公斤",
    "女儿今天身高162厘米",
    "我今天血压118/76，心率70",
    "妈妈今天血糖5.9，体重55公斤",
    "孩子今天体温37.2度",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--limit", type=int, default=10)
    return parser.parse_args()


def transcribe(model: StreamingModel, path: Path) -> str:
    samples, sample_rate = sf.read(path, dtype="float32", always_2d=True)
    if sample_rate != 16_000:
        raise ValueError(f"Expected 16 kHz audio: {path}")
    mono = samples.mean(axis=1)
    pcm = (np.clip(mono, -1.0, 1.0) * 32767).astype("<i2").tobytes()
    session = model.create_session()
    frame_bytes = CHUNK_SAMPLES * 2
    for offset in range(0, len(pcm), frame_bytes):
        session.accept_pcm16(pcm[offset : offset + frame_bytes])
    return session.finish()["text_raw"]


def percentile(values: list[float], quantile: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = (len(ordered) - 1) * quantile
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] * (upper - index) + ordered[upper] * (index - lower)


def main() -> int:
    args = parse_args()
    rows = [
        json.loads(line)
        for line in args.manifest.resolve().read_text(encoding="utf-8").splitlines()
        if line
    ][: args.limit]
    if len(rows) < args.limit or args.limit < 10:
        raise ValueError("At least 10 public audio rows are required")

    load_started = time.perf_counter()
    model = StreamingModel()
    model_load_seconds = time.perf_counter() - load_started
    audio_results: list[dict[str, Any]] = []
    latencies: list[float] = []

    with tempfile.TemporaryDirectory(prefix="family-health-e2e-") as temporary:
        temporary_root = Path(temporary)
        public_database = temporary_root / "public_audio.db"
        for row in rows:
            started = time.perf_counter()
            prediction = transcribe(model, ROOT / row["audio"])
            latency = time.perf_counter() - started
            latencies.append(latency)
            candidate = extract(prediction)
            inserted = insert_record(candidate, public_database) if candidate["measurements"] else []
            audio_results.append(
                {
                    "id": row["id"],
                    "audio": row["audio"],
                    "prediction": prediction,
                    "latency_seconds": round(latency, 6),
                    "measurement_candidates": len(candidate["measurements"]),
                    "simulated_confirmed_rows": len(inserted),
                }
            )
        public_records = query_records(public_database, limit=1000)

        confirmation_database = temporary_root / "confirmation.db"
        expected_rows = 0
        for text in CONFIRMATION_CASES:
            payload = extract(text)
            expected_rows += len(payload["measurements"])
            insert_record(payload, confirmation_database)
        confirmed_records = query_records(confirmation_database, limit=1000)

    public_nonempty = sum(bool(item["prediction"].strip()) for item in audio_results)
    public_confirmed_rows = len(public_records)
    confirmation_pipeline_passed = len(confirmed_records) == expected_rows and expected_rows >= 10
    software_pipeline_passed = public_nonempty == len(rows) and confirmation_pipeline_passed
    real_audio_full_confirmation_met = public_confirmed_rows >= 10
    report = {
        "passed": software_pipeline_passed,
        "software_pipeline_passed": software_pipeline_passed,
        "real_audio_full_confirmation_requirement_met": real_audio_full_confirmation_met,
        "field_recording_pending": not real_audio_full_confirmation_met,
        "public_dataset": "speechcolab/GigaSpeechBench MED-CH",
        "public_audio_samples": len(rows),
        "public_audio_nonempty": public_nonempty,
        "public_audio_confirmed_rows": public_confirmed_rows,
        "confirmation_text_cases": len(CONFIRMATION_CASES),
        "confirmation_expected_rows": expected_rows,
        "confirmation_queried_rows": len(confirmed_records),
        "model_load_seconds": round(model_load_seconds, 6),
        "average_latency_seconds": round(statistics.fmean(latencies), 6),
        "p50_latency_seconds": round(percentile(latencies, 0.5), 6),
        "p95_latency_seconds": round(percentile(latencies, 0.95), 6),
        "temporary_databases_removed": True,
        "audio_results": audio_results,
        "note": (
            "The 10 public MED-CH clips exercise real audio through ASR and extraction. "
            "They are medical lectures, not household measurement recordings. The confirmed "
            "SQLite path is therefore tested separately with fixed health utterance text; full "
            "real-household-audio confirmation remains an external field-recording gate."
        ),
    }
    json_path = ROOT / "reports" / "end_to_end_public_audio.json"
    md_path = ROOT / "reports" / "end_to_end_public_audio.md"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    md_path.write_text(
        "\n".join(
            [
                "# End-to-end public audio test",
                "",
                f"- Software pipeline passed: `{software_pipeline_passed}`",
                f"- Real MED-CH audio: `{public_nonempty}/{len(rows)}` non-empty transcriptions",
                f"- Public-audio confirmed rows: `{public_confirmed_rows}`",
                f"- Confirmation pipeline rows: `{len(confirmed_records)}/{expected_rows}`",
                f"- Average / P95 latency: `{report['average_latency_seconds']}` / `{report['p95_latency_seconds']}` seconds",
                "- Temporary SQLite databases removed: `true`",
                f"- Full real-household-audio confirmation met: `{real_audio_full_confirmation_met}`",
                "",
                "MED-CH contains medical lectures rather than household measurement reports. It is not relabeled as family field audio. Three-participant real recordings remain pending.",
                "",
            ]
        ),
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if software_pipeline_passed else 2


if __name__ == "__main__":
    raise SystemExit(main())
