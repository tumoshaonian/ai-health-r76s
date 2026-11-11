from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any

from health_ocr.schemas import ConfirmedDocument
from health_ocr.validators import load_indicator_dictionary

ROOT = Path(__file__).resolve().parents[2]
CONTRACT_PATH = ROOT / "configs" / "health_model_adapter_contract.json"


class AdapterError(ValueError):
    pass


@lru_cache(maxsize=1)
def _load_contract() -> dict[str, Any]:
    contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    if contract.get("schema_version") != "1.0.0":
        raise AdapterError("unsupported_adapter_contract_schema")
    policy = contract.get("policy", {})
    if policy.get("unsupported_indicator_action") != "reject_document":
        raise AdapterError("adapter_contract_must_reject_unsupported_indicators")
    if policy.get("approved_unit_conversions"):
        raise AdapterError("adapter_unit_conversion_rules_require_implementation_review")
    fields = contract.get("fields")
    if not isinstance(fields, dict) or not fields:
        raise AdapterError("adapter_contract_fields_missing")
    targets = [item.get("target") for item in fields.values()]
    if len(targets) != len(set(targets)):
        raise AdapterError("adapter_contract_duplicate_target_field")
    return contract


def to_health_model_input(document: ConfirmedDocument) -> dict[str, Any]:
    contract = _load_contract()
    if (
        document.schema_version != contract["ocr_schema_version"]
        or document.status != "confirmed"
    ):
        raise AdapterError("unconfirmed_or_unsupported_ocr_schema")
    definitions, current_dictionary_hash = load_indicator_dictionary()
    values: dict[str, float] = {}
    provenance: dict[str, dict[str, Any]] = {}
    synthetic_engineering_only = False
    for indicator in document.indicators:
        if indicator.confirmed is not True:
            raise AdapterError("unconfirmed_indicator_rejected")
        if indicator.standard_name not in definitions:
            raise AdapterError("indicator_missing_from_current_dictionary")
        if indicator.provenance.dictionary_sha256 != current_dictionary_hash:
            raise AdapterError("stale_or_mismatched_indicator_dictionary")
        field_contract = contract["fields"].get(indicator.standard_name)
        if field_contract is None:
            raise AdapterError("unsupported_indicator_for_health_model")
        mapped = field_contract["target"]
        if mapped in values:
            raise AdapterError("multiple_confirmed_values_for_health_model_field")
        if indicator.normalized_unit != field_contract["target_unit"]:
            raise AdapterError("unit_conversion_not_approved_for_health_model")
        minimum, maximum = field_contract["target_range"]
        if not math.isfinite(indicator.normalized_value):
            raise AdapterError("non_finite_health_model_value")
        if not minimum <= indicator.normalized_value <= maximum:
            raise AdapterError("health_model_value_out_of_range")
        values[mapped] = indicator.normalized_value
        synthetic_engineering_only = (
            synthetic_engineering_only
            or indicator.provenance.synthetic_engineering_only
        )
        provenance[mapped] = {
            "ocr_task_id": document.task_id,
            "source_sha256": indicator.provenance.source_sha256,
            "dictionary_sha256": indicator.provenance.dictionary_sha256,
            "human_modified": indicator.provenance.human_modified,
            "confirmed_at": indicator.confirmed_at,
            "unit": indicator.normalized_unit,
            "source_indicator": indicator.standard_name,
        }
    return {
        "schema_version": contract["health_model_input_schema_version"],
        "scope": contract["scope"],
        "source": "confirmed_local_examination_report_ocr_engineering_adapter",
        "confirmed": True,
        "values": values,
        "provenance": provenance,
        "missing_values_are_omitted_not_zero": True,
        "synthetic_engineering_only": synthetic_engineering_only,
        "health_model_product_schema_approved": contract["policy"][
            "product_schema_approved"
        ],
        "medical_unit_conversion_approved": contract["policy"][
            "medical_unit_conversion_approved"
        ],
        "clinical_diagnosis": False,
    }
