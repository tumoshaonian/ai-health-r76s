from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np
import onnxruntime as ort

from health_model.api import HealthInput, input_frame
from health_model.china_public import CHINA_PUBLIC_SCOPE
from health_model.engineering_scores import assess_engineering_rules
from health_model.modeling import ModelBundle
from health_model.synthetic_demo import DEMO_DISCLAIMER, DEMO_SCOPE, POPULATION_PROFILE

ROOT = Path(__file__).resolve().parents[1]
CHECKPOINTS = ROOT / "checkpoints" / "synthetic_demo"
CHINA_MANIFEST = ROOT / "reports" / "china_public_onnx_latest.json"
CHINA_TASKS = {"ht", "dm"}
SYNTHETIC_TASKS = {"heart", "stroke"}


@dataclass(frozen=True)
class ChinaOnnxModel:
    task: str
    features: list[str]
    input_units: dict[str, str]
    coefficient: float
    intercept: float
    threshold: float
    outcome: str
    session: ort.InferenceSession


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _find_probability(outputs: list) -> np.ndarray:
    for output in outputs:
        if isinstance(output, np.ndarray) and output.ndim == 2 and output.shape[1] >= 2:
            return output[:, 1].astype(float)
    raise ValueError("中国公开数据 ONNX 没有二分类概率输出")


@lru_cache
def load_synthetic_bundles() -> dict[str, ModelBundle]:
    bundles = {}
    for task in SYNTHETIC_TASKS:
        path = CHECKPOINTS / f"{task}.joblib"
        bundle = joblib.load(path)
        if (
            not isinstance(bundle, ModelBundle)
            or bundle.task != task
            or not bundle.version.startswith("synthetic-demo-")
        ):
            raise TypeError(f"拒绝加载非合成 Demo checkpoint: {path}")
        bundles[task] = bundle
    return bundles


@lru_cache
def load_china_onnx_models() -> dict[str, ChinaOnnxModel]:
    manifest = json.loads(CHINA_MANIFEST.read_text(encoding="utf-8"))
    if (
        manifest.get("status") != "PASS"
        or manifest.get("scope") != CHINA_PUBLIC_SCOPE
        or manifest.get("product_model") is not False
        or manifest.get("formal_product_training") is not False
        or set(manifest.get("models", {})) != CHINA_TASKS
    ):
        raise TypeError("中国公开数据 ONNX manifest 状态或边界非法")
    models = {}
    for task in CHINA_TASKS:
        item = manifest["models"][task]
        path = ROOT / item["onnx_file"]
        if _sha256(path) != item["onnx_sha256"]:
            raise ValueError(f"{task}: 中国公开数据 ONNX SHA256 不匹配")
        session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
        metadata = dict(session.get_modelmeta().custom_metadata_map)
        if (
            metadata.get("scope") != CHINA_PUBLIC_SCOPE
            or metadata.get("product_model") != "false"
            or metadata.get("clinical_diagnosis") != "false"
            or metadata.get("task") != task
        ):
            raise ValueError(f"{task}: 中国公开数据 ONNX 元数据边界非法")
        models[task] = ChinaOnnxModel(
            task=task,
            features=json.loads(metadata["features_json"]),
            input_units=json.loads(metadata["input_units_json"]),
            coefficient=float(metadata["platt_coefficient"]),
            intercept=float(metadata["platt_intercept"]),
            threshold=float(metadata["threshold"]),
            outcome=metadata["outcome"],
            session=session,
        )
    return models


def _china_probability(model: ChinaOnnxModel, frame) -> float:
    values = frame[model.features].to_numpy(dtype=np.float32)
    outputs = model.session.run(None, {model.session.get_inputs()[0].name: values})
    raw = np.clip(_find_probability(outputs), 1e-6, 1 - 1e-6)
    logit = np.log(raw / (1 - raw))
    calibrated = 1 / (1 + np.exp(-(model.coefficient * logit + model.intercept)))
    return float(calibrated[0])


def predict_demo(payload: dict) -> dict:
    record = HealthInput.model_validate(payload)
    frame = input_frame(record)
    rule_assessment = assess_engineering_rules(frame)
    risks = {}
    for task, model in load_china_onnx_models().items():
        probability = _china_probability(model, frame)
        risks[task] = {
            "probability": probability,
            "demo_threshold": model.threshold,
            "demo_flag": probability >= model.threshold,
            "data_origin": "china_public_cc0",
            "model_scope": CHINA_PUBLIC_SCOPE,
            "outcome": model.outcome,
            "input_units": model.input_units,
            "clinical_diagnosis": False,
            "external_validation": task == "dm",
            "out_of_population": task == "ht" and float(frame.at[0, "age"]) < 40,
        }
    for task, bundle in load_synthetic_bundles().items():
        probability = float(bundle.predict_proba(frame)[0])
        risks[task] = {
            "probability": probability,
            "demo_threshold": bundle.threshold,
            "demo_flag": probability >= bundle.threshold,
            "data_origin": "synthetic_demo",
            "model_scope": DEMO_SCOPE,
            "clinical_diagnosis": False,
            "external_validation": False,
            "out_of_population": False,
        }
    return {
        "scope": "混合工程演示：ht/dm中国公开数据候选；heart/stroke合成Demo",
        "population_profile": {
            "ht": "杭州社区40岁以上人群，下一次约两年随访新发高血压",
            "dm": "中国11城市成人，2.0至7.6年随访观察到的新发糖尿病",
            "heart": POPULATION_PROFILE,
            "stroke": POPULATION_PROFILE,
        },
        "product_model": False,
        "clinical_diagnosis": False,
        "mixed_data_origins": True,
        "china_public_engineering_tasks": sorted(CHINA_TASKS),
        "synthetic_demo_tasks": sorted(SYNTHETIC_TASKS),
        "rule_scope": rule_assessment["rule_scope"],
        "rule_version": rule_assessment["rule_version"],
        "input_quality": rule_assessment["input_quality"],
        "dimension_scores": rule_assessment["dimension_scores"],
        "grade": rule_assessment["grade"],
        "rule_sources": rule_assessment["source_references"],
        "rule_disclaimer": rule_assessment["disclaimer"],
        "risks": risks,
        "disclaimer": (
            "仅用于健康提示预警，不构成医疗诊断。高血压与糖尿病来自中国公开CC0数据"
            "工程候选，尚无法务命名批准或完整独立验证；心脏病与脑卒中仍为合成Demo。"
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=DEMO_DISCLAIMER)
    parser.add_argument("--input", default="-", help="JSON 文件；默认从 stdin 读取")
    args = parser.parse_args()
    text = sys.stdin.read() if args.input == "-" else Path(args.input).read_text(encoding="utf-8")
    result = predict_demo(json.loads(text))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
