from __future__ import annotations

import pandas as pd

from health_model.nhanes import FEATURES, LABELS
from health_model.synthetic_demo import (
    DATA_ORIGIN,
    DEMO_SCOPE,
    POPULATION_PROFILE,
    generate_synthetic_demo,
    validate_aggregate_profile,
)


def test_synthetic_demo_is_deterministic_and_explicitly_marked() -> None:
    first = generate_synthetic_demo(rows=1000, seed=7)
    second = generate_synthetic_demo(rows=1000, seed=7)
    pd.testing.assert_frame_equal(first, second)
    assert first["synthetic_demo_only"].eq(True).all()
    assert first["data_origin"].eq(DATA_ORIGIN).all()
    assert first["population_profile"].eq(POPULATION_PROFILE).all()
    assert first["person_key"].str.startswith("SYNTH-CN-DEMO-").all()


def test_synthetic_demo_has_required_pipeline_columns_and_splits() -> None:
    frame = generate_synthetic_demo(rows=1000, seed=8)
    assert set(FEATURES).issubset(frame.columns)
    assert {f"label_{task}" for task in LABELS}.issubset(frame.columns)
    assert frame["split"].value_counts().to_dict() == {
        "train": 700,
        "validation": 200,
        "test": 100,
    }
    assert not {"name", "phone", "id_card", "email"}.intersection(frame.columns)


def test_demo_scope_cannot_be_confused_with_product_scope() -> None:
    assert "SYNTHETIC_DEMO_ONLY" in DEMO_SCOPE
    assert "非产品模型" in DEMO_SCOPE


def test_china_public_aggregate_constraints_pass_without_microdata_claim() -> None:
    frame = generate_synthetic_demo(rows=5000, seed=20260803)
    validation = validate_aggregate_profile(frame)
    assert validation["status"] == "PASS"
    assert validation["representative_microdata_claim"] is False
    assert validation["product_performance_claim"] is False
