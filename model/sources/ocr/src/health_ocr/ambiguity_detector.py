from __future__ import annotations

from health_ocr.validators import IndicatorDefinition


def ambiguity_warnings(
    *,
    raw_value: str | None,
    normalized_value: float | None,
    normalized_unit: str | None,
    ocr_confidence: float,
    extraction_confidence: float,
    definition: IndicatorDefinition,
) -> list[str]:
    warnings: list[str] = []
    if ocr_confidence < 0.90:
        warnings.append("low_ocr_confidence")
    if extraction_confidence < 0.90:
        warnings.append("low_extraction_confidence")
    if raw_value is None or normalized_value is None:
        warnings.append("missing_or_invalid_numeric_value")
        return warnings
    if normalized_unit is None:
        warnings.append("unit_confirmation_required")
    minimum, maximum = definition.plausible_range(normalized_unit)
    if not minimum <= normalized_value <= maximum:
        warnings.append("outside_plausible_input_range")
        if "." not in raw_value and "," not in raw_value:
            divided = normalized_value / 10
            if minimum <= divided <= maximum:
                warnings.append("possible_decimal_point_omission")
    if any(token in raw_value for token in ("O", "o", "I", "l", "S", "B")):
        warnings.append("alphanumeric_numeric_confusion")
    return list(dict.fromkeys(warnings))
