from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "reports" / "engineering_baseline_results.json"
REPORT = ROOT / "reports" / "engineering_extraction_results.json"


def main() -> int:
    if not SOURCE.is_file():
        print(json.dumps({"status": "BLOCKED", "reason": "engineering_baseline_missing"}))
        return 2
    source = json.loads(SOURCE.read_text(encoding="utf-8"))
    keys = (
        "synthetic_indicator_name_recall",
        "synthetic_exact_value_rate",
        "synthetic_decimal_point_exact_rate",
        "synthetic_exact_unit_rate",
    )
    if source.get("engineering_status") != "PASS_ENGINEERING_ONLY" or any(
        key not in source for key in keys
    ):
        print(json.dumps({"status": "FAIL", "reason": "baseline_result_invalid"}))
        return 2
    payload = {
        "schema_version": "1.0.0",
        "generated_at": datetime.now(UTC).isoformat(),
        "status": "PASS_ENGINEERING_ONLY",
        "scope": "SYNTHETIC_EXTRACTION_ONLY_NOT_PRODUCT_METRICS",
        "formal_data_used": False,
        "product_acceptance_evidence": False,
        "metrics": {key: source[key] for key in keys},
        "source_report": SOURCE.relative_to(ROOT).as_posix(),
    }
    temporary = REPORT.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(REPORT)
    print(json.dumps({"status": payload["status"], "product_evidence": False}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
