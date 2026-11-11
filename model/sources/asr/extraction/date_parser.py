"""Parse relative and explicit Chinese dates without network access."""

from __future__ import annotations

import re
from datetime import date, timedelta


RELATIVE_DAYS = {"前天": -2, "昨天": -1, "今天": 0, "明天": 1, "后天": 2}


def parse_date(text: str, today: date | None = None) -> tuple[str, float]:
    current = today or date.today()
    explicit = re.search(r"(?:(\d{4})年)?(\d{1,2})月(\d{1,2})[日号]?", text)
    if explicit:
        year = int(explicit.group(1) or current.year)
        parsed = date(year, int(explicit.group(2)), int(explicit.group(3)))
        return parsed.isoformat(), 0.99
    for phrase, offset in RELATIVE_DAYS.items():
        if phrase in text:
            return (current + timedelta(days=offset)).isoformat(), 0.98
    return current.isoformat(), 0.6
