from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "state" / "file_manifest.json"
EXCLUDED_PARTS = {
    ".git",
    ".venv-ocr",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
}
EXCLUDED_PREFIXES = (
    "data/external/",
    "data/annotations/",
    "data/processed/",
    "data/independent_validation/",
    "data/quarantine/",
    "runtime/",
    "logs/",
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def included(path: Path) -> bool:
    relative = path.relative_to(ROOT).as_posix()
    if path == OUTPUT or any(part in EXCLUDED_PARTS for part in path.relative_to(ROOT).parts):
        return False
    return not relative.startswith(EXCLUDED_PREFIXES)


def purpose(relative: str) -> str:
    first = relative.split("/", 1)[0]
    return {
        "configs": "versioned product configuration",
        "src": "application source",
        "scripts": "automation entrypoint",
        "tests": "automated verification",
        "web": "local confirmation UI",
        "docs": "product documentation",
        "reports": "audit or evaluation evidence",
        "state": "resumable loop state",
        "deploy": "deployment artifact boundary",
        "models": "model artifact boundary",
        "data": "synthetic engineering fixture",
    }.get(first, "repository control file")


def main() -> int:
    records = []
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file() or not included(path):
            continue
        stat = path.stat()
        relative = path.relative_to(ROOT).as_posix()
        records.append(
            {
                "path": relative,
                "purpose": purpose(relative),
                "size": stat.st_size,
                "modified_ns": stat.st_mtime_ns,
                "sha256": sha256(path),
            }
        )
    payload = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(UTC).isoformat(),
        "excluded_sensitive_or_ephemeral_paths": list(EXCLUDED_PREFIXES),
        "files": records,
    }
    temporary = OUTPUT.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, OUTPUT)
    print(json.dumps({"status": "PASS", "file_count": len(records)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
