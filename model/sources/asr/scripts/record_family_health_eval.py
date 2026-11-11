"""Interactively record one participant's private field-evaluation prompts."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import sounddevice as sd
import soundfile as sf


ROOT = Path(__file__).resolve().parents[1]
PROMPTS = ROOT / "data" / "eval" / "family_health_prompts.jsonl"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--participant", required=True, choices=("p01", "p02", "p03"))
    parser.add_argument("--seconds", type=float, default=8.0)
    parser.add_argument("--device", type=int)
    return parser.parse_args()


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def main() -> int:
    args = parse_args()
    if args.seconds <= 0:
        raise ValueError("seconds must be positive")
    prompts = [
        json.loads(line)
        for line in PROMPTS.read_text(encoding="utf-8").splitlines()
        if line
    ]
    prompts = [row for row in prompts if row["participant"] == args.participant]
    output = ROOT / "data" / "private" / "family_health_eval" / args.participant
    output.mkdir(parents=True, exist_ok=True)
    manifest = output / "manifest.jsonl"
    completed = {
        json.loads(line)["id"]
        for line in manifest.read_text(encoding="utf-8").splitlines()
        if line
    } if manifest.exists() else set()
    for prompt in prompts:
        if prompt["id"] in completed:
            continue
        answer = input(f"\n{prompt['id']}: {prompt['text']}\nEnter=录音，q=退出：").strip().lower()
        if answer == "q":
            break
        frames = int(round(args.seconds * 16_000))
        audio = sd.rec(
            frames,
            samplerate=16_000,
            channels=1,
            dtype="float32",
            device=args.device,
            blocking=True,
        )
        path = output / f"{prompt['id']}.wav"
        sf.write(path, audio, 16_000, subtype="PCM_16")
        row = {
            **prompt,
            "audio": path.relative_to(ROOT).as_posix(),
            "sha256": file_hash(path),
            "status": "recorded_real_participant",
        }
        with manifest.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"Private recordings stay local under: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
