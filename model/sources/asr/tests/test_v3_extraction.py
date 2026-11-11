from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from extraction import build_v3_records, extract


TODAY = date(2026, 8, 10)
CASES = [
    ("爸爸血压120/80", "爸爸", "blood_pressure", 120, 80),
    ("妈妈血压118/76", "妈妈", "blood_pressure", 118, 76),
    ("爷爷高压130低压85", "爷爷", "blood_pressure", 130, 85),
    ("奶奶高压一百四十低压九十", "奶奶", "blood_pressure", 140, 90),
    ("外公血压125比82", "外公", "blood_pressure", 125, 82),
    ("外婆血压135和88", "外婆", "blood_pressure", 135, 88),
    ("哥哥血压121/79", "哥哥", "blood_pressure", 121, 79),
    ("弟弟血压116/74", "弟弟", "blood_pressure", 116, 74),
    ("姐姐血压119/77", "姐姐", "blood_pressure", 119, 77),
    ("妹妹血压110/70", "妹妹", "blood_pressure", 110, 70),
    ("血压120/80", "本人", "blood_pressure", 120, 80),
    ("我血压120/80", "本人", "blood_pressure", 120, 80),
    ("爸爸血糖5.6", "爸爸", "blood_glucose", 5.6, None),
    ("妈妈空腹血糖七点二", "妈妈", "blood_glucose", 7.2, None),
    ("爷爷餐后血糖8.1", "爷爷", "blood_glucose", 8.1, None),
    ("奶奶血糖值为四点八", "奶奶", "blood_glucose", 4.8, None),
    ("外公血糖6.0", "外公", "blood_glucose", 6.0, None),
    ("外婆血糖五点九", "外婆", "blood_glucose", 5.9, None),
    ("哥哥血糖6.2", "哥哥", "blood_glucose", 6.2, None),
    ("弟弟血糖5.1", "弟弟", "blood_glucose", 5.1, None),
    ("姐姐血糖5.3", "姐姐", "blood_glucose", 5.3, None),
    ("妹妹血糖4.9", "妹妹", "blood_glucose", 4.9, None),
    ("今天血压122/81", "本人", "blood_pressure", 122, 81),
    ("昨天妈妈血糖6.4", "妈妈", "blood_glucose", 6.4, None),
    ("7月20号爸爸血压128/84", "爸爸", "blood_pressure", 128, 84),
    ("妈妈今天高压126低压78", "妈妈", "blood_pressure", 126, 78),
    ("爷爷空腹血糖六点八", "爷爷", "blood_glucose", 6.8, None),
    ("奶奶血压132、86", "奶奶", "blood_pressure", 132, 86),
    ("外婆血糖值5.7 mmol/l", "外婆", "blood_glucose", 5.7, None),
    ("本人今天血压117/75", "本人", "blood_pressure", 117, 75),
]


@pytest.mark.parametrize(("text", "owner", "metric", "value", "secondary"), CASES)
def test_v3_fixed_acceptance_pack(text, owner, metric, value, secondary):
    payload = extract(text, today=TODAY)
    records = build_v3_records(payload, datetime(2026, 8, 10, tzinfo=timezone.utc))
    assert any(
        record["member"] == owner
        and record["metric"] == metric
        and record["value"] == pytest.approx(value)
        and record["value_secondary"] == secondary
        for record in records
    )
    assert all(len(record) == 10 and record["source"] == "voice" for record in records)


def test_v3_filters_non_voice_scope_and_splits_dual_metric():
    filtered = build_v3_records(extract("妈妈心率72体温36.5"))
    assert filtered == []
    records = build_v3_records(extract("妈妈血压120/80，血糖5.6"))
    assert [record["metric"] for record in records] == ["blood_pressure", "blood_glucose"]
