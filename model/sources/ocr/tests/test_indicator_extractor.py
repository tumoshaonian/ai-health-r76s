from __future__ import annotations

import hashlib

from health_ocr.indicator_extractor import extract_indicators
from health_ocr.schemas import OCRLine, Provenance
from health_ocr.validators import load_indicator_dictionary


def provenance() -> Provenance:
    _, dictionary_hash = load_indicator_dictionary()
    return Provenance(
        source_sha256=hashlib.sha256(b"synthetic").hexdigest(),
        ocr_engine="static_engineering_fixture",
        ocr_engine_version="1",
        preprocessing_version="test",
        dictionary_sha256=dictionary_hash,
        synthetic_engineering_only=True,
    )


def test_extracts_numeric_unit_and_reference_range_without_confirmation() -> None:
    result = extract_indicators(
        [
            OCRLine(
                text="空腹血糖 6.8 mmol/L 参考范围 3.9-6.1",
                confidence=0.97,
                source_page=1,
                source_box=[10, 20, 300, 50],
            )
        ],
        provenance(),
    )
    assert len(result) == 1
    indicator = result[0]
    assert indicator.standard_name == "fasting_glucose"
    assert indicator.raw_value == "6.8"
    assert indicator.normalized_value == 6.8
    assert indicator.normalized_unit == "mmol/L"
    assert indicator.reference_range_raw == "3.9-6.1"
    assert indicator.requires_confirmation is True
    assert indicator.confirmed is False


def test_possible_decimal_omission_is_warning_not_silent_repair() -> None:
    result = extract_indicators(
        [OCRLine(text="空腹血糖 68 mmol/L", confidence=0.98, source_page=1)],
        provenance(),
    )[0]
    assert result.normalized_value == 68.0
    assert "outside_plausible_input_range" in result.warnings
    assert "possible_decimal_point_omission" in result.warnings
    assert result.normalized_value != 6.8


def test_missing_unit_requires_confirmation() -> None:
    result = extract_indicators(
        [OCRLine(text="尿酸 420", confidence=0.98, source_page=1)], provenance()
    )[0]
    assert result.normalized_unit is None
    assert "missing_unit" in result.warnings
    assert "unit_confirmation_required" in result.warnings


def test_duplicate_indicator_is_never_silently_collapsed() -> None:
    results = extract_indicators(
        [
            OCRLine(text="白细胞 5.2 ×10^9/L", confidence=0.98, source_page=1),
            OCRLine(text="白细胞 5.4 ×10^9/L", confidence=0.98, source_page=2),
        ],
        provenance(),
    )
    assert len(results) == 2
    assert all("duplicate_indicator" in item.warnings for item in results)

