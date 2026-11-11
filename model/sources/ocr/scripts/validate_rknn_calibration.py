from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from health_ocr.rknn_calibration import DEFAULT_MANIFEST, validate_rknn_calibration_manifest

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports" / "rknn_calibration_validation.json"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--report", type=Path, default=REPORT)
    args = parser.parse_args()
    validation = validate_rknn_calibration_manifest(args.manifest)
    valid = validation["valid"] is True
    payload = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(UTC).isoformat(),
        "status": "PASS_STRUCTURE_ONLY" if valid else "BLOCKED",
        "validation": validation,
        "formal_product_acceptance_evidence": False,
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.report.with_suffix(args.report.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(args.report)
    print(json.dumps({"status": payload["status"], "valid": valid}))
    return 0 if valid else 2


if __name__ == "__main__":
    raise SystemExit(main())
