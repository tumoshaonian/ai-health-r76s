"""Guarded ONNX export for formally selected product-model candidates."""

from __future__ import annotations

import hashlib
import json
import math
import os
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import joblib
import numpy as np
import onnx
import onnxruntime as ort
import pandas as pd
import torch
from google.protobuf.message import DecodeError
from skl2onnx import convert_sklearn
from skl2onnx.common.data_types import FloatTensorType

from health_model.formal_mlp import P2_MLP_SCOPE
from health_model.modeling import ModelBundle
from health_model.nhanes import LABELS
from health_model.product_data import validate_registered_product_data
from health_model.product_training import _load_registered_frames, _normalize_model_features
from health_model.torch_mlp import TabularRiskMLP

PRODUCT_ONNX_SCOPE = "商业授权中国目标人群正式选定模型 / ONNX部署候选 / 非最终产品模型"
MIN_ALIGNMENT_SAMPLES = 1000
MAX_ALIGNMENT_ERROR = 1e-5


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _blocked(reason: str, errors: list[str]) -> dict[str, Any]:
    return {
        "status": "BLOCKED",
        "product_onnx_candidate_complete": False,
        "product_model_complete": False,
        "reason": reason,
        "errors": errors,
    }


def _calibrate(raw: np.ndarray, coefficient: float, intercept: float) -> np.ndarray:
    clipped = np.clip(raw.astype(float), 1e-6, 1 - 1e-6)
    logits = np.log(clipped / (1 - clipped))
    return 1.0 / (1.0 + np.exp(-(coefficient * logits + intercept)))


def _find_probability(outputs: list[np.ndarray]) -> np.ndarray:
    for output in outputs:
        if isinstance(output, np.ndarray) and output.ndim == 2 and output.shape[1] == 2:
            return output[:, 1].astype(float)
    for output in outputs:
        if isinstance(output, np.ndarray) and output.ndim == 2 and output.shape[1] == 1:
            return output[:, 0].astype(float)
    for output in outputs:
        if isinstance(output, np.ndarray) and output.ndim == 1:
            return output.astype(float)
    raise RuntimeError("ONNX 输出中未找到概率向量")


def _metadata(
    *,
    task: str,
    model_id: str,
    features: list[str],
    coefficient: float,
    intercept: float,
    threshold: float,
    selection_validation: dict[str, Any],
) -> dict[str, str]:
    return {
        "scope": PRODUCT_ONNX_SCOPE,
        "candidate_only": "true",
        "product_model_complete": "false",
        "task": task,
        "selected_model_id": model_id,
        "features_json": json.dumps(features, ensure_ascii=False),
        "platt_coefficient": str(coefficient),
        "platt_intercept": str(intercept),
        "threshold": str(threshold),
        "selection_report_sha256": str(selection_validation["selection_report_sha256"]),
        "selection_approval_sha256": str(selection_validation["selection_approval_sha256"]),
        "candidate_manifest_sha256": str(selection_validation["candidate_manifest_sha256"]),
    }


def _add_metadata(model: onnx.ModelProto, metadata: dict[str, str]) -> None:
    del model.metadata_props[:]
    for key, value in metadata.items():
        prop = model.metadata_props.add()
        prop.key = key
        prop.value = value


def _load_p2(
    checkpoint: Path,
    task: str,
) -> tuple[TabularRiskMLP, list[str], float, float, float]:
    state = torch.load(checkpoint, map_location="cpu", weights_only=False)
    if (
        state.get("phase") != "P2"
        or state.get("scope") != P2_MLP_SCOPE
        or state.get("task") != task
        or state.get("candidate_only") is not True
        or state.get("product_model_complete") is not False
    ):
        raise ValueError(f"{task}: P2 checkpoint scope/任务/候选边界错误")
    model_state = state.get("model_state")
    features = state.get("features")
    config = state.get("config")
    if (
        not isinstance(model_state, dict)
        or not isinstance(features, list)
        or not isinstance(config, dict)
    ):
        raise TypeError(f"{task}: P2 checkpoint 结构不完整")
    hidden_sizes = tuple(int(value) for value in config.get("hidden_sizes", []))
    if len(hidden_sizes) != 2:
        raise ValueError(f"{task}: P2 hidden_sizes 非法")
    model = TabularRiskMLP(
        model_state["medians"].reshape(-1),
        model_state["means"].reshape(-1),
        model_state["scales"].reshape(-1),
        hidden_sizes,
    )
    model.load_state_dict(model_state)
    model.eval()
    coefficient = float(state["calibrator_coefficient"])
    intercept = float(state["calibrator_intercept"])
    threshold = float(state["threshold"])
    if not all(math.isfinite(value) for value in [coefficient, intercept, threshold]):
        raise ValueError(f"{task}: P2 校准参数或阈值不是有限数")
    return model, features, coefficient, intercept, threshold


def _export_p2(
    checkpoint: Path,
    destination: Path,
    task: str,
    model_id: str,
    test: pd.DataFrame,
    selection_validation: dict[str, Any],
) -> dict[str, Any]:
    model, features, coefficient, intercept, threshold = _load_p2(checkpoint, task)
    sample = torch.zeros((1, len(features)), dtype=torch.float32)
    torch.onnx.export(
        model,
        sample,
        destination,
        input_names=["features"],
        output_names=["raw_probability"],
        dynamic_axes={"features": {0: "batch"}, "raw_probability": {0: "batch"}},
        opset_version=18,
        dynamo=False,
    )
    onnx_model = onnx.load(destination)
    _add_metadata(
        onnx_model,
        _metadata(
            task=task,
            model_id=model_id,
            features=features,
            coefficient=coefficient,
            intercept=intercept,
            threshold=threshold,
            selection_validation=selection_validation,
        ),
    )
    onnx.checker.check_model(onnx_model)
    onnx.save(onnx_model, destination)
    test_x = test[features].to_numpy(dtype=np.float32)
    with torch.no_grad():
        source_raw = model(torch.from_numpy(test_x)).numpy().astype(float)
    return _alignment_record(
        destination,
        checkpoint,
        task,
        model_id,
        features,
        test_x,
        source_raw,
        coefficient,
        intercept,
        threshold,
    )


def _export_sklearn(
    checkpoint: Path,
    destination: Path,
    task: str,
    model_id: str,
    test: pd.DataFrame,
    selection_validation: dict[str, Any],
) -> dict[str, Any]:
    bundle = joblib.load(checkpoint)
    if not isinstance(bundle, ModelBundle) or bundle.task != task:
        raise ValueError(f"{task}: 简单基线 checkpoint 类型或任务错误")
    features = bundle.features
    coefficient = float(bundle.calibrator.coef_[0, 0])
    intercept = float(bundle.calibrator.intercept_[0])
    threshold = float(bundle.threshold)
    model = convert_sklearn(
        bundle.estimator,
        initial_types=[("features", FloatTensorType([None, len(features)]))],
        options={id(bundle.estimator.named_steps["model"]): {"zipmap": False}},
        target_opset=18,
    )
    _add_metadata(
        model,
        _metadata(
            task=task,
            model_id=model_id,
            features=features,
            coefficient=coefficient,
            intercept=intercept,
            threshold=threshold,
            selection_validation=selection_validation,
        ),
    )
    onnx.checker.check_model(model)
    onnx.save(model, destination)
    test_x = test[features].to_numpy(dtype=np.float32)
    source_raw = bundle.estimator.predict_proba(test[features])[:, 1].astype(float)
    return _alignment_record(
        destination,
        checkpoint,
        task,
        model_id,
        features,
        test_x,
        source_raw,
        coefficient,
        intercept,
        threshold,
    )


def _alignment_record(
    destination: Path,
    checkpoint: Path,
    task: str,
    model_id: str,
    features: list[str],
    test_x: np.ndarray,
    source_raw: np.ndarray,
    coefficient: float,
    intercept: float,
    threshold: float,
) -> dict[str, Any]:
    session = ort.InferenceSession(str(destination), providers=["CPUExecutionProvider"])
    outputs = session.run(None, {session.get_inputs()[0].name: test_x})
    onnx_raw = _find_probability(outputs)
    source_probability = _calibrate(source_raw, coefficient, intercept)
    onnx_probability = _calibrate(onnx_raw, coefficient, intercept)
    raw_error = float(np.max(np.abs(source_raw - onnx_raw)))
    calibrated_error = float(np.max(np.abs(source_probability - onnx_probability)))
    return {
        "task": task,
        "selected_model_id": model_id,
        "features": features,
        "checkpoint": checkpoint.as_posix(),
        "checkpoint_sha256": file_sha256(checkpoint),
        "onnx_file": destination.as_posix(),
        "onnx_sha256": file_sha256(destination),
        "checker": "PASS",
        "alignment_samples": len(test_x),
        "raw_max_abs_error": raw_error,
        "calibrated_max_abs_error": calibrated_error,
        "numeric_alignment": (
            "PASS" if max(raw_error, calibrated_error) <= MAX_ALIGNMENT_ERROR else "FAIL"
        ),
        "platt_coefficient": coefficient,
        "platt_intercept": intercept,
        "threshold": threshold,
    }


def export_selected_product_onnx(
    root: Path,
    product_data_manifest_path: Path,
    selection_validation: dict[str, Any],
) -> dict[str, Any]:
    """Export selected candidates only after all preflight checks pass."""

    if (
        selection_validation.get("status") != "PASS"
        or selection_validation.get("formal_model_selection_complete") is not True
        or selection_validation.get("product_model_complete") is not False
    ):
        return _blocked("正式模型选择尚未通过", list(selection_validation.get("errors", [])))
    selected_models = selection_validation.get("selected_models")
    selected_checkpoints = selection_validation.get("selected_checkpoints")
    if (
        not isinstance(selected_models, dict)
        or set(selected_models) != set(LABELS)
        or not isinstance(selected_checkpoints, dict)
        or set(selected_checkpoints) != set(LABELS)
    ):
        return _blocked("正式选模输出没有完整四任务模型/checkpoint 绑定", [])

    upstream_errors = []
    for path_field, hash_field in [
        ("selection_report", "selection_report_sha256"),
        ("selection_approval", "selection_approval_sha256"),
        ("candidate_manifest", "candidate_manifest_sha256"),
    ]:
        relative = selection_validation.get(path_field)
        expected_hash = selection_validation.get(hash_field)
        if not isinstance(relative, str) or not isinstance(expected_hash, str):
            upstream_errors.append(f"正式选模输出缺少 {path_field}/{hash_field}")
            continue
        path = (root / relative).resolve()
        if root.resolve() not in path.parents or not path.is_file():
            upstream_errors.append(f"正式选模上游文件不存在或越界: {relative}")
        elif file_sha256(path) != expected_hash:
            upstream_errors.append(f"正式选模上游文件发生变化: {relative}")
    if upstream_errors:
        return _blocked("正式 ONNX 导出前上游绑定复验失败", upstream_errors)

    machine_validation = validate_registered_product_data(root, product_data_manifest_path)
    if machine_validation.get("status") != "PASS":
        return _blocked("产品数据机器复验未通过", list(machine_validation.get("errors", [])))
    development, _ = _load_registered_frames(root, product_data_manifest_path)
    development = _normalize_model_features(development)
    tests: dict[str, pd.DataFrame] = {}
    errors: list[str] = []
    checkpoint_paths: dict[str, Path] = {}
    for task in LABELS:
        selected = selected_checkpoints[task]
        relative = selected.get("path") if isinstance(selected, dict) else None
        if not isinstance(relative, str):
            errors.append(f"{task}: selected checkpoint 路径缺失")
            continue
        checkpoint = (root / relative).resolve()
        allowed = (root / "checkpoints" / "product_candidates").resolve()
        if allowed not in checkpoint.parents or not checkpoint.is_file():
            errors.append(f"{task}: selected checkpoint 不存在或路径越界")
            continue
        if file_sha256(checkpoint) != selected.get("sha256"):
            errors.append(f"{task}: selected checkpoint SHA256 不匹配")
        if selected.get("model_id") != selected_models[task]:
            errors.append(f"{task}: selected checkpoint model_id 绑定不一致")
        if checkpoint.suffix.casefold() not in {".pt", ".joblib"}:
            errors.append(f"{task}: 不支持的 selected checkpoint 类型")
        label = f"label_{task}"
        test = development.loc[development["split"].eq("test") & development[label].notna()]
        if len(test) < MIN_ALIGNMENT_SAMPLES:
            errors.append(f"{task}: 正式 Development Test 对齐样本不足 {MIN_ALIGNMENT_SAMPLES}")
        tests[task] = test
        checkpoint_paths[task] = checkpoint
    if errors:
        return _blocked("正式 ONNX 导出预检失败", errors)

    selection_hash = str(selection_validation.get("selection_report_sha256", ""))
    if len(selection_hash) != 64:
        return _blocked("正式选模报告 SHA256 缺失或非法", [])
    run_id = selection_hash[:16]
    final_root = root / "deploy" / "product_candidates" / "onnx" / run_id
    manifest_path = final_root / "model_manifest.json"
    if manifest_path.is_file():
        existing = verify_product_onnx_candidate(root, manifest_path, selection_validation)
        if existing["status"] == "PASS":
            return existing
        return _blocked("同一选模结果已有但无法通过复验的 ONNX 候选", existing["errors"])

    timestamp = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y%m%dT%H%M%S%f%z")
    staging = root / "artifacts" / "product_onnx_staging" / f"{run_id}-{os.getpid()}-{timestamp}"
    staging.mkdir(parents=True, exist_ok=False)
    records = {}
    for task in LABELS:
        checkpoint = checkpoint_paths[task]
        destination = staging / f"{task}.onnx"
        if checkpoint.suffix.casefold() == ".pt":
            record = _export_p2(
                checkpoint,
                destination,
                task,
                selected_models[task],
                tests[task],
                selection_validation,
            )
        else:
            record = _export_sklearn(
                checkpoint,
                destination,
                task,
                selected_models[task],
                tests[task],
                selection_validation,
            )
        record["checkpoint"] = checkpoint.relative_to(root).as_posix()
        record["onnx_file"] = (final_root / f"{task}.onnx").relative_to(root).as_posix()
        records[task] = record

    manifest = {
        "status": "PASS",
        "scope": PRODUCT_ONNX_SCOPE,
        "candidate_only": True,
        "product_onnx_candidate_complete": True,
        "product_model_complete": False,
        "selection_report": selection_validation["selection_report"],
        "selection_report_sha256": selection_validation["selection_report_sha256"],
        "selection_approval": selection_validation["selection_approval"],
        "selection_approval_sha256": selection_validation["selection_approval_sha256"],
        "candidate_manifest": selection_validation["candidate_manifest"],
        "candidate_manifest_sha256": selection_validation["candidate_manifest_sha256"],
        "selected_models": selected_models,
        "models": records,
    }
    (staging / "model_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    if any(item["numeric_alignment"] != "PASS" for item in records.values()):
        return _blocked(
            "正式 ONNX 数值对齐失败，暂存结果不提交",
            [task for task, item in records.items() if item["numeric_alignment"] != "PASS"],
        )
    final_root.parent.mkdir(parents=True, exist_ok=True)
    staging.replace(final_root)
    return verify_product_onnx_candidate(root, manifest_path, selection_validation)


def verify_product_onnx_candidate(
    root: Path,
    manifest_path: Path,
    selection_validation: dict[str, Any],
) -> dict[str, Any]:
    errors: list[str] = []
    manifest_path = manifest_path.resolve()
    allowed_root = (root / "deploy" / "product_candidates" / "onnx").resolve()
    if manifest_path.name != "model_manifest.json" or allowed_root not in manifest_path.parents:
        return _blocked("正式 ONNX manifest 路径越界", [])
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return _blocked(f"正式 ONNX manifest 无法读取: {exc}", [])
    expected = {
        "status": "PASS",
        "scope": PRODUCT_ONNX_SCOPE,
        "candidate_only": True,
        "product_onnx_candidate_complete": True,
        "product_model_complete": False,
        "selection_report_sha256": selection_validation.get("selection_report_sha256"),
        "selection_approval_sha256": selection_validation.get("selection_approval_sha256"),
        "candidate_manifest_sha256": selection_validation.get("candidate_manifest_sha256"),
        "selected_models": selection_validation.get("selected_models"),
    }
    for field, value in expected.items():
        if payload.get(field) != value:
            errors.append(f"正式 ONNX manifest {field} 绑定错误")
    models = payload.get("models")
    if not isinstance(models, dict) or set(models) != set(LABELS):
        errors.append("正式 ONNX manifest 四任务不完整")
        models = {}
    run_root = manifest_path.parent.resolve()
    for task in LABELS:
        item = models.get(task)
        if not isinstance(item, dict):
            continue
        onnx_path = (root / str(item.get("onnx_file", ""))).resolve()
        checkpoint = (root / str(item.get("checkpoint", ""))).resolve()
        if onnx_path.parent != run_root or not onnx_path.is_file():
            errors.append(f"{task}: 正式 ONNX 文件不存在或越界")
        else:
            if file_sha256(onnx_path) != item.get("onnx_sha256"):
                errors.append(f"{task}: 正式 ONNX SHA256 不匹配")
            try:
                onnx.checker.check_model(onnx.load(onnx_path))
            except (OSError, DecodeError, onnx.checker.ValidationError) as exc:
                errors.append(f"{task}: ONNX checker 失败: {exc}")
        selected = selection_validation.get("selected_checkpoints", {}).get(task, {})
        if (
            not checkpoint.is_file()
            or file_sha256(checkpoint) != item.get("checkpoint_sha256")
            or item.get("checkpoint") != selected.get("path")
            or item.get("checkpoint_sha256") != selected.get("sha256")
        ):
            errors.append(f"{task}: 正式 ONNX 未绑定当前 selected checkpoint")
        if (
            item.get("selected_model_id")
            != selection_validation.get("selected_models", {}).get(task)
            or item.get("alignment_samples", 0) < MIN_ALIGNMENT_SAMPLES
            or item.get("numeric_alignment") != "PASS"
            or max(
                float(item.get("raw_max_abs_error", math.inf)),
                float(item.get("calibrated_max_abs_error", math.inf)),
            )
            > MAX_ALIGNMENT_ERROR
        ):
            errors.append(f"{task}: 正式 ONNX 模型/样本/误差验收失败")
    return {
        "status": "PASS" if not errors else "BLOCKED",
        "product_onnx_candidate_complete": not errors,
        "product_model_complete": False,
        "scope": PRODUCT_ONNX_SCOPE,
        "manifest": manifest_path.relative_to(root).as_posix(),
        "manifest_sha256": file_sha256(manifest_path),
        "selected_models": payload.get("selected_models", {}),
        "models": models,
        "reason": (
            "正式 ONNX 候选导出并对齐完成；仍非最终产品模型"
            if not errors
            else "正式 ONNX 候选复验失败"
        ),
        "errors": errors,
    }
