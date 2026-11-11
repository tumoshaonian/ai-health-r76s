from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from health_model.nhanes import FEATURES, LABELS

DEMO_SCOPE = "SYNTHETIC_DEMO_ONLY / AI模拟数据 / 非真实人群 / 非产品模型"
DEMO_DISCLAIMER = (
    "本结果仅用于软件演示。输入数据、标签和风险关系均由程序模拟，"
    "仅受公开中国人群汇总统计约束，不代表真实个体联合分布、中国人群模型性能"
    "或医学结论，不得用于医疗决策。"
)
GENERATOR_VERSION = "synthetic-health-demo-cn-aggregate-v2"
MODEL_VERSION = "synthetic-demo-cn-aggregate-v2"
POPULATION_PROFILE = "CN_PUBLIC_AGGREGATE_CONSTRAINED_DEMO_2020"
DATA_ORIGIN = "AI_SIMULATED_CN_AGGREGATE_CONSTRAINED_NOT_REAL"

# These are aggregate constraints for a software demo, not training records.
# The 60+ adult share is derived from 18.70% of the total population divided by
# the published 78.9% adult (18+) share. Within-band ages remain simulation assumptions.
CN_AGGREGATE_TARGETS = {
    "male_share": {"value": 0.5124, "tolerance": 0.002},
    "age_60_plus_share_among_adults": {"value": 0.2370, "tolerance": 0.003},
    "male_smoking_share": {"value": 0.505, "tolerance": 0.006},
    "female_smoking_share": {"value": 0.021, "tolerance": 0.004},
    "overweight_share_bmi_24_to_27_9": {"value": 0.343, "tolerance": 0.003},
    "obesity_share_bmi_28_plus": {"value": 0.164, "tolerance": 0.003},
    "hypertension_label_share": {"value": 0.275, "tolerance": 0.003},
    "diabetes_label_share": {"value": 0.119, "tolerance": 0.003},
    "male_height_mean_age_18_44_cm": {"value": 169.7, "tolerance": 1.0},
    "female_height_mean_age_18_44_cm": {"value": 158.0, "tolerance": 1.0},
    "male_weight_mean_kg": {"value": 69.6, "tolerance": 3.0},
    "female_weight_mean_kg": {"value": 59.0, "tolerance": 3.0},
}

CN_AGGREGATE_SOURCES = [
    {
        "topic": "nutrition_anthropometry_and_chronic_disease",
        "title": "《中国居民营养与慢性病状况报告（2020年）》发布会",
        "url": "https://www.chinanutri.cn/xwzx_238/xyxw/202012/t20201223_223422.html",
        "scope_note": "2015-2019 monitoring; public aggregate statistics only",
    },
    {
        "topic": "smoking",
        "title": "2018年中国成人烟草调查结果发布",
        "url": "https://www.chinacdc.cn/jkyj/yckz/jcpg/201905/t20190530_296449.html",
        "scope_note": "age 15+; sex-stratified public aggregate statistics only",
    },
    {
        "topic": "age_and_sex",
        "title": "第七次全国人口普查公报（第五号）",
        "url": "https://www.stats.gov.cn/sj/tjgb/rkpcgb/qgrkpcgb/202302/t20230206_1902005.html",
        "scope_note": "2020 census age aggregates only",
    },
    {
        "topic": "sex",
        "title": "第七次全国人口普查公报（第四号）",
        "url": "https://www.stats.gov.cn/xxgk/sjfb/zxfb2020/202105/t20210511_1817199.html",
        "scope_note": "2020 census sex aggregates only",
    },
]


def _sigmoid(value: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(value, -30.0, 30.0)))


def _draw_label(rng: np.random.Generator, logit: np.ndarray) -> np.ndarray:
    return (rng.random(len(logit)) < _sigmoid(logit)).astype(int)


def _exact_mask(
    rng: np.random.Generator,
    rows: int,
    share: float,
    score: np.ndarray | None = None,
) -> np.ndarray:
    count = round(rows * share)
    mask = np.zeros(rows, dtype=bool)
    if score is None:
        chosen = rng.choice(rows, size=count, replace=False)
    else:
        weights = np.exp(np.clip(score - np.max(score), -30.0, 0.0))
        chosen = rng.choice(rows, size=count, replace=False, p=weights / weights.sum())
    mask[chosen] = True
    return mask


def _exact_mask_for_indices(
    rng: np.random.Generator,
    indices: np.ndarray,
    total_rows: int,
    share: float,
    score: np.ndarray | None = None,
) -> np.ndarray:
    local = _exact_mask(rng, len(indices), share, score)
    result = np.zeros(total_rows, dtype=bool)
    result[indices[local]] = True
    return result


def _targeted_label(
    rng: np.random.Generator,
    logit: np.ndarray,
    target_share: float,
) -> np.ndarray:
    return _exact_mask(rng, len(logit), target_share, logit).astype(int)


def _generate_age(rng: np.random.Generator, rows: int) -> np.ndarray:
    older = _exact_mask(
        rng,
        rows,
        CN_AGGREGATE_TARGETS["age_60_plus_share_among_adults"]["value"],
    )
    age = np.empty(rows)
    age[~older] = rng.triangular(18, 39, 60, (~older).sum())
    age[older] = rng.triangular(60, 69, 89, older.sum())
    return np.rint(age)


def _generate_bmi(
    rng: np.random.Generator,
    age: np.ndarray,
    gender: np.ndarray,
    smoking: np.ndarray,
) -> np.ndarray:
    rows = len(age)
    risk_score = 0.018 * (age - 40) + 0.10 * (gender == 1) + 0.12 * smoking
    obese = _exact_mask(
        rng,
        rows,
        CN_AGGREGATE_TARGETS["obesity_share_bmi_28_plus"]["value"],
        risk_score,
    )
    remaining = np.flatnonzero(~obese)
    overweight_target = CN_AGGREGATE_TARGETS["overweight_share_bmi_24_to_27_9"]["value"]
    overweight_among_remaining = overweight_target / (1.0 - obese.mean())
    overweight = _exact_mask_for_indices(
        rng,
        remaining,
        rows,
        overweight_among_remaining,
        risk_score[remaining],
    )
    bmi = np.empty(rows)
    base_shift = 0.006 * (age - 45)
    healthy = ~(obese | overweight)
    bmi[healthy] = np.clip(
        rng.normal(20.9 + base_shift[healthy], 1.25),
        15.0,
        23.99,
    )
    bmi[overweight] = np.clip(
        rng.normal(25.1 + 0.2 * (gender[overweight] == 1), 0.65),
        24.0,
        27.99,
    )
    bmi[obese] = np.clip(
        rng.normal(29.3 + 0.3 * (gender[obese] == 1), 1.25),
        28.0,
        43.0,
    )
    return bmi


def generate_synthetic_demo(rows: int = 5000, seed: int = 20260803) -> pd.DataFrame:
    if rows < 1000:
        raise ValueError("Demo 至少生成 1000 行，避免过小数据破坏分区演示")
    rng = np.random.default_rng(seed)
    age = _generate_age(rng, rows)
    male = _exact_mask(rng, rows, CN_AGGREGATE_TARGETS["male_share"]["value"])
    gender = np.where(male, 1, 2)

    smoking = np.zeros(rows, dtype=int)
    for value, target in [(1, "male_smoking_share"), (2, "female_smoking_share")]:
        indices = np.flatnonzero(gender == value)
        smoking_mask = _exact_mask_for_indices(
            rng,
            indices,
            rows,
            CN_AGGREGATE_TARGETS[target]["value"],
            score=0.005 * age[indices],
        )
        smoking[smoking_mask] = 1

    height_base = np.where(gender == 1, 169.7, 158.0)
    age_height_adjustment = -0.035 * np.maximum(age - 44, 0)
    height = np.clip(
        rng.normal(height_base + age_height_adjustment, 6.0),
        140,
        195,
    )
    bmi = _generate_bmi(rng, age, gender, smoking)
    weight = bmi * np.square(height / 100)
    waist = np.clip(0.72 * weight + 0.18 * age + rng.normal(24, 7, rows), 55, 150)
    sbp = np.clip(
        92 + 0.58 * age + 0.72 * (bmi - 22) + 5 * smoking + rng.normal(0, 11, rows),
        75,
        210,
    )
    dbp = np.clip(
        54 + 0.30 * age + 0.48 * (bmi - 22) + rng.normal(0, 8, rows),
        40,
        130,
    )
    glucose = np.clip(
        72 + 0.32 * age + 1.25 * (bmi - 22) + rng.normal(0, 16, rows),
        55,
        320,
    )
    hba1c = np.clip(
        4.2 + 0.009 * age + 0.055 * (bmi - 22) + rng.normal(0, 0.55, rows),
        3.5,
        13,
    )
    total_cholesterol = np.clip(
        125 + 0.8 * age + 0.7 * (bmi - 22) + rng.normal(0, 30, rows),
        70,
        380,
    )
    hdl = np.clip(
        63 - 0.55 * (bmi - 22) - 6 * smoking + rng.normal(0, 10, rows),
        20,
        110,
    )
    ldl = np.clip(total_cholesterol - hdl - rng.normal(28, 12, rows), 25, 260)
    triglycerides = np.clip(
        65 + 3.6 * (bmi - 22) + 0.4 * age + rng.normal(0, 45, rows),
        30,
        600,
    )
    creatinine = np.clip(
        rng.normal(
            np.where(gender == 1, 0.95, 0.76) + 0.002 * (age - 45),
            0.16,
            rows,
        ),
        0.35,
        2.5,
    )
    bun = np.clip(8 + 0.15 * age + rng.normal(0, 3.2, rows), 3, 45)
    uric_acid = np.clip(
        rng.normal(
            5.1 + 0.75 * (gender == 1) + 0.045 * (bmi - 22),
            1.0,
            rows,
        ),
        2,
        12,
    )
    wbc = np.clip(rng.normal(6.2 + 0.45 * smoking, 1.4, rows), 2, 18)
    hemoglobin = np.clip(
        rng.normal(np.where(gender == 1, 14.7, 13.2), 1.1, rows),
        8,
        19,
    )
    platelet = np.clip(rng.normal(235, 52, rows), 80, 520)
    alcohol_days = np.clip(
        rng.gamma(1.4 + 0.6 * (gender == 1), 28, rows),
        0,
        365,
    )
    sedentary = np.clip(rng.normal(455 + 1.1 * age, 125, rows), 60, 1000)
    sleep = np.clip(
        rng.normal(7.2 - 0.004 * sedentary + 0.002 * 455, 0.85, rows),
        4,
        10,
    )

    ht_logit = -5.0 + 0.055 * age + 0.09 * (bmi - 22) + 0.42 * smoking
    ht = _targeted_label(
        rng,
        ht_logit,
        CN_AGGREGATE_TARGETS["hypertension_label_share"]["value"],
    )
    dm_logit = -5.8 + 0.045 * age + 0.11 * (bmi - 22) + 0.004 * (triglycerides - 100)
    dm = _targeted_label(
        rng,
        dm_logit,
        CN_AGGREGATE_TARGETS["diabetes_label_share"]["value"],
    )
    heart = _draw_label(
        rng,
        -7.2 + 0.065 * age + 0.75 * ht + 0.45 * dm + 0.45 * smoking + 0.004 * (ldl - 100),
    )
    stroke = _draw_label(
        rng,
        -8.0 + 0.078 * age + 0.85 * ht + 0.55 * dm + 0.30 * smoking,
    )

    frame = pd.DataFrame(
        {
            "person_key": [f"SYNTH-CN-DEMO-{index:07d}" for index in range(rows)],
            "synthetic_demo_only": True,
            "data_origin": DATA_ORIGIN,
            "population_profile": POPULATION_PROFILE,
            "age": age,
            "gender": gender,
            "height": height,
            "weight": weight,
            "bmi": bmi,
            "waist": waist,
            "sbp": sbp,
            "dbp": dbp,
            "glucose": glucose,
            "hba1c": hba1c,
            "total_cholesterol": total_cholesterol,
            "hdl": hdl,
            "ldl": ldl,
            "triglycerides": triglycerides,
            "creatinine": creatinine,
            "bun": bun,
            "uric_acid": uric_acid,
            "wbc": wbc,
            "hemoglobin": hemoglobin,
            "platelet": platelet,
            "smoking_current": smoking,
            "alcohol_days_per_year": alcohol_days,
            "sedentary_minutes": sedentary,
            "sleep_weekday_hours": sleep,
            "label_ht": ht,
            "label_dm": dm,
            "label_heart": heart,
            "label_stroke": stroke,
        }
    )
    order = rng.permutation(rows)
    split = np.full(rows, "train", dtype=object)
    split[order[int(rows * 0.70) : int(rows * 0.90)]] = "validation"
    split[order[int(rows * 0.90) :]] = "test"
    frame.insert(4, "split", split)

    low_measurement_contact = rng.random(rows) < 0.25
    laboratory = {
        "glucose",
        "hba1c",
        "total_cholesterol",
        "hdl",
        "ldl",
        "triglycerides",
        "creatinine",
        "bun",
        "uric_acid",
        "wbc",
        "hemoglobin",
        "platelet",
    }
    lifestyle = {
        "alcohol_days_per_year",
        "sedentary_minutes",
        "sleep_weekday_hours",
    }
    never_missing = {"age", "gender", "height", "bmi", "smoking_current"}
    for feature in FEATURES:
        if feature in never_missing:
            continue
        base_rate = 0.07 if feature in laboratory else 0.05 if feature in lifestyle else 0.025
        probability = base_rate + 0.08 * low_measurement_contact + 0.025 * (age < 35)
        frame.loc[rng.random(rows) < probability, feature] = np.nan
    return frame


def aggregate_profile_stats(frame: pd.DataFrame) -> dict[str, float]:
    male = frame["gender"].eq(1)
    female = frame["gender"].eq(2)
    age_18_44 = frame["age"].between(18, 44)
    return {
        "male_share": float(male.mean()),
        "age_60_plus_share_among_adults": float(frame["age"].ge(60).mean()),
        "male_smoking_share": float(frame.loc[male, "smoking_current"].mean()),
        "female_smoking_share": float(frame.loc[female, "smoking_current"].mean()),
        "overweight_share_bmi_24_to_27_9": float(frame["bmi"].between(24, 27.999).mean()),
        "obesity_share_bmi_28_plus": float(frame["bmi"].ge(28).mean()),
        "hypertension_label_share": float(frame["label_ht"].mean()),
        "diabetes_label_share": float(frame["label_dm"].mean()),
        "male_height_mean_age_18_44_cm": float(frame.loc[male & age_18_44, "height"].mean()),
        "female_height_mean_age_18_44_cm": float(frame.loc[female & age_18_44, "height"].mean()),
        "male_weight_mean_kg": float(frame.loc[male, "weight"].mean()),
        "female_weight_mean_kg": float(frame.loc[female, "weight"].mean()),
    }


def validate_aggregate_profile(frame: pd.DataFrame) -> dict:
    observed = aggregate_profile_stats(frame)
    checks = {}
    for name, rule in CN_AGGREGATE_TARGETS.items():
        difference = abs(observed[name] - rule["value"])
        checks[name] = {
            "target": rule["value"],
            "observed": observed[name],
            "tolerance": rule["tolerance"],
            "absolute_difference": difference,
            "status": "PASS" if difference <= rule["tolerance"] else "FAIL",
        }
    return {
        "profile": POPULATION_PROFILE,
        "status": ("PASS" if all(item["status"] == "PASS" for item in checks.values()) else "FAIL"),
        "checks": checks,
        "representative_microdata_claim": False,
        "product_performance_claim": False,
    }


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def demo_dataset_manifest(
    path: Path,
    frame: pd.DataFrame,
    seed: int,
    display_path: str | None = None,
) -> dict:
    return {
        "scope": DEMO_SCOPE,
        "generator_version": GENERATOR_VERSION,
        "population_profile": POPULATION_PROFILE,
        "population_profile_validation": validate_aggregate_profile(frame),
        "aggregate_sources": CN_AGGREGATE_SOURCES,
        "seed": seed,
        "rows": len(frame),
        "features": FEATURES,
        "labels": LABELS,
        "file": display_path or path.as_posix(),
        "sha256": sha256(path),
        "synthetic_data": True,
        "real_person_records": False,
        "commercial_authorization_evidence": False,
        "eligible_for_product_training": False,
        "representative_china_microdata": False,
        "disclaimer": DEMO_DISCLAIMER,
    }


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
