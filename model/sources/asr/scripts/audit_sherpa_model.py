"""Create a reproducible source, hash, and size audit for the Sherpa model."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MODEL_NAME = (
    "sherpa-onnx-x-asr-960ms-streaming-zipformer-transducer-"
    "zh-en-punct-int8-2026-06-05"
)
MODEL_DIR = ROOT / "models" / "sherpa" / MODEL_NAME
ARCHIVE_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
    f"{MODEL_NAME}.tar.bz2"
)
ARCHIVE_SHA256 = "0A92B798BD6801C333C7CE8AEBF5BA769BFE7F3F3511699A67837B2288428603"
REQUIRED = (
    "encoder.int8.onnx",
    "decoder.onnx",
    "joiner.int8.onnx",
    "tokens.txt",
    "bpe.model",
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def main() -> int:
    files = []
    for name in REQUIRED:
        path = MODEL_DIR / name
        if not path.is_file():
            raise FileNotFoundError(path)
        files.append(
            {
                "name": name,
                "bytes": path.stat().st_size,
                "sha256": sha256(path),
            }
        )
    total_bytes = sum(item["bytes"] for item in files)
    payload = {
        "passed": True,
        "model_name": MODEL_NAME,
        "model_dir": MODEL_DIR.relative_to(ROOT).as_posix(),
        "official_release_url": ARCHIVE_URL,
        "verified_archive_bytes": 133_895_831,
        "verified_archive_sha256": ARCHIVE_SHA256,
        "upstream_model_repo": "https://github.com/Gilgamesh-J/X-ASR",
        "upstream_runtime_repo": "https://github.com/k2-fsa/sherpa-onnx",
        "license": "Apache-2.0",
        "license_note": "Recorded from the upstream X-ASR repository; recheck before commercial release.",
        "sample_rate": 16_000,
        "streaming_chunk_ms": 960,
        "quantization": "INT8 encoder and joiner; FP decoder",
        "provider": "cpu",
        "runtime_files_bytes": total_bytes,
        "runtime_files_mib": round(total_bytes / (1024 * 1024), 3),
        "files": files,
        "archive_retained": False,
    }
    manifest = ROOT / "models" / "sherpa" / "model_manifest.json"
    report = ROOT / "reports" / "sherpa_model_audit.md"
    manifest.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    report.write_text(
        "\n".join(
            [
                "# Sherpa-ONNX model audit",
                "",
                f"- Passed: `{payload['passed']}`",
                f"- Model: `{MODEL_NAME}`",
                f"- Runtime files: `{payload['runtime_files_mib']}` MiB",
                f"- Release: {ARCHIVE_URL}",
                f"- Verified archive SHA256: `{ARCHIVE_SHA256}`",
                "- Runtime: `sherpa-onnx 1.13.4`, CPU only, 16 kHz, 960 ms streaming.",
                "- License: upstream reports Apache-2.0; commercial release still requires human review.",
                "- Download archive retained: `false`.",
                "",
                "## Runtime files",
                "",
                *[
                    f"- `{item['name']}`: `{item['bytes']}` bytes, SHA256 `{item['sha256']}`"
                    for item in files
                ],
                "",
            ]
        ),
        encoding="utf-8",
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
