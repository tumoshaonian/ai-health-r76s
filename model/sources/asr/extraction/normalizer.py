"""Normalize spoken Chinese numbers and common measurement wording."""

from __future__ import annotations

import re
import unicodedata


DIGITS = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}
SMALL_UNITS = {"十": 10, "百": 100, "千": 1000}
NUMBER_PATTERN = re.compile(r"[零〇一二两三四五六七八九十百千万点]+")


def chinese_number_to_text(value: str) -> str:
    if "点" in value:
        integer, fractional = value.split("点", 1)
        fraction = "".join(str(DIGITS[char]) for char in fractional if char in DIGITS)
        return f"{chinese_integer(integer)}.{fraction}" if fraction else str(chinese_integer(integer))
    return str(chinese_integer(value))


def chinese_integer(value: str) -> int:
    if not value:
        return 0
    if not any(char in SMALL_UNITS or char == "万" for char in value):
        return int("".join(str(DIGITS[char]) for char in value if char in DIGITS) or "0")
    total = 0
    section = 0
    number = 0
    for char in value:
        if char in DIGITS:
            number = DIGITS[char]
        elif char in SMALL_UNITS:
            section += (number or 1) * SMALL_UNITS[char]
            number = 0
        elif char == "万":
            total += (section + number) * 10_000
            section = 0
            number = 0
    return total + section + number


def normalize_spoken_text(text: str) -> str:
    value = unicodedata.normalize("NFKC", text).strip().lower()
    value = NUMBER_PATTERN.sub(lambda match: chinese_number_to_text(match.group()), value)
    replacements = {
        "毫米汞柱": "mmhg",
        "毫摩尔每升": "mmol/l",
        "公斤": "kg",
        "千克": "kg",
        "厘米": "cm",
        "公分": "cm",
        "摄氏度": "度",
    }
    for source, target in replacements.items():
        value = value.replace(source, target)
    return re.sub(r"\s+", " ", value)
