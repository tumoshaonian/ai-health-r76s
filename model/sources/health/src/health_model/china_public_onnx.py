from __future__ import annotations

import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
import onnx
import onnxruntime as ort
import pandas as pd
from onnxmltools.convert.xgboost.operator_converters.XGBoost import convert_xgboost
from skl2onnx import convert_sklearn, update_registered_converter
from skl2onnx.common.data_types import FloatTensorType
from skl2onnx.common.shape_calculator import calculate_linear_classifier_output_shapes
from xgboost import XGBClassifier

from health_model.china_public import CHINA_PUBLIC_SCOPE, INPUT_UNITS, TaskData
from health_model.modeling import ModelBundle, apply_platt

MAX_ALIGNMENT_ERROR = 1e-5


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _register_xgboost_converter() -> None:
    update_registered_converter(
        XGBClassifier,
        "XGBoostXGBClassifier",
        calculate_linear_classifier_output_shapes,
        convert_xgboost,
        options={"nocl": [True, False], "zipmap": [True, False, "columns"]},
    )


def find_probability(outputs: list) -> np.ndarray:
    for output in outputs:
        if not isinstance(output, np.ndarray):
            continue
        if output.ndim == 2 and output.shape[1] >= 2:
            probability = output[:, 1].astype(float)
            if np.isfinite(probability).all() and ((0 <= probability) & (probability <= 1)).all():
                return probability
    raise ValueError("ONNX 输出中找不到二分类概率矩阵")


def _add_metadata(model: onnx.ModelProto, metadata: dict[str, str]) -> None:
    del model.metadata_props[:]
    for key, value in sorted(metadata.items()):
        item = model.metadata_props.add()
        item.key = key
        item.value = value


def _alignment(
    bundle: ModelBundle,
    onnx_path: Path,
    frame: pd.DataFrame,
) -> dict[str, float | int | str]:
    values = frame[bundle.features].to_numpy(dtype=np.float32)
    source_frame = pd.DataFrame(values, columns=bundle.features)
    source_raw = bundle.estimator.predict_proba(source_frame)[:, 1].astype(float)
    session = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    outputs = session.run(None, {session.get_inputs()[0].name: values})
    onnx_raw = find_probability(outputs)
    source_calibrated = apply_platt(bundle.calibrator, source_raw)
    onnx_calibrated = apply_platt(bundle.calibrator, onnx_raw)
    raw_error = float(np.max(np.abs(source_raw - onnx_raw)))
    calibrated_error = float(np.max(np.abs(source_calibrated - onnx_calibrated)))
    decision_agreement = float(
        np.mean((source_calibrated >= bundle.threshold) == (onnx_calibrated >= bundle.threshold))
    )
    passed = max(raw_error, calibrated_error) <= MAX_ALIGNMENT_ERROR and decision_agreement == 1.0
    return {
        "status": "PASS" if passed else "FAIL",
        "samples": len(frame),
        "raw_max_abs_error": raw_error,
        "calibrated_max_abs_error": calibrated_error,
        "threshold_decision_agreement": decision_agreement,
    }


def export_task(
    root: Path,
    checkpoint: Path,
    destination: Path,
    task_data: TaskData,
    source_report_sha256: str,
) -> dict:
    bundle = joblib.load(checkpoint)
    if not isinstance(bundle, ModelBundle) or bundle.task != task_data.task:
        raise ValueError(f"{task_data.task}: checkpoint 类型或任务错误")
    if bundle.features != task_data.features:
        raise ValueError(f"{task_data.task}: checkpoint 与数据特征不一致")
    if isinstance(bundle.estimator.named_steps["model"], XGBClassifier):
        _register_xgboost_converter()
    model = convert_sklearn(
        bundle.estimator,
        f"china_public_{task_data.task}",
        [("features", FloatTensorType([None, len(bundle.features)]))],
        target_opset={"": 18, "ai.onnx.ml": 2},
        options={id(bundle.estimator.named_steps["model"]): {"zipmap": False}},
    )
    metadata = {
        "scope": CHINA_PUBLIC_SCOPE,
        "product_model": "false",
        "formal_product_training": "false",
        "clinical_diagnosis": "false",
        "task": task_data.task,
        "outcome": task_data.outcome,
        "version": bundle.version,
        "features_json": json.dumps(bundle.features, ensure_ascii=False),
        "input_units_json": json.dumps(
            {feature: INPUT_UNITS[feature] for feature in bundle.features},
            ensure_ascii=False,
        ),
        "platt_coefficient": str(float(bundle.calibrator.coef_[0, 0])),
        "platt_intercept": str(float(bundle.calibrator.intercept_[0])),
        "threshold": str(float(bundle.threshold)),
        "source_report_sha256": source_report_sha256,
        "source_checkpoint_sha256": file_sha256(checkpoint),
    }
    _add_metadata(model, metadata)
    onnx.checker.check_model(model)
    destination.parent.mkdir(parents=True, exist_ok=True)
    onnx.save(model, destination)
    test_alignment = _alignment(bundle, destination, task_data.test)
    external_alignment = None
    if task_data.external is not None:
        external_alignment = _alignment(bundle, destination, task_data.external)
    alignments = [test_alignment] + ([] if external_alignment is None else [external_alignment])
    status = "PASS" if all(item["status"] == "PASS" for item in alignments) else "FAIL"
    return {
        "status": status,
        "task": task_data.task,
        "features": bundle.features,
        "checkpoint": checkpoint.relative_to(root).as_posix(),
        "checkpoint_sha256": file_sha256(checkpoint),
        "onnx_file": destination.relative_to(root).as_posix(),
        "onnx_sha256": file_sha256(destination),
        "onnx_bytes": destination.stat().st_size,
        "checker": "PASS",
        "test_alignment": test_alignment,
        "external_alignment": external_alignment,
    }
