from __future__ import annotations

import hashlib

import pytest
from pydantic import ValidationError

from health_ocr.schemas import HealthModelInput, IndicatorResult, Provenance


def test_extraction_schema_rejects_implicit_confirmation() -> None:
    provenance = Provenance(
        source_sha256=hashlib.sha256(b"source").hexdigest(),
        ocr_engine="test",
        ocr_engine_version="1",
        preprocessing_version="1",
        dictionary_sha256=hashlib.sha256(b"dictionary").hexdigest(),
        synthetic_engineering_only=True,
    )
    with pytest.raises(ValidationError):
        IndicatorResult(
            standard_name="fasting_glucose",
            display_name="空腹血糖",
            raw_text="空腹血糖 6.8 mmol/L",
            raw_value="6.8",
            normalized_value=6.8,
            raw_unit="mmol/L",
            normalized_unit="mmol/L",
            ocr_confidence=0.99,
            extraction_confidence=0.99,
            source_page=1,
            confirmed=True,
            provenance=provenance,
        )


def test_health_model_handoff_schema_cannot_claim_product_approval() -> None:
    with pytest.raises(ValidationError):
        HealthModelInput.model_validate(
            {
                "schema_version": "1.0.0",
                "scope": (
                    "engineering_adapter_pending_health_model_product_schema_and_"
                    "medical_approval"
                ),
                "source": "confirmed_local_examination_report_ocr_engineering_adapter",
                "confirmed": True,
                "values": {},
                "provenance": {},
                "missing_values_are_omitted_not_zero": True,
                "synthetic_engineering_only": True,
                "health_model_product_schema_approved": True,
                "medical_unit_conversion_approved": False,
                "clinical_diagnosis": False,
            }
        )


def test_schema_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        Provenance(
            source_sha256=hashlib.sha256(b"source").hexdigest(),
            ocr_engine="test",
            ocr_engine_version="1",
            preprocessing_version="1",
            dictionary_sha256=hashlib.sha256(b"dictionary").hexdigest(),
            synthetic_engineering_only=True,
            hidden_health_value="6.8",
        )
