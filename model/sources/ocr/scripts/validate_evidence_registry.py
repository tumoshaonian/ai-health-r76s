from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from health_ocr.evidence_registry import (
    REGISTRY_PATH,
    acceptance_evidence_keys,
    validate_evidence_registry,
)

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports" / "evidence_registry_validation.json"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--stage",
        choices=("pre_onnx", "pre_release", "complete"),
        default="pre_onnx",
    )
    parser.add_argument("--registry", type=Path, default=REGISTRY_PATH)
    parser.add_argument("--report", type=Path, default=REPORT)
    args = parser.parse_args()

    required = acceptance_evidence_keys(stage=args.stage)
    validation = validate_evidence_registry(required, registry_path=args.registry)
    structurally_valid = validation["structurally_valid"] is True
    payload = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(UTC).isoformat(),
        "stage": args.stage,
        "status": "PASS_STRUCTURE_ONLY" if structurally_valid else "BLOCKED",
        "required_evidence": sorted(required),
        "validation": validation,
        "formal_product_acceptance_evidence": False,
        "note": (
            "Registry validation binds files and metadata but does not authenticate "
            "human approvals or replace final product acceptance."
        ),
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.report.with_suffix(args.report.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(args.report)
    print(json.dumps({"status": payload["status"], "stage": args.stage}))
    return 0 if structurally_valid else 2


if __name__ == "__main__":
    raise SystemExit(main())
