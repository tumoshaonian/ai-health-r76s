from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import joblib
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from health_model.modeling import (
    TASK_FEATURES,
    ModelBundle,
    apply_platt,
    binary_metrics,
    bootstrap_intervals,
    fit_platt,
    select_threshold,
    subgroup_metrics,
)
from health_model.nhanes import LABELS
from health_model.product_data import validate_registered_product_data
from health_model.product_data_receipt import verify_product_data_receipt
from health_model.product_sample_size import verify_product_sample_size_gate

PRODUCT_CANDIDATE_SCOPE = "商业授权中国目标人群正式数据 / 简单基线候选 / 非最终产品模型"
INDEPENDENT_SPLITS = {"external_center", "temporal_holdout"}


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _blocked(
    reason: str,
    gate: dict,
    machine_validation: dict | None = None,
    training_started: bool = False,
) -> dict:
    result = {
        "status": "BLOCKED",
        "training_started": training_started,
        "product_model_complete": False,
        "reason": reason,
        "gate": gate,
    }
    if machine_validation is not None:
        result["machine_data_validation"] = machine_validation
    return result


def registered_input_snapshot(root: Path, manifest_path: Path) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    datasets = []
    for item in manifest["datasets"]:
        path = (root / item["path"]).resolve()
        datasets.append(
            {
                "path": item["path"],
                "role": item["role"],
                "bytes": path.stat().st_size,
                "sha256": file_sha256(path),
            }
        )
    return {
        "manifest_path": manifest_path.relative_to(root).as_posix(),
        "manifest_sha256": file_sha256(manifest_path),
        "datasets": datasets,
    }


def _load_registered_frames(
    root: Path,
    manifest_path: Path,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    by_role: dict[str, list[pd.DataFrame]] = {
        "development": [],
        "independent_validation": [],
    }
    allowed = (root / "data" / "external").resolve()
    for item in manifest["datasets"]:
        role = item["role"]
        path = (root / item["path"]).resolve()
        if allowed not in path.parents:
            raise ValueError(f"正式数据路径越界: {item['path']}")
        by_role[role].append(pd.read_csv(path))
    if not all(by_role.values()):
        raise ValueError("正式训练必须同时具备 development 与 independent_validation 数据")
    return (
        pd.concat(by_role["development"], ignore_index=True),
        pd.concat(by_role["independent_validation"], ignore_index=True),
    )


def _normalize_model_features(frame: pd.DataFrame) -> pd.DataFrame:
    result = frame.copy()
    if "gender" in result:
        gender = result["gender"].astype("string").str.casefold()
        result["gender"] = gender.map({"male": 1.0, "female": 2.0})
    if "smoking" in result and "smoking_current" not in result:
        result["smoking_current"] = result["smoking"]
    known_features = set().union(*TASK_FEATURES.values())
    for feature in known_features.intersection(result.columns):
        result[feature] = pd.to_numeric(result[feature], errors="coerce")
    return result


def _logistic_pipeline(seed: int) -> Pipeline:
    return Pipeline(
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
    )


def _split(frame: pd.DataFrame, name: str, label: str) -> pd.DataFrame:
    return frame.loc[frame["split"].eq(name) & frame[label].notna()].copy()


def _preflight_task_frames(
    development: pd.DataFrame,
    independent: pd.DataFrame,
) -> tuple[dict[str, dict[str, pd.DataFrame]], list[str]]:
    observed_independent = sorted(set(independent["split"].dropna()) & INDEPENDENT_SPLITS)
    if not observed_independent:
        raise ValueError("独立验证数据必须包含 external_center 或 temporal_holdout")
    task_frames = {}
    for task in LABELS:
        label = f"label_{task}"
        features = [feature for feature in TASK_FEATURES[task] if feature in development]
        if not {"age", "gender"}.issubset(features):
            raise ValueError(f"{task}: 正式简单基线至少需要 age 与 gender")
        frames = {
            "train": _split(development, "train", label),
            "validation": _split(development, "validation", label),
            "test": _split(development, "test", label),
        }
        frames.update({name: _split(independent, name, label) for name in observed_independent})
        for split_name, frame in frames.items():
            if frame[label].nunique() != 2:
                raise ValueError(f"{task}: {split_name} 缺少正类或负类")
        task_frames[task] = {"features": features, **frames}
    return task_frames, observed_independent


def train_product_simple_baseline(
    root: Path,
    manifest_path: Path,
    gate: dict,
    seed: int = 42,
) -> dict:
    if gate.get("status") != "PASS" or gate.get("product_training_allowed") is not True:
        return _blocked("产品数据权利和质量门禁未通过", gate)
    if gate.get("machine_data_validation", {}).get("status") != "PASS":
        return _blocked("门禁没有携带通过的机器数据校验结果", gate)
    receipt_gate = gate.get("receipt_gate", {})
    if receipt_gate.get("status") != "PASS":
        return _blocked("门禁没有携带通过的产品数据接收与权利证据链", gate)
    sample_size_gate = gate.get("sample_size_gate", {})
    if sample_size_gate.get("status") != "PASS":
        return _blocked("门禁没有携带通过的正式样本量与复杂度批准", gate)

    machine_validation = validate_registered_product_data(root, manifest_path)
    if machine_validation.get("status") != "PASS":
        return _blocked("训练前重新校验正式数据失败", gate, machine_validation)
    live_receipt_gate = verify_product_data_receipt(
        root,
        manifest_path,
        root / str(receipt_gate.get("evidence_registry", "")),
        root / str(receipt_gate.get("receipt", "")),
    )
    if live_receipt_gate.get("status") != "PASS":
        return _blocked("训练前重新校验产品数据接收与权利证据链失败", gate, machine_validation)
    live_sample_size_gate = verify_product_sample_size_gate(
        root,
        manifest_path,
        root / str(sample_size_gate.get("analysis_report", "")),
        root / str(sample_size_gate.get("approval", "")),
    )
    if live_sample_size_gate.get("status") != "PASS":
        return _blocked(
            "训练前重新校验正式样本量与复杂度批准失败",
            gate,
            machine_validation,
        )

    input_snapshot = registered_input_snapshot(root, manifest_path)
    development_raw, independent_raw = _load_registered_frames(root, manifest_path)
    if registered_input_snapshot(root, manifest_path) != input_snapshot:
        return _blocked("正式数据在读取期间发生变化，拒绝训练", gate, machine_validation)

    development = _normalize_model_features(development_raw)
    independent = _normalize_model_features(independent_raw)
    task_frames, independent_splits = _preflight_task_frames(development, independent)

    run_id = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y%m%dT%H%M%S%f%z")
    version = f"product-simple-baseline-candidate-{run_id}"
    final_root = root / "checkpoints" / "product_candidates" / "simple_baseline" / run_id
    staging_root = root / "artifacts" / "product_training_staging" / run_id
    staging_root.mkdir(parents=True, exist_ok=False)

    tasks = {}
    for task in LABELS:
        label = f"label_{task}"
        frames = task_frames[task]
        features = frames["features"]
        train = frames["train"]
        validation = frames["validation"]
        test = frames["test"]

        estimator = _logistic_pipeline(seed)
        estimator.fit(train[features], train[label].astype(int))
        validation_raw = estimator.predict_proba(validation[features])[:, 1]
        calibrator = fit_platt(
            validation_raw,
            validation[label].astype(int).to_numpy(),
        )
        validation_probability = apply_platt(calibrator, validation_raw)
        threshold = select_threshold(
            validation[label].astype(int).to_numpy(),
            validation_probability,
        )
        bundle = ModelBundle(
            task=task,
            features=features,
            estimator=estimator,
            calibrator=calibrator,
            threshold=threshold,
            version=version,
        )
        staged_checkpoint = staging_root / f"{task}.joblib"
        joblib.dump(bundle, staged_checkpoint)

        test_y = test[label].astype(int).to_numpy()
        test_probability = bundle.predict_proba(test)
        independent_results = {}
        for split_name in independent_splits:
            holdout = frames[split_name]
            holdout_y = holdout[label].astype(int).to_numpy()
            holdout_probability = bundle.predict_proba(holdout)
            independent_results[split_name] = {
                "metrics": binary_metrics(
                    holdout_y,
                    holdout_probability,
                    threshold,
                ),
                "bootstrap_95ci_1000": bootstrap_intervals(
                    holdout_y,
                    holdout_probability,
                    threshold,
                ),
            }
        tasks[task] = {
            "features": features,
            "excluded_label_defining_features": sorted(
                {"sbp", "dbp", "glucose", "hba1c"} - set(features)
            ),
            "train_n": len(train),
            "validation_n": len(validation),
            "development_test": {
                "metrics": binary_metrics(test_y, test_probability, threshold),
                "bootstrap_95ci_1000": bootstrap_intervals(
                    test_y,
                    test_probability,
                    threshold,
                ),
                "subgroups": subgroup_metrics(
                    test[features],
                    test_y,
                    test_probability,
                    threshold,
                ),
            },
            "independent_validation": independent_results,
            "checkpoint": (final_root / f"{task}.joblib").relative_to(root).as_posix(),
            "checkpoint_sha256": file_sha256(staged_checkpoint),
        }

    if registered_input_snapshot(root, manifest_path) != input_snapshot:
        return _blocked(
            "正式数据在训练期间发生变化，暂存结果不提交",
            gate,
            machine_validation,
            training_started=True,
        )

    run_manifest = {
        "status": "SIMPLE_BASELINE_CANDIDATE_COMPLETE",
        "scope": PRODUCT_CANDIDATE_SCOPE,
        "candidate_only": True,
        "product_model_complete": False,
        "formal_model_selection_complete": False,
        "version": version,
        "candidate_manifest": (final_root / "run_manifest.json").relative_to(root).as_posix(),
        "input_snapshot": input_snapshot,
        "gate_status": gate["status"],
        "independent_validation_splits": independent_splits,
        "tasks": tasks,
    }
    (staging_root / "run_manifest.json").write_text(
        json.dumps(run_manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    final_root.parent.mkdir(parents=True, exist_ok=True)
    staging_root.replace(final_root)
    return run_manifest
