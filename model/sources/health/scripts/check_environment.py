from __future__ import annotations

import importlib.metadata
import json
import platform
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_VENV = (ROOT / ".venv-health").resolve()
REQUIRED_DIRS = [
    "configs",
    "data/raw",
    "data/interim",
    "data/processed",
    "docs/reference",
    "docs/data",
    "docs/compliance",
    "reports",
    "src/health_model",
    "tests",
    "checkpoints",
    "artifacts",
    "deploy",
    "expected",
]
REQUIRED_PACKAGES = [
    "fastapi",
    "joblib",
    "numpy",
    "onnx",
    "onnxruntime",
    "onnxscript",
    "pandas",
    "pyreadstat",
    "scikit-learn",
    "skl2onnx",
    "torch",
    "xgboost",
]


def main() -> int:
    executable = Path(sys.executable).resolve()
    prefix = Path(sys.prefix).resolve()
    checks = {
        "python_3_12": sys.version_info[:2] == (3, 12),
        "inside_project_venv": prefix == EXPECTED_VENV and EXPECTED_VENV in executable.parents,
        "required_directories": all((ROOT / item).is_dir() for item in REQUIRED_DIRS),
        "forbidden_raw_dataset_absent": not any(
            "charls" in path.name.casefold()
            for base in [ROOT / "data", ROOT / "checkpoints", ROOT / "artifacts"]
            for path in base.rglob("*")
        ),
    }
    package_versions: dict[str, str] = {}
    for package in REQUIRED_PACKAGES:
        try:
            package_versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            package_versions[package] = "MISSING"
    checks["required_packages"] = all(v != "MISSING" for v in package_versions.values())

    payload = {
        "status": "PASS" if all(checks.values()) else "FAIL",
        "checks": checks,
        "python": sys.version,
        "executable": str(executable),
        "prefix": str(prefix),
        "platform": platform.platform(),
        "packages": package_versions,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
