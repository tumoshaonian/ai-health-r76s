from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.base import ClassifierMixin
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    balanced_accuracy_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    roc_auc_score,
)
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

from health_model.nhanes import FEATURES

TASK_FEATURES = {
    "ht": [feature for feature in FEATURES if feature not in {"sbp", "dbp"}],
    "dm": [feature for feature in FEATURES if feature not in {"glucose", "hba1c"}],
    "heart": FEATURES,
    "stroke": FEATURES,
}


@dataclass
class ModelBundle:
    task: str
    features: list[str]
    estimator: ClassifierMixin
    calibrator: LogisticRegression
    threshold: float
    version: str = "engineering-nhanes-2015-2018-v0.2"

    def predict_raw(self, frame: pd.DataFrame) -> np.ndarray:
        return self.estimator.predict_proba(frame[self.features])[:, 1]

    def predict_proba(self, frame: pd.DataFrame) -> np.ndarray:
        raw = np.clip(self.predict_raw(frame), 1e-6, 1 - 1e-6)
        logits = np.log(raw / (1 - raw)).reshape(-1, 1)
        return self.calibrator.predict_proba(logits)[:, 1]


def build_candidates(seed: int = 42) -> dict[str, Pipeline]:
    return {
        "logistic_regression": Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median", add_indicator=True)),
                ("scaler", StandardScaler()),
                (
                    "model",
                    LogisticRegression(max_iter=2000, class_weight="balanced", random_state=seed),
                ),
            ]
        ),
        "random_forest": Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median", add_indicator=True)),
                (
                    "model",
                    RandomForestClassifier(
                        n_estimators=300,
                        min_samples_leaf=5,
                        class_weight="balanced_subsample",
                        n_jobs=-1,
                        random_state=seed,
                    ),
                ),
            ]
        ),
        "xgboost": Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median", add_indicator=True)),
                (
                    "model",
                    XGBClassifier(
                        n_estimators=250,
                        max_depth=3,
                        learning_rate=0.05,
                        min_child_weight=5,
                        subsample=0.8,
                        colsample_bytree=0.8,
                        eval_metric="logloss",
                        n_jobs=4,
                        random_state=seed,
                    ),
                ),
            ]
        ),
        "mlp": Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median", add_indicator=True)),
                ("scaler", StandardScaler()),
                (
                    "model",
                    MLPClassifier(
                        hidden_layer_sizes=(32, 16),
                        alpha=0.01,
                        early_stopping=True,
                        max_iter=300,
                        random_state=seed,
                    ),
                ),
            ]
        ),
    }


def fit_platt(raw_probability: np.ndarray, y: np.ndarray) -> LogisticRegression:
    clipped = np.clip(raw_probability, 1e-6, 1 - 1e-6)
    logits = np.log(clipped / (1 - clipped)).reshape(-1, 1)
    calibrator = LogisticRegression(C=1e6, max_iter=1000, random_state=42)
    calibrator.fit(logits, y)
    return calibrator


def apply_platt(calibrator: LogisticRegression, raw_probability: np.ndarray) -> np.ndarray:
    clipped = np.clip(raw_probability, 1e-6, 1 - 1e-6)
    logits = np.log(clipped / (1 - clipped)).reshape(-1, 1)
    return calibrator.predict_proba(logits)[:, 1]


def expected_calibration_error(y: np.ndarray, probability: np.ndarray, bins: int = 10) -> float:
    edges = np.linspace(0.0, 1.0, bins + 1)
    assignments = np.minimum(np.digitize(probability, edges[1:-1]), bins - 1)
    result = 0.0
    for index in range(bins):
        mask = assignments == index
        if mask.any():
            result += mask.mean() * abs(float(y[mask].mean()) - float(probability[mask].mean()))
    return float(result)


def select_threshold(y: np.ndarray, probability: np.ndarray) -> float:
    candidates = np.linspace(0.05, 0.95, 181)
    scores = [f1_score(y, probability >= threshold, zero_division=0) for threshold in candidates]
    return float(candidates[int(np.argmax(scores))])


def binary_metrics(y: np.ndarray, probability: np.ndarray, threshold: float) -> dict[str, float]:
    prediction = (probability >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y, prediction, labels=[0, 1]).ravel()
    return {
        "roc_auc": float(roc_auc_score(y, probability)),
        "pr_auc": float(average_precision_score(y, probability)),
        "f1": float(f1_score(y, prediction, zero_division=0)),
        "balanced_accuracy": float(balanced_accuracy_score(y, prediction)),
        "sensitivity": float(tp / (tp + fn)) if tp + fn else float("nan"),
        "specificity": float(tn / (tn + fp)) if tn + fp else float("nan"),
        "brier": float(brier_score_loss(y, probability)),
        "ece": expected_calibration_error(y, probability),
        "threshold": float(threshold),
        "n": len(y),
        "positive": int(y.sum()),
    }


def bootstrap_intervals(
    y: np.ndarray,
    probability: np.ndarray,
    threshold: float,
    repetitions: int = 1000,
    seed: int = 42,
) -> dict[str, list[float]]:
    rng = np.random.default_rng(seed)
    collected: dict[str, list[float]] = {
        key: [] for key in ["roc_auc", "pr_auc", "f1", "balanced_accuracy", "brier", "ece"]
    }
    for _ in range(repetitions):
        indices = rng.integers(0, len(y), len(y))
        sampled_y = y[indices]
        if np.unique(sampled_y).size < 2:
            continue
        sampled = binary_metrics(sampled_y, probability[indices], threshold)
        for key, values in collected.items():
            values.append(sampled[key])
    return {
        key: [
            float(np.quantile(values, 0.025)),
            float(np.quantile(values, 0.975)),
        ]
        for key, values in collected.items()
    }


def subgroup_metrics(
    frame: pd.DataFrame, y: np.ndarray, probability: np.ndarray, threshold: float
) -> list[dict]:
    missing_rate = frame.isna().mean(axis=1)
    groups = {
        "age_lt_40": frame["age"].lt(40),
        "age_40_59": frame["age"].between(40, 59, inclusive="both"),
        "age_ge_60": frame["age"].ge(60),
        "gender_1": frame["gender"].eq(1),
        "gender_2": frame["gender"].eq(2),
        "missing_low": missing_rate.le(missing_rate.quantile(1 / 3)),
        "missing_high": missing_rate.ge(missing_rate.quantile(2 / 3)),
    }
    results = []
    for name, mask in groups.items():
        positions = np.flatnonzero(mask.to_numpy())
        if len(positions) < 30 or np.unique(y[positions]).size < 2:
            results.append({"group": name, "n": len(positions), "status": "INSUFFICIENT"})
            continue
        metrics = binary_metrics(y[positions], probability[positions], threshold)
        metrics.update({"group": name, "status": "OK"})
        results.append(metrics)
    return results


def permutation_explanation(
    estimator: ClassifierMixin,
    validation_x: pd.DataFrame,
    validation_y: np.ndarray,
    seed: int = 42,
) -> list[dict[str, float | str]]:
    result = permutation_importance(
        estimator,
        validation_x,
        validation_y,
        scoring="roc_auc",
        n_repeats=10,
        random_state=seed,
        n_jobs=-1,
    )
    order = np.argsort(result.importances_mean)[::-1]
    return [
        {
            "feature": validation_x.columns[index],
            "importance_mean": float(result.importances_mean[index]),
            "importance_std": float(result.importances_std[index]),
        }
        for index in order
    ]
