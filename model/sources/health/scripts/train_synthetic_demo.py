from __future__ import annotations

import hashlib
import json
from pathlib import Path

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
    fit_platt,
    select_threshold,
)
from health_model.nhanes import LABELS
from health_model.synthetic_demo import (
    DATA_ORIGIN,
    DEMO_DISCLAIMER,
    DEMO_SCOPE,
    MODEL_VERSION,
    POPULATION_PROFILE,
    write_json,
)

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "synthetic_demo" / "synthetic_health_demo.csv"
CHECKPOINTS = ROOT / "checkpoints" / "synthetic_demo"
MANIFEST = ROOT / "deploy" / "demo" / "model_manifest.json"
REPORT_JSON = ROOT / "reports" / "synthetic_demo_report.json"
REPORT_MD = ROOT / "reports" / "synthetic_demo_report.md"


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require_two_classes(frame: pd.DataFrame, label: str, split: str) -> None:
    if frame[label].nunique() != 2:
        raise ValueError(f"{label} 的 {split} 分区没有同时包含正负样本，拒绝训练 Demo")


def main() -> int:
    data = pd.read_csv(DATA)
    if (
        not data["synthetic_demo_only"].eq(True).all()
        or not data["data_origin"].eq(DATA_ORIGIN).all()
        or not data["population_profile"].eq(POPULATION_PROFILE).all()
        or not data["person_key"].str.startswith("SYNTH-CN-DEMO-").all()
    ):
        raise ValueError("拒绝训练：输入不是明确标记的合成 Demo 数据")

    CHECKPOINTS.mkdir(parents=True, exist_ok=True)
    records = {}
    models = []
    for task in LABELS:
        label = f"label_{task}"
        features = TASK_FEATURES[task]
        train = data.loc[data["split"].eq("train")]
        validation = data.loc[data["split"].eq("validation")]
        test = data.loc[data["split"].eq("test")]
        for split_name, split_frame in [
            ("train", train),
            ("validation", validation),
            ("test", test),
        ]:
            require_two_classes(split_frame, label, split_name)

        estimator = Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median", add_indicator=True)),
                ("scaler", StandardScaler()),
                (
                    "model",
                    LogisticRegression(
                        max_iter=2000,
                        class_weight="balanced",
                        random_state=20260803,
                    ),
                ),
            ]
        )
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
            version=MODEL_VERSION,
        )
        checkpoint = CHECKPOINTS / f"{task}.joblib"
        joblib.dump(bundle, checkpoint)

        test_raw = estimator.predict_proba(test[features])[:, 1]
        test_probability = apply_platt(calibrator, test_raw)
        metrics = binary_metrics(
            test[label].astype(int).to_numpy(),
            test_probability,
            threshold,
        )
        records[task] = {
            "scope": DEMO_SCOPE,
            "not_product_metric": True,
            "synthetic_test_metrics": metrics,
            "checkpoint": checkpoint.relative_to(ROOT).as_posix(),
            "checkpoint_sha256": file_sha256(checkpoint),
        }
        models.append(
            {
                "task": task,
                "checkpoint": checkpoint.relative_to(ROOT).as_posix(),
                "sha256": file_sha256(checkpoint),
                "version": bundle.version,
            }
        )

    manifest = {
        "scope": DEMO_SCOPE,
        "population_profile": POPULATION_PROFILE,
        "product_model": False,
        "synthetic_data": True,
        "eligible_for_product_training": False,
        "models": models,
        "disclaimer": DEMO_DISCLAIMER,
    }
    write_json(MANIFEST, manifest)
    write_json(REPORT_JSON, records)

    lines = [
        "# AI 合成健康数据软件 Demo",
        "",
        f"- scope：`{DEMO_SCOPE}`",
        "- 数据、标签和关系均由固定程序规则模拟，不对应任何真实个人。",
        "- 部分边际分布受公开中国人群汇总统计约束，但没有拟合真实个体联合分布。",
        "- 下表指标只证明 Demo 管线可运行，不是中国人群或产品性能。",
        "",
        "| 任务 | 合成 Test N | 合成 ROC-AUC | 合成 PR-AUC | 用途 |",
        "|---|---:|---:|---:|---|",
    ]
    for task, record in records.items():
        metric = record["synthetic_test_metrics"]
        lines.append(
            f"| {task} | {metric['n']} | {metric['roc_auc']:.4f} | "
            f"{metric['pr_auc']:.4f} | 软件演示，不是产品指标 |"
        )
    lines.extend(["", DEMO_DISCLAIMER])
    REPORT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
