from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

DEFAULT_CONTRACT = (
    Path(__file__).resolve().parents[2] / "configs" / "formal_model_selection_contract.json"
)
SELECTION_SCOPE = "商业授权中国目标人群正式模型选择 / 候选阶段 / 非最终产品模型"
POLICY_NUMERIC_FIELDS = {
    "minimum_paired_improvement_lower_bound",
    "minimum_brier_reduction",
    "minimum_ece_reduction",
    "maximum_sensitivity_drop",
    "maximum_specificity_drop",
    "maximum_subgroup_sensitivity_drop",
    "maximum_missingness_roc_auc_drop",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _blocked(reason: str, errors: list[str]) -> dict[str, Any]:
    return {
        "status": "BLOCKED",
        "formal_model_selection_complete": False,
        "product_model_complete": False,
        "reason": reason,
        "errors": errors,
    }


def _read_json(path: Path, name: str, errors: list[str]) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"{name} 无法读取: {exc}")
        return {}


def _finite_unit(value: Any) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(float(value))
        and 0 <= value <= 1
    )


def _validate_metrics(
    metrics: Any,
    required: set[str],
    location: str,
    errors: list[str],
) -> None:
    if not isinstance(metrics, dict):
        errors.append(f"{location}: metrics 缺失")
        return
    missing = sorted(required - set(metrics))
    if missing:
        errors.append(f"{location}: metrics 缺少 {missing}")
    probability_metrics = required - {"n", "positive"}
    for name in probability_metrics.intersection(metrics):
        if not _finite_unit(metrics[name]):
            errors.append(f"{location}: {name} 必须是 0..1 的有限数")
    n = metrics.get("n")
    positive = metrics.get("positive")
    if not isinstance(n, int) or not isinstance(positive, int) or not 0 < positive < n:
        errors.append(f"{location}: n/positive 必须证明同时存在正类和负类")


def _validate_policy(
    policy: Any,
    primary_allowed: set[str],
    task: str,
    errors: list[str],
) -> dict[str, Any]:
    if not isinstance(policy, dict):
        errors.append(f"{task}: 缺少已批准决策策略")
        return {}
    if policy.get("primary_metric") not in primary_allowed:
        errors.append(f"{task}: primary_metric 未批准")
    for field in POLICY_NUMERIC_FIELDS:
        if not _finite_unit(policy.get(field)):
            errors.append(f"{task}: 策略 {field} 必须是 0..1 的有限数")
    return policy


def validate_model_selection_approval(
    approval_path: Path,
    contract_path: Path = DEFAULT_CONTRACT,
) -> dict[str, Any]:
    errors: list[str] = []
    contract = _read_json(contract_path, "正式选模合同", errors)
    approval = _read_json(approval_path, "正式选模批准", errors)
    if errors:
        return {"status": "BLOCKED", "errors": errors, "approval": {}}
    if approval.get("schema_version") != contract.get("schema_version") or approval.get(
        "scope"
    ) != contract.get("scope"):
        errors.append("正式选模批准 schema/scope 不匹配")
    if approval.get("approved") is not True:
        errors.append("正式选模策略尚未经批准")
    if approval.get("no_fabricated_data_authorization_or_metrics") is not True:
        errors.append("正式选模批准未签署无伪造声明")
    for field in ["signed_by", "role", "signed_at", "approval_id"]:
        if not approval.get(field):
            errors.append(f"正式选模批准缺少字段: {field}")
    allowed = set(contract.get("allowed_phases", []))
    permitted = approval.get("permitted_phases")
    if (
        not isinstance(permitted, list)
        or not set(permitted).issubset(allowed)
        or "BASELINE" not in permitted
    ):
        errors.append("批准的实验阶段不合法或缺少 BASELINE")
    policies = approval.get("task_policies")
    required_tasks = set(contract.get("required_tasks", []))
    if not isinstance(policies, dict) or set(policies) != required_tasks:
        errors.append("正式选模批准策略任务集合不完整")
        policies = {}
    for task in contract.get("required_tasks", []):
        _validate_policy(
            policies.get(task),
            set(contract.get("primary_metrics_allowed", [])),
            task,
            errors,
        )
    return {
        "status": "PASS" if not errors else "BLOCKED",
        "errors": errors,
        "approval": approval if not errors else {},
        "approval_sha256": _sha256(approval_path) if not errors else None,
    }


def _validate_task_artifacts(
    root: Path,
    artifacts: Any,
    contract: dict[str, Any],
    task: str,
    seen_paths: set[str],
    errors: list[str],
) -> None:
    if not isinstance(artifacts, list):
        errors.append(f"{task}: artifacts 必须为列表")
        return
    roles: set[str] = set()
    for item in artifacts:
        if not isinstance(item, dict):
            errors.append(f"{task}: artifact 条目类型错误")
            continue
        role = item.get("role")
        relative = str(item.get("path", ""))
        normalized = relative.replace("\\", "/").casefold()
        if role in roles:
            errors.append(f"{task}: artifact role 重复 {role}")
        roles.add(role)
        if normalized in seen_paths:
            errors.append(f"{task}: artifact 路径与其他任务复用 {relative}")
        seen_paths.add(normalized)
        if item.get("scope") != SELECTION_SCOPE or item.get("selection_evidence") is not True:
            errors.append(f"{task}: artifact scope/selection_evidence 错误 {relative}")
        if item.get("product_evidence") is not False:
            errors.append(f"{task}: 选模候选 artifact 必须明确 product_evidence=false")
        markers = contract["forbidden_artifact_path_markers"]
        if any(marker.casefold() in normalized for marker in markers):
            errors.append(f"{task}: artifact 来自被排除范围 {relative}")
        path = (root / relative).resolve()
        if not relative or root.resolve() not in path.parents or not path.is_file():
            errors.append(f"{task}: artifact 不存在或越界 {relative}")
        elif _sha256(path) != item.get("sha256"):
            errors.append(f"{task}: artifact SHA256 不匹配 {relative}")
    missing = sorted(set(contract["required_task_artifact_roles"]) - roles)
    if missing:
        errors.append(f"{task}: artifact roles 缺少 {missing}")


def validate_formal_model_selection(
    root: Path,
    candidate_validation: dict[str, Any],
    report_path: Path,
    approval_path: Path,
    contract_path: Path = DEFAULT_CONTRACT,
) -> dict[str, Any]:
    if (
        candidate_validation.get("status") != "PASS"
        or candidate_validation.get("candidate_verified") is not True
        or candidate_validation.get("candidate_ready_for_formal_selection") is not True
        or candidate_validation.get("product_data_gate_rechecked") is not True
    ):
        return _blocked(
            "正式简单基线候选完整性和产品数据门禁尚未通过",
            list(candidate_validation.get("errors", [])),
        )

    errors: list[str] = []
    contract = _read_json(contract_path, "正式选模合同", errors)
    report = _read_json(report_path, "正式选模报告", errors)
    approval = _read_json(approval_path, "正式选模批准", errors)
    if errors:
        return _blocked("正式选模合同、报告或批准材料缺失", errors)

    schema = contract.get("schema_version")
    for name, payload in [("报告", report), ("批准", approval)]:
        if payload.get("schema_version") != schema or payload.get("scope") != contract.get("scope"):
            errors.append(f"正式选模{name} schema/scope 不匹配")
    if approval.get("approved") is not True:
        errors.append("正式选模策略尚未经批准")
    if approval.get("no_fabricated_data_authorization_or_metrics") is not True:
        errors.append("正式选模批准未签署无伪造声明")
    for field in ["signed_by", "role", "signed_at", "approval_id"]:
        if not approval.get(field):
            errors.append(f"正式选模批准缺少字段: {field}")

    allowed_phases = set(contract["allowed_phases"])
    permitted_phases = approval.get("permitted_phases")
    if (
        not isinstance(permitted_phases, list)
        or not set(permitted_phases).issubset(allowed_phases)
        or "BASELINE" not in permitted_phases
    ):
        errors.append("批准的实验阶段不合法或缺少 BASELINE")
        permitted_phases = []

    if report.get("status") != "PASS":
        errors.append("正式选模报告状态不是 PASS")
    if report.get("formal_model_selection_complete") is not True:
        errors.append("正式选模报告未明确 formal_model_selection_complete=true")
    if report.get("product_model_complete") is not False:
        errors.append("正式选模阶段必须保持 product_model_complete=false")
    if report.get("candidate_manifest") != candidate_validation.get("manifest"):
        errors.append("正式选模报告未绑定已复验的简单基线候选")
    if not candidate_validation.get("manifest_sha256") or report.get(
        "candidate_manifest_sha256"
    ) != candidate_validation.get("manifest_sha256"):
        errors.append("正式选模报告未绑定已复验候选 manifest 的 SHA256")
    if report.get("approval_sha256") != _sha256(approval_path):
        errors.append("正式选模报告绑定的批准文件 SHA256 不匹配")
    for check in contract["required_checks"]:
        if report.get("checks", {}).get(check) is not True:
            errors.append(f"正式选模检查未通过: {check}")

    tasks = report.get("tasks")
    policies = approval.get("task_policies")
    required_tasks = set(contract["required_tasks"])
    if not isinstance(tasks, dict) or set(tasks) != required_tasks:
        errors.append("正式选模报告任务集合不完整")
        tasks = {}
    if not isinstance(policies, dict) or set(policies) != required_tasks:
        errors.append("正式选模批准策略任务集合不完整")
        policies = {}

    required_metrics = set(contract["required_metrics"])
    independent_splits = candidate_validation.get("independent_validation_splits", [])
    if not independent_splits:
        errors.append("候选复验未提供独立验证分区")
    candidate_baselines = candidate_validation.get("baseline_metrics")
    if not isinstance(candidate_baselines, dict) or set(candidate_baselines) != required_tasks:
        errors.append("候选复验未提供完整的四任务基线评估快照")
        candidate_baselines = {}
    seen_paths: set[str] = set()
    selected_models: dict[str, str] = {}
    selected_checkpoints: dict[str, dict[str, Any]] = {}
    for task in contract["required_tasks"]:
        item = tasks.get(task)
        if not isinstance(item, dict):
            continue
        policy = _validate_policy(
            policies.get(task), set(contract["primary_metrics_allowed"]), task, errors
        )
        phase = item.get("selected_phase")
        simple = item.get("selected_is_simple_baseline") is True
        if phase not in permitted_phases:
            errors.append(f"{task}: selected_phase 未获批准")
        if simple and (phase != "BASELINE" or item.get("selected_model_id") != "simple_baseline"):
            errors.append(f"{task}: 简单基线选择声明不一致")
        if not simple and phase == "BASELINE":
            errors.append(f"{task}: 复杂模型不能声明 BASELINE")
        if phase == "P7" and (
            approval.get("real_wearable_data_available") is not True
            or item.get("real_wearable_data_used") is not True
        ):
            errors.append(f"{task}: P7 缺少真实穿戴数据批准和证据")
        if phase == "P8" and item.get("ablation_supports_retention") is not True:
            errors.append(f"{task}: P8 缺少消融保留证据")

        baseline = item.get("baseline", {})
        selected = item.get("selected", {})
        if not isinstance(baseline, dict):
            errors.append(f"{task}: baseline 结构错误")
            baseline = {}
        if not isinstance(selected, dict):
            errors.append(f"{task}: selected 结构错误")
            selected = {}
        if baseline != candidate_baselines.get(task):
            errors.append(f"{task}: 报告中的简单基线指标与已复验候选快照不一致")
        baseline_dev = baseline.get("development_test")
        selected_dev = selected.get("development_test")
        _validate_metrics(baseline_dev, required_metrics, f"{task}.baseline.dev", errors)
        _validate_metrics(selected_dev, required_metrics, f"{task}.selected.dev", errors)
        baseline_independent = baseline.get("independent_validation")
        selected_independent = selected.get("independent_validation")
        if (
            not isinstance(baseline_independent, dict)
            or not isinstance(selected_independent, dict)
            or set(baseline_independent) != set(independent_splits)
            or set(selected_independent) != set(independent_splits)
        ):
            errors.append(f"{task}: 独立验证指标与候选分区不一致")
            baseline_independent = {}
            selected_independent = {}
        for split_name in independent_splits:
            _validate_metrics(
                baseline_independent.get(split_name),
                required_metrics,
                f"{task}.baseline.{split_name}",
                errors,
            )
            _validate_metrics(
                selected_independent.get(split_name),
                required_metrics,
                f"{task}.selected.{split_name}",
                errors,
            )

        evaluations = {
            "development_test": (baseline_dev, selected_dev),
            **{
                split_name: (
                    baseline_independent.get(split_name),
                    selected_independent.get(split_name),
                )
                for split_name in independent_splits
            },
        }
        intervals = item.get("paired_primary_metric_improvement_95ci_1000", {})
        primary = policy.get("primary_metric")
        for split_name, (base_metrics, selected_metrics) in evaluations.items():
            if not isinstance(base_metrics, dict) or not isinstance(selected_metrics, dict):
                continue
            if simple:
                if selected_metrics != base_metrics:
                    errors.append(f"{task}.{split_name}: 选择简单基线时指标必须与基线一致")
                continue
            interval = intervals.get(split_name) if isinstance(intervals, dict) else None
            if (
                not isinstance(interval, list)
                or len(interval) != 2
                or not all(isinstance(value, (int, float)) for value in interval)
                or not all(math.isfinite(float(value)) for value in interval)
                or interval[0] > interval[1]
            ):
                errors.append(f"{task}.{split_name}: 配对1000次 bootstrap 改善区间非法")
            elif primary in base_metrics and primary in selected_metrics:
                point = selected_metrics[primary] - base_metrics[primary]
                minimum = policy.get("minimum_paired_improvement_lower_bound")
                if minimum == 0:
                    errors.append(f"{task}: 复杂模型的显著改善批准阈值必须大于0")
                if interval[0] < minimum or not interval[0] <= point <= interval[1]:
                    errors.append(f"{task}.{split_name}: 复杂模型未达到已批准的显著改善门槛")
            if base_metrics.get("brier", 0) - selected_metrics.get("brier", 1) < policy.get(
                "minimum_brier_reduction", 1
            ):
                errors.append(f"{task}.{split_name}: Brier 未达到已批准改善")
            if base_metrics.get("ece", 0) - selected_metrics.get("ece", 1) < policy.get(
                "minimum_ece_reduction", 1
            ):
                errors.append(f"{task}.{split_name}: ECE 未达到已批准改善")
            if base_metrics.get("sensitivity", 1) - selected_metrics.get(
                "sensitivity", 0
            ) > policy.get("maximum_sensitivity_drop", -1):
                errors.append(f"{task}.{split_name}: sensitivity 退化超限")
            if base_metrics.get("specificity", 1) - selected_metrics.get(
                "specificity", 0
            ) > policy.get("maximum_specificity_drop", -1):
                errors.append(f"{task}.{split_name}: specificity 退化超限")

        if not simple and (
            policy.get("minimum_brier_reduction") == 0 or policy.get("minimum_ece_reduction") == 0
        ):
            errors.append(f"{task}: 复杂模型的校准改善批准阈值必须大于0")
        subgroup_drop = item.get("subgroup_max_sensitivity_drop")
        missingness_drop = item.get("missingness_max_roc_auc_drop")
        if not _finite_unit(subgroup_drop) or subgroup_drop > policy.get(
            "maximum_subgroup_sensitivity_drop", -1
        ):
            errors.append(f"{task}: 亚组 sensitivity 退化超限或无效")
        if not _finite_unit(missingness_drop) or missingness_drop > policy.get(
            "maximum_missingness_roc_auc_drop", -1
        ):
            errors.append(f"{task}: 缺失场景 ROC-AUC 退化超限或无效")
        for flag in [
            "explainability_review_pass",
            "ood_rejection_review_pass",
            "onnx_feasible",
            "complexity_justified",
        ]:
            if item.get(flag) is not True:
                errors.append(f"{task}: {flag} 未通过")
        if item.get("test_set_used_for_tuning") is not False:
            errors.append(f"{task}: Test 被用于调参或声明不清")
        _validate_task_artifacts(root, item.get("artifacts"), contract, task, seen_paths, errors)
        if item.get("selected_model_id"):
            selected_models[task] = str(item["selected_model_id"])
        artifacts = item.get("artifacts")
        if isinstance(artifacts, list):
            checkpoint_items = [
                artifact
                for artifact in artifacts
                if isinstance(artifact, dict) and artifact.get("role") == "model_checkpoint"
            ]
            if len(checkpoint_items) == 1:
                selected_checkpoints[task] = {
                    "model_id": str(item.get("selected_model_id", "")),
                    "path": checkpoint_items[0].get("path"),
                    "sha256": checkpoint_items[0].get("sha256"),
                }

    attestation = report.get("selection_attestation", {})
    if attestation.get("approved") is not True:
        errors.append("正式选模结果尚未由责任人批准")
    if attestation.get("no_fabricated_data_or_evidence") is not True:
        errors.append("正式选模结果未签署无伪造声明")
    for field in ["signed_by", "role", "signed_at", "approval_id"]:
        if not attestation.get(field):
            errors.append(f"正式选模签署缺少字段: {field}")

    if errors:
        return _blocked("正式模型选择证据或批准未通过", errors)
    return {
        "status": "PASS",
        "formal_model_selection_complete": True,
        "product_model_complete": False,
        "reason": "正式选模完成；仍需独立产品验证、解释、ONNX、API及最终验收",
        "scope": SELECTION_SCOPE,
        "selection_report": report_path.relative_to(root).as_posix(),
        "selection_report_sha256": _sha256(report_path),
        "selection_approval": approval_path.relative_to(root).as_posix(),
        "selection_approval_sha256": _sha256(approval_path),
        "candidate_manifest": candidate_validation.get("manifest"),
        "candidate_manifest_sha256": candidate_validation.get("manifest_sha256"),
        "independent_validation_splits": candidate_validation.get(
            "independent_validation_splits", []
        ),
        "selected_models": selected_models,
        "selected_checkpoints": selected_checkpoints,
        "errors": [],
    }
