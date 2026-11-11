"""JSON-backed medication reminder scheduler."""

from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable


TIME_PATTERN = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
REPEAT_VALUES = {"once", "daily", "weekdays"}


@dataclass(frozen=True)
class ReminderItem:
    id: str
    time: str
    member: str
    message: str
    repeat: str

    def key(self) -> str:
        return self.id


def parse_reminders_json(path: Path) -> list[ReminderItem]:
    if not path.exists():
        return []
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("reminders.json must contain an array")
    items: list[ReminderItem] = []
    for value in raw:
        item = ReminderItem(**value)
        if not TIME_PATTERN.fullmatch(item.time) or item.repeat not in REPEAT_VALUES:
            raise ValueError(f"invalid reminder: {item.id}")
        items.append(item)
    return items


class ReminderScheduler:
    def __init__(
        self,
        config_path: Path,
        callback: Callable[[ReminderItem], None],
        history_path: Path | None = None,
    ) -> None:
        self._config_path = Path(config_path)
        self._history_path = Path(history_path or self._config_path.with_name("reminder_history.json"))
        self._callback = callback
        self._items: list[ReminderItem] = []
        self._last_triggered = self._load_history()
        self._lock = threading.Lock()
        self.reload()

    def _load_history(self) -> dict[str, str]:
        if not self._history_path.exists():
            return {}
        value = json.loads(self._history_path.read_text(encoding="utf-8"))
        if not isinstance(value, dict) or not all(
            isinstance(key, str) and isinstance(item, str) for key, item in value.items()
        ):
            raise ValueError("reminder history must contain a string map")
        return value

    def _save_history(self) -> None:
        self._history_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._history_path.with_suffix(self._history_path.suffix + ".tmp")
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(self._last_triggered, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, self._history_path)

    def reload(self) -> None:
        items = parse_reminders_json(self._config_path)
        with self._lock:
            self._items = items

    @staticmethod
    def _is_due(item: ReminderItem, now: datetime) -> bool:
        if item.time != now.strftime("%H:%M"):
            return False
        if item.repeat == "weekdays" and now.weekday() >= 5:
            return False
        return True

    def tick(self, now: datetime | None = None) -> list[str]:
        self.reload()
        current = now or datetime.now().astimezone()
        date_key = current.date().isoformat()
        triggered: list[str] = []
        with self._lock:
            items = list(self._items)
        for item in items:
            if not self._is_due(item, current):
                continue
            last_triggered = self._last_triggered.get(item.key())
            if last_triggered == date_key or (item.repeat == "once" and last_triggered is not None):
                continue
            self._callback(item)
            self._last_triggered[item.key()] = date_key
            self._save_history()
            triggered.append(item.id)
        return triggered
