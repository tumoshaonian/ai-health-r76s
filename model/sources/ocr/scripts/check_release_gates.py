from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from health_ocr.release_gates import (
    final_acceptance_errors,
    onnx_gate_errors,
    rknn_gate_errors,
)

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports" / "release_gate_status.json"


def main() -> int:
    onnx_errors = onnx_gate_errors()
    rknn_errors = rknn_gate_errors()
    final_errors = final_acceptance_errors()
    payload = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(UTC).isoformat(),
        "onnx": {"status": "BLOCKED" if onnx_errors else "PASS", "reasons": onnx_errors},
        "rknn": {"status": "BLOCKED" if rknn_errors else "PASS", "reasons": rknn_errors},
        "final_product_acceptance": {
            "status": "BLOCKED" if final_errors else "PASS",
            "reasons": final_errors,
        },
        "product_complete": not final_errors,
    }
    temporary = REPORT.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(REPORT)
    print(json.dumps({"final_status": payload["final_product_acceptance"]["status"]}))
    return 0 if not final_errors else 2


if __name__ == "__main__":
    raise SystemExit(main())
