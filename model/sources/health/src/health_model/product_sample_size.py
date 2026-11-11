from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pandas as pd

from health_model.modeling import TASK_FEATURES
from health_model.nhanes import LABELS
from health_model.product_data import DEFAULT_CONTRACT, validate_registered_product_data

SAMPLE_SIZE_SCHEMA_VERSION = "1.0.0"
SAMPLE_SIZE_SCOPE = "商业授权中国目标人群正式产品数据 / 样本量与复杂度分析"
SAMPLE_SIZE_REPORT = "reports/product_sample_size_analysis.json"
SAMPLE_SIZE_APPROVAL = (
    "docs/compliance/data_rights_evidence/product_sample_size_approval.json"
)
SIMPLE_BASELINE_FAMILY = "simple_logistic_baseline_only"


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _blocked(errors: list[str]) -> dict[str, Any]:
    return {
        "schema_version": SAMPLE_SIZE_SCHEMA_VERSION,
        "scope": SAMPLE_SIZE_SCOPE,
        "status": "BLOCKED",
        "analysis_complete": False,
        "product_training_allowed": False,
        "contains_raw_values": False,
        "errors": errors,
    }


def _summary(frame: pd.DataFrame, split: str, task: str) -> dict[str, Any]:
    subset = frame.loc[frame["split"].astype(str).eq(split)]
    label = pd.to_numeric(subset[f"label_{task}"], errors="coerce").dropna()
    features = [feature for feature in TASK_FEATURES[task] if feature in subset]
    missingness = subset[features].isna().mean() if features and len(subset) else pd.Series(dtype=float)
    return {
        "rows": len(subset),
        "observed_outcomes": len(label),
        "positive": int(label.eq(1).sum()),
        "negative": int(label.eq(0).sum()),
        "outcome_prevalence": round(float(label.mean()), 8) if len(label) else None,
        "minority_outcome_count": int(min(label.eq(1).sum(), label.eq(0).sum())),
        "candidate_feature_count": len(features),
        "candidate_features": features,
        "feature_missingness_median": (
            round(float(missingness.median()), 8) if not missingness.empty else None
        ),
        "feature_missingness_max": (
            round(float(missingness.max()), 8) if not missingness.empty else None
        ),
        "features_over_20_percent_missing": int(missingness.gt(0.2).sum()),
    }


def analyze_registered_product_data(
    root: Path,
    manifest_path: Path,
    contract_path: Path = DEFAULT_CONTRACT,
) -> dict[str, Any]:
    """Create a deterministic aggregate profile; never infer statistical adequacy."""

    root = root.resolve()
    validation = validate_registered_product_data(root, manifest_path, contract_path)
    if validation.get("status") != "PASS":
        return _blocked(
            ["正式产品数据机器校验未通过，禁止生成样本量结论", *validation.get("errors", [])]
        )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return _blocked([f"产品数据 manifest 无法读取: {exc}"])

    bindings: list[dict[str, Any]] = []
    role_frames: dict[str, list[pd.DataFrame]] = {
        "development": [],
        "independent_validation": [],
    }
    for item in manifest["datasets"]:
        path = (root / item["path"]).resolve()
        bindings.append(
            {
                "path": item["path"],
                "role": item["role"],
                "sha256": file_sha256(path),
                "bytes": path.stat().st_size,
            }
        )
        role_frames[item["role"]].append(pd.read_csv(path))
    combined = {
        role: pd.concat(frames, ignore_index=True) for role, frames in role_frames.items()
    }
    observed_splits = {
        role: sorted(frame["split"].dropna().astype(str).unique().tolist())
        for role, frame in combined.items()
    }
    tasks: dict[str, Any] = {}
    for task in LABELS:
        tasks[task] = {
            "roles": {
                role: {
                    "splits": {
                        split: _summary(frame, split, task)
                        for split in observed_splits[role]
                    }
                }
                for role, frame in combined.items()
            }
        }

    return {
        "schema_version": SAMPLE_SIZE_SCHEMA_VERSION,
        "scope": SAMPLE_SIZE_SCOPE,
        "status": "ANALYSIS_COMPLETE_REQUIRES_APPROVAL",
        "analysis_complete": True,
        "product_training_allowed": False,
        "contains_raw_values": False,
        "product_data_manifest": manifest_path.relative_to(root).as_posix(),
        "product_data_manifest_sha256": file_sha256(manifest_path),
        "dataset_bindings": bindings,
        "tasks": tasks,
        "methodology": {
            "purpose": "aggregate observed counts and missingness before a human-approved sample-size decision",
            "automatic_adequacy_decision": False,
            "rule_of_thumb_only": False,
            "development_reference": "https://www.bmj.com/content/368/bmj.m441",
            "calculation_reference": "https://CRAN.R-project.org/package=pmsampsize",
        },
        "required_human_inputs": [
            "candidate_parameter_count_after_encoding",
            "target_population_outcome_prevalence",
            "anticipated_model_performance_or_cox_snell_r2",
            "shrinkage_and_calibration_precision_targets",
            "subgroup_and_independent_validation_precision_targets",
        ],
        "errors": [],
    }


def _read_json(path: Path, label: str, errors: list[str]) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"{label} 无法读取: {exc}")
        return {}
    if not isinstance(payload, dict):
        errors.append(f"{label} 必须为 JSON 对象")
        return {}
    return payload


def verify_product_sample_size_gate(
    root: Path,
    manifest_path: Path,
    report_path: Path,
    approval_path: Path,
    contract_path: Path = DEFAULT_CONTRACT,
) -> dict[str, Any]:
    """Bind live aggregate counts to a named human decision before formal training."""

    root = root.resolve()
    errors: list[str] = []
    live = analyze_registered_product_data(root, manifest_path, contract_path)
    if live.get("status") != "ANALYSIS_COMPLETE_REQUIRES_APPROVAL":
        return _blocked(live.get("errors", ["正式样本量分析无法重算"]))
    report_path = report_path.resolve()
    approval_path = approval_path.resolve()
    allowed_evidence = (root / "docs" / "compliance" / "data_rights_evidence").resolve()
    if report_path != (root / SAMPLE_SIZE_REPORT).resolve() or not report_path.is_file():
        errors.append("缺少标准正式样本量分析 JSON")
    if (
        approval_path != (root / SAMPLE_SIZE_APPROVAL).resolve()
        or allowed_evidence not in approval_path.parents
        or not approval_path.is_file()
    ):
        errors.append("缺少标准正式样本量具名批准")
    if errors:
        return _blocked(errors)

    report = _read_json(report_path, "正式样本量分析", errors)
    approval = _read_json(approval_path, "正式样本量批准", errors)
    if report != live:
        errors.append("正式样本量分析与当前数据实时重算结果不一致")
    expected_approval = {
        "schema_version": SAMPLE_SIZE_SCHEMA_VERSION,
        "scope": SAMPLE_SIZE_SCOPE,
        "status": "PASS",
        "approved": True,
        "analysis_report": SAMPLE_SIZE_REPORT,
        "analysis_report_sha256": file_sha256(report_path),
        "product_data_manifest": manifest_path.relative_to(root).as_posix(),
        "product_data_manifest_sha256": file_sha256(manifest_path),
        "allowed_model_family": SIMPLE_BASELINE_FAMILY,
        "methodology_reviewed": True,
        "no_fabricated_data_or_assumptions": True,
    }
    for field, expected in expected_approval.items():
        if approval.get(field) != expected:
            errors.append(f"正式样本量批准字段不匹配: {field}")
    for field in ["signed_by", "role", "signed_at", "approval_id"]:
        if not approval.get(field):
            errors.append(f"正式样本量批准缺少签署字段: {field}")

    approved_tasks = approval.get("tasks")
    if not isinstance(approved_tasks, dict) or set(approved_tasks) != set(LABELS):
        errors.append("正式样本量批准必须逐项覆盖四任务")
        approved_tasks = {}
    for task in LABELS:
        decision = approved_tasks.get(task)
        if not isinstance(decision, dict):
            continue
        if decision.get("decision") != "PROCEED_SIMPLE_BASELINE":
            errors.append(f"{task}: 样本量决定不允许启动简单基线")
        if not decision.get("methodology") or not decision.get("rationale"):
            errors.append(f"{task}: 样本量方法或理由缺失")
        maximum_parameters = decision.get("maximum_candidate_parameters")
        if (
            isinstance(maximum_parameters, bool)
            or not isinstance(maximum_parameters, int)
            or maximum_parameters < 1
        ):
            errors.append(f"{task}: maximum_candidate_parameters 必须为正整数")
            continue
        observed_summaries: dict[str, dict[str, Any]] = {}
        for role, role_item in live["tasks"][task]["roles"].items():
            for split, summary in role_item["splits"].items():
                observed_summaries[f"{role}/{split}"] = summary
                if summary["candidate_feature_count"] > maximum_parameters:
                    errors.append(f"{task}: 候选特征数超过批准的参数复杂度上限")
        minima = decision.get("minimum_counts")
        if not isinstance(minima, dict) or set(minima) != set(observed_summaries):
            errors.append(f"{task}: minimum_counts 未覆盖全部实际分区")
            continue
        for split, observed in observed_summaries.items():
            requirements = minima.get(split)
            if not isinstance(requirements, dict):
                errors.append(f"{task}: {split} 最低计数结构非法")
                continue
            for field in ["observed_outcomes", "positive", "negative"]:
                minimum = requirements.get(field)
                if isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 1:
                    errors.append(f"{task}: {split}/{field} 最低值必须为正整数")
                elif observed[field] < minimum:
                    errors.append(
                        f"{task}: {split}/{field}={observed[field]} 低于批准最低值 {minimum}"
                    )

    return {
        "schema_version": SAMPLE_SIZE_SCHEMA_VERSION,
        "scope": SAMPLE_SIZE_SCOPE,
        "status": "PASS" if not errors else "BLOCKED",
        "analysis_complete": not errors,
        "product_training_allowed": not errors,
        "analysis_report": SAMPLE_SIZE_REPORT,
        "analysis_report_sha256": file_sha256(report_path),
        "approval": SAMPLE_SIZE_APPROVAL,
        "approval_sha256": file_sha256(approval_path),
        "errors": errors,
    }


def render_markdown(analysis: dict[str, Any]) -> str:
    lines = [
        "# 正式产品数据样本量与复杂度分析",
        "",
        f"- 状态：`{analysis['status']}`",
        "- 自动充分性结论：否；必须由具名统计/医学责任人批准。",
        "- 原始人物标识或健康值：未写入本报告。",
        "",
        "| 任务 | 角色/分区 | 有效标签 | 阳性 | 阴性 | 候选特征 | 最大缺失率 |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for task, task_item in analysis["tasks"].items():
        for role, role_item in task_item["roles"].items():
            for split, summary in role_item["splits"].items():
                missing = summary["feature_missingness_max"]
                missing_text = "NA" if missing is None else f"{missing:.2%}"
                lines.append(
                    f"| {task} | {role}/{split} | {summary['observed_outcomes']} | "
                    f"{summary['positive']} | {summary['negative']} | "
                    f"{summary['candidate_feature_count']} | {missing_text} |"
                )
    lines.extend(
        [
            "",
            "本报告只提供当前真实数据的聚合计数与缺失概况，不使用固定 EPV 规则自动宣称样本充分。",
            "正式训练还必须绑定具名批准、预期模型性能、参数自由度、校准精度、亚组和独立验证精度目标。",
            "样本不足时应降低复杂度、减少特征/任务或继续采集，不得用合成复制补足医学性能。",
        ]
    )
    return "\n".join(lines) + "\n"
