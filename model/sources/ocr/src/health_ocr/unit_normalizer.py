from __future__ import annotations

import re

from health_ocr.validators import IndicatorDefinition

SPACE_PATTERN = re.compile(r"\s+")


def normalize_unit(
    raw_unit: str | None,
    definition: IndicatorDefinition,
) -> tuple[str | None, list[str]]:
    if raw_unit is None or not raw_unit.strip():
        return None, ["missing_unit"]
    compact = SPACE_PATTERN.sub("", raw_unit).replace("／", "/").replace("﹪", "%")
    if compact in definition.allowed_units:
        return compact, []
    mapped = definition.unit_variants.get(compact.lower())
    if mapped and mapped in definition.allowed_units:
        return mapped, ["unit_variant_normalized"] if mapped != raw_unit else []
    return None, ["unrecognized_unit"]


def convert_value(
    value: float, raw_unit: str, normalized_unit: str, definition: IndicatorDefinition
) -> tuple[float | None, list[str]]:
    variant_matches = definition.unit_variants.get(raw_unit.lower()) == normalized_unit
    if raw_unit == normalized_unit or variant_matches:
        return value, []
    return None, ["unit_conversion_not_approved"]
