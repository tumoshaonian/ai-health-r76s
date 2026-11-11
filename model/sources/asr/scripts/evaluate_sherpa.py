"""Evaluate the Sherpa streaming runtime on a JSONL audio manifest."""

from __future__ import annotations

import argparse
import json
import platform
import re
import statistics
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any

import numpy as np
import psutil
import soundfile as sf
from rapidfuzz.distance import Levenshtein


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from runtime.asr_engine import CHUNK_SAMPLES, StreamingModel


DEFAULT_MANIFEST = ROOT / "data" / "eval" / "gigaspeechbench_med_ch" / "subset_manifest.jsonl"
DEFAULT_METADATA = ROOT / "data" / "eval" / "gigaspeechbench_med_ch" / "metadata.json"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--metadata", type=Path, default=DEFAULT_METADATA)
    parser.add_argument("--label", default="med_ch")
    return parser.parse_args()


def normalize_for_cer(text: str) -> str:
    value = unicodedata.normalize("NFKC", text).lower()
    return "".join(re.findall(r"[\u3400-\u9fff0-9a-z]+", value))


def percentile(values: list[float], quantile: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = (len(ordered) - 1) * quantile
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    weight = index - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def load_rows(path: Path) -> list[dict[str, Any]]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    if not rows:
        raise ValueError(f"Empty evaluation manifest: {path}")
    return rows


def entity_map(path: Path) -> dict[str, list[str]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return {
        str(segment["sid"]): [str(item) for item in segment.get("entities", []) if str(item)]
        for audio in payload["audios"]
        for segment in audio.get("segments", [])
    }


def transcribe(model: StreamingModel, path: Path) -> tuple[str, int]:
    samples, sample_rate = sf.read(path, dtype="float32", always_2d=True)
    if sample_rate != 16_000:
        raise ValueError(f"Expected 16 kHz audio: {path} is {sample_rate} Hz")
    mono = samples.mean(axis=1)
    pcm = (np.clip(mono, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
    session = model.create_session()
    partial_count = 0
    frame_bytes = CHUNK_SAMPLES * 2
    for start in range(0, len(pcm), frame_bytes):
        partial_count += len(session.accept_pcm16(pcm[start : start + frame_bytes]))
    return session.finish()["text_raw"], partial_count


def main() -> int:
    args = parse_args()
    manifest = args.manifest.resolve()
    rows = load_rows(manifest)
    entities_by_sid = entity_map(args.metadata.resolve())
    process = psutil.Process()
    rss_before_mb = process.memory_info().rss / (1024 * 1024)
    load_started = time.perf_counter()
    model = StreamingModel()
    load_seconds = time.perf_counter() - load_started
    rss_loaded_mb = process.memory_info().rss / (1024 * 1024)

    predictions: list[dict[str, Any]] = []
    latencies: list[float] = []
    rtfs: list[float] = []
    total_reference_chars = 0
    total_edit_distance = 0
    total_entities = 0
    matched_entities = 0
    failures = 0
    empty_results = 0

    for index, row in enumerate(rows, start=1):
        audio_path = ROOT / row["audio"]
        reference = str(row["text"])
        reference_normalized = normalize_for_cer(reference)
        started = time.perf_counter()
        error = None
        partial_count = 0
        try:
            prediction, partial_count = transcribe(model, audio_path)
        except Exception as exc:
            prediction = ""
            error = f"{type(exc).__name__}: {exc}"
            failures += 1
        latency = time.perf_counter() - started
        duration = float(row["duration_seconds"])
        prediction_normalized = normalize_for_cer(prediction)
        distance = Levenshtein.distance(reference_normalized, prediction_normalized)
        total_reference_chars += len(reference_normalized)
        total_edit_distance += distance
        if not prediction_normalized:
            empty_results += 1

        entities = entities_by_sid.get(str(row.get("source_sid")), [])
        normalized_entities = [normalize_for_cer(item) for item in entities]
        normalized_entities = [item for item in normalized_entities if item]
        hits = sum(item in prediction_normalized for item in normalized_entities)
        total_entities += len(normalized_entities)
        matched_entities += hits
        latencies.append(latency)
        rtfs.append(latency / duration)
        predictions.append(
            {
                "id": row["id"],
                "audio": row["audio"],
                "reference": reference,
                "prediction": prediction,
                "reference_normalized": reference_normalized,
                "prediction_normalized": prediction_normalized,
                "edit_distance": distance,
                "reference_chars": len(reference_normalized),
                "duration_seconds": duration,
                "latency_seconds": round(latency, 6),
                "rtf": round(latency / duration, 6),
                "partial_events": partial_count,
                "entities": entities,
                "entity_hits": hits,
                "error": error,
            }
        )
        print(f"[{index}/{len(rows)}] {row['id']} rtf={latency / duration:.3f}", flush=True)

    report = {
        "passed": failures == 0 and empty_results == 0,
        "dataset": "speechcolab/GigaSpeechBench MED-CH",
        "label": args.label,
        "usage": "research evaluation only; commercial license review required",
        "samples": len(rows),
        "audio_seconds": round(sum(float(row["duration_seconds"]) for row in rows), 6),
        "reference_chars": total_reference_chars,
        "edit_distance": total_edit_distance,
        "cer": round(total_edit_distance / total_reference_chars, 8),
        "failures": failures,
        "empty_results": empty_results,
        "entity_count": total_entities,
        "entity_hits": matched_entities,
        "entity_recall": round(matched_entities / total_entities, 8) if total_entities else None,
        "model_load_seconds": round(load_seconds, 6),
        "average_latency_seconds": round(statistics.fmean(latencies), 6),
        "p50_latency_seconds": round(percentile(latencies, 0.5), 6),
        "p95_latency_seconds": round(percentile(latencies, 0.95), 6),
        "average_rtf": round(statistics.fmean(rtfs), 6),
        "p50_rtf": round(percentile(rtfs, 0.5), 6),
        "p95_rtf": round(percentile(rtfs, 0.95), 6),
        "rss_before_mb": round(rss_before_mb, 3),
        "rss_after_load_mb": round(rss_loaded_mb, 3),
        "rss_after_evaluation_mb": round(process.memory_info().rss / (1024 * 1024), 3),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "predictions": f"reports/sherpa_{args.label}_predictions.jsonl",
    }
    predictions_path = ROOT / report["predictions"]
    report_path = ROOT / "reports" / f"sherpa_{args.label}_evaluation.json"
    markdown_path = ROOT / "reports" / f"sherpa_{args.label}_evaluation.md"
    predictions_path.write_text(
        "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in predictions),
        encoding="utf-8",
    )
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    markdown_path.write_text(
        "\n".join(
            [
                f"# Sherpa-ONNX {args.label} evaluation",
                "",
                f"- Passed: `{report['passed']}`",
                f"- Samples / duration: `{report['samples']}` / `{report['audio_seconds']}` seconds",
                f"- CER: `{report['cer']}`",
                f"- Failures / empty: `{failures}` / `{empty_results}`",
                f"- Average / P95 RTF: `{report['average_rtf']}` / `{report['p95_rtf']}`",
                f"- Model load: `{report['model_load_seconds']}` seconds",
                f"- RSS after load/eval: `{report['rss_after_load_mb']}` / `{report['rss_after_evaluation_mb']}` MiB",
                f"- Entity recall: `{report['entity_recall']}` ({matched_entities}/{total_entities})",
                "- Usage: research evaluation only; commercial license review required.",
                "",
            ]
        ),
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
