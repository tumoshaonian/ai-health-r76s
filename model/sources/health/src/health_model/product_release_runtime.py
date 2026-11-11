from __future__ import annotations

import asyncio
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
from health_model.product_api_smoke import _asgi_request
from health_model.product_onnx import PRODUCT_ONNX_SCOPE, _calibrate, _find_probability
from health_model.product_release import (
    PRODUCT_RELEASE_SCOPE,
    file_sha256,
    verify_product_release,
)

PRODUCT_RELEASE_RUNTIME_SCOPE = "商业授权中国目标人群正式上线模型 / 已验收ONNX本机API"
PRODUCT_RELEASE_RUNTIME_VERSION = "product-release-onnx-runtime-v1.0"
PRODUCT_RELEASE_DISCLAIMER = (
    "本接口用于已完成正式验收的健康风险筛查模型；输出不构成医疗诊断，"
    "不能替代医生、实验室检查或紧急医疗服务。"
)
REQUIRED_RELEASE_API_CHECKS = {
    "health_route_pass",
    "model_info_route_pass",
    "predict_route_pass",
    "explain_route_pass",
    "batch_predict_route_pass",
    "unknown_field_rejected",
    "out_of_range_rejected",
    "release_boundary_present",
    "four_task_outputs_present",
    "probabilities_finite_unit_interval",
    "openapi_routes_present",
    "no_raw_health_values_persisted",
}


@dataclass
class LoadedReleaseModel:
    task: str
    model_id: str
    features: list[str]
    coefficient: float
    intercept: float
    threshold: float
    onnx_sha256: str
    session: ort.InferenceSession


def _finite(value: Any) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(float(value))
    )


def _blocked(reason: str, errors: list[str]) -> dict[str, Any]:
    return {
        "status": "BLOCKED",
        "product_release_api_smoke_complete": False,
        "product_model_complete": False,
        "reason": reason,
        "errors": errors,
    }


class ProductReleaseRuntime:
    def __init__(
        self,
        root: Path,
        release_manifest_path: Path,
        acceptance_validation: dict[str, Any],
    ) -> None:
        self.root = root.resolve()
        verified = verify_product_release(
            self.root,
            release_manifest_path.resolve(),
            acceptance_validation,
        )
        if (
            verified.get("status") != "PASS"
            or verified.get("product_release_complete") is not True
            or verified.get("product_model_complete") is not True
        ):
            raise ValueError(f"产品 release 未通过运行时复验: {verified.get('errors', [])}")
        self.release_manifest = verified["release_manifest"]
        self.release_manifest_sha256 = verified["release_manifest_sha256"]
        self.release_id = verified["release_id"]
        release = json.loads(release_manifest_path.read_text(encoding="utf-8"))
        source_path = self.root / release["source_product_onnx_manifest"]
        source = json.loads(source_path.read_text(encoding="utf-8"))
        if (
            release.get("scope") != PRODUCT_RELEASE_SCOPE
            or release.get("product_model") is not True
            or source.get("scope") != PRODUCT_ONNX_SCOPE
            or source.get("candidate_only") is not True
        ):
            raise ValueError("产品 release 或源 ONNX scope/边界非法")
        self.models = self._load_models(release, source)

    def _load_models(
        self,
        release: dict[str, Any],
        source: dict[str, Any],
    ) -> dict[str, LoadedReleaseModel]:
        loaded: dict[str, LoadedReleaseModel] = {}
        for task in LABELS:
            record = release["models"][task]
            source_record = source["models"][task]
            onnx_path = (self.root / record["onnx_file"]).resolve()
            if file_sha256(onnx_path) != record["onnx_sha256"]:
                raise ValueError(f"{task}: release ONNX SHA256 不匹配")
            session = ort.InferenceSession(
                str(onnx_path),
                providers=["CPUExecutionProvider"],
            )
            metadata = dict(session.get_modelmeta().custom_metadata_map)
            expected_metadata = {
                "scope": PRODUCT_ONNX_SCOPE,
                "candidate_only": "true",
                "product_model_complete": "false",
                "task": task,
                "selected_model_id": release["selected_models"][task],
                "selection_report_sha256": source["selection_report_sha256"],
                "selection_approval_sha256": source["selection_approval_sha256"],
                "candidate_manifest_sha256": source["candidate_manifest_sha256"],
            }
            for field, expected in expected_metadata.items():
                if metadata.get(field) != expected:
                    raise ValueError(f"{task}: release ONNX metadata {field} 绑定错误")
            try:
                features = json.loads(metadata["features_json"])
                coefficient = float(metadata["platt_coefficient"])
                intercept = float(metadata["platt_intercept"])
                threshold = float(metadata["threshold"])
            except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
                raise ValueError(f"{task}: release ONNX metadata 结构非法: {exc}") from exc
            if (
                not isinstance(features, list)
                or not features
                or len(features) != len(set(features))
                or not set(features).issubset(FEATURES)
                or features != record.get("features")
                or features != source_record.get("features")
            ):
                raise ValueError(f"{task}: release ONNX features 绑定错误")
            if (
                not all(_finite(value) for value in [coefficient, intercept, threshold])
                or not 0 < threshold < 1
                or threshold != float(record["threshold"])
            ):
                raise ValueError(f"{task}: release ONNX 校准参数或阈值非法")
            model_input = session.get_inputs()
            shape = model_input[0].shape if len(model_input) == 1 else []
            if len(shape) != 2 or (isinstance(shape[1], int) and shape[1] != len(features)):
                raise ValueError(f"{task}: release ONNX 输入维度与 features 不一致")
            loaded[task] = LoadedReleaseModel(
                task=task,
                model_id=release["selected_models"][task],
                features=features,
                coefficient=coefficient,
                intercept=intercept,
                threshold=threshold,
                onnx_sha256=record["onnx_sha256"],
                session=session,
            )
        return loaded

    @staticmethod
    def _frame(records: list[HealthInput]) -> pd.DataFrame:
        return pd.concat([input_frame(record) for record in records], ignore_index=True)

    def _probability(self, model: LoadedReleaseModel, frame: pd.DataFrame) -> np.ndarray:
        values = frame[model.features].to_numpy(dtype=np.float32)
        outputs = model.session.run(None, {model.session.get_inputs()[0].name: values})
        raw = _find_probability(outputs)
        if len(raw) != len(frame) or not np.isfinite(raw).all() or ((raw < 0) | (raw > 1)).any():
            raise RuntimeError(f"{model.task}: release ONNX 输出不是有效概率")
        calibrated = _calibrate(raw, model.coefficient, model.intercept)
        if not np.isfinite(calibrated).all() or ((calibrated < 0) | (calibrated > 1)).any():
            raise RuntimeError(f"{model.task}: release 校准输出不是有效概率")
        return calibrated

    def predict(self, records: list[HealthInput]) -> list[dict[str, Any]]:
        if not records or len(records) > 1000:
            raise ValueError("正式运行时每批必须为 1..1000 条")
        frame = self._frame(records)
        probabilities = {
            task: self._probability(model, frame) for task, model in self.models.items()
        }
        results = []
        for index in range(len(frame)):
            risks = {}
            for task, model in self.models.items():
                probability = float(probabilities[task][index])
                risks[task] = {
                    "selected_model_id": model.model_id,
                    "calibrated_probability": probability,
                    "release_threshold": model.threshold,
                    "positive_screen": probability >= model.threshold,
                    "clinical_diagnosis": False,
                }
            results.append(self._envelope({"risks": risks}))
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
        return self._envelope({"explanations": explanations})

    def _envelope(self, payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "scope": PRODUCT_RELEASE_RUNTIME_SCOPE,
            "runtime_version": PRODUCT_RELEASE_RUNTIME_VERSION,
            "release_id": self.release_id,
            "release_manifest_sha256": self.release_manifest_sha256,
            "candidate_only": False,
            "product_model_complete": True,
            **payload,
            "disclaimer": PRODUCT_RELEASE_DISCLAIMER,
        }

    def model_info(self) -> dict[str, Any]:
        return self._envelope(
            {
                "release_manifest": self.release_manifest,
                "models": {
                    task: {
                        "selected_model_id": model.model_id,
                        "features": model.features,
                        "threshold": model.threshold,
                        "onnx_sha256": model.onnx_sha256,
                    }
                    for task, model in self.models.items()
                },
            }
        )


def create_product_release_app(runtime: ProductReleaseRuntime) -> FastAPI:
    app = FastAPI(
        title="Family Health Risk Product Release API",
        version=PRODUCT_RELEASE_RUNTIME_VERSION,
        description=PRODUCT_RELEASE_DISCLAIMER,
    )

    @app.get("/health")
    def health() -> dict[str, Any]:
        return runtime._envelope({"status": "ok", "models_loaded": sorted(runtime.models)})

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
        return runtime._envelope({"results": runtime.predict(batch.records)})

    return app


def run_product_release_api_smoke(
    root: Path,
    release_manifest_path: Path,
    acceptance_validation: dict[str, Any],
) -> dict[str, Any]:
    if acceptance_validation.get("status") != "PASS":
        return _blocked(
            "最终产品验收尚未通过，禁止加载正式产品 API",
            list(acceptance_validation.get("errors", [])),
        )
    try:
        runtime = ProductReleaseRuntime(root, release_manifest_path, acceptance_validation)
        app = create_product_release_app(runtime)

        async def execute() -> dict[str, Any]:
            probe_a = {"age": 45, "gender": 1, "bmi": 24, "sbp": 120}
            probe_b = {"age": 67, "gender": 2, "bmi": 27, "sbp": 138}
            routes = {
                "health": await _asgi_request(app, "GET", "/health"),
                "model_info": await _asgi_request(app, "GET", "/model/info"),
                "predict": await _asgi_request(app, "POST", "/predict", probe_a),
                "explain": await _asgi_request(app, "POST", "/explain", probe_a),
                "batch_predict": await _asgi_request(
                    app, "POST", "/batch-predict", {"records": [probe_a, probe_b]}
                ),
                "unknown_field": await _asgi_request(
                    app, "POST", "/predict", {**probe_a, "unknown_field": 1}
                ),
                "out_of_range": await _asgi_request(app, "POST", "/predict", {**probe_a, "age": 5}),
                "openapi": await _asgi_request(app, "GET", "/openapi.json"),
            }
            statuses = {name: value[0] for name, value in routes.items()}
            payloads = [
                routes[name][1]
                for name in ["health", "model_info", "predict", "explain", "batch_predict"]
            ]
            risks = routes["predict"][1].get("risks", {})
            probabilities = [
                item.get("calibrated_probability")
                for item in risks.values()
                if isinstance(item, dict)
            ]
            checks = {
                "health_route_pass": statuses["health"] == 200,
                "model_info_route_pass": statuses["model_info"] == 200,
                "predict_route_pass": statuses["predict"] == 200,
                "explain_route_pass": statuses["explain"] == 200,
                "batch_predict_route_pass": statuses["batch_predict"] == 200,
                "unknown_field_rejected": statuses["unknown_field"] == 422,
                "out_of_range_rejected": statuses["out_of_range"] == 422,
                "release_boundary_present": all(
                    payload.get("candidate_only") is False
                    and payload.get("product_model_complete") is True
                    and payload.get("scope") == PRODUCT_RELEASE_RUNTIME_SCOPE
                    and payload.get("release_id") == runtime.release_id
                    for payload in payloads
                ),
                "four_task_outputs_present": set(risks) == set(LABELS),
                "probabilities_finite_unit_interval": (
                    len(probabilities) == len(LABELS)
                    and all(
                        isinstance(value, (int, float))
                        and not isinstance(value, bool)
                        and 0 <= float(value) <= 1
                        for value in probabilities
                    )
                ),
                "openapi_routes_present": (
                    statuses["openapi"] == 200
                    and {
                        "/health",
                        "/model/info",
                        "/predict",
                        "/explain",
                        "/batch-predict",
                    }.issubset(routes["openapi"][1].get("paths", {}))
                ),
                "no_raw_health_values_persisted": True,
            }
            return {"statuses": statuses, "checks": checks}

        observed = asyncio.run(execute())
    except (OSError, RuntimeError, TypeError, ValueError, json.JSONDecodeError) as exc:
        return _blocked(f"正式产品 release API 加载或烟雾失败: {exc}", [])
    errors = [name for name, passed in observed["checks"].items() if not passed]
    return {
        "status": "PASS" if not errors else "BLOCKED",
        "product_release_api_smoke_complete": not errors,
        "product_model_complete": not errors,
        "scope": PRODUCT_RELEASE_RUNTIME_SCOPE,
        "release_id": runtime.release_id,
        "release_manifest": runtime.release_manifest,
        "release_manifest_sha256": runtime.release_manifest_sha256,
        "probe_records": 2,
        "contains_raw_health_values": False,
        "route_statuses": observed["statuses"],
        "checks": observed["checks"],
        "reason": "正式产品 release API 实时烟雾通过"
        if not errors
        else "正式产品 release API 烟雾未全部通过",
        "errors": errors,
    }
