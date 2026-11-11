from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from health_model.china_public import (
    CHINA_PUBLIC_SCOPE,
    TaskData,
    _candidate_estimators,
    _development_split,
    assert_no_person_overlap,
    convert_source_units,
)
from health_model.china_public_onnx import find_probability
from health_model.china_public_runtime import ChinaPublicEdgeRuntime


def test_china_public_scope_cannot_be_presented_as_product() -> None:
    assert "非正式产品模型" in CHINA_PUBLIC_SCOPE
    assert "非诊断" in CHINA_PUBLIC_SCOPE


def test_development_split_is_person_disjoint_and_stratified() -> None:
    frame = pd.DataFrame(
        {
            "person_id": range(200),
            "label": [0, 1] * 100,
            "age": range(200),
            "gender": [1, 2] * 100,
        }
    )
    train, validation, test = _development_split(frame, seed=42)
    task = TaskData(
        task="ht",
        outcome="test",
        features=["age", "gender"],
        train=train,
        validation=validation,
        test=test,
    )
    assert_no_person_overlap(task)
    assert len(train) == 140
    assert len(validation) == 30
    assert len(test) == 30
    assert all(split["label"].nunique() == 2 for split in [train, validation, test])


def test_find_probability_uses_positive_class_column() -> None:
    labels = np.array([0, 1])
    probabilities = np.array([[0.8, 0.2], [0.1, 0.9]], dtype=np.float32)
    observed = find_probability([labels, probabilities])
    np.testing.assert_allclose(observed, [0.2, 0.9])


def test_xgboost_onnx_contract_has_no_hidden_missing_indicator_columns() -> None:
    candidates = _candidate_estimators(seed=42, positive_weight=3.0)
    assert candidates["xgboost"].named_steps["imputer"].add_indicator is False


def test_china_source_units_are_converted_to_api_mg_dl_contract() -> None:
    frame = pd.DataFrame({"glucose": [6.0], "creatinine": [88.4], "uric_acid": [594.8]})
    observed = convert_source_units(
        frame,
        {"glucose": 18.0182, "creatinine": 1 / 88.4, "uric_acid": 1 / 59.48},
    )
    np.testing.assert_allclose(
        observed[["glucose", "creatinine", "uric_acid"]].to_numpy(),
        [[108.1092, 1.0, 10.0]],
    )
    assert observed.at[0, "glucose"] < 7.0 * 18.0182


def test_china_public_edge_runtime_is_hash_bound_and_hides_probability_by_default() -> None:
    root = Path(__file__).resolve().parents[1]
    runtime = ChinaPublicEdgeRuntime.from_latest_report(root)
    result = runtime.predict(
        {
            "age": 52,
            "gender": 1,
            "height": 168,
            "weight": 72,
            "bmi": 25.5,
            "sbp": 138,
            "dbp": 86,
            "glucose": 108,
            "total_cholesterol": 195,
            "hdl": 48,
            "ldl": 121,
            "triglycerides": 136,
            "creatinine": 0.95,
            "bun": 16,
            "uric_acid": 6.2,
            "smoking_current": 0,
        }
    )
    assert result["backend"] == "onnxruntime_cpu"
    assert result["target_device_validated"] is False
    assert result["probability_exposed"] is False
    assert set(result["alerts"]) == {"dm", "ht"}
    assert all("engineering_probability" not in item for item in result["alerts"].values())


def test_china_public_edge_runtime_rejects_non_numeric_input() -> None:
    root = Path(__file__).resolve().parents[1]
    runtime = ChinaPublicEdgeRuntime.from_latest_report(root)
    with pytest.raises(ValueError, match="age"):
        runtime.predict({"age": "52"})
