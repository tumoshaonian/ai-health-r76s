from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime as ort

from health_model.china_public import CHINA_PUBLIC_SCOPE
from health_model.china_public_onnx import find_probability

EDGE_RUNTIME_SCOPE = (
    "中国公开CC0数据工程候选 / ARM64 CPU离线预警 / 非诊断 / 非正式产品模型"
)
EDGE_RUNTIME_VERSION = "china-public-onnx-cpu-v0.1"
DISCLAIMER = (
    "本结果仅用于家庭健康管理工程预警，不构成医疗诊断或治疗建议；"
    "模型尚未通过正式产品数据、法务和目标设备验收。"
)
TASKS = frozenset({"dm", "ht"})


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _calibrate(raw: np.ndarray, coefficient: float, intercept: float) -> np.ndarray:
    clipped = np.clip(raw.astype(float), 1e-6, 1 - 1e-6)
    logits = np.log(clipped / (1 - clipped))
    return 1.0 / (1.0 + np.exp(-(coefficient * logits + intercept)))


@dataclass(frozen=True)
class LoadedEdgeModel:
    task: str
    outcome: str
    features: tuple[str, ...]
    input_units: dict[str, str]
    coefficient: float
    intercept: float
    threshold: float
    onnx_file: str
    onnx_sha256: str
    session: ort.InferenceSession


class ChinaPublicEdgeRuntime:
    """Hash-bound CPU runtime for the two public-data engineering candidates."""

    def __init__(self, root: Path, manifest_path: Path) -> None:
        self.root = root.resolve()
        self.manifest_path = manifest_path.resolve()
        allowed = (self.root / "deploy" / "china_public_engineering").resolve()
        if allowed not in self.manifest_path.parents or self.manifest_path.name != "model_manifest.json":
            raise ValueError("China public ONNX manifest 路径越界")
        self.manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        expected = {
            "status": "PASS",
            "scope": CHINA_PUBLIC_SCOPE,
            "product_model": False,
            "formal_product_training": False,
            "clinical_diagnosis": False,
        }
        for field, value in expected.items():
            if self.manifest.get(field) != value:
                raise ValueError(f"China public ONNX manifest {field} 绑定错误")
        records = self.manifest.get("models")
        if not isinstance(records, dict) or set(records) != TASKS:
            raise ValueError("China public ONNX manifest 必须且只能包含 dm/ht")
        self.models = {task: self._load_model(task, records[task]) for task in sorted(TASKS)}

    @classmethod
    def from_latest_report(cls, root: Path) -> ChinaPublicEdgeRuntime:
        report_path = root / "reports" / "china_public_onnx_latest.json"
        report = json.loads(report_path.read_text(encoding="utf-8"))
        run_id = report.get("run_id")
        if not isinstance(run_id, str) or not run_id:
            raise ValueError("China public ONNX latest report 缺少 run_id")
        return cls(root, root / "deploy" / "china_public_engineering" / run_id / "model_manifest.json")

    def _load_model(self, task: str, record: Any) -> LoadedEdgeModel:
        if not isinstance(record, dict) or record.get("task") != task:
            raise ValueError(f"{task}: manifest 任务记录非法")
        relative = record.get("onnx_file")
        digest = record.get("onnx_sha256")
        if not isinstance(relative, str) or not isinstance(digest, str):
            raise TypeError(f"{task}: ONNX 路径或 SHA256 缺失")
        path = (self.root / relative).resolve()
        allowed = (self.root / "deploy" / "china_public_engineering").resolve()
        if allowed not in path.parents or not path.is_file() or file_sha256(path) != digest:
            raise ValueError(f"{task}: ONNX 文件缺失、越界或 SHA256 不匹配")
        session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
        metadata = dict(session.get_modelmeta().custom_metadata_map)
        required = {
            "scope": CHINA_PUBLIC_SCOPE,
            "product_model": "false",
            "formal_product_training": "false",
            "clinical_diagnosis": "false",
            "task": task,
            "source_checkpoint_sha256": str(record.get("checkpoint_sha256")),
        }
        for field, value in required.items():
            if metadata.get(field) != value:
                raise ValueError(f"{task}: ONNX metadata {field} 绑定错误")
        try:
            features = tuple(json.loads(metadata["features_json"]))
            input_units = json.loads(metadata["input_units_json"])
            coefficient = float(metadata["platt_coefficient"])
            intercept = float(metadata["platt_intercept"])
            threshold = float(metadata["threshold"])
            outcome = metadata["outcome"]
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError(f"{task}: ONNX metadata 结构非法: {exc}") from exc
        if (
            not features
            or list(features) != record.get("features")
            or not isinstance(input_units, dict)
            or set(input_units) != set(features)
            or not all(math.isfinite(value) for value in [coefficient, intercept, threshold])
            or not 0 < threshold < 1
        ):
            raise ValueError(f"{task}: 特征、单位、校准参数或阈值非法")
        inputs = session.get_inputs()
        if len(inputs) != 1 or len(inputs[0].shape) != 2:
            raise ValueError(f"{task}: ONNX 输入结构非法")
        width = inputs[0].shape[1]
        if isinstance(width, int) and width != len(features):
            raise ValueError(f"{task}: ONNX 输入维度与特征数不一致")
        return LoadedEdgeModel(
            task=task,
            outcome=outcome,
            features=features,
            input_units=input_units,
            coefficient=coefficient,
            intercept=intercept,
            threshold=threshold,
            onnx_file=relative,
            onnx_sha256=digest,
            session=session,
        )

    @staticmethod
    def _matrix(record: Mapping[str, Any], model: LoadedEdgeModel) -> np.ndarray:
        values: list[float] = []
        for feature in model.features:
            value = record.get(feature)
            if value is None:
                values.append(float("nan"))
            elif (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(float(value))
            ):
                raise ValueError(f"{feature}: 必须是有限数值或 null")
            else:
                values.append(float(value))
        return np.asarray([values], dtype=np.float32)

    def predict(self, record: Mapping[str, Any], *, include_probability: bool = False) -> dict[str, Any]:
        alerts: dict[str, dict[str, Any]] = {}
        for task, model in self.models.items():
            matrix = self._matrix(record, model)
            outputs = model.session.run(None, {model.session.get_inputs()[0].name: matrix})
            raw = find_probability(outputs)
            probability = float(_calibrate(raw, model.coefficient, model.intercept)[0])
            if not math.isfinite(probability) or not 0 <= probability <= 1:
                raise RuntimeError(f"{task}: ONNX 输出不是有效概率")
            item: dict[str, Any] = {
                "engineering_alert": probability >= model.threshold,
                "message": "建议关注并结合复测结果咨询专业人员" if probability >= model.threshold else "暂未触发工程预警",
                "outcome": model.outcome,
                "input_units": model.input_units,
                "clinical_diagnosis": False,
                "product_model": False,
            }
            if include_probability:
                item["engineering_probability"] = probability
                item["validation_selected_threshold"] = model.threshold
            alerts[task] = item
        return {
            "scope": EDGE_RUNTIME_SCOPE,
            "runtime_version": EDGE_RUNTIME_VERSION,
            "backend": "onnxruntime_cpu",
            "offline": True,
            "target_family": ["rk3566", "rk3568"],
            "target_device_validated": False,
            "product_model": False,
            "clinical_diagnosis": False,
            "probability_exposed": include_probability,
            "alerts": alerts,
            "disclaimer": DISCLAIMER,
        }

    def model_info(self) -> dict[str, Any]:
        return {
            "scope": EDGE_RUNTIME_SCOPE,
            "runtime_version": EDGE_RUNTIME_VERSION,
            "backend": "onnxruntime_cpu",
            "manifest": self.manifest_path.relative_to(self.root).as_posix(),
            "manifest_sha256": file_sha256(self.manifest_path),
            "target_device_validated": False,
            "product_model": False,
            "models": {
                task: {
                    "features": list(model.features),
                    "input_units": model.input_units,
                    "onnx_file": model.onnx_file,
                    "onnx_sha256": model.onnx_sha256,
                }
                for task, model in self.models.items()
            },
        }
