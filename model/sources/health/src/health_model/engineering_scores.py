"""Transparent engineering-only health rule scores.

These rules exist to exercise product plumbing and explanation surfaces. They
are not a diagnostic instrument, a clinical grade, or a China production
model. Missing clinical context is surfaced instead of being imputed.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from health_model.nhanes import FEATURES

RULE_VERSION = "engineering-transparent-rules-v0.1"
RULE_SCOPE = "ENGINEERING_HEURISTIC_NOT_CLINICALLY_VALIDATED_NOT_PRODUCT_MODEL"
RULE_DISCLAIMER = (
    "工程演示规则，仅用于验证数据管线、解释和接口；不能用于诊断、治疗、分诊或中国市场正式上线。"
)

SOURCE_REFERENCES = {
    "nhc_bmi_waist_2025": {
        "title": "国家卫生健康委：成人体重与腰围健康提示",
        "url": ("https://www.nhc.gov.cn/xcs/c100122/202503/27b26d397f4941ff8ff3846ef40026ee.shtml"),
    },
    "nhc_blood_pressure_2023": {
        "title": "国家卫生健康委：血压健康提示",
        "url": ("https://www.nhc.gov.cn/ylyjs/gzdt/202309/ffdff7c654fb4350b8ec5abe456ec513.shtml"),
    },
    "nhc_health_literacy_2024": {
        "title": "国家卫生健康委：中国公民健康素养基本知识与技能（2024年版）",
        "url": ("https://www.nhc.gov.cn/xcs/c100123/202405/73a4927142f34152abed875634a3c13b.shtml"),
    },
}


def _value(frame: pd.DataFrame, field: str) -> float | None:
    value = frame.iloc[0][field]
    if pd.isna(value):
        return None
    return float(value)


def _flag(
    *,
    rule_id: str,
    feature: str,
    band: str,
    penalty: int,
    message: str,
    source_id: str,
) -> dict[str, Any]:
    return {
        "rule_id": rule_id,
        "feature": feature,
        "band": band,
        "penalty": penalty,
        "message": message,
        "source_id": source_id,
    }


def _dimension(
    *,
    expected_rules: list[str],
    evaluated_rules: list[str],
    penalties: list[int],
    flags: list[dict[str, Any]],
    notes: list[str] | None = None,
) -> dict[str, Any]:
    coverage = len(evaluated_rules) / len(expected_rules) if expected_rules else 0.0
    if not evaluated_rules:
        score: int | None = None
        status = "INSUFFICIENT_INPUT"
    else:
        score = max(0, 100 - sum(penalties))
        status = "AVAILABLE" if coverage == 1.0 else "LIMITED_INPUT"
    return {
        "score": score,
        "status": status,
        "coverage": round(coverage, 3),
        "evaluated_rules": evaluated_rules,
        "missing_rules": [rule for rule in expected_rules if rule not in evaluated_rules],
        "flags": flags,
        "notes": notes or [],
    }


def _metabolic(frame: pd.DataFrame, derived_items: list[dict[str, Any]]) -> dict[str, Any]:
    expected = ["adult_bmi_band", "sex_specific_waist_band"]
    evaluated: list[str] = []
    penalties: list[int] = []
    flags: list[dict[str, Any]] = []
    notes: list[str] = []

    bmi = _value(frame, "bmi")
    if bmi is None:
        height = _value(frame, "height")
        weight = _value(frame, "weight")
        if height is not None and weight is not None and height > 0:
            bmi = weight / ((height / 100.0) ** 2)
            derived_items.append(
                {
                    "field": "bmi",
                    "derived_from": ["height", "weight"],
                    "value": round(bmi, 3),
                    "used_for": "metabolic_rule_score_only",
                }
            )
    if bmi is not None:
        evaluated.append("adult_bmi_band")
        if bmi < 18.5:
            penalty = 20
            penalties.append(penalty)
            flags.append(
                _flag(
                    rule_id="adult_bmi_band",
                    feature="bmi",
                    band="below_18_5",
                    penalty=penalty,
                    message="BMI落入成人偏低体重工程提示区间；需结合个体情况评估。",
                    source_id="nhc_bmi_waist_2025",
                )
            )
        elif bmi >= 28.0:
            penalty = 35
            penalties.append(penalty)
            flags.append(
                _flag(
                    rule_id="adult_bmi_band",
                    feature="bmi",
                    band="at_or_above_28",
                    penalty=penalty,
                    message="BMI落入成人肥胖工程提示区间；本结果不构成诊断。",
                    source_id="nhc_bmi_waist_2025",
                )
            )
        elif bmi >= 24.0:
            penalty = 20
            penalties.append(penalty)
            flags.append(
                _flag(
                    rule_id="adult_bmi_band",
                    feature="bmi",
                    band="24_to_below_28",
                    penalty=penalty,
                    message="BMI落入成人超重工程提示区间；本结果不构成诊断。",
                    source_id="nhc_bmi_waist_2025",
                )
            )

    waist = _value(frame, "waist")
    gender = _value(frame, "gender")
    if waist is not None and gender in {1.0, 2.0}:
        evaluated.append("sex_specific_waist_band")
        threshold = 90.0 if gender == 1.0 else 85.0
        if waist >= threshold:
            penalty = 25
            penalties.append(penalty)
            flags.append(
                _flag(
                    rule_id="sex_specific_waist_band",
                    feature="waist",
                    band=f"at_or_above_{int(threshold)}_cm",
                    penalty=penalty,
                    message="腰围达到成人腹型肥胖工程提示阈值；本结果不构成诊断。",
                    source_id="nhc_bmi_waist_2025",
                )
            )
    elif waist is not None:
        notes.append("腰围已提供，但缺少有效性别编码，未执行性别特异腰围规则。")

    return _dimension(
        expected_rules=expected,
        evaluated_rules=evaluated,
        penalties=penalties,
        flags=flags,
        notes=notes,
    )


def _cardiovascular(frame: pd.DataFrame) -> dict[str, Any]:
    expected = ["single_measurement_blood_pressure_attention"]
    evaluated: list[str] = []
    penalties: list[int] = []
    flags: list[dict[str, Any]] = []
    notes: list[str] = []
    sbp = _value(frame, "sbp")
    dbp = _value(frame, "dbp")
    if sbp is not None or dbp is not None:
        evaluated.append(expected[0])
        notes.append("仅依据一次输入值作工程提示；高血压诊断需要规范、重复测量。")
        high = (sbp is not None and sbp >= 140.0) or (dbp is not None and dbp >= 90.0)
        attention = (sbp is not None and sbp >= 130.0) or (dbp is not None and dbp >= 80.0)
        if high:
            penalty = 35
            penalties.append(penalty)
            flags.append(
                _flag(
                    rule_id=expected[0],
                    feature="sbp_or_dbp",
                    band="single_value_at_or_above_140_or_90",
                    penalty=penalty,
                    message="单次血压输入达到较高工程提示区间；不能据此诊断高血压。",
                    source_id="nhc_blood_pressure_2023",
                )
            )
        elif attention:
            penalty = 20
            penalties.append(penalty)
            flags.append(
                _flag(
                    rule_id=expected[0],
                    feature="sbp_or_dbp",
                    band="single_value_at_or_above_130_or_80",
                    penalty=penalty,
                    message="单次血压输入达到需要关注的工程提示区间；不能据此诊断。",
                    source_id="nhc_blood_pressure_2023",
                )
            )
    return _dimension(
        expected_rules=expected,
        evaluated_rules=evaluated,
        penalties=penalties,
        flags=flags,
        notes=notes,
    )


def _organ_function(frame: pd.DataFrame) -> dict[str, Any]:
    observed = [
        name
        for name in ("creatinine", "bun", "uric_acid", "wbc", "hemoglobin", "platelet")
        if _value(frame, name) is not None
    ]
    return {
        "score": None,
        "status": "REFERENCE_CONTEXT_REQUIRED",
        "coverage": round(len(observed) / 6, 3),
        "observed_fields": observed,
        "evaluated_rules": [],
        "missing_rules": ["lab_method_and_reference_interval", "clinical_context"],
        "flags": [],
        "notes": ["实验室方法、参考区间、单位复核及临床上下文未纳入，器官功能分保持为空。"],
    }


def _lifestyle(frame: pd.DataFrame) -> dict[str, Any]:
    expected = ["current_smoking_indicator"]
    evaluated: list[str] = []
    penalties: list[int] = []
    flags: list[dict[str, Any]] = []
    smoking = _value(frame, "smoking_current")
    if smoking is not None:
        evaluated.append(expected[0])
        if smoking == 1.0:
            penalty = 30
            penalties.append(penalty)
            flags.append(
                {
                    "rule_id": expected[0],
                    "feature": "smoking_current",
                    "band": "current_smoking_reported",
                    "penalty": penalty,
                    "message": "当前吸烟状态触发生活方式工程提示；未评估烟量和累计暴露。",
                    "source_id": "nhc_health_literacy_2024",
                }
            )
    return _dimension(
        expected_rules=expected,
        evaluated_rules=evaluated,
        penalties=penalties,
        flags=flags,
        notes=["该维度当前仅覆盖当前吸烟状态，不代表完整生活方式评估。"],
    )


def _input_quality(frame: pd.DataFrame, derived_items: list[dict[str, Any]]) -> dict[str, Any]:
    supplied = [name for name in FEATURES if _value(frame, name) is not None]
    missing = [name for name in FEATURES if name not in supplied]
    context_warnings: list[dict[str, Any]] = []

    warning_specs = {
        "glucose": "缺少空腹/餐后及采样上下文，不用于透明规则评分。",
        "alcohol_days_per_year": "仅有饮酒频率、缺少饮酒量，不用于透明规则评分。",
        "sedentary_minutes": "缺少测量方法和活动强度上下文，不用于透明规则评分。",
        "sleep_weekday_hours": "仅有工作日睡眠时长，不能代表完整睡眠评估。",
    }
    for field, warning in warning_specs.items():
        if field in supplied:
            context_warnings.append({"field": field, "warning": warning})
    lab_fields = [
        field
        for field in ("creatinine", "bun", "uric_acid", "wbc", "hemoglobin", "platelet")
        if field in supplied
    ]
    if lab_fields:
        context_warnings.append(
            {
                "fields": lab_fields,
                "warning": "缺少实验室方法、参考区间和临床上下文，不用于器官功能评分。",
            }
        )
    if "sbp" in supplied or "dbp" in supplied:
        context_warnings.append(
            {
                "fields": [field for field in ("sbp", "dbp") if field in supplied],
                "warning": "单次血压输入只能作工程提示，不能用于高血压诊断。",
            }
        )
    return {
        "completeness": round(len(supplied) / len(FEATURES), 4),
        "provided_count": len(supplied),
        "expected_count": len(FEATURES),
        "provided_fields": supplied,
        "missing_fields": missing,
        "derived_items": derived_items,
        "context_warnings": context_warnings,
        "missing_values_are_not_penalized": True,
    }


def _rule_grade(dimensions: dict[str, dict[str, Any]]) -> dict[str, Any]:
    required = ["metabolic", "cardiovascular", "lifestyle"]
    available = [name for name in required if dimensions[name]["score"] is not None]
    if len(available) != len(required):
        return {
            "value": "UNAVAILABLE",
            "score": None,
            "status": "INSUFFICIENT_INPUT",
            "clinical_grade": False,
            "trained_model": False,
            "required_dimensions": required,
            "used_dimensions": available,
            "formula": "unweighted_mean_of_available_required_dimension_scores",
            "bands": "engineering_A>=85, B>=70, C>=55, D<55",
        }

    score = round(sum(float(dimensions[name]["score"]) for name in required) / 3.0, 1)
    if score >= 85:
        value = "engineering_A"
    elif score >= 70:
        value = "engineering_B"
    elif score >= 55:
        value = "engineering_C"
    else:
        value = "engineering_D"
    return {
        "value": value,
        "score": score,
        "status": "LIMITED_ENGINEERING_GRADE",
        "clinical_grade": False,
        "trained_model": False,
        "required_dimensions": required,
        "used_dimensions": required,
        "excluded_dimensions": ["organ_function"],
        "formula": "unweighted_mean(metabolic, cardiovascular, lifestyle)",
        "bands": "engineering_A>=85, B>=70, C>=55, D<55",
        "warning": "器官功能分未纳入；等级仅用于工程演示，不是健康或临床分级。",
    }


def assess_engineering_rules(frame: pd.DataFrame) -> dict[str, Any]:
    """Return transparent, fail-honest engineering scores for one input row."""

    derived_items: list[dict[str, Any]] = []
    dimensions = {
        "metabolic": _metabolic(frame, derived_items),
        "cardiovascular": _cardiovascular(frame),
        "organ_function": _organ_function(frame),
        "lifestyle": _lifestyle(frame),
    }
    return {
        "rule_scope": RULE_SCOPE,
        "rule_version": RULE_VERSION,
        "input_quality": _input_quality(frame, derived_items),
        "dimension_scores": dimensions,
        "grade": _rule_grade(dimensions),
        "source_references": SOURCE_REFERENCES,
        "disclaimer": RULE_DISCLAIMER,
    }
