from __future__ import annotations

import json
from pathlib import Path

from evaluate_ocr import _evaluation_signature

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports" / "engineering_baseline_results.json"


def main() -> int:
    if not REPORT.is_file():
        print(json.dumps({"status": "BLOCKED", "reason": "engineering_baseline_missing"}))
        return 2
    payload = json.loads(REPORT.read_text(encoding="utf-8"))
    current_signature = _evaluation_signature(str(payload.get("engine_version", "")))
    valid = (
        payload.get("scope") == "SYNTHETIC_ENGINEERING_BASELINE_NOT_PRODUCT_METRICS"
        and payload.get("engineering_status") == "PASS_ENGINEERING_ONLY"
        and payload.get("product_acceptance_evidence") is False
        and payload.get("formal_data_used") is False
        and payload.get("evaluation_signature") == current_signature
    )
    print(
        json.dumps(
            {
                "status": "PASS_ENGINEERING_ONLY" if valid else "FAIL",
                "report": REPORT.relative_to(ROOT).as_posix(),
                "product_evidence": False,
                "evaluation_signature_current": (
                    payload.get("evaluation_signature") == current_signature
                ),
            }
        )
    )
    return 0 if valid else 2


if __name__ == "__main__":
    raise SystemExit(main())
