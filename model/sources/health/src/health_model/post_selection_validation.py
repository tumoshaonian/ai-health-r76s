"""Fail-closed gate for validation evidence after formal model selection."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

from health_model.product_api_smoke import verify_product_candidate_api_smoke
from health_model.product_onnx import verify_product_onnx_candidate

DEFAULT_CONTRACT = (
    Path(__file__).resolve().parents[2] / "configs" / "post_selection_validation_contract.json"
)
VALIDATION_SCOPE = "商业授权中国目标人群正式模型 / 上线前验证候选 / 非最终上线批准"
LOWER_BOUND_POLICY = {
    "roc_auc": "minimum_roc_auc_lower_ci",
    "pr_auc": "minimum_pr_auc_lower_ci",
    "sensitivity": "minimum_sensitivity_lower_ci",
    "specificity": "minimum_specificity_lower_ci",
}
UPPER_BOUND_POLICY = {
    "brier": "maximum_brier_upper_ci",
    "ece": "maximum_ece_upper_ci",
}
UNIT_POLICY_FIELDS = (
    set(LOWER_BOUND_POLICY.values())
    | set(UPPER_BOUND_POLICY.values())
    | {
        "maximum_subgroup_sensitivity_drop",
        "maximum_missingness_roc_auc_drop",
        "minimum_ood_rejection_rate",
        "maximum_ood_false_accept_rate",
        "maximum_onnx_abs_error",
    }
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _blocked(reason: str, errors: list[str]) -> dict[str, Any]:
    return {
        "status": "BLOCKED",
        "post_selection_validation_complete": False,
        "product_model_complete": False,
        "reason": reason,
        "errors": errors,
    }


def _read_json(path: Path, label: str, errors: list[str]) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"{label} 无法读取: {exc}")
        return {}


def _unit(value: Any) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(float(value))
        and 0 <= float(value) <= 1
    )


def _validate_policy(policy: Any, task: str, errors: list[str]) -> dict[str, Any]:
    if not isinstance(policy, dict):
        errors.append(f"{task}: 缺少已批准的验证阈值")
        return {}
    for field in UNIT_POLICY_FIELDS:
        if not _unit(policy.get(field)):
            errors.append(f"{task}: 批准阈值 {field} 必须是 0..1 的有限数")
    samples = policy.get("minimum_onnx_alignment_samples")
    if not isinstance(samples, int) or isinstance(samples, bool) or samples < 1000:
        errors.append(f"{task}: minimum_onnx_alignment_samples 必须至少为 1000")
    return policy


def _validate_metrics(
    payload: Any,
    required: set[str],
    location: str,
    errors: list[str],
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        errors.append(f"{location}: metrics 缺失")
        return {}
    missing = sorted(required - set(payload))
    if missing:
        errors.append(f"{location}: metrics 缺少 {missing}")
    for name in (required - {"n", "positive"}).intersection(payload):
        if not _unit(payload[name]):
            errors.append(f"{location}: {name} 必须是 0..1 的有限数")
    n = payload.get("n")
    positive = payload.get("positive")
    if (
        not isinstance(n, int)
        or isinstance(n, bool)
        or not isinstance(positive, int)
        or isinstance(positive, bool)
        or not 0 < positive < n
    ):
        errors.append(f"{location}: n/positive 必须证明同时存在正类和负类")
    return payload


def _validate_intervals(
    payload: Any,
    required: set[str],
    policy: dict[str, Any],
    location: str,
    errors: list[str],
) -> None:
    if not isinstance(payload, dict):
        errors.append(f"{location}: bootstrap_95ci_1000 缺失")
        return
    missing = sorted(required - set(payload))
    if missing:
        errors.append(f"{location}: 95% CI 缺少 {missing}")
    for metric in required.intersection(payload):
        interval = payload[metric]
        if (
            not isinstance(interval, list)
            or len(interval) != 2
            or not all(_unit(value) for value in interval)
            or float(interval[0]) > float(interval[1])
        ):
            errors.append(f"{location}: {metric} 的 95% CI 非法")
            continue
        lower_policy = LOWER_BOUND_POLICY.get(metric)
        upper_policy = UPPER_BOUND_POLICY.get(metric)
        if lower_policy and _unit(policy.get(lower_policy)) and interval[0] < policy[lower_policy]:
            errors.append(f"{location}: {metric} CI 下界未达到批准阈值")
        if upper_policy and _unit(policy.get(upper_policy)) and interval[1] > policy[upper_policy]:
            errors.append(f"{location}: {metric} CI 上界超过批准阈值")


def _validate_artifacts(
    root: Path,
    artifacts: Any,
    required_roles: set[str],
    contract: dict[str, Any],
    location: str,
    seen_paths: set[str],
    errors: list[str],
) -> None:
    if not isinstance(artifacts, list):
        errors.append(f"{location}: artifacts 必须为列表")
        return
    roles: set[str] = set()
    for item in artifacts:
        if not isinstance(item, dict):
            errors.append(f"{location}: artifact 条目类型错误")
            continue
        role = item.get("role")
        relative = str(item.get("path", ""))
        normalized = relative.replace("\\", "/").casefold()
        if role in roles:
            errors.append(f"{location}: artifact role 重复 {role}")
        roles.add(role)
        if normalized in seen_paths:
            errors.append(f"{location}: artifact 路径被重复使用 {relative}")
        seen_paths.add(normalized)
        if item.get("scope") != VALIDATION_SCOPE:
            errors.append(f"{location}: artifact scope 错误 {relative}")
        if item.get("post_selection_evidence") is not True:
            errors.append(f"{location}: artifact 缺少 post_selection_evidence=true {relative}")
        if item.get("product_evidence") is not False:
            errors.append(f"{location}: 上线前候选 artifact 必须为 product_evidence=false")
        if any(
            marker.casefold() in normalized
            for marker in contract["forbidden_artifact_path_markers"]
        ):
            errors.append(f"{location}: artifact 来自被排除范围 {relative}")
        path = (root / relative).resolve()
        if not relative or root.resolve() not in path.parents or not path.is_file():
            errors.append(f"{location}: artifact 不存在或路径越界 {relative}")
        elif _sha256(path) != item.get("sha256"):
            errors.append(f"{location}: artifact SHA256 不匹配 {relative}")
    missing = sorted(required_roles - roles)
    if missing:
        errors.append(f"{location}: artifact roles 缺少 {missing}")


def _verify_upstream_file(
    root: Path,
    validation: dict[str, Any],
    path_field: str,
    hash_field: str,
    errors: list[str],
) -> None:
    relative = validation.get(path_field)
    expected_hash = validation.get(hash_field)
    if not isinstance(relative, str) or not relative or not isinstance(expected_hash, str):
        errors.append(f"已复验选模结果缺少 {path_field}/{hash_field}")
        return
    path = (root / relative).resolve()
    if root.resolve() not in path.parents or not path.is_file():
        errors.append(f"已复验上游文件不存在或越界: {relative}")
    elif _sha256(path) != expected_hash:
        errors.append(f"已复验上游文件在选模后发生变化: {relative}")


def validate_post_selection_evidence(
    root: Path,
    selection_validation: dict[str, Any],
    product_onnx_validation: dict[str, Any],
    api_smoke_validation: dict[str, Any],
    report_path: Path,
    approval_path: Path,
    contract_path: Path = DEFAULT_CONTRACT,
) -> dict[str, Any]:
    """Validate post-selection evidence without granting final product approval."""

    if (
        selection_validation.get("status") != "PASS"
        or selection_validation.get("formal_model_selection_complete") is not True
        or selection_validation.get("product_model_complete") is not False
    ):
        return _blocked(
            "正式模型选择尚未通过",
            list(selection_validation.get("errors", [])),
        )
    if (
        product_onnx_validation.get("status") != "PASS"
        or product_onnx_validation.get("product_onnx_candidate_complete") is not True
        or product_onnx_validation.get("product_model_complete") is not False
    ):
        return _blocked(
            "正式产品 ONNX 候选尚未通过",
            list(product_onnx_validation.get("errors", [])),
        )

    manifest_relative = product_onnx_validation.get("manifest")
    if not isinstance(manifest_relative, str) or not manifest_relative:
        return _blocked("正式产品 ONNX 结果缺少 manifest 路径", [])
    onnx_recheck = verify_product_onnx_candidate(
        root,
        root / manifest_relative,
        selection_validation,
    )
    if onnx_recheck.get("status") != "PASS":
        return _blocked(
            "正式产品 ONNX 候选复验失败",
            list(onnx_recheck.get("errors", [])),
        )
    if product_onnx_validation.get("manifest_sha256") != onnx_recheck.get(
        "manifest_sha256"
    ) or product_onnx_validation.get("selected_models") != onnx_recheck.get("selected_models"):
        return _blocked("正式产品 ONNX 上游结果绑定不一致", [])
    product_onnx_validation = onnx_recheck

    if (
        api_smoke_validation.get("status") != "PASS"
        or api_smoke_validation.get("product_api_smoke_complete") is not True
        or api_smoke_validation.get("product_model_complete") is not False
    ):
        return _blocked(
            "正式产品候选 API 烟雾尚未通过",
            list(api_smoke_validation.get("errors", [])),
        )
    api_report_relative = api_smoke_validation.get("report")
    if not isinstance(api_report_relative, str) or not api_report_relative:
        return _blocked("正式产品候选 API 烟雾结果缺少报告路径", [])
    api_recheck = verify_product_candidate_api_smoke(
        root,
        root / api_report_relative,
        selection_validation,
        product_onnx_validation,
    )
    if api_recheck.get("status") != "PASS":
        return _blocked(
            "正式产品候选 API 烟雾实时复验失败",
            list(api_recheck.get("errors", [])),
        )
    if api_smoke_validation.get("report_sha256") != api_recheck.get(
        "report_sha256"
    ) or api_smoke_validation.get("selected_models") != api_recheck.get("selected_models"):
        return _blocked("正式产品候选 API 烟雾上游结果绑定不一致", [])
    api_smoke_validation = api_recheck

    errors: list[str] = []
    contract = _read_json(contract_path, "上线前验证合同", errors)
    report = _read_json(report_path, "上线前验证报告", errors)
    approval = _read_json(approval_path, "上线前验证阈值批准", errors)
    if errors:
        return _blocked("上线前验证合同、报告或批准材料缺失", errors)

    for path_field, hash_field in [
        ("selection_report", "selection_report_sha256"),
        ("selection_approval", "selection_approval_sha256"),
        ("candidate_manifest", "candidate_manifest_sha256"),
    ]:
        _verify_upstream_file(root, selection_validation, path_field, hash_field, errors)

    schema = contract.get("schema_version")
    scope = contract.get("scope")
    for label, payload in [("报告", report), ("批准", approval)]:
        if payload.get("schema_version") != schema or payload.get("scope") != scope:
            errors.append(f"上线前验证{label} schema/scope 不匹配")
    if approval.get("approved") is not True:
        errors.append("上线前验证阈值尚未经批准")
    if approval.get("no_fabricated_data_authorization_or_metrics") is not True:
        errors.append("上线前验证批准未签署无伪造声明")
    for field in ["signed_by", "role", "signed_at", "approval_id"]:
        if not approval.get(field):
            errors.append(f"上线前验证批准缺少字段: {field}")

    if report.get("status") != "PASS":
        errors.append("上线前验证报告状态不是 PASS")
    if report.get("post_selection_validation_complete") is not True:
        errors.append("报告未声明 post_selection_validation_complete=true")
    if report.get("product_model_complete") is not False:
        errors.append("上线前验证阶段必须保持 product_model_complete=false")

    bindings = {
        "selection_report": "selection_report",
        "selection_report_sha256": "selection_report_sha256",
        "selection_approval": "selection_approval",
        "selection_approval_sha256": "selection_approval_sha256",
        "candidate_manifest": "candidate_manifest",
        "candidate_manifest_sha256": "candidate_manifest_sha256",
    }
    for report_field, selection_field in bindings.items():
        if report.get(report_field) != selection_validation.get(selection_field):
            errors.append(f"上线前验证报告未绑定已复验选模结果: {report_field}")
    if report.get("product_onnx_manifest") != product_onnx_validation.get("manifest"):
        errors.append("上线前验证报告未绑定已复验产品 ONNX manifest")
    if report.get("product_onnx_manifest_sha256") != product_onnx_validation.get("manifest_sha256"):
        errors.append("上线前验证报告未绑定已复验产品 ONNX manifest SHA256")
    if report.get("product_api_smoke_report") != api_smoke_validation.get("report"):
        errors.append("上线前验证报告未绑定已复验产品候选 API 烟雾报告")
    if report.get("product_api_smoke_report_sha256") != api_smoke_validation.get("report_sha256"):
        errors.append("上线前验证报告未绑定已复验产品候选 API 烟雾报告 SHA256")
    if report.get("approval_sha256") != _sha256(approval_path):
        errors.append("上线前验证报告绑定的批准文件 SHA256 不匹配")
    for check in contract["required_checks"]:
        if report.get("checks", {}).get(check) is not True:
            errors.append(f"上线前验证检查未通过: {check}")

    required_tasks = set(contract["required_tasks"])
    selected_models = selection_validation.get("selected_models")
    selected_checkpoints = selection_validation.get("selected_checkpoints")
    product_onnx_models = product_onnx_validation.get("models")
    tasks = report.get("tasks")
    policies = approval.get("task_policies")
    if not isinstance(selected_models, dict) or set(selected_models) != required_tasks:
        errors.append("已复验选模结果没有完整四任务模型")
        selected_models = {}
    if not isinstance(selected_checkpoints, dict) or set(selected_checkpoints) != required_tasks:
        errors.append("已复验选模结果没有完整四任务 checkpoint 绑定")
        selected_checkpoints = {}
    if not isinstance(product_onnx_models, dict) or set(product_onnx_models) != required_tasks:
        errors.append("已复验产品 ONNX 结果没有完整四任务模型")
        product_onnx_models = {}
    if not isinstance(tasks, dict) or set(tasks) != required_tasks:
        errors.append("上线前验证报告任务集合不完整")
        tasks = {}
    if not isinstance(policies, dict) or set(policies) != required_tasks:
        errors.append("上线前验证批准阈值任务集合不完整")
        policies = {}

    independent_splits = selection_validation.get("independent_validation_splits")
    if not isinstance(independent_splits, list) or not independent_splits:
        errors.append("已复验选模结果没有独立验证分区")
        independent_splits = []
    required_metrics = set(contract["required_metrics"])
    required_intervals = set(contract["required_interval_metrics"])
    seen_paths: set[str] = set()
    for task in contract["required_tasks"]:
        item = tasks.get(task)
        if not isinstance(item, dict):
            continue
        policy = _validate_policy(policies.get(task), task, errors)
        if item.get("selected_model_id") != selected_models.get(task):
            errors.append(f"{task}: 验证模型与已复验选模结果不一致")
        independent = item.get("independent_validation")
        if not isinstance(independent, dict) or set(independent) != set(independent_splits):
            errors.append(f"{task}: 独立验证分区不完整或不一致")
            independent = {}
        for split_name in independent_splits:
            evaluation = independent.get(split_name)
            if not isinstance(evaluation, dict):
                errors.append(f"{task}.{split_name}: 独立验证结构缺失")
                continue
            _validate_metrics(
                evaluation.get("metrics"),
                required_metrics,
                f"{task}.{split_name}",
                errors,
            )
            _validate_intervals(
                evaluation.get("bootstrap_95ci_1000"),
                required_intervals,
                policy,
                f"{task}.{split_name}",
                errors,
            )

        subgroup_drop = item.get("subgroup_max_sensitivity_drop")
        missingness_drop = item.get("missingness_max_roc_auc_drop")
        if not _unit(subgroup_drop) or subgroup_drop > policy.get(
            "maximum_subgroup_sensitivity_drop", -1
        ):
            errors.append(f"{task}: 亚组 sensitivity 退化超限或无效")
        if not _unit(missingness_drop) or missingness_drop > policy.get(
            "maximum_missingness_roc_auc_drop", -1
        ):
            errors.append(f"{task}: 缺失场景 ROC-AUC 退化超限或无效")

        ood = item.get("ood_rejection")
        if not isinstance(ood, dict):
            errors.append(f"{task}: OOD/拒识结果缺失")
        else:
            rejection = ood.get("rejection_rate")
            false_accept = ood.get("false_accept_rate")
            if not _unit(rejection) or rejection < policy.get("minimum_ood_rejection_rate", 2):
                errors.append(f"{task}: OOD rejection_rate 未达到批准阈值")
            if not _unit(false_accept) or false_accept > policy.get(
                "maximum_ood_false_accept_rate", -1
            ):
                errors.append(f"{task}: OOD false_accept_rate 超过批准阈值")

        onnx = item.get("onnx_alignment")
        product_onnx = product_onnx_models.get(task, {})
        if not isinstance(onnx, dict):
            errors.append(f"{task}: ONNX 对齐结果缺失")
        else:
            samples = onnx.get("samples")
            error = onnx.get("max_abs_error")
            if onnx.get("checker_pass") is not True:
                errors.append(f"{task}: ONNX checker 未通过")
            if not isinstance(samples, int) or samples < policy.get(
                "minimum_onnx_alignment_samples", 1000
            ):
                errors.append(f"{task}: ONNX 对齐样本数不足")
            if not _unit(error) or error > policy.get("maximum_onnx_abs_error", -1):
                errors.append(f"{task}: ONNX 最大绝对误差超限")
            if isinstance(product_onnx, dict):
                expected_error = max(
                    float(product_onnx.get("raw_max_abs_error", math.inf)),
                    float(product_onnx.get("calibrated_max_abs_error", math.inf)),
                )
                expected_alignment = {
                    "checker_pass": product_onnx.get("checker") == "PASS",
                    "samples": product_onnx.get("alignment_samples"),
                    "max_abs_error": expected_error,
                    "raw_max_abs_error": product_onnx.get("raw_max_abs_error"),
                    "calibrated_max_abs_error": product_onnx.get("calibrated_max_abs_error"),
                    "onnx_file": product_onnx.get("onnx_file"),
                    "onnx_sha256": product_onnx.get("onnx_sha256"),
                    "checkpoint_sha256": product_onnx.get("checkpoint_sha256"),
                }
                for field, expected_value in expected_alignment.items():
                    if onnx.get(field) != expected_value:
                        errors.append(f"{task}: ONNX 对齐报告未绑定 manifest 字段 {field}")

        for flag in ["explainability_review_pass", "medical_error_review_pass"]:
            if item.get(flag) is not True:
                errors.append(f"{task}: {flag} 未通过")
        if item.get("test_set_used_for_tuning") is not False:
            errors.append(f"{task}: Test 被用于调参或声明不清")
        artifacts = item.get("artifacts")
        _validate_artifacts(
            root,
            artifacts,
            set(contract["required_task_artifact_roles"]),
            contract,
            task,
            seen_paths,
            errors,
        )
        if isinstance(artifacts, list):
            by_role = {
                artifact.get("role"): artifact
                for artifact in artifacts
                if isinstance(artifact, dict)
            }
            selected_checkpoint = selected_checkpoints.get(task, {})
            checkpoint_artifact = by_role.get("selected_checkpoint", {})
            if checkpoint_artifact.get("path") != selected_checkpoint.get(
                "path"
            ) or checkpoint_artifact.get("sha256") != selected_checkpoint.get("sha256"):
                errors.append(f"{task}: selected_checkpoint artifact 未绑定已选 checkpoint")
            onnx_artifact = by_role.get("onnx_model", {})
            if onnx_artifact.get("path") != product_onnx.get("onnx_file") or onnx_artifact.get(
                "sha256"
            ) != product_onnx.get("onnx_sha256"):
                errors.append(f"{task}: onnx_model artifact 未绑定已复验产品 ONNX")

    global_artifacts = report.get("global_artifacts")
    _validate_artifacts(
        root,
        global_artifacts,
        set(contract["required_global_artifact_roles"]),
        contract,
        "global",
        seen_paths,
        errors,
    )
    if isinstance(global_artifacts, list):
        api_artifacts = [
            artifact
            for artifact in global_artifacts
            if isinstance(artifact, dict) and artifact.get("role") == "api_smoke_report"
        ]
        if len(api_artifacts) != 1 or (
            api_artifacts[0].get("path") != api_smoke_validation.get("report")
            or api_artifacts[0].get("sha256") != api_smoke_validation.get("report_sha256")
        ):
            errors.append("global.api_smoke_report artifact 未绑定已复验 API 烟雾证据")
    attestation = report.get("validation_attestation", {})
    if attestation.get("approved") is not True:
        errors.append("上线前验证结果尚未由责任人批准")
    if attestation.get("no_fabricated_data_or_evidence") is not True:
        errors.append("上线前验证结果未签署无伪造声明")
    for field in ["signed_by", "role", "signed_at", "approval_id"]:
        if not attestation.get(field):
            errors.append(f"上线前验证签署缺少字段: {field}")

    if errors:
        return _blocked("上线前独立验证或部署证据未通过", errors)
    return {
        "status": "PASS",
        "post_selection_validation_complete": True,
        "product_model_complete": False,
        "reason": "上线前验证候选完成；仍需最终产品证据、责任签署和硬件验收",
        "scope": VALIDATION_SCOPE,
        "validation_report": report_path.relative_to(root).as_posix(),
        "validation_report_sha256": _sha256(report_path),
        "validation_approval": approval_path.relative_to(root).as_posix(),
        "validation_approval_sha256": _sha256(approval_path),
        "product_onnx_manifest": product_onnx_validation["manifest"],
        "product_onnx_manifest_sha256": product_onnx_validation["manifest_sha256"],
        "product_api_smoke_report": api_smoke_validation["report"],
        "product_api_smoke_report_sha256": api_smoke_validation["report_sha256"],
        "selected_models": selected_models,
        "errors": [],
    }
