from __future__ import annotations

from datetime import date

import pytest

from extraction import extract


TODAY = date(2026, 7, 16)


CASES = [
    ("我今天血压120/80", "blood_pressure", 120, 80),
    ("爸爸昨天高压一百三十低压八十五", "blood_pressure", 130, 85),
    ("妈妈血糖6.5", "blood_glucose", 6.5, None),
    ("爷爷空腹血糖七点二", "blood_glucose", 7.2, None),
    ("奶奶心率72", "heart_rate", 72, None),
    ("我的脉搏八十八", "heart_rate", 88, None),
    ("我体温36.5度", "temperature", 36.5, None),
    ("孩子体温三十七点二", "temperature", 37.2, None),
    ("我的体重65公斤", "weight", 65, None),
    ("妈妈体重一百二十斤", "weight", 60, None),
    ("我身高175厘米", "height", 175, None),
    ("爸爸身高一米七八", "height", 178, None),
    ("女儿身高1.62米", "height", 162, None),
    ("今天血压118/76，心率70", "heart_rate", 70, None),
    ("妈妈血糖5.9，体重55kg", "weight", 55, None),
    ("2026年7月15日我的体温36.8", "temperature", 36.8, None),
    ("7月14号爸爸心率65", "heart_rate", 65, None),
    ("前天爷爷血糖8.1", "blood_glucose", 8.1, None),
    ("老公血压125和82", "blood_pressure", 125, 82),
    ("老婆温度37度", "temperature", 37, None),
    ("儿子心率一百零二", "heart_rate", 102, None),
    ("女儿血糖值为四点八", "blood_glucose", 4.8, None),
    ("我今天量了血压，结果是118比76", "blood_pressure", 118, 76),
    ("高压140，低压90", "blood_pressure", 140, 90),
    ("血糖值为5.8 mmol/l", "blood_glucose", 5.8, None),
    ("心率每分钟60次", "heart_rate", 60, None),
    ("体重70kg", "weight", 70, None),
    ("身高180cm", "height", 180, None),
    ("体温38度", "temperature", 38, None),
    ("奶奶今天血压135/88，心率75，体温36.6", "blood_pressure", 135, 88),
]


@pytest.mark.parametrize(("text", "metric", "value", "secondary"), CASES)
def test_extract_measurements(text: str, metric: str, value: float, secondary: float | None) -> None:
    result = extract(text, today=TODAY)
    found = {item["metric"]: item for item in result["measurements"]}
    assert metric in found
    assert found[metric]["value"] == pytest.approx(value)
    assert found[metric]["value_secondary"] == secondary
    assert result["requires_confirmation"] is True


@pytest.mark.parametrize(
    "text",
    ["今天天气不错", "帮我打开电视", "大家晚上好", "我有点累", "明天记得买菜"],
)
def test_chat_does_not_create_measurements(text: str) -> None:
    result = extract(text, today=TODAY)
    assert result["measurements"] == []
    assert result["requires_confirmation"] is False


def test_owner_and_date() -> None:
    result = extract("爸爸昨天血压120/80", today=TODAY)
    assert result["owner"] == "爸爸"
    assert result["date"] == "2026-07-15"


def test_out_of_range_value_is_not_silently_trusted() -> None:
    item = extract("体温55度", today=TODAY)["measurements"][0]
    assert item["confidence"] == 0.4
    assert item["warning"]
