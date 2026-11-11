from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
import pandas as pd
from skl2onnx import convert_sklearn
from skl2onnx.common.data_types import FloatTensorType
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from health_model import BASELINE_SCOPE, DISCLAIMER
from health_model.modeling import TASK_FEATURES, apply_platt, fit_platt, select_threshold
from health_model.nhanes import LABELS

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "processed" / "nhanes_2015_2018_engineering.csv"
DEST = ROOT / "deploy" / "onnx"
MANIFEST = ROOT / "deploy" / "model_manifest.json"
REPORT = ROOT / "reports" / "onnx_alignment_report.md"


def find_probability(outputs: list[np.ndarray]) -> np.ndarray:
    for output in outputs:
        if isinstance(output, np.ndarray) and output.ndim == 2 and output.shape[1] == 2:
            return output[:, 1].astype(float)
    raise RuntimeError("ONNX 输出中未找到 [N,2] 概率矩阵")


def main() -> int:
    data = pd.read_csv(DATA)
    DEST.mkdir(parents=True, exist_ok=True)
    records = []

    for task in LABELS:
        label = f"label_{task}"
        features = TASK_FEATURES[task]
        train = data.loc[data["split"].eq("train") & data[label].notna()]
        validation = data.loc[data["split"].eq("validation") & data[label].notna()]
        test = data.loc[data["split"].eq("test") & data[label].notna()]

        estimator = Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median")),
                ("scaler", StandardScaler()),
                (
                    "model",
                    LogisticRegression(max_iter=2000, class_weight="balanced", random_state=42),
                ),
            ]
        )
        estimator.fit(train[features], train[label].astype(int))
        validation_raw = estimator.predict_proba(validation[features])[:, 1]
        calibrator = fit_platt(validation_raw, validation[label].astype(int).to_numpy())
        validation_probability = apply_platt(calibrator, validation_raw)
        threshold = select_threshold(
            validation[label].astype(int).to_numpy(), validation_probability
        )

        model = convert_sklearn(
            estimator,
            initial_types=[("features", FloatTensorType([None, len(features)]))],
            options={id(estimator.named_steps["model"]): {"zipmap": False}},
            target_opset=18,
        )
        metadata = {
            "scope": BASELINE_SCOPE,
            "task": task,
            "features_json": json.dumps(features, ensure_ascii=False),
            "platt_coefficient": str(float(calibrator.coef_[0, 0])),
            "platt_intercept": str(float(calibrator.intercept_[0])),
            "threshold": str(threshold),
            "disclaimer": DISCLAIMER,
            "model_role": "leakage-controlled logistic ONNX deployment reference baseline",
        }
        for key, value in metadata.items():
            prop = model.metadata_props.add()
            prop.key = key
            prop.value = value
        onnx.checker.check_model(model)
        path = DEST / f"{task}_logistic_reference.onnx"
        onnx.save(model, path)

        session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
        test_x = test[features].to_numpy(dtype=np.float32)
        onnx_outputs = session.run(None, {session.get_inputs()[0].name: test_x})
        onnx_raw = find_probability(onnx_outputs)
        source_raw = estimator.predict_proba(test[features])[:, 1]
        onnx_probability = apply_platt(calibrator, onnx_raw)
        source_probability = apply_platt(calibrator, source_raw)
        raw_error = float(np.max(np.abs(onnx_raw - source_raw)))
        calibrated_error = float(np.max(np.abs(onnx_probability - source_probability)))
        records.append(
            {
                "task": task,
                "model": path.relative_to(ROOT).as_posix(),
                "features": features,
                "test_samples": len(test),
                "checker": "PASS",
                "raw_max_abs_error": raw_error,
                "calibrated_max_abs_error": calibrated_error,
                "numeric_alignment": (
                    "PASS" if max(raw_error, calibrated_error) <= 1e-5 else "FAIL"
                ),
                "production_1000_real_test_gate": ("PASS" if len(test) >= 1000 else "FAIL"),
                "platt_coefficient": float(calibrator.coef_[0, 0]),
                "platt_intercept": float(calibrator.intercept_[0]),
                "threshold": threshold,
            }
        )

    MANIFEST.write_text(
        json.dumps(
            {
                "scope": BASELINE_SCOPE,
                "product_model": False,
                "models": records,
                "disclaimer": DISCLAIMER,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (ROOT / "deploy" / "input_schema.json").write_text(
        json.dumps(
            {
                "input": "float32 feature matrix",
                "task_feature_order": {item["task"]: item["features"] for item in records},
                "missing": "NaN; training-fitted median imputation",
                "units": "docs/data/feature_dictionary.csv",
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (ROOT / "deploy" / "output_schema.json").write_text(
        json.dumps(
            {
                "onnx_output": "class label and uncalibrated probability [N,2]",
                "calibration": "apply manifest Platt coefficient/intercept to raw probability logit",
                "threshold": "task-specific Validation-selected value in model_manifest.json",
                "disclaimer": DISCLAIMER,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    lines = [
        f"# {BASELINE_SCOPE}：ONNX 对齐报告",
        "",
        "- 导出对象：泄漏受控 Logistic 部署参考基线，不一定是各任务 Validation 最优模型。",
        "- 校准：Validation 拟合 Platt 参数，参数写入 ONNX metadata 与 manifest。",
        "- Test 只用于导出后的最终数值对齐。",
        "",
        "| 任务 | Test N | checker | 最大原始误差 | 最大校准误差 | 数值对齐 | ≥1000 真实 Test 门槛 |",
        "|---|---:|---|---:|---:|---|---|",
    ]
    for item in records:
        lines.append(
            f"| {item['task']} | {item['test_samples']} | {item['checker']} | "
            f"{item['raw_max_abs_error']:.3e} | {item['calibrated_max_abs_error']:.3e} | "
            f"{item['numeric_alignment']} | {item['production_1000_real_test_gate']} |"
        )
    lines.extend(
        [
            "",
            (
                "当前两周期工程集各任务真实 Test 样本均不少于 1000，"
                "因此工程部署链路的样本数门槛通过；这不代表中国产品模型验收通过。"
            ),
            "",
            "没有 RK3568 实机，本项目未生成 `.rknn`，也未声称板端实测。",
            "",
            DISCLAIMER,
        ]
    )
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(records, ensure_ascii=False, indent=2))
    return 0 if all(item["numeric_alignment"] == "PASS" for item in records) else 1


if __name__ == "__main__":
    raise SystemExit(main())
