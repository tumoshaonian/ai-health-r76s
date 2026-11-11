from __future__ import annotations

import json

from health_ocr.release_gates import final_acceptance_errors


def main() -> int:
    errors = final_acceptance_errors()
    print(
        json.dumps(
            {
                "status": "BLOCKED",
                "rk3568_validation_complete": False,
                "real_device_report_created": False,
                "reasons": errors or ["approved_real_device_validation_not_configured"],
            }
        )
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
