from __future__ import annotations

import json
import os
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from health_ocr.privacy import assert_safe_log_message

ALLOWED_FIELDS = {
    "task_id",
    "event_code",
    "duration_bucket",
    "file_size_bucket",
    "error_code",
    "component_version_hash",
}


class PrivacySafeAuditLogger:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def record(self, event_code: str, **fields: Any) -> None:
        if not set(fields).issubset(ALLOWED_FIELDS - {"event_code"}):
            raise ValueError("audit_field_not_allowlisted")
        assert_safe_log_message(event_code)
        for value in fields.values():
            assert_safe_log_message(str(value))
        payload = {
            "timestamp": datetime.now(UTC).isoformat(),
            "event_code": event_code,
            **fields,
        }
        line = json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n"
        with self._lock, self.path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(line)
            stream.flush()
            os.fsync(stream.fileno())
