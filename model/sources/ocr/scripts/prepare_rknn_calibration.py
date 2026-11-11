from __future__ import annotations

import json

from health_ocr.release_gates import rknn_gate_errors


def main() -> int:
    errors = rknn_gate_errors()
    if errors:
        print(
            json.dumps(
                {
                    "status": "BLOCKED",
                    "calibration_manifest_created": False,
                    "synthetic_data_used": False,
                    "reasons": errors,
                }
            )
        )
        return 2
    raise RuntimeError("gates passed but authorized calibration preparation is not configured")


if __name__ == "__main__":
    raise SystemExit(main())
