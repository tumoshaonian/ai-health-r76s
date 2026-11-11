import json

from health_model.api import HealthInput, input_frame
from health_model.engineering_scores import assess_engineering_rules


def assess(**values: float):
    return assess_engineering_rules(input_frame(HealthInput(**values)))


def test_missing_inputs_stay_explicit_and_grade_is_unavailable() -> None:
    result = assess(age=45, gender=1)

    assert result["input_quality"]["provided_count"] == 2
    assert result["dimension_scores"]["metabolic"]["score"] is None
    assert result["dimension_scores"]["organ_function"]["score"] is None
    assert result["grade"]["value"] == "UNAVAILABLE"
    assert result["grade"]["clinical_grade"] is False
    json.dumps(result, allow_nan=False)


def test_metabolic_flags_are_transparent_and_monotonic() -> None:
    lower = assess(gender=1, bmi=22, waist=80)
    higher = assess(gender=1, bmi=29, waist=95)

    low_dimension = lower["dimension_scores"]["metabolic"]
    high_dimension = higher["dimension_scores"]["metabolic"]
    assert low_dimension["score"] == 100
    assert high_dimension["score"] < low_dimension["score"]
    assert {flag["rule_id"] for flag in high_dimension["flags"]} == {
        "adult_bmi_band",
        "sex_specific_waist_band",
    }


def test_bmi_can_be_derived_but_is_reported_as_derived() -> None:
    result = assess(gender=2, height=160, weight=64, waist=80)

    derived = result["input_quality"]["derived_items"]
    assert derived[0]["field"] == "bmi"
    assert derived[0]["used_for"] == "metabolic_rule_score_only"


def test_single_high_blood_pressure_value_never_claims_diagnosis() -> None:
    result = assess(sbp=145, dbp=92)
    dimension = result["dimension_scores"]["cardiovascular"]

    assert dimension["score"] == 65
    assert "不能据此诊断" in dimension["flags"][0]["message"]
    assert any(
        "单次血压" in warning["warning"] for warning in result["input_quality"]["context_warnings"]
    )


def test_complete_rule_inputs_produce_limited_engineering_grade() -> None:
    result = assess(
        gender=2,
        bmi=23,
        waist=78,
        sbp=118,
        dbp=76,
        smoking_current=0,
        creatinine=0.8,
    )

    assert result["grade"]["value"] == "engineering_A"
    assert result["grade"]["status"] == "LIMITED_ENGINEERING_GRADE"
    assert result["grade"]["trained_model"] is False
    assert result["dimension_scores"]["organ_function"]["score"] is None
