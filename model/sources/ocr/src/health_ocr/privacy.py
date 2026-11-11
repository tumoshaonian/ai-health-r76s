from __future__ import annotations

import re

SENSITIVE_PATTERNS: dict[str, re.Pattern[str]] = {
    "identity_number": re.compile(r"(?<![A-Za-z0-9])\d{17}[\dXx](?![A-Za-z0-9])"),
    "phone_number": re.compile(r"(?<![A-Za-z0-9])1[3-9]\d{9}(?![A-Za-z0-9])"),
    "date_of_birth": re.compile(
        r"(?:出生日期|出生)\s*[:：]?\s*\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?"
    ),
    "medical_record_number": re.compile(
        r"(?:病案号|门诊号|住院号|医保号|报告流水号)\s*[:：]?\s*[A-Za-z0-9-]{4,}"
    ),
    "address": re.compile(r"(?:地址|住址)\s*[:：]?\s*[^\n]{4,80}"),
    "name": re.compile(r"(?:姓名)\s*[:：]?\s*[\u4e00-\u9fff·]{2,20}"),
}

HEALTH_VALUE_WITH_UNIT = re.compile(
    r"(?<![\w.])[-+]?\d+(?:[.,]\d+)?\s*"
    r"(?:mmol/L|mg/dL|mmHg|[μµu]mol/L|g/dL|g/L|U/L|(?:×|x)?10\^?(?:9|12)/L)\b",
    re.I,
)
DECIMAL_PERCENT_VALUE = re.compile(r"(?<![\w.])[-+]?\d+[.,]\d+\s*%(?!\w)")
LABELED_PERCENT_VALUE = re.compile(
    r"(?:HbA1c|A1C|糖化血红蛋白)[^\n\d]{0,20}\d{1,2}\s*%",
    re.I,
)


def detect_sensitive_categories(text: str) -> list[str]:
    return [name for name, pattern in SENSITIVE_PATTERNS.items() if pattern.search(text)]


def redact_sensitive_text(text: str) -> str:
    redacted = text
    for name, pattern in SENSITIVE_PATTERNS.items():
        redacted = pattern.sub(f"[REDACTED_{name.upper()}]", redacted)
    return redacted


def contains_health_value(text: str) -> bool:
    return bool(
        HEALTH_VALUE_WITH_UNIT.search(text)
        or DECIMAL_PERCENT_VALUE.search(text)
        or LABELED_PERCENT_VALUE.search(text)
    )


def assert_safe_log_message(message: str) -> None:
    categories = detect_sensitive_categories(message)
    if categories or contains_health_value(message):
        raise ValueError("sensitive_or_health_value_log_message_rejected")
