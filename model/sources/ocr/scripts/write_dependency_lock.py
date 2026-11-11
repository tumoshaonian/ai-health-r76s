from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCK_PATH = ROOT / "requirements-lock.txt"


def main() -> int:
    if sys.prefix == sys.base_prefix:
        raise RuntimeError("refusing to write lock outside the project virtual environment")
    result = subprocess.run(
        [sys.executable, "-m", "pip", "list", "--format=freeze", "--exclude-editable"],
        check=True,
        capture_output=True,
    )
    stdout = result.stdout.decode("ascii")
    packages = sorted(
        line.strip()
        for line in stdout.splitlines()
        if line.strip()
    )
    content = (
        "# Generated from .venv-ocr by scripts/write_dependency_lock.py.\n"
        "# Regenerate after every accepted dependency change.\n"
        + "\n".join(packages)
        + "\n"
    )
    temporary = LOCK_PATH.with_suffix(".tmp")
    temporary.write_text(content, encoding="utf-8", newline="\n")
    temporary.replace(LOCK_PATH)
    print(f"wrote {len(packages)} pinned packages to {LOCK_PATH.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
