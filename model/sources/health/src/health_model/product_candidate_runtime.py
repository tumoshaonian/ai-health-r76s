from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime as ort
import pandas as pd
from fastapi import FastAPI

from health_model.api import BatchInput, HealthInput, input_frame
from health_model.nhanes import FEATURES, LABELS
from health_model.product_onnx import (
    PRODUCT_ONNX_SCOPE,
    _calibrate,
    _find_probability,
    verify_product_onnx_candidate,
)

PRODUCT_RUNTIME_SCOPE = "商业授权中国目标人群正式模型 / ONNX API候选 / 非最终产品模型"
PRODUCT_RUNTIME_VERSION = "product-candidate-onnx-runtime-v0.1"
PRODUCT_RUNTIME_DISCLAIMER = (
    "本接口仅用于正式模型上线前候选验证，尚未获得最终产品批准；"
    "输出用于健康管理风险筛查参考，不构成医疗诊断，不能替代医生。"
)


@dataclass
class LoadedProductModel:
    task: str
    model_id: str
    features: list[str]
    coefficient: float
    intercept: float
    threshold: float
    onnx_file: str
    onnx_sha256: str
    session: ort.InferenceSession


def _finite(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _metadata(session: ort.InferenceSession) -> dict[str, str]:
    return dict(session.get_modelmeta().custom_metadata_map)


class ProductCandidateRuntime:
    def __init__(
        self,
        root: Path,
        selection_validation: dict[str, Any],
        product_onnx_validation: dict[str, Any],
    ) -> None:
        self.root = root.resolve()
        manifest_relative = product_onnx_validation.get("manifest")
        if not isinstance(manifest_relative, str) or not manifest_relative:
            raise ValueError("产品 ONNX 复验结果缺少 manifest")
        verified = verify_product_onnx_candidate(
            self.root,
            self.root / manifest_relative,
            selection_validation,
        )
        if verified.get("status") != "PASS" or verified.get(
            "manifest_sha256"
        ) != product_onnx_validation.get("manifest_sha256"):
            raise ValueError(f"产品 ONNX 候选未通过运行时复验: {verified.get('errors', [])}")
        self.manifest = verified["manifest"]
        self.manifest_sha256 = verified["manifest_sha256"]
        self.selection_report_sha256 = selection_validation["selection_report_sha256"]
        self.selection_approval_sha256 = selection_validation["selection_approval_sha256"]
        self.candidate_manifest_sha256 = selection_validation["candidate_manifest_sha256"]
        self.models = self._load_models(selection_validation, verified)

    def _load_models(
        self,
        selection_validation: dict[str, Any],
        verified: dict[str, Any],
    ) -> dict[str, LoadedProductModel]:
        loaded: dict[str, LoadedProductModel] = {}
        for task in LABELS:
            record = verified["models"][task]
            onnx_file = str(record["onnx_file"])
            session = ort.InferenceSession(
                str(self.root / onnx_file),
                providers=["CPUExecutionProvider"],
            )
            metadata = _metadata(session)
            expected_metadata = {
                "scope": PRODUCT_ONNX_SCOPE,
                "candidate_only": "true",
                "product_model_complete": "false",
                "task": task,
                "selected_model_id": selection_validation["selected_models"][task],
                "selection_report_sha256": selection_validation["selection_report_sha256"],
                "selection_approval_sha256": selection_validation["selection_approval_sha256"],
                "candidate_manifest_sha256": selection_validation["candidate_manifest_sha256"],
            }
            for field, expected in expected_metadata.items():
                if metadata.get(field) != expected:
                    raise ValueError(f"{task}: ONNX metadata {field} 绑定错误")
            try:
                features = json.loads(metadata["features_json"])
                coefficient = float(metadata["platt_coefficient"])
                intercept = float(metadata["platt_intercept"])
                threshold = float(metadata["threshold"])
            except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
                raise ValueError(f"{task}: ONNX metadata 结构非法: {exc}") from exc
            if (
                not isinstance(features, list)
                or not features
                or len(features) != len(set(features))
                or not set(features).issubset(FEATURES)
                or features != record.get("features")
            ):
                raise ValueError(f"{task}: ONNX features 与 manifest 不一致或非法")
            if not all(_finite(value) for value in [coefficient, intercept, threshold]):
                raise ValueError(f"{task}: ONNX 校准参数或阈值不是有限数")
            if not 0 < threshold < 1:
                raise ValueError(f"{task}: ONNX threshold 必须位于 0..1")
            model_input = session.get_inputs()
            if len(model_input) != 1:
                raise ValueError(f"{task}: ONNX 必须只有一个特征输入")
            shape = model_input[0].shape
            if len(shape) != 2 or (isinstance(shape[1], int) and shape[1] != len(features)):
                raise ValueError(f"{task}: ONNX 输入维度与 features 不一致")
            loaded[task] = LoadedProductModel(
                task=task,
                model_id=selection_validation["selected_models"][task],
                features=features,
                coefficient=coefficient,
                intercept=intercept,
                threshold=threshold,
                onnx_file=onnx_file,
                onnx_sha256=str(record["onnx_sha256"]),
                session=session,
            )
        return loaded

    @staticmethod
    def _frame(records: list[HealthInput]) -> pd.DataFrame:
        return pd.concat([input_frame(record) for record in records], ignore_index=True)

    def _probability(self, model: LoadedProductModel, frame: pd.DataFrame) -> np.ndarray:
        values = frame[model.features].to_numpy(dtype=np.float32)
        outputs = model.session.run(None, {model.session.get_inputs()[0].name: values})
        raw = _find_probability(outputs)
        if len(raw) != len(frame) or not np.isfinite(raw).all() or ((raw < 0) | (raw > 1)).any():
            raise RuntimeError(f"{model.task}: ONNX 输出不是有效概率")
        calibrated = _calibrate(raw, model.coefficient, model.intercept)
        if not np.isfinite(calibrated).all() or ((calibrated < 0) | (calibrated > 1)).any():
            raise RuntimeError(f"{model.task}: 校准输出不是有效概率")
        return calibrated

    def predict(self, records: list[HealthInput]) -> list[dict[str, Any]]:
        if not records or len(records) > 1000:
            raise ValueError("候选运行时每批必须为 1..1000 条")
        frame = self._frame(records)
        task_probabilities = {
            task: self._probability(model, frame) for task, model in self.models.items()
        }
        results = []
        for index in range(len(frame)):
            risks = {}
            for task, model in self.models.items():
                probability = float(task_probabilities[task][index])
                risks[task] = {
                    "selected_model_id": model.model_id,
                    "calibrated_probability": probability,
                    "validation_selected_threshold": model.threshold,
                    "candidate_alert": probability >= model.threshold,
                    "clinical_diagnosis": False,
                }
            results.append(
                {
                    "scope": PRODUCT_RUNTIME_SCOPE,
                    "runtime_version": PRODUCT_RUNTIME_VERSION,
                    "candidate_only": True,
                    "product_model_complete": False,
                    "risks": risks,
                    "disclaimer": PRODUCT_RUNTIME_DISCLAIMER,
                }
            )
        return results

    def explain(self, record: HealthInput) -> dict[str, Any]:
        frame = self._frame([record])
        explanations = {}
        for task, model in self.models.items():
            base = float(self._probability(model, frame)[0])
            effects = []
            for feature in model.features:
                if pd.isna(frame.at[0, feature]):
                    continue
                perturbed = frame.copy()
                perturbed.at[0, feature] = np.nan
                probability = float(self._probability(model, perturbed)[0])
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
                "selected_model_id": model.model_id,
                "calibrated_probability": base,
                "method": "single_feature_missingness_perturbation",
                "causal": False,
                "effects": effects,
            }
        return {
            "scope": PRODUCT_RUNTIME_SCOPE,
            "runtime_version": PRODUCT_RUNTIME_VERSION,
            "candidate_only": True,
            "product_model_complete": False,
            "explanations": explanations,
            "disclaimer": PRODUCT_RUNTIME_DISCLAIMER,
        }

    def model_info(self) -> dict[str, Any]:
        return {
            "scope": PRODUCT_RUNTIME_SCOPE,
            "runtime_version": PRODUCT_RUNTIME_VERSION,
            "candidate_only": True,
            "product_model_complete": False,
            "product_onnx_manifest": self.manifest,
            "product_onnx_manifest_sha256": self.manifest_sha256,
            "models": {
                task: {
                    "selected_model_id": model.model_id,
                    "features": model.features,
                    "threshold": model.threshold,
                    "onnx_sha256": model.onnx_sha256,
                }
                for task, model in self.models.items()
            },
            "disclaimer": PRODUCT_RUNTIME_DISCLAIMER,
        }


def create_product_candidate_app(runtime: ProductCandidateRuntime) -> FastAPI:
    app = FastAPI(
        title="Family Health Risk Product Candidate API",
        version=PRODUCT_RUNTIME_VERSION,
        description=PRODUCT_RUNTIME_DISCLAIMER,
    )

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok_candidate_only",
            "scope": PRODUCT_RUNTIME_SCOPE,
            "runtime_version": PRODUCT_RUNTIME_VERSION,
            "candidate_only": True,
            "product_model_complete": False,
            "models_loaded": sorted(runtime.models),
        }

    @app.get("/model/info")
    def model_info() -> dict[str, Any]:
        return runtime.model_info()

    @app.post("/predict")
    def predict(record: HealthInput) -> dict[str, Any]:
        return runtime.predict([record])[0]

    @app.post("/explain")
    def explain(record: HealthInput) -> dict[str, Any]:
        return runtime.explain(record)

    @app.post("/batch-predict")
    def batch_predict(batch: BatchInput) -> dict[str, Any]:
        return {
            "scope": PRODUCT_RUNTIME_SCOPE,
            "runtime_version": PRODUCT_RUNTIME_VERSION,
            "candidate_only": True,
            "product_model_complete": False,
            "results": runtime.predict(batch.records),
            "disclaimer": PRODUCT_RUNTIME_DISCLAIMER,
        }

    return app
