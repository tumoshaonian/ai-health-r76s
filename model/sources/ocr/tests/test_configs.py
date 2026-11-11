from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_all_json_configs_parse() -> None:
    for path in sorted((ROOT / "configs").glob("*.json")):
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["schema_version"] == "1.0.0", path


def test_indicator_dictionary_has_frozen_minimum_scope() -> None:
    parsed = json.loads(
        (ROOT / "configs" / "health_indicator_dictionary.json").read_text(encoding="utf-8")
    )
    indicators = parsed["indicators"]
    assert len(indicators) >= 21
    assert len({item["standard_name"] for item in indicators}) == len(indicators)
    assert all(item["requires_confirmation"] is True for item in indicators)
    assert all(item["allow_auto_submit"] is False for item in indicators)


def test_product_status_defaults_fail_closed() -> None:
    state = json.loads((ROOT / "state" / "loop_state.json").read_text(encoding="utf-8"))
    statuses = state["statuses"]
    assert statuses["real_product_data_ready"] == "BLOCKED"
    assert statuses["formal_training_started"] is False
    assert statuses["independent_validation_complete"] is False
    assert statuses["rk3568_validation_complete"] is False
    assert statuses["product_complete"] is False


def test_product_data_contract_matches_authoritative_receipt_schema() -> None:
    schema = json.loads(
        (ROOT / "configs" / "dataset_receipt.schema.json").read_text(encoding="utf-8")
    )
    contract = json.loads(
        (ROOT / "configs" / "product_data_contract.json").read_text(encoding="utf-8")
    )
    assert contract["receipt_required_fields"] == schema["required_fields"]
    assert contract["required_splits"] == schema["split_values"]
    assert "CHARLS" in contract["permanently_excluded_datasets"]
