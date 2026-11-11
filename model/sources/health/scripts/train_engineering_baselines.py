from __future__ import annotations

import json
from pathlib import Path

import joblib
import pandas as pd
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

from health_model import BASELINE_SCOPE, DISCLAIMER
from health_model.modeling import (
    TASK_FEATURES,
    ModelBundle,
    apply_platt,
    binary_metrics,
    bootstrap_intervals,
    build_candidates,
    fit_platt,
    permutation_explanation,
    select_threshold,
    subgroup_metrics,
)
from health_model.nhanes import LABELS

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "processed" / "nhanes_2015_2018_engineering.csv"
CHECKPOINTS = ROOT / "checkpoints" / "engineering_baselines"
PREDICTIONS = ROOT / "predictions" / "engineering_test_predictions.csv"
DETAILS = ROOT / "reports" / "engineering_baseline_metrics.json"
REPORT = ROOT / "reports" / "engineering_baseline_report.md"


def main() -> int:
    data = pd.read_csv(DATA)
    CHECKPOINTS.mkdir(parents=True, exist_ok=True)
    all_results: dict[str, dict] = {}
    predictions = []

    for task in LABELS:
        label = f"label_{task}"
        features = TASK_FEATURES[task]
        subsets = {
            name: data.loc[data["split"].eq(name) & data[label].notna()].copy()
            for name in ["train", "validation", "test"]
        }
        train, validation, test = (
            subsets["train"],
            subsets["validation"],
            subsets["test"],
        )
        validation_results: dict[str, dict] = {}
        fitted = {}
        for model_name, estimator in build_candidates().items():
            estimator.fit(train[features], train[label].astype(int))
            probability = estimator.predict_proba(validation[features])[:, 1]
            validation_results[model_name] = {
                "roc_auc": float(roc_auc_score(validation[label], probability)),
                "pr_auc": float(average_precision_score(validation[label], probability)),
                "brier": float(brier_score_loss(validation[label], probability)),
            }
            fitted[model_name] = estimator

        selected_name = max(
            validation_results,
            key=lambda name: (
                validation_results[name]["roc_auc"],
                -validation_results[name]["brier"],
            ),
        )
        selected = fitted[selected_name]
        validation_raw = selected.predict_proba(validation[features])[:, 1]
        calibrator = fit_platt(validation_raw, validation[label].astype(int).to_numpy())
        validation_calibrated = apply_platt(calibrator, validation_raw)
        threshold = select_threshold(
            validation[label].astype(int).to_numpy(), validation_calibrated
        )
        bundle = ModelBundle(
            task=task,
            features=features,
            estimator=selected,
            calibrator=calibrator,
            threshold=threshold,
        )
        joblib.dump(bundle, CHECKPOINTS / f"{task}.joblib")

        test_y = test[label].astype(int).to_numpy()
        test_probability = bundle.predict_proba(test)
        metrics = binary_metrics(test_y, test_probability, threshold)
        intervals = bootstrap_intervals(test_y, test_probability, threshold)
        subgroups = subgroup_metrics(test[features], test_y, test_probability, threshold)
        importance = permutation_explanation(
            selected,
            validation[features],
            validation[label].astype(int).to_numpy(),
        )
        all_results[task] = {
            "scope": BASELINE_SCOPE,
            "features": features,
            "excluded_label_defining_features": sorted(
                {"sbp", "dbp", "glucose", "hba1c"} - set(features)
            ),
            "validation_candidates": validation_results,
            "selected_model": selected_name,
            "validation_calibration_brier": float(
                brier_score_loss(validation[label], validation_calibrated)
            ),
            "test_metrics": metrics,
            "test_95ci_bootstrap_1000": intervals,
            "subgroups": subgroups,
            "permutation_importance": importance,
        }
        predictions.append(
            pd.DataFrame(
                {
                    "person_key": test["person_key"],
                    "cycle": test["cycle"],
                    "SEQN": test["SEQN"].astype(int),
                    "task": task,
                    "y_true": test_y,
                    "probability": test_probability,
                    "threshold": threshold,
                    "prediction": (test_probability >= threshold).astype(int),
                    "model": selected_name,
                    "scope": BASELINE_SCOPE,
                }
            )
        )
        print(f"{task}: selected={selected_name}, test_roc_auc={metrics['roc_auc']:.4f}")

    DETAILS.write_text(
        json.dumps(all_results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    pd.concat(predictions, ignore_index=True).to_csv(PREDICTIONS, index=False)

    lines = [
        f"# {BASELINE_SCOPE}：工程基线报告",
        "",
        "## 关键边界",
        "",
        "- 数据：CDC/NCHS NHANES 2015-2016 与 2017-2018，美国成年人。",
        "- 目的：验证数据、训练、校准、解释、API 和 ONNX 工程链路。",
        "- 不是中国目标人群最终模型，不构成产品性能或临床有效性证据。",
        "- HT 模型排除直接定义标签的 SBP/DBP；DM 模型排除 glucose/HbA1c，避免循环泄漏。",
        "- Heart/Stroke 标签来自自报医生诊断，置信度低。",
        "- 阈值、Platt 校准和模型选择只使用 Validation；Test 只用于最终工程评估。",
        "",
        "## Test 工程指标",
        "",
        "| 任务 | 选择模型 | N | 阳性 | ROC-AUC (95% CI) | PR-AUC | F1 | Brier | ECE |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for task, result in all_results.items():
        metrics = result["test_metrics"]
        ci = result["test_95ci_bootstrap_1000"]["roc_auc"]
        lines.append(
            f"| {task} | {result['selected_model']} | {metrics['n']} | {metrics['positive']} | "
            f"{metrics['roc_auc']:.4f} ({ci[0]:.4f}–{ci[1]:.4f}) | "
            f"{metrics['pr_auc']:.4f} | {metrics['f1']:.4f} | "
            f"{metrics['brier']:.4f} | {metrics['ece']:.4f} |"
        )
    lines.extend(
        [
            "",
            (
                "完整候选模型、95% bootstrap CI、亚组和置换重要性见 "
                "`reports/engineering_baseline_metrics.json`。"
            ),
            "",
            "医学规则用于透明构造工程标签，不以标签自身作为预测器打分；Grade 在无专家标签时只保留规则版。",
            "",
            "该结果仅用于工程验证，不代表中国目标人群上线性能。",
            "",
            DISCLAIMER,
        ]
    )
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
