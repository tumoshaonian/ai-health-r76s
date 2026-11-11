from __future__ import annotations

import pytest
from pydantic import ValidationError

from scripts.predict_cli import predict_payload


def test_cli_single_record_preserves_engineering_scope() -> None:
    result = predict_payload({"age": 50, "gender": 1})
    assert result["scope"] == "工程基线 / 美国人群公共数据 / 非中国上线最终模型"
    assert set(result["risks"]) == {"ht", "dm", "heart", "stroke"}
    assert "不构成医疗诊断" in result["disclaimer"]


def test_cli_batch_is_bounded_and_scoped() -> None:
    result = predict_payload([{"age": 40}, {"age": 60}])
    assert len(result["results"]) == 2
    assert all(item["scope"] == result["scope"] for item in result["results"])


def test_cli_rejects_out_of_range_input() -> None:
    with pytest.raises(ValidationError):
        predict_payload({"age": 999})
