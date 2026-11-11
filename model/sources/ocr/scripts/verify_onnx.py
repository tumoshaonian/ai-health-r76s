from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from health_ocr.onnx_verifier import verify_onnx_alignment
from health_ocr.release_gates import onnx_gate_errors

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports" / "onnx_alignment.json"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path, default=ROOT / "deploy" / "onnx" / "product.onnx")
    parser.add_argument(
        "--contract",
        type=Path,
        default=ROOT / "configs" / "onnx_alignment_contract.json",
    )
    parser.add_argument("--report", type=Path, default=REPORT)
    args = parser.parse_args()
    errors = onnx_gate_errors()
    if errors:
        payload = {
            "schema_version": "1.0.0",
            "generated_at": datetime.now(UTC).isoformat(),
            "status": "BLOCKED",
            "onnx_verified": False,
            "reasons": errors,
            "formal_product_acceptance_evidence": False,
        }
        exit_code = 2
    else:
        result = verify_onnx_alignment(args.model, args.contract)
        verified = result["onnx_alignment_verified"] is True
        payload = {
            "schema_version": "1.0.0",
            "generated_at": datetime.now(UTC).isoformat(),
            "status": "PASS_ONNX_ALIGNMENT_ONLY" if verified else "BLOCKED",
            "onnx_verified": verified,
            "verification": result,
            "formal_product_acceptance_evidence": False,
        }
        exit_code = 0 if verified else 2
    args.report.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.report.with_suffix(args.report.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(args.report)
    print(json.dumps({"status": payload["status"], "onnx_verified": payload["onnx_verified"]}))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
