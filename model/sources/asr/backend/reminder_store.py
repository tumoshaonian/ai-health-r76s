"""Thread-safe and atomic reminders.json persistence."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any
from typing import Callable, TypeVar


T = TypeVar("T")


class ReminderStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        if not self.path.exists():
            self.save([])

    def load(self) -> list[dict[str, Any]]:
        with self._lock:
            value = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(value, list):
                raise ValueError("reminders file must contain an array")
            return value

    def save(self, records: list[dict[str, Any]]) -> None:
        with self._lock:
            self._save_unlocked(records)

    def _save_unlocked(self, records: list[dict[str, Any]]) -> None:
        encoded = json.dumps(records, ensure_ascii=False, indent=2) + "\n"
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, self.path)

    def mutate(self, operation: Callable[[list[dict[str, Any]]], T]) -> T:
        """Apply one read-modify-write transaction under the process lock."""

        with self._lock:
            records = self.load()
            result = operation(records)
            self._save_unlocked(records)
            return result
