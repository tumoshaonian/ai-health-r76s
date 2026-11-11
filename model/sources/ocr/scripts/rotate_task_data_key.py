from __future__ import annotations

import base64
import binascii
import json
import os
from pathlib import Path

from health_ocr.key_rotation import KeyRotationError, rotate_task_data_key

ROOT = Path(__file__).resolve().parents[1]


def _decode_key(variable_name: str) -> bytes:
    encoded = os.getenv(variable_name, "")
    if not encoded or encoded.startswith("replace-with-"):
        raise KeyRotationError(f"{variable_name}_not_configured")
    try:
        key = base64.b64decode(encoded, altchars=b"-_", validate=True)
    except (ValueError, binascii.Error) as exc:
        raise KeyRotationError(f"{variable_name}_invalid_base64url") from exc
    if len(key) != 32:
        raise KeyRotationError(f"{variable_name}_must_decode_to_32_bytes")
    return key


def main() -> int:
    try:
        count = rotate_task_data_key(
            ROOT / "runtime" / "tasks",
            old_key=_decode_key("HEALTH_OCR_DATA_KEY"),
            new_key=_decode_key("HEALTH_OCR_NEW_DATA_KEY"),
            audit_path=ROOT / "logs" / "audit.jsonl",
        )
    except KeyRotationError as exc:
        print(json.dumps({"status": "BLOCKED", "reason": str(exc)}))
        return 2
    print(json.dumps({"status": "PASS_ENGINEERING_KEY_ROTATION", "records": count}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
