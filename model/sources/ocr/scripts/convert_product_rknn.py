from __future__ import annotations

import json

from health_ocr.release_gates import rknn_gate_errors


def main() -> int:
    errors = rknn_gate_errors()
    if errors:
        print(json.dumps({"status": "BLOCKED", "artifact_created": False, "reasons": errors}))
        return 2
    raise RuntimeError("gates passed but approved RKNN conversion environment is not configured")


if __name__ == "__main__":
    raise SystemExit(main())
