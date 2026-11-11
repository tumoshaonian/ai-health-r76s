"""Stream and retain only a small MED-CH evaluation subset."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import tarfile
from pathlib import Path

import numpy as np
import requests
import soundfile as sf
from scipy.signal import resample_poly


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "data" / "eval" / "gigaspeechbench_med_ch"
ARCHIVE_URL = (
    "https://huggingface.co/datasets/speechcolab/GigaSpeechBench/resolve/main/"
    "Vertical-Domain/data/MED-CH/audio.tar.gz?download=true"
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--sample-count", type=int, default=60)
    parser.add_argument("--source-count", type=int, default=2)
    return parser.parse_args()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def load_metadata(path: Path) -> dict[str, dict[str, object]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    audios = payload.get("audios")
    if not isinstance(audios, list):
        raise ValueError("MED-CH metadata has no audios list")
    result = {str(item["aid"]): item for item in audios if item.get("segments")}
    if not result:
        raise ValueError("MED-CH metadata has no usable audio records")
    return result


def stream_source_audio(
    metadata: dict[str, dict[str, object]], temp_dir: Path, source_count: int
) -> dict[str, Path]:
    selected: dict[str, Path] = {}
    with requests.get(ARCHIVE_URL, stream=True, timeout=(30, 300)) as response:
        response.raise_for_status()
        with tarfile.open(fileobj=response.raw, mode="r|gz") as archive:
            for member in archive:
                if not member.isfile() or Path(member.name).suffix.lower() != ".wav":
                    continue
                aid = Path(member.name).stem
                if aid not in metadata:
                    continue
                extracted = archive.extractfile(member)
                if extracted is None:
                    raise OSError(f"Unable to read {member.name} from MED-CH archive")
                target = temp_dir / f"{aid}.wav"
                with extracted, target.open("wb") as destination:
                    shutil.copyfileobj(extracted, destination, length=1024 * 1024)
                selected[aid] = target
                print(f"streamed source: {aid} ({target.stat().st_size} bytes)", flush=True)
                if len(selected) >= source_count:
                    break
    if len(selected) < source_count:
        raise RuntimeError(
            f"MED-CH stream yielded {len(selected)} sources; expected {source_count}"
        )
    return selected


def choose_segments(
    source_records: list[tuple[str, dict[str, object]]], sample_count: int
) -> list[tuple[str, dict[str, object]]]:
    selected: list[tuple[str, dict[str, object]]] = []
    base, remainder = divmod(sample_count, len(source_records))
    for source_index, (aid, record) in enumerate(source_records):
        quota = base + (1 if source_index < remainder else 0)
        segments = [
            segment
            for segment in record["segments"]
            if 2.0
            <= float(segment["end_time"]) - float(segment["begin_time"])
            <= 15.0
            and str(segment.get("text", "")).strip()
        ]
        if len(segments) < quota:
            raise ValueError(f"{aid} has only {len(segments)} eligible segments")
        positions = np.linspace(0, len(segments) - 1, num=quota, dtype=int)
        selected.extend((aid, segments[int(position)]) for position in positions)
    return selected


def write_clip(source_path: Path, segment: dict[str, object], output: Path) -> float:
    begin = float(segment["begin_time"])
    end = float(segment["end_time"])
    with sf.SoundFile(source_path) as source:
        start_frame = max(0, round(begin * source.samplerate))
        end_frame = min(len(source), round(end * source.samplerate))
        source.seek(start_frame)
        samples = source.read(end_frame - start_frame, dtype="float32", always_2d=True)
        sample_rate = source.samplerate
    mono = samples.mean(axis=1, dtype=np.float32)
    if sample_rate != 16_000:
        mono = resample_poly(mono, 16_000, sample_rate).astype(np.float32)
        sample_rate = 16_000
    output.parent.mkdir(parents=True, exist_ok=True)
    sf.write(output, np.ascontiguousarray(mono), sample_rate, subtype="PCM_16")
    return mono.size / sample_rate


def main() -> int:
    args = parse_args()
    output_dir = args.output_dir.resolve()
    metadata_path = output_dir / "metadata.json"
    if not metadata_path.is_file():
        raise FileNotFoundError(metadata_path)
    if args.sample_count < args.source_count or args.source_count < 1:
        raise ValueError("sample-count must be >= source-count >= 1")

    metadata = load_metadata(metadata_path)
    temp_dir = output_dir / ".source_tmp"
    clips_dir = output_dir / "audio"
    manifest_path = output_dir / "subset_manifest.jsonl"
    report_path = output_dir / "subset_report.json"
    temp_dir.mkdir(parents=True, exist_ok=False)

    try:
        sources = stream_source_audio(metadata, temp_dir, args.source_count)
        source_records = [(aid, metadata[aid]) for aid in sources]
        selected = choose_segments(source_records, args.sample_count)
        rows: list[dict[str, object]] = []
        for index, (aid, segment) in enumerate(selected):
            clip_id = f"med_ch_{index:03d}"
            clip_path = clips_dir / f"{clip_id}.wav"
            duration = write_clip(sources[aid], segment, clip_path)
            rows.append(
                {
                    "id": clip_id,
                    "audio": clip_path.relative_to(ROOT).as_posix(),
                    "text": str(segment["text"]).strip(),
                    "source_aid": aid,
                    "source_sid": segment.get("sid"),
                    "begin_time": float(segment["begin_time"]),
                    "end_time": float(segment["end_time"]),
                    "duration_seconds": round(duration, 6),
                    "speaker": segment.get("speaker"),
                    "gender": segment.get("gender"),
                    "age_group": segment.get("age_group"),
                    "sha256": sha256(clip_path),
                }
            )

        manifest_path.write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
            encoding="utf-8",
        )
        report = {
            "dataset": "speechcolab/GigaSpeechBench",
            "subset": "Vertical-Domain/data/MED-CH",
            "usage": "research evaluation only; commercial license review required",
            "archive_url": ARCHIVE_URL,
            "full_archive_stored": False,
            "metadata_sha256": sha256(metadata_path),
            "source_audio_count": len(sources),
            "source_aids": list(sources),
            "sample_count": len(rows),
            "total_duration_seconds": round(
                sum(float(row["duration_seconds"]) for row in rows), 6
            ),
            "manifest": manifest_path.relative_to(ROOT).as_posix(),
            "temporary_sources_removed": True,
        }
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
