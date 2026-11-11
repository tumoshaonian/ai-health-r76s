from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated

import joblib
import pandas as pd
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from health_model import BASELINE_SCOPE, DISCLAIMER
from health_model.engineering_scores import assess_engineering_rules
from health_model.modeling import ModelBundle
from health_model.nhanes import FEATURES, LABELS

ROOT = Path(__file__).resolve().parents[2]
CHECKPOINTS = ROOT / "checkpoints" / "engineering_baselines"
RANGES = {
    "age": (18, 120),
    "gender": (1, 2),
    "height": (80, 230),
    "weight": (20, 350),
    "bmi": (8, 80),
    "waist": (30, 250),
    "sbp": (50, 300),
    "dbp": (20, 200),
    "glucose": (20, 1000),
    "hba1c": (2, 25),
    "total_cholesterol": (30, 1000),
    "hdl": (5, 250),
    "ldl": (5, 800),
    "triglycerides": (10, 5000),
    "creatinine": (0.1, 30),
    "bun": (1, 300),
    "uric_acid": (0.5, 30),
    "wbc": (0.1, 100),
    "hemoglobin": (2, 25),
    "platelet": (1, 2000),
    "smoking_current": (0, 1),
    "alcohol_days_per_year": (0, 365),
    "sedentary_minutes": (0, 1440),
    "sleep_weekday_hours": (0, 24),
}


class HealthInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    age: float | None = None
    gender: float | None = None
    height: float | None = None
    weight: float | None = None
    bmi: float | None = None
    waist: float | None = None
    sbp: float | None = None
    dbp: float | None = None
    glucose: float | None = None
    hba1c: float | None = None
    total_cholesterol: float | None = None
    hdl: float | None = None
    ldl: float | None = None
    triglycerides: float | None = None
    creatinine: float | None = None
    bun: float | None = None
    uric_acid: float | None = None
    wbc: float | None = None
    hemoglobin: float | None = None
    platelet: float | None = None
    smoking_current: float | None = None
    alcohol_days_per_year: float | None = None
    sedentary_minutes: float | None = None
    sleep_weekday_hours: float | None = None

    @model_validator(mode="after")
    def validate_ranges(self) -> HealthInput:
        for field, (minimum, maximum) in RANGES.items():
            value = getattr(self, field)
            if value is not None and not minimum <= value <= maximum:
                raise ValueError(f"{field} 必须在 [{minimum}, {maximum}] 范围内")
        if self.gender is not None and self.gender not in {1.0, 2.0}:
            raise ValueError("gender 必须为 1 或 2")
        if self.smoking_current is not None and self.smoking_current not in {0.0, 1.0}:
            raise ValueError("smoking_current 必须为 0 或 1")
        return self


class BatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    records: Annotated[list[HealthInput], Field(min_length=1, max_length=1000)]


@lru_cache
def load_bundles() -> dict[str, ModelBundle]:
    bundles = {}
    for task in LABELS:
        path = CHECKPOINTS / f"{task}.joblib"
        if not path.is_file():
            raise FileNotFoundError(path)
        bundle = joblib.load(path)
        if not isinstance(bundle, ModelBundle) or bundle.task != task:
            raise TypeError(f"模型产物类型或任务不匹配: {path}")
        bundles[task] = bundle
    return bundles


def input_frame(record: HealthInput) -> pd.DataFrame:
    values = record.model_dump()
    return pd.DataFrame([{feature: values.get(feature) for feature in FEATURES}])


def predict_one(record: HealthInput) -> dict:
    frame = input_frame(record)
    rule_assessment = assess_engineering_rules(frame)
    outputs = {}
    for task, bundle in load_bundles().items():
        probability = float(bundle.predict_proba(frame)[0])
        outputs[task] = {
            "probability": probability,
            "validation_selected_threshold": bundle.threshold,
            "engineering_alert": probability >= bundle.threshold,
        }
    return {
        "scope": BASELINE_SCOPE,
        "rule_scope": rule_assessment["rule_scope"],
        "rule_version": rule_assessment["rule_version"],
        "input_quality": rule_assessment["input_quality"],
        "risks": outputs,
        "dimension_scores": rule_assessment["dimension_scores"],
        "grade": rule_assessment["grade"],
        "model_alert_summary": {
            "type": "transparent_engineering_rule",
            "value": (
                "engineering_follow_up_flag"
                if any(item["engineering_alert"] for item in outputs.values())
                else "no_engineering_alert"
            ),
            "clinical_grade": False,
        },
        "rule_sources": rule_assessment["source_references"],
        "rule_disclaimer": rule_assessment["disclaimer"],
        "disclaimer": DISCLAIMER,
    }


app = FastAPI(
    title="Family Health Risk Engineering Baseline API",
    version="0.1.0",
    description=f"{BASELINE_SCOPE}。{DISCLAIMER}",
)


@app.get("/health")
def health() -> dict:
    try:
        bundles = load_bundles()
    except (FileNotFoundError, TypeError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"status": "ok", "models_loaded": sorted(bundles), "scope": BASELINE_SCOPE}


@app.get("/model/info")
def model_info() -> dict:
    try:
        bundles = load_bundles()
    except (FileNotFoundError, TypeError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {
        "scope": BASELINE_SCOPE,
        "models": {
            task: {
                "version": bundle.version,
                "features": bundle.features,
                "threshold": bundle.threshold,
            }
            for task, bundle in bundles.items()
        },
        "product_model": False,
        "disclaimer": DISCLAIMER,
    }


@app.post("/predict")
def predict(record: HealthInput) -> dict:
    try:
        return predict_one(record)
    except (FileNotFoundError, TypeError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/explain")
def explain(record: HealthInput) -> dict:
    frame = input_frame(record)
    explanations = {}
    for task, bundle in load_bundles().items():
        base = float(bundle.predict_proba(frame)[0])
        effects = []
        for feature in bundle.features:
            if pd.isna(frame.at[0, feature]):
                continue
            perturbed = frame.copy()
            perturbed.at[0, feature] = None
            probability = float(bundle.predict_proba(perturbed)[0])
            effects.append(
                {
                    "feature": feature,
                    "probability_change_when_marked_missing": probability - base,
                }
            )
        effects.sort(
            key=lambda item: abs(item["probability_change_when_marked_missing"]),
            reverse=True,
        )
        explanations[task] = {
            "probability": base,
            "method": "single_feature_missingness_perturbation",
            "causal": False,
            "effects": effects,
        }
    return {"scope": BASELINE_SCOPE, "explanations": explanations, "disclaimer": DISCLAIMER}


@app.post("/batch-predict")
def batch_predict(batch: BatchInput) -> dict:
    return {
        "scope": BASELINE_SCOPE,
        "results": [predict_one(record) for record in batch.records],
        "disclaimer": DISCLAIMER,
    }
