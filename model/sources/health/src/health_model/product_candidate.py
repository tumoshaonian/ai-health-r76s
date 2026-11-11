"""Fail-closed verification for formal-data simple-baseline candidates.

Passing this verifier proves artifact integrity and evaluation-structure
completeness only. It never promotes a candidate to a final product model.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

import joblib

from health_model.modeling import ModelBundle
from health_model.nhanes import LABELS
from health_model.product_data import validate_registered_product_data
from health_model.product_training import PRODUCT_CANDIDATE_SCOPE

ALLOWED_INDEPENDENT_SPLITS = {"external_center", "temporal_holdout"}
REQUIRED_METRICS = {
    "roc_auc",
    "pr_auc",
    "f1",
    "balanced_accuracy",
    "sensitivity",
    "specificity",
    "brier",
    "ece",
    "threshold",
    "n",
    "positive",
}
REQUIRED_INTERVALS = {
    "roc_auc",
    "pr_auc",
    "f1",
    "balanced_accuracy",
    "brier",
    "ece",
}


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _inside(path: Path, parent: Path) -> bool:
    return path == parent or parent in path.parents


def _validate_metrics(payload: Any, location: str, errors: list[str]) -> None:
    if not isinstance(payload, dict):
        errors.append(f"{location}: metrics 缺失或类型错误")
        return
    missing = sorted(REQUIRED_METRICS - set(payload))
    if missing:
        errors.append(f"{location}: metrics 缺少字段 {missing}")
    for key in REQUIRED_METRICS.intersection(payload):
        value = payload[key]
        if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            errors.append(f"{location}: metrics.{key} 不是有限数值")
    n = payload.get("n")
    positive = payload.get("positive")
    if isinstance(n, (int, float)) and n <= 0:
        errors.append(f"{location}: metrics.n 必须大于 0")
    if isinstance(n, (int, float)) and isinstance(positive, (int, float)) and not 0 < positive < n:
        errors.append(f"{location}: 验证集必须同时包含正类和负类")


def _validate_intervals(payload: Any, location: str, errors: list[str]) -> None:
    if not isinstance(payload, dict):
        errors.append(f"{location}: bootstrap_95ci_1000 缺失或类型错误")
        return
    missing = sorted(REQUIRED_INTERVALS - set(payload))
    if missing:
        errors.append(f"{location}: bootstrap 区间缺少字段 {missing}")
    for key in REQUIRED_INTERVALS.intersection(payload):
        interval = payload[key]
        if (
            not isinstance(interval, list)
            or len(interval) != 2
            or not all(isinstance(value, (int, float)) for value in interval)
            or not all(math.isfinite(float(value)) for value in interval)
            or float(interval[0]) > float(interval[1])
        ):
            errors.append(f"{location}: {key} 的 95% CI 非法")


def _verify_input_snapshot(root: Path, snapshot: Any, errors: list[str]) -> None:
    if not isinstance(snapshot, dict):
        errors.append("input_snapshot 缺失或类型错误")
        return
    external_root = (root / "data" / "external").resolve()
    manifest_relative = snapshot.get("manifest_path")
    if not isinstance(manifest_relative, str):
        errors.append("input_snapshot.manifest_path 缺失")
    else:
        manifest_path = (root / manifest_relative).resolve()
        if not _inside(manifest_path, root.resolve()) or not manifest_path.is_file():
            errors.append("训练输入 manifest 不存在或路径越界")
        elif file_sha256(manifest_path) != snapshot.get("manifest_sha256"):
            errors.append("训练输入 manifest SHA256 不匹配")

    datasets = snapshot.get("datasets")
    if not isinstance(datasets, list) or not datasets:
        errors.append("input_snapshot.datasets 缺失")
        return
    observed_roles = set()
    for index, item in enumerate(datasets):
        location = f"input_snapshot.datasets[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{location}: 类型错误")
            continue
        relative = item.get("path")
        role = item.get("role")
        observed_roles.add(role)
        if not isinstance(relative, str):
            errors.append(f"{location}: path 缺失")
            continue
        path = (root / relative).resolve()
        if not _inside(path, external_root) or not path.is_file():
            errors.append(f"{location}: 数据文件不存在或不在 data/external")
            continue
        if path.stat().st_size != item.get("bytes"):
            errors.append(f"{location}: 文件字节数已变化")
        if file_sha256(path) != item.get("sha256"):
            errors.append(f"{location}: 文件 SHA256 已变化")
    if observed_roles != {"development", "independent_validation"}:
        errors.append("input_snapshot 必须同时包含 development 与 independent_validation")


def verify_product_candidate_run(root: Path, manifest_path: Path) -> dict[str, Any]:
    """Verify one candidate run without asserting product readiness."""

    errors: list[str] = []
    try:
        root = root.resolve()
        manifest_path = manifest_path.resolve()
        candidate_root = (root / "checkpoints" / "product_candidates" / "simple_baseline").resolve()
        if not _inside(manifest_path, candidate_root) or manifest_path.name != "run_manifest.json":
            errors.append("候选 manifest 路径必须位于 simple_baseline 运行目录")
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {
            "status": "BLOCKED",
            "candidate_verified": False,
            "candidate_only": True,
            "product_model_complete": False,
            "errors": [f"候选 manifest 无法读取: {exc}"],
        }

    expected_fields = {
        "status": "SIMPLE_BASELINE_CANDIDATE_COMPLETE",
        "scope": PRODUCT_CANDIDATE_SCOPE,
        "candidate_only": True,
        "product_model_complete": False,
        "formal_model_selection_complete": False,
        "gate_status": "PASS",
    }
    for key, expected in expected_fields.items():
        if payload.get(key) != expected:
            errors.append(f"候选 manifest {key} 必须为 {expected!r}")

    version = payload.get("version")
    if not isinstance(version, str) or not version.startswith("product-simple-baseline-candidate-"):
        errors.append("候选 version 非法")

    independent_splits = payload.get("independent_validation_splits")
    if (
        not isinstance(independent_splits, list)
        or not independent_splits
        or not set(independent_splits).issubset(ALLOWED_INDEPENDENT_SPLITS)
        or len(independent_splits) != len(set(independent_splits))
    ):
        errors.append("独立验证 split 必须包含 external_center 或 temporal_holdout")

    expected_manifest = (
        manifest_path.relative_to(root).as_posix() if _inside(manifest_path, root) else None
    )
    if payload.get("candidate_manifest") != expected_manifest:
        errors.append("候选 manifest 自声明路径与实际路径不一致")

    _verify_input_snapshot(root, payload.get("input_snapshot"), errors)

    tasks = payload.get("tasks")
    if not isinstance(tasks, dict) or set(tasks) != set(LABELS):
        errors.append("候选四任务集合必须严格等于 ht/dm/heart/stroke")
        tasks = tasks if isinstance(tasks, dict) else {}

    run_root = manifest_path.parent
    for task in LABELS:
        item = tasks.get(task)
        if not isinstance(item, dict):
            continue
        features = item.get("features")
        if (
            not isinstance(features, list)
            or not features
            or not {"age", "gender"}.issubset(features)
        ):
            errors.append(f"{task}: features 缺失，且必须至少包含 age/gender")

        relative = item.get("checkpoint")
        if not isinstance(relative, str):
            errors.append(f"{task}: checkpoint 路径缺失")
        else:
            checkpoint = (root / relative).resolve()
            if checkpoint.parent != run_root or checkpoint.suffix.casefold() != ".joblib":
                errors.append(f"{task}: checkpoint 路径越界或后缀错误")
            elif not checkpoint.is_file():
                errors.append(f"{task}: checkpoint 不存在")
            else:
                if file_sha256(checkpoint) != item.get("checkpoint_sha256"):
                    errors.append(f"{task}: checkpoint SHA256 不匹配")
                try:
                    bundle = joblib.load(checkpoint)
                except Exception as exc:  # noqa: BLE001 - untrusted candidate artifact
                    errors.append(f"{task}: checkpoint 无法加载: {exc}")
                else:
                    if not isinstance(bundle, ModelBundle):
                        errors.append(f"{task}: checkpoint 不是 ModelBundle")
                    elif (
                        bundle.task != task
                        or bundle.version != version
                        or bundle.features != features
                    ):
                        errors.append(f"{task}: checkpoint 元数据与 manifest 不一致")
                    else:
                        threshold = bundle.threshold
                        if (
                            not isinstance(threshold, (int, float))
                            or not math.isfinite(float(threshold))
                            or not 0.0 < float(threshold) < 1.0
                        ):
                            errors.append(f"{task}: checkpoint threshold 非法")
                        if not hasattr(bundle.estimator, "predict_proba") or not hasattr(
                            bundle.calibrator, "predict_proba"
                        ):
                            errors.append(f"{task}: checkpoint 估计器或校准器接口不完整")

        development_test = item.get("development_test")
        if not isinstance(development_test, dict):
            errors.append(f"{task}: development_test 缺失")
        else:
            _validate_metrics(development_test.get("metrics"), f"{task}.development_test", errors)
            _validate_intervals(
                development_test.get("bootstrap_95ci_1000"),
                f"{task}.development_test",
                errors,
            )

        independent = item.get("independent_validation")
        if not isinstance(independent, dict) or set(independent) != set(independent_splits or []):
            errors.append(f"{task}: 独立验证结果与声明的 split 不一致")
            continue
        for split_name, evaluation in independent.items():
            if not isinstance(evaluation, dict):
                errors.append(f"{task}.{split_name}: 独立验证结构错误")
                continue
            _validate_metrics(evaluation.get("metrics"), f"{task}.{split_name}", errors)
            _validate_intervals(
                evaluation.get("bootstrap_95ci_1000"),
                f"{task}.{split_name}",
                errors,
            )

    baseline_metrics = {}
    for task in LABELS:
        item = tasks.get(task)
        if not isinstance(item, dict):
            continue
        development = item.get("development_test")
        independent = item.get("independent_validation")
        if not isinstance(development, dict) or not isinstance(independent, dict):
            continue
        baseline_metrics[task] = {
            "development_test": development.get("metrics"),
            "independent_validation": {
                split_name: evaluation.get("metrics")
                for split_name, evaluation in independent.items()
                if isinstance(evaluation, dict)
            },
        }

    return {
        "status": "PASS" if not errors else "FAIL",
        "candidate_verified": not errors,
        "candidate_ready_for_formal_selection": False,
        "product_data_gate_rechecked": False,
        "candidate_only": True,
        "product_model_complete": False,
        "formal_model_selection_complete": False,
        "manifest": manifest_path.relative_to(root).as_posix()
        if _inside(manifest_path, root)
        else None,
        "manifest_sha256": file_sha256(manifest_path),
        "tasks": sorted(tasks),
        "baseline_metrics": baseline_metrics,
        "input_snapshot": payload.get("input_snapshot"),
        "independent_validation_splits": independent_splits
        if isinstance(independent_splits, list)
        else [],
        "errors": errors,
    }


def validate_product_candidate(
    root: Path,
    product_data_manifest_path: Path,
    candidate_manifest_path: Path | None,
    gate: dict[str, Any],
) -> dict[str, Any]:
    """Recheck the live product-data gate before allowing formal selection."""

    common = {
        "candidate_ready_for_formal_selection": False,
        "product_data_gate_rechecked": True,
        "candidate_only": True,
        "product_model_complete": False,
        "formal_model_selection_complete": False,
    }
    if gate.get("status") != "PASS" or gate.get("product_training_allowed") is not True:
        return {
            "status": "BLOCKED",
            **common,
            "reason": "产品数据权利和质量门禁未通过",
            "errors": list(gate.get("errors", ["正式产品数据门禁未通过"])),
        }
    if gate.get("machine_data_validation", {}).get("status") != "PASS":
        return {
            "status": "BLOCKED",
            **common,
            "reason": "门禁没有携带通过的机器数据校验结果",
            "errors": [],
        }

    machine_validation = validate_registered_product_data(root, product_data_manifest_path)
    if machine_validation.get("status") != "PASS":
        return {
            "status": "BLOCKED",
            **common,
            "reason": "候选复验前正式数据机器校验失败",
            "errors": list(machine_validation.get("errors", [])),
        }
    if candidate_manifest_path is None:
        return {
            "status": "BLOCKED",
            **common,
            "reason": "未指定正式候选 run_manifest.json",
            "errors": [],
        }

    verified = verify_product_candidate_run(root, candidate_manifest_path)
    if verified.get("status") != "PASS":
        return {
            **verified,
            **common,
            "status": "BLOCKED",
            "reason": "正式简单基线候选完整性复验失败",
        }
    return {
        **verified,
        "status": "PASS",
        "candidate_ready_for_formal_selection": True,
        "product_data_gate_rechecked": True,
        "candidate_only": True,
        "product_model_complete": False,
        "formal_model_selection_complete": False,
        "reason": "候选完整性通过；仅允许进入正式模型选择，不代表产品模型完成",
        "machine_data_validation": machine_validation,
    }
