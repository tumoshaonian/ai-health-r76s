from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import numpy as np

from health_model.nhanes import LABELS
from health_model.product_data import validate_registered_product_data
from health_model.product_onnx import verify_product_onnx_candidate
from health_model.product_training import (
    _load_registered_frames,
    _normalize_model_features,
    registered_input_snapshot,
)

PRODUCT_RKNN_CALIBRATION_SCOPE = "商业授权中国目标人群正式数据 / RKNN量化校准候选 / 非最终产品模型"
MIN_CALIBRATION_SAMPLES = 256
MIN_DEVICE_TEST_SAMPLES = 1000


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _composite(paths: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in paths:
        digest.update(_sha256(path).encode())
        digest.update(b"\n")
    return digest.hexdigest()


def _blocked(reason: str, errors: list[str] | None = None) -> dict[str, Any]:
    return {
        "status": "BLOCKED",
        "product_rknn_calibration_complete": False,
        "product_model_complete": False,
        "reason": reason,
        "errors": errors or [reason],
    }


def _load_array(path: Path, columns: int) -> np.ndarray:
    array = np.load(path, allow_pickle=False)
    if array.dtype != np.float32 or array.ndim != 2 or array.shape[1] != columns:
        raise ValueError(f"张量 dtype/维度错误: {path}")
    if np.isinf(array).any():
        raise ValueError(f"张量包含 Inf: {path}")
    return array


def verify_product_rknn_calibration(
    root: Path,
    manifest_path: Path,
    product_onnx_validation: dict[str, Any],
    input_snapshot: dict[str, Any],
) -> dict[str, Any]:
    root = root.resolve()
    manifest_path = manifest_path.resolve()
    allowed = (root / "artifacts" / "rknn_calibration" / "product").resolve()
    if manifest_path.name != "calibration_manifest.json" or allowed not in manifest_path.parents:
        return _blocked("正式 RKNN 校准 manifest 路径越界")
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return _blocked(f"正式 RKNN 校准 manifest 无法读取: {exc}")

    expected = {
        "status": "PASS",
        "scope": PRODUCT_RKNN_CALIBRATION_SCOPE,
        "candidate_only": True,
        "synthetic": False,
        "commercial_rights_gate_passed": True,
        "contains_person_id": False,
        "product_rknn_calibration_complete": True,
        "product_model_complete": False,
        "input_snapshot": input_snapshot,
        "product_onnx_manifest": product_onnx_validation.get("manifest"),
        "product_onnx_manifest_sha256": product_onnx_validation.get("manifest_sha256"),
        "selected_models": product_onnx_validation.get("selected_models"),
    }
    errors = [
        f"正式 RKNN 校准 {field} 绑定错误"
        for field, value in expected.items()
        if payload.get(field) != value
    ]
    tasks = payload.get("tasks")
    if not isinstance(tasks, dict) or set(tasks) != set(LABELS):
        errors.append("正式 RKNN 校准四任务不完整")
        tasks = {}
    run_root = manifest_path.parent.resolve()
    onnx_models = product_onnx_validation.get("models", {})
    for task in LABELS:
        item = tasks.get(task)
        source = onnx_models.get(task)
        if not isinstance(item, dict) or not isinstance(source, dict):
            continue
        features = item.get("features")
        if features != source.get("features") or not isinstance(features, list) or not features:
            errors.append(f"{task}: 正式 RKNN 校准特征顺序与产品 ONNX 不一致")
            continue
        task_root = run_root / task
        dataset = (root / str(item.get("dataset_file", ""))).resolve()
        if (
            dataset.parent != task_root
            or not dataset.is_file()
            or _sha256(dataset) != item.get("dataset_file_sha256")
        ):
            errors.append(f"{task}: 正式 RKNN dataset 列表缺失、越界或 hash 错误")
            continue
        lines = [
            line.strip()
            for line in dataset.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        sample_paths = [(root / line).resolve() for line in lines]
        if (
            len(sample_paths) < MIN_CALIBRATION_SAMPLES
            or len(sample_paths) != len(set(sample_paths))
            or item.get("calibration_samples") != len(sample_paths)
        ):
            errors.append(f"{task}: 正式 RKNN 校准样本数不足或路径重复")
            continue
        valid_samples = True
        for sample in sample_paths:
            if sample.parent != task_root / "samples" or not sample.is_file():
                valid_samples = False
                break
            try:
                array = _load_array(sample, len(features))
            except (OSError, ValueError):
                valid_samples = False
                break
            if array.shape[0] != 1:
                valid_samples = False
                break
        if not valid_samples or _composite(sample_paths) != item.get("calibration_content_sha256"):
            errors.append(f"{task}: 正式 RKNN 校准张量内容或复合 hash 错误")

        for path_field, hash_field, minimum, require_missing in [
            ("device_test_file", "device_test_sha256", MIN_DEVICE_TEST_SAMPLES, False),
            ("missingness_test_file", "missingness_test_sha256", 1, True),
        ]:
            path = (root / str(item.get(path_field, ""))).resolve()
            if (
                path.parent != task_root
                or not path.is_file()
                or _sha256(path) != item.get(hash_field)
            ):
                errors.append(f"{task}: {path_field} 缺失、越界或 hash 错误")
                continue
            try:
                array = _load_array(path, len(features))
            except (OSError, ValueError) as exc:
                errors.append(f"{task}: {path_field} 非法: {exc}")
                continue
            if len(array) < minimum or (require_missing and not np.isnan(array).any()):
                errors.append(f"{task}: {path_field} 样本或缺失场景不足")
            count_field = (
                "device_test_samples"
                if path_field == "device_test_file"
                else "missingness_test_samples"
            )
            if item.get(count_field) != len(array):
                errors.append(f"{task}: {count_field} 与张量不一致")
            if require_missing and item.get("missingness_scenarios") != int(
                np.isnan(array).any(axis=0).sum()
            ):
                errors.append(f"{task}: missingness_scenarios 与张量不一致")
        if (
            item.get("source_calibration_split") != "train"
            or item.get("source_device_test_split") != "test"
            or item.get("contains_person_id") is not False
            or item.get("synthetic") is not False
        ):
            errors.append(f"{task}: 正式 RKNN 校准来源或隐私边界错误")

    return {
        "status": "PASS" if not errors else "BLOCKED",
        "product_rknn_calibration_complete": not errors,
        "product_model_complete": False,
        "manifest": manifest_path.relative_to(root).as_posix(),
        "manifest_sha256": _sha256(manifest_path),
        "tasks": tasks,
        "errors": errors,
    }


def prepare_product_rknn_calibration(
    root: Path,
    product_data_manifest_path: Path,
    gate: dict[str, Any],
    selection_validation: dict[str, Any],
    product_onnx_validation: dict[str, Any],
) -> dict[str, Any]:
    if gate.get("status") != "PASS" or gate.get("product_training_allowed") is not True:
        return _blocked("产品数据权利和质量门禁未通过")
    if selection_validation.get("status") != "PASS":
        return _blocked("正式选模尚未通过")
    manifest_relative = product_onnx_validation.get("manifest")
    if not isinstance(manifest_relative, str):
        return _blocked("正式产品 ONNX 尚未通过")
    onnx_live = verify_product_onnx_candidate(
        root,
        root / manifest_relative,
        selection_validation,
    )
    if onnx_live.get("status") != "PASS" or onnx_live.get(
        "manifest_sha256"
    ) != product_onnx_validation.get("manifest_sha256"):
        return _blocked("正式产品 ONNX 实时复验失败", onnx_live.get("errors", []))
    machine = validate_registered_product_data(root, product_data_manifest_path)
    if machine.get("status") != "PASS":
        return _blocked("正式产品数据机器复验失败", machine.get("errors", []))

    input_snapshot = registered_input_snapshot(root, product_data_manifest_path)
    try:
        development_raw, _ = _load_registered_frames(root, product_data_manifest_path)
        development = _normalize_model_features(development_raw)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        return _blocked(f"正式产品校准数据无法读取: {exc}")
    if registered_input_snapshot(root, product_data_manifest_path) != input_snapshot:
        return _blocked("正式数据在校准准备期间发生变化")

    run_id = str(product_onnx_validation["manifest_sha256"])[:16]
    final_root = root / "artifacts" / "rknn_calibration" / "product" / run_id
    manifest_path = final_root / "calibration_manifest.json"
    if manifest_path.is_file():
        return verify_product_rknn_calibration(
            root, manifest_path, product_onnx_validation, input_snapshot
        )
    staging = root / "artifacts" / "product_rknn_calibration_staging" / (f"{run_id}-{os.getpid()}")
    staging.mkdir(parents=True, exist_ok=False)
    final_tasks: dict[str, Any] = {}
    try:
        for task_index, task in enumerate(LABELS):
            source = onnx_live["models"][task]
            features = source["features"]
            label = f"label_{task}"
            train = development.loc[
                development["split"].eq("train") & development[label].notna(), features
            ]
            test = development.loc[
                development["split"].eq("test") & development[label].notna(), features
            ]
            if len(train) < MIN_CALIBRATION_SAMPLES or len(test) < MIN_DEVICE_TEST_SAMPLES:
                return _blocked(f"{task}: 正式 Train/Test 样本不足 RKNN 准备门槛")
            rng = np.random.default_rng(42 + task_index)
            calibration_indices = np.sort(
                rng.choice(len(train), size=MIN_CALIBRATION_SAMPLES, replace=False)
            )
            test_missing = np.flatnonzero(test.isna().any(axis=1).to_numpy())
            if len(test_missing) == 0:
                return _blocked(f"{task}: 正式 Test 没有可实测的真实缺失场景")
            chosen_missing = rng.choice(
                test_missing, size=min(len(test_missing), 256), replace=False
            )
            remaining = np.setdiff1d(np.arange(len(test)), chosen_missing)
            chosen_remaining = rng.choice(
                remaining,
                size=MIN_DEVICE_TEST_SAMPLES - len(chosen_missing),
                replace=False,
            )
            device_indices = np.sort(np.concatenate([chosen_missing, chosen_remaining]))

            task_staging = staging / task
            samples_staging = task_staging / "samples"
            samples_staging.mkdir(parents=True)
            final_task_root = final_root / task
            sample_paths = []
            for number, index in enumerate(calibration_indices):
                staged = samples_staging / f"sample_{number:04d}.npy"
                np.save(staged, train.iloc[[int(index)]].to_numpy(dtype=np.float32))
                sample_paths.append(staged)
            dataset = task_staging / "dataset.txt"
            final_sample_paths = [final_task_root / "samples" / path.name for path in sample_paths]
            dataset.write_text(
                "\n".join(path.relative_to(root).as_posix() for path in final_sample_paths) + "\n",
                encoding="utf-8",
            )
            device_values = test.iloc[device_indices].to_numpy(dtype=np.float32)
            missing_values = device_values[np.isnan(device_values).any(axis=1)]
            device_file = task_staging / "device_test.npy"
            missing_file = task_staging / "missingness_test.npy"
            np.save(device_file, device_values)
            np.save(missing_file, missing_values)
            final_tasks[task] = {
                "task": task,
                "selected_model_id": onnx_live["selected_models"][task],
                "features": features,
                "source_calibration_split": "train",
                "source_device_test_split": "test",
                "calibration_samples": len(sample_paths),
                "dataset_file": (final_task_root / "dataset.txt").relative_to(root).as_posix(),
                "dataset_file_sha256": _sha256(dataset),
                "calibration_content_sha256": _composite(sample_paths),
                "device_test_file": (final_task_root / "device_test.npy")
                .relative_to(root)
                .as_posix(),
                "device_test_sha256": _sha256(device_file),
                "device_test_samples": len(device_values),
                "missingness_test_file": (final_task_root / "missingness_test.npy")
                .relative_to(root)
                .as_posix(),
                "missingness_test_sha256": _sha256(missing_file),
                "missingness_test_samples": len(missing_values),
                "missingness_scenarios": int(np.isnan(missing_values).any(axis=0).sum()),
                "contains_person_id": False,
                "synthetic": False,
            }
        payload = {
            "status": "PASS",
            "scope": PRODUCT_RKNN_CALIBRATION_SCOPE,
            "candidate_only": True,
            "synthetic": False,
            "commercial_rights_gate_passed": True,
            "contains_person_id": False,
            "product_rknn_calibration_complete": True,
            "product_model_complete": False,
            "input_snapshot": input_snapshot,
            "product_onnx_manifest": onnx_live["manifest"],
            "product_onnx_manifest_sha256": onnx_live["manifest_sha256"],
            "selected_models": onnx_live["selected_models"],
            "tasks": final_tasks,
        }
        (staging / "calibration_manifest.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        if registered_input_snapshot(root, product_data_manifest_path) != input_snapshot:
            return _blocked("正式数据在校准张量写入期间发生变化")
        final_root.parent.mkdir(parents=True, exist_ok=True)
        if final_root.exists():
            return _blocked("提交时发现既有正式 RKNN 校准目录，拒绝覆盖")
        staging.replace(final_root)
    finally:
        if staging.is_dir():
            for path in sorted(staging.rglob("*"), reverse=True):
                if path.is_file():
                    path.unlink()
                elif path.is_dir():
                    path.rmdir()
            staging.rmdir()
    return verify_product_rknn_calibration(
        root, manifest_path, product_onnx_validation, input_snapshot
    )
