from __future__ import annotations

import importlib.metadata
import json
import os
import platform
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports" / "environment.json"
REQUIRED = [
    "paddlepaddle",
    "paddleocr",
    "opencv-contrib-python",
    "numpy",
    "onnx",
    "onnxruntime",
    "fastapi",
    "pydantic",
    "uvicorn",
    "pypdf",
    "pypdfium2",
    "pillow",
    "cryptography",
    "pytest",
    "ruff",
]


def atomic_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(temporary, path)


def main() -> int:
    expected_venv = (ROOT / ".venv-ocr").resolve()
    actual_prefix = Path(sys.prefix).resolve()
    versions: dict[str, str | None] = {}
    errors: list[str] = []
    for name in REQUIRED:
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = None
            errors.append(f"missing_package:{name}")

    if actual_prefix != expected_venv:
        errors.append("not_running_inside_project_venv")
    if sys.version_info[:2] != (3, 12):
        errors.append("python_must_be_3_12")

    payload: dict[str, object] = {
        "schema_version": "1.0.0",
        "scope": "local_ocr_project_environment",
        "status": "PASS" if not errors else "BLOCKED",
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "operating_system": platform.platform(),
        "architecture": platform.machine(),
        "inside_project_venv": actual_prefix == expected_venv,
        "packages": versions,
        "errors": errors,
        "secrets_recorded": False,
    }
    atomic_json(REPORT, payload)
    print(json.dumps({"status": payload["status"], "errors": errors}, ensure_ascii=False))
    return 0 if not errors else 2


if __name__ == "__main__":
    raise SystemExit(main())
