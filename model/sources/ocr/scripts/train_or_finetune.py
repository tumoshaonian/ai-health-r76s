from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    state = json.loads((ROOT / "state" / "loop_state.json").read_text(encoding="utf-8"))
    statuses = state["statuses"]
    errors = []
    if statuses.get("real_product_data_ready") != "PASS":
        errors.append("commercially_authorized_real_product_data_not_ready")
    if statuses.get("annotation_quality_ready") != "PASS":
        errors.append("annotation_quality_not_accepted")
    if statuses.get("license_audit") != "PASS_FINAL":
        errors.append("licenses_not_finally_approved")
    if errors:
        print(
            json.dumps(
                {
                    "status": "BLOCKED",
                    "training_started": False,
                    "checkpoint_created": False,
                    "reasons": errors,
                }
            )
        )
        return 2
    raise RuntimeError("gates passed but approved formal training implementation is not configured")


if __name__ == "__main__":
    raise SystemExit(main())
