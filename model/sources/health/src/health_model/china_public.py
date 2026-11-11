from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import joblib
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

from health_model.modeling import (
    ModelBundle,
    apply_platt,
    binary_metrics,
    bootstrap_intervals,
    fit_platt,
    select_threshold,
    subgroup_metrics,
)

CHINA_PUBLIC_SCOPE = (
    "中国公开CC0数据工程候选 / 健康提示预警 / 非诊断 / 非正式产品模型"
)

RICH_EXPECTED = {
    "bytes": 28_340_131,
    "digest_type": "md5",
    "digest": "b468cc3704b11ba1bd21532451fe2856",
}
HANGZHOU_EXPECTED = {
    "bytes": 1_439_079,
    "digest_type": "sha256",
    "digest": "0824bca667160625fba7677c7cf3281545c241bbf68d277d95099ca5d7eddc63",
}

RICH_FEATURES = [
    "age",
    "gender",
    "height",
    "weight",
    "bmi",
    "sbp",
    "dbp",
    "glucose",
    "total_cholesterol",
    "hdl",
    "ldl",
    "triglycerides",
    "creatinine",
    "bun",
    "smoking_current",
]

HANGZHOU_HT_FEATURES = [
    "age",
    "gender",
    "bmi",
    "sbp",
    "dbp",
    "glucose",
    "total_cholesterol",
    "creatinine",
    "uric_acid",
]

INPUT_UNITS = {
    "age": "year",
    "gender": "code_1_male_2_female",
    "height": "cm",
    "weight": "kg",
    "bmi": "kg/m2",
    "sbp": "mmHg",
    "dbp": "mmHg",
    "glucose": "mg/dL",
    "total_cholesterol": "mg/dL",
    "hdl": "mg/dL",
    "ldl": "mg/dL",
    "triglycerides": "mg/dL",
    "creatinine": "mg/dL",
    "bun": "mg/dL",
    "uric_acid": "mg/dL",
    "smoking_current": "binary_1_current_0_not_current",
}

RICH_SOURCE_TO_INPUT_FACTORS = {
    "glucose": 18.0182,
    "total_cholesterol": 38.67,
    "hdl": 38.67,
    "ldl": 38.67,
    "triglycerides": 88.57,
    "creatinine": 1 / 88.4,
    "bun": 2.801,
}

HANGZHOU_SOURCE_TO_INPUT_FACTORS = {
    "glucose": 18.0182,
    "total_cholesterol": 38.67,
    "creatinine": 1 / 88.4,
    "uric_acid": 1 / 59.48,
}


@dataclass(frozen=True)
class TaskData:
    task: str
    outcome: str
    features: list[str]
    train: pd.DataFrame
    validation: pd.DataFrame
    test: pd.DataFrame
    external: pd.DataFrame | None = None
    external_name: str | None = None


def file_digest(path: Path, algorithm: str) -> str:
    digest = hashlib.new(algorithm)
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_raw_file(path: Path, expected: dict[str, int | str]) -> dict[str, int | str]:
    if not path.is_file():
        raise FileNotFoundError(path)
    observed_bytes = path.stat().st_size
    algorithm = str(expected["digest_type"])
    observed_digest = file_digest(path, algorithm)
    if observed_bytes != expected["bytes"] or observed_digest != expected["digest"]:
        raise ValueError(
            f"原始数据校验失败: {path.name}, bytes={observed_bytes}, {algorithm}={observed_digest}"
        )
    return {
        "path": path.as_posix(),
        "bytes": observed_bytes,
        "digest_type": algorithm,
        "digest": observed_digest,
    }


def convert_source_units(
    frame: pd.DataFrame, factors: dict[str, float]
) -> pd.DataFrame:
    result = frame.copy()
    for feature, factor in factors.items():
        if feature not in result:
            raise ValueError(f"单位转换字段不存在: {feature}")
        result[feature] = pd.to_numeric(result[feature], errors="coerce") * factor
    return result


def load_rich_diabetes(path: Path) -> pd.DataFrame:
    verify_raw_file(path, RICH_EXPECTED)
    raw = pd.read_excel(path, sheet_name="RC")
    diagnosis_columns = [
        column for column in raw.columns if str(column).startswith("Diabetes diagnosed")
    ]
    if len(diagnosis_columns) != 1:
        raise ValueError("Rich 数据的糖尿病诊断列不唯一")
    rename = {
        "id": "person_id",
        "Age (y)": "age",
        "Gender(1, male; 2, female)": "gender",
        "site": "site",
        "height(cm)": "height",
        "weight(kg)": "weight",
        "BMI(kg/m2)": "bmi",
        "SBP(mmHg)": "sbp",
        "DBP(mmHg)": "dbp",
        "FPG (mmol/L)": "glucose",
        "Cholesterol(mmol/L)": "total_cholesterol",
        "Triglyceride(mmol/L)": "triglycerides",
        "HDL-c(mmol/L)": "hdl",
        "LDL(mmol/L)": "ldl",
        "BUN(mmol/L)": "bun",
        "CCR(umol/L)": "creatinine",
        "censor of diabetes at followup(1, Yes; 0, No)": "label",
        "year of followup": "followup_years",
        "smoking status(1,current smoker;2, ever smoker;3,never smoker)": "smoking_code",
    }
    required = set(rename) | set(diagnosis_columns)
    missing = sorted(required - set(raw.columns))
    if missing:
        raise ValueError(f"Rich 数据缺少字段: {missing}")
    frame = raw.rename(columns=rename).copy()
    frame["smoking_current"] = frame["smoking_code"].eq(1).where(
        frame["smoking_code"].notna()
    )
    numeric = ["person_id", "site", "label", "followup_years", *RICH_FEATURES]
    frame[numeric] = frame[numeric].apply(pd.to_numeric, errors="coerce")
    frame = convert_source_units(frame, RICH_SOURCE_TO_INPUT_FACTORS)
    frame["label"] = frame["label"].astype(int)
    if len(frame) != 211_833 or frame["person_id"].nunique() != len(frame):
        raise ValueError("Rich 数据行数或 person_id 唯一性不符合官方数据")
    if set(frame["label"].unique()) != {0, 1}:
        raise ValueError("Rich 糖尿病结局不是二分类")
    if (frame["glucose"] >= 7.0 * RICH_SOURCE_TO_INPUT_FACTORS["glucose"]).any():
        raise ValueError("Rich 基线包含 FPG>=7.0，可能违反无糖尿病基线定义")
    return frame[["person_id", "site", "followup_years", "label", *RICH_FEATURES]]


def load_hangzhou_incident_ht(path: Path) -> pd.DataFrame:
    verify_raw_file(path, HANGZHOU_EXPECTED)
    raw = pd.read_csv(path)
    required = {
        "ID",
        "sex",
        "Age",
        "BMI",
        "SBP",
        "DBP",
        "FBG",
        "TC",
        "Cr",
        "UA",
        "Times",
        "hypertension",
    }
    missing = sorted(required - set(raw.columns))
    if missing:
        raise ValueError(f"杭州数据缺少字段: {missing}")
    frame = raw.rename(
        columns={
            "ID": "person_id",
            "sex": "gender",
            "Age": "age",
            "BMI": "bmi",
            "SBP": "sbp",
            "DBP": "dbp",
            "FBG": "glucose",
            "TC": "total_cholesterol",
            "Cr": "creatinine",
            "UA": "uric_acid",
            "Times": "visit_number",
        }
    ).sort_values(["person_id", "visit_number"])
    if frame.isna().any().any():
        raise ValueError("杭州官方说明为无缺失，但读取后检测到缺失")
    frame["next_hypertension"] = frame.groupby("person_id")["hypertension"].shift(-1)
    eligible = frame.loc[
        frame["hypertension"].eq(1) & frame["next_hypertension"].notna()
    ].copy()
    eligible = eligible.drop_duplicates("person_id", keep="first")
    eligible["label"] = eligible["next_hypertension"].eq(2).astype(int)
    eligible = convert_source_units(eligible, HANGZHOU_SOURCE_TO_INPUT_FACTORS)
    if len(eligible) != 6_111 or int(eligible["label"].sum()) != 1_163:
        raise ValueError("杭州首个无高血压随访转移计数与预期不符")
    return eligible[
        ["person_id", "visit_number", "label", *HANGZHOU_HT_FEATURES]
    ].reset_index(drop=True)


def _development_split(
    frame: pd.DataFrame, seed: int
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    train, temporary = train_test_split(
        frame,
        test_size=0.30,
        random_state=seed,
        stratify=frame["label"],
    )
    validation, test = train_test_split(
        temporary,
        test_size=0.50,
        random_state=seed,
        stratify=temporary["label"],
    )
    return train.copy(), validation.copy(), test.copy()


def build_task_data(
    rich_path: Path, hangzhou_path: Path, seed: int = 42, rich_external_site: int = 5
) -> dict[str, TaskData]:
    rich = load_rich_diabetes(rich_path)
    rich_external = rich.loc[rich["site"].eq(rich_external_site)].copy()
    rich_development = rich.loc[~rich["site"].eq(rich_external_site)].copy()
    if rich_external["label"].nunique() != 2:
        raise ValueError("Rich 地域外部测试站点缺少正类或负类")
    dm_train, dm_validation, dm_test = _development_split(rich_development, seed)

    hangzhou = load_hangzhou_incident_ht(hangzhou_path)
    ht_train, ht_validation, ht_test = _development_split(hangzhou, seed)
    return {
        "dm": TaskData(
            task="dm",
            outcome="随访2.0至7.6年内观察到的新发糖尿病",
            features=RICH_FEATURES,
            train=dm_train,
            validation=dm_validation,
            test=dm_test,
            external=rich_external,
            external_name=f"site_{rich_external_site}_geographic_holdout",
        ),
        "ht": TaskData(
            task="ht",
            outcome="约两年后下一次随访新发高血压",
            features=HANGZHOU_HT_FEATURES,
            train=ht_train,
            validation=ht_validation,
            test=ht_test,
        ),
    }


def split_fingerprint(frame: pd.DataFrame) -> str:
    ids = frame["person_id"].astype(str).sort_values().str.cat(sep="\n")
    return hashlib.sha256(ids.encode("utf-8")).hexdigest()


def assert_no_person_overlap(task_data: TaskData) -> None:
    splits = {
        "train": set(task_data.train["person_id"]),
        "validation": set(task_data.validation["person_id"]),
        "test": set(task_data.test["person_id"]),
    }
    if task_data.external is not None:
        splits["external"] = set(task_data.external["person_id"])
    names = list(splits)
    for left_index, left_name in enumerate(names):
        for right_name in names[left_index + 1 :]:
            if splits[left_name] & splits[right_name]:
                raise ValueError(f"{task_data.task}: {left_name}/{right_name} 人员泄漏")


def _candidate_estimators(seed: int, positive_weight: float) -> dict[str, Pipeline]:
    return {
        "logistic_regression": Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median", add_indicator=True)),
                ("scaler", StandardScaler()),
                (
                    "model",
                    LogisticRegression(
                        max_iter=2000,
                        class_weight="balanced",
                        random_state=seed,
                    ),
                ),
            ]
        ),
        "xgboost": Pipeline(
            [
                # MissingIndicator embedded in SimpleImputer is not preserved correctly by
                # the XGBoost ONNX converter. Keep the public engineering model's external
                # input contract equal to the declared clinical feature list.
                ("imputer", SimpleImputer(strategy="median", add_indicator=False)),
                (
                    "model",
                    XGBClassifier(
                        n_estimators=350,
                        max_depth=3,
                        learning_rate=0.05,
                        min_child_weight=10,
                        subsample=0.8,
                        colsample_bytree=0.8,
                        scale_pos_weight=positive_weight,
                        eval_metric="logloss",
                        tree_method="hist",
                        n_jobs=4,
                        random_state=seed,
                    ),
                ),
            ]
        ),
    }


def _evaluate_bundle(bundle: ModelBundle, frame: pd.DataFrame, bootstrap: int) -> dict:
    y = frame["label"].to_numpy(dtype=int)
    probability = bundle.predict_proba(frame)
    return {
        "metrics": binary_metrics(y, probability, bundle.threshold),
        f"bootstrap_95ci_{bootstrap}": bootstrap_intervals(
            y,
            probability,
            bundle.threshold,
            repetitions=bootstrap,
        ),
        "subgroups": subgroup_metrics(
            frame[bundle.features], y, probability, bundle.threshold
        ),
    }


def train_task(
    task_data: TaskData,
    output_dir: Path,
    version: str,
    seed: int = 42,
    bootstrap: int = 1000,
) -> dict:
    assert_no_person_overlap(task_data)
    output_dir.mkdir(parents=True, exist_ok=True)
    train_y = task_data.train["label"].to_numpy(dtype=int)
    positive = int(train_y.sum())
    negative = len(train_y) - positive
    candidates = _candidate_estimators(seed, negative / positive)
    validation_y = task_data.validation["label"].to_numpy(dtype=int)
    candidate_reports = {}
    bundles = {}
    for name, estimator in candidates.items():
        estimator.fit(task_data.train[task_data.features], train_y)
        raw = estimator.predict_proba(task_data.validation[task_data.features])[:, 1]
        calibrator = fit_platt(raw, validation_y)
        calibrated = apply_platt(calibrator, raw)
        threshold = select_threshold(validation_y, calibrated)
        bundle = ModelBundle(
            task=task_data.task,
            features=task_data.features,
            estimator=estimator,
            calibrator=calibrator,
            threshold=threshold,
            version=version,
        )
        bundles[name] = bundle
        candidate_reports[name] = {
            "validation": binary_metrics(validation_y, calibrated, threshold),
            "checkpoint": f"{task_data.task}_{name}.joblib",
        }
        joblib.dump(bundle, output_dir / f"{task_data.task}_{name}.joblib")

    selected = max(
        candidate_reports,
        key=lambda name: (
            candidate_reports[name]["validation"]["pr_auc"],
            candidate_reports[name]["validation"]["roc_auc"],
            -candidate_reports[name]["validation"]["brier"],
        ),
    )
    selected_bundle = bundles[selected]
    joblib.dump(selected_bundle, output_dir / f"{task_data.task}.joblib")
    split_reports = {
        name: {
            "n": len(frame),
            "positive": int(frame["label"].sum()),
            "person_id_sha256": split_fingerprint(frame),
        }
        for name, frame in {
            "train": task_data.train,
            "validation": task_data.validation,
            "test": task_data.test,
        }.items()
    }
    result = {
        "task": task_data.task,
        "outcome": task_data.outcome,
        "features": task_data.features,
        "input_units": {feature: INPUT_UNITS[feature] for feature in task_data.features},
        "selected_candidate": selected,
        "selection_rule": "validation_pr_auc_then_roc_auc_then_brier",
        "candidates": candidate_reports,
        "splits": split_reports,
        "development_test": _evaluate_bundle(selected_bundle, task_data.test, bootstrap),
        "checkpoint": f"{task_data.task}.joblib",
    }
    if task_data.external is not None and task_data.external_name is not None:
        result["external_validation"] = {
            "name": task_data.external_name,
            "n": len(task_data.external),
            "positive": int(task_data.external["label"].sum()),
            "person_id_sha256": split_fingerprint(task_data.external),
            **_evaluate_bundle(selected_bundle, task_data.external, bootstrap),
        }
    else:
        result["external_validation"] = {
            "status": "NOT_AVAILABLE",
            "reason": "该公开杭州单地区数据没有独立地区或独立机构验证集",
        }
    return result
