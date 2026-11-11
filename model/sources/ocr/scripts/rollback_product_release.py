from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

from health_ocr.release_manager import ReleaseError, rollback_release

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports" / "release_rollback.json"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("target_release_id")
    parser.add_argument("--report", type=Path, default=REPORT)
    args = parser.parse_args()
    try:
        pointer = rollback_release(args.target_release_id)
        payload = {
            "schema_version": "1.0.0",
            "generated_at": datetime.now(UTC).isoformat(),
            "status": "PASS",
            "release_id": pointer["release_id"],
            "manifest_sha256": pointer["manifest_sha256"],
            "previous_release_id": pointer["previous_release_id"],
            "rollback_pointer_switched": True,
            "formal_rollback_acceptance_complete": False,
            "note": "Health checks, OCR smoke tests and named incident approval remain required.",
        }
        exit_code = 0
    except ReleaseError as exc:
        payload = {
            "schema_version": "1.0.0",
            "generated_at": datetime.now(UTC).isoformat(),
            "status": "BLOCKED",
            "error_code": exc.code,
            "reasons": exc.reasons,
            "rollback_pointer_switched": False,
            "formal_rollback_acceptance_complete": False,
        }
        exit_code = 2
    args.report.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.report.with_suffix(args.report.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(args.report)
    print(
        json.dumps(
            {
                "status": payload["status"],
                "switched": payload["rollback_pointer_switched"],
            }
        )
    )
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
